import datetime
from typing import Any

from django.conf import settings
from django.db.models import Count, Exists, F, Max, Min, OuterRef, Prefetch, Q, QuerySet
from django.utils import timezone

from network.image_copies import (
    IMAGE_COPY_DISTANCE_DEFAULT,
    ImageCopy,
    image_copies_for_channels,
    post_keys,
    posts_with_references,
)
from network.near_copies import (
    NEAR_COPY_MIN_TOKENS,
    NEAR_COPY_SHINGLE_SIZE,
    NEAR_COPY_THRESHOLD,
    NearCopy,
    near_copies_for_channels,
)
from network.parameters import FixedParameter
from network.utils import (
    DEAD_LEAVES_KEY,
    MESSAGE_SPAN_KEY,
    channel_cutoff_q,
    environment_channels,
    make_date_q,
)
from webapp.models import Channel, ChannelLabel, LabelGroup, LabelParent, Message, ProfilePicture
from webapp.utils.channel_types import channel_type_filter
from webapp.utils.colors import hex_to_rgb

import networkx as nx


def channel_network_data(
    channel: Channel,
    default: dict | None = None,
    skip: frozenset[str] | set[str] = frozenset(),
    dead_leaves_color: str | None = None,
    resolved_label: "tuple[int, str, str] | None" = None,
    group_partitions: "dict[int, tuple[int, str]] | None" = None,
    environment_depth: int | None = None,
) -> dict:
    """Build the graph-node dict for a channel.

    Node colour comes from the channel's *resolved* in-target label in the
    **primary** group for the analysis window (``resolved_label`` =
    ``(label_id, name, color)``); channels with no in-target label in the
    primary group for the window — *dead-leaf* nodes, i.e. out-of-target
    channels an in-target channel forwarded from or mentioned (``t.me/`` link or
    @handle) — fall back to ``dead_leaves_color`` (or, when ``None``,
    ``settings.DEAD_LEAVES_COLOR``). ``group_partitions`` maps every *partition*
    group's pk → ``(label_id, label_color)`` resolved for the window, feeding the
    ``LABELGROUP<id>`` community strategies. The node keys ``organization`` /
    ``resolved_org_*`` keep their names for export back-compat but now hold the
    primary group's label. ``environment_depth`` is the node's citation distance
    from the monitored set — ``0`` in target, ``k`` for an environment node the
    crawler reached ``k`` hops out, ``1`` for a dead leaf.
    """
    default = default or {}
    leaf_color = dead_leaves_color or settings.DEAD_LEAVES_COLOR
    label_color = resolved_label[2] if resolved_label else None
    data: dict = {
        "pk": str(channel.pk),
        "id": channel.telegram_id,
        "label": channel.title,
        "communities": {},
        "color": ",".join(map(str, hex_to_rgb(label_color or leaf_color))),
        "organization": resolved_label[1] if resolved_label else "",
        "resolved_org_id": resolved_label[0] if resolved_label else None,
        "resolved_org_color": label_color,
        "group_partitions": group_partitions or {},
        "pic": channel.profile_picture.picture.url[1:]
        if channel.profile_picture and channel.profile_picture.picture
        else "",
        "url": channel.telegram_url,
        "activity_period": "" if "activity_period" in skip else channel.activity_period,
        "fans": channel.participants_count,
        "in_deg": channel.in_degree,
        "is_lost": channel.is_lost,
        "is_private": channel.is_private,
        "messages_count": 0 if "messages_count" in skip else channel.message_set.count(),
        "out_deg": channel.out_degree,
        "environment_depth": environment_depth,
    }
    data.update(default)
    return data


def _channel_activity_bounds(
    channel_pks: list[int],
) -> dict[int, tuple[datetime.date | None, datetime.date | None]]:
    """Per-channel (earliest, latest) message *date* over all stored messages."""
    bounds: dict[int, tuple[datetime.date | None, datetime.date | None]] = {}
    rows = (
        Message.objects.filter(channel_id__in=channel_pks)
        .exclude(date__isnull=True)
        .values("channel_id")
        .annotate(min_date=Min("date"), max_date=Max("date"))
    )
    for row in rows:
        mn, mx = row["min_date"], row["max_date"]
        # localdate(): bucket into the TIME_ZONE calendar days the message filters
        # (make_date_q / channel_cutoff_q) use, so the clamps fed into
        # resolve_window_label agree with message-level period containment.
        bounds[row["channel_id"]] = (
            timezone.localdate(mn) if mn else None,
            timezone.localdate(mx) if mx else None,
        )
    return bounds


