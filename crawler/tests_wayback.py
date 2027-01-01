"""Lost posts and lost channels looked for in the Wayback Machine (crawler/wayback.py).

No test here reaches the archive: its answers are stood in for.
"""

import datetime
import io
import json
import urllib.error
from typing import Any
from unittest.mock import MagicMock, patch
from urllib.parse import parse_qs, urlparse

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from crawler import history, waits, wayback
from crawler.management.commands.crawl_channels import Command, ProgressPrinter
from crawler.tests import _crawl_opts
from webapp.models import Channel, Message, WaybackLookup
from webapp.test_helpers import make_channel, make_label


def _at(day: int, month: int = 3, year: int = 2025) -> datetime.datetime:
    return datetime.datetime(year, month, day, 12, 0, tzinfo=datetime.UTC)


def _stamp(when: datetime.datetime) -> str:
    return when.strftime("%Y%m%d%H%M%S")


def _answer(address: str, captured: datetime.datetime | None) -> dict[str, Any]:
    """The availability service's answer for *address*: its nearest capture, or none."""
    if captured is None:
        return {"url": address, "archived_snapshots": {}}
    stamp = _stamp(captured)
    closest = {"status": "200", "available": True, "timestamp": stamp, "url": f"http://example.org/{stamp}"}
    return {"url": address, "archived_snapshots": {"closest": closest}}


class _Response:
    def __init__(self, body: bytes) -> None:
        self._body = body

    def __enter__(self) -> "_Response":
        return self

    def __exit__(self, *exc: object) -> None:
        return None

    def read(self) -> bytes:
        return self._body


class _Archive:
    """Stands in for the archive: each address has its captures, and the nearest to the date asked is told.

    ``fail`` holds what to raise for the next questions, one each, before any is answered.
    """

    def __init__(self, captures: dict[str, list[datetime.datetime]] | None = None) -> None:
        self.captures = captures or {}
        self.asked: list[tuple[str, str | None]] = []
        self.requests: list[Any] = []
        self.fail: list[Exception] = []

    def __call__(self, request: Any, timeout: float) -> _Response:
        self.requests.append(request)
        query = parse_qs(urlparse(request.full_url).query)
        address, stamp = query["url"][0], query.get("timestamp", [None])[0]
        self.asked.append((address, stamp))
        if self.fail:
            raise self.fail.pop(0)
        held = self.captures.get(address, [])
        if not held:
            return _Response(json.dumps(_answer(address, None)).encode())
        when = datetime.datetime.strptime(stamp, "%Y%m%d%H%M%S").replace(tzinfo=datetime.UTC) if stamp else max(held)
        return _Response(json.dumps(_answer(address, min(held, key=lambda taken: abs(taken - when)))).encode())

    def client(self) -> wayback.Wayback:
        return wayback.Wayback(opener=self, sleep=lambda seconds: None)


def _refusal(code: int) -> urllib.error.HTTPError:
    return urllib.error.HTTPError("https://archive.org/wayback/available", code, "refused", None, None)


class AnswerTests(SimpleTestCase):
    def test_a_capture_is_addressed_from_its_date_and_the_address_asked(self) -> None:
        capture = wayback._parse(_answer("t.me/somechan/12", _at(4)), "t.me/somechan/12")
        self.assertEqual(capture.captured_at, _at(4))
        # Never the address the answer gives: this one ends up as a link on a page.
        self.assertEqual(capture.url, "https://web.archive.org/web/20250304120000/https://t.me/somechan/12")

    def test_an_answer_without_a_capture_names_none(self) -> None:
        unavailable = _answer("t.me/somechan/12", _at(4))
        unavailable["archived_snapshots"]["closest"]["available"] = False
        undated = _answer("t.me/somechan/12", _at(4))
        undated["archived_snapshots"]["closest"]["timestamp"] = "soon"
        for payload in (_answer("t.me/somechan/12", None), unavailable, undated, {}, [], "no"):
            with self.subTest(payload=payload):
                self.assertIsNone(wayback._parse(payload, "t.me/somechan/12"))


