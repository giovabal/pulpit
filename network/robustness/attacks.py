"""Removal-order strategies for network robustness analysis.

A *removal order* is a list of node IDs ordered from "first to remove" to
"last to remove".  Strategies are partitioned into:

- **Random** — uniform shuffle, averaged over `n_random_runs` in the runner.
- **Static** — rank the nodes once on the full backbone and remove them in
  that fixed order.  One centrality pass per attack.
- **Dynamic** — recompute the ranking on the residual graph after every
  removal (``_dyn`` suffix).  Much more aggressive and much costlier.

Tie-breaking is deterministic (ascending node ID) so non-random strategies
are reproducible without an ``rng``.  A strategy whose score ties many nodes
at once names its own rule first (``tie_fn`` on :class:`StrategySpec`): the
collective-influence score is zero for every node as soon as no node has a
connected neighbour two steps away, long before the graph is in pieces, and
node IDs would then decide most of the order.  All current strategies sort
*descending* by score; the ``inverse`` flag on :class:`StrategySpec` exists
for future strategies whose low values flag the critical nodes.

A single registry — :data:`STRATEGY_SPECS` — drives the available
strategies, their human labels, score functions, and sort direction.

One-degree note: ``betweenness`` ranks nodes by shortest-path counts, which
Pulpit's measure catalogue deliberately excludes (multi-hop paths carry no
flow under one-degree attribution).  As an *attack order* it makes no
per-channel flow claim — it is a topological cut heuristic, justified purely
by its effect on the S(f) curves, which measure the recorded citation web's
connectivity (the same epistemic status as the REACH metric).  Holme et al.
(2002) found recalculated betweenness to be the most destructive removal
order on most topologies.  The same carve-out covers the two *dismantling*
strategies: ``collective_influence`` (Morone & Makse 2015 optimal-percolation
heuristic, CI over a ball of radius :data:`CI_RADIUS`) and ``fragmentation_dyn``
(greedy maximisation of Borgatti's 2006 KPP-Neg component-fragmentation
objective) both use multi-hop topology purely to order removals — they aim at
the set whose removal breaks the network up, which a single-score ranking does
not, and are judged solely by the S(f) curves. They are heuristics like the
others: the R of any order is at least that of the most damaging one.  ``subscribers``
ranks by Telegram audience size — not a structural score at all, but the
closest proxy for *real* moderation pressure, which targets visible channels
rather than structurally optimal ones (deplatforming lineage: Rogers 2020).

References:
    Albert, R., Jeong, H. & Barabási, A.-L. (2000). Error and attack
        tolerance of complex networks. *Nature* 406(6794), 378-382.
        https://doi.org/10.1038/35019019
    Holme, P., Kim, B. J., Yoon, C. N. & Han, S. K. (2002). Attack
        vulnerability of complex networks. *Phys. Rev. E* 65(5), 056109.
        https://doi.org/10.1103/PhysRevE.65.056109
    Freeman, L. C. (1977). A set of measures of centrality based on
        betweenness. *Sociometry* 40(1), 35-41. https://doi.org/10.2307/3033543
    Morone, F. & Makse, H. A. (2015). Influence maximization in complex
        networks through optimal percolation. *Nature* 524(7563), 65-68.
        https://doi.org/10.1038/nature14604
    Borgatti, S. P. (2006). Identifying sets of key players in a social
        network. *Computational & Mathematical Organization Theory* 12(1),
        21-34. https://doi.org/10.1007/s10588-006-7084-x
    Rogers, R. (2020). Deplatforming: Following extreme Internet celebrities
        to Telegram and alternative social media. *European Journal of
        Communication* 35(3), 213-229. https://doi.org/10.1177/0267323120922066
"""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal

from network.parameters import FixedParameter

import networkx as nx
import numpy as np

# Ball radius ℓ for the collective-influence scorer.  Morone & Makse (2015)
# test ℓ = 1–5 and find the result settled from ℓ = 3–4 (bounded by the network
# diameter); 2 is a cheaper approximation, keeping the per-node cost
# proportional to the two-hop neighbourhood.
CI_RADIUS = 2
# What orders the nodes the collective-influence score ties (``_collective_influence_ties``).
CI_TIES_RULE = "the score at each smaller radius, then the number of neighbours, then the node ID"

