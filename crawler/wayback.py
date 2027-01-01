"""Where the Wayback Machine keeps a copy of what Telegram no longer shows.

``crawl_channels --retry-lost-messages --search-wayback`` asks the Internet Archive, after Telegram, for the
public address of each post still lost (``t.me/<handle>/<id>``) and, for each lost channel of the scope, for
its page (``t.me/<handle>``) and its preview (``t.me/s/<handle>``). What is kept is the address and the date
of one capture (``webapp.models.WaybackLookup``), shown on the post card and in the channel's *History*
block. Nothing of the capture is read, nothing of it enters the database, and the graph pipeline never
sees any of this: the copy is a link for a reader to open.

The archive is asked through its availability service, one address at a time: it answers with the capture
nearest to a date. Its listing service (CDX), which would give every capture of a channel in one answer,
turns unattended clients away, so it is not used.

Which capture is kept:

* **of a post**, the one nearest to its publication, if taken between the publication and the refresh that
  found the post missing (``Message.lost_at``; the last time it was seen, for a post lost before that date
  was recorded). The nearest to the publication is the earliest that can hold the post, so when it is
  later than the loss no other is earlier;
* **of a channel**, the last one before it was found lost, as far as three questions tell
  (:func:`_channel_capture`), and never one from before Telegram says the channel was created.

A capture taken after the last time Pulpit saw the post or the channel, and before it found it missing, may
already show Telegram's notice in its place: the dates are shown side by side and the reader decides.
Handles change hands: a capture is known to be of this channel only by those dates.

An address is asked once: again only when the archive held nothing and ``RECHECK_DAYS`` have passed, since
the archive can take time to list a capture. The search is the one part of a crawl that talks to a service
other than Telegram, and it tells that service which channels and posts are looked for.
"""

from __future__ import annotations

import datetime
import json
import logging
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, NoReturn

from django.conf import settings
from django.db import IntegrityError
from django.db.models import Max, Q
from django.utils import timezone

from crawler import waits
from webapp.models import Channel, ChannelState, Message, WaybackLookup

logger = logging.getLogger(__name__)

AVAILABILITY_URL = "https://archive.org/wayback/available"
CAPTURE_URL = "https://web.archive.org/web/{timestamp}/https://{address}"

#: Seconds kept between two questions to the archive.
PACE_SECONDS = 1.0
#: Seconds the archive is given to answer one question.
TIMEOUT_SECONDS = 30
#: Questions failing one after the other that end the search for the run.
MAX_FAILURES_IN_A_ROW = 3
#: Days before an address the archive held nothing of is asked again.
RECHECK_DAYS = 30
#: The most questions one address of a lost channel takes (:func:`_channel_capture`).
CHANNEL_QUESTIONS = 3
#: A date before any capture of a Telegram address: the capture nearest to it is the first one.
EARLIEST = datetime.datetime(2013, 1, 1, tzinfo=datetime.UTC)
#: Answers that mean the archive wants no more questions from this client: the search ends at once.
REFUSALS = frozenset({403, 429})

_TIMESTAMP_FORMAT = "%Y%m%d%H%M%S"


class WaybackError(Exception):
    """One question got no usable answer: its address is left for another run."""


class WaybackUnavailable(WaybackError):
    """The archive refuses the questions or has stopped answering: the search ends for this run.

    ``partial`` is what the search it interrupted had asked and found until then.
    """

    partial: Found | None = None


@dataclass(frozen=True)
class Capture:
    """One capture of an address: when it was taken and where it is read."""

    captured_at: datetime.datetime
    url: str


@dataclass
class Found:
    """What a search asked and found; ``failed`` = addresses whose question got no answer."""

    asked: int = 0
    found: int = 0
    failed: int = 0

    def add(self, other: Found) -> None:
        self.asked += other.asked
        self.found += other.found
        self.failed += other.failed


def user_agent() -> str:
    """How the questions are signed: the program, its version and where it is described."""
    return f"Pulpit/{settings.APP_VERSION} (+{settings.REPOSITORY_URL})"


def _parse(payload: Any, address: str) -> Capture | None:
    """The capture an availability answer names, None when it names none.

    The capture's address is built here from its date and from the address asked, never taken from
    the answer: it ends up as a link on a page.
    """
    snapshots = payload.get("archived_snapshots") if isinstance(payload, dict) else None
    closest = snapshots.get("closest") if isinstance(snapshots, dict) else None
    if not isinstance(closest, dict) or not closest.get("available"):
        return None
    timestamp = str(closest.get("timestamp") or "")
    try:
        captured_at = datetime.datetime.strptime(timestamp, _TIMESTAMP_FORMAT).replace(tzinfo=datetime.UTC)
    except ValueError:
        return None
    return Capture(captured_at=captured_at, url=CAPTURE_URL.format(timestamp=timestamp, address=address))


