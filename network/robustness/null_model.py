"""Null models for the robustness battery — directed weighted configuration models.

Two nulls are offered, both randomised graphs that keep each node's in/out
**degree** sequence exactly and its in/out **strength** sequence
(approximately) while randomising the topology.  They supersede the earlier
weight-shuffle null, which merely permuted the weight multiset over a *fixed*
topology and so preserved no structural constraint beyond the wiring itself.

**``"configuration"``** (:func:`rewire_strength_preserving`) — the default.
Two stages:
    1. **Maslov–Sneppen directed edge swaps** — randomise which pairs are
       connected while preserving the exact in/out degree sequence.
    2. **Iterative proportional fitting** (Sinkhorn) — rescale the rewired weights
       back onto the observed in/out strength sequence.

**``"reciprocal"``** (:func:`rewire_reciprocity_preserving`) — the
reciprocity-preserving variant.  Identical, except the stage-1 swaps run
*within dyad classes*: reciprocated pairs (``a⇄b``) are swapped only against
other reciprocated pairs (as whole dyads), and single edges only against other
single edges under a constraint that forbids creating or destroying a
reciprocal tie.  It therefore also holds each node's **reciprocated degree**
fixed and the network's global reciprocity constant — the Squartini &
Garlaschelli (2011) reciprocal-configuration-model constraint, realised by
degree-preserving rewiring rather than analytically.  Choose it when mutual
citation (echo-chamber cores) is itself the structure under test, so that a
significant deviation cannot be explained away as "the network merely has
reciprocated dyads".

**What both nulls preserve**
    - per-node in- and out-degree (exactly),
    - per-node in- and out-strength (approximately, via IPF),
    - total number of edges and total edge weight,
    - self-loops (``--include-self-references``): held fixed in place, never
      swapped — a swap can destroy a self-loop but never create one, so letting
      them into the pool would bleed their weight onto inter-channel ties.
    ``"reciprocal"`` additionally preserves per-node reciprocated degree and
    global reciprocity (exactly).

**What ``"configuration"`` randomises** (and ``"reciprocal"`` keeps of it)
    - the topology (which pairs are connected, beyond the degree sequence),
    - clustering, reciprocity, motifs, and weight–topology coupling —
      ``"reciprocal"`` retains reciprocity while still randomising the rest.

So a deviation between the observed R and the null R reflects higher-order
structure, not the degree/strength sequences the attack strategies already
rank on (nor reciprocity, under the ``"reciprocal"`` null).

A third randomisation, :func:`rewire_profile_preserving`, serves the tests that
read the weights themselves — the modularity significance test
(``community_stats``) and the whole-network significance test
(``network_nulls``) — which the strength-fitting stage biases: to hold the
in-strengths it stretches the weights apart (on a real corpus their Gini index
went from 0.76 to 0.84), and a weighted statistic then reads the random graphs
as more concentrated than the data. It rewires like ``"reciprocal"`` — mutual
pairs exchanging partners only with pairs of the same weight classes — or,
with ``reciprocity=False``, like ``"configuration"``, and then, instead of
refitting the weights, hands each node's own weights back in the order of its
targets' in-degree.

**The two kinds of swap of a reciprocity-keeping rewiring are interleaved.**
A swap of two mutual pairs is refused where a one-way tie is in the way, and a
swap of two one-way ties where a mutual pair is: each kind moves within what
the other leaves free. Doing all of one and then all of the other is a single
alternation, which stops short of the random graphs the rewiring stands for
(on a real corpus the degree correlations of such graphs sat one to three
standard deviations from where they settle). Each attempt is therefore of one
kind or the other at random, and there are :data:`RECIPROCAL_SWAPS_PER_EDGE`
of them per tie.

The companion :func:`z_score` helper turns ``(R_observed, [R_null_1, …,
R_null_K])`` into a standard ``(z, μ_null, σ_null)`` triple, with
``ddof=1`` sample standard deviation since the K simulations are a sample
of the null distribution.  :func:`empirical_p` reports the same comparison
without the normality assumption the z-score smuggles in: a two-sided
add-one Monte-Carlo p-value (North, Curtis & Sham 2002; Phipson & Smyth
2010), whose resolution floor ``2/(K+1)`` makes the certainty K draws can
actually support explicit.

References:
    Maslov, S. & Sneppen, K. (2002). Specificity and stability in topology
        of protein networks. *Science* 296(5569), 910-913.
        https://doi.org/10.1126/science.1065103
    Opsahl, T., Colizza, V., Panzarasa, P. & Ramasco, J. J. (2008). Prominence
        and control: the weighted rich-club effect. *Physical Review Letters*
        101, 168702. https://doi.org/10.1103/PhysRevLett.101.168702
    Serrano, M. Á. & Boguñá, M. (2005). Weighted configuration model.
        *AIP Conference Proceedings* 776, 101-107.
        https://doi.org/10.1063/1.1985381
    Squartini, T. & Garlaschelli, D. (2011). Analytical maximum-likelihood
        method to detect patterns in real networks. *New Journal of Physics*
        13, 083001. https://doi.org/10.1088/1367-2630/13/8/083001
    North, B. V., Curtis, D. & Sham, P. C. (2002). A note on the calculation
        of empirical P values from Monte Carlo procedures. *American Journal
        of Human Genetics* 71(2), 439-441. https://doi.org/10.1086/341527
    Phipson, B. & Smyth, G. K. (2010). Permutation P-values should never be
        zero: calculating exact P-values when permutations are randomly
        drawn. *Statistical Applications in Genetics and Molecular Biology*
        9(1), Article 39. https://doi.org/10.2202/1544-6115.1585
"""

