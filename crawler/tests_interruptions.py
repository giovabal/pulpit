"""What a crawl keeps when Telegram interrupts it, and what it asks for afterwards: a failed download, a dropped
connection, a flood wait on an emoji's file, a restriction notice, replies never fetched, a wiped channel."""

import datetime
import io
import shutil
import tempfile
import types
from typing import Any
from unittest.mock import MagicMock, patch
from zoneinfo import ZoneInfo

from django.test import TestCase, override_settings
from django.utils import timezone

from crawler import channel_crawler
from crawler.channel_crawler import ChannelCrawler
from crawler.management.commands.crawl_channels import Command, ProgressPrinter
from crawler.reference_resolver import ReferenceResolver
from crawler.tests import _GET_CMD, _crawl_opts, _make_api_client
from webapp.models import Channel, Label, LabelGroup, LabelParent, Message, MessageReaction
from webapp.test_helpers import attribute, label_group, make_channel, make_label

from telethon import errors
from telethon.tl.types import ReactionEmoji

TOS_NOTICE = "This channel can’t be displayed because it violated Telegram's Terms of Service."


def _utc(*parts: int) -> datetime.datetime:
    return datetime.datetime(*parts, tzinfo=datetime.timezone.utc)


def _served(msg_id: int, date: datetime.datetime, text: str = "text", **overrides: Any) -> Any:
    fields: dict[str, Any] = {
        "id": msg_id,
        "date": date,
        "message": text,
        "entities": [],
        "media": None,
        "replies": None,
        "factcheck": None,
        "reactions": None,
        "pinned": False,
        "views": 5,
        "forwards": 0,
        "edit_date": None,
    }
    return types.SimpleNamespace(**(fields | overrides))


def _run_crawl(
    configure: Any, out: io.StringIO | None = None, api: Any = None, **options: Any
) -> tuple[MagicMock, str]:
    """``crawl_channels`` with a mocked crawler, set up by *configure*, and a mocked Telegram client, set up by
    *api* when given: ``(the crawler, the output)``."""
    from django.core.management import call_command

    out = out or io.StringIO()
    crawler = MagicMock()
    configure(crawler)
    with (
        patch(f"{_GET_CMD}.TelegramClient") as client,
        patch(f"{_GET_CMD}.TelegramAPIClient") as api_client,
        patch(f"{_GET_CMD}.ChannelCrawler", return_value=crawler),
        patch(f"{_GET_CMD}.MediaHandler"),
        patch(f"{_GET_CMD}.ReferenceResolver"),
    ):
        client.return_value.start.return_value.__enter__ = MagicMock(return_value=MagicMock())
        client.return_value.start.return_value.__exit__ = MagicMock(return_value=False)
        if api is not None:
            api(api_client.return_value)
        call_command("crawl_channels", channel_types="CHANNEL", stdout=out, stderr=io.StringIO(), **options)
    return crawler, out.getvalue()