class QuestionTests(SimpleTestCase):
    def setUp(self) -> None:
        waits.start()
        self.addCleanup(waits.start)

    def test_a_question_carries_the_address_the_date_in_utc_and_who_asks(self) -> None:
        archive = _Archive({"t.me/somechan/12": [_at(4)]})
        rome = datetime.timezone(datetime.timedelta(hours=2))
        when = datetime.datetime(2025, 3, 1, 1, 30, tzinfo=rome)

        capture = archive.client().closest("t.me/somechan/12", when)

        self.assertEqual(capture.captured_at, _at(4))
        self.assertEqual(archive.asked, [("t.me/somechan/12", "20250228233000")])
        request = archive.requests[0]
        self.assertTrue(request.full_url.startswith("https://archive.org/wayback/available?"))
        self.assertRegex(request.get_header("User-agent"), r"^Pulpit/\S+ \(\+https?://\S+\)$")

    def test_questions_are_paced_and_counted_in_the_run_s_time(self) -> None:
        now, slept = [100.0], []

        def sleep(seconds: float) -> None:
            slept.append(seconds)
            now[0] += seconds

        client = wayback.Wayback(opener=_Archive(), sleep=sleep, clock=lambda: now[0])
        client.closest("t.me/somechan/1")
        now[0] += 0.25
        client.closest("t.me/somechan/2")
        now[0] += 5
        client.closest("t.me/somechan/3")

        self.assertEqual(slept, [wayback.PACE_SECONDS - 0.25])
        self.assertEqual(waits.tally.archive_requests, 3)

    def test_a_refusal_ends_the_search_at_once(self) -> None:
        for code in sorted(wayback.REFUSALS):
            archive = _Archive()
            archive.fail = [_refusal(code)]
            with self.subTest(code=code), self.assertRaises(wayback.WaybackUnavailable):
                archive.client().closest("t.me/somechan/1")

    def test_failures_in_a_row_end_the_search_and_an_answer_starts_the_count_again(self) -> None:
        archive = _Archive()
        client = archive.client()
        archive.fail = [TimeoutError(), _refusal(502)]
        for _ in range(2):
            with self.assertRaises(wayback.WaybackError) as raised:
                client.closest("t.me/somechan/1")
            self.assertNotIsInstance(raised.exception, wayback.WaybackUnavailable)
        client.closest("t.me/somechan/1")  # answered: the two failures are forgotten

        archive.fail = [OSError("no route"), ValueError("not JSON"), TimeoutError()]
        for expected in (wayback.WaybackError, wayback.WaybackError, wayback.WaybackUnavailable):
            with self.assertRaises(expected):
                client.closest("t.me/somechan/1")

    def test_the_run_s_closing_line_tells_the_time_spent_asking(self) -> None:
        tally = waits.tally
        tally.pacing_seconds, tally.pacings, tally.telethon_seconds = 60.0, 30, 30.0
        tally.archive_seconds, tally.archive_requests = 600.0, 412
        with patch.object(waits.time, "monotonic", return_value=tally.started + 700):
            line = waits.report()
        self.assertEqual(
            line,
            "Where the time went: 1 min pacing the requests to Telegram (30 waits), 30 s waiting for Telegram's "
            "answers, no flood wait, 10 min asking the Wayback Machine (412 questions), 10 s in Pulpit's own work.",
        )


class _Corpus(TestCase):
    def setUp(self) -> None:
        self.channel = make_channel(telegram_id=1, title="Some channel", username="somechan", label=make_label("Org"))

    def _lost_post(self, telegram_id: int, channel: Channel | None = None, **fields: Any) -> Message:
        values = {"date": _at(1), "is_lost": True, "lost_at": _at(20), "message": "text"} | fields
        return Message.objects.create(channel=channel or self.channel, telegram_id=telegram_id, **values)