from collections.abc import Iterator
from typing import Literal

from network.parameters import FixedParameter

import networkx as nx
import numpy as np

type NullModel = Literal["configuration", "reciprocal"]
_VALID_NULL_MODELS: frozenset[str] = frozenset({"configuration", "reciprocal"})

# Rounds of iterative proportional fitting that pull the rewired weights back onto the observed
# in/out strength sequence.
_IPF_ITERATIONS = 50
# Default swap budget: this many Maslov–Sneppen swap *attempts* per edge.
SWAPS_PER_EDGE = 10
#: Swap attempts per edge of the rewirings that keep reciprocity (:func:`rewire_reciprocity_preserving`,
#: :func:`rewire_profile_preserving`). Their two kinds of swap constrain each other, so they take longer to settle
#: than plain swaps: on a real corpus the random graphs' statistics were within 0.6 standard deviations of their
#: settled values after 10 interleaved attempts per tie, within 0.4 after 20 and within 0.1 after 50, from the
#: data and from a far starting graph alike.
RECIPROCAL_SWAPS_PER_EDGE = 50
#: Swap attempts drawn at a time (bounds the memory of the random draws on a large graph).
_SWAP_BLOCK = 200_000
#: :func:`rewire_profile_preserving` sorts each node's mutual ties by weight into this many classes of equal
#: size, and two mutual pairs exchange partners only when they hold the same two classes. More classes keep
#: more of how far a heavy tie is answered by a heavy one — on group-less graphs with that habit as strong as
#: in a real corpus the modularity test read about 1.4 sd too high without classes and within 0.3 sd with
#: five, three and four falling in between — but leave fewer pairs to exchange in each.
MUTUAL_WEIGHT_CLASSES = 5

_SOURCE = "network/robustness/null_model.py"

_RECIPROCAL_SWAPS_AFFECTS = (
    "Each random graph that keeps reciprocity is rewired with this many × |E| swap attempts, each a swap of two "
    "mutual pairs or of two one-way ties, drawn at random in proportion to their numbers, so who is tied to whom "
    "is redrawn while every channel keeps its degrees and its mutual and one-way ties."
)
_RECIPROCAL_SWAPS_NOTE = (
    "The two kinds of swap constrain each other: all of one and then all of the other stops short of the random "
    "graphs the rewiring stands for. Interleaved, the statistics of the random graphs settle within 50 attempts "
    "per tie on a real corpus."
)
_WEIGHT_CLASSES_AFFECTS = (
    "Each channel's mutual ties are sorted by weight into this many classes of equal size, and in the random "
    "graphs two mutual pairs exchange partners only when they hold the same two classes, so a heavy tie stays "
    "answered by a heavy one as often as in the data."
)
_WEIGHT_CLASSES_NOTE = (
    "Without it, group-less graphs in which the two members of a mutual pair give each other matching weights, "
    "as weakly as in a real corpus, read about 1.4 sd too modular; with five classes within 0.3."
)

