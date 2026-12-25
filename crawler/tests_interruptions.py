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


def _run_crawl(configure: Any, **options: Any) -> tuple[MagicMock, str]:
    """``crawl_channels`` with a mocked crawler, set up by *configure*: ``(the crawler, the output)``."""
    from django.core.management import call_command

    out = io.StringIO()
    crawler = MagicMock()
    configure(crawler)
    with (
        patch(f"{_GET_CMD}.TelegramClient") as client,
        patch(f"{_GET_CMD}.TelegramAPIClient"),
        patch(f"{_GET_CMD}.ChannelCrawler", return_value=crawler),
        patch(f"{_GET_CMD}.MediaHandler"),
        patch(f"{_GET_CMD}.ReferenceResolver"),
    ):
        client.return_value.start.return_value.__enter__ = MagicMock(return_value=MagicMock())
        client.return_value.start.return_value.__exit__ = MagicMock(return_value=False)
        call_command("crawl_channels", channel_types="CHANNEL", stdout=out, stderr=io.StringIO(), **options)
    return crawler, out.getvalue()


@override_settings(IGNORE_FLOODWAIT=True)
class FixMissingMediaFailedDownloadTests(TestCase):
    """A download that fails costs its file, or its batch, never the run."""

    def setUp(self) -> None:
        org = make_label("Org")
        self.channels = [make_channel(telegram_id=n, label=org) for n in (1, 2)]
        for channel in self.channels:
            for msg_id in (10, 11, 12):
                Message.objects.create(channel=channel, telegram_id=msg_id, media_type="photo")
        self.api_client = _make_api_client()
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

    def test_a_flood_wait_or_a_lost_connection_leaves_the_batch_and_goes_on(self) -> None:
        for error in (
            errors.FloodWaitError(request=None, capture=300),
            errors.FloodPremiumWaitError(request=None, capture=300),
            ConnectionError("Connection to Telegram failed 5 time(s)"),
        ):
            with self.subTest(type(error).__name__):
                asked, output = self._run(1, error, 1, 1, 1)
                self.assertEqual(asked, 5)  # two of the first channel, the three of the second
                self.assertIn("4 file(s) saved", output)
                self.assertIn("2 skipped", output)

    def test_any_other_error_costs_one_file(self) -> None:
        asked, output = self._run(1, RuntimeError("odd file"), 1, 1, 1, 1)
        self.assertEqual(asked, 6)
        self.assertIn("5 file(s) saved", output)
        self.assertIn("1 skipped", output)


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

    def test_a_failure_of_the_pass_does_not_stop_the_ones_after_it(self) -> None:
        def configure(crawler: MagicMock) -> None:
            crawler.get_missing_references.side_effect = RuntimeError("odd")

        Message.objects.create(channel=self.channel, telegram_id=1, missing_references="first_one")
        with patch.object(Command, "_fix_missing_media") as fix_missing_media:
            _, output = _run_crawl(configure, retry_references=True, fix_missing_media=True)
        fix_missing_media.assert_called_once()
        self.assertIn("Stopped retrying message references: odd", output)
        self.assertIn("Crawl complete.", output)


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

    def _asked(self, **options: Any) -> list[int]:
        for msg_id, fetched in ((1, False), (2, True), (3, False)):
            Message.objects.create(channel=self.channel, telegram_id=msg_id, replies=2, replies_fetched=fetched)
        api_client = _make_api_client()
        api_client.client.iter_messages.return_value = []
        ChannelCrawler(api_client, MagicMock(), MagicMock()).fetch_channel_replies(self.channel, **options)
        return sorted(call.kwargs["reply_to"] for call in api_client.client.iter_messages.call_args_list)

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
                (call.kwargs["min_telegram_id"], call.kwargs["max_telegram_id"], call.kwargs["only_unfetched"])
                for call in crawler.fetch_channel_replies.call_args_list
            ]

        self.assertEqual(bounds(get_new_messages=True), [(None, None, True)])
        # A refresh asks again for every post stored before the run: none is asked for twice.
        self.assertEqual(
            bounds(get_new_messages=True, refresh_messages_stats=True), [(41, None, True), (None, 40, False)]
        )
        self.assertEqual(bounds(), [(None, None, False)])
