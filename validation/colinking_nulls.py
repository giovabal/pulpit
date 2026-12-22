#!/usr/bin/env python3
"""Three nulls for two channels linking to the same sites, on the project's own corpus.

Backs docs/outbound-links.md § Co-linking pairs: how many pairs the plain hypergeometric test validates and how
many the bipartite configuration model does (*Why not a simpler null?*), and how conservative the configuration
model is against the null that keeps both numbers of links exactly.

Two channels share sites because both link a lot and because some sites are linked by nearly everybody. The
co-linking test asks which pairs share more than that (``network.link_layer._colinking``). The channel × site
links are read here as an analysis reads them (``links.scan_message_sites`` over the observed channels of the
network, inside their periods and the dates of the export), and every pair of linking channels is tested three
ways, each corrected by Benjamini–Hochberg over all the pairs, validated at q < 0.05:

* the **plain hypergeometric test**: each channel's sites drawn uniformly among the sites in scope, so that only
  the two channels' numbers of sites count;
* the **bipartite configuration model**, as Pulpit does it (``bicm_probabilities``, ``_shared_site_pvalues``):
  every channel's number of sites and every site's number of channels kept on average;
* the **fixed degree sequence model**: both kept exactly, in every random graph. It has no formula; the random
  graphs are drawn by the curveball algorithm (Strona et al. 2014: two channels trade the sites only one of
  them links to), and a pair's p is the share of them in which it shares at least as many sites, add-one.

    python validation/colinking_nulls.py --like-export NAME          # two minutes on 20 processors
    python validation/colinking_nulls.py --like-export NAME --samples 20000    # a quick look, coarser p-values

Read on a real corpus (293 linking channels, 1,243 sites, 700 of them linked by a single channel; 42,778 pairs):
the plain test validated 16,733 pairs, the configuration model 73, the fixed degree sequence model 300, the 73
among them. The configuration model expected 1.5% more shared sites than the fixed model at the median (7% for
the hundredth of the pairs expecting the most), and its p-values were 11 times the fixed model's at the median
(9 to 20 for the middle half) over the pairs the fixed model validates with a p resolved on ten graphs or more.
The random graphs are far enough apart: on 48,000 of them the fixed model validated 297 pairs, and 291 with four
times the trades between two graphs (``--samples 48000 --thinning 4``).

The third test is only as fine as its number of random graphs: with ``--samples`` graphs no p is below one over
that number, and a pair is validated when its p is under 0.05 × its rank ÷ the number of pairs. The script says
how many exceedances the pairs at the cut rest on; with too few, raise ``--samples``.

The figures are those of the corpus the script is run on. It reads the database (the links of the messages:
channel ids and site names) and writes nothing to it.
"""

from __future__ import annotations

import argparse
import multiprocessing
import os
import random
import statistics

import _setup

#: Trades between two graphs kept, in units of the number of channels (one unit: every channel trades twice on
#: average), and before the first one.
THINNING = 1
BURN_IN = 20
#: Chains the random graphs are drawn on, each from the data on a seed of its own: the figures do not depend on
#: the number of worker processes.
CHAINS = 20

#: What every worker reads, set before the pool is made (the workers are forked).
_STATE: dict = {}


def chain(task: tuple[int, int]):
    """``(Σ shared sites, graphs in which shared ≥ observed, graphs)`` per pair of channels over one chain of
    curveball graphs started from the data."""
    import numpy as np

    index, samples = task
    rng = random.Random(_STATE["seed"] * 1_000_003 + index)
    rows = [set(sites) for sites in _STATE["rows"]]
    n, n_sites = len(rows), _STATE["sites"]
    observed = _STATE["shared"]
    matrix = np.zeros((n, n_sites), dtype=np.float32)
    for i, sites in enumerate(rows):
        matrix[i, list(sites)] = 1.0

    def trades(count: int) -> None:
        for _ in range(count):
            i, j = rng.sample(range(n), 2)
            first, second = rows[i], rows[j]
            common = first & second
            pool = list(first ^ second)
            if not pool:
                continue
            rng.shuffle(pool)
            kept = len(first) - len(common)
            rows[i] = common | set(pool[:kept])
            rows[j] = common | set(pool[kept:])
            for row in (i, j):
                matrix[row] = 0.0
                matrix[row, list(rows[row])] = 1.0

    trades(BURN_IN * n)
    total = np.zeros((n, n))
    reached = np.zeros((n, n), dtype=np.int64)
    with _one_thread():  # a small product on every thread of every worker is slower than on one
        for _ in range(samples):
            trades(_STATE["thinning"] * n)
            shared = matrix @ matrix.T
            total += shared
            reached += shared >= observed
    return total, reached, samples