@override_settings(IGNORE_FLOODWAIT=True)
class FixMissingMediaFailedDownloadTests(TestCase):
    """A download that fails costs its file; what would fail every file after it ends the pass, never the run."""

    def setUp(self) -> None:
        org = make_label("Org")
        self.channels = [make_channel(telegram_id=n, label=org) for n in (1, 2)]
        for channel in self.channels:
            for msg_id in (10, 11, 12):
                Message.objects.create(channel=channel, telegram_id=msg_id, media_type="photo")
        self.api_client = _make_api_client()
        self.api_client.reconnect.return_value = False  # a connection that is gone stays gone
        self.api_client.client.get_messages.side_effect = lambda entity, ids: [
            MagicMock(id=msg_id, peer_id=MagicMock()) for msg_id in ids
        ]
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def _run(self, *outcomes: Any) -> tuple[int, str]:
        """The pass with one outcome per picture asked for: ``(pictures asked for, the output)``."""
        command = Command(stdout=io.StringIO())
        with patch(f"{_GET_CMD}.MediaHandler") as handler:
            download = handler.return_value.download_message_picture
            download.side_effect = list(outcomes)
            command._fix_missing_media(
                Channel.objects.all(),
                self.api_client,
                self.tmp,
                ProgressPrinter(command.stdout, total=2),
                _crawl_opts(fix_missing_media=True, download_images=True),
            )
            return download.call_count, command.stdout.getvalue()

    def test_a_flood_wait_or_a_lost_connection_ends_the_pass(self) -> None:
        # Until a flood wait is over Telethon refuses every download itself, and a connection it gave up on
        # stays down: no file after the failed one can be saved, in this channel or the next.
        for error in (
            errors.FloodWaitError(request=None, capture=300),
            errors.FloodPremiumWaitError(request=None, capture=300),
            ConnectionError("Connection to Telegram failed 5 time(s)"),
        ):
            with self.subTest(type(error).__name__):
                self.api_client.client.get_messages.reset_mock()
                asked, output = self._run(1, error, 1, 1, 1)
                self.assertEqual(asked, 2)
                self.assertEqual(self.api_client.client.get_messages.call_count, 1)  # the second channel is not asked
                self.assertIn("Stopped downloading missing media:", output)
                self.assertIn("1 file(s) saved", output)
                self.assertIn("5 skipped", output)

    @override_settings(IGNORE_FLOODWAIT=False, TELEGRAM_FLOODWAIT_SLEEP_SECONDS=900)
    def test_a_flood_wait_slept_out_leaves_the_batch_and_goes_on(self) -> None:
        with patch(f"{_GET_CMD}.sleep") as slept:
            asked, output = self._run(1, errors.FloodWaitError(request=None, capture=300), 1, 1, 1)
        slept.assert_called_once_with(900)
        self.assertEqual(asked, 5)  # two of the first channel, the three of the second
        self.assertIn("4 file(s) saved", output)
        self.assertIn("2 skipped", output)
        self.assertNotIn("Stopped downloading", output)

    def test_a_connection_made_again_leaves_the_batch_and_goes_on(self) -> None:
        self.api_client.reconnect.return_value = True
        asked, output = self._run(1, ConnectionError("Cannot send requests while disconnected"), 1, 1, 1)
        self.assertEqual(asked, 5)  # two of the first channel, the three of the second
        self.assertIn("4 file(s) saved", output)
        self.assertIn("2 skipped", output)
        self.assertNotIn("Stopped downloading", output)

    def test_any_other_error_costs_one_file(self) -> None:
        asked, output = self._run(1, RuntimeError("odd file"), 1, 1, 1, 1)
        self.assertEqual(asked, 6)
        self.assertIn("5 file(s) saved", output)
        self.assertIn("1 skipped", output)

    def test_the_same_error_file_after_file_ends_the_pass(self) -> None:
        # A full disk fails every file: five in a row are enough to know, where each one was tried before.
        asked, output = self._run(1, *[OSError(28, "No space left on device")] * 5)
        self.assertEqual(asked, 6)
        self.assertIn("Stopped downloading missing media: 5 downloads failed one after the other", output)
        self.assertIn("1 file(s) saved", output)
        self.assertIn("5 skipped", output)

    def test_failures_between_files_that_download_do_not_add_up(self) -> None:
        failed = RuntimeError("odd file")
        asked, output = self._run(failed, failed, 1, failed, failed, failed)
        self.assertEqual(asked, 6)
        self.assertNotIn("Stopped downloading", output)
        self.assertIn("1 file(s) saved", output)

    def test_a_connection_gone_before_the_files_ends_the_pass(self) -> None:
        self.api_client.client.get_messages.side_effect = ConnectionError("Cannot send requests while disconnected")
        asked, output = self._run()
        self.assertEqual((asked, self.api_client.client.get_messages.call_count), (0, 1))
        self.assertIn("Stopped downloading missing media: the connection to Telegram is gone", output)
        self.assertIn("6 skipped", output)


