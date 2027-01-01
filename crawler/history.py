"""The history the crawler keeps of what Telegram only shows as it is now.

Five records, written as a crawl goes and never read by the graph pipeline (models and their
reading in ``webapp.models.history_models``):

- a channel's state — reachable or not, title, handles, description, Telegram's marks and
  restrictions, the settings that change what a crawl can collect, pinned post, boost level —
  and its subscriber count, at every channel-details fetch (``record_channel_state``) and every
  private / lost verdict (``mark_unreachable``);
- the channels Telegram lists as similar to a channel (``record_similar_channels``);
- the texts a post was seen with, once a second one shows up (``record_text_versions``);
- a post's first views, shares and reactions, before a later reading replaces them
  (``keep_first_counts``);
- when a post was first found missing — ``Message.lost_at``, stamped by the refresh itself.

Every channel record is a run of observations: an unchanged value moves its row's ``last_seen``,
a changed one opens a row, so a change is dated between two crawls.
"""

import datetime
import logging
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from django.db.models import QuerySet
from django.utils import timezone

from webapp.models import (
    Channel,
    ChannelState,
    ChannelSubscriberCount,
    MessageFirstCounts,
    MessageVersion,
    SimilarChannelList,
)

logger = logging.getLogger(__name__)

#: The oldest a post can be when read for its first counts to be kept: past it they hardly grow any more, and a
#: refresh of a whole corpus would copy every old post's.
FIRST_COUNTS_MAX_AGE = datetime.timedelta(days=180)

ALIVE = ChannelState.ALIVE
PRIVATE = ChannelState.PRIVATE
LOST = ChannelState.LOST

# The fields of a channel's state besides ``status``, each read from the ``Channel`` row the
# details fetch has just written. A field added here needs its column on ``ChannelState``.
STATE_FIELDS: tuple[str, ...] = (
    "title",
    "username",
    "extra_usernames",
    "about",
    "verified",
    "scam",
    "fake",
    "restricted",
    "restriction_reason",
    "noforwards",
    "linked_chat_id",
    "message_ttl",
    "available_min_id",
    "pinned_msg_id",
    "level",
)
_TEXT_FIELDS = frozenset({"title", "username", "about"})
_LIST_FIELDS = frozenset({"extra_usernames", "restriction_reason"})

# The same replacement text on this many posts of one channel in one pass is read as Telegram
# standing in for the content (a restriction notice in a wording ``is_restriction_stub`` does not
# know), not as that many edits: none is recorded.
MASS_REPLACEMENT_MIN = 20

# How Telegram's notices standing in for a text it does not serve begin, lower-cased, with a
# plain apostrophe. A restricted channel's posts come back as its restriction text, a post
# restricted on its own as "This message couldn't be displayed…", a media kind this API layer
# does not know as "This message is not supported…".
_STUB_PREFIXES: tuple[str, ...] = (
    "this channel can't be displayed",
    "this channel couldn't be displayed",
    "this channel is unavailable",
    "this group can't be displayed",
    "this group couldn't be displayed",
    "this group is unavailable",
    "this message can't be displayed",
    "this message couldn't be displayed",
    "this message is not supported",
    "unfortunately, this channel",
    "unfortunately, this group",
    "unfortunately, this message",
)


def _plain(text: str) -> str:
    return text.replace("’", "'").strip().lower()


def restriction_texts(*sources: Any) -> set[str]:
    """The restriction texts of *sources*, ready for ``is_restriction_stub``.

    A source is a Telegram channel or message (reasons as objects) or a stored ``Channel`` row
    (reasons as the dicts ``set_more_channel_details`` keeps).
    """
    texts: set[str] = set()
    for source in sources:
        reasons = getattr(source, "restriction_reason", None)
        if not isinstance(reasons, list | tuple):
            continue
        for reason in reasons:
            text = reason.get("text") if isinstance(reason, dict) else getattr(reason, "text", None)
            if isinstance(text, str) and _plain(text):
                texts.add(_plain(text))
    return texts


def is_restriction_stub(text: str, reasons: Iterable[str] = ()) -> bool:
    """Whether *text* is a notice Telegram serves in place of a post's text, not the text itself.

    True for a text equal to one of *reasons* (``restriction_texts`` of the channel and the
    message) or beginning like a known notice. Such a text is never a version of the post.
    """
    plain = _plain(text)
    if not plain:
        return False
    return plain in reasons or plain.startswith(_STUB_PREFIXES)


