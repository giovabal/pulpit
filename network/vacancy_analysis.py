"""Vacancy succession analysis: score replacement candidates for dead channels."""

from __future__ import annotations

import calendar
import datetime
import math
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any, Callable

from django.conf import settings
from django.db.models import Count, F, Max, Min, Q
from django.utils import timezone

from network.coordination import ORIGIN_IDENTITY_FIELDS, AlbumOrigins
from network.near_copies import find_near_copies, original_text_q
from network.parameters import FixedParameter
from network.stylometry import STYLE_MIN_WORDS, normalise, style_similarities, word_count
from network.utils import channel_cutoff_q
from webapp.models import Channel, ChannelLabel, ChannelVacancy, LabelGroup, Message
from webapp.utils.dates import fmt_day_month_year

VALID_VACANCY_MEASURES: frozenset[str] = frozenset(
    {"AMPLIFIER_JACCARD", "NEW_ADOPTERS", "STRUCTURAL_EQUIV", "BROKERAGE", "ORIGIN_OVERLAP", "STYLE", "TEMPORAL"}
)

ALL_VACANCY_MEASURES: list[str] = [
    "AMPLIFIER_JACCARD",
    "NEW_ADOPTERS",
    "STRUCTURAL_EQUIV",
    "BROKERAGE",
    "ORIGIN_OVERLAP",
    "STYLE",
    "TEMPORAL",
]

MEASURE_LABELS: dict[str, str] = {
    "AMPLIFIER_JACCARD": "Amplifier Coverage",
    "NEW_ADOPTERS": "New-adopter Coverage",
    "STRUCTURAL_EQUIV": "Neighbour-set Equivalence",
    "BROKERAGE": "Brokerage overlap",
    "ORIGIN_OVERLAP": "Content Continuity",
    "STYLE": "Writing Style",
    "TEMPORAL": "Temporal Adoption",
}

# Reserved key carrying per-candidate companions (counts, significance) through the
# scores dict returned by _scores_abc; callers pop it before treating the rest as
# measure-token → score pairs.
EXTRAS_KEY = "_extras"

# Factory cap on the candidates scored per vacancy (mirrors ``[vacancy].max_candidates``
# in webapp_engine/config/defaults.py). The cap decides what is scored and shown; the q-values are
# adjusted over every channel that could have been a candidate (:func:`candidate_family`), not over it.
DEFAULT_MAX_CANDIDATES = 30

# Time zone of the before/after window boundaries: the closure day's midnight (and the after-window's
# last day's 23:59:59.999999) are taken in UTC.
WINDOW_TIMEZONE = datetime.timezone.utc
# Temporal Adoption's hyperbolic discount scale in days: score = coverage / (1 + mean_delay / this),
# i.e. k = 1/30 days⁻¹ in Mazur's V = A / (1 + kd) — the score halves at a 30-day mean delay.
TEMPORAL_DISCOUNT_DAYS = 30.0
# Weights of the in-neighbour (amplifier) and out-neighbour (source) Ochiai cosines in
# Neighbour-set Equivalence.
NEIGHBOUR_SET_IN_WEIGHT = 0.5
NEIGHBOUR_SET_OUT_WEIGHT = 0.5
# Fewest channels with enough words of their own in the after-window the Writing style score is computed against:
# the z-scores of the profiles are taken over them, and a candidate's Style rank is its place among them.
STYLE_MIN_COMPARED = 10
# When the data are enough for a vacancy analysis (data_check). Set on a real corpus by planting perfect successors —
# a channel's own activity after a cut date given to a new channel — and finding where the scores recover them
# (docs/vacancy-analysis.md § When the data are enough).
#: Fewest orphaned amplifiers: the candidates are what they forward, and every amplifier-side score is a share of them.
#: At this many a perfect successor comes first on at least one score half the time and in the top three two times in
#: three; below it, it does not even reach the candidate list one time in three.
MIN_ORPHANED_AMPLIFIERS = 10
#: Fewest months the data must reach past the closure: the recovery of a perfect successor levels off there.
MIN_MONTHS_OBSERVED = 2
# Where a vacancy's closure date comes from (closure_of).
CLOSURE_RECORDED = "recorded"
# The closure of a vacancy recorded without a date, and of a lost channel the analysis adds (closure_after).
CLOSURE_RULE = "the day after the channel's last stored message"
CLOSURE_LAST_MESSAGE = "last_message"
# Decimal places every candidate score is rounded to — before ranking, so candidates equal at this
# precision tie (the known successor's competition rank and hits@k count them as ties).
SCORE_DECIMALS = 3

_SOURCE = "network/vacancy_analysis.py"

#: The values fixed in this module that shape the vacancy analysis (``PARAMETERS.md``). The
#: measures, the before/after windows and the candidate cap are run options (``--vacancy-*``), not listed
#: here; the Benjamini–Hochberg family of the q-values is :func:`candidate_family`, not the cap.
FIXED_PARAMETERS: tuple[FixedParameter, ...] = (
    FixedParameter(
        name="Window time zone",
        value=WINDOW_TIMEZONE,
        scope="vacancy",
        affects="The before-window [closure − months_before, closure) and the after-window [closure, "
        "closure + months_after] start and end at midnight in this time zone (the after-window at the end "
        "of its last day).",
        source=f"{_SOURCE}: WINDOW_TIMEZONE",
    ),
    FixedParameter(
        name="Temporal Adoption discount scale (days)",
        value=TEMPORAL_DISCOUNT_DAYS,
        scope="vacancy",
        affects="TEMPORAL = coverage / (1 + mean days to first adoption / this): the score halves at this mean "
        "delay (hyperbolic, not exponential, decay).",
        source=f"{_SOURCE}: TEMPORAL_DISCOUNT_DAYS",
        note="Hyperbolic discount V = A / (1 + kd) of Mazur (1987), k = 1/30 days⁻¹.",
    ),
    FixedParameter(
        name="Neighbour-set Equivalence: amplifier-side weight",
        value=NEIGHBOUR_SET_IN_WEIGHT,
        scope="vacancy",
        affects="Weight of the Ochiai cosine of the vacancy's orphaned amplifiers vs the candidate's amplifiers "
        "in STRUCTURAL_EQUIV.",
        source=f"{_SOURCE}: NEIGHBOUR_SET_IN_WEIGHT",
    ),
    FixedParameter(
        name="Neighbour-set Equivalence: source-side weight",
        value=NEIGHBOUR_SET_OUT_WEIGHT,
        scope="vacancy",
        affects="Weight of the Ochiai cosine of the vacancy's before-window sources vs the candidate's "
        "after-window sources in STRUCTURAL_EQUIV.",
        source=f"{_SOURCE}: NEIGHBOUR_SET_OUT_WEIGHT",
    ),
    FixedParameter(
        name="Score decimals",
        value=SCORE_DECIMALS,
        scope="vacancy",
        affects="Every candidate score is rounded to this many decimals before ranking, so candidates equal at "
        "this precision tie in the known successor's rank and in hits@k, where tied candidates share the mean "
        "of their places.",
        source=f"{_SOURCE}: SCORE_DECIMALS",
    ),
    FixedParameter(
        name="Writing style: fewest channels compared",
        value=STYLE_MIN_COMPARED,
        scope="vacancy",
        affects="STYLE needs at least this many channels with enough words of their own after the closure: the "
        "profiles are z-scored over them and the vacancy's own text, and a candidate's Style rank is its place among "
        "them (a place, and no p- or q-value).",
        source=f"{_SOURCE}: STYLE_MIN_COMPARED",
    ),
    FixedParameter(
        name="Enough data: fewest orphaned amplifiers",
        value=MIN_ORPHANED_AMPLIFIERS,
        scope="vacancy",
        affects="A vacancy with fewer orphaned amplifiers in its before-window is listed as not having enough data "
        "and not analysed: the candidates are the channels its orphans forward, and every amplifier-side score is a "
        "share of them.",
        source=f"{_SOURCE}: MIN_ORPHANED_AMPLIFIERS",
        note="Planted perfect successors on a real corpus: from this many orphans one comes first on at least one "
        "score half the time (95% interval 8 to 12 orphans).",
    ),
    FixedParameter(
        name="Enough data: fewest months observed after the closure",
        value=MIN_MONTHS_OBSERVED,
        scope="vacancy",
        affects="A vacancy whose closure is less than this many months before the latest message of the monitored "
        "channels is listed as not having enough data and not analysed: its successor has had no time to be "
        "taken up.",
        source=f"{_SOURCE}: MIN_MONTHS_OBSERVED",
        note="Planted perfect successors on a real corpus: their recovery stops rising about two months after the "
        "closure.",
    ),
    FixedParameter(
        name="Closure date when none is recorded",
        value=CLOSURE_RULE,
        scope="vacancy",
        affects="A vacancy recorded without a closure date, and every lost channel the run adds, closes the day "
        "(in the window time zone) after its last stored message, a deleted one included; a channel with no stored "
        "message cannot be dated and is not analysed.",
        source=f"{_SOURCE}: CLOSURE_RULE",
    ),
    FixedParameter(
        name="Content Continuity: origin-message identity",
        value=ORIGIN_IDENTITY_FIELDS,
        scope="vacancy",
        affects="ORIGIN_OVERLAP identifies a forward's origin message by its source channel plus the first of "
        "these fields that is set (post id, else original timestamp), exactly as the coordination layer; the "
        "posts a channel forwarded, or the vacancy published, in one album are one origin, as there.",
        source="network/coordination.py: ORIGIN_IDENTITY_FIELDS",
    ),
)

