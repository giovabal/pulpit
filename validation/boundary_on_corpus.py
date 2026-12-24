#!/usr/bin/env python3
"""What the environment says about the boundary of the target, on the project's own network: how far the
scores of the in-target channels move when it is brought in, and how well each score of the boundary page
finds in-target channels among it.

Backs docs/network-measures.md § Every score is boundary-relative (*Checking how much the boundary matters*),
docs/boundary.md § What the check found on a real corpus, and the figures docs/environment.md takes from both.

The script builds the network twice with the options of an export, without the environment and with it
(``--depth`` citation hops, the environment the crawl stored), and prints:

* for each structural measure, the rank correlation between the two networks over the in-target channels, and
  how many of the ten highest channels of the one are among the ten highest of the other;
* the same for the communities of directed Leiden (the best of ``--fits`` fits on each network): the Adjusted
  Rand Index over the in-target channels, beside the index between two detections on the network without the
  environment, made from other seeds — what the fits alone move;
* how much of what the channels cite stays inside the network, and the check of the boundary page
  (``network.boundary``): the share of hidden in-target channels a crawl from the others would have reached,
  and for each score how many of them it ranks first and how often one of them outranks an environment channel;
  then how the environment channels spread over the share to target.

    python validation/boundary_on_corpus.py --like-export NAME          # about three minutes

Read on a real corpus of 395 in-target channels and 7,799 ties, 2,570 channels and 103,492 ties with the
2,175 environment channels one citation hop out: PageRank kept its order at 0.97 and eight of its ten highest
channels, the in-degree centrality at 0.94 (seven), the out-degree centrality at 0.96 (five), Burt's
constraint at 0.92 (nine), reciprocity at 0.92 (nine), local clustering at 0.81 (six); HITS authority at 0.55
and HITS hub at 0.28, none of the ten highest of either kept. The communities of the in-target channels
agreed at an Adjusted Rand Index of 0.39 between the two networks (13 communities, then 20), where two
detections on the network without the environment agreed at 0.96. 6% of the in-target channels' citations
left the network with the environment, and 48% of the environment channels'. In the check, a crawl from four
fifths of the in-target channels reached 97% of the fifth hidden (92% at worst), among 1,891 candidates; the
lower bound of the share to target ranked 61% of them first (51–69% over 30 runs), the share itself 58%,
mutual ties 44%, the seed PageRank 43%, the in-target channels citing a channel — all a dead leaf shows — 32%,
and those it cites 28%; a hidden channel outranked an environment channel 83 to 89 times in a hundred under
every score. The hidden in-target channels sent 51% of their citations to the others at the median (27–70%),
the environment channels none (0–1%); 38 environment channels sent half or more, 87 three tenths or more.

The figures are those of the network the script is run on. It builds the network as an analysis would
(reading the database) and writes nothing.
"""

from __future__ import annotations

import argparse

import _setup

