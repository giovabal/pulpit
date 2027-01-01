import argparse
import contextlib
import datetime
import io
import os
import re
import shutil
import tempfile
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db.models import Max, Min
from django.utils import timezone

from network import (
    activity_layer,
    audience_layer,
    boundary,
    calibration,
    community,
    community_stats,
    coordination,
    dominance,
    dyads,
    event_impact,
    exporter,
    graph_builder,
    interest_structural,
    label_mixing,
    layout,
    link_layer,
    measures,
    mrqap,
    pages,
    parameters,
    periods,
    publication,
    robustness,
    site,
    tables,
    vacancy_analysis,
    workers,
)
from network.graph_builder import VALID_EDGE_WEIGHT_STRATEGIES
from network.image_copies import IMAGE_COPY_DISTANCE_DEFAULT
from network.near_copies import NEAR_COPY_MIN_TOKENS, NEAR_COPY_SHINGLE_SIZE, NEAR_COPY_THRESHOLD
from network.robustness.disparity_filter import disparity_filter, has_uniform_weights
from network.tokens import split_tokens
from network.utils import MESSAGE_SPAN_KEY, GraphData
from runner.tmp_dir import LockHeldError, export_in_progress
from webapp import scoring
from webapp.models import Calibration, Channel, ChannelLabel, Label, Message, Project
from webapp.utils.channel_types import VALID_CHANNEL_TYPES
from webapp.utils.colors import is_known_palette
from webapp_engine.command_logging import styled_warning_logs

import networkx as nx
import numpy as np


def _parse_csv(value: str) -> list[str]:
    """Split a comma-separated string into a list of uppercase tokens.

    Parenthesis-aware: the comma inside a multi-parameter token like
    ``LEIDEN_TEMPORAL(resolution=0.05,interslice=1.0)`` does not split it.
    """
    return [s.upper() for s in split_tokens(value)]


# ── Extra-layout dispatch ────────────────────────────────────────────────────
# Centralised so adding a new layout means editing one map plus
# `network.layout.EXTRA_LAYOUT_CHOICES_2D` / `_3D`, instead of three places.

_EXTRA_LAYOUT_FUNCS_2D: dict[str, Any] = {
    "CIRCULAR": layout.circular_positions,
    "KAMADA_KAWAI": layout.kamada_kawai_positions,
    "TSNE": layout.tsne_positions_2d,
    "UMAP": layout.umap_positions_2d,
    "HYPERBOLIC": layout.hyperbolic_positions,
    # COMMUNITY_SHELL needs the strategy_results, so it's resolved lazily below.
}

_EXTRA_LAYOUT_FUNCS_3D: dict[str, Any] = {
    "SPECTRAL": layout.spectral_positions,
    "SPRING": layout.spring_positions,
    "KAMADA_KAWAI": layout.kamada_kawai_positions_3d,
    "TSNE": layout.tsne_positions_3d,
    "UMAP": layout.umap_positions_3d,
}


def _compute_extra_layouts(
    graph: nx.DiGraph,
    names: list[str],
    *,
    dim: int = 2,
    strategy_results: dict | None = None,
    on_progress: Callable[[str], None] | None = None,
    known: "dict[str, dict] | None" = None,
    tasks: "dict[str, workers.Task] | None" = None,
) -> dict[str, dict]:
    """Compute every extra layout in ``names`` (excluding FA2, which is the
    primary layout) and return ``{lower_case_name: positions}``.

    ``known`` holds the layouts of this very graph that are already computed — the map's Kamada-Kawai seed is
    the ``KAMADA_KAWAI`` layout — and ``tasks`` the ones handed to worker processes
    (:func:`_extra_layout_tasks`): neither is computed again."""
    funcs = _EXTRA_LAYOUT_FUNCS_2D if dim == 2 else _EXTRA_LAYOUT_FUNCS_3D
    out: dict[str, dict] = {}
    for name in names:
        if name == "FA2":
            continue
        if on_progress is not None:
            on_progress(name)
        if dim == 2 and name == "COMMUNITY_SHELL":
            out[name.lower()] = layout.community_shell_positions(graph, strategy_results or {})
        elif known and name in known:
            out[name.lower()] = known[name]
        elif tasks and name in tasks:
            out[name.lower()] = tasks[name].result()
        else:
            out[name.lower()] = funcs[name](graph)
    return out


def _extra_layout_tasks(pool: "workers.Workers", graph: nx.DiGraph, names: list[str], dim: int) -> dict:
    """Hand the extra layouts of ``names`` to the worker processes: ``{NAME: task}``. Each reads the graph
    alone. Left out: FA2 (the map itself), KAMADA_KAWAI (the map's seed) and COMMUNITY_SHELL (it needs the
    communities)."""
    funcs = _EXTRA_LAYOUT_FUNCS_2D if dim == 2 else _EXTRA_LAYOUT_FUNCS_3D
    apart = {"FA2", "KAMADA_KAWAI", "COMMUNITY_SHELL"}
    return {name: pool.submit(funcs[name], graph) for name in names if name not in apart and name in funcs}


def _pick_interest_community_strategy(strategies: "list[community.StrategyInstance]") -> str:
    """Pick the community-partition *key* used by interest-structural's C metric.

    Prefer LEIDEN_DIRECTED (directional brokerage makes more sense for forwarding cascades than
    undirected modularity), then LEIDEN, then any non-metadata (algorithmic) strategy, then a manual
    ``LABELGROUP<id>`` partition as a last resort. Returns the chosen instance's node-attribute key
    (e.g. ``leiden_directed`` or ``leiden_cpm_resolution_0_05``); the first instance of a family wins.
    """
    by_name: dict[str, community.StrategyInstance] = {}
    for inst in strategies:
        by_name.setdefault(inst.name, inst)
    for candidate in ("LEIDEN_DIRECTED", "LEIDEN", "LEIDEN_CPM"):
        if candidate in by_name:
            return by_name[candidate].key
    for inst in strategies:
        if not community.is_metadata_strategy(inst.name):
            return inst.key
    if strategies:
        return strategies[0].key  # only manual LABELGROUP partitions available
    raise CommandError("--interest-structural requires at least one community strategy in --community-strategies.")


def _pick_interest_authority_key(present_measures: "set[str]") -> str:
    """Choose the node attribute used as D's authority weight.

    ``present_measures`` is the set of requested measure *names* (instance parameters are
    irrelevant here — PAGERANK and HITSAUTH take none). Falls through PAGERANK → HITSAUTH →
    in_deg (always populated by ``apply_base_node_measures``)."""
    if "PAGERANK" in present_measures:
        return "pagerank"
    if "HITSAUTH" in present_measures:
        return "hits_authority"
    return "in_deg"


# Progress-line phrase per measure token (the "- … done" lines during computation).
#: The options that take a number with a smallest value: ``(option, flag, smallest, what it must be)``, read
#: by ``Command._check_numbers``. The ones with a rule of their own (near-copies, image copies, the backbones,
#: the timeline window, the coordination layer, the worker processes) are checked where they are resolved.
_NUMBER_FLOORS: tuple[tuple[str, str, int, str], ...] = (
    ("dominance_min_events", "--dominance-min-events", 1, "at least 1"),
    ("dominance_permutations", "--dominance-permutations", 0, "zero (no test of the hierarchy) or positive"),
    ("mrqap_permutations", "--mrqap-permutations", 0, "zero (no p-values) or positive"),
    ("vacancy_months_before", "--vacancy-months-before", 1, "at least 1 month"),
    ("vacancy_months_after", "--vacancy-months-after", 1, "at least 1 month"),
    ("vacancy_max_candidates", "--vacancy-max-candidates", 1, "at least 1"),
    ("robustness_runs", "--robustness-runs", 1, "at least 1"),
    ("robustness_null", "--robustness-null", 0, "zero (no null model) or positive"),
    ("robustness_sample", "--robustness-sample", 1, "at least 1"),
    ("robustness_seed", "--robustness-seed", 0, "zero or positive"),
    (
        "event_window_weeks",
        "--event-window-weeks",
        event_impact.MIN_WEEKS_PER_SIDE,
        f"at least {event_impact.MIN_WEEKS_PER_SIDE}, the weeks an effect needs on each side of an event",
    ),
    ("interest_window_days", "--interest-window-days", 0, "zero (no window) or positive"),
)

_MEASURE_PROGRESS: dict[str, str] = {
    "PAGERANK": "pagerank",
    "INDEGCENTRALITY": "in-degree centrality",
    "OUTDEGCENTRALITY": "out-degree centrality",
    "BURTCONSTRAINT": "Burt's constraint",
    "LOCALCLUSTERING": "local clustering",
    "RECIPROCITY": "reciprocity",
    "INDEPENDENTAMPLIFIERS": "independent amplifiers",
    "HDEGREE": "h-degree",
    "AMPLIFICATION": "amplification factor",
    "CONTENTORIGINALITY": "content originality",
    "VISUALORIGINALITY": "visual originality",
    "DIFFUSIONLAG": "diffusion lag",
    "UPTAKELAG": "uptake lag",
    "HITSHUB": "HITS hub",
    "HITSAUTH": "HITS authority",
    "MODULEROLE": "module role",
}


def _rebind_measure_keys(
    graph_data: GraphData,
    instance: "measures.MeasureInstance",
    returned_labels: list[tuple[str, str]],
) -> list[tuple[str, str]]:
    """Move a parameterised instance's bare node keys to their parameter-suffixed form.

    The ``apply_*`` functions always write their canonical bare keys (e.g.
    ``within_module_z``, plus categorical companions like ``module_role``). For a
    parameterised instance every numeric (returned) key *and* every categorical aux key
    declared on the measure spec is renamed to ``<base><suffix>`` on every node, so two
    instances of the same measure never overwrite each other's columns. Returns the
    suffixed ``(key, label)`` pairs (label annotated with the parameters) for
    ``measures_labels``; a no-param instance is returned unchanged.
    """
    suffix = instance.suffix()
    if not suffix:
        return list(returned_labels)
    spec = instance.spec
    rename = {k: k + suffix for k, _ in returned_labels}
    if spec:
        rename.update({k: k + suffix for k in spec.aux_keys})
    for node in graph_data["nodes"]:
        for old, new in rename.items():
            if old in node:
                node[new] = node.pop(old)
    annotation = instance.label_annotation()
    return [(k + suffix, f"{lbl}{annotation}") for k, lbl in returned_labels]


#: MODULEROLE's automatic basis: the first selected partition of these cohesive (assortative) families, in this
#: order, then a label-group partition. Guimerà & Amaral's roles read a channel against *modules* — groups denser
#: inside than out — so KCORE (nested k-shells) and SBM (role classes, possibly disassortative) are never picked.
_MODULE_ROLE_AUTO_BASES: tuple[str, ...] = (
    "leiden_directed",
    "leiden",
    "louvain",
    "sbm_assortative",
    "consensus",
    "leiden_cpm",
    "leiden_temporal",
)
#: Partitions a module role cannot be read against at all: k-shells are connectivity layers, not modules.
_MODULE_ROLE_INVALID_BASES: frozenset[str] = frozenset({"kcore"})
#: Partitions that need not be cohesive: an explicit basis is honoured, with a warning.
_MODULE_ROLE_NON_COHESIVE_BASES: frozenset[str] = frozenset({"sbm"})


def _resolve_community_basis(
    instance: "measures.MeasureInstance",
    available_bases: "list[str]",
    not_cohesive: "frozenset[str] | set[str]" = frozenset(),
) -> str | None:
    """Resolve the concrete community-partition key for a partition-based measure instance.

    ``available_bases`` is the ordered list of partition keys present on the graph (selection order).
    An explicit ``basis`` is matched first as an exact instance key, then as a strategy *family* —
    resolving to the first selected instance of that family (e.g. ``basis=LEIDEN_CPM`` →
    ``leiden_cpm_resolution_0_01`` when that is the first CPM instance). An empty/auto basis takes the
    first available cohesive family in ``_MODULE_ROLE_AUTO_BASES`` order, then a label-group partition —
    never KCORE or SBM, and never a partition of ``not_cohesive`` (``community.not_cohesive_partitions``: an
    assortative SBM that found no communities on this graph), which an explicit basis still takes. Returns
    None when no usable partition is available (KCORE is never one).
    """

    def _family_match(family: str, among: "list[str] | None" = None) -> str | None:
        among = available_bases if among is None else among
        if family in among:
            return family
        return next((b for b in among if community.canonical_strategy_key(b) == family), None)

    explicit = (instance.params_dict.get("basis") or "").lower()
    if explicit:
        match = _family_match(explicit)
        if match is not None and community.canonical_strategy_key(match) in _MODULE_ROLE_INVALID_BASES:
            return None
        return match
    cohesive = [b for b in available_bases if b not in not_cohesive]
    for family in _MODULE_ROLE_AUTO_BASES:
        match = _family_match(family, cohesive)
        if match:
            return match
    return next((b for b in available_bases if community.is_metadata_strategy(b)), None)


def _fit_summary_text(fit: dict[str, Any], *, unit: str = "channels") -> str:
    """One stochastic partition's fit summary for the run log: ``best of N fits, stability s; k of n channels
    settled; split-half a (b on the settled)``. Empty for a deterministic strategy; ``unit`` names what the fits
    are compared on. A temporal partition gives the stability and the settled count twice, within the periods and
    across them (``stability_within`` / ``settled_within``)."""
    if not fit.get("runs"):
        return ""
    text = f"best of {fit['runs']} fits"
    if fit.get("stability_within") is not None:
        # A temporal partition: the fits compared period by period, then with the identities across the periods.
        text += f"; within the periods: stability {fit['stability_within']:.2f}"
        if fit.get("settled_within") is not None:
            text += f", {fit['settled_within']} of {fit['compared']} {unit} settled"
        text += "; across the periods"
        if fit.get("stability") is not None:
            text += f": stability {fit['stability']:.2f}"
        if fit.get("settled") is not None:
            text += f", {fit['settled']} settled"
    else:
        if fit.get("stability") is not None:
            text += f", stability {fit['stability']:.2f}"
        if fit.get("settled") is not None:
            text += f"; {fit['settled']} of {fit['compared']} {unit} settled"
    if fit.get("split_half") is not None:
        text += f"; split-half {fit['split_half']:.2f}"
        if fit.get("split_half_settled") is not None:
            text += f" ({fit['split_half_settled']:.2f} on the settled)"
    if fit.get("within_reach") is not None:
        # A block model: the other fits the model does not rule out against the reported one.
        text += f"; {fit['within_reach']} of the other fits within {fit['reach_nats']:.1f} nats"
        if fit.get("stability_within_reach") is not None:
            text += f", stability {fit['stability_within_reach']:.2f} among them"
    return text


def _not_cohesive_text(fit: dict[str, Any]) -> str:
    """What to say of an ``SBM_ASSORTATIVE`` result whose groups are not communities (``community._cohesion_reading``):
    a warning for the run log. Empty for an assortative result, and for a single group."""
    if fit.get("assortative") is not False:
        return ""
    return (
        f"its groups hold fewer ties inside than their degrees give (modularity {fit['modularity_fitted']:.3f}): "
        "the shortest description here divides the channels that cite from those that are cited, not communities"
    )


def _roles_text(summary: dict[str, Any]) -> str:
    """One MODULEROLE instance's roles for the run log and PARAMETERS.md: how many channels hold each role and
    how many of those roles are firm (``measures.apply_module_role``'s ``summary_out``); under a label-group
    basis also how many channels' inside share departs from what the composition gives. Empty without a role."""
    if not summary.get("channels"):
        return ""
    roles = ", ".join(
        f"{entry['channels']} {role.lower()} ({entry['firm']} firm)" for role, entry in summary["roles"].items()
    )
    held = "the same without any one neighbour"
    if summary.get("fits"):
        held += f" and under at least {summary['firm_at']:.0%} of the basis's {summary['fits']} other fits"
    text = f"{roles}; {summary['firm']} of {summary['channels']} roles firm ({held})"
    inside = summary.get("inside_share")
    if inside:
        text += (
            f"; inside share above the composition's for {inside['above']} of {inside['tested']} channels, below "
            f"for {inside['below']} (q < {inside['alpha']:g})"
        )
    return text


def _amplification_text(summary: dict[str, int]) -> str:
    """The channels an AMPLIFICATION run left without a factor because their history is not stored, for the run
    log and PARAMETERS.md (``measures.apply_amplification_factor``'s ``summary_out``). Empty when there is none."""
    left_out = summary.get("history_not_stored", 0)
    if not left_out:
        return ""
    share = f"{measures.AMPLIFICATION_MIN_STORED_SHARE:.0%}"
    return (
        f"no factor for {left_out} channel{'s' if left_out != 1 else ''} whose stored messages are under {share} "
        "of the posts known from the forwards made of them"
    )


def _uptake_cohort_text(cohort: dict[str, Any], window_days: int) -> str:
    """Which posts one UPTAKELAG instance followed, for the run log and PARAMETERS.md
    (``measures.apply_uptake_lag``'s ``cohort_out``): ``posts made up to 2024-12-01, each followed for 30 days;
    a value for 41 channels``, or that the window does not fit in the dates. Empty without a window, where
    every dated forward counts."""
    if window_days <= 0:
        return ""
    if cohort["empty"]:
        return f"no post has {window_days} days left inside the analysis dates: use a shorter window"
    if cohort["from"] and cohort["until"]:
        posts = f"posts made from {cohort['from']} to {cohort['until']}"
    elif cohort["until"]:
        posts = f"posts made up to {cohort['until']}"
    elif cohort["from"]:
        posts = f"posts made from {cohort['from']}"
    else:
        posts = "every post"
    channels = cohort["channels"]
    return (
        f"{posts}, each followed for {window_days} days; a value for {channels} channel{'s' if channels != 1 else ''}"
    )


def _starts_text(fit: dict[str, Any]) -> str:
    """Which starting partition gave each fit of a temporal partition, for the run log: ``fits by start: each
    period's own partition 98, one community per channel 2`` (:data:`community.TEMPORAL_STARTS`). Fits divided
    between the starts mean a coupling at which several kinds of partition are worth about the same."""
    counts = [
        f"{community.TEMPORAL_START_LABELS.get(name, name)} {count}"
        for name, count in (fit.get("starts") or {}).items()
        if count
    ]
    return "fits by start: " + ", ".join(counts) if counts else ""


def _counted(count: int, noun: str) -> str:
    return f"{count} {noun if count == 1 else noun + 's'}"


def _groups_text(strategy_name: str, community_map: dict, detected_on: nx.DiGraph) -> str:
    """How many groups a partition holds, for the run log: ``16 communities, 35 single channels, 11 channels
    without a tie``, or ``27 blocks`` for the block model. The groups that are not communities
    (:func:`community.groups_apart`: a channel alone in its group, and the group of the channels without a tie)
    are counted apart."""
    single, residual = community.groups_apart(detected_on, community_map, strategy_name)
    sizes = Counter(community_map.values())
    groups = len(sizes) - len(single) - (residual is not None)
    text = f"{groups} {community.group_noun(strategy_name, groups)}"
    if single:
        text += f", {_counted(len(single), 'single channel')}"
    if residual is not None:
        text += f", {_counted(sizes[residual], 'channel')} without a tie"
    return text


def _date_window_filter(start_date: datetime.date | None, end_date: datetime.date | None) -> dict[str, Any]:
    """Build ORM filter kwargs for ``Message.date`` from the export window.

    Returns ``{}`` when both bounds are absent — callers treat that as the
    "use Message.interest_score field, span all-time forwards" sentinel.
    """
    out: dict[str, Any] = {}
    if start_date is not None:
        out["date__date__gte"] = start_date
    if end_date is not None:
        out["date__date__lte"] = end_date
    return out


def _timeline_periods(
    step: str,
    window_months: int | None,
    start_date: datetime.date | None,
    end_date: datetime.date | None,
) -> "list[periods.Period]":
    """The timeline's periods (:func:`network.periods.build_periods`), ``[]`` when no messages exist.

    localdate(): the per-period exports filter messages by TIME_ZONE calendar days
    (``date__date__gte/lte``), so the bounds must use the same convention — a newest message in
    the next *local* period past the UTC max would otherwise appear in no period export at all.
    Each period is clamped to --startdate/--enddate. Shared by the timeline loop, the LEIDEN_TEMPORAL
    precompute and the ban replay so all three walk identical periods.
    """
    agg = Message.objects.aggregate(min_date=Min("date"), max_date=Max("date"))
    min_date, max_date = agg["min_date"], agg["max_date"]
    if min_date is None:
        return []
    first = timezone.localdate(min_date)
    last = timezone.localdate(max_date)
    if start_date and start_date > first:
        first = start_date
    if end_date and end_date < last:
        last = end_date
    if first > last:
        return []
    return periods.build_periods(step, window_months, first, last, clamp_start=start_date, clamp_end=end_date)


def _annotate_ban_wave_labels(rob_payload: "dict | None", communities_data: dict) -> None:
    """Add a ``community_label`` to each ban-wave row for label-group partitions.

    ``ban_wave_rows`` stores only the stringified community id; for a
    ``LABELGROUP`` partition that id is a label pk, so the HTML/XLSX tables would
    otherwise show a bare number. This looks the name up in *communities_data*
    (``{strategy_key: {"groups": [(cid, count, name, colour), …]}}``) and writes
    it onto the row in place. The communities of an algorithmic strategy are named
    after their number (``"<id>-<strategy>"``), which reads worse than the number,
    so those are left unannotated (the renderers fall back to the id). Mutates
    *rob_payload*.
    """
    if not rob_payload:
        return
    ban_waves = rob_payload.get("ban_waves") or {}
    for strategy_key, rows in ban_waves.items():
        if not community.is_metadata_strategy(strategy_key):
            continue
        groups = (communities_data.get(strategy_key) or {}).get("groups") or []
        name_by_id: dict[str, str] = {}
        for cid, _count, name, _colour in groups:
            cid_s = str(cid)
            if name and name != cid_s:
                name_by_id[cid_s] = name
        for row in rows:
            label = name_by_id.get(row.get("community"))
            if label:
                row["community_label"] = label


def _atomic_publish(staging: str, final_target: str) -> None:
    """Atomically swap ``staging`` into ``final_target``.

    Two-step rename: ``final_target`` → ``final_target.old`` → cleanup of staging.
    ``os.rename`` is atomic per inode on POSIX but cannot replace a non-empty
    directory, hence the intermediate ``.old`` directory.
    """
    old = final_target + ".old"
    if os.path.isdir(final_target):
        os.rename(final_target, old)
    os.rename(staging, final_target)
    if os.path.isdir(old):
        shutil.rmtree(old, ignore_errors=True)


