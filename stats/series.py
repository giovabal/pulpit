"""The home page's month-by-month figures, as functions of a scope.

The views (``stats.views``) serve them one panel at a time; an export (``network.activity_layer``) writes them all
for its own channels and dates. Both read the :data:`PANELS` below, so a figure has one definition.

A :class:`Series` is one figure per month. It is computed two ways: ``plain`` for the whole scope, and ``lines``
for the labels of a group (:class:`stats.split.LabelSplit`), from channel-day rows that do not depend on the
group, so one query serves every split (:class:`Facts`). A :class:`Panel` is what the page draws together: one
series, several readings of the same thing, or the parts of a whole.
"""

import datetime
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from statistics import median
from typing import Any

from django.db import models
from django.db.models import Avg, Count, Max, Min, Sum
from django.db.models.functions import Coalesce, TruncDate, TruncMonth
from django.db.models.lookups import LessThan
from django.utils import timezone

from stats.split import LabelSplit, Line, top_share
from webapp.models import Message, MessageReaction
from webapp.utils.emoji import emoji_present

import pandas as pd

#: Emoji the unsplit Reactions chart stacks; the others are left off the chart (never off the files).
TOP_EMOJI = 8
#: Telegram added reactions on 30 December 2021: before, a rate of 0 would mean nothing.
REACTIONS_FIRST_MONTH = "2022-01"
#: A channel has gone silent when it posts nothing in this many months after its last post; the same number of
#: months at the end of a chart cannot tell yet, and are left empty.
SILENT_MONTHS = 3
#: Concentration of views: the part of the channels whose views are set against everybody's, and the channels
#: with views a month needs for the figure (with fewer, one channel is a tenth of them or more).
TOP_CHANNELS_SHARE = 0.1
CONCENTRATION_MIN_CHANNELS = 10
#: Views, shares and reactions keep growing after a post is published, and a stored count is the one of the day it
#: was last read: read at this age or later, little of it is missing (docs/activity.md § Counts read too early).
#: ``stats.settling`` measures it on a project's own posts, and a saved calibration sets another for an export.
SETTLED_AFTER_DAYS = 45
#: A month is provisional when more than this part of its posts had their counts read before that age. A convention.
PROVISIONAL_SHARE = 0.1
#: Decimals of a share (a fraction from 0 to 1), and of every other mean, median and rate.
SHARE_DECIMALS = 4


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
    """``{(when, channel, post): [views, reactions, shares]}`` of the own posts with views, an album being one
    post.

    Telegram puts an album's reactions on a single message while every message carries views, so counting
    messages would read an album of five at a fifth of its rate. Its views are its best-seen message's, and its
    shares (Telegram's own count of how often a message was forwarded, anywhere) its most shared message's.
    """
    from network.near_copies import forward_header_q

    rows = (
        messages.filter(~forward_header_q(), views__gt=0)
        .values_list(when, "channel_id", "grouped_id", "pk", "views", "total_reactions", "forwards")
        .order_by()
    )
    posts: dict[tuple, list[int]] = {}
    for moment, channel_id, grouped_id, pk, views, reactions, shares in rows:
        album = ("album", grouped_id) if grouped_id is not None else ("post", pk)
        post = posts.setdefault((moment, channel_id, album), [0, 0, 0])
        post[0] = max(post[0], views)
        post[1] += reactions
        post[2] = max(post[2], shares or 0)
    return posts


def post_rates(
    posts: dict[tuple, list[int]], spine: list[str], typical_unit: Callable[[tuple], Any], figure: int
) -> tuple[list[float | None], list[float | None]]:
    """A figure of own posts per 1,000 views — ``figure`` 1 for reactions, 2 for shares — from ``own_posts`` keyed
    by month: of all the posts together, and the median over ``typical_unit(key)``, the channel or the post of a
    ``(month, channel, post)`` key."""
    by_unit: dict[tuple, list[int]] = {}
    by_month: dict[str, list[int]] = {}
    for key, post in posts.items():
        month = key[0]
        for totals in (
            by_unit.setdefault((month, typical_unit(key)), [0, 0]),
            by_month.setdefault(month.strftime("%Y-%m"), [0, 0]),
        ):
            totals[0] += post[0]
            totals[1] += post[figure]
    overall = [
        round(1000 * by_month[month][1] / by_month[month][0], 1) if month in by_month else None for month in spine
    ]
    rates = ((month, 1000 * count / views) for (month, _unit), (views, count) in by_unit.items())
    return overall, medians_by_month(rates, spine)


