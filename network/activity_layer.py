"""The home page's month-by-month charts and its cards in a ``structural_analysis`` export (``--activity``, on by
default; ``--no-activity`` skips it).

The figures are the web app's own (``stats.series``, ``webapp.home_split.card_figures``), computed over the
export's scope: the graph's observed in-target channels (neither dead leaves nor environment channels), their
messages inside their in-target periods and inside ``--startdate`` / ``--enddate``. So ``--channel-types``,
``--filter-labels``, lost and private channels all apply, and a figure equals the home page's only when the
export covers the same channels and days.

Every series is given for the whole scope and for each label group the home page can split by
(``LabelGroup.splittable``). The page draws a group the way the home page does — its labels with the most active
channels, the others together (``stats.split.SPLIT_MAX_LABELS``) — while the files give every label its own row.
The whole range only: the series are already month by month, so a timeline adds no per-period copy.
"""

from __future__ import annotations

import datetime
from dataclasses import dataclass, field
from typing import Any

from network.audience_layer import observed_channel_ids
from network.parameters import FixedParameter
from stats import series
from stats.split import SPLIT_MAX_LABELS, SPLIT_MIN_CHANNELS, LabelSplit, WholeScope
from webapp.models import Channel, LabelGroup, Message, MessageReply

import networkx as nx

#: ``label_group`` / ``label`` of the whole-scope rows in the files, and the name of that view on the page.
WHOLE_NAME = "Whole network"
#: Decimals of a mean, a median and a rate in the files and the page's data.
DECIMALS = 1

Table = tuple[list[str], list[list[Any]]]

_SOURCE = "network/activity_layer.py"
FIXED_PARAMETERS: tuple[FixedParameter, ...] = (
    FixedParameter(
        name="Labels drawn per group",
        value=SPLIT_MAX_LABELS,
        scope="activity",
        affects="On the Activity page a label group is drawn as its labels with the most active channels over the "
        "whole span, the others as one line; the files give every label its own row.",
        source="stats/split.py: SPLIT_MAX_LABELS",
    ),
    FixedParameter(
        name="Channels needed for a median",
        value=SPLIT_MIN_CHANNELS,
        scope="activity",
        affects="A label's median (views per post, reactions per 1,000 views) is given only for the months in "
        "which at least this many of its channels have one: the median of two channels says little. The whole "
        "network's median has no minimum.",
        source="stats/split.py: SPLIT_MIN_CHANNELS",
    ),
    FixedParameter(
        name="Emoji stacked in the reactions chart",
        value=series.TOP_EMOJI,
        scope="activity",
        affects="The whole network's Reactions chart stacks the most used emoji; the reactions file lists every emoji.",
        source="stats/series.py: TOP_EMOJI",
    ),
    FixedParameter(
        name="First month of the reaction rates",
        value=series.REACTIONS_FIRST_MONTH,
        scope="activity",
        affects="Reactions per 1,000 views are empty before it: Telegram added reactions on 30 December 2021, so "
        "an earlier rate of 0 would mean nothing.",
        source="stats/series.py: REACTIONS_FIRST_MONTH",
    ),
)

#: The cards' figures in the totals table: ``(header, figure of card_figures)``.
TOTAL_COLUMNS: tuple[tuple[str, str], ...] = (
    ("Channels", "channels"),
    ("Subscribers", "subscribers"),
    ("Messages", "messages"),
    ("Replies", "replies"),
    ("Commenters", "commenters"),
    ("Media", "media"),
    ("Pictures", "pictures"),
    ("Videos", "videos"),
    ("Audio", "audio"),
    ("Stickers", "stickers"),
    ("Other media", "other_media"),
    ("Views", "views"),
    ("Forwards inside", "fwd_in"),
    ("Self-forwards", "fwd_self"),
    ("Forwards outside", "fwd_out"),
    ("Mentions inside", "ment_in"),
    ("Self-mentions", "ment_self"),
    ("Mentions outside", "ment_out"),
)
#: Headers of the three tables (a CSV column is ``data_dictionary.column_key`` of its header).
SERIES_HEADERS: dict[str, str] = {
    "messages": "Messages",
    "active_channels": "Active channels",
    "forwards": "Forwards",
    "views": "Views",
    "views_per_post_mean": "Views per post mean",
    "views_per_post_median": "Views per post median",
    "own_views_per_post_median": "Own views per post median",
    "forwarded_views_per_post_median": "Forwarded views per post median",
    "reactions": "Reactions",
    "reactions_per_1000_views": "Reactions per 1000 views",
    "reactions_per_1000_views_median": "Reactions per 1000 views median",
}
MONTHLY_HEADERS: list[str] = ["Month", "Label group", "Label", *SERIES_HEADERS.values()]
REACTION_HEADERS: list[str] = ["Month", "Emoji", "Reactions"]
TOTAL_HEADERS: list[str] = [
    "Label group",
    "Label",
    *(header for header, _figure in TOTAL_COLUMNS),
    "First message",
    "Last message",
]
#: ``activity_<stem>.csv`` and its sheet of ``activity.xlsx``, in file order.
TABLES: tuple[tuple[str, str], ...] = (("monthly", "Monthly"), ("reactions", "Reactions"), ("totals", "Totals"))


