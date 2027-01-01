"""Tests of the age at which a post's counts settle (``stats.settling``) and of the calibration's check of it."""

import datetime
import json
import math
import pickle
from contextlib import contextmanager
from unittest.mock import patch

from django.test import SimpleTestCase, TestCase

from network import calibration
from stats import series, settling
from webapp.models import Message, MessageFirstCounts
from webapp.test_helpers import make_channel, make_label

import networkx as nx
import numpy as np

NOW = datetime.datetime(2026, 6, 1, 12, tzinfo=datetime.UTC)


def grows(days: float):
    """Counts that come in steadily slower: two thirds of them in the first *days*, 95% in three times as many."""
    return lambda age: 1 - math.exp(-age / days)


class AgesTests(SimpleTestCase):
    def test_the_value_opens_an_interval_and_the_later_counts_are_read_well_after_it(self) -> None:
        for value, starts, late in (
            (45, (0, 3, 7, 14, 21, 30, 45, 60), (90, 180)),
            # Too low a value is not set against counts that are still growing.
            (14, (0, 3, 7, 14, 21, 30, 45, 60), (90, 180)),
            (60, (0, 3, 7, 14, 21, 30, 45, 60, 90), (120, 240)),
            # An age of the grid too near the value, or the later counts, leaves no sliver.
            (37, (0, 3, 7, 14, 21, 37, 60), (90, 180)),
            (50, (0, 3, 7, 14, 21, 30, 50), (100, 200)),
            (1, (0, 1, 3, 7, 14, 21, 30, 45, 60), (90, 180)),
        ):
            with self.subTest(value=value):
                at = settling.ages(value)
                self.assertEqual((at.starts, (at.late_from, at.late_to)), (starts, late))
                self.assertEqual(at.intervals[-1], (starts[-1], late[0]))


class VerdictTests(SimpleTestCase):
    def test_the_interval_of_a_median(self) -> None:
        self.assertIsNone(settling.median_interval([]))
        self.assertIsNone(settling.median_interval([1.0] * 5))  # five values cannot give 95%
        self.assertEqual(settling.median_interval([6, 5, 4, 3, 2, 1]), (1.0, 6.0))
        self.assertEqual(settling.median_interval(range(1, 101)), (40.0, 61.0))  # the textbook ranks for a hundred
        rng = np.random.default_rng(1)
        intervals = [settling.median_interval(rng.exponential(size=40)) for _ in range(2000)]
        held = sum(low <= math.log(2) <= high for low, high in intervals)
        self.assertGreaterEqual(held / len(intervals), 0.94)

    def test_the_verdict_of_a_figure(self) -> None:
        for share, interval, verdict in (
            (0.95, (0.93, 0.97), "holds"),
            (0.91, (0.85, 0.94), "holds"),
            (0.91, (0.75, 1.05), "unclear"),  # so few channels that much less is not ruled out
            (0.88, (0.85, 0.91), "unclear"),
            (0.85, (0.82, 0.89), "raise"),
            (0.95, None, "unclear"),
        ):
            with self.subTest(share=share, interval=interval):
                self.assertEqual(settling.figure_verdict(share, interval), verdict)

    def test_the_reading_judged_is_chosen_by_its_channels(self) -> None:
        def rows(*channels: int) -> list[dict]:
            kinds = [(scope, way) for scope in settling.SCOPES for way in settling.WAYS]
            return [
                {"scope": scope, "way": way, "steps": [{"current": True, "figures": {"views": {"channels": held}}}]}
                for (scope, way), held in zip(kinds, channels, strict=True)
            ]

        self.assertEqual(settling.judged(rows(30, 500, 500, 900)), 0)
        self.assertEqual(settling.judged(rows(29, 100, 500, 900)), 1)
        self.assertEqual(settling.judged(rows(0, 99, 12, 900)), 3)
        self.assertEqual(settling.judged(rows(15, 40, 15, 60)), 3)  # none has enough: the nearest to it
        self.assertEqual(settling.judged(rows(0, 0, 0, 0)), 0)


