#!/usr/bin/env python3
"""What chance alone gives the ties of the coordination layer, on the project's own corpus.

Backs docs/coordination-analysis.md § What chance gives a tie, and the figures of its § Parameters.

A tie of the coordination layer is a pair of channels that forwarded at least ``--coordination-min-events``
origins within ``--coordination-window`` seconds of each other. Both numbers are conventions, and neither tells
arrangement from coincidence by itself: an origin many channels forward within minutes puts every two of them in
step, and two channels that share many origins reach any fixed count. Each tie therefore carries what one
reading of chance gives it (``network.coordination.CHANCE_RULE``): within each origin the moments at which it was
forwarded stay, and it does not matter which channel forwarded at which of them. The ties can also be reduced to
their disparity-filter backbone (``--coordination-backbone-alpha``), the filter the coordination studies with a
validation step use.

The script reads, with the layer's own functions:

* how often two forwards of one origin fall within the window, whatever the two channels, and how many of the
  origins two channels or more forwarded were forwarded by two only (there chance says nothing);
* the ties at the default window and threshold: their in-step origins against those chance gives them, how many
  have no more than chance gives, how many a p under 0.05 and under 0.001, and the heaviest tie that has no more
  than chance gives;
* the number of ties by the same threshold at other windows;
* what the backbone keeps at α = 0.05, under each rule for a channel with one tie, and how many of the ties it
  keeps have no more than chance gives.

    python validation/coordination_chance.py            # seconds on 400 channels

Read on a real corpus of 395 channels, 331 of them forwarding: 21% of the pairs of forwards of one origin fell
within 300 seconds, and 49% of the 9,023 origins with two forwarders or more had exactly two. The 948 ties among
175 channels counted 6 in-step origins at the median against 6.2 that chance gives; 29% had no more than chance
gives, the heaviest of them 122 in-step origins against 137 expected over the 365 the two channels shared; 248
had a p of 0.05 or under and 103 one of 0.001 or under. The same threshold gave 542 ties at 60 seconds, 1,252
at 900 and 1,884 at an hour. The backbone at α = 0.05 kept 76 ties among 89 channels, 13% of them with no more
than chance gives, and 46 among 45 channels with a channel's only tie tested at its other end, 9% of them.

The figures are those of the corpus the script is run on. It reads the database (forwards: channel ids, post
ids, album ids and dates, nothing else) and writes nothing to it.
"""

from __future__ import annotations

import argparse
import statistics

import _setup

WINDOWS = (60, 300, 900, 3600)
ALPHA = 0.05


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.parse_args()

    _setup.project()
    from network.coordination import (
        DEFAULT_MIN_EVENTS,
        DEFAULT_WINDOW_SECONDS,
        _first_forwards,
        compute_coordination,
    )
    from network.robustness import SINGLE_TIES_RULES
    from webapp.models import Channel

    channel_ids = list(Channel.objects.in_target().values_list("pk", flat=True))
    first_forward = _first_forwards(channel_ids)
    if not first_forward:
        print("No forward in the database.")
        return
    forwarding = {channel for per_channel in first_forward.values() for channel in per_channel}
    several = [sorted(moment.timestamp() for moment in per.values()) for per in first_forward.values() if len(per) > 1]
    pairs = in_step = 0
    for moments in several:
        for i, earlier in enumerate(moments):
            for later in moments[i + 1 :]:
                pairs += 1
                in_step += later - earlier <= DEFAULT_WINDOW_SECONDS
    print(f"In-target channels: {len(channel_ids)}; forwarding: {len(forwarding)}")
    print(
        f"Origins two channels or more forwarded: {len(several):,}; by two only: "
        f"{sum(1 for moments in several if len(moments) == 2) / len(several):.0%}"
    )
    print(
        f"Pairs of forwards of one origin: {pairs:,}; within {DEFAULT_WINDOW_SECONDS} s of each other: "
        f"{in_step / pairs:.0%}"
    )

    result = compute_coordination(channel_ids)
    if not result.edges:
        print("\nNo tie at the default window and threshold.")
        return
    observed = {(a, b): n for a, b, n in result.edges}
    chance = result.chance
    at_chance = [pair for pair, n in observed.items() if n <= chance[pair].expected]
    print(
        f"\nTies at {DEFAULT_WINDOW_SECONDS} s and {DEFAULT_MIN_EVENTS} shared origins: {len(observed):,} among "
        f"{len(result.node_ids)} channels"
    )
    print(
        f"In-step origins of a tie, median: {statistics.median(observed.values()):g}; chance gives, median: "
        f"{statistics.median(chance[pair].expected for pair in observed):.1f}"
    )
    print(f"Ties with no more in-step origins than chance gives: {len(at_chance) / len(observed):.0%}")
    if at_chance:
        heaviest = max(at_chance, key=lambda pair: observed[pair])
        print(
            f"The heaviest of them: {observed[heaviest]} in-step origins against {chance[heaviest].expected:.0f} "
            f"expected, over {chance[heaviest].shared} shared origins"
        )
    for level in (0.05, 0.001):
        print(f"Ties with p ≤ {level:g}: {sum(1 for pair in observed if chance[pair].p <= level):,}")

    print(f"\nTies at {DEFAULT_MIN_EVENTS} shared origins, by window")
    for window in WINDOWS:
        ties = (
            len(observed)
            if window == DEFAULT_WINDOW_SECONDS
            else len(compute_coordination(channel_ids, window_seconds=window).edges)
        )
        print(f"{window:>6} s{ties:>8,}")

    print(f"\nThe disparity-filter backbone at α = {ALPHA:g}, of the {result.thresholded:,} ties")
    print(f"{'a channel with one tie':28}{'ties':>8}{'channels':>10}{'no more than chance':>22}")
    for rule in SINGLE_TIES_RULES:
        backbone = compute_coordination(channel_ids, backbone_alpha=ALPHA, single_ties=rule)
        kept = {(a, b): n for a, b, n in backbone.edges}
        share = sum(1 for pair, n in kept.items() if n <= backbone.chance[pair].expected) / len(kept) if kept else 0.0
        print(f"{rule:28}{len(kept):>8,}{len(backbone.node_ids):>10,}{share:>22.0%}")


if __name__ == "__main__":
    main()