@dataclass
class ActivityExport:
    """``payload`` — ``data/activity.json``, what the page reads; ``tables`` — ``{stem: (headers, rows)}`` of the
    CSVs and the workbook's sheets; ``has_data`` — whether the scope holds a message at all."""

    payload: dict[str, Any] = field(default_factory=dict)
    tables: dict[str, Table] = field(default_factory=dict)
    has_data: bool = False


def _number(value: Any) -> Any:
    """A figure as the files hold it: a whole number as an int, anything else to ``DECIMALS``."""
    if value is None or isinstance(value, bool):
        return None if value is None else int(value)
    if isinstance(value, int):
        return value
    value = float(value)
    return int(value) if value.is_integer() else round(value, DECIMALS)


def _all_series() -> list[tuple[series.Series, series.Panel]]:
    return [(one, panel) for panel in series.PANELS for one in panel.series]


def _blank_before(values: list[Any], spine: list[str], first_month: str) -> list[Any]:
    return [None if month < first_month else _number(value) for month, value in zip(spine, values, strict=True)]


def _whole_series(scope: series.Scope, spine: list[str]) -> dict[str, list[Any]]:
    """Every series over the whole scope, on the full *spine*. A mean, a median and a rate are empty in a month
    without a message, where the home page's unsplit mean reads 0."""
    messages = series.with_month(scope.messages())
    counts = series.MESSAGES.plain(messages, spine)
    whole: dict[str, list[Any]] = {}
    for one, panel in _all_series():
        months = panel.months(spine)
        by_month = dict(zip(months, one.plain(messages, months), strict=True))
        values = [by_month.get(month) for month in spine]
        if one.combine in ("ratios", "medians"):
            values = [value if count else None for value, count in zip(values, counts, strict=True)]
        whole[one.key] = _blank_before(values, spine, panel.first_month)
    return whole


def _split_series(split: LabelSplit, messages: Any, spine: list[str], cache: dict[str, list[tuple]]) -> dict[str, Any]:
    """``{"lines": [{"label", "kind"}], "series": {key: [values per line]}}`` of one split."""
    lines: list[dict[str, str]] = []
    by_series: dict[str, list[list[Any]]] = {}
    for one, panel in _all_series():
        drawn = one.lines(series.day_rows(one.source, messages, cache), split)
        lines = [{"label": line["label"], "kind": line["kind"]} for line in drawn]
        by_series[one.key] = [_blank_before(line["values"], spine, panel.first_month) for line in drawn]
    return {"lines": lines, "series": by_series}


def _totals(scope: series.Scope, channel_ids: list[int], split: Any) -> list[list[Any]]:
    """The cards' figures per line of *split*: ``[label, *TOTAL_COLUMNS figures, first day, last day]``."""
    from webapp.home_split import card_figures

    subscribers = dict(Channel.objects.filter(pk__in=channel_ids).values_list("pk", "participants_count"))
    figures, first, last = card_figures(
        subscribers,
        channel_ids,
        split,
        scope.messages(),
        Message.references.through.objects.filter(scope.q("message__")),
        MessageReply.objects.filter(scope.q("parent_message__")),
    )
    used = {line for by_line in figures.values() for line, value in by_line.items() if value}

    def day(moment: datetime.datetime | None) -> str:
        from django.utils import timezone

        return timezone.localtime(moment).date().isoformat() if moment is not None else ""

    return [
        [
            label,
            *(figures[name].get(line, 0) for _header, name in TOTAL_COLUMNS),
            day(first.get(line)),
            day(last.get(line)),
        ]
        for line, label, _kind in split.lines(used)
    ]