def reaction_rates(
    messages: models.QuerySet[Message], spine: list[str], typical_unit: Callable[[tuple], Any]
) -> tuple[list[float | None], list[float | None]]:
    """Reactions per 1,000 views of the own posts in *messages* (carrying ``month``): of all of them together,
    and the median over ``typical_unit``."""
    return post_rates(own_posts(messages, "month"), spine, typical_unit, 1)


# ── The age of the counts ────────────────────────────────────────────────────────────────────────────────────


class DaysBetween(models.Func):
    """Days from the second moment to the first, in the database's own arithmetic: subtracting two dates through
    Django calls back into Python for every row on SQLite."""

    arity = 2
    output_field = models.FloatField()
    template = "(EXTRACT(EPOCH FROM (%(expressions)s)) / 86400.0)"
    arg_joiner = " - "

    def as_sqlite(self, compiler: Any, connection: Any, **extra: Any) -> tuple[str, Any]:
        return self.as_sql(
            compiler, connection, template="(julianday(%(expressions)s))", arg_joiner=") - julianday(", **extra
        )

    def as_mysql(self, compiler: Any, connection: Any, **extra: Any) -> tuple[str, Any]:
        # TIMESTAMPDIFF counts from its first moment to its second.
        template = "(-TIMESTAMPDIFF(SECOND, %(expressions)s) / 86400.0)"
        return self.as_sql(compiler, connection, template=template, arg_joiner=", ", **extra)

    def as_oracle(self, compiler: Any, connection: Any, **extra: Any) -> tuple[str, Any]:
        template = "(CAST(%(expressions)s AS DATE))"
        return self.as_sql(compiler, connection, template=template, arg_joiner=" AS DATE) - CAST(", **extra)


def read_early() -> LessThan:
    """Whether a post's counts were last read — by a refresh, else as it was stored — before they had settled."""
    read_at = Coalesce("stats_refreshed_at", "_created")
    return LessThan(DaysBetween(read_at, "date"), float(SETTLED_AFTER_DAYS))


def provisional_months(facts: "Facts", spine: list[str]) -> list[str]:
    """The months of *spine* in which too many posts had their counts read early (:data:`PROVISIONAL_SHARE`)."""
    shares = READ_EARLY_SHARE.whole(facts, spine)
    return [
        month for month, share in zip(spine, shares, strict=True) if share is not None and share > PROVISIONAL_SHARE
    ]


def refresh_dates(months: list[str], today: datetime.date) -> dict[str, str | None]:
    """When to refresh the posts of the provisional *months*: ``refresh_from`` … ``refresh_to`` are the days whose
    posts are old enough *today* for a refresh to settle their counts (``refresh_to`` None when none is), and
    ``settled_on`` the day from which the youngest of the others are (None when none is left)."""
    if not months:
        return {"refresh_from": None, "refresh_to": None, "settled_on": None}
    first = datetime.date.fromisoformat(f"{months[0]}-01")
    last = min(pd.Period(months[-1], freq="M").end_time.date(), today)
    wait = datetime.timedelta(days=SETTLED_AFTER_DAYS)
    old_enough = min(last, today - wait)
    return {
        "refresh_from": first.isoformat(),
        "refresh_to": old_enough.isoformat() if old_enough >= first else None,
        "settled_on": (last + wait).isoformat() if last > old_enough else None,
    }


# ── Channel-day rows: what the split lines are added up from ─────────────────────────────────────────────────


def with_day(messages: models.QuerySet[Message]) -> models.QuerySet[Message]:
    return messages.annotate(day=TruncDate("date"))


def with_month(messages: models.QuerySet[Message]) -> models.QuerySet[Message]:
    return messages.annotate(month=TruncMonth("date"))


