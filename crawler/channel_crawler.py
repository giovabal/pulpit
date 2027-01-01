import datetime
import logging
from collections.abc import Callable
from dataclasses import dataclass
from itertools import batched
from time import sleep
from typing import Any

from django.conf import settings
from django.db import DatabaseError, transaction
from django.db.models import Max, Q
from django.utils import timezone

from crawler import coverage, history, waits
from crawler.client import TelegramAPIClient
from crawler.commenting_channels import store_reply_sender
from crawler.custom_emoji import (
    custom_emoji_pks,
    pack_from_sticker_set,
    resolve_custom_emoji,
    save_message_custom_emoji,
)
from crawler.hole_fixer import fix_message_holes
from crawler.media_handler import MediaHandler, detect_media_type
from crawler.reference_resolver import ReferenceResolver, message_references
from network.utils import channel_period_date_q
from webapp.models import (
    Channel,
    ChannelLabel,
    Message,
    MessageCustomReaction,
    MessageFirstCounts,
    MessageReaction,
    MessageReply,
    Poll,
    PollAnswer,
)
from webapp.models.tag_models import link_stored_message

from telethon import errors, functions
from telethon.tl.functions.channels import GetChannelRecommendationsRequest, GetFullChannelRequest
from telethon.tl.types import (
    Channel as TelegramChannel,
    ChannelForbidden,
    InputChannel,
    MessageService,
    PeerChannel,
    User,
)
from telethon.utils import get_peer_id

logger = logging.getLogger(__name__)

# Forwarded-channel ids whose lookup failed with an error we cannot classify, remembered for
# the rest of the process so _resolve_pending_forwards() stops re-attempting them. Their
# messages keep pending_forward_telegram_id set, so the next run tries again. Same run-scoped
# give-up as media_handler._TIMED_OUT_THIS_RUN.
_UNRESOLVABLE_THIS_RUN: set[int] = set()


class _UserAccountSeed(Exception):
    """Sentinel raised by get_basic_channel when the seed resolves to a Telegram User."""

    def __init__(self, user: User) -> None:
        super().__init__(user)
        self.user = user


def user_account_fields(user: Any) -> dict[str, bool]:
    """The fields stamped on a row whose seed resolved to *user* (the ``"user_account"``
    status's entity, ``None`` when unknown): the USER bucket, not lost, and bot or person
    as Telegram says."""
    return {"is_user_account": True, "is_lost": False, "is_bot": getattr(user, "bot", None) is True}


def _carries_reactions(telegram_message: Any) -> bool:
    """Whether Telegram sent any reaction with *telegram_message*."""
    results = getattr(getattr(telegram_message, "reactions", None), "results", None) or []
    return any(getattr(result, "count", 0) for result in results)


def _save_reactions(message_pk: int, telegram_message: Any) -> None:
    """Persist the current emoji reactions for *message_pk* from a Telethon message object.

    Replaces any existing reactions — always reflects the current Telegram state.
    Custom-emoji / sticker reactions are tallied together under the synthetic emoji "custom"
    so that total reaction counts are not understated on channels that use custom emoji packs;
    the custom-emoji part of that bucket is also kept per emoji (``MessageCustomReaction``,
    pointing at the ``CustomEmoji`` placeholder ``crawler.custom_emoji`` resolves later).
    """
    to_create: list[MessageReaction] = []
    custom_counts: dict[int, int] = {}
    reactions_obj = getattr(telegram_message, "reactions", None)
    if reactions_obj:
        custom_total = 0
        for rc in getattr(reactions_obj, "results", None) or []:
            if hasattr(rc.reaction, "emoticon"):
                to_create.append(MessageReaction(message_id=message_pk, emoji=rc.reaction.emoticon, count=rc.count))
            else:
                custom_total += rc.count
                document_id = getattr(rc.reaction, "document_id", None)
                if isinstance(document_id, int):
                    custom_counts[document_id] = custom_counts.get(document_id, 0) + rc.count
        if custom_total:
            to_create.append(MessageReaction(message_id=message_pk, emoji="custom", count=custom_total))
    emoji_pks = custom_emoji_pks(custom_counts)
    # Wrap delete + insert + total update so a mid-flight crash can't leave the
    # message with no reactions and a stale total_reactions count.
    with transaction.atomic():
        MessageReaction.objects.filter(message_id=message_pk).delete()
        MessageCustomReaction.objects.filter(message_id=message_pk).delete()
        if to_create:
            MessageReaction.objects.bulk_create(to_create)
        if custom_counts:
            MessageCustomReaction.objects.bulk_create(
                MessageCustomReaction(message_id=message_pk, emoji_id=emoji_pks[document_id], count=count)
                for document_id, count in custom_counts.items()
            )
        # Keep Message.total_reactions in sync — including the N → 0 case, so
        # the denormalised sort key never goes stale.
        Message.objects.filter(pk=message_pk).update(total_reactions=sum(r.count for r in to_create))


def _save_poll(message_pk: int, telegram_message: Any) -> None:
    media = telegram_message.media
    if not hasattr(media, "poll"):
        return
    tg_poll = media.poll
    tg_results = getattr(media, "results", None)
    poll, _ = Poll.objects.update_or_create(
        message_id=message_pk,
        defaults={
            "poll_id": tg_poll.id,
            "question": tg_poll.question.text,
            "closed": bool(tg_poll.closed),
            "public_voters": bool(tg_poll.public_voters),
            "multiple_choice": bool(tg_poll.multiple_choice),
            "quiz": bool(tg_poll.quiz),
            "close_date": getattr(tg_poll, "close_date", None),
            "total_voters": getattr(tg_results, "total_voters", None),
            "solution": getattr(tg_results, "solution", None) or "",
        },
    )
    result_map: dict[bytes, tuple[int, bool | None]] = {}
    for r in getattr(tg_results, "results", None) or []:
        result_map[bytes(r.option)] = (r.voters, getattr(r, "correct", None))
    for answer in tg_poll.answers:
        option_bytes = bytes(answer.option)
        voters, correct = result_map.get(option_bytes, (0, None))
        PollAnswer.objects.update_or_create(
            poll=poll,
            option=option_bytes,
            defaults={"text": answer.text.text, "voters": voters, "correct": correct},
        )


def _factcheck_data(telegram_message: Any) -> dict | None:
    """The ``Message.factcheck`` JSON for a Telethon message (``None`` when it carries no fact-check)."""
    fc = getattr(telegram_message, "factcheck", None)
    if fc is None:
        return None
    text_obj = getattr(fc, "text", None)
    return {
        "need_check": bool(getattr(fc, "need_check", False)),
        "country": getattr(fc, "country", None),
        "text": getattr(text_obj, "text", None) if text_obj else None,
    }


def _reply_peer_id(telegram_message: Any) -> int | None:
    """The ``Message.reply_to_peer_id`` for a Telethon message: the marked peer id of the chat
    holding the replied-to message when it is another chat (a cross-chat reply), else ``None``.

    Telegram sets the reply header's ``reply_to_peer_id`` only for such replies; it is ignored
    when it names the message's own channel or comes without a ``reply_to_msg_id``.
    """
    reply_to = getattr(telegram_message, "reply_to", None)
    peer = getattr(reply_to, "reply_to_peer_id", None)
    if peer is None or getattr(reply_to, "reply_to_msg_id", None) is None:
        return None
    try:
        marked = get_peer_id(peer)
    except TypeError:
        return None
    own = getattr(getattr(telegram_message, "peer_id", None), "channel_id", None)
    if own is not None and marked == get_peer_id(PeerChannel(own)):
        return None
    return marked


#: Longest URL and most URLs kept per message in ``Message.link_urls``.
LINK_URL_MAX_LENGTH = 2048
LINK_URLS_PER_MESSAGE = 100


def _utf16_slice(text: str, offset: int, length: int) -> str:
    """The substring of *text* at a Telegram entity's UTF-16 ``offset`` / ``length``."""
    encoded = text.encode("utf-16-le")
    return encoded[2 * offset : 2 * (offset + length)].decode("utf-16-le", errors="ignore")


def _link_urls(telegram_message: Any) -> list[str]:
    """The URLs behind *telegram_message*'s link entities and inline URL buttons, in order, deduplicated.

    Hidden links (``MessageEntityTextUrl``, whose URL is not in the text), auto-linked text
    (``MessageEntityUrl``, including bare domains Telegram linked without a scheme) and the URL buttons of
    the reply markup — the links the stored text alone loses. A button carries its URL itself in older
    layers (``KeyboardButtonUrl``) and on its ``type`` in newer ones (``InlineButtonTypeUrl``, the login and
    web-app variants); both are read.
    """
    from telethon.tl.types import MessageEntityTextUrl, MessageEntityUrl

    text = getattr(telegram_message, "message", None) or ""
    urls: list[str] = []
    for entity in getattr(telegram_message, "entities", None) or ():
        if isinstance(entity, MessageEntityTextUrl):
            urls.append(entity.url or "")
        elif isinstance(entity, MessageEntityUrl):
            urls.append(_utf16_slice(text, entity.offset, entity.length))
    for row in getattr(getattr(telegram_message, "reply_markup", None), "rows", None) or ():
        for button in getattr(row, "buttons", None) or ():
            url = getattr(button, "url", None) or getattr(getattr(button, "type", None), "url", None)
            if isinstance(url, str):
                urls.append(url)
    seen: set[str] = set()
    out: list[str] = []
    for url in urls:
        url = url.strip()[:LINK_URL_MAX_LENGTH]
        if url and url not in seen:
            seen.add(url)
            out.append(url)
    return out[:LINK_URLS_PER_MESSAGE]


