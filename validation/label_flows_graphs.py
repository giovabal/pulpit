#!/usr/bin/env python3
"""The random graphs behind the label flows, on the project's own network and labels: the spread's formula
against the graphs, the fit that was set aside, and whether the graphs of the second reading have settled.

Backs docs/whole-network-statistics.md § Citation flows between labels: *The test* (how close the formula of
the spread stands to the spread measured across the random graphs), *Among the ties that leave a label* (the
rescaled table that was tried in place of the graphs) and *How the random graphs of the second reading are
drawn* (the attempts they take to settle).

For every partition label group with two labels or more:

* **the spread.** A flow's z divides by a formula, so that it can be computed again under every shuffled
  labelling (``label_mixing._FlowDeviation``). The random graphs of the first reading are drawn here as the
  analysis draws them, and the standard deviation of every tested flow across them is set beside the formula.
* **the fit.** The expected ties of the second reading are a mean over graphs that hold the ties inside each
  label where they are (``label_mixing._leaving_reference``). Rescaling the first reading's expected flows until
  every label sends and receives outside itself what it does (iterative proportional fitting) is cheaper: the
  script says how far it stands from the graphs' mean, in spreads, on the ten largest flows.
* **settling.** The same graphs drawn with twenty times the attempts: how far the expected ties of a flow move,
  in spreads, at the median over the flows between two labels.

    python validation/label_flows_graphs.py --like-export NAME          # a quarter of an hour on 3 processors

Read on a real corpus of 395 channels and 7,799 ties, label groups of 37, 7 and 4 labels. The formula stood
within 8% of the measured spread for 81%, 90% and 50% of the tested flows (207, 20 and 16 of them), nine in ten
within 11%, 8% and 18%, at a median of 1.00, 0.97 and 0.97 of it. With 1,000 attempts per tie the expected ties
of a flow among the ties that leave a label moved by 0.10, 0.21 and 0.17 spreads at the median. The rescaled
table stood up to 4.5, 2.1 and 5.7 spreads from the graphs' mean on the ten largest flows.

The figures are those of the network and the labels the script is run on. It builds the network as an analysis
would (reading the database) and writes nothing.
"""

from __future__ import annotations

import argparse
import multiprocessing
import os
import statistics

import _setup

#: The formula counts as close to the measured spread within this share of it.
CLOSE = 0.08
#: The flows the fit is read on: the largest by expected ties among the ties that leave a label.
LARGEST = 10
#: Attempts per tie of the graphs the usual ones are compared with (the usual: ``RECIPROCAL_SWAPS_PER_EDGE``).
LONG = 1000

#: What every worker reads, set before the pool is made (the workers are forked).
_STATE: dict = {}


