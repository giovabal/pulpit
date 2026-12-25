"""Tests for the vacancy succession scorers (network.vacancy_analysis).

The scorers had two real bugs in their history (a wrong cos_in formula that
over-scored broad-audience candidates, and a card/export disagreement on deleted
messages) with no unit coverage; these tests pin the maths of every measure, the
null-model calibration, the new-vs-habit distinction, and the card/export
agreement contract.
"""

import datetime
import random
from unittest import mock

from django.core.cache import cache
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from network.stylometry import STYLE_MIN_WORDS, distort, frequent_words, normalise, style_similarities, word_count
from network.vacancy_analysis import (
    ALL_VACANCY_MEASURES,
    CLOSURE_LAST_MESSAGE,
    CLOSURE_RECORDED,
    DEFAULT_MAX_CANDIDATES,
    MIN_MONTHS_OBSERVED,
    MIN_ORPHANED_AMPLIFIERS,
    _bh_adjust,
    _hypergeom_sf,
    _scores_abc,
    _scores_origin,
    _scores_style,
    _shift_months,
    _successor_ranks,
    candidate_family,
    closure_after,
    closure_of,
    compute_vacancy_analysis,
    configured_max_candidates,
    data_check,
    last_message_closures,
    orphaned_amplifier_pks,
    vacancy_cases,
)
from webapp.models import ChannelVacancy, LabelGroup, LabelParent, Message
from webapp.test_helpers import make_channel, make_label

UTC = datetime.timezone.utc


class SmallFixture:
    """The scorer fixtures hold a few orphans and a few months: the data gate is lowered for them, and tested on its
    own (:class:`DataCheckTests`, :class:`EnoughDataTests`)."""

    @classmethod
    def setUpClass(cls) -> None:
        gate = mock.patch.multiple("network.vacancy_analysis", MIN_ORPHANED_AMPLIFIERS=0, MIN_MONTHS_OBSERVED=0)
        gate.start()
        cls.addClassCleanup(gate.stop)
        super().setUpClass()


class ShiftMonthsTests(TestCase):
    def test_shift_back_and_forward(self) -> None:
        self.assertEqual(_shift_months(datetime.date(2024, 1, 1), -12), datetime.date(2023, 1, 1))
        self.assertEqual(_shift_months(datetime.date(2024, 1, 1), 24), datetime.date(2026, 1, 1))

    def test_month_end_clamps(self) -> None:
        # Jan 31 − 1 month → Dec 31; Mar 31 − 1 month → Feb 29 (2024 is a leap year).
        self.assertEqual(_shift_months(datetime.date(2024, 1, 31), -1), datetime.date(2023, 12, 31))
        self.assertEqual(_shift_months(datetime.date(2024, 3, 31), -1), datetime.date(2024, 2, 29))


class HypergeomSfTests(TestCase):
    def test_exact_tail(self) -> None:
        # X ~ Hypergeom(N=10, K=5, n=4): P(X ≥ 4) = C(5,4)·C(5,0)/C(10,4) = 5/210.
        self.assertAlmostEqual(_hypergeom_sf(4, 10, 5, 4), 5 / 210)
        # P(X ≥ 1) with N=4, K=3, n=1 = 3/4 (single draw hits a marked item).
        self.assertAlmostEqual(_hypergeom_sf(1, 4, 3, 1), 0.75)

    def test_boundaries(self) -> None:
        self.assertEqual(_hypergeom_sf(0, 10, 5, 4), 1.0)  # ≥0 is certain
        self.assertEqual(_hypergeom_sf(5, 10, 5, 4), 0.0)  # more than min(K, n) is impossible
        self.assertAlmostEqual(_hypergeom_sf(4, 10, 4, 4), 1 / 210)  # all marked drawn

    def test_degenerate_inputs_are_conservative(self) -> None:
        for args in [(1, 0, 0, 0), (1, 10, 0, 4), (1, 10, 5, 0), (1, 4, 5, 2), (1, 4, 2, 5)]:
            self.assertEqual(_hypergeom_sf(*args), 1.0)


class BhAdjustTests(TestCase):
    def test_known_vector(self) -> None:
        adjusted = _bh_adjust([0.01, 0.04, 0.03, 0.5])
        expected = [0.04, 0.04 * 4 / 3, 0.04 * 4 / 3, 0.5]  # step-up with monotonicity
        for got, want in zip(adjusted, expected, strict=True):
            self.assertAlmostEqual(got, want)

    def test_single_p_unchanged(self) -> None:
        self.assertEqual(_bh_adjust([0.2]), [0.2])

    def test_empty(self) -> None:
        self.assertEqual(_bh_adjust([]), [])


class SuccessorRanksTests(TestCase):
    def test_tied_candidates_share_the_mean_of_their_places(self) -> None:
        candidates = [
            {"pk": 1, "scores": {"A": 0.9, "B": None}},
            {"pk": 2, "scores": {"A": 0.5, "B": 0.4}},
            {"pk": 3, "scores": {"A": 0.5, "B": 0.7}},
        ]
        # On A candidates 2 and 3 tie for places 2 and 3: each stands at 2.5, neither is "second".
        self.assertEqual(_successor_ranks(candidates, 2, {"A", "B"}), {"A": 2.5, "B": 2})
        self.assertEqual(_successor_ranks(candidates, 3, {"A", "B"}), {"A": 2.5, "B": 1})
        # A measure that tells nobody apart puts the successor in the middle of the list, not first.
        flat = [{"pk": pk, "scores": {"A": 0.0}} for pk in range(1, 6)]
        self.assertEqual(_successor_ranks(flat, 4, {"A"}), {"A": 3})
        # Unscored measure and absent successor → None ranks.
        self.assertEqual(_successor_ranks(candidates, 1, {"B"}), {"B": None})
        self.assertEqual(_successor_ranks(candidates, 99, {"A"}), {"A": None})


class VacancyScorerFixture(SmallFixture, TestCase):
    """One vacancy, three orphans, two candidates — every score hand-computed.

    Closure 2024-01-01; before-window [2023-01-01, 2024-01-01); after-window
    [2024-01-01, 2026-01-01]. Orphans o1..o3 forwarded the vacancy in the before
    window. Candidate c1 is forwarded after closure by o1 (who already forwarded it
    before — a habit) and o2 (new); it sources from s1, as the vacancy did, and
    archive-forwards the vacancy's own authored post (tg3) after the closure —
    the content universe is {(vacancy, 3)}, so c1's Content Continuity is 1.0.
    Candidate c2 is forwarded by o3 only and has no sources.
    """

    @classmethod
    def setUpTestData(cls) -> None:
        cls.org_amp = make_label(name="Amplifier org")
        cls.org_src = make_label(name="Source org")
        cls.vacancy_ch = make_channel(telegram_id=1, label=cls.org_amp, title="Vacancy")
        cls.o1 = make_channel(telegram_id=2, label=cls.org_amp, title="Orphan 1")
        cls.o2 = make_channel(telegram_id=3, label=cls.org_amp, title="Orphan 2")
        cls.o3 = make_channel(telegram_id=4, label=cls.org_amp, title="Orphan 3")
        cls.s1 = make_channel(telegram_id=5, label=cls.org_src, title="Source 1")
        cls.s2 = make_channel(telegram_id=6, label=cls.org_src, title="Source 2")
        cls.c1 = make_channel(telegram_id=7, label=cls.org_amp, title="Candidate 1")
        cls.c2 = make_channel(telegram_id=8, label=cls.org_amp, title="Candidate 2")

        before = datetime.datetime(2023, 6, 15, tzinfo=UTC)
        # Orphans: each forwards the vacancy inside the before-window.
        for tid, orphan in enumerate([cls.o1, cls.o2, cls.o3], start=1):
            Message.objects.create(telegram_id=tid, channel=orphan, forwarded_from=cls.vacancy_ch, date=before)
        # The vacancy's before-window source portfolio: s1 and s2.
        Message.objects.create(
            telegram_id=1, channel=cls.vacancy_ch, forwarded_from=cls.s1, date=datetime.datetime(2023, 5, 1, tzinfo=UTC)
        )
        Message.objects.create(
            telegram_id=2, channel=cls.vacancy_ch, forwarded_from=cls.s2, date=datetime.datetime(2023, 5, 2, tzinfo=UTC)
        )
        # The vacancy's own authored post — its content universe for Content Continuity.
        # (Its two forwards above carry no origin fields, so they are skipped.)
        Message.objects.create(telegram_id=3, channel=cls.vacancy_ch, date=datetime.datetime(2023, 11, 15, tzinfo=UTC))
        # o1 already forwarded c1 before the closure → pre-existing habit, not adoption.
        Message.objects.create(
            telegram_id=10, channel=cls.o1, forwarded_from=cls.c1, date=datetime.datetime(2023, 7, 1, tzinfo=UTC)
        )
        # After closure (2024-01-01): o1 and o2 forward c1 exactly 30 days in;
        # o3 forwards c2 on 2024-06-01 (152 days in — 2024 is a leap year).
        after_30d = datetime.datetime(2024, 1, 31, tzinfo=UTC)
        Message.objects.create(telegram_id=11, channel=cls.o1, forwarded_from=cls.c1, date=after_30d)
        Message.objects.create(telegram_id=12, channel=cls.o2, forwarded_from=cls.c1, date=after_30d)
        Message.objects.create(
            telegram_id=13, channel=cls.o3, forwarded_from=cls.c2, date=datetime.datetime(2024, 6, 1, tzinfo=UTC)
        )
        # c1 sources from s1 in the after-window (its own first message) and
        # archive-forwards the vacancy's authored post tg3 — the rebrand tell.
        Message.objects.create(
            telegram_id=1, channel=cls.c1, forwarded_from=cls.s1, date=datetime.datetime(2024, 2, 15, tzinfo=UTC)
        )
        Message.objects.create(
            telegram_id=2,
            channel=cls.c1,
            forwarded_from=cls.vacancy_ch,
            date=datetime.datetime(2024, 2, 1, tzinfo=UTC),
            fwd_from_channel_post=3,
            fwd_from_date=datetime.datetime(2023, 11, 15, tzinfo=UTC),
        )
        cls.vacancy = ChannelVacancy.objects.create(
            channel=cls.vacancy_ch, closure_date=datetime.date(2024, 1, 1), successor=cls.c1
        )


