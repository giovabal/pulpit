#!/usr/bin/env python3
"""Figures of the robustness battery on the project's own network: the two backbone rules, where the collective
influence scores run out, and the efficiency curve, each beside what an earlier release computed.

Backs docs/robustness-analysis.md § The backbone (*How much the two differ*), § Dismantling attacks (the
scores that reach zero, and the order of the channels with the same score) and § The weighted efficiency curve.

* **Single ties in the backbone.** The battery of the export is run on the backbone under each rule for a tie
  one of whose ends has no other (``--backbone-single-ties keep`` and ``test``): the ties each keeps, whether
  the attacks come in the same order by R, the largest shift in R, and whether the z-scores stand on the same
  side of zero.
* **Collective influence.** Along the adaptive attack on the backbone: after how many removals every channel's
  score is zero, and the weak component that still holds then. And, for the whole range and each period of the
  timeline, the attack's critical share with the channels of equal score ordered as now (the score at the
  smaller radius, then the number of neighbours, then the id) and by id alone, as until 0.31 — the earlier
  order is read from the repository's history.
* **Efficiency.** What the efficiency has lost with one channel in twenty removed, under random failure, the
  betweenness attack and the adaptive collective influence one; and the curve of earlier releases, taken inside
  the largest strongly connected group over that group's own pairs, which could rise.

    python validation/robustness_on_corpus.py --like-export NAME          # some minutes on 12 processors

Read on a real corpus of 395 channels and 7,799 ties, with the command's default attacks (random failure, in- and
out-strength, PageRank, betweenness: the Operations panel's four and out-strength) and the adaptive collective
influence one. The backbones held 1,162 ties (keep) and 1,136 (test): 26 ties, 2%; the attacks came in the same
order by R on two of the four damage metrics, the largest shift in R was 0.05, none of 20 z-scores of 2 or more
changed side, and random failure on the weak component read −16.0 and −10.6. With 5% of the channels removed
the efficiency had lost 17% under random failure, 61% under betweenness, 76% under the adaptive collective
influence; the earlier curve rose under every targeted attack, from 0.13 to 6.94 under betweenness (45%
removed, two channels left in the group). The collective influence scores ran out after 18 to 23% of the
channels were removed, the weak component then at 2 to 7% (in a network of 24 channels at the first removal, the
component then at 25%); the attack's critical share read 0.14, 0.21, 0.19, 0.19, 0.13 on the whole range and
four yearly networks (the network of 24 channels has none), and 0.14, 0.52, 0.57, 0.47, 0.13 by id alone.

The figures are those of the network the script is run on. It builds the network and its periods as an analysis
would (reading the database), reads two earlier modules from the repository's history, and writes nothing.
"""

from __future__ import annotations

import argparse
import os

import _setup

