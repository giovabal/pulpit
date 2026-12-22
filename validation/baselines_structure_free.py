#!/usr/bin/env python3
"""What the whole-network baselines read on graphs without structure, on the project's own network.

Backs docs/whole-network-statistics.md § SIGNIFICANCE, *How the weights are carried*: the figures of the
baselines as they are now, and the note of the rewired baselines in ``PARAMETERS.md``
(``network.network_nulls``).

The *configuration* and *reciprocal* baselines say how far a statistic of the network lies from random graphs
with its degrees (and its mutual ties) and every channel's own weights. Whether they can be believed is read on
graphs that have nothing else: the network's degrees and weights, rewired, with no groups
(``network.calibration.structure_free_graph``). Four kinds, as in a calibration: the mutual ties kept or not,
the weights dealt at random or with the network's own habits (heavier ties to much-cited channels, to channels
that cite back, a heavy tie answered by a heavy one). Each graph is tested against the baseline that keeps what
it was built with, exactly as an analysis tests the network (``network.network_nulls.network_significance``).
A calibrated baseline reads z near 0 on them and passes |z| > 2 on about one in twenty.

    python validation/baselines_structure_free.py --like-export NAME            # about 40 minutes on 16 processors
    python validation/baselines_structure_free.py --like-export NAME --graphs 8 --nulls 30   # a quick look

Read on a real corpus of 395 channels and 7,799 ties, 40 graphs of each kind against 100 random graphs, over the
four kinds: the PageRank centralisation read between −0.2 and +0.4 standard deviations on average and passed 2
on 2–5% of the graphs, the HITS hub one −0.1 to 0.0 and 0–2%, the HITS authority one 0.0 to +0.4 and 2–8%; the
statistics that read the wiring alone −0.4 to +0.5, with 0–12% beyond 2. The largest means, +0.4, are those of
the graphs that keep the mutual ties and the network's habits.

``calibrate --checks baselines`` runs the same check and gives a verdict, with fewer graphs at the efforts it
offers and the two kinds of each baseline read together; this script keeps the four kinds apart, which is how
the documentation quotes them. The figures are those of the network the script is run on. It builds the network
as an analysis would (reading the database) and writes nothing.
"""

from __future__ import annotations

import argparse
import multiprocessing
import os
import statistics

import _setup

#: What every worker reads, set before the pool is made (the workers are forked).
_STATE: dict = {}


def one_graph(task: tuple[str, int]) -> tuple[str, dict[str, float | None]]:
    """The z of every statistic of the ``index``-th structure-free graph of a kind, against its baseline."""
    from network import calibration, community_stats, network_nulls

    import numpy as np

    kind_key, index = task
    kind = calibration.KINDS_BY_KEY[kind_key]
    seed = _STATE["seed"]
    graph = calibration.structure_free_graph(
        _STATE["graph"],
        kind,
        _STATE["coefficients"].get(kind.baseline),
        np.random.default_rng([seed, 1, calibration.KINDS.index(kind), index]),
    )
    tested = network_nulls.network_significance(
        graph,
        _STATE["dead"],
        statistics=community_stats.tie_statistics,
        centralization=community_stats._centralization,
        selected_groups=None,
        centrality_keys=list(calibration.BASELINE_CENTRALITIES),
        samples=_STATE["nulls"],
        seed=int(np.random.default_rng([seed, 2, calibration.KINDS.index(kind), index]).integers(0, 2**31)),
        baselines=(kind.baseline,),
    )
    scores = {}
    for key, cells in tested.items():
        cell = cells.get(kind.baseline) or {}
        if not cell.get("fixed"):
            scores[key] = cell.get("z")
    return kind_key, scores


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--like-export", required=True, help="build the network with the options of exports/NAME")
    parser.add_argument("--graphs", type=int, default=40, help="structure-free graphs of each kind (default 40)")
    parser.add_argument("--nulls", type=int, default=100, help="random graphs each is tested against (default 100)")
    parser.add_argument("--jobs", type=int, default=max(1, (os.cpu_count() or 2) // 2), help="worker processes")
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    _setup.project()
    from django.db import connections

    from network import calibration, graph_builder
    from network.management.commands import calibrate
    from network.utils import dead_leaf_ids

    import numpy as np

    command = calibrate.Command()
    options = vars(command.create_parser("manage.py", "calibrate").parse_args(["--like-export", args.like_export]))
    opts = command._analysis_options(command._graph_options(options))
    graph, *_ = graph_builder.build_graph(start_date=opts.start_date, end_date=opts.end_date, **opts.graph_arguments())
    print(f"{graph.number_of_nodes()} channels, {graph.number_of_edges()} ties")

    target = calibration.measure_habits(graph)
    rng = np.random.default_rng([args.seed, 999])
    coefficients = {}
    for baseline, reciprocity in (("configuration", False), ("reciprocal", True)):
        coefficients[baseline], _shown = calibration.fit_habits(graph, target, rng, reciprocity=reciprocity)
    _STATE.update(graph=graph, dead=dead_leaf_ids(graph), coefficients=coefficients, nulls=args.nulls, seed=args.seed)
    connections.close_all()

    tasks = [(kind.key, index) for kind in calibration.KINDS for index in range(args.graphs)]
    scores: dict[str, dict[str, list[float]]] = {kind.key: {} for kind in calibration.KINDS}
    with multiprocessing.get_context("fork").Pool(args.jobs) as pool:
        for kind_key, read in pool.imap_unordered(one_graph, tasks):
            for statistic, z in read.items():
                if z is not None and z == z:
                    scores[kind_key].setdefault(statistic, []).append(z)

    def summary(values: list[float]) -> tuple[float, float]:
        return statistics.fmean(values), sum(1 for z in values if abs(z) > 2) / len(values)

    weighted = [f"centralization.{name}" for name in calibration.BASELINE_CENTRALITIES]
    print(f"\n{args.graphs} graphs of each kind, each against {args.nulls} random graphs: mean z, share beyond 2")
    print(f"{'':34}" + "".join(f"{kind.key:>22}" for kind in calibration.KINDS) + f"{'over the kinds':>26}")
    wiring_means: list[float] = []
    wiring_shares: list[float] = []
    names = list(dict.fromkeys(name for kind in calibration.KINDS for name in scores[kind.key]))
    for name in [*weighted, *(n for n in names if n not in weighted)]:
        cells = [summary(scores[kind.key][name]) for kind in calibration.KINDS if scores[kind.key].get(name)]
        if not cells:
            continue
        row = "".join(
            f"{'%+.2f, %3.0f%%' % (summary(scores[kind.key][name])[0], 100 * summary(scores[kind.key][name])[1]):>22}"
            if scores[kind.key].get(name)
            else f"{'held fixed':>22}"
            for kind in calibration.KINDS
        )
        means, shares = [mean for mean, _ in cells], [share for _, share in cells]
        span = f"{min(means):+.1f} to {max(means):+.1f}, {100 * min(shares):.0f}–{100 * max(shares):.0f}%"
        print(f"{name:34}{row}{span:>26}")
        if name not in weighted:
            wiring_means.extend(means)
            wiring_shares.extend(shares)
    if wiring_means:
        print(
            f"\nThe statistics that read the wiring alone: mean z {min(wiring_means):+.1f} to {max(wiring_means):+.1f}, "
            f"{100 * min(wiring_shares):.0f}–{100 * max(wiring_shares):.0f}% beyond 2"
        )


if __name__ == "__main__":
    main()