class ContainerPrimaryGroupBrokerageTests(SmallFixture, TestCase):
    """A primary group whose labels only contain other labels: the organisation is read through the labels below.

    No channel holds a label of a container group, so reading that group alone leaves every channel without an
    organisation and every candidate without a brokerage score.
    """

    @classmethod
    def setUpTestData(cls) -> None:
        LabelGroup.objects.update(is_primary=False)  # the migrations leave a primary group: one at a time
        regions = LabelGroup.objects.create(name="Region", is_partition=True, is_primary=True, is_container=True)
        areas = LabelGroup.objects.create(name="Area", is_partition=True)
        north = make_label(name="North", group=regions, is_in_target=False)
        south = make_label(name="South", group=regions, is_in_target=False)
        north_a = make_label(name="North A", group=areas)
        north_b = make_label(name="North B", group=areas)
        south_a = make_label(name="South A", group=areas)
        for child, parent in ((north_a, north), (north_b, north), (south_a, south)):
            LabelParent.objects.create(label=child, parent=parent)
        cls.vacancy_ch = make_channel(telegram_id=1, label=north_a, title="Vacancy")
        cls.o1 = make_channel(telegram_id=2, label=north_a, title="Orphan 1")
        cls.o2 = make_channel(telegram_id=3, label=north_b, title="Orphan 2")
        cls.s1 = make_channel(telegram_id=4, label=south_a, title="Source 1")
        cls.c1 = make_channel(telegram_id=5, label=north_a, title="Candidate 1")
        cls.c2 = make_channel(telegram_id=6, label=north_b, title="Candidate 2")

        def msg(tid, channel, date, fwd):
            Message.objects.create(telegram_id=tid, channel=channel, date=date, forwarded_from=fwd)

        before = datetime.datetime(2023, 6, 15, tzinfo=UTC)
        after = datetime.datetime(2024, 2, 1, tzinfo=UTC)
        msg(1, cls.o1, before, cls.vacancy_ch)
        msg(1, cls.o2, before, cls.vacancy_ch)
        msg(1, cls.vacancy_ch, before, cls.s1)
        # c1 takes the vacancy's place: a southern source, a northern audience. c2 is read by the north as well,
        # but draws on the north.
        msg(2, cls.o1, after, cls.c1)
        msg(1, cls.c1, after, cls.s1)
        msg(2, cls.o2, after, cls.c2)
        msg(1, cls.c2, after, cls.o1)
        ChannelVacancy.objects.create(channel=cls.vacancy_ch, closure_date=datetime.date(2024, 1, 1))
        vacancy = compute_vacancy_analysis(selected_measures={"BROKERAGE"})["vacancies"][0]
        cls.by_pk = {c["pk"]: c for c in vacancy["candidates"]}

    def test_organisation_is_the_container_label_above_the_held_one(self) -> None:
        # The two orphans hold different areas of one region: the vacancy spans the single pair (South, North).
        self.assertEqual(self.by_pk[self.c1.pk]["scores"]["BROKERAGE"], 1.0)
        self.assertEqual(self.by_pk[self.c2.pk]["scores"]["BROKERAGE"], 0.0)


class ComputeVacancyAnalysisTests(VacancyScorerFixture):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.payload = compute_vacancy_analysis(selected_measures=set(ALL_VACANCY_MEASURES))
        vac = cls.payload["vacancies"][0]
        cls.by_pk = {c["pk"]: c for c in vac["candidates"]}
        cls.vac = vac

    def test_orphans_and_candidates(self) -> None:
        self.assertEqual(self.vac["orphaned_count"], 3)
        self.assertEqual(set(self.by_pk), {self.c1.pk, self.c2.pk})

    def test_amplifier_coverage(self) -> None:
        self.assertEqual(self.by_pk[self.c1.pk]["scores"]["AMPLIFIER_JACCARD"], round(2 / 3, 3))
        self.assertEqual(self.by_pk[self.c2.pk]["scores"]["AMPLIFIER_JACCARD"], round(1 / 3, 3))

    def test_new_adopter_coverage_excludes_habit(self) -> None:
        # o1's re-adoption of c1 is a before-window habit; only o2 is a new adopter.
        c1 = self.by_pk[self.c1.pk]
        self.assertEqual(c1["scores"]["NEW_ADOPTERS"], round(1 / 3, 3))
        self.assertEqual(c1["new_adopter_count"], 1)
        c2 = self.by_pk[self.c2.pk]
        self.assertEqual(c2["scores"]["NEW_ADOPTERS"], round(1 / 3, 3))
        self.assertEqual(c2["new_adopter_count"], 1)

    def test_neighbour_set_equivalence(self) -> None:
        # c1: cos_in = 2/√(3·2), cos_out = 1/√(2·2) (its sources are {s1, vacancy} —
        # the archive forward counts); c2: cos_in = 1/√3, cos_out = 0.
        self.assertEqual(
            self.by_pk[self.c1.pk]["scores"]["STRUCTURAL_EQUIV"],
            round(0.5 * (2 / 6**0.5) + 0.5 * (1 / 2), 3),
        )
        self.assertEqual(self.by_pk[self.c2.pk]["scores"]["STRUCTURAL_EQUIV"], round(0.5 * (1 / 3**0.5), 3))

    def test_brokerage_overlap(self) -> None:
        # Vacancy spans {(src-org, amp-org)}; c1 spans that pair plus (amp-org, amp-org)
        # via its archive forward of the vacancy → Jaccard 1/2; c2 has no sources →
        # empty pair set → 0.0.
        self.assertEqual(self.by_pk[self.c1.pk]["scores"]["BROKERAGE"], 0.5)
        self.assertEqual(self.by_pk[self.c2.pk]["scores"]["BROKERAGE"], 0.0)

    def test_content_continuity(self) -> None:
        # Content universe = {(vacancy, 3)} (the authored post; the vacancy's own
        # forwards carry no origin fields and are skipped). c1 re-circulates exactly
        # that origin → 1/√(1·1) = 1.0, one archive forward; c2 circulates no
        # pre-closure content → 0.0.
        c1 = self.by_pk[self.c1.pk]
        self.assertEqual(c1["scores"]["ORIGIN_OVERLAP"], 1.0)
        self.assertEqual(c1["archive_forward_count"], 1)
        c2 = self.by_pk[self.c2.pk]
        self.assertEqual(c2["scores"]["ORIGIN_OVERLAP"], 0.0)
        self.assertEqual(c2["archive_forward_count"], 0)

    def test_origin_significance(self) -> None:
        # Population = {(vacancy, 3)} (c1's archive forward is the only after-window
        # row with a pre-closure origin date), all of it marked → c1: 1 draw, 1 hit
        # over a fully marked pool → p = q = 1.0. c2 circulates no old content: not
        # tested.
        sig1 = self.by_pk[self.c1.pk]["significance"]["origins"]
        self.assertAlmostEqual(sig1["p"], 1.0)
        self.assertAlmostEqual(sig1["q"], 1.0)
        self.assertIsNone(self.by_pk[self.c2.pk]["significance"]["origins"])

    def test_temporal_adoption(self) -> None:
        # c1: coverage 2/3, mean delay 30 days → (2/3)/2; c2: 1/3 over 152 days.
        self.assertEqual(self.by_pk[self.c1.pk]["scores"]["TEMPORAL"], round((2 / 3) / 2, 3))
        self.assertEqual(self.by_pk[self.c2.pk]["scores"]["TEMPORAL"], round((1 / 3) / (1 + 152 / 30), 3))

    def test_amplifier_significance(self) -> None:
        # Active-amplifier universe = {o1, o2, o3, c1} (c1 forwards s1), marked = 3 orphans.
        # c1: overlap 2 of a 2-set → p = C(3,2)/C(4,2) = 0.5; c2: 1 of 1 → p = 3/4.
        # The family is every channel that could have been a candidate — the in-target channels forwarded by
        # an in-target one after the closure: c1, c2 and s1 — so BH over [0.5, 0.75] in a family of 3:
        # 0.75 × 3/2 and 0.5 × 3/1, both capped at 1.
        self.assertEqual(self.vac["candidate_family"], 3)
        sig1 = self.by_pk[self.c1.pk]["significance"]["amplifiers"]
        sig2 = self.by_pk[self.c2.pk]["significance"]["amplifiers"]
        self.assertAlmostEqual(sig1["p"], 0.5)
        self.assertAlmostEqual(sig2["p"], 0.75)
        self.assertAlmostEqual(sig1["q"], 1.0)
        self.assertAlmostEqual(sig2["q"], 1.0)

    def test_source_significance(self) -> None:
        # Source universe = {vacancy, s1, s2, c1, c2}; vacancy sources = 2.
        # c1 draws {s1, vacancy} (2 draws, 1 hit) → p = 1 − C(3,2)/C(5,2) = 0.7,
        # the one test made in a family of 3 → q = 0.7 × 3, capped at 1.
        sig1 = self.by_pk[self.c1.pk]["significance"]["sources"]
        self.assertAlmostEqual(sig1["p"], 0.7)
        self.assertAlmostEqual(sig1["q"], 1.0)
        # c2 has no sources: no data ≠ evidence, so it is not tested.
        self.assertIsNone(self.by_pk[self.c2.pk]["significance"]["sources"])

    def test_successor_and_validation(self) -> None:
        self.assertTrue(self.by_pk[self.c1.pk].get("is_successor"))
        succ = self.vac["successor"]
        self.assertEqual(succ["pk"], self.c1.pk)
        self.assertTrue(succ["in_candidates"])
        # Writing style has no text to read in this fixture: the successor is unscored there, a miss. On
        # New-adopter Coverage it ties with the other candidate (1/3 each): places 1 and 2, so 1.5 — not first.
        self.assertEqual(succ["ranks"], {**dict.fromkeys(ALL_VACANCY_MEASURES, 1), "NEW_ADOPTERS": 1.5, "STYLE": None})
        validation = self.payload["validation"]
        self.assertEqual(validation["n_labelled"], 1)
        for m in set(ALL_VACANCY_MEASURES) - {"STYLE", "NEW_ADOPTERS"}:
            self.assertEqual(validation["per_measure"][m]["hits_at_1"], 1)
            self.assertEqual(validation["per_measure"][m]["mrr"], 1.0)
        tied = validation["per_measure"]["NEW_ADOPTERS"]
        self.assertEqual((tied["hits_at_1"], tied["hits_at_3"], tied["mrr"]), (0, 1, 0.667))
        self.assertEqual(validation["per_measure"]["STYLE"]["hits_at_5"], 0)
        self.assertEqual(self.vac["style"]["words"], 0)

    def test_no_successor_yields_null_validation(self) -> None:
        self.vacancy.successor = None
        self.vacancy.save()
        payload = compute_vacancy_analysis(selected_measures={"AMPLIFIER_JACCARD"})
        self.assertIsNone(payload["validation"])
        self.assertIsNone(payload["vacancies"][0]["successor"])