class Facts:
    """What the series of one scope are computed from, each piece once: its messages by local ``day`` and by
    local ``month``, and the rows of each :data:`SOURCES` entry."""

    def __init__(self, scope: Scope) -> None:
        self.scope = scope
        self.by_day = with_day(scope.messages())
        self.by_month = with_month(scope.messages())
        self._memo: dict[str, Any] = {}

    def memo(self, key: str, compute: Callable[["Facts"], Any]) -> Any:
        if key not in self._memo:
            self._memo[key] = compute(self)
        return self._memo[key]

    def rows(self, source: str) -> list[tuple]:
        """The channel-day rows of *source*: two series reading the same rows (a mean and a median) run one
        query."""
        return self.memo(f"rows:{source}", SOURCES[source])


def _day_values(annotation: Any) -> Callable[[Facts], list[tuple]]:
    def rows(facts: Facts) -> list[tuple]:
        days = facts.by_day.order_by().values("channel_id", "day").annotate(value=annotation)
        return list(days.values_list("channel_id", "day", "value"))

    return rows


def _active_days(facts: Facts) -> list[tuple]:
    return list(facts.by_day.order_by().values_list("channel_id", "day").distinct())


def _own_q() -> models.Q:
    from network.near_copies import forward_header_q

    return ~forward_header_q()


def _forward_q() -> models.Q:
    from network.near_copies import forward_header_q

    return forward_header_q()


def _day_views(kind: Callable[[], models.Q] | None = None) -> Callable[[Facts], list[tuple]]:
    """``(channel, day, total views, posts with a view count)`` rows, of every post or of one *kind*."""

    def rows(facts: Facts) -> list[tuple]:
        messages = facts.by_day if kind is None else facts.by_day.filter(kind())
        days = messages.filter(views__isnull=False).order_by().values("channel_id", "day")
        return list(
            days.annotate(total=Sum("views"), posts=Count("id")).values_list("channel_id", "day", "total", "posts")
        )

    return rows


def _day_read_early(facts: Facts) -> list[tuple]:
    """``(channel, day, posts whose counts were read early, posts with a view count)`` rows."""
    days = facts.by_day.filter(views__isnull=False).order_by().values("channel_id", "day")
    return list(
        days.annotate(early=Count("id", filter=read_early()), posts=Count("id")).values_list(
            "channel_id", "day", "early", "posts"
        )
    )


def _day_post_rates(figure: int) -> Callable[[Facts], list[tuple]]:
    def rows(facts: Facts) -> list[tuple]:
        posts = facts.memo("own_posts:day", lambda f: own_posts(f.by_day, "day"))
        return [(channel_id, day, 1000 * post[figure], post[0]) for (day, channel_id, _post), post in posts.items()]

    return rows


#: What a post is, by where it comes from: the four parts add up to every message.
POST_KINDS: tuple[str, ...] = ("own", "inside", "outside", "unplaced")


def post_kind_filters(scope: Scope) -> dict[str, models.Q]:
    """``{kind: Q}`` of :data:`POST_KINDS`: a post of the channel's own (no forward header), a forward from a
    channel of the scope (the channel itself included), from a stored channel outside it, or from a source
    that cannot be placed (a private channel, a hidden account, a channel not stored)."""
    stored = models.Q(forwarded_from__isnull=False)
    inside = models.Q(forwarded_from__in=scope.channel_pks)
    return {"own": _own_q(), "inside": inside, "outside": stored & ~inside, "unplaced": _forward_q() & ~stored}


def _day_kinds(facts: Facts) -> list[tuple]:
    counts = {kind: Count("id", filter=q) for kind, q in post_kind_filters(facts.scope).items()}
    days = facts.by_day.order_by().values("channel_id", "day").annotate(total=Count("id"), **counts)
    return list(days.values_list("channel_id", "day", *POST_KINDS, "total"))


def _day_kind(kind: str) -> Callable[[Facts], list[tuple]]:
    column = 2 + POST_KINDS.index(kind)
    return lambda facts: [(row[0], row[1], row[column], row[-1]) for row in facts.memo("kinds:day", _day_kinds)]


def _local_day(moment: datetime.datetime) -> datetime.date:
    return timezone.localtime(moment).date()


