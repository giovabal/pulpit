import datetime
from typing import Any

from django.db.models import Count, F, Max, Min, Q

from network.parameters import FixedParameter
from network.utils import GraphData, channel_cutoff_q, make_date_q
from webapp.models import Message
from webapp.utils.dates import fmt_month_year

import networkx as nx

#: A channel whose latest message (or creation) is less than this many days old at export time is still
#: active: its activity period is shown open-ended ("Jan 2024 - ").
ACTIVITY_ONGOING_DAYS = 30
#: Edge attribute the *weighted* participation coefficient (``participation_weighted``) weighs a node's ties by —
#: the rescaled run edge weight, summed over both directions of a tie. The role label and the ``participation``
#: column use the unweighted coefficient, as Guimerà & Amaral (2005) define it and calibrate the role thresholds on.
PARTICIPATION_WEIGHT = "weight"

#: Message ids looked up in one query (an ``IN`` list has a ceiling on some databases).
_ID_BATCH = 500

#: The values fixed in this module (``PARAMETERS.md``); the base node measures are always computed.
FIXED_PARAMETERS: tuple[FixedParameter, ...] = (
    FixedParameter(
        name="Ongoing-activity horizon (days)",
        value=ACTIVITY_ONGOING_DAYS,
        scope="graph",
        affects="A channel whose latest message is less than this many days before the export date gets an "
        "open-ended activity period; an older one gets a closed start - end period.",
        source="network/measures/_base.py: ACTIVITY_ONGOING_DAYS",
    ),
    FixedParameter(
        name="Weighted participation edge weight",
        value=PARTICIPATION_WEIGHT,
        scope="measure:MODULEROLE",
        affects="The companion column participation_weighted weighs each tie by this edge attribute (both "
        "directions summed) — the run's edge weight, so it follows --edge-weight-strategy. The participation "
        "column and the role label count distinct neighbours unweighted, like the within-module z-score.",
        source="network/measures/_base.py: PARTICIPATION_WEIGHT",
        note="Guimerà & Amaral (2005) define P and calibrate the role thresholds on unweighted degrees.",
    ),
)


def channel_pks_from_graph_data(graph_data: GraphData, channel_dict: dict[str, Any]) -> list[int]:
    """PKs of the Channels represented as nodes in ``graph_data`` (in graph order)."""
    return [channel_dict[node["id"]]["channel"].pk for node in graph_data["nodes"] if channel_dict.get(node["id"])]


def apply_measure(
    graph_data: GraphData,
    values: dict[str, float],
    key: str,
    label: str,
    *,
    default: Any = 0.0,
) -> list[tuple[str, str]]:
    """Write a per-node scalar onto every node in ``graph_data``.

    Used by the simple measure-application functions in ``_centrality``
    whose only varying bit was the values dict, the key name,
    and the label — the surrounding ``for node in graph_data["nodes"]: ...``
    loop was repeated identically a dozen times. Nodes absent from
    ``values`` receive ``default``.
    """
    for node in graph_data["nodes"]:
        node[key] = values.get(node["id"], default)
    return [(key, label)]


def compute_neighbour_community_participation(
    graph: nx.DiGraph,
    partition: dict[Any, Any],
    weight: str | None = None,
) -> dict[Any, float | None]:
    """Participation coefficient (Guimerà & Amaral, *Nature* 2005) of each node over
    the communities of its neighbours (predecessors ∪ successors, self excluded):

        ``P(v) = 1 − Σ_c (k_c / k)²``

    where ``k_c`` counts ``v``'s neighbours in community ``c`` and ``k`` all its
    community-tagged neighbours. ``P`` is 0 when every neighbour sits in a single
    community (no bridging) and approaches 1 as ``v``'s ties spread evenly across
    many communities — the canonical community-role quantity, bounded in ``[0, 1]``.

    ``weight=None`` (default) is Guimerà & Amaral's own, unweighted definition: each
    distinct neighbour counts once whatever the direction of the tie, exactly as the
    within-module degree of the z axis counts it — the definition the role thresholds
    were calibrated on. With an edge attribute name, each neighbour counts its tie
    weight summed over both directions (the W+Wᵀ strength towards the community), the
    weighted generalisation.

    Used by :func:`network.measures._centrality.apply_module_role`: the unweighted
    coefficient is the P axis of the role plane and the ``participation`` column, the
    weighted one the ``participation_weighted`` companion.

    Neighbours absent from ``partition`` are skipped (an "unknown community",
    contributing nothing). A node whose community-tagged neighbours all sit in one
    community receives 0.0; a node with no community-tagged neighbour at all receives
    ``None``: the coefficient is 0/0 there, and 0.0 would read as "every tie inside one
    community" for a channel none of whose ties is known to be in any. It happens under a
    label-group partition, to a channel citing only dead leaves or environment channels.
    """
    participation: dict[Any, float | None] = {}
    for node in graph.nodes():
        weights: dict[Any, float] = {}
        neighbours = (set(graph.predecessors(node)) | set(graph.successors(node))) - {node}
        for neighbour in neighbours:
            c = partition.get(neighbour)
            if c is None:
                continue
            if weight is None:
                w = 1.0
            else:
                w = 0.0
                if graph.has_edge(neighbour, node):
                    w += graph.edges[neighbour, node].get(weight, 1.0)
                if graph.has_edge(node, neighbour):
                    w += graph.edges[node, neighbour].get(weight, 1.0)
            weights[c] = weights.get(c, 0.0) + w
        total = sum(weights.values())
        if total == 0.0:
            participation[node] = None
        elif len(weights) <= 1:
            participation[node] = 0.0
        else:
            participation[node] = 1.0 - sum((w / total) ** 2 for w in weights.values())
    return participation


