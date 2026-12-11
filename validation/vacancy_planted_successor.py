#!/usr/bin/env python3
"""When a vacancy has enough data: the planted-successor test, on the project's own corpus.

Backs docs/vacancy-analysis.md § When the data are enough, and the two thresholds of the analysis
(``vacancy_analysis.MIN_ORPHANED_AMPLIFIERS`` = 10, ``MIN_MONTHS_OBSERVED`` = 2).

A channel X is cut at a date d. Before d it is the vacancy, closed at d; its forwards after d are given to a new
channel X′ — its successor by construction: the same operator, the same sources, the same amplifiers going on
forwarding it. The scorers are then replayed as ``network/vacancy_analysis.py`` defines them (the orphaned
amplifiers, the candidates and their cap, Amplifier Coverage, New-adopter Coverage, Temporal Adoption,
Neighbour-set Equivalence), and each run records the evidence there was — the orphans, the days observed after
the closure — and where X′ came out: among the candidates or not, and its place on each score, tied candidates
sharing the mean of their places (a tie at the top is not a find).

Every in-target channel cited by two others or more is cut at three dates, with five before-windows and eight
after-windows. The tables then say how often the successor is found by the number of orphans and by the days
observed, and a logistic fit, with a bootstrap over the channels, where the chance passes a level.

    python validation/vacancy_planted_successor.py                  # a minute or two on 400 channels
    python validation/vacancy_planted_successor.py --csv runs.csv   # keep every run

This successor is the easiest there is, so the thresholds are necessary, not sufficient. They are those of the
corpus the script is run on: another corpus may give others, which is the reason to run it again.

It reads the database (forwards between channels: channel ids and dates, nothing else) and writes nothing to it.
"""

from __future__ import annotations

import argparse
import bisect
import csv
import math
from collections import defaultdict
from typing import Any

import _setup

DAY = 86400.0
MONTH = 30.4375 * DAY
#: The successor's id, and what the scorers fix (vacancy_analysis.DEFAULT_MAX_CANDIDATES, TEMPORAL_DISCOUNT_DAYS).
PLANT = -1
CAP = 30
DISCOUNT_DAYS = 30.0
CUTS = (0.25, 0.5, 0.75)
MONTHS_BEFORE = (1, 2, 3, 6, 12)
DAYS_AFTER = (7, 14, 30, 61, 91, 182, 365, 730)
SCORES = ("A", "N", "T", "SE")  # Amplifier Coverage, New-adopter Coverage, Temporal Adoption, Neighbour-set Equivalence
FIELDS = (
    "channel",
    "cut",
    "months_before",
    "days_after",
    "k",
    "candidates",
    "found",
    "capped",
    "plant_amps",
    "sources",
)


class Forwards:
    """The forwards between channels the vacancy scorers read, indexed both ways and by time."""

    def __init__(self, rows: list[tuple[int, int, float]], in_target: set[int]) -> None:
        self.in_target = in_target
        self.end = max(when for _citer, _cited, when in rows)
        self.by_citer: dict[int, list[tuple[float, int]]] = defaultdict(list)
        self.by_cited: dict[int, list[tuple[float, int]]] = defaultdict(list)
        for citer, cited, when in rows:
            self.by_citer[citer].append((when, cited))
            self.by_cited[cited].append((when, citer))
        for index in (self.by_citer, self.by_cited):
            for entries in index.values():
                entries.sort()
        self.citer_times = {key: [when for when, _other in entries] for key, entries in self.by_citer.items()}
        self.cited_times = {key: [when for when, _other in entries] for key, entries in self.by_cited.items()}

    def made_by(self, channel: int, start: float, end: float, inclusive_end: bool = True) -> list[tuple[float, int]]:
        return self._window(self.by_citer, self.citer_times, channel, start, end, inclusive_end)

    def received_by(
        self, channel: int, start: float, end: float, inclusive_end: bool = True
    ) -> list[tuple[float, int]]:
        return self._window(self.by_cited, self.cited_times, channel, start, end, inclusive_end)

    @staticmethod
    def _window(index: dict, times: dict, key: int, start: float, end: float, inclusive_end: bool) -> list:
        entries, moments = index.get(key, []), times.get(key, [])
        low = bisect.bisect_left(moments, start)
        high = bisect.bisect_right(moments, end) if inclusive_end else bisect.bisect_left(moments, end)
        return entries[low:high]


def load() -> Forwards:
    """Alive, period-gated forwards between channels, self-forwards aside: what the scorers query."""
    from django.db.models import F

    from network.utils import channel_cutoff_q
    from webapp.models import Channel, Message

    in_target = set(Channel.objects.in_target().values_list("pk", flat=True))
    rows = (
        Message.objects.alive()
        .filter(channel_cutoff_q(), forwarded_from__isnull=False, date__isnull=False)
        .exclude(forwarded_from=F("channel"))
        .values_list("channel_id", "forwarded_from_id", "date")
        .iterator(chunk_size=20000)
    )
    return Forwards([(citer, cited, when.timestamp()) for citer, cited, when in rows], in_target)


