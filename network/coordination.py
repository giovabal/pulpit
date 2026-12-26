"""Temporal co-forwarding coordination analysis.

Two channels form a *coordination tie* when they repeatedly forward the **same
origin message** within a short time window of each other. This is a second
network layer, deliberately distinct from the citation graph: the citation
graph records *who amplifies whom*; the coordination graph records *who moves
in step with whom*. Because every event is a dyadic fact carrying its own
timestamp (channel X forwarded origin message M at time t), the layer is fully
consistent with Pulpit's one-degree attribution model — no path or flow claim
is involved.

Method lineage: coordinated link-sharing behaviour (Giglietto, Righetti, Rossi
& Marino 2020), coordination-network detection from action traces (Pacheco,
Hui, Torres-Lugo, Truong, Flammini & Menczer 2021; Nizzoli, Tardelli, Avvenuti,
Cresci & Tesconi 2021), and the synchronized-action framework (Magelinski, Ng &
Carley 2022).

The window and the repetition threshold (``min_events`` distinct shared origins
per pair) are conventions. The studies that use such thresholds set them by
judgement, and the field has no agreed null model to set them against
(Mannocci, Mazza, Monreale, Tesconi & Cresci 2026). Repetition does not by
itself tell arrangement from coincidence: an origin that many channels forward
within minutes puts every two of them in step, and two channels that share
many origins reach any fixed count. Two things are therefore added to the
ties, and neither changes which pairs meet the thresholds unless asked to:

* each tie carries what one notion of chance gives it (:data:`CHANCE_RULE`,
  :class:`TieChance`): a description, by which no tie is dropped;
* the ties can be reduced to their disparity-filter backbone
  (``backbone_alpha``; Serrano, Boguñá & Vespignani 2009), the filter the
  coordination studies with a validation step apply (Nizzoli et al. 2021).

What chance gives a tie. Within one origin, keep the moments at which it was
forwarded and let it not matter which channel forwarded at which of them: two
of its ``k`` forwarders are then in step with probability ``m / C(k, 2)``,
``m`` being the pairs of its forwards that are in step. The origins two
channels both forwarded are independent draws of this kind, so the in-step
origins of the pair are a sum of independent yes/no draws: its mean is the
expected count and its upper tail the p, both exact, with no random draw.
This holds fixed who forwarded what (the two channels' volumes and their
common sources) and each origin's own burst. It does not hold fixed a
channel's own speed: two channels that are each quick on the same sources are
in step more often than it expects, with no arrangement between them. And an
origin that only the two forwarded says nothing: its probability is 1 when
they are in step. It is the reading of chance that Iannucci, Matakos & Kivelä
(2026, a preprint) call the item-virality null model (they redraw the times
with replacement). Of the four null models they compare on labelled
operations it is the one that leaves least of the operations' signal, the
p-values of the pairs known to coordinate close to uniform; a null model that
attributes more timing patterns to chance, they write, "also absorbs the
coordination itself". The p is one tie's own, uncorrected for the number of
ties, and it is not an error rate.

Origin identity: Telegram attributes every forward to the original author, so
a forward row identifies its origin message as ``(forwarded_from,
fwd_from_channel_post)``; rows missing the post id fall back to
``(forwarded_from, fwd_from_date)`` (channel + original timestamp), and rows
carrying neither are skipped. Per channel and origin only the *earliest*
forward counts — re-shares of the same origin by the same channel are not
extra events.

An album is one post. Telegram stores it as one message per picture or video,
each with a post id of its own, and a forward of the album as as many forwards
kept together in one album of the forwarding channel. The origin posts a
channel forwarded in one album are therefore one origin (``ALBUM_RULE``):
counted message by message, two channels forwarding the same album of three
pictures once met a repetition threshold of three shared origins.
"""

import datetime
import math
from collections import Counter
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass, field

from django.db.models import F, Q

from network.parameters import FixedParameter
from network.robustness.disparity_filter import SINGLE_TIES_DEFAULT, disparity_filter, has_uniform_weights
from network.utils import channel_cutoff_q, make_date_q
from webapp.models import Message

