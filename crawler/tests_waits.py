"""Where a crawl's time goes (``crawler.waits``): the pacing between requests, Telegram's answers, flood waits."""

import asyncio
import io
import itertools
import logging
from unittest.mock import AsyncMock, MagicMock, patch

from django.test import SimpleTestCase, TestCase

from crawler import waits


class _FreshTally(SimpleTestCase):
    def setUp(self) -> None:
        waits.start()
        self.addCleanup(waits.start)


class ReportTests(_FreshTally):
    def _report(self, total: float, **more) -> str | None:
        """The line of a run that has lasted ``total`` seconds."""
        with patch.object(waits.time, "monotonic", return_value=waits.tally.started + total):
            return waits.report(**more)

    def test_a_run_that_never_talked_to_telegram_says_nothing(self) -> None:
        self.assertIsNone(self._report(600))

    def test_the_line_accounts_for_the_whole_run(self) -> None:
        from runner.tasks import _classify_line

        tally = waits.tally
        tally.pacing_seconds, tally.pacings, tally.telethon_seconds = 1570.0, 1256, 150.0
        line = self._report(1848)
        self.assertEqual(
            line,
            "Where the time went: 26 min 10 s pacing the requests to Telegram (1,256 waits), 2 min 30 s waiting "
            "for Telegram's answers, no flood wait, 2 min 8 s in Pulpit's own work.",
        )
        # The Operations panel colours a line by its words: this one stays plain.
        self.assertEqual(_classify_line(line, line), "")

    def test_flood_waits_and_a_pause_are_told_apart_from_the_rest(self) -> None:
        tally = waits.tally
        tally.pacing_seconds, tally.pacings = 1.2, 1
        # Telethon slept out two flood waits itself, 45 seconds inside its own calls; a third was too long
        # for it and the crawler slept 900 seconds.
        tally.telethon_seconds, tally.slept_by_telethon = 105.0, 45.0
        tally.flood_seconds, tally.floods = 945.0, 3
        self.assertEqual(
            self._report(1806.2, paused=720.0),
            "Where the time went: 1 s pacing the requests to Telegram (1 wait), 1 min waiting for Telegram's "
            "answers, 15 min 45 s in flood waits (3), 12 min paused, 1 min 20 s in Pulpit's own work.",
        )

    def test_figures_that_overlap_never_make_a_negative_one(self) -> None:
        waits.tally.telethon_seconds, waits.tally.slept_by_telethon = 5.0, 60.0  # a sleep cut short
        waits.tally.flood_seconds, waits.tally.floods = 60.0, 1
        line = self._report(10)
        self.assertIn("0 s waiting for Telegram's answers", line)
        self.assertIn("0 s in Pulpit's own work", line)


class CountingTests(_FreshTally):
    @patch("crawler.client.sleep")
    def test_the_wait_before_a_request_is_counted_only_when_there_is_one(self, mock_sleep: MagicMock) -> None:
        from datetime import timedelta

        from django.utils import timezone

        from crawler.client import TelegramAPIClient

        client = TelegramAPIClient(MagicMock())
        client.last_call = timezone.now() - timedelta(seconds=client.wait_time + 5)
        client.wait()  # long enough since the last request: nothing to wait for
        self.assertEqual(waits.tally.pacings, 0)
        client.last_call = timezone.now()
        ticks = itertools.count(100.0, 1.25)
        with patch.object(waits.time, "monotonic", lambda: next(ticks)):
            client.wait()
        mock_sleep.assert_called_once()
        self.assertEqual((waits.tally.pacings, waits.tally.pacing_seconds), (1, 1.25))

    def test_a_flood_wait_the_crawler_sleeps_out_is_counted(self) -> None:
        ticks = itertools.count(100.0, 900.0)
        with patch.object(waits.time, "monotonic", lambda: next(ticks)), waits.flood_wait():
            pass  # sleep(settings.TELEGRAM_FLOODWAIT_SLEEP_SECONDS)
        self.assertEqual((waits.tally.floods, waits.tally.flood_seconds), (1, 900.0))
        self.assertEqual(waits.tally.slept_by_telethon, 0.0)


