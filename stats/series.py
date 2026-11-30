"""The home page's month-by-month figures, as functions of a scope.

The views (``stats.views``) serve them one panel at a time; an export (``network.activity_layer``) writes them all
for its own channels and dates. Both read the :data:`PANELS` below, so a figure has one definition.

A :class:`Series` is one figure per month. It is computed two ways: ``plain`` for the whole scope, and ``lines``
for the labels of a group (:class:`stats.split.LabelSplit`), from channel-day ``rows`` that do not depend on the
group, so one query serves every split. A :class:`Panel` is what the page draws together: one series, or two
readings of the same thing.
"""

import datetime
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from statistics import median
from typing import Any

from django.db import models
from django.db.models import Avg, Count, Sum
from django.db.models.functions import TruncDate, TruncMonth
from django.utils import timezone

from stats.split import LabelSplit, Line
from webapp.models import Message, MessageReaction
from webapp.utils.emoji import emoji_present

import pandas as pd

#: Emoji the unsplit Reactions chart stacks; the others are left off the chart (never off the files).
TOP_EMOJI = 8
#: Telegram added reactions on 30 December 2021: before, a rate of 0 would mean nothing.
REACTIONS_FIRST_MONTH = "2022-01"


@dataclass(frozen=True)
class Scope:
    """The messages a set of series counts: those of ``channel_pks`` (a list, or a queryset of pks) that are
    alive, dated and inside their channel's in-target periods (``network.utils.channel_cutoff_q``), and inside
    the inclusive local days ``start`` … ``end`` when given."""

    channel_pks: Any
    start: datetime.date | None = None
    end: datetime.date | None = None

    def q(self, prefix: str = "") -> models.Q:
        """What puts a message in the scope, reached through *prefix* from another model (``message__``)."""
        from network.utils import channel_cutoff_q, make_date_q

        cutoff = (
            channel_cutoff_q(channel_field=f"{prefix}channel", date_field=f"{prefix}date")
            if prefix
            else channel_cutoff_q()
        )
        return (
            models.Q(
                **{f"{prefix}channel__in": self.channel_pks, f"{prefix}date__isnull": False, f"{prefix}is_lost": False}
            )
            & cutoff
            & make_date_q(self.start, self.end, field=f"{prefix}date")
        )

    def messages(self) -> models.QuerySet[Message]:
        return Message.objects.filter(self.q())

    def reactions(self) -> models.QuerySet[MessageReaction]:
        """The per-emoji reaction counts of the scope's messages."""
        return MessageReaction.objects.filter(self.q("message__"))

    def spine(self) -> list[str]:
        """Every ``YYYY-MM`` from the scope's first message to its last, in local time."""
        span = self.messages().aggregate(first=models.Min("date"), last=models.Max("date"))
        if not span["first"] or not span["last"]:
            return []
        first, last = (timezone.localtime(span[key]).strftime("%Y-%m") for key in ("first", "last"))
        return pd.period_range(start=first, end=last, freq="M").strftime("%Y-%m").tolist()


def medians_by_month(values: Iterable[tuple[Any, float]], spine: list[str]) -> list[float | None]:
    """The median of each month's ``(month, value)`` pairs — one per channel, or per post — over *spine*.

    ``None``, not 0, for a month with no value: nothing is typical of it.
    """
    by_month: dict[str, list[float]] = {}
    for month, value in values:
        by_month.setdefault(month.strftime("%Y-%m"), []).append(value)
    return [round(median(by_month[month]), 1) if month in by_month else None for month in spine]


def channel_mean_medians(messages: models.QuerySet[Message], spine: list[str]) -> list[float | None]:
    """The median across a month's channels of each one's mean views per post (*messages* carry ``month``)."""
    rows = messages.filter(views__isnull=False).values("month", "channel_id").annotate(mean_views=Avg("views"))
    return medians_by_month(((row["month"], row["mean_views"]) for row in rows.order_by()), spine)


def own_posts(messages: models.QuerySet[Message], when: str) -> dict[tuple, list[int]]:
    """``{(when, channel, post): [views, reactions]}`` of the own posts with views, an album being one post.

    Telegram puts an album's reactions on a single message while every message carries views, so counting
    messages would read an album of five at a fifth of its rate. Its views are its best-seen message's.
    """
    from network.near_copies import forward_header_q

    rows = (
        messages.filter(~forward_header_q(), views__gt=0)
        .values_list(when, "channel_id", "grouped_id", "pk", "views", "total_reactions")
        .order_by()
    )
    posts: dict[tuple, list[int]] = {}
    for moment, channel_id, grouped_id, pk, views, reactions in rows:
        album = ("album", grouped_id) if grouped_id is not None else ("post", pk)
        post = posts.setdefault((moment, channel_id, album), [0, 0])
        post[0] = max(post[0], views)
        post[1] += reactions
    return posts