import networkx as nx
import numpy as np

DEFAULT_WINDOW_SECONDS = 300
DEFAULT_MIN_EVENTS = 3

# Origin identity: a forward's origin message is its ``forwarded_from`` channel plus the first of
# these forward-header fields that is set (the original post id, else the original timestamp); a
# forward carrying neither is skipped. Shared with the vacancy analysis' content-continuity score.
ORIGIN_IDENTITY_FIELDS: tuple[str, ...] = ("fwd_from_channel_post", "fwd_from_date")
# What makes one origin of an album (``compute_coordination``).
ALBUM_RULE = (
    "the origin posts of one channel that a forwarding channel carries in one album of its own are one origin, "
    "for every channel that forwarded any of them; a channel's forward of it is its earliest forward of any of them"
)
# Decimal places of the reported coordinated-forward share (``coordination_ratio``).
RATIO_DECIMALS = 4
# What chance is, for the figures each tie carries (``TieChance``, ``_tie_chance``).
CHANCE_RULE = (
    "within each origin the moments at which it was forwarded stay, and it does not matter which channel forwarded "
    "at which of them: two of its forwarders are in step with the share of the pairs of its forwards that are"
)
# Decimal places of the in-step origins chance gives a tie and of the ratio of the observed ones to them, and
# significant digits of the tie's p.
EXPECTED_DECIMALS = 3
P_SIGNIFICANT_DIGITS = 6

_SOURCE = "network/coordination.py"

#: The values fixed in this module that shape the coordination layer (``PARAMETERS.md``). The
#: co-forwarding window and the minimum shared origins are run options (``--coordination-window`` /
#: ``--coordination-min-events``), not listed here.
FIXED_PARAMETERS: tuple[FixedParameter, ...] = (
    FixedParameter(
        name="Origin-message identity",
        value=ORIGIN_IDENTITY_FIELDS,
        scope="coordination",
        affects="Two forwards share an origin when they come from the same channel and carry the same value in "
        "the first of these fields that is set (post id, else original timestamp); forwards with neither "
        "are skipped, and per channel and origin only the earliest forward counts.",
        source=f"{_SOURCE}: ORIGIN_IDENTITY_FIELDS",
    ),
    FixedParameter(
        name="Albums",
        value=ALBUM_RULE,
        scope="coordination",
        affects="An album forwarded whole is one shared origin, not one for each of its pictures: it counts once "
        "toward the minimum of shared origins, in the weight of a tie and in a channel's forwarded origins.",
        source=f"{_SOURCE}: ALBUM_RULE",
        note="Telegram keeps the forwards of an album in one album of the forwarding channel (Message.grouped_id); "
        "the album of the origin channel is not always stored, the forwards are.",
    ),
    FixedParameter(
        name="Coordinated-forward share decimals",
        value=RATIO_DECIMALS,
        scope="coordination",
        affects="Decimal places the per-channel coordinated-forward share (coordination_ratio) is rounded to.",
        source=f"{_SOURCE}: RATIO_DECIMALS",
    ),
    FixedParameter(
        name="Chance of an in-step forward",
        value=CHANCE_RULE,
        scope="coordination",
        affects="The in-step origins expected of each tie and the p of its count (data_coordination/ties.csv). "
        "They describe the ties: none is kept or dropped by them.",
        source=f"{_SOURCE}: CHANCE_RULE",
        note="Who forwarded what and each origin's own burst are held fixed, a channel's own speed is not; an "
        "origin only the two channels forwarded says nothing. The p is one tie's own, uncorrected for the number "
        "of ties, and no error rate. The item-virality reading of chance of Iannucci, Matakos & Kivelä (2026), "
        "here without replacement.",
    ),
    FixedParameter(
        name="Expected in-step origins decimals",
        value=EXPECTED_DECIMALS,
        scope="coordination",
        affects="Decimal places of the in-step origins chance gives a tie, and of the ratio of the observed ones "
        "to them (data_coordination/ties.csv).",
        source=f"{_SOURCE}: EXPECTED_DECIMALS",
    ),
    FixedParameter(
        name="Tie p significant digits",
        value=P_SIGNIFICANT_DIGITS,
        scope="coordination",
        affects="Significant digits the p of a tie is written with (data_coordination/ties.csv).",
        source=f"{_SOURCE}: P_SIGNIFICANT_DIGITS",
    ),
)