# PageRank attack order (``pagerank`` / ``pagerank_dyn``): networkx's defaults, named and passed
# explicitly.  Robustness-scoped — independent of the PAGERANK measure's settings.
ATTACK_PAGERANK_ALPHA = 0.85
ATTACK_PAGERANK_MAX_ITER = 100
ATTACK_PAGERANK_TOL = 1.0e-6
ATTACK_PAGERANK_WEIGHT = "weight"
ATTACK_PAGERANK_PERSONALIZATION = None
ATTACK_PAGERANK_DANGLING = None

# Betweenness attack order (``betweenness`` / ``betweenness_dyn``): networkx's defaults, named and
# passed explicitly.  ``k=None`` is the exact all-sources Brandes computation (no source sampling);
# endpoints are not counted.  Normalisation scales every score alike, so it cannot change the order.
ATTACK_BETWEENNESS_K: int | None = None
ATTACK_BETWEENNESS_NORMALIZED = True
ATTACK_BETWEENNESS_ENDPOINTS = False

# ── Spec registry ────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class StrategySpec:
    """Describes a removal strategy.

    ``label``           human-readable name (used by HTML / XLSX renderers)
    ``score_fn``        ``(g: nx.DiGraph) -> dict[node, float]``; ignored for
                        ``"random"``
    ``inverse``         when True, sort *ascending* — used for measures where
                        low values flag critical nodes
    ``kind``            ``"random"``, ``"static"``, or ``"dynamic"``
    ``tie_fn``          ``(g: nx.DiGraph) -> dict[node, tuple[float, ...]]``:
                        what orders the nodes the score ties, each value
                        *descending*, before the node ID; ``None`` = the ID
                        alone
    """

    label: str
    score_fn: Callable[[nx.DiGraph], dict[Any, float]] | None
    inverse: bool = False
    kind: Literal["random", "static", "dynamic"] = "static"
    tie_fn: Callable[[nx.DiGraph], dict[Any, tuple[float, ...]]] | None = None


# ── Score functions ─────────────────────────────────────────────────────────
# Each scorer returns a {node: float} dict.  All are pure: they take a graph
# and return scores without mutating it.


def _in_strength(g: nx.DiGraph) -> dict[Any, float]:
    return dict(g.in_degree(weight="weight"))


def _out_strength(g: nx.DiGraph) -> dict[Any, float]:
    return dict(g.out_degree(weight="weight"))


def _safe_pagerank(g: nx.DiGraph) -> dict[Any, float]:
    # Power iteration can fail on adversarial residual graphs; fall back to
    # in-strength as a structural proxy so the attack loop never aborts.
    try:
        return nx.pagerank(
            g,
            alpha=ATTACK_PAGERANK_ALPHA,
            personalization=ATTACK_PAGERANK_PERSONALIZATION,
            max_iter=ATTACK_PAGERANK_MAX_ITER,
            tol=ATTACK_PAGERANK_TOL,
            weight=ATTACK_PAGERANK_WEIGHT,
            dangling=ATTACK_PAGERANK_DANGLING,
        )
    except nx.PowerIterationFailedConvergence:
        return _in_strength(g)


def _weighted_betweenness(g: nx.DiGraph) -> dict[Any, float]:
    # Brandes betweenness on the directed graph with edge distance 1/w (heavy
    # citation ties = short distances — the same convention as the weighted
    # efficiency in metrics.py).  networkx wants the distance as an edge
    # attribute, so a shadow copy carries it, keeping this scorer pure; edges
    # without positive weight carry no recorded relation and are skipped.
    h = nx.DiGraph()
    h.add_nodes_from(g.nodes())
    h.add_edges_from((u, v, {"distance": 1.0 / w}) for u, v, w in g.edges(data="weight", default=0.0) if w > 0)
    return nx.betweenness_centrality(
        h,
        k=ATTACK_BETWEENNESS_K,
        normalized=ATTACK_BETWEENNESS_NORMALIZED,
        weight="distance",
        endpoints=ATTACK_BETWEENNESS_ENDPOINTS,
    )


