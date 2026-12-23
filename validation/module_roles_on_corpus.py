#!/usr/bin/env python3
"""What a within-module role rests on, on the project's own network: the roles of the data beside those of
graphs without groups, and what moves a name.

Backs docs/network-measures.md § Within-module role: *What a role rests on* (the channels next to a
threshold), the table of *What the names are worth* and the list under it, *Under a label group, read the
inside share*, and the sentence of the caveats on the weighted participation coefficient.

The role is a bin on two figures, the within-module z and the participation coefficient, read against a
partition (``measures._centrality._standings``, the one place they are computed). The script reads them under
directed Leiden, the partition an analysis reports (the best of its seeded fits), and prints:

* the roles of the data, how many channels lie within 0.05 of a participation threshold, how many roles are
  firm, how the roles move over the fits, and how far z follows the number of neighbours;
* the same roles on ``--graphs`` **group-less graphs**: the network rewired with every channel's degrees and
  its reciprocated ties (the random graphs of the modularity test), communities detected again on each;
* what a single citation carries: the ties resting on one, and the roles that change without them (the
  partition left as it is);
* what the **weighted** participation coefficient would name, had it driven the role as in earlier releases;
* under every **label group**: how the coefficient follows the size of a channel's label, what the channels of
  the small labels are called, how many channels read *peripheral* in the data and on the rewired graphs with
  the labels left where they are, and what the inside share's test says on both.

    python validation/module_roles_on_corpus.py --like-export NAME          # some minutes on 12 processors

Read on a real corpus of 395 channels and 7,799 ties, 384 channels with a role under directed Leiden (13
communities): 37 ultra-peripheral, 199 peripheral, 116 connectors, 26 kinless and 6 hubs, where 100 group-less
graphs gave 13 (10–15), 20 (15–30), 51 (38–74), 287 (264–301) and 13 (8–17). 161 channels lay within 0.05 of a
threshold, 274 roles were firm, the connectors numbered 89 to 175 over the hundred fits, z followed the number
of neighbours at 0.84. 43% of the ties rested on a single citation and 132 roles changed without them; 159
would change under the weighted coefficient. Under a label group of 37 labels whose largest held 49% of the
channels the coefficient followed the label's size at −0.64, 188 channels read peripheral against 84 (68–101)
on the rewired graphs, and the inside share stood above its expected value for 229 channels, 70 of them named
connector or kinless, against two at most on a rewired graph; 256 channels had the role they have under directed
Leiden (189 under a group of 4 labels).

The figures are those of the network and the labels the script is run on. It builds the network as an analysis
would (reading the database) and writes nothing.
"""

from __future__ import annotations

import argparse
import multiprocessing
import os
import statistics
from collections import Counter

import _setup

#: A channel is next to a threshold when its participation coefficient lies this close to one.
NEAR = 0.05
#: A label is small under this many channels: the within-module z cannot reach the hub threshold there.
SMALL_LABEL = 8
#: The rows of the table: the four roles of the channels that are no hubs, and the hubs together.
ROWS = ("Ultra-peripheral", "Peripheral", "Connector", "Kinless", "Hubs, all kinds")

#: What every worker reads, set before the pool is made (the workers are forked).
_STATE: dict = {}


def row_of(role: str) -> str:
    return "Hubs, all kinds" if role.endswith("hub") else role


def best_partition(graph, runs: int) -> tuple[dict, list[dict]]:
    """Directed Leiden as an analysis reports it: ``(the best of its fits, the other fits)``, each fit a map of
    the channels with a tie to their community."""
    from network import community

    node_ids, _index = community._node_id_index(graph)
    fits, tied = community.seeded_fits(
        graph, "leiden_directed", range(community.LEIDEN_SEED, community.LEIDEN_SEED + runs)
    )
    best = max(range(len(fits)), key=lambda i: (fits[i][0], -i))
    maps = [{node_ids[position]: labels[position] for position in tied} for _quality, labels in fits]
    return maps[best], [found for i, found in enumerate(maps) if i != best]


