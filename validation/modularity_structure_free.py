#!/usr/bin/env python3
"""What the modularity test reads on graphs without groups, on the network itself, and on the network with part
of its wiring shuffled away — now, and with the random graphs of two earlier releases.

Backs docs/whole-network-statistics.md § Modularity significance: the table of *How the null was checked*, the
sentences under it (the three optimisers, the test's power), the network's own Q against its random graphs
(whole range, year by year, with the dead leaves drawn), and what putting the two kinds of swap in turn
changed; and docs/calibration.md § Reading the result (the thresholds).

The test sets the best modularity an optimiser reaches on the network against the best it reaches on random
graphs that keep every channel's degrees, its mutual and one-way ties, its own weights and how it deals them
(``community_stats._null_modularities``). Whether it can be believed is read on graphs that have all of that and
no groups (``calibration.structure_free_graph``), under several rules for where the heavier weights go: at
random, to the more cited channels as often as in the network or as often as the rule allows, with the
network's mutual ties kept and heavier, and with a heavy tie answered by a heavy one as often as in the
network or as often as the rule allows. A calibrated test reads z near 0 on them and flags at p < 0.05 about as
many as chance does.

Each graph is tested twice: with the present random graphs, and with those of the release before the test was
calibrated, which kept the degrees and carried every tie's weight with it (read from the repository's
history). The same graphs are read under undirected Leiden and Louvain for the four kinds a calibration tests.

    python validation/modularity_structure_free.py --like-export NAME          # an hour on 10 processors
    python validation/modularity_structure_free.py --like-export NAME --graphs 10     # a first look

Read on a real corpus of 395 channels and 7,799 ties, 50 graphs for each rule against 30 random graphs, directed
Leiden; mean z and share flagged, the earlier random graphs first: weights unrelated to the target +0.1, 0% and
0.0, 2%; heavier weights to more cited channels as in the network −1.8, 0% and −0.3, 0%; as often as the rule
allows −10.8, 0% and −2.0, 0%; mutual ties kept and heavier +4.0, 94% and 0.0, 0%; with heavier weights to more
cited channels too +0.8, 14% and −0.4, 0%; a heavy tie answered as in the network +2.2, 48% and −0.4, 2%; as
often as the rule allows +7.7, 100% and +0.4, 8%. Undirected Leiden and Louvain read −0.4 to +0.1 under the
present graphs. With 53% of the ties moved the test flagged 14 graphs of 20, with 68% moved 7. The network
itself: Q = 0.624 against 0.406 ± 0.005, z = 44.3 ± 3.1; by year, p = 0.70 with 10 channels, z = 1.7 with 24,
then 5.4, 14.1, 19.5 and 42.5; with the 2,081 dead leaves drawn 0.617 against 0.466; with one kind of swap made
before the other, random graphs at 0.407 and z = 46.6; with the weights only carried, 0.397 and z = 51.3.

``calibrate --checks modularity`` runs the present test on four of these kinds and gives a verdict. The figures
are those of the network the script is run on. It builds the network and its periods as an analysis would
(reading the database), reads two earlier modules from the repository's history, and writes nothing.
"""

from __future__ import annotations

import argparse
import multiprocessing
import os
import statistics

import _setup

#: The commit that calibrated the test: its random graphs before it kept the degrees and carried the weights.
BEFORE_THE_CALIBRATION = "19eb17d9^"
#: The commit that put the two kinds of swap of the reciprocal rewiring in turn.
BEFORE_THE_SWAPS_IN_TURN = "6b615214^"
#: The share of the ties moved in the graphs the test's power is read on.
SHUFFLED = (0.5, 2 / 3)
LEVEL = 0.05

#: What every worker reads, set before the pool is made (the workers are forked).
_STATE: dict = {}


def tested(graph, optimiser: str, null: str, samples: int, seed: int) -> dict:
    """The modularity test of ``graph``: ``{z, p, tested, mean, sd}`` under the present random graphs
    (``null`` = ``"now"``) or those of an earlier release (``"carried"``, ``"swaps"``)."""
    from network import calibration, community_stats
    from network.robustness.null_model import upper_p, z_score

    _label, directed, engine = calibration.MODULARITY_OPTIMISERS[optimiser]
    kept = community_stats.rewire_profile_preserving
    if null != "now":
        community_stats.rewire_profile_preserving = _STATE[null]
    try:
        value, drawn = community_stats._null_modularities(
            graph, directed=directed, optimiser=engine, samples=samples, seed=seed
        )
    finally:
        community_stats.rewire_profile_preserving = kept
    if value is None or not drawn:
        return {}
    z, mean, sd = z_score(value, drawn)
    return {
        "z": float(z) if z == z else None,
        "p": upper_p(value, drawn),  # as the analysis counts it: a tie with the data is a draw at least as large
        "tested": value,
        "mean": mean,
        "sd": sd,
        "samples": len(drawn),
    }