def _spans(scope: Scope) -> dict[int, tuple[datetime.datetime, datetime.datetime]]:
    rows = scope.messages().order_by().values("channel_id").annotate(first=Min("date"), last=Max("date"))
    return {row["channel_id"]: (row["first"], row["last"]) for row in rows}


def _channel_ends(end: int) -> Callable[[Facts], list[tuple]]:
    """``(channel, local day)`` of each channel's first (``end`` 0) or last (1) post in the scope, kept only when
    it is its first or last counted post at all: with a date window, a channel that posted before the window
    is not new in it, and one that posts after it has not gone silent."""

    def rows(facts: Facts) -> list[tuple]:
        scope = facts.scope
        inside = facts.memo("spans", lambda f: _spans(f.scope))
        if scope.start is None and scope.end is None:
            overall = inside
        else:
            overall = facts.memo("spans:overall", lambda f: _spans(Scope(f.scope.channel_pks)))
        return [
            (channel_id, _local_day(span[end]))
            for channel_id, span in inside.items()
            if overall.get(channel_id, span)[end] == span[end]
        ]

    return rows


#: ``source`` of a series → its channel-day rows over a :class:`Facts`.
SOURCES: dict[str, Callable[[Facts], list[tuple]]] = {
    "messages": _day_values(Count("id")),
    "active": _active_days,
    "forwards": _day_values(Count("id", filter=models.Q(forwarded_from__isnull=False))),
    "views": _day_values(Sum("views", default=0)),
    "post_views": _day_views(),
    "own_views": _day_views(_own_q),
    "forwarded_views": _day_views(_forward_q),
    "reactions": _day_values(Sum("total_reactions")),
    "read_early": _day_read_early,
    "reaction_rates": _day_post_rates(1),
    "share_rates": _day_post_rates(2),
    "first_posts": _channel_ends(0),
    "last_posts": _channel_ends(1),
    **{f"kind_{kind}": _day_kind(kind) for kind in POST_KINDS},
}


# ── Series ───────────────────────────────────────────────────────────────────────────────────────────────────


def _monthly(messages: models.QuerySet[Message], annotation: Any, spine: list[str]) -> list[Any]:
    rows = messages.values("month").annotate(value=annotation).order_by()
    by_month = {row["month"].strftime("%Y-%m"): row["value"] for row in rows}
    return [by_month.get(month, 0) for month in spine]


def _before_silence(rows: list[tuple], spine: list[str]) -> list[tuple]:
    """The last posts that are followed by ``SILENT_MONTHS`` months of the chart: the others cannot tell yet."""
    known = set(spine[:-SILENT_MONTHS])
    return [row for row in rows if row[1].strftime("%Y-%m") in known]


@dataclass(frozen=True)
class Series:
    """One figure per month.

    ``key`` names its column in the files, ``label`` its line when a panel draws several. ``plain(facts, spine)``
    is the figure over the whole scope; ``combine`` names how a label's line is made from the ``source`` rows —
    ``sums``, ``channel_counts``, ``ratios``, ``medians``, ``sum_medians`` or ``top_shares`` of
    :class:`~stats.split.LabelSplit`, called with ``options`` — after ``prepare(rows, spine)`` when the rows
    kept depend on the chart's months. The last ``censor_last`` months are left empty either way. ``decimals``
    is what the files round it to.
    """

    key: str
    label: str
    source: str
    combine: str
    plain: Callable[[Facts, list[str]], list[Any]]
    options: tuple[tuple[str, Any], ...] = ()
    decimals: int = 1
    censor_last: int = 0
    prepare: Callable[[list[tuple], list[str]], list[tuple]] | None = None

    def _censored(self, values: list[Any]) -> list[Any]:
        if not self.censor_last:
            return values
        kept = max(0, len(values) - self.censor_last)
        return [*values[:kept], *([None] * (len(values) - kept))]

    def whole(self, facts: Facts, spine: list[str]) -> list[Any]:
        """The figure over the whole scope, on *spine*."""
        return self._censored(self.plain(facts, spine))

    def lines(self, facts: Facts, split: LabelSplit) -> list[Line]:
        """The figure of each label of *split*."""
        rows = facts.rows(self.source)
        if self.prepare is not None:
            rows = self.prepare(rows, list(split.spine))
        drawn = getattr(split, self.combine)(rows, **dict(self.options))
        return [{**line, "values": self._censored(line["values"])} for line in drawn]


