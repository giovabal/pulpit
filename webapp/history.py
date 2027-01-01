"""Reading the crawl history (``webapp.models.history_models``) for the channel page.

``channel_history(channel)`` gathers what was recorded of one channel: the changes between its
consecutive states, its subscriber counts, the channels Telegram lists as similar to it, the
channels that list it, and the copies the Wayback Machine holds of its pages once it is lost
(``crawler.wayback``). ``None`` when nothing was recorded yet.
"""

import datetime
from dataclasses import dataclass
from typing import Any

from django.db.models import OuterRef, Subquery

from webapp.models import Channel, ChannelState, SimilarChannelList, WaybackLookup
from webapp.utils.dates import fmt_ttl

MISSING = "—"

# The state fields in the order a change is listed, with the name shown for each.
FIELD_LABELS: dict[str, str] = {
    "status": "Reachability",
    "title": "Title",
    "username": "Handle",
    "extra_usernames": "Other handles",
    "about": "Description",
    "verified": "Verified mark",
    "scam": "Scam mark",
    "fake": "Fake mark",
    "restricted": "Restricted",
    "restriction_reason": "Restriction reasons",
    "noforwards": "Content protection",
    "linked_chat_id": "Linked chat",
    "message_ttl": "Auto-delete",
    "available_min_id": "History starts at message",
    "pinned_msg_id": "Pinned post",
    "level": "Boost level",
}
_YES_NO = frozenset({"verified", "scam", "fake", "restricted", "noforwards"})


@dataclass(frozen=True)
class Change:
    """One field taking another value between two observations of a channel."""

    field: str
    label: str
    old: str
    new: str
    after: datetime.datetime  # the last time the old value was seen
    before: datetime.datetime  # the first time the new one was


def _shown(field: str, value: Any, chats: dict[int, str]) -> str:
    """*value* as the page writes it."""
    if field in _YES_NO:
        return "yes" if value else "no"
    if value in (None, "", []):
        return MISSING
    if field == "status":
        return dict(ChannelState.STATUS_CHOICES)[value]
    if field == "username":
        return f"@{value}"
    if field == "extra_usernames":
        return ", ".join(f"@{handle}" for handle in value)
    if field == "restriction_reason":
        return "; ".join(f"{reason.get('platform', '')}: {reason.get('reason', '')}" for reason in value)
    if field == "linked_chat_id":
        return chats.get(value) or str(value)
    if field == "message_ttl":
        return fmt_ttl(value)
    if field in ("available_min_id", "pinned_msg_id"):
        return f"#{value}"
    return str(value)


def state_changes(states: list[ChannelState]) -> list[Change]:
    """The changes between consecutive *states* (oldest first), newest change first."""
    linked = {state.linked_chat_id for state in states if state.linked_chat_id}
    chats = dict(
        Channel.objects.filter(telegram_id__in=linked, is_user_account=False).values_list("telegram_id", "title")
    )
    changes: list[Change] = []
    for previous, state in zip(states, states[1:], strict=False):
        for field, label in FIELD_LABELS.items():
            old, new = getattr(previous, field), getattr(state, field)
            if (old or None) == (new or None):
                continue
            changes.append(
                Change(
                    field=field,
                    label=label,
                    old=_shown(field, old, chats),
                    new=_shown(field, new, chats),
                    after=previous.last_seen,
                    before=state.first_seen,
                )
            )
    changes.reverse()
    return changes


def similar_channels(channel: Channel) -> dict[str, Any] | None:
    """The last list of channels Telegram gave as similar to *channel*, with when each first appeared."""
    lists = list(channel.similar_lists.order_by("first_seen", "id"))
    if not lists:
        return None
    latest = lists[-1]
    first_listed: dict[int, datetime.datetime] = {}
    for row in lists:
        for telegram_id in row.similar_ids:
            first_listed.setdefault(telegram_id, row.first_seen)
    stored = {
        row.telegram_id: row
        for row in Channel.objects.filter(telegram_id__in=latest.similar_ids, is_user_account=False)
    }
    return {
        "entries": [
            {"channel": stored.get(telegram_id), "telegram_id": telegram_id, "first_listed": first_listed[telegram_id]}
            for telegram_id in latest.similar_ids
        ],
        "total": latest.total,
        "first_seen": latest.first_seen,
        "last_seen": latest.last_seen,
        "lists": len(lists),
        "dropped": len(first_listed) - len(latest.similar_ids),
    }


def listed_by(channel: Channel) -> list[Channel]:
    """The channels whose last similar-channels list holds *channel*, by title."""
    newest = (
        SimilarChannelList.objects.filter(channel=OuterRef("channel")).order_by("-first_seen", "-id").values("pk")[:1]
    )
    rows = SimilarChannelList.objects.filter(pk=Subquery(newest)).exclude(channel=channel)
    holders = [
        pk for pk, similar_ids in rows.values_list("channel_id", "similar_ids") if channel.telegram_id in similar_ids
    ]
    return list(Channel.objects.filter(pk__in=holders).order_by("title"))


def archived_copies(channel: Channel) -> list[WaybackLookup]:
    """The captures the Wayback Machine holds of *channel*'s own pages, the page before the preview."""
    order = {WaybackLookup.PAGE: 0, WaybackLookup.PREVIEW: 1}
    rows = channel.wayback_lookups.filter(message__isnull=True, captured_at__isnull=False)
    return sorted(rows, key=lambda row: order.get(row.kind, 2))


def subscriber_history(channel: Channel) -> dict[str, Any] | None:
    """The subscriber counts of *channel*: the ``first`` and the ``last`` one, and, once the count has changed, the
    ``points`` of the page's chart (``webapp/js/subscriber_chart.js``), each count at the first and the last crawl that
    saw it, in milliseconds as JavaScript dates are."""
    rows = list(channel.subscriber_counts.order_by("first_seen", "id"))
    if not rows:
        return None
    points = [
        {"x": round(seen.timestamp() * 1000), "y": row.count}
        for row in rows
        for seen in sorted({row.first_seen, row.last_seen})
    ]
    return {"first": rows[0], "last": rows[-1], "points": points if len(rows) > 1 else []}


def channel_history(channel: Channel) -> dict[str, Any] | None:
    """Everything recorded of *channel* over the crawls, for its page; None when there is nothing."""
    states = list(channel.states.order_by("first_seen", "id"))
    subscribers = subscriber_history(channel)
    similar = similar_channels(channel)
    holders = listed_by(channel)
    archived = archived_copies(channel)
    if not (states or subscribers or similar or holders or archived):
        return None
    return {
        "archived": archived,
        "since": states[0].first_seen if states else None,
        "checked": states[-1].last_seen if states else None,
        "changes": state_changes(states),
        "subscribers": subscribers,
        "similar": similar,
        "listed_by": holders,
    }