def group_less(index: int) -> dict:
    """One rewired graph: the roles under communities detected again on it, and under each label group left
    where it is the channels read *peripheral* and those the inside share's test singles out."""
    from network import community
    from network.measures import _centrality as roles
    from network.robustness.null_model import rewire_profile_preserving

    import numpy as np

    rng = np.random.default_rng([_STATE["seed"], 7, index])
    graph = rewire_profile_preserving(_STATE["light"], rng=rng, reciprocity=True)
    neighbours = roles._neighbour_map(graph)
    partition, _others = best_partition(graph, community.LEIDEN_RUNS)
    found = roles._standings(neighbours, partition, _STATE["dead"])
    tally = Counter(row_of(role) for role in found.roles.values() if role)
    by_group = {}
    for group, labels in _STATE["labels"].items():
        standing = roles._standings(neighbours, labels, _STATE["dead"])
        _expected, q = roles._inside_share_test(labels, standing)
        by_group[group] = (
            sum(1 for role in standing.roles.values() if role == "Peripheral"),
            sum(1 for value in q.values() if value < roles.INSIDE_SHARE_ALPHA),
        )
    return {"roles": tally, "groups": by_group}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--like-export", required=True, help="build the network with the options of exports/NAME")
    parser.add_argument("--graphs", type=int, default=100, help="group-less graphs (default 100)")
    parser.add_argument("--jobs", type=int, default=max(1, (os.cpu_count() or 2) // 2), help="worker processes")
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    _setup.project()
    from django.db import connections

    from network import calibration, community, graph_builder, label_mixing
    from network.management.commands import calibrate
    from network.measures import _base, _centrality as roles
    from network.utils import citation_count, dead_leaf_ids

    from scipy.stats import spearmanr

    command = calibrate.Command()
    options = vars(command.create_parser("manage.py", "calibrate").parse_args(["--like-export", args.like_export]))
    opts = command._analysis_options(command._graph_options(options))
    graph, *_ = graph_builder.build_graph(start_date=opts.start_date, end_date=opts.end_date, **opts.graph_arguments())
    dead = dead_leaf_ids(graph)
    per_group, _names = label_mixing._labels_by_group(graph)
    connections.close_all()
    neighbours = roles._neighbour_map(graph)

    # ── the roles of the data, under directed Leiden ──
    partition, others = best_partition(graph, community.LEIDEN_RUNS)
    standing = roles._standings(neighbours, partition, dead)
    named = {node: role for node, role in standing.roles.items() if role}
    data = Counter(row_of(role) for role in named.values())
    print(
        f"{graph.number_of_nodes()} channels, {graph.number_of_edges()} ties; {len(named)} channels with a role "
        f"under directed Leiden ({len(set(partition.values()))} communities)"
    )

    def near_a_threshold(node) -> bool:
        hub = standing.z[node] >= roles.GA_Z_HUB
        thresholds = (
            (roles.GA_P_PROVINCIAL_HUB, roles.GA_P_CONNECTOR_HUB)
            if hub
            else (roles.GA_P_ULTRA_PERIPHERAL, roles.GA_P_PERIPHERAL, roles.GA_P_CONNECTOR)
        )
        value = round(standing.participation[node], roles.MODULE_ROLE_DECIMALS)
        return min(abs(value - threshold) for threshold in thresholds) <= NEAR

    near = sum(1 for node in named if near_a_threshold(node))
    stability = roles._role_stability(neighbours, partition, standing.roles, others, dead)
    one_less = roles._roles_one_neighbour_less(neighbours, partition, standing)
    firm = sum(
        1 for node in named if one_less.get(node) == 1.0 and stability.get(node, 0.0) >= roles.ROLE_FIRM_STABILITY
    )
    z_follows = spearmanr([standing.z[n] for n in named], [len(neighbours[n]) for n in named]).statistic
    print(
        f"  within {NEAR} of a participation threshold: {near} ({near / len(named):.0%}); firm roles: {firm}; rank "
        f"correlation of z with the number of neighbours: {z_follows:.2f}"
    )
    across = [roles._standings(neighbours, {**partition, **fit}, dead) for fit in [partition, *others]]
    connectors = [sum(1 for role in found.roles.values() if role == "Connector") for found in across]
    spread_z = statistics.median(statistics.pstdev(found.z[n] for found in across) for n in named)
    spread_p = statistics.median(statistics.pstdev(found.participation[n] or 0.0 for found in across) for n in named)
    print(
        f"  over the {len(across)} fits: {min(connectors)} to {max(connectors)} connectors; a channel's z varies by "
        f"{spread_z:.2f} and its participation by {spread_p:.2f} (median standard deviations)"
    )

    # ── one citation, and the weighted coefficient ──
    ties = [(u, v) for u, v, tie in graph.edges(data=True) if u != v]
    single = [(u, v) for u, v in ties if citation_count(graph.edges[u, v]) == 1]
    thinner = graph.copy()
    thinner.remove_edges_from(single)
    without = roles._standings(roles._neighbour_map(thinner), partition, dead)
    changed = sum(1 for node, role in named.items() if without.roles.get(node) != role)
    print(
        f"  ties resting on a single citation: {len(single)} of {len(ties)} ({len(single) / len(ties):.0%}); without "
        f"them {changed} of the {len(named)} roles change (the partition left as it is)"
    )
    weighted = _base.compute_neighbour_community_participation(graph, partition, weight=_base.PARTICIPATION_WEIGHT)
    renamed = sum(
        1
        for node, role in named.items()
        if weighted.get(node) is not None
        and roles._ga_role(standing.z[node], round(weighted[node], roles.MODULE_ROLE_DECIMALS)) != role
    )
    print(f"  roles that would change were the weighted participation coefficient to name them: {renamed}")

    # ── group-less graphs ──
    labels = {group: {n: label for n, label in held.items() if n not in dead} for group, held in per_group.items()}
    labels = {group: held for group, held in labels.items() if len(set(held.values())) >= 2}
    _STATE.update(light=calibration._light(graph), dead=dead, labels=labels, seed=args.seed)
    with multiprocessing.get_context("fork").Pool(args.jobs) as pool:
        drawn = pool.map(group_less, range(args.graphs), chunksize=1)
    print(f"\nRoles under directed Leiden: the data, and {args.graphs} group-less graphs (mean, range)")
    for row in ROWS:
        counts = [found["roles"][row] for found in drawn]
        print(f"  {row:18}{data[row]:>6}{statistics.fmean(counts):>8.0f} ({min(counts)}–{max(counts)})")

    # ── under a label group ──
    for group, held in sorted(labels.items(), key=lambda item: -len(set(item[1].values()))):
        sizes = Counter(held.values())
        found = roles._standings(neighbours, held, dead)
        with_p = [node for node, value in found.participation.items() if value is not None]
        follows = spearmanr([found.participation[n] for n in with_p], [sizes[held[n]] for n in with_p]).statistic
        small = Counter(found.roles[n] for n in found.roles if found.roles[n] and sizes[held[n]] < SMALL_LABEL)
        expected, q = roles._inside_share_test(held, found)
        flagged = [node for node, value in q.items() if value < roles.INSIDE_SHARE_ALPHA]
        above = [n for n in flagged if found.inside[n] / sum(found.counts[n].values()) > expected[n]]
        peripheral = sum(1 for role in found.roles.values() if role == "Peripheral")
        rewired = [entry["groups"][group] for entry in drawn]
        print(
            f"\nLabel group of {len(sizes)} labels, the largest holding {max(sizes.values()) / len(held):.0%} of "
            f"{len(held)} channels"
        )
        print(
            f"  rank correlation of the participation coefficient with the size of the channel's label: "
            f"{follows:.2f}; channels of the labels under {SMALL_LABEL} channels: "
            + (", ".join(f"{count} {role.lower()}" for role, count in small.most_common()) or "none")
        )
        both = [node for node, role in found.roles.items() if role and named.get(node)]
        print(
            f"  the same role as under directed Leiden: {sum(1 for node in both if found.roles[node] == named[node])} "
            f"of the {len(both)} channels with a role under both"
        )
        print(
            f"  peripheral: {peripheral} in the data, {statistics.fmean(p for p, _q in rewired):.0f} "
            f"({min(p for p, _q in rewired)}–{max(p for p, _q in rewired)}) on the rewired graphs"
        )
        print(
            f"  inside share against its expected value (q < {roles.INSIDE_SHARE_ALPHA}): {len(above)} channels above, "
            f"{len(flagged) - len(above)} below, of {len(q)} tested; of those above, "
            f"{sum(1 for n in above if found.roles.get(n) in ('Connector', 'Kinless'))} are named connector or "
            f"kinless; on the rewired graphs at most {max(count for _p, count in rewired)} channels are singled out "
            f"(mean {statistics.fmean(count for _p, count in rewired):.1f})"
        )


if __name__ == "__main__":
    main()