class LostPostTests(_Corpus):
    def test_a_capture_taken_while_the_post_was_there_is_kept(self) -> None:
        post = self._lost_post(12)
        archive = _Archive({"t.me/somechan/12": [_at(4), _at(25)]})

        found = wayback.search_lost_posts(self.channel, archive.client())

        self.assertEqual((found.asked, found.found, found.failed), (1, 1, 0))
        # Asked for the capture nearest to the publication: the earliest that can hold the post.
        self.assertEqual(archive.asked, [("t.me/somechan/12", _stamp(_at(1)))])
        copy = Message.objects.get(pk=post.pk).archived_copy
        self.assertEqual(copy.captured_at, _at(4))
        self.assertEqual(copy.capture_url, "https://web.archive.org/web/20250304120000/https://t.me/somechan/12")
        self.assertEqual((copy.kind, copy.channel_id, copy.address), ("post", self.channel.pk, "t.me/somechan/12"))

    def test_a_capture_from_after_the_loss_or_before_the_post_is_not_one(self) -> None:
        after = self._lost_post(12)
        before = self._lost_post(13)
        archive = _Archive({"t.me/somechan/12": [_at(21)], "t.me/somechan/13": [_at(27, month=2)]})

        found = wayback.search_lost_posts(self.channel, archive.client())

        self.assertEqual((found.asked, found.found), (2, 0))
        for post in (after, before):
            lookup = WaybackLookup.objects.get(message=post)
            self.assertIsNone(lookup.captured_at)
            self.assertEqual(lookup.capture_url, "")
            self.assertIsNone(Message.objects.get(pk=post.pk).archived_copy)

    def test_a_post_lost_before_the_date_was_kept_is_bounded_by_its_last_sighting(self) -> None:
        kept = self._lost_post(12, lost_at=None, stats_refreshed_at=_at(10))
        dropped = self._lost_post(13, lost_at=None, stats_refreshed_at=_at(10))
        archive = _Archive({"t.me/somechan/12": [_at(9)], "t.me/somechan/13": [_at(11)]})

        wayback.search_lost_posts(self.channel, archive.client())

        self.assertEqual(WaybackLookup.objects.get(message=kept).captured_at, _at(9))
        self.assertIsNone(WaybackLookup.objects.get(message=dropped).captured_at)

    def test_only_lost_posts_of_a_channel_with_a_handle_are_asked(self) -> None:
        Message.objects.create(channel=self.channel, telegram_id=5, date=_at(1), message="alive")
        nameless = make_channel(telegram_id=2, title="No handle")
        self._lost_post(7, channel=nameless)
        archive = _Archive()

        self.assertEqual(wayback.search_lost_posts(self.channel, archive.client()).asked, 0)
        self.assertEqual(wayback.search_lost_posts(nameless, archive.client()).asked, 0)
        self.assertEqual(archive.asked, [])

    def test_an_address_is_asked_once_and_again_only_long_after_an_empty_answer(self) -> None:
        kept = self._lost_post(12)
        empty = self._lost_post(13)
        archive = _Archive({"t.me/somechan/12": [_at(4)]})
        wayback.search_lost_posts(self.channel, archive.client())
        archive.asked.clear()

        self.assertEqual(wayback.search_lost_posts(self.channel, archive.client()).asked, 0)

        # The archive lists a capture late: the empty answer is asked again once it is old enough.
        archive.captures["t.me/somechan/13"] = [_at(5)]
        old = WaybackLookup.objects.get(message=empty).searched_at - datetime.timedelta(days=wayback.RECHECK_DAYS + 1)
        WaybackLookup.objects.filter(message__in=[kept, empty]).update(searched_at=old)

        found = wayback.search_lost_posts(self.channel, archive.client())

        self.assertEqual([address for address, _ in archive.asked], ["t.me/somechan/13"])
        self.assertEqual((found.asked, found.found), (1, 1))
        self.assertEqual(WaybackLookup.objects.filter(message=empty).count(), 1)
        self.assertEqual(WaybackLookup.objects.get(message=empty).captured_at, _at(5))

    def test_a_question_left_unanswered_is_asked_on_the_next_run(self) -> None:
        self._lost_post(12)
        self._lost_post(13)
        archive = _Archive({"t.me/somechan/12": [_at(4)], "t.me/somechan/13": [_at(4)]})
        archive.fail = [TimeoutError()]
        told: list[tuple[int, int, int]] = []

        found = wayback.search_lost_posts(
            self.channel, archive.client(), progress=lambda *numbers: told.append(numbers)
        )

        self.assertEqual((found.asked, found.found, found.failed), (2, 1, 1))
        self.assertEqual(told, [(1, 2, 0), (2, 2, 1)])
        self.assertEqual([row["telegram_id"] for row in wayback.lost_posts_to_ask(self.channel)], [12])

    def test_the_archive_refusing_stops_the_channel_and_keeps_what_was_found(self) -> None:
        self._lost_post(12)
        self._lost_post(13)
        archive = _Archive({"t.me/somechan/12": [_at(4)]})
        client, paused = archive.client(), []

        def checkpoint() -> None:
            paused.append(len(archive.asked))
            if len(archive.asked) == 1:
                archive.fail = [_refusal(429)]

        with self.assertRaises(wayback.WaybackUnavailable):
            wayback.search_lost_posts(self.channel, client, checkpoint=checkpoint)

        self.assertEqual(paused, [0, 1])  # before each question
        self.assertEqual(WaybackLookup.objects.filter(captured_at__isnull=False).count(), 1)