def _plain_post_rate(figure: int, index: int) -> Callable[[Facts, list[str]], list[Any]]:
    def plain(facts: Facts, spine: list[str]) -> list[Any]:
        posts = facts.memo("own_posts:month", lambda f: own_posts(f.by_month, "month"))
        return post_rates(posts, spine, lambda post: post[1], figure)[index]

    return plain


def _plain_kind_median(kind: Callable[[], models.Q]) -> Callable[[Facts, list[str]], list[Any]]:
    return lambda facts, spine: channel_mean_medians(facts.by_month.filter(kind()), spine)


def _plain_kind_share(kind: str) -> Callable[[Facts, list[str]], list[Any]]:
    def plain(facts: Facts, spine: list[str]) -> list[Any]:
        q = post_kind_filters(facts.scope)[kind]
        rows = facts.by_month.values("month").annotate(part=Count("id", filter=q), total=Count("id")).order_by()
        shares = {
            row["month"].strftime("%Y-%m"): round(row["part"] / row["total"], SHARE_DECIMALS)
            for row in rows
            if row["total"]
        }
        return [shares.get(month) for month in spine]

    return plain


def _plain_read_early(facts: Facts, spine: list[str]) -> list[Any]:
    rows = (
        facts.by_month.filter(views__isnull=False)
        .values("month")
        .annotate(early=Count("id", filter=read_early()), posts=Count("id"))
        .order_by()
    )
    shares = {row["month"].strftime("%Y-%m"): round(row["early"] / row["posts"], SHARE_DECIMALS) for row in rows}
    return [shares.get(month) for month in spine]


def _plain_channel_count(source: str, prepare: Any = None) -> Callable[[Facts, list[str]], list[Any]]:
    def plain(facts: Facts, spine: list[str]) -> list[Any]:
        rows = facts.rows(source)
        if prepare is not None:
            rows = prepare(rows, spine)
        counts = Counter(day.strftime("%Y-%m") for _channel, day in rows)
        return [counts.get(month, 0) for month in spine]

    return plain


def _channel_month_totals(facts: Facts, annotation: Any) -> dict[str, list[float]]:
    rows = facts.by_month.values("month", "channel_id").annotate(value=annotation).order_by()
    by_month: dict[str, list[float]] = {}
    for row in rows:
        by_month.setdefault(row["month"].strftime("%Y-%m"), []).append(row["value"] or 0)
    return by_month


def _plain_messages_per_channel(facts: Facts, spine: list[str]) -> list[Any]:
    by_month = _channel_month_totals(facts, Count("id"))
    return [round(median(by_month[month]), 1) if month in by_month else None for month in spine]


def _plain_top_views_share(facts: Facts, spine: list[str]) -> list[Any]:
    by_month = _channel_month_totals(facts, Sum("views"))
    return [
        top_share(by_month.get(month, ()), TOP_CHANNELS_SHARE, CONCENTRATION_MIN_CHANNELS, SHARE_DECIMALS)
        for month in spine
    ]


_SHARE = (("decimals", SHARE_DECIMALS),)

