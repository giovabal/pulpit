#!/usr/bin/env python3
"""How often the dominance analysis validates a link when there is nothing to validate.

Backs docs/dominance.md § Validation: corrected over the tested links alone, the hypergeometric test validated
at least one link in 26–85% of networks drawn from its own null; corrected over every pair of a citing and a
cited channel, as Pulpit does, in about 1% (5% is the level asked), and networks given ten links with a dozen
citations more than chance had 10.1 validated links on average (the count of validated links: the script does
not check that they are the ten planted).

The null is the test's own: the channels that cite and the channels that are cited are two separate sets, and
the citations are a random matching of citing stubs to cited stubs, so that the count of every pair is exactly
hypergeometric. Every validated link is then a false one, and a correction that holds its level validates one
in at most 5% of the networks.

    python validation/dominance_link_null.py            # about three minutes
    python validation/dominance_link_null.py --runs 50  # a quick look

Synthetic networks only; nothing is read from the database.
"""

from __future__ import annotations

import argparse

import _setup

#: (channels citing, channels cited, citation events, tail of the activity distribution: smaller = heavier)
NETWORKS = [
    (40, 40, 600, 2.0),
    (100, 100, 3000, 2.0),
    (100, 100, 3000, 1.0),
    (200, 200, 6000, 1.5),
    (200, 200, 30000, 1.5),
]
PLANTED = 10
PLANTED_EXTRA = 12


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--runs", type=int, default=400, help="networks drawn per row (default 400)")
    parser.add_argument("--seed", type=int, default=11)
    args = parser.parse_args()
    _setup.project()

    from network import dominance
    from network.robustness import bh_adjust

    import networkx as nx
    import numpy as np
    from scipy.stats import hypergeom

    def drawn(citing: int, cited: int, events: int, tail: float, rng: np.random.Generator, planted: int = 0) -> dict:
        activity, popularity = rng.pareto(tail, citing) + 1.0, rng.pareto(tail, cited) + 1.0
        sources = rng.choice(citing, size=events, p=activity / activity.sum())
        targets = rng.permutation(rng.choice(cited, size=events, p=popularity / popularity.sum()))
        counts: dict[tuple[str, str], int] = {}
        for source, target in zip(sources, targets, strict=True):
            pair = (f"s{source}", f"d{target}")
            counts[pair] = counts.get(pair, 0) + 1
        for index in range(planted):  # a preference: this channel cites that one a dozen times more
            pair = (f"s{index}", f"d{index}")
            counts[pair] = counts.get(pair, 0) + PLANTED_EXTRA
        return counts

    def as_graph(counts: dict) -> tuple[nx.DiGraph, dict]:
        graph, made = nx.DiGraph(), {}
        for (source, target), count in counts.items():
            graph.add_edge(
                source, target, weight=1.0, weight_raw=1.0, weight_forwards=float(count), weight_mentions=0.0
            )
            made[source] = made.get(source, 0) + count
        for node in graph.nodes():
            graph.nodes[node]["data"] = {"citing_messages": made.get(node, 0)}
        return graph, {"nodes": [{"id": n, "label": n, "organization": ""} for n in graph.nodes()], "edges": []}

    def over_tested_alone(counts: dict, floor: int) -> int:
        """Links validated when the correction runs over the tested links only, as before 0.32."""
        total = sum(counts.values())
        made, received = {}, {}
        for (source, target), count in counts.items():
            made[source] = made.get(source, 0) + count
            received[target] = received.get(target, 0) + count
        tested = [(pair, count) for pair, count in counts.items() if count >= floor]
        if not tested:
            return 0
        k = np.array([count for _pair, count in tested])
        p = hypergeom.sf(
            k - 1,
            total,
            np.array([received[t] for (_s, t), _c in tested]),
            np.array([made[s] for (s, _t), _c in tested]),
        )
        return sum(1 for q in bh_adjust([float(value) for value in p]) if q < dominance.DEFAULT_Q_THRESHOLD)

    rng = np.random.default_rng(args.seed)
    print(f"Share of {args.runs} networks without any preference in which a link is validated (level asked: 0.05)\n")
    print(
        f"{'citing':>7} {'cited':>6} {'events':>7} {'tail':>5} | {'links':>6} {'tested':>7} {'pairs':>7} | {'tested alone':>13} {'every pair':>11}"
    )
    for citing, cited, events, tail in NETWORKS:
        alone = every = 0
        links, tested, pairs = [], [], []
        for _ in range(args.runs):
            counts = drawn(citing, cited, events, tail, rng)
            meta = dominance.compute_dominance(*as_graph(counts), permutations=0)["meta"]
            links.append(meta["links"])
            tested.append(meta["tested_links"])
            pairs.append(meta["tested_family"])
            every += meta["validated_links"] > 0
            alone += over_tested_alone(counts, meta["min_events"]) > 0
        print(
            f"{citing:>7} {cited:>6} {events:>7} {tail:>5} | {np.mean(links):>6.0f} {np.mean(tested):>7.0f} {np.mean(pairs):>7.0f} | "
            f"{alone / args.runs:>13.3f} {every / args.runs:>11.3f}"
        )

    runs = max(20, args.runs // 4)
    print(
        f"\nWith {PLANTED} links given {PLANTED_EXTRA} citations more than chance ({runs} networks): links validated per network"
    )
    for citing, cited, events, tail in NETWORKS[1:4:2]:
        found = [
            dominance.compute_dominance(*as_graph(drawn(citing, cited, events, tail, rng, PLANTED)), permutations=0)[
                "meta"
            ]["validated_links"]
            for _ in range(runs)
        ]
        print(f"  {citing} citing, {cited} cited, {events} events: {np.mean(found):.2f} (of {PLANTED} planted)")


if __name__ == "__main__":
    main()