# ── Channels ────────────────────────────────────────────────────────────────────────────────


def _state_values(channel: Channel) -> dict[str, Any]:
    values: dict[str, Any] = {}
    for field in STATE_FIELDS:
        value = getattr(channel, field)
        if field in _TEXT_FIELDS:
            value = value or ""
        elif field in _LIST_FIELDS:
            value = value or None
        values[field] = value
    return values


def latest_state(channel: Channel) -> ChannelState | None:
    return ChannelState.objects.filter(channel=channel).order_by("-first_seen", "-id").first()


def _write_state(
    channel: Channel, latest: ChannelState | None, status: str, values: dict[str, Any], now: datetime.datetime
) -> ChannelState:
    """Move *latest* to *now* when it already says this, else open a row."""
    if (
        latest is not None
        and latest.status == status
        and all(getattr(latest, field) == value for field, value in values.items())
    ):
        latest.last_seen = now
        latest.save(update_fields=["last_seen"])
        return latest
    return ChannelState.objects.create(channel=channel, first_seen=now, last_seen=now, status=status, **values)


def record_channel_state(channel: Channel, now: datetime.datetime | None = None) -> ChannelState | None:
    """Record *channel* as a details fetch has just found it: reachable, with every state field read.

    Reads the ``Channel`` row, so it is called once the fetch has written it. Records the
    subscriber count too. Nothing is kept of a user account.
    """
    if channel.is_user_account:
        return None
    now = now or timezone.now()
    state = _write_state(channel, latest_state(channel), ALIVE, _state_values(channel), now)
    record_subscribers(channel, channel.participants_count, now)
    return state


def record_reachable(channel: Channel, now: datetime.datetime | None = None) -> None:
    """Record that *channel* answered, when its last recorded state says it did not.

    For the crawl steps that reach a channel without fetching its details: only the status is
    known then, so the other fields are repeated and an already reachable state is left alone —
    moving its ``last_seen`` would claim fields nobody read.
    """
    if channel.is_user_account:
        return
    latest = latest_state(channel)
    if latest is None or latest.status == ALIVE:
        return
    now = now or timezone.now()
    _write_state(channel, latest, ALIVE, {field: getattr(latest, field) for field in STATE_FIELDS}, now)


def record_unreachable(channel: Channel, status: str, now: datetime.datetime | None = None) -> None:
    """Record that *channel* is private or lost, its other fields as they were last seen."""
    if channel.is_user_account:
        return
    latest = latest_state(channel)
    values = {field: getattr(latest, field) for field in STATE_FIELDS} if latest is not None else _state_values(channel)
    _write_state(channel, latest, status, values, now or timezone.now())


def mark_unreachable(channels: QuerySet[Channel], status: str) -> None:
    """Flag *channels* private or lost — the two are exclusive — and record it in their history."""
    now = timezone.now()
    for channel in channels:
        record_unreachable(channel, status, now)
    channels.update(is_private=status == PRIVATE, is_lost=status == LOST)


def record_subscribers(channel: Channel, count: int | None, now: datetime.datetime | None = None) -> None:
    """Record *count* subscribers; Telegram giving none (a private or restricted channel) records nothing."""
    if count is None:
        return
    now = now or timezone.now()
    latest = ChannelSubscriberCount.objects.filter(channel=channel).order_by("-first_seen", "-id").first()
    if latest is not None and latest.count == count:
        latest.last_seen = now
        latest.save(update_fields=["last_seen"])
        return
    ChannelSubscriberCount.objects.create(channel=channel, first_seen=now, last_seen=now, count=count)


def record_similar_channels(
    channel: Channel, similar_ids: list[int], total: int | None = None, now: datetime.datetime | None = None
) -> SimilarChannelList:
    """Record the channels Telegram lists as similar to *channel*, in the order it gave them.

    *total* is Telegram's count of them when it serves only the head of the list. An empty list is
    an observation too. The same ids in the same order with the same total move the last row.
    """
    now = now or timezone.now()
    total = len(similar_ids) if total is None else total
    latest = SimilarChannelList.objects.filter(channel=channel).order_by("-first_seen", "-id").first()
    if latest is not None and latest.similar_ids == similar_ids and latest.total == total:
        latest.last_seen = now
        latest.save(update_fields=["last_seen"])
        return latest
    return SimilarChannelList.objects.create(
        channel=channel, first_seen=now, last_seen=now, total=total, similar_ids=similar_ids
    )