def planted_run(
    data: Forwards, channel: int, closure: float, before_start: float, after_end: float
) -> dict[str, Any] | None:
    """One vacancy: ``channel`` closed at ``closure``, its later forwards given to the successor."""
    in_target = data.in_target
    # Orphaned amplifiers: in-target channels forwarding the vacancy in [before_start, closure).
    orphans = {
        citer
        for _when, citer in data.received_by(channel, before_start, closure, inclusive_end=False)
        if citer in in_target and citer != channel
    }
    k = len(orphans)
    if not k:
        return None

    # What each orphan forwards after the closure; the vacancy's own later posts are the successor's.
    amplifiers: dict[int, set[int]] = defaultdict(set)
    first: dict[tuple[int, int], float] = {}
    for orphan in orphans:
        for when, cited in data.made_by(orphan, closure, after_end):
            target = PLANT if cited == channel else cited
            if target == orphan or not (target in in_target or target == PLANT):
                continue
            amplifiers[target].add(orphan)
            if (orphan, target) not in first or when < first[(orphan, target)]:
                first[(orphan, target)] = when
    # candidate_rows: ranked by the orphans forwarding the channel, ties by id (the successor at the vacancy's), capped.
    ranked = sorted(amplifiers, key=lambda target: (-len(amplifiers[target]), channel if target == PLANT else target))[
        :CAP
    ]
    if PLANT not in ranked:
        return {"k": k, "candidates": len(ranked), "found": 0, "capped": int(PLANT in amplifiers)}

    forwarded_before = {
        (orphan, cited)
        for orphan in orphans
        for _when, cited in data.made_by(orphan, before_start, closure, inclusive_end=False)
    }
    scores: dict[str, dict[int, float]] = {name: {} for name in SCORES}
    vacancy_sources = {cited for _when, cited in data.made_by(channel, before_start, closure, inclusive_end=False)}
    for candidate in ranked:
        adopters = amplifiers[candidate]
        scores["A"][candidate] = round(len(adopters) / k, 3)
        scores["N"][candidate] = round(sum(1 for o in adopters if (o, candidate) not in forwarded_before) / k, 3)
        delays = [max(0.0, (first[(orphan, candidate)] - closure) / DAY) for orphan in adopters]
        scores["T"][candidate] = round((len(adopters) / k) / (1 + (sum(delays) / len(delays)) / DISCOUNT_DAYS), 3)
        # Neighbour-set Equivalence: the in-target channels forwarding the candidate after the closure against the
        # orphans, and the candidate's sources after it against the vacancy's before.
        source = channel if candidate == PLANT else candidate
        citers = {c for _when, c in data.received_by(source, closure, after_end) if c in in_target and c != source}
        sources = {cited for _when, cited in data.made_by(source, closure, after_end)}
        if candidate == PLANT:
            sources.discard(channel)
        cos_in = len(orphans & citers) / math.sqrt(len(orphans) * len(citers)) if citers else 0.0
        cos_out = (
            len(vacancy_sources & sources) / math.sqrt(len(vacancy_sources) * len(sources))
            if vacancy_sources and sources
            else 0.0
        )
        scores["SE"][candidate] = round(0.5 * cos_in + 0.5 * cos_out, 3)

    result: dict[str, Any] = {
        "k": k,
        "candidates": len(ranked),
        "found": 1,
        "capped": 0,
        "sources": len(vacancy_sources),
        "plant_amps": len(amplifiers[PLANT]),
    }
    for name, values in scores.items():
        own = values[PLANT]
        above = sum(1 for value in values.values() if value > own)
        tied = sum(1 for value in values.values() if value == own)
        result[f"mid_{name}"] = above + (tied + 1) / 2
    return result


def all_runs(data: Forwards) -> list[dict[str, Any]]:
    in_target = data.in_target
    channels = sorted(
        c
        for c in in_target
        if len({citer for _w, citer in data.by_cited.get(c, []) if citer in in_target and citer != c}) >= 2
    )
    runs = []
    for channel in channels:
        cited_at = [when for when, citer in data.by_cited[channel] if citer in in_target and citer != channel]
        for cut in CUTS:
            moment = cited_at[int(cut * (len(cited_at) - 1))]
            closure = math.floor(moment / DAY) * DAY + DAY  # the day after a citation: a closure is a day boundary
            for months in MONTHS_BEFORE:
                for days in DAYS_AFTER:
                    after_end = closure + days * DAY
                    if after_end > data.end:
                        continue
                    run = planted_run(data, channel, closure, closure - months * MONTH, after_end)
                    if run is not None:
                        runs.append(
                            {**run, "channel": channel, "cut": cut, "months_before": months, "days_after": days}
                        )
    return runs


# ── reading the runs ──────────────────────────────────────────────────────────────────────────────────────


def best_place(run: dict[str, Any]) -> float:
    return min(run[f"mid_{name}"] for name in SCORES) if run["found"] else math.inf


