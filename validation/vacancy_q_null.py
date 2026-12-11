#!/usr/bin/env python3
"""How often a vacancy shows a "significant" candidate when its channels forward at random.

Backs docs/vacancy-analysis.md § Statistical calibration: the candidates of a vacancy are the channels its
orphaned amplifiers forwarded most, cut at a cap — a list picked by the overlap the amplifier test tests.
Corrected over that list alone, at least one candidate read q < 0.05 for 13–38% of vacancies under the test's
own null; over every channel that could have been a candidate, as Pulpit does, for about 1%. Taking the cap
away is not enough: over every channel forwarded by at least one orphan it is still 3–28%.

Under the null every channel's set of amplifiers is a uniform draw from the active channels, of a size with a
heavy tail as in a citation network; the p-value and the correction are the analysis' own functions.

    python validation/vacancy_q_null.py             # under a minute
    python validation/vacancy_q_null.py --runs 300  # a quick look

Synthetic draws only; nothing is read from the database.
"""

from __future__ import annotations

import argparse

import _setup

#: (channels, orphaned amplifiers, candidate cap)
CASES = [(388, 10, 30), (388, 20, 30), (388, 40, 30), (388, 20, 10), (1000, 20, 30), (3000, 12, 30)]
ALPHA = 0.05


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--runs", type=int, default=2000, help="vacancies drawn per row (default 2000)")
    parser.add_argument("--seed", type=int, default=7)
    args = parser.parse_args()
    _setup.project()

    from network.vacancy_analysis import _bh_adjust, _hypergeom_sf

    import numpy as np

    rng = np.random.default_rng(args.seed)
    print(
        f"Share of {args.runs} vacancies, under the null, with at least one candidate at q < {ALPHA} (level asked: {ALPHA})\n"
    )
    print(
        f"{'channels':>9} {'orphans':>8} {'cap':>4} | {'the list kept':>14} {'forwarded by an orphan':>23} {'could have been one':>20}"
    )
    for channels, orphans, cap in CASES:
        kept_any = forwarded_any = family_any = 0
        for _ in range(args.runs):
            # Heavy-tailed sizes of the amplifier sets: a median of about four, a few very large.
            sizes = np.minimum(channels, np.maximum(1, np.round(rng.lognormal(1.4, 1.2, size=channels)).astype(int)))
            overlap = rng.hypergeometric(orphans, channels - orphans, sizes)
            p = np.array([_hypergeom_sf(int(overlap[c]), channels, orphans, int(sizes[c])) for c in range(channels)])
            # candidate_rows: ranked by the orphans forwarding the channel, ties by id, cut at the cap.
            forwarded = sorted((c for c in range(channels) if overlap[c] >= 1), key=lambda c: (-overlap[c], c))
            kept = [float(p[c]) for c in forwarded[:cap]]
            if kept:
                kept_any += any(q < ALPHA for q in _bh_adjust(kept))
                forwarded_any += any(q < ALPHA for q in _bh_adjust([float(p[c]) for c in forwarded]))
                family_any += any(q < ALPHA for q in _bh_adjust(kept, family=channels))
        print(
            f"{channels:>9} {orphans:>8} {cap:>4} | {kept_any / args.runs:>14.3f} {forwarded_any / args.runs:>23.3f} "
            f"{family_any / args.runs:>20.3f}",
            flush=True,
        )
    print(
        "\nThe list kept: corrected over the capped candidates (before 0.32). Could have been one: over every channel, "
        "those not kept at p = 1 (now)."
    )


if __name__ == "__main__":
    main()