def reaction_rates(
    messages: models.QuerySet[Message], spine: list[str], typical_unit: Callable[[tuple], Any]
) -> tuple[list[float | None], list[float | None]]:
    """Reactions per 1,000 views of the own posts in *messages* (carrying ``month``): of all of them together,
    and the median over ``typical_unit(key)`` — the channel, or the post, of a ``(month, channel, post)`` key."""
    by_unit: dict[tuple, list[int]] = {}
    by_month: dict[str, list[int]] = {}
    for key, (views, reactions) in own_posts(messages, "month").items():
        month = key[0]
        for totals in (
            by_unit.setdefault((month, typical_unit(key)), [0, 0]),
            by_month.setdefault(month.strftime("%Y-%m"), [0, 0]),
        ):
            totals[0] += views
            totals[1] += reactions
    overall = [
        round(1000 * by_month[month][1] / by_month[month][0], 1) if month in by_month else None for month in spine
    ]
    rates = ((month, 1000 * reactions / views) for (month, _unit), (views, reactions) in by_unit.items())
    return overall, medians_by_month(rates, spine)


# ── Channel-day rows: what the split lines are added up from ─────────────────────────────────────────────────


def _day_values(annotation: Any) -> Callable[[models.QuerySet[Message]], list[tuple]]:
    def rows(messages: models.QuerySet[Message]) -> list[tuple]:
        days = messages.order_by().values("channel_id", "day").annotate(value=annotation)
        return list(days.values_list("channel_id", "day", "value"))

    return rows


def _active_days(messages: models.QuerySet[Message]) -> list[tuple]:
    return list(messages.order_by().values_list("channel_id", "day").distinct())


def _day_views(kind: Callable[[], models.Q] | None = None) -> Callable[[models.QuerySet[Message]], list[tuple]]:
    """``(channel, day, total views, posts with a view count)`` rows, of every post or of one *kind*."""

    def rows(messages: models.QuerySet[Message]) -> list[tuple]:
        if kind is not None:
            messages = messages.filter(kind())
        days = messages.filter(views__isnull=False).order_by().values("channel_id", "day")
        return list(
            days.annotate(total=Sum("views"), posts=Count("id")).values_list("channel_id", "day", "total", "posts")
        )

    return rows


def _day_reaction_rates(messages: models.QuerySet[Message]) -> list[tuple]:
    return [
        (channel_id, day, 1000 * reactions, views)
        for (day, channel_id, _post), (views, reactions) in own_posts(messages, "day").items()
    ]


def _own_q() -> models.Q:
    from network.near_copies import forward_header_q

    return ~forward_header_q()


def _forward_q() -> models.Q:
    from network.near_copies import forward_header_q

    return forward_header_q()


#: ``source`` of a series → its channel-day rows. Two series reading the same rows (a mean and a median) share
#: a source, so a caller computing both runs one query (:func:`day_rows`).
SOURCES: dict[str, Callable[[models.QuerySet[Message]], list[tuple]]] = {
    "messages": _day_values(Count("id")),
    "active": _active_days,
    "forwards": _day_values(Count("id", filter=models.Q(forwarded_from__isnull=False))),
    "views": _day_values(Sum("views", default=0)),
    "post_views": _day_views(),
    "own_views": _day_views(_own_q),
    "forwarded_views": _day_views(_forward_q),
    "reactions": _day_values(Sum("total_reactions")),
    "reaction_rates": _day_reaction_rates,
}


def with_day(messages: models.QuerySet[Message]) -> models.QuerySet[Message]:
    return messages.annotate(day=TruncDate("date"))


def with_month(messages: models.QuerySet[Message]) -> models.QuerySet[Message]:
    return messages.annotate(month=TruncMonth("date"))


def day_rows(source: str, messages: models.QuerySet[Message], cache: dict[str, list[tuple]]) -> list[tuple]:
    """The rows of *source* over *messages* (carrying ``day``), computed once per *cache*."""
    if source not in cache:
        cache[source] = SOURCES[source](messages)
    return cache[source]