class VacancyAnalysisCardTests(VacancyScorerFixture):
    """The interactive card shares the scorer with the export; the only difference is
    display filtering — only_after_vacancy must not change any candidate's scores."""

    def setUp(self) -> None:
        cache.clear()

    def _get(self, **params) -> dict:
        url = reverse("channel-vacancy-analysis", kwargs={"pk": self.vacancy_ch.pk})
        response = self.client.get(url, params)
        self.assertEqual(response.status_code, 200)
        return response.json()

    def test_card_scores_match_export(self) -> None:
        data = self._get(only_after_vacancy="0")
        by_pk = {c["pk"]: c for c in data["candidates"]}
        export = compute_vacancy_analysis(selected_measures=set(ALL_VACANCY_MEASURES))
        export_by_pk = {c["pk"]: c for c in export["vacancies"][0]["candidates"]}
        for pk, card in by_pk.items():
            self.assertEqual(card["score_a"], export_by_pk[pk]["scores"]["AMPLIFIER_JACCARD"])
            self.assertEqual(card["score_new"], export_by_pk[pk]["scores"]["NEW_ADOPTERS"])
            self.assertEqual(card["score_b"], export_by_pk[pk]["scores"]["STRUCTURAL_EQUIV"])
            self.assertEqual(card["score_c"], export_by_pk[pk]["scores"]["BROKERAGE"])
            self.assertEqual(card["score_o"], export_by_pk[pk]["scores"]["ORIGIN_OVERLAP"])
            self.assertEqual(card["archive_forward_count"], export_by_pk[pk]["archive_forward_count"])
            amp_sig = export_by_pk[pk]["significance"]["amplifiers"]
            self.assertEqual(card["q_amp"], amp_sig["q"] if amp_sig else None)
            origin_sig = export_by_pk[pk]["significance"]["origins"]
            self.assertEqual(card["q_origin"], origin_sig["q"] if origin_sig else None)
            self.assertEqual(card["score_s"], export_by_pk[pk]["scores"]["STYLE"])
            self.assertEqual(card["style_rank"], export_by_pk[pk]["style_rank"])
            # Writing style comes with a place, never with a q or a star.
            self.assertNotIn("style", export_by_pk[pk]["significance"])
            self.assertNotIn("q_style", card)
            self.assertEqual(card["reupload_count"], export_by_pk[pk]["reupload_count"])
        self.assertEqual(data["style"], export["vacancies"][0]["style"])

    def test_only_after_filters_display_not_scores(self) -> None:
        unfiltered = self._get(only_after_vacancy="0")
        filtered = self._get(only_after_vacancy="1")
        # c1's first own message is after the closure → kept; c2 has none → dropped.
        self.assertEqual({c["pk"] for c in unfiltered["candidates"]}, {self.c1.pk, self.c2.pk})
        self.assertEqual({c["pk"] for c in filtered["candidates"]}, {self.c1.pk})
        c1_unfiltered = next(c for c in unfiltered["candidates"] if c["pk"] == self.c1.pk)
        c1_filtered = filtered["candidates"][0]
        keys = (
            "score_a",
            "score_new",
            "score_b",
            "score_c",
            "score_o",
            "score_s",
            "q_amp",
            "q_origin",
            "style_rank",
            "new_adopter_count",
        )
        for key in keys:
            self.assertEqual(c1_filtered[key], c1_unfiltered[key])

    def test_successor_flag(self) -> None:
        data = self._get(only_after_vacancy="0")
        flags = {c["pk"]: c["is_successor"] for c in data["candidates"]}
        self.assertTrue(flags[self.c1.pk])
        self.assertFalse(flags[self.c2.pk])

    @override_settings(SA_VACANCY_MAX_CANDIDATES=1)
    def test_card_uses_configured_candidate_cap(self) -> None:
        # The card and the export keep the same list (the card used to hard-code 30 candidates). With a cap of
        # 1 only c1 (2 orphaned amplifiers) is scored — and its q is still adjusted over the three channels
        # that could have been candidates, not over the one kept: 0.5 × 3, capped at 1. The cap decides what is
        # shown, never how strict the adjustment is.
        data = self._get(only_after_vacancy="0")
        self.assertEqual([c["pk"] for c in data["candidates"]], [self.c1.pk])
        self.assertAlmostEqual(data["candidates"][0]["q_amp"], 1.0)
        self.assertEqual(data["candidate_family"], 3)
        self.assertEqual(data["max_candidates"], 1)
        export = compute_vacancy_analysis(selected_measures=set(ALL_VACANCY_MEASURES))
        self.assertEqual(export["max_candidates"], 1)
        (export_c1,) = export["vacancies"][0]["candidates"]
        self.assertEqual(data["candidates"][0]["q_amp"], export_c1["significance"]["amplifiers"]["q"])
        self.assertEqual(data["candidates"][0]["q_origin"], export_c1["significance"]["origins"]["q"])


class ConfiguredMaxCandidatesTests(TestCase):
    """The card and the export's default share one candidate cap source."""

    @override_settings(SA_VACANCY_MAX_CANDIDATES=7)
    def test_reads_configured_value(self) -> None:
        self.assertEqual(configured_max_candidates(), 7)

    def test_invalid_values_fall_back_to_factory_default(self) -> None:
        for bad in (None, 0, -3, "x"):
            with self.subTest(value=bad), override_settings(SA_VACANCY_MAX_CANDIDATES=bad):
                self.assertEqual(configured_max_candidates(), DEFAULT_MAX_CANDIDATES)


