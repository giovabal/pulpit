"""Robustness metrics for directed weighted graphs.

Four families of metrics:

1. **Attack curves** — :func:`attack_curve` returns the residual normalised
   size ``S(q)`` for ``q = 0, 1, …, N`` after removing the ``q`` first nodes
   of a given order, with four choices of *size*:

       ``"WCC"``      fraction of nodes in the largest residual weakly-connected component
       ``"SCC"``      fraction of nodes in the largest residual strongly-connected component
       ``"REACH"``    fraction of ordered pairs still connected by a directed path
       ``"STRENGTH"`` fraction of the graph's total edge weight carried by the
                      heaviest residual weakly-connected component

   The node-counting metrics are normalised by the *original* node count ``N``
   so that ``R = (1/N) Σ_{q=1..N} S(q)`` (:func:`r_index`) ranges between 1/N
   (immediate collapse) and (N − 1)/2N < 0.5, the value of a network that stays
   whole to its last node — the Schneider et al. 2011 framework; 0.5 is the
   ceiling, not the midpoint (REACH tops out near 1/3).  ``STRENGTH`` is
   normalised by the original *total edge weight* instead: the strength still
   carried by the largest connected component (Dall'Asta, Barrat, Barthélemy &
   Vespignani 2006), which catches attacks that leave the component *large* but
   gut the citation weight it carries — damage the unweighted sizes cannot see
   (Bellingeri & Cassi 2018).

2. **Critical threshold** — :func:`critical_threshold` returns the fraction
   of removed nodes at which ``S(f)`` first drops below ``drop_to`` times its
   initial value.

3. **Weighted global efficiency** — :func:`weighted_global_efficiency`
   computes Latora-Marchiori (PRL 2001) global efficiency with edge distance
   ``d_ij = 1 / w_ij``, a pair without a directed path counting 0;
   :func:`efficiency_curve` samples it along a removal order on a coarse grid
   (it costs an all-pairs Dijkstra per evaluation, so a per-removal curve is
   prohibitive), always over the pairs of the intact graph, as the
   attack-tolerance studies read it (Crucitti et al. 2003).

4. **One-shot residuals** — :func:`residual_sizes` evaluates all four sizes
   once after a block removal, the building block of the ban-wave scenarios
   in :mod:`network.robustness.scenarios`.

References:
    Schneider, C. M., Moreira, A. A., Andrade, J. S., Havlin, S. & Herrmann,
        H. J. (2011). Mitigation of malicious attacks on networks. *PNAS*
        108(10), 3838-3841. https://doi.org/10.1073/pnas.1009440108
    Bellingeri, M., Cassi, D. & Vincenzi, S. (2014). Efficiency of attack
        strategies on complex model and real-world networks. *Physica A* 414,
        174-180. https://doi.org/10.1016/j.physa.2014.06.079
    Bellingeri, M. & Cassi, D. (2018). Robustness of weighted networks.
        *Physica A* 489, 47-55. https://doi.org/10.1016/j.physa.2017.07.020
    Latora, V. & Marchiori, M. (2001). Efficient behavior of small-world
        networks. *Phys. Rev. Lett.* 87(19), 198701.
        https://doi.org/10.1103/PhysRevLett.87.198701
    Crucitti, P., Latora, V., Marchiori, M. & Rapisarda, A. (2003).
        Efficiency of scale-free networks: error and attack tolerance.
        *Physica A* 320, 622-642.
        https://doi.org/10.1016/S0378-4371(02)01545-5
"""

from collections.abc import Iterable
from typing import Any, Literal

from network.parameters import FixedParameter

import networkx as nx
import numpy as np

type ResidualMetric = Literal["WCC", "SCC", "REACH", "STRENGTH"]
_VALID_METRICS: frozenset[str] = frozenset({"WCC", "SCC", "REACH", "STRENGTH"})

# f_c is the first removed fraction at which S(f) falls below this share of S(0).
CRITICAL_DROP_TO = 0.05
# The weighted-efficiency curve is evaluated at this many + 1 evenly spaced removal counts.
EFFICIENCY_GRID_POINTS = 20
# The pairs the weighted efficiency is a mean over (``weighted_global_efficiency``'s ``n0``).
EFFICIENCY_PAIRS_RULE = "every ordered pair of channels of the intact graph; a pair without a directed path counts 0"

_SOURCE = "network/robustness/metrics.py"

