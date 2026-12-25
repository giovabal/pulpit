#!/usr/bin/env python3
"""What the three starts and the re-linking change in the temporal communities, on the project's own timeline.

Backs docs/community-detection.md § Leiden temporal: the table of the fits by coupling (the usual start alone
against the three starts with re-linking), the sentence on a quarterly timeline, and the figures of *Choosing
ω* (how many channels keep their community from one period to the next, and what the best partitions are
worth where the fits divide between the starts).

``LEIDEN_TEMPORAL`` optimises one quality over all the periods at once. From Leiden's own start, every channel
alone in every period, the optimiser stops far from the best partition; each fit is therefore the best of three
starts, re-linked across the periods and optimised again (``community.detect_leiden_temporal``). The script runs
the detection both ways on the periods of the export's timeline — as it is, and with the usual start alone and
no re-linking, which is what ``TEMPORAL_STARTS = ("singletons",)`` and ``TEMPORAL_RELINK_ROUNDS = 0`` leave —
at each coupling of ``--couplings``, and on a quarterly timeline at ``--quarterly``. For each it prints the fit
summary an export records, the time it took, the share of the channels present in two consecutive periods that
keep their community, and how the best partitions compare.

    python validation/temporal_starts.py --like-export NAME          # half an hour on 12 processors

Read on a real corpus of seven yearly periods (707 channel-years), 100 fits. With the three starts and the
re-linking the stability across the periods went from 0.54 to 0.92 at ω = 0.25, 0.49 to 0.91 at 0.5, 0.45 to 0.85
at 1, 0.62 to 0.76 at 2 and 0.64 to 0.75 at 5; the fits came from the periods' own partitions at weak couplings
(100, 100 and 98 of them) and divided between the starts at ω = 2 (24 / 57 / 19), where the eight best partitions
were within 0.16% of one another in quality and agreed at 0.69 to 0.92. 58% of the channels kept their
community from one year to the next at ω = 0.5, 86% at 2, 93% at 5. On 27 quarterly periods at ω = 0.5 the
stability went from 0.50 to 0.84 across the periods and from 0.84 to 0.94 within them. A yearly detection took
about five minutes against half a minute with the usual start alone, the quarterly one half an hour against
five minutes. With twenty runs behind each computed start in place of ten (``--start-runs 20 --yearly-only
--couplings 0.5``) the stability across the periods read 0.94 where it reads 0.91.

The figures are those of the network the script is run on. It builds the network of every period as an analysis
would (reading the database) and writes nothing.
"""

from __future__ import annotations

import argparse
import multiprocessing
import os
import time

import _setup

#: The best partitions compared with one another where the fits divide between the starts.
BEST = 8

#: What every worker reads, set before the pool is made (the workers are forked).
_STATE: dict = {}