# Coordination-specific node measures, in the order the map's "Nodes dimension"
# selector should offer them (the first entry is the default size key).
COORDINATION_MEASURES: list[tuple[str, str]] = [
    ("coordination_strength", "Coordinated co-forwards"),
    ("coordination_partners", "Coordination partners"),
    ("coordination_ratio", "Coordinated-forward share"),
]

# Context columns copied verbatim from the main graph's base measures, so the
# coordination map's info panel and size selector keep the familiar volume keys.
_CONTEXT_MEASURES: list[tuple[str, str]] = [
    ("in_deg", "In-strength"),
    ("out_deg", "Out-strength"),
    ("fans", "Subscribers"),
    ("messages_count", "Messages"),
]


def coordination_measures_labels() -> list[tuple[str, str]]:
    """(key, label) pairs for the coordination map's ``channels.json``."""
    return COORDINATION_MEASURES + _CONTEXT_MEASURES


class AlbumOrigins:
    """Origin posts, those of one album joined into one origin (:data:`ALBUM_RULE`).

    A post is a tuple beginning with its channel. :meth:`carry` tells of each post a channel forwarded (or
    published) in an album of its own; once every row is read, :meth:`origin_of` gives the post standing for the
    album a post belongs to, itself when it is in none.
    """

    def __init__(self) -> None:
        # Each post points to another post of its album, or to itself.
        self._album_of: dict[tuple, tuple] = {}
        # (carrying channel, its album, origin channel) -> the first origin post read of that album.
        self._first: dict[tuple[int, int, int], tuple] = {}

    def carry(self, channel_id: int, grouped_id: int | None, post: tuple) -> None:
        if grouped_id is None:
            return
        first = self._first.setdefault((channel_id, grouped_id, post[0]), post)
        self._album_of[self.origin_of(post)] = self.origin_of(first)

    def origin_of(self, post: tuple) -> tuple:
        album_of = self._album_of
        root = post
        while album_of.get(root, root) != root:
            root = album_of[root]
        while album_of.get(post, post) != root:
            album_of[post], post = root, album_of[post]
        return root


@dataclass(frozen=True)
class TieChance:
    """What :data:`CHANCE_RULE` gives one tie. It describes the tie: none is kept or dropped by it.

    ``shared``: the origins both channels forwarded, in step or not. ``expected``: the in-step origins chance
    gives the pair over them. ``ratio``: the tie's in-step origins over that expectation. ``p``: the
    probability of at least the tie's in-step origins.
    """

    shared: int
    expected: float
    ratio: float
    p: float


@dataclass(frozen=True)
class CoordinationResult:
    """Outcome of :func:`compute_coordination`.

    ``edges`` holds one entry per retained (unordered) channel pair — node ids
    are the graph convention ``str(channel.pk)``, ``a < b`` numerically — with
    the number of distinct origin messages the pair co-forwarded inside the
    window. ``node_scores`` covers exactly the channels appearing in ``edges``.
    ``chance`` gives, for each of those pairs by its two node ids, what chance
    gives the tie (:class:`TieChance`).

    ``backbone_alpha`` is the disparity filter the ties went through (``None``:
    none was asked), ``thresholded`` the pairs that met the thresholds before
    it — ``len(edges)`` without one — and ``backbone_skipped`` whether it was
    left out because every tie weighed the same, where the filter has nothing
    to compare (the ties are then all kept).
    """

    edges: list[tuple[str, str, int]]
    node_scores: dict[str, dict[str, float]]
    channels_seen: int
    origins_seen: int
    window_seconds: int
    min_events: int
    chance: dict[tuple[str, str], TieChance] = field(default_factory=dict)
    backbone_alpha: float | None = None
    thresholded: int = 0
    backbone_skipped: bool = False

    @property
    def node_ids(self) -> list[str]:
        ids = {a for a, _b, _n in self.edges} | {b for _a, b, _n in self.edges}
        return sorted(ids, key=int)