class LostChannelTests(_Corpus):
    def _lose(self, alive: datetime.datetime, lost: datetime.datetime) -> None:
        history.record_channel_state(self.channel, alive)
        history.record_unreachable(self.channel, history.LOST, lost)
        Channel.objects.filter(pk=self.channel.pk).update(is_lost=True)
        self.channel.refresh_from_db()

    def test_the_page_and_the_preview_are_asked_for_the_day_the_channel_was_found_lost(self) -> None:
        self._lose(alive=_at(1), lost=_at(20))
        archive = _Archive({"t.me/somechan": [_at(2, month=1), _at(18)], "t.me/s/somechan": [_at(15)]})

        found = wayback.search_lost_channel(self.channel, archive.client())

        self.assertEqual((found.asked, found.found), (2, 2))
        self.assertEqual(archive.asked, [("t.me/somechan", _stamp(_at(20))), ("t.me/s/somechan", _stamp(_at(20)))])
        kept = {row.kind: row.captured_at for row in WaybackLookup.objects.filter(channel=self.channel)}
        self.assertEqual(kept, {"page": _at(18), "preview": _at(15)})
        self.assertEqual(wayback.search_lost_channel(self.channel, archive.client()).asked, 0)

    def test_a_nearer_capture_from_after_the_loss_does_not_hide_an_earlier_one(self) -> None:
        self._lose(alive=_at(1), lost=_at(20))
        # Nearest to the loss is the capture of the 22nd, taken after it: the one of the 10th is the copy.
        archive = _Archive({"t.me/somechan": [_at(10), _at(22)]})

        wayback.search_lost_channel(self.channel, archive.client())

        page = WaybackLookup.objects.get(channel=self.channel, kind="page")
        self.assertEqual(page.captured_at, _at(10))
        # The loss, the start of the stretch without a capture before it, then the channel's first capture.
        self.assertEqual([address for address, _ in archive.asked].count("t.me/somechan"), 3)

    def test_the_last_capture_before_the_loss_is_found_from_the_start_of_the_empty_stretch(self) -> None:
        self._lose(alive=_at(1), lost=_at(20))
        archive = _Archive({"t.me/somechan": [_at(3), _at(17), _at(22)]})

        wayback.search_lost_channel(self.channel, archive.client())

        self.assertEqual(WaybackLookup.objects.get(channel=self.channel, kind="page").captured_at, _at(17))
        self.assertEqual([address for address, _ in archive.asked].count("t.me/somechan"), 2)

    def test_a_capture_from_before_the_channel_was_created_is_of_another_channel(self) -> None:
        Channel.objects.filter(pk=self.channel.pk).update(date=_at(1, month=2))
        self._lose(alive=_at(1), lost=_at(20))
        archive = _Archive({"t.me/somechan": [_at(5, month=1)], "t.me/s/somechan": [_at(5, month=1), _at(22)]})

        found = wayback.search_lost_channel(Channel.objects.get(pk=self.channel.pk), archive.client())

        self.assertEqual((found.asked, found.found), (2, 0))

    def test_a_channel_captured_only_after_its_loss_has_no_copy(self) -> None:
        self._lose(alive=_at(1), lost=_at(20))
        archive = _Archive({"t.me/somechan": [_at(22)], "t.me/s/somechan": [_at(22)]})

        found = wayback.search_lost_channel(self.channel, archive.client())

        self.assertEqual((found.asked, found.found), (2, 0))
        self.assertEqual(len(archive.asked), 2 * wayback.CHANNEL_QUESTIONS)
        self.assertFalse(WaybackLookup.objects.filter(captured_at__isnull=False).exists())

    def test_a_loss_the_history_does_not_date_keeps_the_capture_nearest_to_the_newest_post(self) -> None:
        Channel.objects.filter(pk=self.channel.pk).update(is_lost=True)
        Message.objects.create(channel=self.channel, telegram_id=5, date=_at(6), message="last one")
        archive = _Archive({"t.me/somechan": [_at(2), _at(28)]})

        wayback.search_lost_channel(self.channel, archive.client())

        self.assertEqual(archive.asked[0], ("t.me/somechan", _stamp(_at(6))))
        self.assertEqual(WaybackLookup.objects.get(kind="page").captured_at, _at(2))

    def test_the_loss_is_dated_by_the_start_of_the_last_run_of_lost_states(self) -> None:
        self.assertIsNone(wayback.lost_since(self.channel))
        history.record_channel_state(self.channel, _at(1))
        history.record_unreachable(self.channel, history.LOST, _at(5))
        history.record_reachable(self.channel, _at(8))
        self.assertIsNone(wayback.lost_since(self.channel))
        history.record_unreachable(self.channel, history.LOST, _at(20))
        history.record_unreachable(self.channel, history.LOST, _at(27))
        self.assertEqual(wayback.lost_since(self.channel), _at(20))


