"""Where a crawl's time goes.

A crawl uses next to no processor: it waits. This module counts on what, so that the log can say it when the
run ends (``crawl_channels``, ``search_channels``: :func:`report`):

* **pacing** — the crawler's own wait before a request (``TelegramAPIClient.wait``), which keeps at least
  ``TELEGRAM_CRAWLER_GRACE_TIME`` seconds between two requests so as to stay under Telegram's limits;
* **Telegram's answers** — the time spent inside Telethon: requests, downloads, reconnections. Every Telethon
  call runs the event loop until it is answered, so it is read off the loop (:func:`watching`);
* **flood waits** — the seconds Telegram tells a client to wait. Telethon sleeps out the short ones itself
  (up to ``TELEGRAM_FLOOD_SLEEP_THRESHOLD``) and says so only in its log, which is where they are counted
  (:class:`_FloodSleeps`); a longer one raises, and the crawler sleeps it out where
  ``TELEGRAM_IGNORE_FLOODWAIT`` is off (:func:`flood_wait`).

A run that looks for lost posts in the Wayback Machine (``crawler.wayback``) also counts the time of its
questions to the archive, their own pacing included (:func:`archive`).

What is left of the run is Pulpit's own work: the database, the files, the processor.

One tally for the process (:data:`tally`), started by the command. Nothing here may stop a crawl: a hook that
cannot be set is left out, and its figure reads zero.
"""

from __future__ import annotations

import contextlib
import logging
import time
from collections.abc import Iterator
from typing import Any

from runner.resources import duration

from telethon import errors

#: What Telegram answers when it orders a client to wait, each with its ``seconds``: the errors Telethon itself
#: handles as waits (``TelegramClient._call``). The premium one, a wait a paying account would not be given, is
#: no ``FloodWaitError``: caught as that alone it passed for an ordinary error, with a traceback, no sleep and
#: no place in the run's tally. Telethon raises it once and a plain ``FloodWaitError`` for the same request after.
FLOOD_WAITS: tuple[type[Exception], ...] = (
    errors.FloodWaitError,
    errors.FloodPremiumWaitError,
    errors.SlowModeWaitError,
    errors.FloodTestPhoneWaitError,
)

#: The logger Telethon tells its own flood-wait sleeps on, and how such a record's message ends
#: (``telethon.client.users._fmt_flood``: ``Sleeping%s for %ds (%s) on %s flood wait``, the seconds second
#: among the arguments). ``crawler.tests`` checks both against the installed Telethon.
TELETHON_LOGGER = "telethon.client.users"
FLOOD_SLEEP_MESSAGE = "flood wait"


class Tally:
    """The seconds of a run by what they were spent on."""

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.started = time.monotonic()
        self.pacing_seconds = 0.0
        self.pacings = 0
        #: Inside Telethon, the flood waits it slept out included.
        self.telethon_seconds = 0.0
        #: Every flood wait: Telethon's own sleeps and the crawler's.
        self.flood_seconds = 0.0
        self.floods = 0
        self.slept_by_telethon = 0.0
        #: Asking the Wayback Machine: the wait before each question and the archive's answer.
        self.archive_seconds = 0.0
        self.archive_requests = 0

    @property
    def answer_seconds(self) -> float:
        """Waiting for Telegram to answer: the time inside Telethon that was not a flood wait."""
        return max(0.0, self.telethon_seconds - self.slept_by_telethon)

    @property
    def counted(self) -> bool:
        """Whether the run talked to Telegram, or to the archive, at all."""
        return bool(self.pacings or self.floods or self.telethon_seconds or self.archive_requests)


tally = Tally()


def start() -> Tally:
    """Begin a run: everything counted before is forgotten."""
    tally.reset()
    return tally


@contextlib.contextmanager
def pacing() -> Iterator[None]:
    """Around the crawler's own wait before a request."""
    started = time.monotonic()
    try:
        yield
    finally:
        tally.pacing_seconds += time.monotonic() - started
        tally.pacings += 1