class RetryReferencesInterruptedTests(TestCase):
    def setUp(self) -> None:
        self.channel = make_channel(telegram_id=1, label=make_label("Org"))

    def test_a_dropped_connection_keeps_every_reference_and_is_asked_once(self) -> None:
        api_client = _make_api_client()
        api_client.client.get_entity.side_effect = ConnectionError("dropped")
        for msg_id, handle in ((1, "first_one"), (2, "second_one")):
            Message.objects.create(channel=self.channel, telegram_id=msg_id, missing_references=handle)

        ReferenceResolver(api_client).get_missing_references()

        self.assertEqual(api_client.client.get_entity.call_count, 1)
        self.assertEqual(
            sorted(Message.objects.values_list("missing_references", flat=True)), ["first_one", "second_one"]
        )

    def test_telegram_failing_every_try_is_not_a_name_nobody_holds(self) -> None:
        # Telethon gives up on a request Telegram fails each time with a bare ValueError, the class it raises
        # for a name nobody holds: read as that, an outage marked every handle it met as dead.
        api_client = _make_api_client()
        api_client.client.get_entity.side_effect = ValueError("Request was unsuccessful 6 time(s)")
        for msg_id, handle in ((1, "first_one"), (2, "second_one")):
            Message.objects.create(channel=self.channel, telegram_id=msg_id, missing_references=handle)
        resolver = ReferenceResolver(api_client)

        resolver.get_missing_references()

        self.assertEqual(api_client.client.get_entity.call_count, 1)
        self.assertEqual(
            sorted(Message.objects.values_list("missing_references", flat=True)), ["first_one", "second_one"]
        )
        self.assertEqual(resolver._answers, {})

    def test_a_lost_connection_is_made_again_before_the_next_lookup(self) -> None:
        # Once Telethon gives a connection up every lookup fails at once: waiting a minute cannot help.
        api_client = _make_api_client()
        api_client.client.get_entity.side_effect = ConnectionError("Cannot send requests while disconnected")
        resolver = ReferenceResolver(api_client)
        self.assertEqual(resolver._resolve_one("first_one"), (None, True))

        resolver.reference_resolution_paused_until = None  # the pause is over, the connection is not back
        api_client.reconnect.return_value = False
        self.assertEqual(resolver._resolve_one("first_one"), (None, True))
        self.assertEqual(api_client.client.get_entity.call_count, 1)  # no lookup was sent
        self.assertTrue(resolver.is_paused())

        resolver.reference_resolution_paused_until = None
        api_client.reconnect.return_value = True
        api_client.client.get_entity.side_effect = ValueError('No user has "first_one" as username')
        self.assertEqual(resolver._resolve_one("first_one"), (None, False))
        self.assertEqual(api_client.client.get_entity.call_count, 2)

    def test_a_connection_lost_for_good_stops_asking_telegram_and_the_run_fails(self) -> None:
        from django.core.management.base import CommandError

        make_channel(telegram_id=2, label=Label.objects.get(name="Org"))
        seen: dict[str, MagicMock] = {}

        def api(api_client: MagicMock) -> None:
            api_client.reconnect.return_value = False
            seen["api"] = api_client

        def configure(crawler: MagicMock) -> None:
            def dropped(*args: Any, **kwargs: Any) -> None:
                seen["api"].client.is_connected.return_value = False  # Telethon gave the connection up
                raise ConnectionError("Cannot send requests while disconnected")

            crawler.get_channel.side_effect = dropped
            seen["crawler"] = crawler

        out = io.StringIO()
        with self.assertRaises(CommandError) as failed:
            _run_crawl(configure, out=out, api=api, get_new_messages=True, in_degrees=True)

        self.assertIn("could not be made again", str(failed.exception))
        self.assertEqual(seen["crawler"].get_channel.call_count, 1)  # the second channel is not asked
        output = out.getvalue()
        self.assertIn("Stopped asking Telegram", output)
        self.assertNotIn("Crawl complete.", output)
        self.assertIn("Refreshing degrees", output)  # what does not need Telegram is still done

    def test_a_connection_made_again_lets_the_crawl_go_on(self) -> None:
        make_channel(telegram_id=2, label=Label.objects.get(name="Org"))
        seen: dict[str, MagicMock] = {}

        def api(api_client: MagicMock) -> None:
            def connect_again() -> bool:
                api_client.client.is_connected.return_value = True
                return True

            api_client.reconnect.side_effect = connect_again
            seen["api"] = api_client

        def configure(crawler: MagicMock) -> None:
            def dropped_once(*args: Any, **kwargs: Any) -> int:
                if crawler.get_channel.call_count == 1:
                    seen["api"].client.is_connected.return_value = False
                    raise ConnectionError("Cannot send requests while disconnected")
                return 0

            crawler.get_channel.side_effect = dropped_once

        crawler, output = _run_crawl(configure, api=api, get_new_messages=True)
        self.assertEqual(crawler.get_channel.call_count, 2)
        self.assertEqual(seen["api"].reconnect.call_count, 1)
        self.assertIn("Crawl complete.", output)

    def test_a_name_nobody_holds_is_still_final(self) -> None:
        api_client = _make_api_client()
        api_client.client.get_entity.side_effect = ValueError('No user has "first_one" as username')
        Message.objects.create(channel=self.channel, telegram_id=1, missing_references="first_one")
        ReferenceResolver(api_client).get_missing_references()
        self.assertEqual(Message.objects.get().missing_references, "!first_one")

    def test_a_failure_of_the_pass_does_not_stop_the_ones_after_it(self) -> None:
        def configure(crawler: MagicMock) -> None:
            crawler.get_missing_references.side_effect = RuntimeError("odd")

        Message.objects.create(channel=self.channel, telegram_id=1, missing_references="first_one")
        with patch.object(Command, "_fix_missing_media") as fix_missing_media:
            _, output = _run_crawl(configure, retry_references=True, fix_missing_media=True)
        fix_missing_media.assert_called_once()
        self.assertIn("Stopped retrying message references: odd", output)
        self.assertIn("Crawl complete.", output)