MESSAGES = Series(
    "messages", "messages", "messages", "sums", lambda facts, spine: _monthly(facts.by_month, Count("id"), spine)
)
ACTIVE_CHANNELS = Series(
    "active_channels",
    "active channels",
    "active",
    "channel_counts",
    lambda facts, spine: _monthly(facts.by_month, Count("channel", distinct=True), spine),
)
NEW_CHANNELS = Series(
    "new_channels", "new channels", "first_posts", "channel_counts", _plain_channel_count("first_posts")
)
SILENT_CHANNELS = Series(
    "silent_channels",
    "gone silent",
    "last_posts",
    "channel_counts",
    _plain_channel_count("last_posts", _before_silence),
    censor_last=SILENT_MONTHS,
    prepare=_before_silence,
)
MESSAGES_PER_CHANNEL = Series(
    "messages_per_channel_median", "median channel", "messages", "sum_medians", _plain_messages_per_channel
)
FORWARDS = Series(
    "forwards",
    "forwards",
    "forwards",
    "sums",
    lambda facts, spine: _monthly(facts.by_month, Count("id", filter=models.Q(forwarded_from__isnull=False)), spine),
)
OWN_POSTS_SHARE = Series(
    "own_posts_share", "own posts", "kind_own", "ratios", _plain_kind_share("own"), _SHARE, SHARE_DECIMALS
)
FORWARDS_INSIDE_SHARE = Series(
    "forwards_inside_share",
    "forwards from the network",
    "kind_inside",
    "ratios",
    _plain_kind_share("inside"),
    _SHARE,
    SHARE_DECIMALS,
)
FORWARDS_OUTSIDE_SHARE = Series(
    "forwards_outside_share",
    "forwards from outside",
    "kind_outside",
    "ratios",
    _plain_kind_share("outside"),
    _SHARE,
    SHARE_DECIMALS,
)
FORWARDS_UNPLACED_SHARE = Series(
    "forwards_unplaced_share",
    "forwards from a source not stored",
    "kind_unplaced",
    "ratios",
    _plain_kind_share("unplaced"),
    _SHARE,
    SHARE_DECIMALS,
)
VIEWS = Series(
    "views", "views", "views", "sums", lambda facts, spine: _monthly(facts.by_month, Sum("views", default=0), spine)
)
VIEWS_PER_POST_MEAN = Series(
    "views_per_post_mean",
    "mean of all posts",
    "post_views",
    "ratios",
    lambda facts, spine: _monthly(facts.by_month, Avg("views", default=0), spine),
)
VIEWS_PER_POST_MEDIAN = Series(
    "views_per_post_median",
    "median of active channels",
    "post_views",
    "medians",
    lambda facts, spine: channel_mean_medians(facts.by_month, spine),
)
OWN_VIEWS_MEDIAN = Series("own_views_per_post_median", "own posts", "own_views", "medians", _plain_kind_median(_own_q))
FORWARDED_VIEWS_MEDIAN = Series(
    "forwarded_views_per_post_median", "forwards", "forwarded_views", "medians", _plain_kind_median(_forward_q)
)
TOP_VIEWS_SHARE = Series(
    "top_channels_views_share",
    "top tenth of the channels",
    "views",
    "top_shares",
    _plain_top_views_share,
    (("share", TOP_CHANNELS_SHARE), ("min_channels", CONCENTRATION_MIN_CHANNELS), ("decimals", SHARE_DECIMALS)),
    SHARE_DECIMALS,
)
REACTIONS = Series(
    "reactions",
    "reactions",
    "reactions",
    "sums",
    lambda facts, spine: _monthly(facts.by_month, Sum("total_reactions", default=0), spine),
)
REACTION_RATE = Series("reactions_per_1000_views", "all own posts", "reaction_rates", "ratios", _plain_post_rate(1, 0))
REACTION_RATE_MEDIAN = Series(
    "reactions_per_1000_views_median", "median of active channels", "reaction_rates", "medians", _plain_post_rate(1, 1)
)
SHARE_RATE = Series("shares_per_1000_views", "all own posts", "share_rates", "ratios", _plain_post_rate(2, 0))
SHARE_RATE_MEDIAN = Series(
    "shares_per_1000_views_median", "median of active channels", "share_rates", "medians", _plain_post_rate(2, 1)
)
READ_EARLY_SHARE = Series(
    "counts_read_early_share",
    "posts read too early",
    "read_early",
    "ratios",
    _plain_read_early,
    _SHARE,
    SHARE_DECIMALS,
)


