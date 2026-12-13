import datetime
import statistics
from typing import Any

from django.db.models import F, Q
from django.utils import timezone

from network.measures._base import (
    channel_pks_from_graph_data,
    per_channel_forwards_received,
    per_channel_message_counts,
    per_channel_unstored_forwarded_posts,
)
from network.near_copies import forward_header_q
from network.parameters import FixedParameter
from network.utils import MESSAGE_SPAN_KEY, GraphData, channel_cutoff_q, make_date_q
from webapp.models import Message

import networkx as nx

#: Decimal places the amplification factor is reported to.
AMPLIFICATION_DECIMALS = 4
#: A channel gets an amplification factor when its stored messages are at least this share of its known posts
#: (the stored ones and the ones known only from the forwards made of them). Below it the channel's output is
#: known mostly through what was forwarded, and forwards per forwarded post is at least 1 for any channel.
AMPLIFICATION_MIN_STORED_SHARE = 0.5
#: Decimal places content originality is reported to.
CONTENT_ORIGINALITY_DECIMALS = 4
#: Forward (or near-copy) lags below this many hours — a forward dated before its original — are discarded,
#: by the diffusion lag and by the uptake lag.
DIFFUSION_LAG_MIN_HOURS = 0
#: Decimal places the diffusion lag and the uptake lag (hours) are reported to.
DIFFUSION_LAG_DECIMALS = 1
#: The posts the uptake lag reads when it has a window: the ones whose whole window is inside the analysis.
UPTAKE_COHORT_RULE = "posts made inside the analysis dates, at least the window before their last day"
#: Decimal places visual originality is reported to.
VISUAL_ORIGINALITY_DECIMALS = 4

_SOURCE = "network/measures/_content.py"


def _lag_parameters() -> tuple[FixedParameter, ...]:
    """The two settings the diffusion lag and the uptake lag share, once per measure."""
    return tuple(
        parameter
        for token in ("DIFFUSIONLAG", "UPTAKELAG")
        for parameter in (
            FixedParameter(
                name="Minimum lag (hours)",
                value=DIFFUSION_LAG_MIN_HOURS,
                scope=f"measure:{token}",
                affects="Forwards and near-copies whose lag from the original post is below this are left out of "
                "the median, so a forward dated before its original never counts.",
                source=f"{_SOURCE}: DIFFUSION_LAG_MIN_HOURS",
            ),
            FixedParameter(
                name="Lag decimals",
                value=DIFFUSION_LAG_DECIMALS,
                scope=f"measure:{token}",
                affects="Decimal places the median lag in hours is reported to; channels equal at this precision tie.",
                source=f"{_SOURCE}: DIFFUSION_LAG_DECIMALS",
            ),
        )
    )


#: The values fixed in this module that shape the content measures (``PARAMETERS.md``). The reaction
#: window of the two lags is a run option (``DIFFUSIONLAG(window=…)`` / ``UPTAKELAG(window=…)`` /
#: ``--diffusion-window``), not listed here.
FIXED_PARAMETERS: tuple[FixedParameter, ...] = (
    FixedParameter(
        name="Amplification factor decimals",
        value=AMPLIFICATION_DECIMALS,
        scope="measure:AMPLIFICATION",
        affects="Decimal places the amplification factor is reported to; channels equal at this precision tie.",
        source=f"{_SOURCE}: AMPLIFICATION_DECIMALS",
    ),
    FixedParameter(
        name="Amplification factor: least share of the known posts that is stored",
        value=AMPLIFICATION_MIN_STORED_SHARE,
        scope="measure:AMPLIFICATION",
        affects="The factor divides the forwards received by the channel's known posts: its stored messages, the "
        "deleted ones included, plus the posts known only from the forwards made of them. A channel whose stored "
        "messages are less than this share of them has no factor: the posts nobody forwarded are unknown, so the "
        "ratio would be forwards per forwarded post, at least 1 whatever the channel.",
        source=f"{_SOURCE}: AMPLIFICATION_MIN_STORED_SHARE",
        note="On a real corpus the share is under a quarter or over three quarters for nearly every channel "
        "with such a post: the value falls in the gap.",
    ),
    FixedParameter(
        name="Content originality decimals",
        value=CONTENT_ORIGINALITY_DECIMALS,
        scope="measure:CONTENTORIGINALITY",
        affects="Decimal places content originality is reported to; channels equal at this precision tie.",
        source=f"{_SOURCE}: CONTENT_ORIGINALITY_DECIMALS",
    ),
    *_lag_parameters(),
    FixedParameter(
        name="Posts read by the uptake lag",
        value=UPTAKE_COHORT_RULE,
        scope="measure:UPTAKELAG",
        affects="With a window, a post made in the last days of the analysis has not had its whole window yet and "
        "could only show short lags, and one made before the analysis dates could only show long ones: both are "
        "left out, so every post counted is followed for the whole window. Without a window (0) every dated "
        "forward made inside the analysis dates counts, whatever the age of the post.",
        source=f"{_SOURCE}: UPTAKE_COHORT_RULE",
    ),
    FixedParameter(
        name="Visual originality decimals",
        value=VISUAL_ORIGINALITY_DECIMALS,
        scope="measure:VISUALORIGINALITY",
        affects="Decimal places visual originality is reported to; channels equal at this precision tie.",
        source=f"{_SOURCE}: VISUAL_ORIGINALITY_DECIMALS",
    ),
)