#: The values fixed in this module (``PARAMETERS.md``).  The number of null graphs and the null
#: model are run options (``--robustness-null`` / ``--robustness-null-model``), not listed here. A value that
#: serves several analyses is declared once per scope with one text, and listed once.
FIXED_PARAMETERS: tuple[FixedParameter, ...] = (
    *(
        FixedParameter(
            name="Random graphs: swap attempts per tie",
            value=SWAPS_PER_EDGE,
            scope=scope,
            affects="Each random graph that keeps the degrees only is rewired with this many × |E| "
            "degree-preserving swap attempts (Maslov–Sneppen), so its wiring is randomised.",
            source=f"{_SOURCE}: SWAPS_PER_EDGE",
        )
        for scope in ("robustness", "network_significance")
    ),
    *(
        FixedParameter(
            name="Random graphs: swap attempts per tie, reciprocity kept",
            value=RECIPROCAL_SWAPS_PER_EDGE,
            scope=scope,
            affects=_RECIPROCAL_SWAPS_AFFECTS,
            source=f"{_SOURCE}: RECIPROCAL_SWAPS_PER_EDGE",
            note=_RECIPROCAL_SWAPS_NOTE,
        )
        for scope in ("robustness", "network_significance", "community_stats")
    ),
    FixedParameter(
        name="Null model: strength-fitting rounds",
        value=_IPF_ITERATIONS,
        scope="robustness",
        affects="Rounds of iterative proportional fitting that rescale each null graph's weights back onto "
        "the observed in/out strength sequence.",
        source=f"{_SOURCE}: _IPF_ITERATIONS",
        note="Only the robustness analysis refits the weights. The modularity test and the whole-network "
        "significance test hand each channel's own weights back instead, which leaves the weights as they are.",
    ),
    *(
        FixedParameter(
            name="Random graphs: weight classes of mutual ties",
            value=MUTUAL_WEIGHT_CLASSES,
            scope=scope,
            affects=_WEIGHT_CLASSES_AFFECTS,
            source=f"{_SOURCE}: MUTUAL_WEIGHT_CLASSES",
            note=_WEIGHT_CLASSES_NOTE,
        )
        for scope in ("community_stats", "network_significance")
    ),
)


def rewire_strength_preserving(
    G: nx.DiGraph,
    *,
    weight: str = "weight",
    n_swaps: int | None = None,
    rng: np.random.Generator | None = None,
) -> nx.DiGraph:
    """Return a randomised copy of *G* that preserves the in/out degree sequence
    exactly and the in/out strength sequence approximately — a directed weighted
    configuration-model null.

    Not the null of the modularity significance test nor of the whole-network
    significance test, which use :func:`rewire_profile_preserving`: stage 2
    below holds the in-strengths by stretching the weights apart. A graph with
    more unequal weights can always be cut into a more modular partition, which
    made graphs without any community structure read as *less* modular than
    their own random versions, and its HITS scores are more concentrated, which
    made structure-free graphs read one to three standard deviations below
    their own random versions on the HITS centralisations.

    Two stages:

    1. **Maslov–Sneppen directed edge swaps** (2002): repeatedly pick two edges
       ``(a→b)`` and ``(c→d)`` and rewire them to ``(a→d)`` and ``(c→b)`` whenever
       that creates no self-loop or duplicate edge, carrying each edge's weight
       with it. This preserves the exact in- and out-degree sequence while
       randomising *which* pairs are connected. ``n_swaps`` is the number of swap
       *attempts* and defaults to ``10 · |E|``. Self-loops are held fixed (left
       out of the swap pool): the rule above can destroy a self-loop but never
       create one, so swapping them would steadily migrate self-citation degree
       and weight onto inter-channel edges — making the null more connected than
       the observed graph — and would disagree with the reciprocal null, whose
       dyad swaps already leave self-loops in place.
    2. **Iterative proportional fitting** (Sinkhorn): alternately rescale every
       node's out-edges to its observed out-strength and in-edges to its observed
       in-strength, for ``_IPF_ITERATIONS`` rounds. Because the degree sequence
       is preserved the system is feasible, so the rewired weights converge onto
       G's strength sequence (and hence its total weight).

    The result shares G's degree *and* strength sequences but not its wiring, so a
    robustness deviation from this null reflects higher-order structure rather than
    the strength sequence the attack strategies already rank on.

    Graphs with fewer than two edges are returned as a plain copy. The input graph
    is never mutated.
    """
    H = G.copy()
    m = H.number_of_edges()
    if m < 2:
        return H

    if rng is None:
        rng = np.random.default_rng()
    if n_swaps is None:
        n_swaps = SWAPS_PER_EDGE * m

    # ── Stage 1: degree-preserving edge swaps ─────────────────────────────────
    # Self-loops stay put (see docstring); only inter-channel edges are swapped.
    edges = [(u, v) for u, v in H.edges() if u != v]
    if len(edges) < 2:
        return H
    draws = rng.integers(0, len(edges), size=2 * n_swaps)
    for k in range(n_swaps):
        i, j = int(draws[2 * k]), int(draws[2 * k + 1])
        if i == j:
            continue
        a, b = edges[i]
        c, d = edges[j]
        # Skip swaps that share an endpoint (no-op) or would make a self-loop or
        # a parallel edge.
        if a == c or b == d or a == d or c == b:
            continue
        if H.has_edge(a, d) or H.has_edge(c, b):
            continue
        w_ab = H.edges[a, b][weight]
        w_cd = H.edges[c, d][weight]
        H.remove_edge(a, b)
        H.remove_edge(c, d)
        H.add_edge(a, d, **{weight: w_ab})
        H.add_edge(c, b, **{weight: w_cd})
        edges[i] = (a, d)
        edges[j] = (c, b)

    # ── Stage 2: IPF rescaling onto the observed strength sequence ────────────
    _ipf_rescale(H, G, weight)
    return H


