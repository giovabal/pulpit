#!/usr/bin/env python3
"""What the two centralisation formulas read on a network without any structure.

Backs docs/whole-network-statistics.md § Centralisation, *PageRank and HITS: against the top score*: the
sentence that sets the top-score formula beside Freeman's index on a random graph.

Pulpit reads the two degree centralities by Freeman's (1978) index, the gaps to the top channel over the
largest sum a network of that size can give (a star), and PageRank and HITS, for which no such maximum is
established, over the largest sum *given the top score observed* (``community_stats._centralization``). The
second divides by a smaller number, so it is larger, and it does not go to 0 on a network where nothing sets
one channel apart: in a random graph some channel has the most ties by chance, and the others are compared with
it. To see by how much, both formulas are applied here to the same numbers, the in-degree centralities of
directed random graphs in which every tie is as likely as any other (Erdős–Rényi), and PageRank is read by its
own formula on the same graphs.

    python validation/centralisation_random_graph.py                  # a few seconds
    python validation/centralisation_random_graph.py --channels 400 --runs 200

Read with 200 channels, 200 graphs for each density: with 10 ties sent a channel on average, the top-score
formula read 0.48 on the in-degrees where Freeman's index read 0.05, and 0.48 on PageRank; with 5 ties 0.58,
0.04 and 0.64; with 20 ties 0.38, 0.06 and 0.36; with 40 ties 0.29, 0.08 and 0.26. The sparser the graph, the
further the two formulas part.

Synthetic: it reads no data.
"""

from __future__ import annotations

import argparse
import statistics

import _setup


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--channels", type=int, default=200)
    parser.add_argument("--ties", type=float, nargs="+", default=[5, 10, 20, 40], help="mean ties sent a channel")
    parser.add_argument("--runs", type=int, default=200, help="random graphs for each density (default 200)")
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    _setup.project()
    from network.community_stats import _centralization

    import networkx as nx

    n = args.channels
    print(f"{n} channels, {args.runs} directed random graphs for each density; means over the graphs")
    print(
        f"{'ties sent a channel':>20}{'top score, in-degree':>24}{'Freeman, in-degree':>22}{'top score, PageRank':>23}"
    )
    for mean_ties in args.ties:
        top, freeman, pagerank = [], [], []
        for run in range(args.runs):
            graph = nx.gnp_random_graph(n, mean_ties / (n - 1), seed=args.seed + run, directed=True)
            centrality = list(nx.in_degree_centrality(graph).values())
            top.append(_centralization(centrality))
            freeman.append(_centralization(centrality, "in_degree_centrality"))
            pagerank.append(_centralization(list(nx.pagerank(graph, alpha=0.85).values()), "pagerank"))
        print(
            f"{mean_ties:>20g}{statistics.fmean(top):>24.2f}{statistics.fmean(freeman):>22.2f}"
            f"{statistics.fmean(pagerank):>23.2f}"
        )


if __name__ == "__main__":
    main()