def _events(spine: list[str]) -> list[dict[str, Any]]:
    """The recorded events inside the months of *spine*, as the home page's charts mark them."""
    from events.models import Event

    rows = []
    for event in Event.objects.select_related("action").order_by("date"):
        if spine and spine[0] <= event.date.strftime("%Y-%m") <= spine[-1]:
            rows.append(
                {
                    "date": event.date.isoformat(),
                    "subject": event.subject,
                    "action": event.action.name,
                    "color": event.action.color,
                }
            )
    return rows


def compute_activity(
    graph: nx.DiGraph, start_date: datetime.date | None = None, end_date: datetime.date | None = None
) -> ActivityExport:
    """The activity series, the reactions by emoji and the totals of *graph*'s observed channels."""
    channel_ids = sorted(observed_channel_ids(graph))
    scope = series.Scope(channel_ids, start_date, end_date)
    spine = scope.spine()
    if not spine:
        return ActivityExport()

    whole = _whole_series(scope, spine)
    whole_totals = _totals(scope, channel_ids, WholeScope())
    views: list[dict[str, Any]] = [
        {
            "key": "",
            "name": WHOLE_NAME,
            "lines": [{"label": "All channels", "kind": "all"}],
            "series": {key: [values] for key, values in whole.items()},
            "totals": [row[1:] for row in whole_totals],
            "total_labels": [row[0] for row in whole_totals],
        }
    ]
    monthly_rows = [
        [month, "", "", *(whole[key][index] for key in SERIES_HEADERS)] for index, month in enumerate(spine)
    ]
    total_rows = [["", "", *row[1:]] for row in whole_totals]

    messages = series.with_day(scope.messages())
    cache: dict[str, list[tuple]] = {}
    for group in LabelGroup.splittable():
        drawn = _split_series(LabelSplit(messages, group, spine), messages, spine, cache)
        every_label = LabelSplit(messages, group, spine, channel_ids=channel_ids, max_labels=None)
        full = _split_series(every_label, messages, spine, cache)
        totals = _totals(scope, channel_ids, every_label)
        views.append(
            {
                "key": group.token.lower(),
                "name": group.name,
                **drawn,
                "totals": [row[1:] for row in totals],
                "total_labels": [row[0] for row in totals],
            }
        )
        for position, line in enumerate(full["lines"]):
            monthly_rows.extend(
                [month, group.name, line["label"], *(full["series"][key][position][index] for key in SERIES_HEADERS)]
                for index, month in enumerate(spine)
            )
        total_rows.extend([group.name, *row] for row in totals)

    emoji = [name for name, _total in series.emoji_totals(scope)]
    reaction_rows = [
        [month, entry["emoji"], value]
        for entry in series.emoji_series(scope, spine, emoji)
        for month, value in zip(spine, entry["values"], strict=True)
        if value
    ]
    reaction_rows.sort(key=lambda row: row[0])

    payload = {
        "months": spine,
        "scope": {
            "channels": len(channel_ids),
            "start": start_date.isoformat() if start_date else None,
            "end": end_date.isoformat() if end_date else None,
        },
        "max_labels": SPLIT_MAX_LABELS,
        "min_channels": SPLIT_MIN_CHANNELS,
        "panels": [
            {
                "id": panel.id,
                "title": panel.title,
                "description": panel.description,
                "y_label": panel.y_label,
                "split_y_label": panel.split_y_label or panel.y_label,
                "series": [{"key": one.key, "label": one.label} for one in panel.series],
            }
            for panel in series.PANELS
        ],
        "views": views,
        "emoji": series.emoji_series(scope, spine),
        "events": _events(spine),
        "total_columns": [header for header, _figure in TOTAL_COLUMNS] + ["First message", "Last message"],
    }
    tables = {
        "monthly": (MONTHLY_HEADERS, monthly_rows),
        "reactions": (REACTION_HEADERS, reaction_rows),
        "totals": (TOTAL_HEADERS, total_rows),
    }
    return ActivityExport(payload=payload, tables=tables, has_data=True)
