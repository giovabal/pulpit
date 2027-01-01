import datetime
import math
import posixpath
import re
from functools import cached_property
from typing import Any
from urllib.parse import urlencode

from django.conf import settings
from django.contrib.auth import views as auth_views
from django.core.cache import cache
from django.db.models import (
    BigIntegerField,
    Case,
    Count,
    Exists,
    F,
    IntegerField,
    Max,
    Min,
    OuterRef,
    Prefetch,
    Q,
    QuerySet,
    Subquery,
    Sum,
    Value,
    When,
    Window,
)
from django.db.models.functions import Coalesce, RowNumber
from django.http import Http404, HttpRequest, HttpResponse, HttpResponseRedirect, JsonResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.http import content_disposition_header
from django.views import View
from django.views.generic import ListView, TemplateView
from django.views.static import serve as _static_serve

from network.near_copies import forward_header_q
from network.utils import channel_cutoff_q, channel_period_date_q, csv_writer
from network.vacancy_analysis import (
    CLOSURE_LAST_MESSAGE,
    EXTRAS_KEY,
    MIN_MONTHS_OBSERVED,
    MIN_ORPHANED_AMPLIFIERS,
    _scores_abc,
    _scores_origin,
    _scores_style,
    _shift_months,
    candidate_family,
    candidate_rows,
    closure_of,
    configured_max_candidates,
    data_check,
    observed_until,
    orphaned_amplifier_pks,
    vacancy_cases,
)
from stats.series import PANELS
from stats.split import SPLIT_MAX_LABELS, SPLIT_MIN_CHANNELS
from webapp import audience, emoji_usage, login_throttle
from webapp.audience import tables as audience_tables
from webapp.history import channel_history
from webapp.home_split import compute_home_split
from webapp.paginator import DiggPaginator
from webapp_engine.exports import export_folder

from .models import (
    Channel,
    ChannelLabel,
    ChannelVacancy,
    CustomEmoji,
    CustomEmojiPack,
    Label,
    LabelGroup,
    Message,
    MessageCustomEmoji,
    MessageCustomReaction,
    MessageReaction,
    MessageReply,
    ProfilePicture,
    TaggedMessage,
)
from .models.tag_models import TagTree, tags_in_tree_order
from .utils.access import can_view_message_tags
from .utils.channel_csv import CHANNEL_CSV_COLUMNS, channel_csv_cells
from .utils.channel_types import channel_type_filter
from .utils.dates import fmt_date, fmt_day_month_year, fmt_ttl
from .utils.emoji import emoji_present
from .version_check import version_status


def _in_target_attr_exists() -> Exists:
    """Exists(): the channel holds at least one in-target label period (any time)."""
    return Exists(ChannelLabel.objects.filter(channel=OuterRef("pk"), label__is_in_target=True))


def _channel_message_stats() -> dict[str, Any]:
    """Annotations for per-channel message count and date range on channel lists.

    Matches what the channel detail page reports: alive messages only, restricted
    to the channel's in-target periods when it has any (an unattributed or
    to_inspect-only channel shows its full alive span). Counting the raw
    ``message_set`` instead would include lost and out-of-period messages and
    disagree with the detail page.
    """
    no_period = ~Exists(ChannelLabel.objects.filter(channel=OuterRef("channel"), label__is_in_target=True))
    base = (
        Message.objects.filter(channel=OuterRef("pk"), is_lost=False)
        .filter(channel_cutoff_q() | no_period)
        .order_by()
        .values("channel")
    )
    return {
        "messages_count": Coalesce(Subquery(base.annotate(c=Count("id")).values("c")[:1]), 0),
        "first_message_date": Subquery(base.annotate(d=Min("date")).values("d")[:1]),
        "last_message_date": Subquery(base.annotate(d=Max("date")).values("d")[:1]),
    }


# ---- message list options ------------------------------------------------

# Standard prefetch set for every Message-list view: each card needs all five
# media types plus reactions and custom emoji, and rendering them per-row without
# prefetching fires a query storm. ChannelDetailView additionally prefetches
# ``references`` because its template shows the t.me link column.
_MESSAGE_LIST_PREFETCH: tuple[str | Prefetch, ...] = (
    "messagepicture_set",
    "messagevideo_set",
    "messageaudio_set",
    "messagesticker_set",
    "messageothermedia_set",
    "reactions",
    Prefetch("custom_emoji_spans", queryset=MessageCustomEmoji.objects.select_related("emoji__pack")),
    Prefetch("custom_reactions", queryset=MessageCustomReaction.objects.select_related("emoji__pack")),
    "channel__channel_labels__label__group",
    Prefetch("tag_links", queryset=TaggedMessage.objects.select_related("tagging__tag", "tagging__tagged_by")),
    "versions",
    "wayback_lookups",
)

_CONTENT_TYPES = ["text", "image", "video", "sound", "sticker", "other"]

_CONTENT_TYPE_Q: dict[str, Q] = {
    # "none" is the sentinel ``--fix-missing-media`` writes after confirming a
    # message has no downloadable media on Telegram, so it must be treated as
    # text here (and excluded from "other") to keep the message-list filter
    # consistent with the empty-string value.
    "text": Q(media_type__in=["", "none"]),
    "image": Q(media_type="photo"),
    "video": Q(media_type="video"),
    "sound": Q(media_type="audio"),
    "sticker": Q(media_type="sticker"),
    "other": ~Q(media_type__in=["", "none", "photo", "video", "audio", "sticker"]),
}


_LOST_MODES = ("exclude", "include", "only")
# A reply is a message posted as an answer to another one (Telegram's reply_to header).
_REPLY_MODES = ("include", "exclude", "only")
# A forward is a message carrying a forward header of any kind (``forward_header_q``): a resolved source
# channel, a private one, one still pending, a hidden user — what Content originality counts as forwarded.
_FORWARD_MODES = ("include", "exclude", "only")
# Engagement filters (?comments= / ?reactions=): any message, only those with some, only those with
# none. Comments are Telegram's count of the replies in the channel's discussion group
# (``Message.replies``; None = comments off or not captured, read as none), reactions the message's
# total (``Message.total_reactions``). See ``_has_engagement`` for albums.
_ENGAGEMENT_MODES = ("any", "with", "without")
_ENGAGEMENT_FIELDS = {"comments": "replies", "reactions": "total_reactions"}

_DEFAULT_SORT = "date_desc"
# Accepted aliases for the bare asc/desc sort vocabulary in URLs.
_SORT_ALIASES = {"asc": "date_asc", "desc": "date_desc"}
# Every order_by tuple terminates with -pk / pk so pagination is stable across
# ties — MessageJumpView relies on (-date, -pk) for the default sort.
_SORT_ORDER_BY: dict[str, tuple] = {
    "date_desc": ("-date", "-pk"),
    "date_asc": ("date", "pk"),
    "views_desc": (F("views").desc(nulls_last=True), "-date", "-pk"),
    "views_asc": (F("views").asc(nulls_last=True), "-date", "-pk"),
    "reactions_desc": ("-total_reactions", "-date", "-pk"),
    "reactions_asc": ("total_reactions", "-date", "-pk"),
    # Per-channel z-scored composite (webapp.scoring). NULL when the channel
    # has too little history to baseline; pushed to the bottom by nulls_last.
    "interest_desc": (F("interest_score").desc(nulls_last=True), "-date", "-pk"),
    "interest_asc": (F("interest_score").asc(nulls_last=True), "-date", "-pk"),
}


def _parse_iso_date(s: str | None) -> datetime.date | None:
    if not s:
        return None
    try:
        return datetime.date.fromisoformat(s)
    except (TypeError, ValueError):
        return None


def _resolve_sort(raw: str | None) -> str:
    sort = _SORT_ALIASES.get(raw or "", raw or "")
    return sort if sort in _SORT_ORDER_BY else _DEFAULT_SORT


def _exclude_album_tails(qs: QuerySet) -> QuerySet:
    """Hide messages that are part of a Telegram media-group album but not its head.

    Telegram emits each photo/video of an album as a separate ``Message`` with
    a shared ``grouped_id``. Treating the message with the smallest
    ``telegram_id`` in each group as the head and dropping the rest collapses
    multi-item albums into a single visible card; the head's
    ``album_pictures`` / ``album_videos`` / etc. then expose the union of media
    across siblings.

    The head is elected among the *visible* siblings — the sibling subquery
    reuses ``qs`` itself, with the page's filters already applied. Electing over
    all messages instead would hide the entire album whenever the absolute head
    is filtered out (a lost head under the default ``lost=exclude``, a text
    search matching only a non-head sibling's caption, a type filter matching
    only the tails of a mixed photo+video album).
    """
    has_earlier_sibling = qs.order_by().filter(
        channel_id=OuterRef("channel_id"),
        grouped_id=OuterRef("grouped_id"),
        telegram_id__lt=OuterRef("telegram_id"),
    )
    return qs.annotate(_is_album_tail=Exists(has_earlier_sibling)).filter(
        Q(grouped_id__isnull=True) | Q(_is_album_tail=False)
    )


# ---- message tags --------------------------------------------------------

# ``tag:name`` / ``tag:"two words"`` tokens in a search box. Not ``#``: that would
# shadow searches for the literal Telegram hashtags inside message text.
_TAG_TOKEN_RE = re.compile(r'(?<!\S)tag:(?:"([^"]+)"|(\S+))', re.IGNORECASE)
# The Options dropdown's "Any tag" checkbox value (other values are tag ids).
_ANY_TAG = "any"


