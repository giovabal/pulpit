#!/usr/bin/env python3
"""Which ranking finds a planted order when most pairs of channels never interact.

Backs docs/dominance.md § Channels: with every pair known, David's score and SpringRank both recover a planted
order (rank correlation 1.00); with 95% of the pairs unknown, as in a citation network of a few hundred channels,
SpringRank recovers it at 0.97 and David's score at 0.90, and they set 95% and 86% of the pairs they know in
their true order; with 98% unknown, 0.91 against 0.82. How far a channel sits from the middle of David's list
follows its number of partners (0.48 at 95% unknown), which owes nothing to the planted order; in SpringRank's it
does not (−0.01).

David's score adds up a channel's wins and losses over its partners, and an unknown pair adds nothing: it was
designed for groups in which nearly every pair has met. In a citation network the number of partners runs from
one to a hundred, whatever the channel's place in the order, and a sum over partners follows it: a channel with
many partners moves to an end of the list, top or bottom, and one with few stays in the middle. SpringRank reads
each pair as one step between two ranks, which a missing pair leaves alone.

Each network: channels with a planted strength; the pairs that interact are drawn from a heavy-tailed activity
that owes nothing to the strength; in a pair that interacts, each interaction is won by a side with the logistic
of the difference of strengths, and the wins matrix holds each side's wins, as ``compute_dominance`` builds it
from a pair's dependences.

    python validation/dominance_ranking_unknown_pairs.py            # ten seconds
    python validation/dominance_ranking_unknown_pairs.py --runs 20  # a quick look

Synthetic networks only; nothing is read from the database.

With ``--export``, the same question on a real network, from the pairs an export wrote: both rankings are fitted
on four fifths of the ranked pairs and read on the remaining fifth. On a real corpus of 340 ranked channels, 95%
of whose pairs never interact, the two rankings agreed at 0.20; SpringRank set 92% of the held-out pairs in the
order observed, David's score 85%, a channel's plain share of wins 87%.

    python validation/dominance_ranking_unknown_pairs.py --export exports/NAME/data/dominance.json
"""

from __future__ import annotations

import argparse

import _setup

CHANNELS = 300
#: Share of the pairs that never interact.
UNKNOWN = (0.0, 0.5, 0.8, 0.9, 0.95, 0.98)
#: Tail of the activity that decides who interacts with whom: smaller = heavier.
ACTIVITY_TAIL = 1.5
#: Interactions of a pair that interacts: this floor plus a Poisson draw.
MIN_INTERACTIONS, MEAN_EXTRA = 3, 4.0
#: How steeply the chance of winning an interaction follows the difference of strengths.
STEEPNESS = 1.5


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--runs", type=int, default=100, help="networks drawn per row (default 100)")
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument(
        "--export",
        metavar="DOMINANCE_JSON",
        help="instead of the simulation: the held-out pairs of an export's data/dominance.json",
    )
    args = parser.parse_args()
    _setup.project()

    from network import dominance

    import numpy as np
    from scipy.stats import spearmanr

    if args.export:
        held_out(args.export, args.runs, args.seed, dominance, np)
        return

    upper = np.triu_indices(CHANNELS, 1)

    def drawn(unknown: float, rng: np.random.Generator) -> tuple[np.ndarray, np.ndarray]:
        strength = rng.normal(size=CHANNELS)
        activity = rng.pareto(ACTIVITY_TAIL, CHANNELS) + 1.0
        chance = (activity[:, None] * activity[None, :])[upper]
        known = int(round((1.0 - unknown) * len(chance)))
        if known < len(chance):
            picked = rng.choice(len(chance), size=known, replace=False, p=chance / chance.sum())
        else:
            picked = np.arange(len(chance))
        rows, cols = upper[0][picked], upper[1][picked]
        interactions = MIN_INTERACTIONS + rng.poisson(MEAN_EXTRA, size=len(picked))
        won = rng.binomial(interactions, 1.0 / (1.0 + np.exp(-STEEPNESS * (strength[rows] - strength[cols]))))
        wins = np.zeros((CHANNELS, CHANNELS))
        wins[rows, cols] = won
        wins[cols, rows] = interactions - won
        return strength, wins

    def in_true_order(scores: np.ndarray, strength: np.ndarray, wins: np.ndarray) -> float:
        """Share of the known pairs whose two channels the scores set in the order of their strengths."""
        known = (wins + wins.T)[upper] > 0
        by_score = np.sign(scores[upper[0]] - scores[upper[1]])[known]
        by_strength = np.sign(strength[upper[0]] - strength[upper[1]])[known]
        return float((by_score == by_strength).mean())

    def off_centre(scores: np.ndarray, partners: np.ndarray) -> float:
        """How far a channel sits from the middle of a list, against its number of partners."""
        if np.ptp(partners) == 0:
            return float("nan")  # every pair known: every channel has the same number of partners
        return float(spearmanr(np.abs(scores - np.median(scores)), partners)[0])

    print(f"{CHANNELS} channels, {args.runs} networks per row")
    print(
        f"{'pairs unknown':>13} | planted order found: {'David':>5} {'SpringRank':>10} | {'the two agree':>13} | "
        f"known pairs in order: {'David':>5} {'SpringRank':>10} | far from the middle with many partners: "
        f"{'David':>5} {'SpringRank':>10}"
    )
    rng = np.random.default_rng(args.seed)
    for unknown in UNKNOWN:
        rows = []
        for _ in range(args.runs):
            strength, wins = drawn(unknown, rng)
            partners = ((wins + wins.T) > 0).sum(axis=1)
            met = partners > 0
            david = dominance.david_scores(wins)[0][met]
            spring = dominance.springrank(wins)[0][met]
            rows.append(
                (
                    spearmanr(david, strength[met])[0],
                    spearmanr(spring, strength[met])[0],
                    spearmanr(david, spring)[0],
                    in_true_order(dominance.david_scores(wins)[0], strength, wins),
                    in_true_order(dominance.springrank(wins)[0], strength, wins),
                    off_centre(david, partners[met]),
                    off_centre(spring, partners[met]),
                )
            )
        mean = np.mean(rows, axis=0)
        print(
            f"{unknown:>13.0%} | {mean[0]:>26.2f} {mean[1]:>10.2f} | {mean[2]:>13.2f} | {mean[3]:>27.2f} "
            f"{mean[4]:>10.2f} | {mean[5]:>44.2f} {mean[6]:>10.2f}"
        )