class WatchingTests(_FreshTally):
    def setUp(self) -> None:
        super().setUp()
        self.loop = asyncio.new_event_loop()
        self.addCleanup(self.loop.close)

    def test_the_time_the_loop_runs_is_the_time_spent_in_telethon(self) -> None:
        logger = logging.getLogger(waits.TELETHON_LOGGER)
        level, filters = logger.level, list(logger.filters)
        with waits.watching(self.loop):
            self.loop.run_until_complete(asyncio.sleep(0.03))
        self.assertGreaterEqual(waits.tally.telethon_seconds, 0.03)
        # Everything is put back: the loop's own method, the logger's level and filters.
        self.assertNotIn("run_until_complete", vars(self.loop))
        self.assertEqual((logger.level, list(logger.filters)), (level, filters))
        counted = waits.tally.telethon_seconds
        self.loop.run_until_complete(asyncio.sleep(0))
        self.assertEqual(waits.tally.telethon_seconds, counted)

    def test_a_loop_that_cannot_be_timed_is_left_alone(self) -> None:
        class Sealed:
            __slots__ = ()

            def run_until_complete(self, future):
                return "ran"

        loop = Sealed()
        with waits.watching(loop):
            self.assertEqual(loop.run_until_complete(None), "ran")
        self.assertEqual(waits.tally.telethon_seconds, 0.0)

    def test_a_flood_wait_telethon_sleeps_out_is_counted_from_its_log(self) -> None:
        """Telethon's own request path, with a connection that refuses the first request: the installed
        Telethon must still tell its sleep the way ``crawler.waits`` reads it."""
        from telethon import errors, functions
        from telethon.sessions import MemorySession
        from telethon.sync import TelegramClient

        # The test settings silence logging (logging.disable): Telethon would make no record at all.
        logging.disable(logging.NOTSET)
        self.addCleanup(logging.disable, logging.CRITICAL)
        loop = self.loop
        asyncio.set_event_loop(loop)
        self.addCleanup(asyncio.set_event_loop, None)
        client = TelegramClient(MemorySession(), 1, "0" * 32, flood_sleep_threshold=60)
        asked = []

        class Sender:
            def send(self, request, ordered=False):
                asked.append(request)
                future = loop.create_future()
                if len(asked) == 1:
                    future.set_exception(errors.FloodWaitError(request=request, capture=7))
                else:
                    future.set_result(True)
                return future

        shown: list[str] = []

        class Catch(logging.Handler):
            def emit(self, record: logging.LogRecord) -> None:
                shown.append(record.getMessage())

        catch = Catch()
        logging.getLogger().addHandler(catch)
        self.addCleanup(logging.getLogger().removeHandler, catch)
        with waits.watching(loop), patch("telethon.client.users.asyncio.sleep", new=AsyncMock()) as slept:
            answer = loop.run_until_complete(client._call(Sender(), functions.help.GetNearestDcRequest()))
        self.assertTrue(answer)
        self.assertEqual(len(asked), 2)
        slept.assert_awaited_once_with(7)
        tally = waits.tally
        self.assertEqual((tally.floods, tally.flood_seconds, tally.slept_by_telethon), (1, 7.0, 7.0))
        # Counted, not shown: Telethon's logger says no more than it did before.
        self.assertEqual(shown, [])


class CommandLineTests(TestCase):
    """Both commands end their log with the line, however the run ends."""

    def setUp(self) -> None:
        self.addCleanup(waits.start)

    @staticmethod
    def _a_run_that_fails(*args, **options) -> None:
        with waits.pacing():
            pass
        raise RuntimeError("the run broke")

    def _check(self, command: str, target: str) -> None:
        from django.core.management import call_command

        out = io.StringIO()
        with patch(target, side_effect=self._a_run_that_fails), self.assertRaisesMessage(RuntimeError, "the run broke"):
            call_command(command, stdout=out, stderr=io.StringIO())
        self.assertRegex(out.getvalue().strip().splitlines()[-1], r"^Where the time went: .+ \(1 wait\), .+\.$")

    def test_crawl_channels(self) -> None:
        self._check("crawl_channels", "crawler.management.commands.crawl_channels.Command._handle")

    def test_search_channels(self) -> None:
        self._check("search_channels", "crawler.management.commands.search_channels.Command._handle")

    def test_a_run_without_telegram_adds_no_line(self) -> None:
        from django.core.management import call_command

        out = io.StringIO()
        with patch("crawler.management.commands.search_channels.Command._handle"):
            call_command("search_channels", stdout=out, stderr=io.StringIO())
        self.assertNotIn("Where the time went", out.getvalue())
