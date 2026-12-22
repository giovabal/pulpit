#!/usr/bin/env python3
"""How well the Writing style score finds a channel's own hand, on the project's own corpus.

Backs docs/vacancy-analysis.md § Score S, *How well it finds a channel's own hand*: the table by the words in
each half, and the simulated vacancies read through the scorer.

Labelled successors are the real test of the score; before there are any, it can be checked the standard way of
authorship verification: is a text closer to another text of the same author than to the texts of others? Two
checks, both on each channel's own writing as the score reads it (its posts with no forward header, inside its
in-target periods, less every post that pastes an earlier post of another channel).

**Split in time.** Every channel's own posts are put in order and cut where half its words are written. The
earlier half is compared with the later half of every channel (``stylometry.style_similarities``, the score's
own comparison), and the channel's own later half is ranked among them: first among itself and 30 other
channels drawn at random, and first among all. The channels are grouped by the words of their shorter half.

**Simulated vacancies.** A channel is "closed" on the day half its own posts are written. Its writing in the
before-window is the vacancy's; its own posts after the closure are given to a channel that does not exist,
hidden among the channels writing in the after-window, and the scorer ranks it (``vacancy_analysis._scores_style``
itself, windows of ``--months-before`` and ``--months-after``; the posts are relabelled as the scorer reads them,
before it looks for pasted text, so a later post repeating an earlier one of the same channel is dropped as a
re-upload would be). Read on every channel with enough words on both sides of its closure.

    python validation/style_own_hand.py                       # two minutes on 22 processors
    python validation/style_own_hand.py --vacancies 40        # the split, and 40 simulated vacancies
    python validation/style_own_hand.py --ngram 4 --vacancies 0      # another choice, the split alone
    python validation/style_own_hand.py --no-distortion --vacancies 0

Read on a real corpus (36,327 own posts of 375 channels, 715 of them pasted and left out; 226 channels with 100
words or more in each half): the own later half ranked first among 31 for 71% of the channels with 100 to 200
words in the shorter half, 84% with 200 to 300, 73% with 300 to 500, 93% with 500 to 1,000 and 94% above; among
all 226, 33%, 55%, 50%, 64% and 77%. From the score's floor of 200 words on, 89% and 66%; with character
4-grams 82% and 62%, without the distortion 85% and 68%. Of 162 simulated vacancies the hidden successor ranked
first in 125, in the first three in 146, in the first five in 151 (mean reciprocal rank 0.84), among a median of
134 channels.

The figures are those of the corpus the script is run on. It reads the database (the text of the channels' own
posts, with their channel and date) and writes nothing to it.
"""

from __future__ import annotations

import argparse
import datetime
import multiprocessing
import os
import random
import statistics

import _setup

#: The groups of channels, by the words of the shorter of their two halves.
BANDS = ((100, 200), (200, 300), (300, 500), (500, 1000), (1000, None))
#: Channels a channel's own later half is ranked among, itself included, in the first reading.
AMONG = 31
#: The id of the channel that does not exist.
HIDDEN = -1

#: What every worker reads, set before the pool is made (the workers are forked).
_STATE: dict = {}


def split_rank(channel: int) -> tuple[int, int, int]:
    """``(channel, place of its own later half among AMONG channels, place among all)``."""
    from network.stylometry import style_similarities

    early, late = _STATE["early"], _STATE["late"]

    def place(documents: dict[int, str]) -> int:
        similarities = style_similarities(early[channel], documents)
        return 1 + sum(1 for value in similarities.values() if value > similarities[channel])

    others = [other for other in late if other != channel]
    drawn = random.Random(_STATE["seed"] * 1_000_003 + channel).sample(others, min(AMONG - 1, len(others)))
    few = {channel: late[channel], **{other: late[other] for other in drawn}}
    return channel, place(few), place(late)