#: (key in the channel records, name, the function of ``network.measures`` that writes it).
MEASURES = (
    ("pagerank", "PageRank", "apply_pagerank"),
    ("hits_hub", "HITS hub", "apply_hits"),
    ("hits_authority", "HITS authority", "apply_hits"),
    ("in_degree_centrality", "In-degree centrality", "apply_in_degree_centrality"),
    ("out_degree_centrality", "Out-degree centrality", "apply_out_degree_centrality"),
    ("burt_constraint", "Burt's constraint", "apply_burt_constraint"),
    ("local_clustering", "Local clustering", "apply_local_clustering"),
    ("reciprocity", "Reciprocity", "apply_reciprocity"),
)
TOP = 10


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--like-export", required=True, help="build the network with the options of exports/NAME")
    parser.add_argument("--depth", type=int, default=1, help="environment level of the second network (default 1)")
    parser.add_argument("--fits", type=int, default=30, help="fits of directed Leiden per detection (default 30)")
    args = parser.parse_args()

    _setup.project()
    from network import boundary, community, graph_builder, measures
    from network.management.commands import calibrate
    from network.utils import citation_count

    import numpy as np
    from scipy.stats import spearmanr
    from sklearn.metrics import adjusted_rand_score

    command = calibrate.Command()
    options = vars(command.create_parser("manage.py", "calibrate").parse_args(["--like-export", args.like_export]))
    opts = command._analysis_options(command._graph_options(options))

    def build(depth: int):
        arguments = {**opts.graph_arguments(), "environment_depth": depth}
        graph, *_ = graph_builder.build_graph(start_date=opts.start_date, end_date=opts.end_date, **arguments)
        return graph

    def scores(graph) -> dict[str, dict]:
        records = {"nodes": [{"id": node} for node in graph]}
        for function in dict.fromkeys(function for _key, _name, function in MEASURES):
            getattr(measures, function)(records, graph)
        return {node["id"]: node for node in records["nodes"]}

    def best(graph, seeds: range) -> dict:
        """Directed Leiden as an analysis reports it: the best of its fits, over the channels with a tie."""
        node_ids, _index = community._node_id_index(graph)
        fits, tied = community.seeded_fits(graph, "leiden_directed", seeds)
        quality, labels = max(fits, key=lambda fit: fit[0])
        return {node_ids[position]: labels[position] for position in tied}

    def agreement(first: dict, second: dict, channels: list) -> tuple[float, int]:
        shared = [node for node in channels if node in first and node in second]
        return adjusted_rand_score([first[n] for n in shared], [second[n] for n in shared]), len(shared)

    alone, around = build(0), build(args.depth)
    in_target = [node for node in alone if node in around]
    environment = sum(1 for node in around if (around.nodes[node]["data"].get("environment_depth") or 0) >= 1)
    print(
        f"Without the environment: {alone.number_of_nodes()} channels, {alone.number_of_edges()} ties. With it, "
        f"{args.depth} citation hop(s) out: {around.number_of_nodes()} channels ({environment} of the environment), "
        f"{around.number_of_edges()} ties."
    )

    # ── the scores of the in-target channels ──
    before, after = scores(alone), scores(around)
    print(f"\nThe in-target channels' scores without and with the environment ({len(in_target)} channels)")
    print(f"  {'measure':<24} {'rank correlation':>16} {'channels':>9} {f'of the {TOP} highest, kept':>26}")
    for key, name, _function in MEASURES:
        pairs = [
            (node, before[node].get(key), after[node].get(key))
            for node in in_target
            if before[node].get(key) is not None and after[node].get(key) is not None
        ]
        rho = spearmanr([x for _n, x, _y in pairs], [y for _n, _x, y in pairs]).statistic

        def highest(index: int, pairs=pairs) -> set:
            return {row[0] for row in sorted(pairs, key=lambda row: (-row[index], str(row[0])))[:TOP]}

        print(f"  {name:<24} {rho:>16.2f} {len(pairs):>9} {len(highest(1) & highest(2)):>26}")

    # ── the communities of the in-target channels ──
    fits = range(community.LEIDEN_SEED, community.LEIDEN_SEED + args.fits)
    other_fits = range(community.LEIDEN_SEED + args.fits, community.LEIDEN_SEED + 2 * args.fits)
    found_alone, found_again, found_around = best(alone, fits), best(alone, other_fits), best(around, fits)
    moved, compared = agreement(found_alone, found_around, in_target)
    settled, _n = agreement(found_alone, found_again, in_target)
    groups = (
        len({found_alone[n] for n in in_target if n in found_alone}),
        len({found_around[n] for n in in_target if n in found_around}),
    )
    print(
        f"\nDirected Leiden, best of {args.fits} fits, over the {compared} in-target channels with a tie in both "
        f"networks:\n  Adjusted Rand Index between the two networks {moved:.2f} (their channels in {groups[0]} "
        f"communities without the environment, {groups[1]} with it);\n  between two detections without the "
        f"environment, from other seeds, {settled:.2f}"
    )

    # ── the check of the boundary page ──
    ids, _environment = boundary.observed_channels(around)
    made = boundary.citations_made(
        ids,
        start_date=opts.start_date,
        end_date=opts.end_date,
        environment_depth=args.depth,
        include_mentions=opts.include_mentions,
    )
    payload = boundary.compute_boundary(around, made=made)
    # How much of what a channel cites the network holds: the citations between its channels, of all it makes.
    inside: dict[bool, list[int]] = {True: [0, 0], False: [0, 0]}
    for citing, _cited, data in around.edges(data=True):
        if citing != _cited:
            inside[(around.nodes[citing]["data"].get("environment_depth") or 0) >= 1][0] += citation_count(data)
    for node in around:
        inside[(around.nodes[node]["data"].get("environment_depth") or 0) >= 1][1] += made.get(int(node), 0)
    print(
        f"\nCitations leaving the network: {1 - inside[False][0] / inside[False][1]:.1%} of the in-target "
        f"channels', {1 - inside[True][0] / inside[True][1]:.1%} of the environment channels'"
    )
    check = payload["check"]
    if check.get("skipped"):
        print(f"\nThe check of the boundary page did not run: {check}")
        return
    print(
        f"\nThe check of the boundary page: {check['hidden']} of the {check['target']} in-target channels with a tie "
        f"hidden, {check['runs']} times.\n  A crawl of {args.depth} hop(s) from the others reached "
        f"{check['reached']:.1%} of them ({check['reached_min']:.1%} at worst), among {check['candidates']:.0f} "
        f"candidates; the candidates are ordered by: {boundary.SCORE_LABELS[payload['order_by']]}"
    )
    print(
        f"  {'score':<28} {'found again':>12} {'(lowest–highest)':>18} {'above an env. channel':>22} "
        f"{'hidden: median (quartiles)':>32} {'environment: median (quartiles)':>34}"
    )

    def spread(quartiles: list[float]) -> str:
        return f"{quartiles[1]:.3g} ({quartiles[0]:.3g}–{quartiles[2]:.3g})"

    for key, label in boundary.SCORES:
        figures = check["scores"][key]
        print(
            f"  {label:<28} {figures['found']:>12.1%} "
            f"{f'({figures["found_min"]:.0%}–{figures["found_max"]:.0%})':>18} {figures['auc']:>22.1%} "
            f"{spread(figures['hidden_quartiles']):>32} {spread(figures['environment_quartiles']):>34}"
        )
    shares = np.array([c["share_to_target"] for c in payload["channels"] if c["share_to_target"] is not None])
    print(
        f"\nOf the {payload['environment']} environment channels, {len(shares)} cite some channel; their share to "
        f"target is 0.5 or more for {(shares >= 0.5).sum()}, 0.3 or more for {(shares >= 0.3).sum()}, 0.1 or more "
        f"for {(shares >= 0.1).sum()}."
    )


if __name__ == "__main__":
    main()