class SelfForwardExclusionTests(SmallFixture, TestCase):
    """Self-forwards are not amplification anywhere in the vacancy analysis.

    Closure 2024-01-01. Orphans o1 (org A) and o2 (org B) forward the vacancy in the
    before-window; the vacancy — not lost, so in-target — also forwards *itself* there
    and must not become its own orphan. Its sources are s1 (out of target) and o2 (the
    o2 forward carries origin (o2, 5), the whole content universe). After the closure o1 adopts
    o2 (30 days in) and o2 sources from s1 — the legitimate signal. The traps: o2
    self-forwards its old post (o2, 5) 10 days in (must not count o2 as its own
    adopter, amplifier, source or re-circulated origin), and o1 self-forwards (must not
    put o1 in the candidate list on its own re-posts). Every expected value below is
    the self-forward-free one.
    """

    @classmethod
    def setUpTestData(cls) -> None:
        org_a = make_label(name="Org A")
        org_b = make_label(name="Org B")
        # Out of target, so s1 has an org for Brokerage but is never itself a candidate.
        org_src = make_label(name="Source org", is_in_target=False)
        cls.vacancy_ch = make_channel(telegram_id=1, label=org_a, title="Vacancy")
        cls.o1 = make_channel(telegram_id=2, label=org_a, title="Orphan 1")
        cls.o2 = make_channel(telegram_id=3, label=org_b, title="Orphan 2")
        cls.s1 = make_channel(telegram_id=4, label=org_src, title="Source 1")

        def msg(tid, channel, date, fwd=None, post=None, fwd_date=None):
            Message.objects.create(
                telegram_id=tid,
                channel=channel,
                date=date,
                forwarded_from=fwd,
                fwd_from_channel_post=post,
                fwd_from_date=fwd_date,
            )

        def dt(*args):
            return datetime.datetime(*args, tzinfo=UTC)

        # Before-window.
        msg(1, cls.o1, dt(2023, 6, 15), fwd=cls.vacancy_ch)
        msg(1, cls.o2, dt(2023, 6, 15), fwd=cls.vacancy_ch)
        msg(1, cls.vacancy_ch, dt(2023, 5, 1), fwd=cls.s1)
        msg(2, cls.vacancy_ch, dt(2023, 5, 2), fwd=cls.o2, post=5, fwd_date=dt(2023, 4, 30))
        msg(3, cls.vacancy_ch, dt(2023, 6, 20), fwd=cls.vacancy_ch)  # trap: vacancy self-forward
        # After-window.
        msg(2, cls.o1, dt(2024, 1, 31), fwd=cls.o2)
        msg(2, cls.o2, dt(2024, 2, 15), fwd=cls.s1)
        msg(3, cls.o2, dt(2024, 1, 11), fwd=cls.o2, post=5, fwd_date=dt(2023, 4, 30))  # trap: o2 self-forward
        msg(3, cls.o1, dt(2024, 3, 1), fwd=cls.o1)  # trap: o1 self-forward
        ChannelVacancy.objects.create(channel=cls.vacancy_ch, closure_date=datetime.date(2024, 1, 1))

        cls.payload = compute_vacancy_analysis(selected_measures=set(ALL_VACANCY_MEASURES))
        cls.vac = cls.payload["vacancies"][0]
        cls.by_pk = {c["pk"]: c for c in cls.vac["candidates"]}

    def test_vacancy_self_forward_is_not_its_own_orphan(self) -> None:
        self.assertEqual(orphaned_amplifier_pks(self.vacancy_ch, datetime.date(2024, 1, 1)), {self.o1.pk, self.o2.pk})
        self.assertEqual(self.vac["orphaned_count"], 2)

    def test_orphan_does_not_enter_candidates_on_own_self_forwards(self) -> None:
        self.assertEqual(set(self.by_pk), {self.o2.pk})

    def test_orphan_is_not_its_own_adopter(self) -> None:
        o2 = self.by_pk[self.o2.pk]
        self.assertEqual(o2["amplifier_count"], 1)  # o1 only
        self.assertEqual(o2["scores"]["AMPLIFIER_JACCARD"], 0.5)
        self.assertEqual(o2["scores"]["NEW_ADOPTERS"], 0.5)
        self.assertEqual(o2["new_adopter_count"], 1)
        # Coverage 1/2 at o1's 30-day delay; o2's own 10-day re-post doesn't count.
        self.assertEqual(o2["scores"]["TEMPORAL"], 0.25)

    def test_neighbour_sets_exclude_self(self) -> None:
        # cos_in = |{o1,o2} ∩ {o1}| / √(2·1); cos_out = |{s1,o2} ∩ {s1}| / √(2·1) —
        # neither the vacancy nor o2 is its own source or amplifier.
        self.assertEqual(self.by_pk[self.o2.pk]["scores"]["STRUCTURAL_EQUIV"], round(1 / 2**0.5, 3))

    def test_brokerage_excludes_self(self) -> None:
        # Vacancy pairs {src, B} × {A, B} = 4; o2 spans only (src, A) — not (B, ·) via
        # its self-source nor (·, B) via its self-amplification → 1/4.
        self.assertEqual(self.by_pk[self.o2.pk]["scores"]["BROKERAGE"], 0.25)

    def test_self_forward_is_not_recirculated_origin(self) -> None:
        # Universe {(o2, 5)}: o2 re-posting its own old post is not continuing the
        # vacancy's stream, so it circulates no old content at all → 0.0, untested.
        o2 = self.by_pk[self.o2.pk]
        self.assertEqual(o2["scores"]["ORIGIN_OVERLAP"], 0.0)
        self.assertEqual(o2["archive_forward_count"], 0)
        self.assertIsNone(o2["significance"]["origins"])

    def test_source_null_excludes_self(self) -> None:
        # Source universe {vacancy, s1, o2} (no self-forward targets), marked {s1, o2};
        # o2 draws {s1}, 1 hit → p = 2/3, sole test → q = p.
        sig = self.by_pk[self.o2.pk]["significance"]["sources"]
        self.assertAlmostEqual(sig["p"], 0.6667)
        self.assertAlmostEqual(sig["q"], 0.6667)

    def test_card_matches(self) -> None:
        cache.clear()
        url = reverse("channel-vacancy-analysis", kwargs={"pk": self.vacancy_ch.pk})
        data = self.client.get(url, {"only_after_vacancy": "0"}).json()
        self.assertEqual(data["orphaned_count"], 2)
        self.assertEqual([c["pk"] for c in data["candidates"]], [self.o2.pk])
        card = data["candidates"][0]
        self.assertEqual(card["amplifier_count"], 1)
        self.assertEqual(card["score_a"], 0.5)
        self.assertEqual(card["score_o"], 0.0)


class LostVacancySourceNullTests(SmallFixture, TestCase):
    """The source-overlap null when the vacancy is marked lost.

    A closed vacancy is typically ``is_lost`` — out of ``in_target()`` — while its
    messages stay alive. Its four before-window sources s1..s4 are cited by no one else
    except s1 (by candidate c after the closure). The universe must still contain all
    four (marked ⊆ universe): {vacancy, c, s1, s2, s3, s4} = 6, marked 4, c draws {s1}
    with 1 hit → p = 4/6. Built from in-target citers only, the universe was
    {vacancy, c, s1} = 3 < 4 marked — inconsistent, degenerating to p = 1.0.
    """

    @classmethod
    def setUpTestData(cls) -> None:
        org = make_label(name="Org")
        src_org = make_label(name="Source org")
        cls.vacancy_ch = make_channel(telegram_id=1, label=org, title="Vacancy", is_lost=True)
        cls.o1 = make_channel(telegram_id=2, label=org, title="Orphan")
        cls.c = make_channel(telegram_id=3, label=org, title="Candidate")
        sources = [make_channel(telegram_id=10 + i, label=src_org, title=f"Source {i}") for i in range(1, 5)]
        Message.objects.create(
            telegram_id=1,
            channel=cls.o1,
            forwarded_from=cls.vacancy_ch,
            date=datetime.datetime(2023, 6, 15, tzinfo=UTC),
        )
        for i, src in enumerate(sources, start=1):
            Message.objects.create(
                telegram_id=i,
                channel=cls.vacancy_ch,
                forwarded_from=src,
                date=datetime.datetime(2023, 5, i, tzinfo=UTC),
            )
        Message.objects.create(
            telegram_id=2, channel=cls.o1, forwarded_from=cls.c, date=datetime.datetime(2024, 2, 1, tzinfo=UTC)
        )
        Message.objects.create(
            telegram_id=1, channel=cls.c, forwarded_from=sources[0], date=datetime.datetime(2024, 2, 15, tzinfo=UTC)
        )
        ChannelVacancy.objects.create(channel=cls.vacancy_ch, closure_date=datetime.date(2024, 1, 1))

    def test_vacancy_sources_are_in_the_universe(self) -> None:
        payload = compute_vacancy_analysis(selected_measures={"STRUCTURAL_EQUIV"})
        (cand,) = payload["vacancies"][0]["candidates"]
        self.assertEqual(cand["pk"], self.c.pk)
        sig = cand["significance"]["sources"]
        self.assertAlmostEqual(sig["p"], 0.6667)
        # Two channels could have been candidates (c, and the source c forwards): 0.6667 × 2, capped at 1.
        self.assertAlmostEqual(sig["q"], 1.0)