#: The values fixed in this module (``PARAMETERS.md``).  The REACH source sample is a run option
#: (``--robustness-sample``), not listed here.
FIXED_PARAMETERS: tuple[FixedParameter, ...] = (
    FixedParameter(
        name="Critical-threshold drop",
        value=CRITICAL_DROP_TO,
        scope="robustness",
        affects="The critical threshold f_c of each attack curve is the first fraction of removed nodes at "
        "which the residual size falls below this share of its initial value. Where that share of the largest "
        "component (weak or strong) is one channel or less, only the last removal can cross it: f_c is then "
        "left empty.",
        source=f"{_SOURCE}: CRITICAL_DROP_TO",
    ),
    FixedParameter(
        name="Efficiency-curve grid points",
        value=EFFICIENCY_GRID_POINTS,
        scope="robustness",
        affects="The weighted global efficiency is evaluated at this many + 1 evenly spaced removal counts "
        "(always including none and all removed), not after every removal.",
        source=f"{_SOURCE}: EFFICIENCY_GRID_POINTS",
        note="Each evaluation costs an all-pairs Dijkstra over what is left of the graph.",
    ),
    FixedParameter(
        name="Efficiency-curve pairs",
        value=EFFICIENCY_PAIRS_RULE,
        scope="robustness",
        affects="The weighted global efficiency E(f) is the sum of 1/distance over every ordered pair still "
        "joined by a directed path, divided by the number of ordered pairs of the intact graph. A removed channel "
        "is a channel nothing reaches, so the curve can only fall along an attack.",
        source=f"{_SOURCE}: EFFICIENCY_PAIRS_RULE",
        note="Latora & Marchiori (2001); Crucitti et al. (2003) for its reading under attack. Taken over the "
        "pairs of the largest strongly connected group alone, as in earlier versions, it rose as an attack cut "
        "that group down to its few most tightly tied channels.",
    ),
)


def attack_curve(
    G: nx.DiGraph,
    removal_order: list[Any],
    metric: ResidualMetric = "WCC",
    *,
    reach_sample: int | None = 500,
    rng: np.random.Generator | None = None,
) -> list[float]:
    """Residual-size curve ``S(q)`` for ``q = 0, 1, …, len(removal_order)``.

    For ``metric="REACH"`` on graphs larger than ``reach_sample``, the
    reachable-pair count is estimated from a uniform random sample of
    ``reach_sample`` sources drawn from the *current* graph at every step
    (sampling per step keeps the estimator unbiased).  ``reach_sample=None``
    forces exact computation regardless of graph size.  ``rng`` controls the
    sampling and is allocated lazily (only when ``metric="REACH"`` and
    sampling actually kicks in).

    Nodes in ``removal_order`` that are not (or no longer) in the graph are
    silently skipped; the returned curve always has length
    ``len(removal_order) + 1``.  ``S`` is always normalised against the
    original graph (node count ``N`` for the node-counting metrics, total
    edge weight for ``"STRENGTH"``), so a node removed but already absent
    still produces a curve point and ``S`` decays monotonically over the run.
    """
    if metric not in _VALID_METRICS:
        raise ValueError(f"metric must be one of {sorted(_VALID_METRICS)}; got {metric!r}")

    n0 = G.number_of_nodes()
    if n0 == 0:
        return [0.0]
    if metric in ("WCC", "STRENGTH"):
        wcc, strength = _component_curves(G, removal_order)
        return wcc if metric == "WCC" else strength
    scc, reach = _directed_curves(G, removal_order, reach_sample, rng, scc=metric == "SCC", reach=metric == "REACH")
    return scc if metric == "SCC" else reach


def attack_curves(
    G: nx.DiGraph,
    removal_order: list[Any],
    *,
    reach_sample: int | None = 500,
    rng: np.random.Generator | None = None,
) -> dict[str, list[float]]:
    """The four residual-size curves of one removal order: ``{"WCC": …, "SCC": …, "REACH": …,
    "STRENGTH": …}``, each what :func:`attack_curve` returns for that metric, in two passes over the removals
    instead of four: the weak components give WCC and STRENGTH (:func:`_component_curves`), the strongly
    connected ones SCC and REACH (:func:`_directed_curves`)."""
    if G.number_of_nodes() == 0:
        return {metric: [0.0] for metric in ("WCC", "SCC", "REACH", "STRENGTH")}
    wcc, strength = _component_curves(G, removal_order)
    scc, reach = _directed_curves(G, removal_order, reach_sample, rng)
    return {"WCC": wcc, "SCC": scc, "REACH": reach, "STRENGTH": strength}