def _window_pairs(
    entries: list[tuple[datetime.datetime, int]],
    window: datetime.timedelta,
) -> Iterator[tuple[int, int]]:
    """Unordered channel pairs whose forward times lie within ``window`` of each other.

    ``entries`` is one origin message's ``(first_forward_time, channel_id)``
    list, sorted by time; each channel appears at most once, so every yielded
    pair is a distinct co-forwarding event for that origin.
    """
    for i in range(len(entries) - 1):
        t_i, ch_i = entries[i]
        for j in range(i + 1, len(entries)):
            t_j, ch_j = entries[j]
            if t_j - t_i > window:
                break
            yield (ch_i, ch_j) if ch_i < ch_j else (ch_j, ch_i)


def _at_least(probabilities: Sequence[float], count: int) -> float:
    """P(at least ``count`` successes) among independent draws with these probabilities: the upper tail of a
    Poisson-binomial count, exact. The successes from ``count`` up are kept as one mass, so that a small tail is
    added up and not read as one minus the rest."""
    if count <= 0:
        return 1.0
    below = np.zeros(count)  # P(successes so far == j), for j < count
    below[0] = 1.0
    reached = 0.0
    for p in probabilities:
        reached += float(below[-1]) * p
        below[1:] = below[1:] * (1.0 - p) + below[:-1] * p
        below[0] *= 1.0 - p
    return min(1.0, reached)


def _tie_chance(in_step: int, rates: Iterable[float], shared: int) -> TieChance:
    """What chance gives a tie of ``in_step`` in-step origins (:data:`CHANCE_RULE`): ``rates`` are the in-step
    shares of the origins the two channels both forwarded, those where no two forwards are in step left out,
    ``shared`` the number of all of them."""
    # Sorted: the sum and the tail are then the same whatever order the origins were read in.
    ordered = sorted(rates)
    expected = math.fsum(ordered)
    p = _at_least(ordered, in_step)
    return TieChance(
        shared=shared,
        expected=round(expected, EXPECTED_DECIMALS),
        # An in-step origin has a share above zero, so a tie's expectation is never zero.
        ratio=round(in_step / expected, EXPECTED_DECIMALS) if expected else 0.0,
        p=float(f"{p:.{P_SIGNIFICANT_DIGITS}g}"),
    )


def _backbone(
    ties: dict[tuple[int, int], int], alpha: float, single_ties: str
) -> tuple[dict[tuple[int, int], int], bool]:
    """The ties of the disparity-filter backbone at ``alpha`` (Serrano, Boguñá & Vespignani 2009), and whether
    the filter was left out because every tie weighs the same.

    A tie is mutual, so it is tested as a tie of each of its two channels and kept when it carries more of the
    in-step origins of either than an even spread over that channel's ties gives. ``single_ties`` is what a
    channel with one tie is worth (``network.robustness.disparity_filter``)."""
    graph: nx.DiGraph = nx.DiGraph()
    for (a, b), n in ties.items():
        graph.add_edge(a, b, weight=float(n))
        graph.add_edge(b, a, weight=float(n))
    if has_uniform_weights(graph):
        return ties, True
    kept = disparity_filter(graph, alpha=alpha, single_ties=single_ties)
    return {pair: n for pair, n in ties.items() if kept.has_edge(*pair)}, False