class ScoresOriginTests(TestCase):
    """Content-continuity scorer (_scores_origin), every quantity hand-computed.

    Closure 2024-01-01. The vacancy's content universe holds 4 origins: (a, 101)
    curated (forwarded in the before-window), (v, 7) authored and crawled, (v, 55)
    authored and testified by w's before-window forward, (v, 88) authored and
    testified only by candidate z's post-closure archive forward. A fieldless
    vacancy forward exercises the skip path. Candidate x re-circulates (a, 101),
    (v, 55) and the out-of-universe (b, 201); its forward of (c, 301) has a
    post-closure origin date and is excluded. y circulates only (b, 201); z only
    the archive origin (v, 88). w's three after-window forwards of d enrich the
    null population to 7 origins, 3 of them marked.
    """

    BEFORE_START = datetime.datetime(2023, 1, 1, tzinfo=UTC)
    CLOSURE = datetime.datetime(2024, 1, 1, tzinfo=UTC)
    AFTER_END = datetime.datetime(2026, 1, 1, tzinfo=UTC)

    @classmethod
    def setUpTestData(cls) -> None:
        org = make_label(name="Org")
        cls.v = make_channel(telegram_id=1, label=org, title="Vacancy")
        cls.w = make_channel(telegram_id=2, label=org, title="Witness")
        cls.x = make_channel(telegram_id=3, label=org, title="Candidate X")
        cls.y = make_channel(telegram_id=4, label=org, title="Candidate Y")
        cls.z = make_channel(telegram_id=5, label=org, title="Candidate Z")
        cls.a = make_channel(telegram_id=6, title="Origin A")
        cls.b = make_channel(telegram_id=7, title="Origin B")
        cls.c = make_channel(telegram_id=8, title="Origin C")
        cls.d = make_channel(telegram_id=9, title="Origin D")

        def msg(tid, channel, date, fwd=None, post=None, fwd_date=None):
            Message.objects.create(
                telegram_id=tid,
                channel=channel,
                date=date,
                forwarded_from=fwd,
                fwd_from_channel_post=post,
                fwd_from_date=fwd_date,
            )

        def dt(*args):
            return datetime.datetime(*args, tzinfo=UTC)

        # Universe: curated (a, 101); a fieldless forward (skipped); authored (v, 7).
        msg(1, cls.v, dt(2023, 5, 1), fwd=cls.a, post=101, fwd_date=dt(2023, 4, 30))
        msg(2, cls.v, dt(2023, 5, 2), fwd=cls.a)
        msg(7, cls.v, dt(2023, 8, 1))
        # (v, 55) testified before the closure by w; (v, 88) only by z's archive forward.
        msg(1, cls.w, dt(2023, 3, 5), fwd=cls.v, post=55, fwd_date=dt(2023, 3, 1))
        msg(1, cls.z, dt(2024, 2, 1), fwd=cls.v, post=88, fwd_date=dt(2023, 12, 15))
        # Candidate x: two universe origins plus one out-of-universe old origin; the
        # (c, 301) forward's origin postdates the closure, so it sits outside the test.
        msg(1, cls.x, dt(2024, 1, 15), fwd=cls.a, post=101, fwd_date=dt(2023, 4, 30))
        msg(2, cls.x, dt(2024, 1, 20), fwd=cls.v, post=55, fwd_date=dt(2023, 3, 1))
        msg(3, cls.x, dt(2024, 2, 10), fwd=cls.b, post=201, fwd_date=dt(2023, 9, 1))
        msg(4, cls.x, dt(2024, 6, 1), fwd=cls.c, post=301, fwd_date=dt(2024, 5, 1))
        # Candidate y: only the out-of-universe old origin.
        msg(1, cls.y, dt(2024, 3, 1), fwd=cls.b, post=201, fwd_date=dt(2023, 9, 1))
        # w's after-window circulation of d: population-only origins.
        msg(2, cls.w, dt(2024, 4, 1), fwd=cls.d, post=401, fwd_date=dt(2023, 10, 1))
        msg(3, cls.w, dt(2024, 4, 2), fwd=cls.d, post=402, fwd_date=dt(2023, 10, 2))
        msg(4, cls.w, dt(2024, 4, 3), fwd=cls.d, post=403, fwd_date=dt(2023, 10, 3))

        cls.result = _scores_origin(
            cls.v.pk, [cls.x.pk, cls.y.pk, cls.z.pk], cls.BEFORE_START, cls.CLOSURE, cls.AFTER_END
        )

    def test_scores(self) -> None:
        # x: 2 of its 3 old origins in the 4-origin universe → 2/√(4·3);
        # y: no shared origin → 0.0; z: 1 of 1 → 1/√(4·1) = 0.5.
        self.assertEqual(self.result[self.x.pk]["score"], round(2 / 12**0.5, 3))
        self.assertEqual(self.result[self.y.pk]["score"], 0.0)
        self.assertEqual(self.result[self.z.pk]["score"], 0.5)

    def test_archive_forward_counts(self) -> None:
        # Shared origins authored by the vacancy itself: (v, 55) for x, (v, 88) for z.
        self.assertEqual(self.result[self.x.pk]["archive_forward_count"], 1)
        self.assertEqual(self.result[self.y.pk]["archive_forward_count"], 0)
        self.assertEqual(self.result[self.z.pk]["archive_forward_count"], 1)

    def test_significance(self) -> None:
        # Population 7, marked 3. x: P(X≥2 | n=3) = 13/35; z: P(X≥1 | n=1) = 3/7;
        # y: 1.0. BH over the three: q = 9/14 for x and z, 1.0 for y.
        sig_x = self.result[self.x.pk]["significance"]
        sig_y = self.result[self.y.pk]["significance"]
        sig_z = self.result[self.z.pk]["significance"]
        self.assertAlmostEqual(sig_x["p"], 0.3714)
        self.assertAlmostEqual(sig_z["p"], 0.4286)
        self.assertAlmostEqual(sig_y["p"], 1.0)
        self.assertAlmostEqual(sig_x["q"], 0.6429)
        self.assertAlmostEqual(sig_z["q"], 0.6429)
        self.assertAlmostEqual(sig_y["q"], 1.0)

    def test_empty_universe_scores_none(self) -> None:
        # c has no pre-closure content at all (x's forward of it carries a
        # post-closure origin date): nothing to continue → None score, no test.
        result = _scores_origin(self.c.pk, [self.x.pk], self.BEFORE_START, self.CLOSURE, self.AFTER_END)
        self.assertEqual(result[self.x.pk], {"score": None, "archive_forward_count": 0, "significance": None})


class ScoresOriginAlbumTests(TestCase):
    """An album is one origin of the Content continuity score, however many pictures it holds."""

    BEFORE_START = datetime.datetime(2023, 1, 1, tzinfo=UTC)
    CLOSURE = datetime.datetime(2024, 1, 1, tzinfo=UTC)
    AFTER_END = datetime.datetime(2026, 1, 1, tzinfo=UTC)

    def _scores(self, pictures: int) -> dict:
        """The vacancy and the candidate share one post (or album) of a source, and one more each of its own."""
        base = 1000 * pictures
        org = make_label(name=f"Org {pictures}")
        vacancy, candidate, witness = (
            make_channel(telegram_id=base + i, label=org, title=f"C{base + i}") for i in range(3)
        )
        source = make_channel(telegram_id=base + 9, title=f"Source {pictures}")
        numbers = {vacancy.pk: 0, candidate.pk: 0, witness.pk: 0}

        def forward(channel, posts, when, album=None):
            for post in posts:
                numbers[channel.pk] += 1
                Message.objects.create(
                    telegram_id=numbers[channel.pk],
                    channel=channel,
                    grouped_id=album,
                    date=when,
                    forwarded_from=source,
                    fwd_from_channel_post=post,
                    fwd_from_date=datetime.datetime(2023, 4, 1, tzinfo=UTC),
                )

        before, after = datetime.datetime(2023, 5, 1, tzinfo=UTC), datetime.datetime(2024, 2, 1, tzinfo=UTC)
        shared = range(100, 100 + pictures)
        # Telegram numbers the album of each forwarding channel anew.
        forward(vacancy, shared, before, album=71 if pictures > 1 else None)
        forward(vacancy, [201], before)
        forward(candidate, shared, after, album=72 if pictures > 1 else None)
        forward(candidate, [301], after)
        forward(witness, [401, 402, 403], after)
        return _scores_origin(vacancy.pk, [candidate.pk], self.BEFORE_START, self.CLOSURE, self.AFTER_END)[candidate.pk]

    def test_an_album_counts_as_one_shared_origin(self) -> None:
        single = self._scores(1)
        # One of the two origins on each side; one marked origin of the five in circulation, two draws: p = 2/5.
        self.assertEqual(single["score"], 0.5)
        self.assertAlmostEqual(single["significance"]["p"], 0.4)
        Message.objects.all().delete()  # the forwards in circulation are the null's population
        self.assertEqual(self._scores(10), single)

    def test_an_album_the_vacancy_wrote_is_one_archive_forward(self) -> None:
        org = make_label(name="Org")
        vacancy = make_channel(telegram_id=1, label=org, title="Vacancy")
        candidate = make_channel(telegram_id=2, label=org, title="Candidate")
        written = datetime.datetime(2023, 6, 1, tzinfo=UTC)
        for post in range(1, 6):
            Message.objects.create(telegram_id=post, channel=vacancy, grouped_id=9, date=written)
            # Forwarded one by one, the pictures are still those of the vacancy's one album.
            Message.objects.create(
                telegram_id=post,
                channel=candidate,
                date=datetime.datetime(2024, 2, post, tzinfo=UTC),
                forwarded_from=vacancy,
                fwd_from_channel_post=post,
                fwd_from_date=written,
            )
        result = _scores_origin(vacancy.pk, [candidate.pk], self.BEFORE_START, self.CLOSURE, self.AFTER_END)
        self.assertEqual(result[candidate.pk]["archive_forward_count"], 1)
        self.assertEqual(result[candidate.pk]["score"], 1.0)