def rewire_reciprocity_preserving(
    G: nx.DiGraph,
    *,
    weight: str = "weight",
    n_swaps: int | None = None,
    rng: np.random.Generator | None = None,
) -> nx.DiGraph:
    """Return a randomised copy of *G* that additionally preserves reciprocity.

    Same two-stage recipe as :func:`rewire_strength_preserving`, but the stage-1
    Maslov–Sneppen swaps run *within dyad classes* so the reciprocity structure
    is invariant:

    * **Reciprocated dyads** (``a⇄b``) are swapped as whole units against other
      reciprocated dyads: ``{a⇄b}, {c⇄d} → {a⇄d}, {b⇄c}``, carrying each node's
      outgoing weight with it.  The result stays reciprocated on both new pairs.
    * **Single edges** (``a→b`` with no ``b→a``) are swapped against other single
      edges ``a→d``/``c→b`` only when neither reverse edge (``d→a``, ``b→c``)
      exists — so a single tie can never become reciprocated, nor vice versa.

    This holds each node's reciprocated in/out degree fixed on top of its total
    in/out degree, hence global reciprocity is exactly preserved (the
    reciprocal-configuration-model constraint of Squartini & Garlaschelli 2011,
    realised by rewiring).  Self-loops are held fixed, as in
    :func:`rewire_strength_preserving`.  ``n_swaps`` defaults to
    :data:`RECIPROCAL_SWAPS_PER_EDGE` ``·|E|`` swap *attempts*, each of one kind
    or the other at random, in proportion to the numbers of reciprocated dyads
    and of single edges (the two kinds are interleaved: see the module
    docstring).  The input graph is never mutated; graphs with fewer than two
    edges are returned as a plain copy.
    """
    H = G.copy()
    m = H.number_of_edges()
    if m < 2:
        return H
    if rng is None:
        rng = np.random.default_rng()
    if n_swaps is None:
        n_swaps = RECIPROCAL_SWAPS_PER_EDGE * m

    # Partition the directed edges into reciprocated dyads (each unordered pair
    # once) and single edges.  Self-loops join neither class: they are held fixed,
    # as in the configuration null.
    dyads: list[tuple] = []
    singles: list[tuple] = []
    seen_dyad: set = set()
    for u, v in H.edges():
        if u == v:
            continue
        if H.has_edge(v, u):
            key = (u, v) if u <= v else (v, u)
            if key not in seen_dyad:
                seen_dyad.add(key)
                dyads.append(key)
        else:
            singles.append((u, v))

    # ── Stage 1: dyad-class-preserving swaps, the two kinds interleaved ───────
    _swap_within_dyad_classes(H, dyads, singles, n_swaps, weight, rng)

    # ── Stage 2: IPF rescaling onto the observed strength sequence ────────────
    _ipf_rescale(H, G, weight)
    return H