def _build_msg_update_kwargs(telegram_message: Any, now: datetime.datetime) -> dict:
    """Build the volatile-stats update dict used to refresh a stored Message row.

    Content fields (``message``, ``post_author``, ``webpage_url``, ``webpage_type``,
    ``media_type``) are deliberately omitted: when a channel is restricted or banned,
    Telegram replaces real post content with a stub such as
    *"This channel can't be displayed because it violated Telegram's Terms of Service"*,
    and an older policy of "refresh everything" would silently overwrite the original
    text we captured at first crawl. The first-crawl record is treated as the canonical
    copy; only fields that legitimately change over time on Telegram's side — views,
    forwards, replies, pinned, edit_date, factcheck — are refreshed here, plus the
    cross-chat reply header (``reply_to_peer_id`` with its ``reply_to_msg_id``), which
    older crawls did not record: it is written only when present, so a stub cannot
    erase it.

    Stats counters (``views``, ``forwards``, ``replies``) are only emitted when
    Telegram returned a non-null value. Restricted/banned channels frequently
    return ``None`` for these, and writing that back would wipe the
    last-known-good counters; the caller layer also applies a monotonic guard
    to refuse outright downgrades.

    ``get_message`` is still the path used to write fresh content when adding
    messages for the first time.
    """
    replies_obj = getattr(telegram_message, "replies", None)
    update_kwargs: dict = {
        "pinned": bool(telegram_message.pinned),
        "edit_date": telegram_message.edit_date,
        "factcheck": _factcheck_data(telegram_message),
        "_updated": now,
        "stats_refreshed_at": now,
    }
    if telegram_message.views is not None:
        update_kwargs["views"] = telegram_message.views
    if telegram_message.forwards is not None:
        update_kwargs["forwards"] = telegram_message.forwards
    replies_count = getattr(replies_obj, "replies", None)
    if replies_count is not None:
        update_kwargs["replies"] = replies_count
    if telegram_message.pinned:
        update_kwargs["has_been_pinned"] = True
    reply_peer = _reply_peer_id(telegram_message)
    if reply_peer is not None:
        update_kwargs["reply_to_msg_id"] = telegram_message.reply_to.reply_to_msg_id
        update_kwargs["reply_to_peer_id"] = reply_peer
    return update_kwargs


def _dated_after(telegram_message: Any, day: datetime.date) -> bool:
    """True when the message carries a date and falls on a calendar day after ``day``."""
    date = getattr(telegram_message, "date", None)
    return date is not None and timezone.localdate(date) > day


def _dated_before(telegram_message: Any, day: datetime.date) -> bool:
    """True when the message carries a date and falls on a calendar day before ``day``."""
    date = getattr(telegram_message, "date", None)
    return date is not None and timezone.localdate(date) < day


_DAY = datetime.timedelta(days=1)
#: Posts marked lost per query.
LOST_BATCH_SIZE = 900
# ``fetch_channel_replies``: after this many posts refused one after the other, the channel's discussion is what
# cannot be read, not the posts: the rest is left to the next run.
REPLIES_MAX_FAILURES_IN_A_ROW = 3
# What a notice standing in for a post's text says nothing of (``refresh_message_stats``): the stored values stay.
NOTICE_SILENT_FIELDS = ("pinned", "edit_date", "factcheck")


def _day_start(day: datetime.date) -> datetime.datetime:
    """The aware datetime at which the local (TIME_ZONE) calendar day ``day`` begins."""
    return timezone.make_aware(datetime.datetime.combine(day, datetime.time.min))


@dataclass
class _HistoryWalk:
    """One Telegram walk in flight, so the days it fully walked can be recorded if it is interrupted.

    Ascending walks run from ``start`` upward; descending ones from ``end`` down to ``start``.
    Message ids grow with the publication date, so every day before (ascending) or after
    (descending) the last day reached has been walked in full; the last day itself may not.
    """

    descending: bool
    start: datetime.date | None
    end: datetime.date | None = None
    last_day: datetime.date | None = None

    def reached(self, telegram_message: Any) -> None:
        date = getattr(telegram_message, "date", None)
        if date is not None:
            self.last_day = timezone.localdate(date)

    def fully_walked(self) -> list[coverage.Interval]:
        if self.last_day is None:
            return []
        if self.descending:
            return coverage.normalize([(self.last_day + _DAY, self.end)])
        return coverage.normalize([(self.start, self.last_day - _DAY)])