def _group_period_tuples(
    channel: Channel,
    group_id: int,
    *,
    in_target_only: bool,
    child_parent_map: "dict[int, tuple[int, str, str]] | None" = None,
) -> list[tuple[int, str, str, "datetime.date | None", "datetime.date | None"]]:
    """(label_id, label_name, label_color, start, end) for the channel's label periods in ``group_id``.

    With ``in_target_only`` only the channel's *in-target* labels count — used for
    the primary group, whose resolved label is the channel's in-target identity
    (node colour, "organization" column). Otherwise every label in the group is
    included, so a purely descriptive partition whose labels are all out-of-target
    (e.g. a "Nation" group) still resolves a window label and can colour the graph.

    A *container* group's labels are never channel-linked, so ``child_parent_map``
    (child label id → the container label's ``(id, name, color)``) resolves it
    through the child assignments instead: a period on "Italy" counts as a period
    on "Europe". The in-target gate then applies to the child label — the one the
    channel actually holds.

    Reads from prefetched ``channel_labels__label`` so it issues no query.
    """
    periods = []
    for channel_label in channel.channel_labels.all():
        label = channel_label.label
        if not label.is_in_target and in_target_only:
            continue
        if child_parent_map is not None:
            parent = child_parent_map.get(label.id)
            if parent is not None:
                periods.append((*parent, channel_label.start, channel_label.end))
        elif label.group_id == group_id:
            periods.append((label.id, label.name, label.color, channel_label.start, channel_label.end))
    return periods


def resolve_window_label(
    periods: list[tuple[int, str, str, "datetime.date | None", "datetime.date | None"]],
    window_start: datetime.date | None,
    window_end: datetime.date | None,
    channel_created: datetime.date | None,
    data_min: datetime.date | None,
    data_max: datetime.date | None,
) -> tuple[int, str, str] | None:
    """Pick the label whose periods together cover the most days inside the window.

    ``periods`` are the channel's label periods in one group (in-target only for
    the primary group, all labels otherwise). A label's coverage is the number of
    distinct in-window days its periods cover, summed across all of them — a label
    held Jan–Apr and again Sep–Dec beats one held May–Aug in between — and days
    where two periods of the same label overlap (possible in a non-partition group,
    or through two child labels of one container label) count once. Tiebreak: the
    label whose earliest overlapping period starts first, then the label met first.
    ``None`` bounds are clamped — a period start falls back to channel creation /
    earliest activity / window start; a period end to the window end / latest
    activity / today; an open analysis window to the channel's data range.
    Returns ``(label_id, label_name, label_color)`` or ``None`` when no period
    overlaps the window.
    """
    today = timezone.localdate()
    floor = channel_created or data_min or window_start or datetime.date.min
    w_lo = window_start or floor
    w_hi = window_end or data_max or today
    if w_hi < w_lo:
        w_hi = w_lo
    # Per label, in first-seen order: its in-window intervals and its earliest (clamped) start.
    labels: dict[int, tuple[str, str]] = {}
    intervals: dict[int, list[tuple[datetime.date, datetime.date]]] = {}
    earliest_start: dict[int, datetime.date] = {}
    for label_id, label_name, label_color, p_start, p_end in periods:
        s = p_start or floor
        e = p_end or w_hi
        lo, hi = max(s, w_lo), min(e, w_hi)
        if hi < lo:
            continue
        labels.setdefault(label_id, (label_name, label_color))
        intervals.setdefault(label_id, []).append((lo, hi))
        if label_id not in earliest_start or s < earliest_start[label_id]:
            earliest_start[label_id] = s
    best_key: tuple[int, int] | None = None
    best_label: tuple[int, str, str] | None = None
    for label_id, spans in intervals.items():
        # Length of the union of the label's inclusive day intervals.
        days = 0
        covered_to: datetime.date | None = None
        for lo, hi in sorted(spans):
            if covered_to is not None and lo <= covered_to:
                if hi > covered_to:
                    days += (hi - covered_to).days
                    covered_to = hi
                continue
            days += (hi - lo).days + 1
            covered_to = hi
        key = (days, -earliest_start[label_id].toordinal())  # most days; tie -> earliest start
        if best_key is None or key > best_key:
            best_key, best_label = key, (label_id, *labels[label_id])
    return best_label


