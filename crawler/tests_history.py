"""The history the crawler keeps of what Telegram only shows as it is now (crawler/history.py)."""

import datetime
import logging
import types
from typing import Any
from unittest.mock import MagicMock

from django.test import SimpleTestCase, TestCase

from crawler import history
from crawler.channel_crawler import ChannelCrawler
from crawler.commenting_channels import store_reply_sender
from webapp.history import channel_history
from webapp.models import (
    Channel,
    ChannelState,
    ChannelSubscriberCount,
    Message,
    MessageFirstCounts,
    MessageVersion,
    SimilarChannelList,
)
from webapp.test_helpers import make_channel, make_label

from telethon import errors
from telethon.tl.types import ChannelForbidden, RestrictionReason

TOS_NOTICE = "This channel can’t be displayed because it violated Telegram's Terms of Service."


def _at(day: int, month: int = 3) -> datetime.datetime:
    return datetime.datetime(2025, month, day, 12, 0, tzinfo=datetime.timezone.utc)


def _telegram_message(msg_id: int, text: str, **overrides: Any) -> Any:
    fields: dict[str, Any] = {
        "id": msg_id,
        "peer_id": types.SimpleNamespace(channel_id=1),
        "date": _at(1, month=2),
        "message": text,
        "entities": [],
        "fwd_from": None,
        "media": None,
        "replies": None,
        "reply_to": None,
        "factcheck": None,
        "reactions": None,
        "pinned": False,
        "views": 5,
        "forwards": 0,
        "edit_date": None,
    }
    fields.update(overrides)
    return types.SimpleNamespace(**fields)


class RestrictionStubTests(SimpleTestCase):
    def test_a_known_notice_is_a_stub_whatever_its_apostrophe(self) -> None:
        self.assertTrue(history.is_restriction_stub(TOS_NOTICE))
        self.assertTrue(history.is_restriction_stub("This message couldn't be displayed on your device."))
        self.assertTrue(history.is_restriction_stub("This message is not supported by your version of Telegram."))

    def test_a_text_equal_to_a_restriction_reason_is_a_stub(self) -> None:
        channel = types.SimpleNamespace(
            restriction_reason=[
                RestrictionReason(platform="all", reason="law", text="Nicht verfügbar in dieser Region.")
            ]
        )
        reasons = history.restriction_texts(channel)
        self.assertTrue(history.is_restriction_stub("Nicht verfügbar in dieser Region.", reasons))
        self.assertFalse(history.is_restriction_stub("Nicht verfügbar in dieser Region."))

    def test_stored_reasons_are_read_too(self) -> None:
        stored = types.SimpleNamespace(restriction_reason=[{"platform": "all", "reason": "terms", "text": TOS_NOTICE}])
        self.assertEqual(len(history.restriction_texts(stored, MagicMock())), 1)

    def test_an_ordinary_or_empty_text_is_not(self) -> None:
        self.assertFalse(history.is_restriction_stub("This channel is moving to a new handle"))
        self.assertFalse(history.is_restriction_stub(""))