# Self-forwards (a channel re-posting its own content) are excluded from every
# forward-based query below — ``.exclude(forwarded_from=F("channel"))`` — matching
# the graph (``include_self_references=False``) and ``_network_content_metrics``: a
# re-post of one's own post is not amplification, so it must not make a vacancy its
# own orphan, an orphan its own adopter, or a channel its own source/amplifier.


# ── Utilities ─────────────────────────────────────────────────────────────────


def configured_max_candidates() -> int:
    """The candidate cap the interactive card and the export share by default.

    ``[vacancy].max_candidates`` from ``.operations-structural``
    (``settings.SA_VACANCY_MAX_CANDIDATES`` — the value the Operations panel pre-fills
    for ``--vacancy-max-candidates``), else :data:`DEFAULT_MAX_CANDIDATES`. The cap
    decides which candidates are scored and shown; the q-values are adjusted over every
    channel that could have been one (:func:`candidate_family`), whatever the cap.
    """
    try:
        value = int(getattr(settings, "SA_VACANCY_MAX_CANDIDATES", DEFAULT_MAX_CANDIDATES))
    except (TypeError, ValueError):
        return DEFAULT_MAX_CANDIDATES
    return value if value > 0 else DEFAULT_MAX_CANDIDATES


def _shift_months(d: datetime.date, n: int) -> datetime.date:
    month = d.month - 1 + n
    year = d.year + month // 12
    month = month % 12 + 1
    day = min(d.day, calendar.monthrange(year, month)[1])
    return d.replace(year=year, month=month, day=day)


def closure_after(last_message: datetime.datetime) -> datetime.date:
    """The closure of a channel whose last message is *last_message*: the next day of :data:`WINDOW_TIMEZONE`, so
    that the message falls in the before-window."""
    return last_message.astimezone(WINDOW_TIMEZONE).date() + datetime.timedelta(days=1)


def last_message_closures(channel_ids: Iterable[int]) -> dict[int, datetime.date]:
    """The day after each channel's last stored message (a deleted one included: it was posted),
    :func:`closure_after`; channels with no stored message are left out."""
    rows = (
        Message.objects.filter(channel_id__in=list(channel_ids), date__isnull=False)
        .values("channel_id")
        .annotate(last=Max("date"))
    )
    return {row["channel_id"]: closure_after(row["last"]) for row in rows}


def closure_of(vacancy: ChannelVacancy) -> tuple[datetime.date | None, str]:
    """A vacancy's closure date and where it comes from: the date recorded with it (:data:`CLOSURE_RECORDED`), else
    the day after the channel's last stored message (:data:`CLOSURE_LAST_MESSAGE`); ``(None, "")`` for a vacancy
    recorded without a date whose channel has no stored message."""
    if vacancy.closure_date is not None:
        return vacancy.closure_date, CLOSURE_RECORDED
    derived = last_message_closures([vacancy.channel_id]).get(vacancy.channel_id)
    return (derived, CLOSURE_LAST_MESSAGE) if derived else (None, "")


def observed_until() -> datetime.datetime | None:
    """How far the data reach: the latest alive message of the monitored (in-target) channels."""
    return Message.objects.alive().filter(channel__in=Channel.objects.in_target()).aggregate(last=Max("date"))["last"]


def data_check(
    closure_date: datetime.date | None,
    orphaned: int,
    months_before: int,
    observed: datetime.datetime | None,
) -> dict[str, Any]:
    """Whether a vacancy has enough data for a meaningful analysis, and why not.

    Enough means a closure date (recorded, or derived from a stored message), at least
    :data:`MIN_ORPHANED_AMPLIFIERS` orphaned amplifiers in the before-window, and data reaching at least
    :data:`MIN_MONTHS_OBSERVED` months past the closure (``observed``: :func:`observed_until`). Returns ``enough``,
    the ``reasons`` it fails, in words, and the figures behind them.
    """
    reasons: list[str] = []
    needed_until: datetime.date | None = None
    if closure_date is None:
        reasons.append("no closure date, and no stored message to date it from")
    else:
        if orphaned < MIN_ORPHANED_AMPLIFIERS:
            reasons.append(
                f"{orphaned} orphaned amplifier{'s' if orphaned != 1 else ''} in the {months_before} months before "
                f"the closure ({MIN_ORPHANED_AMPLIFIERS} needed)"
            )
        needed_until = _shift_months(closure_date, MIN_MONTHS_OBSERVED)
        reached = observed.astimezone(WINDOW_TIMEZONE).date() if observed else None
        if reached is None or reached < needed_until:
            reasons.append(
                f"the data reach {reached.isoformat() if reached else 'no message'}, and {MIN_MONTHS_OBSERVED} months "
                f"after the closure ({needed_until.isoformat()}) are needed"
            )
    return {
        "enough": not reasons,
        "reasons": reasons,
        "orphaned": orphaned,
        "min_orphaned": MIN_ORPHANED_AMPLIFIERS,
        "observed_until": observed.astimezone(WINDOW_TIMEZONE).date().isoformat() if observed else None,
        "needed_until": needed_until.isoformat() if needed_until else None,
    }


def orphaned_amplifier_pks(
    channel: Channel,
    closure_date: datetime.date,
    months_before: int = 12,
) -> set[int]:
    """Channel PKs of a vacancy's *orphaned amplifiers*.

    The single canonical definition shared by the vacancies list, the
    vacancy-analysis card, and the structural-analysis export: in-target channels
    that forwarded from ``channel`` within the before-window
    ``[closure_date - months_before, closure_date)``, counted period-aware
    (``channel_cutoff_q``) over alive messages — so all three surfaces agree by
    construction rather than by replicating the query. The vacancy's own
    self-forwards are excluded: re-posting itself does not make it its own orphan.
    """
    before_start = datetime.datetime.combine(
        _shift_months(closure_date, -months_before), datetime.time.min, tzinfo=WINDOW_TIMEZONE
    )
    closure_dt = datetime.datetime.combine(closure_date, datetime.time.min, tzinfo=WINDOW_TIMEZONE)
    return set(
        Message.objects.alive()
        .filter(
            channel__in=Channel.objects.in_target(),
            forwarded_from=channel,
            date__gte=before_start,
            date__lt=closure_dt,
        )
        .filter(channel_cutoff_q())
        .exclude(forwarded_from=F("channel"))
        .values_list("channel_id", flat=True)
        .distinct()
    )


def candidate_rows(
    vacancy_pk: int,
    orphaned_pks: set[int],
    closure_dt: datetime.datetime,
    after_end: datetime.datetime,
    max_candidates: int,
) -> list[dict[str, Any]]:
    """A vacancy's replacement candidates, ranked and capped — the single selection
    shared by the interactive card and the structural-analysis export.

    In-target channels the orphaned amplifiers forwarded from in the after-window
    ``[closure_dt, after_end]`` (alive, period-aware), excluding the vacancy itself and
    self-forwards — an orphan re-posting its own content is not adopting itself, so
    it cannot enter the list on its own re-posts. Ranked by distinct orphaned
    forwarders (``amplifier_count``), ties by pk, cut at ``max_candidates``. Each row
    is ``{"forwarded_from", "amplifier_count", "last_forwarded"}``. The cap only bounds
    what is scored and shown: the q-values are adjusted over every channel that could
    have been a candidate (:func:`candidate_family`), not over the list kept.
    """
    return list(
        Message.objects.alive()
        .filter(
            channel__in=orphaned_pks,
            forwarded_from__in=Channel.objects.in_target(),
            date__gte=closure_dt,
            date__lte=after_end,
        )
        .filter(channel_cutoff_q())
        .exclude(forwarded_from=vacancy_pk)
        .exclude(forwarded_from=F("channel"))
        .values("forwarded_from")
        .annotate(amplifier_count=Count("channel", distinct=True), last_forwarded=Max("date"))
        .order_by("-amplifier_count", "forwarded_from")[:max_candidates]
    )