class ChannelCrawler:
    def __init__(
        self,
        api_client: TelegramAPIClient,
        media_handler: MediaHandler,
        reference_resolver: ReferenceResolver,
    ) -> None:
        self.api_client = api_client
        self.media_handler = media_handler
        self.reference_resolver = reference_resolver
        # Telegram ids of channels seen commenting as themselves this run, so one commenting
        # under many posts costs a single store_reply_sender lookup.
        self._commenting_senders_seen: set[int] = set()

    def set_more_channel_details(self, channel: Channel, telegram_channel: Any) -> None:
        if isinstance(telegram_channel, User):
            # ``channel`` was built from a real Channel entity (get_basic_channel keeps
            # Users out), so a User here is a recycled-handle / entity-cache mix-up — not
            # proof the row is a user account. Skip enrichment without mislabelling it
            # (is_user_account=True would drop a real channel from channel-scope crawls).
            logger.warning("set_more_channel_details: %s resolved to a User entity; skipping enrichment", channel)
            return
        try:
            channel_full_info = self.api_client.client(GetFullChannelRequest(channel=telegram_channel))
        except TypeError as exc:
            # Telethon re-resolves the entity inside the request and may hand back an InputPeerUser.
            if "InputPeerUser" not in str(exc) or "InputChannel" not in str(exc):
                raise
            logger.warning(
                "set_more_channel_details: %s re-resolved to a user-type input peer; skipping enrichment (%s)",
                channel,
                exc,
            )
            return
        channel.participants_count = channel_full_info.full_chat.participants_count
        channel.about = channel_full_info.full_chat.about
        location = channel_full_info.full_chat.location
        if location:
            channel.telegram_location = getattr(location, "address", "") or str(location)
        channel.is_lost = False
        channel.is_private = False
        full = channel_full_info.full_chat
        rr = getattr(telegram_channel, "restriction_reason", None)
        channel.restriction_reason = (
            [{"platform": r.platform, "reason": r.reason, "text": r.text} for r in rr] if rr else None
        )
        channel.message_ttl = getattr(full, "ttl_period", None) or None
        channel.set_extra_usernames(telegram_channel)
        linked_chat_id = getattr(full, "linked_chat_id", None) or None
        channel.linked_chat_id = linked_chat_id
        if linked_chat_id and not Channel.objects.filter(telegram_id=linked_chat_id).exists():
            linked_tg = next(
                (c for c in getattr(channel_full_info, "chats", []) if getattr(c, "id", None) == linked_chat_id),
                None,
            )
            if linked_tg is not None:
                try:
                    linked_channel = Channel.from_telegram_object(linked_tg, force_update=False)
                except DatabaseError as exc:
                    logger.warning("Could not create linked channel %s: %s", linked_chat_id, exc)
                else:
                    self._inherit_parent_labels(channel, linked_channel)
        channel.available_min_id = getattr(full, "available_min_id", None) or None
        channel.slowmode_seconds = getattr(full, "slowmode_seconds", None) or None
        channel.admins_count = getattr(full, "admins_count", None) or None
        channel.online_count = getattr(full, "online_count", None) or None
        channel.requests_pending = getattr(full, "requests_pending", None) or None
        channel.theme_emoticon = getattr(full, "theme_emoticon", None) or ""
        channel.boosts_applied = getattr(full, "boosts_applied", None) or None
        channel.boosts_unrestrict = getattr(full, "boosts_unrestrict", None) or None
        channel.kicked_count = getattr(full, "kicked_count", None) or None
        channel.banned_count = getattr(full, "banned_count", None) or None
        channel.antispam = bool(getattr(full, "antispam", False))
        channel.has_scheduled = bool(getattr(full, "has_scheduled", False))
        channel.pinned_msg_id = getattr(full, "pinned_msg_id", None) or None
        channel.migrated_from_chat_id = getattr(full, "migrated_from_chat_id", None) or None
        # A boosted supergroup's own custom emoji pack; cleared when the group drops it.
        channel.emoji_pack = pack_from_sticker_set(getattr(full, "emojiset", None))
        channel.save(
            update_fields=[
                "participants_count",
                "about",
                "telegram_location",
                "is_lost",
                "is_private",
                "restriction_reason",
                "message_ttl",
                "extra_usernames",
                "linked_chat_id",
                "available_min_id",
                "slowmode_seconds",
                "admins_count",
                "online_count",
                "requests_pending",
                "theme_emoticon",
                "boosts_applied",
                "boosts_unrestrict",
                "kicked_count",
                "banned_count",
                "antispam",
                "has_scheduled",
                "pinned_msg_id",
                "migrated_from_chat_id",
                "emoji_pack",
            ]
        )
        history.record_channel_state(channel)

    @staticmethod
    def _inherit_parent_labels(parent: Channel, linked_channel: Channel) -> None:
        """Copy ``parent``'s current label periods onto its just-discovered linked chat.

        A channel and its linked discussion group (or a group and its linked
        broadcast channel) belong to the same owner, so the new row starts with
        the parent's current labels over the same periods instead of unlabelled:
        those of every group (``Channel.current_label_periods``), the primary one
        being possibly a container, whose labels no channel holds.
        Runs only on first discovery (the caller guards on the row not existing
        yet); afterwards the timeline is analyst-managed in the /manage/ channel
        editor, like any other channel. Note an in-target inherited label puts the
        linked chat into the crawl scope of subsequent runs whose --channel-types
        cover it.
        """
        for period in parent.current_label_periods:
            try:
                ChannelLabel.objects.create(
                    channel=linked_channel, label=period.label, start=period.start, end=period.end
                )
            except DatabaseError as exc:
                logger.warning("Could not copy a label to linked chat %s: %s", linked_channel, exc)
            else:
                logger.info("Linked chat %s inherited the label %s from %s", linked_channel, period.label, parent)

    @staticmethod
    def _channel_evidence_exists(seed: int | str) -> bool:
        """True when a stored Channel under ``seed`` was provably a real channel.

        ``megagroup``/``gigagroup`` are only ever copied from a Telegram *Channel*
        entity, and any crawled message proves the row was fetched as a channel — so a
        later "user account" verdict for the same seed is a recycled-handle / entity-
        cache artefact, never a genuine user. Used to refuse stamping is_user_account
        onto (and thereby dropping from crawls) a channel we already know is real.
        """
        seed_q = Q(telegram_id=seed) if isinstance(seed, int) else Q(username=seed)
        return (
            Channel.objects.filter(seed_q)
            .filter(Q(megagroup=True) | Q(gigagroup=True) | Q(message_set__isnull=False))
            .exists()
        )

    def resolve_channel_or_classify(self, seed: int | str) -> tuple["Channel | None", Any, str]:
        """Resolve a channel, running all fallbacks before deciding its status.

        Returns (channel, tg_channel, status) where status is one of:
          "ok"           — resolved successfully; channel and tg_channel are set
          "private"      — confirmed inaccessible on every resolution path
          "lost"         — unresolvable / deleted, or the stored username has been
                           recycled onto a different channel or a user account
                           (see the username fallback)
          "user_account" — seed itself resolves to a user account and no known channel
                           exists under it; tg_channel is the Telegram User (see
                           user_account_fields)

        FloodWaitError is always propagated to the caller.
        """
        try:
            try:
                channel, tg_ch = self.get_basic_channel(seed)
                if channel is not None:
                    return channel, tg_ch, "ok"
                # get_basic_channel returned (None, None) without raising → invalid ID
                return None, None, "lost"
            except (errors.rpcerrorlist.ChannelPrivateError, ValueError) as exc:
                initial_private = isinstance(exc, errors.rpcerrorlist.ChannelPrivateError)

            # ── Fallback chain ────────────────────────────────────────────────
            # ChannelPrivateError from a bare numeric lookup is ambiguous: Telegram
            # returns it for both genuinely private channels and deleted ones.
            # ValueError means Telethon lacks a cached access_hash.
            # Try access_hash then username before concluding.
            is_private = initial_private

            if isinstance(seed, int):
                db_ch = Channel.objects.filter(telegram_id=seed).only("username", "access_hash").first()

                if db_ch and db_ch.access_hash:
                    try:
                        channel, tg_ch = self.get_basic_channel(
                            InputChannel(channel_id=seed, access_hash=db_ch.access_hash)
                        )
                        if channel is not None:
                            return channel, tg_ch, "ok"
                        is_private = False
                    except errors.rpcerrorlist.ChannelPrivateError:
                        is_private = True
                    except (ValueError, errors.rpcerrorlist.ChannelInvalidError):
                        is_private = False  # stale hash — still try username

                if db_ch and db_ch.username:
                    try:
                        channel, tg_ch = self.get_basic_channel(db_ch.username)
                        if channel is not None:
                            if channel.telegram_id == seed:
                                return channel, tg_ch, "ok"
                            # Recycled handle: ``seed``'s stored username now belongs to a
                            # DIFFERENT Telegram channel. telegram_id is the real identity —
                            # usernames are reassigned freely once a channel dies, so the same
                            # handle can hop to an unrelated channel. get_basic_channel has just
                            # acquired that new owner into the DB (which is what we want), but it
                            # must NOT stand in for the channel we were resolving: returning it
                            # would graft ``seed``'s metadata, messages and citation edges onto an
                            # unrelated, never-in-target channel. Treat the original as lost and
                            # leave the new row unattributed for later analyst review.
                            logger.warning(
                                "Username '%s' (stored for channel telegram_id=%s) now resolves to a "
                                "different channel telegram_id=%s (%s); the original is treated as lost "
                                "and the new channel is left unattributed.",
                                db_ch.username,
                                seed,
                                channel.telegram_id,
                                channel,
                            )
                            return None, None, "lost"
                        is_private = False
                    except errors.rpcerrorlist.ChannelPrivateError:
                        is_private = True
                    except (ValueError, errors.rpcerrorlist.ChannelInvalidError):
                        is_private = False  # username also unresolvable → lost
                    except _UserAccountSeed:
                        # Recycled handle, USER variant: ``seed``'s stored username now
                        # belongs to a user account, not the channel we were resolving.
                        # Same reasoning as the different-channel branch above — the numeric
                        # telegram_id is the real identity and is simply lost; stamping
                        # is_user_account would graft an unrelated handle-squatter's nature
                        # onto our channel and drop it from channel-scope crawls.
                        logger.warning(
                            "Username '%s' (stored for channel telegram_id=%s) now resolves to a "
                            "user account; the original channel is treated as lost.",
                            db_ch.username,
                            seed,
                        )
                        return None, None, "lost"

            if is_private:
                return None, None, "private"
            # Reached only when nothing confirmed the channel: an initial
            # ChannelPrivateError that no fallback could re-confirm, or a
            # ValueError (Telethon had no cached access_hash) with no usable
            # access_hash/username fallback. Either way it is unresolvable →
            # "lost", not a user account. Genuine user accounts are caught by
            # the _UserAccountSeed handler below.
            return None, None, "lost"
        except _UserAccountSeed as user_seed:
            # The initial get_basic_channel(seed) saw a User entity (the username fallback
            # handles its own _UserAccountSeed above). Trust that verdict only when we hold
            # no evidence the seed was ever a real channel — otherwise the id/handle has
            # been recycled onto, or cache-confused with, a user and the real channel is
            # merely lost. Stamping is_user_account there would drop it from crawls.
            if self._channel_evidence_exists(seed):
                logger.warning(
                    "Seed %s resolved to a user account but a known channel exists under it; "
                    "treating the original as lost rather than a user account.",
                    seed,
                )
                return None, None, "lost"
            return None, user_seed.user, "user_account"

    def get_basic_channel(self, seed: int | str) -> tuple[Channel, Any] | tuple[None, None]:
        self.api_client.wait()
        try:
            telegram_channel = self.api_client.client.get_entity(seed)
        except (errors.rpcerrorlist.ChannelInvalidError, errors.rpcerrorlist.UsernameInvalidError):
            logger.info("Not available seed: %s", seed)
            return None, None
        # ChannelPrivateError propagates so resolve_channel_or_classify() can distinguish it from "not found"
        if not telegram_channel:
            return None, None
        if isinstance(telegram_channel, User):
            # Don't build a Channel row from User fields — signal to the caller instead.
            raise _UserAccountSeed(telegram_channel)
        channel = Channel.from_telegram_object(telegram_channel, force_update=True)
        if channel.is_user_account or channel.is_lost:
            # We just resolved a real Channel entity under this id, so any earlier "user
            # account" / "lost" verdict was a recycled-handle / entity-cache artefact.
            # Clear it so the row is no longer dropped from channel-scope crawls (self-heal
            # for rows mislabelled before the guards above existed).
            Channel.objects.filter(pk=channel.pk).update(is_user_account=False, is_bot=False, is_lost=False)
            channel.is_user_account = False
            channel.is_bot = False
            channel.is_lost = False
        return channel, telegram_channel

    def refresh_channel_info(
        self,
        seed: int | str,
        status_callback: Callable[[str], None] | None = None,
    ) -> str:
        """Fetch and persist channel metadata (profile picture + full details). Returns the status string."""

        def update_status(message: str) -> None:
            if status_callback:
                status_callback(message)

        channel, telegram_channel, status = self.resolve_channel_or_classify(seed)
        if status == "private":
            history.mark_unreachable(Channel.objects.filter(Q(telegram_id=seed) | Q(username=seed)), history.PRIVATE)
            update_status(f"[telegram_id={seed}] | skipped (channel is private)")
            return status
        if status == "lost":
            history.mark_unreachable(Channel.objects.filter(Q(telegram_id=seed) | Q(username=seed)), history.LOST)
            update_status(f"[telegram_id={seed}] | skipped (channel not found)")
            return status
        if status == "user_account":
            logger.info("Seed is a user account not resolvable by username: %s", seed)
            Channel.objects.filter(Q(telegram_id=seed) | Q(username=seed)).update(
                **user_account_fields(telegram_channel)
            )
            update_status(f"[telegram_id={seed}] | skipped (user account)")
            return status

        channel_label = f"[id={channel.id}] {channel}"
        update_status(f"{channel_label} | fetching profile pictures")
        self.media_handler.download_profile_picture(telegram_channel)
        update_status(f"{channel_label} | fetching channel details")
        self.set_more_channel_details(channel, telegram_channel)
        update_status(f"{channel_label} | channel info updated")
        return "ok"

    def get_channel(
        self,
        seed: int | str,
        status_callback: Callable[[str], None] | None = None,
        fix_holes: bool = False,
        update_info: bool = True,
        message_window: "tuple[datetime.date | None, datetime.date | None] | None" = None,
    ) -> int:
        """Crawl a channel and return the pre-crawl max telegram_id (0 if none existed).

        When ``update_info=False`` the channel metadata (profile picture, full details,
        and lost/private flags) is never written — only messages are fetched.

        ``message_window`` — an inclusive ``(start, end)`` pair of dates, either side
        ``None`` for open — replaces the channel's in-target periods as the range of
        messages worth storing. Used by the environment pass of ``crawl_channels`` for
        channels that hold no in-target label: only messages dated inside the window
        are stored, and the Telegram iteration itself is clipped to it (started at the
        window's first day on the first crawl, stopped past its last day) instead of
        walking the whole history and discarding most of it.

        The crawl stores every message dated on a *required* day (``_required_dates``: the
        window, else the in-target periods; every day for to_inspect) and records the days it
        has walked in full in ``Channel.history_coverage``. It walks up from the newest stored
        message (from the first required day when none is stored) and stops past the last
        required day — skipped when no required day is left above the newest stored message —
        then down through each required day up to today not covered yet —
        a period added or moved earlier, an inserted middle period, a period end moved later,
        to_inspect switched on, a wider environment window — each once, stopping at the
        interval's first day. Nothing has to flag those changes: they show as required days
        missing from the coverage. An interrupted walk records the days it finished.
        ``are_messages_crawled`` only says the channel was crawled at least once.
        """

        def update_status(message: str) -> None:
            if status_callback:
                status_callback(message)

        channel, telegram_channel, status = self.resolve_channel_or_classify(seed)
        if status == "private":
            if update_info:
                history.mark_unreachable(
                    Channel.objects.filter(Q(telegram_id=seed) | Q(username=seed)), history.PRIVATE
                )
            else:
                logger.warning("Channel %s is private; skipping message fetch", seed)
            update_status(f"[telegram_id={seed}] | skipped (channel is private)")
            return 0
        if status == "lost":
            if update_info:
                history.mark_unreachable(Channel.objects.filter(Q(telegram_id=seed) | Q(username=seed)), history.LOST)
            else:
                logger.warning("Channel %s not found; skipping message fetch", seed)
            update_status(f"[telegram_id={seed}] | skipped (channel not found)")
            return 0
        if status == "user_account":
            logger.info("Seed is a user account not resolvable by username: %s", seed)
            if update_info:
                Channel.objects.filter(Q(telegram_id=seed) | Q(username=seed)).update(
                    **user_account_fields(telegram_channel)
                )
            update_status(f"[telegram_id={seed}] | skipped (user account)")
            return 0

        channel_label = f"[id={channel.id}] {channel}"
        profile_picture_count = 0
        if update_info:
            update_status(f"{channel_label} | fetching profile pictures")
            profile_picture_count = self.media_handler.download_profile_picture(telegram_channel)
            update_status(f"{channel_label} | fetching channel details")
            self.set_more_channel_details(channel, telegram_channel)
        image_count = 0

        window_start = window_end = None
        if message_window is not None:
            window_start, window_end = message_window
            # _skip_out_of_target reads the cached intervals, so seeding the cache with the
            # window makes get_message (and the hole fixer's calls to it) store exactly the
            # messages dated inside it — the same day-bucketing as an in-target period.
            channel._in_target_intervals_cache = [(window_start, window_end)]

        required = self._required_dates(channel, message_window)
        required_end = required[-1][1] if required else None
        today = timezone.localdate()
        horizon = coverage.intersect(required, [(None, today)])  # the required days that can hold messages yet
        covered = coverage.from_json(channel.history_coverage)
        newest = self._stored_edge(channel, newest=True)
        last_known_id = newest[0] if newest else 0
        message_count = 0
        walk: _HistoryWalk | None = None
        try:
            # ── Up: every message newer than the newest stored one ──────────────────────
            recent_kwargs: dict[str, Any] = {}
            walk_from: datetime.date | None = None
            claim = True
            if newest is None:
                # Nothing stored yet: start at the first required day (offset_date is exclusive)
                # instead of at the channel's birth; an open start walks from the first message.
                walk_up = bool(horizon)
                walk_from = horizon[0][0] if horizon else None
                if walk_from is not None:
                    recent_kwargs["offset_date"] = _day_start(walk_from) - datetime.timedelta(seconds=1)
            elif newest[1] is None:
                walk_up, claim = bool(horizon), False  # an undated row (never from Telegram): claim nothing
            else:
                newest_day = newest[1]
                # Only messages dated on or after newest_day lie above the newest stored id: when
                # no required day is left there, the walk could not store anything.
                walk_up = bool(coverage.intersect(horizon, [(newest_day, None)]))
                # The walk visits every id above the newest stored one, and ids grow with the
                # publication date: every message dated after newest_day is visited. Messages of
                # newest_day itself with smaller ids were visited by an earlier walk only if that
                # day is covered already — not when it was outside the required days back then, or
                # the message came from a walk that broke off inside that day — so the day is
                # claimed only then. Otherwise it stays missing and the downward pass re-walks it,
                # a cheap one-day walk, instead of hiding its earlier messages for good.
                walk_from = newest_day if coverage.covers(covered, newest_day) else newest_day + _DAY

            if walk_up:
                update_status(f"{channel_label} | downloading recent messages")
                walk = _HistoryWalk(descending=False, start=walk_from) if claim else None
                past_required_end = False
                batch_count = 0
                for telegram_message in self.api_client.client.iter_messages(
                    telegram_channel,
                    min_id=last_known_id,
                    wait_time=self.api_client.wait_time,
                    reverse=True,
                    **recent_kwargs,
                ):
                    if required_end is not None and _dated_after(telegram_message, required_end):
                        past_required_end = True
                        break  # ascending order: everything from here on is past the last required day
                    if walk is not None:
                        walk.reached(telegram_message)
                    stored, imgs = self.get_message(channel, telegram_message)
                    image_count += imgs
                    if stored:
                        batch_count += 1
                    update_status(f"{channel_label} | messages processed: {message_count + batch_count}")
                message_count += batch_count
                if claim:
                    # Today is claimed although it is not over: anything posted later lies above the
                    # newest stored id, and this upward walk runs while a required day remains there.
                    walked_to = required_end if past_required_end else today
                    covered = self._extend_coverage(channel, covered, [(walk_from, walked_to)], horizon)
                walk = None

            # ── Down: each required day up to today that no walk has covered yet ──────────
            for start, end in reversed(coverage.subtract(horizon, covered)):
                walk_kwargs: dict[str, Any] = {}
                oldest = self._stored_edge(channel, newest=False)
                if (
                    oldest is not None
                    and oldest[1] is not None
                    and end is not None
                    and end < oldest[1]
                    and not coverage.subtract([(end + _DAY, oldest[1] - _DAY)], covered)
                ):
                    # Right below the oldest stored message (the days in between are covered):
                    # continue from its id, the walk an older history has always needed.
                    walk_kwargs["max_id"] = oldest[0]
                elif end is not None and end < today:
                    walk_kwargs["offset_date"] = _day_start(end + _DAY)  # exclusive: from the end of ``end``
                update_status(f"{channel_label} | downloading history {start or '…'} → {end or '…'}")
                walk = _HistoryWalk(descending=True, start=start, end=end)
                batch_count = 0
                for telegram_message in self.api_client.client.iter_messages(
                    telegram_channel, wait_time=self.api_client.wait_time, **walk_kwargs
                ):
                    if start is not None and _dated_before(telegram_message, start):
                        break  # descending order: everything from here on predates the interval
                    walk.reached(telegram_message)
                    stored, imgs = self.get_message(channel, telegram_message)
                    image_count += imgs
                    if stored:
                        batch_count += 1
                    update_status(f"{channel_label} | messages processed: {message_count + batch_count}")
                message_count += batch_count
                covered = self._extend_coverage(channel, covered, [(start, end)], horizon)
                walk = None
        except BaseException:
            # Interrupted (flood wait, lost connection, "database is locked", Ctrl-C): keep the days
            # the walk in flight finished, so the next crawl resumes there instead of re-walking them.
            if walk is not None:
                try:
                    self._extend_coverage(channel, covered, walk.fully_walked(), required)
                except Exception:  # noqa: BLE001 - never mask the error that interrupted the walk
                    logger.warning("Could not record the history walked for %s before the interruption", channel)
            raise

        if fix_holes:
            update_status(f"{channel_label} | checking for message holes")
            hole_message_count, hole_image_count = fix_message_holes(
                channel,
                telegram_channel,
                self.api_client,
                self.get_message,
                update_status,
                channel_label,
                message_count,
                intervals=[(window_start, window_end)] if message_window is not None else None,
            )
            message_count += hole_message_count
            image_count += hole_image_count

        self._resolve_pending_forwards(status_callback)
        self.resolve_custom_emoji(status_callback)
        channel.are_messages_crawled = True
        channel.is_lost = False
        channel.is_private = False
        # Only the fields set here: history_coverage is written by _extend_coverage alone, and a
        # whole-row save of this instance (loaded when the crawl began) would also undo edits made
        # meanwhile — in the backoffice, or a purge trimming the coverage.
        channel.save(update_fields=["are_messages_crawled", "is_lost", "is_private", "_updated"])
        history.record_reachable(channel)
        completion_parts = [f"{message_count} new messages", f"{image_count} downloaded images"]
        if profile_picture_count:
            completion_parts.append(f"{profile_picture_count} profile pictures")
        update_status(f"{channel_label} | completed ({', '.join(completion_parts)})")
        return last_known_id

    def _required_dates(
        self,
        channel: Channel,
        message_window: "tuple[datetime.date | None, datetime.date | None] | None",
    ) -> list[coverage.Interval]:
        """The local dates whose messages the crawl must store, as normalised intervals (``None`` = open).

        Every day for a to_inspect channel; an environment crawl's ``message_window``; else
        the channel's in-target periods — empty when it holds none (nothing would be stored).
        The same days ``_skip_out_of_target`` lets through.
        """
        if channel.to_inspect:
            return [(None, None)]
        if message_window is not None:
            return coverage.normalize([message_window])
        return coverage.normalize(self._in_target_intervals(channel))

    @staticmethod
    def _stored_edge(channel: Channel, newest: bool) -> "tuple[int, datetime.date | None] | None":
        """``(telegram_id, local date)`` of the channel's newest (or oldest) stored message; None when none is."""
        row = (
            channel.message_set.order_by("-telegram_id" if newest else "telegram_id")
            .values_list("telegram_id", "date")
            .first()
        )
        if row is None:
            return None
        return row[0], timezone.localdate(row[1]) if row[1] is not None else None

    @staticmethod
    def _extend_coverage(
        channel: Channel,
        covered: list[coverage.Interval],
        walked: list[coverage.Interval],
        required: list[coverage.Interval],
    ) -> list[coverage.Interval]:
        """Record that the ``walked`` required days now hold every message; return the crawl's updated coverage.

        Merged into the value stored *now* rather than the one read when the crawl began, so a
        purge that trimmed the coverage meanwhile (``purge_out_of_target_messages``) keeps its trim.
        """
        added = coverage.intersect(walked, required)
        if not added:
            return covered
        stored = Channel.objects.filter(pk=channel.pk).values_list("history_coverage", flat=True).first()
        channel.history_coverage = coverage.to_json(coverage.union(coverage.from_json(stored), added))
        Channel.objects.filter(pk=channel.pk).update(history_coverage=channel.history_coverage)
        return coverage.union(covered, added)

    @staticmethod
    def _in_target_intervals(channel: Channel) -> list[tuple[Any, Any]]:
        """The channel's in-target (start, end) periods, cached on the instance for one crawl."""
        intervals = getattr(channel, "_in_target_intervals_cache", None)
        if intervals is None:
            intervals = list(channel.in_target_periods.values_list("start", "end"))
            channel._in_target_intervals_cache = intervals
        return intervals

    def _skip_out_of_target(self, channel: Channel, telegram_message: Any) -> bool:
        """True if the message must NOT be stored: dated outside the channel's in-target periods.

        ``to_inspect`` channels store everything; messages with no date are kept (can't classify).
        """
        if channel.to_inspect or not telegram_message.date:
            return False
        # localdate(): bucket the UTC timestamp into the same TIME_ZONE calendar day the
        # analysis chokepoint uses (channel_cutoff_q's __date lookup), so the crawler never
        # refuses a boundary message the graph pipeline would count.
        d = timezone.localdate(telegram_message.date)
        return not any((s is None or s <= d) and (e is None or e >= d) for s, e in self._in_target_intervals(channel))

    def _in_target_period_q(self, channel: Channel) -> Q | None:
        """Q over Message restricting to the channel's in-target periods (None = no restriction)."""
        if channel.to_inspect:
            return None
        intervals = self._in_target_intervals(channel)
        # A fully-open (None, None) period covers every date: no restriction. Folding its empty
        # Q() into the OR-chain below would be absorbed (Q() | Q(range) == Q(range)) and restrict
        # the channel to its *other* periods — mirrors Channel._get_activity_bounds.
        if not intervals or any(start is None and end is None for start, end in intervals):
            return None
        q = Q()
        for start, end in intervals:
            sub = Q()
            if start is not None:
                sub &= Q(date__date__gte=start)
            if end is not None:
                sub &= Q(date__date__lte=end)
            q |= sub
        return q

    @staticmethod
    def _post_origin(channel: Channel, telegram_message: Any) -> tuple[int, int]:
        """The Telegram ``(channel id, post id)`` of the post a message is or shares.

        ``webapp.models.tag_models.message_origin`` read straight from the forward
        header, so it is known before the source channel is resolved.
        """
        fwd = telegram_message.fwd_from
        source = getattr(getattr(fwd, "from_id", None), "channel_id", None) if fwd else None
        post = getattr(fwd, "channel_post", None) if fwd else None
        if isinstance(source, int) and isinstance(post, int):
            return source, post
        return channel.telegram_id, telegram_message.id

    @staticmethod
    def _message_fields(telegram_message: Any) -> dict[str, Any]:
        """Every ``Message`` field derivable from *telegram_message* alone — no network, no lookups.

        The Telegram properties plus the forward header, media type, web preview, reply link,
        reply count and fact-check. Fields a message lacks are left out (so a re-fetch keeps
        what the stored row already holds), as get_message always did.
        """
        fields: dict[str, Any] = {
            field: getattr(telegram_message, field)
            for field in Message.TELEGRAM_OBJECT_PROPERTIES
            if hasattr(telegram_message, field)
        }
        fwd = telegram_message.fwd_from
        if fwd:
            fields["fwd_from_channel_post"] = getattr(fwd, "channel_post", None)
            fields["fwd_from_from_name"] = getattr(fwd, "from_name", None) or ""
            fields["fwd_from_date"] = getattr(fwd, "date", None)
        media = telegram_message.media
        if media:
            media_type = detect_media_type(telegram_message)
            if media_type != "none":
                fields["media_type"] = media_type
            if hasattr(media, "webpage"):
                # Sliced to the model's max_length: preview URLs with tracking params can
                # exceed it, and PostgreSQL raises DataError instead of truncating.
                # ``or ""``: a WebPagePending carries ``url=None`` (Telegram hasn't fetched the
                # preview yet); slicing / saving None crashed the whole channel.
                fields["webpage_url"] = (getattr(media.webpage, "url", None) or "")[:2048]
                fields["webpage_type"] = getattr(media.webpage, "type", None) or ""
        fields["link_urls"] = _link_urls(telegram_message)
        fields["replies"] = getattr(getattr(telegram_message, "replies", None), "replies", None)
        fields["reply_to_msg_id"] = getattr(getattr(telegram_message, "reply_to", None), "reply_to_msg_id", None)
        fields["reply_to_peer_id"] = _reply_peer_id(telegram_message)
        factcheck = _factcheck_data(telegram_message)
        if factcheck is not None:
            fields["factcheck"] = factcheck
        return fields

    @staticmethod
    def _named_references(message: Message, telegram_message: Any) -> list[str]:
        """What a message names — t.me links, link entities, @handles — before any lookup.

        get_message's first save records them as ``missing_references`` and the resolver then
        rewrites the field with what is really still unresolved, so a lookup that dies half-way
        (a dropped connection, "database is locked") leaves every reference to the
        ``--retry-references`` pass instead of losing them. Same extraction as
        ``ReferenceResolver.resolve_message_references`` (``message_references``).
        """
        return sorted(message_references(message.message, telegram_message.entities))

    def get_message(self, channel: Channel, telegram_message: Any) -> tuple[bool, int]:
        """Store *telegram_message* and return ``(stored, downloaded_images)``.

        The row is written once with every field the Telegram object carries — forward header,
        forward source (or the pending lookup), media type, web preview, reply link, fact-check,
        and the named references — before any step that can fail on the network: reference
        lookups and media downloads (a FloodWaitError from GetFileRequest, a dropped connection,
        a download error, "database is locked"). The crawl resumes from the newest stored id, so
        a row left half-filled by such a failure was never revisited: without its forward header
        it passed for an original post (``network.near_copies.original_text_q``) and lost its
        forward identity for coordination, diffusion lag and tags. The downloads are deliberately
        not wrapped in one transaction — SQLite would hold its write lock for the whole download.

        A post already stored that comes back with another text (a walk over days already held)
        is an edit: both texts are recorded as versions (``crawler.history``) before the row takes
        the new one. When the new text is a notice Telegram serves in place of the post — a
        restricted channel — the stored row is left as it is and nothing is stored.
        """
        if isinstance(telegram_message, MessageService):
            return False, 0
        if self._skip_out_of_target(channel, telegram_message):
            return False, 0
        fields = self._message_fields(telegram_message)
        fwd_from_id = getattr(telegram_message.fwd_from, "from_id", None) if telegram_message.fwd_from else None
        if fwd_from_id and hasattr(fwd_from_id, "channel_id"):
            existing = Channel.objects.filter(telegram_id=fwd_from_id.channel_id).first()
            if existing:
                # Also clears a stale pending_forward_telegram_id from a previous partial run.
                fields["forwarded_from"] = existing
                fields["pending_forward_telegram_id"] = None
            else:
                # Defer the get_entity() call to _resolve_pending_forwards() so that a channel
                # with many novel forwards doesn't burst the API mid-iteration; stored with the
                # row so a crash doesn't lose the pending lookup.
                fields["pending_forward_telegram_id"] = fwd_from_id.channel_id

        message = Message.objects.filter(channel=channel, telegram_id=telegram_message.id).first()
        stored = message is not None
        if message is None:
            message = Message(channel=channel, telegram_id=telegram_message.id)
        elif message.date is not None and (telegram_message.message or "") != message.message:
            # A post stored from Telegram comes back with another text (a walk over days already
            # held). A notice standing in for the text must not replace it; an edit is recorded
            # before the row takes the new text.
            reasons = history.restriction_texts(channel, telegram_message)
            if history.is_restriction_stub(telegram_message.message or "", reasons):
                return False, 0
            known_text = message.versions.order_by("-seen_at", "-id").values_list("text", flat=True).first()
            change = history.text_change(
                telegram_message,
                message_pk=message.pk,
                stored_text=message.message,
                stored_link_urls=message.link_urls,
                stored_at=message._created,
                known_text=known_text,
                link_urls=fields["link_urls"],
                reasons=reasons,
            )
            if change is not None:
                history.record_text_versions(
                    [change], with_versions=() if known_text is None else (message.pk,), channel=channel
                )
        if stored:
            # The row takes the counts of now: the ones it held are kept if they are its first, and the new
            # ones are dated as a refresh dates them.
            history.keep_first_counts(
                message.pk,
                posted_at=message.date,
                read_at=message.last_seen_alive,
                views=message.views,
                forwards=message.forwards,
                reactions=message.total_reactions,
            )
            fields["stats_refreshed_at"] = timezone.now()
        for field, value in fields.items():
            setattr(message, field, value)
        message.missing_references = "|".join(self._named_references(message, telegram_message))
        message.save()

        _save_reactions(message.pk, telegram_message)
        _save_poll(message.pk, telegram_message)
        save_message_custom_emoji(message.pk, telegram_message)
        # A share of a tagged post — or a tagged share's original — takes the post's tags now.
        link_stored_message(message.pk, self._post_origin(channel, telegram_message))

        unresolved = "|".join(self.reference_resolver.resolve_message_references(message, telegram_message) or ())
        if unresolved != message.missing_references:
            message.missing_references = unresolved
            message.save(update_fields=["missing_references"])

        downloaded_images = 0
        if telegram_message.media:
            downloaded_images += self.media_handler.download_message_picture(telegram_message)
            self.media_handler.download_message_video(telegram_message)
            self.media_handler.download_message_audio(telegram_message)
            self.media_handler.download_message_sticker(telegram_message)
            self.media_handler.download_message_other_media(telegram_message)
        return True, downloaded_images

    def _resolve_pending_forwards(self, status_callback: Callable[[str], None] | None = None) -> None:
        """Resolve forwarded-channel entity lookups deferred during get_message().

        Reads all messages with pending_forward_telegram_id set (persisted to DB by
        get_message() so that a hard crash does not lose the work).  Resolves each
        unique channel with a full api_client.wait() between calls.  On FloodWaitError
        the loop stops early; unresolved rows keep pending_forward_telegram_id set and
        are retried automatically on the next get_channel() call — except the ids
        ``_UNRESOLVABLE_THIS_RUN`` has given up on, which are skipped until the next run.
        """
        pending_ids = [
            channel_id
            for channel_id in Message.objects.filter(pending_forward_telegram_id__isnull=False)
            .values_list("pending_forward_telegram_id", flat=True)
            .distinct()
            if channel_id not in _UNRESOLVABLE_THIS_RUN
        ]
        if not pending_ids:
            return
        total = len(pending_ids)
        for index, channel_id in enumerate(pending_ids, 1):
            if status_callback:
                status_callback(f"resolving forwarded channels … {index}/{total}")
            self.api_client.wait()
            try:
                # PeerChannel hints the entity type so Telethon's session cache does not
                # mis-resolve the raw int as a PeerUser when the channel is unknown to us.
                telegram_channel = self.api_client.client.get_entity(PeerChannel(channel_id))
                resolved = Channel.from_telegram_object(telegram_channel, force_update=True)
                Message.objects.filter(pending_forward_telegram_id=channel_id).update(
                    forwarded_from=resolved,
                    pending_forward_telegram_id=None,
                )
            except waits.FLOOD_WAITS:
                logger.warning("Flood wait during forwarded-channel resolution; %d entries skipped", total - index + 1)
                if not settings.IGNORE_FLOODWAIT:
                    with waits.flood_wait():
                        sleep(settings.TELEGRAM_FLOODWAIT_SLEEP_SECONDS)
                break
            except errors.rpcerrorlist.ChannelPrivateError:
                Message.objects.filter(pending_forward_telegram_id=channel_id).update(
                    forwarded_from_private=channel_id,
                    pending_forward_telegram_id=None,
                )
            except (AttributeError, ValueError, errors.rpcerrorlist.ChannelInvalidError) as e:
                # ChannelInvalidError is the RPC-side twin of Telethon's "could not find the
                # input entity" ValueError: we hold no access hash for the id, so Telegram
                # refuses to address it. Permanent, not transient — resolve_channel_or_classify()
                # pairs the two exceptions the same way.
                logger.warning("Could not resolve forwarded channel %s (%s); treating as private", channel_id, e)
                Message.objects.filter(pending_forward_telegram_id=channel_id).update(
                    forwarded_from_private=channel_id,
                    pending_forward_telegram_id=None,
                )
            except Exception as e:  # noqa: BLE001 - one unresolvable id must not abort the whole crawl
                # Other RPC errors (PeerIdInvalidError, transient ServerError, …) used to
                # propagate and kill the run. Log and leave the row pending so it is retried
                # on the next crawl — but not again in this one: _resolve_pending_forwards
                # runs after every channel, so an id that keeps failing would otherwise cost
                # an API call, a rate-limit wait and a traceback per crawled channel.
                # ``exc_info=True`` surfaces the traceback so the operator can tell a real
                # programming bug from a benign Telegram RPC error.
                _UNRESOLVABLE_THIS_RUN.add(channel_id)
                logger.warning(
                    "Unexpected error resolving forwarded channel %s (%s); leaving pending for retry",
                    channel_id,
                    e,
                    exc_info=True,
                )

    def resolve_custom_emoji(self, status_callback: Callable[[str], None] | None = None) -> tuple[int, int]:
        """Resolve the custom emoji stored messages named, and their packs (``crawler.custom_emoji``).

        Files are downloaded when this crawler's media handler downloads stickers. Returns
        ``(emoji resolved, files downloaded)``; Telegram errors leave the rest pending.
        """
        return resolve_custom_emoji(self.api_client, self.media_handler, status_callback)

    def refresh_message_stats(
        self,
        channel: Channel,
        telegram_channel: Any,
        limit: int | None = None,
        min_date: datetime.date | None = None,
        max_date: datetime.date | None = None,
        max_telegram_id: int | None = None,
        status_callback: Callable[[str], None] | None = None,
    ) -> int:
        """Re-fetch messages and update views/forwards/pinned in place.

        Reactions are replaced with the current ones (kept where Telegram serves a restriction notice
        in place of the post), and a message whose text is still the
        stored one gets its custom-emoji spans (back)filled — older crawls did not record them.
        A message served with another text than the last one known gets it recorded as a version
        (``crawler.history``; the stored text stays), and a message found missing is dated
        (``lost_at``, cleared if it comes back).
        ``limit`` restricts to the N most recent messages **within the date window**.
        ``min_date`` / ``max_date`` define the inclusive date window, in local days; iteration stops
        as soon as a message older than ``min_date`` is found.
        ``max_telegram_id``, when set, excludes messages freshly stored in the same run.
        ``_updated`` is explicitly stamped because QuerySet.update() bypasses auto_now.
        """

        def update_status(message: str) -> None:
            if status_callback:
                status_callback(message)

        Channel.objects.filter(pk=channel.pk).update(is_lost=False, is_private=False)
        history.record_reachable(channel)
        now = timezone.now()
        from_cutoff: datetime.datetime | None = _day_start(min_date) if min_date is not None else None
        to_cutoff: datetime.datetime | None = _day_start(max_date + _DAY) if max_date is not None else None
        # Compute iter_max_id: the most restrictive upper bound across pre-crawl max and max_date.
        # Telethon's max_id is exclusive (fetches id < max_id), so add 1 to each candidate.
        id_bounds: list[int] = []
        if max_telegram_id is not None and max_telegram_id > 0:
            id_bounds.append(max_telegram_id + 1)
        if to_cutoff is not None:
            to_max = Message.objects.filter(channel=channel, date__lt=to_cutoff).aggregate(Max("telegram_id"))[
                "telegram_id__max"
            ]
            if to_max is None:
                return 0  # no stored messages before to_cutoff
            id_bounds.append(to_max + 1)
        iter_max_id = min(id_bounds) if id_bounds else 0
        _total_qs = Message.objects.filter(channel=channel)
        if from_cutoff is not None:
            _total_qs = _total_qs.filter(date__gte=from_cutoff)
        if to_cutoff is not None:
            _total_qs = _total_qs.filter(date__lt=to_cutoff)
        if iter_max_id > 0:
            _total_qs = _total_qs.filter(telegram_id__lt=iter_max_id)
        period_q = self._in_target_period_q(channel)
        if period_q is not None:
            _total_qs = _total_qs.filter(period_q)
        db_ids_initial = set(_total_qs.values_list("telegram_id", flat=True))
        total_in_db = len(db_ids_initial)
        processed = 0
        updated = 0
        service_cleaned = 0
        newly_lost_inline = 0
        visited_ids: set[int] = set()
        limit_hit = False
        # The posts served with a text that is not the last one known, recorded once the pass is
        # over: one text standing in for many posts is a notice from Telegram, not that many edits.
        known_texts = history.latest_version_texts(Message.objects.filter(channel=channel))
        # The posts whose first counts are kept already: one query for the channel instead of one a post.
        with_first_counts = set(
            MessageFirstCounts.objects.filter(message__channel=channel).values_list("message_id", flat=True)
        )
        channel_reasons = history.restriction_texts(telegram_channel)
        text_changes: list[history.TextChange] = []
        try:
            for telegram_message in self.api_client.client.iter_messages(
                telegram_channel,
                limit=None,
                wait_time=self.api_client.wait_time,
                max_id=iter_max_id,
            ):
                if (
                    from_cutoff is not None
                    and telegram_message.date is not None
                    and telegram_message.date < from_cutoff
                ):
                    break
                if to_cutoff is not None and telegram_message.date is not None and telegram_message.date >= to_cutoff:
                    continue
                if self._skip_out_of_target(channel, telegram_message):
                    continue
                if isinstance(telegram_message, MessageService):
                    deleted, _ = Message.objects.filter(channel=channel, telegram_id=telegram_message.id).delete()
                    if deleted:
                        service_cleaned += 1
                        total_in_db -= 1
                        visited_ids.add(telegram_message.id)
                    continue
                processed += 1
                if limit is not None and processed > limit:
                    limit_hit = True
                    break
                update_kwargs = _build_msg_update_kwargs(telegram_message, now)
                msg_row = (
                    Message.objects.filter(channel=channel, telegram_id=telegram_message.id)
                    .values(
                        "pk",
                        "replies_unavailable",
                        "is_lost",
                        "views",
                        "forwards",
                        "replies",
                        "message",
                        "link_urls",
                        "_created",
                        "date",
                        "stats_refreshed_at",
                        "total_reactions",
                    )
                    .first()
                )
                if msg_row is not None:
                    msg_pk = msg_row["pk"]
                    # Tombstone detection: when a channel admin deletes a post Telegram
                    # sometimes still returns a Message object for that id but stripped
                    # of content. Treat that as a lost-state event — mark is_lost=True
                    # and KEEP the previously-stored text and stats intact, rather than
                    # overwriting them with the empty stub.
                    is_tombstone = not (telegram_message.message or "") and not getattr(telegram_message, "media", None)
                    if is_tombstone:
                        if not msg_row["is_lost"]:
                            Message.objects.filter(pk=msg_pk).update(is_lost=True, lost_at=now)
                            newly_lost_inline += 1
                        visited_ids.add(telegram_message.id)
                        continue
                    if msg_row["replies_unavailable"]:
                        update_kwargs.pop("replies", None)
                    text_now = telegram_message.message or ""
                    message_reasons = channel_reasons | history.restriction_texts(telegram_message)
                    # A notice standing in for the stored text says nothing of the post: what it leaves out
                    # (the pin, the edit date, the fact-check, the reactions) was not taken back. A post whose
                    # own text reads like a notice is not one: it is refreshed like any other.
                    notice = text_now != (msg_row["message"] or "") and history.is_restriction_stub(
                        text_now, message_reasons
                    )
                    if notice:
                        for field in NOTICE_SILENT_FIELDS:
                            update_kwargs.pop(field, None)
                    if msg_row["is_lost"]:
                        update_kwargs["is_lost"] = False
                        update_kwargs["lost_at"] = None
                    # Monotonic stats guard: restricted-channel responses sometimes
                    # return zero counters even when the post is still up. Refuse to
                    # downgrade views/forwards/replies — keep the last-known-good
                    # values when Telegram reports something lower.
                    for stat in ("views", "forwards", "replies"):
                        new_val = update_kwargs.get(stat)
                        if new_val is None:
                            continue
                        old_val = msg_row.get(stat)
                        if old_val is not None and new_val < old_val:
                            update_kwargs.pop(stat)
                    if msg_pk not in with_first_counts:
                        history.keep_first_counts(
                            msg_pk,
                            posted_at=msg_row["date"],
                            read_at=msg_row["stats_refreshed_at"] or msg_row["_created"],
                            views=msg_row["views"],
                            forwards=msg_row["forwards"],
                            reactions=msg_row["total_reactions"],
                        )
                    Message.objects.filter(pk=msg_pk).update(**update_kwargs)
                    updated += 1
                    visited_ids.add(telegram_message.id)
                    if not notice or _carries_reactions(telegram_message):
                        _save_reactions(msg_pk, telegram_message)
                    _save_poll(msg_pk, telegram_message)
                    # Custom emoji spans are offsets into the text, so they are (back)filled only while
                    # Telegram still serves the text stored at first crawl — never from a stub. The link
                    # URLs follow the same rule: a ban stub carries no links, or the wrong ones.
                    if text_now == msg_row["message"]:
                        save_message_custom_emoji(msg_pk, telegram_message)
                        link_urls = _link_urls(telegram_message)
                        if link_urls != msg_row["link_urls"]:
                            Message.objects.filter(pk=msg_pk).update(link_urls=link_urls)
                    if text_now != known_texts.get(msg_pk, msg_row["message"]):
                        change = history.text_change(
                            telegram_message,
                            message_pk=msg_pk,
                            stored_text=msg_row["message"],
                            stored_link_urls=msg_row["link_urls"],
                            stored_at=msg_row["_created"],
                            known_text=known_texts.get(msg_pk),
                            link_urls=_link_urls(telegram_message),
                            reasons=message_reasons,
                        )
                        if change is not None:
                            text_changes.append(change)
                update_status(f"refreshing message stats … {updated}/{total_in_db}")
        except BaseException:
            try:
                history.record_text_versions(text_changes, known_texts, now, channel)
            except Exception:  # noqa: BLE001 - never mask the error that interrupted the refresh
                logger.warning("Could not record the edited texts seen in %s before the interruption", channel)
            raise
        history.record_text_versions(text_changes, known_texts, now, channel)
        newly_lost = 0
        if not limit_hit:
            missing_ids = db_ids_initial - visited_ids
            # In batches: a wiped channel can miss more posts than SQLite takes variables in one query.
            for batch in batched(sorted(missing_ids), LOST_BATCH_SIZE):
                newly_lost += Message.objects.filter(channel=channel, telegram_id__in=batch, is_lost=False).update(
                    is_lost=True, lost_at=now
                )
        notes: list[str] = []
        if service_cleaned:
            notes.append(f"{service_cleaned} service msg cleaned up")
        total_lost = newly_lost + newly_lost_inline
        if total_lost:
            notes.append(f"{total_lost} marked lost")
        suffix = f" ({', '.join(notes)})" if notes else ""
        update_status(f"refreshing message stats … {updated}/{total_in_db}{suffix}")
        return updated

    def retry_lost_messages(
        self,
        channel: Channel,
        telegram_channel: Any,
        status_callback: Callable[[str], None] | None = None,
    ) -> tuple[int, int]:
        """Re-fetch rows currently marked is_lost=True for *channel*.

        For each batch of up to 100 telegram_ids, calls client.get_messages.
        This is a pure existence probe: when Telegram returns a real message
        body, the local row's ``is_lost`` flag is cleared and nothing else
        is touched. The originally-captured text, views, forwards, reactions,
        media metadata, etc. stay exactly as they were — this prevents the
        Telegram-side restriction stub (e.g. "This channel can't be displayed
        because it violated Telegram's Terms of Service") from overwriting the
        real content we captured at first crawl.

        Returns (recovered, still_lost). MessageService rows are cleaned up
        like in refresh_message_stats.
        """

        def update_status(message: str) -> None:
            if status_callback:
                status_callback(message)

        lost_rows = list(Message.objects.filter(channel=channel, is_lost=True).values_list("pk", "telegram_id"))
        total = len(lost_rows)
        if total == 0:
            return 0, 0
        recovered = 0
        still_lost = 0
        now = timezone.now()
        BATCH = 100
        for i in range(0, total, BATCH):
            batch = lost_rows[i : i + BATCH]
            batch_pk_by_tid = {tid: pk for pk, tid in batch}
            batch_tids = [tid for _, tid in batch]
            self.api_client.wait()
            tg_messages = self.api_client.client.get_messages(telegram_channel, ids=batch_tids)
            for tg_msg in tg_messages:
                if tg_msg is None:
                    still_lost += 1
                    continue
                if isinstance(tg_msg, MessageService):
                    Message.objects.filter(channel=channel, telegram_id=tg_msg.id).delete()
                    recovered += 1
                    continue
                # Telegram occasionally returns a Message object stripped of all
                # content as a tombstone for a deleted post. Treat that as still
                # lost — the row stays is_lost=True and untouched.
                if not (tg_msg.message or "") and not getattr(tg_msg, "media", None):
                    still_lost += 1
                    continue
                msg_pk = batch_pk_by_tid.get(tg_msg.id)
                if msg_pk is None:
                    continue
                # Pure recovery probe: clear is_lost only — never overwrite
                # the stored text/stats/reactions. The bumped _updated marks
                # that the probe ran successfully.
                Message.objects.filter(pk=msg_pk).update(is_lost=False, lost_at=None, _updated=now)
                recovered += 1
            update_status(f"retrying lost messages … {recovered + still_lost}/{total}")
        return recovered, still_lost

    def get_recommended_channels(self, channel: Channel) -> tuple[int, int]:
        """Fetch Telegram-recommended channels for *channel*. Returns (total_found, new_to_db)."""
        if not channel.access_hash:
            return 0, 0
        # GetChannelRecommendationsRequest only accepts broadcast channels; groups
        # and user accounts trigger an "Invalid channel object" RPC error.
        if channel.is_user_account or channel.megagroup or channel.gigagroup:
            return 0, 0
        self.api_client.wait()
        try:
            result = self.api_client.client(
                GetChannelRecommendationsRequest(
                    channel=InputChannel(channel_id=channel.telegram_id, access_hash=channel.access_hash)
                )
            )
        except waits.FLOOD_WAITS:
            raise
        except errors.RPCError as e:
            logger.warning("get_recommended_channels failed for channel_id=%s: %s", channel.telegram_id, e)
            return 0, 0
        total = 0
        new = 0
        similar_ids: list[int] = []
        for chat in result.chats:
            if not hasattr(chat, "id"):
                continue
            total += 1
            similar_ids.append(chat.id)
            if not Channel.objects.filter(telegram_id=chat.id).exists():
                Channel.from_telegram_object(chat, force_update=True)
                new += 1
        # A slice carries Telegram's own count: the account is shown only the head of the list.
        listed = getattr(result, "count", None)
        history.record_similar_channels(channel, similar_ids, listed if isinstance(listed, int) else None)
        return total, new

    def search_channel(self, q: str, limit: int = 1000) -> tuple[int, int]:
        """Search for channels matching q. Returns (total_found, new_to_db)."""
        self.api_client.wait()
        results_count = 0
        new_count = 0
        result = self.api_client.client(functions.contacts.SearchRequest(q=q, limit=limit))
        for channel in result.chats:
            if hasattr(channel, "id"):
                results_count += 1
                if not Channel.objects.filter(telegram_id=channel.id).exists():
                    Channel.from_telegram_object(channel, force_update=True)
                    new_count += 1
        return results_count, new_count

    def fetch_channel_replies(
        self,
        channel: Channel,
        min_telegram_id: int | None = None,
        max_telegram_id: int | None = None,
        only_unfetched: bool = False,
        new_above: int | None = None,
        status_callback: Callable[[str], None] | None = None,
        checkpoint: Callable[[], None] | None = None,
    ) -> int:
        """Fetch and upsert reply messages for posts in *channel* with replies > 0, the newest first.

        ``min_telegram_id`` / ``max_telegram_id`` restrict which parent messages are processed;
        ``only_unfetched`` keeps to the posts never asked (``replies_fetched``): those above ``new_above``
        (the newest post stored before the run), whatever their date, and of the older ones those a page
        reads, alive and inside the channel's in-target periods. A post Telegram refuses (a 4xx answer) counts
        as asked, as a post without a thread does; a refresh asks again. ``REPLIES_MAX_FAILURES_IN_A_ROW``
        refusals one after the other end the channel's pass. ``checkpoint`` runs before each post (a pause).
        Replies live in the linked discussion group, but they are requested through the
        *broadcast channel* with the channel post id — Telegram resolves the linked thread
        server-side. (Message ids are per-peer: asking the linked group for
        ``reply_to=<channel post id>`` would address an unrelated group message.)
        ``linked_chat_id`` stays as the cheap precondition for "comments enabled".
        Returns the number of MessageReply records created or updated.
        """
        if not channel.linked_chat_id:
            return 0

        self.api_client.wait()
        try:
            channel_entity = self.api_client.client.get_entity(PeerChannel(channel.telegram_id))
        except errors.rpcerrorlist.ChannelPrivateError:
            logger.warning("Channel %s is private; skipping replies.", channel)
            return 0
        except waits.FLOOD_WAITS:
            raise
        except Exception as exc:
            logger.warning("Could not resolve channel %s for reply fetching: %s", channel, exc)
            return 0

        parent_qs = Message.objects.filter(channel=channel, replies__gt=0, replies_unavailable=False)
        if min_telegram_id is not None:
            parent_qs = parent_qs.filter(telegram_id__gte=min_telegram_id)
        if max_telegram_id is not None:
            parent_qs = parent_qs.filter(telegram_id__lte=max_telegram_id)
        if only_unfetched:
            readable = Q(is_lost=False) & channel_period_date_q(channel)
            if new_above is not None:
                readable |= Q(telegram_id__gt=new_above)
            parent_qs = parent_qs.filter(replies_fetched=False).filter(readable)
        parent_messages = list(parent_qs.order_by("-telegram_id").values_list("pk", "telegram_id"))
        if not parent_messages:
            return 0

        total_upserted = 0
        total_parents = len(parent_messages)
        failures_in_a_row = 0
        for done, (msg_pk, msg_telegram_id) in enumerate(parent_messages, 1):
            if checkpoint is not None:
                checkpoint()
            if status_callback:
                status_callback(
                    f"[id={channel.id}] {channel} | replies for post #{msg_telegram_id} ({done}/{total_parents})"
                )
            self.api_client.wait()
            try:
                to_upsert: list[MessageReply] = []
                for tg_reply in self.api_client.client.iter_messages(
                    channel_entity, reply_to=msg_telegram_id, wait_time=self.api_client.wait_time
                ):
                    if isinstance(tg_reply, MessageService):
                        continue
                    sender_name = ""
                    sender = tg_reply.sender
                    if (
                        isinstance(sender, TelegramChannel | ChannelForbidden)
                        and sender.id not in self._commenting_senders_seen
                    ):
                        # A channel commenting as itself: give it a row in the channels list
                        # (crawler/commenting_channels.py) — no extra API call, the entity came
                        # with the replies.
                        self._commenting_senders_seen.add(sender.id)
                        store_reply_sender(sender, channel)
                    if getattr(tg_reply, "post_author", None):
                        sender_name = tg_reply.post_author
                    elif sender:
                        first = getattr(sender, "first_name", "") or ""
                        last = getattr(sender, "last_name", "") or ""
                        uname = getattr(sender, "username", "") or ""
                        # A channel or group commenting as itself has a title, not a name.
                        sender_name = f"{first} {last}".strip() or getattr(sender, "title", "") or uname
                    to_upsert.append(
                        MessageReply(
                            parent_message_id=msg_pk,
                            telegram_id=tg_reply.id,
                            date=tg_reply.date,
                            text=tg_reply.message or "",
                            sender_name=sender_name[:255],
                            sender_id=tg_reply.sender_id,
                            sender_is_bot=bool(sender.bot) if isinstance(sender, User) else None,
                            views=getattr(tg_reply, "views", None),
                        )
                    )
                if to_upsert:
                    MessageReply.objects.bulk_create(
                        to_upsert,
                        update_conflicts=True,
                        unique_fields=["parent_message", "telegram_id"],
                        update_fields=["date", "text", "sender_name", "sender_id", "sender_is_bot", "views"],
                    )
                    total_upserted += len(to_upsert)
                Message.objects.filter(pk=msg_pk).update(replies_fetched=True)
                failures_in_a_row = 0
            except errors.FloodError:
                raise
            except (errors.rpcerrorlist.MessageIdInvalidError, errors.rpcerrorlist.MsgIdInvalidError) as exc:
                logger.debug(
                    "MessageIdInvalid for post %s in %s [%s]; marking unavailable",
                    msg_telegram_id,
                    channel,
                    type(exc).__name__,
                )
                Message.objects.filter(pk=msg_pk).update(replies_unavailable=True, replies_fetched=True)
                failures_in_a_row = 0
            except errors.RPCError as exc:
                logger.warning("Error fetching replies for post %s in %s: %s", msg_telegram_id, channel, exc)
                if 400 <= (getattr(exc, "code", None) or 0) < 500:
                    # Refused, not failed: asking again on every run would get the same answer.
                    Message.objects.filter(pk=msg_pk).update(replies_fetched=True)
                failures_in_a_row += 1
                if failures_in_a_row >= REPLIES_MAX_FAILURES_IN_A_ROW:
                    logger.warning(
                        "%d posts of %s refused one after the other: its replies are left to the next run",
                        failures_in_a_row,
                        channel,
                    )
                    break

        return total_upserted

    def get_missing_references(self, status_callback=None, force_retry: bool = False, channel_qs=None) -> None:
        self.reference_resolver.get_missing_references(
            status_callback=status_callback, force_retry=force_retry, channel_qs=channel_qs
        )