def _one_thread():
    """A context that keeps numpy's linear algebra on one thread, when ``threadpoolctl`` is there."""
    try:
        from threadpoolctl import threadpool_limits
    except ImportError:
        import contextlib

        return contextlib.nullcontext()
    return threadpool_limits(limits=1)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--like-export", required=True, help="build the network with the options of exports/NAME")
    parser.add_argument("--samples", type=int, default=200_000, help="curveball graphs in all (default 200,000)")
    parser.add_argument("--thinning", type=int, default=THINNING, help="trades between two graphs, × the channels")
    parser.add_argument("--jobs", type=int, default=max(1, (os.cpu_count() or 2) // 2), help="worker processes")
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    _setup.project()
    from django.db import connections
    from django.db.models import Q

    from network import graph_builder, link_layer
    from network.links import scan_message_sites
    from network.management.commands import calibrate
    from network.utils import channel_cutoff_q, dead_leaf_ids, make_date_q

    import numpy as np
    from scipy.stats import hypergeom

    command = calibrate.Command()
    options = vars(command.create_parser("manage.py", "calibrate").parse_args(["--like-export", args.like_export]))
    opts = command._analysis_options(command._graph_options(options))
    graph, *_ = graph_builder.build_graph(start_date=opts.start_date, end_date=opts.end_date, **opts.graph_arguments())
    dead = dead_leaf_ids(graph)
    observed_nodes = [int(node) for node in graph if node not in dead]

    # The channel × site links, as ``link_layer.compute_links`` gathers them.
    environment_depth = opts.graph_arguments().get("environment_depth")
    window_q = channel_cutoff_q(environment_depth=environment_depth) & make_date_q(opts.start_date, opts.end_date)
    channel_sites: dict[int, set[str]] = {}
    for _message, channel_id, _date, sites in scan_message_sites(window_q & Q(channel_id__in=observed_nodes)):
        channel_sites.setdefault(channel_id, set()).update(sites)
    connections.close_all()
    channels = sorted(channel for channel, sites in channel_sites.items() if sites)
    site_index = {site: j for j, site in enumerate(sorted({s for c in channels for s in channel_sites[c]}))}
    rows = [sorted(site_index[site] for site in channel_sites[channel]) for channel in channels]
    n, n_sites = len(channels), len(site_index)
    incidence = np.zeros((n, n_sites))
    for i, sites in enumerate(rows):
        incidence[i, sites] = 1.0
    shared = (incidence @ incidence.T).astype(int)
    upper = np.triu_indices(n, k=1)
    k = shared[upper]
    tested = len(k)
    linked = k >= 1
    a, b, k1 = upper[0][linked], upper[1][linked], k[linked]
    degree = incidence.sum(axis=1).astype(int)
    print(
        f"{len(observed_nodes)} channels observed, {n} of them linking to {n_sites} sites ({int(incidence.sum())} "
        f"channel–site links); {tested} pairs of linking channels, {int(linked.sum())} sharing a site, "
        f"{int((k >= link_layer.COLINK_MIN_SHARED).sum())} sharing {link_layer.COLINK_MIN_SHARED} or more"
    )
    by_site = incidence.sum(axis=0)
    print(
        f"Sites linked by one channel: {int((by_site == 1).sum())}; by a tenth of the linking channels or more: "
        f"{int((by_site >= n / 10).sum())}; the most linked, by {int(by_site.max())}"
    )
    level = link_layer.COLINK_Q_THRESHOLD

    # 1. The plain hypergeometric test.
    p_plain = hypergeom.sf(k1 - 1, n_sites, degree[a], degree[b])
    q_plain = link_layer._bh(p_plain, tested)
    plain = q_plain < level

    # 2. The bipartite configuration model, as the analysis runs it.
    probabilities = link_layer.bicm_probabilities(incidence)
    expected_bicm = np.einsum("ij,ij->i", probabilities[a], probabilities[b])
    p_bicm, method = link_layer._shared_site_pvalues(probabilities, a, b, k1)
    q_bicm = link_layer._bh(p_bicm, tested)
    bicm = q_bicm < level

    # 3. The fixed degree sequence model, by curveball graphs.
    _STATE.update(rows=rows, sites=n_sites, shared=shared, seed=args.seed, thinning=args.thinning)
    per_chain = max(1, args.samples // CHAINS)
    with multiprocessing.get_context("fork").Pool(args.jobs) as pool:
        results = pool.map(chain, [(index, per_chain) for index in range(CHAINS)], chunksize=1)
    graphs = sum(count for _total, _reached, count in results)
    total = sum(result[0] for result in results)
    reached = sum(result[1] for result in results)
    expected_fixed = total[a, b] / graphs
    exceedances = reached[a, b]
    p_fixed = (1 + exceedances) / (graphs + 1)
    q_fixed = link_layer._bh(p_fixed, tested)
    fixed = q_fixed < level

    print(f"\nPairs validated at q < {level}, Benjamini–Hochberg over the {tested} pairs:")
    print(f"  plain hypergeometric test                          {int(plain.sum()):>6}")
    print(f"  bipartite configuration model ({method} tail)         {int(bicm.sum()):>6}")
    print(f"  fixed degree sequence model ({graphs} graphs)     {int(fixed.sum()):>6}")
    print(
        f"  by the configuration model and not by the fixed one {int((bicm & ~fixed).sum()):>5}; "
        f"by the fixed one and not by the configuration model {int((fixed & ~bicm).sum())}"
    )
    if fixed.any():
        cut = exceedances[fixed].max()
        print(
            f"  the fixed model's smallest possible p is {1 / (graphs + 1):.1e}; its validated pairs were reached "
            f"in at most {int(cut)} of the {graphs} graphs, {int((exceedances[fixed] == 0).sum())} of them in none"
        )

    resolved = fixed & (exceedances >= 10)
    if resolved.any():
        times = p_bicm[resolved] / p_fixed[resolved]
        print(
            f"  the configuration model's p over the fixed model's, for the {int(resolved.sum())} pairs the fixed "
            f"model validates on 10 graphs or more: median {statistics.median(times.tolist()):.0f} times, middle "
            f"half {np.quantile(times, 0.25):.0f} to {np.quantile(times, 0.75):.0f}"
        )

    listed = k1 >= link_layer.COLINK_MIN_SHARED
    ratio = expected_bicm[listed] / expected_fixed[listed]
    largest = np.argsort(-expected_fixed[listed])[: max(1, int(listed.sum()) // 100)]
    print(
        f"\nExpected shared sites, configuration model ÷ fixed model, over the {int(listed.sum())} pairs sharing "
        f"{link_layer.COLINK_MIN_SHARED} sites or more:"
    )
    print(
        f"  median {statistics.median(ratio.tolist()):.3f}, middle half "
        f"{np.quantile(ratio, 0.25):.3f} to {np.quantile(ratio, 0.75):.3f}; the hundredth of them expecting the "
        f"most ({len(largest)} pairs, {expected_fixed[listed][largest].min():.1f} sites or more): median "
        f"{statistics.median(ratio[largest].tolist()):.3f}"
    )
    both = bicm | fixed
    if both.any():
        print(
            f"  over the pairs either model validates: median {statistics.median((expected_bicm[both] / expected_fixed[both]).tolist()):.3f}"
        )


if __name__ == "__main__":
    main()
