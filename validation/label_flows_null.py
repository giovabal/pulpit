#!/usr/bin/env python3
"""How often the label-flow tests flag a flow where no flow should be, on the project's own network and labels.

Backs docs/whole-network-statistics.md § Citation flows between labels: the two calibration tables (the test,
and the second reading *among the ties that leave a label*), the sentence on the E-I index and assortativity
on graphs made by the degrees alone, and the figures of the corpus' own flows under the two readings.

A flow between two labels is set against the ties its channels' degrees give (random graphs), and judged by
label permutation (``network.label_mixing``). Whether a flagged flow means something is read on graphs where
no flow should be flagged, built from the network three ways:

* **labels shuffled**: the graph as it is, every group's labels dealt again at random over its channels;
* **ties by the degrees alone**: the graph rewired, every channel keeping the ties it sends and receives, as
  many of them mutual, the labels as they are;
* **labels keep to themselves**: the same rewiring with every tie held to its status under one label group,
  inside a label or between two, so that each label keeps as many ties inside as in the data and the ties that
  leave it go by the degrees alone.

Each graph is read as an analysis reads the network (``compute_label_mixing``, its own numbers of random graphs
and permutations), and a group counts as flagged when one of its tested flows has q < 0.05. Read beside it, on
the same graphs and the same tested flows, two tests Pulpit does not use: the z read on a normal curve, and the
flow's count compared with its counts under shuffled labels (what earlier versions did). The target is 5%.

    python validation/label_flows_null.py --like-export NAME                 # two and a half hours on 22 processors
    python validation/label_flows_null.py --like-export NAME --graphs 20     # a first look
    python validation/label_flows_null.py --like-export NAME --graphs 0      # the network's own flows alone

A graph takes two to nine minutes of one processor at the analysis' own numbers (the graphs made by the degrees
alone the longest: more ties leave their label, and those are the ties the second reading redraws).

Read on a real corpus of 395 channels and 7,799 ties, label groups of 37, 7 and 4 labels, 100 graphs of each kind.
The test as it is flagged a flow in 3%, 3% and 2% of the graphs with shuffled labels and in 8%, 7% and 1% of the
graphs made by the degrees alone; the second reading in 5%, 3%, 4% and 4%, 5%, 3%, and in 8%, 3%, 8% of the
graphs whose labels keep to themselves. The z on a normal curve: 29%, 4%, 7% and 36%, 11%, 3%. The counts against
label permutation: 2%, 2%, 6% under shuffled labels, 99%, 100% and 0% on the graphs made by the degrees alone. On
those graphs the E-I index stood −1.1, +1.3 and +1.6 standard deviations from its permutation expectation on
average and was flagged in none, the assortativity in 11%, 6% and 28%, the ties inside labels in 5%, 4%, 4%.
On six more graphs of each kind the flows between two labels alone were flagged as often as all the tested flows,
and in every graph whose labels keep to themselves.

``calibrate --checks flows`` runs the second and third kinds of graph on the test as it is, with a verdict; this
script adds the shuffled labels and the two tests set aside, which is how the documentation quotes them. It also
prints what the network's own flows read under the two readings. The figures are those of the network and the
labels the script is run on. It builds the network as an analysis would (reading the database) and writes
nothing.
"""

from __future__ import annotations

import argparse
import multiprocessing
import os
import statistics

import _setup

#: The kinds of graph, in the order of the documentation's columns.
CASES = ("shuffled", "degrees", "keeps")
CASE_LABELS = {
    "shuffled": "Labels shuffled",
    "degrees": "Ties by the degrees alone",
    "keeps": "Labels keep to themselves",
}
#: The tests read on each graph.
READINGS = (
    ("counts", "Counts against label permutation (not used)"),
    ("normal", "z against the random graphs, on a normal curve (not used)"),
    ("first", "z against the random graphs, by label permutation"),
    ("between", "… the same, the flows between two labels alone"),
    ("leaving", "Among the ties that leave a label"),
)
LEVEL = 0.05

#: What every worker reads, set before the pool is made (the workers are forked).
_STATE: dict = {}