class ChannelStateTests(TestCase):
    def setUp(self) -> None:
        self.channel = make_channel(
            telegram_id=1, title="Old name", username="oldname", about="We post.", participants_count=100
        )

    def test_first_observation_opens_a_row_and_an_unchanged_one_moves_it(self) -> None:
        history.record_channel_state(self.channel, _at(1))
        history.record_channel_state(self.channel, _at(8))

        state = ChannelState.objects.get()
        self.assertEqual(
            (state.status, state.title, state.first_seen, state.last_seen), ("alive", "Old name", _at(1), _at(8))
        )

    def test_a_change_opens_a_row_dated_between_two_crawls(self) -> None:
        history.record_channel_state(self.channel, _at(1))
        history.record_channel_state(self.channel, _at(8))
        self.channel.title = "New name"
        self.channel.restricted = True
        self.channel.restriction_reason = [{"platform": "all", "reason": "terms", "text": TOS_NOTICE}]
        history.record_channel_state(self.channel, _at(15))

        old, new = ChannelState.objects.order_by("first_seen")
        self.assertEqual((old.last_seen, new.first_seen), (_at(8), _at(15)))
        changes = {change.label: (change.old, change.new) for change in channel_history(self.channel)["changes"]}
        self.assertEqual(changes["Title"], ("Old name", "New name"))
        self.assertEqual(changes["Restricted"], ("no", "yes"))
        self.assertEqual(changes["Restriction reasons"], ("—", "all: terms"))
        self.assertEqual(len(changes), 3)

    def test_an_empty_list_and_none_are_the_same_value(self) -> None:
        history.record_channel_state(self.channel, _at(1))
        self.channel.extra_usernames = []
        history.record_channel_state(self.channel, _at(8))
        self.assertEqual(ChannelState.objects.count(), 1)

    def test_a_lost_channel_keeps_what_was_last_seen_of_it(self) -> None:
        history.record_channel_state(self.channel, _at(1))
        Channel.objects.filter(pk=self.channel.pk).update(title="")  # nothing of it can be read any more

        history.mark_unreachable(Channel.objects.filter(pk=self.channel.pk), history.LOST)

        self.channel.refresh_from_db()
        self.assertTrue(self.channel.is_lost)
        self.assertFalse(self.channel.is_private)
        lost = ChannelState.objects.order_by("first_seen").last()
        self.assertEqual((lost.status, lost.title, lost.username), ("lost", "Old name", "oldname"))
        changes = channel_history(self.channel)["changes"]
        self.assertEqual(
            [(change.label, change.old, change.new) for change in changes], [("Reachability", "Alive", "Lost")]
        )

    def test_a_repeated_verdict_moves_the_row(self) -> None:
        history.record_unreachable(self.channel, history.PRIVATE, _at(1))
        history.record_unreachable(self.channel, history.PRIVATE, _at(8))
        state = ChannelState.objects.get()
        self.assertEqual((state.status, state.first_seen, state.last_seen), ("private", _at(1), _at(8)))

    def test_answering_again_is_recorded_without_claiming_the_other_fields(self) -> None:
        history.record_channel_state(self.channel, _at(1))
        history.record_reachable(self.channel, _at(2))  # already reachable: nothing read, nothing moved
        self.assertEqual(ChannelState.objects.get().last_seen, _at(1))

        history.record_unreachable(self.channel, history.LOST, _at(8))
        history.record_reachable(self.channel, _at(15))
        self.assertEqual(
            list(ChannelState.objects.order_by("first_seen").values_list("status", flat=True)),
            ["alive", "lost", "alive"],
        )

    def test_reachable_with_nothing_recorded_waits_for_a_details_fetch(self) -> None:
        history.record_reachable(self.channel, _at(1))
        self.assertFalse(ChannelState.objects.exists())

    def test_nothing_is_kept_of_a_user_account(self) -> None:
        person = make_channel(telegram_id=2, is_user_account=True)
        history.record_channel_state(person, _at(1))
        history.record_unreachable(person, history.LOST, _at(2))
        self.assertFalse(ChannelState.objects.exists())

    def test_subscribers_are_a_run_of_values(self) -> None:
        history.record_channel_state(self.channel, _at(1))
        history.record_channel_state(self.channel, _at(8))
        self.channel.participants_count = 120
        history.record_channel_state(self.channel, _at(15))
        self.channel.participants_count = None  # Telegram gave none this time
        history.record_channel_state(self.channel, _at(22))

        rows = list(
            ChannelSubscriberCount.objects.order_by("first_seen").values_list("count", "first_seen", "last_seen")
        )
        self.assertEqual(rows, [(100, _at(1), _at(8)), (120, _at(15), _at(15))])