# ── Panels ───────────────────────────────────────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Panel:
    """What the page draws together: ``series`` on one axis (``y_label``), one chart each when split by label
    (``split_y_label``, when the axis then reads differently). ``first_month`` leaves earlier months off.
    ``percent``: the series are fractions, drawn as percentages. ``stacked``: they are the parts of a whole,
    stacked for the whole scope. ``growing``: they read counts that keep growing after a post is published
    (views, shares, reactions), so the page marks their provisional months (:func:`provisional_months`)."""

    id: str
    title: str
    icon: str
    url_name: str
    y_label: str
    series: tuple[Series, ...]
    description: str
    split_y_label: str = ""
    first_month: str = ""
    percent: bool = False
    stacked: bool = False
    growing: bool = False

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
        "channel-turnover-history",
        "Channels joining and going silent",
        "bi-arrow-left-right",
        "channel-turnover-history-data",
        "channels",
        (NEW_CHANNELS, SILENT_CHANNELS),
        "Channels posting for the first time each month, and channels posting for the last time: the two flows "
        f"behind the number of active channels. A channel has gone silent when nothing follows for {SILENT_MONTHS} "
        f"months, so the last {SILENT_MONTHS} months cannot tell yet and are left empty. A channel that leaves the "
        "study (its in-target period ends) goes silent too.",
    ),
    Panel(
        "messages-per-channel-history",
        "Messages per active channel",
        "bi-person-lines-fill",
        "messages-per-channel-history-data",
        "messages per channel",
        (MESSAGES_PER_CHANNEL,),
        "The median channel's messages each month, among the channels that posted: whether more messages come "
        "from more channels or from each one posting more.",
    ),
    Panel(
        "forwards-history",
        "Forwards",
        "bi-forward",
        "forwards-history-data",
        "forwards",
        (FORWARDS,),
        "Number of messages forwarded from a stored channel each month, monitored or not, the channel's own "
        'included. A proxy for amplification activity; "What the posts are" tells the sources apart.',
    ),
    Panel(
        "post-kinds-history",
        "What the posts are",
        "bi-pie-chart",
        "post-kinds-history-data",
        "share of the month's posts",
        (OWN_POSTS_SHARE, FORWARDS_INSIDE_SHARE, FORWARDS_OUTSIDE_SHARE, FORWARDS_UNPLACED_SHARE),
        "Each month's posts by where they come from: the channels' own posts, forwards from another monitored "
        "channel, forwards from a stored channel outside them, and forwards whose source is not stored (a private "
        "channel, a hidden account). Whether the network writes or relays, and whether it relays itself or others.",
        percent=True,
        stacked=True,
    ),
    Panel(
        "views-history",
        "Views",
        "bi-eye",
        "views-history-data",
        "views",
        (VIEWS,),
        "Sum of view counts across all messages posted by monitored channels each month.",
        growing=True,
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
        "its own mean. Split by label, each reading has its own chart.",
        split_y_label="views per post",
        growing=True,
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
        growing=True,
    ),
    Panel(
        "views-concentration-history",
        "Concentration of views",
        "bi-bullseye",
        "views-concentration-history-data",
        "share of the month's views",
        (TOP_VIEWS_SHARE,),
        "The part of each month's views that goes to the most viewed tenth of the channels: whether attention is "
        f"carried by a few channels or spread. Given for the months with at least {CONCENTRATION_MIN_CHANNELS} "
        "channels with views.",
        percent=True,
        growing=True,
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
        growing=True,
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
        "added reactions. Reactions come faster than views, so a provisional month reads high. Split by label, each "
        "reading has its own chart.",
        first_month=REACTIONS_FIRST_MONTH,
        growing=True,
    ),
    Panel(
        "share-rate-history",
        "Shares per 1,000 views",
        "bi-share",
        "share-rate-history-data",
        "shares per 1,000 views",
        (SHARE_RATE, SHARE_RATE_MEDIAN),
        "How often a view turns into a share, on monitored channels' own posts: Telegram's own count of how many "
        "times a post was forwarded, to channels, groups and private chats alike, monitored or not. All own posts "
        "together, and the median channel; an album counts as one post. Split by label, each reading has its own "
        "chart.",
        growing=True,
    ),
)
PANELS_BY_URL: dict[str, Panel] = {panel.url_name: panel for panel in PANELS}
#: Figures an export's files give by month and no chart draws.
FILE_SERIES: tuple[Series, ...] = (READ_EARLY_SHARE,)


def split_charts(panel: Panel, facts: Facts, split: LabelSplit) -> list[dict[str, Any]]:
    """The ``{"title", "lines"}`` of each chart of *panel* split by label."""
    return [
        {"title": series.label if len(panel.series) > 1 else "", "lines": series.lines(facts, split)}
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