def rewire_profile_preserving(
    G: nx.DiGraph,
    *,
    weight: str = "weight",
    n_swaps: int | None = None,
    rng: np.random.Generator | None = None,
    reciprocity: bool = True,
) -> nx.DiGraph:
    """Return a randomised copy of *G* in which every node keeps its degrees, its reciprocity, its own weights
    and the way it deals them — only who is tied to whom is redrawn.

    The null of the modularity significance test (``community_stats._null_modularities``) and, in its two
    modes, of the whole-network significance test (``network_nulls``): it keeps what a node does on its own and
    — with ``reciprocity`` — what a pair does between its two members, and redraws everything above the pair.

    1. **Weight classes of the mutual ties.** Each node's mutual ties are sorted by weight into
       :data:`MUTUAL_WEIGHT_CLASSES` classes of equal size (equal weights in random order), so a mutual pair
       has two classes: how heavy the tie is for the one member, and for the other.
    2. **Swaps within dyad classes**, as in :func:`rewire_reciprocity_preserving`: one-way ties exchange
       targets without ever becoming mutual, and two mutual pairs exchange partners as wholes — here only when
       they hold the same two classes, so every new pair is again, say, a heaviest tie returned by a middling
       one. Each node's in- and out-degree and its mutual and one-way ties are exact; every tie stays with its
       source, and a mutual tie with its class. Each attempt is a swap of two mutual pairs or of two one-way
       ties at random, in proportion to their numbers (the two kinds are interleaved: see the module docstring).
    3. **Each node's weights go back in the order of its targets' in-degree**, among its one-way ties and
       within each class of its mutual ones: the weight it gave to the most cited of them goes to the most
       cited of its new ones, and so on down (equally cited targets in random order). A node's weights are
       its own — the local weight reshuffle of Opsahl et al. (2008) — so its out-strength and the weight
       distribution are exact.

    Nothing is refitted: in-strengths are left to chance (on a real corpus they came back at r = 0.81 with the
    data's). Three habits a plain reshuffle loses are kept, because each alone makes a graph without groups
    look modular or the reverse: heavier ties to the channels everyone cites, heavier ties to the channels that
    cite back, and a heavy tie answered by a heavy one. On group-less graphs with the degrees of a real corpus
    the modularity test then read z between −0.2 and +0.5 at the strength these habits have in that corpus,
    where random graphs that only carry the weights read −2 to +4 — see docs/whole-network-statistics.md
    § Modularity significance.

    ``reciprocity=False`` keeps the degrees and each node's weights and dealing, and nothing of the pairs: every
    tie is swapped as a one-way tie may be under :func:`rewire_strength_preserving` (a swap may make or unmake a
    mutual pair), and a node's weights go back in the order of its targets' in-degree among all its ties. It is
    the configuration baseline of the whole-network test, without the strength fitting.

    Self-loops are held in place with their weight; ``n_swaps`` defaults to
    :data:`RECIPROCAL_SWAPS_PER_EDGE` ``· |E|`` swap attempts (:data:`SWAPS_PER_EDGE` without ``reciprocity``:
    plain swaps settle sooner). Only ``weight`` is kept on the ties. The input graph is never mutated; graphs
    with fewer than two ties are returned as a plain copy.
    """
    H = nx.DiGraph()
    H.graph.update(G.graph)
    H.add_nodes_from(G.nodes(data=True))
    ties = [(u, v, float(w)) for u, v, w in G.edges(data=weight, default=1.0)]
    if len(ties) < 2:
        H.add_weighted_edges_from(ties, weight=weight)
        return H
    if rng is None:
        rng = np.random.default_rng()
    if n_swaps is None:
        n_swaps = (RECIPROCAL_SWAPS_PER_EDGE if reciprocity else SWAPS_PER_EDGE) * len(ties)

    index = {node: position for position, node in enumerate(G.nodes())}
    nodes = list(index)
    source = [index[u] for u, _v, _w in ties]
    target = [index[v] for _u, v, _w in ties]
    weights = np.array([w for _u, _v, w in ties])
    sources = np.array(source)
    old_target = np.array(target)
    loops = sources == old_target
    present = set(zip(source, target, strict=True))
    tie_of = {pair: position for position, pair in enumerate(zip(source, target, strict=True))}
    # Without ``reciprocity`` no tie counts as mutual: all are swapped and dealt as one kind.
    mutual = np.array([reciprocity and a != b and (b, a) in present for a, b in zip(source, target, strict=True)])

    def by_group(group: np.ndarray, members: np.ndarray) -> list[np.ndarray]:
        """``members`` (tie positions) split by their ``group`` value."""
        members = members[np.argsort(group[members], kind="stable")]
        return np.split(members, np.flatnonzero(np.diff(group[members])) + 1) if len(members) else []

    # ── Stage 1: the weight class of every mutual tie among its source's mutual ties ──
    weight_class = np.zeros(len(ties), dtype=np.int64)
    for members in by_group(sources, np.flatnonzero(mutual)):
        ranked = members[np.lexsort((rng.random(len(members)), weights[members]))]
        weight_class[ranked] = ((np.arange(len(members)) + 0.5) * MUTUAL_WEIGHT_CLASSES / len(members)).astype(np.int64)

    # ── Stage 2: swaps within dyad classes, the two kinds interleaved ─────────
    # Mutual pairs as (tie, its return), the tie of the lower class first, grouped by their two classes;
    # one-way ties as single positions; self-loops in neither.
    pairs_by_class: dict[tuple[int, int], list[tuple[int, int]]] = {}
    classes_of_pair: list[tuple[int, int]] = []  # one entry per mutual pair: the group it exchanges partners in
    singles: list[int] = []
    for position, (a, b) in enumerate(zip(source, target, strict=True)):
        if mutual[position]:
            if a < b:
                first, second = position, tie_of[(b, a)]
                if weight_class[first] > weight_class[second]:
                    first, second = second, first
                classes = (int(weight_class[first]), int(weight_class[second]))
                pairs_by_class.setdefault(classes, []).append((first, second))
                classes_of_pair.append(classes)
        elif a != b:
            singles.append(position)
    n_pairs = len(classes_of_pair)
    movable = n_pairs + len(singles)
    pair_share = n_pairs / movable if movable else 0.0
    for start in range(0, n_swaps if movable else 0, _SWAP_BLOCK):
        draws = rng.random((min(_SWAP_BLOCK, n_swaps - start), 5))
        for kind, pick, first_draw, second_draw, coin in draws.tolist():
            if kind < pair_share:
                # A class group in proportion to its pairs, then two of its pairs.
                classes = classes_of_pair[int(pick * n_pairs)]
                pairs = pairs_by_class[classes]
                if len(pairs) < 2:
                    continue
                i, j = int(first_draw * len(pairs)), int(second_draw * len(pairs))
                if i == j:
                    continue
                tie_ab, tie_ba = pairs[i]
                # Two pairs can exchange partners in two ways. Both keep the classes when the pair's two classes
                # are equal, so a coin picks one (without it a move could not be undone and the pairings would
                # not be drawn uniformly: see _swap_within_dyad_classes); with two different classes only one of
                # the two keeps them.
                tie_cd, tie_dc = pairs[j][::-1] if classes[0] == classes[1] and coin < 0.5 else pairs[j]
                a, b, c, d = source[tie_ab], source[tie_ba], source[tie_cd], source[tie_dc]
                if len({a, b, c, d}) < 4:
                    continue
                if (a, d) in present or (d, a) in present or (b, c) in present or (c, b) in present:
                    continue
                present.difference_update(((a, b), (b, a), (c, d), (d, c)))
                present.update(((a, d), (d, a), (b, c), (c, b)))
                target[tie_ab], target[tie_dc], target[tie_ba], target[tie_cd] = d, a, c, b
                # a's tie (the lower class) is now returned by d's, c's by b's: each pair keeps its two classes.
                pairs[i], pairs[j] = (tie_ab, tie_dc), (tie_cd, tie_ba)
            else:
                if len(singles) < 2:
                    continue
                i, j = singles[int(pick * len(singles))], singles[int(first_draw * len(singles))]
                if i == j:
                    continue
                a, b, c, d = source[i], target[i], source[j], target[j]
                if a == c or b == d or a == d or c == b:
                    continue
                if (a, d) in present or (c, b) in present:
                    continue
                # With reciprocity kept the reverses must be free too: a one-way tie never becomes mutual.
                if reciprocity and ((d, a) in present or (b, c) in present):
                    continue
                present.difference_update(((a, b), (c, d)))
                present.update(((a, d), (c, b)))
                target[i], target[j] = d, b

    # ── Stage 3: each node's weights back in the order of its targets' in-degree ──
    new_target = np.array(target)
    in_degree = np.bincount(old_target[~loops], minlength=len(nodes))
    new_weights = weights.copy()
    # One group per node for its one-way ties and one per class of its mutual ties; a self-loop keeps its weight.
    group = sources * (MUTUAL_WEIGHT_CLASSES + 1) + np.where(mutual, weight_class + 1, 0)
    for members in by_group(group, np.flatnonzero(~loops)):
        if len(members) < 2:
            continue
        before = members[np.lexsort((rng.random(len(members)), in_degree[old_target[members]]))]
        after = members[np.lexsort((rng.random(len(members)), in_degree[new_target[members]]))]
        new_weights[after] = weights[before]

    H.add_weighted_edges_from(
        ((nodes[a], nodes[b], float(w)) for a, b, w in zip(source, target, new_weights, strict=True)), weight=weight
    )
    return H


