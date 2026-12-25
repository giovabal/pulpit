"""Tests of the event-impact interrupted time series (network.event_impact) and of the event label scope."""

import datetime

from django.contrib.auth.models import User
from django.test import TestCase, override_settings

from events.models import Event, EventType
from network import event_impact
from network.event_impact import _fit_at, _nw_lag, _ols_hac, _placebo_p, _placebo_weeks, compute_event_impact
from network.graph_builder import build_graph
from webapp.models import Message
from webapp.test_helpers import attribute, label_group, make_channel, make_label

import numpy as np

START = datetime.datetime(2024, 1, 1, 12, tzinfo=datetime.UTC)  # a Monday


class OlsHacTests(TestCase):
    def test_matches_a_direct_newey_west(self) -> None:
        rng = np.random.default_rng(0)
        n = 40
        x = np.column_stack([np.ones(n), np.arange(n), (np.arange(n) >= 20).astype(float)])
        y = 1 + 0.1 * np.arange(n) + 2 * x[:, 2] + rng.normal(size=n)
        beta, se = _ols_hac(x, y, np.zeros(n))
        # Reference: the textbook Bartlett-kernel sandwich, written out with loops.
        resid = y - x @ beta
        lag = _nw_lag(n)
        s = sum(np.outer(x[t] * resid[t], x[t] * resid[t]) for t in range(n))
        for k in range(1, lag + 1):
            w = 1 - k / (lag + 1)
            for t in range(k, n):
                g = np.outer(x[t] * resid[t], x[t - k] * resid[t - k])
                s = s + w * (g + g.T)
        inv = np.linalg.inv(x.T @ x)
        np.testing.assert_allclose(se, np.sqrt(np.diag(inv @ s @ inv)), rtol=1e-10)
        self.assertAlmostEqual(beta[2], 2.0, delta=1.0)

    def test_recovers_a_planted_level_and_slope_change(self) -> None:
        rng = np.random.default_rng(1)
        t = np.arange(60)
        y = 0.3 + 0.001 * t + 0.2 * (t >= 30) + 0.005 * (t - 30) * (t >= 30) + rng.normal(scale=0.01, size=60)
        fit = _fit_at(30, 26, {"network": y}, "share")
        self.assertAlmostEqual(fit["level"][0], 0.2, delta=0.02)
        self.assertAlmostEqual(fit["slope"][0], 0.005, delta=0.002)
        self.assertEqual((fit["n_pre"], fit["n_post"]), (26, 26))

    def test_comparative_design_isolates_the_affected_group(self) -> None:
        rng = np.random.default_rng(2)
        t = np.arange(60)
        trend = 0.4 + 0.002 * t
        shock = 0.1 * (t >= 30)  # a movement-wide shift both groups share …
        affected = trend + shock + 0.15 * (t >= 30) + rng.normal(scale=0.005, size=60)  # … plus the event's own
        comparison = trend + shock + rng.normal(scale=0.005, size=60)
        fit = _fit_at(30, 26, {"affected": affected, "comparison": comparison}, "share")
        self.assertAlmostEqual(fit["level"][0], 0.15, delta=0.02)

    def test_placebos_are_cut_as_the_event_is(self) -> None:
        # 100 weeks, window 26. An event with its whole window in the data is compared with every week that has
        # one too, half a window away from it; one 10 weeks from the end, with the weeks that leave 26 weeks
        # before and 10 after — never with a full window, whose effects vary far less.
        self.assertEqual(_placebo_weeks((26, 26), 100, [50], 13.0), [*range(26, 37), *range(64, 75)])
        cut = _placebo_weeks((26, 10), 100, [90], 13.0)
        self.assertEqual(cut, list(range(26, 77)))
        noise = np.random.default_rng(3).normal(size=100)
        event = _fit_at(90, 26, {"network": noise}, "share")
        self.assertEqual((event["lo"], event["hi"]), (64, 100))
        placebo = _fit_at(40, 26, {"network": noise}, "share", (26, 10))
        self.assertEqual((placebo["lo"], placebo["hi"], placebo["n_pre"], placebo["n_post"]), (14, 50, 26, 10))
        self.assertIsNone(_fit_at(95, 26, {"network": noise}, "share", (26, 10)))  # the shape leaves the data

    def test_an_event_near_the_end_of_the_data_is_not_flagged_on_noise(self) -> None:
        # Pure noise, the event 10 weeks before the end: its slope change is read on ten weeks. Against
        # placebos cut the same way it is unusual about one time in twenty; against full windows it was
        # one time in two.
        rng = np.random.default_rng(8)
        flagged = {"same shape": 0, "full windows": 0}
        runs = 300
        for _ in range(runs):
            series = {"network": rng.normal(size=130)}
            slope = _fit_at(120, 26, series, "share")["slope"][0]
            for name, shape in (("same shape", (26, 10)), ("full windows", (26, 26))):
                weeks = _placebo_weeks(shape, 130, [120], 13.0)
                placebos = [_fit_at(c, 26, series, "share", shape)["slope"][0] for c in weeks]
                flagged[name] += _placebo_p(slope, placebos) <= 0.05
        self.assertLess(flagged["same shape"] / runs, 0.10)
        self.assertGreater(flagged["full windows"] / runs, 0.30)

    def test_too_few_weeks_is_insufficient(self) -> None:
        y = np.full(60, np.nan)
        y[25:35] = 1.0
        self.assertIsNone(_fit_at(30, 26, {"network": y}, "share"))

    def test_a_silent_comparison_is_no_control(self) -> None:
        # A count is never missing: a comparison series of zeros would pass for a control, and the comparative
        # effect would be the affected series' own change. Asked for an active comparison, the fit refuses it.
        rng = np.random.default_rng(4)
        affected = 20 + rng.integers(0, 5, size=60).astype(float)
        silent = np.zeros(60)
        silent[:30] = 3.0  # it posted before the event, never after
        series = {"affected": affected, "comparison": silent}
        self.assertIsNotNone(_fit_at(30, 26, series, "count"))
        self.assertIsNone(_fit_at(30, 26, series, "count", active_comparison=True))
        series["comparison"] = 5 + rng.integers(0, 3, size=60).astype(float)
        self.assertIsNotNone(_fit_at(30, 26, series, "count", active_comparison=True))


