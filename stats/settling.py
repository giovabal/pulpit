"""At what age a post's views, shares and reactions have settled, measured on the posts a project holds.

A stored count is the one of the day it was last read, and ``stats.series.SETTLED_AFTER_DAYS`` is the age at which
Pulpit takes it for settled. This module asks the project's own posts whether it is: ``network.calibration``'s check
``counts`` and ``validation/counts_settling.py`` both read it here.

Only a channel's own posts are read: a forward shows its source's views. What they have when read at each age
(:func:`ages`) is set against what they have at two to four times the value, in two ways (:data:`WAYS`):

``twice``
    The same post at two ages: its first counts, kept by the crawler before a refresh replaces them
    (``webapp.models.MessageFirstCounts``), over its last ones.
``ages``
    A channel's posts read at one age over its *other* posts read late. Any project can be read this way, but a
    channel whose audience grows or shrinks moves the figure too.

Each channel gives one ratio for each age and figure, and the median channel is what is judged, with the
distribution-free 95% interval of a median (:func:`median_interval`). The posts of the analysis' channels are read
first, then those of every channel collected (:data:`SCOPES`): a few dozen channels tell nothing, and the whole
collection often does. Which reading is judged is decided by how many channels it holds, never by what it says
(:func:`judged`).
"""

import datetime
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any

from django.db.models import F, Q, QuerySet
from django.db.models.functions import Coalesce

from stats import series
from webapp.models import Channel, Message

import numpy as np
from scipy import stats as sp_stats

#: Ages a count is read at, in days; the value in use always opens an interval of its own (:func:`ages`).
GRID: tuple[int, ...] = (0, 3, 7, 14, 21, 30, 45, 60, 90, 120, 180, 270)
#: A count has settled once the median channel's posts have this part of what they have later …
SETTLED_SHARE = 0.9
#: … with less than this part ruled out by the 95% interval: twice the shortfall allowed, as for the tests'
#: z-scores (``network.calibration.Z_TOLERANCE``, ``Z_RULED_OUT``). Both are conventions.
RULED_OUT_SHARE = 0.8
#: The later counts are those read at two to four times the value, and never earlier than twice this many days:
#: set against counts still growing, too low a value would look enough.
LATE = (2, 4)
LATE_VALUE = 45
#: Posts a channel needs at an age, and read late, to count at it.
MIN_POSTS = 5
MIN_LATE_POSTS = 20
#: The fewest late views (the median post) and shares or reactions (a post's mean) for a ratio to mean something.
MIN_VIEWS = 50
MIN_MEAN = 0.5
#: Days between the two readings of a post read twice, at the least.
MIN_DAYS_APART = 30
#: The channels a reading needs at the value in use to be judged before the next one (:func:`judged`). A post read
#: twice is compared with itself: on a real corpus 48 channels gave the median within 2.5 points that way, and 60
#: within 7.5 by posts of different ages.
ENOUGH_CHANNELS: dict[str, int] = {"twice": 30, "ages": 100}

FIGURES: tuple[str, ...] = ("views", "shares", "reactions")
SCOPES: dict[str, str] = {"analysis": "the analysis' channels", "collected": "every channel collected"}
WAYS: dict[str, str] = {"twice": "the same post read twice", "ages": "posts of different ages"}
#: Parts the channels of each scope are read in: fixed, so that a result does not depend on the workers.
PARTS: dict[str, int] = {"analysis": 16, "collected": 64}

#: ``{(way, figure, age): one ratio per channel}``
Ratios = dict[tuple[str, str, int], list[float]]


@dataclass(frozen=True)
class Posts:
    """Whose posts are read: the analysis' channels, between its dates and inside their in-target periods, and
    every channel collected, whatever the date."""

    analysis: tuple[int, ...]
    collected: tuple[int, ...]
    start: datetime.date | None = None
    end: datetime.date | None = None

    @classmethod
    def of(
        cls, channel_ids: Iterable[int], start: datetime.date | None = None, end: datetime.date | None = None
    ) -> "Posts":
        collected = Channel.objects.filter(are_messages_crawled=True).order_by("pk").values_list("pk", flat=True)
        return cls(tuple(sorted(channel_ids)), tuple(collected), start, end)

    def parts(self) -> list[tuple[str, tuple[int, ...]]]:
        """``(scope, channel ids)``: the pieces :func:`read` takes one at a time."""
        pieces = [(scope, getattr(self, scope)[part::count]) for scope, count in PARTS.items() for part in range(count)]
        return [(scope, ids) for scope, ids in pieces if ids]


@dataclass(frozen=True)
class Ages:
    """The ages a value is judged at: intervals opening at ``starts``, and the late counts they are set against."""

    value: int
    starts: tuple[int, ...]
    late_from: int
    late_to: int

    @property
    def intervals(self) -> list[tuple[int, int]]:
        return list(zip(self.starts, (*self.starts[1:], self.late_from), strict=True))