VALID_EDGE_WEIGHT_STRATEGIES = {"NONE", "TOTAL", "PARTIAL_MESSAGES", "PARTIAL_REFERENCES"}

#: Every edge's ``weight`` is rescaled to ``EDGE_WEIGHT_SCALE · w / max(w)``, so the heaviest edge weighs this.
EDGE_WEIGHT_SCALE = 10
#: Dead-leaf criterion: an out-of-target channel cited (forwarded or mentioned) by at least this many in-target
#: channels, all time (``Channel.in_degree``, counted in distinct channels by ``crawler.degrees``).
DEAD_LEAF_MIN_CITING_CHANNELS = 1

_SOURCE = "network/graph_builder.py"

#: The values fixed in this module that shape the graph (``PARAMETERS.md``). The edge-weight strategy, the
#: window, the scope filters and the near-copy settings are run options, not listed here.
FIXED_PARAMETERS: tuple[FixedParameter, ...] = (
    FixedParameter(
        name="Edge-weight rescale maximum",
        value=EDGE_WEIGHT_SCALE,
        scope="graph",
        affects="Each edge weight is rescaled so the heaviest edge of the graph weighs this much; it sets the "
        "scale of the exported and laid-out weights, while the in/out-strength columns use the un-rescaled "
        "weight and scale-invariant measures (PageRank, HITS) are unchanged.",
        source=f"{_SOURCE}: EDGE_WEIGHT_SCALE",
    ),
    FixedParameter(
        name="Dead-leaf minimum citing channels",
        value=DEAD_LEAF_MIN_CITING_CHANNELS,
        scope="graph",
        affects="With dead leaves drawn, an out-of-target channel enters the graph when at least this many "
        "in-target channels have cited it over all time (Channel.in_degree); one cited only outside the "
        "analysed periods is then dropped as isolated.",
        source=f"{_SOURCE}: DEAD_LEAF_MIN_CITING_CHANNELS",
    ),
)


def _filter_inactive_channels(
    channel_dict: dict[str, dict[str, Any]],
    graph: nx.DiGraph,
    channel_qs: QuerySet[Channel],
    messages_per_channel: dict,
) -> tuple[list[int], QuerySet[Channel]]:
    """Remove in-target channels with no activity in the date range from channel_dict and graph in-place.

    Dead-leaf nodes (channels out of target in the window, pulled in because an in-target channel
    cited them — ``in_target_window`` is false) are exempt: they have no
    in-target period in it, so the period-aware cutoff excludes all of their own messages
    and they would *always* be dropped here, before their incoming citation edges are
    even built. Their window relevance is whether they were cited *within* the window,
    which the degree-0 orphan sweep in ``build_graph`` decides once edges exist.
    """
    active_ids = set(messages_per_channel.keys())
    inactive = [
        cid
        for cid, cdata in channel_dict.items()
        if cdata["channel"].pk not in active_ids and cdata["channel"].in_target_window
    ]
    for cid in inactive:
        graph.remove_node(cid)
        del channel_dict[cid]
    new_channel_ids = [int(cid) for cid in channel_dict]
    return new_channel_ids, channel_qs.filter(pk__in=new_channel_ids)


def _build_edge_list(
    forwarded_counts: dict,
    reference_counts: dict,
    referencing_counts: dict,
    messages_per_channel: dict,
    pk_to_str: dict[int, str],
    edge_weight_strategy: str,
    include_self_references: bool = False,
    copy_counts: dict | None = None,
    image_copy_counts: dict | None = None,
) -> list[list[str | float]]:
    """Compute weighted edge list from raw count dicts.

    Each row: ``[amplifier, cited, weight, weight_forwards, weight_mentions, weight_copies,
    weight_image_copies]``, matching the citation orientation the graph is built in (citing → cited).
    The last four are the raw forward / mention / near-copy / image-copy counts (before any
    normalisation), available for CSV export. ``copy_counts`` is empty unless near-copy edges are on,
    ``image_copy_counts`` unless image-copy edges are.
    """
    copy_counts = copy_counts or {}
    image_copy_counts = image_copy_counts or {}
    edge_list: list[list[str | float]] = []
    for amplifier_pk, source_pk in (
        set(forwarded_counts) | set(reference_counts) | set(copy_counts) | set(image_copy_counts)
    ):
        if not include_self_references and amplifier_pk == source_pk:
            continue
        f_count = forwarded_counts.get((amplifier_pk, source_pk), 0)
        m_count = reference_counts.get((amplifier_pk, source_pk), 0)
        c_count = copy_counts.get((amplifier_pk, source_pk), 0)
        i_count = image_copy_counts.get((amplifier_pk, source_pk), 0)
        total = f_count + m_count + c_count + i_count
        if edge_weight_strategy == "NONE":
            weight = 1.0
        elif edge_weight_strategy == "TOTAL":
            weight = float(total)
        elif edge_weight_strategy == "PARTIAL_MESSAGES":
            message_count = messages_per_channel.get(amplifier_pk, 0)
            weight = total / message_count if message_count else 0.0
        else:  # PARTIAL_REFERENCES (default)
            ref_count = referencing_counts.get(amplifier_pk, 0)
            weight = total / ref_count if ref_count else 0.0
        if weight > 0:
            # Citation orientation: a forward of source's content by amplifier
            # produces an amplifier→source edge, mirroring the citing→cited
            # convention of scientometric PageRank/HITS. Measures that need
            # the opposite content-flow orientation (SIR spreading, trophic
            # level) reverse the graph internally.
            edge: list[str | float] = [pk_to_str[amplifier_pk], pk_to_str[source_pk]]
            edge.extend([weight, float(f_count), float(m_count), float(c_count), float(i_count)])
            edge_list.append(edge)
    return edge_list