class CountsCheckTests(TestCase):
    """Posts whose counts grow along a known curve, read at known ages."""

    def setUp(self) -> None:
        self.next_id = 0
        self.org = make_label("Org")
        self.other = make_label("Other", is_in_target=False)

    def channels(self, number: int, label=None) -> list:
        made = []
        for _ in range(number):
            self.next_id += 1
            made.append(make_channel(telegram_id=self.next_id, label=label or self.org, are_messages_crawled=True))
        return made

    def post(self, channel, age: float, curve, *, views: int = 1000, **fields) -> Message:
        """A post read *age* days after it was published."""
        self.next_id += 1
        return Message(
            telegram_id=self.next_id,
            channel=channel,
            date=NOW - datetime.timedelta(days=age),
            stats_refreshed_at=NOW,
            views=round(views * curve(age)),
            forwards=round(100 * curve(age)),
            total_reactions=round(100 * curve(age)),
            **fields,
        )

    def at_every_age(self, channels: list, curve) -> None:
        """Six posts read in every interval and twenty read late, on each channel, of its own size."""
        at = settling.ages(series.SETTLED_AFTER_DAYS)
        rows = []
        for place, channel in enumerate(channels):
            size = 500 + 100 * place
            for start, end in at.intervals:
                rows += [self.post(channel, (start + end) / 2, curve, views=size) for _ in range(6)]
            rows += [self.post(channel, 135, curve, views=size) for _ in range(20)]
        Message.objects.bulk_create(rows)

    def check(self, channels: list, **options) -> tuple[dict, dict]:
        """The calibration's row for the value and the check's own result."""
        posts = settling.Posts.of([channel.pk for channel in channels], options.pop("start", None))
        payload = calibration.calibrate(calibration.Graphs.build(nx.DiGraph()), checks="counts", posts=posts, **options)
        self.payload = json.loads(json.dumps(payload))
        row = next(row for row in payload["parameters"] if row["key"] == "settled_after_days")
        return row, payload["checks"]["counts"]

    def test_counts_that_settle_sooner_hold(self) -> None:
        channels = self.channels(12)
        self.at_every_age(channels, grows(8))
        row, found = self.check(channels)
        self.assertEqual((row["verdict"], row["suggested"], row["value"]), ("holds", None, series.SETTLED_AFTER_DAYS))
        self.assertEqual(found["rows"][found["judged"]]["way"], "ages")
        self.assertNotIn("would do here", row["detail"])  # said only of posts compared with themselves

    def test_an_earlier_age_that_would_do_is_told_by_posts_read_twice(self) -> None:
        channels = self.channels(settling.ENOUGH_CHANNELS["twice"])
        again = [(self.post(channel, 200, grows(1)), age) for channel in channels for age in (25, 35, 50) * 5]
        Message.objects.bulk_create(post for post, _age in again)
        MessageFirstCounts.objects.bulk_create(
            MessageFirstCounts(
                message=post,
                read_at=post.date + datetime.timedelta(days=age),
                views=700 if age == 25 else 950,
                forwards=95,
                reactions=95,
            )
            for post, age in again
        )
        row, _found = self.check(channels)
        self.assertEqual((row["verdict"], row["suggested"]), ("holds", None))
        self.assertIn("30 days would do here", row["detail"])

    def test_counts_that_settle_later_are_read_too_early(self) -> None:
        for days, suggested in ((28, 60), (70, "more than 60")):
            with self.subTest(days=days):
                Message.objects.all().delete()
                channels = self.channels(12)
                self.at_every_age(channels, grows(days))
                row, _found = self.check(channels)
                self.assertEqual((row["verdict"], row["suggested"]), ("raise", suggested))
                self.assertIn("only", row["detail"])
                # Only a number is a value a calibration can be started from.
                proposed = calibration.proposed_values(self.payload)["settled_after_days"]
                self.assertEqual(proposed, suggested if isinstance(suggested, int) else series.SETTLED_AFTER_DAYS)

    def test_too_few_channels_say_nothing(self) -> None:
        channels = self.channels(4)
        self.at_every_age(channels, grows(8))
        row, _found = self.check(channels)
        self.assertEqual(row["verdict"], "unclear")
        self.assertIn("Too few channels to tell (4)", row["detail"])
        self.assertTrue(calibration.report(self.payload))

    def test_the_same_post_read_twice_is_judged_first(self) -> None:
        # By posts of different ages the counts look settled; the posts read twice had half their views.
        channels = self.channels(settling.ENOUGH_CHANNELS["twice"])
        self.at_every_age(channels, grows(1))
        again = [self.post(channel, 200, grows(1)) for channel in channels for _ in range(5)]
        Message.objects.bulk_create(again)
        MessageFirstCounts.objects.bulk_create(
            MessageFirstCounts(
                message=post, read_at=post.date + datetime.timedelta(days=50), views=500, forwards=100, reactions=100
            )
            for post in again
        )
        row, found = self.check(channels)
        judged = found["rows"][found["judged"]]
        self.assertEqual((judged["scope"], judged["way"]), ("analysis", "twice"))
        self.assertEqual(row["verdict"], "raise")
        self.assertIn("only 50% of the views they have at 90 days or later", row["detail"])

    def test_which_posts_are_read(self) -> None:
        inside, outside = self.channels(1)[0], self.channels(1, self.other)[0]
        rows = [self.post(inside, 50, grows(8)), self.post(outside, 50, grows(8))]
        rows.append(self.post(inside, 51, grows(8), forwarded_from=outside))  # its source's views
        rows.append(self.post(inside, 52, grows(8), is_lost=True))
        rows.append(self.post(inside, 100, grows(8)))  # before the analysis' first day
        rows.append(self.post(inside, 500, grows(8)))  # last read later than any count compared
        Message.objects.bulk_create(rows)
        _row, found = self.check([inside], start=(NOW - datetime.timedelta(days=60)).date())
        posts = {row["scope"]: row["posts"] for row in found["rows"]}
        self.assertEqual(posts, {"analysis": 1, "collected": 3})

    def test_a_saved_calibrations_days_are_the_ones_checked(self) -> None:
        channels = self.channels(12)
        with calibration.applied({"settled_after_days": 14}):
            self.at_every_age(channels, grows(20))
            row, found = self.check(channels)
        self.assertEqual((row["value"], found["value"], row["verdict"]), (14, 14, "raise"))
        self.assertEqual(row["suggested"], 45)

    def test_the_tables(self) -> None:
        channels = self.channels(12)
        self.at_every_age(channels, grows(8))
        self.check(channels)
        table = next(table for table in calibration.tables(self.payload) if table["key"] == "counts")
        # Every age of the reading judged, then the three others at the value in use.
        self.assertEqual(len(table["rows"]), len(settling.ages(45).starts) + 3)
        self.assertEqual(len(table["rows"]), len(table["verdicts"]))
        self.assertEqual(sum("*" in row[2] for row in table["rows"]), 4)
        self.assertIn("COUNTS HAVE SETTLED", "\n".join(calibration.report(self.payload)))

    def test_without_posts_the_check_is_skipped(self) -> None:
        payload = calibration.calibrate(calibration.Graphs.build(nx.DiGraph()), checks="counts")
        self.assertEqual(payload["skipped"], {"counts": "There are no posts to read."})

    def test_what_the_workers_are_given_can_be_read_before_django_is_set_up(self) -> None:
        given = {}

        @contextmanager
        def workers(shared, jobs):
            given.update(shared)
            yield lambda units, tick: [calibration.run_unit(unit) for unit in units]

        self.at_every_age(channels := self.channels(1), grows(8))
        with patch.object(calibration, "_workers", workers), patch.dict(calibration._SHARED):
            calibration.share({"seed": 1, "dates": (None, None)})
            self.check(channels)
        for module in (b"stats.", b"webapp.", b"django."):
            self.assertNotIn(module, pickle.dumps(given))

    def test_a_timeline_reads_the_posts_once(self) -> None:
        channels = self.channels(12)
        self.at_every_age(channels, grows(28))
        ring = nx.gnp_random_graph(30, 0.3, seed=1, directed=True)
        graphs = calibration.Graphs.build(ring)
        posts = settling.Posts.of([channel.pk for channel in channels])
        for checks, in_period in (("counts", None), ("fits,counts", ["fits"])):
            with self.subTest(checks=checks):
                payload = calibration.calibrate_timeline(
                    graphs, [("2026", "2026", graphs)], step="year", checks=checks, effort="quick", posts=posts
                )
                period = payload["periods"][0]
                self.assertEqual(list(period["checks"]) if in_period else period.get("checks"), in_period)
                self.assertEqual("skipped_reason" in period, in_period is None)
                row = next(row for row in payload["parameters"] if row["key"] == "settled_after_days")
                self.assertEqual((row["verdict"], row["suggested"], "networks" in row), ("raise", 60, False))
                self.assertNotIn("Days to settle", calibration.timeline_table(payload)["headers"])