def _jaccard(a: frozenset, b: frozenset) -> float:
    union = a | b
    return len(a & b) / len(union) if union else 0.0


def _cosine(a: set, b: set) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / (math.sqrt(len(a)) * math.sqrt(len(b)))


def _hypergeom_sf(k: int, population: int, successes: int, draws: int) -> float:
    """One-tailed hypergeometric tail probability P(X ≥ k).

    X counts the marked items (``successes`` marked out of ``population``) in a
    uniform draw of ``draws`` items without replacement — the chance that an overlap
    at least as large as the observed ``k`` arises if the candidate's neighbour set
    were assembled at random from the universe. Exact (``math.comb``), no SciPy;
    the universes here are at most a few thousand channels. Degenerate inputs
    (empty universe/sets, inconsistent sizes) return 1.0 — "no evidence", never
    spurious significance.
    """
    if population <= 0 or successes <= 0 or draws <= 0 or successes > population or draws > population:
        return 1.0
    if k <= 0:
        return 1.0
    k_max = min(successes, draws)
    if k > k_max:
        return 0.0
    tail = sum(math.comb(successes, i) * math.comb(population - successes, draws - i) for i in range(k, k_max + 1))
    return tail / math.comb(population, draws)


def candidate_family(vacancy_pk: int, closure_dt: datetime.datetime, after_end: datetime.datetime) -> int:
    """How many channels could have been a candidate of this vacancy: the in-target channels an in-target
    channel forwarded in the after-window (alive, period-aware, self-forwards and the vacancy aside).

    It is the family every q-value of the vacancy is adjusted over. The candidates themselves are the channels
    its orphans forwarded *most*, cut at a cap: a list picked by the overlap the amplifier test then tests.
    Adjusted over that list alone, at least one candidate came out "significant" for 13–61% of vacancies whose
    channels forwarded at random; over the whole family, the channels left out counting as tests at p = 1,
    for about 1%.
    """
    in_target = Channel.objects.in_target()
    return (
        Message.objects.alive()
        .filter(channel__in=in_target, forwarded_from__in=in_target, date__gte=closure_dt, date__lte=after_end)
        .filter(channel_cutoff_q())
        .exclude(forwarded_from=F("channel"))
        .exclude(forwarded_from=vacancy_pk)
        .values("forwarded_from_id")
        .distinct()
        .count()
    )


def _bh_adjust(pvals: list[float], family: int | None = None) -> list[float]:
    """Benjamini-Hochberg adjusted p-values (q-values), order-preserving.

    Standard step-up adjustment: q_(i) = min over j ≥ i of p_(j) · m / j, capped at 1
    (Benjamini & Hochberg 1995). ``family`` is the number of tests in the family when
    ``pvals`` are only those of the candidates kept and every other channel that could
    have been one stands at p = 1 (:func:`candidate_family`); never fewer than ``pvals``.
    """
    given = len(pvals)
    m = max(given, int(family)) if family is not None else given
    order = sorted(range(given), key=lambda i: pvals[i])
    adjusted = [0.0] * given
    running_min = 1.0
    for rank in range(given - 1, -1, -1):
        i = order[rank]
        running_min = min(running_min, pvals[i] * m / (rank + 1))
        adjusted[i] = running_min
    return adjusted


def _has_in_target_period(channel_pk: int) -> bool:
    return ChannelLabel.objects.filter(channel_id=channel_pk, label__is_in_target=True).exists()


def _own_posts_q(vacancy_pk: int) -> Q:
    """The period gate on the vacancy's *own* posts: that of every channel (``channel_cutoff_q``: inside its
    in-target periods) when it has one, none when it never was in target. Any stored channel can be a vacancy,
    and one outside the target has no period for its posts to fall in: it would be read from none of them."""
    return channel_cutoff_q() if _has_in_target_period(vacancy_pk) else Q()


def _primary_membership(channel_pks: Iterable[int]) -> Callable[[int, datetime.date], int | None]:
    """``(channel, day) -> label`` in the primary group: the "organisation" of the brokerage score.

    A container group's labels are held by no channel: such a group is read through the labels a channel holds
    below it (:class:`network.event_impact.LabelMembership`), or every channel would be without an organisation.
    """
    from network.event_impact import LabelMembership

    group = LabelGroup.objects.filter(is_primary=True).values_list("id", "is_container").first()
    if group is None:
        return lambda channel_pk, day: None
    return LabelMembership(sorted(channel_pks), group[0], group[1]).at


def _round_p(p: float) -> float:
    return float(f"{p:.4g}")


# ── Per-algorithm scorers ─────────────────────────────────────────────────────