def _component_curves(
    G: nx.DiGraph, removal_order: list[Any], weight: str = "weight"
) -> tuple[list[float], list[float]]:
    """The WCC and STRENGTH curves of one removal order, from one pass over the weak components.

    The graph is copied once into plain dictionaries of tie weights, and at every step the components are
    walked there. A component's weight is added up as networkx adds it for ``G.subgraph(component).size(weight)``
    — each channel's weights sent then received, in the order the graph holds them, the channels in the
    graph's order, halved — so the figures are those of :func:`_strength_size`, at a tenth of the cost: what
    was slow was building a view of every component at every step. (networkx walks a component smaller than
    half the remaining graph in the order of a set, which changes from run to run; the graph's order is used
    here throughout, and the last digit of such a sum may differ as it may between two runs.)
    """
    n0 = G.number_of_nodes()
    if n0 == 0:
        return [0.0], [0.0]
    sent = {node: {other: data.get(weight, 1) for other, data in G._succ[node].items()} for node in G}
    received = {node: {other: data.get(weight, 1) for other, data in G._pred[node].items()} for node in G}
    position = {node: index for index, node in enumerate(G)}
    w0 = G.size(weight=weight)
    ties = G.number_of_edges()
    wcc: list[float] = []
    strength: list[float] = []

    def step() -> None:
        weigh = w0 > 0 and ties > 0
        seen: set[Any] = set()
        largest, heaviest = 0, 0.0
        for start in sent:
            if start in seen:
                continue
            seen.add(start)
            members, stack = [start], [start]
            while stack:
                node = stack.pop()
                for other in sent[node]:
                    if other not in seen:
                        seen.add(other)
                        members.append(other)
                        stack.append(other)
                for other in received[node]:
                    if other not in seen:
                        seen.add(other)
                        members.append(other)
                        stack.append(other)
            largest = max(largest, len(members))
            if weigh:
                members.sort(key=position.__getitem__)
                total = sum(sum(sent[node].values()) + sum(received[node].values()) for node in members) / 2
                if total > heaviest:
                    heaviest = total
        wcc.append(largest / n0)
        strength.append(heaviest / w0 if weigh else 0.0)

    step()
    for nid in removal_order:
        if nid in sent:
            ties -= len(sent[nid]) + len(received[nid]) - (1 if nid in sent[nid] else 0)
            for other in sent[nid]:
                if other != nid:
                    del received[other][nid]
            for other in received[nid]:
                if other != nid:
                    del sent[other][nid]
            del sent[nid], received[nid]
        step()
    return wcc, strength


def _directed_curves(
    G: nx.DiGraph,
    removal_order: list[Any],
    reach_sample: int | None,
    rng: np.random.Generator | None,
    *,
    scc: bool = True,
    reach: bool = True,
) -> tuple[list[float], list[float]]:
    """The SCC and REACH curves of one removal order (either left empty when not asked for). At every step
    the strongly connected components are found once and read twice: their largest is the SCC figure, and
    the reachable pairs are counted through them (:func:`_reach_counts`). Graphs past
    :data:`REACH_COMPONENTS_MAX_NODES` take the two figures apart, as before."""
    n0 = G.number_of_nodes()
    if reach and rng is None:
        rng = np.random.default_rng()
    g = G.copy()
    scc_curve: list[float] = []
    reach_curve: list[float] = []

    def step() -> None:
        nq = g.number_of_nodes()
        if nq == 0 or nq > REACH_COMPONENTS_MAX_NODES:
            if scc:
                scc_curve.append(_scc_size(g, n0))
            if reach:
                reach_curve.append(_reach_size(g, n0, reach_sample, rng))
            return
        condensed = nx.condensation(g)
        if scc:
            scc_curve.append(max(len(members) for _, members in condensed.nodes(data="members")) / n0)
        if reach:
            reach_curve.append(_reach_size(g, n0, reach_sample, rng, condensed=condensed))

    step()
    for nid in removal_order:
        if g.has_node(nid):
            g.remove_node(nid)
        step()
    return scc_curve, reach_curve