@override_settings(IGNORE_FLOODWAIT=True)
class EveryKindOfFloodWaitTests(TestCase):
    """A wait Telegram orders is handled as one whatever its kind: the premium one is no ``FloodWaitError``."""

    WAITS = (
        errors.FloodWaitError(request=None, capture=300),
        errors.FloodPremiumWaitError(request=None, capture=300),
    )

    def setUp(self) -> None:
        self.channel = make_channel(telegram_id=1, label=make_label("Org"))

    def test_the_kinds_are_those_the_library_itself_waits_for(self) -> None:
        import inspect

        from crawler import waits

        import telethon.client.users

        handled = inspect.getsource(telethon.client.users.UserMethods._call)
        for kind in waits.FLOOD_WAITS:
            self.assertIn(f"errors.{kind.__name__}", handled)
            self.assertEqual(kind(request=None, capture=7).seconds, 7)
        self.assertFalse(issubclass(errors.FloodPremiumWaitError, errors.FloodWaitError))

    def test_a_channel_s_crawl_is_skipped_as_for_a_flood_wait(self) -> None:
        for wait in self.WAITS:
            with self.subTest(type(wait).__name__):

                def configure(crawler: MagicMock, wait: Exception = wait) -> None:
                    crawler.get_channel.side_effect = wait

                with self.assertNoLogs("crawler.management.commands.crawl_channels", level="ERROR"):
                    _, output = _run_crawl(configure, get_new_messages=True)
                self.assertIn("due to flood wait", output)
                self.assertNotIn("Error crawling channel", output)

    def test_a_step_of_a_channel_is_left_as_for_a_flood_wait(self) -> None:
        from crawler.management.commands.crawl_channels import per_channel_step

        for wait in self.WAITS:
            with self.subTest(type(wait).__name__):
                command = Command(stdout=io.StringIO())
                printer = ProgressPrinter(command.stdout, total=1)
                with per_channel_step(command.stdout, command.style, printer, action="fetching replies", channel="C"):
                    raise wait
                self.assertIn("Flood wait fetching replies for C", command.stdout.getvalue())

    def test_the_lookups_pause_for_the_seconds_asked(self) -> None:
        for wait in self.WAITS:
            with self.subTest(type(wait).__name__):
                api_client = _make_api_client()
                api_client.client.get_entity.side_effect = wait
                resolver = ReferenceResolver(api_client)
                self.assertEqual(resolver._resolve_one("first_one"), (None, True))
                self.assertTrue(resolver.is_paused())
                self.assertFalse(resolver._connection_lost)
                self.assertEqual(resolver._answers, {})