def _scores_abc(
    vacancy_pk: int,
    orphaned_pks: set[int],
    candidate_pks: list[int],
    before_start: datetime.datetime,
    closure_dt: datetime.datetime,
    after_end: datetime.datetime,
    selected: set[str],
    family: int | None = None,
) -> dict[int, dict[str, float | None]]:
    """Scores A (Amplifier Coverage), N (New-adopter Coverage), B (Neighbour-set
    Equivalence), C (Brokerage overlap), plus per-candidate significance.

    Note: score B here is a *binary* (Ochiai) cosine over in/out neighbour **sets** —
    it ignores tie strength and is computed between one vacancy and each candidate. It
    is deliberately distinct from the weighted Lorrain & White (1971) structural-
    equivalence *matrix* computed across all graph nodes in
    :func:`network.community_stats._compute_structural_equivalence`; the two answer
    related questions with different maths, hence the separate "Neighbour-set
    Equivalence" label.

    Each candidate's scores dict also carries an :data:`EXTRAS_KEY` entry with the
    new-adopter count and the null-model calibration: exact hypergeometric tail
    probabilities for the amplifier-set and source-set overlaps (how surprising the
    observed overlap is if the candidate drew its neighbours at random from the
    active universe), BH-adjusted over every channel that could have been a candidate
    (``family``: :func:`candidate_family`, computed here when not given).
    """
    total_orphaned = len(orphaned_pks)
    if family is None:
        family = candidate_family(vacancy_pk, closure_dt, after_end)

    # Distinct (orphan, candidate) forward pairs in the after-window — the raw
    # material for both Amplifier Coverage and New-adopter Coverage.
    after_pairs: set[tuple[int, int]] = set()
    amp_counts: dict[int, int] = defaultdict(int)
    if selected & {"AMPLIFIER_JACCARD", "NEW_ADOPTERS"}:
        after_pairs = set(
            Message.objects.alive()
            .filter(
                channel__in=orphaned_pks,
                forwarded_from__in=candidate_pks,
                date__gte=closure_dt,
                date__lte=after_end,
            )
            .filter(channel_cutoff_q())
            .exclude(forwarded_from=F("channel"))
            .values_list("channel_id", "forwarded_from_id")
            .distinct()
        )
        for _, fwd_id in after_pairs:
            amp_counts[fwd_id] += 1

    # (orphan, candidate) pairs already present in the BEFORE window: an orphan that
    # forwarded the candidate before the closure is a pre-existing habit, not a new
    # adoption. Windowed on the same before-window that defines the orphans, so the
    # before/after comparison is symmetric in design.
    new_counts: dict[int, int] = defaultdict(int)
    if "NEW_ADOPTERS" in selected:
        prior_pairs = set(
            Message.objects.alive()
            .filter(
                channel__in=orphaned_pks,
                forwarded_from__in=candidate_pks,
                date__gte=before_start,
                date__lt=closure_dt,
            )
            .filter(channel_cutoff_q())
            .exclude(forwarded_from=F("channel"))
            .values_list("channel_id", "forwarded_from_id")
            .distinct()
        )
        for pair in after_pairs:
            if pair not in prior_pairs:
                new_counts[pair[1]] += 1

    # Each candidate's in-amplifier set: in-target channels that forwarded from the
    # candidate in the after-window. Restricted to in-target so it shares the universe
    # of the vacancy's amplifier set (orphaned_pks ⊆ in-target), giving a well-defined
    # cosine for STRUCTURAL_EQUIV. Note |orphaned_pks ∩ cand_in_pks[cid]| == amp_count.
    # Also fetched for AMPLIFIER_JACCARD / NEW_ADOPTERS: the amplifier-overlap
    # significance test needs each candidate's full amplifier-set size.
    amp_test_selected = bool(selected & {"AMPLIFIER_JACCARD", "NEW_ADOPTERS", "STRUCTURAL_EQUIV"})
    cand_in_pks: dict[int, set[int]] = defaultdict(set)
    if amp_test_selected:
        for fwd_id, ch_id in (
            Message.objects.alive()
            .filter(
                channel__in=Channel.objects.in_target(),
                forwarded_from__in=candidate_pks,
                date__gte=closure_dt,
                date__lte=after_end,
            )
            .filter(channel_cutoff_q())
            .exclude(forwarded_from=F("channel"))
            .values_list("forwarded_from_id", "channel_id")
            .distinct()
        ):
            cand_in_pks[fwd_id].add(ch_id)

    # Forwarded-from edges out of the vacancy in the BEFORE window (org resolved at each forward's date).
    vacancy_out_pks: set[int] = set()
    vacancy_out_rows: list[tuple[int, datetime.date]] = []
    if selected & {"STRUCTURAL_EQUIV", "BROKERAGE"}:
        for fwd_id, fwd_date in (
            Message.objects.alive()
            .filter(channel=vacancy_pk, forwarded_from__isnull=False, date__gte=before_start, date__lt=closure_dt)
            .filter(_own_posts_q(vacancy_pk))
            .exclude(forwarded_from=F("channel"))
            .values_list("forwarded_from_id", "date")
        ):
            vacancy_out_pks.add(fwd_id)
            if fwd_date is not None:
                # localdate(): label_at must see the same TIME_ZONE calendar day the
                # period filter (channel_cutoff_q) used to admit this forward.
                vacancy_out_rows.append((fwd_id, timezone.localdate(fwd_date)))

    # Forwarded-from edges out of each candidate in the AFTER window.
    cand_out_pks: dict[int, set[int]] = defaultdict(set)
    cand_out_rows: list[tuple[int, int, datetime.date]] = []
    if selected & {"STRUCTURAL_EQUIV", "BROKERAGE"}:
        for ch_id, fwd_id, fwd_date in (
            Message.objects.alive()
            .filter(channel__in=candidate_pks, forwarded_from__isnull=False, date__gte=closure_dt, date__lte=after_end)
            .filter(channel_cutoff_q())
            .exclude(forwarded_from=F("channel"))
            .values_list("channel_id", "forwarded_from_id", "date")
        ):
            cand_out_pks[ch_id].add(fwd_id)
            if fwd_date is not None:
                cand_out_rows.append((ch_id, fwd_id, timezone.localdate(fwd_date)))

    orphaned_org_map: dict[int, int] = {}
    vacancy_org_pairs: frozenset[tuple[int, int]] = frozenset()
    cand_src_org_pks: dict[int, set[int]] = defaultdict(set)
    cand_amp_org_pks: dict[int, set[int]] = defaultdict(set)
    if "BROKERAGE" in selected:
        # The brokerage "org" identity is a channel's primary-group label, resolved as of the
        # relevant date (the forward's date for source edges, the closure date for the orphaned
        # amplifiers). One group at a time, so its periods can't overlap; a container group, whose
        # labels no channel holds, is read through the labels held below it.
        # The closure day itself: closure_dt is its midnight in the window's time zone, and localdate() would
        # read the day before under a TIME_ZONE west of it.
        closure_date = closure_dt.astimezone(WINDOW_TIMEZONE).date()
        orgs = _primary_membership(vacancy_out_pks | {fwd_id for _, fwd_id, _ in cand_out_rows} | set(orphaned_pks))
        vacancy_src_org_pks = {org for fwd_id, when in vacancy_out_rows if (org := orgs(fwd_id, when))}
        orphaned_org_map = {pk: org for pk in orphaned_pks if (org := orgs(pk, closure_date))}
        vacancy_amp_org_pks = set(orphaned_org_map.values())
        vacancy_org_pairs = frozenset((s, a) for s in vacancy_src_org_pks for a in vacancy_amp_org_pks)
        for ch_id, fwd_id, when in cand_out_rows:
            org = orgs(fwd_id, when)
            if org is not None:
                cand_src_org_pks[ch_id].add(org)
        for r in (
            Message.objects.alive()
            .filter(
                channel__in=orphaned_pks,
                forwarded_from__in=candidate_pks,
                date__gte=closure_dt,
                date__lte=after_end,
            )
            .filter(channel_cutoff_q())
            .exclude(forwarded_from=F("channel"))
            .values("forwarded_from_id", "channel_id")
            .distinct()
        ):
            org = orphaned_org_map.get(r["channel_id"])
            if org:
                cand_amp_org_pks[r["forwarded_from_id"]].add(org)

    # ── Null-model calibration ────────────────────────────────────────────────
    # Exact hypergeometric tests of the two set overlaps the scores are built on,
    # against a uniform-draw null over the active universe: a big, indiscriminately
    # amplified candidate overlaps any orphan set somewhat by chance alone, and these
    # p-values say how surprising the observed overlap actually is. BH-adjusted
    # (q-values) across the candidates tested for this vacancy.
    amp_sig: dict[int, dict[str, float]] = {}
    src_sig: dict[int, dict[str, float]] = {}
    if amp_test_selected and candidate_pks:
        in_target = Channel.objects.in_target()
        # Universe: in-target channels that made ≥1 (alive, period-aware, non-self)
        # forward from an in-target channel in the after-window — the pool a candidate's
        # amplifier set is drawn from. Marked items: the orphans still active in that pool.
        # Every candidate amplifier set and every orphan counted in an overlap is in the
        # pool by construction (same filters), so draws and marks are subsets of it.
        active_amplifiers = (
            Message.objects.alive()
            .filter(channel__in=in_target, forwarded_from__in=in_target, date__gte=closure_dt, date__lte=after_end)
            .filter(channel_cutoff_q())
            .exclude(forwarded_from=F("channel"))
        )
        amp_population = active_amplifiers.values("channel_id").distinct().count()
        active_orphans = active_amplifiers.filter(channel__in=orphaned_pks).values("channel_id").distinct().count()
        amp_p = {
            cid: _hypergeom_sf(
                len(orphaned_pks & cand_in_pks.get(cid, set())),
                amp_population,
                active_orphans,
                len(cand_in_pks.get(cid, set())),
            )
            for cid in candidate_pks
        }
        for cid, q in zip(candidate_pks, _bh_adjust([amp_p[c] for c in candidate_pks], family), strict=True):
            amp_sig[cid] = {"p": _round_p(amp_p[cid]), "q": _round_p(q)}

    if selected & {"STRUCTURAL_EQUIV", "BROKERAGE"} and candidate_pks and vacancy_out_pks:
        # Universe: every channel forwarded from (alive, period-aware, non-self) by an
        # in-target channel *or by the vacancy itself* across the combined before+after
        # span — the common frame the vacancy's before-window sources and each
        # candidate's after-window sources are both drawn from. The vacancy is named
        # explicitly because a closed vacancy is typically marked lost and so drops out
        # of ``in_target()`` while its messages stay alive: without it, its own sources
        # could be missing from the universe while still counted as marked items,
        # biasing p (up to a degenerate 1.0). With it, marked ⊆ universe and every
        # candidate's draws ⊆ universe by construction. Candidates with no sources at
        # all are not tested (no data ≠ evidence of independence).
        src_population = (
            Message.objects.alive()
            .filter(
                Q(channel__in=Channel.objects.in_target()) | Q(channel=vacancy_pk),
                forwarded_from__isnull=False,
                date__gte=before_start,
                date__lte=after_end,
            )
            .filter(channel_cutoff_q() | (Q(channel=vacancy_pk) & _own_posts_q(vacancy_pk)))
            .exclude(forwarded_from=F("channel"))
            .values("forwarded_from_id")
            .distinct()
            .count()
        )
        tested = [cid for cid in candidate_pks if cand_out_pks.get(cid)]
        src_p = {
            cid: _hypergeom_sf(
                len(vacancy_out_pks & cand_out_pks[cid]),
                src_population,
                len(vacancy_out_pks),
                len(cand_out_pks[cid]),
            )
            for cid in tested
        }
        for cid, q in zip(tested, _bh_adjust([src_p[c] for c in tested], family), strict=True):
            src_sig[cid] = {"p": _round_p(src_p[cid]), "q": _round_p(q)}

    result: dict[int, dict[str, Any]] = {}
    for cid in candidate_pks:
        scores: dict[str, Any] = {}
        a_count = amp_counts.get(cid, 0)

        if "AMPLIFIER_JACCARD" in selected:
            # Coverage / recall — the fraction of the vacancy's orphaned amplifiers
            # that also amplify this candidate, i.e. |A ∩ B| / |A|. This is an
            # asymmetric overlap measure, NOT a Jaccard (which divides by |A ∪ B|);
            # the token is kept verbatim only for saved-config / JS compatibility.
            scores["AMPLIFIER_JACCARD"] = round(a_count / total_orphaned, SCORE_DECIMALS) if total_orphaned else 0.0

        if "NEW_ADOPTERS" in selected:
            # Coverage restricted to orphans that did NOT forward the candidate in the
            # before-window — genuinely new adoption after the closure, the succession-
            # specific complement of Amplifier Coverage (which counts habit and new
            # adoption alike). A − N is the pre-existing-habit share.
            scores["NEW_ADOPTERS"] = (
                round(new_counts.get(cid, 0) / total_orphaned, SCORE_DECIMALS) if total_orphaned else 0.0
            )

        if "STRUCTURAL_EQUIV" in selected:
            # Binary (Ochiai) cosine of in-neighbour sets (who amplifies them) and
            # out-neighbour sets (whom they source from), averaged. Set-based, so tie
            # strength is ignored — distinct from the weighted Lorrain & White matrix.
            cos_in = _cosine(orphaned_pks, cand_in_pks.get(cid, set()))
            cos_out = _cosine(vacancy_out_pks, cand_out_pks.get(cid, set()))
            scores["STRUCTURAL_EQUIV"] = round(
                NEIGHBOUR_SET_IN_WEIGHT * cos_in + NEIGHBOUR_SET_OUT_WEIGHT * cos_out, SCORE_DECIMALS
            )

        if "BROKERAGE" in selected:
            # Overlap (Jaccard) of the (source-org, amplifier-org) pairs the channel spans — the
            # cross-product of the orgs it directly forwards *from* and the orgs that directly
            # amplify it. Both are one-degree citation facts about the channel, so this is a
            # structural *position* (same source ecosystem on one side, same audience ecosystem on
            # the other), NOT content flowing between those orgs through it: under one-degree
            # attribution a forward records a direct citation, not a relay. Operationalises the
            # *concept* of brokerage (Gould & Fernandez 1989) as positional org-pair overlap, not
            # their flow-based census — hence the label "Brokerage overlap".
            cand_org_pairs = frozenset(
                (s, a) for s in cand_src_org_pks.get(cid, set()) for a in cand_amp_org_pks.get(cid, set())
            )
            scores["BROKERAGE"] = (
                round(_jaccard(vacancy_org_pairs, cand_org_pairs), SCORE_DECIMALS) if vacancy_org_pairs else None
            )

        scores[EXTRAS_KEY] = {
            "new_adopter_count": new_counts.get(cid, 0) if "NEW_ADOPTERS" in selected else None,
            "significance": {
                "amplifiers": amp_sig.get(cid),
                "sources": src_sig.get(cid),
            },
        }
        result[cid] = scores

    return result


