"""Cache helpers for slow webapp pages.

Home page ecosystem summary (two rows of cards):
  * Row 1 (4 cards): channels (with to_inspect count), messages (with replies),
    media (with per-type breakdown), total views (with subscriptions — the
    non-unique sum of subscriber counts — and unique commenters, the distinct
    user accounts replying in the linked discussion groups, bots and bulk
    posters left out — see :mod:`webapp.commenters`).
  * Row 2 (3 cards): forwards sent and mentions sent across the in-target set,
    with self / in-target / out-of-target splits, plus the date range. The
    "received" counterparts are omitted: at the ecosystem level they are a
    provable identity with the matching "sent" totals (see compute_home_summary),
    so they carried no extra signal.
  * Several sequential aggregates that each scan most of the Message and
    message_references tables. Cold-render cost is roughly 400-800 ms on a
    real corpus.
  * Cached under :data:`HOME_SUMMARY_CACHE_KEY` for
    :data:`HOME_SUMMARY_CACHE_TIMEOUT` seconds.
  * Invalidated via :func:`invalidate_home_summary_cache` by whatever changes
    what it counts, so the cards agree with the charts below them, which are
    not cached: a ``crawl_channels`` run when it starts and when it ends (a
    page opened meanwhile caches the figures of a crawl half done),
    ``purge_out_of_target_messages``, ``backfill_mentions``, a label or a label
    period saved or deleted (signals, ``webapp.apps``), a channel edited or
    labelled in Manage (bulk writes send no signal), a channel or a message
    saved or deleted in the admin (``webapp.admin``) and a commenter reviewed.
    A summary whose computation a change overtook is not stored
    (:data:`HOME_SUMMARY_GENERATION_KEY`).
  * Aggregates do not honour per-channel in-target attribution periods: the
    period check would need a correlated subquery for every Message row, so home
    totals may diverge from the sum of per-channel detail-page totals when any
    in-target channel has a bounded (non-open) attribution period.

Cache backend: :file:`webapp_engine/settings.py` configures a
``FileBasedCache`` so the management-command process (which writes the
data) and the runserver/gunicorn process (which renders the page) share
the same cache; an in-memory backend wouldn't survive the process boundary.
"""

import uuid

from django.core.cache import cache
from django.db import transaction
from django.db.models import Count, F, Max, Min, Q, Sum

from webapp.commenters import account_replies, audience_replies, excluded_sender_ids
from webapp.models import Channel, Message, MessageReply
from webapp.utils.dates import fmt_date

# Suffix bumped to :v5 when the cards gained a "key" (webapp.home_split hangs a split
# card's table on it); :v4 when the views card gained "subscriptions" + "unique
# commenters" (with tooltips); :v3 when the card layout changed (the two
# "received" cards were dropped and the date range moved to row 2); :v2 had
# marked the list[dict] -> list[list[dict]] shape change. Old entries become
# orphans and the FileBasedCache evicts them on its own schedule.
HOME_SUMMARY_CACHE_KEY = "pulpit:home:summary:v5"
HOME_SUMMARY_CACHE_TIMEOUT = 3600  # 1 hour
# Changed at every drop of the cache: a summary computed across a drop is not stored (get_home_summary).
HOME_SUMMARY_GENERATION_KEY = "webapp:home_summary:generation"


def _channels_phrase(prefix: str, count: int, kind: str) -> str:
    word = "channel" if count == 1 else "channels"
    return f"{prefix} <strong>{count:,}</strong> {kind} {word}"


