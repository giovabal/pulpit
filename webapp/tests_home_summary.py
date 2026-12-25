"""The home page's cards agree with the data: when their cached figures are dropped (webapp/cache.py)."""

import datetime
import io
import json
from unittest.mock import patch

from django.core.cache import cache
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse

from webapp import cache as home_cache
from webapp.cache import get_home_summary, invalidate_home_summary_cache
from webapp.models import Channel, ChannelLabel, Message, MessageReaction
from webapp.test_helpers import attribute, make_channel, make_label


def _date(year: int, month: int = 1, day: int = 5) -> datetime.datetime:
    return datetime.datetime(year, month, day, 12, tzinfo=datetime.timezone.utc)


# The tests run without a cache; these need one.
@override_settings(CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}})
class HomeSummaryFreshnessTests(TestCase):
    def setUp(self) -> None:
        cache.clear()
        self.addCleanup(cache.clear)
        self.label = make_label("Org", is_in_target=True)
        self.channel = make_channel(telegram_id=1, title="Alpha")
        Message.objects.create(channel=self.channel, telegram_id=1, date=_date(2024))

    def _cards(self) -> tuple[str, str]:
        """``(channels, messages)`` as the page shows them, cached from here on."""
        channels, messages, *_ = get_home_summary()[0]
        return channels["value"], messages["value"]

    def _post(self, url: str, payload: dict, method: str = "post") -> None:
        response = getattr(self.client, method)(url, json.dumps(payload), content_type="application/json")
        self.assertLess(response.status_code, 300, response.content)

    def test_the_figures_are_cached(self) -> None:
        self.assertEqual(self._cards(), ("0", "0"))
        with self.assertNumQueries(0):
            self._cards()

    def test_a_label_period_saved_or_deleted(self) -> None:
        self._cards()
        with self.captureOnCommitCallbacks(execute=True):
            period = attribute(self.channel, self.label)
        self.assertEqual(self._cards(), ("1", "1"))
        with self.captureOnCommitCallbacks(execute=True):
            period.delete()
        self.assertEqual(self._cards(), ("0", "0"))

    def test_a_label_put_in_target(self) -> None:
        watched = make_label("Watched", is_in_target=False)
        attribute(self.channel, watched)
        invalidate_home_summary_cache()
        self.assertEqual(self._cards(), ("0", "0"))
        with self.captureOnCommitCallbacks(execute=True):
            watched.is_in_target = True
            watched.save()
        self.assertEqual(self._cards(), ("1", "1"))

    def test_many_changes_in_one_transaction_drop_the_cache_once(self) -> None:
        others = [make_channel(telegram_id=n) for n in range(10, 15)]
        with patch.object(home_cache, "invalidate_home_summary_cache") as dropped:
            with self.captureOnCommitCallbacks(execute=True):
                for channel in others:
                    attribute(channel, self.label)
            self.assertEqual(dropped.call_count, 1)
            # The next transaction drops it again.
            with self.captureOnCommitCallbacks(execute=True):
                ChannelLabel.objects.all().delete()
            self.assertEqual(dropped.call_count, 2)

    def test_figures_computed_across_a_change_are_not_kept(self) -> None:
        # A page that began before a change must not store what it counted, after the change dropped the cache.
        compute = home_cache.compute_home_summary

        def overtaken() -> list:
            summary = compute()
            attribute(self.channel, self.label)
            invalidate_home_summary_cache()
            return summary

        with patch.object(home_cache, "compute_home_summary", overtaken):
            channels, *_ = get_home_summary()[0]
        self.assertEqual(channels["value"], "0")  # what that page counted …
        self.assertEqual(self._cards(), ("1", "1"))  # … is not what the next one is served

    def test_a_channel_or_a_message_changed_in_the_admin(self) -> None:
        from django.contrib import admin

        from webapp.admin import ChannelAdmin, MessageAdmin

        attribute(self.channel, self.label)
        invalidate_home_summary_cache()
        self.assertEqual(self._cards(), ("1", "1"))
        with self.captureOnCommitCallbacks(execute=True):
            MessageAdmin(Message, admin.site).delete_queryset(None, Message.objects.all())
        self.assertEqual(self._cards(), ("1", "0"))
        self.channel.to_inspect = True
        with self.captureOnCommitCallbacks(execute=True):
            ChannelAdmin(Channel, admin.site).save_model(None, self.channel, None, True)
        self.assertIsNone(cache.get(home_cache.HOME_SUMMARY_CACHE_KEY))  # dropped: the next page counts again
        with self.captureOnCommitCallbacks(execute=True):
            ChannelAdmin(Channel, admin.site).delete_model(None, self.channel)
        self.assertEqual(self._cards(), ("0", "0"))

    def test_labels_given_in_bulk_which_send_no_signal(self) -> None:
        self._cards()
        self._post(
            reverse("backoffice:api-channels-bulk-assign"), {"ids": [self.channel.pk], "label_id": self.label.pk}
        )
        self.assertEqual(ChannelLabel.objects.count(), 1)
        self.assertEqual(self._cards(), ("1", "1"))

    def test_a_channel_edited_in_manage(self) -> None:
        self._cards()
        self._post(
            reverse("backoffice:api-channels-detail", kwargs={"pk": self.channel.pk}), {"to_inspect": True}, "patch"
        )
        self.assertEqual(get_home_summary()[0][0]["secondary"], [{"value": "1", "label": "to inspect"}])

    def test_messages_purged(self) -> None:
        attribute(self.channel, self.label, datetime.date(2024, 1, 1))
        Message.objects.create(channel=self.channel, telegram_id=2, date=_date(2020))
        invalidate_home_summary_cache()
        self.assertEqual(self._cards(), ("1", "2"))
        call_command("purge_out_of_target_messages", yes=True, stdout=io.StringIO())
        self.assertEqual(self._cards(), ("1", "1"))

    def test_a_page_opened_during_a_crawl(self) -> None:
        from crawler.management.commands.crawl_channels import Command

        attribute(self.channel, self.label)
        invalidate_home_summary_cache()

        def crawl(*_args: object, **_options: object) -> None:
            self.assertEqual(self._cards(), ("1", "1"))  # someone looks at the page halfway
            Message.objects.create(channel=self.channel, telegram_id=2, date=_date(2024, 2))
            raise KeyboardInterrupt  # however the run ends

        with patch.object(Command, "_handle", side_effect=crawl), self.assertRaises(KeyboardInterrupt):
            call_command("crawl_channels", stdout=io.StringIO())
        self.assertEqual(self._cards(), ("1", "2"))


