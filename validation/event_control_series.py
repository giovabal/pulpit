#!/usr/bin/env python3
"""What the environment adds to the test of an event without a scope, as its control series.

Backs docs/event-impact.md § With an environment level: the control series. An event without labels is
fitted on the in-target channels' own weekly series and, in an analysis with an environment level, a second
time with that series set against the environment's. Four cases, each on series made here:

- **nothing happens**: how often each of the two tests flags the event (the level asked is 5%);
- **the whole platform moves** at the event's week, the target and its environment by the same step: the
  series' own test sees the step, the test against the environment should not;
- **the target alone moves**: how often each test finds it;
- **the step spills over**: the environment takes half of it (it is tied to the target by construction), and
  the test against the environment reads half the step.

The two series are logs of weekly counts: each has its own noise, and both carry a common one (weeks when
the whole platform is busier), white or autocorrelated. The fits, the placebo weeks and the p-value are the
analysis' own functions.

    python validation/event_control_series.py             # about three minutes
    python validation/event_control_series.py --runs 100  # a quick look

Found when it was written, 500 pairs of series a cell, 180 weeks, a step of 1.5 standard deviations of a
series' own noise, level change, placebo p <= 0.05, over white and autocorrelated noise, without a common
noise and with one as large as a series' own: with nothing happening the series' own test flagged 5–8% of the
events and the test against the environment 6–9%; a step of the whole platform was flagged by the first for
20–73% of the events and by the second for 6–7%; a step of the target alone by 15–74% and 15–46%, the two as
often as each other where the series share a noise (45% and 46% on white noise, 15% and 15% on
autocorrelated) and the second less often where they share none (45% against 74%, 17% against 25%), having the
environment's own noise to carry; with half the step spilled over, the second read 0.71–0.80 where 1.5 was
planted and flagged 10–17%.

Synthetic series only; nothing is read from the database.
"""

from __future__ import annotations

import argparse

import _setup

WINDOW = 26
WEEKS = 180
AUTOCORRELATIONS = (0.0, 0.6)
#: Standard deviation of the noise the two series share, in units of a series' own.
COMMON = (0.0, 1.0)
STEP = 1.5
ALPHA = 0.05
#: (name, the step of the target, the step of the environment).
CASES = (
    ("nothing happens", 0.0, 0.0),
    ("the whole platform moves", STEP, STEP),
    ("the target alone moves", STEP, 0.0),
    ("half the step spills over", STEP, STEP / 2),
)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--runs", type=int, default=500, help="pairs of series drawn per cell (default 500)")
    args = parser.parse_args()
    _setup.project()

    from network import event_impact as impact

    import numpy as np

    def noise(rng: np.random.Generator, rho: float) -> np.ndarray:
        """A stationary AR(1) series of unit innovation variance."""
        values = np.zeros(WEEKS)
        values[0] = rng.normal() / np.sqrt(1 - rho**2)
        for week in range(1, WEEKS):
            values[week] = rho * values[week - 1] + rng.normal()
        return values

    def read(series: dict, center: int) -> tuple[float, bool]:
        """The level change of one design and whether its placebo p is at or under ALPHA."""
        fit = impact._fit_at(center, WINDOW, series, "share")
        shape = (center - fit["lo"], fit["hi"] - center)
        weeks = impact._placebo_weeks(shape, WEEKS, [center], WINDOW * impact.PLACEBO_EXCLUSION_FRACTION)
        placebos = [p for p in (impact._fit_at(c, WINDOW, series, "share", shape) for c in weeks) if p is not None]
        p = impact._placebo_p(fit["level"][0], [placebo["level"][0] for placebo in placebos])
        return fit["level"][0], p is not None and p <= ALPHA

    print(
        f"{args.runs} pairs of series a cell, {WEEKS} weeks, a step of {STEP} standard deviations of a series' own "
        f"noise; the level change and the share of events with placebo p <= {ALPHA}\n"
    )
    print(
        f"{'case':<28} {'rho':>4} {'common':>6} | {'own series: change':>18} {'flagged':>8} | "
        f"{'against the environment: change':>31} {'flagged':>8}"
    )
    for case, (name, target_step, environment_step) in enumerate(CASES):
        for rho in AUTOCORRELATIONS:
            for common in COMMON:
                rng = np.random.default_rng(1000 * case + 10 * int(rho * 10) + int(common))
                changes = {"own": [], "controlled": []}
                flags = {"own": 0, "controlled": 0}
                for _ in range(args.runs):
                    center = int(rng.integers(WINDOW, WEEKS - WINDOW + 1))
                    shared = common * noise(rng, rho)
                    after = (np.arange(WEEKS) >= center).astype(float)
                    target = noise(rng, rho) + shared + target_step * after
                    environment = noise(rng, rho) + shared + environment_step * after
                    for design, series in (
                        ("own", {"network": target}),
                        ("controlled", {"affected": target, "comparison": environment}),
                    ):
                        change, flagged = read(series, center)
                        changes[design].append(change)
                        flags[design] += flagged
                print(
                    f"{name:<28} {rho:>4} {common:>6} | {np.mean(changes['own']):>18.2f} "
                    f"{flags['own'] / args.runs:>8.3f} | {np.mean(changes['controlled']):>31.2f} "
                    f"{flags['controlled'] / args.runs:>8.3f}",
                    flush=True,
                )


if __name__ == "__main__":
    main()
