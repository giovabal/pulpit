#!/usr/bin/env python3
"""How often the in-time placebo test of the event impact flags an event on pure noise.

Backs docs/event-impact.md § Inference, twice:

- an event near an edge of the data is fitted on a short window; ranked against placebos with full windows its
  slope change read as unusual about half the time, against about one time in twenty with placebos cut as the
  event is (what Pulpit does);
- with its whole window in the data, the test flags a slope change 10–14% of the time on about two years of
  weeks and about 6% from three and a half years on: placebo windows a week apart share nearly all their weeks.

Weekly series of noise, white or autocorrelated, no effect planted; the fits, the placebo weeks and the p-value
are the analysis' own functions.

    python validation/event_placebo_null.py             # about six minutes
    python validation/event_placebo_null.py --runs 200  # a quick look

Synthetic series only; nothing is read from the database.
"""

from __future__ import annotations

import argparse

import _setup

WINDOW = 26
WEEKS = (100, 180, 260, 520)
AUTOCORRELATIONS = (0.0, 0.6)
ALPHA = 0.05


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--runs", type=int, default=1000, help="series drawn per cell (default 1000)")
    parser.add_argument("--after", type=int, default=10, help="weeks of data after the event near the end (default 10)")
    args = parser.parse_args()
    _setup.project()

    from network import event_impact as impact

    import numpy as np

    def flagged(
        weeks: int, rho: float, place: int | None, seed: int, cut_like_the_event: bool = True
    ) -> dict[str, float]:
        """Share of series whose event has a placebo p at or under ALPHA; ``place`` = weeks after the event,
        ``None`` = an event with its whole window in the data."""
        rng = np.random.default_rng(seed)
        hits = {"level": 0, "slope": 0}
        for _ in range(args.runs):
            noise = np.zeros(weeks)
            noise[0] = rng.normal() / np.sqrt(1 - rho**2)
            for week in range(1, weeks):
                noise[week] = rho * noise[week - 1] + rng.normal()
            center = int(rng.integers(WINDOW, weeks - WINDOW + 1)) if place is None else weeks - place
            series = {"network": noise}
            fit = impact._fit_at(center, WINDOW, series, "share")
            shape = (center - fit["lo"], fit["hi"] - center) if cut_like_the_event else (WINDOW, WINDOW)
            candidates = impact._placebo_weeks(shape, weeks, [center], WINDOW * impact.PLACEBO_EXCLUSION_FRACTION)
            placebos = [
                p for p in (impact._fit_at(c, WINDOW, series, "share", shape) for c in candidates) if p is not None
            ]
            for effect in hits:
                p = impact._placebo_p(fit[effect][0], [placebo[effect][0] for placebo in placebos])
                hits[effect] += p is not None and p <= ALPHA
        return {effect: count / args.runs for effect, count in hits.items()}

    def cell(result: dict[str, float]) -> str:
        return f"level {result['level']:.3f}  slope {result['slope']:.3f}"

    print(f"Share of {args.runs} series of noise whose event reads placebo p <= {ALPHA} (level asked: {ALPHA})\n")
    print(
        f"{'weeks':>6} {'rho':>4} | {'whole window in the data':<28} | {args.after} weeks after: {'full-window placebos':<26} | {'placebos cut as the event':<26}"
    )
    for weeks in WEEKS:
        for rho in AUTOCORRELATIONS:
            inside = flagged(weeks, rho, None, 5)
            full = flagged(weeks, rho, args.after, 6, cut_like_the_event=False)
            cut = flagged(weeks, rho, args.after, 6)
            print(f"{weeks:>6} {rho:>4} | {cell(inside):<28} | {'':<16}{cell(full):<26} | {cell(cut):<26}", flush=True)


if __name__ == "__main__":
    main()
