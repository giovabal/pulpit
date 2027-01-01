"""The home page's monthly charts and totals in an export (``network.activity_layer``): the same figures as the
home page over the export's scope, every label on a row of its own in the files, and the option that skips it."""

import csv
import datetime
import io
import json
import os
import shutil
import tempfile
from pathlib import Path

from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse

from network import activity_layer, calibration, data_dictionary, pages
from network.graph_builder import build_graph
from network.management.commands.structural_analysis import Command
from stats.series import FILE_SERIES, PANELS
from stats.split import ALL, LabelSplit, WholeScope
from webapp.models import LabelGroup, Message, MessageReaction
from webapp.test_helpers import attribute, make_channel, make_label

import openpyxl

UTC = datetime.UTC


def moment(day: str) -> datetime.datetime:
    return datetime.datetime.fromisoformat(f"{day}T12:00:00").replace(tzinfo=UTC)


class ActivityFixture(TestCase):
    """Seven in-target channels: five in Germany, one moving from Germany to the UK on 1 June 2024, one without a
    nation. Each posts in May and in July 2024; one May post is a forward of another channel's."""

    def setUp(self) -> None:
        self.org = make_label("Org", color="#ff0000")
        self.nation = LabelGroup.objects.create(name="Nation", is_partition=True)
        self.germany = make_label("Germany", group=self.nation, is_in_target=False)
        self.uk = make_label("UK", group=self.nation, is_in_target=False)
        self._next = 0
        self.germans = [self._channel(f"German {i}", self.germany) for i in range(5)]
        self.mover = self._channel("Mover")
        attribute(self.mover, self.germany, end=datetime.date(2024, 5, 31))
        attribute(self.mover, self.uk, start=datetime.date(2024, 6, 1))
        self.unlabelled = self._channel("Unlabelled")
        self.channels = [*self.germans, self.mover, self.unlabelled]
        for index, channel in enumerate(self.channels):
            self._post(channel, "2024-05-10", views=100 * (index + 1), total_reactions=index + 1)
            self._post(channel, "2024-07-10", views=50, total_reactions=0)
        forward = self._post(self.germans[0], "2024-05-11", views=10, forwarded_from=self.germans[1])
        MessageReaction.objects.create(message=forward, emoji="🔥", count=4)
        Message.objects.filter(pk=forward.pk).update(total_reactions=4)

    def _channel(self, title: str, nation=None):
        self._next += 1
        channel = make_channel(telegram_id=5000 + self._next, title=title, label=self.org, participants_count=10)
        if nation is not None:
            attribute(channel, nation)
        return channel

    def _post(self, channel, day: str, **fields) -> Message:
        self._next += 1
        return Message.objects.create(telegram_id=self._next, channel=channel, date=moment(day), **fields)

    def _activity(self, **dates) -> activity_layer.ActivityExport:
        graph, *_ = build_graph()
        return activity_layer.compute_activity(graph, **dates)

    @staticmethod
    def _rows(result: activity_layer.ActivityExport, stem: str) -> list[dict]:
        headers, rows = result.tables[stem]
        keys = [data_dictionary.column_key(header) for header in headers]
        return [dict(zip(keys, row, strict=True)) for row in rows]