#: The commit that changed the order of equal collective-influence scores and the efficiency's pairs: the
#: modules are read as they were just before it.
BEFORE = "80e8352c^"
#: The share of the channels removed at which the loss of efficiency is read.
REMOVED = 0.05
#: A z-score counts as away from zero from here on.
AWAY = 2.0
ADAPTIVE = "collective_influence_dyn"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--like-export", required=True, help="build the network with the options of exports/NAME")
    parser.add_argument("--jobs", type=int, default=max(1, (os.cpu_count() or 2) // 2), help="worker processes")
    args = parser.parse_args()

    _setup.project()
    from django.db import connections

    from network import calibration, graph_builder, robustness, workers
    from network.management.commands import calibrate
    from network.robustness import attacks, metrics
    from network.robustness.disparity_filter import SINGLE_TIES_RULES, disparity_filter

    import networkx as nx

    command = calibrate.Command()
    options = vars(command.create_parser("manage.py", "calibrate").parse_args(["--like-export", args.like_export]))
    opts = command._analysis_options(command._graph_options(options))
    graph, *_ = graph_builder.build_graph(start_date=opts.start_date, end_date=opts.end_date, **opts.graph_arguments())
    periods = command._period_graphs(opts) if opts.do_timeline else []
    connections.close_all()
    strategies = list(opts.robustness_strategies) or list(attacks.DEFAULT_STRATEGIES)
    if ADAPTIVE not in strategies:
        strategies.append(ADAPTIVE)
    print(f"{graph.number_of_nodes()} channels, {graph.number_of_edges()} ties; attacks: {', '.join(strategies)}")

    # ── the two rules for a single tie ──
    payloads = {}
    with workers.Workers(args.jobs) as pool:
        for rule in SINGLE_TIES_RULES:
            payloads[rule] = robustness.run_robustness(
                graph,
                None,
                robustness.RobustnessConfig(
                    alpha=opts.robustness_alpha,
                    strategies=strategies,
                    n_random_runs=opts.robustness_runs,
                    n_null=opts.robustness_null,
                    null_model=opts.robustness_null_model,
                    seed=opts.robustness_seed,
                    reach_sample=opts.robustness_sample,
                    single_ties=rule,
                ),
                pool=pool,
            )
    first, second = (payloads[rule] for rule in SINGLE_TIES_RULES)
    names = ("wcc", "scc", "reach", "strength")
    kept = [payload["graph"]["backbone_m"] for payload in (first, second)]
    print(
        f"\nBackbone at α = {opts.robustness_alpha}: {kept[0]} ties under '{SINGLE_TIES_RULES[0]}', {kept[1]} under "
        f"'{SINGLE_TIES_RULES[1]}': {abs(kept[0] - kept[1])} ties, {abs(kept[0] - kept[1]) / max(kept):.0%}"
    )
    same_order = [
        sorted(strategies, key=lambda s: first["strategies"][s][f"r_{name}"])
        == sorted(strategies, key=lambda s: second["strategies"][s][f"r_{name}"])
        for name in names
    ]
    shift = max(
        abs(first["strategies"][s][f"r_{name}"] - second["strategies"][s][f"r_{name}"])
        for s in strategies
        for name in names
    )
    away = opposite = 0
    for s in strategies:
        for name in names:
            a, b = (payload["strategies"][s]["null"][f"r_{name}"]["z"] for payload in (first, second))
            if a is None or b is None or a != a or b != b:
                continue
            if max(abs(a), abs(b)) >= AWAY:
                away += 1
                opposite += a * b < 0
    kept_order = [name for name, same in zip(names, same_order, strict=True) if same]
    print(
        f"  the attacks in the same order by R on {len(kept_order)} of the {len(names)} damage metrics "
        f"({', '.join(kept_order) or 'none'}); the largest shift in R: {shift:.2f}; of the {away} z-scores at {AWAY:g} "
        f"or beyond under either rule, {opposite} stand on opposite sides of zero"
    )
    if "random" in strategies:
        a, b = (payload["strategies"]["random"]["null"]["r_wcc"]["z"] for payload in (first, second))
        print(
            f"  random failure, weak component: z = {a:.1f} under '{SINGLE_TIES_RULES[0]}', {b:.1f} under '{SINGLE_TIES_RULES[1]}'"
        )

    # ── efficiency: what is lost early, and the earlier curve ──
    efficiency = first["efficiency"]
    at = min(range(len(efficiency["fractions"])), key=lambda i: abs(efficiency["fractions"][i] - REMOVED))
    print(f"\nEfficiency lost with {efficiency['fractions'][at]:.0%} of the channels removed:")
    for strategy in ("random", "betweenness", ADAPTIVE):
        if strategy in efficiency["curves"]:
            print(f"  {strategy:28}{1 - efficiency['curves'][strategy][at] / efficiency['baseline']:.0%}")

    backbone = disparity_filter(graph, alpha=opts.robustness_alpha, single_ties=opts.backbone_single_ties)
    then = _setup.earlier(BEFORE, "network/robustness/metrics.py")
    print("  earlier releases (inside the largest strongly connected group, over its own pairs):")
    for strategy in strategies:
        if strategy == "random":
            continue
        order = attacks.removal_order(backbone, strategy)
        fractions, values = then.efficiency_curve(backbone, order)
        top = max(range(len(values)), key=lambda i: values[i])
        left = backbone.copy()
        left.remove_nodes_from(order[: round(fractions[top] * len(order))])
        group = max((len(c) for c in nx.strongly_connected_components(left)), default=0)
        print(
            f"    {strategy:28}{values[0]:.2f} at the start, at most {values[top]:.2f} with {fractions[top]:.0%} of "
            f"the channels removed ({group} channels left in the group)"
        )

    # ── collective influence: where the scores run out, and the order of equal scores ──
    earlier_attacks = _setup.earlier(BEFORE, "network/robustness/attacks.py")
    targeted = [strategy for strategy in strategies if strategy not in ("random", ADAPTIVE)]
    networks = [("Whole range", backbone)]
    for _key, label, built in periods:
        if calibration.too_small(built) is None:
            networks.append((label, built.backbone))
    print(
        "\nAdaptive collective influence, by network: when every score is zero and the weak component then; the "
        "attack's critical share with equal scores ordered as now and by id alone; and whether, by id alone, it is "
        "the weakest of the targeted attacks"
    )
    print(
        f"{'':14}{'channels':>9}{'ties':>7}{'scores run out':>17}{'component then':>17}{'now':>7}{'by id':>8}"
        f"{'weakest by R':>15}{'by share':>10}"
    )
    for label, network in networks:
        order = attacks.removal_order(network, ADAPTIVE)
        left = network.copy()
        out = component = None
        for removed, node in enumerate(order):
            if not any(attacks._collective_influence(left).values()):
                out = removed / len(order)
                component = max((len(c) for c in nx.weakly_connected_components(left)), default=0) / len(order)
                break
            left.remove_node(node)
        curves = {
            module is attacks: metrics.attack_curve(network, module.removal_order(network, ADAPTIVE), "WCC")
            for module in (attacks, earlier_attacks)
        }
        share = {key: metrics.critical_threshold(curve, counts_nodes=True) for key, curve in curves.items()}
        others = [metrics.attack_curve(network, attacks.removal_order(network, s), "WCC") for s in targeted]
        other_shares = [metrics.critical_threshold(curve, counts_nodes=True) for curve in others]
        by_r = bool(others) and metrics.r_index(curves[False]) > max(metrics.r_index(curve) for curve in others)
        by_share = (
            share[False] is not None
            and bool(other_shares)
            and all(value is not None and share[False] > value for value in other_shares)
        )

        def shown(value: float | None, digits: int = 2) -> str:
            return "—" if value is None else f"{value:.{digits}f}"

        print(
            f"{label:14}{network.number_of_nodes():>9}{network.number_of_edges():>7}{shown(out):>17}"
            f"{shown(component):>17}{shown(share[True]):>7}{shown(share[False]):>8}{'yes' if by_r else 'no':>15}"
            f"{'yes' if by_share else 'no':>10}"
        )


if __name__ == "__main__":
    main()