def _copy_links(graph: nx.DiGraph) -> list:
    """The text near-copy and image-copy links ``build_graph`` left on ``graph.graph``, one per
    (copying post, origin channel): a post that copies both the text and the image of the same
    channel's post is one re-post, not two, also when its caption and its first picture are different
    messages of one album (``graph.graph["copy_posts"]``). Empty when both options are off."""
    posts = graph.graph.get("copy_posts") or {}
    seen: set[tuple[Any, int]] = set()
    links = []
    for link in [*(graph.graph.get("near_copies") or []), *(graph.graph.get("image_copies") or [])]:
        pair = (posts.get(link.copy_id, ("m", link.copy_id)), link.origin_channel_id)
        if pair not in seen:
            seen.add(pair)
            links.append(link)
    return links


def _near_copy_counts(graph: nx.DiGraph) -> tuple[dict[int, int], dict[int, int]]:
    """Per-channel copy counts from the text near-copy and image-copy links (:func:`_copy_links`).

    Returns ``(made, received)``: *made* counts every copying message of a channel once (self-copies
    included — a re-post of one's own text or picture is no more original than a self-forward, which
    content originality also counts as forwarded); *received* counts the copies **other**
    channels made of its posts (self-copies excluded, like ``per_channel_forwards_received``).
    Both are empty when near-copy and image-copy edges are off.
    """
    made_ids: dict[int, set[int]] = {}
    received: dict[int, int] = {}
    for link in _copy_links(graph):
        made_ids.setdefault(link.copy_channel_id, set()).add(link.copy_id)
        if not link.is_self_copy:
            received[link.origin_channel_id] = received.get(link.origin_channel_id, 0) + 1
    return {pk: len(ids) for pk, ids in made_ids.items()}, received


def apply_amplification_factor(
    graph_data: GraphData,
    graph: nx.DiGraph,
    channel_dict: dict[str, Any],
    start_date: datetime.date | None = None,
    end_date: datetime.date | None = None,
    environment_depth: int | None = None,
    summary_out: dict[str, int] | None = None,
) -> list[tuple[str, str]]:
    """Add amplification factor (forwards received / own posts known) to each node.

    The posts are the channel's stored messages of the analysis, the ones deleted since included (a forward of
    a post outlives it), plus the posts known only from the forwards made of them
    (:func:`per_channel_unstored_forwarded_posts`): over the messages still up alone, a channel whose history is
    not stored — removed before the crawl, or emptied since — divides the forwards of all its posts by the few
    that are left. With near-copy or image-copy edges on, the copies other channels made of a channel's posts
    count as forwards received (``graph.graph["near_copies"]`` / ``["image_copies"]``).

    ``None`` for a channel with no stored message in the analysis — a ratio over no output is undefined (dead
    leaves, whose messages are outside the analysis, in particular), like content originality — and for one
    whose stored messages are less than ``AMPLIFICATION_MIN_STORED_SHARE`` of its known posts: the posts nobody
    forwarded are then unknown, and the ratio would be forwards per forwarded post, at least 1 whatever the
    channel. ``summary_out`` receives the count of each: ``{"channels", "no_posts", "history_not_stored"}``.
    """
    key = "amplification_factor"

    channel_pks = channel_pks_from_graph_data(graph_data, channel_dict)
    stored_counts = per_channel_message_counts(
        channel_pks, start_date, end_date, alive=False, environment_depth=environment_depth
    )
    unstored_counts = per_channel_unstored_forwarded_posts(
        channel_pks, start_date, end_date, environment_depth=environment_depth
    )
    forwards_received = per_channel_forwards_received(
        channel_pks, start_date, end_date, environment_depth=environment_depth
    )
    _, copies_received = _near_copy_counts(graph)

    counts = {"channels": 0, "no_posts": 0, "history_not_stored": 0}
    for node in graph_data["nodes"]:
        channel_entry = channel_dict.get(node["id"])
        if channel_entry is None:
            continue
        pk = channel_entry["channel"].pk
        stored = stored_counts.get(pk, 0)
        known = stored + unstored_counts.get(pk, 0)
        fr = forwards_received.get(pk, 0) + copies_received.get(pk, 0)
        if stored == 0:
            node[key] = None
            counts["no_posts"] += 1
        elif stored < AMPLIFICATION_MIN_STORED_SHARE * known:
            node[key] = None
            counts["history_not_stored"] += 1
        else:
            node[key] = round(fr / known, AMPLIFICATION_DECIMALS)
            counts["channels"] += 1
    if summary_out is not None:
        summary_out.update(counts)

    return [(key, "Amplification factor")]


