#!/usr/bin/env python3
"""What the robustness null reads on backbones without structure, on the project's own network.

Backs docs/robustness-analysis.md § Null model, *Why the weights are not refitted*: the column of the null as it
is now, and the z-scores of the out-strength attack on the corpus' own backbone.

The robustness analysis says how far each attack's R lies from random graphs with the backbone's degrees and
every channel's own weights. Whether that can be believed is read on graphs that have nothing else: the
backbone's degrees and weights, rewired, with no groups (``network.calibration.structure_free_graph``). Four
kinds, as in a calibration: the mutual ties kept or not, the weights dealt at random or with the backbone's own
habits. Each graph is put through the attacks and compared with random graphs of its own, drawn as an analysis
draws them and keeping what the graph was built with (the *reciprocal* null for the two kinds that keep the
mutual ties, the *configuration* null for the other two). A calibrated null reads z near 0 on them and passes
|z| > 2 on about one in twenty; with 20 random graphs z spreads to about 1.1, not 1.

    python validation/robustness_structure_free.py --like-export NAME           # about 35 minutes on 20 processors
    python validation/robustness_structure_free.py --like-export NAME --graphs 8    # a quick look

The eight attacks are the five ranked ones of a calibration (in-strength, out-strength, PageRank, betweenness,
collective influence) and the recomputed forms of the last three.

Read on a real corpus of 395 channels whose backbone at α = 0.05 holds 1,162 ties, 40 graphs of each kind against
20 random graphs, over the four damage metrics and the four kinds: the out-strength attack between −0.3 and +0.5
standard deviations on average with 2–15% of the graphs beyond 2, PageRank −0.4 to +0.4 and 0–15%, betweenness
−0.4 to +0.5 and 2–10%; the eight attacks together, per damage metric, −0.2 to +0.2 and 4–9%, z spreading to
1.0–1.2. On the backbone itself, against the configuration null, the out-strength attack read −1.8 on the weak
component and −0.2 on the surviving weight (mean of three seeds).

With ``--mutual-ties`` the script reads only what the mutual ties do by themselves: the two kinds that keep them,
against the configuration null, which redraws them. On that backbone, a fifth of whose ties are mutual, 44 such
graphs read from −3.9 to +0.3 standard deviations over the attacks and damage metrics, −1.0 at the median, 15 of
the 32 cells at −1 or below (docs/calibration.md § Tests on graphs without structure; docs/robustness-analysis.md
§ Choosing the null).

``calibrate --checks robustness`` runs the same check and gives a verdict, on the five ranked attacks, against
the null the analysis is run with; this script reads eight attacks and every kind against the null that keeps
what it was built with, which is how the documentation quotes them. It also reads the backbone itself, three
seeds, against the null of the export. The figures are those of the network the script is run on. It builds the
network as an analysis would (reading the database) and writes nothing.
"""

from __future__ import annotations

import argparse
import multiprocessing
import os
import statistics

import _setup

#: The attacks read: the calibration's five and the recomputed forms of three of them.
ATTACKS = (
    "in_strength",
    "out_strength",
    "pagerank",
    "betweenness",
    "collective_influence",
    "pagerank_dyn",
    "betweenness_dyn",
    "collective_influence_dyn",
)
#: The commit that stopped the refit of the weights in the robustness null: ``--earlier`` reads the null as it
#: was just before it.
BEFORE_THE_REFIT_WENT = "3a0304a8^"
#: The attacks the documentation gives a row each.
QUOTED = ("out_strength", "pagerank", "betweenness")

#: What every worker reads, set before the pool is made (the workers are forked).
_STATE: dict = {}


def z_scores(graph, reciprocity: bool, rng) -> dict[str, dict[str, float | None]]:
    """``{attack: {metric: z}}`` of *graph* against ``_STATE["nulls"]`` random graphs of its own."""
    from network.robustness.null_model import rewire_profile_preserving, z_score
    from network.robustness.runner import strategy_r_indices

    arguments = {"n_random_runs": 1, "reach_sample": _STATE["reach_sample"], "rng": rng}
    then = _STATE.get("earlier")  # the null of earlier releases, when it is the one read
    attacks = list(_STATE["attacks"])
    observed = strategy_r_indices(graph, attacks, **arguments)
    drawn = {attack: {metric: [] for metric in metrics} for attack, metrics in observed.items()}
    for _ in range(_STATE["nulls"]):
        if then is None:
            random_graph = rewire_profile_preserving(graph, rng=rng, reciprocity=reciprocity)
        elif reciprocity:
            random_graph = then.rewire_reciprocity_preserving(graph, rng=rng)
        else:
            random_graph = then.rewire_strength_preserving(graph, rng=rng)
        for attack, metrics in strategy_r_indices(random_graph, attacks, **arguments).items():
            for metric, value in metrics.items():
                drawn[attack][metric].append(value)
    scores: dict[str, dict[str, float | None]] = {}
    for attack, metrics in observed.items():
        scores[attack] = {}
        for metric, value in metrics.items():
            z = z_score(value, drawn[attack][metric])[0]
            scores[attack][metric] = float(z) if z == z else None
    return scores