def ages(value: int) -> Ages:
    """The intervals of :data:`GRID` below the late counts, with one opening at ``value``: an age of the grid that
    would leave a sliver beside it, or before the late counts, is left out."""
    late_from, late_to = (times * max(value, LATE_VALUE) for times in LATE)
    kept = {start for start in GRID if start <= 0.75 * late_from and abs(start - value) >= 0.25 * value}
    return Ages(value, tuple(sorted({0, value} | kept)), late_from, late_to)


# ── One channel at a time ────────────────────────────────────────────────────────────────────────────────────


def _messages(
    scope: str, channel_ids: Sequence[int], start: datetime.date | None, end: datetime.date | None
) -> QuerySet[Message]:
    if scope == "analysis":
        return series.Scope(list(channel_ids), start, end).messages()
    return Message.objects.alive().filter(channel_id__in=channel_ids, date__isnull=False)


def own_readings(messages: QuerySet[Message]) -> QuerySet[Message]:
    """The own posts among *messages* that have a view count, with the ``age`` their counts were last read at."""
    from network.near_copies import forward_header_q

    read_at = Coalesce("stats_refreshed_at", "_created")
    return (
        messages.filter(~forward_header_q(), views__gt=0).annotate(age=series.DaysBetween(read_at, "date")).order_by()
    )


#: The counts last read, as :func:`ratios_of` takes them.
LAST_COUNTS = ("channel_id", "age", "views", Coalesce(F("forwards"), 0), "total_reactions")


def readings(messages: QuerySet[Message], late_to: int) -> np.ndarray:
    """``(channel, age, views, shares, reactions, first age, first views, first shares, first reactions)`` of the
    own posts, the last four not a number for a post whose first counts were not kept."""
    rows = (
        own_readings(messages)
        .annotate(first_age=series.DaysBetween("first_counts__read_at", "date"))
        .filter(Q(age__lt=late_to) | Q(first_counts__isnull=False))
        .values_list(
            *LAST_COUNTS,
            "first_age",
            "first_counts__views",
            Coalesce(F("first_counts__forwards"), 0),
            "first_counts__reactions",
        )
    )
    return np.array(list(rows.iterator(chunk_size=20_000)), dtype=float).reshape(-1, 9)


def _by_age(table: np.ndarray, at: Ages, ratios: Ratios) -> None:
    """One channel's posts read at each age over its posts read late. A post read twice is read at both ages."""
    first = table[~np.isnan(table[:, 5])][:, 5:9]
    readings = np.concatenate([table[:, 1:5], first])
    late = readings[(readings[:, 0] >= at.late_from) & (readings[:, 0] < at.late_to)]
    if len(late) < MIN_LATE_POSTS:
        return
    for column, figure in enumerate(FIGURES, start=1):
        # Views by the median post; shares and reactions, mostly zeros on a small channel, by the mean.
        typical = np.median if figure == "views" else np.mean
        reference = float(typical(late[:, column]))
        if reference < (MIN_VIEWS if figure == "views" else MIN_MEAN):
            continue
        for start, end in at.intervals:
            young = readings[(readings[:, 0] >= start) & (readings[:, 0] < end)]
            if len(young) >= MIN_POSTS:
                ratios["ages", figure, start].append(float(typical(young[:, column])) / reference)


def _twice(table: np.ndarray, at: Ages, ratios: Ratios) -> None:
    """One channel's posts read twice: the first counts over the last, read late and well after the first."""
    pairs = table[(table[:, 1] >= at.late_from) & (table[:, 1] - table[:, 5] >= MIN_DAYS_APART)]
    pairs = pairs[pairs[:, 2] >= MIN_VIEWS]
    for start, end in at.intervals:
        read = pairs[(pairs[:, 5] >= start) & (pairs[:, 5] < end)]
        if len(read) < MIN_POSTS:
            continue
        ratios["twice", "views", start].append(float(np.median(read[:, 6] / read[:, 2])))
        for figure, last, first in (("shares", 3, 7), ("reactions", 4, 8)):
            if read[:, last].mean() >= MIN_MEAN:
                ratios["twice", figure, start].append(float(read[:, first].sum() / read[:, last].sum()))


def read(
    scope: str, channel_ids: Sequence[int], start: datetime.date | None, end: datetime.date | None, value: int
) -> dict[str, Any]:
    """What the own posts of ``channel_ids`` say: ``{scope, posts, ratios}``, a ratio per channel, age and figure.
    The dates bound the posts of the analysis' channels (:class:`Posts`)."""
    at = ages(value)
    table = readings(_messages(scope, channel_ids, start, end), at.late_to)
    return {"scope": scope, "posts": len(table), "ratios": ratios_of(table, at)}