def reach_draws(G: nx.DiGraph, removal_order: list[Any], reach_sample: int | None, rng: np.random.Generator) -> bool:
    """Draw from ``rng`` what :func:`attack_curve` draws for ``metric="REACH"`` on this graph and order, and
    compute nothing: the generator ends in the state the curve would leave it in. Returns whether anything was
    drawn (nothing is on a graph no larger than the sample).

    It is what lets a curve be computed elsewhere without disturbing the stream every curve shares
    (``network.robustness.runner``): the generator's state is noted, moved past the curve here, and the curve
    is later computed from the noted state. It mirrors :func:`attack_curve` and :func:`_reach_size` step by
    step, and must be kept in step with them.
    """
    n0 = G.number_of_nodes()
    if n0 <= 1 or reach_sample is None or n0 <= reach_sample:
        return False
    present = set(G.nodes())
    remaining = n0

    def step() -> None:
        if remaining > reach_sample:
            rng.choice(remaining, size=reach_sample, replace=False)

    step()
    for nid in removal_order:
        if nid in present:
            present.discard(nid)
            remaining -= 1
        step()
    return True


def r_index(curve: list[float]) -> float:
    """Robustness ``R = (1/N) · Σ_{q=1..N} S(q)`` (Schneider et al. 2011).

    Expects a curve of length ``N + 1`` as produced by :func:`attack_curve`;
    ``S(0)`` is *excluded* from the sum.  Returns 0 for an empty or
    single-point curve.
    """
    if len(curve) <= 1:
        return 0.0
    n = len(curve) - 1
    return float(sum(curve[1:]) / n)


def critical_threshold(
    curve: list[float], drop_to: float = CRITICAL_DROP_TO, *, counts_nodes: bool = False
) -> float | None:
    """First fraction ``f_c = q / N`` at which ``S(q)`` drops below
    ``drop_to × S(0)``.  Returns ``None`` if the threshold is never reached or
    if the initial size is zero.

    ``counts_nodes`` says the curve is a share of the ``N`` nodes (WCC, SCC):
    it then holds at ``1 / N`` or above as long as one node is left, and where
    ``drop_to × S(0)`` is no more than that — a largest component of twenty
    nodes or fewer, at 5% — nothing but the last removal can cross it.  The
    threshold would read 1 whatever the attack, so it is ``None`` there too.
    """
    if not curve or curve[0] <= 0:
        return None
    n = len(curve) - 1
    if n <= 0:
        return None
    threshold = drop_to * curve[0]
    if counts_nodes and threshold <= 1.0 / n:
        return None
    for q, s in enumerate(curve):
        if s < threshold:
            return q / n
    return None


def weighted_global_efficiency(
    G: nx.DiGraph,
    *,
    weight: str = "weight",
    nodes: set[Any] | None = None,
    n0: int | None = None,
) -> float:
    """Weighted Latora-Marchiori efficiency of *G*: the mean of ``1 / d`` over its ordered pairs of nodes.

    Edge distance is ``1 / w`` and ``d`` the shortest directed distance, so a pair's efficiency equals the edge
    weight when the path is one tie long; a pair without a directed path counts 0 (an edge without positive
    weight carries no recorded relation and is no path).  When *nodes* is given the graph is restricted to them
    first.  ``n0`` is the number of nodes the pairs are counted over, the graph's own by default: along an
    attack it is the intact graph's (:func:`efficiency_curve`), so that a removed node is one nothing reaches
    and the value can only fall — over the survivors' own pairs it rises whenever an attack leaves a few
    tightly tied nodes.  Returns 0 with fewer than two nodes.

    This is **not** the whole-graph "Global Efficiency" reported in the
    network-statistics table (:func:`network.community_stats._network_summary`),
    which is *unweighted*, and it is read on the graph the attacks run on, the
    backbone.  Unlike the unweighted form (which lives in ``[0, 1]``) it has no
    upper bound of 1 when edge weights are above 1: read it against its own
    value on the intact graph, not across differently weighted networks.
    """
    g = G.subgraph(nodes) if nodes is not None else G
    over = g.number_of_nodes() if n0 is None else n0
    if over < 2 or g.number_of_nodes() < 2:
        return 0.0

    def _dist(_u: Any, _v: Any, data: dict) -> float | None:
        w = data.get(weight, 0.0)
        return None if w <= 0 else 1.0 / w

    total_inv = 0.0
    for source in g:
        if g.out_degree(source) == 0:
            continue
        lengths = nx.single_source_dijkstra_path_length(g, source, weight=_dist)
        for target, d in lengths.items():
            if target != source and d > 0:
                total_inv += 1.0 / d
    return float(total_inv / (over * (over - 1)))