# ``values_list`` fields of a forward's origin: its source channel, then the identity fields.
_ORIGIN_VALUES: tuple[str, ...] = ("forwarded_from_id", *ORIGIN_IDENTITY_FIELDS)


def _origin_key(fwd_id: int, *identity: Any) -> tuple | None:
    """Identity of a forward's origin message — the coordination layer's rules verbatim
    (:data:`network.coordination.ORIGIN_IDENTITY_FIELDS`, values in that order):
    ``(channel, post id)``, fallback ``(channel, original date)``; ``None`` (skip) when
    the row carries neither."""
    for value in identity:
        if value is not None:
            return (fwd_id, value)
    return None


def _scores_origin(
    vacancy_pk: int,
    candidate_pks: list[int],
    before_start: datetime.datetime,
    closure_dt: datetime.datetime,
    after_end: datetime.datetime,
    family: int | None = None,
) -> dict[int, dict[str, Any]]:
    """Score O (Content Continuity): does the candidate circulate the *vacancy's
    content stream* — the same origin messages, not merely the same neighbours?

    The structural scores measure role succession, which an unrelated opportunist can
    inherit; shared origin messages are identity-flavoured evidence (the ban-evasion
    account-linking tradition: Niverthi, Verma & Kumar 2022). Origin identity is the
    coordination layer's (:func:`_origin_key`), and so is its rule for albums
    (:class:`network.coordination.AlbumOrigins`): Telegram stores a forwarded album as one
    forward per picture, and counted one by one a single shared album of ten passed for ten
    shared origins.

    Origins are temporally censored across the closure — content posted after it did
    not exist before it, so a naive before/after origin intersection is empty by
    construction. Both sides are therefore conditioned on origins that predate the
    closure: the vacancy's **content universe** (origins it forwarded in the
    before-window, plus posts it authored) against each candidate's after-window
    forwards of pre-closure-dated origins (the *old* content it circulates). Ochiai
    over the two sets, Score-B style; ``None`` when the universe is empty (nothing to
    continue), ``0.0`` when the candidate circulates no old content.

    Each candidate also carries the **archive-forward count** — shared origins
    *authored by the vacancy itself*, i.e. the candidate re-seeding the closed
    channel's own back-catalogue, the single strongest rebrand tell — and the usual
    hypergeometric/BH calibration of the overlap against the pool of pre-closure
    origins still circulating in the after-window. Blind spot: re-*uploads* get fresh
    authorship from Telegram, so only true forwards register here.
    """
    # The vacancy's content universe: origins it curated (forwarded) in the before-window …
    # (Self-forwards are deliberately *kept* on this side: a vacancy re-posting its own
    # post yields origin (vacancy, post) — authored pre-closure content, which belongs
    # to its universe either way. They are excluded on the candidate side below.)
    own_posts = _own_posts_q(vacancy_pk)
    albums = AlbumOrigins()

    def origin_post(channel_id: int, grouped_id: int | None, fwd_id: int, *identity: Any) -> tuple | None:
        """The origin post a stored forward names, its album noted."""
        post = _origin_key(fwd_id, *identity)
        if post is not None:
            albums.carry(channel_id, grouped_id, post)
        return post

    universe: set[tuple] = set()
    for row in (
        Message.objects.alive()
        .filter(channel=vacancy_pk, forwarded_from__isnull=False, date__gte=before_start, date__lt=closure_dt)
        .filter(own_posts)
        .values_list("channel_id", "grouped_id", *_ORIGIN_VALUES)
    ):
        if (post := origin_post(*row)) is not None:
            universe.add(post)

    # … plus the posts it authored: its own crawled originals in the before-window …
    for grouped_id, telegram_id in (
        Message.objects.alive()
        .filter(
            channel=vacancy_pk,
            forwarded_from__isnull=True,
            fwd_from_date__isnull=True,
            date__gte=before_start,
            date__lt=closure_dt,
        )
        .filter(own_posts)
        .values_list("grouped_id", "telegram_id")
    ):
        albums.carry(vacancy_pk, grouped_id, (vacancy_pk, telegram_id))
        universe.add((vacancy_pk, telegram_id))

    # Its albums, whenever written: a post of an older one enters the universe below as others forwarded it,
    # one picture at a time or not.
    for grouped_id, telegram_id in Message.objects.filter(channel=vacancy_pk, grouped_id__isnull=False).values_list(
        "grouped_id", "telegram_id"
    ):
        albums.carry(vacancy_pk, grouped_id, (vacancy_pk, telegram_id))

    # … plus its posts as testified by others' forwards: Telegram attributes every
    # forward to the original author, so an in-target forward of the vacancy whose
    # origin provably predates the closure (origin timestamp before it, or the forward
    # itself made before it) establishes that origin as the vacancy's pre-closure
    # content — including forwards made *after* the closure, because authorship, not
    # co-occurrence, is the claim (archive re-seeding testifies to it just as well).
    for row in (
        Message.objects.alive()
        .filter(
            channel__in=Channel.objects.in_target(),
            forwarded_from=vacancy_pk,
            date__gte=before_start,
            date__lte=after_end,
        )
        .filter(Q(fwd_from_date__lt=closure_dt) | Q(date__lt=closure_dt))
        .filter(channel_cutoff_q())
        .values_list("channel_id", "grouped_id", *_ORIGIN_VALUES)
    ):
        if (post := origin_post(*row)) is not None:
            universe.add(post)

    # Each candidate's re-circulated old content: after-window forwards whose origin is
    # dated before the closure. ``fwd_from_date`` is required — an undatable origin
    # cannot be shown to be old, so those rows sit outside both sides of the test.
    # Self-forwards are excluded: a candidate re-posting its own old post (one the
    # vacancy once curated) is not continuing the vacancy's stream. A candidate's
    # forwards of the *vacancy's* posts are not self-forwards (the vacancy is never a
    # candidate), so the archive-forward count is unaffected.
    cand_origins: dict[int, set[tuple]] = defaultdict(set)
    for row in (
        Message.objects.alive()
        .filter(
            channel__in=candidate_pks,
            forwarded_from__isnull=False,
            date__gte=closure_dt,
            date__lte=after_end,
            fwd_from_date__lt=closure_dt,
        )
        .filter(channel_cutoff_q())
        .exclude(forwarded_from=F("channel"))
        .values_list("channel_id", "grouped_id", *_ORIGIN_VALUES)
    ):
        if (post := origin_post(*row)) is not None:
            cand_origins[row[0]].add(post)

    # Null calibration, same scheme as the amplifier/source tests: the pool a
    # candidate's old-content set is drawn from is every pre-closure-dated origin any
    # in-target channel still circulated in the after-window; marked items are the
    # pool origins belonging to the vacancy's universe (so marked ⊆ pool), and each
    # candidate's set is drawn from the pool by construction (same filters, non-self).
    # Candidates circulating no old content are not tested (no data ≠ evidence of
    # independence), and an empty universe leaves nothing to test at all.
    origin_sig: dict[int, dict[str, float]] = {}
    population: set[tuple] = set()
    if candidate_pks and universe:
        for row in (
            Message.objects.alive()
            .filter(
                channel__in=Channel.objects.in_target(),
                forwarded_from__isnull=False,
                date__gte=closure_dt,
                date__lte=after_end,
                fwd_from_date__lt=closure_dt,
            )
            .filter(channel_cutoff_q())
            .exclude(forwarded_from=F("channel"))
            .values_list("channel_id", "grouped_id", *_ORIGIN_VALUES)
        ):
            if (post := origin_post(*row)) is not None:
                population.add(post)

    # What is one album does not depend on the dates above: the channels the universe comes from are read once
    # more, for every album any channel ever forwarded from them. Without it the vacancy's forward of one picture
    # and a candidate's of another were one origin or two according to when a third channel carried the album.
    for row in Message.objects.filter(
        forwarded_from_id__in={post[0] for post in universe}, grouped_id__isnull=False
    ).values_list("channel_id", "grouped_id", *_ORIGIN_VALUES):
        origin_post(*row)

    # Every forward is read: the posts of an album become one origin, the same on every side.
    universe = {albums.origin_of(post) for post in universe}
    cand_origins = {cid: {albums.origin_of(post) for post in posts} for cid, posts in cand_origins.items()}
    if candidate_pks and universe:
        population = {albums.origin_of(post) for post in population}
        marked = len(population & universe)
        tested = [cid for cid in candidate_pks if cand_origins.get(cid)]
        origin_p = {
            cid: _hypergeom_sf(
                len(universe & cand_origins[cid]),
                len(population),
                marked,
                len(cand_origins[cid]),
            )
            for cid in tested
        }
        if family is None:
            family = candidate_family(vacancy_pk, closure_dt, after_end)
        for cid, q in zip(tested, _bh_adjust([origin_p[c] for c in tested], family), strict=True):
            origin_sig[cid] = {"p": _round_p(origin_p[cid]), "q": _round_p(q)}

    result: dict[int, dict[str, Any]] = {}
    u_size = len(universe)
    for cid in candidate_pks:
        r = cand_origins.get(cid, set())
        shared = universe & r
        if not u_size:
            score = None
        elif not r:
            score = 0.0
        else:
            score = round(len(shared) / math.sqrt(u_size * len(r)), SCORE_DECIMALS)
        result[cid] = {
            "score": score,
            "archive_forward_count": sum(1 for key in shared if key[0] == vacancy_pk),
            "significance": origin_sig.get(cid),
        }
    return result