def _undirected_adjacency(g: nx.DiGraph) -> dict[Any, set]:
    # Simple undirected projection as neighbour sets (self-loops dropped):
    # the shared substrate of the two dismantling scorers, both defined on
    # undirected simple graphs in their source papers.
    adj: dict[Any, set] = {n: set() for n in g.nodes()}
    for a, b in g.edges():
        if a != b:
            adj[a].add(b)
            adj[b].add(a)
    return adj


def _ci_scores(adj: dict[Any, set], radius: int) -> dict[Any, float]:
    # CI_ℓ(i) = (k_i − 1) · Σ_{j ∈ ∂Ball(i, ℓ)} (k_j − 1) — Morone & Makse
    # (2015) eq. (5) — on the undirected simple projection, unweighted.  The
    # frontier ∂Ball is the set of nodes at distance exactly ℓ from i.
    scores: dict[Any, float] = {}
    for node, neighbours in adj.items():
        k = len(neighbours)
        if k <= 1:
            scores[node] = 0.0
            continue
        visited = {node} | neighbours
        frontier = neighbours
        for _ in range(radius - 1):
            frontier = {j for x in frontier for j in adj[x]} - visited
            if not frontier:
                break
            visited |= frontier
        scores[node] = float((k - 1) * sum(len(adj[j]) - 1 for j in frontier))
    return scores


def _collective_influence(g: nx.DiGraph) -> dict[Any, float]:
    return _ci_scores(_undirected_adjacency(g), CI_RADIUS)


def _collective_influence_ties(g: nx.DiGraph) -> dict[Any, tuple[float, ...]]:
    # What orders the nodes CI_ℓ ties: the same score at each smaller radius, down to ℓ = 1, then the number
    # of neighbours (the order of CI_0 = (k − 1)², which also tells one neighbour from none).  CI_ℓ is zero
    # for a node with nothing connected ℓ steps away — the centre of a star, at ℓ = 2 — so on a few hundred
    # nodes every score reaches zero while a large component still holds.
    adj = _undirected_adjacency(g)
    smaller = [_ci_scores(adj, radius) for radius in range(CI_RADIUS - 1, 0, -1)]
    return {node: (*(scores[node] for scores in smaller), float(len(adj[node]))) for node in adj}


def _fragmentation_damage(g: nx.DiGraph) -> dict[Any, float]:
    # Damage each node's removal causes to Borgatti's (2006) KPP-Neg cohesion
    # count Σ_C s_C(s_C − 1) over the undirected components (the complement of
    # his fragmentation measure F).  Removing a non-articulation node of a
    # size-s component always shrinks the count by 2(s − 1); articulation
    # points split their component and are evaluated exactly.  Fed to the
    # dynamic loop this is greedy fragmentation maximisation.
    U = nx.Graph()
    U.add_nodes_from(g.nodes())
    U.add_edges_from((a, b) for a, b in g.edges() if a != b)
    scores: dict[Any, float] = {}
    for comp in nx.connected_components(U):
        s = len(comp)
        base = s * (s - 1)
        sub = U.subgraph(comp)
        articulations = set(nx.articulation_points(sub)) if s > 2 else set()
        for v in comp:
            if v in articulations:
                pieces = nx.connected_components(U.subgraph(comp - {v}))
                scores[v] = float(base - sum(len(p) * (len(p) - 1) for p in pieces))
            else:
                scores[v] = float(base - (s - 1) * (s - 2))
    return scores


def _subscribers(g: nx.DiGraph) -> dict[Any, float]:
    # graph_builder stores each channel's Telegram audience on the node's
    # ``data`` dict ("fans" = participants_count).  Unknown audiences score 0
    # and are removed last.  A node property, not a graph property: the
    # ranking never changes on the residual graph, so there is no _dyn
    # variant (it would be identical to the static one).
    scores: dict[Any, float] = {}
    for node, attrs in g.nodes(data=True):
        fans = (attrs.get("data") or {}).get("fans")
        scores[node] = float(fans) if fans else 0.0
    return scores