@dataclass(frozen=True)
class ResolvedOptions:
    """All options the command needs, resolved from CLI flags.

    Built once at the top of ``handle`` so downstream helpers can take a single
    object rather than 30 individual kwargs. Missing flags resolve to typed
    no-op literals; the few config-derived fallbacks (channel types, edge-weight
    strategy, community palette, dead-leaves colour) are noted in
    ``_resolve_options``.
    """

    # Output toggles
    do_graph: bool
    do_3dgraph: bool
    do_html: bool
    do_xlsx: bool
    do_gexf: bool
    do_graphml: bool
    do_csv: bool
    do_consensus_matrix: bool
    do_structural_similarity: bool
    do_behavioural_equivalence: bool

    # Layout / presentation
    seo: bool
    # Address the export will be published at (normalised, ending "/"; "" = unknown): canonical links + sitemap.xml.
    public_url: str
    vertical_layout: bool
    target_layout: str
    # Raw value: either an int (e.g. 5000) or a string with optional "x" suffix
    # (e.g. "7x" = 7 × channel count). Resolved against the graph node count
    # inside _compute_layout via layout.resolve_iterations().
    fa2_iterations: str | int
    extra_layout_names: list[str]
    extra_layout_names_3d: list[str]

    # Graph build / scope
    start_date: datetime.date | None
    end_date: datetime.date | None
    draw_dead_leaves: bool
    dead_leaves_color: str | None
    community_palette: str
    community_palette_reversed: bool
    include_mentions: bool
    include_self_references: bool
    include_lost: bool
    include_private: bool
    channel_types: list[str]
    # Container-label ids limiting the whole analysis to the channels holding a
    # label assigned under at least one of them (empty = no filter).
    filter_labels: list[int]
    # Environment depth: admit the out-of-target channels the crawler reached within this
    # many citation hops as full participants (None = in-target channels only).
    environment_depth: int | None
    edge_weight_strategy: str
    # Near-copies as edges (off by default): an original post whose text is near-identical to an
    # earlier original post counts as a forward of the earliest publication (network.near_copies).
    include_near_copies: bool
    near_copy_threshold: float
    near_copy_min_tokens: int
    near_copy_shingle_size: int
    # Image copies as edges (off by default): a picture post re-posting an earlier post's image without a
    # forward header counts as a citation of the earliest one (network.image_copies).
    include_image_copies: bool
    image_copy_distance: int

    # Communities and measures
    communities_strategy: list["community.StrategyInstance"]
    strategies_lower: list[str]  # parameter-suffixed partition keys, one per instance, in order
    # Disparity-filter α applied to the graph before the algorithmic community detections
    # (0 = off, detection runs on the full graph). Label-group partitions are unaffected.
    community_backbone_alpha: float
    # Ordered, de-duplicated list of requested measures, each carrying its own resolved
    # parameters (a measure may appear more than once with different params — e.g. two
    # DIFFUSIONLAG windows).
    measure_instances: list[measures.MeasureInstance]
    selected_network_groups: frozenset[str]

    # Tunable measure / strategy parameters
    diffusion_window: int
    # Explicit --leiden-cpm-resolution (or a deprecated preset flag) seeding a bare LEIDEN_CPM's γ;
    # None = a bare LEIDEN_CPM is auto (the network density).
    leiden_cpm_resolution: float | None
    community_distribution_threshold: int

    # Timeline: "none" | "year" | "quarter" | "month", and the sliding-window length in months (None = tumbling)
    timeline_step: str

    # Vacancy analysis
    selected_vacancy_measures: set[str] = field(default_factory=set)
    vacancy_months_before: int = 0
    vacancy_months_after: int = 0
    vacancy_max_candidates: int = 0
    vacancy_lost_channels: bool = False

    # Robustness analysis
    do_robustness: bool = False
    robustness_alpha: float = 0.05
    robustness_strategies: list[str] = field(default_factory=list)
    robustness_runs: int = 100
    robustness_null: int = 20
    robustness_null_model: str = "configuration"
    #: The backbone's rule for a tie one of whose ends has no other in that direction (both backbones).
    backbone_single_ties: str = robustness.SINGLE_TIES_DEFAULT
    robustness_seed: int = 42
    robustness_sample: int = 500
    robustness_alpha_grid: list[float] = field(default_factory=list)
    do_robustness_replay: bool = False

    # Interest structural analysis (per-message C + D)
    do_interest_structural: bool = False
    interest_window_days: int = 30
    interest_include_mentions: bool = False

    # Coordination analysis (temporal co-forwarding)
    do_coordination_2d: bool = False
    do_coordination_3d: bool = False
    coordination_window: int = 300
    coordination_min_events: int = 3
    #: The disparity filter the coordination ties go through (0: none), the backbones' single-tie rule applying.
    coordination_backbone_alpha: float = 0.0

    # Dominance analysis (SpringRank ranking, two-sided dependence per pair, hierarchy tests)
    do_dominance: bool = False
    dominance_min_events: int = 3
    dominance_permutations: int = 200

    # Dyadic regression (MRQAP) and the dyadic export bundle for external network-modelling tools
    do_mrqap: bool = False
    mrqap_permutations: int = mrqap.MRQAP_PERMUTATIONS_DEFAULT
    do_dyadic_export: bool = False

    # Event impact (interrupted time series around the recorded events)
    do_event_impact: bool = False
    event_window_weeks: int = event_impact.EVENT_WINDOW_WEEKS_DEFAULT
    # Outbound-link layer (network.link_layer): the sites linked to, by domain category; and whether its
    # co-linking pairs are also tested against random graphs keeping every number of links exactly.
    do_links: bool = False
    colinking_fixed_degrees: bool = False
    # The Audience page's sections over the export's scope (network.audience_layer) — on unless --no-audience.
    do_audience: bool = True
    # The home page's monthly charts and totals over the export's scope (network.activity_layer) — on unless
    # --no-activity.
    do_activity: bool = True

    timeline_window: int | None = None

    # The saved calibration the run reads its fixed values from (--calibration): its name, its description, and
    # a value for every parameter a calibration checks. All empty = Pulpit's own values.
    calibration_name: str = ""
    calibration_description: str = ""
    calibration_values: dict[str, int] = field(default_factory=dict)
    # The timeline the calibration was saved for, and what to say when it is not this run's ("" = it is).
    calibration_timeline_step: str = "none"
    calibration_timeline_window: int | None = None
    calibration_other_timeline: str = ""

    # Export naming
    export_name: str = ""

    # Worker processes the run's independent computations are handed to (--jobs; 1 = none). It changes how
    # long the run takes and nothing of what it writes, so it is no option of the export (to_options_dict).
    jobs: int = 1

    @property
    def do_timeline(self) -> bool:
        return self.timeline_step in periods.STEPS

    @property
    def timeline_overlapping(self) -> bool:
        return self.do_timeline and periods.overlapping(self.timeline_step, self.timeline_window)

    @property
    def do_vacancy(self) -> bool:
        return bool(self.selected_vacancy_measures)

    @property
    def do_coordination(self) -> bool:
        return self.do_coordination_2d or self.do_coordination_3d

    def graph_arguments(self) -> dict[str, Any]:
        """What every graph of the run is built with, the dates aside: the ``build_graph`` arguments of the
        full-range graph and of each period's (``calibrate`` builds the graph it checks with the same ones)."""
        return {
            "draw_dead_leaves": self.draw_dead_leaves,
            "dead_leaves_color": self.dead_leaves_color,
            "channel_types": self.channel_types,
            "filter_labels": self.filter_labels or None,
            "edge_weight_strategy": self.edge_weight_strategy,
            "include_mentions": self.include_mentions,
            "include_self_references": self.include_self_references,
            "include_lost": self.include_lost,
            "include_private": self.include_private,
            "environment_depth": self.environment_depth,
            "include_near_copies": self.include_near_copies,
            "near_copy_threshold": self.near_copy_threshold,
            "near_copy_min_tokens": self.near_copy_min_tokens,
            "near_copy_shingle_size": self.near_copy_shingle_size,
            "include_image_copies": self.include_image_copies,
            "image_copy_distance": self.image_copy_distance,
        }

    def to_options_dict(self) -> dict[str, Any]:
        """Compatibility shim: ``_run_period_export`` still takes a plain dict."""
        return {
            "graph": self.do_graph,
            "graph_3d": self.do_3dgraph,
            "html": self.do_html,
            "xlsx": self.do_xlsx,
            "gexf": self.do_gexf,
            "graphml": self.do_graphml,
            "csv": self.do_csv,
            "consensus_matrix": self.do_consensus_matrix,
            "structural_similarity": self.do_structural_similarity,
            "behavioural_equivalence": self.do_behavioural_equivalence,
            "seo": self.seo,
            "public_url": self.public_url,
            "vertical_layout": self.vertical_layout,
            "fa2_iterations": self.fa2_iterations,
            "draw_dead_leaves": self.draw_dead_leaves,
            "dead_leaves_color": self.dead_leaves_color,
            "channel_types": ",".join(self.channel_types),
            "edge_weight_strategy": self.edge_weight_strategy,
            "community_palette": self.community_palette,
            "community_palette_reversed": self.community_palette_reversed,
            "include_mentions": self.include_mentions,
            "include_self_references": self.include_self_references,
            "near_copy_edges": self.include_near_copies,
            "near_copy_threshold": self.near_copy_threshold,
            "near_copy_min_tokens": self.near_copy_min_tokens,
            "near_copy_shingle_size": self.near_copy_shingle_size,
            "image_copy_edges": self.include_image_copies,
            "image_copy_distance": self.image_copy_distance,
            "include_lost": self.include_lost,
            "include_private": self.include_private,
            "environment_depth": self.environment_depth,
            "timeline_step": self.timeline_step,
            "timeline_window": self.timeline_window,
            "diffusion_window": self.diffusion_window,
            "leiden_cpm_resolution": self.leiden_cpm_resolution,
            "community_backbone_alpha": self.community_backbone_alpha,
            "calibration": self.calibration_name or None,
            "community_distribution_threshold": self.community_distribution_threshold,
            "vacancy_months_before": self.vacancy_months_before,
            "vacancy_months_after": self.vacancy_months_after,
            "vacancy_max_candidates": self.vacancy_max_candidates,
            "vacancy_lost_channels": self.vacancy_lost_channels,
            "robustness": self.do_robustness,
            "robustness_alpha": self.robustness_alpha,
            "robustness_strategies": ",".join(self.robustness_strategies) if self.robustness_strategies else "",
            "robustness_runs": self.robustness_runs,
            "robustness_null": self.robustness_null,
            "robustness_null_model": self.robustness_null_model,
            "backbone_single_ties": self.backbone_single_ties,
            "robustness_seed": self.robustness_seed,
            "robustness_sample": self.robustness_sample,
            "robustness_alpha_grid": ",".join(str(a) for a in self.robustness_alpha_grid)
            if self.robustness_alpha_grid
            else "",
            "robustness_replay": self.do_robustness_replay,
            "dominance": self.do_dominance,
            "dominance_min_events": self.dominance_min_events,
            "dominance_permutations": self.dominance_permutations,
            "mrqap": self.do_mrqap,
            "mrqap_permutations": self.mrqap_permutations,
            "dyadic_export": self.do_dyadic_export,
            "event_impact": self.do_event_impact,
            "event_window_weeks": self.event_window_weeks,
            "links": self.do_links,
            "colinking_fixed_degrees": self.colinking_fixed_degrees,
            "audience": self.do_audience,
            "activity": self.do_activity,
            "interest_structural": self.do_interest_structural,
            "interest_window_days": self.interest_window_days,
            "interest_include_mentions": self.interest_include_mentions,
            "coordination_2d": self.do_coordination_2d,
            "coordination_3d": self.do_coordination_3d,
            "coordination_window": self.coordination_window,
            "coordination_min_events": self.coordination_min_events,
            "coordination_backbone_alpha": self.coordination_backbone_alpha,
        }


def _plain_options(options: dict[str, Any]) -> dict[str, Any]:
    """The run's options without what cannot be sent to another process (the output streams ``call_command``
    was given): a period export reads the others."""
    import pickle

    plain = {}
    for key, value in options.items():
        try:
            pickle.dumps(value)
        except Exception:  # a stream, a lock: nothing a period reads
            continue
        plain[key] = value
    return plain


def export_period_apart(
    period: "periods.Period", arguments: dict[str, Any], no_color: bool = False, force_color: bool = False
) -> "tuple[dict | None, str]":
    """One timeline period exported in a worker process (``network.workers``): ``(its timeline entry, what
    it wrote to the log)``. The same :meth:`Command._run_period_export` as in a run in one process, on a
    command of its own whose output is kept for the analysis to write in the periods' order."""
    said = io.StringIO()
    command = Command(stdout=said, stderr=said, no_color=no_color, force_color=force_color)
    entry = command._run_period_export(period, **arguments)
    return entry, said.getvalue()