def _swap_within_dyad_classes(
    H: nx.DiGraph, dyads: list[tuple], singles: list[tuple], attempts: int, weight: str, rng: np.random.Generator
) -> None:
    """``attempts`` swap attempts on ``H`` that keep every node's mutual and one-way ties: each is a swap of two
    reciprocated ``dyads`` or of two ``singles``, the kind drawn at random in proportion to their numbers.

    The two kinds are interleaved because each is refused wherever a tie of the other kind is in the way: run one
    after the other, the dyads settle among the single edges of the data and the single edges among the new dyads,
    which is not the graph a long run of both gives. Every tie is carried with its weight, a node's outgoing
    weight going to its new out-edge.
    """
    movable = len(dyads) + len(singles)
    if movable == 0 or attempts <= 0:
        return
    dyad_share = len(dyads) / movable
    for start in range(0, attempts, _SWAP_BLOCK):
        draws = rng.random((min(_SWAP_BLOCK, attempts - start), 4))
        for kind, first, second, coin in draws.tolist():
            if kind < dyad_share:
                if len(dyads) < 2:
                    continue
                i, j = int(first * len(dyads)), int(second * len(dyads))
                if i == j:
                    continue
                a, b = dyads[i]
                # Two pairs can exchange partners in two ways ({a,d},{b,c} or {a,c},{b,d}); the dyads are stored
                # with their smaller id first, so without a coin for the second pair's orientation only one of
                # the two would ever be proposed, a move could not be undone, and the pairings would not be
                # drawn uniformly.
                c, d = dyads[j][::-1] if coin < 0.5 else dyads[j]
                if len({a, b, c, d}) < 4:
                    continue
                # New dyads {a,d} and {b,c}: reject if either already has an edge in
                # any direction (would collide or merge dyads).
                if H.has_edge(a, d) or H.has_edge(d, a) or H.has_edge(b, c) or H.has_edge(c, b):
                    continue
                w_ab, w_ba = H.edges[a, b][weight], H.edges[b, a][weight]
                w_cd, w_dc = H.edges[c, d][weight], H.edges[d, c][weight]
                H.remove_edge(a, b)
                H.remove_edge(b, a)
                H.remove_edge(c, d)
                H.remove_edge(d, c)
                # Carry each node's *outgoing* weight to its new out-edge.
                H.add_edge(a, d, **{weight: w_ab})
                H.add_edge(d, a, **{weight: w_dc})
                H.add_edge(b, c, **{weight: w_ba})
                H.add_edge(c, b, **{weight: w_cd})
                dyads[i] = (a, d) if a <= d else (d, a)
                dyads[j] = (b, c) if b <= c else (c, b)
            else:
                if len(singles) < 2:
                    continue
                i, j = int(first * len(singles)), int(second * len(singles))
                if i == j:
                    continue
                a, b = singles[i]
                c, d = singles[j]
                if a == c or b == d or a == d or c == b:
                    continue
                # Target edges must be free, and their reverses must be absent so the
                # swap never turns a single tie into a reciprocated one.
                if H.has_edge(a, d) or H.has_edge(c, b) or H.has_edge(d, a) or H.has_edge(b, c):
                    continue
                w_ab = H.edges[a, b][weight]
                w_cd = H.edges[c, d][weight]
                H.remove_edge(a, b)
                H.remove_edge(c, d)
                H.add_edge(a, d, **{weight: w_ab})
                H.add_edge(c, b, **{weight: w_cd})
                singles[i] = (a, d)
                singles[j] = (c, b)