def _still_up_q(keep_channels: frozenset[int], message: str = "") -> Q:
    """The posts still up — and every stored post of ``keep_channels``, the closed channels of a ban replay:
    marked lost with the closure or since, they were up in the network the replay rebuilds."""
    still_up = Q(**{f"{message}is_lost": False})
    return still_up | Q(**{f"{message}channel_id__in": keep_channels}) if keep_channels else still_up


def forward_messages_qs(
    channel_ids: list[int],
    start_date: datetime.date | None,
    end_date: datetime.date | None,
    environment_depth: int | None,
    keep_channels: frozenset[int] = frozenset(),
) -> QuerySet[Message]:
    """The messages ``build_graph`` counts as forwards between ``channel_ids``: alive, inside the date window
    and inside their channel's in-target periods (``channel_cutoff_q``), forwarded from another channel of the
    set. Shared with the dyadic export's event list (:mod:`network.dyads`) so both read the same messages."""
    return Message.objects.filter(
        _still_up_q(keep_channels),
        make_date_q(start_date, end_date),
        channel_cutoff_q(environment_depth=environment_depth),
        channel_id__in=channel_ids,
        forwarded_from_id__in=channel_ids,
    )


def reference_rows_qs(
    channel_ids: list[int],
    start_date: datetime.date | None,
    end_date: datetime.date | None,
    environment_depth: int | None,
    keep_channels: frozenset[int] = frozenset(),
) -> QuerySet:
    """The ``Message.references`` rows ``build_graph`` counts as mentions between ``channel_ids`` (same gates as
    :func:`forward_messages_qs`; a mention of the channel the message forwards is the forward itself, not a
    second citation). Shared with :mod:`network.dyads`."""
    return Message.references.through.objects.filter(
        channel_cutoff_q("message__channel", "message__date", environment_depth=environment_depth),
        make_date_q(start_date, end_date, field="message__date"),
        _still_up_q(keep_channels, "message__"),
        channel_id__in=channel_ids,
        message__channel_id__in=channel_ids,
    ).exclude(message__forwarded_from=F("channel"))