def apply_content_originality(
    graph_data: GraphData,
    graph: nx.DiGraph,
    channel_dict: dict[str, Any],
    start_date: datetime.date | None = None,
    end_date: datetime.date | None = None,
    environment_depth: int | None = None,
) -> list[tuple[str, str]]:
    """Add content originality (1 − forwarded_messages / total_messages) to each node. None if no messages.

    A forwarded message is any message carrying a Telegram forward header
    (:func:`network.near_copies.forward_header_q`) — whether its source resolved to a stored
    channel, is a private channel, a hidden user, or is still pending resolution — not only the
    forwards whose ``forwarded_from`` is set. With near-copy edges on, a channel's near-copies
    (text re-posted without the forward header, ``graph.graph["near_copies"]``) count as
    forwarded messages too, and so do its image copies (a picture post re-posting an earlier post's image,
    ``graph.graph["image_copies"]``, counted once per post); a copy never carries a header, so nothing is
    counted twice.
    """
    key = "content_originality"

    channel_pks = channel_pks_from_graph_data(graph_data, channel_dict)
    message_counts = per_channel_message_counts(channel_pks, start_date, end_date, environment_depth=environment_depth)
    forwarded_counts = per_channel_message_counts(
        channel_pks,
        start_date,
        end_date,
        extra_q=forward_header_q(),
        environment_depth=environment_depth,
    )
    copies_made, _ = _near_copy_counts(graph)

    for node in graph_data["nodes"]:
        channel_entry = channel_dict.get(node["id"])
        if channel_entry is None:
            continue
        pk = channel_entry["channel"].pk
        mc = message_counts.get(pk, 0)
        not_original = forwarded_counts.get(pk, 0) + copies_made.get(pk, 0)
        node[key] = round(1 - not_original / mc, CONTENT_ORIGINALITY_DECIMALS) if mc > 0 else None

    return [(key, "Content originality")]


def apply_diffusion_lag(
    graph_data: GraphData,
    graph: nx.DiGraph,
    channel_dict: dict[str, Any],
    start_date: datetime.date | None = None,
    end_date: datetime.date | None = None,
    window_days: int = 30,
    environment_depth: int | None = None,
) -> list[tuple[str, str]]:
    """Median hours from original post date to forward date per channel. None if no data.

    window_days: only forwards where lag ≤ window_days are included (0 = no window).
    Uses median to resist anniversary/archival re-shares that would inflate a mean.
    With near-copy or image-copy edges on, a channel's copies of other channels' posts contribute
    their publication lag (copy date − origin date) exactly like forwards.
    """
    key = "diffusion_lag"
    channel_pks = channel_pks_from_graph_data(graph_data, channel_dict)
    # ~Q(channel=forwarded_from): archival re-shares of one's *own* posts measure
    # nothing about reaction speed to external content and would skew the median.
    fwd_q = (
        Q(channel_id__in=channel_pks)
        & Q(forwarded_from__isnull=False)
        & ~Q(channel_id=F("forwarded_from_id"))
        & Q(fwd_from_date__isnull=False)
        & Q(date__isnull=False)
        & make_date_q(start_date, end_date)
        & channel_cutoff_q(environment_depth=environment_depth)
    )
    window_h = window_days * 24 if window_days > 0 else None
    accum: dict[int, list[float]] = {}
    for row in Message.objects.alive().filter(fwd_q).values("channel_id", "date", "fwd_from_date").iterator():
        lag_h = (row["date"] - row["fwd_from_date"]).total_seconds() / 3600
        if lag_h < DIFFUSION_LAG_MIN_HOURS:
            continue
        if window_h is not None and lag_h > window_h:
            continue
        accum.setdefault(row["channel_id"], []).append(lag_h)
    channel_pk_set = set(channel_pks)
    for link in _copy_links(graph):
        if link.is_self_copy or link.copy_channel_id not in channel_pk_set:
            continue
        lag_h = link.lag_hours
        if lag_h < DIFFUSION_LAG_MIN_HOURS or (window_h is not None and lag_h > window_h):
            continue
        accum.setdefault(link.copy_channel_id, []).append(lag_h)

    lag_dict = {pk: round(statistics.median(v), DIFFUSION_LAG_DECIMALS) for pk, v in accum.items()}

    for node in graph_data["nodes"]:
        entry = channel_dict.get(node["id"])
        if entry is None:
            continue
        node[key] = lag_dict.get(entry["channel"].pk)

    return [(key, "Diffusion lag (h)")]