def compute_home_summary(voice=None) -> list[list[dict]]:
    """Build the two rows of ecosystem-stat cards shown on the home page.

    Called on a cache miss (cold first hit after a crawl) and never inside
    a request loop. Returns two card-row lists, ready for the template to
    render without further DB access.

    ``voice`` (a :class:`~webapp.models.Label`, e.g. "Europe" or "Germany") restricts
    every aggregate to the channels holding it (a container-group label's children,
    ``ChannelQuerySet.in_label``); the in-target / out-of-target splits then read as inside /
    outside the selection.
    """
    in_target_qs = Channel.objects.in_target()
    if voice is not None:
        in_target_qs = in_target_qs.in_label(voice)
    in_target_pks = in_target_qs.values("pk")
    in_target_channels = in_target_qs.count()
    # "To inspect" is a crawl-scope notion, not a per-voice one — under a filter the
    # complement of the selection would count every unrelated to-inspect channel.
    to_inspect_count = (
        0 if voice is not None else Channel.objects.filter(to_inspect=True).exclude(pk__in=in_target_pks).count()
    )

    msgs = Message.objects.alive().filter(channel__in=in_target_pks)

    # Row 1 — single consolidated aggregate over the in-target Message set.
    media_known_types = ["photo", "video", "audio", "sticker"]
    msg_agg = msgs.aggregate(
        total=Count("id"),
        earliest=Min("date"),
        latest=Max("date"),
        views=Sum("views"),
        pictures=Count("id", filter=Q(media_type="photo")),
        videos=Count("id", filter=Q(media_type="video")),
        audio=Count("id", filter=Q(media_type="audio")),
        stickers=Count("id", filter=Q(media_type="sticker")),
        # "none"/"" are confirmed-no-media / text sentinels — exclude them so this
        # matches the list view's _CONTENT_TYPE_Q["other"] (which classes them as text).
        other=Count("id", filter=~Q(media_type__in=["", "none", *media_known_types])),
    )
    total_messages = msg_agg["total"] or 0
    total_views = msg_agg["views"] or 0
    media_breakdown = [
        (msg_agg["pictures"], "picture", "pictures"),
        (msg_agg["videos"], "video", "videos"),
        (msg_agg["audio"], "audio", "audio"),
        (msg_agg["stickers"], "sticker", "stickers"),
        (msg_agg["other"], "other", "other"),
    ]
    total_media = sum(n for n, *_ in media_breakdown)
    total_subscribers = (
        in_target_qs.filter(participants_count__isnull=False).aggregate(total=Sum("participants_count"))["total"] or 0
    )
    replies = MessageReply.objects.filter(parent_message__channel__in=in_target_pks, parent_message__is_lost=False)
    total_replies = replies.count()
    # Subscriber lists of broadcast channels are admin-only on Telegram, so the
    # sum above counts a person once per channel they follow. The distinct
    # commenters are the one cross-channel identity Pulpit observes: user
    # accounts only (channels posting as themselves are not commenters), without
    # the Telegram bots and bulk posters webapp.commenters flags.
    excluded = excluded_sender_ids()
    unique_commenters = audience_replies(replies, excluded).values("sender_id").distinct().count()
    left_out = account_replies(replies).filter(sender_id__in=list(excluded)).values("sender_id").distinct().count()

    # Row 2 — forwards sent. Only the "sent" side is shown on the home page:
    # across the whole in-target set, every in-target-to-in-target forward is a
    # single Message row counted once from the sender's side and once from the
    # source's side, so an ecosystem-wide "Forwards received" total is provably
    # identical to "Forwards sent" — a conservation identity, not extra signal.
    # The per-channel detail page still shows both because they diverge per node.
    # Same reasoning for mentions.
    fwd_in_target_filter = Q(forwarded_from__in=in_target_pks) & ~Q(forwarded_from=F("channel"))
    fwd_agg = msgs.aggregate(
        sent_in_target=Count("id", filter=fwd_in_target_filter),
        sent_self=Count("id", filter=Q(forwarded_from=F("channel"))),
        sent_oot=Count(
            "id",
            filter=Q(forwarded_from__isnull=False) & ~Q(forwarded_from__in=in_target_pks),
        ),
    )
    fwd_in_target_msgs = msgs.filter(fwd_in_target_filter)
    fwd_oot_msgs = msgs.filter(forwarded_from__isnull=False).exclude(forwarded_from__in=in_target_pks)
    fwd_sent_in_target_channels = fwd_in_target_msgs.values("forwarded_from").distinct().count()
    fwd_sent_oot_channels = fwd_oot_msgs.values("forwarded_from").distinct().count()

    # Row 2 — mentions (Message.references M2M, walked through the join table).
    refs_through = Message.references.through.objects
    base_refs = refs_through.filter(message__channel__in=in_target_pks, message__is_lost=False)
    ment_in_target_filter = Q(channel__in=in_target_pks) & ~Q(channel=F("message__channel"))
    ment_agg = base_refs.aggregate(
        sent_in_target=Count("id", filter=ment_in_target_filter),
        sent_self=Count("id", filter=Q(channel=F("message__channel"))),
        sent_oot=Count("id", filter=~Q(channel__in=in_target_pks)),
    )
    ment_in_target_refs = base_refs.filter(ment_in_target_filter)
    ment_oot_refs = base_refs.exclude(channel__in=in_target_pks)
    mentions_sent_in_target_channels = ment_in_target_refs.values("channel").distinct().count()
    mentions_sent_oot_channels = ment_oot_refs.values("channel").distinct().count()

    row1 = [
        {
            "icon": "bi-broadcast",
            "key": "channels",
            "label": "Channels",
            "value": f"{in_target_channels:,}",
            "secondary": ([{"value": f"{to_inspect_count:,}", "label": "to inspect"}] if to_inspect_count else []),
        },
        {
            "icon": "bi-chat-left-text",
            "key": "messages",
            "label": "Messages collected",
            "value": f"{total_messages:,}",
            "secondary": [
                {"value": f"{total_replies:,}", "label": "reply" if total_replies == 1 else "replies"},
            ],
        },
        {
            "icon": "bi-images",
            "key": "media",
            "label": "Media",
            "value": f"{total_media:,}",
            "inline_secondary": True,
            "secondary": [
                {"value": f"{n:,}", "label": singular if n == 1 else plural}
                for n, singular, plural in media_breakdown
                if n
            ],
        },
        {
            "icon": "bi-eye",
            "key": "views",
            "label": "Total views",
            "value": f"{total_views:,}",
            "secondary": [
                {
                    "value": f"{total_subscribers:,}",
                    "label": "subscription" if total_subscribers == 1 else "subscriptions",
                    "title": (
                        "Sum of each channel's subscriber count at its last crawl. Someone following "
                        "several channels is counted once per channel, so this is not a number of "
                        "distinct people: Telegram shows a channel's subscriber list only to its admins."
                    ),
                },
                {
                    "value": f"{unique_commenters:,}",
                    "label": "unique commenter" if unique_commenters == 1 else "unique commenters",
                    "title": (
                        "Distinct Telegram user accounts that replied in these channels' linked "
                        "discussion groups, each counted once however many channels they comment on. "
                        "Only the active minority who comment, so a floor on the distinct audience, "
                        "not an estimate of it."
                        + (
                            f" {left_out:,} {'account' if left_out == 1 else 'accounts'} flagged as Telegram "
                            "bots or bulk posters (Manage → Commenters) left out."
                            if left_out
                            else ""
                        )
                    ),
                },
            ],
        },
    ]
    row2 = [
        {
            "icon": "bi-forward",
            "key": "forwards",
            "label": "Forwards sent",
            "value": f"{fwd_agg['sent_in_target']:,}",
            "note": _channels_phrase("from", fwd_sent_in_target_channels, "other in-target"),
            "secondary": [
                {"value": f"{fwd_agg['sent_self']:,}", "label": "self-forwards"},
                {
                    "value": f"{fwd_agg['sent_oot']:,}",
                    "label": _channels_phrase("from", fwd_sent_oot_channels, "non-in-target"),
                },
            ],
        },
        {
            "icon": "bi-at",
            "key": "mentions",
            "label": "Mentions sent",
            "value": f"{ment_agg['sent_in_target']:,}",
            "note": _channels_phrase("of", mentions_sent_in_target_channels, "other in-target"),
            "secondary": [
                {"value": f"{ment_agg['sent_self']:,}", "label": "self-mentions"},
                {
                    "value": f"{ment_agg['sent_oot']:,}",
                    "label": _channels_phrase("of", mentions_sent_oot_channels, "non-in-target"),
                },
            ],
        },
        {
            "icon": "bi-calendar-range",
            "key": "dates",
            "label": "Date range",
            "value": f"{fmt_date(msg_agg['earliest'])} – {fmt_date(msg_agg['latest'])}",
            "note": "first message - last message",
        },
    ]
    return [row1, row2]