def _split_tag_tokens(q: str) -> tuple[str, list[str]]:
    """Split ``tag:`` tokens out of a search query: ``(remaining text, tag names)``."""
    names = [quoted or bare for quoted, bare in _TAG_TOKEN_RE.findall(q)]
    if not names:
        return q, []
    return " ".join(_TAG_TOKEN_RE.sub(" ", q).split()), names


def _message_query(params: Any, user: Any) -> tuple[str, list[str]]:
    """The search box as ``(free text, tag:-token names)``.

    ``tag:`` tokens are only parsed for users who may see tags; for anyone else
    the box is plain text, so a URL can't be used to probe which tags exist.
    """
    q = params.get("q", "").strip()
    if not can_view_message_tags(user):
        return q, []
    return _split_tag_tokens(q)


def _selected_tags(params: Any, user: Any) -> tuple[bool, list[int]]:
    """The Options dropdown's tag selection: ``("Any tag" checked, selected tag ids)``."""
    if not can_view_message_tags(user):
        return False, []
    raw = params.getlist("tag")
    return _ANY_TAG in raw, sorted({int(v) for v in raw if v.isdigit()})


def _exact_tags(params: Any, user: Any) -> bool:
    """The Options menu's "not via sub-tags": dropdown tags match only posts carrying them directly."""
    return can_view_message_tags(user) and bool(params.get("tag_exact"))


def _tag_filter_active(params: Any, user: Any) -> bool:
    any_tag, tag_ids = _selected_tags(params, user)
    return any_tag or bool(tag_ids) or bool(_message_query(params, user)[1])


def _apply_tag_filter(qs: QuerySet, params: Any, user: Any) -> QuerySet:
    """Dropdown tags match *any of* the selection; each ``tag:`` token must *also* match.

    A tag stands for its branch — itself and every sub-tag, to any depth
    (``TagTree.branch``) — except that ``tag_exact`` keeps the dropdown tags to
    posts carrying them directly: a parent tag not yet refined to a sub-tag. A
    ``tag:`` token names tags by path (``TagTree.match``: ``tag:"nazi salute"``
    wherever it sits, ``tag:"hand gestures/nazi salute"`` exactly). Reads the
    materialised ``TaggedMessage`` links — a share of a tagged post carries the
    tag — so the test stays one primary-key probe per message.
    """
    any_tag, tag_ids = _selected_tags(params, user)
    names = _message_query(params, user)[1]
    if not (any_tag or tag_ids or names):
        return qs
    links = TaggedMessage.objects.filter(message=OuterRef("pk"))
    tree = TagTree.load() if tag_ids or names else None
    if any_tag:
        qs = qs.filter(Exists(links))
    elif tag_ids:
        wanted = set(tag_ids) if _exact_tags(params, user) else tree.branch(tag_ids)
        qs = qs.filter(Exists(links.filter(tagging__tag_id__in=wanted)))
    for name in names:
        matched = tree.branch(tag.pk for tag in tree.match(name))
        qs = qs.filter(Exists(links.filter(tagging__tag_id__in=matched)))
    return qs


# ---- unique: one message per post -----------------------------------------

# A message's post, in SQL (webapp.models.tag_models.message_origin in Python): a
# forward with a known origin belongs to the origin's post — Telegram's header
# names the first publication even for a re-share — and anything else is a post of
# its own. The leading "kind" keeps Channel pks apart from the raw Telegram ids of
# private, unresolved channels.
_RESOLVED_SHARE = Q(forwarded_from__isnull=False, fwd_from_channel_post__isnull=False)
_PRIVATE_SHARE = Q(
    forwarded_from__isnull=True, forwarded_from_private__isnull=False, fwd_from_channel_post__isnull=False
)


def _post_partition() -> list:
    return [
        Case(When(_PRIVATE_SHARE, then=Value(1)), default=Value(0), output_field=IntegerField()),
        Case(
            When(_RESOLVED_SHARE, then=F("forwarded_from_id")),
            When(_PRIVATE_SHARE, then=F("forwarded_from_private")),
            default=F("channel_id"),
            output_field=BigIntegerField(),
        ),
        Case(
            When(_RESOLVED_SHARE | _PRIVATE_SHARE, then=F("fwd_from_channel_post")),
            default=F("telegram_id"),
            output_field=BigIntegerField(),
        ),
    ]


def _one_message_per_post(qs: QuerySet) -> QuerySet:
    """Keep each post once: its original when the list holds it, else its earliest share.

    One ROW_NUMBER() pass over the already-filtered list — within a post the
    original ranks first, then the shares by date — instead of a per-row search
    for an earlier copy (there is no index to make that cheap on the message
    table). ``post_copies`` counts the post's messages in the list.
    """
    partition = _post_partition()
    is_share = Case(
        When(_RESOLVED_SHARE | _PRIVATE_SHARE, then=Value(1)), default=Value(0), output_field=IntegerField()
    )
    return qs.annotate(
        post_rank=Window(
            RowNumber(),
            partition_by=partition,
            order_by=[is_share.asc(), F("date").asc(nulls_last=True), F("pk").asc()],
        ),
        post_copies=Window(Count("pk"), partition_by=partition),
    ).filter(post_rank=1)


def _reply_mode(params: Any) -> str:
    replies = params.get("replies", "include")
    return replies if replies in _REPLY_MODES else "include"


def _forward_mode(params: Any) -> str:
    """``include`` / ``exclude`` / ``only``; the channel page's former ``forwards_only=1`` reads as ``only``."""
    forwards = params.get("forwards")
    if forwards in _FORWARD_MODES:
        return forwards
    return "only" if params.get("forwards_only") else "include"


def _has_engagement(field: str) -> Q:
    """The messages with a positive *field* — judging an album as one post.

    Telegram attaches an album's comments and reactions to one of its messages (the first, which the
    list shows), so the test reads the whole album: every message of it passes or fails together.
    Testing each message alone would let ``_exclude_album_tails`` — which elects the head among the
    messages left — put a comment-less sibling in the place of a filtered-out head under ``without``.
    """
    has_some = Q(**{f"{field}__gt": 0})
    sibling = Message.objects.filter(channel_id=OuterRef("channel_id"), grouped_id=OuterRef("grouped_id")).filter(
        has_some
    )
    return has_some | (Q(grouped_id__isnull=False) & Exists(sibling))


def _engagement_mode(params: Any, key: str) -> str:
    """``any`` / ``with`` / ``without`` for the ``comments`` or ``reactions`` option; ``any`` if unset or bogus."""
    mode = params.get(key, "any")
    return mode if mode in _ENGAGEMENT_MODES else "any"


def _apply_message_options(qs: QuerySet, params: Any, user: Any = None) -> QuerySet:
    text = _message_query(params, user)[0]
    if text:
        qs = qs.filter(message__icontains=text)
    qs = _apply_tag_filter(qs, params, user)
    sort = _resolve_sort(params.get("sort"))
    qs = qs.order_by(*_SORT_ORDER_BY[sort])
    date_from = _parse_iso_date(params.get("date_from"))
    if date_from:
        qs = qs.filter(date__date__gte=date_from)
    date_to = _parse_iso_date(params.get("date_to"))
    if date_to:
        qs = qs.filter(date__date__lte=date_to)
    selected = [t for t in params.getlist("type") if t in _CONTENT_TYPE_Q]
    if selected and set(selected) != set(_CONTENT_TYPES):
        type_q: Q = Q(pk__in=[])
        for t in selected:
            type_q |= _CONTENT_TYPE_Q[t]
        qs = qs.filter(type_q)
    lost = params.get("lost", "exclude")
    if lost not in _LOST_MODES:
        lost = "exclude"
    if lost == "exclude":
        qs = qs.filter(is_lost=False)
    elif lost == "only":
        qs = qs.filter(is_lost=True)
    # has_been_pinned covers currently-pinned messages too (Message.save()
    # stamps it whenever pinned is true), so the filter keeps a post visible
    # after Telegram unpins it — pinning is the editorial signal of interest.
    if params.get("pinned"):
        qs = qs.filter(has_been_pinned=True)
    replies = _reply_mode(params)
    if replies == "exclude":
        qs = qs.filter(reply_to_msg_id__isnull=True)
    elif replies == "only":
        qs = qs.filter(reply_to_msg_id__isnull=False)
    forwards = _forward_mode(params)
    if forwards == "exclude":
        qs = qs.exclude(forward_header_q())
    elif forwards == "only":
        qs = qs.filter(forward_header_q())
    for key, field in _ENGAGEMENT_FIELDS.items():
        mode = _engagement_mode(params, key)
        if mode == "with":
            qs = qs.filter(_has_engagement(field))
        elif mode == "without":
            qs = qs.exclude(_has_engagement(field))
    qs = _exclude_album_tails(qs)
    if params.get("unique"):
        # Last, so the copies it chooses between are the ones the other options kept.
        qs = _one_message_per_post(qs)
    return qs