def residual_sizes(
    G: nx.DiGraph,
    remove: Iterable[Any],
    *,
    reach_sample: int | None = 500,
    rng: np.random.Generator | None = None,
    weight: str = "weight",
) -> dict[str, float]:
    """One-shot residual sizes after removing the *remove* nodes from *G*.

    Same normalisations as :func:`attack_curve` (node counts against the
    original ``N``, surviving strength against the original total edge
    weight), evaluated once on the residual graph instead of per removal —
    the building block of the ban-wave scenarios.  Keys are the lowercase
    metric names: ``"wcc"``, ``"scc"``, ``"reach"``, ``"strength"``.  Nodes
    in *remove* that are not in the graph are silently skipped; *G* is never
    mutated.  *weight* names the edge attribute the strength metric sums.
    """
    n0 = G.number_of_nodes()
    if n0 == 0:
        return {"wcc": 0.0, "scc": 0.0, "reach": 0.0, "strength": 0.0}
    w0 = G.size(weight=weight)
    if rng is None:
        rng = np.random.default_rng()
    g = G.copy()
    g.remove_nodes_from([nid for nid in remove if g.has_node(nid)])
    return component_sizes(g, n0=n0, w0=w0, reach_sample=reach_sample, rng=rng, weight=weight)


def component_sizes(
    g: nx.DiGraph,
    *,
    n0: int,
    w0: float,
    reach_sample: int | None = 500,
    rng: np.random.Generator | None = None,
    weight: str = "weight",
) -> dict[str, float]:
    """The four residual sizes of *g*, normalised against *external* ``n0``/``w0``.

    Unlike :func:`residual_sizes` (which removes nodes from a graph and
    normalises against that same graph), this evaluates the four sizes of an
    already-built graph *g* against a caller-supplied node count ``n0`` and
    total edge weight ``w0``.  That lets a *predicted* residual (a pre-wave
    graph with the banned block removed) and an *observed* residual (the
    post-wave graph restricted to the survivors) be normalised against the
    same pre-wave baseline, so the two are directly comparable — the building
    block of :mod:`network.robustness.replay`.  Keys are the lowercase metric
    names ``"wcc"`` / ``"scc"`` / ``"reach"`` / ``"strength"``.

    *weight* names the edge attribute the strength metric sums; ``w0`` must be
    a total of that same attribute.  When *g* and the ``w0`` baseline come from
    *different* graphs, pass an attribute on one shared scale (``weight_raw``):
    each export graph's ``weight`` is rescaled to its own maximum, so a
    cross-graph ratio of ``weight`` mixes two scales.
    """
    if rng is None:
        rng = np.random.default_rng()
    return {
        "wcc": _wcc_size(g, n0),
        "scc": _scc_size(g, n0),
        "reach": _reach_size(g, n0, reach_sample, rng),
        "strength": _strength_size(g, w0, weight),
    }


def efficiency_curve(
    G: nx.DiGraph,
    removal_order: list[Any],
    *,
    weight: str = "weight",
    n_points: int = EFFICIENCY_GRID_POINTS,
) -> tuple[list[float], list[float]]:
    """Weighted global efficiency along *removal_order*, sampled on a coarse grid.

    :func:`weighted_global_efficiency` costs an all-pairs Dijkstra over the
    largest SCC, so evaluating it after every removal (as the residual-size
    curves do) is prohibitive.  Instead it is evaluated at ``n_points + 1``
    approximately evenly spaced removal counts, always including ``q = 0``
    and ``q = N``.  Returns ``(fractions, values)`` where ``fractions[i]`` is
    the fraction of nodes removed at evaluation point *i*.  Efficiency weighs
    *how closely* what is left is tied rather than how many nodes remain
    (the weighted functioning measure of Bellingeri & Cassi 2018), so it can
    degrade sharply while the residual-size curves still look healthy.  Every
    point is a mean over the ordered pairs of the intact *G*
    (``EFFICIENCY_PAIRS_RULE``), so the curve never rises.
    """
    n = len(removal_order)
    n0 = G.number_of_nodes()
    if n == 0 or n0 == 0:
        return [0.0], [weighted_global_efficiency(G, weight=weight)]
    grid = sorted({round(i * n / n_points) for i in range(n_points + 1)})
    g = G.copy()
    fractions: list[float] = []
    values: list[float] = []
    next_i = 0
    for q in range(n + 1):
        if next_i < len(grid) and q == grid[next_i]:
            fractions.append(q / n)
            values.append(weighted_global_efficiency(g, weight=weight, n0=n0))
            next_i += 1
        if q < n:
            nid = removal_order[q]
            if g.has_node(nid):
                g.remove_node(nid)
    return fractions, values