# ── Series ───────────────────────────────────────────────────────────────────────────────────────────────────


def _monthly(messages: models.QuerySet[Message], annotation: Any, spine: list[str]) -> list[Any]:
    rows = messages.values("month").annotate(value=annotation).order_by()
    by_month = {row["month"].strftime("%Y-%m"): row["value"] for row in rows}
    return [by_month.get(month, 0) for month in spine]


@dataclass(frozen=True)
class Series:
    """One figure per month.

    ``key`` names its column in the files, ``label`` its line when a panel draws two. ``plain(messages, spine)``
    is the figure over every message (carrying ``month``); ``combine`` names how a label's line is made from the
    ``source`` rows: ``sums``, ``channel_counts``, ``ratios`` or ``medians`` of :class:`~stats.split.LabelSplit`.
    """

    key: str
    label: str
    source: str
    combine: str
    plain: Callable[[models.QuerySet[Message], list[str]], list[Any]]

    def lines(self, rows: list[tuple], split: LabelSplit) -> list[Line]:
        return getattr(split, self.combine)(rows)


def _plain_reaction_rate(index: int) -> Callable[[models.QuerySet[Message], list[str]], list[Any]]:
    return lambda messages, spine: reaction_rates(messages, spine, lambda post: post[1])[index]


def _plain_kind_median(kind: Callable[[], models.Q]) -> Callable[[models.QuerySet[Message], list[str]], list[Any]]:
    return lambda messages, spine: channel_mean_medians(messages.filter(kind()), spine)


MESSAGES = Series(
    "messages", "messages", "messages", "sums", lambda messages, spine: _monthly(messages, Count("id"), spine)
)
ACTIVE_CHANNELS = Series(
    "active_channels",
    "active channels",
    "active",
    "channel_counts",
    lambda messages, spine: _monthly(messages, Count("channel", distinct=True), spine),
)
FORWARDS = Series(
    "forwards",
    "forwards",
    "forwards",
    "sums",
    lambda messages, spine: _monthly(messages, Count("id", filter=models.Q(forwarded_from__isnull=False)), spine),
)
VIEWS = Series(
    "views", "views", "views", "sums", lambda messages, spine: _monthly(messages, Sum("views", default=0), spine)
)
VIEWS_PER_POST_MEAN = Series(
    "views_per_post_mean",
    "mean of all posts",
    "post_views",
    "ratios",
    lambda messages, spine: _monthly(messages, Avg("views", default=0), spine),
)
VIEWS_PER_POST_MEDIAN = Series(
    "views_per_post_median", "median of active channels", "post_views", "medians", channel_mean_medians
)
OWN_VIEWS_MEDIAN = Series("own_views_per_post_median", "own posts", "own_views", "medians", _plain_kind_median(_own_q))
FORWARDED_VIEWS_MEDIAN = Series(
    "forwarded_views_per_post_median", "forwards", "forwarded_views", "medians", _plain_kind_median(_forward_q)
)
REACTIONS = Series(
    "reactions",
    "reactions",
    "reactions",
    "sums",
    lambda messages, spine: _monthly(messages, Sum("total_reactions", default=0), spine),
)
REACTION_RATE = Series("reactions_per_1000_views", "all own posts", "reaction_rates", "ratios", _plain_reaction_rate(0))
REACTION_RATE_MEDIAN = Series(
    "reactions_per_1000_views_median",
    "median of active channels",
    "reaction_rates",
    "medians",
    _plain_reaction_rate(1),
)


# ── Panels ───────────────────────────────────────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Panel:
    """What the page draws together: ``series`` on one axis (``y_label``), one chart each when split by label
    (``split_y_label``, when the axis then reads differently). ``first_month`` leaves earlier months off."""

    id: str
    title: str
    icon: str
    url_name: str
    y_label: str
    series: tuple[Series, ...]
    description: str
    split_y_label: str = ""
    first_month: str = ""

    def months(self, spine: list[str]) -> list[str]:
        return [month for month in spine if month >= self.first_month]