def _flagged(values) -> bool | None:
    """Whether one of the q-values is under the level; ``None`` when there is none."""
    kept = [value for value in values if value is not None and value == value]
    return (min(kept) < LEVEL) if kept else None


def _cells(matrix) -> list:
    return [value for row in matrix or [] for value in row]


def other_tests(graph, group_id: int, rng, permutations: int) -> dict[str, bool | None]:
    """The two tests set aside, on the flows the analysis tests: each flow's count against its counts under
    shuffled labels (two-sided, add-one), Benjamini–Hochberg over the tested flows."""
    from network import label_mixing
    from network.robustness.null_model import bh_adjust

    import numpy as np

    per_group, names = label_mixing._labels_by_group(graph)
    ties = label_mixing._labelled_ties(graph, per_group[group_id], names)
    if ties is None:
        return {"counts": None}
    n_labels = len(ties.label_ids)
    sizes = np.bincount(ties.labels, minlength=n_labels)
    tested = label_mixing._tested_flows(len(ties.src), sizes).ravel()
    cells = n_labels * n_labels
    observed = np.bincount(ties.labels[ties.src] * n_labels + ties.labels[ties.dst], minlength=cells)
    above = np.zeros(cells, dtype=np.int64)
    below = np.zeros(cells, dtype=np.int64)
    for _ in range(permutations):
        shuffled = rng.permutation(ties.labels)
        counts = np.bincount(shuffled[ties.src] * n_labels + shuffled[ties.dst], minlength=cells)
        above += counts >= observed
        below += counts <= observed
    p = np.minimum(1.0, 2 * (1 + np.minimum(above, below)) / (permutations + 1))
    family = [float(value) for value in p[tested]]
    return {"counts": _flagged(bh_adjust(family)) if family else None}


def read_group(group: dict, graph, rng, permutations: int) -> dict:
    """What one label group's payload says of one graph, under every test."""
    from network.robustness.null_model import bh_adjust

    from scipy.stats import norm

    flows = group["flows"]
    z = [value for value in _cells(flows["z"]) if value is not None]
    normal = bh_adjust([float(2 * norm.sf(abs(value))) for value in z]) if z else []
    inside = group.get("ties_inside_p")
    ei, r = group["ei_index"], group["assortativity"]["ties"]
    return {
        "group_id": group["group_id"],
        "labels": len(group["labels"]),
        "first": _flagged(_cells(flows["q"])),
        "between": _flagged([q for i, row in enumerate(flows["q"]) for j, q in enumerate(row) if i != j]),
        "leaving": _flagged(_cells(flows["q_leaving"])),
        "normal": _flagged(normal),
        "inside": None if inside is None else inside < LEVEL,
        "ei": None if ei["p"] is None else ei["p"] < LEVEL,
        "ei_z": ei["z"],
        "assortativity": None if r["p"] is None else r["p"] < LEVEL,
        **other_tests(graph, group["group_id"], rng, permutations),
    }


def one_graph(task: tuple[str, int | None, int]) -> tuple[str, list[dict]]:
    """One graph without label structure, read under every test: ``(case, [a reading per label group])``."""
    from network import calibration, label_mixing
    from network.robustness import null_model
    from network.robustness.null_model import rewire_profile_preserving

    import numpy as np

    case, group_id, index = task
    cited = _STATE["cited"]
    rng = np.random.default_rng([_STATE["seed"], CASES.index(case), group_id or 0, index])
    if case == "shuffled":
        graph = cited.copy()
        for group in _STATE["groups"]:
            holders = [node for node, attrs in graph.nodes(data=True) if group in attrs["data"]["group_partitions"]]
            labels = [graph.nodes[node]["data"]["group_partitions"][group] for node in holders]
            order = rng.permutation(len(holders))
            for node, position in zip(holders, order.tolist(), strict=True):
                partitions = dict(graph.nodes[node]["data"]["group_partitions"])
                partitions[group] = labels[position]
                graph.nodes[node]["data"] = {"group_partitions": partitions}
    else:
        kept = None
        if case == "keeps":
            kept = {
                node: attrs["data"]["group_partitions"][group_id][0]
                for node, attrs in cited.nodes(data=True)
                if group_id in attrs["data"]["group_partitions"] and node not in _STATE["dead"]
            }
        swaps = calibration.KIND_SWAP_FACTOR * null_model.RECIPROCAL_SWAPS_PER_EDGE * cited.number_of_edges()
        graph = rewire_profile_preserving(cited, rng=rng, groups=kept, n_swaps=swaps)
    for _u, _v, data in graph.edges(data=True):
        data["weight_forwards"] = data["weight"]
    payload = label_mixing.compute_label_mixing(
        graph,
        permutations=_STATE["permutations"],
        reference_graphs=_STATE["reference_graphs"],
        seed=int(rng.integers(0, 2**31)),
        only_group=group_id,
    )
    return case, [read_group(group, graph, rng, _STATE["permutations"]) for group in payload["groups"]]


