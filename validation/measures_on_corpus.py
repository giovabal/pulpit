#!/usr/bin/env python3
"""Figures of the node measures on the project's own corpus: what the documentation quotes of them.

Backs docs/network-measures.md § Independent amplifiers (the first idea and what it gave, the range of the
number, the reading against random networks), § h-degree (*In practice*), § Amplification factor (*Which posts
are counted*), and docs/whole-network-statistics.md § Transitivity (the correction) and § Behavioural
equivalence (the channels with nothing but their two volumes).

* **Independent amplifiers.** For the channels cited by ten channels or more: how many come out at exactly one
  bloc when a bloc is a connected component of the amplifiers (Ugander et al. 2012), with any tie between two
  amplifiers, with mutual ties only, and in the k-brace (the ties inside k triangles of amplifiers, single
  channels dropped); the range of the independent number Pulpit computes (``measures.amplifier_numbers``) and of the
  independent share of the uptake; and the number against ``--graphs`` graphs rewired with the same degrees,
  reciprocated ties and tie weights.
* **h-degree** (``measures.h_degrees``): its range, and its rank correlation with the number of channels citing
  and with the in-strength.
* **Amplification.** What dividing the forwards received by the messages still up alone gave at the top of the
  list, and how many channels have posts known only from the forwards made of them, by the share of their known
  posts that is stored.
* **Transitivity**: NetworkX's on the directed graph, as earlier releases computed it, beside the global
  clustering coefficient of the undirected ties.
* **Behavioural equivalence**: the channels without a message in the analysis, and the share of the pairs of
  channels that hold one.

    python validation/measures_on_corpus.py --like-export NAME          # under a minute

Read on a real corpus of 395 channels and 7,799 ties. Of the 238 channels cited by ten or more, 98% came out at
one bloc with any tie, 37% with mutual ties only (97% leaving out the amplifiers no mutual tie joins to
another), all of them in the 1-, 2- and 3-brace; their independent number ran from 1.1 to 2.8 and the
independent share from 13% to 64% (10th to 90th percentile), and the number was 0.52 of the rewired mean at the
median (0.40–0.77), lower for 98% of them. The h-degree ran from 0 to 28, at 0.90 of the in-degree and 0.85 of
the in-strength by rank. Over the messages still up the seven highest amplification factors, 15 to 259, were
those of channels with 1 to 7 messages left; 126 channels had a post known only from its forwards, 105 with
over three quarters of their known posts stored, 14 with under a quarter, 8 left without a score. Transitivity
read 0.235 the earlier way and 0.366 now. 21 channels had no message in the analysis: a tenth of the pairs.

The figures are those of the corpus the script is run on. It builds the network as an analysis would and counts
messages (reading the database), and writes nothing.
"""

from __future__ import annotations

import argparse
import statistics

import _setup

#: The channels the amplifier figures are read on: those cited by this many channels or more.
MUCH_CITED = 10
#: The highest factors read, were the forwards divided by the messages still up alone.
TOP = 7


def blocs(members: list, tied) -> int:
    """Connected components of ``members`` under the ties ``tied(a, b)``."""
    left, count = set(members), 0
    while left:
        count += 1
        stack = [left.pop()]
        while stack:
            current = stack.pop()
            joined = [other for other in left if tied(current, other)]
            left.difference_update(joined)
            stack.extend(joined)
    return count