class CrawlOptionTests(_Corpus):
    def _command(self, archive: _Archive) -> tuple[Command, io.StringIO]:
        out = io.StringIO()
        command = Command(stdout=out, stderr=io.StringIO())
        command._wayback = archive.client()
        return command, out

    def test_the_option_needs_the_retry_of_lost_messages(self) -> None:
        with self.assertRaisesMessage(CommandError, "--search-wayback needs --retry-lost-messages"):
            call_command("crawl_channels", search_wayback=True, stdout=io.StringIO(), stderr=io.StringIO())

    def test_lost_channels_of_the_scope_are_asked_with_their_lost_posts(self) -> None:
        lost = make_channel(telegram_id=2, title="Gone", username="gonechan", is_lost=True, label=make_label("Org B"))
        make_channel(telegram_id=3, title="Gone, no handle", is_lost=True, label=make_label("Org C"))
        make_channel(telegram_id=4, title="Gone, out of scope", username="elsewhere", is_lost=True)
        make_channel(telegram_id=5, title="Private", username="closed", is_private=True, label=make_label("Org D"))
        self._lost_post(9, channel=lost)
        self._lost_post(12)
        archive = _Archive({"t.me/gonechan": [_at(2)], "t.me/gonechan/9": [_at(4)], "t.me/somechan/12": [_at(4)]})
        command, out = self._command(archive)
        printer = ProgressPrinter(command.stdout, 1)

        # The messages loop asks for the posts of the channels Telegram was asked about…
        command._search_wayback_for_channel(self.channel, 1, 1, printer)
        # …and the pass that follows for the lost channels, which that loop leaves out.
        command._search_wayback_for_lost_channels(_crawl_opts(channel_types=["CHANNEL"]), printer)

        self.assertEqual(
            sorted({address for address, _ in archive.asked}),
            ["t.me/gonechan", "t.me/gonechan/9", "t.me/s/gonechan", "t.me/somechan/12"],
        )
        log = out.getvalue()
        self.assertIn("Asking the Wayback Machine for 1 lost channel\n", log)
        self.assertIn(
            "Wayback Machine: a capture for 2 of the 2 lost posts asked and for 1 of the 2 pages of lost channels "
            "asked.",
            log,
        )

    def test_a_run_with_nothing_lost_says_so(self) -> None:
        command, out = self._command(_Archive())
        command._search_wayback_for_lost_channels(_crawl_opts(channel_types=["CHANNEL"]), ProgressPrinter(out, 1))
        self.assertEqual(out.getvalue().strip(), "Wayback Machine: nothing new to ask.")

    def test_the_archive_refusing_ends_its_search_for_the_run_not_the_run(self) -> None:
        for telegram_id, handle in ((2, "gone_a"), (3, "gone_b")):
            make_channel(telegram_id=telegram_id, title=handle, username=handle, is_lost=True, label=make_label(handle))
        self._lost_post(12)
        archive = _Archive({"t.me/somechan/12": [_at(4)]})
        command, out = self._command(archive)
        printer = ProgressPrinter(command.stdout, 1)
        command._search_wayback_for_channel(self.channel, 1, 1, printer)
        archive.fail = [_refusal(429)]

        command._search_wayback_for_lost_channels(_crawl_opts(channel_types=["CHANNEL"]), printer)

        self.assertIsNone(command._wayback)
        self.assertEqual(len(archive.asked), 2)  # the post, then the question that was refused
        log = out.getvalue()
        self.assertIn("The Wayback Machine is not answering (it answered 429 to t.me/gone_b)", log)
        self.assertIn(
            "a capture for 1 of the 1 lost posts asked and for 0 of the 1 pages of lost channels asked; "
            "1 question left for the next run.",
            log,
        )
        # Nothing more is asked of it in this run.
        command._search_wayback_for_channel(self.channel, 1, 1, printer)
        self.assertEqual(len(archive.asked), 2)