class ActivitySeriesTests(ActivityFixture):
    def test_the_months_read_too_early_are_marked_and_counted(self) -> None:
        for message in Message.objects.filter(date__month=7)[:2]:
            read_at = message.date + datetime.timedelta(days=5)
            Message.objects.filter(pk=message.pk).update(stats_refreshed_at=read_at)
        result = self._activity()
        self.assertEqual(result.payload["provisional"], {"months": ["2024-07"], "days": 45, "share": 0.1})
        growing = {panel["id"] for panel in result.payload["panels"] if panel["growing"]}
        self.assertIn("views-history", growing)
        self.assertNotIn("messages-history", growing)
        shares = [row["counts_read_early_share"] for row in self._rows(result, "monthly") if not row["label_group"]]
        self.assertEqual(shares, [0, None, round(2 / 7, 4)])
        drawn = {one["key"] for panel in result.payload["panels"] for one in panel["series"]}
        self.assertNotIn("counts_read_early_share", drawn)  # in the files, on no chart
        with calibration.applied({"settled_after_days": 5}):  # a saved calibration's days
            self.assertEqual(self._activity().payload["provisional"], {"months": [], "days": 5, "share": 0.1})

    def test_the_whole_network_is_the_home_pages_own_series(self) -> None:
        result = self._activity()
        whole = result.payload["views"][0]
        self.assertEqual(
            (whole["name"], result.payload["months"]), ("Whole network", ["2024-05", "2024-06", "2024-07"])
        )
        for url_name, key in (
            ("messages-history-data", "messages"),
            ("active-channels-history-data", "active_channels"),
            ("forwards-history-data", "forwards"),
            ("views-history-data", "views"),
        ):
            home = json.loads(self.client.get(reverse(url_name)).content)
            self.assertEqual(whole["series"][key][0], home["values"], key)
        home = json.loads(self.client.get(reverse("avg-involvement-history-data")).content)
        self.assertEqual(whole["series"]["views_per_post_median"][0], home["extra_lines"][0]["values"])
        home = json.loads(self.client.get(reverse("reaction-rate-history-data")).content)
        self.assertEqual(whole["series"]["reactions_per_1000_views"][0], home["values"])
        self.assertEqual(whole["series"]["reactions_per_1000_views_median"][0], home["extra_lines"][0]["values"])

    def test_a_month_without_a_message_has_no_mean_and_no_median(self) -> None:
        series = self._activity().payload["views"][0]["series"]
        self.assertEqual(series["messages"][0], [8, 0, 7])
        for key in ("views_per_post_mean", "views_per_post_median", "reactions_per_1000_views"):
            self.assertIsNone(series[key][0][1], key)
            self.assertIsNotNone(series[key][0][0], key)

    def test_a_split_draws_both_readings_of_a_panel(self) -> None:
        nation = next(view for view in self._activity().payload["views"] if view["name"] == "Nation")
        self.assertEqual([line["label"] for line in nation["lines"]], ["Germany", "UK", "No Nation label"])
        # Six channels are German in May (the mover included): the mean weighs posts, the median counts channels.
        self.assertEqual(nation["series"]["views_per_post_mean"][0][0], 301.4)  # 2,110 views over 7 posts
        self.assertEqual(nation["series"]["views_per_post_median"][0][0], 350.0)
        # One channel is not enough for a median, while its mean is simply its own.
        self.assertEqual(nation["series"]["views_per_post_median"][2], [None, None, None])
        self.assertEqual(nation["series"]["views_per_post_mean"][2], [700, None, 50])

    def test_the_files_give_every_label_a_row_and_add_up(self) -> None:
        result = self._activity()
        rows = self._rows(result, "monthly")
        whole = {row["month"]: row for row in rows if not row["label_group"]}
        by_label = [row for row in rows if row["label_group"] == "Nation"]
        self.assertEqual({row["label"] for row in by_label}, {"Germany", "UK", "No Nation label"})
        for key in ("messages", "views", "forwards", "reactions"):
            for month, total in whole.items():
                self.assertEqual(sum(row[key] for row in by_label if row["month"] == month), total[key], (key, month))
        # A label is read at the post's date: the mover's July post is the UK's.
        uk = {row["month"]: row["messages"] for row in by_label if row["label"] == "UK"}
        self.assertEqual(uk, {"2024-05": 0, "2024-06": 0, "2024-07": 1})

    def test_every_label_has_its_line_beyond_the_ones_drawn(self) -> None:
        for index in range(6):
            attribute(
                self._channel(f"Extra {index}"), make_label(f"Nation {index}", group=self.nation, is_in_target=False)
            )
        # The new channels never post: they have no chart line, and count in the totals only.
        result = self._activity()
        totals = {row["label"] for row in self._rows(result, "totals") if row["label_group"] == "Nation"}
        self.assertTrue({f"Nation {index}" for index in range(6)} <= totals)
        self.assertNotIn("Other", " ".join(sorted(totals)))

    def test_reactions_list_every_emoji(self) -> None:
        result = self._activity()
        self.assertEqual(self._rows(result, "reactions"), [{"month": "2024-05", "emoji": "🔥", "reactions": 4}])
        self.assertEqual(result.payload["emoji"], [{"emoji": "🔥", "values": [4, 0, 0]}])

    def test_rates_are_empty_before_telegram_had_reactions(self) -> None:
        self._post(self.germans[0], "2021-11-10", views=100, total_reactions=0)
        rows = [row for row in self._rows(self._activity(), "monthly") if not row["label_group"]]
        by_month = {row["month"]: row for row in rows}
        self.assertIsNone(by_month["2021-11"]["reactions_per_1000_views"])
        self.assertIsNone(by_month["2021-12"]["reactions_per_1000_views_median"])
        self.assertIsNotNone(by_month["2024-05"]["reactions_per_1000_views"])
        self.assertEqual(by_month["2021-11"]["messages"], 1)

    def test_the_runs_dates_bound_the_series(self) -> None:
        result = self._activity(start_date=datetime.date(2024, 6, 1), end_date=datetime.date(2024, 12, 31))
        self.assertEqual(result.payload["months"], ["2024-07"])
        self.assertEqual(result.payload["views"][0]["series"]["messages"][0], [7])

    def test_no_message_no_export(self) -> None:
        result = self._activity(start_date=datetime.date(2030, 1, 1))
        self.assertFalse(result.has_data)
        self.assertEqual(result.tables, {})