def one_group(group_id: int) -> dict:
    from network import label_mixing
    from network.robustness.null_model import rewire_profile_preserving

    import networkx as nx
    import numpy as np

    graphs, seed = _STATE["graphs"], _STATE["seed"]
    ties = label_mixing._labelled_ties(_STATE["cited"], _STATE["labels"][group_id], _STATE["names"])
    nodes, label_ids, labels, src, dst, cites = ties[:6]
    n_nodes, n_labels, n_ties = len(nodes), len(label_ids), len(src)
    cells = n_labels * n_labels
    sizes = np.bincount(labels, minlength=n_labels)
    observed = np.bincount(labels[src] * n_labels + labels[dst], minlength=cells).reshape(n_labels, n_labels)
    tested = label_mixing._tested_flows(n_ties, sizes)
    between = ~np.eye(n_labels, dtype=bool)

    # The first reading's graphs, drawn as label_mixing._flow_reference draws them, each one's flows kept.
    base = nx.DiGraph()
    base.add_nodes_from(range(n_nodes))
    base.add_weighted_edges_from(zip(src.tolist(), dst.tolist(), cites.tolist(), strict=True))
    frequency = np.zeros((n_nodes, n_nodes))
    counts = np.zeros((graphs, cells))
    rng = np.random.default_rng([seed, 0, graphs])
    for k in range(graphs):
        rewired = rewire_profile_preserving(base, rng=rng)
        tails, heads = (np.fromiter(side, dtype=np.int64) for side in zip(*rewired.edges(), strict=True))
        frequency[tails, heads] += 1.0
        counts[k] = np.bincount(labels[tails] * n_labels + labels[heads], minlength=cells)
    frequency /= graphs
    reference = label_mixing._FlowReference(
        ties=frequency, spread=frequency * (1.0 - frequency), citations=np.zeros_like(frequency), graphs=graphs
    )
    deviation = label_mixing._FlowDeviation(reference, sizes, n_ties)
    expected, pair_variance = deviation._sums(deviation.stack, labels)
    sent = observed.sum(axis=1, keepdims=True) / n_ties
    received = observed.sum(axis=0, keepdims=True) / n_ties
    formula = np.sqrt(pair_variance * (1.0 - sent) * (1.0 - received))
    measured = counts.std(axis=0, ddof=1).reshape(n_labels, n_labels)
    read = tested & (measured > 0)
    ratio = formula[read] / measured[read]

    # The second reading: the graphs' mean and spread, at the usual attempts and at many more.
    usual, spread = label_mixing._leaving_reference(n_nodes, src, dst, cites, labels, graphs, seed)
    kept = label_mixing.rewire_profile_preserving
    label_mixing.rewire_profile_preserving = lambda network, **arguments: kept(
        network, n_swaps=LONG * network.number_of_edges(), **arguments
    )
    try:
        long, _spread = label_mixing._leaving_reference(
            n_nodes, src, dst, cites, labels, _STATE["long_graphs"], seed + 1
        )
    finally:
        label_mixing.rewire_profile_preserving = kept
    moves = between & (spread > 1e-6)
    moved = np.abs(usual - long)[moves] / spread[moves]

    # The fit: the first reading's expected flows between labels, rescaled to what each label sends and
    # receives outside itself.
    fitted = np.where(between, expected, 0.0)
    rows = np.where(between, observed, 0).sum(axis=1).astype(float)
    columns = np.where(between, observed, 0).sum(axis=0).astype(float)
    for _ in range(500):
        fitted *= (rows / np.maximum(fitted.sum(axis=1), 1e-12))[:, None]
        fitted *= (columns / np.maximum(fitted.sum(axis=0), 1e-12))[None, :]
    order = np.argsort(-np.where(moves, usual, -1.0), axis=None)[:LARGEST]
    off = [abs(fitted.flat[cell] - usual.flat[cell]) / spread.flat[cell] for cell in order if moves.flat[cell]]
    return {
        "labels": n_labels,
        "channels": n_nodes,
        "ties": n_ties,
        "tested": int(read.sum()),
        "close": float((np.abs(ratio - 1.0) <= CLOSE).mean()) if len(ratio) else None,
        "ninth": float(np.quantile(np.abs(ratio - 1.0), 0.9)) if len(ratio) else None,
        "median_ratio": float(np.median(ratio)) if len(ratio) else None,
        "moved": statistics.median(moved.tolist()) if len(moved) else None,
        "flows_moving": int(moves.sum()),
        "fit_off": (max(off), statistics.median(off)) if off else None,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--like-export", required=True, help="build the network with the options of exports/NAME")
    parser.add_argument("--graphs", type=int, default=None, help="random graphs (default: the analysis')")
    parser.add_argument("--long-graphs", type=int, default=50, help="graphs drawn with many more attempts")
    parser.add_argument("--jobs", type=int, default=max(1, min(3, (os.cpu_count() or 2) // 2)), help="worker processes")
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    _setup.project()
    from django.db import connections

    from network import calibration, graph_builder, label_mixing
    from network.management.commands import calibrate
    from network.robustness import null_model

    command = calibrate.Command()
    options = vars(command.create_parser("manage.py", "calibrate").parse_args(["--like-export", args.like_export]))
    opts = command._analysis_options(command._graph_options(options))
    graph, *_ = graph_builder.build_graph(start_date=opts.start_date, end_date=opts.end_date, **opts.graph_arguments())
    cited = calibration.Graphs.build(graph).citations
    for _u, _v, data in cited.edges(data=True):
        data["weight_forwards"] = data["weight"]
    per_group, names = label_mixing._labels_by_group(cited)
    connections.close_all()
    groups = [group for group, held in per_group.items() if len(set(held.values())) >= 2]
    graphs = args.graphs or label_mixing.FLOW_REFERENCE_GRAPHS
    _STATE.update(
        cited=cited, labels=per_group, names=names, graphs=graphs, long_graphs=args.long_graphs, seed=args.seed
    )
    with multiprocessing.get_context("fork").Pool(min(args.jobs, len(groups))) as pool:
        read = pool.map(one_group, groups, chunksize=1)

    print(
        f"{graph.number_of_nodes()} channels, {graph.number_of_edges()} ties; {graphs} random graphs for each reading, "
        f"{args.long_graphs} drawn with {LONG} attempts per tie in place of {null_model.RECIPROCAL_SWAPS_PER_EDGE}"
    )
    for found in sorted(read, key=lambda entry: -entry["labels"]):
        print(
            f"\nLabel group of {found['labels']} labels ({found['channels']} channels, {found['ties']} ties between them)"
        )
        if found["close"] is not None:
            print(
                f"  the spread's formula stands within {CLOSE:.0%} of the spread measured across the graphs for "
                f"{found['close']:.0%} of the {found['tested']} tested flows (nine in ten within {found['ninth']:.0%}; "
                f"formula over measured, median {found['median_ratio']:.2f})"
            )
        if found["moved"] is not None:
            print(
                f"  among the ties that leave a label: with {LONG} attempts per tie the expected ties of a flow move "
                f"by {found['moved']:.2f} spreads at the median ({found['flows_moving']} flows between two labels)"
            )
        if found["fit_off"] is not None:
            print(
                f"  the rescaled table stands up to {found['fit_off'][0]:.1f} spreads from the graphs' mean on the "
                f"{LARGEST} largest flows (median {found['fit_off'][1]:.1f})"
            )


if __name__ == "__main__":
    main()