def _ipf_rescale(H: nx.DiGraph, G: nx.DiGraph, weight: str) -> None:
    """Iterative proportional fitting: rescale H's weights onto G's in/out strength."""
    target_out = dict(G.out_degree(weight=weight))
    target_in = dict(G.in_degree(weight=weight))
    for _ in range(_IPF_ITERATIONS):
        cur_out = dict(H.out_degree(weight=weight))
        for u in H.nodes():
            cur, tgt = cur_out.get(u, 0.0), target_out.get(u, 0.0)
            if cur > 0 and tgt > 0:
                scale = tgt / cur
                for _, v in H.out_edges(u):
                    H.edges[u, v][weight] *= scale
        cur_in = dict(H.in_degree(weight=weight))
        for v in H.nodes():
            cur, tgt = cur_in.get(v, 0.0), target_in.get(v, 0.0)
            if cur > 0 and tgt > 0:
                scale = tgt / cur
                for u, _ in H.in_edges(v):
                    H.edges[u, v][weight] *= scale


def null_distribution(
    G: nx.DiGraph,
    n_simulations: int = 20,
    *,
    rng: np.random.Generator | None = None,
    n_swaps: int | None = None,
    model: NullModel = "configuration",
) -> Iterator[nx.DiGraph]:
    """Yield *n_simulations* independent rewired copies of *G*.

    *model* selects the null: ``"configuration"`` (default, degree/strength
    preserving) or ``"reciprocal"`` (additionally reciprocity-preserving).

    Streams to keep peak memory at O(|G|): callers should consume each
    rewired graph (compute its attack curves, harvest R values, …) before
    moving on to the next.  All simulations share the same *rng*, so a
    fixed seed makes the whole sequence reproducible.
    """
    if n_simulations <= 0:
        return
    if model not in _VALID_NULL_MODELS:
        raise ValueError(f"model must be one of {sorted(_VALID_NULL_MODELS)}; got {model!r}")
    if rng is None:
        rng = np.random.default_rng()
    rewire = rewire_reciprocity_preserving if model == "reciprocal" else rewire_strength_preserving
    for _ in range(n_simulations):
        yield rewire(G, weight="weight", n_swaps=n_swaps, rng=rng)