class ChannelReactionsTotalTests(TestCase):
    def test_the_total_counts_every_emoji_not_only_the_ten_shown(self) -> None:
        channel = make_channel(telegram_id=1, title="Alpha", label=make_label("Org"))
        message = Message.objects.create(channel=channel, telegram_id=1, date=_date(2024))
        for n in range(15):
            MessageReaction.objects.create(message=message, emoji=chr(0x1F600 + n), count=100)

        response = self.client.get(reverse("channel-detail", kwargs={"pk": channel.pk}))

        self.assertEqual(Channel.objects.count(), 1)
        self.assertEqual((response.context["total_reactions"], len(response.context["top_reactions"])), ("1,500", 10))
        self.assertContains(response, "1,500 reactions")
        self.assertContains(response, "+ 5 other emoji")  # the ten shown are not all of the total


class ExportServedByTheInstallationTests(TestCase):
    def test_what_the_installation_serves_of_an_export_says_so(self) -> None:
        import tempfile
        from pathlib import Path

        from django.test import RequestFactory

        from webapp import views

        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "index.html").write_text("<p>an export</p>")
            with patch.object(views, "export_folder", return_value=Path(folder)):
                response = views.serve_export(RequestFactory().get("/exports/study/"), "study")
        cookie = response.cookies[views.EXPORT_SERVED_COOKIE]
        self.assertEqual((cookie.value, cookie["path"]), ("1", "/exports/"))
        self.assertFalse(cookie["httponly"])  # the export's own script reads it

    def test_the_vacancy_page_links_the_installation_only_when_told(self) -> None:
        from django.template.loader import get_template

        source = get_template("network/vacancy_analysis.html").template.source
        self.assertIn('indexOf("pulpit_export=1")', source)
        self.assertIn("IN_PULPIT && record.pk != null", source)
