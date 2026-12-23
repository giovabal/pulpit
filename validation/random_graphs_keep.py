#!/usr/bin/env python3
"""What the random graphs keep of every channel's weights, now and when the weights were refitted.

Backs docs/robustness-analysis.md § The null model and the z-score (*Why the weights are not refitted*: how far
the refit left the out-strengths, which channels then came first by out-strength, how unequal the weights
became) and docs/whole-network-statistics.md § SIGNIFICANCE (*How the weights are carried*: the in-strengths
that follow by habit, and the weights the refit stretched apart).

The random graphs of the baselines and of the robustness analysis rewire the ties and hand every channel's own
weights back onto its new ties, in the order of their targets' in-degree: out-strengths and the weights
themselves are exact, in-strengths are left to follow. Earlier releases rescaled the weights after the rewiring,
by iterative proportional fitting, to bring the in- and the out-strengths back. The script draws both kinds of
graph from the whole network and from its robustness backbone — the earlier rewirings are read from the
repository's history — and prints, as means over the graphs: how far a channel's out- and in-strength lie from
the data's (median over the channels), the correlation of the in-strengths with the data's, how many of the
tenth of the channels with the highest out-strength are the same, and the Gini index of the weights.

    python validation/random_graphs_keep.py --like-export NAME          # under a minute

Read on a real corpus of 395 channels. On the whole network (7,799 ties, Gini index of the weights 0.77) the
present graphs keep the out-strengths and the weights exactly and leave the in-strengths 67% off at the median,
at r = 0.74 with the data's; the refit brought both strengths back and took the Gini index to 0.83. On the
robustness backbone (1,162 ties, Gini 0.51) the refit left the out-strengths 7% off at the median, kept 70% of
the tenth of the channels with the highest out-strength, and took the Gini index to 0.70.

The figures are those of the network the script is run on. It builds the network as an analysis would (reading
the database), reads an earlier module from the repository's history, and writes nothing.
"""

from __future__ import annotations

import argparse
import statistics

import _setup

#: The commits that stopped the refit, in the whole-network baselines and in the robustness null: the earlier
#: rewiring is read as it was just before each.
BEFORE = {"The whole network": "6b615214^", "The robustness backbone": "3a0304a8^"}


def gini(values) -> float:
    """Gini index of positive values."""
    ordered = sorted(values)
    n = len(ordered)
    total = sum(ordered)
    return sum((2 * rank - n - 1) * value for rank, value in enumerate(ordered, start=1)) / (n * total)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--like-export", required=True, help="build the network with the options of exports/NAME")
    parser.add_argument("--graphs", type=int, default=20, help="random graphs of each kind (default 20)")
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    _setup.project()
    from network import calibration, graph_builder
    from network.management.commands import calibrate
    from network.robustness.null_model import rewire_profile_preserving

    import numpy as np

    command = calibrate.Command()
    options = vars(command.create_parser("manage.py", "calibrate").parse_args(["--like-export", args.like_export]))
    opts = command._analysis_options(command._graph_options(options))
    graph, *_ = graph_builder.build_graph(start_date=opts.start_date, end_date=opts.end_date, **opts.graph_arguments())
    built = calibration.Graphs.build(
        graph, robustness_alpha=opts.robustness_alpha, single_ties=opts.backbone_single_ties
    )

    def strengths(network) -> tuple[dict, dict]:
        out = dict.fromkeys(network, 0.0)
        into = dict.fromkeys(network, 0.0)
        for u, v, weight in network.edges(data="weight"):
            if u != v:
                out[u] += weight
                into[v] += weight
        return out, into

    for name, network in (("The whole network", built.full), ("The robustness backbone", built.backbone)):
        then = _setup.earlier(BEFORE[name], "network/robustness/null_model.py")
        out, into = strengths(network)
        nodes = list(network)
        tenth = max(1, len(nodes) // 10)
        first = set(sorted(nodes, key=lambda node: (-out[node], node))[:tenth])
        weights = [weight for u, v, weight in network.edges(data="weight") if u != v]
        print(
            f"\n{name}: {network.number_of_nodes()} channels, {network.number_of_edges()} ties; Gini index of the "
            f"weights {gini(weights):.2f}"
        )
        print(
            f"{'':38}{'out-strength off':>18}{'in-strength off':>18}{'in-strength r':>16}{'top tenth kept':>17}"
            f"{'Gini':>8}"
        )
        for label, rewire in (
            ("weights handed back (now)", lambda g, rng: rewire_profile_preserving(g, rng=rng, reciprocity=False)),
            (
                "weights refitted (earlier releases)",
                lambda g, rng, then=then: then.rewire_strength_preserving(g, rng=rng),
            ),
        ):
            off_out, off_in, follow, kept, unequal = [], [], [], [], []
            for index in range(args.graphs):
                random_graph = rewire(network, np.random.default_rng([args.seed, index]))
                drawn_out, drawn_in = strengths(random_graph)
                off_out.append(statistics.median(abs(drawn_out[n] - out[n]) / out[n] for n in nodes if out[n] > 0))
                off_in.append(statistics.median(abs(drawn_in[n] - into[n]) / into[n] for n in nodes if into[n] > 0))
                follow.append(float(np.corrcoef([into[n] for n in nodes], [drawn_in[n] for n in nodes])[0, 1]))
                kept.append(len(first & set(sorted(nodes, key=lambda node: (-drawn_out[node], node))[:tenth])) / tenth)
                unequal.append(gini([w for u, v, w in random_graph.edges(data="weight") if u != v]))
            print(
                f"{label:38}{statistics.fmean(off_out):>18.0%}{statistics.fmean(off_in):>18.0%}"
                f"{statistics.fmean(follow):>16.2f}{statistics.fmean(kept):>17.0%}{statistics.fmean(unequal):>8.2f}"
            )


if __name__ == "__main__":
    main()