def row(runs: list[dict[str, Any]]) -> str:
    n = len(runs)
    shares = [sum(r["found"] for r in runs) / n, sum(r["capped"] for r in runs) / n]
    shares += [sum(1 for r in runs if r["found"] and r[f"mid_{name}"] <= 3) / n for name in SCORES]
    shares += [sum(1 for r in runs if best_place(r) <= 1) / n, sum(1 for r in runs if best_place(r) <= 3) / n]
    return f"{n:>6} {len({r['channel'] for r in runs}):>5} " + " ".join(f"{share:>6.2f}" for share in shares)


HEAD = (
    f"{'runs':>6} {'chan.':>5} {'found':>6} {'capped':>6} "
    + " ".join(f"{name + ' ≤3':>6}" for name in SCORES)
    + f" {'any 1':>6} {'any ≤3':>6}"
)


def tables(runs: list[dict[str, Any]]) -> None:
    print("\nBy orphaned amplifiers, with at least 182 days observed after the closure")
    print("  found = the successor is among the candidates; capped = it was forwarded and the cap left it out;")
    print("  A, N, T, SE ≤3 = it is in the first three on that score; any = on the best of the four\n")
    print(f"{'orphans':>9} {HEAD}")
    long = [run for run in runs if run["days_after"] >= 182]
    for low, high in ((1, 2), (3, 4), (5, 6), (7, 8), (9, 10), (11, 12), (13, 15), (16, 19), (20, 29), (30, 10**9)):
        chosen = [run for run in long if low <= run["k"] <= high]
        if chosen:
            print(f"{(f'{low}-{high}' if high < 10**9 else f'{low}+'):>9} {row(chosen)}")
    for least in (8, 10):
        print(f"\nBy days observed after the closure, with at least {least} orphaned amplifiers\n")
        print(f"{'days':>9} {HEAD}")
        for days in DAYS_AFTER:
            chosen = [run for run in runs if run["k"] >= least and run["days_after"] == days]
            if chosen:
                print(f"{days:>9} {row(chosen)}")


def thresholds(runs: list[dict[str, Any]], draws: int, seed: int) -> None:
    """Where the chance of finding the successor passes a level, by the number of orphans: a logistic fit on
    log k over the runs observed two months or more, with a bootstrap over the channels."""
    import numpy as np

    chosen = [run for run in runs if run["days_after"] >= 61]
    channel = np.array([run["channel"] for run in chosen])
    log_k = np.log(np.array([run["k"] for run in chosen], dtype=float))

    def fit(x: Any, y: Any) -> Any:
        design, beta = np.column_stack([np.ones_like(x), x]), np.zeros(2)
        for _ in range(50):
            p = 1 / (1 + np.exp(-design @ beta))
            weight = p * (1 - p)
            beta = beta + np.linalg.solve(design.T @ (design * weight[:, None]) + 1e-9 * np.eye(2), design.T @ (y - p))
        return beta

    def k_at(beta: Any, level: float) -> float:
        return math.exp((math.log(level / (1 - level)) - beta[0]) / beta[1])

    outcomes = {
        "first on some score": (np.array([float(best_place(run) <= 1) for run in chosen]), (0.5,)),
        "in the first three on some score": (np.array([float(best_place(run) <= 3) for run in chosen]), (0.66, 0.75)),
        "among the candidates": (np.array([float(run["found"]) for run in chosen]), (0.8,)),
    }
    rng = np.random.default_rng(seed)
    ids = np.unique(channel)
    members = {c: np.flatnonzero(channel == c) for c in ids}
    print(f"\nOrphaned amplifiers at which the chance passes a level ({len(chosen)} runs observed 61 days or more)\n")
    for name, (outcome, levels) in outcomes.items():
        estimate = fit(log_k, outcome)
        resampled = []
        for _ in range(draws):
            picked = np.concatenate([members[c] for c in rng.choice(ids, size=len(ids), replace=True)])
            resampled.append(fit(log_k[picked], outcome[picked]))
        for level in levels:
            low, high = np.percentile([k_at(beta, level) for beta in resampled], [2.5, 97.5])
            print(
                f"  {name}: {level:.2f} at {k_at(estimate, level):.1f} orphans (95% over the channels: {low:.1f} to {high:.1f})"
            )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--csv", help="write every run to this file")
    parser.add_argument("--bootstrap", type=int, default=400, help="resamplings of the channels (default 400)")
    parser.add_argument("--seed", type=int, default=1)
    args = parser.parse_args()
    _setup.project()

    data = load()
    forwards = sum(len(entries) for entries in data.by_citer.values())
    print(f"{len(data.in_target)} in-target channels, {forwards} forwards between channels")
    runs = all_runs(data)
    print(f"{len(runs)} runs over {len({run['channel'] for run in runs})} channels")
    if args.csv:
        fields = [*FIELDS, *(f"mid_{name}" for name in SCORES)]
        with open(args.csv, "w", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(runs)
    tables(runs)
    thresholds(runs, args.bootstrap, args.seed)


if __name__ == "__main__":
    main()