# ── Posts ───────────────────────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class TextChange:
    """A post served with a text that is not the last one known for it."""

    message_pk: int
    text: str
    link_urls: list[str] | None
    edit_date: datetime.datetime | None
    # What the message row holds, the first version when the post has none recorded yet.
    stored_text: str
    stored_link_urls: list[str] | None
    stored_at: datetime.datetime | None


def latest_version_texts(messages: QuerySet) -> dict[int, str]:
    """``{message pk: last recorded text}`` for the messages of *messages* that have versions."""
    texts: dict[int, str] = {}
    for message_pk, text in (
        MessageVersion.objects.filter(message__in=messages).order_by("seen_at", "id").values_list("message_id", "text")
    ):
        texts[message_pk] = text
    return texts


def text_change(
    telegram_message: Any,
    *,
    message_pk: int,
    stored_text: str,
    stored_link_urls: list[str] | None,
    stored_at: datetime.datetime | None,
    known_text: str | None,
    link_urls: list[str] | None,
    reasons: Iterable[str] = (),
) -> TextChange | None:
    """The change to record when *telegram_message* shows a new text for a stored post, else None.

    *known_text* is the last version recorded (None when the post has none: the stored text is
    then the one known). No change when the text is the one known, or when either side is a
    notice Telegram serves in place of a text — a restricted channel's posts did not get edited,
    and a post stored as a notice has no first text to compare with.
    """
    text = telegram_message.message or ""
    known = stored_text if known_text is None else known_text
    if text == known:
        return None
    if is_restriction_stub(text, reasons) or is_restriction_stub(known, reasons):
        return None
    return TextChange(
        message_pk=message_pk,
        text=text,
        link_urls=link_urls,
        edit_date=getattr(telegram_message, "edit_date", None),
        stored_text=stored_text,
        stored_link_urls=stored_link_urls,
        stored_at=stored_at,
    )


def record_text_versions(
    changes: Iterable[TextChange],
    with_versions: Iterable[int] = (),
    now: datetime.datetime | None = None,
    channel: Channel | None = None,
) -> int:
    """Record *changes* and return how many posts got a new version.

    *with_versions* holds the pks of the posts that already have versions; any other gets its
    stored text as first version, dated by its storage. A text standing in for that of
    ``MASS_REPLACEMENT_MIN`` posts or more is a blanket replacement, not an edit: skipped, with a
    warning naming *channel*.
    """
    now = now or timezone.now()
    with_versions = set(with_versions)
    by_text: dict[str, list[TextChange]] = defaultdict(list)
    for change in changes:
        by_text[change.text].append(change)
    rows: list[MessageVersion] = []
    recorded = 0
    for text, group in by_text.items():
        if len(group) >= MASS_REPLACEMENT_MIN:
            logger.warning(
                "%s: %d posts now read %r; taken as a notice from Telegram, not as edits — no version recorded",
                channel or "A channel",
                len(group),
                text[:120],
            )
            continue
        for change in group:
            if change.message_pk not in with_versions:
                rows.append(
                    MessageVersion(
                        message_id=change.message_pk,
                        seen_at=change.stored_at or now,
                        text=change.stored_text,
                        link_urls=change.stored_link_urls,
                    )
                )
                with_versions.add(change.message_pk)
            rows.append(
                MessageVersion(
                    message_id=change.message_pk,
                    seen_at=now,
                    text=change.text,
                    link_urls=change.link_urls,
                    edit_date=change.edit_date,
                )
            )
            recorded += 1
    MessageVersion.objects.bulk_create(rows)
    return recorded


def keep_first_counts(
    message_pk: int,
    *,
    posted_at: datetime.datetime | None,
    read_at: datetime.datetime | None,
    views: int | None,
    forwards: int | None,
    reactions: int,
) -> bool:
    """Keep the counts a stored post holds, read at *read_at*, before a new reading replaces them.

    The first ones only: a post that has a row keeps it. Returns whether the counts were worth keeping
    (:data:`FIRST_COUNTS_MAX_AGE`, and a view count to compare).
    """
    if posted_at is None or read_at is None or views is None or read_at - posted_at > FIRST_COUNTS_MAX_AGE:
        return False
    MessageFirstCounts.objects.get_or_create(
        message_id=message_pk,
        defaults={"read_at": read_at, "views": views, "forwards": forwards, "reactions": reactions},
    )
    return True