def _message_options_context(params: Any, user: Any = None) -> dict[str, Any]:
    sort = _resolve_sort(params.get("sort"))
    date_from = _parse_iso_date(params.get("date_from"))
    date_to = _parse_iso_date(params.get("date_to"))
    selected = [t for t in params.getlist("type") if t in _CONTENT_TYPE_Q]
    if not selected:
        selected = list(_CONTENT_TYPES)
    lost = params.get("lost", "exclude")
    if lost not in _LOST_MODES:
        lost = "exclude"
    pinned = bool(params.get("pinned"))
    replies = _reply_mode(params)
    forwards = _forward_mode(params)
    comments = _engagement_mode(params, "comments")
    reactions = _engagement_mode(params, "reactions")
    unique = bool(params.get("unique"))
    any_tag, tag_ids = _selected_tags(params, user)
    tag_exact = _exact_tags(params, user) and bool(tag_ids) and not any_tag
    options_active = (
        sort != _DEFAULT_SORT
        or date_from is not None
        or date_to is not None
        or set(selected) != set(_CONTENT_TYPES)
        or lost != "exclude"
        or pinned
        or replies != "include"
        or forwards != "include"
        or comments != "any"
        or reactions != "any"
        or unique
        or any_tag
        or bool(tag_ids)
    )

    extra: dict[str, Any] = {}
    if params.get("q"):
        extra["q"] = params["q"]
    if sort != _DEFAULT_SORT:
        extra["sort"] = sort
    if date_from:
        extra["date_from"] = date_from.isoformat()
    if date_to:
        extra["date_to"] = date_to.isoformat()
    if set(selected) != set(_CONTENT_TYPES):
        extra["type"] = selected
    if lost != "exclude":
        extra["lost"] = lost
    if pinned:
        extra["pinned"] = "1"
    if replies != "include":
        extra["replies"] = replies
    if forwards != "include":
        extra["forwards"] = forwards
    if comments != "any":
        extra["comments"] = comments
    if reactions != "any":
        extra["reactions"] = reactions
    if unique:
        extra["unique"] = "1"
    if any_tag or tag_ids:
        extra["tag"] = ([_ANY_TAG] if any_tag else []) + tag_ids
    if tag_exact:
        extra["tag_exact"] = "1"
    original_query = ("&" + urlencode(extra, doseq=True)) if extra else ""

    # Depth-first, so the Options menu can indent sub-tags under their parent.
    all_tags = tags_in_tree_order() if can_view_message_tags(user) else []

    return {
        "sort": sort,
        "date_from": date_from.isoformat() if date_from else "",
        "date_to": date_to.isoformat() if date_to else "",
        "selected_types": selected,
        "all_types": _CONTENT_TYPES,
        "lost": lost,
        "pinned": pinned,
        "replies": replies,
        "forwards": forwards,
        "comments": comments,
        "reactions": reactions,
        "unique": unique,
        "all_tags": all_tags,
        "any_tag": any_tag,
        "selected_tag_ids": tag_ids,
        "selected_tags": [tag for tag in all_tags if tag.pk in tag_ids],
        "tag_exact": tag_exact,
        "has_sub_tags": any(tag.has_children for tag in all_tags),
        "options_active": options_active,
        "original_query": original_query,
    }


def _scope_groups() -> list[tuple[LabelGroup, list[Label]]]:
    """What the ``?filter=`` scope menu (``_scope_filter.html``) offers, container groups first: every label
    of a container group, and every other label an in-target channel holds."""
    held = set(
        ChannelLabel.objects.filter(channel__in=Channel.objects.in_target().values("pk")).values_list(
            "label_id", flat=True
        )
    )
    groups = LabelGroup.objects.prefetch_related("labels").order_by("-is_container", "name")
    offered = ((g, [label for label in g.labels.all() if g.is_container or label.pk in held]) for g in groups)
    return [(group, labels) for group, labels in offered if labels]


