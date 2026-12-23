#!/usr/bin/env python3
"""How far the fits of a community detection agree, and what the detectors leave apart, on the project's network.

Backs docs/community-detection.md § Best of many fits, and how stable the answer is (single runs against one
another, the best of many, the partition most sets of seeds stop at, the channels the fits settle), § Channels
that belong to no community (the single channels of CPM) and § Consensus (what block-model inputs do to it).

Every stochastic detector runs several seeded fits and reports the best. The script draws the very fits a
detection makes (``community.seeded_fits``, ``community.detect``), more of them than an analysis where the
question is what other seeds would have given, and prints:

* **single runs of directed Leiden**: how far two of them agree (Adjusted Rand Index over the channels with a
  tie, median over the pairs of the first hundred) and how many communities they find;
* **the best of many**: how many of ``--runs`` fits reach the best modularity found, and what separate sets of
  50 seeds report — the partition most sets stop at, how far it is from the best, for how much modularity;
* **what the fits settle**: on the fits of an analysis, the channels whose assignment stability reaches
  ``SETTLED_STABILITY``, and the most and the least stable community;
* **the assortative SBM**: the groups of its best fit, the fewest groups a single fit stopped at, and its two
  shortest different answers;
* **CPM's single channels**: the channels with a tie that CPM at the network's density leaves alone, how many of
  them cite nobody, their tie weight beside the other channels', and their number from a twentieth of that
  resolution to four times it;
* **the consensus with block-model inputs**: the consensus of three detectors of cohesive groups (Leiden,
  directed Leiden, the assortative SBM) against the consensus of the same three with two SBM instances (flat
  and nested) added, which Pulpit does not allow.

    python validation/partitions_on_corpus.py --like-export NAME           # a few minutes on 16 processors

Read on a real corpus of 395 channels, 384 of them with a tie, and 7,799 ties. Two single runs of directed Leiden
agreed at a median of 0.85 (0.43 to 1.00) and found 9 to 13 communities. One of 400 fits reached the best
modularity; of 400 sets of 50 seeds 12% reported it, and the partition most sets stopped at (35%) agreed with it
at 0.94, for a modularity 0.0003 lower. The 100 fits of an analysis settled 351 channels; the most stable
community, of 33 channels, read 1.00, the least, of 6, 0.25. The assortative SBM's best fit had 6 groups, its
fits 5 to 43, its two shortest answers 0.10 nats apart. CPM left 40 channels alone at the network's density (78%
citing nobody, a sixteenth of the others' tie weight) and never fewer than 25 from a twentieth of it to four
times it. The consensus of the three cohesive detectors had 13 communities; with the two SBM instances added, 8,
at 0.60 of the first.

The block-model parts need graph-tool and are left out without it. The figures are those of the network the
script is run on. It builds the network as an analysis would (reading the database) and writes nothing.
"""

from __future__ import annotations

import argparse
import os
import statistics
from collections import Counter

import _setup

#: Seeds in a set, and sets drawn, for *the partition most sets of seeds stop at*.
SET_SIZE = 50
SETS = 400
#: Single runs compared pair by pair.
SINGLE_RUNS = 100
#: The resolutions CPM is run at, as multiples of the network's density.
RESOLUTIONS = (0.05, 0.1, 0.25, 0.5, 1.0, 2.0, 4.0)
#: The detectors of cohesive groups whose consensus is taken, and the block models added to them.
COHESIVE = ("LEIDEN", "LEIDEN_DIRECTED", "SBM_ASSORTATIVE")
BLOCK_MODELS = ("SBM(mode=FLAT)", "SBM(mode=NESTED)")


