"""Random graphs for the robustness battery and for the significance tests — degree-preserving rewirings that
leave every node its own weights.

One randomisation, :func:`rewire_profile_preserving`, in two modes. Both keep every node's in- and out-degree
exactly and every node's own tie weights — hence its out-strength and the distribution of the weights — and
redraw who is tied to whom.

**``"configuration"``** (``reciprocity=False``) — the default of the robustness analysis, and the
*configuration* baseline of the whole-network significance test:
    1. **Maslov–Sneppen directed edge swaps** (2002) — randomise which pairs are connected while preserving the
       exact in/out degree sequence.
    2. **Each node's weights go back onto its new ties in the order of its targets' in-degree** — the weight it
       gave to its most cited target goes to the most cited of its new ones (the local weight reshuffle of
       Opsahl et al. 2008, ordered).

**``"reciprocal"``** (the function's default) — the reciprocity-preserving variant, the null of the modularity
significance test and the *reciprocal* baseline. The swaps run *within dyad classes*: reciprocated pairs
(``a⇄b``) exchange partners only with other reciprocated pairs (as whole dyads, and only with pairs of the same
two weight classes), and single edges only with other single edges under a constraint that forbids creating or
destroying a reciprocal tie. It therefore also holds each node's **reciprocated degree** fixed and the network's
global reciprocity constant — the Squartini & Garlaschelli (2011) reciprocal-configuration-model constraint,
realised by degree-preserving rewiring rather than analytically. Choose it when mutual citation (echo-chamber
cores) is itself the structure under test, so that a significant deviation cannot be explained away as "the
network merely has reciprocated dyads".

**What both keep**
    - per-node in- and out-degree, and the total number of edges (exactly),
    - per-node tie weights, so per-node out-strength, the weight distribution and the total weight (exactly),
    - how each node deals its weights: its heavier ties go to its more cited targets as far as they do in the
      data,
    - self-loops (``--include-self-references``): held fixed in place, never swapped — a swap can destroy a
      self-loop but never create one, so letting them into the pool would bleed their weight onto inter-channel
      ties.
    ``"reciprocal"`` additionally keeps per-node reciprocated degree, global reciprocity, and how far a heavy
    mutual tie is answered by a heavy one.

**What they do not keep: in-strengths.** They are left to chance, and come back only as far as the dealing
brings them (r = 0.74 with the data's on a real corpus, on its full graph and on its backbone alike). Earlier
versions refitted the weights after the swaps, by iterative proportional fitting, to bring both strength
sequences back. That stretched the weights apart (their Gini index went from 0.77 to 0.83 on that corpus; from
0.51 to 0.70 on its backbone), which biased every statistic that reads the weights, and on a sparse graph it
could not succeed: the fitting ended on the in-strengths and left the out-strengths off (7% at the median on
that backbone, with three in ten of the channels of highest out-strength no longer the same), so an attack
ranked by out-strength removed other channels in the random graphs than in the data
(validation/random_graphs_keep.py reads the earlier rewiring from the repository's history). On structure-free
graphs with that backbone's degrees and weights the refit read the out-strength attack 2 to 4 standard
deviations too robust, and the PageRank and betweenness attacks 0.5 to 2 too fragile; with the weights handed
back, every attack reads within 0.6 of zero (docs/robustness-analysis.md § Null model,
docs/whole-network-statistics.md § SIGNIFICANCE).

**The two kinds of swap of the reciprocity-keeping mode are interleaved.**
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

from collections.abc import Hashable, Iterator, Mapping
from itertools import repeat
from typing import Literal

from network.parameters import FixedParameter

import networkx as nx
import numpy as np

type NullModel = Literal["configuration", "reciprocal"]
_VALID_NULL_MODELS: frozenset[str] = frozenset({"configuration", "reciprocal"})

# Default swap budget: this many Maslov–Sneppen swap *attempts* per edge.
SWAPS_PER_EDGE = 10
#: Swap attempts per edge when reciprocity is kept. The two kinds of swap constrain each other, so they take longer to settle
#: than plain swaps: on a real corpus the random graphs' statistics were within 0.6 standard deviations of their
#: settled values after 10 interleaved attempts per tie, within 0.4 after 20 and within 0.1 after 50, from the
#: data and from a far starting graph alike.
RECIPROCAL_SWAPS_PER_EDGE = 50
#: Swap attempts drawn at a time (bounds the memory of the random draws on a large graph).
_SWAP_BLOCK = 200_000
#: With reciprocity kept, each node's mutual ties are sorted by weight into this many classes of equal
#: size, and two mutual pairs exchange partners only when they hold the same two classes. More classes keep
#: more of how far a heavy tie is answered by a heavy one — on group-less graphs with that habit as strong as
#: in a real corpus the modularity test read about 1.4 sd too high without classes and within 0.3 sd with
#: five, three and four falling in between — but leave fewer pairs to exchange in each.
MUTUAL_WEIGHT_CLASSES = 5

#: With ``groups`` (every tie keeps its status, inside a group or between two), the share of the attempts that
#: are rotations of three ties instead of swaps of two. A swap of two ties can move a tie from one group to
#: another only where four different groups meet, so with three groups nothing moved at all, and with four to
#: seven the random graphs took five to twenty times the swap budget to settle; a rotation needs three.
GROUP_ROTATION_SHARE = 0.5

#: What a random graph does with the weights once the ties are rewired (:func:`rewire_profile_preserving`).
WEIGHTS_RULE = (
    "each channel keeps its own tie weights, handed back onto its new ties in the order of its targets' in-degree "
    "(among its one-way ties and within each weight class of its mutual ones when reciprocity is kept); nothing is "
    "refitted, so out-strengths are exact and in-strengths are left to chance"
)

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

#: Two values of a statistic closer than this share of the data's are one value. A random graph that is the data's
#: own, or as good as (a small or sparse network leaves little to rewire), gives the statistic back but for its
#: last decimals, the sums running in another order: read exactly, such a draw counted on one side only.
P_TIE_TOLERANCE = 1e-9
#: … and where the statistic is zero, of which a share is nothing: closer than this.
P_TIE_FLOOR = 1e-12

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
        for scope in ("robustness", "network_significance", "community_stats", "homophily")
    ),
    *(
        FixedParameter(
            name="Random graphs: how the weights are carried",
            value=WEIGHTS_RULE,
            scope=scope,
            affects="Every statistic that reads the weights on a random graph: the weighted centralisations, the "
            "modularity of the random graphs, and in the robustness analysis the attacks ranked by strength, "
            "PageRank or betweenness and the weighted reading of the damage.",
            source=f"{_SOURCE}: WEIGHTS_RULE",
            note="Refitting the weights to the observed in- and out-strengths instead made them more unequal and, "
            "on a sparse backbone, left the out-strengths off (7% at the median on a real corpus' backbone, more "
            "on a sparser one): structure-free graphs then read the out-strength attack 2 to 4 sd too robust. "
            "With the weights handed back every attack reads within 0.6 sd of zero.",
        )
        for scope in ("robustness", "network_significance", "community_stats", "homophily")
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
        for scope in ("robustness", "community_stats", "network_significance", "homophily")
    ),
    *(
        FixedParameter(
            name="Random graphs: when a draw ties with the data",
            value=P_TIE_TOLERANCE,
            scope=scope,
            affects="In an empirical p-value a random graph counts as tied with the data, so as at least as extreme "
            "(on both sides of a two-sided test), when its statistic is within this share of the data's "
            f"({P_TIE_FLOOR:g} where the statistic is zero): the last decimals of two equal values differ with the "
            "order of a sum.",
            source=f"{_SOURCE}: P_TIE_TOLERANCE",
        )
        for scope in ("robustness", "network_significance", "community_stats", "homophily", "dominance")
    ),
    FixedParameter(
        name="Random graphs: share of rotations when every tie keeps its status",
        value=GROUP_ROTATION_SHARE,
        scope="homophily",
        affects="In the random graphs of the label flows read among the ties that leave a label, this share of "
        "the attempts rotate three ties between labels (a→b, c→d, e→f to a→d, c→f, e→b) instead of swapping two.",
        source=f"{_SOURCE}: GROUP_ROTATION_SHARE",
        note="A swap of two ties moves a tie to another label only where four labels meet: with three labels "
        "nothing moved, and with four to seven the graphs took five to twenty times the attempts to settle.",
    ),
)


def rewire_profile_preserving(
    G: nx.DiGraph,
    *,
    weight: str = "weight",
    n_swaps: int | None = None,
    rng: np.random.Generator | None = None,
    reciprocity: bool = True,
    groups: Mapping[Hashable, Hashable] | None = None,
) -> nx.DiGraph:
    """Return a randomised copy of *G* in which every node keeps its degrees, its reciprocity, its own weights
    and the way it deals them — only who is tied to whom is redrawn.

    The null of the modularity significance test (``community_stats._null_modularities``) and, in its two
    modes, of the whole-network significance test (``network_nulls``) and of the robustness analysis
    (:func:`null_distribution`): it keeps what a node does on its own and — with ``reciprocity`` — what a pair
    does between its two members, and redraws everything above the pair.

    1. **Weight classes of the mutual ties.** Each node's mutual ties are sorted by weight into
       :data:`MUTUAL_WEIGHT_CLASSES` classes of equal size (equal weights in random order), so a mutual pair
       has two classes: how heavy the tie is for the one member, and for the other.
    2. **Swaps within dyad classes** (Maslov & Sneppen 2002, under the reciprocity constraint of Squartini &
       Garlaschelli 2011): two one-way ties ``a→b``, ``c→d`` become ``a→d``, ``c→b`` when neither new tie
       exists and neither would be returned, so a one-way tie never becomes mutual; two mutual pairs exchange
       partners as wholes, ``{a⇄b}, {c⇄d} → {a⇄d}, {b⇄c}`` — only when they hold the same two classes, so every
       new pair is again, say, a heaviest tie returned by a middling one. Each node's in- and out-degree and its mutual and one-way ties are exact; every tie stays with its
       source, and a mutual tie with its class. Each attempt is a swap of two mutual pairs or of two one-way
       ties at random, in proportion to their numbers (the two kinds are interleaved: see the module docstring).
       Two pairs can exchange partners in two ways; where both keep the classes a coin picks one, since
       proposing only one of them would leave a move that cannot be undone and pairings not drawn uniformly.
    3. **Each node's weights go back in the order of its targets' in-degree**, among its one-way ties and
       within each class of its mutual ones: the weight it gave to the most cited of them goes to the most
       cited of its new ones, and so on down (equally cited targets in random order). A node's weights are
       its own — the local weight reshuffle of Opsahl et al. (2008) — so its out-strength and the weight
       distribution are exact.

    Nothing is refitted: in-strengths are left to chance (on a real corpus they came back at r = 0.74 with the
    data's). Three habits a plain reshuffle loses are kept, because each alone makes a graph without groups
    look modular or the reverse: heavier ties to the channels everyone cites, heavier ties to the channels that
    cite back, and a heavy tie answered by a heavy one. On group-less graphs with the degrees of a real corpus
    the modularity test then read z between −0.2 and +0.5 at the strength these habits have in that corpus,
    where random graphs that only carry the weights read −2 to +4 — see docs/whole-network-statistics.md
    § Modularity significance.

    ``reciprocity=False`` keeps the degrees and each node's weights and dealing, and nothing of the pairs: any
    two ties ``a→b``, ``c→d`` become ``a→d``, ``c→b`` when neither exists (a swap may make or unmake a mutual
    pair), and a node's weights go back in the order of its targets' in-degree among all its ties. It is the
    configuration null of the robustness analysis and the configuration baseline of the whole-network test.

    ``groups`` (node → group) keeps one thing more: the status of every tie, inside a group or between two. A
    swap is refused when it would turn a tie between two nodes of one group into a tie between groups, or the
    reverse, so every node keeps the ties it sends inside its group and those it sends outside it, and every
    group the ties inside it and the ties it sends to, and receives from, the other groups. Which other group
    a tie reaches is redrawn. A node the mapping leaves out is in no group: all its ties are between groups.
    Under this constraint a swap of two ties changes how many ties go from one group to another only when the
    four nodes are in four different groups, so a share of the attempts (:data:`GROUP_ROTATION_SHARE`) are
    rotations of three ties among six nodes, ``a→b, c→d, e→f`` to ``a→d, c→f, e→b`` or the other way round,
    and of three mutual pairs alike, under the same rules as a swap; they are drawn among the ties between
    groups, the only ones whose rotation can move a tie to another group. The weights are dealt as without
    groups.
    Without ``groups`` the random draws, and so a seeded call, are unchanged. It is the reference of the label
    flows read among the ties that leave a label (``network.label_mixing``).

    Self-loops are held in place with their weight — a swap can destroy a self-loop but never create one, so
    with self-loops in the pool their degree and weight would drain onto inter-channel ties and leave the
    random graph more connected than the data; ``n_swaps`` defaults to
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
    # With ``groups``, a node outside the mapping gets a group no other node has: its ties are all between groups.
    group_of = None if groups is None else [groups[node] if node in groups else object() for node in nodes]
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
    # With groups, the rotations are drawn among the ties between groups, the only ones whose rotation can move
    # a tie from one group to another. A tie's status never changes, so these lists hold for the whole run: the
    # one-way ties between groups, and per class group the positions of its mutual pairs between groups.
    outside_singles: list[int] = []
    outside_pairs: dict[tuple[int, int], list[int]] = {}
    outside_classes: list[tuple[int, int]] = []
    if group_of is not None:
        outside_singles = [tie for tie in singles if group_of[source[tie]] != group_of[target[tie]]]
        for classes, pairs in pairs_by_class.items():
            positions = [
                position
                for position, (first, _second) in enumerate(pairs)
                if group_of[source[first]] != group_of[target[first]]
            ]
            outside_pairs[classes] = positions
            outside_classes.extend([classes] * len(positions))
    outside = len(outside_classes) + len(outside_singles)
    outside_pair_share = len(outside_classes) / outside if outside else 0.0
    for start in range(0, n_swaps if movable else 0, _SWAP_BLOCK):
        block = min(_SWAP_BLOCK, n_swaps - start)
        draws = rng.random((block, 5)).tolist()
        # The rotations of the status-keeping mode draw apart, so that the draws without groups are unchanged.
        turns = repeat(None) if group_of is None else rng.random((block, 3)).tolist()
        for (kind, pick, first_draw, second_draw, coin), turn in zip(draws, turns, strict=False):
            if turn is not None and turn[0] < GROUP_ROTATION_SHARE:
                # ── A rotation of three ties, or of three mutual pairs, among six nodes ──
                third_draw, backwards = turn[1], turn[2] < 0.5
                if kind < outside_pair_share:
                    classes = outside_classes[int(pick * len(outside_classes))]
                    pairs, positions = pairs_by_class[classes], outside_pairs[classes]
                    if len(positions) < 3:
                        continue
                    count = len(positions)
                    i, j = positions[int(first_draw * count)], positions[int(second_draw * count)]
                    k = positions[int(third_draw * count)]
                    if i == j or j == k or i == k:
                        continue
                    if backwards:
                        j, k = k, j
                    # As in a swap, a pair of two equal classes can be taken either way round: two more coins,
                    # read off the one already drawn.
                    free = classes[0] == classes[1]
                    tie_ab, tie_ba = pairs[i]
                    tie_cd, tie_dc = pairs[j][::-1] if free and coin < 0.5 else pairs[j]
                    tie_ef, tie_fe = pairs[k][::-1] if free and (coin * 2.0) % 1.0 < 0.5 else pairs[k]
                    a, b, c = source[tie_ab], source[tie_ba], source[tie_cd]
                    d, e, f = source[tie_dc], source[tie_ef], source[tie_fe]
                    if len({a, b, c, d, e, f}) < 6:
                        continue
                    # {a⇄b}, {c⇄d}, {e⇄f} become {a⇄d}, {c⇄f}, {e⇄b}.
                    if (a, d) in present or (d, a) in present or (c, f) in present or (f, c) in present:
                        continue
                    if (e, b) in present or (b, e) in present:
                        continue
                    inside = group_of[a] == group_of[b]
                    if (
                        (group_of[c] == group_of[d]) != inside
                        or (group_of[e] == group_of[f]) != inside
                        or (group_of[a] == group_of[d]) != inside
                        or (group_of[c] == group_of[f]) != inside
                        or (group_of[e] == group_of[b]) != inside
                    ):
                        continue
                    present.difference_update(((a, b), (b, a), (c, d), (d, c), (e, f), (f, e)))
                    present.update(((a, d), (d, a), (c, f), (f, c), (e, b), (b, e)))
                    target[tie_ab], target[tie_dc], target[tie_cd] = d, a, f
                    target[tie_fe], target[tie_ef], target[tie_ba] = c, b, e
                    pairs[i], pairs[j], pairs[k] = (tie_ab, tie_dc), (tie_cd, tie_fe), (tie_ef, tie_ba)
                else:
                    if len(outside_singles) < 3:
                        continue
                    count = len(outside_singles)
                    i, j = outside_singles[int(pick * count)], outside_singles[int(first_draw * count)]
                    k = outside_singles[int(third_draw * count)]
                    if i == j or j == k or i == k:
                        continue
                    if backwards:
                        j, k = k, j
                    a, b, c, d, e, f = source[i], target[i], source[j], target[j], source[k], target[k]
                    if a == c or a == e or c == e or b == d or b == f or d == f:
                        continue
                    if a == d or a == f or c == b or c == f or e == b or e == d:
                        continue
                    # a→b, c→d, e→f become a→d, c→f, e→b.
                    if (a, d) in present or (c, f) in present or (e, b) in present:
                        continue
                    if reciprocity and ((d, a) in present or (f, c) in present or (b, e) in present):
                        continue
                    if (
                        (group_of[a] == group_of[d]) != (group_of[a] == group_of[b])
                        or (group_of[c] == group_of[f]) != (group_of[c] == group_of[d])
                        or (group_of[e] == group_of[b]) != (group_of[e] == group_of[f])
                    ):
                        continue
                    present.difference_update(((a, b), (c, d), (e, f)))
                    present.update(((a, d), (c, f), (e, b)))
                    target[i], target[j], target[k] = d, f, b
                continue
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
                # not be drawn uniformly); with two different classes only one of the two keeps them.
                tie_cd, tie_dc = pairs[j][::-1] if classes[0] == classes[1] and coin < 0.5 else pairs[j]
                a, b, c, d = source[tie_ab], source[tie_ba], source[tie_cd], source[tie_dc]
                if len({a, b, c, d}) < 4:
                    continue
                if (a, d) in present or (d, a) in present or (b, c) in present or (c, b) in present:
                    continue
                if group_of is not None:
                    # Both old pairs and both new ones must have one status: all inside a group, or all between.
                    inside = group_of[a] == group_of[b]
                    if (
                        (group_of[c] == group_of[d]) != inside
                        or (group_of[a] == group_of[d]) != inside
                        or (group_of[b] == group_of[c]) != inside
                    ):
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
                if group_of is not None and (
                    (group_of[a] == group_of[d]) != (group_of[a] == group_of[b])
                    or (group_of[c] == group_of[b]) != (group_of[c] == group_of[d])
                ):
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


def null_distribution(
    G: nx.DiGraph,
    n_simulations: int = 20,
    *,
    rng: np.random.Generator | None = None,
    n_swaps: int | None = None,
    model: NullModel = "configuration",
) -> Iterator[nx.DiGraph]:
    """Yield *n_simulations* independent rewired copies of *G*.

    *model* selects the null: ``"configuration"`` (default: degrees and each
    node's own weights) or ``"reciprocal"`` (additionally reciprocity). Both are
    :func:`rewire_profile_preserving`; neither refits the weights.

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
    for _ in range(n_simulations):
        yield rewire_profile_preserving(G, weight="weight", n_swaps=n_swaps, rng=rng, reciprocity=model == "reciprocal")


def upper_p(observed: float, null_samples: list[float]) -> float:
    """One-sided add-one empirical p-value: the share of *null_samples* at least as large as *observed*, the
    observed value counted as one of them — ``(b + 1) / (K + 1)``.

    A draw within :data:`P_TIE_TOLERANCE` of the observed value is the observed value, and is at least as
    large: read exactly, a random graph that gave the data's own value back counted or not by the last decimal
    of a sum. *null_samples* must not be empty.
    """
    arr = np.asarray(null_samples, dtype=float)
    at_least = (arr > observed) | np.isclose(arr, observed, rtol=P_TIE_TOLERANCE, atol=P_TIE_FLOOR)
    return (float(at_least.sum()) + 1.0) / (arr.size + 1.0)


def empirical_p(observed: float, null_samples: list[float]) -> float:
    """Two-sided add-one empirical p-value of *observed* against *null_samples*.

    Follows the Monte-Carlo convention of North, Curtis & Sham (2002) /
    Phipson & Smyth (2010): the observed value counts as one member of the
    null distribution, so each tail is ``(b + 1) / (K + 1)`` with ``b`` the
    number of null samples at least as extreme in that direction, and the
    two-sided p doubles the smaller tail (capped at 1).  The +1 keeps the
    p-value from ever reaching zero — with K draws the smallest reportable
    two-sided value is ``2 / (K + 1)``, which is the honest resolution of
    the simulation (K = 20 bottoms out at ≈ 0.095; the floor reaches 0.05 at
    K = 39, 79 leave room for one draw beyond the observed value, and a
    q-value over a grid of cells needs many more).

    Unlike :func:`z_score` this makes no normality assumption and stays
    defined when the null distribution has zero variance (all draws equal):
    an observed value sitting inside the degenerate null gets p = 1, one
    outside it gets the resolution floor.  A draw within
    :data:`P_TIE_TOLERANCE` of the observed value is the observed value: it
    counts in both tails.  Returns ``nan`` for an empty sample list.
    """
    if not null_samples:
        return float("nan")
    arr = np.asarray(null_samples, dtype=float)
    k = arr.size
    # A draw equal to the data but for its last decimals is a tie, on both sides (P_TIE_TOLERANCE).
    tied = np.isclose(arr, observed, rtol=P_TIE_TOLERANCE, atol=P_TIE_FLOOR)
    p_low = (float(((arr < observed) | tied).sum()) + 1.0) / (k + 1.0)
    p_high = (float(((arr > observed) | tied).sum()) + 1.0) / (k + 1.0)
    return min(1.0, 2.0 * min(p_low, p_high))


def bh_adjust(pvals: list[float], family: int | None = None) -> list[float]:
    """Benjamini-Hochberg adjusted p-values (q-values), order-preserving.

    Standard step-up FDR control (Benjamini & Hochberg 1995): ``q_(i) = min``
    over ``j ≥ i`` of ``p_(j) · m / j``, capped at 1.  The robustness runner
    applies it across the whole (strategy × metric) grid of empirical
    p-values, so each reported q accounts for how many attack/metric cells
    were tested at once — the same correction the vacancy analysis already
    uses across its candidate list.  ``nan`` inputs are carried through
    unchanged and excluded from the test count ``m`` (the robustness runner
    gives none: a null without variance still has an empirical p, 1 or the
    floor, which counts).

    ``family`` is the number of tests in the family when ``pvals`` are only those worth computing and every
    other test stands at ``p = 1`` (a pair that could not be flagged, a link under an evidence floor): the
    q-values are then those of the whole family. Leaving such tests out of ``m`` would pick the family by the
    result, and the adjustment would hold no error rate.

    Reference:
        Benjamini, Y. & Hochberg, Y. (1995). Controlling the false discovery
        rate: a practical and powerful approach to multiple testing. *JRSS B*
        57(1), 289-300. https://doi.org/10.1111/j.2517-6161.1995.tb02031.x
    """
    finite = [i for i, p in enumerate(pvals) if not np.isnan(p)]
    given = len(finite)
    adjusted = list(pvals)
    if given == 0:
        return adjusted
    m = max(given, int(family)) if family is not None else given
    order = sorted(finite, key=lambda i: pvals[i])
    running_min = 1.0  # the tests left at p = 1 rank last, and their own q is 1
    for rank in range(given - 1, -1, -1):
        i = order[rank]
        running_min = min(running_min, pvals[i] * m / (rank + 1))
        adjusted[i] = running_min
    return adjusted


def z_score(observed: float, null_samples: list[float]) -> tuple[float, float, float]:
    """Return ``(z, μ_null, σ_null)`` for ``z = (observed − μ) / σ``.

    Uses the sample standard deviation (``ddof=1``) since the *null_samples*
    are a sample of the null distribution, not the full population.  ``z``
    is ``nan`` when there are no samples or when σ is zero (e.g. a
    degenerate null where every simulation produced the same R: samples
    that are all one value have a σ of exactly zero).  An empty
    sample list returns ``(nan, nan, nan)``.
    """
    if not null_samples:
        return (float("nan"), float("nan"), float("nan"))
    arr = np.asarray(null_samples, dtype=float)
    # Samples that are all one value have no spread, whatever the rounding of their mean leaves of one: thirty
    # copies of 377/388 have a computed standard deviation of 2e-16, and dividing by it gave a z of −0.98.
    if arr.size < 2 or float(np.ptp(arr)) == 0.0:
        return (float("nan"), float(arr[0]), 0.0)
    mean = float(arr.mean())
    std = float(arr.std(ddof=1))
    if std == 0.0:
        return (float("nan"), mean, std)
    return ((observed - mean) / std, mean, std)