@contextlib.contextmanager
def flood_wait() -> Iterator[None]:
    """Around the sleep that follows a flood wait too long for Telethon to sleep out itself."""
    started = time.monotonic()
    try:
        yield
    finally:
        tally.flood_seconds += time.monotonic() - started
        tally.floods += 1


@contextlib.contextmanager
def archive() -> Iterator[None]:
    """Around one question to the Wayback Machine, the wait before it included."""
    started = time.monotonic()
    try:
        yield
    finally:
        tally.archive_seconds += time.monotonic() - started
        tally.archive_requests += 1


class _FloodSleeps(logging.Filter):
    """Counts the flood waits Telethon sleeps out itself, from the record it logs before each, and lets
    through only what the logger let through before it was made to speak (``floor``)."""

    def __init__(self, floor: int) -> None:
        super().__init__()
        self.floor = floor

    def filter(self, record: logging.LogRecord) -> bool:
        with contextlib.suppress(Exception):  # a record of another shape is not ours to count
            if str(record.msg).endswith(FLOOD_SLEEP_MESSAGE) and isinstance(record.args, tuple):
                seconds = float(record.args[1])
                tally.flood_seconds += seconds
                tally.slept_by_telethon += seconds
                tally.floods += 1
        return record.levelno >= self.floor


def _time_loop(loop: Any) -> bool:
    """Count the time ``loop`` is run for; False where it could not be arranged."""
    run = getattr(loop, "run_until_complete", None)
    if run is None:
        return False

    def timed(future: Any) -> Any:
        started = time.monotonic()
        try:
            return run(future)
        finally:
            tally.telethon_seconds += time.monotonic() - started

    try:
        loop.run_until_complete = timed
    except Exception:  # a loop that takes no attribute: its time reads zero
        return False
    return True


@contextlib.contextmanager
def watching(loop: Any) -> Iterator[None]:
    """For the block, count the time spent in Telethon — ``loop`` is the event loop its calls run on — and
    the flood waits it sleeps out. Both are undone on the way out."""
    logger = logging.getLogger(TELETHON_LOGGER)
    level, floor = logger.level, logger.getEffectiveLevel()
    sleeps = _FloodSleeps(floor)
    logger.addFilter(sleeps)
    if floor > logging.INFO:
        # Telethon tells its sleeps at INFO: the logger must make the record for the filter to see it. The
        # filter then drops what was not shown before.
        logger.setLevel(logging.INFO)
    timed = _time_loop(loop)
    try:
        yield
    finally:
        logger.removeFilter(sleeps)
        logger.setLevel(level)
        if timed:
            with contextlib.suppress(Exception):
                del loop.run_until_complete


def _count(number: int, noun: str) -> str:
    return f"{number:,} {noun}{'' if number == 1 else 's'}"


def report(paused: float = 0.0) -> str | None:
    """``Where the time went: 26 min 10 s pacing the requests to Telegram (1,256 waits), 2 min 30 s waiting
    for Telegram's answers, no flood wait, 2 min 8 s in Pulpit's own work.`` — ``None`` for a run that never
    talked to Telegram. ``paused`` is the time the run was paused from the Operations panel, which is none of
    the others; a run that asked the Wayback Machine says for how long (``… asking the Wayback Machine
    (N questions)``). Worded so that the panel's keyword colouring leaves the line plain."""
    if not tally.counted:
        return None
    total = time.monotonic() - tally.started
    answers = tally.answer_seconds
    own = max(0.0, total - tally.pacing_seconds - answers - tally.flood_seconds - tally.archive_seconds - paused)
    parts = [
        f"{duration(tally.pacing_seconds)} pacing the requests to Telegram ({_count(tally.pacings, 'wait')})",
        f"{duration(answers)} waiting for Telegram's answers",
        f"{duration(tally.flood_seconds)} in flood waits ({tally.floods:,})" if tally.floods else "no flood wait",
    ]
    if tally.archive_requests:
        asked = _count(tally.archive_requests, "question")
        parts.append(f"{duration(tally.archive_seconds)} asking the Wayback Machine ({asked})")
    if paused >= 1:
        parts.append(f"{duration(paused)} paused")
    parts.append(f"{duration(own)} in Pulpit's own work")
    return f"Where the time went: {', '.join(parts)}."
