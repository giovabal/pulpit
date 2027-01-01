"""The crawl history as the web app shows it (webapp/history.py, the channel page, the post card)."""

import datetime

from django.test import TestCase
from django.urls import reverse

from crawler import history
from webapp.history import channel_history
from webapp.models import Message, MessageVersion
from webapp.test_helpers import make_channel, make_label


def _at(day: int) -> datetime.datetime:
    return datetime.datetime(2025, 3, day, 12, 0, tzinfo=datetime.timezone.utc)


class ChannelPageHistoryTests(TestCase):
    def setUp(self) -> None:
        self.channel = make_channel(
            telegram_id=1, title="Old name", username="oldname", participants_count=100, label=make_label("Org")
        )
        self.url = reverse("channel-detail", kwargs={"pk": self.channel.pk})

    def test_a_channel_with_nothing_recorded_has_no_history_block(self) -> None:
        self.assertIsNone(channel_history(self.channel))
        self.assertNotContains(self.client.get(self.url), "ch-history")

    def test_the_block_lists_changes_subscribers_and_similar_channels(self) -> None:
        linked = make_channel(telegram_id=50, title="Discussion room")
        similar = make_channel(telegram_id=20, title="Lookalike")
        history.record_channel_state(self.channel, _at(1))
        self.channel.title = "New name"
        self.channel.linked_chat_id = linked.telegram_id
        self.channel.message_ttl = 86400
        self.channel.participants_count = 150
        history.record_channel_state(self.channel, _at(8))
        history.record_similar_channels(self.channel, [20, 999], total=12, now=_at(8))
        history.record_similar_channels(similar, [1], now=_at(8))

        response = self.client.get(self.url)

        self.assertContains(response, "3 changes recorded since")
        for text in (
            "Old name",
            "Discussion room",
            "Auto-delete",
            "Lookalike",
            "2 of 12 shown",
            "Listed as similar to",
        ):
            self.assertContains(response, text)
        page = response.context["channel_history"]
        self.assertEqual([point["y"] for point in page["subscribers"]["points"]], [100, 150])
        self.assertEqual(page["changes"][0].after, _at(1))
        self.assertEqual(page["changes"][0].before, _at(8))

    def test_the_subscriber_counts_are_a_chart_over_the_dates_of_the_crawls(self) -> None:
        for day, count in ((1, 100), (3, 100), (8, 150), (9, 140)):
            history.record_subscribers(self.channel, count, _at(day))
        response = self.client.get(self.url)
        # A count that stood still is drawn from the first crawl that saw it to the last.
        points = [(_at(1), 100), (_at(3), 100), (_at(8), 150), (_at(9), 140)]
        self.assertEqual(
            response.context["channel_history"]["subscribers"]["points"],
            [{"x": int(seen.timestamp() * 1000), "y": count} for seen, count in points],
        )
        for text in ('id="ch-subscriber-chart"', "ch-subscriber-points", "subscriber_chart.js", "140 on March 9, 2025"):
            self.assertContains(response, text)
        self.assertNotContains(response, '<th scope="col">Subscribers</th>')

    def test_a_count_that_never_changed_is_a_sentence(self) -> None:
        for day in (1, 8):
            history.record_subscribers(self.channel, 100, _at(day))
        response = self.client.get(self.url)
        self.assertContains(response, "100 at every crawl so far, last read March 8, 2025")
        self.assertNotContains(response, "ch-subscriber-chart")
        self.assertNotContains(response, "subscriber_chart.js")

    def test_a_single_observation_says_nothing_changed(self) -> None:
        history.record_channel_state(self.channel, _at(1))
        self.assertContains(self.client.get(self.url), "Nothing has changed since the recording began.")


class PostCardHistoryTests(TestCase):
    def setUp(self) -> None:
        self.channel = make_channel(telegram_id=1, title="Channel", label=make_label("Org"))
        self.url = reverse("channel-detail", kwargs={"pk": self.channel.pk})
        self.message = Message.objects.create(
            channel=self.channel,
            telegram_id=6,
            date=datetime.datetime(2025, 2, 1, tzinfo=datetime.timezone.utc),
            message="Meet at 6 pm",
        )

    def test_versions_are_listed_under_the_details(self) -> None:
        MessageVersion.objects.create(message=self.message, seen_at=_at(1), text="Meet at 6 pm")
        MessageVersion.objects.create(message=self.message, seen_at=_at(8), text="Meet at 7 pm")

        response = self.client.get(self.url)

        self.assertContains(response, "First text")
        self.assertContains(response, "Meet at 7 pm")
        self.assertContains(response, "Seen with 2 different texts")

    def test_a_post_never_edited_shows_none(self) -> None:
        self.assertNotContains(self.client.get(self.url), "First text")

    def test_a_lost_post_gives_the_two_dates_that_bound_its_deletion(self) -> None:
        Message.objects.filter(pk=self.message.pk).update(is_lost=True, lost_at=_at(8), stats_refreshed_at=_at(1))

        response = self.client.get(self.url + "?lost=include")

        self.assertContains(response, "found missing on")
        self.assertContains(response, "last seen")

    def test_a_post_lost_before_dates_were_kept_says_so(self) -> None:
        Message.objects.filter(pk=self.message.pk).update(is_lost=True)
        self.assertContains(self.client.get(self.url + "?lost=include"), "found missing before dates were recorded")