def empirical_p(observed: float, null_samples: list[float]) -> float:
    """Two-sided add-one empirical p-value of *observed* against *null_samples*.

    Follows the Monte-Carlo convention of North, Curtis & Sham (2002) /
    Phipson & Smyth (2010): the observed value counts as one member of the
    null distribution, so each tail is ``(b + 1) / (K + 1)`` with ``b`` the
    number of null samples at least as extreme in that direction, and the
    two-sided p doubles the smaller tail (capped at 1).  The +1 keeps the
    p-value from ever reaching zero — with K draws the smallest reportable
    two-sided value is ``2 / (K + 1)``, which is the honest resolution of
    the simulation (K = 20 bottoms out at ≈ 0.095; publication-grade claims
    at α = 0.05 need K ≥ 79).

    Unlike :func:`z_score` this makes no normality assumption and stays
    defined when the null distribution has zero variance (all draws equal):
    an observed value sitting inside the degenerate null gets p = 1, one
    outside it gets the resolution floor.  Returns ``nan`` for an empty
    sample list.
    """
    if not null_samples:
        return float("nan")
    arr = np.asarray(null_samples, dtype=float)
    k = arr.size
    p_low = (float((arr <= observed).sum()) + 1.0) / (k + 1.0)
    p_high = (float((arr >= observed).sum()) + 1.0) / (k + 1.0)
    return min(1.0, 2.0 * min(p_low, p_high))


def bh_adjust(pvals: list[float]) -> list[float]:
    """Benjamini-Hochberg adjusted p-values (q-values), order-preserving.

    Standard step-up FDR control (Benjamini & Hochberg 1995): ``q_(i) = min``
    over ``j ≥ i`` of ``p_(j) · m / j``, capped at 1.  The robustness runner
    applies it across the whole (strategy × metric) grid of empirical
    p-values, so each reported q accounts for how many attack/metric cells
    were tested at once — the same correction the vacancy analysis already
    uses across its candidate list.  ``nan`` inputs are carried through
    unchanged (a strategy with no null variance has no p to adjust) and are
    excluded from the test count ``m``.

    Reference:
        Benjamini, Y. & Hochberg, Y. (1995). Controlling the false discovery
        rate: a practical and powerful approach to multiple testing. *JRSS B*
        57(1), 289-300. https://doi.org/10.1111/j.2517-6161.1995.tb02031.x
    """
    finite = [i for i, p in enumerate(pvals) if not np.isnan(p)]
    m = len(finite)
    adjusted = list(pvals)
    if m == 0:
        return adjusted
    order = sorted(finite, key=lambda i: pvals[i])
    running_min = 1.0
    for rank in range(m - 1, -1, -1):
        i = order[rank]
        running_min = min(running_min, pvals[i] * m / (rank + 1))
        adjusted[i] = running_min
    return adjusted


def z_score(observed: float, null_samples: list[float]) -> tuple[float, float, float]:
    """Return ``(z, μ_null, σ_null)`` for ``z = (observed − μ) / σ``.

    Uses the sample standard deviation (``ddof=1``) since the *null_samples*
    are a sample of the null distribution, not the full population.  ``z``
    is ``nan`` when there are no samples or when σ is zero (e.g. a
    degenerate null where every simulation produced the same R).  An empty
    sample list returns ``(nan, nan, nan)``.
    """
    if not null_samples:
        return (float("nan"), float("nan"), float("nan"))
    arr = np.asarray(null_samples, dtype=float)
    mean = float(arr.mean())
    std = float(arr.std(ddof=1)) if arr.size > 1 else 0.0
    if std == 0.0:
        return (float("nan"), mean, std)
    return ((observed - mean) / std, mean, std)