class WholeRunTests(_Corpus):
    """The option through ``crawl_channels`` itself, Telegram and the archive both stood in for."""

    def _run(self, archive: _Archive, **options: Any) -> tuple[MagicMock, str]:
        command = "crawler.management.commands.crawl_channels"
        client, out = archive.client(), io.StringIO()
        with (
            patch(f"{command}.TelegramClient") as telegram,
            patch(f"{command}.TelegramAPIClient"),
            patch(f"{command}.ChannelCrawler") as crawler_class,
            patch(f"{command}.MediaHandler"),
            patch(f"{command}.ReferenceResolver"),
            patch.object(wayback, "Wayback", return_value=client),
        ):
            crawler = crawler_class.return_value
            crawler.retry_lost_messages.return_value = (0, 1)
            crawler.resolve_custom_emoji.return_value = (0, 0)
            telegram.return_value.start.return_value.__enter__ = MagicMock(return_value=MagicMock())
            telegram.return_value.start.return_value.__exit__ = MagicMock(return_value=False)
            call_command("crawl_channels", channel_types="CHANNEL", stdout=out, stderr=io.StringIO(), **options)
        return crawler, out.getvalue()

    def setUp(self) -> None:
        super().setUp()
        make_channel(telegram_id=2, title="Gone", username="gonechan", is_lost=True, label=make_label("Org B"))
        self._lost_post(12)
        self.archive = _Archive({"t.me/somechan/12": [_at(4)], "t.me/s/gonechan": [_at(2)]})

    def test_what_telegram_does_not_return_is_asked_of_the_archive(self) -> None:
        crawler, log = self._run(self.archive, retry_lost_messages=True, search_wayback=True)

        self.assertEqual(crawler.retry_lost_messages.call_count, 1)  # the lost channel is not in the loop
        self.assertEqual(
            [address for address, _ in self.archive.asked],
            ["t.me/somechan/12", "t.me/gonechan", "t.me/s/gonechan"],
        )
        self.assertIn(
            "Wayback Machine: a capture for 1 of the 1 lost posts asked and for 1 of the 2 pages of lost channels "
            "asked.",
            log,
        )
        self.assertIn("asking the Wayback Machine (3 questions)", log)
        self.assertIn("Crawl complete.", log)
        self.assertIsNotNone(Message.objects.get(telegram_id=12).archived_copy)

    def test_the_archive_is_left_alone_without_the_option(self) -> None:
        _, log = self._run(self.archive, retry_lost_messages=True)

        self.assertEqual(self.archive.asked, [])
        self.assertNotIn("Wayback", log)
        self.assertFalse(WaybackLookup.objects.exists())


class PagesTests(_Corpus):
    def test_a_lost_post_links_its_archived_copy_under_the_details(self) -> None:
        self._lost_post(12, stats_refreshed_at=_at(10))
        url = reverse("channel-detail", kwargs={"pk": self.channel.pk}) + "?lost=include"
        self.assertNotContains(self.client.get(url), "Archived copy")

        wayback.search_lost_posts(self.channel, _Archive({"t.me/somechan/12": [_at(4)]}).client())

        response = self.client.get(url)
        self.assertContains(response, "Archived copy")
        self.assertContains(response, 'href="https://web.archive.org/web/20250304120000/https://t.me/somechan/12"')

    def test_a_lost_channel_lists_the_copies_of_its_pages_in_its_history(self) -> None:
        Channel.objects.filter(pk=self.channel.pk).update(is_lost=True)
        url = reverse("channel-detail", kwargs={"pk": self.channel.pk})
        self.assertNotContains(self.client.get(url), "Archived copies")

        archive = _Archive({"t.me/somechan": [_at(2)], "t.me/s/somechan": [_at(3)]})
        wayback.search_lost_channel(Channel.objects.get(pk=self.channel.pk), archive.client())

        response = self.client.get(url)
        self.assertContains(response, "Archived copies")
        self.assertEqual([copy.kind for copy in response.context["channel_history"]["archived"]], ["page", "preview"])
        self.assertContains(response, 'href="https://web.archive.org/web/20250303120000/https://t.me/s/somechan"')