# ── private helpers ──────────────────────────────────────────────────────────


def _wcc_size(g: nx.DiGraph, n0: int) -> float:
    if g.number_of_nodes() == 0:
        return 0.0
    return max((len(c) for c in nx.weakly_connected_components(g)), default=0) / n0


def _scc_size(g: nx.DiGraph, n0: int) -> float:
    if g.number_of_nodes() == 0:
        return 0.0
    return max((len(c) for c in nx.strongly_connected_components(g)), default=0) / n0


def _strength_size(g: nx.DiGraph, w0: float, weight: str = "weight") -> float:
    # Weight of the heaviest residual WCC over the original total weight.
    # "Heaviest" (not "largest by nodes") keeps the curve monotone: every
    # residual component is a subgraph of a pre-removal component, so the
    # max internal weight can only decrease.
    if w0 <= 0 or g.number_of_edges() == 0:
        return 0.0
    best = 0.0
    for comp in nx.weakly_connected_components(g):
        tw = g.subgraph(comp).size(weight=weight)
        if tw > best:
            best = tw
    return best / w0


def _reach_size(
    g: nx.DiGraph,
    n0: int,
    sample: int | None,
    rng: np.random.Generator,
    condensed: "nx.DiGraph | None" = None,
) -> float:
    """Share of the ordered pairs of the original graph still joined by a path. ``condensed`` is the graph's
    condensation when the caller has it already (:func:`_directed_curves`)."""
    nq = g.number_of_nodes()
    if nq == 0 or n0 <= 1:
        return 0.0
    nodes = list(g.nodes())
    if sample is None or nq <= sample:
        sources = nodes
        scale = 1.0
    else:
        indices = rng.choice(nq, size=sample, replace=False)
        sources = [nodes[i] for i in indices]
        scale = nq / sample
    if nq <= REACH_COMPONENTS_MAX_NODES:
        reached = _reach_counts(g, condensed)
        pair_total = sum(reached[s] for s in sources)
    else:
        pair_total = sum(len(nx.descendants(g, s)) for s in sources)
    return (pair_total * scale) / (n0 * (n0 - 1))


#: Up to this many nodes the reachable pairs are counted through the strongly connected components
#: (:func:`_reach_counts`), which keeps one set of bits per component: memory grows with the square of the
#: node count (about 50 MB here). Beyond it, node by node. The count is the same whole number either way.
REACH_COMPONENTS_MAX_NODES = 20_000


def _reach_counts(g: nx.DiGraph, condensed: "nx.DiGraph | None" = None) -> dict[Any, int]:
    """How many other nodes each node of ``g`` reaches: ``len(nx.descendants(g, node))`` for every node, in
    one pass instead of one search per node.

    The nodes of a strongly connected component reach the same nodes, and a component reaches its own nodes
    and whatever the components it points to reach. So the components are taken from the last in the order
    of the ties to the first, each one's reach kept as a set of bits (a whole number, one bit per node) and
    joined with a single ``or`` per tie between components. On a few hundred channels a REACH curve costs a
    tenth of what the searches cost; the numbers are exact, hence identical.
    """
    position = {node: i for i, node in enumerate(g)}
    if condensed is None:
        condensed = nx.condensation(g)
    reach: dict[int, int] = {}
    for component in reversed(list(nx.topological_sort(condensed))):
        bits = 0
        for node in condensed.nodes[component]["members"]:
            bits |= 1 << position[node]
        for successor in condensed.successors(component):
            bits |= reach[successor]
        reach[component] = bits
    counts: dict[Any, int] = {}
    for component, bits in reach.items():
        reached = bits.bit_count() - 1
        for node in condensed.nodes[component]["members"]:
            counts[node] = reached
    return counts