# ── Registry ────────────────────────────────────────────────────────────────


STRATEGY_SPECS: dict[str, StrategySpec] = {
    # Baseline
    "random": StrategySpec("Random failure", None, kind="random"),
    # Degree
    "in_strength": StrategySpec("In-strength", _in_strength),
    "out_strength": StrategySpec("Out-strength", _out_strength),
    # Prestige
    "pagerank": StrategySpec("PageRank", _safe_pagerank),
    # Bridges / cut positions
    "betweenness": StrategySpec("Betweenness", _weighted_betweenness),
    # Dismantling (optimal-percolation / key-player lineage)
    "collective_influence": StrategySpec(
        "Collective Influence", _collective_influence, tie_fn=_collective_influence_ties
    ),
    # Visibility (metadata, not structure)
    "subscribers": StrategySpec("Subscribers", _subscribers),
    # Dynamic variants
    "in_strength_dyn": StrategySpec("In-strength (dyn)", _in_strength, kind="dynamic"),
    "out_strength_dyn": StrategySpec("Out-strength (dyn)", _out_strength, kind="dynamic"),
    "pagerank_dyn": StrategySpec("PageRank (dyn)", _safe_pagerank, kind="dynamic"),
    "betweenness_dyn": StrategySpec("Betweenness (dyn)", _weighted_betweenness, kind="dynamic"),
    # The canonical CI algorithm is adaptive (remove the top-CI node, rescore);
    # the static variant above is the one-shot ranking counterpart.
    "collective_influence_dyn": StrategySpec(
        "Collective Influence (dyn)", _collective_influence, kind="dynamic", tie_fn=_collective_influence_ties
    ),
    # Greedy fragmentation is inherently adaptive — a static variant would rank
    # almost every node by the same 2(s−1) formula and degenerate to tie-breaks.
    "fragmentation_dyn": StrategySpec("Greedy fragmentation (dyn)", _fragmentation_damage, kind="dynamic"),
}

DEFAULT_STRATEGIES: list[str] = ["random", "in_strength", "out_strength", "pagerank", "betweenness"]

_SOURCE = "network/robustness/attacks.py"