def uptake_cohort(
    graph: nx.DiGraph,
    start_date: datetime.date | None,
    end_date: datetime.date | None,
    window_days: int,
) -> tuple[datetime.datetime | None, datetime.datetime | None]:
    """The posts the uptake lag follows, as ``(from, until)`` moments on the post's own date, ``None`` = open.

    With a window, a post counts when its whole window lies inside the analysis (``UPTAKE_COHORT_RULE``): it
    was made on or after ``start_date`` and at least ``window_days`` before the analysis stops — the end of
    ``end_date``, or of the last day with an analysed message when that comes first (``graph.graph["message_span"]``:
    nothing is known of what happened after it). Without a window there is nothing to wait for: ``(None, None)``.
    """
    if window_days <= 0:
        return None, None
    span = graph.graph.get(MESSAGE_SPAN_KEY)
    last_day = datetime.date.fromisoformat(span[1]) if span else None
    if end_date is not None and (last_day is None or end_date < last_day):
        last_day = end_date
    first = _local_midnight(start_date) if start_date is not None else None
    if last_day is None:
        return first, None
    stops = _local_midnight(last_day + datetime.timedelta(days=1))
    return first, stops - datetime.timedelta(days=window_days)


def _local_midnight(day: datetime.date) -> datetime.datetime:
    return timezone.make_aware(datetime.datetime.combine(day, datetime.time.min))


def uptake_lags(
    graph: nx.DiGraph,
    channel_pks: list[int],
    start_date: datetime.date | None = None,
    end_date: datetime.date | None = None,
    window_days: int = 30,
    environment_depth: int | None = None,
) -> dict[int, list[float]]:
    """The lags the uptake lag is the median of, in hours, per channel that wrote the posts: forward date −
    post date, for the forwards the amplification factor counts (made by a channel of ``channel_pks``, of a
    post of another one, inside the dates and the forwarder's in-target periods) and, with near-copy or
    image-copy edges on, for the copies other channels made of its posts.

    With a window only the posts of :func:`uptake_cohort` count, and only their forwards within the window:
    every post counted is followed for the same number of days.
    """
    first, until = uptake_cohort(graph, start_date, end_date, window_days)
    window_h = window_days * 24 if window_days > 0 else None

    def counted(posted: datetime.datetime, lag_h: float) -> bool:
        if lag_h < DIFFUSION_LAG_MIN_HOURS or (window_h is not None and lag_h > window_h):
            return False
        return (first is None or posted >= first) and (until is None or posted <= until)

    # ~Q(channel=forwarded_from): a channel forwarding its own posts is not taken up by anyone.
    fwd_q = (
        Q(forwarded_from_id__in=channel_pks, channel_id__in=channel_pks)
        & ~Q(channel_id=F("forwarded_from_id"))
        & Q(fwd_from_date__isnull=False)
        & Q(date__isnull=False)
        & make_date_q(start_date, end_date)
        & channel_cutoff_q(environment_depth=environment_depth)
    )
    lags: dict[int, list[float]] = {}
    for row in Message.objects.alive().filter(fwd_q).values("forwarded_from_id", "date", "fwd_from_date").iterator():
        lag_h = (row["date"] - row["fwd_from_date"]).total_seconds() / 3600
        if counted(row["fwd_from_date"], lag_h):
            lags.setdefault(row["forwarded_from_id"], []).append(lag_h)
    channel_pk_set = set(channel_pks)
    for link in _copy_links(graph):
        if link.is_self_copy or link.origin_channel_id not in channel_pk_set:
            continue
        if counted(link.origin_date, link.lag_hours):
            lags.setdefault(link.origin_channel_id, []).append(link.lag_hours)
    return lags