def same_partition(labels) -> tuple[int, ...]:
    """A partition's labels numbered in order of first appearance: equal for two equal partitions."""
    names: dict[int, int] = {}
    return tuple(names.setdefault(int(group), len(names)) for group in labels)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--like-export", required=True, help="build the network with the options of exports/NAME")
    parser.add_argument("--runs", type=int, default=400, help="fits of directed Leiden drawn (default 400)")
    parser.add_argument("--jobs", type=int, default=max(1, (os.cpu_count() or 2) // 2), help="worker processes")
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    _setup.project()
    from django.conf import settings
    from django.db import connections

    from network import community, graph_builder, workers
    from network.management.commands import calibrate
    from network.robustness.disparity_filter import disparity_filter, has_uniform_weights
    from network.utils import has_tie, tie_weight_key

    import numpy as np
    from sklearn.metrics import adjusted_rand_score

    command = calibrate.Command()
    options = vars(command.create_parser("manage.py", "calibrate").parse_args(["--like-export", args.like_export]))
    opts = command._analysis_options(command._graph_options(options))
    graph, *_ = graph_builder.build_graph(start_date=opts.start_date, end_date=opts.end_date, **opts.graph_arguments())
    alpha = opts.community_backbone_alpha
    if alpha and 0 < alpha < 1 and not has_uniform_weights(graph):  # the graph the communities are detected on
        graph = disparity_filter(graph, alpha=alpha, single_ties=opts.backbone_single_ties)
    instances = {instance.token(): instance for instance in community.parse_strategies([*COHESIVE, *BLOCK_MODELS])}
    connections.close_all()
    palette = settings.COMMUNITY_PALETTE
    node_ids, _index = community._node_id_index(graph)
    tied = community._tied_indices(graph, node_ids)
    tied_ids = [node_ids[position] for position in tied]
    print(f"{graph.number_of_nodes()} channels, {len(tied)} of them with a tie, {graph.number_of_edges()} ties")

    # ── directed Leiden: single runs, the best of many, sets of seeds ──
    seeds = range(community.LEIDEN_SEED, community.LEIDEN_SEED + args.runs)
    fits, _tied = community.seeded_fits(graph, "leiden_directed", seeds)
    quality = np.array([float(value) for value, _labels in fits])
    labels = np.array([[fit[position] for position in tied] for _value, fit in fits])
    groups = [len(set(row.tolist())) for row in labels]
    single = min(SINGLE_RUNS, args.runs)
    pairs = [float(adjusted_rand_score(labels[i], labels[j])) for i in range(single) for j in range(i + 1, single)]
    print(f"\nDirected Leiden, {args.runs} fits")
    print(
        f"  single runs (the first {single}): two of them agree at a median Adjusted Rand Index of "
        f"{statistics.median(pairs):.2f} (from {min(pairs):.2f} to {max(pairs):.2f}); they find "
        f"{min(groups[:single])} to {max(groups[:single])} communities"
    )
    best = int(np.argmax(quality))
    at_best = int((quality >= quality[best] - 1e-12).sum())
    print(f"  the best modularity found, {quality[best]:.4f}, was reached by {at_best} of the {args.runs} fits")
    rng = np.random.default_rng([args.seed, 1])
    reported: Counter = Counter()
    example: dict[tuple[int, ...], int] = {}
    for _ in range(SETS):
        drawn = rng.permutation(args.runs)[:SET_SIZE]
        winner = int(drawn[int(np.argmax(quality[drawn]))])
        key = same_partition(labels[winner])
        reported[key] += 1
        example[key] = winner
    most, count = reported.most_common(1)[0]
    fit = example[most]
    print(
        f"  sets of {SET_SIZE} seeds ({SETS} drawn): {len(reported)} different partitions reported; the one most "
        f"sets stop at ({count / SETS:.0%} of them) agrees with the best of {args.runs} at "
        f"{adjusted_rand_score(labels[best], labels[fit]):.2f}, for a modularity {quality[best] - quality[fit]:.4f} lower; "
        f"{reported[same_partition(labels[best])] / SETS:.0%} of the sets report the best"
    )
    runs = community.LEIDEN_RUNS
    own = int(np.argmax(quality[:runs]))
    agreement = community._agreement(
        labels[own].tolist(), [row.tolist() for i, row in enumerate(labels[:runs]) if i != own], None
    )
    settled = sum(1 for value in agreement.channel if value >= community.SETTLED_STABILITY)
    by_community: dict[int, tuple[int, float]] = {}
    for label, value in zip(labels[own].tolist(), agreement.community, strict=True):
        size, _value = by_community.get(label, (0, value))
        by_community[label] = (size + 1, value)
    several = [entry for entry in by_community.values() if entry[0] >= 2]
    firmest = max(several, key=lambda entry: (round(entry[1], 2), entry[0]))  # the largest of the most stable
    loosest = min(several, key=lambda entry: (round(entry[1], 2), -entry[0]))
    print(
        f"  the {runs} fits of an analysis: stability {agreement.stability}, {settled} of the {len(tied)} channels "
        f"with a tie settled (assignment stability of {community.SETTLED_STABILITY} or more); {len(by_community)} "
        f"communities, the most stable of {firmest[0]} channels at {firmest[1]:.2f}, the least of {loosest[0]} at "
        f"{loosest[1]:.2f}"
    )

    # ── CPM: the channels it leaves alone ──
    key = tie_weight_key(graph)
    weight = {
        node: sum(float(d.get(key, 1.0)) for _u, v, d in graph.out_edges(node, data=True) if v != node)
        + sum(float(d.get(key, 1.0)) for u, _v, d in graph.in_edges(node, data=True) if u != node)
        for node in tied_ids
    }
    density = community.cpm_density_resolution(graph)
    print(f"\nCPM, single channels among the {len(tied)} with a tie, by resolution (× the network's density):")
    alone_by: dict[float, list[str]] = {}
    for multiple in RESOLUTIONS:
        partition, _palette = community.detect_leiden_cpm(graph, palette, resolution=multiple * density)
        sizes = Counter(partition[node] for node in tied_ids)
        alone_by[multiple] = [node for node in tied_ids if sizes[partition[node]] == 1]
    print("  " + ", ".join(f"× {multiple:g}: {len(alone)}" for multiple, alone in alone_by.items()))
    alone = alone_by[1.0]
    if alone:
        others = [node for node in tied_ids if node not in set(alone)]
        citing_nobody = sum(1 for node in alone if not any(v != node for v in graph.successors(node)))
        ratio = statistics.fmean(weight[n] for n in others) / statistics.fmean(weight[n] for n in alone)
        print(
            f"  at the density itself {len(alone)} channels are left alone; {citing_nobody / len(alone):.0%} of them "
            f"cite nobody, and their tie weight is 1/{ratio:.0f} of the other channels' on average; the fewest "
            f"over the resolutions read: {min(len(found) for found in alone_by.values())}"
        )

    # ── the block models: the assortative SBM's answers, and the consensus with SBM inputs ──
    if not community.graph_tool_installed():
        print("\ngraph-tool is not installed: the assortative SBM and the consensus are left out")
        return
    pool = workers.process_pool(args.jobs, workers.start, ())
    try:
        handed = {
            token: community.hand_out_sbm_fits(pool, instance, graph)
            for token, instance in instances.items()
            if community.is_sbm_family(instance.name)
        }
        results = {token: [task.result() for task in tasks] for token, tasks in handed.items()}
    finally:
        workers.stop(pool)
    assortative = results["SBM_ASSORTATIVE"]
    length = np.array([float(value) for value, _blocks in assortative])
    blocks = np.array([[int(found[position]) for position in tied] for _value, found in assortative])
    counts = [len(set(row.tolist())) for row in blocks]
    shortest: dict[tuple[int, ...], int] = {}
    for i in np.argsort(length, kind="stable").tolist():
        shortest.setdefault(same_partition(blocks[i]), i)
    different = list(shortest.values())
    first = different[0]
    print(f"\nAssortative SBM, the {len(assortative)} fits of an analysis")
    print(
        f"  best fit: {counts[first]} groups; the fits stopped at {min(counts)} to {max(counts)} groups (median "
        f"{statistics.median(counts):g}, {sum(1 for c in counts if c == counts[first])} of them at {counts[first]})"
        + (
            f"; the two shortest different answers, of {counts[first]} and {counts[different[1]]} groups, are "
            f"{length[different[1]] - length[first]:.2f} nats apart"
            if len(different) > 1
            else ""
        )
    )

    maps = {}
    for token, instance in instances.items():
        maps[token], _palette = community.detect(instance, palette, graph, {}, sbm_fits=results.get(token))
    threshold = community.CONSENSUS_DEFAULT_THRESHOLD
    cohesive, _palette = community.detect_consensus(graph, palette, {t: maps[t] for t in COHESIVE}, threshold)
    mixed, _palette = community.detect_consensus(graph, palette, maps, threshold)
    with_tie = [node for node in tied_ids if has_tie(graph, node)]
    print(f"\nConsensus at a threshold of {threshold:g}, over the channels with a tie")
    print(
        f"  of {', '.join(COHESIVE)}: {len({cohesive[n] for n in with_tie})} communities; with "
        f"{' and '.join(BLOCK_MODELS)} added: {len({mixed[n] for n in with_tie})}; the two agree at an Adjusted Rand "
        f"Index of {adjusted_rand_score([cohesive[n] for n in with_tie], [mixed[n] for n in with_tie]):.2f}"
    )
    for token in BLOCK_MODELS:
        ari = adjusted_rand_score([cohesive[n] for n in with_tie], [maps[token][n] for n in with_tie])
        print(f"  {token} itself agrees with the consensus of the three at {ari:.2f}")


if __name__ == "__main__":
    main()