class ScoresOriginAlbumsKnownElsewhereTests(TestCase):
    """What is one album does not depend on the rows the score happens to read."""

    BEFORE_START = datetime.datetime(2023, 1, 1, tzinfo=UTC)
    CLOSURE = datetime.datetime(2024, 1, 1, tzinfo=UTC)
    AFTER_END = datetime.datetime(2026, 1, 1, tzinfo=UTC)

    def setUp(self) -> None:
        org = make_label(name="Org")
        self.vacancy, self.candidate, self.third = (
            make_channel(telegram_id=i, label=org, title=f"C{i}") for i in (1, 2, 3)
        )
        self.source = make_channel(telegram_id=9, title="Source")
        self._ids = 0

    def _forward(self, channel, origin, post, when, album=None, written=None) -> None:
        self._ids += 1
        Message.objects.create(
            telegram_id=self._ids,
            channel=channel,
            grouped_id=album,
            date=when,
            forwarded_from=origin,
            fwd_from_channel_post=post,
            fwd_from_date=written or datetime.datetime(2023, 4, 1, tzinfo=UTC),
        )

    def _score(self) -> dict:
        return _scores_origin(self.vacancy.pk, [self.candidate.pk], self.BEFORE_START, self.CLOSURE, self.AFTER_END)[
            self.candidate.pk
        ]

    def test_an_album_another_channel_carried_whenever_it_did(self) -> None:
        # The vacancy forwarded one picture of an album alone, the candidate another: one origin, as a third
        # channel that carried the album whole shows — whether it did a day after the closure or a year before
        # the window, where no row of the score is read.
        self._forward(self.vacancy, self.source, 101, datetime.datetime(2023, 5, 1, tzinfo=UTC))
        self._forward(self.candidate, self.source, 102, datetime.datetime(2024, 2, 1, tzinfo=UTC))
        self.assertEqual(self._score()["score"], 0.0)
        scores = []
        for when in (datetime.datetime(2024, 1, 2, tzinfo=UTC), datetime.datetime(2022, 1, 2, tzinfo=UTC)):
            Message.objects.filter(channel=self.third).delete()
            for post in (101, 102):
                self._forward(self.third, self.source, post, when, album=55)
            scores.append(self._score()["score"])
        self.assertEqual(scores, [1.0, 1.0])

    def test_an_album_the_vacancy_wrote_before_the_window(self) -> None:
        written = datetime.datetime(2022, 6, 1, tzinfo=UTC)
        for post in (1, 2, 3):
            Message.objects.create(telegram_id=1000 + post, channel=self.vacancy, grouped_id=7, date=written)
            self._forward(
                self.candidate,
                self.vacancy,
                1000 + post,
                datetime.datetime(2024, 2, post, tzinfo=UTC),
                written=written,
            )
        result = self._score()
        self.assertEqual((result["archive_forward_count"], result["score"]), (1, 1.0))


class StylometryTests(TestCase):
    """The text side of the Writing style score (network.stylometry)."""

    def test_links_and_handles_become_marks(self) -> None:
        text = normalise("Join https://example.org/x and t.me/somewhere write @someone or a@b.org")
        self.assertEqual(text, "Join § and § write @ or @")
        self.assertEqual(word_count(text), 4)

    def test_distortion_keeps_frequent_words_and_masks_the_rest(self) -> None:
        kept = frozenset({"the", "and"})
        self.assertEqual(distort("The cats and 12 dogs!", kept), "The **** and ## ****!")
        # A kept word with a digit in it is masked like any number.
        self.assertEqual(distort("and2", frozenset({"and2"})), "***#")

    def test_frequent_words_break_ties_by_the_word(self) -> None:
        self.assertEqual(frequent_words(["b a", "a b c"], k=2), frozenset({"a", "b"}))
        self.assertEqual(frequent_words(["c b", "b c a"], k=2), frozenset({"b", "c"}))

    def test_closer_writing_scores_higher(self) -> None:
        rng = random.Random(1)
        query = _styled("loud", rng, posts=20)
        documents = {"same": _styled("loud", rng, posts=20), "other": _styled("plain", rng, posts=20)}
        documents.update({f"d{i}": _styled(STYLES[i % 3], rng, posts=20) for i in range(6)})
        similarities = style_similarities(query, documents)
        self.assertEqual(max(similarities, key=similarities.get), "same")
        self.assertGreater(similarities["same"], similarities["other"])
        self.assertTrue(all(-1.0 <= v <= 1.0 for v in similarities.values()))
        self.assertEqual(style_similarities(query, {}), {})


# A word bank and four ways of writing it: what the profiles must tell apart once the words are masked.
WORDS = (
    "the of and to in that is for it with as was on be at by this had not are but from or have an they which one "
    "you were her all she there would their we him been has when who will more no if out so said what up its about"
).split()
STYLES = ("plain", "asking", "tagged")


def _styled(style: str, rng: random.Random, posts: int) -> str:
    return "\n".join(_posts(style, rng, posts))


def _posts(style: str, rng: random.Random, posts: int) -> list[str]:
    out = []
    for _ in range(posts):
        words = [rng.choice(WORDS) for _ in range(12)]
        if style == "loud":
            out.append(" ".join(w.upper() for w in words[:4]) + " " + " ".join(words[4:]) + " !!! 🔥🔥\n➡️ ok")
        elif style == "plain":
            out.append(" ".join(words[:6]).capitalize() + ", " + " ".join(words[6:]) + ".")
        elif style == "asking":
            out.append(" ".join(words) + "? ... " + rng.choice(WORDS) + "?")
        else:
            out.append(" ".join(words) + " #" + rng.choice(WORDS) + " #" + rng.choice(WORDS))
    return out


class ScoresStyleTests(SmallFixture, TestCase):
    """Writing style on a vacancy whose successor writes like it: c1 ``loud`` like the vacancy (and pasting one of
    its posts), c2 ``plain``, c3 with too few words, and ten other channels writing after the closure."""

    @classmethod
    def setUpTestData(cls) -> None:
        label = make_label(name="Org")
        rng = random.Random(7)
        cls.vacancy_ch = make_channel(telegram_id=1, label=label, title="Vacancy")
        cls.c1 = make_channel(telegram_id=2, label=label, title="Writes alike")
        cls.c2 = make_channel(telegram_id=3, label=label, title="Writes otherwise")
        cls.c3 = make_channel(telegram_id=4, label=label, title="Says little")
        cls.others = [make_channel(telegram_id=10 + i, label=label, title=f"Other {i}") for i in range(10)]
        before = datetime.datetime(2023, 6, 1, tzinfo=UTC)
        after = datetime.datetime(2024, 3, 1, tzinfo=UTC)

        def post(channel, tid, when, text) -> None:
            Message.objects.create(telegram_id=tid, channel=channel, date=when, message=text)

        cls.vacancy_posts = _posts("loud", rng, posts=24)
        for i, text in enumerate(cls.vacancy_posts):
            post(cls.vacancy_ch, i + 1, before + datetime.timedelta(days=i), text)
        for channel, style in [(cls.c1, "loud"), (cls.c2, "plain")] + [
            (other, STYLES[i % 3]) for i, other in enumerate(cls.others)
        ]:
            for i, text in enumerate(_posts(style, rng, posts=24)):
                post(channel, i + 1, after + datetime.timedelta(days=i), text)
        # c1 pastes one of the vacancy's posts: a re-upload, not its own writing.
        post(cls.c1, 100, after + datetime.timedelta(days=40), cls.vacancy_posts[0])
        post(cls.c3, 1, after, "just a few words here")
        cls.closure = datetime.datetime(2024, 1, 1, tzinfo=UTC)
        cls.window = (
            datetime.datetime(2023, 1, 1, tzinfo=UTC),
            cls.closure,
            datetime.datetime(2025, 12, 31, tzinfo=UTC),
        )

    def _scores(self, vacancy=None):
        return _scores_style((vacancy or self.vacancy_ch).pk, [self.c1.pk, self.c2.pk, self.c3.pk], *self.window)

    def test_the_candidate_writing_like_the_vacancy_ranks_first(self) -> None:
        scores, info = self._scores()
        self.assertGreater(scores[self.c1.pk]["score"], scores[self.c2.pk]["score"])
        # c1, c2 and the ten others are compared; c1 is the closest of all: the first of twelve.
        self.assertEqual(info["compared"], 12)
        self.assertGreaterEqual(info["words"], STYLE_MIN_WORDS)
        self.assertEqual(scores[self.c1.pk]["rank"], 1)
        self.assertGreater(scores[self.c2.pk]["rank"], 1)
        self.assertLessEqual(scores[self.c2.pk]["rank"], 12)
        # A place among the channels compared, and no test: some channel is always first.
        self.assertNotIn("significance", scores[self.c1.pk])

    def test_too_few_words_gives_no_score(self) -> None:
        scores, _ = self._scores()
        self.assertIsNone(scores[self.c3.pk]["score"])
        self.assertIsNone(scores[self.c3.pk]["rank"])
        self.assertEqual(scores[self.c3.pk]["words"], 5)
        # A vacancy with too little text of its own leaves the whole column empty.
        scores, info = self._scores(vacancy=self.c3)
        self.assertTrue(all(s["score"] is None for s in scores.values()))
        self.assertEqual(info["compared"], 0)

    def test_a_pasted_post_of_the_vacancy_is_a_reupload_not_writing(self) -> None:
        scores, _ = self._scores()
        self.assertEqual(scores[self.c1.pk]["reupload_count"], 1)
        self.assertEqual(scores[self.c2.pk]["reupload_count"], 0)
        # Its own 24 posts are its writing; the pasted one is left out.
        own = Message.objects.filter(channel=self.c1).exclude(telegram_id=100).values_list("message", flat=True)
        self.assertEqual(scores[self.c1.pk]["words"], word_count(normalise("\n".join(own))))

    def test_export_reports_the_score_and_why_it_is_empty(self) -> None:
        ChannelVacancy.objects.create(channel=self.vacancy_ch, closure_date=datetime.date(2024, 1, 1))
        payload = compute_vacancy_analysis(selected_measures={"STYLE"})
        vacancy = payload["vacancies"][0]
        self.assertEqual(vacancy["style"]["min_words"], STYLE_MIN_WORDS)
        self.assertEqual(payload["measure_labels"], {"STYLE": "Writing Style"})