class ActivityNewSeriesTests(ActivityFixture):
    """Channels joining and going silent, what the posts are, messages per channel, shares and concentration."""

    def test_every_series_of_the_home_page_has_its_column(self) -> None:
        keys = [one.key for panel in PANELS for one in panel.series] + [one.key for one in FILE_SERIES]
        self.assertEqual(list(activity_layer.SERIES_HEADERS), keys)
        for key, header in activity_layer.SERIES_HEADERS.items():
            self.assertEqual(data_dictionary.column_key(header), key)
            self.assertTrue(data_dictionary.describe_column(header, "activity_monthly.csv", ""), key)

    def test_the_kinds_of_post_add_up_to_every_post(self) -> None:
        rows = self._rows(self._activity(), "monthly")
        kinds = ("own_posts_share", "forwards_inside_share", "forwards_outside_share", "forwards_unplaced_share")
        for row in rows:
            if row["messages"]:
                self.assertAlmostEqual(sum(row[kind] for kind in kinds), 1.0, places=3, msg=str(row))
            else:
                self.assertEqual([row[kind] for kind in kinds], [None] * 4)
        may = next(row for row in rows if not row["label_group"] and row["month"] == "2024-05")
        self.assertEqual((may["own_posts_share"], may["forwards_inside_share"]), (0.875, 0.125))

    def test_channels_join_once_and_the_last_months_cannot_tell_silence(self) -> None:
        whole = [row for row in self._rows(self._activity(), "monthly") if not row["label_group"]]
        self.assertEqual([row["new_channels"] for row in whole], [7, 0, 0])
        self.assertEqual([row["silent_channels"] for row in whole], [None, None, None])
        self.assertEqual([row["messages_per_channel_median"] for row in whole], [1, None, 1])

    def test_a_channel_that_posted_before_the_window_is_not_new_in_it(self) -> None:
        self._post(self.germans[0], "2024-09-10")
        self._post(self._channel("Latecomer", self.germany), "2024-09-12")
        result = self._activity(start_date=datetime.date(2024, 9, 1))
        whole = [row for row in self._rows(result, "monthly") if not row["label_group"]]
        self.assertEqual([(row["month"], row["messages"], row["new_channels"]) for row in whole], [("2024-09", 2, 1)])

    def test_a_channel_posting_after_the_window_has_not_gone_silent(self) -> None:
        for month in ("2024-08", "2024-09", "2024-10", "2024-11", "2024-12"):
            self._post(self.germans[0], f"{month}-10")
        # Every channel but the first stops in July; the window ends in November, the first posts in December.
        result = self._activity(end_date=datetime.date(2024, 11, 30))
        whole = {
            row["month"]: row["silent_channels"] for row in self._rows(result, "monthly") if not row["label_group"]
        }
        self.assertEqual(whole["2024-07"], 6)
        self.assertEqual([whole[month] for month in ("2024-09", "2024-10", "2024-11")], [None, None, None])
        self.assertEqual(sum(value or 0 for value in whole.values()), 6)

    def test_the_page_is_told_what_is_a_share_and_what_is_stacked(self) -> None:
        panels = {panel["id"]: panel for panel in self._activity().payload["panels"]}
        self.assertEqual(
            (panels["post-kinds-history"]["percent"], panels["post-kinds-history"]["stacked"]), (True, True)
        )
        self.assertEqual(
            (panels["views-concentration-history"]["percent"], panels["messages-history"]["percent"]), (True, False)
        )


