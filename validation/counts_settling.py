#!/usr/bin/env python3
"""How long a post's views, shares and reactions keep growing, on the project's own posts.

Backs docs/activity.md § Counts read too early and docs/calibration.md § Counts have settled, and the 45 days of
``SETTLED_AFTER_DAYS`` in ``stats/series.py``.

It is the reading of the calibration's ``counts`` check (``stats/settling.py``), over every channel collected: what
the median channel's posts have when read at each age, of what they have at 90 to 180 days. A snapshot taken before
Pulpit kept the first counts of a post holds no post read twice; ``--earlier`` takes those from older copies of the
database, where the counts a refresh has replaced since still stand.

    python validation/counts_settling.py                                    # seconds
    python validation/counts_settling.py --earlier OLDEST.sqlite3 OLDER.sqlite3

It reads the databases and writes nothing. SQLite only, as the snapshot is.
"""

from __future__ import annotations

import argparse
import multiprocessing
import os
import sqlite3

import _setup

#: Older copies of the database, oldest first; set before the readers are forked.
EARLIER: list[str] = []


def _first_counts(last: dict[int, float]):
    """``{post: (age, views, shares, reactions)}`` at its first reading in the older copies, for the posts *last*
    read at the given moments (Julian days) and read before, by a day or more."""
    found: dict[int, tuple] = {}
    ids = list(last)
    for path in EARLIER:
        connection = sqlite3.connect(f"file:{path}?mode=ro&immutable=1", uri=True)
        for start in range(0, len(ids), 500):
            chunk = ids[start : start + 500]
            for pk, read, *counts in connection.execute(
                "SELECT id, julianday(coalesce(stats_refreshed_at, _created)), "
                "julianday(coalesce(stats_refreshed_at, _created)) - julianday(date), views, coalesce(forwards, 0), "
                f"total_reactions FROM webapp_message WHERE id IN ({','.join('?' * len(chunk))}) AND views > 0",
                chunk,
            ):
                if pk not in found and last[pk] - read > 1:
                    found[pk] = tuple(counts)
        connection.close()
    return found


def _part(channel_ids: tuple[int, ...]):
    """The reading of some channels' posts, as ``stats.settling.read`` gives it."""
    from django.db.models import FloatField, Func, Q
    from django.db.models.functions import Coalesce

    from stats import series, settling
    from webapp.models import Message

    import numpy as np

    at = settling.ages(series.SETTLED_AFTER_DAYS)
    posts = settling.own_readings(Message.objects.alive().filter(channel_id__in=channel_ids, date__isnull=False))
    read = Func(Coalesce("stats_refreshed_at", "_created"), function="julianday", output_field=FloatField())
    rows = posts.annotate(read=read).filter(Q(age__lt=at.late_to) | Q(stats_refreshed_at__isnull=False))
    table = np.array(list(rows.values_list(*settling.LAST_COUNTS, "pk", "read")), dtype=float).reshape(-1, 7)
    late = table[table[:, 1] >= at.late_from]
    first = _first_counts({int(row[5]): row[6] for row in late}) if EARLIER else {}
    nothing = (np.nan,) * 4
    again = np.array([first.get(int(pk), nothing) for pk in table[:, 5]], dtype=float).reshape(-1, 4)
    ratios = settling.ratios_of(np.concatenate([table[:, :5], again], axis=1), at)
    return {"scope": "collected", "posts": len(table), "ratios": ratios}, len(first)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--earlier", nargs="+", default=[], metavar="DATABASE", help="older copies, oldest first")
    parser.add_argument("--jobs", type=int, default=min(8, max(1, (os.cpu_count() or 2) // 2)), help="readers")
    options = parser.parse_args()
    _setup.project()
    from django.db import connection

    from stats import series, settling

    EARLIER.extend(options.earlier)
    parts = [ids for scope, ids in settling.Posts.of([]).parts() if scope == "collected"]
    connection.close()  # no open connection may pass to a forked reader
    with multiprocessing.get_context("fork").Pool(options.jobs) as pool:
        read = pool.map(_part, parts, chunksize=1)
    found = settling.summarise([part for part, _twice in read], series.SETTLED_AFTER_DAYS)
    posts, twice = sum(part["posts"] for part, _twice in read), sum(count for _part, count in read)
    print(f"{posts} own posts; {twice} of them read twice, the last time at {found['late_from']} days or more")
    for row in found["rows"]:
        if row["scope"] != "collected" or not any(step["figures"]["views"]["channels"] for step in row["steps"]):
            continue
        print(f"\n{settling.WAYS[row['way']].capitalize()}: the median channel, with its 95% interval")
        for step in row["steps"]:
            cells = [
                f"{figure} {at['share']:4.0%} ({at['low']:.0%}–{at['high']:.0%})" if at["low"] is not None else figure
                for figure, at in step["figures"].items()
            ]
            channels = step["figures"]["views"]["channels"]
            print(f"  {step['from']:>3}–{step['to']:<3} days  {channels:>4} channels  " + "   ".join(cells))


if __name__ == "__main__":
    main()