def _scores_temporal(
    orphaned_pks: set[int],
    candidate_pks: list[int],
    closure_dt: datetime.datetime,
    after_end: datetime.datetime,
) -> dict[int, float]:
    """
    Temporal adoption: coverage of the orphaned amplifier set discounted by the mean
    delay before each adopter's first forward.

    For each candidate C: score = coverage / (1 + mean_days_to_first_adoption / 30),
    where coverage = fraction of orphaned channels that adopted C. The denominator is
    the hyperbolic discount function V = A / (1 + kd) of Mazur (1987) with
    k = 1/30 days⁻¹ — the score halves at a 30-day mean delay, but this is NOT an
    exponential half-life (hyperbolic decay is much slower past d = 30 days).
    Mean-then-discount is deliberate: by Jensen's inequality on the convex 1/(1+x),
    1/(1 + mean(d)/30) ≤ mean(1/(1 + d_i/30)), so Pulpit's score is more pessimistic
    on bimodal (fast + slow) adopter sets than the alternative would be.
    """
    total_orphaned = len(orphaned_pks)
    if not total_orphaned or not candidate_pks:
        return dict.fromkeys(candidate_pks, 0.0)

    rows = list(
        Message.objects.alive()
        .filter(
            channel__in=orphaned_pks,
            forwarded_from__in=candidate_pks,
            date__gte=closure_dt,
            date__lte=after_end,
        )
        .filter(channel_cutoff_q())
        .exclude(forwarded_from=F("channel"))
        .values("forwarded_from_id", "channel_id")
        .annotate(first_date=Min("date"))
    )

    death_ts = closure_dt.timestamp()
    adoption_days: dict[int, list[float]] = defaultdict(list)
    for r in rows:
        fd = r["first_date"]
        if fd.tzinfo is None:
            fd = fd.replace(tzinfo=datetime.timezone.utc)
        days = max(0.0, (fd.timestamp() - death_ts) / 86400)
        adoption_days[r["forwarded_from_id"]].append(days)

    scores: dict[int, float] = {}
    for cid in candidate_pks:
        days_list = adoption_days.get(cid, [])
        if not days_list:
            scores[cid] = 0.0
        else:
            mean_days = sum(days_list) / len(days_list)
            coverage = len(days_list) / total_orphaned
            scores[cid] = round(coverage / (1.0 + mean_days / TEMPORAL_DISCOUNT_DAYS), SCORE_DECIMALS)

    return scores


def _style_texts(
    vacancy_pk: int,
    before_start: datetime.datetime,
    closure_dt: datetime.datetime,
    after_end: datetime.datetime,
) -> tuple[str, dict[int, str], dict[int, int]]:
    """The texts the Writing style score compares, and each channel's re-uploads of the vacancy's posts.

    A channel's own writing: its alive posts with no forward header (``near_copies.original_text_q``), inside its
    in-target periods (``channel_cutoff_q``), less every post that near-copies an earlier post of *another*
    channel (``near_copies.find_near_copies`` at its default settings, origins over the whole history up to
    ``after_end``) — pasted text is somebody else's writing. Returns the vacancy's before-window text, every other
    channel's after-window text (``[closure_dt, after_end]``), and per channel the after-window posts whose
    earliest match is a post of the vacancy: re-uploads of its archive, which carry no forward header and so stay
    invisible to Content Continuity.
    """
    # Every channel's posts inside its in-target periods; the vacancy's own whatever its periods when it has
    # none (:func:`_own_posts_q`).
    gate = channel_cutoff_q() if _has_in_target_period(vacancy_pk) else channel_cutoff_q() | Q(channel_id=vacancy_pk)
    rows = list(
        Message.objects.alive()
        .filter(gate, original_text_q(), date__lte=after_end)
        .order_by("date", "id")
        .values_list("id", "channel_id", "date", "message")
    )
    links = find_near_copies(rows)
    pasted = {link.copy_id for link in links if link.copy_channel_id != link.origin_channel_id}
    reuploads: dict[int, int] = defaultdict(int)
    for link in links:
        if link.origin_channel_id == vacancy_pk != link.copy_channel_id and link.copy_date >= closure_dt:
            reuploads[link.copy_channel_id] += 1
    vacancy_parts: list[str] = []
    parts: dict[int, list[str]] = defaultdict(list)
    for message_id, channel_id, date, text in rows:
        if message_id in pasted:
            continue
        if channel_id == vacancy_pk:
            if before_start <= date < closure_dt:
                vacancy_parts.append(text)
        elif date >= closure_dt:
            parts[channel_id].append(text)
    return (
        normalise("\n".join(vacancy_parts)),
        {channel_id: normalise("\n".join(texts)) for channel_id, texts in parts.items()},
        dict(reuploads),
    )