def one_graph(task: tuple[str, int, bool]) -> tuple[str, dict[str, dict[str, float | None]]]:
    """The z of every attack and metric on the ``index``-th structure-free backbone of a kind, against the null
    that keeps what the kind was built with, or (``own`` false) against the configuration null whatever the
    kind keeps."""
    from network import calibration

    import numpy as np

    kind_key, index, own = task
    kind = calibration.KINDS_BY_KEY[kind_key]
    seed = _STATE["seed"]
    graph = calibration.structure_free_graph(
        _STATE["backbone"],
        kind,
        _STATE["coefficients"].get(kind.baseline),
        np.random.default_rng([seed, 1, calibration.KINDS.index(kind), index]),
    )
    rng = np.random.default_rng([seed, 2, calibration.KINDS.index(kind), index])
    return kind_key, z_scores(graph, kind.reciprocity and own, rng)


def mutual_ties_alone(args, kinds, metric_names) -> None:
    """What the mutual ties alone do to each attack: the graphs that keep them, against the configuration null,
    which redraws them."""
    scores = {attack: {metric: [] for metric in metric_names} for attack in ATTACKS}
    tasks = [(kind.key, index, False) for kind in kinds for index in range(args.graphs)]
    with multiprocessing.get_context("fork").Pool(args.jobs) as pool:
        for _kind, read in pool.imap_unordered(one_graph, tasks):
            for attack, metrics in read.items():
                for metric, z in metrics.items():
                    if z is not None:
                        scores[attack][metric].append(z)
    backbone = _STATE["backbone"]
    mutual = sum(1 for u, v in backbone.edges() if u != v and backbone.has_edge(v, u)) / backbone.number_of_edges()
    print(
        f"\n{mutual:.0%} of the backbone's ties are mutual. Backbones with its degrees and its mutual ties and nothing "
        f"else ({len(tasks)} graphs), against the configuration null: mean z by attack and damage metric"
    )
    print(f"{'':26}" + "".join(f"{metric:>10}" for metric in metric_names))
    means = []
    for attack in ATTACKS:
        row = [statistics.fmean(scores[attack][metric]) for metric in metric_names]
        means.extend(row)
        print(f"{attack:26}" + "".join(f"{value:>+10.1f}" for value in row))
    below = sum(1 for value in means if value <= -1)
    print(
        f"Over the {len(means)} cells: from {min(means):+.1f} to {max(means):+.1f}, median "
        f"{statistics.median(means):+.1f}; {below} of them at −1 or below"
    )