class DetailsFetchRecordsStateTests(TestCase):
    def setUp(self) -> None:
        self.api_client = MagicMock()
        self.crawler = ChannelCrawler(self.api_client, MagicMock(), MagicMock())
        self.channel = make_channel(telegram_id=1, title="Name", username="name")

    def _full(self, **overrides: Any) -> MagicMock:
        response = MagicMock()
        full = response.full_chat
        full.participants_count = 500
        full.about = "desc"
        full.location = None
        for field in (
            "linked_chat_id",
            "available_min_id",
            "slowmode_seconds",
            "admins_count",
            "online_count",
            "requests_pending",
            "theme_emoticon",
            "ttl_period",
            "boosts_applied",
            "boosts_unrestrict",
            "kicked_count",
            "banned_count",
            "pinned_msg_id",
            "migrated_from_chat_id",
            "emojiset",
        ):
            setattr(full, field, None)
        full.antispam = False
        full.has_scheduled = False
        for field, value in overrides.items():
            setattr(full, field, value)
        response.chats = []
        return response

    def _entity(self) -> MagicMock:
        entity = MagicMock()
        entity.restriction_reason = None
        entity.usernames = None
        return entity

    def test_a_details_fetch_records_the_state_and_the_subscribers(self) -> None:
        self.api_client.client.return_value = self._full(pinned_msg_id=7)
        self.crawler.set_more_channel_details(self.channel, self._entity())

        state = ChannelState.objects.get()
        self.assertEqual((state.status, state.about, state.pinned_msg_id), ("alive", "desc", 7))
        self.assertEqual(ChannelSubscriberCount.objects.get().count, 500)

    def test_a_second_fetch_with_another_pin_opens_a_row(self) -> None:
        self.api_client.client.return_value = self._full(pinned_msg_id=7)
        self.crawler.set_more_channel_details(self.channel, self._entity())
        self.api_client.client.return_value = self._full(pinned_msg_id=9)
        self.crawler.set_more_channel_details(self.channel, self._entity())

        self.assertEqual(
            list(ChannelState.objects.order_by("first_seen", "id").values_list("pinned_msg_id", flat=True)), [7, 9]
        )
        self.assertEqual(ChannelSubscriberCount.objects.count(), 1)

    def test_a_lost_verdict_is_recorded(self) -> None:
        self.api_client.client.return_value = self._full()
        self.crawler.set_more_channel_details(self.channel, self._entity())
        self.crawler.resolve_channel_or_classify = MagicMock(return_value=(None, None, "lost"))

        self.assertEqual(self.crawler.refresh_channel_info(1), "lost")

        self.channel.refresh_from_db()
        self.assertTrue(self.channel.is_lost)
        self.assertEqual(
            list(ChannelState.objects.order_by("first_seen", "id").values_list("status", flat=True)), ["alive", "lost"]
        )

    def test_a_forbidden_commenting_channel_starts_private(self) -> None:
        sender = ChannelForbidden(id=77, access_hash=1, title="Closed circle", broadcast=True, megagroup=False)
        stored = store_reply_sender(sender, self.channel)

        self.assertTrue(Channel.objects.get(pk=stored.pk).is_private)
        self.assertEqual(ChannelState.objects.get(channel=stored).status, "private")


class SimilarChannelsTests(TestCase):
    def setUp(self) -> None:
        self.api_client = MagicMock()
        self.crawler = ChannelCrawler(self.api_client, MagicMock(), MagicMock())
        self.channel = make_channel(telegram_id=1, title="Seed", access_hash=5)
        self.known = make_channel(telegram_id=20, title="Known")

    def _chat(self, telegram_id: int, title: str) -> MagicMock:
        chat = MagicMock()
        chat.id = telegram_id
        chat.title = title
        chat.username = None
        chat.date = None
        chat.level = None
        chat.access_hash = 1
        for flag in (
            "broadcast",
            "verified",
            "megagroup",
            "restricted",
            "signatures",
            "min",
            "scam",
            "has_link",
            "has_geo",
            "slowmode_enabled",
            "fake",
            "gigagroup",
            "noforwards",
            "forum",
            "join_to_send",
            "join_request",
        ):
            setattr(chat, flag, False)
        return chat

    def test_the_list_is_kept_in_telegrams_order_with_its_count(self) -> None:
        self.api_client.client.return_value = types.SimpleNamespace(
            count=37, chats=[self._chat(30, "New one"), self._chat(20, "Known")]
        )
        self.assertEqual(self.crawler.get_recommended_channels(self.channel), (2, 1))

        row = SimilarChannelList.objects.get()
        self.assertEqual((row.similar_ids, row.total), ([30, 20], 37))
        self.assertTrue(Channel.objects.filter(telegram_id=30).exists())

    def test_the_same_list_moves_the_row_and_another_opens_one(self) -> None:
        history.record_similar_channels(self.channel, [20, 30], now=_at(1))
        history.record_similar_channels(self.channel, [20, 30], now=_at(8))
        self.assertEqual(SimilarChannelList.objects.get().last_seen, _at(8))

        history.record_similar_channels(self.channel, [30, 20], now=_at(15))
        history.record_similar_channels(self.channel, [], now=_at(22))
        self.assertEqual(
            list(SimilarChannelList.objects.order_by("first_seen").values_list("similar_ids", "total")),
            [([20, 30], 2), ([30, 20], 2), ([], 0)],
        )

    def test_a_failed_request_records_nothing(self) -> None:
        self.api_client.client.side_effect = errors.RPCError(request=None, message="CHANNEL_INVALID")
        self.assertEqual(self.crawler.get_recommended_channels(self.channel), (0, 0))
        self.assertFalse(SimilarChannelList.objects.exists())

    def test_the_channel_page_reads_both_directions(self) -> None:
        other = make_channel(telegram_id=40, title="Other")
        history.record_similar_channels(self.channel, [20], now=_at(1))
        history.record_similar_channels(self.channel, [40, 20, 999], now=_at(8))
        history.record_similar_channels(other, [1], now=_at(8))
        history.record_similar_channels(self.known, [1], now=_at(1))
        history.record_similar_channels(self.known, [40], now=_at(8))  # no longer lists the seed

        page = channel_history(self.channel)
        entries = page["similar"]["entries"]
        self.assertEqual([entry["telegram_id"] for entry in entries], [40, 20, 999])
        self.assertEqual([entry["channel"] for entry in entries], [other, self.known, None])
        self.assertEqual([entry["first_listed"] for entry in entries], [_at(8), _at(1), _at(8)])
        self.assertEqual(page["listed_by"], [other])