def the_network(payload: dict) -> None:
    """What the network's own flows read: against the labels' sizes and against the degrees, and under the two
    readings of a flow between two labels."""
    print("\nThe network's own flows between two labels (low = under the expected ties):")
    for group in payload["groups"]:
        flows = group["flows"]
        size = len(group["labels"])
        channels = [row["channels"] for row in group["rows"]]
        per_pair = group["ties"] / (group["channels"] * (group["channels"] - 1))
        first = second = first_low = second_low = tested = sides = 0
        turned: list[tuple[int, float, float]] = []
        sought: tuple[float, float, int] | None = None
        observed = expected = 0.0
        for i in range(size):
            for j in range(size):
                if i == j or not flows["expected_ties"][i][j]:
                    continue
                ties, by_degrees = flows["ties"][i][j], flows["expected_ties"][i][j]
                observed += ties
                expected += by_degrees
                q, q_leaving = flows["q"][i][j], flows["q_leaving"][i][j]
                if q is None:
                    continue
                tested += 1
                by_size = per_pair * channels[i] * channels[j]
                sides += (ties - by_size) * (ties - by_degrees) < 0
                if 0.95 <= ties / by_degrees <= 1.05 and (sought is None or ties / by_size > sought[0]):
                    sought = (ties / by_size, ties / by_degrees, channels[j])
                low = flows["z"][i][j] < 0
                first += q < LEVEL
                first_low += q < LEVEL and low
                if q_leaving is not None and q_leaving < LEVEL:
                    low_leaving = flows["z_leaving"][i][j] < 0
                    second += 1
                    second_low += low_leaving
                    if q < LEVEL and low != low_leaving:
                        turned.append((ties, by_degrees, flows["expected_leaving"][i][j]))
        print(
            f"  {size} labels, {group['channels']} channels, {group['ties']} ties: {group['ties_inside']} inside a label "
            f"({group['ties_inside'] / group['ties']:.0%}) where the degrees give {group['ties_inside_expected']:.0f} "
            f"({group['ties_inside_expected'] / group['ties']:.0%}); the flows between labels at "
            f"{observed / expected:.2f} of their expected ties taken together"
        )
        print(
            f"      {tested} flows between two labels tested, {sides} of them on opposite sides of what the labels' "
            f"sizes give and of what the degrees give"
        )
        if sought:
            print(
                f"      the flow nearest its degrees' expectation and furthest above its sizes': {sought[0]:.1f} times "
                f"what the sizes give, {sought[1]:.2f} times what the degrees give (into a label of {sought[2]} channels)"
            )
        print(
            f"      flagged against the degrees {first} ({first_low} low), among the ties that leave a label {second} "
            f"({second_low} low); flagged by both on opposite sides {len(turned)}"
            + "".join(
                f"; {ties} ties, {by:.0f} by the degrees, {left:.0f} among the ties that leave"
                for ties, by, left in turned
            )
        )
        a, b = sorted(range(size), key=lambda position: -channels[position])[:2]
        for i, j in ((a, b), (b, a)):
            if flows["expected_leaving"][i][j] is not None:
                print(
                    f"      between the two largest labels ({channels[i]} → {channels[j]} channels): "
                    f"{flows['ties'][i][j]} ties, {flows['expected_ties'][i][j]:.0f} by the degrees, "
                    f"{flows['expected_leaving'][i][j]:.0f} among the ties that leave"
                )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--like-export", required=True, help="build the network with the options of exports/NAME")
    parser.add_argument("--graphs", type=int, default=100, help="graphs of each kind, per label group (default 100)")
    parser.add_argument("--permutations", type=int, default=None, help="label permutations (default: the analysis')")
    parser.add_argument("--reference-graphs", type=int, default=None, help="random graphs (default: the analysis')")
    parser.add_argument("--jobs", type=int, default=max(1, (os.cpu_count() or 2) // 2), help="worker processes")
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    _setup.project()
    from django.db import connections

    from network import calibration, graph_builder, label_mixing
    from network.management.commands import calibrate

    command = calibrate.Command()
    options = vars(command.create_parser("manage.py", "calibrate").parse_args(["--like-export", args.like_export]))
    opts = command._analysis_options(command._graph_options(options))
    graph, *_ = graph_builder.build_graph(start_date=opts.start_date, end_date=opts.end_date, **opts.graph_arguments())
    graphs = calibration.Graphs.build(graph)
    cited = graphs.citations
    groups = calibration._label_groups(cited, graphs.dead)
    permutations = args.permutations or label_mixing.LABEL_PERMUTATIONS
    reference_graphs = args.reference_graphs or label_mixing.FLOW_REFERENCE_GRAPHS
    print(
        f"{graph.number_of_nodes()} channels, {graph.number_of_edges()} ties, {len(groups)} label groups; "
        f"{permutations} label permutations, {reference_graphs} random graphs"
    )
    own = cited.copy()
    for _u, _v, data in own.edges(data=True):
        data["weight_forwards"] = data["weight"]
    the_network(label_mixing.compute_label_mixing(own, permutations=permutations, reference_graphs=reference_graphs))

    if not args.graphs:
        return
    _STATE.update(
        cited=cited,
        dead=graphs.dead,
        groups=groups,
        seed=args.seed,
        permutations=permutations,
        reference_graphs=reference_graphs,
    )
    connections.close_all()
    tasks: list[tuple[str, int | None, int]] = []
    for index in range(args.graphs):
        tasks.append(("shuffled", None, index))
        tasks.append(("degrees", None, index))
        tasks.extend(("keeps", group, index) for group in groups)
    # read[case][group id][reading] = one value per graph
    read: dict[str, dict[int, dict[str, list]]] = {case: {} for case in CASES}
    sizes: dict[int, int] = {}
    with multiprocessing.get_context("fork").Pool(args.jobs) as pool:
        for case, readings in pool.imap_unordered(one_graph, tasks):
            for reading in readings:
                sizes[reading["group_id"]] = reading["labels"]
                cell = read[case].setdefault(reading["group_id"], {})
                for key, value in reading.items():
                    if key not in ("group_id", "labels") and value is not None:
                        cell.setdefault(key, []).append(value)

    order = sorted(sizes, key=lambda group: -sizes[group])

    def shares(case: str, key: str) -> str:
        cells = []
        for group in order:
            values = read[case].get(group, {}).get(key)
            cells.append(f"{100 * sum(values) / len(values):.1f}%" if values else "—")
        return ", ".join(cells)

    print(
        f"\nShare of graphs with a flow flagged (q < {LEVEL}), {args.graphs} graphs of each kind; label groups of "
        f"{', '.join(str(sizes[group]) for group in order)} labels"
    )
    print(f"{'':62}" + "".join(f"{CASE_LABELS[case]:>30}" for case in CASES))
    for key, label in READINGS:
        print(f"{label:62}" + "".join(f"{shares(case, key):>30}" for case in CASES))
    print("\nThe same graphs, the diagonal and the two indices of labels unrelated to ties (share flagged, p < 0.05):")
    for key, label in (
        ("inside", "Ties inside labels, against the degrees"),
        ("ei", "E-I index, label permutation"),
        ("assortativity", "Assortativity of the ties, label permutation"),
    ):
        print(f"{label:62}" + "".join(f"{shares(case, key):>30}" for case in CASES))
    means = []
    for group in order:
        values = read["degrees"].get(group, {}).get("ei_z")
        means.append(f"{statistics.fmean(values):+.1f}" if values else "—")
    print(f"Mean z of the E-I index on the graphs made by the degrees alone: {', '.join(means)}")


if __name__ == "__main__":
    main()