def the_backbone(seed: int) -> dict[str, dict[str, float | None]]:
    """The z of every attack and metric on the backbone itself, against the null of the analysis."""
    import numpy as np

    return z_scores(_STATE["backbone"], _STATE["reciprocal"], np.random.default_rng([_STATE["seed"], 3, seed]))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--like-export", required=True, help="build the network with the options of exports/NAME")
    parser.add_argument("--graphs", type=int, default=40, help="structure-free graphs of each kind (default 40)")
    parser.add_argument("--nulls", type=int, default=20, help="random graphs each is compared with (default 20)")
    parser.add_argument("--seeds", type=int, default=3, help="readings of the backbone itself (default 3)")
    parser.add_argument(
        "--earlier",
        action="store_true",
        help="read the null of earlier releases (the weights refitted), from the repository's history",
    )
    parser.add_argument(
        "--mutual-ties",
        action="store_true",
        help="read only the graphs that keep the mutual ties, against the configuration null",
    )
    parser.add_argument("--jobs", type=int, default=max(1, (os.cpu_count() or 2) // 2), help="worker processes")
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    _setup.project()
    from django.db import connections

    from network import calibration, graph_builder
    from network.management.commands import calibrate
    from network.robustness.runner import _METRICS

    import numpy as np

    command = calibrate.Command()
    options = vars(command.create_parser("manage.py", "calibrate").parse_args(["--like-export", args.like_export]))
    opts = command._analysis_options(command._graph_options(options))
    graph, *_ = graph_builder.build_graph(start_date=opts.start_date, end_date=opts.end_date, **opts.graph_arguments())
    graphs = calibration.Graphs.build(
        graph, robustness_alpha=opts.robustness_alpha, single_ties=opts.backbone_single_ties
    )
    backbone = graphs.backbone
    print(
        f"{graph.number_of_nodes()} channels, {graph.number_of_edges()} ties; backbone at "
        f"α = {opts.robustness_alpha}: {backbone.number_of_edges()} ties"
    )

    target = calibration.measure_habits(backbone)
    rng = np.random.default_rng([args.seed, 999])
    coefficients = {}
    for baseline, reciprocity in (("configuration", False), ("reciprocal", True)):
        coefficients[baseline], _shown = calibration.fit_habits(backbone, target, rng, reciprocity=reciprocity)
    _STATE.update(
        backbone=backbone,
        coefficients=coefficients,
        nulls=args.nulls,
        seed=args.seed,
        attacks=ATTACKS,
        reach_sample=int(opts.robustness_sample),
        reciprocal=opts.robustness_null_model == "reciprocal",
    )
    connections.close_all()
    if args.earlier:
        _STATE["earlier"] = _setup.earlier(BEFORE_THE_REFIT_WENT, "network/robustness/null_model.py")
        print(f"Against the null of earlier releases (the weights refitted), as it was at {BEFORE_THE_REFIT_WENT}")

    kinds = calibration.KINDS
    if args.mutual_ties:
        mutual_ties_alone(args, [kind for kind in kinds if kind.reciprocity], _METRICS)
        return
    tasks = [(kind.key, index, True) for kind in kinds for index in range(args.graphs)]
    # scores[kind][attack][metric] = the z of every graph of the kind.
    scores: dict[str, dict[str, dict[str, list[float]]]] = {
        kind.key: {attack: {metric: [] for metric in _METRICS} for attack in ATTACKS} for kind in kinds
    }
    with multiprocessing.get_context("fork").Pool(args.jobs) as pool:
        for kind_key, read in pool.imap_unordered(one_graph, tasks):
            for attack, metrics in read.items():
                for metric, z in metrics.items():
                    if z is not None:
                        scores[kind_key][attack][metric].append(z)
        on_backbone = pool.map(the_backbone, range(args.seeds))

    def summary(values: list[float]) -> tuple[float, float, float]:
        return statistics.fmean(values), sum(1 for z in values if abs(z) > 2) / len(values), statistics.pstdev(values)

    def span(cells: list[tuple[float, float, float]], spread: bool = False) -> str:
        means, shares, spreads = zip(*cells, strict=True)
        text = f"{min(means):+.1f} to {max(means):+.1f}, {100 * min(shares):.0f}–{100 * max(shares):.0f}%"
        return text + (f"; z spreads to {min(spreads):.1f}–{max(spreads):.1f}" if spread else "")

    print(f"\n{args.graphs} graphs of each kind, each against {args.nulls} random graphs: mean z, share beyond 2")
    print("Over the four damage metrics and the four kinds:")
    for attack in ATTACKS:
        cells = [summary(scores[kind.key][attack][metric]) for kind in kinds for metric in _METRICS]
        print(f"  {attack:26}{span(cells)}{'   (quoted)' if attack in QUOTED else ''}")
    together = [
        summary([z for attack in ATTACKS for z in scores[kind.key][attack][metric]])
        for kind in kinds
        for metric in _METRICS
    ]
    print(f"  {'all attacks, per metric':26}{span(together, spread=True)}")

    print("\nBy kind, the attacks together (mean z, share beyond 2, spread of z), one cell per damage metric:")
    print(f"{'':22}" + "".join(f"{metric:>22}" for metric in _METRICS))
    for kind in kinds:
        row = ""
        for metric in _METRICS:
            mean, share, spread = summary([z for attack in ATTACKS for z in scores[kind.key][attack][metric]])
            row += f"{'%+.2f, %2.0f%%, %.2f' % (mean, 100 * share, spread):>22}"
        print(f"{kind.key:22}{row}")

    null_name = "reciprocal" if _STATE["reciprocal"] else "configuration"
    print(f"\nThe backbone itself against the {null_name} null, mean z of {args.seeds} seeds:")
    print(f"{'':26}" + "".join(f"{metric:>10}" for metric in _METRICS))
    for attack in ATTACKS:
        row = ""
        for metric in _METRICS:
            values = [read[attack][metric] for read in on_backbone if read[attack][metric] is not None]
            row += f"{statistics.fmean(values):>+10.1f}" if values else f"{'':>10}"
        print(f"{attack:26}{row}")


if __name__ == "__main__":
    main()