class RefreshMessageStatsTests(TestCase):
    def setUp(self) -> None:
        self.channel = make_channel(telegram_id=1, label=make_label("Org"))
        self.api_client = _make_api_client()
        self.api_client.wait_time = 0
        self.crawler = ChannelCrawler(self.api_client, MagicMock(), MagicMock())

    def _refresh(self, *served: Any, **options: Any) -> None:
        self.api_client.client.iter_messages.return_value = iter(served)
        self.crawler.refresh_message_stats(self.channel, MagicMock(), **options)

    def test_a_restriction_notice_keeps_the_stored_reactions(self) -> None:
        date = _utc(2024, 2, 1, 12)
        message = Message.objects.create(
            channel=self.channel, telegram_id=6, date=date, message="real text", total_reactions=40
        )
        MessageReaction.objects.create(message=message, emoji="🔥", count=40)

        self._refresh(_served(6, date, TOS_NOTICE))
        message.refresh_from_db()
        self.assertEqual((message.total_reactions, message.reactions.get().count), (40, 40))

        fewer = types.SimpleNamespace(results=[types.SimpleNamespace(reaction=ReactionEmoji(emoticon="🔥"), count=38)])
        self._refresh(_served(6, date, "real text", reactions=fewer))
        message.refresh_from_db()
        self.assertEqual((message.total_reactions, message.reactions.get().count), (38, 38))

    def _reactions(self, count: int) -> Any:
        return types.SimpleNamespace(
            results=[types.SimpleNamespace(reaction=ReactionEmoji(emoticon="🔥"), count=count)]
        )

    def test_a_notice_that_comes_with_reactions_is_believed(self) -> None:
        date = _utc(2024, 2, 1, 12)
        message = Message.objects.create(channel=self.channel, telegram_id=6, date=date, message="real text")
        MessageReaction.objects.create(message=message, emoji="🔥", count=40)
        self._refresh(_served(6, date, TOS_NOTICE, reactions=self._reactions(55)))
        self.assertEqual(message.reactions.get().count, 55)

    def test_a_post_whose_own_text_reads_like_a_notice_is_refreshed_like_any_other(self) -> None:
        # What Telegram stores for a media kind it does not serve, and any post that begins as its notices do.
        date = _utc(2024, 2, 1, 12)
        for msg_id, text in (
            (6, "This message is not supported by your version"),
            (7, "Unfortunately, this channel moves"),
        ):
            message = Message.objects.create(channel=self.channel, telegram_id=msg_id, date=date, message=text)
            MessageReaction.objects.create(message=message, emoji="🔥", count=5)
            self._refresh(_served(msg_id, date, text, reactions=self._reactions(50)))
            self.assertEqual(message.reactions.get().count, 50)
            self._refresh(_served(msg_id, date, text))
            self.assertFalse(message.reactions.exists())

    def test_a_notice_takes_back_neither_the_pin_nor_the_edit_date(self) -> None:
        date, edited = _utc(2024, 2, 1, 12), _utc(2024, 2, 2, 9)
        message = Message.objects.create(
            channel=self.channel, telegram_id=6, date=date, message="real text", pinned=True, edit_date=edited, views=9
        )
        self._refresh(_served(6, date, TOS_NOTICE))
        message.refresh_from_db()
        self.assertEqual((message.pinned, message.edit_date, message.message), (True, edited, "real text"))
        self.assertIsNotNone(message.stats_refreshed_at)
        # The post itself, served again, is believed.
        self._refresh(_served(6, date, "real text"))
        message.refresh_from_db()
        self.assertEqual((message.pinned, message.edit_date), (False, None))

    def test_the_date_window_is_made_of_local_days(self) -> None:
        with timezone.override(ZoneInfo("Europe/Rome")):
            first = _utc(2023, 12, 31, 23, 30)  # 00:30 on 1 January in Rome
            after = _utc(2024, 6, 30, 22, 30)  # 00:30 on 1 July in Rome
            for msg_id, date in ((1, first), (2, after)):
                Message.objects.create(channel=self.channel, telegram_id=msg_id, date=date, message="text", views=1)
            self._refresh(
                _served(2, after),
                _served(1, first),
                min_date=datetime.date(2024, 1, 1),
                max_date=datetime.date(2024, 6, 30),
            )
        self.assertEqual(dict(Message.objects.values_list("telegram_id", "views")), {1: 5, 2: 1})

    def test_more_lost_posts_than_a_query_takes_are_all_marked(self) -> None:
        date = _utc(2024, 2, 1, 12)
        for msg_id in range(1, 8):
            Message.objects.create(channel=self.channel, telegram_id=msg_id, date=date, message="text")
        with patch.object(channel_crawler, "LOST_BATCH_SIZE", 2):
            self._refresh(_served(7, date))
        self.assertEqual(Message.objects.filter(is_lost=True, lost_at__isnull=False).count(), 6)
        self.assertFalse(Message.objects.get(telegram_id=7).is_lost)