@override_settings(TIME_ZONE="UTC")
class ComputeEventImpactTests(TestCase):
    def setUp(self) -> None:
        self.nation = label_group("Nation", is_primary=False)
        org = make_label("Org")
        self.italy, self.france = make_label("Italy", group=self.nation), make_label("France", group=self.nation)
        self.channels = []
        for i in range(4):
            channel = make_channel(telegram_id=i + 1, label=org, title=f"C{i}")
            attribute(channel, self.italy if i < 2 else self.france)
            self.channels.append(channel)
        self.event_type = EventType.objects.create(name="Ban", color="#aa0000")
        self._telegram_id = 1000

    def _post(self, channel, week: int, count: int, source=None) -> None:
        for k in range(count):
            self._telegram_id += 1
            Message.objects.create(
                telegram_id=self._telegram_id,
                channel=channel,
                forwarded_from=source,
                date=START + datetime.timedelta(weeks=week, hours=k),
            )

    def _history(self, after_italy: int, after_france: int, weeks: int = 120, break_week: int = 60) -> None:
        rng = np.random.default_rng(3)
        for week in range(weeks):
            for i, channel in enumerate(self.channels):
                base = 3 + int(rng.integers(0, 2))
                boost = (after_italy if i < 2 else after_france) if week >= break_week else 0
                self._post(channel, week, base + boost)
                # A forward every week keeps the in-scope citation graph connected.
                self._post(channel, week, 1, source=self.channels[(i + 1) % 4])
        for channel in self.channels:
            channel.save()

    def _event(self, week: int, subject: str, labels=()) -> Event:
        event = Event.objects.create(
            date=(START + datetime.timedelta(weeks=week)).date(), subject=subject, action=self.event_type
        )
        event.labels.set(labels)
        return event

    def _metric(self, payload, subject: str, key: str) -> dict:
        event = next(e for e in payload["events"] if e["subject"] == subject)
        return next(m for m in event["metrics"] if m["key"] == key)

    def test_unscoped_break_has_a_small_placebo_p(self) -> None:
        self._history(after_italy=6, after_france=6)
        self._event(60, "Crackdown")
        graph, *_ = build_graph()
        payload = compute_event_impact(graph, window_weeks=26)
        messages = self._metric(payload, "Crackdown", "messages")
        self.assertFalse(messages["insufficient"])
        self.assertGreater(messages["level"]["coef"], 0.3)  # log(1 + 2·(4+6+1)) vs log(1 + 2·(4+1)) … well above 0
        self.assertLess(messages["level"]["p_placebo"], 0.05)
        self.assertIsNotNone(messages["level"]["q"])
        self.assertGreater(messages["placebos"], 19)

    def test_no_break_gives_no_effect(self) -> None:
        self._history(after_italy=0, after_france=0)
        self._event(60, "Nothing happened")
        graph, *_ = build_graph()
        payload = compute_event_impact(graph, window_weeks=26)
        messages = self._metric(payload, "Nothing happened", "messages")
        self.assertGreater(messages["level"]["p_placebo"], 0.05)

    def test_scoped_event_compares_affected_with_the_rest(self) -> None:
        self._history(after_italy=6, after_france=0)
        self._event(60, "Italian ban", labels=[self.italy])
        graph, *_ = build_graph()
        payload = compute_event_impact(graph, window_weeks=26)
        event = next(e for e in payload["events"] if e["subject"] == "Italian ban")
        self.assertEqual(event["design"], "comparative")
        self.assertEqual(event["labels"], ["Nation: Italy"])
        messages = self._metric(payload, "Italian ban", "messages")
        self.assertGreater(messages["level"]["coef"], 0.3)
        self.assertIn("observed_affected", messages)
        self.assertIn("fit_comparison", messages)

    def test_close_events_are_flagged_as_confounded(self) -> None:
        self._history(after_italy=0, after_france=0)
        self._event(60, "First")
        self._event(70, "Second")
        graph, *_ = build_graph()
        payload = compute_event_impact(graph, window_weeks=26)
        first = next(e for e in payload["events"] if e["subject"] == "First")
        self.assertEqual(first["confounded_by"], ["Second"])
        rows = event_impact.effect_rows(payload)
        self.assertTrue(rows and all(len(r) == len(event_impact.EFFECT_COLUMNS) for r in rows))
        header, series = event_impact.series_rows(payload)
        self.assertEqual(len(series), len(payload["weeks"]))
        self.assertEqual(header[0], "Week")

    def test_a_channel_older_than_the_start_date_is_not_new(self) -> None:
        # Three channels post from week 0, the fourth from week 40. Read from week 20 on, only the fourth is new:
        # the others' first post inside the dates is not their first post.
        for week in range(60):
            for i, channel in enumerate(self.channels[:3]):
                self._post(channel, week, 1, source=self.channels[(i + 1) % 3])
        for week in range(40, 60):
            self._post(self.channels[3], week, 1, source=self.channels[0])
        start = (START + datetime.timedelta(weeks=20)).date()
        graph, *_ = build_graph(start_date=start)
        payload = compute_event_impact(graph, start_date=start)
        new = dict(zip(payload["weeks"], payload["series"]["new_channels"], strict=True))
        self.assertEqual(new.pop((START + datetime.timedelta(weeks=40)).date().isoformat()), 1)
        self.assertEqual(set(new.values()), {0})
        # With the whole history in the data the three are new in its first week.
        graph, *_ = build_graph()
        self.assertEqual(compute_event_impact(graph)["series"]["new_channels"][0], 3)

    def test_a_channel_that_enters_the_target_at_a_date_is_new_on_it(self) -> None:
        # The fourth channel posts from week 0 and is in target from week 30. Its earlier posts are read by no
        # series: week 30 is where the messages and the active channels begin to count it, and where it is new,
        # with or without a start date before it (the home charts read a new channel the same way).
        for week in range(60):
            for i, channel in enumerate(self.channels):
                self._post(channel, week, 1, source=self.channels[(i + 1) % 4])
        late = START + datetime.timedelta(weeks=30)
        self.channels[3].channel_labels.update(start=late.date())
        for start in (None, (START + datetime.timedelta(weeks=10)).date()):
            graph, *_ = build_graph(start_date=start)
            payload = compute_event_impact(graph, start_date=start)
            new = dict(zip(payload["weeks"], payload["series"]["new_channels"], strict=True))
            self.assertEqual(new[late.date().isoformat()], 1, start)
            self.assertEqual(sum(new.values()), 4 if start is None else 1, start)

    def test_a_run_that_starts_in_mid_week_has_no_new_channel_of_the_days_before(self) -> None:
        # Every channel first posts on the Monday; the run starts on the Wednesday of that week.
        for week in range(30):
            for i, channel in enumerate(self.channels):
                self._post(channel, week, 1, source=self.channels[(i + 1) % 4])
                Message.objects.create(
                    telegram_id=90000 + 10 * week + i,
                    channel=channel,
                    date=START + datetime.timedelta(weeks=week, days=3),
                )
        start = (START + datetime.timedelta(days=2)).date()
        graph, *_ = build_graph(start_date=start)
        payload = compute_event_impact(graph, start_date=start)
        self.assertEqual(sum(payload["series"]["new_channels"]), 0)

    def _environment(self, after: int, weeks: int = 120, break_week: int = 60, lead: int = 0) -> list:
        """Two environment channels the target cites, posting every week — ``lead`` weeks before the target's first
        message too — and ``after`` more messages a week from the break on."""
        rng = np.random.default_rng(5)
        surroundings = [
            make_channel(telegram_id=100 + i, title=f"E{i}", environment_depth=1, in_degree=1) for i in range(2)
        ]
        for week in range(-lead, weeks):
            for channel in surroundings:
                self._post(channel, week, 4 + int(rng.integers(0, 2)) + (after if week >= break_week else 0))
        for week in range(weeks):
            self._post(self.channels[0], week, 1, source=surroundings[week % 2])
        return surroundings

    def test_the_environment_is_the_control_of_an_unscoped_event(self) -> None:
        # The whole platform moves at the break: the target and its environment alike. The target's own series
        # shows the jump; set against the environment's, nothing is left of it.
        self._history(after_italy=6, after_france=6)
        self._environment(after=6, lead=10)
        self._event(60, "Platform-wide")
        graph, *_ = build_graph(environment_depth=1)
        payload = compute_event_impact(graph, environment_depth=1, window_weeks=26)
        self.assertEqual(payload["environment"]["channels"], 2)
        # The weeks are the target's: the environment's ten earlier weeks open no series.
        self.assertEqual(payload["weeks"][0], START.date().isoformat())
        self.assertEqual(len(payload["weeks"]), 120)
        # The network's series count the in-target channels alone (4 channels, 4 to 5 posts and a forward each;
        # the first of them one more forward, of the environment).
        self.assertLessEqual(max(payload["series"]["messages"][:60]), 4 * 6 + 1)
        self.assertGreaterEqual(min(payload["environment"]["series"]["messages"][:60]), 8)
        event = next(e for e in payload["events"] if e["subject"] == "Platform-wide")
        self.assertEqual((event["design"], event["comparison"]), ("single", None))
        own = self._metric(payload, "Platform-wide", "messages")
        self.assertGreater(own["level"]["coef"], 0.3)
        self.assertLess(own["level"]["p_placebo"], 0.05)
        self.assertEqual(event["control"]["comparison"], "environment")
        controlled = next(m for m in event["control"]["metrics"] if m["key"] == "messages")
        self.assertIn("observed_comparison", controlled)
        self.assertLess(abs(controlled["level"]["coef"]), 0.15)
        self.assertGreater(controlled["level"]["p_placebo"], 0.05)
        self.assertIsNotNone(controlled["level"]["q"])  # one family with the series' own tests
        rows = event_impact.effect_rows(payload)
        self.assertTrue(all(len(r) == len(event_impact.EFFECT_COLUMNS) for r in rows))
        compared = event_impact.EFFECT_COLUMNS.index("Compared with")
        self.assertEqual({r[compared] for r in rows}, {"", "the environment"})
        header, series = event_impact.series_rows(payload, environment=True)
        self.assertEqual((header[0], len(series)), ("Week", 120))

    def test_a_change_of_the_target_alone_stands_against_the_environment(self) -> None:
        self._history(after_italy=6, after_france=6)
        self._environment(after=0)
        self._event(60, "Crackdown")
        graph, *_ = build_graph(environment_depth=1)
        payload = compute_event_impact(graph, environment_depth=1, window_weeks=26)
        event = next(e for e in payload["events"] if e["subject"] == "Crackdown")
        controlled = next(m for m in event["control"]["metrics"] if m["key"] == "messages")
        self.assertGreater(controlled["level"]["coef"], 0.3)
        self.assertLess(controlled["level"]["p_placebo"], 0.05)

    def test_the_environment_joins_no_scoped_comparison(self) -> None:
        # The Italian channels and the French ones move together; the environment does not. Were it part of the
        # comparison, the shift of the whole target would read as Italy's own.
        self._history(after_italy=6, after_france=6)
        self._environment(after=0)
        self._event(60, "Italian ban", labels=[self.italy])
        graph, *_ = build_graph(environment_depth=1)
        payload = compute_event_impact(graph, environment_depth=1, window_weeks=26)
        event = next(e for e in payload["events"] if e["subject"] == "Italian ban")
        self.assertEqual((event["design"], event["comparison"]), ("comparative", "rest"))
        self.assertNotIn("control", event)
        messages = self._metric(payload, "Italian ban", "messages")
        self.assertLess(abs(messages["level"]["coef"]), 0.15)
        compared = event_impact.EFFECT_COLUMNS.index("Compared with")
        self.assertEqual({r[compared] for r in event_impact.effect_rows(payload)}, {"the other in-target channels"})

    def test_without_an_environment_there_is_no_control(self) -> None:
        self._history(after_italy=6, after_france=6)
        self._event(60, "Crackdown")
        graph, *_ = build_graph()
        payload = compute_event_impact(graph, window_weeks=26)
        self.assertNotIn("environment", payload)
        self.assertNotIn("control", payload["events"][0])
        self.assertEqual(event_impact.series_rows(payload, environment=True)[1], [])

    def test_timeline_events_carry_the_period_key(self) -> None:
        from network.periods import build_periods

        self._event(10, "Early", labels=[self.france])
        timeline = build_periods("quarter", None, datetime.date(2024, 1, 1), datetime.date(2024, 12, 31))
        (event,) = event_impact.timeline_events(timeline, "quarter")
        self.assertEqual(event["period_key"], "2024Q1")
        self.assertEqual(event["labels"], ["Nation: France"])


class EventScopeApiTests(TestCase):
    def setUp(self) -> None:
        self.user = User.objects.create_user("staff@example.org", password="x", is_staff=True)
        self.client.force_login(self.user)
        group = label_group("Nation", is_primary=False)
        self.germany = make_label("Germany", group=group)
        self.event_type = EventType.objects.create(name="Ban")

    def test_create_and_patch_label_scope(self) -> None:
        url = "/manage/api/events/"
        resp = self.client.post(
            url,
            {
                "date": "2025-03-01",
                "subject": "German ban",
                "action_id": self.event_type.pk,
                "label_ids": [self.germany.pk],
            },
            content_type="application/json",
        )
        self.assertEqual(resp.status_code, 201, resp.content)
        body = resp.json()
        self.assertEqual(body["label_ids"], [self.germany.pk])
        self.assertEqual(body["labels"][0]["group"], "Nation")
        detail = f"/manage/api/events/{body['id']}/"
        resp = self.client.patch(detail, {"label_ids": []}, content_type="application/json")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["labels"], [])
        self.assertEqual(Event.objects.get(pk=body["id"]).labels.count(), 0)