def get_home_summary(voice=None) -> list[list[dict]]:
    """Return the cached summary, computing on miss.

    Voice-scoped summaries are computed fresh on every request: they aggregate a
    subset of the corpus (cheaper than the global pass) and caching one key per
    voice would dodge the single-key invalidation contract below.

    A summary is stored only if nothing dropped the cache while it was computed: a
    request that began before a change would otherwise store the figures of before it,
    after the drop, for the whole timeout.
    """
    if voice is not None:
        return compute_home_summary(voice)
    summary = cache.get(HOME_SUMMARY_CACHE_KEY)
    if summary is None:
        generation = cache.get(HOME_SUMMARY_GENERATION_KEY)
        summary = compute_home_summary()
        if cache.get(HOME_SUMMARY_GENERATION_KEY) == generation:
            cache.set(HOME_SUMMARY_CACHE_KEY, summary, HOME_SUMMARY_CACHE_TIMEOUT)
    return summary


def invalidate_home_summary_cache() -> None:
    """Drop the cached summary so the next render rebuilds from current data."""
    cache.set(HOME_SUMMARY_GENERATION_KEY, uuid.uuid4().hex, None)
    cache.delete(HOME_SUMMARY_CACHE_KEY)


def drop_home_summary_on_commit() -> None:
    """Drop the summary once the change being made is committed (at once outside a transaction): once for all
    the changes of a transaction, not once for each (a label deleted with thousands of periods)."""
    connection = transaction.get_connection()
    # What the changes waiting for one commit share: the first of their hooks to run drops the cache for all.
    pending = getattr(connection, "_home_summary_drop", None)
    if pending is None or pending["done"]:
        pending = connection._home_summary_drop = {"done": False}

    def drop() -> None:
        if not pending["done"]:
            pending["done"] = True
            invalidate_home_summary_cache()

    transaction.on_commit(drop)


def labels_changed(**_kwargs: object) -> None:
    """Signal receiver: drop the summary once the change to a label or a label period is committed."""
    drop_home_summary_on_commit()