def per_channel_message_counts(
    channel_pks: list[int],
    start_date: datetime.date | None,
    end_date: datetime.date | None,
    *,
    alive: bool = True,
    extra_q: Q | None = None,
    environment_depth: int | None = None,
) -> dict[int, int]:
    """Return ``{channel_id: count}`` of messages in ``channel_pks`` honouring the
    date window and each channel's in-target attribution periods.

    ``alive``: when True (default), excludes messages marked as lost.
    ``extra_q``: optional Q filter merged with the base query (e.g. for
    forwarded-only sub-counts).
    ``environment_depth``: the export's environment depth — widens the period
    gate to the environment channels' messages (see ``channel_cutoff_q``).
    """
    msg_q = (
        Q(channel_id__in=channel_pks)
        & make_date_q(start_date, end_date)
        & channel_cutoff_q(environment_depth=environment_depth)
    )
    if extra_q is not None:
        msg_q &= extra_q
    qs = Message.objects.alive() if alive else Message.objects
    return {
        item["channel_id"]: item["total"] for item in qs.filter(msg_q).values("channel_id").annotate(total=Count("id"))
    }


def per_channel_forwards_received(
    channel_pks: list[int],
    start_date: datetime.date | None,
    end_date: datetime.date | None,
    *,
    environment_depth: int | None = None,
) -> dict[int, int]:
    """Return ``{channel_id: count_of_messages_in_other_in_target_channels_forwarding_from_it}``."""
    fwd_q = _forwards_received_q(channel_pks, start_date, end_date, environment_depth)
    return {
        item["forwarded_from_id"]: item["total"]
        for item in Message.objects.alive().filter(fwd_q).values("forwarded_from_id").annotate(total=Count("id"))
    }


def _forwards_received_q(
    channel_pks: list[int],
    start_date: datetime.date | None,
    end_date: datetime.date | None,
    environment_depth: int | None,
) -> Q:
    """The forwards :func:`per_channel_forwards_received` counts: made by another channel of the list, inside the
    analysis dates and the forwarding channel's periods."""
    # ~Q(channel=forwarded_from): re-forwarding one's own posts is not amplification
    # by others — the graph drops self-citation edges for the same reason.
    return (
        Q(forwarded_from_id__in=channel_pks, channel_id__in=channel_pks)
        & ~Q(channel_id=F("forwarded_from_id"))
        & make_date_q(start_date, end_date)
        & channel_cutoff_q(environment_depth=environment_depth)
    )


def per_channel_unstored_forwarded_posts(
    channel_pks: list[int],
    start_date: datetime.date | None,
    end_date: datetime.date | None,
    *,
    environment_depth: int | None = None,
) -> dict[int, int]:
    """Return ``{channel_id: posts}``: the channel's posts of the analysis that are known only from the forwards
    other channels made of them.

    A forward carries the id and the date of the post it forwards, so the forwards
    :func:`per_channel_forwards_received` counts name posts the channel made. The ones dated inside the analysis
    dates that are not among the channel's stored messages there (``per_channel_message_counts(alive=False)``:
    same dates, same periods, deleted ones included) are counted here — posts made before the crawl could
    store them, by a channel that was removed or that deleted them since. A forward without a post id names no
    post, and one without a date cannot be placed in a dated analysis: neither counts.
    """
    forwarded: dict[int, set[int]] = {}
    for source_pk, post_id in (
        Message.objects.alive()
        .filter(_forwards_received_q(channel_pks, start_date, end_date, environment_depth))
        .filter(make_date_q(start_date, end_date, field="fwd_from_date"), fwd_from_channel_post__isnull=False)
        .values_list("forwarded_from_id", "fwd_from_channel_post")
        .distinct()
    ):
        forwarded.setdefault(source_pk, set()).add(post_id)
    own_q = make_date_q(start_date, end_date) & channel_cutoff_q(environment_depth=environment_depth)
    unstored: dict[int, int] = {}
    for source_pk, post_ids in forwarded.items():
        ids = sorted(post_ids)
        stored: set[int] = set()
        for at in range(0, len(ids), _ID_BATCH):
            stored.update(
                Message.objects.filter(own_q, channel_id=source_pk, telegram_id__in=ids[at : at + _ID_BATCH])
                .values_list("telegram_id", flat=True)
                .distinct()
            )
        if len(stored) < len(ids):
            unstored[source_pk] = len(ids) - len(stored)
    return unstored