def _scores_style(
    vacancy_pk: int,
    candidate_pks: list[int],
    before_start: datetime.datetime,
    closure_dt: datetime.datetime,
    after_end: datetime.datetime,
) -> tuple[dict[int, dict[str, Any]], dict[str, int]]:
    """Score S (Writing Style): does the candidate write like the vacancy did?

    Cosine Delta of topic-masked character 3-gram profiles (:mod:`network.stylometry`) of the vacancy's own
    writing in the before-window and the candidate's in the after-window (:func:`_style_texts`), from −1 to 1.
    The structural scores and Content Continuity read what a channel's neighbours do and what it forwards; this
    is the one score read off the candidate's own words — evidence about who writes, not about the position it
    took (the authorship-verification tradition: Koppel & Winter 2014; Stamatatos 2017).

    The profiles are z-scored over every channel with at least ``STYLE_MIN_WORDS`` words of its own in the
    after-window — the candidates and the rest of the milieu —, and each candidate gets its ``rank`` among them:
    1 for the channel whose writing is the closest to the vacancy's, channels tied sharing the better place. It
    says whether the candidate writes more like the vacancy than the channels of the same period do, the way the
    impostors method asks it (Koppel & Winter 2014), not whether the same person writes both.

    A place, and no p- or q-value (docs/vacancy-analysis.md § Score S): in a ranking some channel is always
    first, so the first place is no evidence by itself, and a rank taken for a p-value cannot pass a correction
    over the candidates — the k-th smallest is at least k over the channels compared, and Benjamini–Hochberg
    makes of it at least the family over the channels compared, two numbers of the same order.

    ``None`` for a candidate with fewer than ``STYLE_MIN_WORDS`` words of its own, and for every candidate when
    the vacancy has fewer, or fewer than :data:`STYLE_MIN_COMPARED` channels have enough. Also returns the
    vacancy's words, the number of channels compared and the two floors, for the pages to say why a column is
    empty.
    """
    vacancy_text, texts, reuploads = _style_texts(vacancy_pk, before_start, closure_dt, after_end)
    vacancy_words = word_count(vacancy_text)
    words = {channel_id: word_count(text) for channel_id, text in texts.items()}
    compared = {channel_id: text for channel_id, text in texts.items() if words[channel_id] >= STYLE_MIN_WORDS}
    similarities: dict[int, float] = {}
    if vacancy_words >= STYLE_MIN_WORDS and len(compared) >= STYLE_MIN_COMPARED:
        similarities = style_similarities(vacancy_text, compared)

    def place(channel_id: int) -> int:
        """One more than the channels compared that write closer to the vacancy than this one."""
        return 1 + sum(1 for value in similarities.values() if value > similarities[channel_id])

    result = {
        cid: {
            "score": round(similarities[cid], SCORE_DECIMALS) if cid in similarities else None,
            "words": words.get(cid, 0),
            "reupload_count": reuploads.get(cid, 0),
            "rank": place(cid) if cid in similarities else None,
        }
        for cid in candidate_pks
    }
    info = {
        "words": vacancy_words,
        "compared": len(similarities),
        "min_words": STYLE_MIN_WORDS,
        "min_compared": STYLE_MIN_COMPARED,
    }
    return result, info


def _successor_ranks(
    candidates: list[dict[str, Any]], successor_pk: int, measures: set[str]
) -> dict[str, float | int | None]:
    """Rank (1-based) of the known successor on each measure, tied candidates sharing the **mean** of their
    places: 2.5 for a successor second with one other. ``None`` when the successor is unscored on that measure.

    The best place of a tie would credit a measure that does not tell the candidates apart: where every
    candidate scores 0 the successor would be "ranked first". At the mean place it stands in the middle of the
    list, which is all such a measure says.
    """
    ranks: dict[str, float | int | None] = {}
    for m in sorted(measures):
        succ_score = next((c["scores"].get(m) for c in candidates if c["pk"] == successor_pk), None)
        if succ_score is None:
            ranks[m] = None
            continue
        scores = [v for c in candidates if (v := c["scores"].get(m)) is not None]
        above = sum(1 for v in scores if v > succ_score)
        tied = sum(1 for v in scores if v == succ_score)
        rank = above + (tied + 1) / 2
        ranks[m] = int(rank) if rank == int(rank) else rank
    return ranks


# ── Per-vacancy analysis ──────────────────────────────────────────────────────


@dataclass(frozen=True)
class VacancyCase:
    """One vacancy to analyse: a recorded :class:`ChannelVacancy`, or a lost channel the run adds
    (``lost_channel``), with its closure date as :func:`closure_of` reads it."""

    channel: Channel
    closure_date: datetime.date | None
    closure_source: str
    note: str = ""
    successor: Channel | None = None
    lost_channel: bool = False


def _vacancy_record(case: VacancyCase, check: dict[str, Any]) -> dict[str, Any]:
    """The fields every vacancy of the payload carries, analysed or not."""
    ch = case.channel
    return {
        "pk": ch.pk,
        "title": ch.title,
        "url": ch.telegram_url,
        "closure_date": case.closure_date.isoformat() if case.closure_date else None,
        "closure_source": case.closure_source,
        "lost_channel": case.lost_channel,
        "note": case.note,
        "orphaned_count": check["orphaned"],
        "data": check,
        "enough": check["enough"],
        "successor": {"pk": case.successor.pk, "title": case.successor.title} if case.successor else None,
    }