def simulated_vacancy(task: tuple[int, datetime.date]) -> tuple[int, dict | None, dict]:
    """The hidden successor's place when *channel* is closed on *closure*: ``(channel, its row, the column's
    facts)``."""
    from network import vacancy_analysis

    channel, closure = task
    months_before, months_after = _STATE["months"]
    zone = vacancy_analysis.WINDOW_TIMEZONE
    before_start = datetime.datetime.combine(
        vacancy_analysis._shift_months(closure, -months_before), datetime.time.min, tzinfo=zone
    )
    closure_dt = datetime.datetime.combine(closure, datetime.time.min, tzinfo=zone)
    after_end = datetime.datetime.combine(
        vacancy_analysis._shift_months(closure, months_after), datetime.time.max, tzinfo=zone
    )
    search = vacancy_analysis.find_near_copies

    def relabelled(rows, **arguments):
        """The channel's posts from the closure on become the hidden channel's, in the list the scorer goes on
        to read."""
        for position, (message_id, channel_id, date, text) in enumerate(rows):
            if channel_id == channel and date >= closure_dt:
                rows[position] = (message_id, HIDDEN, date, text)
        return search(rows, **arguments)

    vacancy_analysis.find_near_copies = relabelled
    try:
        scores, info = vacancy_analysis._scores_style(channel, [HIDDEN], before_start, closure_dt, after_end)
    finally:
        vacancy_analysis.find_near_copies = search
    return channel, scores[HIDDEN], info


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--months-before", type=int, default=12, help="before-window of a simulated vacancy")
    parser.add_argument("--months-after", type=int, default=24, help="after-window of a simulated vacancy")
    parser.add_argument("--vacancies", type=int, default=None, help="simulated vacancies read (default: all)")
    parser.add_argument("--ngram", type=int, default=None, help="another length of character n-grams")
    parser.add_argument("--no-distortion", action="store_true", help="profiles of the text as written")
    parser.add_argument("--jobs", type=int, default=max(1, (os.cpu_count() or 2) // 2), help="worker processes")
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    _setup.project()
    from django.db import connections

    from network import stylometry, vacancy_analysis
    from network.near_copies import find_near_copies, original_text_q
    from network.stylometry import STYLE_MIN_WORDS, normalise, word_count
    from network.utils import channel_cutoff_q
    from webapp.models import Message

    # Another choice than the score's own, to see what it was preferred to: set before the workers are made.
    if args.ngram:
        counted = stylometry.profile
        stylometry.profile = lambda text, n=args.ngram: counted(text, args.ngram)
        print(f"Character {args.ngram}-grams in place of the score's {stylometry.STYLE_NGRAM}-grams")
    if args.no_distortion:
        stylometry.distort = lambda text, kept: text
        print("Profiles of the text as written, without the distortion")

    rows = list(
        Message.objects.alive()
        .filter(channel_cutoff_q(), original_text_q())
        .order_by("date", "id")
        .values_list("id", "channel_id", "date", "message")
    )
    connections.close_all()
    pasted = {link.copy_id for link in find_near_copies(rows) if link.copy_channel_id != link.origin_channel_id}
    posts: dict[int, list[tuple[datetime.datetime, str, int]]] = {}
    for message_id, channel_id, date, text in rows:
        if message_id not in pasted:
            text = normalise(text)
            posts.setdefault(channel_id, []).append((date, text, word_count(text)))
    print(
        f"{len(rows)} own posts of {len(posts)} channels, {len(pasted)} of them pasted from another channel and "
        f"left out"
    )

    # ── split in time ──
    early: dict[int, str] = {}
    late: dict[int, str] = {}
    shorter: dict[int, int] = {}
    for channel, own in posts.items():
        words = sum(count for _date, _text, count in own)
        written, cut = 0, 0
        for cut, (_date, _text, count) in enumerate(own, start=1):  # noqa: B007
            written += count
            if written >= words / 2:
                break
        first, second = own[:cut], own[cut:]
        size = min(sum(count for *_, count in first), sum(count for *_, count in second))
        if size >= BANDS[0][0]:
            early[channel] = "\n".join(text for _date, text, _count in first)
            late[channel] = "\n".join(text for _date, text, _count in second)
            shorter[channel] = size
    _STATE.update(early=early, late=late, seed=args.seed, months=(args.months_before, args.months_after))

    # ── simulated vacancies: the day half the channel's posts are written ──
    zone = vacancy_analysis.WINDOW_TIMEZONE
    closures: list[tuple[int, datetime.date]] = []
    for channel, own in sorted(posts.items()):
        closure = own[len(own) // 2][0].astimezone(zone).date()
        start = vacancy_analysis._shift_months(closure, -args.months_before)
        end = vacancy_analysis._shift_months(closure, args.months_after)
        before = sum(count for date, _text, count in own if start <= date.astimezone(zone).date() < closure)
        after = sum(count for date, _text, count in own if closure <= date.astimezone(zone).date() <= end)
        if before >= STYLE_MIN_WORDS and after >= STYLE_MIN_WORDS:
            closures.append((channel, closure))
    if args.vacancies is not None:
        closures = sorted(random.Random(args.seed).sample(closures, min(args.vacancies, len(closures))))

    with multiprocessing.get_context("fork").Pool(args.jobs) as pool:
        places = pool.map(split_rank, sorted(early), chunksize=1)
        simulated = pool.map(simulated_vacancy, closures, chunksize=1)

    print(
        f"\nSplit in time: {len(early)} channels with {BANDS[0][0]} words or more in each half; a channel's own "
        f"later half ranked first"
    )
    print(f"{'words in the shorter half':>28}{'channels':>10}{f'among {AMONG}':>12}{f'among all {len(early)}':>16}")
    for low, high in BANDS:
        members = [row for row in places if low <= shorter[row[0]] and (high is None or shorter[row[0]] < high)]
        if not members:
            continue
        label = f"{low:,}–{high:,}" if high else f"{low:,} and more"
        few = sum(1 for _channel, place, _all in members if place == 1) / len(members)
        every = sum(1 for _channel, _few, place in members if place == 1) / len(members)
        print(f"{label:>28}{len(members):>10}{few:>12.0%}{every:>16.0%}")
    from_floor = [row for row in places if shorter[row[0]] >= STYLE_MIN_WORDS]
    if from_floor:
        print(
            f"{f'{STYLE_MIN_WORDS:,} and more (the floor)':>28}{len(from_floor):>10}"
            f"{sum(1 for row in from_floor if row[1] == 1) / len(from_floor):>12.0%}"
            f"{sum(1 for row in from_floor if row[2] == 1) / len(from_floor):>16.0%}"
        )
    print(f"Chance is {1 / AMONG:.0%} among {AMONG} and {1 / len(early):.1%} among all.")

    if args.vacancies == 0:
        return
    ranked = [(row["rank"], info["compared"]) for _channel, row, info in simulated if row and row["rank"]]
    print(
        f"\nSimulated vacancies ({args.months_before} months before, {args.months_after} after): {len(closures)} "
        f"channels with {STYLE_MIN_WORDS} words on both sides of the day half their posts are written; "
        f"{len(ranked)} with a place (the others: fewer than {vacancy_analysis.STYLE_MIN_COMPARED} channels "
        f"compared, or too few words once the pasted posts are out)"
    )
    if ranked:
        ranks = [rank for rank, _compared in ranked]
        print(
            f"  the hidden successor ranked first {sum(1 for r in ranks if r == 1)} times, in the first three "
            f"{sum(1 for r in ranks if r <= 3)}, in the first five {sum(1 for r in ranks if r <= 5)}, of "
            f"{len(ranks)}; mean reciprocal rank {statistics.fmean(1 / r for r in ranks):.2f}; median number of "
            f"channels compared {statistics.median(compared for _rank, compared in ranked):.0f}"
        )


if __name__ == "__main__":
    main()