PANELS: tuple[Panel, ...] = (
    Panel(
        "messages-history",
        "Messages",
        "bi-bar-chart-line",
        "messages-history-data",
        "messages",
        (MESSAGES,),
        "Total number of messages posted by monitored channels each month.",
    ),
    Panel(
        "active-channels-history",
        "Active channels",
        "bi-broadcast",
        "active-channels-history-data",
        "active channels",
        (ACTIVE_CHANNELS,),
        "Number of distinct monitored channels that posted at least one message each month.",
    ),
    Panel(
        "forwards-history",
        "Forwards",
        "bi-forward",
        "forwards-history-data",
        "forwards",
        (FORWARDS,),
        "Number of messages forwarded from other monitored channels each month. A proxy for cross-channel "
        "amplification activity.",
    ),
    Panel(
        "views-history",
        "Views",
        "bi-eye",
        "views-history-data",
        "views",
        (VIEWS,),
        "Sum of view counts across all messages posted by monitored channels each month.",
    ),
    Panel(
        "avg-involvement-history",
        "Views per post: mean and median",
        "bi-graph-up",
        "avg-involvement-history-data",
        "avg views",
        (VIEWS_PER_POST_MEAN, VIEWS_PER_POST_MEDIAN),
        "Views per post of monitored channels each month, read two ways: the mean of all posts, where channels "
        "that post a lot weigh more, and the median of active channels, where each channel counts once through "
        "its own mean. Posts keep gaining views for months, so the latest months read low. Split by label, each "
        "reading has its own chart.",
        split_y_label="views per post",
    ),
    Panel(
        "own-forwarded-views-history",
        "Views per post: own posts and forwards",
        "bi-layers",
        "own-forwarded-views-history-data",
        "views per post",
        (OWN_VIEWS_MEDIAN, FORWARDED_VIEWS_MEDIAN),
        "The median channel's views per post each month, its own posts apart from the posts it forwards. Each "
        "channel counts once through its own mean of that kind of post.",
        split_y_label="median channel's views per post",
    ),
    Panel(
        "reactions-history",
        "Reactions",
        "bi-emoji-smile",
        "reactions-history-data",
        "reactions",
        (REACTIONS,),
        "Total reactions to messages posted by monitored channels each month, broken down by the eight most-used "
        "emojis. Custom and sticker reactions are aggregated together under the 'custom' bucket.",
    ),
    Panel(
        "reaction-rate-history",
        "Reactions per 1,000 views",
        "bi-hand-thumbs-up",
        "reaction-rate-history-data",
        "reactions per 1,000 views",
        (REACTION_RATE, REACTION_RATE_MEDIAN),
        "How often a view turns into a reaction, on monitored channels' own posts (forwards left out, an album "
        "counted as one post): all own posts together, and the median channel. It starts in 2022, when Telegram "
        "added reactions. Reactions come faster than views, so the latest months read high until their posts have "
        "aged. Split by label, each reading has its own chart.",
        first_month=REACTIONS_FIRST_MONTH,
    ),
)
PANELS_BY_URL: dict[str, Panel] = {panel.url_name: panel for panel in PANELS}


def split_charts(panel: Panel, messages: models.QuerySet[Message], split: LabelSplit) -> list[dict[str, Any]]:
    """The ``{"title", "lines"}`` of each chart of *panel* split by label, from *messages* carrying ``day``."""
    cache: dict[str, list[tuple]] = {}
    return [
        {
            "title": series.label if len(panel.series) > 1 else "",
            "lines": series.lines(day_rows(series.source, messages, cache), split),
        }
        for series in panel.series
    ]


def emoji_totals(scope: Scope) -> list[tuple[str, int]]:
    """``(stored emoji, reactions)`` of the scope, most used first."""
    rows = scope.reactions().values("emoji").annotate(total=Sum("count")).order_by("-total", "emoji")
    return [(row["emoji"], row["total"]) for row in rows]


def emoji_series(scope: Scope, spine: list[str], emoji: list[str] | None = None) -> list[dict[str, Any]]:
    """``{"emoji", "values"}`` per emoji over *spine*: the ``TOP_EMOJI`` most used of the scope, or *emoji* (as
    stored). The label is the emoji as browsers draw it (``emoji_present``)."""
    chosen = [name for name, _total in emoji_totals(scope)[:TOP_EMOJI]] if emoji is None else emoji
    if not chosen:
        return []
    monthly = (
        scope.reactions()
        .filter(emoji__in=chosen)
        .annotate(month=TruncMonth("message__date"))
        .values("month", "emoji")
        .annotate(total=Sum("count"))
        .order_by()
    )
    values: dict[tuple[str, str], int] = {}
    for row in monthly:
        values[(row["emoji"], row["month"].strftime("%Y-%m"))] = int(row["total"])
    return [
        {"emoji": emoji_present(name), "values": [values.get((name, month), 0) for month in spine]} for name in chosen
    ]