def _first_forwards(
    channel_ids: Iterable[int],
    *,
    start_date: datetime.date | None = None,
    end_date: datetime.date | None = None,
    environment_depth: int | None = None,
    albums: bool = True,
) -> dict[tuple, dict[int, datetime.datetime]]:
    """For each origin the channels of ``channel_ids`` forwarded, when each of them first did: origin key →
    {channel id: its earliest forward}, the posts of an album under one key (:data:`ALBUM_RULE`). What
    :func:`compute_coordination` reads its ties from; its docstring says which messages count."""
    fwd_q = (
        Q(channel_id__in=list(channel_ids))
        & Q(forwarded_from__isnull=False)
        & ~Q(channel_id=F("forwarded_from_id"))
        & Q(date__isnull=False)
        & make_date_q(start_date, end_date)
        & channel_cutoff_q(environment_depth=environment_depth)
    )
    rows = (
        Message.objects.alive()
        .filter(fwd_q)
        .values("channel_id", "forwarded_from_id", *ORIGIN_IDENTITY_FIELDS, "date", "grouped_id")
        .iterator()
    )

    # origin post -> {channel_id: earliest forward time}
    forwards_of_post: dict[tuple, dict[int, datetime.datetime]] = {}
    origins = AlbumOrigins()

    for row in rows:
        identity = next((f for f in ORIGIN_IDENTITY_FIELDS if row[f] is not None), None)
        if identity is None:
            continue  # origin message unidentifiable
        post = (row["forwarded_from_id"], identity, row[identity])
        if albums:
            origins.carry(row["channel_id"], row["grouped_id"], post)
        per_channel = forwards_of_post.setdefault(post, {})
        current = per_channel.get(row["channel_id"])
        if current is None or row["date"] < current:
            per_channel[row["channel_id"]] = row["date"]

    # origin key -> {channel_id: earliest forward time}, an album's posts under one key.
    first_forward: dict[tuple, dict[int, datetime.datetime]] = {}
    for post, forwards in forwards_of_post.items():
        per_channel = first_forward.setdefault(origins.origin_of(post), {})
        for channel_id, moment in forwards.items():
            current = per_channel.get(channel_id)
            if current is None or moment < current:
                per_channel[channel_id] = moment
    return first_forward


