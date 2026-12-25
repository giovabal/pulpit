#!/usr/bin/env python3
"""What the block models find, and how firmly, on the project's own network and on each period of its timeline.

Backs the block-model figures quoted from a real corpus: docs/community-detection.md § Reading the fits (*fits
within reach*: the period in which most fits return a single block), § SBM (the blocks of the nested model
against the Leiden communities), § Assortative SBM (*When it finds no communities*), and docs/calibration.md
§ Fits (what sets of 30 and of 60 fits report).

For the whole range and for every period of the export's timeline large enough to be read, the script draws
``--fits`` seeded fits of the nested SBM and of the assortative SBM, the very fits a detection makes
(``community.sbm_fit``: fit *k* has the seed of the *k*-th fit of an analysis, so the first
``SBM_FIT_RESTARTS`` of them are what an analysis reports), and prints:

* **the nested SBM's blocks** in the reported fit, beside the directed Leiden communities: how many, the share
  of the ties they hold inside, how many blocks hold at least twice the ties their degrees give them (the ties
  a block sends × those it receives ÷ all ties) and the channels in those, and how many are mainly cited or
  mainly citing (three quarters or more of their ties with other blocks in one direction);
* **the fits**: how many return a single block and how far above the best their description length is, the
  stability over all the fits and over the fits within reach of the best (``SBM_REACH_NATS``), the two shortest
  different partitions, and how far the best of an analysis' fits is from the best of all;
* **sets of fits**: the agreement between the bests of two separate sets of 30 and of 60 fits, over all the
  channels and where the fits settle, and how often a set finds the best fit known (the calibration's fits
  check, on the same resampling);
* **the assortative SBM**: how many fits return groups with no more ties inside than their degrees give, and for
  the reported fit the groups, the ties inside against those expected, the ties between the two groups each
  way when there are two, and the description length against that of a single group.

    python validation/block_models_read.py --like-export NAME          # two minutes on 22 processors
    python validation/block_models_read.py --like-export NAME --fits 60 --whole-range-only

Read on a real corpus (384 channels with a tie, 7,799 ties; five yearly networks of 23 to 285 channels), 120 fits:
the nested SBM's 31 blocks held 20% of the ties inside against 51% for the 13 Leiden communities, 25 of them
(96% of the channels) with twice the ties their degrees give or more, two mainly cited. In the yearly network
of 77 channels 103 fits returned a single block, 5.4 nats above the best; the stability read 0.08 over all the
fits and 0.59 over the 16 within reach, the two shortest partitions (both of 3 blocks) 0.04 nats apart. Two sets
of 30 fits agreed where the fits settle at 0.96 on the whole range (0.76 over all the channels) and at 0.78 in
the network of 77 channels, where sets of 60 agreed at 0.975; in the network of 285, 0.92 and 0.946. In the
network of 109 every fit of the assortative SBM returned 34 channels citing 75 others: 459 ties inside the two
groups where their degrees give 671, 11.0 nats shorter than a single group. The assortative SBM's sets of 30
agreed at 1.00 on every network.

It needs graph-tool. The figures are those of the network the script is run on. It builds the network and its
periods as an analysis would (reading the database) and writes nothing.
"""

from __future__ import annotations

import argparse
import os
import statistics
from collections import Counter

import _setup

#: A block is mainly cited, or mainly citing, when this share of its ties with other blocks goes one way.
ONE_WAY = 0.75
#: A block is cohesive when it holds this many times the ties its degrees give it.
COHESIVE = 2.0
#: Resamplings of two separate sets of fits (``calibration.FIT_RESAMPLES``).
RESAMPLES = 200


def blocks_reading(edges: list[tuple[int, int]], labels: list[int], tied: list[int]) -> dict:
    """How the groups of a partition sit on the directed ties between tied channels (self-citations aside)."""
    sent: Counter = Counter()
    received: Counter = Counter()
    inside: Counter = Counter()
    ties = 0
    for source, target in edges:
        if source == target:
            continue
        ties += 1
        sent[labels[source]] += 1
        received[labels[target]] += 1
        if labels[source] == labels[target]:
            inside[labels[source]] += 1
    members = Counter(labels[position] for position in tied)
    cohesive = [g for g in members if inside[g] >= COHESIVE * sent[g] * received[g] / ties and inside[g] > 0]
    cited = citing = 0
    for group in members:
        out, into = sent[group] - inside[group], received[group] - inside[group]
        if out + into:
            cited += into / (out + into) >= ONE_WAY
            citing += out / (out + into) >= ONE_WAY
    return {
        "groups": len(members),
        "ties": ties,
        "inside": sum(inside.values()),
        "cohesive": len(cohesive),
        "cohesive_channels": sum(members[g] for g in cohesive),
        "channels": len(tied),
        "mainly_cited": int(cited),
        "mainly_citing": int(citing),
    }