def detection(task: tuple[str, float, bool]) -> dict:
    """One detection: on the periods of ``timeline``, at coupling ``omega``, with the three starts and the
    re-linking (``three``) or with the usual start alone."""
    from itertools import combinations

    from network import community

    from sklearn.metrics import adjusted_rand_score

    timeline, omega, three = task
    kept = (community.TEMPORAL_STARTS, community.TEMPORAL_RELINK_ROUNDS, community._select_best_run)
    start_runs = community.TEMPORAL_START_RUNS
    community.TEMPORAL_START_RUNS = _STATE.get("start_runs") or start_runs
    fits: list = []

    def remembered(runs, **arguments):
        fits.extend(runs)
        return kept[2](runs, **arguments)

    community._select_best_run = remembered
    if not three:
        community.TEMPORAL_STARTS = ("singletons",)
        community.TEMPORAL_RELINK_ROUNDS = 0
    summary: dict = {}
    began = time.monotonic()
    try:
        per_period, _plurality, _palette = community.detect_leiden_temporal(
            _STATE["graphs"][timeline], _STATE["palette"], None, omega, diagnostics_out=summary
        )
    finally:
        community.TEMPORAL_STARTS, community.TEMPORAL_RELINK_ROUNDS, community._select_best_run = kept
        community.TEMPORAL_START_RUNS = start_runs
    periods = list(per_period)
    same = both = 0
    for before, after in zip(periods, periods[1:], strict=False):
        for channel, group in per_period[before].items():
            if channel in per_period[after]:
                both += 1
                same += per_period[after][channel] == group
    top = sorted(fits, key=lambda fit: -fit[0])[:BEST]
    agreements = [float(adjusted_rand_score(a[1], b[1])) for a, b in combinations(top, 2)]
    return {
        "task": task,
        "summary": summary,
        "seconds": time.monotonic() - began,
        "kept": same / both if both else None,
        "top_spread": (top[0][0] - top[-1][0]) / abs(top[0][0]) if top else None,
        "top_agree": (min(agreements), max(agreements)) if agreements else None,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--like-export", required=True, help="build the network with the options of exports/NAME")
    parser.add_argument("--couplings", type=float, nargs="+", default=[0.25, 0.5, 1, 2, 5], help="the couplings ω")
    parser.add_argument("--quarterly", type=float, default=0.5, help="the coupling read on a quarterly timeline")
    parser.add_argument(
        "--start-runs", type=int, default=None, help="runs behind each computed start (default: the detector's)"
    )
    parser.add_argument("--yearly-only", action="store_true", help="leave the quarterly timeline out")
    parser.add_argument("--jobs", type=int, default=max(1, (os.cpu_count() or 2) // 2), help="worker processes")
    args = parser.parse_args()

    _setup.project()
    from django.conf import settings
    from django.db import connections

    from network.management.commands import calibrate, structural_analysis

    def period_graphs(step: str) -> dict:
        command = calibrate.Command()
        given = ["--like-export", args.like_export, "--timeline-step", step]
        options = vars(command.create_parser("manage.py", "calibrate").parse_args(given))
        opts = command._analysis_options(command._graph_options(options))
        periods = structural_analysis._timeline_periods(
            opts.timeline_step, opts.timeline_window, opts.start_date, opts.end_date
        )
        built = {period.key: command._analysis._build_period_graph(opts, period) for period in periods}
        return {key: graph for key, graph in built.items() if graph is not None and graph.number_of_edges()}

    graphs = {"year": period_graphs("year")}
    if not args.yearly_only:
        graphs["quarter"] = period_graphs("quarter")
    connections.close_all()
    for timeline, built in graphs.items():
        print(
            f"{timeline}: {len(built)} periods with a tie, {sum(g.number_of_nodes() for g in built.values())} "
            f"channel-periods"
        )
    _STATE.update(graphs=graphs, palette=settings.COMMUNITY_PALETTE, start_runs=args.start_runs)
    if args.start_runs:
        print(f"Each computed start is the best of {args.start_runs} runs")

    tasks = [("year", omega, three) for omega in args.couplings for three in (False, True)]
    if not args.yearly_only:
        tasks += [("quarter", args.quarterly, three) for three in (False, True)]
    with multiprocessing.get_context("fork").Pool(min(args.jobs, len(tasks))) as pool:
        read = {result["task"]: result for result in pool.map(detection, tasks, chunksize=1)}

    def pair(timeline: str, omega: float, key: str, digits: int) -> str:
        alone, three = (read[(timeline, omega, flag)]["summary"].get(key) for flag in (False, True))
        return f"{alone:.{digits}f} → {three:.{digits}f}"

    for timeline, couplings in (("year", args.couplings), ("quarter", [args.quarterly])):
        if timeline not in graphs:
            continue
        compared = read[(timeline, couplings[0], True)]["summary"].get("compared")
        print(
            f"\n{timeline}: the usual start alone → the three starts with re-linking "
            f"({read[(timeline, couplings[0], True)]['summary'].get('runs')} fits, {compared} channel-periods compared)"
        )
        print(
            f"{'ω':>6}{'best quality':>20}{'stability across':>20}{'settled across':>18}{'stability within':>20}"
            f"{'settled within':>18}{'fits by start':>18}{'seconds':>14}{'kept':>14}"
        )
        for omega in couplings:
            alone, three = read[(timeline, omega, False)], read[(timeline, omega, True)]
            starts = three["summary"].get("starts") or {}
            print(
                f"{omega:>6g}{pair(timeline, omega, 'best', 1):>20}{pair(timeline, omega, 'stability', 2):>20}"
                f"{pair(timeline, omega, 'settled', 0):>18}{pair(timeline, omega, 'stability_within', 2):>20}"
                f"{pair(timeline, omega, 'settled_within', 0):>18}"
                f"{' / '.join(str(starts.get(name, 0)) for name in ('singletons', 'periods', 'channels')):>18}"
                f"{f'{alone["seconds"]:.0f} → {three["seconds"]:.0f}':>14}"
                f"{f'{alone["kept"]:.0%} → {three["kept"]:.0%}':>14}"
            )
        print(
            f"\n  the {BEST} best partitions found with the three starts: how far apart in quality, and how they agree"
        )
        for omega in couplings:
            three = read[(timeline, omega, True)]
            low, high = three["top_agree"]
            print(
                f"  ω = {omega:g}: within {three['top_spread']:.2%} of the best in quality; they agree at {low:.2f} to {high:.2f}"
            )


if __name__ == "__main__":
    main()