def compute_coordination(
    channel_ids: Iterable[int],
    *,
    start_date: datetime.date | None = None,
    end_date: datetime.date | None = None,
    window_seconds: int = DEFAULT_WINDOW_SECONDS,
    min_events: int = DEFAULT_MIN_EVENTS,
    environment_depth: int | None = None,
    albums: bool = True,
    backbone_alpha: float | None = None,
    single_ties: str = SINGLE_TIES_DEFAULT,
) -> CoordinationResult:
    """Build the co-forwarding coordination network over ``channel_ids``.

    ``albums=False`` reads every picture of an album as an origin of its own, as until 0.32: it is there for
    ``validation/coordination_albums.py`` to count what the album rule changes, and no analysis asks for it.

    ``backbone_alpha`` (in ``(0, 1)``; ``None`` or 0: off) keeps, of the pairs that met the thresholds, those of
    their disparity-filter backbone (:func:`_backbone`, with ``single_ties`` for a channel that has one tie);
    the node scores are then those of the backbone. Every retained tie carries what chance gives it
    (``CoordinationResult.chance``, :data:`CHANCE_RULE`), with or without a backbone.

    Queries the same message universe as the citation graph: alive messages,
    inside the export window, period-aware via ``channel_cutoff_q()`` (a
    message counts only while its channel is in an in-target period — or, with
    ``environment_depth``, belongs to an environment channel within that many
    hops), and never self-forwards. The origin channel does not need to be in
    ``channel_ids`` — two in-target channels co-forwarding an out-of-target
    origin is still coordination *between them*.

    Node scores (post-filter, i.e. counted over retained pairs only):

    * ``coordination_partners`` — distinct channels the channel keeps a tie with;
    * ``coordination_strength`` — total co-forwarding events across those ties
      (the sum of the channel's edge weights);
    * ``coordination_ratio`` — share of the channel's forwarded origins that
      were co-forwarded with at least one retained partner, in [0, 1].
    """
    first_forward = _first_forwards(
        channel_ids, start_date=start_date, end_date=end_date, environment_depth=environment_depth, albums=albums
    )

    window = datetime.timedelta(seconds=window_seconds)
    sorted_entries: dict[tuple, list[tuple[datetime.datetime, int]]] = {
        okey: sorted((t, ch) for ch, t in per.items()) for okey, per in first_forward.items() if len(per) > 1
    }

    pair_events: Counter[tuple[int, int]] = Counter()
    # origin key -> the share of the pairs of its forwards that are in step, where any is (CHANCE_RULE).
    in_step_rate: dict[tuple, float] = {}
    for okey, entries in sorted_entries.items():
        # set(): guard against counting a pair twice for one origin (cannot
        # happen with deduped entries, but the invariant is cheap to enforce).
        in_step = set(_window_pairs(entries, window))
        for pair in in_step:
            pair_events[pair] += 1
        if in_step:
            in_step_rate[okey] = len(in_step) / math.comb(len(entries), 2)

    kept = {pair: n for pair, n in pair_events.items() if n >= min_events}
    thresholded = len(kept)
    backbone_skipped = False
    if backbone_alpha and kept:
        kept, backbone_skipped = _backbone(kept, backbone_alpha, single_ties)

    # Second pass: per-channel coordinated-origin sets, counted over retained pairs only, and the
    # origins of two forwarders or more each tied channel forwarded.
    tied = {channel for pair in kept for channel in pair}
    coordinated_origins: dict[int, set[tuple]] = {}
    origins_of: dict[int, set[tuple]] = {channel: set() for channel in tied}
    for okey, entries in sorted_entries.items():
        for _moment, channel in entries:
            if channel in tied:
                origins_of[channel].add(okey)
        for a, b in set(_window_pairs(entries, window)):
            if (a, b) in kept:
                coordinated_origins.setdefault(a, set()).add(okey)
                coordinated_origins.setdefault(b, set()).add(okey)

    chance: dict[tuple[str, str], TieChance] = {}
    for (a, b), n in kept.items():
        both = origins_of[a] & origins_of[b]
        chance[(str(a), str(b))] = _tie_chance(n, (in_step_rate[o] for o in both if o in in_step_rate), len(both))

    origins_forwarded: Counter[int] = Counter()
    for per_channel in first_forward.values():
        for ch in per_channel:
            origins_forwarded[ch] += 1

    partners: Counter[int] = Counter()
    strength: Counter[int] = Counter()
    for (a, b), n in kept.items():
        partners[a] += 1
        partners[b] += 1
        strength[a] += n
        strength[b] += n

    node_scores: dict[str, dict[str, float]] = {}
    for ch in partners:
        total = origins_forwarded.get(ch, 0)
        coordinated = len(coordinated_origins.get(ch, ()))
        node_scores[str(ch)] = {
            "partners": partners[ch],
            "strength": strength[ch],
            "ratio": round(coordinated / total, RATIO_DECIMALS) if total else 0.0,
        }

    edges = sorted(((str(a), str(b), n) for (a, b), n in kept.items()), key=lambda e: (int(e[0]), int(e[1])))
    return CoordinationResult(
        edges=edges,
        node_scores=node_scores,
        channels_seen=len(origins_forwarded),
        origins_seen=len(first_forward),
        window_seconds=window_seconds,
        min_events=min_events,
        chance=chance,
        backbone_alpha=backbone_alpha or None,
        thresholded=thresholded,
        backbone_skipped=backbone_skipped,
    )


def build_nx_graph(result: CoordinationResult, main_graph: nx.DiGraph) -> nx.DiGraph:
    """NetworkX graph of the coordination ties, ready for the layout pipeline.

    Coordination is symmetric, so every tie is materialised in both directions
    (the map viewer then lists partners under "Two ways connections", which is
    the truthful rendering). Node ``data`` dicts are shared with the main
    citation graph so colours and metadata stay identical across the two maps.
    """
    g: nx.DiGraph = nx.DiGraph()
    for node_id in result.node_ids:
        data = main_graph.nodes[node_id].get("data") if main_graph.has_node(node_id) else None
        g.add_node(node_id, data=data)
    for a, b, n in result.edges:
        g.add_edge(a, b, weight=float(n))
        g.add_edge(b, a, weight=float(n))
    return g