class InheritParentLabelsTests(TestCase):
    """A linked chat seen for the first time takes the parent's current label of every group."""

    def setUp(self) -> None:
        self.parent = make_channel(telegram_id=1)
        self.linked = make_channel(telegram_id=2)

    def _inherited(self) -> list[tuple[str, datetime.date | None, datetime.date | None]]:
        ChannelCrawler._inherit_parent_labels(self.parent, self.linked)
        return sorted(self.linked.channel_labels.values_list("label__name", "start", "end"))

    def test_the_labels_below_a_container_primary_group_are_copied(self) -> None:
        LabelGroup.objects.update(is_primary=False)  # the migrations make one
        continents = LabelGroup.objects.create(name="Continent", is_primary=True, is_container=True)
        europe = Label.objects.create(group=continents, name="Europe")
        italy = make_label("Italy", group=label_group("Nation", is_primary=False))
        LabelParent.objects.create(label=italy, parent=europe)
        attribute(self.parent, italy, datetime.date(2024, 1, 1))

        self.assertEqual(self._inherited(), [("Italy", datetime.date(2024, 1, 1), None)])
        self.assertEqual(self.linked.current_label, europe)

    def test_one_period_of_a_partition_and_every_active_one_of_another_group(self) -> None:
        nation = label_group("Nation")
        attribute(self.parent, make_label("Italy", group=nation), None, datetime.date(2020, 12, 31))
        attribute(self.parent, make_label("France", group=nation), datetime.date(2021, 1, 1))
        topics = label_group("Topic", is_partition=False, is_primary=False)
        attribute(self.parent, make_label("Sport", group=topics))
        attribute(self.parent, make_label("Music", group=topics))
        attribute(self.parent, make_label("Old", group=topics), None, datetime.date(2020, 1, 1))

        self.assertEqual([name for name, _start, _end in self._inherited()], ["France", "Music", "Sport"])