class ActivityTotalsTests(ActivityFixture):
    def test_totals_by_label(self) -> None:
        rows = self._rows(self._activity(), "totals")
        whole = next(row for row in rows if not row["label_group"])
        self.assertEqual((whole["channels"], whole["subscribers"], whole["messages"]), (7, 70, 15))
        self.assertEqual((whole["forwards_inside"], whole["self_forwards"], whole["forwards_outside"]), (1, 0, 0))
        self.assertEqual((whole["first_message"], whole["last_message"]), ("2024-05-10", "2024-07-10"))
        nation = {row["label"]: row for row in rows if row["label_group"] == "Nation"}
        # A channel counts under the label it holds today, its messages under the label of their day.
        self.assertEqual(
            {label: row["channels"] for label, row in nation.items()}, {"Germany": 5, "UK": 1, "No Nation label": 1}
        )
        self.assertEqual(
            {label: row["messages"] for label, row in nation.items()}, {"Germany": 12, "UK": 1, "No Nation label": 2}
        )
        self.assertEqual(sum(row["views"] for row in nation.values()), whole["views"])

    def test_one_line_for_a_scope_taken_whole(self) -> None:
        whole = WholeScope()
        self.assertEqual(
            (whole.line_of(1, None), whole.channel_line(1), whole.lines()), (ALL, ALL, [(ALL, "All channels", ALL)])
        )


class LabelSplitTests(ActivityFixture):
    def _split(self, **kwargs) -> LabelSplit:
        from stats import series

        scope = series.Scope([channel.pk for channel in self.channels])
        return LabelSplit(series.with_day(scope.messages()), self.nation, scope.spine(), **kwargs)

    def test_the_page_groups_the_labels_beyond_the_ones_it_draws(self) -> None:
        self.assertEqual(
            [name for _key, name, _kind in self._split(max_labels=1).lines()],
            ["Germany", "Other (1)", "No Nation label"],
        )
        self.assertEqual(
            [name for _key, name, _kind in self._split(max_labels=None).lines()], ["Germany", "UK", "No Nation label"]
        )

    def test_a_ratio_is_a_total_over_a_total(self) -> None:
        split = self._split()
        day = datetime.date(2024, 5, 10)
        rows = [(self.germans[0].pk, day, 900, 9), (self.germans[1].pk, day, 100, 1), (self.unlabelled.pk, day, 0, 0)]
        lines = {line["label"]: line["values"] for line in split.ratios(rows)}
        self.assertEqual(lines["Germany"], [100.0, None, None])  # 1,000 over 10, not the mean of 100 and 100
        self.assertEqual(lines["No Nation label"], [None, None, None])