#: The values fixed in this module that shape the attack orders (``PARAMETERS.md``).  Which
#: strategies run is a run option (``--robustness-strategies``), not listed here.
FIXED_PARAMETERS: tuple[FixedParameter, ...] = (
    FixedParameter(
        name="Collective-influence ball radius ℓ",
        value=CI_RADIUS,
        scope="robustness",
        affects="The collective_influence attacks score a node by (k − 1) times the summed (k − 1) of the nodes "
        "exactly ℓ hops away on the undirected projection.",
        source=f"{_SOURCE}: CI_RADIUS",
        note="Morone & Makse (2015) test ℓ = 1–5 and find the result settled from ℓ = 3–4; 2 is a cheaper "
        "approximation.",
    ),
    FixedParameter(
        name="Collective-influence ties",
        value=CI_TIES_RULE,
        scope="robustness",
        affects="The order of the nodes the collective-influence score ties. The score is zero for a node with "
        "nothing connected ℓ hops away (the centre of a star), so every score reaches zero while a large component "
        "still holds; these nodes then go by the score at the smaller radii and by their number of neighbours, "
        "not by their ID.",
        source=f"{_SOURCE}: CI_TIES_RULE",
        note="Pulpit's own rule; the paper's networks are large enough for the ties not to matter.",
    ),
    FixedParameter(
        name="PageRank attack: damping factor α",
        value=ATTACK_PAGERANK_ALPHA,
        scope="robustness",
        affects="Damping factor of the PageRank that ranks nodes for the pagerank / pagerank_dyn attacks.",
        source=f"{_SOURCE}: ATTACK_PAGERANK_ALPHA",
        note="networkx default, passed explicitly.",
    ),
    FixedParameter(
        name="PageRank attack: maximum iterations",
        value=ATTACK_PAGERANK_MAX_ITER,
        scope="robustness",
        affects="Power-iteration cap; a residual graph on which PageRank does not converge within it is ranked "
        "by in-strength instead, so the attack never aborts.",
        source=f"{_SOURCE}: ATTACK_PAGERANK_MAX_ITER",
        note="networkx default, passed explicitly.",
    ),
    FixedParameter(
        name="PageRank attack: convergence tolerance",
        value=ATTACK_PAGERANK_TOL,
        scope="robustness",
        affects="Power-iteration convergence tolerance (scaled by the node count) of the PageRank attack order.",
        source=f"{_SOURCE}: ATTACK_PAGERANK_TOL",
        note="networkx default, passed explicitly.",
    ),
    FixedParameter(
        name="PageRank attack: edge-weight attribute",
        value=ATTACK_PAGERANK_WEIGHT,
        scope="robustness",
        affects="The PageRank attack order follows edges in proportion to their weight on the attacked graph "
        "(the backbone when --robustness-alpha filters it).",
        source=f"{_SOURCE}: ATTACK_PAGERANK_WEIGHT",
        note="networkx default, passed explicitly.",
    ),
    FixedParameter(
        name="PageRank attack: personalisation",
        value=ATTACK_PAGERANK_PERSONALIZATION,
        scope="robustness",
        affects="None: the PageRank attack teleports uniformly to every node.",
        source=f"{_SOURCE}: ATTACK_PAGERANK_PERSONALIZATION",
        note="networkx default, passed explicitly.",
    ),
    FixedParameter(
        name="PageRank attack: dangling-node redistribution",
        value=ATTACK_PAGERANK_DANGLING,
        scope="robustness",
        affects="None: the rank of nodes without out-edges is redistributed like the teleport (uniformly).",
        source=f"{_SOURCE}: ATTACK_PAGERANK_DANGLING",
        note="networkx default, passed explicitly.",
    ),
    FixedParameter(
        name="Betweenness attack: source sample k",
        value=ATTACK_BETWEENNESS_K,
        scope="robustness",
        affects="None: the betweenness attack order is computed exactly over all sources (no sampling), on "
        "edge distance 1/weight.",
        source=f"{_SOURCE}: ATTACK_BETWEENNESS_K",
        note="networkx default, passed explicitly.",
    ),
    FixedParameter(
        name="Betweenness attack: count endpoints",
        value=ATTACK_BETWEENNESS_ENDPOINTS,
        scope="robustness",
        affects="Off: a path's own endpoints do not add to their betweenness, so the attack ranks nodes by the "
        "paths they lie inside.",
        source=f"{_SOURCE}: ATTACK_BETWEENNESS_ENDPOINTS",
        note="networkx default, passed explicitly.",
    ),
    FixedParameter(
        name="Betweenness attack: normalisation",
        value=ATTACK_BETWEENNESS_NORMALIZED,
        scope="robustness",
        affects="Scores are divided by the number of node pairs; this scales every node alike, so it cannot "
        "change the removal order.",
        source=f"{_SOURCE}: ATTACK_BETWEENNESS_NORMALIZED",
        note="networkx default, passed explicitly.",
    ),
)

# Derived sets so existing imports keep working.
STATIC_STRATEGIES: frozenset[str] = frozenset(name for name, spec in STRATEGY_SPECS.items() if spec.kind != "dynamic")
DYNAMIC_STRATEGIES: frozenset[str] = frozenset(name for name, spec in STRATEGY_SPECS.items() if spec.kind == "dynamic")
ALL_STRATEGIES: list[str] = list(STRATEGY_SPECS.keys())


# ── Strategy-name parsing / validation ──────────────────────────────────────


def parse_strategy(name: str) -> str:
    """Normalise a strategy token to its canonical lowercase name.

    ``"PageRank"`` → ``"pagerank"``.  Raises ``ValueError`` for unknown names.
    """
    canonical = name.strip().lower()
    if canonical not in STRATEGY_SPECS:
        raise ValueError(f"unknown attack strategy {name!r}; choose from {sorted(STRATEGY_SPECS.keys())}")
    return canonical