def sets_of_fits(quality, labels, settled, size: int, rng) -> tuple[float, float | None, float] | None:
    """Two separate sets of ``size`` fits, drawn again and again: the mean ARI between their bests, the same
    where the fits settle, and how often a set holds the best fit known."""
    import numpy as np
    from sklearn.metrics import adjusted_rand_score

    pool = len(quality)
    if 2 * size > pool:
        return None
    best = quality.max()
    overall, on_settled, found = [], [], 0
    for _ in range(RESAMPLES):
        drawn = rng.permutation(pool)[: 2 * size]
        first = drawn[:size][int(np.argmax(quality[drawn[:size]]))]
        second = drawn[size:][int(np.argmax(quality[drawn[size:]]))]
        overall.append(float(adjusted_rand_score(labels[first], labels[second])))
        if len(settled) >= 2:
            on_settled.append(float(adjusted_rand_score(labels[first][settled], labels[second][settled])))
        found += int(quality[first] >= best - 1e-12)
    return statistics.fmean(overall), (statistics.fmean(on_settled) if on_settled else None), found / RESAMPLES


def single_group_length(model) -> float:
    """The description length of every channel in one group, under the assortative model."""
    from network import community

    gt = community._graph_tool_for(model.strategy)
    gt_graph, _arguments = model.build(gt)
    state = gt.PPBlockState(gt_graph, b=gt_graph.new_vertex_property("int"))
    return float(state.entropy(uniform=community.PP_UNIFORM))