def held_out(path: str, runs: int, seed: int, dominance, np) -> None:
    """Fit both rankings on four fifths of an export's ranked pairs and count the remaining ones each sets in
    the order observed (the side the pair's dependence runs toward above the other), ``runs`` times."""
    import json

    with open(path) as handle:
        payload = json.load(handle)
    pairs = [pair for pair in payload["pairs"] if not pair.get("below_floor")]
    ids = sorted({pair[side]["id"] for pair in pairs for side in ("dependent", "dominant")})
    index = {channel: place for place, channel in enumerate(ids)}
    rows = []
    for pair in pairs:
        total = pair["dependence_of_dependent"] + pair["dependence_of_dominant"]
        toward = pair["dependence_of_dependent"] / total if total > 0 else 0.5
        rows.append(
            (
                index[pair["dominant"]["id"]],
                index[pair["dependent"]["id"]],
                pair["interactions"] * toward,
                pair["interactions"] * (1.0 - toward),
            )
        )

    def matrix(kept: list[tuple]) -> np.ndarray:
        wins = np.zeros((len(ids), len(ids)))
        for dominant, dependent, toward_dominant, toward_dependent in kept:
            wins[dominant, dependent] = toward_dominant
            wins[dependent, dominant] = toward_dependent
        return wins

    rng = np.random.default_rng(seed)
    found: dict[str, list[float]] = {"David's score": [], "SpringRank": [], "share of wins": []}
    for _ in range(runs):
        for fold in np.array_split(rng.permutation(len(rows)), 5):
            out = set(fold.tolist())
            wins = matrix([row for place, row in enumerate(rows) if place not in out])
            met = (wins + wins.T).sum(axis=1)
            scores = {
                "David's score": dominance.david_scores(wins)[0],
                "SpringRank": dominance.springrank(wins)[0],
                "share of wins": np.divide(wins.sum(axis=1), met, out=np.full(len(ids), 0.5), where=met > 0),
            }
            hits, counted = dict.fromkeys(scores, 0.0), 0
            for place in fold:
                dominant, dependent, toward_dominant, toward_dependent = rows[place]
                # A pair is read only if it is decided and both its channels are still in the fitted network.
                if toward_dominant == toward_dependent or met[dominant] == 0 or met[dependent] == 0:
                    continue
                above, below = (dominant, dependent) if toward_dominant > toward_dependent else (dependent, dominant)
                counted += 1
                for name, values in scores.items():
                    hits[name] += (
                        1.0 if values[above] > values[below] else 0.5 if values[above] == values[below] else 0.0
                    )
            if counted:
                for name in scores:
                    found[name].append(hits[name] / counted)
    full = matrix(rows)
    agreement = dominance._rank_agreement(dominance.david_scores(full)[0], dominance.springrank(full)[0])
    unknown = 1.0 - len(rows) / (len(ids) * (len(ids) - 1) / 2)
    print(f"{len(ids)} ranked channels, {len(rows)} pairs, {unknown:.1%} of the pairs unknown")
    print(f"rank correlation of the two rankings: {agreement:.2f}")
    print(f"held-out pairs set in the order observed, {runs} times five folds:")
    for name, values in found.items():
        print(f"  {name:<14} {np.mean(values):.1%}")


if __name__ == "__main__":
    main()