def strategy_label(name: str) -> str:
    """Human-readable label for a strategy."""
    return STRATEGY_SPECS[name].label


# ── Removal order ───────────────────────────────────────────────────────────


def removal_order(
    G: nx.DiGraph,
    strategy: str,
    *,
    rng: np.random.Generator | None = None,
) -> list[Any]:
    """Compute the node-removal order for *G* under *strategy*.

    See :data:`STRATEGY_SPECS` for the available strategies.  Tie-breaking is
    deterministic (ascending by node ID).  Empty graph returns ``[]``.

    ``rng`` is consulted only for ``"random"``; all other strategies are
    deterministic.

    Worst-case dynamic complexity (|V| = N, |E| = m):
        ``in_strength_dyn`` / ``out_strength_dyn``   O(N · (N + m))
        ``collective_influence_dyn``                 O(N · N · d̄^ℓ) (ℓ = CI_RADIUS)
        ``fragmentation_dyn``                        O(N · (N + m))  (one biconnected pass per removal)
        ``pagerank_dyn``                             O(N · power-iter)
        ``betweenness_dyn``                          O(N · (Nm + N² log N))  — by far the costliest
    """
    canonical = parse_strategy(strategy)

    if G.number_of_nodes() == 0:
        return []

    if canonical == "random":
        return _random_order(G, rng)

    spec = STRATEGY_SPECS[canonical]
    if spec.kind == "dynamic":
        return _dynamic_order(G, spec)
    if spec.score_fn is None:
        raise ValueError(f"strategy {canonical!r} has no score function")
    scores = spec.score_fn(G)
    return _sort_by_scores(G, scores, inverse=spec.inverse, ties=spec.tie_fn(G) if spec.tie_fn else None)


def _random_order(G: nx.DiGraph, rng: np.random.Generator | None) -> list[Any]:
    if rng is None:
        rng = np.random.default_rng()
    nodes = list(G.nodes())
    indices = rng.permutation(len(nodes))
    return [nodes[i] for i in indices]


def _rank_key(
    scores: dict[Any, float], *, inverse: bool, ties: dict[Any, tuple[float, ...]] | None = None
) -> Callable[[Any], tuple]:
    # First to remove = smallest key: descending by score (ascending if ``inverse``), then the strategy's
    # own tie values, each descending, then ascending by node ID.
    missing = float("inf") if inverse else 0.0
    sign = 1.0 if inverse else -1.0

    def key(node: Any) -> tuple:
        broken = tuple(-value for value in ties[node]) if ties is not None else ()
        return (sign * scores.get(node, missing), *broken, node)

    return key


def _sort_by_scores(
    G: nx.DiGraph, scores: dict[Any, float], *, inverse: bool, ties: dict[Any, tuple[float, ...]] | None = None
) -> list[Any]:
    return sorted(G.nodes(), key=_rank_key(scores, inverse=inverse, ties=ties))


def _dynamic_order(G: nx.DiGraph, spec: StrategySpec) -> list[Any]:
    score_fn = spec.score_fn
    if score_fn is None:
        raise ValueError(f"dynamic strategy {spec.label!r} has no score function")
    g = G.copy()
    order: list[Any] = []
    while g.number_of_nodes() > 0:
        scores = score_fn(g)
        if not scores:
            order.extend(sorted(g.nodes()))
            break
        nid = min(g.nodes(), key=_rank_key(scores, inverse=spec.inverse))
        if spec.tie_fn is not None:
            # The tie values are read only where the score leaves more than one node first.
            missing = float("inf") if spec.inverse else 0.0
            first = [n for n in g.nodes() if scores.get(n, missing) == scores.get(nid, missing)]
            if len(first) > 1:
                nid = min(first, key=_rank_key(scores, inverse=spec.inverse, ties=spec.tie_fn(g)))
        order.append(nid)
        g.remove_node(nid)
    return order