def apply_uptake_lag(
    graph_data: GraphData,
    graph: nx.DiGraph,
    channel_dict: dict[str, Any],
    start_date: datetime.date | None = None,
    end_date: datetime.date | None = None,
    window_days: int = 30,
    environment_depth: int | None = None,
    cohort_out: dict[str, Any] | None = None,
) -> list[tuple[str, str]]:
    """Median hours from a channel's post to the forwards the other channels of the graph made of it
    (``uptake_lag``, None for a channel none of whose posts was forwarded with a date), with the number of
    forwards the median is taken over (``uptake_forwards``): a median over a handful of forwards is one or two
    observations, not a habit.

    The origin-side mirror of :func:`apply_diffusion_lag`: the same lag, forward date − original post date,
    credited to the channel that wrote the post and not to the one that forwarded it (:func:`uptake_lags`).
    Low = the channels take its posts up at once; with ``window_days=0`` a high value marks a channel whose
    old posts keep circulating.

    ``cohort_out`` receives ``{"from", "until"}`` (ISO local days of the first and last post date counted,
    ``None`` = open), ``"empty"`` (the window does not fit in the dates: no post can count) and ``"channels"``
    (how many got a value).
    """
    key, count_key = "uptake_lag", "uptake_forwards"
    channel_pks = channel_pks_from_graph_data(graph_data, channel_dict)
    lags = uptake_lags(graph, channel_pks, start_date, end_date, window_days, environment_depth)
    lag_dict = {pk: round(statistics.median(v), DIFFUSION_LAG_DECIMALS) for pk, v in lags.items()}

    for node in graph_data["nodes"]:
        entry = channel_dict.get(node["id"])
        if entry is None:
            continue
        node[key] = lag_dict.get(entry["channel"].pk)
        node[count_key] = len(lags.get(entry["channel"].pk, ()))

    if cohort_out is not None:
        first, until = uptake_cohort(graph, start_date, end_date, window_days)
        cohort_out["from"] = timezone.localdate(first).isoformat() if first is not None else None
        # The last moment counted is the midnight that ends a day: that day is the last one a post can be of.
        last_post_day = timezone.localdate(until - datetime.timedelta(microseconds=1)) if until is not None else None
        cohort_out["until"] = last_post_day.isoformat() if last_post_day is not None else None
        cohort_out["empty"] = first is not None and until is not None and until <= first
        cohort_out["channels"] = len(lag_dict)

    return [(key, "Uptake lag (h)"), (count_key, "Forwards timed")]


def apply_visual_originality(
    graph_data: GraphData,
    graph: nx.DiGraph,
    channel_dict: dict[str, Any],
    start_date: datetime.date | None = None,
    end_date: datetime.date | None = None,
    environment_depth: int | None = None,
) -> list[tuple[str, str]]:
    """Add visual originality — the share of a channel's picture posts showing images seen first in that
    channel — to each node: ``1 − posts copying another channel's earlier image / picture posts``, both
    counted over posts without a forward header inside the window (:mod:`network.image_copies`; an album is
    one post, self-copies stay original). ``None`` for a channel with no such picture post.

    Reuses the detection ``build_graph`` ran with image-copy edges on; otherwise runs it here with the
    graph's ``image_copy_distance``, over the same channels. Images not yet fingerprinted (``hash_media``) match by photo id only.
    """
    from network.image_copies import IMAGE_COPY_DISTANCE_DEFAULT, image_copies_for_channels

    key = "visual_originality"
    # The channels ``build_graph`` would have run the detection over: a channel swept from the graph for want
    # of a tie still showed its images first, so the measure is the same whether image-copy edges are on or off.
    channel_pks = list(graph.graph.get("image_copy_channel_ids") or ()) or channel_pks_from_graph_data(
        graph_data, channel_dict
    )
    image_posts = graph.graph.get("image_post_counts")
    copied = graph.graph.get("image_copied_posts")
    if image_posts is None or copied is None:
        detection = image_copies_for_channels(
            channel_pks,
            cutoff_q=channel_cutoff_q(environment_depth=environment_depth),
            start_date=start_date,
            end_date=end_date,
            distance=int(graph.graph.get("image_copy_distance", IMAGE_COPY_DISTANCE_DEFAULT)),
        )
        image_posts, copied = detection["image_posts"], detection["copied_posts"]
    for node in graph_data["nodes"]:
        entry = channel_dict.get(node["id"])
        if entry is None:
            continue
        pk = entry["channel"].pk
        posts = image_posts.get(pk, 0)
        node[key] = round(1 - copied.get(pk, 0) / posts, VISUAL_ORIGINALITY_DECIMALS) if posts else None
    return [(key, "Visual originality")]