class RefreshHistoryTests(TestCase):
    def setUp(self) -> None:
        self.channel = make_channel(telegram_id=1, label=make_label("Org"))
        self.api_client = MagicMock()
        self.api_client.wait_time = 0
        self.crawler = ChannelCrawler(self.api_client, MagicMock(), MagicMock())

    def _store(self, msg_id: int, text: str) -> Message:
        return Message.objects.create(channel=self.channel, telegram_id=msg_id, date=_at(1, month=2), message=text)

    def _refresh(self, *telegram_messages: Any, telegram_channel: Any = None) -> None:
        self.api_client.client.iter_messages.return_value = iter(telegram_messages)
        self.crawler.refresh_message_stats(self.channel, telegram_channel or MagicMock())

    def test_an_edit_records_the_first_text_and_the_new_one(self) -> None:
        message = self._store(6, "Meet at 6 pm")
        edited = _at(3, month=2)
        self._refresh(_telegram_message(6, "Meet at 7 pm", edit_date=edited))

        first, second = MessageVersion.objects.filter(message=message)
        self.assertEqual((first.text, first.seen_at, first.edit_date), ("Meet at 6 pm", message._created, None))
        self.assertEqual((second.text, second.edit_date), ("Meet at 7 pm", edited))
        message.refresh_from_db()
        self.assertEqual(message.message, "Meet at 6 pm")  # the stored text is the refresh's to leave alone

    def test_the_same_edit_is_recorded_once_and_a_later_one_added(self) -> None:
        message = self._store(6, "one")
        self._refresh(_telegram_message(6, "two"))
        self._refresh(_telegram_message(6, "two"))
        self.assertEqual(MessageVersion.objects.filter(message=message).count(), 2)

        self._refresh(_telegram_message(6, "one"))  # edited back
        self.assertEqual(list(MessageVersion.objects.values_list("text", flat=True)), ["one", "two", "one"])

    def test_an_unchanged_text_records_nothing(self) -> None:
        self._store(6, "same")
        self._refresh(_telegram_message(6, "same"))
        self.assertFalse(MessageVersion.objects.exists())

    def test_a_restriction_notice_is_not_an_edit(self) -> None:
        self._store(6, "real text")
        self._refresh(_telegram_message(6, TOS_NOTICE))
        self.assertFalse(MessageVersion.objects.exists())

    def test_the_channels_own_restriction_text_is_not_an_edit(self) -> None:
        self._store(6, "real text")
        entity = types.SimpleNamespace(
            restriction_reason=[RestrictionReason(platform="all", reason="law", text="Gesperrt in dieser Region.")]
        )
        self._refresh(_telegram_message(6, "Gesperrt in dieser Region."), telegram_channel=entity)
        self.assertFalse(MessageVersion.objects.exists())

    def test_a_post_stored_as_a_notice_has_no_first_text(self) -> None:
        self._store(6, TOS_NOTICE)
        self._refresh(_telegram_message(6, "the real text, now served"))
        self.assertFalse(MessageVersion.objects.exists())

    def test_one_text_replacing_many_posts_is_not_that_many_edits(self) -> None:
        count = history.MASS_REPLACEMENT_MIN
        for msg_id in range(1, count + 1):
            self._store(msg_id, f"post {msg_id}")
        self._store(count + 1, "typo hree")
        # The test settings silence logging (logging.disable), which assertLogs cannot bypass.
        logging.disable(logging.NOTSET)
        self.addCleanup(logging.disable, logging.CRITICAL)
        with self.assertLogs("crawler.history", level="WARNING"):
            self._refresh(
                *[_telegram_message(msg_id, "Kanal ist nicht verfügbar") for msg_id in range(1, count + 1)],
                _telegram_message(count + 1, "typo here"),
            )
        self.assertEqual(list(MessageVersion.objects.values_list("text", flat=True)), ["typo hree", "typo here"])

    def test_an_interrupted_pass_keeps_the_edits_it_saw(self) -> None:
        self._store(6, "one")

        def served() -> Any:
            yield _telegram_message(6, "two")
            raise ConnectionError("dropped")

        self.api_client.client.iter_messages.return_value = served()
        with self.assertRaises(ConnectionError):
            self.crawler.refresh_message_stats(self.channel, MagicMock())
        self.assertEqual(MessageVersion.objects.count(), 2)

    def _count(self, message: Message, **fields: Any) -> None:
        Message.objects.filter(pk=message.pk).update(**fields)

    def test_the_first_counts_outlive_the_refreshes(self) -> None:
        message = self._store(6, "post")
        stored = message.date + datetime.timedelta(days=2)
        self._count(message, views=40, forwards=1, total_reactions=3, _created=stored)
        self._refresh(_telegram_message(6, "post", views=90, forwards=4))
        self._refresh(_telegram_message(6, "post", views=100, forwards=5))

        first = MessageFirstCounts.objects.get()
        self.assertEqual(
            (first.message_id, first.read_at, first.views, first.forwards, first.reactions),
            (message.pk, stored, 40, 1, 3),
        )
        message.refresh_from_db()
        self.assertEqual(message.views, 100)

    def test_a_post_refreshed_before_keeps_the_counts_of_that_refresh(self) -> None:
        message = self._store(6, "post")
        refreshed = message.date + datetime.timedelta(days=20)
        self._count(message, views=70, stats_refreshed_at=refreshed)
        self._refresh(_telegram_message(6, "post", views=90))
        self.assertEqual(MessageFirstCounts.objects.values_list("read_at", "views").get(), (refreshed, 70))

    def test_counts_first_read_late_or_never_are_not_kept(self) -> None:
        old, uncounted = self._store(6, "old"), self._store(7, "uncounted")
        late = old.date + history.FIRST_COUNTS_MAX_AGE + datetime.timedelta(days=1)
        self._count(old, views=40, _created=late)
        self._count(uncounted, views=None, _created=uncounted.date)
        self._refresh(_telegram_message(7, "uncounted", views=9), _telegram_message(6, "old", views=90))
        self.assertFalse(MessageFirstCounts.objects.exists())

    def test_a_deleted_post_keeps_its_counts_where_they_are(self) -> None:
        message = self._store(6, "post")
        self._count(message, views=40, _created=message.date)
        self._refresh()
        message.refresh_from_db()
        self.assertEqual((message.is_lost, message.views), (True, 40))
        self.assertFalse(MessageFirstCounts.objects.exists())

    def test_a_missing_post_is_dated_and_a_recovered_one_cleared(self) -> None:
        gone = self._store(6, "gone")
        emptied = self._store(7, "emptied")
        self._refresh(_telegram_message(7, ""))  # 6 is not served, 7 comes back stripped

        gone.refresh_from_db()
        emptied.refresh_from_db()
        self.assertTrue(gone.is_lost and emptied.is_lost)
        self.assertIsNotNone(gone.lost_at)
        self.assertEqual(gone.lost_at, emptied.lost_at)
        self.assertEqual(gone.last_seen_alive, gone._created)  # never refreshed: last seen when stored
        self.assertGreaterEqual(gone.lost_at, gone.last_seen_alive)

        self._refresh(_telegram_message(6, "gone"), _telegram_message(7, "emptied"))
        gone.refresh_from_db()
        self.assertFalse(gone.is_lost)
        self.assertIsNone(gone.lost_at)

    def test_retrying_lost_posts_clears_the_date_of_those_found(self) -> None:
        message = self._store(6, "back")
        Message.objects.filter(pk=message.pk).update(is_lost=True, lost_at=_at(1))
        self.api_client.client.get_messages.return_value = [_telegram_message(6, "back")]

        self.assertEqual(self.crawler.retry_lost_messages(self.channel, MagicMock()), (1, 0))
        message.refresh_from_db()
        self.assertEqual((message.is_lost, message.lost_at), (False, None))

    def test_a_refresh_records_that_a_lost_channel_answers_again(self) -> None:
        history.record_unreachable(self.channel, history.LOST, _at(1))
        self._refresh()
        self.assertEqual(
            list(ChannelState.objects.order_by("first_seen").values_list("status", flat=True)), ["lost", "alive"]
        )