class ClosureTests(TestCase):
    """A vacancy recorded without a date closes the day after its channel's last stored message."""

    @classmethod
    def setUpTestData(cls) -> None:
        label = make_label(name="Org")
        cls.ch = make_channel(telegram_id=1, label=label, title="Closed")
        cls.orphan = make_channel(telegram_id=2, label=label, title="Orphan")
        cls.empty = make_channel(telegram_id=3, label=label, title="Nothing stored")
        Message.objects.create(telegram_id=1, channel=cls.ch, date=datetime.datetime(2024, 3, 1, 12, tzinfo=UTC))
        # A deleted message was posted all the same: it dates the closure.
        Message.objects.create(
            telegram_id=2, channel=cls.ch, date=datetime.datetime(2024, 3, 5, 23, 30, tzinfo=UTC), is_lost=True
        )
        # Forwarded a quarter of an hour after the vacancy's last message: still before the closure.
        Message.objects.create(
            telegram_id=1,
            channel=cls.orphan,
            forwarded_from=cls.ch,
            date=datetime.datetime(2024, 3, 5, 23, 45, tzinfo=UTC),
        )

    def test_the_day_after_the_last_message(self) -> None:
        self.assertEqual(closure_after(datetime.datetime(2024, 3, 5, 23, 30, tzinfo=UTC)), datetime.date(2024, 3, 6))
        # A time given in another zone is read in the window's.
        two_hours_ahead = datetime.timezone(datetime.timedelta(hours=2))
        self.assertEqual(
            closure_after(datetime.datetime(2024, 3, 6, 0, 30, tzinfo=two_hours_ahead)), datetime.date(2024, 3, 6)
        )
        self.assertEqual(last_message_closures([self.ch.pk, self.empty.pk]), {self.ch.pk: datetime.date(2024, 3, 6)})

    def test_a_recorded_date_wins(self) -> None:
        vacancy = ChannelVacancy(channel=self.ch, closure_date=datetime.date(2024, 2, 1))
        self.assertEqual(closure_of(vacancy), (datetime.date(2024, 2, 1), CLOSURE_RECORDED))
        vacancy.closure_date = None
        self.assertEqual(closure_of(vacancy), (datetime.date(2024, 3, 6), CLOSURE_LAST_MESSAGE))
        self.assertEqual(closure_of(ChannelVacancy(channel=self.empty)), (None, ""))

    def test_the_last_day_is_in_the_before_window(self) -> None:
        closure, _ = closure_of(ChannelVacancy(channel=self.ch))
        self.assertEqual(orphaned_amplifier_pks(self.ch, closure), {self.orphan.pk})


class DataCheckTests(SimpleTestCase):
    """When a vacancy has enough data: a closure, enough orphaned amplifiers, enough months observed after it."""

    closure = datetime.date(2024, 1, 1)
    needed = _shift_months(closure, MIN_MONTHS_OBSERVED)

    def _at(self, day: datetime.date) -> datetime.datetime:
        return datetime.datetime.combine(day, datetime.time(12), tzinfo=UTC)

    def test_enough_at_both_thresholds(self) -> None:
        check = data_check(self.closure, MIN_ORPHANED_AMPLIFIERS, 12, self._at(self.needed))
        self.assertTrue(check["enough"])
        self.assertEqual(check["reasons"], [])
        self.assertEqual(check["needed_until"], self.needed.isoformat())
        self.assertEqual(check["observed_until"], self.needed.isoformat())

    def test_too_few_orphaned_amplifiers(self) -> None:
        check = data_check(self.closure, MIN_ORPHANED_AMPLIFIERS - 1, 12, self._at(self.needed))
        self.assertFalse(check["enough"])
        (reason,) = check["reasons"]
        self.assertIn(f"{MIN_ORPHANED_AMPLIFIERS - 1} orphaned amplifiers in the 12 months", reason)
        self.assertIn(f"({MIN_ORPHANED_AMPLIFIERS} needed)", reason)
        self.assertIn("1 orphaned amplifier in", data_check(self.closure, 1, 12, None)["reasons"][0])

    def test_data_not_reaching_far_enough(self) -> None:
        day_short = self.needed - datetime.timedelta(days=1)
        check = data_check(self.closure, MIN_ORPHANED_AMPLIFIERS, 12, self._at(day_short))
        (reason,) = check["reasons"]
        self.assertIn(f"the data reach {day_short.isoformat()}", reason)
        self.assertIn(f"({self.needed.isoformat()}) are needed", reason)
        (reason,) = data_check(self.closure, MIN_ORPHANED_AMPLIFIERS, 12, None)["reasons"]
        self.assertIn("the data reach no message", reason)

    def test_no_closure(self) -> None:
        check = data_check(None, 0, 12, self._at(self.needed))
        self.assertEqual(check["reasons"], ["no closure date, and no stored message to date it from"])
        self.assertIsNone(check["needed_until"])


class EnoughDataTests(TestCase):
    """The data gate, on a vacancy whose orphans number exactly the minimum and one with fewer, and the lost
    channels an analysis may add.

    Closure 2024-01-01. ``full`` is forwarded by the minimum number of orphans in the before-window, who forward
    candidate ``cand`` after the closure, the last of them on the day enough months have been observed. ``thin`` is
    forwarded by three of them only. ``gone`` (lost, with a message), ``gone_empty`` (lost, nothing stored),
    ``person`` (a lost user account) and ``recorded_lost`` (lost and recorded as a vacancy) test the lost channels.
    """

    @classmethod
    def setUpTestData(cls) -> None:
        org = make_label(name="Org")
        cls.full = make_channel(telegram_id=1, label=org, title="Full")
        cls.thin = make_channel(telegram_id=2, label=org, title="Thin")
        cls.cand = make_channel(telegram_id=3, label=org, title="Candidate")
        cls.orphans = [
            make_channel(telegram_id=100 + i, label=org, title=f"Orphan {i}") for i in range(MIN_ORPHANED_AMPLIFIERS)
        ]
        before = datetime.datetime(2023, 6, 15, tzinfo=UTC)
        observed = datetime.datetime.combine(
            _shift_months(datetime.date(2024, 1, 1), MIN_MONTHS_OBSERVED), datetime.time(12), tzinfo=UTC
        )
        for i, orphan in enumerate(cls.orphans):
            Message.objects.create(telegram_id=1, channel=orphan, forwarded_from=cls.full, date=before)
            if i < 3:
                Message.objects.create(telegram_id=2, channel=orphan, forwarded_from=cls.thin, date=before)
            Message.objects.create(
                telegram_id=3,
                channel=orphan,
                forwarded_from=cls.cand,
                date=datetime.datetime(2024, 1, 20, tzinfo=UTC) if i else observed,
            )
        ChannelVacancy.objects.create(channel=cls.full, closure_date=datetime.date(2024, 1, 1))
        ChannelVacancy.objects.create(channel=cls.thin, closure_date=datetime.date(2024, 1, 1), successor=cls.cand)

        cls.gone = make_channel(telegram_id=10, label=org, title="Gone", is_lost=True)
        Message.objects.create(telegram_id=1, channel=cls.gone, date=datetime.datetime(2023, 9, 1, 8, tzinfo=UTC))
        cls.gone_empty = make_channel(telegram_id=11, title="Gone, nothing stored", is_lost=True)
        cls.person = make_channel(telegram_id=12, title="A person", is_lost=True, is_user_account=True)
        cls.recorded_lost = make_channel(telegram_id=13, title="Recorded and lost", is_lost=True)
        Message.objects.create(
            telegram_id=1, channel=cls.recorded_lost, date=datetime.datetime(2023, 10, 1, tzinfo=UTC)
        )
        ChannelVacancy.objects.create(channel=cls.recorded_lost)

    def _by_pk(self, payload: dict) -> dict[int, dict]:
        return {v["pk"]: v for v in payload["vacancies"]}

    def test_only_a_vacancy_with_enough_data_is_analysed(self) -> None:
        payload = compute_vacancy_analysis(selected_measures={"AMPLIFIER_JACCARD"})
        vacancies = self._by_pk(payload)
        full, thin = vacancies[self.full.pk], vacancies[self.thin.pk]
        self.assertTrue(full["enough"])
        self.assertEqual(full["orphaned_count"], MIN_ORPHANED_AMPLIFIERS)
        self.assertEqual([c["pk"] for c in full["candidates"]], [self.cand.pk])
        self.assertFalse(thin["enough"])
        self.assertNotIn("candidates", thin)
        (reason,) = thin["data"]["reasons"]
        self.assertIn("3 orphaned amplifiers", reason)
        # The labelled vacancy was not analysed: it is counted apart, not as a miss.
        self.assertEqual(payload["validation"], {"n_labelled": 0, "n_not_analysed": 1, "per_measure": {}})
        self.assertEqual(payload["min_orphaned"], MIN_ORPHANED_AMPLIFIERS)

    def test_lost_channels_only_on_request(self) -> None:
        recorded = [c.channel.pk for c in vacancy_cases()]
        self.assertCountEqual(recorded, [self.full.pk, self.thin.pk, self.recorded_lost.pk])
        cases = vacancy_cases(lost_channels=True)
        # The recorded first (latest closure first), then the lost channels, the undated last; never a user
        # account, and a lost channel recorded as a vacancy only once, as recorded.
        self.assertEqual(
            [c.channel.pk for c in cases],
            [self.full.pk, self.thin.pk, self.recorded_lost.pk, self.gone.pk, self.gone_empty.pk],
        )
        by_pk = {c.channel.pk: c for c in cases}
        self.assertFalse(by_pk[self.recorded_lost.pk].lost_channel)
        self.assertEqual(by_pk[self.recorded_lost.pk].closure_date, datetime.date(2023, 10, 2))
        self.assertEqual(by_pk[self.recorded_lost.pk].closure_source, CLOSURE_LAST_MESSAGE)
        self.assertTrue(by_pk[self.gone.pk].lost_channel)
        self.assertEqual(by_pk[self.gone.pk].closure_date, datetime.date(2023, 9, 2))
        self.assertEqual((by_pk[self.gone_empty.pk].closure_date, by_pk[self.gone_empty.pk].closure_source), (None, ""))

        payload = compute_vacancy_analysis(selected_measures={"AMPLIFIER_JACCARD"}, lost_channels=True)
        self.assertTrue(payload["lost_channels"])
        vacancies = self._by_pk(payload)
        self.assertNotIn(self.person.pk, vacancies)
        self.assertTrue(vacancies[self.gone.pk]["lost_channel"])
        self.assertIn("no closure date", vacancies[self.gone_empty.pk]["data"]["reasons"][0])

    def test_the_card_says_why_it_does_not_analyse(self) -> None:
        cache.clear()
        url = reverse("channel-vacancy-analysis", kwargs={"pk": self.thin.pk})
        data = self.client.get(url).json()
        self.assertFalse(data["enough"])
        self.assertEqual(data["candidates"], [])
        self.assertEqual(data["orphaned_count"], 3)
        self.assertIn("3 orphaned amplifiers", data["data"]["reasons"][0])
        url = reverse("channel-vacancy-analysis", kwargs={"pk": self.full.pk})
        full = self.client.get(url, {"only_after_vacancy": "0"}).json()
        self.assertTrue(full["enough"])
        self.assertEqual(full["closure_source"], CLOSURE_RECORDED)
        self.assertEqual([c["pk"] for c in full["candidates"]], [self.cand.pk])

    def test_the_vacancies_page_lists_the_data_check(self) -> None:
        rows = {r["channel"].pk: r for r in self.client.get(reverse("channel-vacancies")).context["vacancies"]}
        self.assertTrue(rows[self.full.pk]["data"]["enough"])
        self.assertFalse(rows[self.thin.pk]["data"]["enough"])
        self.assertTrue(rows[self.recorded_lost.pk]["closure_derived"])
        self.assertEqual(rows[self.recorded_lost.pk]["closure_date"], datetime.date(2023, 10, 2))


