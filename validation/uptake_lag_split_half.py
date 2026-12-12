#!/usr/bin/env python3
"""How many forwards an uptake lag needs before it says something of the channel, on the project's own corpus.

Backs docs/network-measures.md § Uptake lag: the reading rule for the *Forwards timed* column, and the share of
forwards that come within minutes of the post.

The uptake lag of a channel is the median, over the forwards the other channels made of its posts, of the hours
between post and forward (``network.measures.uptake_lags``, the measure's own selection). A median over three
forwards is three observations; over three hundred it is a habit of the channel's readers. To see where one
becomes the other, each channel's forwards are split at random into two halves, the median of each half is taken,
and the two medians are compared across the channels by rank (Spearman): when two halves of the same forwards
order the channels alike, the lag is a property of the channel. The channels are grouped by how many forwards
they have, and the correlation is the mean over ``--runs`` random splits.

    python validation/uptake_lag_split_half.py                 # a few seconds on 400 channels
    python validation/uptake_lag_split_half.py --window 7

Read on a real corpus of 388 channels, 30-day window (323 channels with a value, 45,101 forwards timed): two
halves agree at 0.57 for the channels with ten forwards or fewer, 0.72 from eleven to fifty, 0.93 above; a fifth
of the forwards came within three minutes of the post and half within the hour. The lag is no copy of a column
the battery has: its rank correlation with the diffusion lag is +0.39, with the number of channels citing −0.09.

The figures are those of the corpus the script is run on. It reads the database (forwards between channels:
channel ids and dates, nothing else) and writes nothing to it.
"""

from __future__ import annotations

import argparse
import datetime
import random
import statistics

import _setup

#: The groups of channels, by the number of forwards their lag is the median of.
BANDS = ((2, 10), (11, 50), (51, None))
#: A forward this soon after the post (hours: three minutes) was not made by a reader.
AT_ONCE_HOURS = 0.05


def split_half(lags: list[list[float]], runs: int, rng: random.Random) -> float | None:
    """Mean rank correlation, over ``runs`` random splits, between the medians of two halves of each channel's
    forwards. ``None`` with fewer than five channels."""
    from scipy.stats import spearmanr

    if len(lags) < 5:
        return None
    correlations = []
    for _ in range(runs):
        first, second = [], []
        for values in lags:
            shuffled = rng.sample(values, len(values))
            half = len(shuffled) // 2
            first.append(statistics.median(shuffled[:half]))
            second.append(statistics.median(shuffled[half:]))
        rho = spearmanr(first, second).statistic
        if rho == rho:  # not NaN: every median equal in one half
            correlations.append(rho)
    return statistics.fmean(correlations) if correlations else None


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument(
        "--window", type=int, default=30, help="days a post is followed for (default 30; 0 = no window)"
    )
    parser.add_argument("--runs", type=int, default=200, help="random splits per group (default 200)")
    parser.add_argument("--seed", type=int, default=1)
    options = parser.parse_args(argv)

    _setup.project()
    from django.utils import timezone

    from network import exporter, measures
    from network.graph_builder import build_graph
    from network.measures._base import channel_pks_from_graph_data

    graph, channel_dict, _edges, _channels = build_graph()
    graph_data = exporter.build_graph_data(graph, {})
    channel_pks = channel_pks_from_graph_data(graph_data, channel_dict)
    lags = measures.uptake_lags(graph, channel_pks, window_days=options.window)
    forwards = [lag for values in lags.values() for lag in values]
    first, until = measures.uptake_cohort(graph, None, None, options.window)

    print(f"{graph.number_of_nodes()} channels, messages from {' to '.join(graph.graph['message_span'])}")
    # ``until`` is the midnight that ends the last day a post counted can be of.
    last_day = timezone.localdate(until - datetime.timedelta(microseconds=1)) if until else None
    window = f"{options.window}-day window, posts made up to {last_day}" if last_day else "no window"
    print(f"Uptake lag, {window}: {len(lags)} channels with a value, {len(forwards):,} forwards timed")
    if not forwards:
        return
    counts = sorted(len(values) for values in lags.values())
    print(f"Forwards per channel: median {statistics.median(counts):.0f}, a quarter under {counts[len(counts) // 4]}")
    for label, limit in (("three minutes", AT_ONCE_HOURS), ("the hour", 1), ("a day", 24)):
        share = sum(1 for lag in forwards if lag < limit) / len(forwards)
        print(f"Forwards within {label} of the post: {share:.0%}")

    rng = random.Random(options.seed)
    print(f"\nTwo halves of a channel's forwards, compared across the channels ({options.runs} random splits)")
    print(f"{'forwards':>12}  {'channels':>8}  {'rank correlation':>16}")
    for low, high in BANDS:
        group = [values for values in lags.values() if len(values) >= low and (high is None or len(values) <= high)]
        rho = split_half(group, options.runs, rng)
        band = f"{low}–{high}" if high else f"{low} or more"
        print(f"{band:>12}  {len(group):>8}  {'—' if rho is None else format(rho, '.2f'):>16}")

    # Is the column a copy of one the battery already has? Its rank correlation with the two nearest ones.
    from scipy.stats import spearmanr

    measures.apply_diffusion_lag(graph_data, graph, channel_dict, window_days=options.window)
    uptake = {pk: statistics.median(values) for pk, values in lags.items()}
    diffusion, citers = {}, {}
    for node in graph_data["nodes"]:
        pk = channel_dict[node["id"]]["channel"].pk
        diffusion[pk] = node.get("diffusion_lag")
        citers[pk] = sum(1 for citer in graph.predecessors(node["id"]) if citer != node["id"])
    print("\nRank correlation of the uptake lag with")
    for label, other in (("the diffusion lag", diffusion), ("the number of channels citing", citers)):
        pairs = [(lag, other[pk]) for pk, lag in uptake.items() if other.get(pk) is not None]
        rho = spearmanr([a for a, _ in pairs], [b for _, b in pairs]).statistic
        print(f"  {label}: {rho:+.2f} over {len(pairs)} channels")


if __name__ == "__main__":
    main()