def _analyze_vacancy(
    case: VacancyCase,
    orphaned_pks: set[int],
    selected_measures: set[str],
    months_before: int,
    months_after: int,
    max_candidates: int,
    check: dict[str, Any],
) -> dict[str, Any]:
    """Score the candidates of a vacancy with enough data (:func:`data_check`); its orphaned amplifiers are
    :func:`orphaned_amplifier_pks` — the shared canonical definition, so the card, the list, and this export agree
    by construction."""
    ch = case.channel
    closure_date = case.closure_date
    before_start = datetime.datetime.combine(
        _shift_months(closure_date, -months_before), datetime.time.min, tzinfo=WINDOW_TIMEZONE
    )
    closure_dt = datetime.datetime.combine(closure_date, datetime.time.min, tzinfo=WINDOW_TIMEZONE)
    after_end = datetime.datetime.combine(
        _shift_months(closure_date, months_after), datetime.time.max, tzinfo=WINDOW_TIMEZONE
    )

    # Candidate selection is likewise shared with the card (same ranking, same cap rule).
    raw_cands = candidate_rows(ch.pk, orphaned_pks, closure_dt, after_end, max_candidates)

    cand_pks = [r["forwarded_from"] for r in raw_cands]
    cand_meta: dict[int, dict] = {r["forwarded_from"]: r for r in raw_cands}
    # Every q-value is adjusted over the channels that could have been candidates, not over the list kept.
    family = candidate_family(ch.pk, closure_dt, after_end)

    cand_channels: dict[int, Channel] = {
        c.pk: c
        for c in Channel.objects.filter(pk__in=cand_pks)
        .prefetch_related("channel_labels__label__group")
        .annotate(first_msg=Min("message_set__date"))
    }

    score_map: dict[int, dict[str, Any]] = {cid: {} for cid in cand_pks}

    abc_sel = selected_measures & {"AMPLIFIER_JACCARD", "NEW_ADOPTERS", "STRUCTURAL_EQUIV", "BROKERAGE"}
    if abc_sel:
        for cid, s in _scores_abc(
            ch.pk, orphaned_pks, cand_pks, before_start, closure_dt, after_end, abc_sel, family
        ).items():
            score_map[cid].update(s)

    origin_map: dict[int, dict[str, Any]] = {}
    if "ORIGIN_OVERLAP" in selected_measures:
        origin_map = _scores_origin(ch.pk, cand_pks, before_start, closure_dt, after_end, family)
        for cid, o in origin_map.items():
            score_map[cid]["ORIGIN_OVERLAP"] = o["score"]

    style_map: dict[int, dict[str, Any]] = {}
    style_info: dict[str, int] | None = None
    if "STYLE" in selected_measures:
        style_map, style_info = _scores_style(ch.pk, cand_pks, before_start, closure_dt, after_end)
        for cid, st in style_map.items():
            score_map[cid]["STYLE"] = st["score"]

    if "TEMPORAL" in selected_measures:
        for cid, s in _scores_temporal(orphaned_pks, cand_pks, closure_dt, after_end).items():
            score_map[cid]["TEMPORAL"] = s

    candidates = []
    for cid in cand_pks:
        c = cand_channels.get(cid)
        if not c:
            continue
        lf = cand_meta[cid]["last_forwarded"]
        fm = c.first_msg
        extras = score_map[cid].get(EXTRAS_KEY) or {}
        origin = origin_map.get(cid) or {}
        style = style_map.get(cid) or {}
        significance = extras.get("significance") or {"amplifiers": None, "sources": None}
        significance["origins"] = origin.get("significance")
        rec: dict[str, Any] = {
            "pk": c.pk,
            "title": c.title,
            "url": c.telegram_url,
            "org_color": c.current_label.color if c.current_label else None,
            "amplifier_count": cand_meta[cid]["amplifier_count"],
            "last_forwarded": fmt_day_month_year(lf) if lf else None,
            "last_forwarded_iso": lf.date().isoformat() if lf else None,
            "first_activity": fmt_day_month_year(fm) if fm else None,
            "first_activity_iso": fm.date().isoformat() if fm else None,
            "scores": {m: score_map[cid].get(m) for m in sorted(selected_measures)},
            "new_adopter_count": extras.get("new_adopter_count"),
            "archive_forward_count": origin.get("archive_forward_count"),
            "reupload_count": style.get("reupload_count"),
            "style_words": style.get("words"),
            "style_rank": style.get("rank"),
            "significance": significance,
        }
        if case.successor is not None and cid == case.successor.pk:
            rec["is_successor"] = True
        candidates.append(rec)

    candidates.sort(key=lambda r: r["first_activity_iso"] or "")

    successor: dict[str, Any] | None = None
    if case.successor is not None:
        successor = {
            "pk": case.successor.pk,
            "title": case.successor.title,
            "in_candidates": any(r.get("is_successor") for r in candidates),
            "ranks": _successor_ranks(candidates, case.successor.pk, selected_measures),
        }

    return {
        **_vacancy_record(case, check),
        "style": style_info,
        "candidate_family": family,
        "candidates": candidates,
        "successor": successor,
    }


# ── Main entry point ──────────────────────────────────────────────────────────


def vacancy_cases(lost_channels: bool = False) -> list[VacancyCase]:
    """The vacancies an analysis covers: every recorded :class:`ChannelVacancy`, with its closure as
    :func:`closure_of` reads it, then — with ``lost_channels`` — every lost channel not recorded as one (user
    accounts aside), closed the day after its last stored message. Each group latest closure first, undated last."""
    recorded = list(ChannelVacancy.objects.select_related("channel", "successor"))
    derived = last_message_closures(v.channel_id for v in recorded if v.closure_date is None)
    cases = [
        VacancyCase(
            channel=v.channel,
            closure_date=v.closure_date or derived.get(v.channel_id),
            closure_source=(
                CLOSURE_RECORDED if v.closure_date else CLOSURE_LAST_MESSAGE if v.channel_id in derived else ""
            ),
            note=v.note or "",
            successor=v.successor,
        )
        for v in recorded
    ]
    lost: list[VacancyCase] = []
    if lost_channels:
        channels = list(Channel.objects.filter(is_lost=True, is_user_account=False, vacancy__isnull=True))
        closures = last_message_closures(c.pk for c in channels)
        lost = [
            VacancyCase(
                channel=c,
                closure_date=closures.get(c.pk),
                closure_source=CLOSURE_LAST_MESSAGE if c.pk in closures else "",
                lost_channel=True,
            )
            for c in channels
        ]

    def latest_first(group: list[VacancyCase]) -> list[VacancyCase]:
        dated = sorted((c for c in group if c.closure_date), key=lambda c: (-c.closure_date.toordinal(), c.channel.pk))
        return dated + sorted((c for c in group if not c.closure_date), key=lambda c: c.channel.pk)

    return latest_first(cases) + latest_first(lost)


def compute_vacancy_analysis(
    selected_measures: set[str],
    months_before: int = 12,
    months_after: int = 24,
    max_candidates: int | None = None,
    progress_callback: Callable[[str], None] | None = None,
    lost_channels: bool = False,
) -> dict[str, Any]:
    """Score replacement candidates for every vacancy with enough data (:func:`data_check`).

    The vacancies are :func:`vacancy_cases`: the recorded ones and, with ``lost_channels``, every lost channel not
    recorded. Each is checked first; one without enough data is listed with its reasons and not analysed.
    ``progress_callback`` is called with the title of each vacancy as its analysis starts.

    ``max_candidates`` defaults to :func:`configured_max_candidates` — the cap the
    interactive card uses — so card and export q-values agree at the default.

    Returns a payload dict suitable for serialisation to vacancy_analysis.json.
    """
    if max_candidates is None:
        max_candidates = configured_max_candidates()
    observed = observed_until()
    results: list[dict[str, Any]] = []
    for case in vacancy_cases(lost_channels):
        orphaned_pks = (
            orphaned_amplifier_pks(case.channel, case.closure_date, months_before) if case.closure_date else set()
        )
        check = data_check(case.closure_date, len(orphaned_pks), months_before, observed)
        if not check["enough"]:
            results.append(_vacancy_record(case, check))
            continue
        if progress_callback:
            progress_callback(case.channel.title or str(case.channel.pk))
        results.append(
            _analyze_vacancy(case, orphaned_pks, selected_measures, months_before, months_after, max_candidates, check)
        )

    return {
        "selected_measures": sorted(selected_measures),
        "measure_labels": {k: MEASURE_LABELS[k] for k in sorted(selected_measures)},
        "months_before": months_before,
        "months_after": months_after,
        "max_candidates": max_candidates,
        "lost_channels": lost_channels,
        "min_orphaned": MIN_ORPHANED_AMPLIFIERS,
        "min_months_observed": MIN_MONTHS_OBSERVED,
        "observed_until": observed.astimezone(WINDOW_TIMEZONE).date().isoformat() if observed else None,
        "vacancies": results,
        "validation": _validation_summary(results, selected_measures),
    }


def _validation_summary(results: list[dict[str, Any]], selected_measures: set[str]) -> dict[str, Any] | None:
    """Retrieval-style validation against the analyst-labelled known successors.

    For each measure, over the analysed vacancies whose known successor is set: how often the
    successor ranks first / in the top 3 / in the top 5 among the scored candidates
    (hits@k), and the mean reciprocal rank. A successor missing from the candidate
    list (or unscored on a measure) counts as a miss — the honest denominator is all
    labelled vacancies analysed, not just the retrievable ones. Labelled vacancies without
    enough data are not analysed: they are counted apart (``n_not_analysed``).
    """
    labelled = [r for r in results if r.get("successor") and r["enough"]]
    not_analysed = sum(1 for r in results if r.get("successor") and not r["enough"])
    if not labelled:
        return {"n_labelled": 0, "n_not_analysed": not_analysed, "per_measure": {}} if not_analysed else None
    per_measure: dict[str, dict[str, float | int]] = {}
    for m in sorted(selected_measures):
        ranks = [r["successor"]["ranks"].get(m) for r in labelled]
        per_measure[m] = {
            "hits_at_1": sum(1 for rk in ranks if rk is not None and rk <= 1),
            "hits_at_3": sum(1 for rk in ranks if rk is not None and rk <= 3),
            "hits_at_5": sum(1 for rk in ranks if rk is not None and rk <= 5),
            "mrr": round(sum(1.0 / rk for rk in ranks if rk) / len(labelled), 3),
        }
    return {"n_labelled": len(labelled), "n_not_analysed": not_analysed, "per_measure": per_measure}