class CandidateFamilyTests(VacancyScorerFixture):
    """The q-values are adjusted over every channel that could have been a candidate, not over the list kept."""

    def test_bh_over_a_family_larger_than_the_candidates_kept(self) -> None:
        self.assertEqual(_bh_adjust([0.01, 0.2]), [0.02, 0.2])
        # Ten channels could have been candidates; the eight left out are tests at p = 1.
        for q, expected in zip(_bh_adjust([0.01, 0.2], family=10), [0.1, 1.0], strict=True):
            self.assertAlmostEqual(q, expected)
        self.assertEqual(_bh_adjust([0.01, 0.2], family=1), [0.02, 0.2])  # never fewer than the tests made
        self.assertEqual(_bh_adjust([], family=5), [])

    def test_the_family_is_the_in_target_channels_forwarded_after_the_closure(self) -> None:
        closure = datetime.datetime(2024, 1, 1, tzinfo=UTC)
        after_end = datetime.datetime(2025, 12, 31, 23, 59, tzinfo=UTC)
        # c1 (by o1, o2), c2 (by o3) and s1 (by c1); the vacancy itself, forwarded by c1, is not one.
        self.assertEqual(candidate_family(self.vacancy_ch.pk, closure, after_end), 3)
        # An out-of-target channel forwarded by an orphan cannot be a candidate, and is not counted.
        outside = make_channel(telegram_id=90, label=make_label(name="Elsewhere", is_in_target=False))
        Message.objects.create(
            telegram_id=50, channel=self.o1, forwarded_from=outside, date=datetime.datetime(2024, 3, 1, tzinfo=UTC)
        )
        self.assertEqual(candidate_family(self.vacancy_ch.pk, closure, after_end), 3)

    def test_the_cap_does_not_loosen_the_adjustment(self) -> None:
        before = datetime.datetime(2023, 1, 1, tzinfo=UTC)
        closure = datetime.datetime(2024, 1, 1, tzinfo=UTC)
        after_end = datetime.datetime(2025, 12, 31, 23, 59, tzinfo=UTC)
        orphans = {self.o1.pk, self.o2.pk, self.o3.pk}
        args = (before, closure, after_end, {"AMPLIFIER_JACCARD"})
        both = _scores_abc(self.vacancy_ch.pk, orphans, [self.c1.pk, self.c2.pk], *args)
        alone = _scores_abc(self.vacancy_ch.pk, orphans, [self.c1.pk], *args)
        q_both = both[self.c1.pk]["_extras"]["significance"]["amplifiers"]["q"]
        q_alone = alone[self.c1.pk]["_extras"]["significance"]["amplifiers"]["q"]
        # Kept alone, c1 used to read q = p = 0.5: a family of one, picked for having the largest overlap.
        self.assertEqual(q_alone, 1.0)
        self.assertEqual(q_both, 1.0)


class VacancyOutOfTargetTests(SmallFixture, TestCase):
    """Any stored channel can be a vacancy. One that never was in target has no period for its posts to fall in:
    its own side of the scores is read from all its stored posts, not from none."""

    @classmethod
    def setUpTestData(cls) -> None:
        org = make_label(name="Org")
        elsewhere = make_label(name="Elsewhere", is_in_target=False)
        cls.vacancy_ch = make_channel(telegram_id=1, label=elsewhere, title="Never in target")
        cls.o1 = make_channel(telegram_id=2, label=org, title="Orphan")
        cls.cand = make_channel(telegram_id=3, label=org, title="Candidate")
        cls.source = make_channel(telegram_id=4, label=org, title="Source")

        def at(*args):
            return datetime.datetime(*args, tzinfo=UTC)

        Message.objects.create(telegram_id=1, channel=cls.o1, forwarded_from=cls.vacancy_ch, date=at(2023, 6, 15))
        # The vacancy's own side: a source it forwarded, and a post it wrote.
        Message.objects.create(telegram_id=1, channel=cls.vacancy_ch, forwarded_from=cls.source, date=at(2023, 5, 1))
        Message.objects.create(telegram_id=2, channel=cls.vacancy_ch, date=at(2023, 11, 15))
        # After the closure the orphan forwards the candidate, which forwards the same source and the vacancy's post.
        Message.objects.create(telegram_id=2, channel=cls.o1, forwarded_from=cls.cand, date=at(2024, 2, 1))
        Message.objects.create(telegram_id=1, channel=cls.cand, forwarded_from=cls.source, date=at(2024, 2, 10))
        Message.objects.create(
            telegram_id=2,
            channel=cls.cand,
            forwarded_from=cls.vacancy_ch,
            date=at(2024, 2, 12),
            fwd_from_channel_post=2,
            fwd_from_date=at(2023, 11, 15),
        )
        ChannelVacancy.objects.create(channel=cls.vacancy_ch, closure_date=datetime.date(2024, 1, 1))

    def test_its_own_posts_are_read(self) -> None:
        payload = compute_vacancy_analysis(selected_measures={"STRUCTURAL_EQUIV", "ORIGIN_OVERLAP"})
        (candidate,) = payload["vacancies"][0]["candidates"]
        self.assertEqual(candidate["pk"], self.cand.pk)
        # Both halves of Neighbour-set Equivalence: the orphan (1 of 1) and the shared source (1 of the
        # candidate's two: the source and the vacancy) — ½·1 + ½·1/√2. Read from none of the vacancy's posts,
        # the second half was 0 and the score could not pass 0.5.
        self.assertAlmostEqual(candidate["scores"]["STRUCTURAL_EQUIV"], round(0.5 + 0.5 / 2**0.5, 3))
        self.assertIsNotNone(candidate["significance"]["sources"])
        # An export is read away from the installation: its links go to Telegram, not to the site's own pages.
        self.assertEqual(candidate["url"], self.cand.telegram_url)
        self.assertEqual(payload["vacancies"][0]["url"], self.vacancy_ch.telegram_url)
        # The post it wrote is in its content universe, and the candidate forwards it.
        self.assertEqual(candidate["archive_forward_count"], 1)
        self.assertEqual(candidate["scores"]["ORIGIN_OVERLAP"], 1.0)

    def test_a_vacancy_with_in_target_periods_is_read_inside_them(self) -> None:
        # In target from 2023-06 only: the source it forwarded in May falls outside, as for any channel.
        ChannelVacancy.objects.all().delete()
        org = make_label(name="Org 2")
        partly = make_channel(telegram_id=9, label=org, attribution_start=datetime.date(2023, 6, 1), title="Partly")
        Message.objects.create(
            telegram_id=1, channel=partly, forwarded_from=self.source, date=datetime.datetime(2023, 5, 1, tzinfo=UTC)
        )
        Message.objects.create(
            telegram_id=5, channel=self.o1, forwarded_from=partly, date=datetime.datetime(2023, 7, 1, tzinfo=UTC)
        )
        ChannelVacancy.objects.create(channel=partly, closure_date=datetime.date(2024, 1, 1))
        payload = compute_vacancy_analysis(selected_measures={"STRUCTURAL_EQUIV"})
        (candidate,) = payload["vacancies"][0]["candidates"]
        self.assertEqual(candidate["scores"]["STRUCTURAL_EQUIV"], 0.5)  # the orphan half only
        self.assertIsNone(candidate["significance"]["sources"])