class RepliesNeverFetchedTests(TestCase):
    """``--get-new-messages --fetch-replies`` asks for the posts whose replies were never fetched, wherever they lie."""

    def setUp(self) -> None:
        self.channel = make_channel(telegram_id=1, label=make_label("Org"), linked_chat_id=5)

    def _fetch(self, answers: Any = None, **options: Any) -> list[int]:
        """The posts asked, in order; *answers* maps a post to the error Telegram answers it with."""
        api_client = _make_api_client()

        def answer(entity: Any, reply_to: int, **kwargs: Any) -> list:
            if reply_to in (answers or {}):
                raise answers[reply_to]
            return []

        api_client.client.iter_messages.side_effect = answer
        ChannelCrawler(api_client, MagicMock(), MagicMock()).fetch_channel_replies(self.channel, **options)
        return [call.kwargs["reply_to"] for call in api_client.client.iter_messages.call_args_list]

    def _asked(self, **options: Any) -> list[int]:
        for msg_id, fetched in ((1, False), (2, True), (3, False)):
            Message.objects.create(channel=self.channel, telegram_id=msg_id, replies=2, replies_fetched=fetched)
        return sorted(self._fetch(**options))

    def test_of_the_older_posts_only_those_a_page_reads(self) -> None:
        # In target from 2024: the posts of 2022 and a deleted one are read by no page; a post stored in this
        # run (above the newest one stored before it) is asked whatever its date, as it always was.
        self.channel.channel_labels.update(start=datetime.date(2024, 1, 1))
        posts = ((1, _utc(2022, 5, 1), False), (2, _utc(2024, 5, 1), False), (3, _utc(2024, 5, 2), True))
        for msg_id, date, lost in (*posts, (9, _utc(2022, 6, 1), False)):
            Message.objects.create(channel=self.channel, telegram_id=msg_id, date=date, replies=2, is_lost=lost)
        self.assertEqual(self._fetch(only_unfetched=True, new_above=8), [9, 2])
        self.assertEqual(self._fetch(only_unfetched=True, new_above=9), [])

    def test_a_post_telegram_refuses_is_asked_once(self) -> None:
        for msg_id in (1, 2, 3, 4):
            Message.objects.create(channel=self.channel, telegram_id=msg_id, replies=2)
        answers = {
            3: errors.rpcerrorlist.ChannelPrivateError(request=None),
            2: errors.RPCError(request=None, message="INTERNAL", code=500),
        }
        self.assertEqual(self._fetch(answers, only_unfetched=True), [4, 3, 2, 1])
        # The refused one is not asked again; the one Telegram failed on is.
        self.assertEqual(self._fetch(answers, only_unfetched=True), [2])
        self.assertEqual(self._fetch(only_unfetched=False), [4, 3, 2, 1])  # a refresh asks for every post

    def test_refusals_one_after_the_other_end_the_channel_s_pass(self) -> None:
        for msg_id in range(1, 8):
            Message.objects.create(channel=self.channel, telegram_id=msg_id, replies=2)
        refused = dict.fromkeys(range(1, 8), errors.rpcerrorlist.ChannelPrivateError(request=None))
        self.assertEqual(self._fetch(refused, only_unfetched=True), [7, 6, 5])
        self.assertEqual(self._fetch(refused, only_unfetched=True), [4, 3, 2])

    def test_a_pause_is_possible_between_two_posts(self) -> None:
        for msg_id in (1, 2):
            Message.objects.create(channel=self.channel, telegram_id=msg_id, replies=2)
        checkpoint = MagicMock()
        self._fetch(only_unfetched=True, checkpoint=checkpoint)
        self.assertEqual(checkpoint.call_count, 2)

    def test_only_unfetched(self) -> None:
        self.assertEqual(self._asked(only_unfetched=True), [1, 3])
        self.assertFalse(Message.objects.filter(replies_fetched=False).exists())

    def test_every_post_without_it(self) -> None:
        self.assertEqual(self._asked(), [1, 2, 3])

    def test_what_the_command_asks_for(self) -> None:
        def configure(crawler: MagicMock) -> None:
            crawler.get_channel.return_value = 40  # the newest post stored before the run

        def bounds(**options: Any) -> list[tuple]:
            crawler, _ = _run_crawl(configure, fetch_replies=True, **options)
            return [
                (
                    call.kwargs["min_telegram_id"],
                    call.kwargs["max_telegram_id"],
                    call.kwargs["only_unfetched"],
                    call.kwargs["new_above"],
                )
                for call in crawler.fetch_channel_replies.call_args_list
            ]

        self.assertEqual(bounds(get_new_messages=True), [(None, None, True, 40)])
        # A refresh asks again for every post stored before the run: none is asked for twice.
        self.assertEqual(
            bounds(get_new_messages=True, refresh_messages_stats=True),
            [(41, None, True, 40), (None, 40, False, None)],
        )
        self.assertEqual(bounds(), [(None, None, False, None)])