def build_graph(
    draw_dead_leaves: bool = False,
    start_date: datetime.date | None = None,
    end_date: datetime.date | None = None,
    channel_types: list[str] | None = None,
    filter_labels: list[int] | None = None,
    edge_weight_strategy: str = "PARTIAL_REFERENCES",
    include_mentions: bool = True,
    include_self_references: bool = False,
    include_lost: bool = False,
    include_private: bool = False,
    dead_leaves_color: str | None = None,
    environment_depth: int | None = None,
    include_near_copies: bool = False,
    near_copy_threshold: float = NEAR_COPY_THRESHOLD,
    near_copy_min_tokens: int = NEAR_COPY_MIN_TOKENS,
    near_copy_shingle_size: int = NEAR_COPY_SHINGLE_SIZE,
    include_image_copies: bool = False,
    image_copy_distance: int = IMAGE_COPY_DISTANCE_DEFAULT,
    keep_channels: frozenset[int] = frozenset(),
) -> tuple[nx.DiGraph, dict[str, dict[str, Any]], list[list[str | float]], QuerySet[Channel]]:
    """Build a directed NetworkX graph from channels in the DB.

    Returns (graph, channel_dict, edge_list, channel_qs).
    Raises ValueError if no edges are found between channels.

    ``include_near_copies`` (off by default) also reads *near-copies* as citations: an
    original message whose text is near-identical (Jaccard resemblance of word shingles ≥
    ``near_copy_threshold``, see :mod:`network.near_copies`) to an earlier original message
    counts as if its channel had forwarded the earliest publication — an edge copier → origin,
    the copying message joining the citing-message denominator, every re-post counting once
    like every forward. A copy whose earliest match is the channel's own post is a self-copy
    and follows ``include_self_references`` like a self-forward. The detected links are kept
    on ``graph.graph["near_copies"]`` for the content measures and the audit CSV.

    ``environment_depth`` (``None`` / ``0`` = off) admits the *environment*: the
    out-of-target channels ``crawl_channels --environment`` reached within that
    many citation hops (``Channel.environment_depth``, see
    ``network.utils.environment_channels``). They are full participants — their
    own stored messages build edges in every direction and count in every
    message-based quantity, through the widened ``channel_cutoff_q`` — but hold
    no label, so they take the dead-leaves colour and are dropped when isolated.
    Every node carries ``environment_depth``: 0 in target, k for an environment
    node, 1 for a dead leaf (cited directly by a monitored channel).

    ``filter_labels`` (container-label ids, e.g. a continent) limits the whole
    analysis to the channels holding a label assigned under at least one of
    them; in-target channels outside the selection are excluded entirely — not
    even as dead leaves — so their citations and messages never enter the graph.

    ``keep_channels`` (channel ids) are not left out for being lost or private now, and their posts are read
    although marked lost: the channels a ban replay looks for in the network as it was before they closed (a
    channel wiped before it stopped answering has every post marked lost). The copies of texts and images
    (``include_near_copies``, ``include_image_copies``) still read the posts up today.

    A *dead-leaf* node is an out-of-target channel that at least one in-target
    channel has forwarded from or mentioned (``t.me/`` link or @handle). Inclusion is
    gated by ``draw_dead_leaves``: the crawl counts the in-target channels citing
    each out-of-target channel (``crawler.degrees``) and stores the count in its
    ``in_degree``, so a non-zero in-degree is exactly the dead-leaf criterion.
    """
    # Node set: channels with an in-target period overlapping [start_date, end_date]
    # (the whole timeline when the window is open), plus dead leaves when requested.
    in_target_sub = ChannelLabel.objects.filter(channel=OuterRef("pk"), label__is_in_target=True)
    if end_date is not None:
        in_target_sub = in_target_sub.filter(Q(start__isnull=True) | Q(start__lte=end_date))
    if start_date is not None:
        in_target_sub = in_target_sub.filter(Q(end__isnull=True) | Q(end__gte=start_date))
    in_target_q = Q(Exists(in_target_sub))
    qs_filter = in_target_q
    if filter_labels:
        under_selection = ChannelLabel.objects.filter(
            channel=OuterRef("pk"), label__parent_links__parent_id__in=filter_labels
        )
        qs_filter &= Q(Exists(under_selection))
    if draw_dead_leaves:
        # Dead-leaf criterion: an out-of-target channel cited (forwarded or
        # mentioned) by some in-target channel. The number of citing channels
        # lives in in_degree under the citation orientation (amplifier→source).
        dead_leaf_q = Q(in_degree__gte=DEAD_LEAF_MIN_CITING_CHANNELS)
        if filter_labels:
            # Under a container-label filter, an in-target channel outside the
            # selection must not slip back in through the dead-leaf gate — its
            # messages would pass the period cutoff and it would participate as
            # a full node, defeating the filter.
            dead_leaf_q &= ~in_target_q
        qs_filter |= dead_leaf_q
    if environment_depth:
        # Environment nodes: the crawler's stamp says how many citation hops out the
        # channel sits. A channel ever in target is a monitored channel and enters only
        # through in_target_q (window permitting), never as environment.
        qs_filter |= Q(pk__in=environment_channels(environment_depth))
    channel_qs: QuerySet[Channel] = Channel.objects.filter(qs_filter, channel_type_filter(channel_types)).annotate(
        in_target_window=Exists(in_target_sub)
    )
    if not include_private:
        channel_qs = channel_qs.exclude(Q(is_private=True) & ~Q(pk__in=keep_channels))
    if not include_lost:
        channel_qs = channel_qs.exclude(Q(is_lost=True) & ~Q(pk__in=keep_channels))
    channel_qs = channel_qs.prefetch_related(
        "channel_labels__label",
        Prefetch(
            "profilepicture_set",
            queryset=ProfilePicture.objects.order_by("-date")[:1],
            to_attr="_prefetched_profile_pics",
        ),
    )

    # Resolve every partition group's window-label per node (feeds LABELGROUP<id> strategies); the
    # primary group additionally drives node colour and the "Label" export column (node attribute "organization").
    primary_group_id = LabelGroup.objects.filter(is_primary=True).values_list("pk", flat=True).first()
    partition_group_ids = list(LabelGroup.objects.filter(is_partition=True).values_list("pk", flat=True))
    # The primary group drives node colour and the "organization" column even when it is not itself a
    # partition group, so its window label must still be resolved; only partition groups, however, feed
    # group_partitions (the LABELGROUP<id> strategies). Resolve the union so a non-partition primary group
    # (or none) no longer silently leaves every node colourless / orphan-prunable.
    partition_id_set = set(partition_group_ids)
    resolve_group_ids = list(partition_group_ids)
    if primary_group_id is not None and primary_group_id not in partition_id_set:
        resolve_group_ids.append(primary_group_id)

    # Container groups' labels are never channel-linked — their partition resolves through
    # the child assignments (channel → nation label → continent). One map per container
    # group: child label id → the container label's (id, name, color).
    # Every container id gets a map (empty when nothing is assigned yet), so a container
    # group always resolves through children — a stray direct channel link never counts.
    container_child_maps: dict[int, dict[int, tuple[int, str, str]]] = {
        cid: {}
        for cid in LabelGroup.objects.filter(pk__in=resolve_group_ids, is_container=True).values_list("pk", flat=True)
    }
    if container_child_maps:
        for link in LabelParent.objects.filter(parent_group_id__in=container_child_maps).select_related("parent"):
            container_child_maps[link.parent_group_id][link.label_id] = (
                link.parent_id,
                link.parent.name,
                link.parent.color,
            )

    _skip = frozenset({"activity_period", "messages_count"})
    graph: nx.DiGraph = nx.DiGraph()
    channel_dict: dict[str, dict[str, Any]] = {}
    channels = list(channel_qs)
    activity_bounds = _channel_activity_bounds([channel.pk for channel in channels])
    # Dead leaves: drawn only because a monitored channel cited them — their own (outgoing) citations are
    # outside the analysis, so the out-tie measures treat them as censored (network.utils.dead_leaf_ids).
    dead_leaves: set[str] = set()
    for channel in channels:
        data_min, data_max = activity_bounds.get(channel.pk, (None, None))
        created = timezone.localdate(channel.date) if channel.date else None
        group_partitions: dict[int, tuple[int, str]] = {}
        resolved_label: tuple[int, str, str] | None = None
        for group_id in resolve_group_ids:
            # The primary group resolves the channel's in-target identity (node colour,
            # "organization" column), so it counts in-target labels only; descriptive
            # groups partition by every label they carry — including all-out-of-target
            # ones like a "Nation" group — so their LABELGROUP<id> colouring still works.
            is_primary = group_id == primary_group_id
            resolved = resolve_window_label(
                _group_period_tuples(
                    channel,
                    group_id,
                    in_target_only=is_primary,
                    child_parent_map=container_child_maps.get(group_id),
                ),
                start_date,
                end_date,
                created,
                data_min,
                data_max,
            )
            if resolved is not None:
                if group_id in partition_id_set:
                    group_partitions[group_id] = (resolved[0], resolved[2])  # (label_id, label_color)
                if is_primary:
                    resolved_label = resolved
        if channel.in_target_window:
            node_depth = 0
        elif environment_depth and (level := channel.environment_level) and level <= environment_depth:
            # The level, not the crawler's stamp: a channel ever in target is never environment, and outside its
            # periods, where none of its posts are read, it is a dead leaf like any other.
            node_depth = level
        else:
            node_depth = 1  # dead leaf: cited directly by a monitored channel
            dead_leaves.add(str(channel.pk))
        node_data = channel_network_data(
            channel,
            skip=_skip,
            dead_leaves_color=dead_leaves_color,
            resolved_label=resolved_label,
            group_partitions=group_partitions,
            environment_depth=node_depth,
        )
        channel_dict[str(channel.pk)] = {"channel": channel, "data": node_data}
        graph.add_node(str(channel.pk), data=node_data)

    channel_ids = [int(channel_id) for channel_id in channel_dict]
    date_q = make_date_q(start_date, end_date)
    cutoff_q = channel_cutoff_q(environment_depth=environment_depth)
    references_through = Message.references.through

    activity = list(
        Message.objects.filter(_still_up_q(keep_channels), date_q, cutoff_q, channel_id__in=channel_ids)
        .values("channel_id")
        .annotate(total=Count("id"), first=Min("date"), last=Max("date"))
    )
    messages_per_channel = {item["channel_id"]: item["total"] for item in activity}

    if start_date or end_date:
        channel_ids, channel_qs = _filter_inactive_channels(channel_dict, graph, channel_qs, messages_per_channel)

    # The days the analysed messages actually span (local days, like every date filter): what an export
    # states as its period when no --startdate / --enddate bounds it.
    kept = set(channel_ids)
    firsts = [item["first"] for item in activity if item["channel_id"] in kept and item["first"]]
    lasts = [item["last"] for item in activity if item["channel_id"] in kept and item["last"]]
    graph.graph[MESSAGE_SPAN_KEY] = (
        (timezone.localdate(min(firsts)).isoformat(), timezone.localdate(max(lasts)).isoformat()) if firsts else None
    )

    forwarded_counts = {
        (item["channel_id"], item["forwarded_from_id"]): item["total"]
        for item in forward_messages_qs(channel_ids, start_date, end_date, environment_depth, keep_channels)
        .values("channel_id", "forwarded_from_id")
        .annotate(total=Count("id"))
    }

    reference_counts = (
        {
            (item["message__channel_id"], item["channel_id"]): item["total"]
            for item in reference_rows_qs(channel_ids, start_date, end_date, environment_depth, keep_channels)
            .values("message__channel_id", "channel_id")
            .annotate(total=Count("id"))
        }
        if include_mentions
        else {}
    )

    # Citing messages per amplifier — the PARTIAL_REFERENCES denominator. Computed for every
    # strategy (one aggregate query) because it is also Emerson's dependence denominator for the
    # dominance analysis: the share of X's citing output that goes to Y.
    has_reference_subq = references_through.objects.filter(message=OuterRef("pk"))
    ref_filter = (
        Q(forwarded_from_id__isnull=False) | Q(Exists(has_reference_subq))
        if include_mentions
        else Q(forwarded_from_id__isnull=False)
    )
    referencing_counts = {
        item["channel_id"]: item["total"]
        for item in Message.objects.filter(_still_up_q(keep_channels), date_q, cutoff_q, channel_id__in=channel_ids)
        .filter(ref_filter)
        .values("channel_id")
        .annotate(total=Count("id"))
    }

    # Near-copies: text re-posted without the forward header, read as a forward of the earliest
    # publication. Each copying message is one citation event copier → origin and one citing
    # message for the PARTIAL_REFERENCES denominator — unless it already counts there through a
    # mention it carries (a forwarded message can never be a copy, by construction).
    near_copies: list[NearCopy] = []
    copy_counts: dict[tuple[int, int], int] = {}
    if include_near_copies:
        near_copies = near_copies_for_channels(
            channel_ids,
            cutoff_q=cutoff_q,
            start_date=start_date,
            end_date=end_date,
            threshold=near_copy_threshold,
            min_tokens=near_copy_min_tokens,
            shingle_size=near_copy_shingle_size,
        )
        already_citing: set[int] = set()
        if include_mentions:
            copy_ids = [link.copy_id for link in near_copies]
            for start in range(0, len(copy_ids), 500):
                already_citing.update(
                    references_through.objects.filter(message_id__in=copy_ids[start : start + 500])
                    .values_list("message_id", flat=True)
                    .distinct()
                )
        for link in near_copies:
            pair = (link.copy_channel_id, link.origin_channel_id)
            copy_counts[pair] = copy_counts.get(pair, 0) + 1
            if link.copy_id not in already_citing:
                referencing_counts[link.copy_channel_id] = referencing_counts.get(link.copy_channel_id, 0) + 1
    graph.graph["near_copies"] = near_copies
    graph.graph["near_copies_enabled"] = bool(include_near_copies)

    # Image copies: a picture post re-posting an earlier post's image without a forward header (network.image_copies)
    # — one citation event per copying post, which joins the citing-message denominator unless the post already
    # counts there (a mention, or a text near-copy, in any of its messages: an album's caption and its first
    # picture need not be the same message).
    image_copies: list[ImageCopy] = []
    image_copy_counts: dict[tuple[int, int], int] = {}
    copy_posts: dict[int, tuple] = {}
    if include_image_copies:
        detection = image_copies_for_channels(
            channel_ids, cutoff_q=cutoff_q, start_date=start_date, end_date=end_date, distance=image_copy_distance
        )
        image_copies = detection["links"]
        graph.graph["image_post_counts"] = detection["image_posts"]
        graph.graph["image_copied_posts"] = detection["copied_posts"]
        copy_posts = post_keys(link.copy_id for link in (*near_copies, *image_copies))
        image_posts = {copy_posts.get(link.copy_id, ("m", link.copy_id)) for link in image_copies}
        citing_posts = {copy_posts.get(link.copy_id, ("m", link.copy_id)) for link in near_copies}
        if include_mentions:
            citing_posts |= posts_with_references(image_posts)
        for link in image_copies:
            pair = (link.copy_channel_id, link.origin_channel_id)
            image_copy_counts[pair] = image_copy_counts.get(pair, 0) + 1
            if copy_posts.get(link.copy_id, ("m", link.copy_id)) not in citing_posts:
                referencing_counts[link.copy_channel_id] = referencing_counts.get(link.copy_channel_id, 0) + 1
    graph.graph["image_copies"] = image_copies
    graph.graph["image_copies_enabled"] = bool(include_image_copies)
    graph.graph["image_copy_distance"] = int(image_copy_distance)
    # The post of each copying message (text or image), for the measures to count a re-post once
    # (``measures._content._copy_links``), and the channels the image detection covers: the whole analysis,
    # before the sweep below drops a channel left without a tie (an environment channel whose image others
    # re-post without citing it is still where that image was seen first).
    graph.graph["copy_posts"] = copy_posts
    graph.graph["image_copy_channel_ids"] = tuple(channel_ids)

    for entry in channel_dict.values():
        entry["data"]["citing_messages"] = int(referencing_counts.get(entry["channel"].pk, 0))

    pk_to_str: dict[int, str] = {data["channel"].pk: cid for cid, data in channel_dict.items()}
    edge_list = _build_edge_list(
        forwarded_counts,
        reference_counts,
        referencing_counts,
        messages_per_channel,
        pk_to_str,
        edge_weight_strategy,
        include_self_references=include_self_references,
        copy_counts=copy_counts,
        image_copy_counts=image_copy_counts,
    )

    if not edge_list:
        raise ValueError("There are no relationships between channels.")

    max_weight = max(edge[2] for edge in edge_list)
    for edge in edge_list:
        graph.add_edge(
            edge[0],
            edge[1],
            weight=EDGE_WEIGHT_SCALE * edge[2] / max_weight if max_weight else 0.0,
            # Un-rescaled tie weight (before the ×EDGE_WEIGHT_SCALE/max normalisation): portable across
            # exports and used for the displayed In-/Out-strength node measures.
            weight_raw=float(edge[2]),
            weight_forwards=edge[3],
            weight_mentions=edge[4],
            weight_copies=edge[5],
            weight_image_copies=edge[6],
        )

    # Remove the nodes out of target in the window that ended up with no edges. Dead leaves
    # earned their slot via the all-time, window-blind ``Channel.in_degree`` but edge
    # construction is period-aware (``channel_cutoff_q``), so a leaf cited solely outside
    # those periods — or inside a restricted analysis window with no citations — keeps no
    # edge; an environment channel can have none either. ``_filter_inactive_channels``
    # exempts them on the promise that this sweep decides their fate, so it must run
    # regardless of ``draw_dead_leaves``. In-target nodes are kept even when isolated — they
    # are subjects of the analysis. What is in target is read off the periods of every label
    # group (``in_target_window``), not off the primary group's label: a channel can be in
    # target through another group alone.
    orphaned = [
        cid
        for cid in list(channel_dict)
        if graph.degree(cid) == 0 and not channel_dict[cid]["channel"].in_target_window
    ]
    for cid in orphaned:
        graph.remove_node(cid)
        del channel_dict[cid]
    channel_qs = channel_qs.filter(pk__in=[int(cid) for cid in channel_dict])
    graph.graph[DEAD_LEAVES_KEY] = frozenset(cid for cid in dead_leaves if cid in channel_dict)

    return graph, channel_dict, edge_list, channel_qs