def ratios_of(table: np.ndarray, at: Ages) -> Ratios:
    """A ratio per channel, age and figure, from the :func:`readings` of some channels' posts."""
    ratios: Ratios = defaultdict(list)
    table = table[np.argsort(table[:, 0], kind="stable")]
    for channel in np.split(table, np.flatnonzero(np.diff(table[:, 0])) + 1):
        if len(channel):
            _by_age(channel, at, ratios)
            _twice(channel, at, ratios)
    return dict(ratios)


# ── All of them ──────────────────────────────────────────────────────────────────────────────────────────────


def median_interval(values: Sequence[float]) -> tuple[float, float] | None:
    """The 95% interval of the median from the values' own order (the sign test turned round): it assumes nothing
    of their distribution. ``None`` under six values, which cannot give one."""
    ordered = np.sort(np.asarray(values, dtype=float))
    rank = int(sp_stats.binom.ppf(0.025, len(ordered), 0.5)) if len(ordered) else 0
    return (float(ordered[rank - 1]), float(ordered[-rank])) if rank >= 1 else None


def figure_verdict(share: float, interval: tuple[float, float] | None) -> str:
    """``raise`` when the interval rules :data:`SETTLED_SHARE` out, ``holds`` when the share reaches it and the
    interval rules out less than :data:`RULED_OUT_SHARE`, ``unclear`` in between."""
    if interval is None:
        return "unclear"
    if interval[1] < SETTLED_SHARE:
        return "raise"
    return "holds" if share >= SETTLED_SHARE and interval[0] >= RULED_OUT_SHARE else "unclear"


def _step(ratios: Ratios, way: str, start: int, end: int, value: int) -> dict[str, Any]:
    figures: dict[str, Any] = {}
    for figure in FIGURES:
        values = ratios.get((way, figure, start), [])
        interval = median_interval(values)
        share = float(np.median(values)) if values else None
        figures[figure] = {
            "channels": len(values),
            "share": None if share is None else round(share, 4),
            "low": None if interval is None else round(interval[0], 4),
            "high": None if interval is None else round(interval[1], 4),
            "verdict": "unclear" if share is None else figure_verdict(share, interval),
        }
    # A figure too few channels have (no reactions allowed, hardly a share) says nothing either way.
    read_ = [figure["verdict"] for figure in figures.values() if figure["low"] is not None]
    if "raise" in read_:
        verdict = "raise"
    elif figures["views"]["verdict"] == "holds" and set(read_) == {"holds"}:
        verdict = "holds"
    else:
        verdict = "unclear"
    return {"from": start, "to": end, "current": start == value, "figures": figures, "verdict": verdict}


def _channels(row: dict[str, Any]) -> int:
    """The channels a reading holds at the value in use."""
    return next(step for step in row["steps"] if step["current"])["figures"]["views"]["channels"]


def judged(rows: Sequence[dict[str, Any]]) -> int:
    """The reading the verdict rests on: the first, in the order of :data:`SCOPES` and :data:`WAYS`, with
    :data:`ENOUGH_CHANNELS` at the value in use; when none has, the one that comes nearest to them."""
    filled = [_channels(row) / ENOUGH_CHANNELS[row["way"]] for row in rows]
    return next((place for place, part in enumerate(filled) if part >= 1), int(np.argmax(filled)))


def summarise(parts: Iterable[dict[str, Any]], value: int) -> dict[str, Any]:
    """The readings of every part (:func:`read`) put together: a row per scope and way, a step per age, and which
    row is judged."""
    at = ages(value)
    together: dict[str, Ratios] = {scope: defaultdict(list) for scope in SCOPES}
    posts = dict.fromkeys(SCOPES, 0)
    for part in parts:
        posts[part["scope"]] += part["posts"]
        for key, values in part["ratios"].items():
            together[part["scope"]][key].extend(values)
    rows = [
        {
            "scope": scope,
            "way": way,
            "posts": posts[scope],
            "steps": [_step(together[scope], way, start, end, value) for start, end in at.intervals],
        }
        for scope in SCOPES
        for way in WAYS
    ]
    return {
        "value": value,
        "late_from": at.late_from,
        "late_to": at.late_to,
        "settled_at": SETTLED_SHARE,
        "ruled_out": RULED_OUT_SHARE,
        "rows": rows,
        "judged": judged(rows),
    }


def enough_from(steps: Sequence[dict[str, Any]], value: int) -> int | None:
    """The earliest age from which every interval up to the value in use holds; ``None`` when the value's does not."""
    earliest = None
    for step in reversed([step for step in steps if step["from"] <= value]):
        if step["verdict"] != "holds":
            break
        earliest = step["from"]
    return earliest