def brace_blocs(members: list, tied, k: int) -> int:
    """Components of the k-brace of ``members`` (Ugander et al. 2012): the ties in fewer than ``k`` triangles
    taken away until none is left to take, then the channels left without a tie. ``k = 0`` drops those
    channels alone."""
    edges = {frozenset((a, b)) for i, a in enumerate(members) for b in members[i + 1 :] if tied(a, b)}
    while True:
        adjacent: dict = {}
        for edge in edges:
            a, b = tuple(edge)
            adjacent.setdefault(a, set()).add(b)
            adjacent.setdefault(b, set()).add(a)
        kept = {edge for edge in edges if len(set.intersection(*(adjacent[node] for node in edge))) >= k}
        if kept == edges:
            break
        edges = kept
    return blocs(list(adjacent), lambda a, b: frozenset((a, b)) in edges) if edges else 0


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--like-export", required=True, help="build the network with the options of exports/NAME")
    parser.add_argument("--graphs", type=int, default=50, help="rewired graphs for the amplifiers (default 50)")
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    _setup.project()
    from network import calibration, community_stats, graph_builder, measures
    from network.management.commands import calibrate
    from network.measures import _base
    from network.robustness.null_model import rewire_profile_preserving
    from network.utils import dead_leaf_ids, tie_weight_key

    import networkx as nx
    import numpy as np
    from scipy.stats import spearmanr

    command = calibrate.Command()
    options = vars(command.create_parser("manage.py", "calibrate").parse_args(["--like-export", args.like_export]))
    opts = command._analysis_options(command._graph_options(options))
    arguments = opts.graph_arguments()
    graph, *_ = graph_builder.build_graph(start_date=opts.start_date, end_date=opts.end_date, **arguments)
    dead = dead_leaf_ids(graph)
    print(f"{graph.number_of_nodes()} channels, {graph.number_of_edges()} ties, {len(dead)} dead leaves")

    # ── independent amplifiers ──
    amplifiers = {node: [u for u in graph.predecessors(node) if u != node] for node in graph}
    cited = [node for node, citing in amplifiers.items() if len(citing) >= MUCH_CITED]

    def any_tie(a, b) -> bool:
        return graph.has_edge(a, b) or graph.has_edge(b, a)

    def mutual(a, b) -> bool:
        return graph.has_edge(a, b) and graph.has_edge(b, a)

    one_bloc = sum(1 for node in cited if blocs(amplifiers[node], any_tie) == 1)
    one_mutual = sum(1 for node in cited if blocs(amplifiers[node], mutual) == 1)
    one_tied_mutual = sum(1 for node in cited if brace_blocs(amplifiers[node], mutual, 0) == 1)
    one_brace = [sum(1 for node in cited if brace_blocs(amplifiers[node], any_tie, k) == 1) for k in (1, 2, 3)]
    numbers = measures.amplifier_numbers(graph)
    independent = np.array([numbers[node][0] for node in cited])
    share = np.array([numbers[node][0] / numbers[node][1] for node in cited])
    print(f"\nIndependent amplifiers, the {len(cited)} channels cited by {MUCH_CITED} channels or more")
    print(
        f"  at exactly one bloc, a bloc being a connected component of the amplifiers: {one_bloc / len(cited):.0%} "
        f"with any tie, {one_mutual / len(cited):.0%} with mutual ties only ({one_tied_mutual / len(cited):.0%} "
        f"leaving out the amplifiers no mutual tie joins to another), and in the 1-, 2- and 3-brace "
        + ", ".join(f"{count / len(cited):.0%}" for count in one_brace)
    )
    print(
        f"  the independent number: {np.quantile(independent, 0.1):.1f} to {np.quantile(independent, 0.9):.1f} "
        f"(10th to 90th percentile); the independent share of the uptake: {np.quantile(share, 0.1):.0%} to "
        f"{np.quantile(share, 0.9):.0%}"
    )
    light = calibration._light(graph)
    drawn = np.zeros((args.graphs, len(cited)))
    for index in range(args.graphs):
        rewired = rewire_profile_preserving(light, rng=np.random.default_rng([args.seed, index]), reciprocity=True)
        found = measures.amplifier_numbers(rewired)
        drawn[index] = [found[node][0] if found[node] else np.nan for node in cited]
    ratio = independent / np.nanmean(drawn, axis=0)
    print(
        f"  against {args.graphs} graphs rewired with the same degrees, reciprocated ties and weights: the observed "
        f"number is {np.median(ratio):.2f} of the rewired mean at the median ({np.quantile(ratio, 0.1):.2f}–"
        f"{np.quantile(ratio, 0.9):.2f} from the 10th to the 90th percentile), lower for {(ratio < 1).mean():.0%} of "
        f"the channels"
    )

    # ── h-degree ──
    h = measures.h_degrees(graph)
    key = tie_weight_key(graph)
    in_degree = {node: len(amplifiers[node]) for node in graph}
    in_strength = {node: sum(float(graph.edges[u, node].get(key, 1.0)) for u in amplifiers[node]) for node in graph}
    nodes = list(graph)
    print(
        f"\nh-degree: from {min(h.values())} to {max(h.values())}; rank correlation "
        f"{spearmanr([h[n] for n in nodes], [in_degree[n] for n in nodes]).statistic:.2f} with the number of channels "
        f"citing, {spearmanr([h[n] for n in nodes], [in_strength[n] for n in nodes]).statistic:.2f} with the "
        f"in-strength"
    )

    # ── amplification ──
    depth = arguments.get("environment_depth")
    pks = [int(node) for node in graph if node not in dead]
    window = (pks, opts.start_date, opts.end_date)
    alive = _base.per_channel_message_counts(*window, alive=True, environment_depth=depth)
    stored = _base.per_channel_message_counts(*window, alive=False, environment_depth=depth)
    unstored = _base.per_channel_unstored_forwarded_posts(*window, environment_depth=depth)
    received = _base.per_channel_forwards_received(*window, environment_depth=depth)
    over_alive = sorted(((received.get(pk, 0) / alive[pk], alive[pk]) for pk in pks if alive.get(pk)), reverse=True)
    top = over_alive[:TOP]
    known_only = [pk for pk in pks if unstored.get(pk)]
    shares = [stored.get(pk, 0) / (stored.get(pk, 0) + unstored[pk]) for pk in known_only]
    floor = measures._content.AMPLIFICATION_MIN_STORED_SHARE
    print(f"\nAmplification, {len(pks)} channels")
    print(
        f"  over the messages still up alone, the {TOP} highest factors, {top[-1][0]:.0f} to {top[0][0]:.0f}, are "
        f"those of channels with {min(count for _factor, count in top)} to {max(count for _factor, count in top)} "
        f"messages left"
    )
    print(
        f"  {len(known_only)} channels have a post known only from the forwards made of it; the stored messages are "
        f"over three quarters of the known posts for {sum(1 for value in shares if value > 0.75)} of them, under a "
        f"quarter for {sum(1 for value in shares if value < 0.25)}; "
        f"{sum(1 for pk, value in zip(known_only, shares, strict=True) if stored.get(pk) and value < floor)} channels "
        f"are left without a score (under {floor:.0%} stored), and {sum(1 for pk in pks if not stored.get(pk))} have "
        f"no stored message at all"
    )

    # ── transitivity, and the channels with nothing but their volumes ──
    loop_free = nx.DiGraph(graph)
    loop_free.remove_edges_from(nx.selfloop_edges(loop_free))
    observed = [node for node in loop_free if node not in dead]
    print(
        f"\nTransitivity: {nx.transitivity(loop_free):.3f} by NetworkX on the directed graph (earlier releases), "
        f"{community_stats._transitivity(loop_free, observed):.3f} as the global clustering coefficient of the "
        f"undirected ties"
    )
    silent = sum(1 for pk in pks if not alive.get(pk))
    pairs = len(pks) * (len(pks) - 1) / 2
    with_one = pairs - (len(pks) - silent) * (len(pks) - silent - 1) / 2
    print(
        f"\nBehavioural equivalence: {silent} of {len(pks)} channels have no message in the analysis, and "
        f"{with_one / pairs:.0%} of the pairs of channels hold one of them"
    )
    print(f"\n(median independent number of the much-cited channels: {statistics.median(independent.tolist()):.2f})")


if __name__ == "__main__":
    main()