class GetMessageVersionTests(TestCase):
    """A walk over days already held meets stored posts again (ChannelCrawler.get_message)."""

    def setUp(self) -> None:
        self.channel = make_channel(telegram_id=1, label=make_label("Org"))
        self.crawler = ChannelCrawler(MagicMock(), MagicMock(), MagicMock())
        self.crawler.reference_resolver.resolve_message_references.return_value = []
        self.message = Message.objects.create(
            channel=self.channel, telegram_id=6, date=_at(1, month=2), message="first text", link_urls=[]
        )

    def test_an_edited_post_keeps_its_first_text_as_a_version(self) -> None:
        self.assertEqual(self.crawler.get_message(self.channel, _telegram_message(6, "second text")), (True, 0))

        self.assertEqual(list(self.message.versions.values_list("text", flat=True)), ["first text", "second text"])
        self.message.refresh_from_db()
        self.assertEqual(self.message.message, "second text")  # the walk writes the row as it always did

    def test_a_notice_does_not_replace_the_stored_text(self) -> None:
        self.assertEqual(self.crawler.get_message(self.channel, _telegram_message(6, TOS_NOTICE)), (False, 0))

        self.message.refresh_from_db()
        self.assertEqual(self.message.message, "first text")
        self.assertFalse(MessageVersion.objects.exists())

    def test_a_version_already_recorded_is_not_repeated(self) -> None:
        history.record_text_versions(
            [
                history.TextChange(
                    message_pk=self.message.pk,
                    text="second text",
                    link_urls=[],
                    edit_date=None,
                    stored_text="first text",
                    stored_link_urls=[],
                    stored_at=self.message._created,
                )
            ]
        )
        self.crawler.get_message(self.channel, _telegram_message(6, "second text"))
        self.assertEqual(self.message.versions.count(), 2)

    def test_a_post_met_again_keeps_its_first_counts_and_dates_the_new_ones(self) -> None:
        stored = self.message.date + datetime.timedelta(days=1)
        Message.objects.filter(pk=self.message.pk).update(views=2, _created=stored)
        self.crawler.get_message(self.channel, _telegram_message(6, "first text", views=50))
        self.assertEqual(MessageFirstCounts.objects.values_list("read_at", "views").get(), (stored, 2))
        self.message.refresh_from_db()
        self.assertEqual(self.message.views, 50)
        self.assertIsNotNone(self.message.stats_refreshed_at)

    def test_a_new_post_has_no_first_counts_beside_its_own(self) -> None:
        self.crawler.get_message(self.channel, _telegram_message(9, "brand new"))
        self.assertFalse(MessageFirstCounts.objects.exists())
        self.assertIsNone(Message.objects.get(telegram_id=9).stats_refreshed_at)

    def test_a_new_post_has_no_version(self) -> None:
        self.crawler.get_message(self.channel, _telegram_message(9, "brand new"))
        self.assertFalse(MessageVersion.objects.exists())