def one_graph(task: tuple[str, int, str, str]) -> tuple[tuple[str, str, str], dict]:
    """One group-less graph of a row, under one optimiser and one kind of random graph."""
    from network import calibration

    import numpy as np

    row, index, optimiser, null = task
    reciprocity, coefficients = _STATE["rows"][row]
    position = list(_STATE["rows"]).index(row)
    graph = calibration.structure_free_graph(
        _STATE["light"],
        calibration.Kind(row, row, reciprocity=reciprocity, habits=True),
        coefficients,
        np.random.default_rng([_STATE["seed"], 1, position, index]),
    )
    seed = int(np.random.default_rng([_STATE["seed"], 2, position, index]).integers(0, 2**31))
    return (row, optimiser, null), tested(graph, optimiser, null, _STATE["nulls"], seed)


def shuffled_away(task: tuple[float, int]) -> tuple[float, float, dict]:
    """The network with a share of its ties moved, and its test: ``(the share asked, the share moved, test)``."""
    from network.robustness.null_model import rewire_profile_preserving

    import numpy as np

    share, index = task
    light = _STATE["light"]
    ties = set(light.edges())
    attempts = max(1, light.number_of_edges() // 8)
    while True:  # more attempts, on the same draws, until the share is moved
        graph = rewire_profile_preserving(
            light, rng=np.random.default_rng([_STATE["seed"], 3, index]), n_swaps=attempts
        )
        moved = 1 - len(ties & set(graph.edges())) / len(ties)
        if moved >= share or attempts > 200 * light.number_of_edges():
            break
        attempts = int(attempts * 1.25) + 1
    seed = int(np.random.default_rng([_STATE["seed"], 4, index]).integers(0, 2**31))
    return share, moved, tested(graph, "leiden_directed", "now", _STATE["nulls"], seed)


def the_network(task: tuple[str, str]) -> tuple[tuple[str, str], dict]:
    """The test of one of the networks themselves, as an analysis runs it."""
    from network import community_stats

    name, null = task
    return task, tested(
        _STATE["networks"][name],
        "leiden_directed",
        null,
        community_stats.MODULARITY_NULL_SAMPLES,
        community_stats.MODULARITY_NULL_SEED,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--like-export", required=True, help="build the network with the options of exports/NAME")
    parser.add_argument("--graphs", type=int, default=50, help="group-less graphs for each row (default 50)")
    parser.add_argument("--nulls", type=int, default=30, help="random graphs each is tested against (default 30)")
    parser.add_argument("--shuffled", type=int, default=20, help="graphs for each share of wiring shuffled away")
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
    arguments = opts.graph_arguments()
    graph, *_ = graph_builder.build_graph(start_date=opts.start_date, end_date=opts.end_date, **arguments)
    networks = {"Whole range": calibration._light(graph)}
    if opts.do_timeline:
        for _key, label, built in command._period_graphs(opts):
            if built is not None and built.full.number_of_edges() >= 2:
                networks[label] = built.detection
    with_leaves, *_ = graph_builder.build_graph(
        start_date=opts.start_date, end_date=opts.end_date, **{**arguments, "draw_dead_leaves": True}
    )
    leaves = len(dead_leaf_ids(with_leaves))
    networks["Whole range, dead leaves drawn"] = calibration._light(with_leaves)
    connections.close_all()
    light = networks["Whole range"]
    print(f"{light.number_of_nodes()} channels, {light.number_of_edges()} ties; {leaves} dead leaves when drawn")

    # The rules for where the heavier weights go: the three parts of calibration's rule (how cited the target
    # is, being returned, a draw shared by a mutual pair), fitted on the network or pushed to the end of their range.
    habits = calibration.measure_habits(light)
    rng = np.random.default_rng([args.seed, 999])
    (popular, _mutual, _answer), _shown = calibration.fit_habits(light, habits, rng, reciprocity=False)
    (cited, returned, answered), _shown = calibration.fit_habits(light, habits, rng, reciprocity=True)
    most = calibration.HABIT_RANGE
    rows = {
        "weights unrelated to the target": (False, (0.0, 0.0, 0.0)),
        "heavier weights to more cited channels, as in the network": (False, (popular, 0.0, 0.0)),
        "the same, as often as the rule allows": (False, (most, 0.0, 0.0)),
        "mutual ties kept, and heavier as in the network": (True, (0.0, returned, 0.0)),
        "the same, with heavier weights to more cited channels": (True, (cited, returned, 0.0)),
        "the same, a heavy tie answered by a heavy one as in the network": (True, (cited, returned, answered)),
        "the same, answered as often as the rule allows": (True, (cited, returned, most)),
    }
    rows = {f"{position + 1}. {label}": row for position, (label, row) in enumerate(rows.items())}
    calibrated = [name for position, name in enumerate(rows) if position in (0, 1, 3, 5)]

    then = _setup.earlier(BEFORE_THE_CALIBRATION, "network/robustness/null_model.py")
    before = _setup.earlier(BEFORE_THE_SWAPS_IN_TURN, "network/robustness/null_model.py")
    _STATE.update(
        light=light,
        rows=rows,
        networks=networks,
        seed=args.seed,
        nulls=args.nulls,
        carried=lambda base, *, weight="weight", rng=None: then.rewire_strength_preserving(
            base, weight=weight, rng=rng, fit_strengths=False
        ),
        swaps=lambda base, *, weight="weight", rng=None: before.rewire_profile_preserving(base, weight=weight, rng=rng),
    )

    tasks = [
        (row, i, "leiden_directed", null) for row in rows for i in range(args.graphs) for null in ("now", "carried")
    ]
    tasks += [(row, i, opt, "now") for row in calibrated for i in range(args.graphs) for opt in ("leiden", "louvain")]
    own = [(name, "now") for name in networks] + [("Whole range", "swaps"), ("Whole range", "carried")]
    with multiprocessing.get_context("fork").Pool(args.jobs) as pool:
        on_networks = dict(pool.map(the_network, own, chunksize=1))
        read: dict[tuple[str, str, str], list[dict]] = {}
        for key, result in pool.imap_unordered(one_graph, tasks):
            if result.get("z") is not None:
                read.setdefault(key, []).append(result)
        shuffled = pool.map(
            shuffled_away, [(share, i) for share in SHUFFLED for i in range(args.shuffled)], chunksize=1
        )

    def cell(key: tuple[str, str, str]) -> str:
        results = read.get(key) or []
        if not results:
            return "—"
        flagged = sum(1 for result in results if result["p"] < LEVEL) / len(results)
        return f"{statistics.fmean(result['z'] for result in results):+.1f}, {flagged:.0%}"

    print(
        f"\nGroup-less graphs, {args.graphs} for each row, each against {args.nulls} random graphs, directed Leiden: "
        f"mean z, share flagged at p < {LEVEL}"
    )
    print(f"{'':68}{'weights carried (earlier)':>28}{'this null':>16}")
    for row in rows:
        print(f"{row:68}{cell((row, 'leiden_directed', 'carried')):>28}{cell((row, 'leiden_directed', 'now')):>16}")
    print("\nThe present null under the three optimisers, the four kinds of graph a calibration tests:")
    print(f"{'':68}{'directed Leiden':>18}{'Leiden':>14}{'Louvain':>14}")
    for row in calibrated:
        print(
            f"{row:68}"
            + "".join(
                f"{cell((row, opt, 'now')):>{w}}"
                for opt, w in (("leiden_directed", 18), ("leiden", 14), ("louvain", 14))
            )
        )

    print("\nThe network with part of its wiring shuffled away, directed Leiden, this null:")
    for share in SHUFFLED:
        results = [(moved, result) for asked, moved, result in shuffled if asked == share and result]
        flagged = sum(1 for _moved, result in results if result["p"] < LEVEL)
        print(
            f"  {statistics.fmean(moved for moved, _r in results):.0%} of the ties moved: {flagged} of {len(results)} "
            f"graphs flagged, mean z {statistics.fmean(result['z'] for _m, result in results):+.1f}"
        )

    print("\nThe networks themselves, directed Leiden against 100 random graphs:")
    print(f"{'':34}{'channels':>9}{'Q':>8}{'random':>16}{'excess':>9}{'z':>14}{'p':>8}")
    labels = {"now": "", "swaps": " (one kind of swap, then the other)", "carried": " (weights carried)"}
    for (name, null), result in on_networks.items():
        if not result:
            print(f"{name + labels[null]:34}{networks[name].number_of_nodes():>9}   too small to test")
            continue
        z = result["z"]
        error = float(np.sqrt(1 / result["samples"] + z * z / (2 * (result["samples"] - 1)))) if z is not None else None
        spread = f"{result['mean']:.3f} ± {result['sd']:.3f}"
        z_shown = "—" if z is None else f"{z:.1f} ± {error:.1f}"
        print(
            f"{name + labels[null]:34}{networks[name].number_of_nodes():>9}{result['tested']:>8.3f}{spread:>16}"
            f"{result['tested'] - result['mean']:>9.3f}{z_shown:>14}{result['p']:>8.2f}"
        )


if __name__ == "__main__":
    main()