class HomeView(ListView):
    template_name = "webapp/home.html"
    model = Message
    paginator_class = DiggPaginator
    paginate_by = 50
    paginate_orphans = 15
    page_kwarg = "page"

    @cached_property
    def filter_voice(self) -> "Label | None":
        """The label selected via ``?filter=`` (e.g. "Europe", "Germany"), or None."""
        return Label.from_filter_param(self.request.GET.get("filter"))

    @cached_property
    def split_group(self) -> "LabelGroup | None":
        """The label group the charts are split by (``?split=``), or None."""
        return LabelGroup.from_split_param(self.request.GET.get("split"))

    def get_queryset(self, *args: Any, **kwargs: Any) -> QuerySet[Message]:
        channels = Channel.objects.in_target()
        if self.filter_voice is not None:
            channels = channels.in_label(self.filter_voice)
        qs = (
            Message.objects.filter(channel__in=channels)
            .select_related("channel", "forwarded_from")
            .prefetch_related(*_MESSAGE_LIST_PREFETCH)
        )
        return _apply_message_options(qs, self.request.GET, self.request.user)

    def get_context_data(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        from django.urls import reverse

        ctx = super().get_context_data(*args, **kwargs)
        Message.attach_album_data(ctx["object_list"])
        Message.attach_reply_targets(ctx["object_list"])

        q = self.request.GET.get("q", "").strip()
        ctx["query"] = q
        ctx.update(_message_options_context(self.request.GET, self.request.user))

        # Dashboard scope: a label ("voice", e.g. Continents → Europe or Nation → Germany)
        # restricts the summary cards, the chart panels, and the message list to its
        # channels; a split draws the chart panels with one line per label of a group.
        voice = self.filter_voice
        split = self.split_group
        ctx["scope_groups"] = _scope_groups()
        ctx["filter_voice"] = voice
        ctx["split_groups"] = list(LabelGroup.splittable())
        ctx["split_group"] = split
        ctx["split_max_labels"] = SPLIT_MAX_LABELS
        ctx["split_min_channels"] = SPLIT_MIN_CHANNELS
        params = {key: obj.pk for key, obj in (("filter", voice), ("split", split)) if obj is not None}
        filter_qs = f"?{urlencode(params)}" if params else ""
        if params:
            # Pagination links rebuild the query string from original_query — keep the
            # selected scope and split when paging through the message list.
            ctx["original_query"] += f"&{urlencode(params)}"

        # Two rows of ecosystem-stat cards aggregated over the Message + Channel
        # tables. Cached for an hour and invalidated at the start of every
        # crawl_channels run — see webapp/cache.py. Voice-scoped summaries bypass
        # the cache.
        from webapp.cache import get_home_summary

        ctx["summary_rows"] = get_home_summary(voice)
        if split is not None:
            tables = compute_home_split(voice, split)
            ctx["summary_rows"] = [
                [{**card, "split": tables.get(card["key"])} for card in row] for row in ctx["summary_rows"]
            ]
        ctx["panels"] = [
            {
                "id": panel.id,
                "title": panel.title,
                "icon": panel.icon,
                "url": reverse(panel.url_name) + filter_qs,
                "description": panel.description,
                "growing": panel.growing,
            }
            for panel in PANELS
        ]
        # What marks the provisional months on the charts of growing counts: those of the scope, split or not.
        scope_qs = f"?{urlencode({'filter': voice.pk})}" if voice is not None else ""
        ctx["provisional_url"] = reverse("provisional-months-data") + scope_qs
        return ctx


class ChannelListView(ListView):
    template_name = "webapp/channels.html"
    model = Channel
    context_object_name = "channel_list"

    _pic_prefetch = Prefetch(
        "profilepicture_set",
        queryset=ProfilePicture.objects.order_by("-date")[:1],
        to_attr="_prefetched_profile_pics",
    )

    def get_queryset(self) -> QuerySet[Channel]:
        return (
            Channel.objects.in_target()
            .prefetch_related(self._pic_prefetch, "channel_labels__label__group")
            .annotate(**_channel_message_stats())
            .order_by("title")
        )

    def get_context_data(self, **kwargs: Any) -> dict[str, Any]:
        ctx = super().get_context_data(**kwargs)
        _status_qs = (
            Channel.objects.filter(_in_target_attr_exists())
            .prefetch_related(self._pic_prefetch, "channel_labels__label__group")
            .annotate(**_channel_message_stats())
            .order_by("title")
        )
        ctx["excluded_list"] = (
            Channel.objects.filter(_in_target_attr_exists())
            .exclude(channel_type_filter(settings.DEFAULT_CHANNEL_TYPES))
            .exclude(is_lost=True)
            .exclude(is_private=True)
            .prefetch_related(self._pic_prefetch, "channel_labels__label__group")
            .annotate(**_channel_message_stats())
            .order_by("title")
        )
        ctx["to_inspect_list"] = (
            Channel.objects.filter(to_inspect=True)
            .exclude(_in_target_attr_exists())
            .prefetch_related(self._pic_prefetch, "channel_labels__label__group")
            .annotate(**_channel_message_stats())
            .order_by("title")
        )
        ctx["lost_list"] = _status_qs.filter(is_lost=True)
        ctx["private_list"] = _status_qs.filter(is_private=True)
        # Container-group labels are never channel-linked, so they'd be dead filter
        # options — excluded even if the primary group is (mis)flagged as a container.
        ctx["labels"] = (
            Label.objects.filter(group__is_primary=True, is_in_target=True)
            .exclude(group__is_container=True)
            .order_by("name")
        )
        ctx["has_vacancies"] = ChannelVacancy.objects.exists()
        ctx["has_custom_emoji"] = MessageCustomEmoji.objects.exists()
        return ctx


class VacanciesView(TemplateView):
    template_name = "webapp/vacancies.html"

    def get_context_data(self, **kwargs: Any) -> dict[str, Any]:
        ctx = super().get_context_data(**kwargs)
        # "Orphaned amplifiers" must mean the same thing here as on the per-channel
        # vacancy-analysis card: in-target channels that forwarded from the vacancy within
        # the before-window, counted period-aware over alive messages. Use the shared
        # helper (with its default 12-month window) so the two figures can't diverge; the
        # closure (recorded, else the day after the last message) and the data check are the
        # analyses' own too.
        observed = observed_until()
        rows = []
        for case in vacancy_cases():
            orphaned = len(orphaned_amplifier_pks(case.channel, case.closure_date)) if case.closure_date else 0
            rows.append(
                {
                    "channel": case.channel,
                    "note": case.note,
                    "closure_date": case.closure_date,
                    "closure_derived": case.closure_source == CLOSURE_LAST_MESSAGE,
                    "orphaned_amplifier_count": orphaned,
                    "data": data_check(case.closure_date, orphaned, 12, observed),
                }
            )
        ctx["vacancies"] = rows
        ctx["min_orphaned"] = MIN_ORPHANED_AMPLIFIERS
        ctx["min_months_observed"] = MIN_MONTHS_OBSERVED
        return ctx


def _iso_day(value: Any) -> str:
    return timezone.localdate(value).isoformat() if value else ""


def _pack_csv_cells(pack: CustomEmojiPack | None) -> list[Any]:
    if pack is None:
        return ["", "", "", "", "", ""]
    groups = ";".join(str(channel.telegram_id) for channel in pack.group_channels.all())
    return [pack.pk, pack.telegram_id, pack.short_name, pack.title, int(pack.is_in_target), groups]


def _usage_csv_cells(row: dict[str, Any]) -> list[Any]:
    return [
        row["own_uses"],
        row["own_messages"],
        row["forwarded_uses"],
        row["forwarded_messages"],
        row["reactions"],
        _iso_day(row["first_used"]),
        _iso_day(row["last_used"]),
    ]


_PACK_CSV_COLUMNS = (
    "pack_id",
    "pack_telegram_id",
    "pack_short_name",
    "pack_title",
    "pack_in_target",
    "pack_group_channel_ids",
)
_USAGE_CSV_COLUMNS = (
    "own_uses",
    "own_messages",
    "forwarded_uses",
    "forwarded_messages",
    "reactions",
    "first_used",
    "last_used",
)
#: Columns of the channel × pack usage CSV (``EmojiPackUsageCSVView``).
EMOJI_PACK_CSV_COLUMNS = (*CHANNEL_CSV_COLUMNS, *_PACK_CSV_COLUMNS, *_USAGE_CSV_COLUMNS)
#: Columns of the channel × emoji usage CSV (``CustomEmojiUsageCSVView``).
CUSTOM_EMOJI_CSV_COLUMNS = (
    *CHANNEL_CSV_COLUMNS,
    "emoji_id",
    "emoji_telegram_id",
    "emoji_alt",
    *_PACK_CSV_COLUMNS,
    *_USAGE_CSV_COLUMNS,
)


def _csv_response(filename: str, columns: tuple[str, ...], rows: list[list[Any]]) -> HttpResponse:
    """A CSV download. Written through the exports' own writer (``network.utils.csv_writer``), so a channel
    title or pack name beginning with ``=``, ``+``, ``-`` or ``@`` reaches a spreadsheet as text, behind an
    apostrophe, and is never run as a formula."""
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    writer = csv_writer(response)
    writer.writerow(columns)
    writer.writerows(rows)
    return response


def _target_query(target: str) -> str:
    return f"?target={target}" if target else ""


class EmojiPacksView(TemplateView):
    """``/channels/emoji-packs/`` — the custom emoji packs in-target channels use (``webapp.emoji_usage``)."""

    template_name = "webapp/emoji_packs.html"

    def get_context_data(self, **kwargs: Any) -> dict[str, Any]:
        ctx = super().get_context_data(**kwargs)
        target = emoji_usage.target_filter(self.request.GET.get("target"))
        messages = emoji_usage.scope_messages()
        rows = emoji_usage.usage_rows(messages, "pack")
        packs = emoji_usage.summaries(rows, "pack")
        emoji_usage.attach_packs(packs)
        in_target_count = sum(1 for p in packs if p["pack"] is not None and p["pack"].is_in_target)
        packs = emoji_usage.in_target_only(packs, target)
        previews = emoji_usage.pack_previews(messages, {p["pack_id"] for p in packs if p["pack_id"] is not None})
        for summary in packs:
            summary["preview"] = previews.get(summary["pack_id"], [])
        ctx.update(
            {
                "packs": packs,
                "target": target,
                "target_query": _target_query(target),
                "in_target_count": in_target_count,
                "channel_count": len({row["channel_id"] for row in rows if row["own_uses"]}),
            }
        )
        return ctx


class EmojiPackDetailView(TemplateView):
    """``/channels/emoji-packs/<pk>/`` — one pack: its emoji's usage, and the channels using it."""

    template_name = "webapp/emoji_pack_detail.html"

    def get_context_data(self, **kwargs: Any) -> dict[str, Any]:
        ctx = super().get_context_data(**kwargs)
        pack = get_object_or_404(CustomEmojiPack.objects.prefetch_related("group_channels"), pk=kwargs["pk"])
        messages = emoji_usage.messages_touching(emoji_usage.scope_messages(), emoji__pack=pack)
        rows = [row for row in emoji_usage.usage_rows(messages, "pack") if row["pack_id"] == pack.pk]
        emoji_usage.attach_channels(rows)
        rows.sort(key=lambda r: (-r["own_uses"], -r["forwarded_uses"], -r["reactions"], r["channel_id"]))
        emoji_rows = emoji_usage.summaries(emoji_usage.usage_rows(messages, "emoji"), "emoji")
        emoji_usage.attach_emoji(emoji_rows)
        emoji_rows = [row for row in emoji_rows if row["emoji"] is not None and row["emoji"].pack_id == pack.pk]
        ctx.update({"pack": pack, "rows": rows, "emoji_rows": emoji_rows})
        return ctx


class EmojiPackUsageCSVView(View):
    """``/channels/emoji-packs/usage.csv`` — one row per (in-target channel, pack), for analysis elsewhere."""

    def get(self, request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponse:
        rows = emoji_usage.usage_rows(emoji_usage.scope_messages(), "pack")
        emoji_usage.attach_packs(rows)
        rows = emoji_usage.in_target_only(rows, emoji_usage.target_filter(request.GET.get("target")))
        emoji_usage.attach_channels(rows)
        rows.sort(key=lambda r: (r["channel_id"], r["pack_id"] is None, r["pack_id"] or 0))
        return _csv_response(
            "emoji_pack_usage.csv",
            EMOJI_PACK_CSV_COLUMNS,
            [
                [
                    row["channel_id"],
                    *channel_csv_cells(row["channel"]),
                    *_pack_csv_cells(row["pack"]),
                    *_usage_csv_cells(row),
                ]
                for row in rows
            ],
        )


class CustomEmojiListView(ListView):
    """``/channels/emoji-packs/emoji/`` — every custom emoji in-target channels use, with its usage."""

    template_name = "webapp/custom_emoji_list.html"
    paginator_class = DiggPaginator
    paginate_by = 100
    paginate_orphans = 20
    page_kwarg = "page"

    def get_queryset(self) -> list[dict[str, Any]]:  # type: ignore[override]
        self.target = emoji_usage.target_filter(self.request.GET.get("target"))
        rows = emoji_usage.summaries(emoji_usage.usage_rows(emoji_usage.scope_messages(), "emoji"), "emoji")
        emoji_usage.attach_emoji(rows)
        return emoji_usage.in_target_only([row for row in rows if row["emoji"] is not None], self.target)

    def get_context_data(self, **kwargs: Any) -> dict[str, Any]:
        ctx = super().get_context_data(**kwargs)
        ctx.update(
            {
                "target": self.target,
                "target_query": _target_query(self.target),
                "original_query": f"&target={self.target}" if self.target else "",
            }
        )
        return ctx


class CustomEmojiDetailView(ListView):
    """``/channels/emoji-packs/emoji/<pk>/`` — one custom emoji: its usage, uses per month, the channels
    using it, and the posts drawing it (a message list with the usual options)."""

    template_name = "webapp/custom_emoji_detail.html"
    model = Message
    paginator_class = DiggPaginator
    paginate_by = 20
    paginate_orphans = 5
    page_kwarg = "page"

    def get(self, request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponse:
        self.emoji = get_object_or_404(
            CustomEmoji.objects.select_related("pack").prefetch_related("pack__group_channels"), pk=kwargs["pk"]
        )
        return super().get(request, *args, **kwargs)

    def get_queryset(self, *args: Any, **kwargs: Any) -> QuerySet[Message]:
        qs = (
            emoji_usage.messages_with_emoji(emoji_usage.scope_messages(), self.emoji)
            .select_related("channel", "forwarded_from")
            .prefetch_related(*_MESSAGE_LIST_PREFETCH)
        )
        return _apply_message_options(qs, self.request.GET, self.request.user)

    def get_context_data(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        ctx = super().get_context_data(*args, **kwargs)
        Message.attach_album_data(ctx["object_list"])
        Message.attach_reply_targets(ctx["object_list"])
        ctx["query"] = self.request.GET.get("q", "").strip()
        ctx.update(_message_options_context(self.request.GET, self.request.user))
        scope = emoji_usage.scope_messages()
        rows = [
            row
            for row in emoji_usage.usage_rows(emoji_usage.messages_touching(scope, emoji=self.emoji), "emoji")
            if row["emoji_id"] == self.emoji.pk
        ]
        summary = next(iter(emoji_usage.summaries(rows, "emoji")), None)
        emoji_usage.attach_channels(rows)
        rows.sort(key=lambda r: (-r["own_uses"], -r["forwarded_uses"], -r["reactions"], r["channel_id"]))
        ctx.update(
            {
                "emoji": self.emoji,
                "summary": summary,
                "rows": rows,
                "monthly": emoji_usage.monthly_own_uses(scope, self.emoji),
            }
        )
        return ctx


class CustomEmojiUsageCSVView(View):
    """``/channels/emoji-packs/emoji/usage.csv`` — one row per (in-target channel, custom emoji)."""

    def get(self, request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponse:
        rows = emoji_usage.usage_rows(emoji_usage.scope_messages(), "emoji")
        emoji_usage.attach_emoji(rows)
        rows = emoji_usage.in_target_only(rows, emoji_usage.target_filter(request.GET.get("target")))
        emoji_usage.attach_channels(rows)
        rows.sort(key=lambda r: (r["channel_id"], r["emoji_id"]))
        return _csv_response(
            "custom_emoji_usage.csv",
            CUSTOM_EMOJI_CSV_COLUMNS,
            [
                [
                    row["channel_id"],
                    *channel_csv_cells(row["channel"]),
                    row["emoji_id"],
                    row["emoji"].telegram_id if row["emoji"] else "",
                    row["emoji"].alt if row["emoji"] else "",
                    *_pack_csv_cells(row["pack"]),
                    *_usage_csv_cells(row),
                ]
                for row in rows
            ],
        )


class LoginView(auth_views.LoginView):
    """The site's login page; a login refused by the throttle says so (the form's own error would read as a
    wrong password, whatever is typed)."""

    template_name = "webapp/login.html"

    def post(self, request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponse:
        if login_throttle.is_blocked(request, request.POST.get("username")):
            # An unbound form: nothing is authenticated, and the password typed is not echoed back.
            form = self.get_form_class()(request)
            context = self.get_context_data(form=form, login_blocked=login_throttle.BLOCKED_MESSAGE)
            return self.render_to_response(context, status=429)
        return super().post(request, *args, **kwargs)


#: Set on what ``serve_export`` answers: tells an export's page that an installation serves it, whose own pages
#: (a channel's, with its stored posts) it can then link. A published export never sees it.
EXPORT_SERVED_COOKIE = "pulpit_export"


def serve_export(request: HttpRequest, name: str, path: str = "") -> HttpResponse:
    """Serve static files from BASE_DIR/exports/{name}/ (development only)."""
    doc_root = export_folder(name)
    if doc_root is None:
        raise Http404
    response = _static_serve(request, path or "index.html", document_root=str(doc_root))
    response.set_cookie(EXPORT_SERVED_COOKIE, "1", path="/exports/", samesite="Lax")
    return response


def _opens_in_browser(content_type: str) -> bool:
    """Whether a stored file of this type is shown in place: a picture, a video, a sound or a PDF."""
    if content_type == "application/pdf":
        return True
    return content_type.startswith(("image/", "video/", "audio/")) and not content_type.endswith("+xml")


def serve_media(request: HttpRequest, path: str) -> HttpResponse:
    """Serve a stored media file (development only); what is not a picture, a video, a sound or a PDF downloads.

    The files come from Telegram, named by whoever posted them: one a browser would open as a page
    (HTML, SVG, any XML) would run its script as this site, next to /operations/ and /admin/.
    """
    response = _static_serve(request, path, document_root=settings.MEDIA_ROOT)
    content_type = response.get("Content-Type", "").split(";")[0].strip().lower()
    if response.status_code == 200 and not _opens_in_browser(content_type):
        response["Content-Disposition"] = content_disposition_header(True, posixpath.basename(path))
    return response


class MessageSearchView(ListView):
    template_name = "webapp/message_search.html"
    model = Message
    paginator_class = DiggPaginator
    paginate_by = 50
    paginate_orphans = 15
    page_kwarg = "page"

    def get_queryset(self, *args: Any, **kwargs: Any) -> QuerySet[Message]:
        qs = Message.objects.all()
        # A tag is a deliberate pick: a message tagged on a to_inspect or
        # environment channel's page must still be found, so a tag filter
        # lifts the in-target scope.
        if not _tag_filter_active(self.request.GET, self.request.user):
            qs = qs.filter(channel__in=Channel.objects.in_target())
        qs = qs.select_related("channel", "forwarded_from").prefetch_related(*_MESSAGE_LIST_PREFETCH)
        return _apply_message_options(qs, self.request.GET, self.request.user)

    def get_context_data(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        ctx = super().get_context_data(*args, **kwargs)
        Message.attach_album_data(ctx["object_list"])
        Message.attach_reply_targets(ctx["object_list"])
        q = self.request.GET.get("q", "").strip()
        ctx["query"] = q
        ctx.update(_message_options_context(self.request.GET, self.request.user))
        return ctx


class MessageHighlightsView(ListView):
    """Global feed of messages ranked by ``interest_score`` (the hot-layer
    composite of per-channel z-scored views, forwards, reactions).

    Cold-start channels — those below ``webapp.scoring.MIN_SAMPLE`` alive
    messages — emit ``NULL`` interest scores and are filtered out: the page
    is a ranking, not a catch-all browser.
    """

    template_name = "webapp/message_highlights.html"
    model = Message
    paginator_class = DiggPaginator
    paginate_by = 50
    paginate_orphans = 15
    page_kwarg = "page"

    def _params(self) -> Any:
        # Default the sort to interest_desc on first visit, but keep any
        # explicit ?sort= from the dropdown.
        params = self.request.GET.copy()
        if "sort" not in self.request.GET:
            params["sort"] = "interest_desc"
        return params

    def get_queryset(self, *args: Any, **kwargs: Any) -> QuerySet[Message]:
        qs = (
            Message.objects.filter(
                channel__in=Channel.objects.in_target(),
                interest_score__isnull=False,
            )
            .select_related("channel", "forwarded_from")
            .prefetch_related(*_MESSAGE_LIST_PREFETCH)
        )
        return _apply_message_options(qs, self._params(), self.request.user)

    def get_context_data(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        ctx = super().get_context_data(*args, **kwargs)
        Message.attach_album_data(ctx["object_list"])
        Message.attach_reply_targets(ctx["object_list"])
        q = self.request.GET.get("q", "").strip()
        ctx["query"] = q
        ctx.update(_message_options_context(self._params(), self.request.user))
        return ctx


class ChannelDetailView(ListView):
    template_name = "webapp/channel_detail.html"
    model = Message
    paginator_class = DiggPaginator
    paginate_by = 50
    paginate_orphans = 15
    page_kwarg = "page"

    def get(self, request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponse:
        # Prefetch the label periods with their group: the header resolves the channel's
        # affiliations across *every* group, which would otherwise cost a query per label.
        self.selected_channel = get_object_or_404(
            Channel.objects.select_related("emoji_pack").prefetch_related("channel_labels__label__group"),
            pk=kwargs.get("pk"),
        )
        return super().get(request, *args, **kwargs)

    def get_queryset(self, *args: Any, **kwargs: Any) -> QuerySet[Message]:
        tab = self.request.GET.get("tab", "messages")
        if tab == "received":
            # Period-aware: a forward by an in-target amplifier counts only when
            # the amplifier was in an in-target period at the message date,
            # matching the summary card on the same page (line 584).
            qs = (
                Message.objects.filter(
                    forwarded_from=self.selected_channel,
                    channel__in=Channel.objects.in_target().values("pk"),
                )
                .filter(channel_cutoff_q())
                .select_related("channel", "forwarded_from")
                .prefetch_related("references", *_MESSAGE_LIST_PREFETCH)
            )
            self_ref = self.request.GET.get("self_ref", "include")
            if self_ref == "exclude":
                qs = qs.exclude(channel=self.selected_channel)
            elif self_ref == "only":
                qs = qs.filter(channel=self.selected_channel)
            return _apply_message_options(qs, self.request.GET, self.request.user)
        qs = (
            Message.objects.filter(channel=self.selected_channel)
            .select_related("forwarded_from")
            .prefetch_related("references", *_MESSAGE_LIST_PREFETCH)
        )
        if self.selected_channel.in_target_periods.exists():
            qs = qs.filter(channel_period_date_q(self.selected_channel))
        return _apply_message_options(qs, self.request.GET, self.request.user)

    def get_context_data(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        from django.urls import reverse

        context_data = super().get_context_data(*args, **kwargs)
        Message.attach_album_data(context_data["object_list"])
        Message.attach_reply_targets(context_data["object_list"])
        ch = self.selected_channel
        q = self.request.GET.get("q", "").strip()
        context_data["query"] = q
        tab = self.request.GET.get("tab", "messages")
        context_data["active_tab"] = tab
        self_ref = self.request.GET.get("self_ref", "include")
        if self_ref not in ("include", "exclude", "only"):
            self_ref = "include"
        context_data["self_ref"] = self_ref
        context_data.update(_message_options_context(self.request.GET, self.request.user))
        # The self-reference filter lives in the Options menu, so it lights its button up too.
        if tab == "received" and self_ref != "include":
            context_data["options_active"] = True
        # Extend original_query so pagination links preserve tab and self_ref.
        extra = ""
        if tab == "received":
            extra += "&tab=received"
            if self_ref != "include":
                extra += f"&self_ref={self_ref}"
        context_data["original_query"] = context_data["original_query"] + extra

        is_in_target = Channel.objects.in_target().filter(pk=ch.pk).exists()

        msg_qs = Message.objects.alive().filter(channel=ch)
        if ch.in_target_periods.exists():
            msg_qs = msg_qs.filter(channel_period_date_q(ch))
        total_messages = msg_qs.count()
        total_views = msg_qs.aggregate(total=Sum("views"))["total"] or 0
        replies_allowed = ch.has_link or not ch.broadcast
        total_replies = MessageReply.objects.filter(parent_message__in=msg_qs).count() if replies_allowed else 0
        media_known_types = ["photo", "video", "audio", "sticker"]
        media_agg = msg_qs.aggregate(
            pictures=Count("id", filter=Q(media_type="photo")),
            videos=Count("id", filter=Q(media_type="video")),
            audio=Count("id", filter=Q(media_type="audio")),
            stickers=Count("id", filter=Q(media_type="sticker")),
            # "none"/"" are confirmed-no-media / text sentinels — exclude them so this
            # matches the list view's _CONTENT_TYPE_Q["other"] (which classes them as text).
            other=Count("id", filter=~Q(media_type__in=["", "none", *media_known_types])),
        )
        total_media = sum(media_agg.values())
        media_breakdown = [
            (media_agg["pictures"], "picture", "pictures"),
            (media_agg["videos"], "video", "videos"),
            (media_agg["audio"], "audio", "audio"),
            (media_agg["stickers"], "sticker", "stickers"),
            (media_agg["other"], "other", "other"),
        ]
        in_target_pks = Channel.objects.in_target().values("pk")

        # Collapse the engagement counts into four aggregate queries (down
        # from fourteen separate .count() / .distinct().count() calls). Each
        # aggregate fans out into conditional ``Count(..., filter=Q(...))``
        # expressions over a single base scan — the same shape as the 0.19
        # home-page summary fix.
        fwd_in_target_q = Q(forwarded_from__in=in_target_pks) & ~Q(forwarded_from=ch)
        fwd_out_of_target_q = Q(forwarded_from__isnull=False) & ~Q(forwarded_from__in=in_target_pks)
        fwd_sent_agg = msg_qs.aggregate(
            in_target=Count("id", filter=fwd_in_target_q),
            in_target_channels=Count("forwarded_from", filter=fwd_in_target_q, distinct=True),
            out_of_target=Count("id", filter=fwd_out_of_target_q),
            out_of_target_channels=Count("forwarded_from", filter=fwd_out_of_target_q, distinct=True),
            self_=Count("id", filter=Q(forwarded_from=ch)),
        )
        total_forwards_sent_in_target = fwd_sent_agg["in_target"]
        fwd_sent_in_target_channels = fwd_sent_agg["in_target_channels"]
        total_forwards_sent_out_of_target = fwd_sent_agg["out_of_target"]
        fwd_sent_out_of_target_channels = fwd_sent_agg["out_of_target_channels"]
        total_forwards_sent_self = fwd_sent_agg["self_"]

        fwd_received_agg = (
            Message.objects.alive()
            .filter(channel_cutoff_q(), channel__in=in_target_pks, forwarded_from=ch)
            .exclude(channel=ch)
            .aggregate(total=Count("id"), channels=Count("channel", distinct=True))
        )
        total_forwards_received = fwd_received_agg["total"]
        fwd_received_channels = fwd_received_agg["channels"]

        refs_through = Message.references.through.objects
        mentions_in_target_q = Q(channel__in=in_target_pks) & ~Q(channel=ch)
        mentions_out_of_target_q = ~Q(channel__in=in_target_pks) & ~Q(channel=ch)
        # Period-scoped like every other stat on this card (msg_qs above, mentions
        # received below): a mention only counts while ch was in an in-target period.
        mentions_sent_qs = refs_through.filter(message__channel=ch, message__is_lost=False)
        if ch.in_target_periods.exists():
            mentions_sent_qs = mentions_sent_qs.filter(channel_period_date_q(ch, "message__date"))
        mentions_sent_agg = mentions_sent_qs.aggregate(
            in_target=Count("id", filter=mentions_in_target_q),
            in_target_channels=Count("channel", filter=mentions_in_target_q, distinct=True),
            out_of_target=Count("id", filter=mentions_out_of_target_q),
            out_of_target_channels=Count("channel", filter=mentions_out_of_target_q, distinct=True),
            self_=Count("id", filter=Q(channel=ch)),
        )
        total_mentions_sent_in_target = mentions_sent_agg["in_target"]
        mentions_sent_in_target_channels = mentions_sent_agg["in_target_channels"]
        total_mentions_sent_out_of_target = mentions_sent_agg["out_of_target"]
        mentions_sent_out_of_target_channels = mentions_sent_agg["out_of_target_channels"]
        total_mentions_sent_self = mentions_sent_agg["self_"]

        mentions_received_agg = (
            refs_through.filter(
                channel_cutoff_q("message__channel", "message__date"),
                message__channel__in=in_target_pks,
                message__is_lost=False,
                channel=ch,
            )
            .exclude(message__channel=ch)
            .aggregate(total=Count("id"), channels=Count("message__channel", distinct=True))
        )
        total_mentions_received = mentions_received_agg["total"]
        mentions_received_channels = mentions_received_agg["channels"]

        def channels_phrase(prefix: str, count: int, kind: str) -> str:
            word = "channel" if count == 1 else "channels"
            return f"{prefix} <strong>{count:,}</strong> {kind} {word}"

        date_agg = msg_qs.filter(date__isnull=False).aggregate(earliest=Min("date"), latest=Max("date"))

        summary = [
            {
                "icon": "bi-chat-left-text",
                "label": "Messages",
                "value": f"{total_messages:,}",
                "secondary": [
                    {"value": f"{total_replies:,}", "label": "reply" if total_replies == 1 else "replies"}
                    if replies_allowed
                    else {"label": "no replies allowed"},
                ],
            },
            {
                "icon": "bi-images",
                "label": "Media",
                "value": f"{total_media:,}",
                "inline_secondary": True,
                "secondary": [
                    {"value": f"{n:,}", "label": singular if n == 1 else plural}
                    for n, singular, plural in media_breakdown
                    if n
                ],
            },
            {"icon": "bi-eye", "label": "Total views", "value": f"{total_views:,}"},
            {
                "icon": "bi-calendar-range",
                "label": "Date range",
                "value": f"{fmt_date(date_agg['earliest'])} – {fmt_date(date_agg['latest'])}",
            },
        ]
        engagement = [
            {
                "icon": "bi-forward",
                "label": "Forwards sent",
                "value": f"{total_forwards_sent_in_target:,}",
                "note": channels_phrase("from", fwd_sent_in_target_channels, "other in-target"),
                "secondary": [
                    {"value": f"{total_forwards_sent_self:,}", "label": "self-forwards"},
                    {
                        "value": f"{total_forwards_sent_out_of_target:,}",
                        "label": channels_phrase("from", fwd_sent_out_of_target_channels, "non-in-target"),
                    },
                ],
            },
            {
                "icon": "bi-at",
                "label": "Mentions sent",
                "value": f"{total_mentions_sent_in_target:,}",
                "note": channels_phrase("of", mentions_sent_in_target_channels, "other in-target"),
                "secondary": [
                    {"value": f"{total_mentions_sent_self:,}", "label": "self-mentions"},
                    {
                        "value": f"{total_mentions_sent_out_of_target:,}",
                        "label": channels_phrase("of", mentions_sent_out_of_target_channels, "non-in-target"),
                    },
                ],
            },
            {
                "icon": "bi-arrow-return-right",
                "label": "Forwards received",
                "value": f"{total_forwards_received:,}",
                "note": channels_phrase("by", fwd_received_channels, "other in-target"),
            },
            {
                "icon": "bi-chat-quote",
                "label": "Mentions received",
                "value": f"{total_mentions_received:,}",
                "note": channels_phrase("by", mentions_received_channels, "other in-target"),
            },
        ]
        # message__in=msg_qs: count reactions only on alive, period-scoped messages,
        # so the totals reconcile with the message stats above.
        reactions_qs = (
            MessageReaction.objects.filter(message__in=msg_qs)
            .values("emoji")
            .annotate(total=Sum("count"))
            .order_by("-total")
        )
        reactions_raw = list(reactions_qs)
        total_reactions = sum(r["total"] for r in reactions_raw)  # of every emoji, the ten shown or not
        top_reactions = [{"emoji": emoji_present(r["emoji"]), "total": f"{r['total']:,}"} for r in reactions_raw[:10]]
        # Custom emoji packs the channel draws from in its own posts, over the same period-scoped
        # messages (webapp.emoji_usage); forwards carry their source's emoji and are left out.
        emoji_packs = [
            row for row in emoji_usage.usage_rows(msg_qs, "pack") if row["own_uses"] and row["pack_id"] is not None
        ]
        emoji_packs.sort(key=lambda row: (-row["own_uses"], row["pack_id"]))
        emoji_usage.attach_packs(emoji_packs)
        previews = emoji_usage.pack_previews(msg_qs, {row["pack_id"] for row in emoji_packs})
        for row in emoji_packs:
            row["preview"] = previews.get(row["pack_id"], [])[:3]

        if not is_in_target:
            for card in summary:
                card["dim"] = True
            for card in engagement:
                if card["label"] not in ("Forwards received", "Mentions received"):
                    card["dim"] = True

        panels = [
            {
                "id": "ch-messages-history",
                "title": "Messages",
                "icon": "bi-bar-chart-line",
                "url": reverse("channel-messages-history", kwargs={"pk": ch.pk}),
                "description": "Number of messages posted by this channel each month.",
            },
            {
                "id": "ch-views-history",
                "title": "Views",
                "icon": "bi-eye",
                "url": reverse("channel-views-history", kwargs={"pk": ch.pk}),
                "description": "Sum of view counts across all messages posted by this channel each month.",
            },
            {
                "id": "ch-forwards-history",
                "title": "Forwards sent",
                "icon": "bi-forward",
                "url": reverse("channel-forwards-history", kwargs={"pk": ch.pk}),
                "description": "Number of messages this channel forwarded from other channels each month.",
            },
            {
                "id": "ch-forwards-received-history",
                "title": "Forwards received",
                "icon": "bi-arrow-return-right",
                "url": reverse("channel-forwards-received-history", kwargs={"pk": ch.pk}),
                "description": "Number of times this channel's content was forwarded by other monitored channels each month.",
            },
            {
                "id": "ch-avg-involvement-history",
                "title": "Views per post: mean and median",
                "icon": "bi-graph-up",
                "url": reverse("channel-avg-involvement-history", kwargs={"pk": ch.pk}),
                "description": "Views per post of this channel each month: the mean of all its posts, which a few widely seen ones raise, and the median post. Posts keep gaining views for months, so the latest months read low.",
            },
            {
                "id": "ch-own-forwarded-views-history",
                "title": "Views per post: own posts and forwards",
                "icon": "bi-layers",
                "url": reverse("channel-own-forwarded-views-history", kwargs={"pk": ch.pk}),
                "description": "Average views per post of this channel each month, its own posts apart from the posts it forwards.",
            },
            {
                "id": "ch-reactions-history",
                "title": "Reactions",
                "icon": "bi-emoji-smile",
                "url": reverse("channel-reactions-history", kwargs={"pk": ch.pk}),
                "type": "reactions-chart",
                "description": "Monthly breakdown of the top emoji reactions on this channel's messages.",
            },
            {
                "id": "ch-reaction-rate-history",
                "title": "Reactions per 1,000 views",
                "icon": "bi-hand-thumbs-up",
                "url": reverse("channel-reaction-rate-history", kwargs={"pk": ch.pk}),
                "description": "How often a view turns into a reaction, on this channel's own posts (forwards left out, an album counted as one post): all of them together, and the median post. It starts in 2022, when Telegram added reactions. Reactions come faster than views, so the latest months read high until their posts have aged.",
            },
            {
                "id": "ch-cross-refs",
                "title": "Channel connections",
                "icon": "bi-arrow-left-right",
                "url": reverse("channel-cross-refs", kwargs={"pk": ch.pk}),
                "type": "cross-refs",
                "description": "Channels this channel mentions (t.me/ links and @handles) and channels that mention it.",
            },
            {
                "id": "ch-contact-info",
                "title": "Domains & emails mentioned",
                "icon": "bi-link-45deg",
                "url": reverse("channel-contact-info", kwargs={"pk": ch.pk}),
                "type": "table",
                "description": "External domains and email addresses found in this channel's messages.",
            },
        ]

        if not is_in_target:
            panels = [p for p in panels if p["id"] == "ch-cross-refs"]

        try:
            vacancy = ch.vacancy
        except ChannelVacancy.DoesNotExist:
            vacancy = None
        vacancy_closure, vacancy_closure_source = closure_of(vacancy) if vacancy else (None, "")

        linked_channel = Channel.objects.filter(telegram_id=ch.linked_chat_id).first() if ch.linked_chat_id else None
        parent_channel = Channel.objects.filter(linked_chat_id=ch.telegram_id).first() if ch.telegram_id else None
        if parent_channel and linked_channel and parent_channel.pk == linked_channel.pk:
            parent_channel = None
        context_data.update(
            {
                "selected_channel": ch,
                "summary_rows": [summary, engagement],
                "panels": panels,
                "is_in_target": is_in_target,
                "total_messages": total_messages,
                "total_forwards_received": total_forwards_received,
                "message_ttl_display": fmt_ttl(ch.message_ttl) if ch.message_ttl else "",
                "top_reactions": top_reactions,
                "other_reactions": max(len(reactions_raw) - len(top_reactions), 0),
                "total_reactions": f"{total_reactions:,}",
                "emoji_packs": emoji_packs,
                "vacancy": vacancy,
                "vacancy_closure": vacancy_closure,
                "vacancy_closure_derived": vacancy_closure_source == CLOSURE_LAST_MESSAGE,
                "linked_channel": linked_channel,
                "parent_channel": parent_channel,
                "channel_history": channel_history(ch),
            }
        )
        return context_data


class VacancyAnalysisView(View):
    """JSON endpoint: replacement candidates for a vacancy channel."""

    _CACHE_TTL = 60  # seconds; brief enough that fresh crawl data shows up quickly

    def get(self, request: HttpRequest, pk: int) -> JsonResponse:
        ch = get_object_or_404(Channel, pk=pk)
        try:
            vacancy = ch.vacancy
        except ChannelVacancy.DoesNotExist:
            return JsonResponse({"error": "no vacancy for this channel"}, status=404)

        try:
            # Cap the window at 10 years on each side so a crafted (or fat-fingered)
            # GET param can't force a multi-decade message scan; the analysis is
            # meaningless beyond that horizon anyway.
            months_before = max(1, min(120, int(request.GET.get("months_before", 12))))
            months_after = max(1, min(120, int(request.GET.get("months_after", 24))))
        except (TypeError, ValueError):
            return JsonResponse({"error": "invalid parameters"}, status=400)
        only_after_vacancy = request.GET.get("only_after_vacancy", "1") != "0"
        # Same candidate cap as the export's default, so the card and the export list the same candidates
        # (their q-values are adjusted over every channel that could have been one, whatever the cap).
        max_candidates = configured_max_candidates()

        # The closure the export uses too: the recorded date, else the day after the channel's last message.
        closure_date, closure_source = closure_of(vacancy)
        cache_key = (
            f"vacancy_analysis:{pk}:{closure_date}:{months_before}:{months_after}:{int(only_after_vacancy)}:"
            f"{max_candidates}"
        )
        cached = cache.get(cache_key)
        if cached is not None:
            return JsonResponse(cached)

        frame = {
            "closure_date": closure_date.isoformat() if closure_date else None,
            "closure_source": closure_source,
            "months_before": months_before,
            "months_after": months_after,
            "only_after_vacancy": only_after_vacancy,
            "max_candidates": max_candidates,
        }
        orphaned_pks = orphaned_amplifier_pks(ch, closure_date, months_before) if closure_date else set()
        # Only a vacancy with enough data is analysed, here as in the export (vacancy_analysis.data_check).
        check = data_check(closure_date, len(orphaned_pks), months_before, observed_until())
        if not check["enough"]:
            payload = {**frame, "enough": False, "data": check, "orphaned_count": len(orphaned_pks), "candidates": []}
            cache.set(cache_key, payload, self._CACHE_TTL)
            return JsonResponse(payload)

        before_start = datetime.datetime.combine(
            _shift_months(closure_date, -months_before), datetime.time.min, tzinfo=datetime.timezone.utc
        )
        closure_dt = datetime.datetime.combine(closure_date, datetime.time.min, tzinfo=datetime.timezone.utc)
        after_end = datetime.datetime.combine(
            _shift_months(closure_date, months_after), datetime.time.max, tzinfo=datetime.timezone.utc
        )

        # Period-aware (channel_cutoff_q): only messages sent while the forwarding channel
        # was in-target at that date count — the shared canonical definition, so the card,
        # the vacancies list, and the structural-analysis export agree by construction.
        total_orphaned = len(orphaned_pks)

        # Candidate selection (ranking, self-forward exclusion, cap) is the export's own.
        raw = candidate_rows(ch.pk, orphaned_pks, closure_dt, after_end, max_candidates)

        cand_ids = [r["forwarded_from"] for r in raw]
        cand_map = {r["forwarded_from"]: r for r in raw}
        cand_channels = {
            c.pk: c
            for c in Channel.objects.filter(pk__in=cand_ids)
            .prefetch_related("channel_labels__label__group")
            .annotate(first_msg=Min("message_set__date"))
        }

        # ── Strategy scores A / N / B / C ─────────────────────────────────
        # Shared with the structural-analysis export (network.vacancy_analysis) so the card
        # and the export agree by construction. ALL candidates are scored — only_after_vacancy
        # filters the response below, not the scoring, so per-candidate scores and the
        # BH-adjusted q-values match the batch export regardless of the toggle.
        # The q-values are adjusted over every channel that could have been a candidate, as in the export.
        family = candidate_family(ch.pk, closure_dt, after_end)
        score_map = _scores_abc(
            ch.pk,
            orphaned_pks,
            cand_ids,
            before_start,
            closure_dt,
            after_end,
            {"AMPLIFIER_JACCARD", "NEW_ADOPTERS", "STRUCTURAL_EQUIV", "BROKERAGE"},
            family,
        )
        origin_map = _scores_origin(ch.pk, cand_ids, before_start, closure_dt, after_end, family)
        # Writing style: the slowest score (it reads every channel's own posts to find what was pasted), and
        # the one read off the candidate's own words.
        style_map, style_info = _scores_style(ch.pk, cand_ids, before_start, closure_dt, after_end)

        # ── Build candidate list ──────────────────────────────────────────
        candidates = []
        for cid in cand_ids:
            c = cand_channels.get(cid)
            if not c:
                continue
            if only_after_vacancy and not (c.first_msg and c.first_msg >= closure_dt):
                continue
            amp_count: int = cand_map[cid]["amplifier_count"]
            lf = cand_map[cid]["last_forwarded"]
            fm = c.first_msg

            s = score_map.get(cid, {})
            extras = s.get(EXTRAS_KEY) or {}
            significance = extras.get("significance") or {}
            amp_sig = significance.get("amplifiers")
            score_a = s.get("AMPLIFIER_JACCARD", 0.0)  # amplifier coverage (recall): |A ∩ B| / |A|
            score_new = s.get("NEW_ADOPTERS", 0.0)  # new-adopter coverage: habit-free share of the orphans
            score_b = s.get("STRUCTURAL_EQUIV", 0.0)  # neighbour-set equiv. (binary Ochiai): 0.5·cos_in + 0.5·cos_out
            score_c: float | None = s.get(
                "BROKERAGE"
            )  # brokerage overlap: Jaccard of spanned (src-org, amp-org) pairs (structural position, one-degree)
            origin = origin_map.get(cid) or {}
            origin_sig = origin.get("significance")
            style = style_map.get(cid) or {}

            candidates.append(
                {
                    "pk": c.pk,
                    "title": c.title,
                    "url": c.get_absolute_url(),
                    "org_color": c.current_label.color if c.current_label else None,
                    "amplifier_count": amp_count,
                    "score_a": score_a,
                    "score_new": score_new,
                    "new_adopter_count": extras.get("new_adopter_count"),
                    "score_b": score_b,
                    "score_c": score_c,
                    # content continuity: Ochiai of shared pre-closure origin messages,
                    # plus the count of forwards of posts authored by the vacancy itself.
                    "score_o": origin.get("score"),
                    "archive_forward_count": origin.get("archive_forward_count"),
                    # BH-adjusted hypergeometric q for the amplifier-set overlap: how
                    # surprising this candidate's orphan overlap is under a random-draw null.
                    "q_amp": amp_sig["q"] if amp_sig else None,
                    "q_origin": origin_sig["q"] if origin_sig else None,
                    # writing style: Cosine Delta of the candidate's own posts after the closure vs the vacancy's
                    # before it; its place among every channel with enough text (1 = the closest) — a place
                    # and no q: some channel is always first.
                    "score_s": style.get("score"),
                    "style_rank": style.get("rank"),
                    "style_words": style.get("words"),
                    "reupload_count": style.get("reupload_count"),
                    "is_successor": bool(vacancy.successor_id and cid == vacancy.successor_id),
                    "last_forwarded": fmt_day_month_year(lf) if lf else None,
                    "last_forwarded_iso": lf.date().isoformat() if lf else None,
                    "first_activity": fmt_day_month_year(fm) if fm else None,
                    "first_activity_iso": fm.date().isoformat() if fm else None,
                }
            )
        candidates.sort(key=lambda r: r["first_activity_iso"] or "")

        payload = {
            **frame,
            "enough": True,
            "data": check,
            "candidates": candidates,
            "orphaned_count": total_orphaned,
            "style": style_info,
            "candidate_family": family,
        }
        cache.set(cache_key, payload, self._CACHE_TTL)
        return JsonResponse(payload)


class MessageRepliesView(View):
    """JSON endpoint returning stored reply messages for a single channel post.

    GET /channel/<channel_pk>/message/<telegram_id>/replies/

    Response shape:
        {
          "count": <int>,
          "fetched": <bool>,   # False means replies>0 but not yet crawled
          "replies": [{"id", "date", "text", "sender_name", "views"}, ...]
        }
    """

    def get(self, request: HttpRequest, channel_pk: int, telegram_id: int) -> JsonResponse:
        channel = get_object_or_404(Channel, pk=channel_pk)
        msg = get_object_or_404(Message, channel=channel, telegram_id=telegram_id)
        stored = list(msg.reply_set.values("id", "date", "text", "sender_name", "views"))
        fetched = bool(stored) or not msg.replies or msg.replies_fetched
        return JsonResponse(
            {
                "count": len(stored),
                "fetched": fetched,
                "unavailable": msg.replies_unavailable,
                "replies": [{**r, "date": r["date"].isoformat() if r["date"] else None} for r in stored],
            }
        )


class MessageJumpView(View):
    """Redirect to the channel-detail page that displays a specific message.

    GET /channel/<channel_pk>/message/<telegram_id>/

    Album tails resolve to their head (the only sibling listed). The page
    number is derived from the channel-detail default queryset; ``lost=include``
    is added when the target is a lost message so the row is visible. Falls
    back to the bare channel URL when the message is not in the database or
    falls outside the channel's in-target attribution periods.
    """

    PAGE_SIZE = ChannelDetailView.paginate_by
    ORPHANS = ChannelDetailView.paginate_orphans

    def get(self, request: HttpRequest, channel_pk: int, telegram_id: int) -> HttpResponse:
        from django.urls import reverse

        channel = get_object_or_404(Channel, pk=channel_pk)
        channel_url = reverse("channel-detail", kwargs={"pk": channel.pk})

        target = Message.objects.filter(channel=channel, telegram_id=telegram_id).first()
        if target is None:
            return HttpResponseRedirect(channel_url)

        if target.grouped_id is not None:
            head = Message.objects.filter(channel=channel, grouped_id=target.grouped_id).order_by("telegram_id").first()
            if head is not None:
                target = head

        if target.date is None:
            return HttpResponseRedirect(channel_url)
        in_target_periods = list(channel.in_target_periods.values_list("start", "end"))
        # localdate(): must agree with channel_period_date_q's __date lookup below,
        # which buckets days in TIME_ZONE — a UTC .date() can disagree near midnight.
        target_date = timezone.localdate(target.date)
        if in_target_periods and not any(
            (s is None or s <= target_date) and (e is None or e >= target_date) for s, e in in_target_periods
        ):
            return HttpResponseRedirect(channel_url)

        qs = Message.objects.filter(channel=channel)
        if in_target_periods:
            qs = qs.filter(channel_period_date_q(channel))
        extra_params: dict[str, str] = {}
        if target.is_lost:
            extra_params["lost"] = "include"
        else:
            qs = qs.filter(is_lost=False)
        qs = _exclude_album_tails(qs)

        preceding = qs.filter(Q(date__gt=target.date) | Q(date=target.date, pk__gt=target.pk)).count()
        count = qs.count()
        hits = max(1, count - self.ORPHANS)
        num_pages = max(1, math.ceil(hits / self.PAGE_SIZE))
        page = min(preceding // self.PAGE_SIZE + 1, num_pages)

        query = urlencode({"page": page, **extra_params})
        return HttpResponseRedirect(f"{channel_url}?{query}#post-{target.pk}")


_AUDIENCE_SECTIONS = {slug: (title, compute) for slug, title, compute in audience.SECTIONS}


def _audience_extras(section: str, data: dict[str, Any]) -> dict[str, Any]:
    """Section-specific context: the charts' JSON and the tints the tables draw."""
    if section == "participation":
        overall = data["overall"]
        return {
            "min_concentration_commenters": audience.MIN_CONCENTRATION_COMMENTERS,
            "top1_share": overall["top_shares"][0.01],
            "top10_share": overall["top_shares"][0.10],
            "chart_data": {
                "lorenz": data["lorenz"],
                "gini": overall["gini"],
                "bins": [
                    {"label": b["label"], "accounts": b["accounts"], "reply_share": b["reply_share"]}
                    for b in data["bins"]
                ],
            },
        }
    if section == "breadth":
        return {
            "chart_data": {
                "breadth": [
                    {"label": c["label"], "observed": c["observed"], "expected": c["expected"]}
                    for c in data["channel_spread"]["classes"]
                ]
            }
        }
    if section == "overlap":
        for row in data["channel_rows"]:
            row["cells"] = [
                None if cell is None else {**cell, "heat": audience_tables.pair_heat(cell)} for cell in row["cells"]
            ]
        return {}
    if section == "retention" and data.get("accounts"):
        for cohort in data["cohorts"]:
            cohort["cells"] = [audience_tables.cohort_cell(v) for v in cohort["cells"]]
        return {
            "chart_data": {
                "monthly": [{"month": m["month"], "active": m["active"], "new": m["new"]} for m in data["monthly"]]
            }
        }
    return {}


class AudienceView(TemplateView):
    """``/audience/`` and ``/audience/<section>/`` — the audience observed through the commenters
    (``webapp.audience``, one section per page), scoped by ``?filter=<label>`` like the
    home page."""

    template_name = "webapp/audience.html"

    def get_context_data(self, **kwargs: Any) -> dict[str, Any]:
        ctx = super().get_context_data(**kwargs)
        section = kwargs.get("section", "participation")
        if section not in _AUDIENCE_SECTIONS:
            raise Http404("No such Audience section.")
        title, compute = _AUDIENCE_SECTIONS[section]
        voice = Label.from_filter_param(self.request.GET.get("filter"))
        data = compute(audience.Scope(voice=voice))
        ctx.update(data)
        ctx.update(
            {
                "section": section,
                "section_title": title,
                "section_template": f"webapp/audience/{section.replace('-', '_')}.html",
                "sections": [(slug, name) for slug, (name, _fn) in _AUDIENCE_SECTIONS.items()],
                "scope_groups": _scope_groups(),
                "filter_voice": voice,
                "filter_query": f"?filter={voice.pk}" if voice is not None else "",
                "chart_data": None,
                **_audience_extras(section, data),
            }
        )
        return ctx


class AudienceCSVView(View):
    """``/audience/<section>.csv`` — an Audience section's main table, scoped like the page."""

    def get(self, request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponse:
        section = kwargs["section"]
        if section not in _AUDIENCE_SECTIONS:
            raise Http404("No such Audience section.")
        voice = Label.from_filter_param(request.GET.get("filter"))
        columns, rows = audience_tables.section_table(
            section, _AUDIENCE_SECTIONS[section][1](audience.Scope(voice=voice))
        )
        return _csv_response(f"{section}.csv", columns, rows)


class VersionCheckView(View):
    """Report whether a newer Pulpit release is available upstream.

    Reads the day-cached upstream version (see :mod:`webapp.version_check`); the
    web UI polls this to toggle the "update available" dots and the Maintenance
    banner. A short ``Cache-Control`` keeps the browser from re-hitting it on
    every navigation. The answer names the installed version, so the pages ask
    with it in the address (``?v=<APP_VERSION>``, not read here): an answer the
    browser kept from before an upgrade would say "you are running" the old one.
    """

    def get(self, request: HttpRequest) -> JsonResponse:
        response = JsonResponse(version_status())
        response["Cache-Control"] = "max-age=3600"
        return response