def read_network(name: str, graph, fits: dict[str, list], runs: int, seed: int) -> None:
    """Print what the fits of one network say."""
    from network import community

    import numpy as np

    node_ids, index = community._node_id_index(graph)
    tied = community._tied_indices(graph, node_ids)
    edges = [(index[u], index[v]) for u, v in graph.edges()]
    print(f"\n══ {name}: {len(tied)} channels with a tie, {sum(1 for u, v in edges if u != v)} ties ══")

    leiden, _tied = community.seeded_fits(
        graph, "leiden_directed", range(community.LEIDEN_SEED, community.LEIDEN_SEED + community.LEIDEN_RUNS)
    )
    communities = blocks_reading(edges, max(leiden, key=lambda fit: fit[0])[1], tied)

    for strategy, label in (("sbm", "Nested SBM"), ("sbm_assortative", "Assortative SBM")):
        pool = fits[strategy]
        length = np.array([float(value) for value, _blocks in pool])
        labels = np.array([[int(blocks[position]) for position in tied] for _value, blocks in pool])
        groups = np.array([len(set(row.tolist())) for row in labels])
        best = int(np.argmin(length))
        reported = int(np.argmin(length[:runs]))
        agreement = community._agreement(
            labels[best].tolist(), [row.tolist() for row in np.delete(labels, best, axis=0)], None
        )
        settled = np.flatnonzero(np.array(agreement.channel) >= community.SETTLED_STABILITY)
        near = [i for i in range(len(pool)) if i != best and length[i] - length[best] <= community.SBM_REACH_NATS]
        within = community._agreement(labels[best].tolist(), [labels[i].tolist() for i in near], None)
        single = np.flatnonzero(groups == 1)
        print(f"\n{label}, {len(pool)} fits (an analysis reports the best of the first {runs}):")
        print(
            f"  best fit: {groups[best]} groups, {length[best]:.1f} nats; the best of the first {runs}: "
            f"{groups[reported]} groups, {length[reported] - length[best]:.1f} nats above it"
        )
        print(
            f"  fits returning a single group: {len(single)} of {len(pool)}"
            + (f", {length[single].min() - length[best]:.1f} nats above the best" if len(single) else "")
        )
        print(
            f"  stability over all the fits {agreement.stability}; fits within {community.SBM_REACH_NATS:.1f} nats "
            f"of the best: {len(near)}, stability among them {within.stability}; channels settled "
            f"{len(settled)} of {len(tied)}"
        )
        shortest: dict[tuple[int, ...], int] = {}  # each different partition → its shortest fit
        for i in np.argsort(length, kind="stable").tolist():
            names: dict[int, int] = {}
            shortest.setdefault(tuple(names.setdefault(group, len(names)) for group in labels[i].tolist()), i)
        different = list(shortest.values())
        if len(different) > 1:
            first, second = different[0], different[1]
            print(
                f"  the two shortest different partitions: {groups[first]} and {groups[second]} groups, "
                f"{length[second] - length[first]:.2f} nats apart"
            )
        rng = np.random.default_rng([seed, len(tied), len(strategy)])
        for size in (runs, 2 * runs):
            read = sets_of_fits(-length, labels, settled, size, rng)
            if read:
                overall, on_settled, found = read
                where = f"{on_settled:.3f}" if on_settled is not None else "—"
                print(
                    f"  two sets of {size} fits: their bests agree at {overall:.3f} over all the channels, {where} "
                    f"where the fits settle; a set holds the best fit known {found:.0%} of the time"
                )
        chosen = [int(block) for block in pool[reported][1]]
        if strategy == "sbm":
            blocks = blocks_reading(edges, chosen, tied)
            for what, read in (("blocks", blocks), ("Leiden communities", communities)):
                print(
                    f"  {read['groups']} {what} holding {read['inside'] / read['ties']:.0%} of the ties inside; "
                    f"{read['cohesive']} of them with {COHESIVE:g} times the ties their degrees give or more "
                    f"({read['cohesive_channels'] / read['channels']:.0%} of the channels); "
                    f"{read['mainly_cited']} mainly cited, {read['mainly_citing']} mainly citing"
                )
        else:
            model = community.assortative_model(graph)
            readings = [community._cohesion_reading(model, [int(b) for b in blocks]) for _value, blocks in pool]
            not_assortative = sum(1 for reading in readings if reading.get("assortative") is False)
            print(f"  fits whose groups hold no more ties inside than their degrees give: {not_assortative}")
            reading = readings[reported]
            undirected = {(min(s, t), max(s, t)) for s, t in model.edges if s != t}
            degree: Counter = Counter()
            inside = 0
            for s, t in undirected:
                degree[chosen[s]] += 1
                degree[chosen[t]] += 1
                inside += chosen[s] == chosen[t]
            expected = sum(d * d for d in degree.values()) / (4 * len(undirected)) if undirected else 0.0
            sizes = sorted(Counter(chosen[position] for position in tied).values(), reverse=True)
            print(
                f"  reported fit: groups of {', '.join(map(str, sizes))} channels; {inside} ties inside the groups "
                f"where their degrees give {expected:.0f} (modularity {reading.get('modularity_fitted')}); "
                f"{single_group_length(model) - length[reported]:.1f} nats shorter than a single group"
            )
            if len(sizes) == 2:
                first = chosen[tied[0]]
                across = Counter(
                    (chosen[s] == first, chosen[t] == first) for s, t in edges if s != t and chosen[s] != chosen[t]
                )
                a = sum(1 for position in tied if chosen[position] == first)
                print(
                    f"    between the two: {across[(True, False)]} ties from the group of {a} to the other, "
                    f"{across[(False, True)]} the other way"
                )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--like-export", required=True, help="build the network with the options of exports/NAME")
    parser.add_argument("--fits", type=int, default=None, help="fits of each model (default: 4 × an analysis')")
    parser.add_argument("--whole-range-only", action="store_true", help="leave the periods of the timeline out")
    parser.add_argument("--jobs", type=int, default=max(1, (os.cpu_count() or 2) // 2), help="worker processes")
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    _setup.project()
    from django.db import connections

    from network import calibration, community, graph_builder, workers
    from network.management.commands import calibrate

    command = calibrate.Command()
    options = vars(command.create_parser("manage.py", "calibrate").parse_args(["--like-export", args.like_export]))
    opts = command._analysis_options(command._graph_options(options))
    graph, *_ = graph_builder.build_graph(start_date=opts.start_date, end_date=opts.end_date, **opts.graph_arguments())
    whole = calibration.Graphs.build(graph, community_backbone_alpha=opts.community_backbone_alpha)
    networks = [("Whole range", whole.detection)]
    if opts.do_timeline and not args.whole_range_only:
        for _key, label, built in command._period_graphs(opts):
            if calibration.too_small(built) is None:
                networks.append((label, built.detection))
    connections.close_all()

    runs = community.SBM_FIT_RESTARTS
    count = args.fits or 4 * runs
    print(f"{len(networks)} networks; {count} fits of each block model on each")
    pool = workers.process_pool(args.jobs, workers.start, ())
    try:
        handed = []
        for name, built in networks:
            models = {"sbm": community.sbm_model(built), "sbm_assortative": community.assortative_model(built)}
            handed.append(
                (
                    name,
                    built,
                    {
                        strategy: [pool.submit(community.sbm_fit, model, index) for index in range(count)]
                        for strategy, model in models.items()
                    },
                )
            )
        for name, built, tasks in handed:
            fits = {strategy: [task.result() for task in made] for strategy, made in tasks.items()}
            read_network(name, built, fits, runs, args.seed)
    finally:
        workers.stop(pool)


if __name__ == "__main__":
    main()