class ActivityExportTests(ActivityFixture):
    def _export(self, *flags: str) -> str:
        tmpdir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmpdir)
        with override_settings(BASE_DIR=Path(tmpdir)):
            os.symlink(Path(__file__).resolve().parent.parent / "webapp_engine", Path(tmpdir) / "webapp_engine")
            call_command(
                "structural_analysis",
                "--html",
                "--xlsx",
                "--csv",
                "--measures",
                "PAGERANK",
                *flags,
                name="site",
                stdout=io.StringIO(),
                stderr=io.StringIO(),
            )
        return os.path.join(tmpdir, "exports", "site")

    def test_an_export_carries_the_page_and_its_files(self) -> None:
        root = self._export()
        names = set(os.listdir(root))
        expected = {
            "activity.html",
            "activity.xlsx",
            "activity_monthly.csv",
            "activity_reactions.csv",
            "activity_totals.csv",
        }
        self.assertTrue(expected <= names, expected - names)
        with open(os.path.join(root, "data", "activity.json"), encoding="utf-8") as f:
            payload = json.load(f)
        self.assertEqual([view["name"] for view in payload["views"]], ["Whole network", "Organization", "Nation"])
        self.assertEqual(len(payload["panels"]), len(PANELS))
        with open(os.path.join(root, "activity_monthly.csv"), encoding="utf-8", newline="") as f:
            rows = list(csv.DictReader(f))
        self.assertEqual(rows[0]["month"], "2024-05")
        self.assertEqual((rows[0]["label_group"], rows[0]["messages"], rows[1]["views_per_post_mean"]), ("", "8", ""))
        workbook = openpyxl.load_workbook(os.path.join(root, "activity.xlsx"), read_only=True)
        self.assertEqual(workbook.sheetnames, ["About", "Monthly", "Reactions", "Totals"])
        with open(os.path.join(root, "index.html"), encoding="utf-8") as f:
            landing = f.read()
        self.assertIn('href="activity.html"', landing)
        self.assertIn("Activity over time", landing)
        with open(os.path.join(root, "activity.html"), encoding="utf-8") as f:
            page = f.read()
        for title in ("Totals", "Messages", "Views per post: mean and median", "Reactions per 1,000 views"):
            self.assertIn(f">{title}</h2>", page)
        self.assertIn('href="activity_monthly.csv"', page)  # the page's own downloads
        with open(os.path.join(root, "PARAMETERS.md"), encoding="utf-8") as f:
            self.assertIn("Activity over time", f.read())
        with open(os.path.join(root, "summary.json"), encoding="utf-8") as f:
            self.assertIs(json.load(f)["options"]["activity"], True)
        undescribed = [
            (name, header)
            for name in sorted(expected)
            if data_dictionary.has_columns(root, name)
            for sheet, headers in data_dictionary.columns_of(root, name)
            for header in headers
            if not data_dictionary.describe_column(header, name, sheet)
        ]
        self.assertEqual(undescribed, [])

    def test_no_activity_writes_none_of_it(self) -> None:
        root = self._export("--no-activity")
        self.assertFalse([name for name in os.listdir(root) if name.startswith("activity")])
        self.assertFalse(os.path.exists(os.path.join(root, "data", "activity.json")))
        with open(os.path.join(root, "summary.json"), encoding="utf-8") as f:
            self.assertIs(json.load(f)["options"]["activity"], False)

    def test_the_option_is_on_unless_refused(self) -> None:
        parser = Command().create_parser("manage.py", "structural_analysis")
        self.assertTrue(Command()._resolve_options(vars(parser.parse_args(["--measures", "PAGERANK"]))).do_activity)
        refused = vars(parser.parse_args(["--measures", "PAGERANK", "--no-activity"]))
        self.assertFalse(Command()._resolve_options(refused).do_activity)

    def test_the_landing_page_offers_the_three_tables(self) -> None:
        card = next(card for card in pages.CARDS if card.key == "activity")
        names = ["activity.xlsx", "activity_monthly.csv", "activity_reactions.csv", "activity_totals.csv"]
        self.assertEqual([name for name, _label in pages.downloads_of(card, names)], names)