def apply_base_node_measures(
    graph_data: GraphData,
    graph: nx.DiGraph,
    channel_dict: dict[str, Any],
    start_date: datetime.date | None = None,
    end_date: datetime.date | None = None,
    environment_depth: int | None = None,
) -> list[tuple[str, str]]:
    """Populate in/out strength, fans, message count, and activity period on each node.

    ``in_deg``/``out_deg`` hold the weighted in/out **strength** — the sum of raw
    (un-rescaled) tie weights on a node's incoming/outgoing edges. They are summed
    over ``weight_raw`` rather than the ×10/max-normalised ``weight`` so the figure
    is portable across exports (the normalised ``weight`` depends on the single
    largest edge in the graph and is not comparable between runs).

    ``environment_depth``: the export's environment depth, passed to the period gate
    (``channel_cutoff_q``) of both the message count and the activity bounds, so an
    environment node's Messages / activity period come from the same messages its
    Amplification and Content originality are computed on.
    """
    measures_labels: list[tuple[str, str]] = [
        ("in_deg", "In-strength"),
        ("out_deg", "Out-strength"),
        ("fans", "Subscribers"),
        ("messages_count", "Messages"),
    ]

    channel_pks = channel_pks_from_graph_data(graph_data, channel_dict)
    # Count only alive (non-lost) messages, so the displayed "Messages" column
    # reconciles with the Content-originality denominator and the network-wide
    # content metrics, which run on Message.objects.alive(). The amplification
    # factor alone divides by more: the posts deleted since and the ones known
    # only from their forwards were forwarded too (apply_amplification_factor).
    message_counts = per_channel_message_counts(
        channel_pks, start_date, end_date, alive=True, environment_depth=environment_depth
    )
    # Activity bounds need Min/Max aggregates, not the per-channel count shape.
    msg_q = (
        Q(channel_id__in=channel_pks)
        & make_date_q(start_date, end_date)
        & channel_cutoff_q(environment_depth=environment_depth)
    )
    activity_bounds: dict[int, dict] = {
        item["channel_id"]: {"min_date": item["min_date"], "max_date": item["max_date"]}
        for item in Message.objects.filter(msg_q, date__isnull=False)
        .values("channel_id")
        .annotate(min_date=Min("date"), max_date=Max("date"))
    }

    now = datetime.datetime.now(datetime.timezone.utc)
    for node in graph_data["nodes"]:
        channel_entry = channel_dict.get(node["id"])
        if channel_entry is None:
            continue
        channel = channel_entry["channel"]
        # float(): networkx returns int 0 for a node with no edges on that side and
        # float otherwise; a mixed int/float column corrupts GEXF typing (declared
        # from the first node serialized) and duplicates GraphML keys.
        node["in_deg"] = float(graph.in_degree(node["id"], weight="weight_raw"))
        node["out_deg"] = float(graph.out_degree(node["id"], weight="weight_raw"))
        node["fans"] = channel.participants_count
        node["messages_count"] = message_counts.get(channel.pk, 0)
        node["label"] = channel.title
        agg = activity_bounds.get(channel.pk, {})
        first_date, last_date = agg.get("min_date"), agg.get("max_date")
        start_candidates = [d for d in (channel.date, first_date) if d is not None]
        end_candidates = [d for d in (channel.date, last_date) if d is not None]
        start = min(start_candidates) if start_candidates else None
        end = max(end_candidates) if end_candidates else None
        if start is None or end is None:
            node["activity_period"] = "Unknown"
            node["activity_start"] = ""
            node["activity_end"] = ""
        else:
            node["activity_period"] = (
                f"{fmt_month_year(start)} - {fmt_month_year(end)}"
                if end < now - datetime.timedelta(days=ACTIVITY_ONGOING_DAYS)
                else f"{fmt_month_year(start)} - "
            )
            node["activity_start"] = start.strftime("%Y-%m")
            node["activity_end"] = end.strftime("%Y-%m")
    return measures_labels