class Wayback:
    """The questions of one run: paced, counted, and given up on when the archive stops answering."""

    def __init__(
        self,
        opener: Callable[..., Any] = urllib.request.urlopen,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._opener = opener
        self._sleep = sleep
        self._clock = clock
        self._last: float | None = None
        self._failures = 0
        self.requests = 0

    def _pace(self) -> None:
        if self._last is not None:
            left = PACE_SECONDS - (self._clock() - self._last)
            if left > 0:
                self._sleep(left)

    def closest(self, address: str, when: datetime.datetime | None = None) -> Capture | None:
        """The capture of *address* nearest to *when* (the latest one without a date), None when there is none.

        Raises :class:`WaybackError` when the question got no answer, :class:`WaybackUnavailable` when the
        archive refuses or has failed ``MAX_FAILURES_IN_A_ROW`` times running.
        """
        query = {"url": address}
        if when is not None:
            query["timestamp"] = when.astimezone(datetime.UTC).strftime(_TIMESTAMP_FORMAT)
        request = urllib.request.Request(  # noqa: S310 - a fixed https address, only the query varies
            f"{AVAILABILITY_URL}?{urllib.parse.urlencode(query)}",
            headers={"User-Agent": user_agent(), "Accept": "application/json"},
        )
        with waits.archive():
            self._pace()
            try:
                with self._opener(request, timeout=TIMEOUT_SECONDS) as response:
                    payload = json.loads(response.read().decode("utf-8", errors="replace"))
            except urllib.error.HTTPError as error:
                if error.code in REFUSALS:
                    raise WaybackUnavailable(f"it answered {error.code} to {address}") from error
                self._failed(f"it answered {error.code} to {address}", error)
            except (OSError, ValueError) as error:  # no network, a timeout, an answer that is not JSON
                self._failed(f"no answer for {address} ({type(error).__name__})", error)
            finally:
                self._last = self._clock()
                self.requests += 1
        self._failures = 0
        return _parse(payload, address)

    def _failed(self, what: str, error: Exception) -> NoReturn:
        self._failures += 1
        if self._failures >= MAX_FAILURES_IN_A_ROW:
            raise WaybackUnavailable(f"{what}; {self._failures} questions in a row went unanswered") from error
        raise WaybackError(what) from error


def _post_capture(
    wayback: Wayback, address: str, published: datetime.datetime | None, bound: datetime.datetime | None
) -> Capture | None:
    """The capture of a lost post to keep: the nearest to its publication, taken between that and *bound*.

    One question is enough: the capture nearest to the publication is the earliest taken after it, so when
    that one is later than *bound* every other is. One taken before the publication is of another channel
    that held the handle.
    """
    capture = wayback.closest(address, published or bound)
    if capture is None:
        return None
    if bound is not None and capture.captured_at > bound:
        return None
    if published is not None and capture.captured_at < published:
        return None
    return capture


def _channel_capture(
    wayback: Wayback, address: str, lost: datetime.datetime, created: datetime.datetime | None
) -> Capture | None:
    """The capture of a lost channel's address to keep: the last one before *lost*, as far as three questions tell.

    The archive names the capture nearest to a date, whichever side it is on, so a capture taken after the
    loss can hide an earlier one that is further away:

    1. the nearest to the loss is kept when it is not later than it;
    2. else no capture lies as near on the earlier side, and the nearest to the start of that empty stretch
       is the last one before the loss, unless the later one is still the nearest;
    3. in which case the nearest to the channel's creation is asked for, that is its first capture: kept if
       taken before the loss, though a later one may exist. When even the first is later than the loss, the
       archive holds none from before it.

    A capture from before *created* is of another channel that held the handle.
    """

    def kept(capture: Capture | None) -> bool:
        if capture is None or capture.captured_at > lost:
            return False
        return created is None or capture.captured_at >= created

    nearest = wayback.closest(address, lost)
    if nearest is None or kept(nearest):
        return nearest
    if nearest.captured_at > lost:
        gap = nearest.captured_at - lost
        earlier = wayback.closest(address, lost - gap - datetime.timedelta(seconds=1))
        if kept(earlier):
            return earlier
        if earlier is None or earlier.captured_at <= lost:
            return None  # the last one before the loss is from before the channel was created
    first = wayback.closest(address, created or EARLIEST)
    return first if kept(first) else None


def _settled(now: datetime.datetime) -> Q:
    """Lookups that need not be asked again: a capture was kept, or the question is recent."""
    return Q(captured_at__isnull=False) | Q(searched_at__gte=now - datetime.timedelta(days=RECHECK_DAYS))


def _record(channel: Channel, kind: str, address: str, capture: Capture | None, message_id: int | None = None) -> None:
    key = {"message_id": message_id} if message_id is not None else {"message__isnull": True, "kind": kind}
    values = {
        "kind": kind,
        "address": address,
        "searched_at": timezone.now(),
        "captured_at": capture.captured_at if capture else None,
        "capture_url": capture.url if capture else "",
    }
    if not WaybackLookup.objects.filter(channel=channel, **key).update(**values):
        WaybackLookup.objects.create(channel=channel, message_id=message_id, **values)


def lost_posts_to_ask(channel: Channel, now: datetime.datetime | None = None) -> list[dict[str, Any]]:
    """The lost posts of *channel* whose address is to be asked, oldest first."""
    settled = WaybackLookup.objects.filter(_settled(now or timezone.now()), channel=channel, message__isnull=False)
    return list(
        Message.objects.filter(channel=channel, is_lost=True)
        .exclude(pk__in=settled.values("message_id"))
        .order_by("telegram_id")
        .values("pk", "telegram_id", "date", "lost_at", "stats_refreshed_at", "_created")
    )


def search_lost_posts(
    channel: Channel,
    wayback: Wayback,
    checkpoint: Callable[[], None] | None = None,
    progress: Callable[[int, int, int], None] | None = None,
) -> Found:
    """Ask the archive for each lost post of *channel* and record what it holds.

    ``checkpoint`` runs before each question (the pause of the Operations panel), ``progress`` after it
    with (asked, to ask, found). A channel without a handle has no public address: nothing is asked.
    """
    outcome = Found()
    handle = channel.username
    if not handle:
        return outcome
    posts = lost_posts_to_ask(channel)
    for post in posts:
        if checkpoint is not None:
            checkpoint()
        address = f"t.me/{handle}/{post['telegram_id']}"
        # Found missing at ``lost_at``; before that date was recorded, only the last sighting is known.
        bound = post["lost_at"] or post["stats_refreshed_at"] or post["_created"]
        outcome.asked += 1
        try:
            capture = _post_capture(wayback, address, post["date"], bound)
        except WaybackUnavailable as error:
            outcome.failed += 1
            error.partial = outcome
            raise
        except WaybackError as error:
            logger.info("Wayback Machine: %s", error)
            outcome.failed += 1
        else:
            try:
                _record(channel, WaybackLookup.POST, address, capture, message_id=post["pk"])
            except IntegrityError:  # the post was deleted meanwhile
                capture = None
            if capture is not None:
                outcome.found += 1
        if progress is not None:
            progress(outcome.asked, len(posts), outcome.found)
    return outcome


def lost_since(channel: Channel) -> datetime.datetime | None:
    """When *channel* was first found lost: the start of its last run of lost states, None when none is recorded."""
    since = None
    for status, first_seen in channel.states.order_by("-first_seen", "-id").values_list("status", "first_seen"):
        if status != ChannelState.LOST:
            break
        since = first_seen
    return since


def search_lost_channel(channel: Channel, wayback: Wayback, checkpoint: Callable[[], None] | None = None) -> Found:
    """Ask the archive for the page and the preview of a lost *channel* and record what it holds.

    The capture wanted is the last one before the channel was found lost (:func:`_channel_capture`). Where
    the history does not date the loss (a channel lost before it was recorded), the capture nearest to the
    channel's newest stored post is kept, whichever side of the loss it is on.
    """
    outcome = Found()
    handle = channel.username
    if not handle:
        return outcome
    settled = set(
        WaybackLookup.objects.filter(_settled(timezone.now()), channel=channel, message__isnull=True).values_list(
            "kind", flat=True
        )
    )
    lost, created = lost_since(channel), channel.date
    for kind, address in ((WaybackLookup.PAGE, f"t.me/{handle}"), (WaybackLookup.PREVIEW, f"t.me/s/{handle}")):
        if kind in settled:
            continue
        if checkpoint is not None:
            checkpoint()
        outcome.asked += 1
        try:
            if lost is not None:
                capture = _channel_capture(wayback, address, lost, created)
            else:
                newest = Message.objects.filter(channel=channel).aggregate(newest=Max("date"))["newest"]
                capture = wayback.closest(address, newest)
                if capture is not None and created is not None and capture.captured_at < created:
                    capture = None
        except WaybackUnavailable as error:
            outcome.failed += 1
            error.partial = outcome
            raise
        except WaybackError as error:
            logger.info("Wayback Machine: %s", error)
            outcome.failed += 1
            continue
        _record(channel, kind, address, capture)
        if capture is not None:
            outcome.found += 1
    return outcome