class Command(BaseCommand):
    args = ""
    help = "Build the network graph, compute measures, detect communities, and export output files."

    def add_arguments(self, parser: Any) -> None:
        # Every output toggle uses BooleanOptionalAction (default=None) so the
        # Operations panel's unchecked boxes can emit --no-X and beat a saved-true
        # default. Same shape as the crawl_channels toggles (commit 5737cac).
        parser.add_argument(
            "--graph-2d",
            "--2dgraph",  # backward-compat alias for the original cryptic name
            dest="graph",
            action=argparse.BooleanOptionalAction,
            default=None,
            help="Generate the structural 2D map (graph.html) — the interactive citation graph — including layout computation.",
        )
        parser.add_argument(
            "--graph-3d",
            "--3dgraph",  # backward-compat alias
            dest="graph_3d",
            action=argparse.BooleanOptionalAction,
            default=None,
            help="Also produce the structural 3D map (graph3d.html). Slower on large graphs.",
        )
        parser.add_argument(
            "--html",
            dest="html",
            action=argparse.BooleanOptionalAction,
            default=None,
            help="Generate HTML table output (channel_table.html, network_table.html, community_table.html).",
        )
        parser.add_argument(
            "--xlsx",
            dest="xlsx",
            action=argparse.BooleanOptionalAction,
            default=None,
            help="Also produce Excel spreadsheet output (channel_table.xlsx, network_table.xlsx, community_table.xlsx).",
        )
        parser.add_argument(
            "--gexf",
            dest="gexf",
            action=argparse.BooleanOptionalAction,
            default=None,
            help="Also write network.gexf with all computed measures embedded as node attributes.",
        )
        parser.add_argument(
            "--graphml",
            dest="graphml",
            action=argparse.BooleanOptionalAction,
            default=None,
            help="Also write network.graphml with all computed measures embedded as node attributes.",
        )
        parser.add_argument(
            "--csv",
            dest="csv",
            action=argparse.BooleanOptionalAction,
            default=None,
            help="Also write nodes.csv (one row per channel, the columns of channel_table.xlsx in snake_case) and edges.csv (one row per tie: the two channels' ids and names, the weight and the raw counts behind it).",
        )
        parser.add_argument(
            "--seo",
            action=argparse.BooleanOptionalAction,
            default=None,
            help=(
                "Optimise the export for search engines once it is published: indexable pages with descriptions, "
                "Open Graph tags and a schema.org Dataset description, and a robots.txt that lets crawlers in. "
                "Without it (the default) the export keeps search engines and AI crawlers out: robots meta and "
                "TDM-reservation tags on every page, a robots.txt refusing every crawler, and .htaccess / _headers "
                "files sending the same refusal as HTTP headers. See docs/export-formats.md#publishing-an-export."
            ),
        )
        parser.add_argument(
            "--public-url",
            dest="public_url",
            default=None,
            metavar="URL",
            help=(
                "The address the export will be published at, e.g. https://example.org/report/. With --seo it "
                "adds canonical links and writes sitemap.xml, which need absolute addresses."
            ),
        )
        parser.add_argument(
            "--startdate",
            default=None,
            metavar="YYYY-MM-DD",
            help="Only include messages on or after this date.",
        )
        parser.add_argument(
            "--enddate",
            default=None,
            metavar="YYYY-MM-DD",
            help="Only include messages on or before this date.",
        )
        parser.add_argument(
            "--fa2-iterations",
            dest="fa2_iterations",
            type=str,
            default=None,
            metavar="N|Nx",
            help=(
                "Number of ForceAtlas2 iterations for the 2D and 3D layout. "
                "Either an integer (e.g. 5000) or a multiplier of the number of "
                "channels in the graph (e.g. 7x → 7 × channel count). "
                "Floored at 100 iterations regardless. Default: 7x."
            ),
        )
        parser.add_argument(
            "--vertical-layout",
            dest="vertical_layout",
            action=argparse.BooleanOptionalAction,
            default=None,
            help=(
                "Orient the graph vertically. By default the layout is horizontal. "
                "When the computed aspect ratio does not match the chosen orientation the graph is rotated 90°."
            ),
        )
        parser.add_argument(
            "--layouts-2d",
            "--2dlayouts",  # backward-compat alias
            dest="layouts_2d",
            default=None,
            metavar="LAYOUTS",
            help=(
                "Comma-separated list of 2D layout algorithms to compute. "
                "When omitted, ForceAtlas2 (FA2) is computed as the only layout. "
                "The browser graph viewer offers a dropdown to switch between them at viewing time. "
                "Available: FA2, CIRCULAR, KAMADA_KAWAI, COMMUNITY_SHELL, TSNE, UMAP, HYPERBOLIC, ALL. Requires --graph-2d."
            ),
        )
        parser.add_argument(
            "--layouts-3d",
            "--3dlayouts",  # backward-compat alias
            dest="layouts_3d",
            default=None,
            metavar="LAYOUTS",
            help=(
                "Comma-separated list of 3D layout algorithms to compute. "
                "When omitted, ForceAtlas2 (FA2) is computed as the only layout. "
                "The structural 3D map's viewer offers a dropdown to switch between them at viewing time. "
                "Available: FA2, SPECTRAL, SPRING, KAMADA_KAWAI, TSNE, UMAP, ALL. Requires --graph-3d."
            ),
        )
        parser.add_argument(
            "--measures",
            dest="measures",
            default=None,
            metavar="MEASURES",
            help=(
                "Comma-separated list of centrality measures to compute. "
                "Available: PAGERANK, HITSHUB, HITSAUTH, INDEGCENTRALITY, OUTDEGCENTRALITY, "
                "BURTCONSTRAINT, LOCALCLUSTERING, RECIPROCITY, "
                "INDEPENDENTAMPLIFIERS (independent and effective number of the channels citing it), "
                "HDEGREE (h channels citing it at least h times each), "
                "MODULEROLE (Guimerà-Amaral role; needs a community strategy; emits within-module z "
                "and the participation coefficient plus the categorical role label), "
                "AMPLIFICATION, CONTENTORIGINALITY, VISUALORIGINALITY, DIFFUSIONLAG, "
                "UPTAKELAG (median hours before the other channels forward its posts), ALL. "
                "Default: no measures. "
                "Parameterised measures take keyword arguments in parentheses and may be listed more "
                "than once with different parameters: DIFFUSIONLAG(window=60), UPTAKELAG(window=7), "
                "MODULEROLE(basis=LEIDEN). "
                "A bare DIFFUSIONLAG or UPTAKELAG inherits --diffusion-window as its default; each parameter "
                "combination produces its own parameter-suffixed output column."
            ),
        )
        parser.add_argument(
            "--community-strategies",
            dest="community_strategies",
            default=None,
            metavar="STRATEGIES",
            help=(
                "Comma-separated list of community detection algorithms to apply. "
                "Available: LEIDEN, LEIDEN_DIRECTED, LEIDEN_CPM, LEIDEN_TEMPORAL, LOUVAIN, KCORE, SBM, "
                "SBM_ASSORTATIVE, CONSENSUS, "
                "LABELGROUP<id> (the manual partition induced by partition LabelGroup <id>), ALL. "
                "LEIDEN_CPM takes a keyword resolution and may repeat: bare LEIDEN_CPM uses the network's "
                "weighted edge density as γ (groups denser than the network as a whole); "
                "LEIDEN_CPM(resolution=0.01) sets an explicit γ in --edge-weight-strategy units. "
                "LEIDEN_TEMPORAL(resolution=…, interslice=…) couples the timeline's period slices into one "
                "temporal partition with stable community ids across periods (Mucha et al. 2010; γ omitted = "
                "each period's own density); requires --timeline-step (year, quarter or month) without "
                "--timeline-window and is NOT included in ALL. "
                "SBM (directed degree-corrected stochastic block model) takes mode=FLAT|NESTED, "
                "weights=POISSON|EXPONENTIAL, refine=MCMC; SBM_ASSORTATIVE (Bayesian planted partition, "
                "statistically supported cohesive communities) takes refine=MCMC; both require graph-tool "
                "(conda/apt, not pip). "
                "CONSENSUS(threshold=0.5) is the Lancichinetti-Fortunato consensus of the other selected "
                "algorithmic strategies (KCORE and LEIDEN_TEMPORAL excluded) and needs at least two of them. "
                "LOUVAIN is the classic modularity baseline kept for comparison with older studies; "
                "prefer LEIDEN / LEIDEN_DIRECTED otherwise. "
                "Default: no community detection."
            ),
        )
        parser.add_argument(
            "--network-stat-groups",
            dest="network_stat_groups",
            default=None,
            metavar="GROUPS",
            help=(
                "Comma-separated list of whole-network stat groups to compute (requires --html, --xlsx, or "
                "--consensus-matrix). Available: SIZE, PATHS, COHESION, COMPONENTS, DEGCORRELATION, "
                "CENTRALIZATION, CONTENT, HOMOPHILY (assortativity, inbreeding homophily and citation flows of "
                "every partition label group, tested against label permutations), SIGNIFICANCE (z and p of the "
                "other selected groups' statistics against three random-graph baselines — minutes, not seconds; "
                "never implied by ALL), ALL. "
                "Default: none — pass ALL explicitly."
            ),
        )
        parser.add_argument(
            "--mentions",
            dest="include_mentions",
            action=argparse.BooleanOptionalAction,
            default=None,
            help=(
                "Include mentions (t.me/ links and @handles) as edges alongside forwards "
                "(default: off). Use --no-mentions to force forwards only."
            ),
        )
        parser.add_argument(
            "--self-references",
            dest="include_self_references",
            action=argparse.BooleanOptionalAction,
            default=None,
            help=(
                "Include self-references (a channel forwarding from or mentioning itself) as "
                "self-loop edges in the graph (default: off). "
                "Only mention-based self-references are affected by --no-mentions."
            ),
        )
        parser.add_argument(
            "--edge-weight-strategy",
            dest="edge_weight_strategy",
            default=None,
            choices=sorted(VALID_EDGE_WEIGHT_STRATEGIES),
            metavar="STRATEGY",
            help=(
                "How edge weights are computed from forward and citation counts. "
                "NONE = all edges equal weight; TOTAL = raw count; "
                "PARTIAL_MESSAGES = count / total messages; "
                "PARTIAL_REFERENCES = count / forwarded-or-citing messages. "
                "Defaults to the [edges].weight_strategy entry in "
                "configuration/.operations-structural, else PARTIAL_REFERENCES."
            ),
        )
        parser.add_argument(
            "--near-copy-edges",
            dest="near_copy_edges",
            action=argparse.BooleanOptionalAction,
            default=None,
            help=(
                "Also read near-copies as citations (default: off): an original post whose text is "
                "near-identical to an earlier original post of another channel — Jaccard resemblance of "
                "word shingles at or above --near-copy-threshold (Broder 1997) — counts as a forward of "
                "the earliest publication: an edge copier → origin, one citation event per re-post, also "
                "counted by AMPLIFICATION, CONTENTORIGINALITY and DIFFUSIONLAG. Forwarded messages are never "
                "copies; a copy of the channel's own earlier post follows --self-references. The detected "
                "links are written to data/near_copies.csv."
            ),
        )
        parser.add_argument(
            "--near-copy-threshold",
            dest="near_copy_threshold",
            type=float,
            default=None,
            metavar="JACCARD",
            help=(
                "Minimum Jaccard resemblance of two posts' word-shingle sets for the later one to count as a "
                "near-copy (0 < value ≤ 1; 1 = verbatim). Defaults to [edges].near_copy_threshold in "
                f"configuration/.operations-structural, else {NEAR_COPY_THRESHOLD}."
            ),
        )
        parser.add_argument(
            "--near-copy-min-tokens",
            dest="near_copy_min_tokens",
            type=int,
            default=None,
            metavar="N",
            help=(
                "Posts with fewer normalised word tokens (links, handles and punctuation removed) are ignored "
                f"by the near-copy search. Defaults to [edges].near_copy_min_tokens, else {NEAR_COPY_MIN_TOKENS}."
            ),
        )
        parser.add_argument(
            "--near-copy-shingle-size",
            dest="near_copy_shingle_size",
            type=int,
            default=None,
            metavar="W",
            help=(
                "Word-shingle length the near-copy resemblance is computed over. Defaults to "
                f"[edges].near_copy_shingle_size, else {NEAR_COPY_SHINGLE_SIZE}."
            ),
        )
        parser.add_argument(
            "--image-copy-edges",
            dest="image_copy_edges",
            action=argparse.BooleanOptionalAction,
            default=None,
            help=(
                "Also read image copies as citations (default: off): a picture post without a forward header "
                "showing an image of an earlier in-scope post — the same Telegram photo, or a perceptual hash "
                "within --image-copy-distance bits (run hash_media first) — counts as a citation of the "
                "earliest one: an edge copier → origin, one citation event per post (an album counts once), "
                "also counted by AMPLIFICATION, CONTENTORIGINALITY and DIFFUSIONLAG. Images on at least a fifth "
                "of a channel's posts (logos, banners) are ignored for it; a copy of the channel's own post "
                "follows --self-references. The links are written to data/image_copies.csv."
            ),
        )
        parser.add_argument(
            "--image-copy-distance",
            dest="image_copy_distance",
            type=int,
            default=None,
            metavar="BITS",
            help=(
                "Largest pHash Hamming distance at which two images count as the same (even numbers 0–62; 0 = same "
                "Telegram photo or identical hash). Defaults to [edges].image_copy_distance in "
                f"configuration/.operations-structural, else {IMAGE_COPY_DISTANCE_DEFAULT}."
            ),
        )
        parser.add_argument(
            "--diffusion-window",
            dest="diffusion_window",
            type=int,
            default=None,
            metavar="DAYS",
            help=(
                "Reaction window in days for the DIFFUSIONLAG and UPTAKELAG measures: only forwards within this "
                "many days of the original post are included. Use 0 to disable the window. Default: 30."
            ),
        )
        parser.add_argument(
            "--draw-dead-leaves",
            dest="draw_dead_leaves",
            action=argparse.BooleanOptionalAction,
            default=None,
            help=(
                "Include dead leaves in the graph: out-of-target channels that an in-target channel has "
                "forwarded from or mentioned (t.me/ link or @handle)."
            ),
        )
        parser.add_argument(
            "--dead-leaves-color",
            dest="dead_leaves_color",
            type=str,
            default=None,
            metavar="#RRGGBB",
            help=(
                "Override the hex colour applied to dead-leaf nodes (out-of-target channels forwarded "
                "from or mentioned by in-target ones). Only effective when --draw-dead-leaves is set. "
                "Falls back to the dead_leaves_color entry in configuration/.operations-structural."
            ),
        )
        parser.add_argument(
            "--community-palette",
            dest="community_palette",
            type=str,
            default=None,
            metavar="NAME",
            help=(
                "pypalettes palette name used to colour communities for every algorithmic "
                "(non-LABELGROUP) strategy. Falls back to the community_palette entry in "
                "configuration/.operations-structural. Default: vaporwave."
            ),
        )
        parser.add_argument(
            "--community-palette-reversed",
            dest="community_palette_reversed",
            action=argparse.BooleanOptionalAction,
            default=None,
            help=(
                "Reverse the palette colour order so community #1 (the largest) receives the last "
                "colour. Default: on (matches the historical vaporwave-reversed look). Pair with "
                "--no-community-palette-reversed to apply the palette in its canonical order."
            ),
        )
        parser.add_argument(
            "--leiden-cpm-resolution",
            dest="leiden_cpm_resolution",
            type=float,
            default=None,
            metavar="γ",
            help=(
                "Explicit CPM resolution γ for a bare LEIDEN_CPM token. Communities form when their "
                "internal edge density exceeds γ; higher = more, smaller communities. An explicit γ is an "
                "absolute density in --edge-weight-strategy units (raw tie weights). Default: unset — a "
                "bare LEIDEN_CPM uses the network's own weighted edge density, so communities are groups "
                "denser than the network as a whole (Reichardt & Bornholdt 2006). Override per instance "
                "with LEIDEN_CPM(resolution=…) and list it more than once for a multi-resolution scan."
            ),
        )
        # Deprecated: the two fixed CPM presets collapsed into one parameterised LEIDEN_CPM. These
        # aliases still seed the bare-token default (coarse preferred) for one release; prefer
        # --leiden-cpm-resolution or per-instance LEIDEN_CPM(resolution=…).
        parser.add_argument(
            "--leiden-coarse-resolution",
            dest="leiden_coarse_resolution",
            type=float,
            default=None,
            help=argparse.SUPPRESS,
        )
        parser.add_argument(
            "--leiden-fine-resolution", dest="leiden_fine_resolution", type=float, default=None, help=argparse.SUPPRESS
        )
        parser.add_argument(
            "--community-backbone-alpha",
            dest="community_backbone_alpha",
            type=float,
            default=None,
            metavar="α",
            help=(
                "Run the algorithmic community detections on the disparity-filter backbone "
                "(Serrano, Boguñá & Vespignani 2009) of the citation graph instead of the full graph: "
                "only edges carrying significantly more of a channel's citation weight than a uniform "
                "spread would predict (significance < α) are kept for detection. Values in (0, 1) filter "
                "(0.05 is the literature convention); 0 disables (default). Every other output — measures, "
                "layout, tables, exports — stays on the full graph; label-group partitions are unaffected. "
                "Reported modularity for the detected partitions is computed on the backbone they were "
                "optimised on."
            ),
        )
        parser.add_argument(
            "--consensus-matrix",
            dest="consensus_matrix",
            action=argparse.BooleanOptionalAction,
            default=None,
            help=(
                "Generate a consensus matrix page (consensus_matrix.html) showing how consistently "
                "each channel pair is co-clustered across the strategies that detect cohesive communities "
                "(label groups, K-core, the SBM, Leiden temporal and the consensus itself are left out). "
                "It needs at least two of them."
            ),
        )
        parser.add_argument(
            "--structural-similarity",
            dest="structural_similarity",
            action=argparse.BooleanOptionalAction,
            default=None,
            help=(
                "Generate a structural equivalence matrix page (structural_equivalence.html) showing "
                "pairwise cosine similarity of each channel's weighted in+out tie profile "
                "(Lorrain & White 1971): high = cite, and are cited by, the same channels."
            ),
        )
        parser.add_argument(
            "--dominance",
            dest="dominance",
            action=argparse.BooleanOptionalAction,
            default=None,
            help=(
                "Run the dominance analysis (data/dominance.json; dominance.html with --html, .xlsx with --xlsx, "
                ".csv with --csv): who dominates whom when a forward is an endorsement. Ranks channels by "
                "SpringRank, with David's score beside it, types them dominant / dependent / broker / peripheral, "
                "lists every connected pair with each side's content and reach dependence (Emerson's "
                "power-dependence) and a hypergeometric validation of each link, and tests the whole network for a "
                "hierarchy (SpringRank energy, "
                "triangle transitivity, rank consistency). Adds a SpringRank column to the channel table and map."
            ),
        )
        parser.add_argument(
            "--dominance-permutations",
            dest="dominance_permutations",
            type=int,
            default=None,
            metavar="N",
            help=(
                "Dominance: number of orientation-shuffled null networks behind the SpringRank, triangle-transitivity "
                "and rank-consistency p-values (0 skips the tests; cost grows with the square of the ranked channels). "
                "Default: 200."
            ),
        )
        parser.add_argument(
            "--dominance-min-events",
            dest="dominance_min_events",
            type=int,
            default=None,
            metavar="N",
            help=(
                "Dominance: a directed link needs at least N citation events to be statistically tested, a "
                "satellite tie to count and a channel's own dependence to be assessed (links below the floor "
                "are listed with no p/q and can never be validated). Default: 3."
            ),
        )
        parser.add_argument(
            "--mrqap",
            dest="mrqap",
            action=argparse.BooleanOptionalAction,
            default=None,
            help=(
                "Fit the dyadic regression of citation ties (data/mrqap.json; a section of the network table with "
                "--html, an MRQAP sheet with --xlsx): does channel i cite channel j (and how often) given the same "
                "label in each partition label group, the reverse tie, and both sides' activity and audience. "
                "p-values by MRQAP with double semi-partialling (Dekker, Krackhardt & Snijders 2007). "
                "See docs/dyadic-models.md."
            ),
        )
        parser.add_argument(
            "--jobs",
            dest="jobs",
            type=int,
            default=None,
            metavar="N",
            help=(
                "Worker processes the run's independent computations are handed to: the community detections, "
                "the layouts, the random networks of the label flows, the attack curves of the robustness "
                "analysis, the timeline's periods. The results do not depend on it; each worker takes memory. "
                "1 = everything in one process. Default: half the processors, eight at most."
            ),
        )
        parser.add_argument(
            "--mrqap-permutations",
            dest="mrqap_permutations",
            type=int,
            default=None,
            metavar="N",
            help=(
                "MRQAP: channel relabellings per predictor behind each p-value (the smallest p is 1/(N+1); "
                f"0 = coefficients only). Default: {mrqap.MRQAP_PERMUTATIONS_DEFAULT}."
            ),
        )
        parser.add_argument(
            "--dyadic-export",
            dest="dyadic_export",
            action=argparse.BooleanOptionalAction,
            default=None,
            help=(
                "Write dyads/ — the citation network as data for network-modelling tools: actors.csv, edgelist.csv, "
                "a timestamped events.csv for relational event models, dyads.csv (with --mrqap) and, with "
                "--timeline-step, one adjacency matrix per period for stochastic actor-oriented models (not with "
                "--timeline-window: overlapping windows are not panel waves). "
                "See docs/dyadic-models.md."
            ),
        )
        parser.add_argument(
            "--behavioural-equivalence",
            dest="behavioural_equivalence",
            action=argparse.BooleanOptionalAction,
            default=None,
            help=(
                "Generate a behavioural equivalence matrix page (behavioural_equivalence.html) showing "
                "pairwise Gower similarity of channels' behavioural-measure profiles (amplification, "
                "content and visual originality, diffusion lag, followers, message count); "
                "a share compared as it is, any other measure by rank, on the measures both channels have. "
                "Needs at least one of AMPLIFICATION, CONTENTORIGINALITY, VISUALORIGINALITY, DIFFUSIONLAG in "
                "--measures."
            ),
        )
        parser.add_argument(
            "--community-distribution-threshold",
            dest="community_distribution_threshold",
            type=int,
            default=None,
            metavar="N",
            help=(
                "Minimum percentage (0–100) a community must reach in at least one organisation row "
                "to be shown in the Organisation × Community distribution cross-tab. "
                "Columns below this threshold in every row are hidden. "
                "Default: 0 (show all)."
            ),
        )
        parser.add_argument(
            "--channel-types",
            dest="channel_types",
            default=None,
            metavar="TYPES",
            help=(
                "Comma-separated list of Telegram entity types to include in the graph. "
                "Available: CHANNEL (broadcast channels), GROUP (supergroups/gigagroups), "
                "USER (user accounts and bots). Defaults to the DEFAULT_CHANNEL_TYPES setting "
                "([scope].channel_types in configuration/.operations-crawl)."
            ),
        )
        parser.add_argument(
            "--filter-labels",
            dest="filter_labels",
            default=None,
            metavar="IDS",
            help=(
                "Comma-separated ids of container-group labels (Manage → Labels; e.g. a continent). "
                "When provided, the whole analysis is limited to the channels holding a label assigned "
                "under at least one of them. Leave unset to include all in-target channels."
            ),
        )
        parser.add_argument(
            "--include-lost",
            dest="include_lost",
            action=argparse.BooleanOptionalAction,
            default=None,
            help="Include channels marked as lost in the graph (excluded by default).",
        )
        parser.add_argument(
            "--include-private",
            dest="include_private",
            action=argparse.BooleanOptionalAction,
            default=None,
            help="Include channels marked as private in the graph (excluded by default).",
        )
        parser.add_argument(
            "--environment-depth",
            dest="environment_depth",
            type=int,
            default=None,
            metavar="N",
            help=(
                "Also include the environment: the out-of-target channels that crawl_channels --environment "
                "reached within N citation hops of the monitored ones. They take part in full — their stored "
                "messages build edges and feed every message-based measure, community detection and the "
                "coordination maps — and every exported node carries an 'environment_depth' (0 in target, "
                "k for an environment channel k hops out, 1 for a dead leaf) that the map can colour by. "
                "With it the export ranks the environment channels as candidates for the target (data/boundary.json; "
                "boundary.html with --html, boundary.xlsx with --xlsx, boundary.csv with --csv; docs/boundary.md), "
                "and --event-impact takes them as the comparison series of the events without a scope. "
                "0 or unset = in-target channels only (the default)."
            ),
        )
        parser.add_argument(
            "--timeline-step",
            dest="timeline_step",
            default=None,
            choices=["none", *periods.STEPS],
            help=(
                "Repeat the export for each calendar year, quarter or month found in the data: one data_<period>/ "
                "directory per period (data_2024/, data_2024Q1/, data_2024-03/) next to the full-range export, "
                "and a period switcher on every map and table. 'none' disables this (default)."
            ),
        )
        parser.add_argument(
            "--timeline-window",
            dest="timeline_window",
            type=int,
            default=None,
            metavar="MONTHS",
            help=(
                "Turn the timeline into sliding windows: each period covers the trailing MONTHS months ending with "
                "its step (e.g. --timeline-step quarter --timeline-window 12 = a 12-month snapshot every quarter). "
                "A multiple of the step, larger than it. Overlapping snapshots rule out LEIDEN_TEMPORAL, the ban "
                "replay and the dyadic export's waves, which need disjoint periods. Default: none (tumbling)."
            ),
        )
        # ── Vacancy analysis ──────────────────────────────────────────────────
        parser.add_argument(
            "--vacancy-measures",
            dest="vacancy_measures",
            default=None,
            metavar="MEASURES",
            help=(
                "Comma-separated list of vacancy succession algorithms to compute. "
                "Available: AMPLIFIER_JACCARD, NEW_ADOPTERS, STRUCTURAL_EQUIV, BROKERAGE, ORIGIN_OVERLAP, "
                "STYLE (writing style of the candidate's own posts vs the vacancy's), TEMPORAL, ALL. "
                "When at least one is selected, data/vacancy_analysis.json and "
                "vacancy_analysis.html are written for every vacancy in the database (Manage → Vacancies; "
                "with --vacancy-lost-channels, every lost channel too) with enough data. "
                "Default: none (vacancy analysis disabled)."
            ),
        )
        parser.add_argument(
            "--vacancy-months-before",
            dest="vacancy_months_before",
            type=int,
            default=None,
            metavar="N",
            help="Look-back window (months) before each vacancy's death date. Default: 12.",
        )
        parser.add_argument(
            "--vacancy-months-after",
            dest="vacancy_months_after",
            type=int,
            default=None,
            metavar="N",
            help="Forward window (months) after each vacancy's death date. Default: 24.",
        )
        parser.add_argument(
            "--vacancy-max-candidates",
            dest="vacancy_max_candidates",
            type=int,
            default=None,
            metavar="N",
            help=(
                "Maximum replacement candidates scored and shown per vacancy (the q-values are adjusted over "
                "every channel that could have been a candidate, whatever the cap). "
                "Default: [vacancy].max_candidates in .operations-structural (30), the cap the "
                "channel page's Vacancy Analysis card also uses."
            ),
        )
        parser.add_argument(
            "--vacancy-lost-channels",
            dest="vacancy_lost_channels",
            action=argparse.BooleanOptionalAction,
            default=None,
            help=(
                "Analyse every lost channel as a vacancy too, besides those recorded in Manage → Vacancies, "
                "closed the day after its last stored message. Only vacancies with enough data are analysed "
                f"({vacancy_analysis.MIN_ORPHANED_AMPLIFIERS} orphaned amplifiers, the data reaching "
                f"{vacancy_analysis.MIN_MONTHS_OBSERVED} months past the closure); the rest are listed with the "
                "reason. Needs --vacancy-measures. Default: off."
            ),
        )
        # ── Robustness analysis ───────────────────────────────────────────────
        parser.add_argument(
            "--robustness",
            dest="robustness",
            action=argparse.BooleanOptionalAction,
            default=None,
            help=(
                "Enable the robustness analysis: residual-size R-index per attack strategy on "
                "the (optionally disparity-filtered) backbone, with z-score against a "
                "weight-rewiring null model and intra/inter community edge-survival curves. "
                "Writes data/robustness.json and (with --html) robustness_table.html. "
                "Passing --robustness-strategies implies this flag; "
                "use --no-robustness to disable explicitly (wins over the config file and the implication)."
            ),
        )
        parser.add_argument(
            "--robustness-alpha",
            dest="robustness_alpha",
            type=float,
            default=None,
            metavar="α",
            help=(
                "Disparity-filter threshold (Serrano et al. 2009) applied before the attacks. "
                "Values in (0, 1) keep statistically significant edges; 0 disables the filter "
                "and uses the full graph. Default: 0.05."
            ),
        )
        parser.add_argument(
            "--robustness-runs",
            dest="robustness_runs",
            type=int,
            default=None,
            metavar="N",
            help="Number of independent random-failure runs averaged for the 'random' strategy. Default: 100.",
        )
        parser.add_argument(
            "--robustness-null",
            dest="robustness_null",
            type=int,
            default=None,
            metavar="K",
            help=(
                "Number of weight-rewiring null-model simulations per strategy. "
                "0 disables the null model (no z-scores or empirical p-values computed). "
                "The smallest reportable two-sided p is 2/(K+1): it reaches 0.05 at 39, and a q-value over "
                "the grid of cells needs several hundred. Default: 20."
            ),
        )
        parser.add_argument(
            "--robustness-strategies",
            dest="robustness_strategies",
            default=None,
            metavar="STRATEGIES",
            help=(
                "Comma-separated list of attack strategies to run. Any of: "
                "random, in_strength, out_strength, pagerank, betweenness, subscribers, "
                "collective_influence, and the dynamic variants in_strength_dyn, out_strength_dyn, "
                "pagerank_dyn, betweenness_dyn, collective_influence_dyn, fragmentation_dyn. "
                "Use ALL for every strategy. "
                "Default: random,in_strength,out_strength,pagerank,betweenness. "
                "At least one strategy must be selected."
            ),
        )
        parser.add_argument(
            "--robustness-seed",
            dest="robustness_seed",
            type=int,
            default=None,
            metavar="N",
            help="Seed driving every stochastic component of the robustness analysis. Default: 42.",
        )
        parser.add_argument(
            "--robustness-sample",
            dest="robustness_sample",
            type=int,
            default=None,
            metavar="N",
            help=("Source-sample size for the R_reach metric on graphs larger than this many nodes. Default: 500."),
        )
        parser.add_argument(
            "--backbone-single-ties",
            dest="backbone_single_ties",
            choices=list(robustness.SINGLE_TIES_RULES),
            default=None,
            help=(
                "What the disparity-filter backbone (--robustness-alpha, --community-backbone-alpha, "
                "--coordination-backbone-alpha) does with a tie one of whose ends has no other tie in that "
                "direction — a channel that cites, or is cited by, one channel only, or one with a single "
                "coordination tie —, where the test has nothing to compare it with. 'keep' (default) keeps it "
                "whatever the other end says, so no channel is cut off; 'test' keeps it only if it passes the "
                "test at its other end, the rule of Serrano, Boguñá & Vespignani (2009), which gives a smaller "
                "backbone (much smaller on a sparse network). Default: [computation].backbone_single_ties."
            ),
        )
        parser.add_argument(
            "--robustness-null-model",
            dest="robustness_null_model",
            choices=["configuration", "reciprocal"],
            default=None,
            help=(
                "Which null model the z-score/empirical-p compare against. "
                "'configuration' (default) preserves every channel's in/out degree and its own tie "
                "weights (in-strengths are not held); "
                "'reciprocal' additionally preserves each node's reciprocated degree and the "
                "network's global reciprocity (Squartini & Garlaschelli 2011) — pick it when "
                "mutual citation is itself the structure under test."
            ),
        )
        parser.add_argument(
            "--robustness-alpha-grid",
            dest="robustness_alpha_grid",
            default=None,
            metavar="α,α,…",
            help=(
                "Comma-separated disparity-filter α values for a backbone-sensitivity sweep: "
                "R per strategy and metric is recomputed at each α (0 = full graph), so a "
                "reviewer can see whether the R ranking is a backbone artefact. No null / "
                "efficiency / modular pass is run for the sweep. Empty (default) skips it."
            ),
        )
        parser.add_argument(
            "--robustness-replay",
            dest="robustness_replay",
            action=argparse.BooleanOptionalAction,
            default=None,
            help=(
                "Historical ban-replay validation: for each timeline period with recorded channel closures "
                "(Manage → Vacancies), remove them from the previous period's graph and compare the "
                "predicted residual against the equal-q random baseline and the observed next-period "
                "structure. Requires --timeline-step without --timeline-window. Writes a 'ban_replay' block into "
                "data/robustness.json."
            ),
        )
        # ── Event impact (interrupted time series around recorded events) ─────
        parser.add_argument(
            "--event-impact",
            dest="event_impact",
            action=argparse.BooleanOptionalAction,
            default=None,
            help=(
                "Test each recorded event (Manage → Events) for a change in the network's weekly activity: "
                "segmented regression of level and slope at the event's week (a comparative design, affected "
                "labels against the other in-target channels, when the event is scoped to labels; with "
                "--environment-depth, a second test of every other event against the environment's series), "
                "Newey–West standard errors and an in-time placebo p-value. Writes data/event_impact.json; "
                "event_impact.html with --html, "
                "event_impact.xlsx with --xlsx, event_impact.csv with --csv. See docs/event-impact.md."
            ),
        )
        parser.add_argument(
            "--event-window-weeks",
            dest="event_window_weeks",
            type=int,
            default=None,
            metavar="N",
            help=(
                "Event impact: weeks on each side of the event's week the model is fitted on. "
                f"Default: {event_impact.EVENT_WINDOW_WEEKS_DEFAULT}."
            ),
        )
        parser.add_argument(
            "--links",
            dest="links",
            action=argparse.BooleanOptionalAction,
            default=None,
            help=(
                "Outbound-link layer: the web sites the observed channels link to (text URLs, hidden links, "
                "buttons, previews; t.me excluded), grouped by the domain categories of Manage → Domains — "
                "per-channel link measures (links per post, platform diversity, monetisation / mainstream / "
                "alternative shares), a sites table, a label × category matrix and statistically validated "
                "co-linking pairs. Writes data/links.json; links.html with --html, links.xlsx with --xlsx, "
                "links_channel_sites.csv with --csv. See docs/outbound-links.md."
            ),
        )
        parser.add_argument(
            "--colinking-fixed-degrees",
            dest="colinking_fixed_degrees",
            action=argparse.BooleanOptionalAction,
            default=None,
            help=(
                "With --links: test the co-linking pairs a second time, against random channel × site graphs in "
                "which every channel links to exactly as many sites as it does and every site is linked by exactly "
                "as many channels (the test of every export keeps these numbers on average, and is the stricter "
                f"of the two). The graphs are drawn, up to {link_layer.COLINK_FIXED_MAX_GRAPHS:,} of them for the "
                "whole network and again for each timeline period: minutes of processor on a few hundred linking "
                "channels. Adds its expected shared sites, p, q and verdict beside the others. Off by default. See "
                "docs/outbound-links.md."
            ),
        )
        parser.add_argument(
            "--audience",
            dest="audience",
            action=argparse.BooleanOptionalAction,
            default=None,
            help=(
                "The Audience page's sections — participation inequality, breadth, audience overlap, retention, "
                "channels as commenters — over the commenters of the export's observed in-target channels, posts "
                "inside --startdate/--enddate. On by default; --no-audience skips it. Writes data/audience.json; "
                "audience.html with --html, audience.xlsx with --xlsx, audience_<section>.csv with --csv. Needs "
                "replies stored by crawl_channels --fetch-replies. See docs/audience.md."
            ),
        )
        parser.add_argument(
            "--activity",
            dest="activity",
            action=argparse.BooleanOptionalAction,
            default=None,
            help=(
                "The home page's month-by-month charts and totals — messages, active channels, forwards, views, "
                "views per post, reactions — over the export's observed in-target channels and its dates, for the "
                "whole network and by the labels of each partition label group. On by default; --no-activity "
                "skips it. Writes data/activity.json; activity.html with --html, activity.xlsx with --xlsx, "
                "activity_monthly.csv, activity_reactions.csv and activity_totals.csv with --csv. See "
                "docs/activity.md."
            ),
        )
        # ── Interest structural analysis (per-message C + D) ─────────────────
        parser.add_argument(
            "--interest-structural",
            dest="interest_structural",
            action=argparse.BooleanOptionalAction,
            default=None,
            help=(
                "Compute per-message cross-community reach (Goel et al. 2016 adapted to "
                "Telegram's depth-1 forwarding) and authority-weighted reach (Pulpit's own: the forwarders "
                "of a post, each counted by its authority). "
                "Writes data/interesting_messages.json. Requires at least one community "
                "strategy and ideally PAGERANK in --measures (falls back to HITSAUTH then "
                "in-degree)."
            ),
        )
        parser.add_argument(
            "--interest-window-days",
            dest="interest_window_days",
            type=int,
            default=None,
            metavar="DAYS",
            help=(
                "Reaction window in days for the structural interest scoring: only forwards "
                "within this many days of the origin post count toward C and D. Use 0 to "
                "disable the window. Default: 30 (matches --diffusion-window)."
            ),
        )
        parser.add_argument(
            "--interest-include-mentions",
            dest="interest_include_mentions",
            action=argparse.BooleanOptionalAction,
            default=None,
            help=(
                "Accept the flag for forward compatibility. Currently a no-op: Telegram's "
                "Message.references are message→channel, not message→message, so a faithful "
                "implementation needs separate design. A warning is logged when set."
            ),
        )
        # ── Coordination analysis (temporal co-forwarding) ────────────────────
        parser.add_argument(
            "--coordination-2d",
            dest="coordination_2d",
            action=argparse.BooleanOptionalAction,
            default=None,
            help=(
                "Build the temporal co-forwarding coordination layer and its 2D map "
                "(coordination.html): channels are tied when they repeatedly forward the same "
                "origin message within --coordination-window seconds, keeping pairs with at "
                "least --coordination-min-events shared origins. Writes data_coordination/ "
                "with its own force-directed layout and the list of the ties (ties.csv). The "
                "coordination counterpart of --graph-2d."
            ),
        )
        parser.add_argument(
            "--coordination-3d",
            dest="coordination_3d",
            action=argparse.BooleanOptionalAction,
            default=None,
            help=(
                "Also (or only) produce the 3D coordination map (coordination3d.html) with its "
                "own 3D force-directed layout. The coordination counterpart of --graph-3d."
            ),
        )
        parser.add_argument(
            "--coordination-window",
            dest="coordination_window",
            type=int,
            default=None,
            metavar="SECONDS",
            help=(
                "Co-forwarding window in seconds: two forwards of the same origin message count as "
                "one coordinated event when they land within this many seconds of each other. "
                "Lower is stricter (automation-scale synchrony); higher also catches slower, "
                "human-paced pushes. Default: 300."
            ),
        )
        parser.add_argument(
            "--coordination-min-events",
            dest="coordination_min_events",
            type=int,
            default=None,
            metavar="N",
            help=(
                "Minimum number of distinct origin messages a channel pair must have co-forwarded "
                "inside the window before its coordination tie is kept. A convention, like the window: "
                "data_coordination/ties.csv gives, for each tie, the in-step origins chance alone "
                "would give it. Default: 3."
            ),
        )
        parser.add_argument(
            "--coordination-backbone-alpha",
            dest="coordination_backbone_alpha",
            type=float,
            default=None,
            metavar="ALPHA",
            help=(
                "Keep, of the coordination ties that met the two thresholds, those of their "
                "disparity-filter backbone at this α (Serrano et al. 2009): a tie stays when it carries "
                "more of the in-step origins of either of its channels than an even spread over that "
                "channel's ties would give. 0 = off; 0.05 is the usual choice when filtering. A channel "
                "with one tie follows --backbone-single-ties. Default: 0."
            ),
        )
        parser.add_argument(
            "--calibration",
            dest="calibration",
            default=None,
            metavar="NAME",
            help=(
                "Run with the values of a saved calibration (Manage → Calibration) in place of Pulpit's own, for the "
                "parameters a calibration checks: the swap attempts of the random networks, the weight classes of "
                "mutual ties, the seeded fits of Leiden and Louvain, the reference graphs of the label flows, the days "
                "after which a post's counts have settled. "
                "PARAMETERS.md and summary.json record it. Without it, Pulpit's own values. See docs/calibration.md."
            ),
        )
        parser.add_argument(
            "--confirm-calibration",
            dest="confirm_calibration",
            action="store_true",
            help=(
                "Run with the calibration although it was saved for another timeline (--timeline-step / "
                "--timeline-window): its values were not checked on this run's networks. Without it such a run stops."
            ),
        )
        parser.add_argument(
            "--name",
            dest="name",
            default="",
            help=(
                "Name for this export. Output is written to exports/<name>/. "
                "If omitted, a YYYYMMDD-HHMMSS timestamp is used. "
                "Name is slug-sanitized (alphanumeric, hyphens, underscores)."
            ),
        )

    @staticmethod
    def _robustness_partitions(
        communities_strategy: "list[community.StrategyInstance]",
        strategy_results: dict[str, tuple],
        detected_on: nx.DiGraph,
    ) -> dict:
        """The partitions the robustness analysis reads. Only those with more than one community: a trivial
        partition would make every edge intra and produce a flat modular curve. The group a detector puts its
        channels without a tie in (``community.residual_group``, on ``detected_on``, the graph the detection
        ran on) is left out of each: it is no community, so it is no block of a ban wave — removing it takes
        nothing from the network but its own channels — and a tie between two of its members, which the
        robustness backbone can hold when the detection ran on another, is not a tie inside a community."""
        partitions: dict = {}
        for inst in communities_strategy:
            cmap = strategy_results[inst.key][0]
            residual, _size = community.residual_group(detected_on, cmap, inst.name)
            if residual is not None:
                cmap = {node_id: group for node_id, group in cmap.items() if group != residual}
            if len(set(cmap.values())) > 1:
                partitions[inst.key] = cmap
        return partitions

    @staticmethod
    def _robustness_config(opts: ResolvedOptions) -> "robustness.RobustnessConfig":
        return robustness.RobustnessConfig(
            alpha=opts.robustness_alpha,
            strategies=list(opts.robustness_strategies) if opts.robustness_strategies else None,
            n_random_runs=opts.robustness_runs,
            n_null=opts.robustness_null,
            null_model=opts.robustness_null_model,
            seed=opts.robustness_seed,
            reach_sample=opts.robustness_sample,
            alpha_grid=list(opts.robustness_alpha_grid) or None,
            single_ties=opts.backbone_single_ties,
        )

    @staticmethod
    def _resolve_jobs(raw: "int | None") -> int:
        """``--jobs``: the number given, else the panel's default (``[computation].jobs``), where 0 stands for
        :func:`network.workers.default_jobs`."""
        jobs = raw if raw is not None else getattr(settings, "SA_JOBS", 1)
        try:
            jobs = int(jobs)
        except (TypeError, ValueError) as e:
            raise CommandError("--jobs takes a whole number from 1 up.") from e
        if raw is not None and jobs < 1:
            raise CommandError("--jobs takes a whole number from 1 up.")
        return jobs if jobs >= 1 else workers.default_jobs()

    @staticmethod
    def _resolve_calibration(raw: "str | None") -> "tuple[Calibration | None, dict[str, int]]":
        """``--calibration``: the saved calibration and its checked values; ``(None, {})`` without one."""
        name = (raw or "").strip()
        if not name:
            return None, {}
        try:
            saved = Calibration.objects.get(name=name)
        except Calibration.DoesNotExist:
            known = ", ".join(f"'{other}'" for other in Calibration.objects.values_list("name", flat=True)) or "none"
            raise CommandError(
                f"--calibration: there is no saved calibration named '{name}' (saved: {known}). "
                "Save one in Manage → Calibration."
            ) from None
        try:
            return saved, calibration.clean_values(saved.values)
        except ValueError as exc:
            raise CommandError(f"--calibration '{name}': {exc}") from exc

    def _resolve_environment_depth(self, raw: "int | None") -> "int | None":
        """Normalise --environment-depth: ``None``/``0`` = off; deeper than anything registered is clamped with a warning."""
        if not raw:
            return None
        if raw < 0:
            raise CommandError("--environment-depth must be zero (off) or a positive number of citation hops.")
        deepest = Channel.objects.aggregate(deepest=Max("environment_depth"))["deepest"] or 0
        if deepest == 0:
            self.stdout.write(
                self.style.WARNING(
                    "--environment-depth: no channel carries an environment depth yet "
                    "(run crawl_channels --environment first); the option has no effect."
                )
            )
            return None
        if raw > deepest:
            self.stdout.write(
                self.style.WARNING(
                    f"--environment-depth {raw}: the deepest registered environment channel is {deepest} "
                    f"hop(s) out; using {deepest}."
                )
            )
            return deepest
        return raw

    @staticmethod
    def _resolve_near_copy_params(options: dict) -> tuple[float, int, int]:
        """Resolve and validate ``--near-copy-threshold`` / ``-min-tokens`` / ``-shingle-size``
        (CLI value, else the ``[edges]`` config entry, else the module default)."""

        def _pick(key: str, setting: str, fallback: Any) -> Any:
            value = options.get(key)
            if value is None:
                value = getattr(settings, setting, None)
            return fallback if value is None or value == "" else value

        try:
            threshold = float(_pick("near_copy_threshold", "SA_NEAR_COPY_THRESHOLD", NEAR_COPY_THRESHOLD))
            min_tokens = int(_pick("near_copy_min_tokens", "SA_NEAR_COPY_MIN_TOKENS", NEAR_COPY_MIN_TOKENS))
            shingle_size = int(_pick("near_copy_shingle_size", "SA_NEAR_COPY_SHINGLE_SIZE", NEAR_COPY_SHINGLE_SIZE))
        except (TypeError, ValueError) as exc:
            raise CommandError(f"Invalid near-copy parameter: {exc}") from exc
        if not 0 < threshold <= 1:
            raise CommandError(f"--near-copy-threshold must be in (0, 1], got {threshold}.")
        if shingle_size < 1:
            raise CommandError(f"--near-copy-shingle-size must be at least 1, got {shingle_size}.")
        if min_tokens < shingle_size:
            raise CommandError(
                f"--near-copy-min-tokens ({min_tokens}) must be at least the shingle size ({shingle_size})."
            )
        return threshold, min_tokens, shingle_size

    @staticmethod
    def _resolve_image_copy_distance(options: dict) -> int:
        """``--image-copy-distance`` (CLI value, else ``[edges].image_copy_distance``, else the module
        default), validated to 0–64 bits."""
        value = options.get("image_copy_distance")
        if value is None or value == "":
            value = getattr(settings, "SA_IMAGE_COPY_DISTANCE", None)
        try:
            distance = int(IMAGE_COPY_DISTANCE_DEFAULT if value is None or value == "" else value)
        except (TypeError, ValueError) as exc:
            raise CommandError(f"Invalid --image-copy-distance: {exc}") from exc
        if not 0 <= distance <= 64:
            raise CommandError(f"--image-copy-distance must be in [0, 64], got {distance}.")
        return distance

    def _validate_settings(
        self,
        communities_strategy: list[str],
        measure_instances: "list[measures.MeasureInstance]",
        network_stat_groups: list[str],
        channel_types: list[str],
        edge_weight_strategy: str,
        vacancy_measures: list[str],
        do_interest_structural: bool = False,
        do_behavioural_equivalence: bool = False,
    ) -> None:
        """Validate all settings. Raises CommandError on failure.

        Measure tokens and their parameters are already validated by ``measures.parse_measures``;
        here we only cross-check the *community-basis* parameters against --community-strategies
        (a basis that isn't computed cannot be read).
        """
        invalid_strategies = [
            i.name
            for i in communities_strategy
            if i.name not in community.VALID_STRATEGIES and not community.is_metadata_strategy(i.name)
        ]
        if invalid_strategies:
            valid = sorted(community.VALID_STRATEGIES) + community.labelgroup_strategy_tokens() + ["ALL"]
            raise CommandError(f"Invalid --community-strategies value(s): {invalid_strategies!r}. Choose from {valid}.")
        # Fail before the (hours-long) pipeline runs, not in the export phase where
        # _pick_interest_community_strategy would otherwise raise this after all the
        # layout/measure work has been discarded.
        if do_interest_structural and not communities_strategy:
            raise CommandError(
                "--interest-structural requires at least one community strategy in --community-strategies."
            )
        # CONSENSUS aggregates the other algorithmic partitions — fail up-front when fewer than two
        # eligible inputs are selected, mirroring detect_consensus (KCORE, SBM, LEIDEN_TEMPORAL, and the
        # manual label-group partitions don't count; neither does another CONSENSUS instance).
        if any(i.name == "CONSENSUS" for i in communities_strategy):
            eligible = [i for i in communities_strategy if community.consensus_eligible(i.name)]
            if len(eligible) < 2:
                raise CommandError(
                    "CONSENSUS needs at least two consensus-eligible input strategies in "
                    "--community-strategies (algorithmic strategies other than KCORE, SBM and "
                    f"LEIDEN_TEMPORAL; currently: {len(eligible)})."
                )
        weights_error = community.sbm_weights_error(communities_strategy, edge_weight_strategy)
        if weights_error:
            raise CommandError(weights_error)
        # A measure basis names a strategy *family* or one instance's key; check it against the selection.
        for inst in measure_instances:
            if inst.measure == "MODULEROLE":
                basis = inst.params_dict.get("basis") or ""
                if basis.lower() in _MODULE_ROLE_INVALID_BASES:
                    raise CommandError(
                        f"{inst.token()}: a module role cannot be read against KCORE — its k-shells are nested "
                        "connectivity layers, not communities. Pick a community partition (LEIDEN_DIRECTED, "
                        "LEIDEN, SBM_ASSORTATIVE, …) or clear the basis to auto-resolve."
                    )
                if basis and not community.is_selected_basis(basis, communities_strategy):
                    raise CommandError(
                        f"{inst.token()} community basis {basis!r} is not in --community-strategies. "
                        f"Add it, or clear the basis to auto-resolve from the computed partitions."
                    )
        measure_names = {i.measure for i in measure_instances}
        if do_behavioural_equivalence and (error := measures.behavioural_matrix_error(measure_names)):
            raise CommandError(f"--behavioural-equivalence: {error}. Add one to --measures.")
        if "MODULEROLE" in measure_names and not communities_strategy:
            raise CommandError(
                "MODULEROLE (Guimerà-Amaral role) needs a community partition: add at least one "
                "strategy to --community-strategies (LEIDEN_DIRECTED is the preferred basis)."
            )
        invalid_stat_groups = [g for g in network_stat_groups if g not in measures.VALID_NETWORK_STAT_GROUPS]
        if invalid_stat_groups:
            valid_display = sorted(measures.VALID_NETWORK_STAT_GROUPS) + ["ALL"]
            raise CommandError(
                f"Invalid --network-stat-groups value(s): {invalid_stat_groups!r}. Choose from {valid_display}."
            )
        invalid_channel_types = [t for t in channel_types if t not in VALID_CHANNEL_TYPES]
        if invalid_channel_types:
            raise CommandError(
                f"Invalid --channel-types value(s): {invalid_channel_types!r}. Choose from {sorted(VALID_CHANNEL_TYPES)}."
            )
        # Empty string is the no-op default — only validate non-empty values.
        if edge_weight_strategy and edge_weight_strategy not in VALID_EDGE_WEIGHT_STRATEGIES:
            raise CommandError(
                f"Invalid --edge-weight-strategy value: {edge_weight_strategy!r}. "
                f"Choose from {sorted(VALID_EDGE_WEIGHT_STRATEGIES)}."
            )
        invalid_vacancy = [m for m in vacancy_measures if m not in vacancy_analysis.VALID_VACANCY_MEASURES]
        if invalid_vacancy:
            valid_display = sorted(vacancy_analysis.VALID_VACANCY_MEASURES) + ["ALL"]
            raise CommandError(
                f"Invalid --vacancy-measures value(s): {invalid_vacancy!r}. Choose from {valid_display}."
            )

    def _parse_date(self, value: str | None, flag: str) -> datetime.date | None:
        if value is None:
            return None
        try:
            return datetime.date.fromisoformat(value)
        except ValueError as err:
            raise CommandError(f"Invalid date for {flag}: {value!r}. Expected format: yyyy-mm-dd.") from err

    @staticmethod
    def _check_numbers(options: dict[str, Any]) -> None:
        """Refuse a number no analysis can be run with, before anything is built. Only what was given is
        checked: an option left out takes its default. Without this a value out of range was clamped in
        silence (the summary then recorded a value the analysis did not use) or stopped the run after the
        graph was built."""
        for key, flag, lowest, meaning in _NUMBER_FLOORS:
            value = options.get(key)
            if value is not None and value < lowest:
                raise CommandError(f"{flag} must be {meaning}; got {value}.")
        threshold = options.get("community_distribution_threshold")
        if threshold is not None and not 0 <= threshold <= 100:
            raise CommandError(
                f"--community-distribution-threshold must be a percentage from 0 to 100; got {threshold}."
            )
        alpha = options.get("robustness_alpha")
        if alpha is not None and not 0 <= alpha <= 1:
            raise CommandError(f"--robustness-alpha must be between 0 (the full network) and 1; got {alpha}.")
        iterations = str(options.get("fa2_iterations") or "").strip().lower()
        if iterations:
            number = iterations[:-1] if iterations.endswith("x") else iterations
            try:
                valid = float(number) > 0 and (iterations.endswith("x") or float(number) == int(float(number)))
            except ValueError:
                valid = False
            if not valid:
                raise CommandError(
                    "--fa2-iterations must be a positive whole number, or a positive number followed by x for "
                    f"that many times the channels (7x); got {options['fa2_iterations']!r}."
                )

    def _compute_communities(
        self,
        graph: nx.DiGraph,
        channel_dict: dict,
        edge_list: list,
        communities_strategy: list[str],
        options: dict,
        temporal_results: "dict[str, tuple] | None" = None,
        period_key: "str | None" = None,
        resolutions_out: "dict[str, Any] | None" = None,
        fits_out: "dict[str, Any] | None" = None,
    ) -> tuple[dict[str, tuple], "nx.DiGraph | None"]:
        """Run all community detection strategies and apply results to the graph.

        Returns ``(strategy_results, detection_graph)``. ``detection_graph`` is the
        disparity-filter backbone the algorithmic detections ran on when
        ``--community-backbone-alpha`` is set (same vertex set as ``graph``, fewer edges), else
        ``None`` — the caller forwards it to ``compute_community_metrics`` so reported
        modularity matches what was optimised. Label-group partitions read the channels'
        labels, not the graph, so the backbone never affects them.

        ``temporal_results`` carries the LEIDEN_TEMPORAL precompute
        (``{instance.key: (per_period_maps, plurality_map, palette, slice_resolutions)}``, from
        ``_compute_temporal_partitions``); temporal instances are applied by lookup — the
        plurality map on the full-range pass (``period_key=None``), the period's slice map on a
        per-period pass — never via ``community.detect``.

        ``resolutions_out``, when given, receives the CPM resolution γ each CPM-family partition
        was computed with, keyed by partition key: a float for LEIDEN_CPM (its explicit γ, or the
        density of the graph it ran on — the backbone when one is set), and for LEIDEN_TEMPORAL
        ``{"<period key>": γ}`` over every slice on the full-range pass or the period's slice γ on a
        per-period pass. The caller writes it to ``summary.json`` / the ``timeline.json`` entry.

        ``fits_out``, when given, receives each stochastic partition's fit summary, keyed by partition key
        (:func:`community.detect`'s ``diagnostics_out``: seeded fits run, best / worst objective, the
        fits' mean agreement with the reported partition, the settled channels and the split-half check).
        LEIDEN_TEMPORAL's comes from the precompute and also carries the absolute identity-link weight its
        relative ω resolved to.

        Where the fits agree is attached to ``graph`` (:func:`community.write_assignment_stability`): each
        channel's assignment stability on its node data, each community's stability for the community table.
        LEIDEN_TEMPORAL has them per period only: its full-range column is a summary of the periods.
        """
        strategy_results: dict[str, tuple] = {}
        detection_graph: "nx.DiGraph | None" = None
        detect_on = graph
        backbone_alpha = options.get("community_backbone_alpha") or 0.0
        self.stdout.write("Calculate communities")
        self.stdout.flush()
        if backbone_alpha and communities_strategy:
            detection_graph = disparity_filter(
                graph, backbone_alpha, single_ties=options.get("backbone_single_ties") or robustness.SINGLE_TIES_DEFAULT
            )
            detect_on = detection_graph
            if has_uniform_weights(graph):
                self.stdout.write(
                    self.style.WARNING(
                        f"- disparity-filter backbone (α={backbone_alpha:g}) skipped: every edge has the same "
                        "weight (e.g. --edge-weight-strategy NONE), so communities are detected on the full graph"
                    )
                )
            else:
                self.stdout.write(
                    f"- disparity-filter backbone (α={backbone_alpha:g}) … "
                    f"{detection_graph.number_of_edges()}/{graph.number_of_edges()} edges kept"
                )
            self.stdout.flush()
        # CONSENSUS aggregates the other strategies' partitions and LEIDEN_TEMPORAL is precomputed
        # over the timeline slices, so both are dispatched outside the direct loop — their position
        # in the ordered token list only affects display order, never compute order.
        _special = {"CONSENSUS", "LEIDEN_TEMPORAL"}
        direct = [inst for inst in communities_strategy if inst.name not in _special]
        temporal_instances = [inst for inst in communities_strategy if inst.name == "LEIDEN_TEMPORAL"]
        consensus_instances = [inst for inst in communities_strategy if inst.name == "CONSENSUS"]

        def _fit_note(fit: dict[str, Any]) -> str:
            """``best of N, stability s; k of n channels settled`` for a stochastic detector's progress line."""
            return f"; {note}" if (note := _fit_summary_text(fit)) else ""

        # A detection reads the graph and writes nothing on it but its own result, so the ones that fit many
        # times do not wait for one another: with worker processes they are all handed out here
        # (community.detect_apart, the same computation on a copy of the graph), and each is taken below where
        # a single process computes it. The parameterised strategy (LEIDEN_CPM γ) reads its tunable value from
        # the instance; the global flags only seed bare-token defaults at parse time.
        detect_arguments = (options["community_palette"], detect_on, channel_dict)
        handed_out = (
            {
                inst.key: self._workers.submit(
                    community.detect_apart, inst, *detect_arguments, reverse=options["community_palette_reversed"]
                )
                for inst in direct
                if community.worth_a_worker(inst.name)
            }
            if self._workers.spread
            else {}
        )
        # A block model is thirty fits, each with a seed of its own: they are handed out one by one, and the
        # detection itself (which of them is best, what the others say of it) stays here.
        try:
            handed_fits = (
                {
                    inst.key: community.hand_out_sbm_fits(self._workers, inst, detect_on)
                    for inst in direct
                    if community.is_sbm_family(inst.name)
                }
                if self._workers.spread
                else {}
            )
        except ValueError as e:
            raise CommandError(str(e)) from e
        # The partitions a detector of cohesive groups returned without cohesive groups (key → label).
        not_cohesive: dict[str, str] = {}
        for instance in direct:
            self.stdout.write(f"- {instance.label} … ", ending="")
            self.stdout.flush()
            fit: dict[str, Any] = {}
            stability = community.AssignmentStability()
            try:
                if instance.key in handed_out:
                    detection = handed_out[instance.key].result()
                    community_map, community_palette, fit, stability = detection[:4]
                    community.take_detection(graph, channel_dict, instance, detection)
                elif instance.key in handed_fits:
                    community_map, community_palette = community.detect(
                        instance,
                        *detect_arguments,
                        reverse=options["community_palette_reversed"],
                        diagnostics_out=fit,
                        stability_out=stability,
                        sbm_fits=handed_fits[instance.key],
                    )
                else:
                    community_map, community_palette = community.detect(
                        instance,
                        *detect_arguments,
                        reverse=options["community_palette_reversed"],
                        diagnostics_out=fit,
                        stability_out=stability,
                    )
            except ValueError as e:
                raise CommandError(str(e)) from e
            if fit and fits_out is not None:
                fits_out[instance.key] = fit
            if fit.get("assortative") is False:
                not_cohesive[instance.key] = instance.label
            community.write_assignment_stability(graph, channel_dict, instance.key, stability, fit)
            community.apply_to_graph(graph, channel_dict, community_map, community_palette, instance)
            strategy_results[instance.key] = (community_map, community_palette)
            groups = _groups_text(instance.name, community_map, detect_on)
            note = ""
            if instance.name == "LEIDEN_CPM":
                # Same γ detect() used: explicit, else the density of the graph it ran on.
                gamma = community.cpm_resolution(instance, detect_on)
                auto = community.instance_resolution(instance) is None
                note = f" (γ={gamma:.4g}{', network density' if auto else ''}{_fit_note(fit)})"
                if resolutions_out is not None:
                    resolutions_out[instance.key] = gamma
            elif fit:
                note = f" ({_fit_note(fit)[2:]})"
            self.stdout.write(f"{groups}{note}")
            if warning := _not_cohesive_text(fit):
                self.stdout.write(self.style.WARNING(f"  {instance.label}: {warning}"))
            self.stdout.flush()
        for instance in temporal_instances:
            entry = (temporal_results or {}).get(instance.key)
            self.stdout.write(f"- {instance.label} … ", ending="")
            self.stdout.flush()
            if entry is None:
                # Defensive: validation + precompute run before any _compute_communities call,
                # so a missing entry means the precompute was skipped upstream.
                self.stdout.write(self.style.WARNING("skipped (no temporal precompute available)"))
                continue
            per_period_maps, plurality_map, community_palette, slice_resolutions, temporal_fit, temporal_stability = (
                entry
            )
            if temporal_fit and fits_out is not None:
                fits_out[instance.key] = temporal_fit
            if period_key is not None:
                # Without the fit summary: it counts channel-period pairs over the whole timeline, which the
                # community table of one period would misstate as that period's channels.
                community.write_assignment_stability(
                    graph, channel_dict, instance.key, temporal_stability.get(period_key)
                )
            if period_key is None:
                community_map = plurality_map
                note = f" (plurality across {len(per_period_maps)} slices)"
                if resolutions_out is not None:
                    resolutions_out[instance.key] = {str(k): g for k, g in sorted(slice_resolutions.items())}
            else:
                # A period that exports successfully was built with the same arguments as its
                # temporal slice, so the map exists; guard anyway rather than KeyError.
                community_map = per_period_maps.get(period_key, {})
                if period_key in per_period_maps:
                    note = f" (γ={slice_resolutions[period_key]:.4g})"
                    if resolutions_out is not None:
                        resolutions_out[instance.key] = slice_resolutions[period_key]
                else:
                    note = " (period missing from temporal slices)"
            community.apply_to_graph(graph, channel_dict, community_map, community_palette, instance)
            strategy_results[instance.key] = (community_map, community_palette)
            self.stdout.write(f"{_groups_text(instance.name, community_map, detect_on)}{note}")
            self.stdout.flush()
        for instance in consensus_instances:
            input_maps = {
                inst.key: strategy_results[inst.key][0]
                for inst in direct
                if community.consensus_eligible(inst.name) and inst.key in strategy_results
            }
            # A partition that is not one of cohesive groups is no vote on them: left out, while two others remain.
            left_out = [key for key in input_maps if key in not_cohesive]
            if len(input_maps) - len(left_out) < 2:
                left_out = []
            for key in left_out:
                del input_maps[key]
            self.stdout.write(f"- {instance.label} … ", ending="")
            self.stdout.flush()
            fit = {}
            stability = community.AssignmentStability()
            try:
                community_map, community_palette = community.detect_consensus(
                    detect_on,
                    options["community_palette"],
                    input_maps,
                    float(instance.params_dict.get("threshold", community.CONSENSUS_DEFAULT_THRESHOLD)),
                    reverse=options["community_palette_reversed"],
                    diagnostics_out=fit,
                    stability_out=stability,
                )
            except ValueError as e:
                raise CommandError(str(e)) from e
            # Two inputs that are one and the same partition are one vote cast twice: say so, here and in the
            # fit summary (summary.json community_fits, PARAMETERS.md), and leave the choice of inputs to the analyst.
            labels = {inst.key: inst.label for inst in direct}
            same = [[labels[key] for key in keys] for keys in community.identical_partitions(input_maps, detect_on)]
            if same:
                fit["identical_inputs"] = same
            if left_out:
                fit["inputs_left_out"] = [not_cohesive[key] for key in left_out]
            if fit and fits_out is not None:
                fits_out[instance.key] = fit
            community.write_assignment_stability(graph, channel_dict, instance.key, stability, fit)
            community.apply_to_graph(graph, channel_dict, community_map, community_palette, instance)
            strategy_results[instance.key] = (community_map, community_palette)
            groups = _groups_text(instance.name, community_map, detect_on)
            self.stdout.write(f"{groups} (from {len(input_maps)} partitions)")
            if left_out:
                names_out = " and ".join(not_cohesive[key] for key in left_out)
                self.stdout.write(self.style.WARNING(f"  {names_out} left out: not a partition into communities here"))
            elif any(key in not_cohesive for key in input_maps):
                names_in = " and ".join(not_cohesive[key] for key in input_maps if key in not_cohesive)
                self.stdout.write(
                    self.style.WARNING(
                        f"  {names_in} is not a partition into communities here, and counts all the same: fewer "
                        "than two other inputs remain"
                    )
                )
            for names in same:
                self.stdout.write(
                    self.style.WARNING(
                        f"  {' and '.join(names)} are the same partition here: in the consensus they count as "
                        f"{len(names)} inputs"
                    )
                )
            self.stdout.flush()
        community.apply_edge_colors(graph, edge_list, channel_dict)
        return strategy_results, detection_graph

    def _compute_layout(
        self,
        graph: nx.DiGraph,
        do_graph: bool,
        do_3dgraph: bool,
        fa2_iterations: str | int,
        target_layout: str,
        reference_positions: "dict | None" = None,
        reference_positions_3d: "dict | None" = None,
        map_tasks: "dict[int, workers.Task] | None" = None,
        seeds_out: "dict[int, dict] | None" = None,
    ) -> tuple[dict, dict | None]:
        """Compute 2D (and optionally 3D) ForceAtlas2 positions.

        When *reference_positions* / *reference_positions_3d* are supplied
        (full-range layout) the per-year export skips the independent
        Kamada-Kawai run and seeds FA2 from the reference instead, running KK
        only for nodes absent from the reference.  For 2D the orientation is
        also corrected via discrete 90°-rotation alignment.

        ``map_tasks`` holds the maps handed to worker processes, by dimension (``layout.map_positions`` /
        ``map_positions_3d``: seed and map in one computation); a map laid out on its own (no reference) is
        taken from there instead of being computed here. ``seeds_out`` receives the Kamada-Kawai seed of
        each such map, by dimension: it is the ``KAMADA_KAWAI`` extra layout too.
        """
        map_tasks = map_tasks or {}
        positions_3d: dict | None = None
        if not (do_graph or do_3dgraph):
            return {}, None

        # Resolve "Nx" multiplier form to a concrete iteration count using the
        # current graph's node count (floored at 100).
        fa2_iterations = layout.resolve_iterations(fa2_iterations, graph.number_of_nodes())

        self.stdout.write("\nSet spatial distribution of nodes")

        if reference_positions is not None:
            # Seed FA2 from the full-range layout so each year starts from the
            # same orientation.  KK is only computed for nodes absent from the
            # reference (channels that first appear in this specific year).
            new_nodes = [n for n in graph.nodes() if n not in reference_positions]
            if new_nodes:
                self.stdout.write(f"- Kamada-Kawai ({len(new_nodes)} new nodes) … ", ending="")
                self.stdout.flush()
                kk_pos = layout.kamada_kawai_positions(graph)
                initial_pos = {n: reference_positions.get(n, kk_pos[n]) for n in graph.nodes()}
                self.stdout.write("done")
            else:
                self.stdout.write("- seeding from reference layout … ", ending="")
                self.stdout.flush()
                initial_pos = {n: reference_positions[n] for n in graph.nodes()}
                self.stdout.write("done")
        else:
            self.stdout.write("- Kamada-Kawai … ", ending="")
            self.stdout.flush()
            if 2 in map_tasks:
                initial_pos, handed_positions = map_tasks[2].result()
            else:
                initial_pos = layout.kamada_kawai_positions(graph)
            if seeds_out is not None:
                seeds_out[2] = initial_pos
            self.stdout.write("done")

        self.stdout.write(f"- ForceAtlas2 ({fa2_iterations} iterations) … ", ending="")
        self.stdout.flush()
        if reference_positions is None and 2 in map_tasks:
            positions = handed_positions
        else:
            positions = layout.forceatlas2_positions(graph, initial_pos, fa2_iterations)
        self.stdout.write("done")

        if reference_positions is not None:
            # Align orientation to the reference using the best of the four
            # axis-aligned rotations (avoids drift introduced by FA2).
            self.stdout.write("- aligning orientation … ", ending="")
            positions = layout.align_to_reference(positions, reference_positions)
            self.stdout.write("done")
        else:
            # Full-range export: apply the existing aspect-ratio heuristic.
            xs, ys = zip(*positions.values(), strict=False)
            width = max(xs) - min(xs)
            height = max(ys) - min(ys)
            if (target_layout == layout.LAYOUT_HORIZONTAL and height > width) or (
                target_layout == layout.LAYOUT_VERTICAL and width > height
            ):
                self.stdout.write("- rotating layout 90° … ", ending="")
                self.stdout.flush()
                positions = layout.rotate_positions(positions)
                self.stdout.write("done")

        if do_3dgraph:
            if reference_positions_3d is not None:
                new_nodes_3d = [n for n in graph.nodes() if n not in reference_positions_3d]
                if new_nodes_3d:
                    self.stdout.write(f"- Kamada-Kawai 3D ({len(new_nodes_3d)} new nodes) … ", ending="")
                    self.stdout.flush()
                    kk_pos_3d = layout.kamada_kawai_positions_3d(graph)
                    initial_pos_3d = {n: reference_positions_3d.get(n, kk_pos_3d[n]) for n in graph.nodes()}
                    self.stdout.write("done")
                else:
                    self.stdout.write("- seeding 3D from reference layout … ", ending="")
                    self.stdout.flush()
                    initial_pos_3d = {n: reference_positions_3d[n] for n in graph.nodes()}
                    self.stdout.write("done")
            else:
                self.stdout.write("- Kamada-Kawai 3D … ", ending="")
                self.stdout.flush()
                if 3 in map_tasks:
                    initial_pos_3d, handed_positions_3d = map_tasks[3].result()
                else:
                    initial_pos_3d = layout.kamada_kawai_positions_3d(graph)
                if seeds_out is not None:
                    seeds_out[3] = initial_pos_3d
                self.stdout.write("done")
            self.stdout.write(f"- ForceAtlas2 3D ({fa2_iterations} iterations) … ", ending="")
            self.stdout.flush()
            if reference_positions_3d is None and 3 in map_tasks:
                positions_3d = handed_positions_3d
            else:
                positions_3d = layout.forceatlas2_positions_3d(graph, initial_pos_3d, fa2_iterations)
            self.stdout.write("done")

        return positions, positions_3d

    def _compute_measures(
        self,
        graph: nx.DiGraph,
        graph_data: GraphData,
        channel_dict: dict,
        measure_instances: "list[measures.MeasureInstance]",
        start_date: datetime.date | None,
        end_date: datetime.date | None,
        do_graph: bool,
        do_3dgraph: bool,
        strategy_instances: "list[community.StrategyInstance] | None" = None,
        environment_depth: int | None = None,
        notes_out: "dict[str, str] | None" = None,
        roles_out: "dict[str, Any] | None" = None,
    ) -> list[tuple[str, str]]:
        """Compute every requested measure instance in order, returning suffixed (key, label) pairs.

        Each instance is dispatched to its ``apply_*`` function with its own parameters; the bare
        node keys it writes are then rebound to parameter-suffixed keys (:func:`_rebind_measure_keys`)
        so a measure requested more than once (e.g. two DIFFUSIONLAG windows) keeps distinct
        columns. HITS is computed at most once.

        ``notes_out``, when given, receives ``{instance token: note}`` for PARAMETERS.md: the
        community basis a MODULEROLE instance resolved to and its roles, or why an instance was skipped.
        ``roles_out`` receives each MODULEROLE instance's role summary, keyed by its resolved token
        (``measures.apply_module_role``'s ``summary_out``; summary.json ``module_roles``).
        """
        notes: dict[str, str] = notes_out if notes_out is not None else {}
        self.stdout.write("\nCalculations on the graph")
        self.stdout.write("- largest component … ", ending="")
        self.stdout.flush()
        main_component_nodes = exporter.find_main_component(graph)
        self.stdout.write(f"{len(main_component_nodes)} nodes")

        self.stdout.write("- degrees, activity and fans")
        measures_labels = measures.apply_base_node_measures(
            graph_data,
            graph,
            channel_dict,
            start_date=start_date,
            end_date=end_date,
            environment_depth=environment_depth,
        )

        # Ordered community-partition keys present on the nodes, in *selection order* —
        # a family basis must resolve to the first selected instance. Per-node
        # accretion would instead depend on which node iterates first (a LABELGROUP
        # partition is absent from unassigned nodes, so a dead leaf at the front of the
        # dict would demote it behind the algorithmic partitions).
        present_keys: set[str] = set()
        for _nid, node_data in graph.nodes(data="data"):
            if node_data and node_data.get("communities"):
                present_keys.update(node_data["communities"])
        available_bases = [si.key for si in (strategy_instances or []) if si.key in present_keys]
        # Defensive: node keys outside the selection (shouldn't happen) go last, sorted.
        available_bases += sorted(present_keys - set(available_bases))

        step_fn = {key: fn for key, _label, fn in measures.MEASURE_STEPS}
        hits_computed = False
        hits_labels: list[tuple[str, str]] = []
        resolved_seen: set[str] = set()

        for inst in measure_instances:
            m = inst.measure
            resolved = inst
            # Resolve the community basis up-front for partition-based measures so we can skip
            # cleanly (and label the progress line / output columns with the concrete basis).
            if m == "MODULEROLE":
                not_cohesive = community.not_cohesive_partitions(graph)
                basis = _resolve_community_basis(inst, available_bases, not_cohesive)
                if basis is None:
                    self.stdout.write(
                        self.style.WARNING(
                            f"- {_MEASURE_PROGRESS[m]} … skipped (no cohesive community partition — KCORE and "
                            "SBM are not module bases)"
                        )
                    )
                    notes[inst.token()] = "skipped — no cohesive community partition"
                    continue
                resolved = inst.resolved_with(basis=basis.upper())
                basis_label = next((si.label for si in strategy_instances or [] if si.key == basis), basis)
                auto = "" if inst.params_dict.get("basis") else ", auto-resolved"
                notes[inst.token()] = f"Community basis = {basis_label} (`{basis}`{auto})"
                if community.canonical_strategy_key(basis) in _MODULE_ROLE_NON_COHESIVE_BASES:
                    self.stdout.write(
                        self.style.WARNING(
                            f"- {_MEASURE_PROGRESS[m]}: basis {basis_label} is a set of citation-role classes, not "
                            "cohesive modules — within-module hubs and connectors are only meaningful for blocks "
                            "denser inside than out"
                        )
                    )
                    notes[inst.token()] += " — SBM blocks are role classes, not cohesive modules: read with care"
                elif basis in not_cohesive:
                    self.stdout.write(
                        self.style.WARNING(
                            f"- {_MEASURE_PROGRESS[m]}: basis {basis_label} found no communities on this network "
                            "(fewer ties inside its groups than their degrees give): its roles are not module roles"
                        )
                    )
                    notes[inst.token()] += " — its groups are not cohesive on this network: read with care"
                # A bare MODULEROLE auto-resolves to the same basis an explicit
                # instance may already name; the two would emit identical suffixed
                # columns twice. Parse-time dedup can't see this (it runs before
                # basis resolution), so it is enforced here.
                if resolved.token() in resolved_seen:
                    self.stdout.write(
                        self.style.WARNING(
                            f"- {_MEASURE_PROGRESS[m]}{resolved.label_annotation()} … "
                            "skipped (duplicate after basis resolution)"
                        )
                    )
                    notes[inst.token()] += " — skipped: duplicate after basis resolution"
                    continue
                resolved_seen.add(resolved.token())

            self.stdout.write(f"- {_MEASURE_PROGRESS.get(m, m.lower())}{resolved.label_annotation()} … ", ending="")
            self.stdout.flush()
            done = "done"

            if m in step_fn:
                labels = getattr(measures, step_fn[m])(graph_data, graph)
            elif m == "AMPLIFICATION":
                amplified: dict[str, int] = {}
                labels = measures.apply_amplification_factor(
                    graph_data,
                    graph,
                    channel_dict,
                    start_date=start_date,
                    end_date=end_date,
                    environment_depth=environment_depth,
                    summary_out=amplified,
                )
                if history_text := _amplification_text(amplified):
                    notes[inst.token()] = history_text
                    done += f" ({history_text})"
            elif m == "CONTENTORIGINALITY":
                labels = measures.apply_content_originality(
                    graph_data,
                    graph,
                    channel_dict,
                    start_date=start_date,
                    end_date=end_date,
                    environment_depth=environment_depth,
                )
            elif m == "VISUALORIGINALITY":
                labels = measures.apply_visual_originality(
                    graph_data,
                    graph,
                    channel_dict,
                    start_date=start_date,
                    end_date=end_date,
                    environment_depth=environment_depth,
                )
            elif m == "DIFFUSIONLAG":
                labels = measures.apply_diffusion_lag(
                    graph_data,
                    graph,
                    channel_dict,
                    start_date=start_date,
                    end_date=end_date,
                    window_days=resolved.params_dict["window"],
                    environment_depth=environment_depth,
                )
            elif m == "UPTAKELAG":
                cohort: dict[str, Any] = {}
                labels = measures.apply_uptake_lag(
                    graph_data,
                    graph,
                    channel_dict,
                    start_date=start_date,
                    end_date=end_date,
                    window_days=resolved.params_dict["window"],
                    environment_depth=environment_depth,
                    cohort_out=cohort,
                )
                if cohort_text := _uptake_cohort_text(cohort, resolved.params_dict["window"]):
                    notes[inst.token()] = cohort_text
                    done = self.style.WARNING(cohort_text) if cohort["empty"] else cohort_text
            elif m in ("HITSHUB", "HITSAUTH"):
                if not hits_computed:
                    # Writes both hub and authority on every node; returns [] when the
                    # computation failed (degenerate graph) and no keys were written.
                    hits_labels = measures.apply_hits(graph_data, graph)
                    hits_computed = True
                wanted = "hits_hub" if m == "HITSHUB" else "hits_authority"
                labels = [(key, label) for key, label in hits_labels if key == wanted]
                if not labels:
                    self.stdout.write(self.style.WARNING("skipped (HITS could not be computed)"))
                    notes[inst.token()] = "skipped — HITS could not be computed"
                    continue
            elif m == "MODULEROLE":
                basis_key = resolved.params_dict["basis"].lower()
                role_summary: dict[str, Any] = {}
                # Only a label group is tested against the composition: a detected partition was fitted on
                # the very ties the test would count.
                labels = measures.apply_module_role(
                    graph_data,
                    graph,
                    basis_key,
                    composition_test=community.is_metadata_strategy(basis_key),
                    summary_out=role_summary,
                )
                if roles_text := _roles_text(role_summary):
                    done += f" ({roles_text})"
                    notes[inst.token()] += f"; roles: {roles_text}"
                    if roles_out is not None:
                        roles_out[resolved.token()] = role_summary
            else:  # defensive — parse_measures already rejected unknown tokens
                self.stdout.write(self.style.WARNING("unknown measure, skipped"))
                continue

            measures_labels += _rebind_measure_keys(graph_data, resolved, labels)
            self.stdout.write(done)

        if do_graph or do_3dgraph:
            self.stdout.write("- small components")
            exporter.reposition_isolated_nodes(graph_data, main_component_nodes)

        return measures_labels

    def _build_period_graph(
        self, opts: ResolvedOptions, period: "periods.Period", keep_channels: "frozenset[int]" = frozenset()
    ) -> "nx.DiGraph | None":
        """The graph of one timeline period, built with exactly the arguments the period export uses
        (``None`` when the period has no relationships), so temporal slices, replay graphs and period
        exports always agree — but for *keep_channels*, the closed channels a replay graph keeps whatever
        became of them since."""
        try:
            graph, _, _, _ = graph_builder.build_graph(
                start_date=period.start, end_date=period.end, keep_channels=keep_channels, **opts.graph_arguments()
            )
        except ValueError:
            return None  # a period without relationships — no slice, matching the period loop's skip
        return graph if graph.nodes else None

    def _compute_temporal_partitions(
        self,
        opts: ResolvedOptions,
        temporal_instances: "list[community.StrategyInstance]",
    ) -> dict[str, tuple]:
        """Precompute every LEIDEN_TEMPORAL instance over the timeline's period slices.

        Builds one graph per timeline period with exactly the arguments ``_run_period_export`` will
        use (so slices and period exports always agree), applies the ``--community-backbone-alpha``
        filter when set (matching what per-period detection would see), and runs
        :func:`community.detect_leiden_temporal` per instance, slices in period order. Returns
        ``{instance.key: (per_period_maps, plurality_map, palette, slice_resolutions, fit, stability)}`` for
        ``_compute_communities`` to apply by lookup — ``slice_resolutions`` being ``{period key: γ}``, the
        CPM resolution each slice ran with (the explicit γ, or that slice's own network density when
        the token omits it), ``fit`` the multislice fit summary (best of the seeded fits, their
        agreement, the absolute identity-link weight ``interslice_weight`` the relative ω resolved to, and
        which starting partition gave each fit, ``starts``) and ``stability``
        ``{period key: community.AssignmentStability}``, where the fits agree in each period. Raises
        ``CommandError`` when fewer than two periods yield a non-empty graph — the coupling needs at least
        two slices.
        """
        timeline = _timeline_periods(opts.timeline_step, opts.timeline_window, opts.start_date, opts.end_date)
        self.stdout.write("Temporal community slices")
        period_graphs: dict[str, nx.DiGraph] = {}
        for period in timeline:
            period_graph = self._build_period_graph(opts, period)
            if period_graph is None:
                continue
            if opts.community_backbone_alpha:
                period_graph = disparity_filter(
                    period_graph, opts.community_backbone_alpha, single_ties=opts.backbone_single_ties
                )
            period_graphs[period.key] = period_graph
        self.stdout.write(f"- {len(period_graphs)} usable period slices ({', '.join(period_graphs)})")
        temporal_results: dict[str, tuple] = {}
        for instance in temporal_instances:
            self.stdout.write(f"- {instance.label} … ", ending="")
            self.stdout.flush()
            params = instance.params_dict
            resolution = community.instance_resolution(instance)
            fit: dict[str, Any] = {}
            stability: dict[str, community.AssignmentStability] = {}
            try:
                per_period, plurality, palette = community.detect_leiden_temporal(
                    period_graphs,
                    opts.community_palette,
                    resolution,
                    float(params.get("interslice", community.TEMPORAL_DEFAULT_INTERSLICE)),
                    reverse=opts.community_palette_reversed,
                    diagnostics_out=fit,
                    stability_out=stability,
                )
            except ValueError as e:
                raise CommandError(str(e)) from e
            # The γ each slice ran with — the same helper detect_leiden_temporal resolves them with.
            slice_resolutions = community.temporal_slice_resolutions(period_graphs, resolution)
            temporal_results[instance.key] = (per_period, plurality, palette, slice_resolutions, fit, stability)
            # A community counts when it holds two channels in some period; the rest are channels alone throughout.
            every = {cid for cmap in per_period.values() for cid in cmap.values()}
            grouped = {cid for cmap in per_period.values() for cid, size in Counter(cmap.values()).items() if size > 1}
            alone = len(every) - len(grouped)
            if resolution is None:
                gammas = ", ".join(f"{k} {g:.4g}" for k, g in sorted(slice_resolutions.items()))
                note = f"γ = each slice's network density: {gammas}"
            else:
                note = f"γ={resolution:.4g}"
            if "interslice_weight" in fit:
                note += f"; identity-link weight {fit['interslice_weight']:.4g}"
            if summary := _fit_summary_text(fit, unit="channel-period pairs"):
                note += f"; {summary}"
            if starts := _starts_text(fit):
                note += f"; {starts}"
            self.stdout.write(
                f"{len(grouped)} {community.group_noun(instance.name, len(grouped))}"
                f"{', ' + _counted(alone, 'channel') + ' alone throughout' if alone else ''}"
                f" across {len(per_period)} slices ({note})"
            )
            self.stdout.flush()
        return temporal_results

    def _compute_ban_replay(self, opts: ResolvedOptions) -> list[dict]:
        """Build the timeline's period graphs and run the ban-replay validation.

        Rebuilds one graph per timeline period (same build args as the period loop
        and the temporal precompute, backbone-filtered with ``robustness_alpha``
        so the replay attacks the same skeleton the main battery does) and pairs
        the analyst's :class:`ChannelVacancy` closures — bucketed into the period
        containing the closure date (``vacancy_analysis.vacancy_cases``: the recorded one, else the day after the
        channel's last stored message) — against them, the pre- and post-wave graphs
        being the previous and next periods. A closed channel stays in the graphs of the
        periods up to its closure although flagged lost or private since, with its posts
        although marked lost: without that the very channels of a wave would be missing
        from the graph before it. After its closure it follows the options, like any
        other channel. The closures a wave's row does not count, absent from the graph of
        the period before, are kept in ``self._replay_absent`` for the run's log. Returns
        :func:`network.robustness.ban_replay_rows`' output (empty when no wave
        period has a usable pre-graph).
        """
        timeline = _timeline_periods(opts.timeline_step, opts.timeline_window, opts.start_date, opts.end_date)
        cases = vacancy_analysis.vacancy_cases()
        # A vacancy recorded without a date closes the day after its last stored message, as in the vacancy
        # analysis; one that cannot be dated, or closed outside the timeline, is no closure.
        position = {period.key: i for i, period in enumerate(timeline)}
        closed_in: dict[int, int] = {}
        for case in cases:
            period = periods.period_of(timeline, case.closure_date) if case.closure_date else None
            if period is not None:
                closed_in[case.channel.pk] = position[period.key]
        period_graphs: dict[str, nx.DiGraph] = {}
        for i, period in enumerate(timeline):
            still_open = frozenset(pk for pk, closure in closed_in.items() if closure >= i)
            period_graph = self._build_period_graph(opts, period, keep_channels=still_open)
            if period_graph is None:
                continue
            if opts.robustness_alpha and 0 < opts.robustness_alpha < 1:
                period_graph = disparity_filter(
                    period_graph, opts.robustness_alpha, single_ties=opts.backbone_single_ties
                )
            period_graphs[period.key] = period_graph

        closures_by_period: dict[str, set] = {}
        for pk, closure in closed_in.items():
            closures_by_period.setdefault(timeline[closure].key, set()).add(str(pk))
        # What a row cannot say: the closures of a wave that the period before does not hold (no post in it, a
        # channel type left out, no period before at all).
        self._replay_absent = []
        for i, period in enumerate(timeline):
            recorded = closures_by_period.get(period.key, set())
            before = period_graphs.get(timeline[i - 1].key) if i else None
            absent = len(recorded) - (len(recorded & set(before.nodes)) if before is not None else 0)
            if absent:
                self._replay_absent.append((period.label, absent, len(recorded)))

        rng = np.random.default_rng(opts.robustness_seed)
        return robustness.ban_replay_rows(
            period_graphs,
            closures_by_period,
            order=[p.key for p in timeline],
            labels={p.key: p.label for p in timeline},
            n_random_runs=opts.robustness_runs,
            reach_sample=opts.robustness_sample,
            rng=rng,
        )

    def _apply_publication(self, root_target: str, seo: bool, public_url: str, project_title: str) -> None:
        """Assemble the export as a site (``network.site``: landing page, navigation, methods and data pages),
        then set its search-engine / crawler policy and write the server files (``network.publication``)."""
        self.stdout.write("- overview, navigation, methods record and data dictionary")
        mode = "search-optimised" if seo else "private (no search engines, no AI crawlers)"
        written = site.finalise(root_target, project_title=project_title, seo=seo, public_url=public_url)
        self.stdout.write(f"- publication: {mode} — {', '.join(written)}")
        if seo and not public_url:
            self.stdout.write(
                self.style.WARNING(
                    "  no --public-url: pages carry no canonical link and no sitemap.xml is written "
                    "(both need the address the export will be published at)"
                )
            )

    def _run_period_export(
        self,
        period: "periods.Period",
        root_target: str,
        options: dict,
        measure_instances: "list[measures.MeasureInstance]",
        communities_strategy: list[str],
        strategies: list[str],
        do_graph: bool,
        do_3dgraph: bool,
        do_xlsx: bool,
        channel_types: list[str],
        filter_labels: list[int],
        edge_weight_strategy: str,
        fa2_iterations: int,
        target_layout: str,
        seo: bool,
        project_title: str,
        selected_network_groups: "frozenset[str]",
        reference_positions: dict | None = None,
        reference_positions_3d: dict | None = None,
        extra_layout_names: list[str] | None = None,
        extra_layout_names_3d: list[str] | None = None,
        do_robustness: bool = False,
        robustness_alpha: float = 0.05,
        robustness_strategies: list[str] | None = None,
        robustness_runs: int = 100,
        robustness_null: int = 20,
        robustness_null_model: str = "configuration",
        robustness_seed: int = 42,
        robustness_sample: int = 500,
        do_interest_structural: bool = False,
        interest_window_days: int = 30,
        interest_include_mentions: bool = False,
        do_coordination: bool = False,
        do_coordination_3d: bool = False,
        coordination_window: int = 300,
        coordination_min_events: int = 3,
        coordination_backbone_alpha: float = 0.0,
        coord_reference_positions: dict | None = None,
        coord_reference_positions_3d: dict | None = None,
        temporal_results: "dict[str, tuple] | None" = None,
        do_dominance: bool = False,
        dominance_min_events: int = 3,
        dominance_permutations: int = 200,
        do_mrqap: bool = False,
        mrqap_permutations: int = mrqap.MRQAP_PERMUTATIONS_DEFAULT,
        do_dyadic_export: bool = False,
        do_links: bool = False,
        colinking_fixed_degrees: bool = False,
        do_audience: bool = False,
    ) -> dict | None:
        """Run the full export pipeline for one timeline period and write its ``data_<key>/`` files.

        ``period`` is already clamped to --startdate/--enddate (:func:`_timeline_periods`), so a windowed
        run never emits graphs for the out-of-window part of a period."""
        start_date, end_date = period.start, period.end

        self.stdout.write(f"\n  {period.label} … ", ending="")
        self.stdout.flush()

        try:
            graph, channel_dict, edge_list, channel_qs = graph_builder.build_graph(
                draw_dead_leaves=options["draw_dead_leaves"],
                dead_leaves_color=options.get("dead_leaves_color"),
                start_date=start_date,
                end_date=end_date,
                channel_types=channel_types,
                filter_labels=filter_labels or None,
                edge_weight_strategy=edge_weight_strategy,
                include_mentions=options["include_mentions"],
                include_self_references=options["include_self_references"],
                include_lost=options["include_lost"],
                include_private=options["include_private"],
                environment_depth=options.get("environment_depth"),
                include_near_copies=bool(options.get("near_copy_edges")),
                near_copy_threshold=options.get("near_copy_threshold") or NEAR_COPY_THRESHOLD,
                near_copy_min_tokens=options.get("near_copy_min_tokens") or NEAR_COPY_MIN_TOKENS,
                near_copy_shingle_size=options.get("near_copy_shingle_size") or NEAR_COPY_SHINGLE_SIZE,
                include_image_copies=bool(options.get("image_copy_edges")),
                image_copy_distance=self._resolve_image_copy_distance(options),
            )
        except ValueError as e:
            self.stdout.write(self.style.WARNING(f"skipped ({e})"))
            return None

        if not graph.nodes:
            self.stdout.write(self.style.WARNING("skipped (empty graph)"))
            return None

        n_nodes, n_edges = len(graph.nodes), len(graph.edges)
        self.stdout.write(f"{n_nodes} nodes, {n_edges} edges")

        # γ each CPM-family partition of this period ran with — a bare LEIDEN_CPM resolves it from this
        # period's graph — returned in the timeline.json entry next to the period's node/edge counts.
        year_resolutions: dict[str, Any] = {}
        # Fit summary (best of N seeded fits, their agreement) of each stochastic partition of this period.
        year_fits: dict[str, Any] = {}
        strategy_results, detection_graph = self._compute_communities(
            graph,
            channel_dict,
            edge_list,
            communities_strategy,
            options,
            temporal_results=temporal_results,
            period_key=period.key,
            resolutions_out=year_resolutions,
            fits_out=year_fits,
        )
        positions, positions_3d = self._compute_layout(
            graph,
            do_graph,
            do_3dgraph,
            fa2_iterations,
            target_layout,
            reference_positions,
            reference_positions_3d,
        )

        year_extra_positions: dict[str, dict] = {}
        year_extra_positions_3d: dict[str, dict] = {}
        if do_graph and extra_layout_names:
            year_extra_positions = _compute_extra_layouts(
                graph, extra_layout_names, dim=2, strategy_results=strategy_results
            )
        if do_3dgraph and extra_layout_names_3d:
            year_extra_positions_3d = _compute_extra_layouts(graph, extra_layout_names_3d, dim=3)

        self.stdout.write("\nBuild graph data … ", ending="")
        self.stdout.flush()
        graph_data = exporter.build_graph_data(graph, positions)
        self.stdout.write("done")
        measures_labels = self._compute_measures(
            graph,
            graph_data,
            channel_dict,
            measure_instances,
            start_date,
            end_date,
            do_graph,
            do_3dgraph,
            strategy_instances=communities_strategy,
            environment_depth=options.get("environment_depth"),
        )

        dominance_payload: dict | None = None
        if do_dominance:
            dominance_payload = dominance.compute_dominance(
                graph, graph_data, min_events=dominance_min_events, permutations=dominance_permutations
            )
            measures_labels += dominance.inject_node_scores(graph_data, dominance_payload)

        links_payload: dict | None = None
        if do_links:
            links_payload = link_layer.compute_links(
                graph,
                graph_data,
                start_date=start_date,
                end_date=end_date,
                environment_depth=options.get("environment_depth"),
                colinking_fixed_degrees=colinking_fixed_degrees,
                pool=self._workers,
            )
            measures_labels += link_layer.inject_node_scores(graph_data, links_payload)

        # The Audience sections over this period's observed in-target channels and its days; a period
        # without a reply in scope gets no data_<key>/audience.json and no has_audience.
        audience_period: audience_layer.AudienceExport | None = None
        if do_audience:
            audience_period = audience_layer.compute_audience(
                graph, graph_data, start_date=start_date, end_date=end_date
            )
            if not audience_period.has_data:
                audience_period = None

        communities_data = community.build_communities_payload(
            communities_strategy, strategy_results, detection_graph if detection_graph is not None else graph
        )
        community_table_data = None

        # Inside the staging folder, not the system temp: a run killed here leaves nothing that
        # Maintenance → Temporary files does not delete with the rest of exports/<name>.tmp/.
        with tempfile.TemporaryDirectory(prefix=".period-", dir=root_target) as tmp_dir:
            exporter.write_graph_files(
                graph_data,
                communities_data,
                measures_labels,
                channel_qs,
                graph_dir=tmp_dir,
                include_positions=do_graph or do_3dgraph,
                positions_3d=positions_3d,
                extra_positions=year_extra_positions or None,
                extra_positions_3d=year_extra_positions_3d or None,
            )
            exporter.write_meta_json(
                graph_dir=tmp_dir,
                project_title=project_title,
                edge_weight_strategy=edge_weight_strategy,
                start_date=start_date,
                end_date=end_date,
                total_nodes=n_nodes,
                total_edges=n_edges,
                community_distribution_threshold=options["community_distribution_threshold"],
                has_consensus_matrix=False,
                community_backbone_alpha=options.get("community_backbone_alpha") or 0.0,
            )
            community_table_data = community_stats.compute_community_metrics(
                graph_data,
                communities_data,
                graph,
                strategies,
                measures_labels=measures_labels,
                status_callback=None,
                channel_qs=channel_qs,
                start_date=start_date,
                end_date=end_date,
                selected_network_groups=selected_network_groups,
                detection_graph=detection_graph,
                environment_depth=options.get("environment_depth"),
            )
            if do_mrqap:
                year_mrqap = mrqap.compute_mrqap(graph, graph_data, permutations=mrqap_permutations)
                community_table_data["mrqap"] = year_mrqap
                exporter.write_mrqap_json(year_mrqap, tmp_dir)
            tables.write_network_metrics_json(community_table_data, strategies, graph_dir=tmp_dir)
            tables.write_community_metrics_json(community_table_data, strategies, graph_dir=tmp_dir)

            rob_payload: dict | None = None
            if do_robustness:
                rob_partitions = self._robustness_partitions(
                    communities_strategy, strategy_results, detection_graph if detection_graph is not None else graph
                )
                rob_payload = robustness.run_robustness(
                    graph,
                    partitions=rob_partitions or None,
                    config=robustness.RobustnessConfig(
                        alpha=robustness_alpha,
                        strategies=list(robustness_strategies) if robustness_strategies else None,
                        n_random_runs=robustness_runs,
                        n_null=robustness_null,
                        null_model=robustness_null_model,
                        seed=robustness_seed,
                        reach_sample=robustness_sample,
                        single_ties=options.get("backbone_single_ties") or robustness.SINGLE_TIES_DEFAULT,
                        # The α-grid and ban-replay are global-only diagnostics; per-year
                        # panels stay lean (the grid would multiply per-year cost by |grid|).
                    ),
                )
                _annotate_ban_wave_labels(rob_payload, communities_data)
                exporter.write_robustness_json(rob_payload, graph_dir=tmp_dir)

            if dominance_payload is not None:
                exporter.write_dominance_json(dominance_payload, graph_dir=tmp_dir)

            if do_interest_structural:
                year_window_filter = _date_window_filter(start_date, end_date)
                year_qs = Message.objects.alive().filter(**year_window_filter)
                year_score_map = scoring.score_messages_for_window(year_qs)
                year_int_payload = interest_structural.compute_interest_structural(
                    graph_data,
                    channel_dict,
                    community_strategy=_pick_interest_community_strategy(communities_strategy),
                    authority_key=_pick_interest_authority_key({i.measure for i in measure_instances}),
                    window_days=interest_window_days,
                    include_mentions=interest_include_mentions,
                    window_filter=year_window_filter,
                    interest_score_override=year_score_map,
                    environment_depth=options.get("environment_depth"),
                )
                exporter.write_interest_structural_json(year_int_payload, graph_dir=tmp_dir)

            if options.get("near_copy_edges"):
                exporter.write_near_copies_csv(graph, graph_data, os.path.join(tmp_dir, "data"))
            if options.get("image_copy_edges"):
                exporter.write_image_copies_csv(graph, graph_data, os.path.join(tmp_dir, "data"))
            if links_payload is not None:
                exporter.write_links_json(links_payload, graph_dir=tmp_dir)
            if audience_period is not None:
                exporter.write_audience_json(audience_period.payload, graph_dir=tmp_dir)
            year_data_dst = os.path.join(root_target, f"data_{period.key}")
            if os.path.exists(year_data_dst):
                shutil.rmtree(year_data_dst)
            shutil.move(os.path.join(tmp_dir, "data"), year_data_dst)

        # Per-year coordination layer: same thresholds as the full range, seeded
        # from the full-range coordination layout so years keep a stable
        # orientation (mirroring the reference-seeding scheme of the main map).
        # A period's ties are nearly always among the full range's, whose layout then covers
        # its channels. Not always: only a channel's earliest forward of an origin inside the
        # dates counts, so a re-share in step with another channel can make a tie in a period
        # that the full range, where the earlier share counts, does not have. Those channels
        # start from the Kamada-Kawai positions below.
        has_coordination = False
        coordination_nodes = 0
        coordination_ties = 0
        if do_coordination:
            coord_result = coordination.compute_coordination(
                [int(cid) for cid in channel_dict],
                start_date=start_date,
                end_date=end_date,
                window_seconds=coordination_window,
                min_events=coordination_min_events,
                environment_depth=options.get("environment_depth"),
                backbone_alpha=coordination_backbone_alpha or None,
                single_ties=options.get("backbone_single_ties") or robustness.SINGLE_TIES_DEFAULT,
            )
            if coord_result.edges:
                co_graph = coordination.build_nx_graph(coord_result, graph)
                co_iterations = layout.resolve_iterations(fa2_iterations, co_graph.number_of_nodes())
                ref = coord_reference_positions or {}
                if any(n not in ref for n in co_graph.nodes()):
                    kk = layout.kamada_kawai_positions(co_graph)
                    initial = {n: ref.get(n, kk[n]) for n in co_graph.nodes()}
                else:
                    initial = {n: ref[n] for n in co_graph.nodes()}
                co_positions = layout.forceatlas2_positions(co_graph, initial, co_iterations)
                if ref:
                    co_positions = layout.align_to_reference(co_positions, ref)
                co_positions_3d = None
                if do_coordination_3d:
                    ref_3d = coord_reference_positions_3d or {}
                    if any(n not in ref_3d for n in co_graph.nodes()):
                        kk_3d = layout.kamada_kawai_positions_3d(co_graph)
                        initial_3d = {n: ref_3d.get(n, kk_3d[n]) for n in co_graph.nodes()}
                    else:
                        initial_3d = {n: ref_3d[n] for n in co_graph.nodes()}
                    co_positions_3d = layout.forceatlas2_positions_3d(co_graph, initial_3d, co_iterations)
                coord_graph_data = exporter.build_coordination_graph_data(graph_data, coord_result, co_positions)
                exporter.write_coordination_files(
                    coord_graph_data,
                    co_positions_3d,
                    coordination.coordination_measures_labels(),
                    root_target,
                    communities_data=communities_data,
                    dir_name=f"data_coordination_{period.key}",
                )
                exporter.write_coordination_ties_csv(
                    coord_graph_data, coord_result, root_target, dir_name=f"data_coordination_{period.key}"
                )
                has_coordination = True
                coordination_nodes = len(coord_graph_data["nodes"])
                coordination_ties = len(coord_result.edges)

        # Per-year XLSX files are not written individually; data is returned so the
        # caller can assemble a single multi-sheet workbook for each table type.
        return {
            **period.as_dict(),
            "nodes": n_nodes,
            "edges": n_edges,
            "has_graph": True,
            "has_channel_html": True,
            "has_network_html": True,
            "has_community_html": True,
            "has_robustness": do_robustness and rob_payload is not None,
            "has_dominance": dominance_payload is not None,
            "has_links": links_payload is not None,
            "has_audience": audience_period is not None,
            "has_coordination": has_coordination,
            "coordination_nodes": coordination_nodes,
            "coordination_ties": coordination_ties,
            # {partition key: γ} for the CPM-family strategies (LEIDEN_CPM, LEIDEN_TEMPORAL) of this year.
            **({"community_resolutions": year_resolutions} if year_resolutions else {}),
            # {partition key: fit summary} for the stochastic strategies of this year (see community.detect).
            **({"community_fits": year_fits} if year_fits else {}),
            # Returned to the caller so it can assemble multi-sheet XLSX workbooks.
            "_xlsx_graph_data": graph_data if do_xlsx else None,
            "_xlsx_community_data": community_table_data if do_xlsx else None,
            "_xlsx_robustness_data": rob_payload if (do_xlsx and rob_payload is not None) else None,
            "_xlsx_dominance_data": dominance_payload if (do_xlsx and dominance_payload is not None) else None,
            "_xlsx_links_data": links_payload if (do_xlsx and links_payload is not None) else None,
            "_xlsx_audience_data": audience_period if do_xlsx else None,
            "_label_mixing": (community_table_data or {}).get("label_mixing"),
            "_dyad_wave": dyads.wave_of(period.key, graph) if do_dyadic_export else None,
        }

    def _resolve_options(self, options: dict[str, Any]) -> ResolvedOptions:
        """Parse CSV/date options into a typed bundle.

        A bare `python manage.py structural_analysis` (no flags) must do
        nothing. The CLI therefore does not consult `settings.SA_*` for a
        toggle left out — missing flags resolve to typed no-op literals (False
        for toggles, `[]` for lists, `""` for strings, `0` / `0.0` for
        numerics). Tuning constants whose feature is opted into elsewhere
        (Leiden CPM resolution, vacancy / robustness numerics,
        diffusion window) keep their hardcoded sensible
        defaults — they're parameters of features the user enables, not
        feature toggles themselves.

        A few values do read the config file when their flag is left out, and
        only these: the channel types, the edge-weight strategy, the palette and
        dead-leaves colour, the near-copy parameters and image-copy distance
        (`[edges]`), the single-tie rule of the backbones and the worker
        processes (`[computation]`), the vacancy candidates cap. Whatever a run
        reads, `summary.json` records it as resolved (docs/operations-defaults.md).

        Panel-driven runs are unaffected: the Operations panel emits
        explicit `--<flag>` / `--no-<flag>` for every checkbox (bool_explicit),
        so the form's state always rides through the args dict.
        """

        def _o(key: str, default: Any) -> Any:
            v = options[key]
            return v if v is not None else default

        self._check_numbers(options)
        start_date = self._parse_date(options["startdate"], "--startdate")
        end_date = self._parse_date(options["enddate"], "--enddate")
        if start_date and end_date and end_date < start_date:
            raise CommandError(f"--enddate ({end_date}) is before --startdate ({start_date}).")
        raw_community_strategies = _parse_csv(_o("community_strategies", ""))
        # An explicitly given --leiden-cpm-resolution seeds an explicit γ for a bare LEIDEN_CPM, and
        # so do the deprecated --leiden-coarse/fine-resolution flags for one release (coarse
        # preferred). With none of them a bare LEIDEN_CPM stays auto: γ = the network density of the
        # graph it runs on (key ``leiden_cpm``).
        leiden_cpm_resolution = _o("leiden_cpm_resolution", None)
        for legacy_flag in ("leiden_coarse_resolution", "leiden_fine_resolution"):
            if leiden_cpm_resolution is None:
                leiden_cpm_resolution = options.get(legacy_flag)
        # Parse into ordered StrategyInstance objects (handles ALL, keyword params, duplicate
        # detection); a bare LEIDEN_CPM inherits the explicit global γ above, if any.
        try:
            communities_strategy = community.parse_strategies(
                raw_community_strategies,
                defaults=(
                    {"LEIDEN_CPM": {"resolution": float(leiden_cpm_resolution)}}
                    if leiden_cpm_resolution is not None
                    else None
                ),
            )
        except ValueError as exc:
            raise CommandError(f"--community-strategies: {exc}") from exc
        raw_network_measures = _parse_csv(_o("measures", ""))
        # Parse into ordered MeasureInstance objects (handles ALL, keyword params, duplicate
        # detection). A paren-less DIFFUSIONLAG or UPTAKELAG inherits the global --diffusion-window as
        # its default parameter value.
        try:
            measure_instances = measures.parse_measures(
                raw_network_measures,
                defaults={
                    "DIFFUSIONLAG": {"window": _o("diffusion_window", 30)},
                    "UPTAKELAG": {"window": _o("diffusion_window", 30)},
                },
            )
        except ValueError as exc:
            raise CommandError(f"--measures: {exc}") from exc
        raw_network_stat_groups = _parse_csv(_o("network_stat_groups", ""))
        # ALL expands to every group but SIGNIFICANCE, which stays opt-in: "ALL,SIGNIFICANCE" asks for both.
        network_stat_groups = (
            [*measures.ALL_NETWORK_STAT_GROUPS, *(g for g in raw_network_stat_groups if g == "SIGNIFICANCE")]
            if "ALL" in raw_network_stat_groups
            else raw_network_stat_groups
        )
        channel_types_raw = options["channel_types"]
        # No --channel-types on a bare CLI run resolves to the built-in default rather than
        # an empty list, which channel_type_filter([]) would match against nothing (→ a
        # graph with no channels and the misleading "no relationships between channels").
        channel_types = (
            _parse_csv(channel_types_raw) if channel_types_raw is not None else list(settings.DEFAULT_CHANNEL_TYPES)
        )
        try:
            filter_labels = Label.parse_filter_labels(options["filter_labels"])
        except ValueError as e:
            raise CommandError(str(e)) from e
        environment_depth = self._resolve_environment_depth(options.get("environment_depth"))
        # Fall back to the config-derived strategy (settings.SA_EDGE_WEIGHT_STRATEGY) when
        # no --edge-weight-strategy is passed, then to the documented default. An empty
        # value would otherwise reach build_graph and silently zero every edge weight
        # (the PARTIAL_REFERENCES branch only fills referencing_counts for the exact token).
        edge_weight_strategy: str = _o("edge_weight_strategy", settings.SA_EDGE_WEIGHT_STRATEGY) or "PARTIAL_REFERENCES"
        # Near-copy edges: the toggle follows the factory-empty rule (a bare CLI run adds nothing), the
        # three parameters fall back to the config file so a hand-tuned threshold is honoured.
        include_near_copies = bool(_o("near_copy_edges", False))
        near_copy_threshold, near_copy_min_tokens, near_copy_shingle_size = self._resolve_near_copy_params(options)
        include_image_copies = bool(_o("image_copy_edges", False))
        image_copy_distance = self._resolve_image_copy_distance(options)
        _raw_vacancy = _o("vacancy_measures", "")
        raw_vacancy_measures = _parse_csv(_raw_vacancy) if _raw_vacancy else []
        selected_vacancy_measures = (
            set(vacancy_analysis.ALL_VACANCY_MEASURES) if "ALL" in raw_vacancy_measures else set(raw_vacancy_measures)
        )
        self._validate_settings(
            communities_strategy,
            measure_instances,
            network_stat_groups,
            channel_types,
            edge_weight_strategy,
            list(selected_vacancy_measures),
            do_interest_structural=_o("interest_structural", False),
            do_behavioural_equivalence=bool(_o("behavioural_equivalence", False)),
        )

        # Robustness strategies — parse, validate, expand ALL.
        _raw_rob = _o("robustness_strategies", "")
        _raw_rob_tokens = _parse_csv(_raw_rob) if _raw_rob else []
        if "ALL" in _raw_rob_tokens:
            robustness_strategies = list(robustness.ALL_STRATEGIES)
        else:
            robustness_strategies = [t.lower() for t in _raw_rob_tokens]
        for token in robustness_strategies:
            try:
                robustness.parse_strategy(token)
            except ValueError as exc:
                raise CommandError(f"--robustness-strategies: {exc}") from exc
        # Selecting strategies selects the analysis (the Operations panel emits
        # --robustness alongside the list for the same reason): validating a strategy
        # list and then silently discarding it would look like the analysis ran.
        # An explicit --robustness/--no-robustness still wins over the implication.
        if options["robustness"] is not None:
            do_robustness = options["robustness"]
        else:
            do_robustness = _o("robustness", False) or bool(robustness_strategies)
        if do_robustness and not robustness_strategies:
            robustness_strategies = list(robustness.DEFAULT_STRATEGIES)

        # Backbone α-sensitivity grid — parse the comma list to floats in [0, 1).
        _raw_alpha_grid = _o("robustness_alpha_grid", "")
        robustness_alpha_grid: list[float] = []
        for tok in _parse_csv(_raw_alpha_grid) if _raw_alpha_grid else []:
            try:
                a = float(tok)
            except ValueError as exc:
                raise CommandError(f"--robustness-alpha-grid: {tok!r} is not a number") from exc
            if not (0 <= a < 1):
                raise CommandError(f"--robustness-alpha-grid: values must be in [0, 1); got {a}")
            robustness_alpha_grid.append(a)

        # Timeline: a step (year / quarter / month) and an optional sliding window in months.
        timeline_step = _o("timeline_step", "none") or "none"
        timeline_window = _o("timeline_window", None) or None
        if timeline_window is not None and timeline_step == "none":
            raise CommandError("--timeline-window needs --timeline-step (year, quarter or month).")
        if timeline_step != "none":
            try:
                periods.validate(timeline_step, timeline_window)
            except ValueError as exc:
                raise CommandError(str(exc)) from exc
        disjoint_timeline = timeline_step != "none" and not periods.overlapping(timeline_step, timeline_window)

        # Ban-replay needs consecutive, disjoint timeline graphs; warn + skip without them
        # rather than silently producing an empty block.
        do_robustness_replay = bool(_o("robustness_replay", False))
        if do_robustness_replay and not disjoint_timeline:
            self.stdout.write(
                self.style.WARNING(
                    "--robustness-replay needs a timeline of disjoint periods (--timeline-step without "
                    "--timeline-window); ban-replay validation will be skipped."
                )
            )
            do_robustness_replay = False

        extra_layout_names = _parse_csv(_o("layouts_2d", ""))
        if "ALL" in extra_layout_names:
            extra_layout_names = sorted(layout.EXTRA_LAYOUT_CHOICES_2D)
        # Reject unknown tokens like every other token flag — silently filtering a
        # misspelled layout would just drop it from the export's layout switcher.
        _unknown_2d = [n for n in extra_layout_names if n not in layout.EXTRA_LAYOUT_CHOICES_2D]
        if _unknown_2d:
            raise CommandError(
                f"--layouts-2d: unknown layout(s) {', '.join(_unknown_2d)}. "
                f"Choose from {sorted(layout.EXTRA_LAYOUT_CHOICES_2D)} or ALL."
            )

        extra_layout_names_3d = _parse_csv(_o("layouts_3d", ""))
        if "ALL" in extra_layout_names_3d:
            extra_layout_names_3d = sorted(layout.EXTRA_LAYOUT_CHOICES_3D)
        _unknown_3d = [n for n in extra_layout_names_3d if n not in layout.EXTRA_LAYOUT_CHOICES_3D]
        if _unknown_3d:
            raise CommandError(
                f"--layouts-3d: unknown layout(s) {', '.join(_unknown_3d)}. "
                f"Choose from {sorted(layout.EXTRA_LAYOUT_CHOICES_3D)} or ALL."
            )

        # Community-detection backbone — 0 disables; α in (0, 1) filters. 1 keeps every edge
        # (the disparity test is a strict <), so it is rejected as a likely typo rather than
        # silently running an unfiltered "backbone".
        community_backbone_alpha = _o("community_backbone_alpha", 0.0)
        if not (0.0 <= community_backbone_alpha < 1.0):
            raise CommandError(
                f"--community-backbone-alpha must be 0 (off) or in (0, 1); got {community_backbone_alpha!r}."
            )

        # LEIDEN_TEMPORAL couples consecutive timeline slices — without a timeline of disjoint periods there
        # is nothing to couple, so fail before any heavy work rather than in the export phase.
        if any(i.name == "LEIDEN_TEMPORAL" for i in communities_strategy) and not disjoint_timeline:
            raise CommandError(
                "LEIDEN_TEMPORAL requires a timeline of disjoint periods (--timeline-step year, quarter or month, "
                "without --timeline-window): it couples consecutive slices into one temporal partition. Enable the "
                "timeline, or drop the strategy."
            )

        # Coordination analysis — plain numeric parameters of an opt-in feature.
        coordination_window = _o("coordination_window", coordination.DEFAULT_WINDOW_SECONDS)
        coordination_min_events = _o("coordination_min_events", coordination.DEFAULT_MIN_EVENTS)
        if coordination_window < 1:
            raise CommandError("--coordination-window must be at least 1 second.")
        if coordination_min_events < 1:
            raise CommandError("--coordination-min-events must be at least 1.")
        # As --community-backbone-alpha: 0 disables, α in (0, 1) filters, 1 would keep every tie.
        coordination_backbone_alpha = _o("coordination_backbone_alpha", 0.0)
        if not (0.0 <= coordination_backbone_alpha < 1.0):
            raise CommandError(
                f"--coordination-backbone-alpha must be 0 (off) or in (0, 1); got {coordination_backbone_alpha!r}."
            )

        vertical = _o("vertical_layout", False)
        export_name = re.sub(r"[^\w\-]", "-", (options.get("name") or "").strip()).strip("-")
        if not export_name:
            export_name = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")

        try:
            public_url = publication.normalise_public_url(options.get("public_url"))
        except ValueError as exc:
            raise CommandError(f"--public-url: {exc}") from exc

        # An explicit --community-palette wins; otherwise fall back to the config-derived
        # palette (and its reversed flag). A bare CLI run with no config would otherwise
        # resolve to "" and reach community.detect() as "palette '' not found".
        palette_opt = options["community_palette"]
        if palette_opt is not None:
            raw_palette = palette_opt
            reversed_default = False
        else:
            raw_palette = settings.COMMUNITY_PALETTE
            reversed_default = settings.COMMUNITY_PALETTE_REVERSED
        if raw_palette == "ORGANIZATION":
            # "ORGANIZATION" is an accepted alias for the vaporwave-reversed default;
            # map it explicitly here so a CLI override of "ORGANIZATION" works.
            raw_palette = "vaporwave"
            reversed_default = True
        elif not raw_palette:
            # Neither a flag nor a config palette: documented default — vaporwave,
            # reversed so the most-vivid colours land on the largest communities.
            raw_palette = "vaporwave"
            reversed_default = True
        if raw_palette and not is_known_palette(raw_palette):
            raise CommandError(
                f"Unknown --community-palette: {raw_palette!r}. Pick a name from the pypalettes catalogue."
            )
        community_palette = raw_palette
        community_palette_reversed = _o("community_palette_reversed", reversed_default)

        saved_calibration, calibration_values = self._resolve_calibration(options.get("calibration"))
        # A calibration is saved for a timeline: its values were checked on the networks of that timeline's
        # periods (or on the whole range alone). With another timeline the run says so, and goes on only when
        # told to: the Operations panel asks, the command line takes --confirm-calibration.
        calibration_other_timeline = ""
        if saved_calibration is not None and not saved_calibration.fits_timeline(timeline_step, timeline_window):
            calibration_other_timeline = (
                f"The calibration '{saved_calibration.name}' was saved for {saved_calibration.timeline}; this "
                f"analysis runs with {calibration.timeline_label(timeline_step, timeline_window)}: its values were "
                "not checked on these networks."
            )
            if not options.get("confirm_calibration"):
                raise CommandError(
                    f"{calibration_other_timeline} Check them for this timeline (python manage.py calibrate "
                    "--calibration NAME --timeline-step …), or pass --confirm-calibration to run with it as it is."
                )
        return ResolvedOptions(
            do_graph=_o("graph", False),
            do_3dgraph=_o("graph_3d", False),
            do_html=_o("html", False),
            do_xlsx=_o("xlsx", False),
            do_gexf=_o("gexf", False),
            do_graphml=_o("graphml", False),
            do_csv=_o("csv", False),
            do_consensus_matrix=_o("consensus_matrix", False),
            do_structural_similarity=_o("structural_similarity", False),
            do_behavioural_equivalence=_o("behavioural_equivalence", False),
            do_dominance=_o("dominance", False),
            dominance_min_events=max(int(_o("dominance_min_events", 3) or 0), 1),
            dominance_permutations=max(int(_o("dominance_permutations", 200) or 0), 0),
            do_mrqap=_o("mrqap", False),
            mrqap_permutations=max(int(_o("mrqap_permutations", mrqap.MRQAP_PERMUTATIONS_DEFAULT) or 0), 0),
            do_dyadic_export=_o("dyadic_export", False),
            do_event_impact=_o("event_impact", False),
            do_links=_o("links", False),
            colinking_fixed_degrees=bool(_o("colinking_fixed_degrees", False)),
            do_audience=_o("audience", True),
            do_activity=_o("activity", True),
            event_window_weeks=max(
                int(_o("event_window_weeks", event_impact.EVENT_WINDOW_WEEKS_DEFAULT) or 0),
                event_impact.MIN_WEEKS_PER_SIDE,
            ),
            seo=_o("seo", False),
            public_url=public_url,
            vertical_layout=vertical,
            target_layout=layout.LAYOUT_VERTICAL if vertical else layout.LAYOUT_HORIZONTAL,
            fa2_iterations=_o("fa2_iterations", ""),
            extra_layout_names=extra_layout_names,
            extra_layout_names_3d=extra_layout_names_3d,
            start_date=start_date,
            end_date=end_date,
            draw_dead_leaves=_o("draw_dead_leaves", False),
            dead_leaves_color=options.get("dead_leaves_color") or "",
            community_palette=community_palette,
            community_palette_reversed=community_palette_reversed,
            include_mentions=_o("include_mentions", False),
            include_self_references=_o("include_self_references", False),
            include_near_copies=include_near_copies,
            near_copy_threshold=near_copy_threshold,
            near_copy_min_tokens=near_copy_min_tokens,
            near_copy_shingle_size=near_copy_shingle_size,
            include_image_copies=include_image_copies,
            image_copy_distance=image_copy_distance,
            include_lost=_o("include_lost", False),
            include_private=_o("include_private", False),
            channel_types=channel_types,
            filter_labels=filter_labels,
            environment_depth=environment_depth,
            edge_weight_strategy=edge_weight_strategy,
            communities_strategy=communities_strategy,
            strategies_lower=[inst.key for inst in communities_strategy],
            community_backbone_alpha=community_backbone_alpha,
            measure_instances=measure_instances,
            selected_network_groups=frozenset(network_stat_groups),
            diffusion_window=_o("diffusion_window", 30),
            leiden_cpm_resolution=leiden_cpm_resolution,
            community_distribution_threshold=_o("community_distribution_threshold", 0),
            timeline_step=timeline_step,
            timeline_window=timeline_window,
            selected_vacancy_measures=selected_vacancy_measures,
            vacancy_months_before=_o("vacancy_months_before", 12),
            vacancy_months_after=_o("vacancy_months_after", 24),
            vacancy_max_candidates=_o("vacancy_max_candidates", vacancy_analysis.configured_max_candidates()),
            vacancy_lost_channels=bool(_o("vacancy_lost_channels", False)),
            do_robustness=do_robustness,
            robustness_alpha=_o("robustness_alpha", 0.05),
            robustness_strategies=robustness_strategies,
            robustness_runs=_o("robustness_runs", 100),
            robustness_null=_o("robustness_null", 20),
            robustness_null_model=_o("robustness_null_model", "configuration"),
            backbone_single_ties=_o("backbone_single_ties", None)
            or getattr(settings, "SA_BACKBONE_SINGLE_TIES", robustness.SINGLE_TIES_DEFAULT),
            robustness_seed=_o("robustness_seed", 42),
            robustness_sample=_o("robustness_sample", 500),
            robustness_alpha_grid=robustness_alpha_grid,
            do_robustness_replay=do_robustness_replay,
            do_interest_structural=_o("interest_structural", False),
            interest_window_days=_o("interest_window_days", 30),
            interest_include_mentions=_o("interest_include_mentions", False),
            do_coordination_2d=_o("coordination_2d", False),
            do_coordination_3d=_o("coordination_3d", False),
            coordination_window=coordination_window,
            coordination_min_events=coordination_min_events,
            coordination_backbone_alpha=coordination_backbone_alpha,
            export_name=export_name,
            jobs=self._resolve_jobs(options.get("jobs")),
            calibration_name=saved_calibration.name if saved_calibration else "",
            calibration_description=saved_calibration.description if saved_calibration else "",
            calibration_values=calibration_values,
            calibration_timeline_step=saved_calibration.timeline_step if saved_calibration else "none",
            calibration_timeline_window=saved_calibration.timeline_window if saved_calibration else None,
            calibration_other_timeline=calibration_other_timeline,
        )

    #: The worker processes of the run (--jobs). None outside handle(): everything in this process.
    _workers = workers.Workers(1)

    def handle(self, *args: Any, **options: Any) -> None:
        # Route logger.warning/error lines (exporter, interest_structural, …)
        # through self.style so they carry severity colour in the Operations panel.
        with styled_warning_logs(self.style), contextlib.ExitStack() as held:
            self._held = held  # _handle enters the export's lock here once it knows the name
            self._handle(*args, **options)

    def _handle(self, *args: Any, **options: Any) -> None:
        opts = self._resolve_options(options)
        # Patch options dict so _run_period_export and _compute_communities (which still
        # take a plain dict) see the resolved values.
        options.update(opts.to_options_dict())

        # Bare-CLI no-op: every output / measure / strategy / network stat /
        # vacancy / robustness toggle is off. Bail out before building the
        # graph so a flag-less invocation does literally nothing.
        if not any(
            (
                opts.do_graph,
                opts.do_3dgraph,
                opts.do_html,
                opts.do_xlsx,
                opts.do_gexf,
                opts.do_graphml,
                opts.do_csv,
                opts.do_consensus_matrix,
                opts.do_structural_similarity,
                opts.do_behavioural_equivalence,
                opts.measure_instances,
                opts.communities_strategy,
                opts.selected_network_groups,
                opts.selected_vacancy_measures,
                opts.do_robustness,
                opts.do_interest_structural,
                opts.do_coordination,
                opts.do_dominance,
                opts.do_mrqap,
                opts.do_dyadic_export,
                opts.do_event_impact,
            )
        ):
            self.stdout.write(
                "Nothing to do — no outputs, measures, communities, network stats, "
                "vacancy measures, or robustness were requested. Pass at least one flag."
            )
            return

        # The values of the run's calibration stand in for Pulpit's own from here to the end of the run (the
        # modules read them when they compute), and are put back when handle() ends.
        if opts.calibration_name:
            self._held.enter_context(calibration.applied(opts.calibration_values))
            self.stdout.write(
                f"Calibration '{opts.calibration_name}': {calibration.describe(opts.calibration_values)}."
            )
            if opts.calibration_other_timeline:
                self.stdout.write(self.style.WARNING(f"Warning: {opts.calibration_other_timeline}"))

        # One thread for the mathematical libraries, in this process and in the workers it starts: already so
        # when the run comes through manage.py, made so here for a run that does not.
        workers.one_thread_each()
        workers.hold_loaded_libraries()
        # The worker processes the run's independent computations are handed to (network.workers). They take
        # the calibration's values too: those are set in this process only. Stopped when handle() ends.
        self._workers = self._held.enter_context(workers.Workers(opts.jobs, calibration_values=opts.calibration_values))
        if self._workers.spread:
            self.stdout.write(f"Worker processes: {opts.jobs}.")

        # exports/<name>.tmp/ and .old/ belong to this run until it ends: Maintenance → Temporary
        # files keeps them, and a second run of the same name stops here instead of trampling them.
        try:
            self._held.enter_context(export_in_progress(opts.export_name))
        except LockHeldError as e:
            raise CommandError(
                f"Another analysis is writing exports/{opts.export_name}/: wait for it to end or choose another name."
            ) from e

        self.stdout.write("Create graph … ", ending="")
        self.stdout.flush()
        try:
            graph, channel_dict, edge_list, channel_qs = graph_builder.build_graph(
                start_date=opts.start_date, end_date=opts.end_date, **opts.graph_arguments()
            )
        except ValueError as e:
            raise CommandError(str(e)) from e
        self.stdout.write(f"{len(graph.nodes)} nodes, {len(graph.edges)} edges")
        if opts.include_near_copies:
            links = graph.graph.get("near_copies") or []
            cross = sum(1 for link in links if not link.is_self_copy)
            self.stdout.write(
                f"- near-copies read as citations: {cross} cross-channel, {len(links) - cross} self "
                f"(Jaccard ≥ {opts.near_copy_threshold:g}, ≥ {opts.near_copy_min_tokens} tokens)"
            )
        if opts.include_image_copies:
            links = graph.graph.get("image_copies") or []
            cross = sum(1 for link in links if not link.is_self_copy)
            self.stdout.write(
                f"- image copies read as citations: {cross} cross-channel, {len(links) - cross} self "
                f"(pHash distance ≤ {opts.image_copy_distance})"
            )
        self.stdout.flush()

        # The layouts read the graph alone, so with worker processes they are handed out now and taken where
        # they are drawn, after the communities: the maps (seed and ForceAtlas2 in one computation each) and
        # every extra layout that needs nothing else.
        map_tasks: dict[int, workers.Task] = {}
        extra_tasks: dict[int, dict[str, workers.Task]] = {2: {}, 3: {}}
        if self._workers.spread and (opts.do_graph or opts.do_3dgraph):
            iterations = layout.resolve_iterations(opts.fa2_iterations, graph.number_of_nodes())
            map_tasks[2] = self._workers.submit(layout.map_positions, graph, iterations)
            if opts.do_3dgraph:
                map_tasks[3] = self._workers.submit(layout.map_positions_3d, graph, iterations)
            if opts.do_graph:
                extra_tasks[2] = _extra_layout_tasks(self._workers, graph, opts.extra_layout_names, 2)
            if opts.do_3dgraph:
                extra_tasks[3] = _extra_layout_tasks(self._workers, graph, opts.extra_layout_names_3d, 3)
        # The Kamada-Kawai seed of each map, kept: it is the KAMADA_KAWAI extra layout of the same graph.
        map_seeds: dict[int, dict] = {}
        # The robustness battery begins here too. Its attack curves read the graph alone and are nearly all
        # of its cost: handed out behind everything else, they take the workers the run does not need for
        # anything sooner, and what the battery reads of the communities is computed where it is written.
        robustness_battery: "robustness.Battery | None" = None
        if self._workers.spread and opts.do_robustness:
            robustness_battery = robustness.Battery(graph, self._robustness_config(opts), pool=self._workers)
        # So does the activity over time: it reads the graph's channels and the database.
        activity_task: "workers.Task | None" = None
        if self._workers.spread and opts.do_activity:
            activity_task = self._workers.submit(activity_layer.compute_activity, graph, opts.start_date, opts.end_date)

        # LEIDEN_TEMPORAL is precomputed over every timeline year at once (its whole point is
        # coupling the slices), then applied by lookup — the plurality summary on this full-range
        # pass, each year's slice map inside the timeline loop below.
        temporal_instances = [i for i in opts.communities_strategy if i.name == "LEIDEN_TEMPORAL"]
        temporal_results: dict[str, tuple] = {}
        if temporal_instances:
            temporal_results = self._compute_temporal_partitions(opts, temporal_instances)

        # γ each CPM-family partition ran with (bare LEIDEN_CPM / LEIDEN_TEMPORAL resolve it from the
        # graph's density), written to summary.json so the run records the resolution actually used.
        community_resolutions: dict[str, Any] = {}
        # Fit summary of each stochastic partition (best of N seeded fits and how far they agree), written to
        # summary.json and PARAMETERS.md so the export records how reproducible every partition is.
        community_fits: dict[str, Any] = {}
        strategy_results, detection_graph = self._compute_communities(
            graph,
            channel_dict,
            edge_list,
            opts.communities_strategy,
            options,
            temporal_results=temporal_results,
            resolutions_out=community_resolutions,
            fits_out=community_fits,
        )
        # Values resolved along the way, recorded in PARAMETERS.md next to the options behind them.
        run_facts = parameters.RunFacts(
            nodes=len(graph.nodes),
            edges=len(graph.edges),
            community_resolutions=community_resolutions,
            community_fits=community_fits,
        )
        # With the communities known, what waits only for them is handed to the worker processes and taken
        # where a single process computes it: the random networks behind the community metrics (the
        # modularity tests and the label flows).
        need_community_metrics = opts.do_html or opts.do_xlsx or opts.do_consensus_matrix
        null_cache: "dict | None" = None
        label_mixing_handed: Any = None
        if self._workers.spread:
            if need_community_metrics:
                null_cache = community_stats.hand_out_modularity_tests(
                    self._workers, opts.strategies_lower, graph, detection_graph
                )
                if opts.selected_network_groups is None or "HOMOPHILY" in opts.selected_network_groups:
                    label_mixing_handed = label_mixing.hand_out(self._workers, graph)
        positions, positions_3d = self._compute_layout(
            graph,
            opts.do_graph,
            opts.do_3dgraph,
            opts.fa2_iterations,
            opts.target_layout,
            map_tasks=map_tasks,
            seeds_out=map_seeds,
        )
        if opts.do_graph or opts.do_3dgraph:
            run_facts.fa2_iterations = layout.resolve_iterations(opts.fa2_iterations, graph.number_of_nodes())

        fa2_in_2d = opts.do_graph and "FA2" in opts.extra_layout_names
        fa2_in_3d = opts.do_3dgraph and "FA2" in opts.extra_layout_names_3d

        def _progress_2d(name: str) -> None:
            self.stdout.write(f"- {name.lower()} … ", ending="")
            self.stdout.flush()

        extra_positions: dict[str, dict] = {}
        if opts.do_graph and opts.extra_layout_names:
            non_fa2 = [n for n in opts.extra_layout_names if n != "FA2"]
            if non_fa2:
                self.stdout.write("\nCompute extra 2D layouts")
                extra_positions = _compute_extra_layouts(
                    graph,
                    non_fa2,
                    dim=2,
                    strategy_results=strategy_results,
                    on_progress=_progress_2d,
                    known={"KAMADA_KAWAI": map_seeds[2]} if 2 in map_seeds else None,
                    tasks=extra_tasks[2],
                )
                self.stdout.write("done")

        extra_positions_3d: dict[str, dict] = {}
        if opts.do_3dgraph and opts.extra_layout_names_3d:
            non_fa2_3d = [n for n in opts.extra_layout_names_3d if n != "FA2"]
            if non_fa2_3d:
                self.stdout.write("\nCompute extra 3D layouts")
                extra_positions_3d = _compute_extra_layouts(
                    graph,
                    non_fa2_3d,
                    dim=3,
                    on_progress=_progress_2d,
                    known={"KAMADA_KAWAI": map_seeds[3]} if 3 in map_seeds else None,
                    tasks=extra_tasks[3],
                )
                self.stdout.write("done")

        self.stdout.write("\nBuild graph data … ", ending="")
        self.stdout.flush()
        graph_data = exporter.build_graph_data(graph, positions)
        self.stdout.write("done")
        measures_labels = self._compute_measures(
            graph,
            graph_data,
            channel_dict,
            opts.measure_instances,
            opts.start_date,
            opts.end_date,
            opts.do_graph,
            opts.do_3dgraph,
            strategy_instances=opts.communities_strategy,
            environment_depth=opts.environment_depth,
            notes_out=run_facts.measure_notes,
            roles_out=run_facts.module_roles,
        )

        # The dyadic regression reads the graph and the channels' own figures, all there by now: handed to a
        # worker process here, taken where it is written.
        mrqap_task: "workers.Task | None" = None
        if self._workers.spread and opts.do_mrqap:
            mrqap_task = self._workers.submit(
                mrqap.design_and_mrqap, graph, graph_data, permutations=opts.mrqap_permutations
            )

        # Dominance runs on the finished graph_data (it reads the channel labels) and before the
        # exports so its SpringRank score joins measures_labels — a sizeable column in the channel
        # table, the map's size-by menu, CSV/XLSX and GEXF/GraphML.
        global_dominance_payload: dict | None = None
        if opts.do_dominance:
            self.stdout.write("- dominance (SpringRank, dependences, hierarchy tests) … ", ending="")
            self.stdout.flush()
            global_dominance_payload = dominance.compute_dominance(
                graph,
                graph_data,
                min_events=opts.dominance_min_events,
                permutations=opts.dominance_permutations,
            )
            measures_labels += dominance.inject_node_scores(graph_data, global_dominance_payload)
            self.stdout.write("done")

        # The outbound-link layer's per-channel measures join measures_labels like the dominance score.
        global_links_payload: dict | None = None
        if opts.do_links:
            self.stdout.write("- outbound links (sites, categories, co-linking) … ", ending="")
            self.stdout.flush()
            global_links_payload = link_layer.compute_links(
                graph,
                graph_data,
                start_date=opts.start_date,
                end_date=opts.end_date,
                environment_depth=opts.environment_depth,
                colinking_fixed_degrees=opts.colinking_fixed_degrees,
                pool=self._workers,
            )
            measures_labels += link_layer.inject_node_scores(graph_data, global_links_payload)
            summary = global_links_payload["summary"]
            colinking = global_links_payload["colinking"]
            fixed = colinking.get("fixed")
            self.stdout.write(
                f"{summary['sites']} sites over {summary['linking_messages']} messages "
                f"({colinking['validated']} validated co-linking pairs"
                + (f"; {fixed['validated']} against fixed degrees, on {fixed['graphs']} random graphs" if fixed else "")
                + ")"
            )

        # The Audience page's sections over the export's own scope (observed in-target channels, its dates).
        audience_result: audience_layer.AudienceExport | None = None
        if opts.do_audience:
            self.stdout.write("- audience (commenters) … ", ending="")
            self.stdout.flush()
            audience_result = audience_layer.compute_audience(
                graph, graph_data, start_date=opts.start_date, end_date=opts.end_date
            )
            run_facts.audience_commenters = audience_result.payload["participation"]["overall"]["accounts"]
            if audience_result.has_data:
                coverage = audience_result.payload["coverage"]
                self.stdout.write(
                    f"{audience_result.payload['participation']['overall']['accounts']} commenters on "
                    f"{coverage['channels_with_comments']} of {coverage['scope_channels']} channels"
                )
            else:
                self.stdout.write(self.style.WARNING("skipped (no reply in scope — crawl with --fetch-replies)"))
                audience_result = None

        # The home page's monthly charts and totals over the same scope.
        activity_result: activity_layer.ActivityExport | None = None
        if opts.do_activity:
            self.stdout.write("- activity over time … ", ending="")
            self.stdout.flush()
            activity_result = (
                activity_task.result()
                if activity_task is not None
                else activity_layer.compute_activity(graph, opts.start_date, opts.end_date)
            )
            if activity_result.has_data:
                run_facts.activity_months = len(activity_result.payload["months"])
                self.stdout.write(
                    f"{run_facts.activity_months} months, {len(activity_result.payload['views']) - 1} label groups"
                )
            else:
                run_facts.activity_months = 0
                self.stdout.write(self.style.WARNING("skipped (no message in scope)"))
                activity_result = None

        _final_target = str(Path(settings.BASE_DIR) / "exports" / opts.export_name)
        # All writes go to the staging directory; it is renamed to _final_target only after
        # write_summary_json completes, making every live export atomically consistent.
        root_target = _final_target + ".tmp"
        _old_target = _final_target + ".old"
        # Crash-window recovery: a run killed between _atomic_publish's two renames
        # leaves no live directory while the previous good export survives as .old.
        # Restore it before any cleanup — deleting it here (and then failing later,
        # e.g. on an empty graph) would permanently lose the only published copy.
        if not os.path.isdir(_final_target) and os.path.isdir(_old_target):
            os.rename(_old_target, _final_target)
        shutil.rmtree(root_target, ignore_errors=True)  # clean up any interrupted previous run
        shutil.rmtree(_old_target, ignore_errors=True)  # clean up any orphaned backup
        project = Project.load()
        project_title: str = project.title
        self.stdout.write("Build communities data … ", ending="")
        self.stdout.flush()
        communities_data = community.build_communities_payload(
            opts.communities_strategy, strategy_results, detection_graph if detection_graph is not None else graph
        )
        self.stdout.write("done")
        strategies = opts.strategies_lower

        # The shared assets (css/, js/, logo, icon) are copied into every export: the landing page is always
        # written and every page reads them. The map pages are copied only when their map is written.
        exporter.ensure_graph_root(root_target)

        if opts.do_graph or opts.do_3dgraph or opts.do_coordination:
            self.stdout.write("\nGenerate map")
            self.stdout.write("- config files")
            if opts.do_graph or opts.do_3dgraph:
                exporter.apply_robots_to_graph_html(
                    root_target,
                    opts.seo,
                    project_title=project_title,
                    include_2d=opts.do_graph,
                    include_3d=opts.do_3dgraph,
                    vertical_layout=opts.vertical_layout,
                    extra_layouts=(["fa2"] if fa2_in_2d else []) + list(extra_positions.keys()),
                    extra_layouts_3d=(["fa2"] if fa2_in_3d else []) + list(extra_positions_3d.keys()),
                    node_count=len(graph_data.get("nodes", [])),
                    edge_count=len(graph_data.get("edges", [])),
                    # Real names for the manual LABELGROUP<id> colour-by options in the viewer.
                    strategy_labels=community.labelgroup_display_labels(),
                )

        self.stdout.write("- data files")
        exporter.write_graph_files(
            graph_data,
            communities_data,
            measures_labels,
            channel_qs,
            graph_dir=root_target,
            include_positions=opts.do_graph or opts.do_3dgraph,
            positions_3d=positions_3d,
            extra_positions=extra_positions or None,
            extra_positions_3d=extra_positions_3d or None,
        )
        exporter.write_meta_json(
            graph_dir=root_target,
            project_title=project_title,
            edge_weight_strategy=opts.edge_weight_strategy,
            start_date=opts.start_date,
            end_date=opts.end_date,
            total_nodes=len(graph.nodes),
            total_edges=len(graph.edges),
            community_distribution_threshold=opts.community_distribution_threshold,
            has_consensus_matrix=opts.do_consensus_matrix,
            community_backbone_alpha=opts.community_backbone_alpha,
        )

        # Dyadic regression: computed before the community metrics so the network table's JSON and XLSX carry it.
        mrqap_design: "mrqap.Design | str | None" = None
        mrqap_payload: dict | None = None
        if opts.do_mrqap:
            self.stdout.write("- dyadic regression (MRQAP) … ", ending="")
            self.stdout.flush()
            if mrqap_task is not None:
                mrqap_design, mrqap_payload = mrqap_task.result()
            else:
                mrqap_design = mrqap.build_design(graph, graph_data)
                mrqap_payload = mrqap.compute_mrqap(
                    graph, graph_data, permutations=opts.mrqap_permutations, design=mrqap_design
                )
            if mrqap_payload["skipped"]:
                self.stdout.write(self.style.WARNING(f"skipped ({mrqap_payload['skipped']})"))
            else:
                self.stdout.write("done")
            exporter.write_mrqap_json(mrqap_payload, root_target)

        community_table_data: dict | None = None
        if need_community_metrics:
            self.stdout.write("- community metrics")
            _steps = ["network"] + strategies
            _step_iter = iter(_steps)
            next(_step_iter)  # skip "network"; already announced below

            def _on_metrics_step(label: str) -> None:
                self.stdout.write("done")
                next_label = next(_step_iter, None)
                if next_label is not None:
                    sd = communities_data.get(next_label)
                    n = len(sd.get("groups") or []) if sd else 0
                    self.stdout.write(f"  - {next_label} ({n} communities) … ", ending="")
                    self.stdout.flush()

            self.stdout.write("  - network … ", ending="")
            self.stdout.flush()
            community_table_data = community_stats.compute_community_metrics(
                graph_data,
                communities_data,
                graph,
                strategies,
                measures_labels=measures_labels,
                status_callback=_on_metrics_step,
                channel_qs=channel_qs,
                start_date=opts.start_date,
                end_date=opts.end_date,
                selected_network_groups=opts.selected_network_groups,
                detection_graph=detection_graph,
                environment_depth=opts.environment_depth,
                null_cache=null_cache,
                label_mixing_handed=label_mixing_handed,
            )
            if mrqap_payload is not None:
                community_table_data["mrqap"] = mrqap_payload
            tables.write_network_metrics_json(community_table_data, strategies, graph_dir=root_target)
            tables.write_community_metrics_json(community_table_data, strategies, graph_dir=root_target)
        if opts.do_html:
            self.stdout.write("- table (html)")
            tables.write_table_html(
                graph_data,
                output_filename=os.path.join(root_target, "channel_table.html"),
                seo=opts.seo,
                project_title=project_title,
            )
            self.stdout.write("- network table (html)")
            tables.write_network_table_html(
                output_filename=os.path.join(root_target, "network_table.html"),
                seo=opts.seo,
                project_title=project_title,
            )
            self.stdout.write("- community table (html)")
            tables.write_community_table_html(
                output_filename=os.path.join(root_target, "community_table.html"),
                seo=opts.seo,
                project_title=project_title,
            )
        # XLSX written after the timeline loop so year sheets can be included.

        if opts.do_consensus_matrix:
            self.stdout.write("- consensus matrix (html)")
            tables.write_consensus_matrix_html(
                output_filename=os.path.join(root_target, "consensus_matrix.html"),
                seo=opts.seo,
                project_title=project_title,
            )

        if opts.do_structural_similarity:
            self.stdout.write("- structural equivalence (html + json)")
            os.makedirs(root_target, exist_ok=True)
            sim_data = community_stats._compute_structural_equivalence(graph, graph_data, measures_labels)
            if sim_data is not None:
                tables.write_structural_equivalence_json(sim_data, root_target)
            tables.write_structural_equivalence_html(
                output_filename=os.path.join(root_target, "structural_equivalence.html"),
                seo=opts.seo,
                project_title=project_title,
            )

        if opts.do_behavioural_equivalence:
            self.stdout.write("- behavioural equivalence (html + json)")
            os.makedirs(root_target, exist_ok=True)
            beh_data = community_stats._compute_behavioural_equivalence(graph_data, measures_labels)
            if beh_data is not None:
                tables.write_behavioural_equivalence_json(beh_data, root_target)
            tables.write_behavioural_equivalence_html(
                output_filename=os.path.join(root_target, "behavioural_equivalence.html"),
                seo=opts.seo,
                project_title=project_title,
            )

        if opts.do_dominance and global_dominance_payload is not None:
            self.stdout.write("- dominance (json" + (" + html" if opts.do_html else "") + ")")
            os.makedirs(root_target, exist_ok=True)
            exporter.write_dominance_json(global_dominance_payload, root_target)
            if opts.do_html:
                tables.write_dominance_html(
                    output_filename=os.path.join(root_target, "dominance.html"),
                    seo=opts.seo,
                    project_title=project_title,
                )
            if opts.do_csv:
                exporter.write_dominance_csv(global_dominance_payload, root_target)

        if opts.do_links and global_links_payload is not None:
            self.stdout.write("- outbound links (json" + (" + html" if opts.do_html else "") + ")")
            exporter.write_links_json(global_links_payload, root_target)
            if opts.do_html:
                tables.write_links_html(
                    output_filename=os.path.join(root_target, "links.html"),
                    seo=opts.seo,
                    project_title=project_title,
                )
            if opts.do_csv:
                exporter.write_channel_sites_csv(global_links_payload, root_target)

        if audience_result is not None:
            self.stdout.write("- audience (json" + (" + html" if opts.do_html else "") + ")")
            exporter.write_audience_json(audience_result.payload, root_target)
            if opts.do_html:
                tables.write_audience_html(
                    output_filename=os.path.join(root_target, "audience.html"),
                    seo=opts.seo,
                    project_title=project_title,
                )
            if opts.do_csv:
                exporter.write_audience_csv(audience_result, root_target)

        if activity_result is not None:
            self.stdout.write("- activity (json" + (" + html" if opts.do_html else "") + ")")
            exporter.write_activity_json(activity_result.payload, root_target)
            if opts.do_html:
                tables.write_activity_html(
                    output_filename=os.path.join(root_target, "activity.html"),
                    seo=opts.seo,
                    project_title=project_title,
                )
            if opts.do_csv:
                exporter.write_activity_csv(activity_result, root_target)

        if opts.do_graph or opts.do_3dgraph or opts.do_coordination:
            self.stdout.write("- media")
            exporter.copy_channel_media(channel_qs, root_target)

        if opts.do_gexf:
            self.stdout.write("- gexf")
            os.makedirs(root_target, exist_ok=True)
            exporter.write_gexf(graph, graph_data, os.path.join(root_target, "network.gexf"))

        if opts.do_graphml:
            self.stdout.write("- graphml")
            os.makedirs(root_target, exist_ok=True)
            exporter.write_graphml(graph, graph_data, os.path.join(root_target, "network.graphml"))

        if opts.do_csv:
            self.stdout.write("- csv")
            os.makedirs(root_target, exist_ok=True)
            exporter.write_csv(graph_data, edge_list, measures_labels, strategies, root_target)

        # The project's scope decisions (notes and review flags) travel with every export, as they stand now, in
        # scope.csv only: a record of the project, never a channel table nor a dataset download.
        scope_table = exporter.scope_table(node["id"] for node in graph_data["nodes"])
        self.stdout.write(f"- {exporter.SCOPE_CSV}: {len(scope_table[1])} channels")
        exporter.write_scope_csv(root_target, *scope_table)

        if opts.do_vacancy:
            self.stdout.write(
                "\nVacancy analysis" + (" (lost channels included)" if opts.vacancy_lost_channels else "")
            )
            _vac_n = [0]

            def _vac_progress(title: str) -> None:
                if _vac_n[0] > 0:
                    self.stdout.write("done")
                _vac_n[0] += 1
                self.stdout.write(f"  [{_vac_n[0]}] {title} … ", ending="")
                self.stdout.flush()

            vac_payload = vacancy_analysis.compute_vacancy_analysis(
                selected_measures=opts.selected_vacancy_measures,
                months_before=opts.vacancy_months_before,
                months_after=opts.vacancy_months_after,
                max_candidates=opts.vacancy_max_candidates,
                progress_callback=_vac_progress,
                lost_channels=opts.vacancy_lost_channels,
            )
            if _vac_n[0] > 0:
                self.stdout.write("done")
            vacancies = vac_payload["vacancies"]
            if not vacancies:
                self.stdout.write("- no vacancies found")
            short = [v for v in vacancies if not v["enough"]]
            if short:
                recorded = sum(1 for v in short if not v["lost_channel"])
                lost = len(short) - recorded
                parts = [
                    f"{n} {what}"
                    for n, what in ((recorded, "recorded"), (lost, "lost channel" if lost == 1 else "lost channels"))
                    if n
                ]
                self.stdout.write(
                    f"- not enough data, not analysed: {', '.join(parts)} (the reasons are on the page; "
                    f"{vacancy_analysis.MIN_ORPHANED_AMPLIFIERS} orphaned amplifiers and "
                    f"{vacancy_analysis.MIN_MONTHS_OBSERVED} months of data after the closure are needed)"
                )
            os.makedirs(root_target, exist_ok=True)
            exporter.write_vacancy_analysis_json(vac_payload, root_target)
            self.stdout.write("- vacancy_analysis.json")
            tables.write_vacancy_analysis_html(
                output_filename=os.path.join(root_target, "vacancy_analysis.html"),
                seo=opts.seo,
                project_title=project_title,
            )
            self.stdout.write("- vacancy_analysis.html")
        elif opts.vacancy_lost_channels:
            self.stdout.write(
                self.style.WARNING(
                    "\n--vacancy-lost-channels does nothing without --vacancy-measures: no vacancy analysis."
                )
            )

        # The boundary of the target has no switch of its own: it is read whenever the network holds
        # environment channels (an environment level, and a crawl that reached some).
        boundary_ids, boundary_environment = boundary.observed_channels(graph) if opts.environment_depth else ([], 0)
        if boundary_environment:
            self.stdout.write("\nBoundary … ", ending="")
            self.stdout.flush()
            boundary_payload = boundary.compute_boundary(
                graph,
                graph_data,
                made=boundary.citations_made(
                    boundary_ids,
                    start_date=opts.start_date,
                    end_date=opts.end_date,
                    environment_depth=opts.environment_depth,
                    include_mentions=opts.include_mentions,
                ),
            )
            if boundary_payload is not None:
                check = boundary_payload["check"]
                found = (check.get("scores") or {}).get(boundary_payload["order_by"])
                self.stdout.write(
                    f"{boundary_payload['environment']} environment channels ranked by "
                    f"{boundary.SCORE_LABELS[boundary_payload['order_by']].lower()}"
                    + (
                        f" (it finds {found['found']:.0%} of the in-target channels hidden among them)"
                        if found
                        else " (too few in-target channels to check the scores)"
                    )
                )
                exporter.write_boundary_json(boundary_payload, root_target)
                if opts.do_html:
                    tables.write_boundary_html(
                        output_filename=os.path.join(root_target, "boundary.html"),
                        seo=opts.seo,
                        project_title=project_title,
                    )
                if opts.do_xlsx:
                    tables.write_boundary_xlsx(
                        boundary_payload, os.path.join(root_target, "boundary.xlsx"), project_title=project_title
                    )
                if opts.do_csv:
                    exporter.write_boundary_csv(boundary_payload, root_target)

        if opts.do_event_impact:
            self.stdout.write("\nEvent impact … ", ending="")
            self.stdout.flush()
            ei_payload = event_impact.compute_event_impact(
                graph,
                start_date=opts.start_date,
                end_date=opts.end_date,
                environment_depth=opts.environment_depth,
                include_mentions=opts.include_mentions,
                window_weeks=opts.event_window_weeks,
            )
            n_events = len(ei_payload["events"])
            self.stdout.write(f"{n_events} event(s) over {len(ei_payload['weeks'])} weeks")
            exporter.write_event_impact_json(ei_payload, root_target)
            if opts.do_html:
                tables.write_event_impact_html(
                    output_filename=os.path.join(root_target, "event_impact.html"),
                    seo=opts.seo,
                    project_title=project_title,
                )
            if opts.do_xlsx:
                tables.write_event_impact_xlsx(
                    ei_payload, os.path.join(root_target, "event_impact.xlsx"), project_title=project_title
                )
            if opts.do_csv:
                exporter.write_event_impact_csv(ei_payload, root_target)

        if opts.do_interest_structural:
            self.stdout.write("\nInterest structural")
            int_community = _pick_interest_community_strategy(opts.communities_strategy)
            int_authority = _pick_interest_authority_key({i.measure for i in opts.measure_instances})
            run_facts.interest_community, run_facts.interest_authority = int_community, int_authority
            self.stdout.write(f"- basis: {int_community.lower()} communities, {int_authority} authority")

            def _int_progress(label: str) -> None:
                self.stdout.write(f"  - {label}", ending="\n")
                self.stdout.flush()

            global_window_filter = _date_window_filter(opts.start_date, opts.end_date)
            if global_window_filter:
                global_qs = Message.objects.alive().filter(**global_window_filter)
                global_score_map = scoring.score_messages_for_window(global_qs)
            else:
                global_score_map = None
            int_payload = interest_structural.compute_interest_structural(
                graph_data,
                channel_dict,
                community_strategy=int_community,
                authority_key=int_authority,
                window_days=opts.interest_window_days,
                include_mentions=opts.interest_include_mentions,
                progress=_int_progress,
                window_filter=global_window_filter or None,
                interest_score_override=global_score_map,
                environment_depth=opts.environment_depth,
            )
            os.makedirs(root_target, exist_ok=True)
            exporter.write_interest_structural_json(int_payload, root_target)
            self.stdout.write(f"- {exporter.INTERESTING_MESSAGES_JSON}")
            tables.write_interesting_messages_html(
                output_filename=os.path.join(root_target, "interesting_messages.html"),
                seo=opts.seo,
                project_title=project_title,
            )
            self.stdout.write("- interesting_messages.html")

        global_rob_payload: dict | None = None
        if opts.do_robustness:
            self.stdout.write("\nRobustness analysis")
            _rob_first = [True]

            def _rob_progress(label: str) -> None:
                if not _rob_first[0]:
                    self.stdout.write("done")
                _rob_first[0] = False
                self.stdout.write(f"  - {label} … ", ending="")
                self.stdout.flush()

            # With worker processes the battery began when the graph was built (its attack curves, nearly
            # all of its cost, are with the workers since) and is finished here; in one process it is all
            # computed here. What is random is drawn in one stream either way (robustness.Battery).
            partitions = (
                self._robustness_partitions(
                    opts.communities_strategy,
                    strategy_results,
                    detection_graph if detection_graph is not None else graph,
                )
                or None
            )
            if robustness_battery is not None:
                global_rob_payload = robustness_battery.finish(partitions, _rob_progress)
            else:
                global_rob_payload = robustness.run_robustness(
                    graph, partitions=partitions, config=self._robustness_config(opts), progress=_rob_progress
                )
            # Close the last progress step's dangling "… " before the replay line.
            if not _rob_first[0]:
                self.stdout.write("done")
            if opts.do_robustness_replay:
                self.stdout.write("  - ban-replay validation … ", ending="")
                self.stdout.flush()
                replay_rows = self._compute_ban_replay(opts)
                global_rob_payload["ban_replay"] = replay_rows or None
                self.stdout.write(f"{len(replay_rows)} wave period(s)" if replay_rows else "no usable wave periods")
                for label, absent, recorded in self._replay_absent:
                    self.stdout.write(
                        self.style.WARNING(
                            f"    {label}: {absent} of {recorded} recorded closure(s) are not in the network of the "
                            "period before (no post in it, a channel type left out, or no period before) and are "
                            "not replayed"
                        )
                    )
            _annotate_ban_wave_labels(global_rob_payload, communities_data)
            os.makedirs(root_target, exist_ok=True)
            exporter.write_robustness_json(global_rob_payload, root_target)
            self.stdout.write("- robustness.json")
            if opts.do_html:
                tables.write_robustness_table_html(
                    output_filename=os.path.join(root_target, "robustness_table.html"),
                    seo=opts.seo,
                    project_title=project_title,
                )
                self.stdout.write("- robustness_table.html")
            # Excel write is deferred until after the timeline loop so per-year
            # robustness payloads can be folded into the same workbook.

        coordination_written = False
        # Full-range coordination layouts double as the per-year reference (same
        # seeding/orientation-alignment scheme the main map uses for timeline years).
        coord_reference_positions: dict | None = None
        coord_reference_positions_3d: dict | None = None
        if opts.do_coordination:
            self.stdout.write("\nCoordination analysis")
            self.stdout.write(
                f"- co-forwarding pairs (window {opts.coordination_window}s, "
                f"min shared origins {opts.coordination_min_events}) … ",
                ending="",
            )
            self.stdout.flush()
            coord_result = coordination.compute_coordination(
                [int(cid) for cid in channel_dict],
                start_date=opts.start_date,
                end_date=opts.end_date,
                window_seconds=opts.coordination_window,
                min_events=opts.coordination_min_events,
                environment_depth=opts.environment_depth,
                backbone_alpha=opts.coordination_backbone_alpha or None,
                single_ties=opts.backbone_single_ties,
            )
            self.stdout.write(f"{len(coord_result.edges)} ties among {len(coord_result.node_ids)} channels")
            if coord_result.backbone_alpha:
                if coord_result.backbone_skipped:
                    self.stdout.write(
                        self.style.WARNING(
                            f"- disparity-filter backbone (α={coord_result.backbone_alpha:g}) skipped: every tie "
                            "has the same weight, so the filter has nothing to compare; all ties kept"
                        )
                    )
                else:
                    self.stdout.write(
                        f"- disparity-filter backbone (α={coord_result.backbone_alpha:g}): "
                        f"{len(coord_result.edges)} of the {coord_result.thresholded} pairs that met the thresholds"
                    )
            run_facts.coordination_ties = len(coord_result.edges)
            run_facts.coordination_thresholded = coord_result.thresholded
            run_facts.coordination_backbone_skipped = coord_result.backbone_skipped
            if coord_result.edges:
                co_graph = coordination.build_nx_graph(coord_result, graph)
                co_iterations = layout.resolve_iterations(opts.fa2_iterations, co_graph.number_of_nodes())
                run_facts.coordination_fa2_iterations = co_iterations
                self.stdout.write(f"- layout 2D (ForceAtlas2, {co_iterations} iterations) … ", ending="")
                self.stdout.flush()
                co_positions = layout.forceatlas2_positions(
                    co_graph, layout.kamada_kawai_positions(co_graph), co_iterations
                )
                # Match the export's target orientation, mirroring the main map's heuristic.
                xs, ys = zip(*co_positions.values(), strict=False)
                co_width, co_height = max(xs) - min(xs), max(ys) - min(ys)
                if (opts.target_layout == layout.LAYOUT_HORIZONTAL and co_height > co_width) or (
                    opts.target_layout == layout.LAYOUT_VERTICAL and co_width > co_height
                ):
                    co_positions = layout.rotate_positions(co_positions)
                self.stdout.write("done")
                co_positions_3d = None
                if opts.do_coordination_3d:
                    self.stdout.write(f"- layout 3D (ForceAtlas2, {co_iterations} iterations) … ", ending="")
                    self.stdout.flush()
                    co_positions_3d = layout.forceatlas2_positions_3d(
                        co_graph, layout.kamada_kawai_positions_3d(co_graph), co_iterations
                    )
                    self.stdout.write("done")
                coord_reference_positions = co_positions
                coord_reference_positions_3d = co_positions_3d
                coord_graph_data = exporter.build_coordination_graph_data(graph_data, coord_result, co_positions)
                exporter.write_coordination_files(
                    coord_graph_data,
                    co_positions_3d,
                    coordination.coordination_measures_labels(),
                    root_target,
                    communities_data=communities_data,
                )
                exporter.write_coordination_ties_csv(coord_graph_data, coord_result, root_target)
                self.stdout.write("- data_coordination/ files")
                exporter.write_coordination_pages(
                    root_target,
                    seo=opts.seo,
                    project_title=project_title,
                    vertical_layout=opts.vertical_layout,
                    node_count=len(coord_graph_data["nodes"]),
                    tie_count=len(coord_result.edges),
                    strategy_labels=community.labelgroup_display_labels(),
                    include_2d=opts.do_coordination_2d,
                    include_3d=opts.do_coordination_3d,
                )
                written_pages = [
                    name
                    for flag, name in (
                        (opts.do_coordination_2d, "coordination.html"),
                        (opts.do_coordination_3d, "coordination3d.html"),
                    )
                    if flag
                ]
                self.stdout.write(f"- {', '.join(written_pages)}")
                coordination_written = True
            else:
                loosen = "widen --coordination-window or lower --coordination-min-events"
                if coord_result.thresholded:
                    loosen = "raise --coordination-backbone-alpha, or set it to 0"
                self.stdout.write(
                    self.style.WARNING(
                        f"- no coordinated pairs at these thresholds; coordination maps skipped ({loosen} to "
                        "loosen them)"
                    )
                )

        timeline_entries: list[dict] = []
        timeline: list[periods.Period] = []
        if opts.do_timeline:
            timeline = _timeline_periods(opts.timeline_step, opts.timeline_window, opts.start_date, opts.end_date)
            if not timeline:
                self.stdout.write(self.style.WARNING("\nTimeline: no messages found, skipping."))
            else:
                window = f", {opts.timeline_window}-month windows" if opts.timeline_window else ""
                self.stdout.write(
                    f"\nTimeline export ({len(timeline)} periods by {opts.timeline_step}{window}: "
                    f"{timeline[0].label} → {timeline[-1].label})"
                )
                # A period needs nothing of another: with worker processes they are all handed out, and each
                # is taken, with what it wrote to the log, in the periods' order.
                period_arguments: dict[str, Any] = {
                    "root_target": root_target,
                    "options": options,
                    "measure_instances": opts.measure_instances,
                    "communities_strategy": opts.communities_strategy,
                    "strategies": strategies,
                    "do_graph": opts.do_graph,
                    "do_3dgraph": opts.do_3dgraph,
                    "do_xlsx": opts.do_xlsx,
                    "channel_types": opts.channel_types,
                    "filter_labels": opts.filter_labels,
                    "edge_weight_strategy": opts.edge_weight_strategy,
                    "fa2_iterations": opts.fa2_iterations,
                    "target_layout": opts.target_layout,
                    "seo": opts.seo,
                    "project_title": project_title,
                    "selected_network_groups": opts.selected_network_groups,
                    "reference_positions": positions if opts.do_graph else None,
                    "reference_positions_3d": positions_3d if opts.do_3dgraph else None,
                    "extra_layout_names": opts.extra_layout_names or None,
                    "extra_layout_names_3d": opts.extra_layout_names_3d or None,
                    "do_robustness": opts.do_robustness,
                    "robustness_alpha": opts.robustness_alpha,
                    "robustness_strategies": opts.robustness_strategies,
                    "robustness_runs": opts.robustness_runs,
                    "robustness_null": opts.robustness_null,
                    "robustness_null_model": opts.robustness_null_model,
                    "robustness_seed": opts.robustness_seed,
                    "robustness_sample": opts.robustness_sample,
                    "do_interest_structural": opts.do_interest_structural,
                    "interest_window_days": opts.interest_window_days,
                    "interest_include_mentions": opts.interest_include_mentions,
                    # Only when the full range produced ties: the period maps hang off the
                    # full-range coordination page, which is not written without one.
                    "do_coordination": opts.do_coordination and coordination_written,
                    "do_coordination_3d": opts.do_coordination_3d,
                    "coordination_window": opts.coordination_window,
                    "coordination_min_events": opts.coordination_min_events,
                    "coordination_backbone_alpha": opts.coordination_backbone_alpha,
                    "coord_reference_positions": coord_reference_positions,
                    "coord_reference_positions_3d": coord_reference_positions_3d,
                    "temporal_results": temporal_results,
                    "do_dominance": opts.do_dominance,
                    "dominance_min_events": opts.dominance_min_events,
                    "dominance_permutations": opts.dominance_permutations,
                    "do_mrqap": opts.do_mrqap,
                    "mrqap_permutations": opts.mrqap_permutations,
                    "do_dyadic_export": opts.do_dyadic_export,
                    "do_links": opts.do_links,
                    "colinking_fixed_degrees": opts.colinking_fixed_degrees,
                    # A full range without a reply in scope has none in any period either.
                    "do_audience": audience_result is not None,
                }
                handed_periods: "list[workers.Task]" = []
                if self._workers.spread and len(timeline) > 1:
                    apart = {**period_arguments, "options": _plain_options(options)}
                    colours = (bool(options.get("no_color")), bool(options.get("force_color")))
                    handed_periods = [
                        self._workers.submit(export_period_apart, period, apart, *colours) for period in timeline
                    ]
                for position, period in enumerate(timeline):
                    if handed_periods:
                        entry, said = handed_periods[position].result()
                        self.stdout.write(said, ending="")
                        self.stdout.flush()
                    else:
                        entry = self._run_period_export(period, **period_arguments)
                    if entry is not None:
                        timeline_entries.append(entry)
                if timeline_entries:
                    timeline_header = {
                        "step": opts.timeline_step,
                        "window_months": opts.timeline_window,
                        "overlapping": opts.timeline_overlapping,
                        "events": event_impact.timeline_events(timeline, opts.timeline_step),
                    }
                    tables.write_timeline_json(timeline_entries, graph_dir=root_target, **timeline_header)
                    if coordination_written and any(e.get("has_coordination") for e in timeline_entries):
                        exporter.write_coordination_timeline_json(timeline_entries, root_target, **timeline_header)

        if opts.do_csv and community_table_data is not None and community_table_data.get("label_mixing"):
            mixing_periods = [(pages.ALL_PERIODS, community_table_data["label_mixing"])]
            mixing_periods += [(e["key"], e["_label_mixing"]) for e in timeline_entries if e.get("_label_mixing")]
            self.stdout.write(f"- {exporter.LABEL_FLOWS_CSV}")
            exporter.write_label_flows_csv(mixing_periods, root_target)

        if opts.do_dyadic_export:
            self.stdout.write(f"- {dyads.DYADS_DIR}/")
            dyads.write_dyadic_bundle(
                root_target,
                graph,
                graph_data,
                start_date=opts.start_date,
                end_date=opts.end_date,
                environment_depth=opts.environment_depth,
                include_mentions=opts.include_mentions,
                design=mrqap_design if isinstance(mrqap_design, mrqap.Design) else None,
                # Waves are consecutive, disjoint panels: overlapping sliding windows would count a tie twice.
                waves=None
                if opts.timeline_overlapping
                else [e["_dyad_wave"] for e in timeline_entries if e.get("_dyad_wave")] or None,
                waves_skipped=opts.timeline_overlapping,
            )

        if opts.do_xlsx:
            year_xlsx = [
                (e["key"], e["_xlsx_graph_data"], e["_xlsx_community_data"])
                for e in timeline_entries
                if e.get("_xlsx_graph_data") is not None
            ]
            channel_years = [(yr, gd) for yr, gd, _ in year_xlsx] or None
            network_years = [(yr, ctd) for yr, _, ctd in year_xlsx if ctd is not None] or None
            self.stdout.write("- table (xlsx)")
            tables.write_table_xlsx(
                graph_data,
                measures_labels,
                strategies,
                output_filename=os.path.join(root_target, "channel_table.xlsx"),
                project_title=project_title,
                year_data=channel_years,
            )
            self.stdout.write("- network table (xlsx)")
            tables.write_network_table_xlsx(
                community_table_data,
                strategies,
                output_filename=os.path.join(root_target, "network_table.xlsx"),
                project_title=project_title,
                year_data=network_years,
            )
            self.stdout.write("- community table (xlsx)")
            tables.write_community_table_xlsx(
                community_table_data,
                strategies,
                output_filename=os.path.join(root_target, "community_table.xlsx"),
                project_title=project_title,
                year_data=network_years,
            )
            if opts.do_robustness and global_rob_payload is not None:
                robustness_years = [
                    (e["key"], e["_xlsx_robustness_data"])
                    for e in timeline_entries
                    if e.get("_xlsx_robustness_data") is not None
                ] or None
                self.stdout.write("- robustness table (xlsx)")
                tables.write_robustness_table_xlsx(
                    global_rob_payload,
                    output_filename=os.path.join(root_target, "robustness_table.xlsx"),
                    project_title=project_title,
                    year_data=robustness_years,
                )
            if opts.do_dominance and global_dominance_payload is not None:
                dominance_years = [
                    (e["key"], e["_xlsx_dominance_data"])
                    for e in timeline_entries
                    if e.get("_xlsx_dominance_data") is not None
                ] or None
                self.stdout.write("- dominance (xlsx)")
                tables.write_dominance_xlsx(
                    global_dominance_payload,
                    output_filename=os.path.join(root_target, "dominance.xlsx"),
                    project_title=project_title,
                    year_data=dominance_years,
                )
            if opts.do_links and global_links_payload is not None:
                links_periods = [
                    (e["key"], e["_xlsx_links_data"]) for e in timeline_entries if e.get("_xlsx_links_data") is not None
                ] or None
                self.stdout.write("- outbound links (xlsx)")
                tables.write_links_xlsx(
                    global_links_payload,
                    output_filename=os.path.join(root_target, "links.xlsx"),
                    project_title=project_title,
                    year_data=links_periods,
                )
            if audience_result is not None:
                audience_periods = [
                    (e["key"], e["_xlsx_audience_data"])
                    for e in timeline_entries
                    if e.get("_xlsx_audience_data") is not None
                ] or None
                self.stdout.write("- audience (xlsx)")
                tables.write_audience_xlsx(
                    audience_result,
                    output_filename=os.path.join(root_target, "audience.xlsx"),
                    project_title=project_title,
                    year_data=audience_periods,
                )
            if activity_result is not None:
                self.stdout.write("- activity (xlsx)")
                tables.write_activity_xlsx(
                    activity_result,
                    output_filename=os.path.join(root_target, "activity.xlsx"),
                    project_title=project_title,
                )

        near_copy_count: int | None = None
        if opts.include_near_copies:
            near_copy_count = len(graph.graph.get("near_copies") or [])
            exporter.write_near_copies_csv(graph, graph_data, os.path.join(root_target, "data"))
        image_copy_count: int | None = None
        if opts.include_image_copies:
            image_copy_count = len(graph.graph.get("image_copies") or [])
            exporter.write_image_copies_csv(graph, graph_data, os.path.join(root_target, "data"))

        # The reproducibility record: run options as resolved + the fixed parameters of the parts that
        # ran. Written inside the staging dir, before summary.json, so it is published atomically.
        run_facts.near_copies = near_copy_count
        run_facts.image_copies = image_copy_count
        run_facts.timeline_periods = [(e["key"], e["label"]) for e in timeline_entries]
        run_facts.year_resolutions = {
            e["key"]: e["community_resolutions"] for e in timeline_entries if e.get("community_resolutions")
        }
        self.stdout.write(f"- {parameters.PARAMETERS_FILENAME}")
        try:
            parameters.write_parameters_md(
                root_target,
                parameters.render_parameters_markdown(
                    opts, run_facts, selection_criteria=project.criteria, project_author=project.author
                ),
            )
        except Exception as exc:  # the record must never cost a finished analysis its whole export
            self.stdout.write(self.style.WARNING(f"  {parameters.PARAMETERS_FILENAME} could not be written: {exc!r}"))
        exporter.write_summary_json(
            root_target,
            opts.export_name or None,
            options,
            len(graph.nodes),
            len(graph.edges),
            near_copies=near_copy_count,
            image_copies=image_copy_count,
            community_resolutions=community_resolutions,
            community_fits=community_fits,
            module_roles=run_facts.module_roles,
            homophily=(community_table_data or {}).get("network_summary", {}).get("homophily"),
            message_span=graph.graph.get(MESSAGE_SPAN_KEY),
            selection_criteria=project.criteria,
            # Under --filter-labels the run covers only the channels holding a label under the selection, so
            # the Analysis page's count of channels to review takes those only (graph_builder's own condition).
            scope_review=exporter.scope_review(
                *scope_table,
                selection=set(
                    ChannelLabel.objects.filter(label__parent_links__parent_id__in=opts.filter_labels).values_list(
                        "channel_id", flat=True
                    )
                )
                if opts.filter_labels
                else None,
            ),
            project_author=project.author,
            project_description=project.description,
            calibration=(
                {
                    "name": opts.calibration_name,
                    "description": opts.calibration_description,
                    "values": opts.calibration_values,
                    "timeline_step": opts.calibration_timeline_step,
                    "timeline_window": opts.calibration_timeline_window,
                    "saved_for_this_timeline": not opts.calibration_other_timeline,
                }
                if opts.calibration_name
                else None
            ),
        )
        # Last, once every page and summary.json exist: the landing page, the navigation and the data dictionary
        # are built from the files on disk, then one search-engine / crawler policy covers the whole folder.
        self._apply_publication(root_target, opts.seo, opts.public_url, project_title)

        _atomic_publish(root_target, _final_target)
        self.stdout.write(self.style.SUCCESS("\nDone."))
