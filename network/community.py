import math
import re
import warnings
from collections import Counter
from collections.abc import Callable, Iterable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from itertools import combinations
from typing import Any, NamedTuple

from django.utils.text import slugify

from network.parameters import FixedParameter
from network.tokens import TokenInstance, TokenParam, TokenSpec, base_keys_for, canonical_key, parse_tokens
from network.utils import COMMUNITY_FITS_KEY, has_tie, tie_weight_key, to_undirected_sum
from webapp.models import Label, LabelGroup
from webapp.utils.colors import (
    DEFAULT_FALLBACK_COLOR,
    ColorTuple,
    expand_colors,
    palette_colors,
    parse_color,
    rgb_avg,
    rgb_to_hex,
)

import igraph as ig
import leidenalg
import networkx as nx

# Canonical ordered list of community-strategy names. Mirrors measures.ALL_STRATEGIES (which feeds
# the measure "basis" choices); a guard test keeps the two in sync. LEIDEN_CPM is a single
# parameterised strategy (its resolution γ is per-instance and it may be requested more than once).
# CONSENSUS is derived from
# the other selected strategies' partitions (dispatched after them; see detect_consensus).
ALL_STRATEGIES: list[str] = [
    "LEIDEN",
    "LEIDEN_DIRECTED",
    "LEIDEN_CPM",
    "LEIDEN_TEMPORAL",
    "LOUVAIN",
    "KCORE",
    "SBM",
    "SBM_ASSORTATIVE",
    "CONSENSUS",
]

# Strategies the ``ALL`` token does NOT expand to. LEIDEN_TEMPORAL hard-requires a timeline of disjoint periods
# (``--timeline-step`` without ``--timeline-window``), so folding it into ALL would break every non-timeline ``ALL`` run;
# it must be requested explicitly.
EXCLUDED_FROM_ALL: frozenset[str] = frozenset({"LEIDEN_TEMPORAL"})
# Every static strategy is an algorithm; the only *metadata* partitions are the dynamic, DB-keyed
# ``LABELGROUP<id>`` strategies (one per partition LabelGroup). ``is_metadata_strategy`` distinguishes them.
COMMUNITY_ALGORITHMS: frozenset[str] = frozenset(ALL_STRATEGIES)
VALID_STRATEGIES: frozenset[str] = frozenset(ALL_STRATEGIES)

_LABELGROUP_RE = re.compile(r"^LABELGROUP(\d+)$")


def labelgroup_id(strategy_name: str) -> int | None:
    """The LabelGroup pk a ``LABELGROUP<id>`` strategy token selects, or ``None`` for algorithms."""
    match = _LABELGROUP_RE.match(strategy_name.upper())
    return int(match.group(1)) if match else None


def is_metadata_strategy(strategy_name: str) -> bool:
    """Whether a strategy is a manual ``LABELGROUP<id>`` partition rather than an algorithm."""
    return labelgroup_id(strategy_name) is not None


def labelgroup_strategy_tokens() -> list[str]:
    """``LABELGROUP<id>`` tokens for every partition LabelGroup, in pk order (DB lookup)."""
    return [f"LABELGROUP{pk}" for pk in LabelGroup.objects.filter(is_partition=True).values_list("pk", flat=True)]


def labelgroup_display_labels() -> dict[str, str]:
    """Map each partition LabelGroup's lowercase ``labelgroup<id>`` partition key to its display name.

    Injected into the static viewer as ``window.STRATEGY_LABELS`` so a label-group colour-by option
    shows the analyst's group name (e.g. "Region") rather than the title-cased key ("Labelgroup3").
    The key matches ``StrategyInstance.key`` for a ``LABELGROUP<id>`` token (``name.lower()``).
    """
    return {
        f"labelgroup{pk}": name for pk, name in LabelGroup.objects.filter(is_partition=True).values_list("pk", "name")
    }


# Tag appended to a label group's name wherever it is offered as a community/strategy *option* outside
# its own picker — the MODULEROLE basis select, the table / CSV / GEXF export columns, and the viewer's
# colour-by selector (mirrored by ``strategy_label`` in webapp_engine/map/js/labels.js). Inside the
# Operations "Label groups" fieldset the bare name is shown, since the context is already unambiguous.
CUSTOM_LABEL_SUFFIX = " (label group)"


def custom_label_display(name: str) -> str:
    """A label-group name tagged as a manual ("custom") partition, for display outside its own picker."""
    return f"{name}{CUSTOM_LABEL_SUFFIX}"


# Strategies whose partition is optimised (or computed) on the UNDIRECTED projection
# of the citation graph. Their reported modularity should use the undirected null
# model (k_i·k_j / 2m), matching what they actually optimised — not the directed
# null model (k_out_i·k_in_j / m). Keys are the lowercased community keys.
# Everything else (leiden_directed, organization) is reported with directed
# modularity, the form it was built against.
# Keys are *canonical* (parameter-suffix-stripped) strategy keys — membership is tested via
# canonical_strategy_key(), so every LEIDEN_CPM instance (whatever its resolution) is covered.
# CONSENSUS is optimised on the (undirected) co-assignment graph, not the citation graph;
# its modularity is reported against the undirected projection, the closest null. LEIDEN_TEMPORAL
# and SBM_ASSORTATIVE are both fitted on the undirected W+Wᵀ projection (per-period slices for the
# former), so they report against the undirected null too.
UNDIRECTED_BASIS_STRATEGIES: frozenset[str] = frozenset(
    {"leiden", "leiden_cpm", "leiden_temporal", "louvain", "kcore", "sbm_assortative", "consensus"}
)

# Human-readable labels for the strategy keys above — mirrors STRATEGY_LABELS in
# webapp_engine/map/js/labels.js so the same display text shows up in browser
# pages and in the server-side Operations panel.
COMMUNITY_STRATEGY_LABELS: dict[str, str] = {
    "LEIDEN": "Leiden",
    "LEIDEN_DIRECTED": "Leiden directed",
    "LEIDEN_CPM": "Leiden CPM",
    "LEIDEN_TEMPORAL": "Leiden temporal",
    "LOUVAIN": "Louvain",
    "KCORE": "K-core",
    "SBM": "Stochastic block model",
    "SBM_ASSORTATIVE": "Assortative SBM",
    "CONSENSUS": "Consensus",
}


def is_selected_basis(basis: str, instances: "Iterable[StrategyInstance]") -> bool:
    """Whether a measure's community ``basis`` names one of the selected strategies: a strategy family
    (``LEIDEN_CPM``, the first selected instance of it) or one instance by its partition key
    (``LEIDEN_CPM_RESOLUTION_0_05``, to read a role against the second of two CPM runs)."""
    instances = list(instances)
    return basis.upper() in {i.name for i in instances} or basis.lower() in {i.key for i in instances}


def sbm_weights_error(instances: "Iterable[StrategyInstance]", edge_weight_strategy: str) -> str | None:
    """Why the selected strategies cannot run under ``edge_weight_strategy``, else ``None``.

    ``SBM(weights=POISSON)`` models the tie weights as counts, and the ``PARTIAL_*`` strategies make them
    shares: :func:`detect_sbm` refuses them, but only once the graph is built and the earlier strategies have
    run. Said here, it is said before anything starts.
    """
    for instance in instances:
        poisson = instance.name == "SBM" and str(instance.params_dict.get("weights") or "").upper() == "POISSON"
        if poisson and str(edge_weight_strategy).upper().startswith("PARTIAL"):
            return (
                f"{instance.token()} models tie weights as counts, but --edge-weight-strategy "
                f"{edge_weight_strategy} makes them shares. Use TOTAL (raw counts), or weights=EXPONENTIAL."
            )
    return None


#: Strategies whose partition does not feed consensus aggregation (:func:`consensus_eligible`).
CONSENSUS_INELIGIBLE: frozenset[str] = frozenset({"KCORE", "CONSENSUS", "LEIDEN_TEMPORAL", "SBM"})


def consensus_eligible(strategy_name: str) -> bool:
    """Whether a strategy's partition may feed consensus aggregation (the CONSENSUS strategy
    and the consensus-matrix balloon plot alike).

    Eligible = an algorithmic detection of the *cohesive groups* of the graph under analysis: not a
    manual ``LABELGROUP<id>`` partition, not the KCORE shell decomposition (a connectivity
    hierarchy, not a community detection), not CONSENSUS itself (a derived partition must not
    feed its own input — nor double-count in the matrix it summarises), not LEIDEN_TEMPORAL
    (its full-range column is a plurality summary across timeline slices and its per-period
    partitions are deliberately coupled to neighbouring periods — neither is an independent
    detection of the graph being aggregated), and not SBM: its blocks group the channels that cite
    and are cited alike, which answers another question. On a real corpus they were finer than the
    communities and held less than half as many of the ties, and two block-model instances among
    five inputs moved the consensus to an Adjusted Rand Index of 0.6 from the cohesive methods'
    (validation/partitions_on_corpus.py).
    SBM_ASSORTATIVE, which looks for cohesive groups only, stays eligible. Mirrored by
    ``_consensusExcluded`` in webapp_engine/map/js/consensus_matrix.js.
    """
    name = strategy_name.upper()
    return name not in CONSENSUS_INELIGIBLE and not is_metadata_strategy(name)


#: What a strategy's groups are called where they are counted or headed (:func:`group_noun`): the block
#: model's are blocks — channels that cite and are cited alike, which need not be cohesive.
_GROUP_NOUNS: dict[str, tuple[str, str]] = {"SBM": ("block", "blocks")}


def group_noun(strategy_name: str, count: int = 2) -> str:
    """``community`` / ``communities``, or ``block`` / ``blocks`` for the SBM, by ``count``."""
    singular, plural = _GROUP_NOUNS.get(strategy_name.upper(), ("community", "communities"))
    return singular if count == 1 else plural


# ── Parameterised community strategies & strategy instances ────────────────────
#
# Some strategies are parameter-free; those of PARAMETERISED_STRATEGIES (LEIDEN_CPM, SBM, LEIDEN_TEMPORAL,
# SBM_ASSORTATIVE, CONSENSUS) take parameters and may be requested more than once with different settings —
# e.g. LEIDEN_CPM(resolution=0.01) alongside LEIDEN_CPM(resolution=0.05). The shared token machinery (network.tokens) turns the comma-separated
# --community-strategies value into an ordered list of StrategyInstance objects; each instance maps to
# a distinct, parameter-suffixed partition key (``StrategyInstance.key``) so two instances of one
# strategy never overwrite each other's communities[...] entry. This mirrors the measures system.

StrategyParam = TokenParam
StrategySpec = TokenSpec

# LEIDEN_CPM / LEIDEN_TEMPORAL take no fixed default γ: an omitted ``resolution`` (empty default, the
# token machinery's "auto") resolves at compute time to the weighted edge density of the graph CPM
# runs on — CPM at the Reichardt–Bornholdt Erdős–Rényi null (see cpm_density_resolution).
SBM_DEFAULT_MODE = "NESTED"
#: Edge-covariate model of an SBM token that omits ``weights``: empty = the binary (unweighted) fit.
SBM_DEFAULT_WEIGHTS = ""
#: Refinement of an SBM / SBM_ASSORTATIVE token that omits ``refine``: empty = the single point estimate.
SBM_DEFAULT_REFINE = ""
CONSENSUS_DEFAULT_THRESHOLD = 0.5
# Coupling ω of a LEIDEN_TEMPORAL token that omits ``interslice``: ω is relative — a multiple of the mean tie weight
# of the period slices (temporal_interslice_weight) — so 1.0 makes an identity link as strong as an average tie,
# whatever --edge-weight-strategy's units. Higher ω = smoother, more persistent communities across periods, lower ω =
# each period re-partitioned nearly independently.
TEMPORAL_DEFAULT_INTERSLICE = 1.0

# Base key of the per-channel SBM assignment-confidence companion column written by
# SBM(refine=MCMC); the per-instance parameter suffix is appended at compute time
# (sbm_mode_nested_refine_mcmc → sbm_confidence_mode_nested_refine_mcmc).
SBM_CONFIDENCE_BASE_KEY = "sbm_confidence"
# Base key of the per-channel assignment-stability companion column of every best-of-N strategy: the share of the
# other seeded fits that put the channel in the community reported for it. The partition key is appended
# (leiden_directed → assignment_stability_leiden_directed).
ASSIGNMENT_STABILITY_BASE_KEY = "assignment_stability"
#: ``graph.graph`` key under which :func:`write_assignment_stability` leaves, per partition key, each community's
#: stability and the fit summary — read by the community table (``community_stats``).
COMMUNITY_STABILITY_KEY = "community_stability"

PARAMETERISED_STRATEGIES: dict[str, StrategySpec] = {
    "LEIDEN_CPM": StrategySpec(
        "LEIDEN_CPM",
        "Leiden CPM",
        params=(
            StrategyParam(
                "resolution",
                "float",
                "",
                minimum=0.0,
                label="Resolution γ",
                help="CPM resolution: a community is stable when its internal edge density exceeds γ. "
                "Empty (or auto) = the network's own weighted edge density, so communities are groups "
                "denser than the network as a whole (Reichardt & Bornholdt 2006) — unaffected by a uniform "
                "rescale of the weights. An explicit γ is an absolute density on the raw (un-rescaled) tie "
                "weights, in the units of --edge-weight-strategy: a binary edge density under NONE, a "
                "citation-share density under PARTIAL_*, a citation-count density under TOTAL. "
                "Lower = fewer, larger communities; higher = more, smaller ones.",
            ),
        ),
        primary_keys=("leiden_cpm",),
    ),
    "SBM": StrategySpec(
        "SBM",
        "Stochastic block model",
        params=(
            StrategyParam(
                "mode",
                "enum",
                SBM_DEFAULT_MODE,
                choices=("FLAT", "NESTED"),
                label="Mode",
                help="NESTED = nested SBM (Peixoto 2017), partition taken at the finest level — better "
                "model selection on large graphs. FLAT = single-level SBM. May be added once per mode.",
            ),
            StrategyParam(
                "weights",
                "enum",
                SBM_DEFAULT_WEIGHTS,
                choices=("POISSON", "EXPONENTIAL"),
                label="Weights",
                help="Edge-covariate model for a weighted SBM fit (Peixoto 2018). Empty = binary fit on the "
                "bare citation structure (the historical behaviour, invariant to --edge-weight-strategy). "
                "POISSON models weights as discrete counts — pair with --edge-weight-strategy TOTAL; "
                "EXPONENTIAL models them as positive reals — pair with the ratio-valued PARTIAL_* strategies.",
            ),
            StrategyParam(
                "refine",
                "enum",
                SBM_DEFAULT_REFINE,
                choices=("MCMC",),
                label="Refine",
                help="Empty = single minimum-description-length fit. MCMC equilibrates the fit and samples "
                "the posterior (Peixoto 2014; 2021), reporting each channel's most probable block plus a "
                "per-channel assignment-confidence column (share of posterior samples agreeing).",
            ),
        ),
        primary_keys=("sbm",),
        aux_keys=(SBM_CONFIDENCE_BASE_KEY,),
    ),
    "LEIDEN_TEMPORAL": StrategySpec(
        "LEIDEN_TEMPORAL",
        "Leiden temporal",
        params=(
            StrategyParam(
                "resolution",
                "float",
                "",
                minimum=0.0,
                label="Resolution γ",
                help="CPM resolution of each period slice, as in LEIDEN_CPM. Empty (or auto) = each slice's own "
                "weighted edge density (a per-slice null, as in Mucha et al. 2010); an explicit γ is one "
                "absolute density in the raw tie-weight units of --edge-weight-strategy, the same in every "
                "period. Lower = fewer, larger communities; higher = more, smaller ones.",
            ),
            StrategyParam(
                "interslice",
                "float",
                TEMPORAL_DEFAULT_INTERSLICE,
                minimum=0.0,
                label="Coupling ω",
                help="Weight of the identity link tying each channel to itself in adjacent periods "
                "(Mucha et al. 2010), as a multiple of the period slices' mean tie weight: 1 = as strong as an "
                "average tie, whatever --edge-weight-strategy. 0 = periods partitioned independently; higher = "
                "smoother, more persistent communities across the timeline.",
            ),
        ),
        primary_keys=("leiden_temporal",),
    ),
    "SBM_ASSORTATIVE": StrategySpec(
        "SBM_ASSORTATIVE",
        "Assortative SBM",
        params=(
            StrategyParam(
                "refine",
                "enum",
                SBM_DEFAULT_REFINE,
                choices=("MCMC",),
                label="Refine",
                help="Empty = the best of the fits (a point estimate). MCMC equilibrates it and samples the posterior, "
                "reporting each channel's most probable community plus a per-channel "
                "assignment-confidence column (share of posterior samples agreeing).",
            ),
        ),
        primary_keys=("sbm_assortative",),
    ),
    "CONSENSUS": StrategySpec(
        "CONSENSUS",
        "Consensus",
        params=(
            StrategyParam(
                "threshold",
                "float",
                CONSENSUS_DEFAULT_THRESHOLD,
                minimum=0.0,
                maximum=1.0,
                label="Threshold τ",
                help="Minimum share of the input partitions that must co-assign two channels for the "
                "pair to survive into the consensus graph (Lancichinetti & Fortunato 2012). "
                "0.5 = at least half of the algorithms agree (one of two is enough); higher = stricter, smaller cores.",
            ),
        ),
        primary_keys=("consensus",),
    ),
}

# Base partition keys owned by a parameterised strategy, longest first — feeds canonical_strategy_key.
_STRATEGY_BASE_KEYS: tuple[str, ...] = base_keys_for(PARAMETERISED_STRATEGIES)


class StrategyInstance(TokenInstance):
    """One requested community strategy with its resolved parameters.

    Thin :class:`~network.tokens.TokenInstance` subclass exposing ``strategy`` (the name), its
    ``spec`` from ``PARAMETERISED_STRATEGIES``, and ``key`` — the parameter-suffixed node-attribute
    key under which this instance's partition lives in ``node['communities']`` (e.g.
    ``leiden_cpm_resolution_0_05``; just ``leiden_directed`` for parameter-free strategies).
    """

    @property
    def strategy(self) -> str:
        return self.name

    @property
    def spec(self) -> "StrategySpec | None":
        return PARAMETERISED_STRATEGIES.get(self.name)

    @property
    def key(self) -> str:
        return self.name.lower() + self.suffix()

    @property
    def label(self) -> str:
        gid = labelgroup_id(self.name)
        if gid is not None:
            group = LabelGroup.objects.filter(pk=gid).first()
            base = custom_label_display(group.name) if group else self.name
        else:
            base = COMMUNITY_STRATEGY_LABELS.get(self.name, self.name.title())
        return base + self.label_annotation()


def parse_strategies(
    tokens: list[str],
    *,
    defaults: dict[str, dict[str, object]] | None = None,
) -> list["StrategyInstance"]:
    """Parse ``--community-strategies`` tokens into ordered, de-duplicated StrategyInstance objects.

    ``ALL`` expands to every strategy with default parameters — including one ``LABELGROUP<id>`` per
    partition LabelGroup (queried fresh each call, so newly-added groups appear). ``defaults`` supplies
    per-strategy parameter overrides for omitted values (the command passes an explicitly given
    ``--leiden-cpm-resolution`` so a bare ``LEIDEN_CPM`` inherits it; without it a bare ``LEIDEN_CPM`` is
    auto — the network density, key ``leiden_cpm``). Raises ``ValueError`` on unknown
    strategies, bad/duplicate parameters — mirroring ``measures.parse_measures``.
    """
    labelgroup_tokens = labelgroup_strategy_tokens()
    return parse_tokens(
        tokens,
        registry=PARAMETERISED_STRATEGIES,
        known_tokens=VALID_STRATEGIES | set(labelgroup_tokens),
        # ALL expands to the metadata partitions first, then the
        # algorithms — minus the strategies that only work in specific run shapes (EXCLUDED_FROM_ALL:
        # LEIDEN_TEMPORAL needs a timeline, so it must be requested explicitly).
        all_tokens=labelgroup_tokens + [s for s in ALL_STRATEGIES if s not in EXCLUDED_FROM_ALL],
        instance_cls=StrategyInstance,
        defaults=defaults,
        noun="strategy",
    )


def canonical_strategy_key(key: str) -> str:
    """Strip a parameter suffix back to the base strategy key (``leiden_cpm_resolution_0_05`` →
    ``leiden_cpm``). Parameter-free keys are returned unchanged."""
    return canonical_key(key, _STRATEGY_BASE_KEYS)


def strategy_display_label(key: str) -> str:
    """Human label for a partition key, e.g. ``leiden_cpm_resolution_0_05`` → ``Leiden CPM (resolution=0.05)``.

    Mirrors ``StrategyInstance.label`` but works from the bare node-attribute key (used by the static
    table/CSV writers, which only have the key). The base maps through ``COMMUNITY_STRATEGY_LABELS``; the
    parameter suffix is reconstructed from the spec's param names (the float value slug ``0_05`` reads
    back as ``0.05``, and ``5em05``, a value Python writes in scientific notation, as ``5e-05``:
    :func:`network.tokens.slug_value` in reverse). The JS mirror is ``strategy_label`` in
    ``webapp_engine/map/js/labels.js``.
    """
    gid = labelgroup_id(key)
    if gid is not None:
        group = LabelGroup.objects.filter(pk=gid).first()
        return custom_label_display(group.name) if group else key
    base = canonical_strategy_key(key)
    label = COMMUNITY_STRATEGY_LABELS.get(base.upper(), base.replace("_", " ").title())
    if key == base:
        return label
    spec = PARAMETERISED_STRATEGIES.get(base.upper())
    rest = key[len(base) + 1 :]  # drop "base_" → e.g. "mode_nested_weights_poisson"
    parts: list[str] = []
    params = list(spec.params) if spec else []
    for i, param in enumerate(params):
        prefix = f"{param.name}_"
        if not rest.startswith(prefix):
            continue  # omitted (empty-default) parameter — absent from the suffix
        value_part = rest[len(prefix) :]
        # The value runs until the next declared parameter's "_<name>_" boundary (suffix order is
        # spec order, so only later params can follow). Enum values carry no "_" and float slugs
        # are digits and "_", so a parameter-name boundary is unambiguous.
        cut = len(value_part)
        for later in params[i + 1 :]:
            pos = value_part.find(f"_{later.name}_")
            if pos != -1 and pos < cut:
                cut = pos
        raw = value_part[:cut]
        rest = value_part[cut + 1 :] if cut < len(value_part) else ""
        value = raw.replace("_", ".").replace("m", "-") if param.kind == "float" else raw
        parts.append(f"{param.name}={value}")
    return f"{label} ({', '.join(parts)})" if parts else label


def sbm_confidence_key(strategy_key: str) -> str:
    """Node-attribute key of the SBM assignment-confidence column for an SBM-family instance key.

    ``sbm_mode_nested_refine_mcmc`` → ``sbm_confidence_mode_nested_refine_mcmc``;
    ``sbm_assortative_refine_mcmc`` → ``sbm_confidence_assortative_refine_mcmc``. Only populated
    when the instance ran with ``refine=MCMC``; exporters probe the nodes for its presence.
    """
    return SBM_CONFIDENCE_BASE_KEY + strategy_key[len("sbm") :]


def sbm_confidence_display_label(strategy_key: str) -> str:
    """Human label for an SBM-family confidence column, e.g. ``SBM confidence (mode=nested, refine=mcmc)``
    or ``Assortative SBM confidence (refine=mcmc)``."""
    prefix = (
        "Assortative SBM confidence" if canonical_strategy_key(strategy_key) == "sbm_assortative" else "SBM confidence"
    )
    label = strategy_display_label(strategy_key)
    idx = label.find(" (")
    return prefix + (label[idx:] if idx != -1 else "")


def assignment_stability_key(strategy_key: str) -> str:
    """Node-attribute key of a partition's assignment-stability column: ``leiden_directed`` →
    ``assignment_stability_leiden_directed``. Present on the channels the fits were compared on — the ones with a
    tie — when the strategy ran more than one fit; exporters probe the nodes for it."""
    return f"{ASSIGNMENT_STABILITY_BASE_KEY}_{strategy_key}"


def assignment_stability_display_label(strategy_key: str) -> str:
    """Header of an assignment-stability column, e.g. ``Assignment stability: Leiden directed``."""
    return "Assignment stability: " + strategy_display_label(strategy_key)


type CommunityMap = dict[str, int]
type CommunityPalette = dict[int, ColorTuple]


def build_community_label(community_id: int | str, strategy: str) -> str:
    return slugify(f"{community_id}-{strategy}")


def normalize_community_map(community_map: CommunityMap) -> CommunityMap:
    community_counts = Counter(community_map.values())
    ordered = sorted(community_counts.items(), key=lambda item: (-item[1], item[0]))
    remap = {community_id: index for index, (community_id, _) in enumerate(ordered, start=1)}
    return {node_id: remap[community_id] for node_id, community_id in community_map.items()}


def build_community_palette(
    community_map: CommunityMap,
    palette_name: str,
    *,
    reverse: bool = False,
    neutral: "Iterable[int]" = (),
) -> CommunityPalette:
    """One colour per group id, in id order. The ids in ``neutral`` — single channels, the channels without a
    tie: groups that are not communities (:func:`groups_apart`) — take the colour of a channel with no group and
    use up none of the palette, so its colours go to the communities and are not repeated on a lone channel."""
    if not community_map:
        return {}
    total = max(community_map.values())
    apart = set(neutral)
    coloured = [index for index in range(1, total + 1) if index not in apart]
    colors = expand_colors(palette_colors(palette_name, reverse=reverse), len(coloured))
    palette: CommunityPalette = dict.fromkeys(range(1, total + 1), DEFAULT_FALLBACK_COLOR)
    for position, index in enumerate(coloured):
        if position < len(colors):
            palette[index] = parse_color(colors[position])
    return palette


def _merge_isolated_nodes(graph: nx.DiGraph, community_map: CommunityMap) -> CommunityMap:
    """Put every channel without a tie (:func:`network.utils.has_tie`) into one community of their own.

    The community is a new one, never the one a detector happened to give the first of them: Leiden, Louvain
    and CPM leave such a channel alone in its community, but a block model parks it inside a real block, which
    would then be reported with members no tie put there.
    """
    isolated = [node_id for node_id in graph.nodes() if node_id in community_map and not has_tie(graph, node_id)]
    if not isolated:
        return community_map
    residual = max(community_map.values()) + 1
    for node_id in isolated:
        community_map[node_id] = residual
    return community_map


def merges_isolated(strategy_name: str) -> bool:
    """Whether a strategy puts the channels without a tie into one residual group of their own
    (:func:`_merge_isolated_nodes`): the single-graph algorithmic detectors do; KCORE folds them into its
    outermost shell, LEIDEN_TEMPORAL lets the coupling place them, a label group reads their label."""
    return MERGE_ISOLATED_NODES and strategy_name.upper() in _MERGING_STRATEGIES


def residual_group(graph: nx.DiGraph, community_map: CommunityMap, strategy_name: str) -> tuple[int | None, int]:
    """``(id of the residual group, its number of channels)`` in a partition of ``graph`` by ``strategy_name``:
    the group its channels without a tie were put in, which is not a community and is not counted as one.
    ``(None, 0)`` when the strategy keeps no such group or every channel has a tie."""
    if not merges_isolated(strategy_name):
        return None, 0
    tie_less = [node_id for node_id in community_map if node_id in graph and not has_tie(graph, node_id)]
    return (community_map[tie_less[0]], len(tie_less)) if tie_less else (None, 0)


def sets_single_channels_apart(strategy_name: str) -> bool:
    """Whether a strategy's groups of one channel are shown and counted apart from its communities. For a
    detection method a lone channel is the answer "attached to no group", not a community of one; a k-core
    shell or a label can hold a single channel and still be what it says."""
    name = strategy_name.upper()
    return name != "KCORE" and not is_metadata_strategy(name)


def groups_apart(graph: nx.DiGraph, community_map: CommunityMap, strategy_name: str) -> tuple[set[int], int | None]:
    """``(ids of the single-channel groups, id of the group of the channels without a tie)`` in a partition of
    ``graph`` by ``strategy_name``: the groups that are not communities. A channel alone in its group is
    *single* — under a density criterion such as CPM's, typically one that is only cited, whose ties weigh
    too little to qualify for any group — unless it is the lone member of the group without ties
    (:func:`residual_group`). ``(set(), None)`` for the k-core shells and the label groups."""
    if not sets_single_channels_apart(strategy_name):
        return set(), None
    residual, _ = residual_group(graph, community_map, strategy_name)
    sizes = Counter(community_map.values())
    return {group for group, size in sizes.items() if size == 1 and group != residual}, residual


def identical_partitions(partitions: dict[str, CommunityMap], graph: nx.DiGraph) -> list[list[str]]:
    """Sets of keys of ``partitions`` that are one and the same partition of the channels with a tie in ``graph``
    (two keys or more each, in the order given). Read by the CONSENSUS strategy to say when two of its inputs
    are one vote cast twice."""
    nodes = [node_id for node_id in graph if has_tie(graph, node_id)]
    seen: dict[tuple, list[str]] = {}
    for key, community_map in partitions.items():
        relabel: dict[Any, int] = {}
        signature = tuple(relabel.setdefault(community_map.get(node_id), len(relabel)) for node_id in nodes)
        seen.setdefault(signature, []).append(key)
    return [keys for keys in seen.values() if len(keys) > 1]


def _tied_indices(graph: nx.DiGraph, node_ids: list[str]) -> list[int]:
    """Positions in ``node_ids`` of the channels with a tie: the ones the fits of a detector are compared on."""
    return [index for index, node_id in enumerate(node_ids) if has_tie(graph, node_id)]


# ── Fixed parameters of the detectors ─────────────────────────────────────────
#
# Every value below is fixed in the code (not a run option) and is passed explicitly where it is used —
# library defaults included — so FIXED_PARAMETERS (written to the export's PARAMETERS.md) is read from
# the very values the detectors run with.

#: Seed of the first leidenalg optimisation (LEIDEN, LEIDEN_DIRECTED, LEIDEN_CPM, LEIDEN_TEMPORAL, CONSENSUS); run k
#: of a best-of-:data:`LEIDEN_RUNS` fit uses ``LEIDEN_SEED + k``.
LEIDEN_SEED = 0
#: Independent seeded Leiden optimisations per partition; the one with the highest quality is reported. Modularity
#: and CPM landscapes are degenerate — one run lands on one of many near-optimal, mutually dissimilar partitions
#: (Good, de Montjoye & Clauset 2010) — so a single seed reports an arbitrary one. The runs also measure where the
#: reported partition is pinned down (each channel's assignment stability), which needs enough of them: 100 keep a
#: channel's share within a few points from one set of seeds to another.
LEIDEN_RUNS = 100
#: Leiden iterations per optimisation: negative = iterate until an iteration no longer improves the partition.
LEIDEN_N_ITERATIONS = -1
#: Largest community leidenalg may form, in nodes — leidenalg's own default (0 = no limit).
LEIDEN_MAX_COMM_SIZE = 0
#: Modularity resolution γ of LEIDEN, LEIDEN_DIRECTED, LOUVAIN and the CONSENSUS clustering, and of the
#: modularity community_stats reports. leidenalg's ModularityVertexPartition has no resolution parameter (it
#: is standard modularity, γ = 1); networkx's Louvain and modularity receive it explicitly.
MODULARITY_RESOLUTION = 1
#: Seed of the first networkx Louvain run, which randomises the node-visit order; run k uses ``LOUVAIN_SEED + k``.
LOUVAIN_SEED = 0
#: Independent seeded Louvain runs per partition; the one with the highest modularity is reported.
LOUVAIN_RUNS = 50
#: Minimum modularity gain for Louvain to go on to a further aggregation level — networkx's own default.
LOUVAIN_THRESHOLD = 1e-07
#: Maximum number of Louvain aggregation levels — networkx's own default (None = no limit).
LOUVAIN_MAX_LEVEL = None
#: Whether the single-graph detectors put every channel without a tie into one shared community of their
#: own, instead of leaving each where the detector put it (alone, or inside a block for the block models).
MERGE_ISOLATED_NODES = True
#: KCORE coreness floor: isolated nodes (coreness 0) are folded into the 1-shell, the outermost community.
KCORE_MIN_SHELL = 1
#: Default CPM resolution γ of a LEIDEN_CPM / LEIDEN_TEMPORAL token that omits ``resolution`` (or gives
#: ``auto``) — the rule :func:`cpm_density_resolution` applies, to the graph (or each period slice) CPM runs on.
CPM_DEFAULT_RESOLUTION_RULE = (
    "γ = Σ w_ij / (n(n−1)/2): the weighted edge density of the undirected W+Wᵀ projection, on the raw tie "
    "weights, self-loops excluded (0 when n < 2)"
)
#: CPM resolution of LEIDEN_TEMPORAL's interslice coupling layer, as in leidenalg.find_partition_temporal.
TEMPORAL_INTERSLICE_RESOLUTION = 0
#: Weight of every layer (each period slice and the interslice layer) in LEIDEN_TEMPORAL's joint quality —
#: leidenalg's own default (``layer_weights=None`` → 1 per layer).
TEMPORAL_LAYER_WEIGHT = 1
#: How LEIDEN_TEMPORAL's full-range column summarises the per-period partitions (detect_leiden_temporal).
TEMPORAL_PLURALITY_RULE = (
    "each channel's most frequent community across the period slices it appears in; ties go to its latest "
    "period's community when that is among the tied, else to the smallest community id"
)
#: How LEIDEN_TEMPORAL turns its relative coupling ω into the identity-link weight (temporal_interslice_weight).
TEMPORAL_INTERSLICE_SCALE_RULE = (
    "identity-link weight = ω × the mean tie weight of the period slices (the undirected W+Wᵀ projection on the raw "
    "tie weights, self-loops excluded, averaged over every slice's ties)"
)
#: The partitions each LEIDEN_TEMPORAL fit starts the joint optimisation from, in the order tried; the fit keeps the
#: one that ends at the highest joint quality (detect_leiden_temporal). Started only from every channel alone, the
#: optimiser stops far from the best partition: on a real corpus at a weak coupling the best of 100 such fits was
#: below what most fits reach with the three starts, and the fits agreed with the reported one at 0.49 against 0.84
#: (validation/temporal_starts.py).
TEMPORAL_STARTS = ("singletons", "periods", "channels")
#: What each start is, for the run log and PARAMETERS.md.
TEMPORAL_START_LABELS = {
    "singletons": "every channel alone",
    "periods": "each period's own partition",
    "channels": "one community per channel",
}
#: Seeded runs behind each computed starting partition of one LEIDEN_TEMPORAL fit (the periods' own partitions,
#: the one-community-per-channel partition); the best is the start. Each fit has its own seeds, so the fits stay
#: independent and their agreement still measures how well the partition is pinned down.
TEMPORAL_START_RUNS = 10
#: How one LEIDEN_TEMPORAL fit is made (detect_leiden_temporal).
TEMPORAL_STARTS_RULE = (
    "each fit optimises the joint quality from three starting partitions with one seed and keeps the highest: every "
    "channel alone in every period (Leiden's own start); each period's own CPM partition, the solution without "
    "coupling, a community taking the id of the community of the period before it shares most channels with (one "
    "to one, Kuhn–Munkres on the overlaps); and the partition holding each channel in one community over all "
    "periods, the solution under a coupling without bound"
)
#: Most times one optimisation of a LEIDEN_TEMPORAL fit is re-linked and run again (detect_leiden_temporal): the
#: communities of consecutive periods are re-matched by largest overlap — the exact best labelling across the
#: periods for the partitions of the periods as they stand, a move of whole communities the optimiser cannot make —
#: and the optimiser starts again from there, until the quality stops rising.
TEMPORAL_RELINK_ROUNDS = 10
#: Relative gain below which a later start does not replace an earlier one: two starts ending at the same partition
#: differ by rounding only, and the fit is then credited to the earlier.
TEMPORAL_START_TOLERANCE = 1e-12
#: How CONSENSUS turns the input partitions into one (detect_consensus).
CONSENSUS_CLUSTERING_RULE = (
    "one pass: Leiden modularity clustering (best of LEIDEN_RUNS seeds) of the consensus graph, which links two "
    "channels when the share of input partitions co-assigning them is ≥ τ, weighted by that share; channels "
    "without a tie in the graph are left out of the co-assignment counts"
)
#: Seed of the SBM / SBM_ASSORTATIVE fits: fit k seeds graph-tool's own generator (``seed_rng``) and numpy's
#: global one, which graph-tool's Python layer draws from (nested-level shuffles, MCMC sweeps, partition
#: modes), with ``SBM_SEED + k``; the posterior sampling of ``refine=MCMC`` with ``SBM_SEED +
#: SBM_FIT_RESTARTS``. A fit therefore does not depend on the fits before it, and can be made by any process.
#: Non-zero: graph-tool reads ``seed_rng(0)`` as "use the system's entropy source".
SBM_SEED = 42
#: SBM fits the degree-corrected block model — graph-tool's BlockState default.
SBM_DEGREE_CORRECTED = True
#: SBM minimum-description-length fit: merge-split sweeps per multilevel step and their inverse temperature
#: (∞ = greedy descent) — graph-tool's minimize_blockmodel_dl / minimize_nested_blockmodel_dl defaults.
SBM_FIT_NITER = 1
SBM_FIT_BETA = math.inf
#: Independent fits per SBM / SBM_ASSORTATIVE partition; the one with the lowest description length (the most
#: probable partition) is reported — graph-tool's own advice, as a single agglomerative fit can stop in a poor local
#: minimum. Fit k has its own seed (``SBM_SEED + k``), so the set of fits is reproducible. Thirty, not graph-tool's
#: handful: the fits also measure each channel's assignment stability, a share too coarse to read over ten.
SBM_FIT_RESTARTS = 30
#: An SBM-family fit is *within reach* of the reported one when the model finds its partition at most this many
#: times less probable: a description length at most ``ln`` of it nats longer (``SBM_REACH_NATS``). The fit
#: summary counts the other fits within reach and gives their agreement with the reported one, beside the
#: agreement of all of them: a fit that stopped further away says where the optimiser stops, not where the
#: channels belong.
SBM_REACH_ODDS = 100
SBM_REACH_NATS = math.log(SBM_REACH_ODDS)
#: A channel is *settled* in a partition when at least this share of the other seeded fits put it in the community
#: reported for it (its assignment stability). Counted in every fit summary, and the level the split-half check
#: (:func:`_fit_convergence`) is restricted to.
SETTLED_STABILITY = 0.75
#: Zero-temperature merge-split refinement after each SBM fit: this many sweeps of ``SBM_REFINE_NITER`` moves each
#: — graph-tool's documented pattern for improving a minimize_*_blockmodel_dl result.
SBM_REFINE_SWEEPS = 100
SBM_REFINE_NITER = 10
# SBM(refine=MCMC) run lengths: `wait` bounds the multiflip equilibration phase, `samples` is the
# number of posterior partitions collected for the marginals. Modest by graph-tool-docs standards
# (which use wait=1000), sized for Pulpit's few-hundred-to-few-thousand-node citation graphs.
SBM_MCMC_WAIT = 100
SBM_MCMC_SAMPLES = 100
#: refine=MCMC equilibration ends once the ``wait`` criterion has been met this many times, a sweep counting
#: as a change when its relative entropy change is at least ``epsilon`` — graph-tool's mcmc_equilibrate
#: defaults.
SBM_MCMC_NBREAKS = 2
SBM_MCMC_EPSILON = 0
#: refine=MCMC: merge-split sweeps per MCMC step (equilibration and sampling alike — one posterior sample is
#: taken per step).
SBM_MCMC_SWEEP_NITER = 10
#: refine=MCMC inverse temperature — graph-tool's default (1 = sampling the posterior itself).
SBM_MCMC_BETA = 1.0
#: refine=MCMC moves are graph-tool's merge-split (multiflip) moves — mcmc_equilibrate's default.
SBM_MCMC_MULTIFLIP = True
#: Empty hierarchy levels appended to a nested SBM fit before refine=MCMC, so the hierarchy can grow during
#: sampling — graph-tool's documented equilibration pattern.
SBM_NESTED_PAD_LEVELS = 4
#: refine=MCMC partition mode (Peixoto 2021, ``PartitionModeState``): align the sample labels first
#: (graph-tool's default) and iterate the alignment until it converges.
SBM_MODE_RELABEL = True
SBM_MODE_CONVERGE = True
#: ``reported`` in a refine=MCMC fit summary: the partition is this one, not the best point fit, and the
#: summary's ``stability`` / ``identical_share`` are the point fits' agreement with it.
SBM_MCMC_REPORTED = "posterior max-marginal"
# Zero-temperature merge-split sweeps refining each planted-partition fit (started from graph-tool's multilevel
# minimize_blockmodel_dl) — the value used in graph-tool's own PPBlockState documentation example.
PP_GREEDY_NITER = 1000
#: Inverse temperature of the planted-partition greedy fit (∞ = zero temperature).
PP_GREEDY_BETA = math.inf
#: Which planted-partition model is fitted: False = the non-uniform one of Zhang & Peixoto (2020, §III.A), a
#: within-community rate for each community and one rate between communities; True = one within rate for all.
PP_UNIFORM = False
#: How a planted-partition result is read for cohesion (:func:`_cohesion_reading`).
PP_COHESION_RULE = (
    "on the undirected, unweighted graph the model is fitted on, a group of degree sum d is expected d²/4m ties "
    "inside (m the ties); the partition is assortative when the share of ties inside its groups exceeds the share "
    "expected (modularity above 0), and a group is cohesive when it holds more ties inside than expected"
)

_SOURCE = "network/community.py"
_LEIDENALG_STRATEGIES = ("LEIDEN", "LEIDEN_DIRECTED", "LEIDEN_CPM", "LEIDEN_TEMPORAL", "CONSENSUS")
_MERGING_STRATEGIES = ("LEIDEN", "LEIDEN_DIRECTED", "LEIDEN_CPM", "LOUVAIN", "SBM", "SBM_ASSORTATIVE", "CONSENSUS")
_SBM_STRATEGIES = ("SBM", "SBM_ASSORTATIVE")
_BEST_OF_N_STRATEGIES = (*_LEIDENALG_STRATEGIES, "LOUVAIN", *_SBM_STRATEGIES)


def _per_strategy(
    strategies: tuple[str, ...], *, name: str, value: object, affects: str, constant: str, note: str = ""
) -> tuple[FixedParameter, ...]:
    """One :class:`FixedParameter` per strategy family sharing a constant, scoped ``strategy:<TOKEN>``."""
    return tuple(
        FixedParameter(
            name=name,
            value=value,
            scope=f"strategy:{strategy}",
            affects=affects,
            source=f"{_SOURCE}: {constant}",
            note=note,
        )
        for strategy in strategies
    )


#: The values fixed in this module that shape community detection (``PARAMETERS.md``). Strategy parameters
#: given in a token, ``--community-backbone-alpha`` and the palette are run options, not listed here; the
#: value a strategy uses for an *omitted* token parameter is.
FIXED_PARAMETERS: tuple[FixedParameter, ...] = (
    *_per_strategy(
        _LEIDENALG_STRATEGIES,
        name="Leiden random seed",
        value=LEIDEN_SEED,
        affects="Seeds the first of the Leiden runs (run k uses this + k), so the set of runs — and hence the "
        "reported partition — is reproducible.",
        constant="LEIDEN_SEED",
    ),
    *_per_strategy(
        _LEIDENALG_STRATEGIES,
        name="Leiden runs",
        value=LEIDEN_RUNS,
        affects="Independent seeded optimisations per partition; the highest-quality one is reported and the "
        "runs' agreement with it is recorded as the partition's stability (summary.json community_fits), channel "
        "by channel as its assignment stability and community by community in the community table.",
        constant="LEIDEN_RUNS",
        note="Modularity and CPM landscapes are degenerate: single runs land on different near-optimal "
        "partitions (Good, de Montjoye & Clauset 2010).",
    ),
    *_per_strategy(
        _BEST_OF_N_STRATEGIES,
        name="Settled channel threshold",
        value=SETTLED_STABILITY,
        affects="A channel counts as settled when at least this share of the other seeded fits put it in the "
        "community reported for it; the fit summary counts the settled channels and repeats its split-half check "
        "on them (summary.json community_fits: settled, split_half_settled).",
        constant="SETTLED_STABILITY",
        note="Each fit's communities are first matched one-to-one to the reported ones by maximum overlap (Peixoto "
        "2021). On a real corpus the best fits of separate sets of seeds agreed exactly on the channels at or above "
        "this level, and differed only on the others.",
    ),
    *_per_strategy(
        _LEIDENALG_STRATEGIES,
        name="Leiden iterations",
        value=LEIDEN_N_ITERATIONS,
        affects="Number of full Leiden iterations (local moves, refinement, aggregation) per optimisation; "
        "negative = iterate until an iteration no longer improves the quality function.",
        constant="LEIDEN_N_ITERATIONS",
    ),
    *_per_strategy(
        _LEIDENALG_STRATEGIES,
        name="Leiden maximum community size",
        value=LEIDEN_MAX_COMM_SIZE,
        affects="Largest community, in channels, the Leiden optimiser may form; 0 = no limit.",
        constant="LEIDEN_MAX_COMM_SIZE",
        note="leidenalg's own default, passed explicitly.",
    ),
    *_per_strategy(
        ("LEIDEN", "LEIDEN_DIRECTED", "LOUVAIN", "CONSENSUS"),
        name="Modularity resolution γ",
        value=MODULARITY_RESOLUTION,
        affects="Resolution of the modularity objective the partition maximises: 1 = standard modularity; a "
        "higher value would favour more, smaller communities.",
        constant="MODULARITY_RESOLUTION",
        note="Inherent to leidenalg's ModularityVertexPartition (LEIDEN, LEIDEN_DIRECTED, the CONSENSUS "
        "clustering), which takes no resolution parameter; passed explicitly to networkx's Louvain, whose own "
        "default it is.",
    ),
    *_per_strategy(
        _MERGING_STRATEGIES,
        name="Merge isolated channels",
        value=MERGE_ISOLATED_NODES,
        affects="Channels with no tie to another channel in the graph the detection ran on all share one "
        "community of their own, instead of each staying where the detector put it (alone, or inside a block "
        "for the block models). The shared community is a display convenience: these channels are left out of "
        "the CONSENSUS co-assignment counts, of the partition-comparison matrices and of the fits' stability.",
        constant="MERGE_ISOLATED_NODES",
    ),
    FixedParameter(
        name="CPM resolution γ when omitted",
        value=CPM_DEFAULT_RESOLUTION_RULE,
        scope="strategy:LEIDEN_CPM",
        affects="A LEIDEN_CPM token without a resolution (or with resolution=auto) runs at this γ, so a "
        "community is a group denser than the network as a whole, whatever the scale of the weights.",
        source=f"{_SOURCE}: CPM_DEFAULT_RESOLUTION_RULE",
        note="CPM at γ = density is the Reichardt & Bornholdt (2006) quality with an Erdős–Rényi null at "
        "γ_RB = 1 (cpm_density_resolution).",
    ),
    FixedParameter(
        name="Slice resolution γ when omitted",
        value=CPM_DEFAULT_RESOLUTION_RULE,
        scope="strategy:LEIDEN_TEMPORAL",
        affects="A LEIDEN_TEMPORAL token without a resolution (or with resolution=auto) gives each period slice "
        "its own γ by this rule, computed on that slice.",
        source=f"{_SOURCE}: CPM_DEFAULT_RESOLUTION_RULE",
        note="A per-slice null model, as in Mucha et al. (2010) (temporal_slice_resolutions).",
    ),
    FixedParameter(
        name="Coupling ω when omitted",
        value=TEMPORAL_DEFAULT_INTERSLICE,
        scope="strategy:LEIDEN_TEMPORAL",
        affects="Coupling of the identity link tying each channel to itself in adjacent periods when a "
        "LEIDEN_TEMPORAL token omits interslice, as a multiple of the slices' mean tie weight (1 = as strong as an "
        "average tie); higher = smoother, more persistent communities across periods.",
        source=f"{_SOURCE}: TEMPORAL_DEFAULT_INTERSLICE",
    ),
    FixedParameter(
        name="Coupling ω scale",
        value=TEMPORAL_INTERSLICE_SCALE_RULE,
        scope="strategy:LEIDEN_TEMPORAL",
        affects="Turns the relative ω of every LEIDEN_TEMPORAL token into the absolute identity-link weight, so "
        "the same ω couples the periods equally strongly under every --edge-weight-strategy (the absolute weight "
        "used is recorded in summary.json community_fits, as interslice_weight).",
        source=f"{_SOURCE}: TEMPORAL_INTERSLICE_SCALE_RULE",
    ),
    FixedParameter(
        name="Interslice-layer resolution",
        value=TEMPORAL_INTERSLICE_RESOLUTION,
        scope="strategy:LEIDEN_TEMPORAL",
        affects="CPM resolution of the layer holding the identity links: 0, so the coupling only rewards "
        "keeping a channel in the same community across periods and adds no size penalty of its own.",
        source=f"{_SOURCE}: TEMPORAL_INTERSLICE_RESOLUTION",
        note="As in leidenalg.find_partition_temporal.",
    ),
    FixedParameter(
        name="Layer weight",
        value=TEMPORAL_LAYER_WEIGHT,
        scope="strategy:LEIDEN_TEMPORAL",
        affects="Weight of each period slice, and of the interslice layer, in the joint multislice quality; equal "
        "weights make every period count the same.",
        source=f"{_SOURCE}: TEMPORAL_LAYER_WEIGHT",
        note="leidenalg's own default (layer_weights=None), passed explicitly.",
    ),
    FixedParameter(
        name="Starting partitions of a fit",
        value=TEMPORAL_STARTS_RULE,
        scope="strategy:LEIDEN_TEMPORAL",
        affects="Each of the seeded fits is the best of three optimisations of the same joint quality, so the "
        "reported partition is never below what the usual start alone reaches, and the fits agree where the data "
        "decide. summary.json community_fits records how many fits each start gave (starts) and which gave the "
        "reported one (reported_start).",
        source=f"{_SOURCE}: TEMPORAL_STARTS_RULE",
        note="The two computed starts are the exact solutions at the two ends of the coupling (ω = 0 and ω without "
        "bound). Near the coupling where they are worth the same the fits divide between them and the stability "
        "is lower.",
    ),
    FixedParameter(
        name="Re-linking rounds",
        value=TEMPORAL_RELINK_ROUNDS,
        scope="strategy:LEIDEN_TEMPORAL",
        affects="After each optimisation the communities of consecutive periods are matched again by largest "
        "overlap (Kuhn–Munkres), which is the best labelling across the periods for the periods' partitions as "
        "they stand, and the optimiser runs again from there; repeated until the joint quality stops rising, at "
        "most this many times. At interslice=0, where no labelling across the periods is better than another, the "
        "re-linked one is reported: a community keeps its id where it continues.",
        source=f"{_SOURCE}: TEMPORAL_RELINK_ROUNDS",
        note="The optimiser moves channels and whole communities; re-attaching one period's part of a community to "
        "another community is neither. The quality never falls.",
    ),
    FixedParameter(
        name="Runs behind each starting partition",
        value=TEMPORAL_START_RUNS,
        scope="strategy:LEIDEN_TEMPORAL",
        affects="Each computed starting partition of a fit is the best of this many seeded runs (of each period on "
        "its own; of the channels over all periods), with seeds of the fit's own.",
        source=f"{_SOURCE}: TEMPORAL_START_RUNS",
        note="On a real corpus 10 runs brought the stability within 0.03 of what 20 give (0.84 against 0.87: "
        "validation/temporal_starts.py --start-runs 20).",
    ),
    FixedParameter(
        name="Full-range plurality rule",
        value=TEMPORAL_PLURALITY_RULE,
        scope="strategy:LEIDEN_TEMPORAL",
        affects="Sets the full-range LEIDEN_TEMPORAL column (map, tables, exports) — a summary of the per-period "
        "partitions, not a detection of the full-range graph.",
        source=f"{_SOURCE}: TEMPORAL_PLURALITY_RULE",
    ),
    FixedParameter(
        name="Louvain random seed",
        value=LOUVAIN_SEED,
        scope="strategy:LOUVAIN",
        affects="Seeds the first Louvain run (run k uses this + k); networkx's Louvain randomises the node-visit "
        "order, so the seeds make the set of runs — and the reported partition — reproducible.",
        source=f"{_SOURCE}: LOUVAIN_SEED",
    ),
    FixedParameter(
        name="Louvain runs",
        value=LOUVAIN_RUNS,
        scope="strategy:LOUVAIN",
        affects="Independent seeded Louvain runs; the highest-modularity one is reported and the runs' agreement "
        "with it is recorded as the partition's stability (summary.json community_fits), channel by channel as its "
        "assignment stability and community by community in the community table.",
        source=f"{_SOURCE}: LOUVAIN_RUNS",
    ),
    FixedParameter(
        name="Louvain level threshold",
        value=LOUVAIN_THRESHOLD,
        scope="strategy:LOUVAIN",
        affects="Louvain stops aggregating once a level raises modularity by less than this.",
        source=f"{_SOURCE}: LOUVAIN_THRESHOLD",
        note="networkx's own default, passed explicitly.",
    ),
    FixedParameter(
        name="Louvain maximum levels",
        value=LOUVAIN_MAX_LEVEL,
        scope="strategy:LOUVAIN",
        affects="Maximum number of Louvain aggregation levels; None = no limit (the level threshold stops it).",
        source=f"{_SOURCE}: LOUVAIN_MAX_LEVEL",
        note="networkx's own default, passed explicitly.",
    ),
    FixedParameter(
        name="K-core shell floor",
        value=KCORE_MIN_SHELL,
        scope="strategy:KCORE",
        affects="Isolated channels (coreness 0) are folded into the 1-shell, the outermost community, rather "
        "than forming a 0-shell of their own.",
        source=f"{_SOURCE}: KCORE_MIN_SHELL",
    ),
    FixedParameter(
        name="SBM mode when omitted",
        value=SBM_DEFAULT_MODE,
        scope="strategy:SBM",
        affects="An SBM token without a mode fits the nested SBM and reads its partition at the finest level.",
        source=f"{_SOURCE}: SBM_DEFAULT_MODE",
        note="Nested SBM: Peixoto (2017).",
    ),
    FixedParameter(
        name="SBM weights when omitted",
        value=SBM_DEFAULT_WEIGHTS,
        scope="strategy:SBM",
        affects="An SBM token without weights (empty) fits the binary citation structure, so the partition is "
        "invariant to --edge-weight-strategy.",
        source=f"{_SOURCE}: SBM_DEFAULT_WEIGHTS",
    ),
    *_per_strategy(
        _SBM_STRATEGIES,
        name="SBM refinement when omitted",
        value=SBM_DEFAULT_REFINE,
        affects="A token without refine (empty) reports the single point estimate — no posterior sampling and "
        "no confidence column.",
        constant="SBM_DEFAULT_REFINE",
    ),
    *_per_strategy(
        _SBM_STRATEGIES,
        name="graph-tool seed",
        value=SBM_SEED,
        affects="Seeds graph-tool's generator (seed_rng) and numpy's global one for the duration of every fit, "
        "so the same graph gives the same blocks (and refine=MCMC confidences) on every run. Fit k uses this "
        "seed + k, the posterior sampling of refine=MCMC this seed + the number of fits.",
        constant="SBM_SEED",
        note="Non-zero on purpose: graph-tool reads seed_rng(0) as 'use the system's entropy source'. numpy's "
        "previous global state is restored after the fit. Until Pulpit 0.30 the fits drew on one continuing "
        "stream from this seed: partitions of earlier exports come from other fits.",
    ),
    FixedParameter(
        name="Degree correction",
        value=SBM_DEGREE_CORRECTED,
        scope="strategy:SBM",
        affects="Fits the degree-corrected SBM, so blocks reflect structure beyond each channel's in/out-degree.",
        source=f"{_SOURCE}: SBM_DEGREE_CORRECTED",
        note="Karrer & Newman (2011); graph-tool's BlockState default, passed explicitly.",
    ),
    *_per_strategy(
        _SBM_STRATEGIES,
        name="Fit sweeps per step",
        value=SBM_FIT_NITER,
        affects="Merge-split sweeps per step of the multilevel minimum-description-length fit (the nested fit "
        "repeats the step level by level until the description length stops changing).",
        constant="SBM_FIT_NITER",
        note="graph-tool's minimize_blockmodel_dl / minimize_nested_blockmodel_dl default, passed explicitly; "
        "the other multilevel-sweep settings are graph-tool's defaults.",
    ),
    *_per_strategy(
        _SBM_STRATEGIES,
        name="Fit inverse temperature β",
        value=SBM_FIT_BETA,
        affects="Inverse temperature of the minimum-description-length fit: ∞ = greedy descent.",
        constant="SBM_FIT_BETA",
        note="graph-tool's minimize_blockmodel_dl / minimize_nested_blockmodel_dl default, passed explicitly.",
    ),
    *_per_strategy(
        _SBM_STRATEGIES,
        name="Fit restarts",
        value=SBM_FIT_RESTARTS,
        affects="Independent fits per partition; the one with the lowest description length (the most probable "
        "partition) is reported and the fits' agreement with it is recorded as the partition's stability "
        "(summary.json community_fits), channel by channel as its assignment stability and community by community "
        "in the community table.",
        constant="SBM_FIT_RESTARTS",
        note="A single agglomerative fit can stop in a poor local minimum; graph-tool's documentation advises "
        "repeating it and keeping the smallest description length. Whether the number is enough on a network is "
        "a check of the calibration (SBM fits), which a saved calibration can raise.",
    ),
    *_per_strategy(
        _SBM_STRATEGIES,
        name="Fits within reach: odds",
        value=SBM_REACH_ODDS,
        affects="A fit is within reach of the reported one when the model finds its partition at most this many "
        "times less probable (a description length at most ln of it nats longer). The fit summary counts the "
        "other fits within reach and gives their agreement with the reported one: a low stability over all the "
        "fits with a high one within reach means that the optimiser often stops far from the best partition, "
        "not that the partition is uncertain; no other fit within reach means that more fits could still find "
        "a shorter description.",
        constant="SBM_REACH_ODDS",
        note="A description length is minus the log of the partition's posterior probability, up to a constant: "
        "a difference in nats is a log of posterior odds (Peixoto 2014).",
    ),
    FixedParameter(
        name="Refinement sweeps",
        value=SBM_REFINE_SWEEPS,
        scope="strategy:SBM",
        affects="Zero-temperature merge-split sweeps run after every fit to lower its description length further "
        "before the fits are compared.",
        source=f"{_SOURCE}: SBM_REFINE_SWEEPS",
        note="graph-tool's documented refinement pattern.",
    ),
    FixedParameter(
        name="Refinement moves per sweep",
        value=SBM_REFINE_NITER,
        scope="strategy:SBM",
        affects="Merge-split moves (niter) in each refinement sweep.",
        source=f"{_SOURCE}: SBM_REFINE_NITER",
    ),
    FixedParameter(
        name="Planted-partition greedy sweeps",
        value=PP_GREEDY_NITER,
        scope="strategy:SBM_ASSORTATIVE",
        affects="Zero-temperature merge-split sweeps refining each multilevel planted-partition fit before the "
        "fits are compared.",
        source=f"{_SOURCE}: PP_GREEDY_NITER",
        note="The value in graph-tool's PPBlockState documentation example.",
    ),
    FixedParameter(
        name="Planted-partition result: cohesion",
        value=PP_COHESION_RULE,
        scope="strategy:SBM_ASSORTATIVE",
        affects="The model does not ask its groups to hold more ties inside than between: where the channels "
        "divide into those that cite and those that are cited, the shortest description is that division. A "
        "result that is not assortative is reported with a warning, is no input for CONSENSUS (while two other "
        "inputs remain) and is never the automatic basis of the module roles; the fit summary counts the groups "
        "that are not cohesive.",
        source=f"{_SOURCE}: PP_COHESION_RULE",
        note="Pulpit's own reading of the fitted partition; the description length itself is unchanged.",
    ),
    FixedParameter(
        name="Planted-partition model",
        value=PP_UNIFORM,
        scope="strategy:SBM_ASSORTATIVE",
        affects="False = the non-uniform planted partition (Zhang & Peixoto 2020, §III.A): a within-community "
        "rate for each community and one rate between communities, degree-corrected. True would fit a single "
        "within-community rate. The fits, their description lengths and the posterior all use it.",
        source=f"{_SOURCE}: PP_UNIFORM",
        note="graph-tool's PPBlockState default (uniform=False), passed explicitly.",
    ),
    FixedParameter(
        name="Planted-partition inverse temperature β",
        value=PP_GREEDY_BETA,
        scope="strategy:SBM_ASSORTATIVE",
        affects="Inverse temperature of the planted-partition fit: ∞ = greedy descent of the description length.",
        source=f"{_SOURCE}: PP_GREEDY_BETA",
    ),
    *_per_strategy(
        _SBM_STRATEGIES,
        name="MCMC equilibration wait",
        value=SBM_MCMC_WAIT,
        affects="refine=MCMC: equilibration runs until this many steps pass without a new description-length "
        "record (repeated per the equilibration breaks).",
        constant="SBM_MCMC_WAIT",
        note="graph-tool's documentation uses 1000; sized for Pulpit's few-hundred-to-few-thousand-node graphs.",
    ),
    *_per_strategy(
        _SBM_STRATEGIES,
        name="MCMC equilibration breaks",
        value=SBM_MCMC_NBREAKS,
        affects="refine=MCMC: equilibration ends once the wait criterion has been met this many times.",
        constant="SBM_MCMC_NBREAKS",
        note="graph-tool's mcmc_equilibrate default, passed explicitly.",
    ),
    *_per_strategy(
        _SBM_STRATEGIES,
        name="MCMC equilibration change threshold",
        value=SBM_MCMC_EPSILON,
        affects="refine=MCMC: relative entropy change below which an equilibration step counts as no change; "
        "0 = only new description-length records reset the wait.",
        constant="SBM_MCMC_EPSILON",
        note="graph-tool's mcmc_equilibrate default, passed explicitly.",
    ),
    *_per_strategy(
        _SBM_STRATEGIES,
        name="MCMC posterior samples",
        value=SBM_MCMC_SAMPLES,
        affects="refine=MCMC: posterior partitions collected after equilibration; each channel's community is "
        "its max-marginal block across them and its confidence the share of samples agreeing.",
        constant="SBM_MCMC_SAMPLES",
    ),
    *_per_strategy(
        _SBM_STRATEGIES,
        name="MCMC sweeps per step",
        value=SBM_MCMC_SWEEP_NITER,
        affects="refine=MCMC: merge-split sweeps per MCMC step, in equilibration and sampling (one sample per step).",
        constant="SBM_MCMC_SWEEP_NITER",
    ),
    *_per_strategy(
        _SBM_STRATEGIES,
        name="MCMC inverse temperature β",
        value=SBM_MCMC_BETA,
        affects="refine=MCMC: inverse temperature of the chain; 1 = sampling the posterior itself.",
        constant="SBM_MCMC_BETA",
        note="graph-tool's default, passed explicitly.",
    ),
    *_per_strategy(
        _SBM_STRATEGIES,
        name="MCMC merge-split moves",
        value=SBM_MCMC_MULTIFLIP,
        affects="refine=MCMC: the chain uses merge-split (multiflip) moves rather than single-node moves.",
        constant="SBM_MCMC_MULTIFLIP",
        note="graph-tool's mcmc_equilibrate default, passed explicitly.",
    ),
    FixedParameter(
        name="Nested hierarchy padding",
        value=SBM_NESTED_PAD_LEVELS,
        scope="strategy:SBM",
        affects="refine=MCMC with mode=NESTED: empty hierarchy levels appended before sampling so the hierarchy "
        "can grow.",
        source=f"{_SOURCE}: SBM_NESTED_PAD_LEVELS",
        note="graph-tool's documented equilibration pattern.",
    ),
    *_per_strategy(
        _SBM_STRATEGIES,
        name="Partition-mode label alignment",
        value=SBM_MODE_RELABEL,
        affects="refine=MCMC: posterior samples are aligned to a common labelling before each channel's "
        "max-marginal block and confidence are read.",
        constant="SBM_MODE_RELABEL",
        note="Peixoto (2021), PartitionModeState; graph-tool's default, passed explicitly.",
    ),
    *_per_strategy(
        _SBM_STRATEGIES,
        name="Partition-mode convergence",
        value=SBM_MODE_CONVERGE,
        affects="refine=MCMC: the label alignment is iterated until it converges, not run once.",
        constant="SBM_MODE_CONVERGE",
        note="Peixoto (2021), PartitionModeState.",
    ),
    FixedParameter(
        name="Consensus threshold τ when omitted",
        value=CONSENSUS_DEFAULT_THRESHOLD,
        scope="strategy:CONSENSUS",
        affects="A CONSENSUS token without a threshold links two channels in the consensus graph only when at "
        "least this share of the input partitions co-assign them (0.5 = at least half: one of two inputs is enough).",
        source=f"{_SOURCE}: CONSENSUS_DEFAULT_THRESHOLD",
        note="Lancichinetti & Fortunato (2012).",
    ),
    FixedParameter(
        name="Consensus clustering",
        value=CONSENSUS_CLUSTERING_RULE,
        scope="strategy:CONSENSUS",
        affects="How the consensus partition is drawn from the inputs; Lancichinetti & Fortunato's re-clustering "
        "loop is not run, as deterministic inputs make it a fixed point after one pass.",
        source=f"{_SOURCE}: CONSENSUS_CLUSTERING_RULE",
    ),
)


# ── Shared scaffolding for the per-algorithm detect_* functions ────────────────


def _node_id_index(graph: nx.DiGraph) -> tuple[list[str], dict[str, int]]:
    """Stable sorted ``node_ids`` plus ``{node_id: index}`` map. Used by every
    igraph- or matrix-based detector to translate between str ids and 0..n-1 indices."""
    node_ids = sorted(graph.nodes())
    return node_ids, {node_id: index for index, node_id in enumerate(node_ids)}


# ``build_graph`` stores two weights per edge: ``weight`` — rescaled to 10·w/max(w) *per graph*, the
# display / layout scale — and ``weight_raw`` — the un-rescaled tie weight in the units of
# ``--edge-weight-strategy``. Modularity (LEIDEN, LEIDEN_DIRECTED, LOUVAIN) is invariant to a uniform
# rescale, so those detectors keep ``weight``; CPM's resolution γ (LEIDEN_CPM, LEIDEN_TEMPORAL) and the
# weighted SBM's edge covariates read weights in absolute units, so they use the raw value — otherwise
# the same γ would mean a different density on every graph / year / weight strategy, and a
# ``TOTAL`` count graph would reach SBM(weights=POISSON) as non-integers (``network.utils.tie_weight_key``
# picks the attribute).


def _build_directed_igraph(
    graph: nx.DiGraph, node_ids: list[str], node_id_map: dict[str, int]
) -> tuple[ig.Graph, list[float]]:
    """Build a directed igraph from a NetworkX DiGraph preserving edge weights."""
    ig_graph = ig.Graph(n=len(node_ids), directed=True)
    edges = [(node_id_map[s], node_id_map[t]) for s, t in graph.edges()]
    weights = [graph.edges[s, t].get("weight", 1.0) for s, t in graph.edges()]
    ig_graph.add_edges(edges)
    return ig_graph, weights


def _assign_from_membership(membership: Iterable[int], node_ids: list[str]) -> CommunityMap:
    """Build {node_id: community_index} from a membership vector aligned with ``node_ids``."""
    return {node_ids[index]: int(community) + 1 for index, community in enumerate(membership)}


# ── Best-of-N fitting ─────────────────────────────────────────────────────────
#
# Every algorithmic detector is a stochastic optimiser over a degenerate landscape: different seeds return
# different, comparably good partitions (Good, de Montjoye & Clauset 2010). Each detector therefore runs several
# seeded fits and reports the best one by its own objective; ``diagnostics_out`` receives how the fits compare,
# so an export records how reproducible each partition is (summary.json ``community_fits``, PARAMETERS.md).
#
# The best fit is still one of several near-equal ones, and a larger set of seeds does not settle which: the
# partitions at the top differ on a minority of channels the objective does not place. So the same fits also say
# *where* the reported partition is pinned down — each channel's assignment stability, each community's stability
# (:class:`AssignmentStability`) — and whether the fits were enough (:func:`_fit_convergence`).


@dataclass
class AssignmentStability:
    """Where the seeded fits of one detection pin its reported partition down (filled by the detector).

    ``channels`` maps each compared channel — one with a tie — to its *assignment stability*: the share of the
    other fits that put it in the community reported for it. ``communities`` maps each reported community (its
    final id) to its stability: its mean Jaccard similarity with the most similar community of each other fit.
    Both stay empty for a deterministic strategy or a single fit.

    ``fit_nodes`` and ``fits`` keep the other fits themselves: the compared channel ids and, per fit, its community
    labels in that order (labels mean nothing across fits). They let a figure read off the reported partition be
    read again off each fit — the role stability of ``MODULEROLE`` — and reach the graph through
    :func:`write_assignment_stability`.
    """

    channels: dict[str, float] = field(default_factory=dict)
    communities: dict[int, float] = field(default_factory=dict)
    fit_nodes: list[str] = field(default_factory=list)
    fits: list[list[Any]] = field(default_factory=list)


@dataclass
class _FitAgreement:
    """How a set of fits agrees with the reported partition, over the ``positions`` they are compared on.

    ``stability`` is the mean Adjusted Rand Index of the fits to the reported partition (``None`` without a fit),
    ``identical`` the number of fits equal to it; ``channel`` and ``community`` hold, per compared position, the
    two figures of :func:`_assignment_stability` (empty without a fit), and ``fits`` each fit's labels at those
    positions.
    """

    positions: list[int]
    stability: float | None = None
    identical: int = 0
    channel: list[float] = field(default_factory=list)
    community: list[float] = field(default_factory=list)
    fits: list[list[Any]] = field(default_factory=list)


def _assignment_stability(reported: Sequence[Any], fits: Sequence[Sequence[Any]]) -> tuple[list[float], list[float]]:
    """How far ``fits`` reproduce the ``reported`` partition, position by position: two lists over its positions.

    The first is each position's *assignment stability*: the share of the fits that place it in its reported
    community. Community ids mean nothing across fits, so each fit's communities are first matched one-to-one to
    the reported ones by maximum overlap — Kuhn–Munkres on the contingency table, the partition alignment of
    Peixoto (2021) — and a position agrees when its community in the fit is the one matched to its reported one.

    The second is the stability of the position's reported community: the mean, over the fits, of the community's
    Jaccard similarity with the fit's most similar community (the cluster-wise stability of Hennig 2007, taken
    across seeds instead of bootstrap samples). A community the fits keep whole reads 1; one they split, merge or
    scatter reads lower, whichever channels moved.

    Both lists are empty without a fit to compare.
    """
    import numpy as np
    from scipy.optimize import linear_sum_assignment

    if not len(fits) or not len(reported):
        return [], []
    _, reference = np.unique(np.asarray(reported), return_inverse=True)
    reference = reference.ravel()
    n_reference = int(reference.max()) + 1
    sizes = np.bincount(reference, minlength=n_reference)
    agree = np.zeros(len(reference))
    jaccard = np.zeros(n_reference)
    for labels in fits:
        _, other = np.unique(np.asarray(labels), return_inverse=True)
        other = other.ravel()
        table = np.zeros((n_reference, int(other.max()) + 1), dtype=np.int64)
        np.add.at(table, (reference, other), 1)
        rows, columns = linear_sum_assignment(table, maximize=True)
        matched = np.full(table.shape[1], -1)
        matched[columns] = rows
        agree += matched[other] == reference
        union = sizes[:, None] + table.sum(axis=0)[None, :] - table
        jaccard += (table / union).max(axis=1)
    return (agree / len(fits)).tolist(), (jaccard / len(fits))[reference].tolist()


def _agreement(reported: Any, fits: "list[Any]", compare_on: "list[int] | None") -> _FitAgreement:
    """How ``fits`` agree with ``reported`` (:class:`_FitAgreement`), over the positions in ``compare_on`` —
    every position when it is ``None`` or empty."""
    from sklearn.metrics import adjusted_rand_score

    positions = list(compare_on) if compare_on else list(range(len(reported)))

    def kept(labels: Any) -> list[Any]:
        return [labels[index] for index in positions]

    reference = kept(reported)
    others = [kept(labels) for labels in fits]
    scores = [float(adjusted_rand_score(reference, labels)) for labels in others]
    channel, community = _assignment_stability(reference, others)
    return _FitAgreement(
        positions=positions,
        stability=round(sum(scores) / len(scores), 4) if scores else None,
        identical=sum(1 for score in scores if score >= 1.0 - 1e-12),
        channel=channel,
        community=community,
        fits=others,
    )


def _fit_convergence(
    runs: "list[tuple[float, Any]]", agreement: _FitAgreement, *, minimise: bool = False
) -> dict[str, Any]:
    """Whether another set of seeds would have reported the same partition: figures of the fit summary.

    ``compared`` is the number of positions the fits are compared on (the channels with a tie) and ``settled`` how
    many of them reach :data:`SETTLED_STABILITY` (``settled_at``). ``split_half`` repeats the detection's own
    choice on two halves of the fits — the even-numbered and the odd-numbered ones — and gives the Adjusted Rand
    Index between the two best fits: what a run with half the fits and other seeds would have reported, against
    another such run. ``split_half_settled`` is the same index over the settled channels only.

    A ``split_half`` of 1 says the fits were enough to find one best partition. Below 1 the two halves stop at
    different ones — too few fits, or several partitions of nearly the same quality, which no number of fits
    tells apart — and ``split_half_settled`` says how much of that disagreement reaches the settled channels:
    near 1, the two would-be answers differ only where the channels are unsettled anyway. ``None`` where there
    is nothing to compare (a single fit; fewer than two settled channels).
    """
    from sklearn.metrics import adjusted_rand_score

    summary: dict[str, Any] = {
        "compared": len(agreement.positions),
        "settled": None,
        "settled_at": SETTLED_STABILITY,
        "split_half": None,
        "split_half_settled": None,
    }
    if not agreement.channel:
        return summary
    settled = [index for index, share in enumerate(agreement.channel) if share >= SETTLED_STABILITY]
    summary["settled"] = len(settled)
    halves = [runs[0::2], runs[1::2]]
    if all(halves):
        pick = min if minimise else max
        first, second = (
            [labels[index] for index in agreement.positions]
            for _, labels in (pick(half, key=lambda run: float(run[0])) for half in halves)
        )
        summary["split_half"] = round(float(adjusted_rand_score(first, second)), 4)
        if len(settled) >= 2:
            summary["split_half_settled"] = round(
                float(adjusted_rand_score([first[index] for index in settled], [second[index] for index in settled])),
                4,
            )
    return summary


def _select_best_run(
    runs: "list[tuple[float, Any]]",
    *,
    objective: str,
    minimise: bool = False,
    diagnostics_out: "dict[str, Any] | None" = None,
    compare_on: "list[int] | None" = None,
    agreement_out: "list[_FitAgreement] | None" = None,
) -> int:
    """Index of the best of several seeded fits, recording how much the fits agree with it.

    ``runs`` holds one ``(quality, labels)`` pair per fit, ``labels`` a community id per node over one fixed node
    order. The best fit has the highest quality — the lowest with ``minimise`` (a description length) — and a tie
    goes to the earliest fit, so the choice is deterministic. ``diagnostics_out`` receives ``objective``, ``runs``,
    ``best`` / ``worst`` quality, ``stability`` — the mean Adjusted Rand Index of the other fits to the reported
    one (``None`` for a single fit) —, ``identical_share``, the share of fits that found exactly the reported
    partition, and the figures of :func:`_fit_convergence`. ``compare_on`` holds the positions the fits are
    compared on, the channels with a tie (:func:`_tied_indices`): a channel without one is placed by no tie, alone
    by some detectors and anywhere by a block model, so it would read as agreement or as noise. Every position
    when it is ``None`` or empty. ``agreement_out`` receives the :class:`_FitAgreement` itself, for the
    per-channel and per-community stability (:func:`_publish_stability`).
    """
    qualities = [float(quality) for quality, _ in runs]
    best_quality = min(qualities) if minimise else max(qualities)
    best = qualities.index(best_quality)
    if diagnostics_out is not None or agreement_out is not None:
        agreement = _agreement(
            runs[best][1], [labels for index, (_, labels) in enumerate(runs) if index != best], compare_on
        )
        if agreement_out is not None:
            agreement_out.append(agreement)
        if diagnostics_out is not None:
            diagnostics_out.update(
                {
                    "objective": objective,
                    "runs": len(runs),
                    "best": round(best_quality, 6),
                    "worst": round(max(qualities) if minimise else min(qualities), 6),
                    "stability": agreement.stability,
                    "identical_share": round((1 + agreement.identical) / len(runs), 4),
                    **_fit_convergence(runs, agreement, minimise=minimise),
                }
            )
    return best


def _publish_stability(
    stability_out: "AssignmentStability | None",
    agreement: "_FitAgreement | None",
    node_ids: Sequence[str],
    community_map: CommunityMap,
    graph: "nx.DiGraph | None" = None,
) -> None:
    """Fill ``stability_out`` from a positional ``agreement``: per channel id, and per community of the final
    ``community_map`` (the ids :func:`_finalize_partition` gave; a community's value is read off any of its
    compared members). With ``graph``, a channel without a tie in it is left out, as it is from the confidence of
    a block model (:func:`_tied_confidence`): no tie placed it, so there is no assignment to be stable."""
    if stability_out is None or agreement is None or not agreement.channel:
        return
    for position, share, community_share in zip(
        agreement.positions, agreement.channel, agreement.community, strict=True
    ):
        node_id = node_ids[position]
        if graph is not None and not has_tie(graph, node_id):
            continue
        stability_out.channels[node_id] = round(share, 4)
        stability_out.communities.setdefault(community_map[node_id], round(community_share, 4))
    stability_out.fit_nodes = [node_ids[position] for position in agreement.positions]
    stability_out.fits = agreement.fits


def _leiden_fit(ig_graph: ig.Graph, partition_type: Any, seed: int, **partition_kwargs: Any) -> tuple[float, list[int]]:
    """One seeded ``leidenalg.find_partition`` run: ``(its quality, its membership vector)``."""
    partition = leidenalg.find_partition(
        ig_graph,
        partition_type,
        n_iterations=LEIDEN_N_ITERATIONS,
        max_comm_size=LEIDEN_MAX_COMM_SIZE,
        seed=seed,
        **partition_kwargs,
    )
    return partition.quality(), list(partition.membership)


def _best_leiden_membership(
    ig_graph: ig.Graph,
    partition_type: Any,
    *,
    objective: str,
    diagnostics_out: "dict[str, Any] | None" = None,
    compare_on: "list[int] | None" = None,
    agreement_out: "list[_FitAgreement] | None" = None,
    **partition_kwargs: Any,
) -> list[int]:
    """Membership vector of the best of :data:`LEIDEN_RUNS` seeded ``leidenalg.find_partition`` runs.

    Run k uses seed ``LEIDEN_SEED + k``; the highest ``quality()`` wins (:func:`_select_best_run`, which
    compares the runs on ``compare_on`` and hands the comparison to ``agreement_out``). ``partition_kwargs``
    (weights, resolution) are passed to every run.
    """
    runs = [_leiden_fit(ig_graph, partition_type, LEIDEN_SEED + run, **partition_kwargs) for run in range(LEIDEN_RUNS)]
    return runs[
        _select_best_run(
            runs,
            objective=objective,
            diagnostics_out=diagnostics_out,
            compare_on=compare_on,
            agreement_out=agreement_out,
        )
    ][1]


def _finalize_partition(
    graph: nx.DiGraph,
    community_map: CommunityMap,
    palette_name: str,
    *,
    reverse: bool = False,
    merge_isolated: bool = MERGE_ISOLATED_NODES,
) -> tuple[CommunityMap, CommunityPalette]:
    """Common closing for every detect_* function: optional isolated-node merge,
    canonical id renumbering, palette construction."""
    if merge_isolated:
        community_map = _merge_isolated_nodes(graph, community_map)
    community_map = normalize_community_map(community_map)
    # The groups that are not communities take no palette colour: the single channels, and the group of the
    # channels without a tie when they were merged into one.
    sizes = Counter(community_map.values())
    neutral = {group for group, size in sizes.items() if size == 1}
    if merge_isolated:
        neutral |= {community_map[node_id] for node_id in graph.nodes() if not has_tie(graph, node_id)}
    return community_map, build_community_palette(community_map, palette_name, reverse=reverse, neutral=neutral)


def _partition_with_stability(
    graph: nx.DiGraph,
    membership: Sequence[int],
    node_ids: list[str],
    palette_name: str,
    *,
    reverse: bool,
    agreements: "list[_FitAgreement]",
    stability_out: "AssignmentStability | None",
) -> tuple[CommunityMap, CommunityPalette]:
    """The common closing of the single-graph best-of-N detectors: finalise the partition of the best fit
    (:func:`_finalize_partition`) and translate the fits' agreement with it into ``stability_out``."""
    community_map, palette = _finalize_partition(
        graph, _assign_from_membership(membership, node_ids), palette_name, reverse=reverse
    )
    _publish_stability(stability_out, agreements[-1] if agreements else None, node_ids, community_map, graph)
    return community_map, palette


# ── Detection algorithms ──────────────────────────────────────────────────────


def detect_labelgroup(group_id: int, channel_dict: dict[str, Any]) -> tuple[CommunityMap, CommunityPalette]:
    """Partition nodes by their resolved label in LabelGroup ``group_id`` for the window.

    Reads the per-group window resolution ``graph_builder`` stored in ``node['group_partitions']``;
    nodes with no label in the group (dead leaves, or simply unlabelled in this group) are left
    ungrouped. The primary group resolves in-target labels only; a descriptive group (e.g. "Nation")
    partitions by every label it carries, in-target or not. Community ids are ``Label`` pks and the
    palette is built from each label's own colour, so the ``palette_name`` / ``reverse`` flags don't
    apply.
    """
    community_map: CommunityMap = {}
    community_palette: CommunityPalette = {}
    for channel_id, item in channel_dict.items():
        entry = (item["data"].get("group_partitions") or {}).get(group_id)
        if entry is None:
            continue
        label_id, label_color = entry
        community_map[channel_id] = label_id
        if label_id not in community_palette:
            community_palette[label_id] = parse_color(label_color)
    return community_map, community_palette


def detect_kcore(
    graph: nx.DiGraph, palette_name: str, *, reverse: bool = False
) -> tuple[CommunityMap, CommunityPalette]:
    """K-core decomposition (Seidman 1983; Kitsak et al. 2010).

    A node's coreness is the largest k such that it belongs to the maximal subgraph
    where every member has at least k internal connections. Communities are the
    resulting k-shells, numbered from the innermost (community 1) outwards — the
    shell order IS the information, so we bypass ``_finalize_partition`` rather
    than renumbering by community size like every other detector.

    Computed on the W+Wᵀ undirected projection (``to_undirected_sum``) with self-loops
    removed (``nx.core_number`` rejects them, and they're present whenever
    ``--self-references`` is on). ``nx.core_number`` is unweighted, so the partition
    is invariant to ``--edge-weight-strategy``. Isolated nodes (coreness 0) are
    folded into shell 1 and end up in the outermost community.
    """
    undirected = to_undirected_sum(graph)
    undirected.remove_edges_from(nx.selfloop_edges(undirected))
    coreness = nx.core_number(undirected)
    raw: CommunityMap = {node_id: max(k, KCORE_MIN_SHELL) for node_id, k in coreness.items()}
    shells = sorted(set(raw.values()), reverse=True)
    remap = {shell: index for index, shell in enumerate(shells, start=1)}
    community_map: CommunityMap = {node_id: remap[shell] for node_id, shell in raw.items()}
    return community_map, build_community_palette(community_map, palette_name, reverse=reverse)


def detect_leiden(
    graph: nx.DiGraph,
    palette_name: str,
    *,
    reverse: bool = False,
    diagnostics_out: "dict[str, Any] | None" = None,
    stability_out: "AssignmentStability | None" = None,
) -> tuple[CommunityMap, CommunityPalette]:
    """Modularity (Newman 2006) via leidenalg on the undirected W+Wᵀ projection.

    Best of :data:`LEIDEN_RUNS` seeded runs by modularity (:func:`_best_leiden_membership`);
    ``diagnostics_out`` receives how the runs agree, ``stability_out`` where (:class:`AssignmentStability`).
    """
    node_ids, node_id_map = _node_id_index(graph)
    ig_graph, weights = _build_undirected_igraph(graph, node_ids, node_id_map)
    if weights:
        ig_graph.es["weight"] = weights
    agreements: list[_FitAgreement] = []
    membership = _best_leiden_membership(
        ig_graph,
        leidenalg.ModularityVertexPartition,
        objective="modularity",
        diagnostics_out=diagnostics_out,
        compare_on=_tied_indices(graph, node_ids),
        agreement_out=agreements,
        weights="weight" if weights else None,
    )
    return _partition_with_stability(
        graph, membership, node_ids, palette_name, reverse=reverse, agreements=agreements, stability_out=stability_out
    )


def detect_leiden_directed(
    graph: nx.DiGraph,
    palette_name: str,
    *,
    reverse: bool = False,
    diagnostics_out: "dict[str, Any] | None" = None,
    stability_out: "AssignmentStability | None" = None,
) -> tuple[CommunityMap, CommunityPalette]:
    """Directed modularity (Leicht & Newman 2008) via leidenalg.

    Uses ModularityVertexPartition on a directed igraph so the null model is
    k_out_i * k_in_j / m rather than the undirected k_i * k_j / (2m).
    Communities are built from asymmetric citation patterns: a source that
    cites many channels without being cited back is treated differently from
    a target that is widely cited.  Edge direction is preserved throughout
    the optimisation. Best of :data:`LEIDEN_RUNS` seeded runs by directed modularity.
    """
    node_ids, node_id_map = _node_id_index(graph)
    ig_graph, weights = _build_directed_igraph(graph, node_ids, node_id_map)
    if weights:
        ig_graph.es["weight"] = weights
    agreements: list[_FitAgreement] = []
    membership = _best_leiden_membership(
        ig_graph,
        leidenalg.ModularityVertexPartition,
        objective="directed modularity",
        diagnostics_out=diagnostics_out,
        compare_on=_tied_indices(graph, node_ids),
        agreement_out=agreements,
        weights="weight" if weights else None,
    )
    return _partition_with_stability(
        graph, membership, node_ids, palette_name, reverse=reverse, agreements=agreements, stability_out=stability_out
    )


def _build_undirected_igraph(
    graph: nx.DiGraph, node_ids: list[str], node_id_map: dict[str, int], weight: str = "weight"
) -> tuple[ig.Graph, list[float]]:
    """Build an undirected igraph from a NetworkX DiGraph, summing reciprocal edge weights.

    ``weight`` names the edge attribute summed into the W+Wᵀ projection — ``weight`` (rescaled) by
    default, :data:`RAW_WEIGHT_KEY` for the scale-sensitive CPM objective (see :func:`tie_weight_key`).
    """
    undirected = to_undirected_sum(graph, weight=weight)
    ig_graph = ig.Graph(n=len(node_ids), directed=False)
    edges, weights = [], []
    for s, t in undirected.edges():
        edges.append((node_id_map[s], node_id_map[t]))
        weights.append(undirected.edges[s, t].get(weight, 1.0))
    ig_graph.add_edges(edges)
    return ig_graph, weights


def best_modularity(graph: nx.DiGraph, *, directed: bool, runs: int, seed: int = LEIDEN_SEED) -> float:
    """The highest modularity ``runs`` seeded Leiden optimisations reach on ``graph``.

    ``directed`` selects Leicht & Newman's directed modularity on the citation graph, else Newman's modularity of
    the undirected W+Wᵀ projection — the two objectives the reported modularity is computed against. Weighted by
    ``weight`` (modularity is invariant to its uniform rescale). The random-graph side of the modularity
    significance test (``community_stats``): how modular a graph with no community structure but the same
    degrees and strengths can be made to look. ``0.0`` for a graph without edges.
    """
    if graph.number_of_edges() == 0:
        return 0.0
    node_ids, node_id_map = _node_id_index(graph)
    build = _build_directed_igraph if directed else _build_undirected_igraph
    ig_graph, weights = build(graph, node_ids, node_id_map)
    return max(
        leidenalg.find_partition(
            ig_graph,
            leidenalg.ModularityVertexPartition,
            weights=weights if weights else None,
            n_iterations=LEIDEN_N_ITERATIONS,
            max_comm_size=LEIDEN_MAX_COMM_SIZE,
            seed=seed + run,
        ).quality()
        for run in range(runs)
    )


def cpm_density_resolution(graph: nx.Graph, weight: str | None = None) -> float:
    """Default CPM resolution γ: the weighted edge density of the graph CPM runs on.

    ``p = Σ w_ij / (n(n−1)/2)`` — the total tie weight of the undirected W+Wᵀ projection CPM is
    optimised on (self-loops excluded: CPM's ``n_c(n_c−1)/2`` penalty counts distinct pairs only)
    over its number of node pairs; ``0.0`` when ``n < 2``. Summing the directed edges of a DiGraph
    gives the same total as summing its W+Wᵀ projection, so either can be passed. ``weight`` names the
    edge attribute (default :func:`tie_weight_key` — the raw tie weight CPM reads).

    CPM at γ = p is exactly the Reichardt–Bornholdt quality function with an Erdős–Rényi null model at
    γ_RB = 1 (Reichardt & Bornholdt 2006; Traag, Van Dooren & Nesterov 2011 — leidenalg's
    ``RBERVertexPartition``): a community is a group denser than the network as a whole. Because p
    scales with the weights, the partition is invariant to a uniform rescale of the tie weights,
    unlike a fixed γ — and it adapts to each graph, period slice or backbone it is computed on.
    """
    n = graph.number_of_nodes()
    if n < 2:
        return 0.0
    key = weight or tie_weight_key(graph)
    total = sum(float(data.get(key, 1.0)) for u, v, data in graph.edges(data=True) if u != v)
    return total / (n * (n - 1) / 2)


def instance_resolution(instance: "StrategyInstance") -> float | None:
    """The explicit CPM resolution γ of a LEIDEN_CPM / LEIDEN_TEMPORAL instance, or ``None`` when it is
    auto (the token omitted ``resolution``, or gave ``auto``) — the graph's density, resolved per graph by
    :func:`cpm_density_resolution`."""
    value = instance.params_dict.get("resolution", "")
    return None if value in ("", None) else float(value)


def cpm_resolution(instance: "StrategyInstance", graph: nx.DiGraph) -> float:
    """The γ a LEIDEN_CPM instance runs with on ``graph`` (the graph passed to :func:`detect`, i.e. the
    community backbone when one is set): its explicit ``resolution``, else ``graph``'s weighted edge
    density. The same computation :func:`detect_leiden_cpm` performs, so callers can record the γ used."""
    explicit = instance_resolution(instance)
    return explicit if explicit is not None else cpm_density_resolution(graph)


def temporal_slice_resolutions(period_graphs: dict[Any, nx.DiGraph], resolution: float | None) -> dict[Any, float]:
    """The γ each LEIDEN_TEMPORAL period slice runs with: the explicit ``resolution`` for every slice, or —
    when ``None`` (auto) — each slice's own weighted edge density (:func:`cpm_density_resolution`, on the
    raw-weight attribute chosen once across all slices, as :func:`detect_leiden_temporal` does). The
    multislice analogue of the single-graph default: Mucha et al. (2010) give every slice its own null
    model."""
    if resolution is not None:
        return {year: float(resolution) for year in sorted(period_graphs)}
    weight_key = tie_weight_key(*period_graphs.values())
    return {year: cpm_density_resolution(period_graphs[year], weight_key) for year in sorted(period_graphs)}


def temporal_interslice_weight(period_graphs: dict[Any, nx.DiGraph], interslice: float) -> float:
    """The absolute identity-link weight of a LEIDEN_TEMPORAL coupling ω: ``ω ×`` the mean tie weight of the slices.

    The mean runs over every tie of every period slice's undirected W+Wᵀ projection — the graphs the multislice CPM
    is optimised on — on the raw tie weights (:func:`tie_weight_key`, chosen once across the slices), self-loops
    excluded. ω is thereby relative: 1 makes an identity link as strong as an average tie under every
    ``--edge-weight-strategy`` (a citation share under PARTIAL_*, a count under TOTAL, 1 under NONE), where an
    absolute ω would couple the periods tightly under one strategy and negligibly under another. Falls back to the
    plain ω when the slices hold no tie.
    """
    weight_key = tie_weight_key(*period_graphs.values())
    weights = [
        float(w)
        for graph in period_graphs.values()
        for u, v, w in to_undirected_sum(graph, weight=weight_key).edges(data=weight_key, default=1.0)
        if u != v
    ]
    mean = sum(weights) / len(weights) if weights else 1.0
    return float(interslice) * mean


def detect_leiden_cpm(
    graph: nx.DiGraph,
    palette_name: str,
    resolution: float | None = None,
    *,
    reverse: bool = False,
    diagnostics_out: "dict[str, Any] | None" = None,
    stability_out: "AssignmentStability | None" = None,
) -> tuple[CommunityMap, CommunityPalette]:
    """Leiden algorithm with the Constant Potts Model objective (Traag, Van Dooren & Nesterov 2011).

    Unlike modularity, CPM has no resolution limit: a community is stable when
    its internal edge density exceeds ``resolution`` (γ), independently of
    community size.  Low γ → few large communities; high γ → many small ones.

    Same Leiden machinery as ``detect_leiden``: undirected W+Wᵀ projection via
    ``to_undirected_sum``, weights honoured, seed=0, connectivity refinement.
    Only the quality function differs — and, because CPM (unlike modularity) is
    *not* invariant to a uniform rescale of the weights, the projection sums the
    raw tie weights (``weight_raw``, see :func:`tie_weight_key`) rather than the
    per-graph ×10/max ``weight``. An explicit γ is therefore a density in the units of
    ``--edge-weight-strategy`` (binary under NONE, citation shares under
    PARTIAL_*, counts under TOTAL), comparable across graphs, years and datasets.

    ``resolution=None`` (a bare ``LEIDEN_CPM``) uses the graph's own weighted edge density
    (:func:`cpm_density_resolution`) — the Reichardt–Bornholdt Erdős–Rényi null at γ_RB = 1, invariant
    to a uniform rescale of the weights. :func:`cpm_resolution` reports the γ used. Best of :data:`LEIDEN_RUNS`
    seeded runs by CPM quality.
    """
    node_ids, node_id_map = _node_id_index(graph)
    ig_graph, weights = _build_undirected_igraph(graph, node_ids, node_id_map, weight=tie_weight_key(graph))
    gamma = resolution if resolution is not None else cpm_density_resolution(graph)
    agreements: list[_FitAgreement] = []
    membership = _best_leiden_membership(
        ig_graph,
        leidenalg.CPMVertexPartition,
        objective="CPM quality",
        diagnostics_out=diagnostics_out,
        compare_on=_tied_indices(graph, node_ids),
        agreement_out=agreements,
        weights=weights if weights else None,
        resolution_parameter=gamma,
    )
    return _partition_with_stability(
        graph, membership, node_ids, palette_name, reverse=reverse, agreements=agreements, stability_out=stability_out
    )


def _best_cpm_membership(ig_graph: ig.Graph, gamma: float, seeds: Iterable[int]) -> list[int]:
    """Membership of the best of several seeded CPM runs on one undirected graph (edge attribute ``weight``)."""
    weights = ig_graph.es["weight"] if ig_graph.ecount() else None
    best: tuple[float, list[int]] | None = None
    for seed in seeds:
        partition = leidenalg.find_partition(
            ig_graph,
            leidenalg.CPMVertexPartition,
            weights=weights,
            resolution_parameter=gamma,
            n_iterations=LEIDEN_N_ITERATIONS,
            max_comm_size=LEIDEN_MAX_COMM_SIZE,
            seed=seed,
        )
        quality = partition.quality()
        if best is None or quality > best[0]:
            best = (quality, list(partition.membership))
    return best[1] if best else [0] * ig_graph.vcount()


def _chain_period_partitions(periods: Sequence[tuple[Sequence[Any], Sequence[int]]]) -> list[list[int]]:
    """One id space for the partitions of consecutive periods.

    ``periods`` holds one ``(channel ids, community of each)`` pair per period, in timeline order, each period
    numbered on its own. A community takes the id of the community of the period before that it shares most
    channels with — one to one, the pairing with the largest total overlap (Kuhn–Munkres) — and a new id when it
    shares none with any. Returns each period's communities in the shared id space: what a partition of the
    periods taken one by one says about which community continues which.
    """
    import numpy as np
    from scipy.optimize import linear_sum_assignment

    chained: list[list[int]] = []
    previous: dict[Any, int] = {}
    next_id = 0
    for node_ids, labels in periods:
        groups = sorted(set(labels))
        earlier = sorted(set(previous.values()))
        carried: dict[int, int] = {}
        if groups and earlier:
            row = {group: index for index, group in enumerate(groups)}
            column = {group: index for index, group in enumerate(earlier)}
            overlap = np.zeros((len(groups), len(earlier)), dtype=np.int64)
            for node_id, label in zip(node_ids, labels, strict=True):
                if node_id in previous:
                    overlap[row[label], column[previous[node_id]]] += 1
            for r, c in zip(*linear_sum_assignment(overlap, maximize=True), strict=True):
                if overlap[r, c]:
                    carried[groups[r]] = earlier[c]
        for group in groups:
            if group not in carried:
                carried[group] = next_id
                next_id += 1
        current = [carried[label] for label in labels]
        chained.append(current)
        previous = dict(zip(node_ids, current, strict=True))
    return chained


def _channel_layers(slices: Sequence[ig.Graph]) -> tuple[list[Any], list[ig.Graph]]:
    """The period slices as layers over one vertex per channel: ``(channel ids, layers)``.

    A layer holds one period's ties. A channel absent from that period has no tie there and weighs nothing
    (``node_size`` 0), so the layer's CPM quality is that of its own period — and the layers' sum is the joint
    quality of a partition that keeps every channel in one community over the periods, less the identity links,
    which are then all inside a community and the same for every such partition.
    """
    channels = sorted({node_id for slice_graph in slices for node_id in slice_graph.vs["id"]})
    position = {node_id: index for index, node_id in enumerate(channels)}
    layers: list[ig.Graph] = []
    for slice_graph in slices:
        ids = slice_graph.vs["id"]
        present = set(ids)
        layer = ig.Graph(n=len(channels), directed=False)
        layer.vs["node_size"] = [1 if node_id in present else 0 for node_id in channels]
        if slice_graph.ecount():
            layer.add_edges([(position[ids[edge.source]], position[ids[edge.target]]) for edge in slice_graph.es])
            layer.es["weight"] = slice_graph.es["weight"]
        layers.append(layer)
    return channels, layers


def _channel_partition(layers: Sequence[ig.Graph], gammas: Sequence[float], seeds: Iterable[int]) -> list[int]:
    """One community per channel over all the periods: the best of several seeded optimisations of the periods'
    summed CPM quality over the :func:`_channel_layers`, each period at its own γ."""
    best: tuple[float, list[int]] | None = None
    for seed in seeds:
        partitions = [
            leidenalg.CPMVertexPartition(
                layer,
                node_sizes=layer.vs["node_size"],
                weights=layer.es["weight"] if layer.ecount() else None,
                resolution_parameter=gamma,
            )
            for layer, gamma in zip(layers, gammas, strict=True)
        ]
        optimiser = leidenalg.Optimiser()
        optimiser.max_comm_size = LEIDEN_MAX_COMM_SIZE
        optimiser.set_rng_seed(seed)
        optimiser.optimise_partition_multiplex(
            partitions, layer_weights=[TEMPORAL_LAYER_WEIGHT] * len(partitions), n_iterations=LEIDEN_N_ITERATIONS
        )
        quality = sum(TEMPORAL_LAYER_WEIGHT * partition.quality() for partition in partitions)
        if best is None or quality > best[0]:
            best = (quality, list(partitions[0].membership))
    return best[1] if best else [0] * (layers[0].vcount() if layers else 0)


def detect_leiden_temporal(
    period_graphs: dict[Any, nx.DiGraph],
    palette_name: str,
    resolution: float | None,
    interslice_weight: float,
    *,
    reverse: bool = False,
    diagnostics_out: "dict[str, Any] | None" = None,
    stability_out: "dict[Any, AssignmentStability] | None" = None,
) -> tuple[dict[Any, CommunityMap], CommunityMap, CommunityPalette]:
    """Interslice-coupled temporal communities over the timeline periods (Mucha et al. 2010).

    ``period_graphs`` maps each non-empty timeline period (key) to its citation graph (built with the same
    scope/weight settings as that period's export), slices taken in key order — the timeline order. Each period becomes one **slice** — the undirected
    W+Wᵀ projection with edge weights, exactly as ``LEIDEN_CPM`` sees a single graph (raw tie weights,
    so γ and ω are on one scale across every period rather than each period's own ×10/max rescale) — and
    every channel present in two consecutive slices is tied to *itself* across them by an identity link of
    relative weight ``interslice_weight`` (ω, a multiple of the slices' mean tie weight — see
    :func:`temporal_interslice_weight`). The CPM objective is then optimised over all slices at once,
    so a community's identity is **shared across periods**: persistence, splits, and merges become
    properties of the partition itself rather than post-hoc ribbon-reading in the alluvial diagram.
    The identity link ties a channel only to itself in adjacent periods — no multi-hop flow claim — so
    the strategy stays inside the one-degree attribution model.

    ``resolution`` is the CPM γ of every slice; ``None`` (auto) gives each slice its **own** weighted
    edge density (:func:`temporal_slice_resolutions`) — the per-slice null of Mucha et al. 2010, which
    ``leidenalg.find_partition_temporal`` (one γ for every slice) cannot express. So the optimisation
    replicates ``find_partition_temporal`` step for step with leidenalg's lower-level API
    (``time_slices_to_layers``, one ``CPMVertexPartition`` per layer, the zero-resolution interslice
    partition, a seeded ``Optimiser.optimise_partition_multiplex``), repeated for :data:`LEIDEN_RUNS` seeds and
    keeping the fit with the highest joint quality.

    **Each fit is the best of three starts** (:data:`TEMPORAL_STARTS`). From Leiden's own start, every channel
    alone in every period, the joint optimisation stops far from the best partition: it has to build each
    period's communities and to link them across the periods in the same moves. So each fit also optimises the
    same quality, with the same seed, from the two partitions that are exact at the ends of the coupling — each
    period's own partition, ids carried from one period to the next by largest overlap
    (:func:`_chain_period_partitions`; the answer at ω = 0), and one community per channel over all periods
    (:func:`_channel_partition`; the answer under a coupling without bound) — and keeps the highest of the
    three. The two starts are themselves the best of :data:`TEMPORAL_START_RUNS` runs seeded for that fit alone,
    so the fits remain independent of one another. Each optimisation is then **re-linked**: the communities of
    consecutive periods are matched again by largest overlap, which is the best labelling across the periods for
    the periods' partitions as they stand, and the optimiser runs again from there, until the quality stops
    rising (:data:`TEMPORAL_RELINK_ROUNDS`). Without coupling (ω = 0) the quality cannot tell one labelling
    across the periods from another, and the re-linked one is kept: ids carried by largest overlap.

    A temporal partition answers two questions, and the fits are compared on each. **Within the periods**: is a
    channel's community in a period the one another fit would give it there? **Across the periods**: is that
    community the same object from one period to the next? The second asks more: where a community draws
    about equally on two communities of the period before, which of the two it continues is decided by a
    handful of channels, and fits that agree on every period can still name it differently. ``diagnostics_out``
    receives both — ``stability``, ``settled`` and the split-half figures over the whole partition, identities
    included (every channel of every slice is compared), and ``stability_within`` / ``settled_within`` with each
    period's communities matched on their own (the mean of the periods' Adjusted Rand Indices, weighted by their
    channels) — plus the absolute identity-link weight used (``interslice_weight``), how many fits each start
    gave (``starts``) and which gave the reported one (``reported_start``). ``stability_out`` receives one
    :class:`AssignmentStability` per period: a channel's assignment stability there is the within-period one,
    the firmness of its community in that period; a community's is one figure over all the periods it spans,
    its identity included.

    Returns ``(per_period, plurality, palette)``:

    * ``per_period`` — one :type:`CommunityMap` per period, all sharing a single global community-id
      space (ids renumbered once, by total membership across every slice, so "community 3" means
      the same cohort in 2021 and 2022 — and keeps the same colour).
    * ``plurality`` — the full-range summary column: each channel's most frequent community
      across the slices it appears in, ties broken by its latest period's assignment. This is a
      *derived summary* for the full-range map/table, not an independent detection of the
      full-range graph (which is why the strategy is not consensus-eligible).
    * ``palette`` — one palette over the global id space, shared by every period.

    Isolated-in-a-period channels are deliberately *not* merged into a residual community (unlike
    the single-graph detectors): the interslice coupling lets a channel isolated in one period
    inherit its neighbouring periods' community, which is exactly the point of the method.
    """
    if len(period_graphs) < 2:
        raise ValueError(
            "LEIDEN_TEMPORAL needs at least two non-empty timeline periods to couple; "
            f"got {len(period_graphs)}. Check --timeline-step (without --timeline-window) and the date window."
        )
    years = sorted(period_graphs)
    # Raw tie weights, not each year's own ×10/max rescale: one γ (and one ω) must couple slices
    # that sit on the same scale, or a year whose heaviest tie is light would be inflated.
    weight_key = tie_weight_key(*period_graphs.values())
    gammas = temporal_slice_resolutions(period_graphs, resolution)
    coupling = temporal_interslice_weight(period_graphs, interslice_weight)
    slices: list[ig.Graph] = []
    for year in years:
        undirected = to_undirected_sum(period_graphs[year], weight=weight_key)
        node_ids = sorted(undirected.nodes())
        node_id_map = {node_id: index for index, node_id in enumerate(node_ids)}
        slice_graph = ig.Graph(n=len(node_ids), directed=False)
        slice_graph.vs["id"] = node_ids  # identity attribute the interslice coupling joins on
        edges, weights = [], []
        for s, t in undirected.edges():
            edges.append((node_id_map[s], node_id_map[t]))
            weights.append(undirected.edges[s, t].get(weight_key, 1.0))
        slice_graph.add_edges(edges)
        slice_graph.es["weight"] = weights
        slices.append(slice_graph)

    # leidenalg.find_partition_temporal(slices, CPMVertexPartition, interslice_weight=ω,
    # vertex_id_attr="id", weight_attr="weight", seed=0, resolution_parameter=γ), unrolled so each
    # layer can carry its own γ. Each layer holds every slice's nodes but only its own slice's edges;
    # node_size is 1 for that slice's nodes and 0 for the rest, so a layer's CPM penalty counts its
    # own slice only. The interslice layer carries the identity links at resolution 0.
    layers, interslice_layer, union = leidenalg.time_slices_to_layers(
        slices, interslice_weight=coupling, vertex_id_attr="id", weight_attr="weight"
    )
    slice_gammas = [gammas[year] for year in years]
    position = {(vertex["slice"], vertex["id"]): index for index, vertex in enumerate(union.vs)}
    slice_ids = [slice_graph.vs["id"] for slice_graph in slices]
    channels, channel_layers = _channel_layers(slices) if "channels" in TEMPORAL_STARTS else ([], [])

    def joint_fit(seed: int, initial: "list[int] | None") -> tuple[float, list[int]]:
        """One optimisation of the joint quality from ``initial`` (``None`` = every channel-period alone)."""
        partitions = [
            leidenalg.CPMVertexPartition(
                layer,
                initial_membership=initial,
                node_sizes="node_size",
                weights="weight",
                resolution_parameter=gamma,
            )
            for gamma, layer in zip(slice_gammas, layers, strict=True)
        ]
        interslice_partition = leidenalg.CPMVertexPartition(
            interslice_layer,
            initial_membership=initial,
            resolution_parameter=TEMPORAL_INTERSLICE_RESOLUTION,
            node_sizes="node_size",
            weights="weight",
        )
        optimiser = leidenalg.Optimiser()
        optimiser.max_comm_size = LEIDEN_MAX_COMM_SIZE
        optimiser.set_rng_seed(seed)
        layers_to_optimise = partitions + [interslice_partition]
        optimiser.optimise_partition_multiplex(
            layers_to_optimise,
            layer_weights=[TEMPORAL_LAYER_WEIGHT] * len(layers_to_optimise),
            n_iterations=LEIDEN_N_ITERATIONS,
        )
        quality = sum(TEMPORAL_LAYER_WEIGHT * layer_partition.quality() for layer_partition in layers_to_optimise)
        return quality, list(partitions[0].membership)

    def on_the_union(per_slice: Sequence[Sequence[int]]) -> list[int]:
        """One community per vertex of the union graph, from the communities of each slice's vertices."""
        membership = [0] * union.vcount()
        for slice_index, (slice_graph, labels) in enumerate(zip(slices, per_slice, strict=True)):
            for node_id, label in zip(slice_graph.vs["id"], labels, strict=True):
                membership[position[(slice_index, node_id)]] = label
        return membership

    def relinked(membership: Sequence[int]) -> list[int]:
        """``membership`` with the communities of consecutive periods matched again by largest overlap."""
        return on_the_union(
            _chain_period_partitions(
                [
                    (ids, [membership[position[(slice_index, node_id)]] for node_id in ids])
                    for slice_index, ids in enumerate(slice_ids)
                ]
            )
        )

    def optimised(seed: int, initial: "list[int] | None") -> tuple[float, list[int]]:
        """The joint optimisation from ``initial``, re-linked and run again until the quality stops rising."""
        quality, membership = joint_fit(seed, initial)
        for _ in range(TEMPORAL_RELINK_ROUNDS):
            again_quality, again = joint_fit(seed, relinked(membership))
            if again_quality <= quality + TEMPORAL_START_TOLERANCE * max(1.0, abs(quality)):
                break
            quality, membership = again_quality, again
        if not coupling:
            # Without coupling the identity links weigh nothing: every labelling of the periods' communities across
            # the periods has the same quality, so re-linking gains nothing above and its labelling was dropped,
            # leaving a community another id in every period. Carry the ids by largest overlap, at no cost: the
            # periods' partitions stay as they are (the post-processing of Bazzi et al. 2016, §5.3.1, whose
            # persistence the quality does not read without coupling).
            membership = relinked(membership)
        return quality, membership

    def starting_partition(name: str, run: int) -> "list[int] | None":
        """The partition of the union graph fit ``run`` starts from under ``name``, from seeds of its own."""
        first = LEIDEN_SEED + LEIDEN_RUNS + run * TEMPORAL_START_RUNS
        seeds = range(first, first + TEMPORAL_START_RUNS)
        if name == "periods":
            return on_the_union(
                _chain_period_partitions(
                    [
                        (ids, _best_cpm_membership(slice_graph, gamma, seeds))
                        for ids, slice_graph, gamma in zip(slice_ids, slices, slice_gammas, strict=True)
                    ]
                )
            )
        if name == "channels":
            community_of = dict(zip(channels, _channel_partition(channel_layers, slice_gammas, seeds), strict=True))
            return [community_of[vertex["id"]] for vertex in union.vs]
        return None

    runs: list[tuple[float, list[int]]] = []
    sources: list[str] = []
    for run in range(LEIDEN_RUNS):
        chosen: tuple[str, float, list[int]] | None = None
        for name in TEMPORAL_STARTS:
            quality, membership = optimised(LEIDEN_SEED + run, starting_partition(name, run))
            if chosen is None or quality > chosen[1] + TEMPORAL_START_TOLERANCE * max(1.0, abs(chosen[1])):
                chosen = (name, quality, membership)
        runs.append((chosen[1], chosen[2]))
        sources.append(chosen[0])
    agreements: list[_FitAgreement] = []
    best = _select_best_run(
        runs, objective="multislice CPM quality", diagnostics_out=diagnostics_out, agreement_out=agreements
    )
    best_membership = runs[best][1]
    if diagnostics_out is not None:
        diagnostics_out["interslice_weight"] = round(coupling, 6)
        diagnostics_out["starts"] = {name: sources.count(name) for name in TEMPORAL_STARTS}
        diagnostics_out["reported_start"] = sources[best]
    # The same fits compared period by period, each period's communities matched on their own: where a channel's
    # community in a period is firm, whichever community of the period before it is said to continue.
    others = [labels for index, (_, labels) in enumerate(runs) if index != best]
    within: list[_FitAgreement] = []
    if others and (diagnostics_out is not None or stability_out is not None):
        within = [
            _agreement(best_membership, others, [position[(slice_index, node_id)] for node_id in ids])
            for slice_index, ids in enumerate(slice_ids)
        ]
    if diagnostics_out is not None and within:
        compared = sum(len(agreement.positions) for agreement in within)
        diagnostics_out["stability_within"] = round(
            sum(len(agreement.positions) * (agreement.stability or 0.0) for agreement in within) / compared, 4
        )
        diagnostics_out["settled_within"] = sum(
            1 for agreement in within for share in agreement.channel if share >= SETTLED_STABILITY
        )
    union_membership = {(v["slice"], v["id"]): m for v, m in zip(union.vs, best_membership, strict=True)}
    memberships = [
        [union_membership[(slice_index, v["id"])] for v in slice_graph.vs]
        for slice_index, slice_graph in enumerate(slices)
    ]

    per_period: dict[Any, CommunityMap] = {}
    for year, slice_graph, membership in zip(years, slices, memberships, strict=True):
        per_period[year] = {slice_graph.vs[index]["id"]: int(cid) for index, cid in enumerate(membership)}

    # One global renumbering by total membership across all slices (size desc, id asc — the
    # normalize_community_map convention, applied once so ids and colours are stable across periods).
    counts = Counter(cid for community_map in per_period.values() for cid in community_map.values())
    ordered = sorted(counts.items(), key=lambda item: (-item[1], item[0]))
    remap = {cid: index for index, (cid, _) in enumerate(ordered, start=1)}
    per_period = {
        year: {node_id: remap[cid] for node_id, cid in community_map.items()}
        for year, community_map in per_period.items()
    }

    # Full-range plurality: most frequent community per channel, ties → the latest period's assignment.
    votes: dict[str, Counter] = {}
    latest: dict[str, int] = {}
    for year in years:
        for node_id, cid in per_period[year].items():
            votes.setdefault(node_id, Counter())[cid] += 1
            latest[node_id] = cid
    plurality: CommunityMap = {}
    for node_id, counter in votes.items():
        top = max(counter.values())
        tied = {cid for cid, count in counter.items() if count == top}
        plurality[node_id] = latest[node_id] if latest[node_id] in tied else min(tied)

    if stability_out is not None and agreements and agreements[-1].channel:
        # A community is one object over all the periods, so its stability is the whole partition's: one position
        # per (slice, channel) of the union graph, in ``union.vs`` order (compare_on is not set). A channel's is
        # its period's own.
        agreement = agreements[-1]
        for vertex, community_share in zip(union.vs, agreement.community, strict=True):
            year = years[vertex["slice"]]
            period_stability = stability_out.setdefault(year, AssignmentStability())
            period_stability.communities.setdefault(per_period[year][vertex["id"]], round(community_share, 4))
        for year, ids, period_agreement in zip(years, slice_ids, within, strict=True):
            for node_id, share in zip(ids, period_agreement.channel, strict=True):
                stability_out[year].channels[node_id] = round(share, 4)
            stability_out[year].fit_nodes = list(ids)
            stability_out[year].fits = period_agreement.fits

    # A community that never holds two channels in any period is a channel alone throughout: no palette colour.
    grouped = {
        cid
        for community_map in per_period.values()
        for cid, size in Counter(community_map.values()).items()
        if size > 1
    }
    palette = build_community_palette(
        {str(cid): cid for cid in remap.values()},
        palette_name,
        reverse=reverse,
        neutral=set(remap.values()) - grouped,
    )
    return per_period, plurality, palette


def _louvain_run(undirected: nx.Graph, seed: int) -> tuple[float, list[set[Any]]]:
    """One seeded Louvain run on the undirected projection: ``(its modularity, its communities)``."""
    communities = nx.community.louvain_communities(
        undirected,
        weight="weight",
        resolution=MODULARITY_RESOLUTION,
        threshold=LOUVAIN_THRESHOLD,
        max_level=LOUVAIN_MAX_LEVEL,
        seed=seed,
    )
    quality = (
        nx.community.modularity(undirected, communities, weight="weight", resolution=MODULARITY_RESOLUTION)
        if undirected.number_of_edges()
        else 0.0
    )
    return quality, communities


def best_louvain_modularity(graph: nx.DiGraph, *, runs: int, seed: int = LOUVAIN_SEED) -> float:
    """The highest modularity ``runs`` seeded Louvain runs reach on the undirected projection of ``graph``.

    The random-graph side of LOUVAIN's modularity significance test: Louvain stops below Leiden on the same
    graph, so its modularity is compared with what Louvain itself reaches on the random graphs
    (:func:`best_modularity` is Leiden's). ``0.0`` for a graph without edges.
    """
    if graph.number_of_edges() == 0:
        return 0.0
    undirected = to_undirected_sum(graph)
    return max(_louvain_run(undirected, seed + run)[0] for run in range(runs))


def detect_louvain(
    graph: nx.DiGraph,
    palette_name: str,
    *,
    reverse: bool = False,
    diagnostics_out: "dict[str, Any] | None" = None,
    stability_out: "AssignmentStability | None" = None,
) -> tuple[CommunityMap, CommunityPalette]:
    """Louvain modularity maximisation (Blondel et al. 2008) — the classic baseline, superseded by Leiden.

    Greedy modularity optimisation on the undirected W+Wᵀ projection
    (``to_undirected_sum``) — the same symmetrised graph and edge-weight handling
    as ``detect_leiden``; only the optimiser differs (no Leiden refinement pass).
    Louvain is the field-standard community detector that predates Leiden; it is
    kept in Pulpit so a run can be compared against the large body of older
    studies that report Louvain partitions. **For Pulpit's own analyses prefer**
    ``LEIDEN`` — or ``LEIDEN_DIRECTED`` when citation direction matters — since
    Leiden adds a refinement step that guarantees every community is internally
    well-connected, where Louvain can return a disconnected community, and reaches
    higher modularity. Both share the modularity resolution limit in full
    (Fortunato & Barthélemy 2007): it belongs to the objective, not the optimiser.

    Edge weights from ``--edge-weight-strategy`` shape the partition; citation
    direction is dropped by the symmetrisation (so it shares
    ``UNDIRECTED_BASIS_STRATEGIES`` modularity reporting with ``LEIDEN``).
    NetworkX's Louvain randomises the node-visit order, so it runs
    :data:`LOUVAIN_RUNS` times with seeds ``LOUVAIN_SEED + k`` and the
    highest-modularity run is reported (``diagnostics_out`` receives how the runs agree).
    """
    undirected = to_undirected_sum(graph)
    node_ids, node_id_map = _node_id_index(graph)
    runs: list[tuple[float, list[int]]] = []
    for run in range(LOUVAIN_RUNS):
        quality, communities = _louvain_run(undirected, LOUVAIN_SEED + run)
        labels = [0] * len(node_ids)
        for index, members in enumerate(communities):
            for node_id in members:
                labels[node_id_map[node_id]] = index
        runs.append((quality, labels))
    agreements: list[_FitAgreement] = []
    membership = runs[
        _select_best_run(
            runs,
            objective="modularity",
            diagnostics_out=diagnostics_out,
            compare_on=_tied_indices(graph, node_ids),
            agreement_out=agreements,
        )
    ][1]
    return _partition_with_stability(
        graph, membership, node_ids, palette_name, reverse=reverse, agreements=agreements, stability_out=stability_out
    )


#: The SBM-family strategies :func:`seeded_fits` draws fits of: the SBM as a bare ``SBM`` token fits it
#: (``SBM_DEFAULT_MODE``, unweighted) and the assortative one.
SEEDED_SBM_FITS: tuple[str, ...] = ("sbm", "sbm_assortative")


def seeded_fits(
    graph: nx.DiGraph, strategy: str, seeds: Iterable[int]
) -> tuple[list[tuple[float, list[int]]], list[int]]:
    """The fits a best-of-N strategy chooses its partition among, one per seed in ``seeds``.

    ``strategy`` is ``"leiden_directed"``, ``"leiden"``, ``"louvain"`` or one of :data:`SEEDED_SBM_FITS`
    (``"sbm"``: the SBM in its default mode, ``"sbm_assortative"``): each fit is the very run the detector
    makes (:func:`_leiden_fit`, :func:`_louvain_run`, :func:`sbm_fit`), on the graph it builds. Returns the fits
    as ``(quality, community per node)`` over one node order — the modularity, or minus the description length
    for the SBM family, so that the best fit is the highest whatever the strategy — and the positions the fits
    are compared on, the channels with a tie (:func:`_tied_indices`). A detection is the best of the fits of
    seeds ``SEED … SEED + RUNS − 1``; ``network.calibration`` draws more of them to see what other seeds would
    have reported. Raises ``ValueError`` for an SBM-family strategy without graph-tool.
    """
    node_ids, node_id_map = _node_id_index(graph)
    runs: list[tuple[float, list[int]]] = []
    if strategy == "louvain":
        undirected = to_undirected_sum(graph)
        for seed in seeds:
            quality, communities = _louvain_run(undirected, seed)
            labels = [0] * len(node_ids)
            for index, members in enumerate(communities):
                for node_id in members:
                    labels[node_id_map[node_id]] = index
            runs.append((quality, labels))
    elif strategy in ("leiden", "leiden_directed"):
        build = _build_directed_igraph if strategy == "leiden_directed" else _build_undirected_igraph
        ig_graph, weights = build(graph, node_ids, node_id_map)
        if weights:
            ig_graph.es["weight"] = weights
        runs.extend(
            _leiden_fit(ig_graph, leidenalg.ModularityVertexPartition, seed, weights="weight" if weights else None)
            for seed in seeds
        )
    elif strategy in SEEDED_SBM_FITS:
        model = assortative_model(graph) if strategy == "sbm_assortative" else sbm_model(graph)
        for seed in seeds:
            description_length, blocks = sbm_fit(model, seed - SBM_SEED)
            runs.append((-description_length, [int(block) for block in blocks]))
    else:
        raise ValueError(f"no seeded fits for strategy {strategy!r}")
    return runs, _tied_indices(graph, node_ids)


def detect_consensus(
    graph: nx.DiGraph,
    palette_name: str,
    input_maps: dict[str, CommunityMap],
    threshold: float,
    *,
    reverse: bool = False,
    diagnostics_out: "dict[str, Any] | None" = None,
    stability_out: "AssignmentStability | None" = None,
) -> tuple[CommunityMap, CommunityPalette]:
    """Consensus partition over the other selected algorithmic strategies (Lancichinetti & Fortunato 2012).

    ``input_maps`` holds one :type:`CommunityMap` per consensus-eligible strategy instance
    (see :func:`consensus_eligible`: the methods that look for cohesive groups, so not the SBM)
    — the partitions this run already computed. The
    co-assignment matrix ``D_ij`` = the fraction of input partitions placing ``i`` and ``j``
    in the same community; pairs with ``D_ij ≥ threshold`` become the weighted, undirected
    *consensus graph*, which is clustered with Leiden modularity (best of :data:`LEIDEN_RUNS`
    seeds, the same machinery as ``LEIDEN``). Channels grouped together only when at least a
    ``threshold`` share of the algorithms agree; channels no algorithm coalition can place end
    up as singletons — an honest "no consensus" answer rather than a forced assignment.

    Channels with no tie in ``graph`` are left out of the co-assignment counts: every merging
    detector puts them in one shared residual community (:data:`MERGE_ISOLATED_NODES`), so
    counting them would turn that display convenience into unanimous "agreement" — a clique of
    unrelated channels in the consensus graph. They end up in the residual community here too.

    **Adaptation note.** Lancichinetti & Fortunato iterate — recluster ``D`` with the base
    algorithm ``n_P`` times, rebuild ``D``, repeat until block-diagonal — because their
    inputs are stochastic re-runs of one algorithm. Pulpit's input partitions are
    deterministic (every detector is seeded and reports its best fit), so the procedure degenerates: after the first
    clustering pass the rebuilt ``D`` is exactly the 0/1 block matrix of that partition and
    every further pass is a fixed point. One pass is therefore the faithful specialisation,
    and what runs here. This is *method* consensus (different algorithms, one run each) in
    the lineage of ensemble approaches such as Evkoski et al. 2021's Ensemble Louvain,
    rather than *run* consensus.

    The result is a genuine partition: it joins the ARI/AMI/NMI/VI comparison matrices
    (measuring, e.g., how much of the analyst's label structure survives across-method
    agreement) but is excluded from the consensus balloon plot's inputs, which it would
    double-count. Weights/direction enter only through the input partitions.
    """
    if len(input_maps) < 2:
        raise ValueError(
            "CONSENSUS needs at least two consensus-eligible input partitions "
            "(algorithmic strategies other than KCORE, SBM and LEIDEN_TEMPORAL) in --community-strategies."
        )
    node_ids, node_id_map = _node_id_index(graph)
    n_partitions = len(input_maps)
    pair_counts: Counter[tuple[int, int]] = Counter()
    for community_map in input_maps.values():
        by_community: dict[Any, list[int]] = {}
        for node_id, community_id in community_map.items():
            index = node_id_map.get(node_id)
            if index is not None and has_tie(graph, node_id):
                by_community.setdefault(community_id, []).append(index)
        for members in by_community.values():
            members.sort()
            pair_counts.update(combinations(members, 2))

    consensus_graph = ig.Graph(n=len(node_ids), directed=False)
    edges: list[tuple[int, int]] = []
    weights: list[float] = []
    for pair, count in pair_counts.items():
        agreement = count / n_partitions
        if agreement >= threshold:
            edges.append(pair)
            weights.append(agreement)
    consensus_graph.add_edges(edges)
    agreements: list[_FitAgreement] = []
    membership = _best_leiden_membership(
        consensus_graph,
        leidenalg.ModularityVertexPartition,
        objective="modularity of the consensus graph",
        diagnostics_out=diagnostics_out,
        compare_on=_tied_indices(graph, node_ids),
        agreement_out=agreements,
        weights=weights if weights else None,
    )
    return _partition_with_stability(
        graph, membership, node_ids, palette_name, reverse=reverse, agreements=agreements, stability_out=stability_out
    )


# PyGObject 3.56 registers GLib.unix_signal_add_full as deprecated twice, and on the second pass reads
# it through its own deprecation shim: loading GLib warns about itself. graph-tool loads GLib for its
# GTK drawing on import (graph_tool.inference imports graph_tool.draw too), so the first SBM fit of a
# run printed it in the middle of its progress line. Nothing calls that function.
_GI_SELF_DEPRECATION = r"GLib\.unix_signal_add_full is deprecated"


def _import_graph_tool() -> Any:
    """``graph_tool.all``, without PyGObject's warning about its own shim; raises ``ImportError`` when absent."""
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", message=_GI_SELF_DEPRECATION)
        import graph_tool.all as gt
    return gt


@contextmanager
def _seeded_graph_tool(gt: Any, seed: int = SBM_SEED) -> Iterator[None]:
    """Seed one SBM-family computation: graph-tool's generator and numpy's global one, with ``seed``.

    graph-tool's Python layer draws from numpy's global generator (nested-level shuffles, MCMC
    sweeps, partition-mode initialisation), which ``seed_rng`` does not touch, so both are seeded;
    numpy's previous global state is restored afterwards so the fit leaves no trace on other code.
    """
    import numpy as np

    saved = np.random.get_state()  # noqa: NPY002 — graph-tool draws from numpy's legacy global RNG
    gt.seed_rng(seed)
    np.random.seed(seed)  # noqa: NPY002
    try:
        yield
    finally:
        np.random.set_state(saved)  # noqa: NPY002


def graph_tool_installed() -> bool:
    """Whether the SBM family can be fitted here: graph-tool is an optional package, not installable by pip."""
    try:
        _import_graph_tool()
    except ImportError:
        return False
    return True


def _graph_tool_for(strategy: str) -> Any:
    """``graph_tool.all`` for an SBM-family strategy, or a ``ValueError`` that says how to install it."""
    try:
        return _import_graph_tool()
    except ImportError as exc:  # pragma: no cover - optional heavy dependency
        raise ValueError(
            f"The {strategy} community strategy requires the 'graph-tool' package, which is not installed. "
            "Install it via conda-forge ('conda install -c conda-forge graph-tool') or your system "
            "package manager — it is not available from pip. See docs/community-detection.md."
        ) from exc


@dataclass(frozen=True)
class SbmModel:
    """An SBM-family model and the graph it is fitted on, as plain values: what a process needs to make one
    fit, so that a fit can be handed to a worker process (``network.workers``).

    ``strategy`` is ``"SBM"`` (directed, degree-corrected; ``nested`` or flat; ``weight_model`` empty,
    ``POISSON`` or ``EXPONENTIAL`` with one of ``weights`` per edge) or ``"SBM_ASSORTATIVE"`` (the planted
    partition on the undirected projection). ``edges`` are pairs of positions in the node order.
    """

    strategy: str
    nodes: int
    edges: tuple[tuple[int, int], ...]
    nested: bool = False
    weight_model: str = ""
    weights: tuple[float, ...] = ()

    def build(self, gt: Any) -> tuple[Any, dict[str, Any]]:
        """``(the graph-tool graph, the state arguments of a fit)``."""
        gt_graph = gt.Graph(directed=self.strategy == "SBM")
        gt_graph.add_vertex(self.nodes)
        state_args: dict[str, Any] = {}
        if self.strategy == "SBM":
            state_args["deg_corr"] = SBM_DEGREE_CORRECTED
        if self.weight_model:
            rec = gt_graph.new_edge_property("int" if self.weight_model == "POISSON" else "double")
            gt_graph.add_edge_list(
                [(s, t, w) for (s, t), w in zip(self.edges, self.weights, strict=True)], eprops=[rec]
            )
            state_args["recs"] = [rec]
            state_args["rec_types"] = ["discrete-poisson" if self.weight_model == "POISSON" else "real-exponential"]
        else:
            gt_graph.add_edge_list(list(self.edges))
        return gt_graph, state_args

    def fit(self, gt: Any, gt_graph: Any, state_args: dict[str, Any]) -> Any:
        """One complete fit: the multilevel minimisation and its zero-temperature refinement."""
        fit_args = {"niter": SBM_FIT_NITER, "beta": SBM_FIT_BETA}
        if self.strategy == "SBM_ASSORTATIVE":
            entropy_args = {"uniform": PP_UNIFORM}
            fitted = gt.minimize_blockmodel_dl(
                gt_graph, state=gt.PPBlockState, multilevel_mcmc_args={**fit_args, "entropy_args": entropy_args}
            )
            fitted.multiflip_mcmc_sweep(beta=PP_GREEDY_BETA, niter=PP_GREEDY_NITER, entropy_args=entropy_args)
            return fitted
        if self.nested:
            fitted = gt.minimize_nested_blockmodel_dl(gt_graph, state_args=state_args, multilevel_mcmc_args=fit_args)
        else:
            fitted = gt.minimize_blockmodel_dl(gt_graph, state_args=state_args, multilevel_mcmc_args=fit_args)
        for _ in range(SBM_REFINE_SWEEPS):
            fitted.multiflip_mcmc_sweep(beta=SBM_FIT_BETA, niter=SBM_REFINE_NITER)
        return fitted

    def description_length(self, fitted: Any) -> float:
        """The description length the fits are compared by, under the model fitted."""
        if self.strategy == "SBM_ASSORTATIVE":
            return float(fitted.entropy(uniform=PP_UNIFORM))
        return float(fitted.entropy())

    def blocks(self, fitted: Any) -> Any:
        """The node-level partition of a fitted state (the bottom level of a nested one)."""
        return (fitted.get_levels()[0] if self.nested else fitted).get_blocks()


def sbm_fit(model: SbmModel, index: int) -> tuple[float, Any]:
    """Fit ``index`` of an SBM-family detection: ``(its description length, its partition as an array)``.

    Seeded ``SBM_SEED + index``, on a graph built for it: the fit is the same whichever process makes it and
    whatever was fitted before, which is what lets the :data:`SBM_FIT_RESTARTS` fits of a detection be spread
    over worker processes (:func:`hand_out_sbm_fits`).
    """
    import numpy as np

    gt = _graph_tool_for(model.strategy)
    with _seeded_graph_tool(gt, SBM_SEED + index):
        gt_graph, state_args = model.build(gt)
        fitted = model.fit(gt, gt_graph, state_args)
        return model.description_length(fitted), np.asarray(model.blocks(fitted).a).copy()


def _sbm_runs(model: SbmModel, fits: "list[Any] | None") -> list[tuple[float, Any]]:
    """The :data:`SBM_FIT_RESTARTS` fits of a detection, in order: made here one after the other, or taken
    from ``fits`` when they were handed to worker processes."""
    if fits is None:
        return [sbm_fit(model, index) for index in range(SBM_FIT_RESTARTS)]
    return [fit.result() if hasattr(fit, "result") else fit for fit in fits]


def _best_sbm_run(
    runs: list[tuple[float, Any]],
    *,
    diagnostics_out: "dict[str, Any] | None",
    compare_on: "list[int] | None",
    agreement_out: "list[_FitAgreement] | None",
) -> int:
    """Which of the fits has the lowest description length (the earliest of equals), recording how the others
    agree with it (:func:`_select_best_run`, over ``compare_on``) and how the ones within reach of it do
    (:func:`_fits_within_reach`)."""
    best = _select_best_run(
        runs,
        objective="description length (nats)",
        minimise=True,
        diagnostics_out=diagnostics_out,
        compare_on=compare_on,
        agreement_out=agreement_out,
    )
    if diagnostics_out is not None:
        diagnostics_out.update(_fits_within_reach(runs, best, compare_on))
    return best


def _fits_within_reach(runs: list[tuple[float, Any]], best: int, compare_on: "list[int] | None") -> dict[str, Any]:
    """The other fits whose description length is within :data:`SBM_REACH_NATS` of the best one's: how many
    (``within_reach``) and their mean Adjusted Rand Index to it (``stability_within_reach``, ``None`` when there
    is none), with the distance itself (``reach_nats``).

    A description length is a log-probability, so the fits are not all witnesses of the same standing: one that
    stopped ten nats above the best is a partition the model finds twenty thousand times less probable, and
    where it put the channels says nothing of where they belong. The stability over all the fits counts it
    like the others, and reads low wherever the optimiser often stops short — a period in which most fits
    return a single block, say — however firmly the fits that come close agree. And when no other fit comes
    within reach, the reported one stands alone: more fits could find a shorter description still.
    """
    shortest = float(runs[best][0])
    near = [
        labels
        for index, (length, labels) in enumerate(runs)
        if index != best and float(length) - shortest <= SBM_REACH_NATS
    ]
    return {
        "reach_nats": round(SBM_REACH_NATS, 4),
        "within_reach": len(near),
        "stability_within_reach": _agreement(runs[best][1], near, compare_on).stability if near else None,
    }


def _sbm_posterior(
    model: SbmModel, best: int, node_ids: list[str], sample_blocks: Callable[[Any], Any]
) -> tuple[CommunityMap, dict[str, float]]:
    """``refine=MCMC``: the best fit made again here — a fitted state does not travel between processes, and
    its seed makes it the same state — then the posterior sampled from it, on a seed of its own
    (``SBM_SEED + SBM_FIT_RESTARTS``)."""
    import numpy as np

    gt = _graph_tool_for(model.strategy)
    with _seeded_graph_tool(gt, SBM_SEED + best):
        gt_graph, state_args = model.build(gt)
        state = model.fit(gt, gt_graph, state_args)
    with _seeded_graph_tool(gt, SBM_SEED + SBM_FIT_RESTARTS):
        if model.nested:
            # Pad the hierarchy with empty levels so it can grow during sampling — graph-tool's documented
            # equilibration pattern. (Older releases also took ``sampling=True`` here; graph-tool ≥ 2.4x
            # dropped it — nested states are always sampling-ready — and warns on the unknown keyword.)
            state = state.copy(bs=state.get_bs() + [np.zeros(1)] * SBM_NESTED_PAD_LEVELS)
        return _mcmc_partition_mode(gt, state, gt_graph, node_ids, sample_blocks)


def _mcmc_partition_mode(
    gt: Any, state: Any, gt_graph: Any, node_ids: list[str], sample_blocks: Callable[[Any], Any]
) -> tuple[CommunityMap, dict[str, float]]:
    """``refine=MCMC`` for the SBM family: equilibrate ``state``, collect ``SBM_MCMC_SAMPLES`` posterior
    partitions (``sample_blocks(state)`` reads one), and return each node's max-marginal block after label
    alignment (Peixoto 2021, ``PartitionModeState``) with its assignment confidence — the share of samples
    agreeing with that block."""
    import numpy as np

    mcmc_args: dict[str, Any] = {"niter": SBM_MCMC_SWEEP_NITER, "beta": SBM_MCMC_BETA}
    if isinstance(state, gt.PPBlockState):
        mcmc_args["entropy_args"] = {"uniform": PP_UNIFORM}
    gt.mcmc_equilibrate(
        state,
        wait=SBM_MCMC_WAIT,
        nbreaks=SBM_MCMC_NBREAKS,
        epsilon=SBM_MCMC_EPSILON,
        multiflip=SBM_MCMC_MULTIFLIP,
        mcmc_args=mcmc_args,
    )

    partitions: list[Any] = []

    def _collect(s: Any) -> None:
        partitions.append(np.asarray(sample_blocks(s).a).copy())

    # One iteration more than the samples wanted: mcmc_equilibrate ends before the callback of its last one.
    gt.mcmc_equilibrate(
        state, force_niter=SBM_MCMC_SAMPLES + 1, multiflip=SBM_MCMC_MULTIFLIP, mcmc_args=mcmc_args, callback=_collect
    )
    del partitions[SBM_MCMC_SAMPLES:]  # should a later graph-tool call it on every iteration
    pmode = gt.PartitionModeState(partitions, relabel=SBM_MODE_RELABEL, converge=SBM_MODE_CONVERGE)
    marginals = pmode.get_marginal(gt_graph)
    b_max = pmode.get_max(gt_graph)
    n_samples = len(partitions)
    community_map: CommunityMap = {}
    confidence: dict[str, float] = {}
    for index, node_id in enumerate(node_ids):
        block = int(b_max[index])
        community_map[node_id] = block
        marginal_counts = marginals[index]
        agree = marginal_counts[block] if block < len(marginal_counts) else 0
        confidence[node_id] = round(float(agree) / n_samples, 4) if n_samples else 0.0
    return community_map, confidence


def _tied_confidence(graph: nx.DiGraph, confidence: dict[str, float]) -> dict[str, float]:
    """``confidence`` without the channels that have no tie: their block is where the sampler parked them, and
    the residual community they end up in (:func:`_merge_isolated_nodes`) is not a block, so there is no
    assignment to be confident of."""
    return {node_id: value for node_id, value in confidence.items() if has_tie(graph, node_id)}


def _record_posterior_agreement(
    diagnostics_out: "dict[str, Any] | None",
    community_map: CommunityMap,
    node_ids: list[str],
    fits: "list[tuple[float, Any]]",
    compare_on: "list[int] | None",
) -> "_FitAgreement | None":
    """With ``refine=MCMC`` the reported partition is the posterior max-marginal one, which none of the point
    fits need equal: ``stability``, ``identical_share`` and the settled channels are restated as the agreement of
    *every* point fit (``fits``, as ``(description length, partition)``) with it, and ``reported`` names it
    (:data:`SBM_MCMC_REPORTED`). Returns that agreement — the one the per-channel and per-community stability
    are read from: the chain is started from the best fit and samples around it, so its confidence does not see
    a near-equal fit elsewhere, which the point fits do. ``None`` without a fit."""
    if not fits:
        return None
    agreement = _agreement([community_map[node_id] for node_id in node_ids], [labels for _, labels in fits], compare_on)
    if diagnostics_out is not None:
        diagnostics_out.update(
            {
                "reported": SBM_MCMC_REPORTED,
                "stability": agreement.stability,
                "identical_share": round(agreement.identical / len(fits), 4),
                **_fit_convergence(fits, agreement, minimise=True),
            }
        )
        # The fits within reach are counted from the best point fit, which is not the partition reported here.
        for key in ("reach_nats", "within_reach", "stability_within_reach"):
            diagnostics_out.pop(key, None)
    return agreement


def detect_sbm(
    graph: nx.DiGraph,
    palette_name: str,
    mode: str,
    weights: str = SBM_DEFAULT_WEIGHTS,
    refine: str = SBM_DEFAULT_REFINE,
    *,
    reverse: bool = False,
    diagnostics_out: "dict[str, Any] | None" = None,
    stability_out: "AssignmentStability | None" = None,
    fits: "list[Any] | None" = None,
) -> tuple[CommunityMap, CommunityPalette, "dict[str, float] | None"]:
    """Bayesian degree-corrected stochastic block model (Karrer & Newman 2011; Peixoto 2014, 2017) via graph-tool.

    Fits a **directed, degree-corrected** SBM by minimum description length. Unlike the
    modularity / CPM detectors — which only find *assortative* communities (dense-within,
    sparse-between) — the SBM recovers arbitrary block structure: assortative,
    disassortative, core-periphery and bipartite *source / amplifier* patterns alike.
    A block is a set of channels that are *stochastically equivalent* — they cite, and are
    cited by, the rest of the network the same way — i.e. a **citation-role / structural-
    equivalence class** (Lorrain & White 1971), NOT necessarily a cohesive, mutually-citing
    community. The block-affinity matrix entry is a one-step, group-to-group *direct citation
    rate*, never a transmission / flow quantity, so the strategy is consistent with the
    one-degree attribution model (see docs/community-detection.md).

    Built on the **directed** citation graph (direction preserved → asymmetric block
    affinities) and **degree-corrected**, so the partition reflects block structure *beyond*
    the in-degree heterogeneity of the star topology rather than merely re-encoding it.

    ``weights`` selects the edge model. Empty (default): **unweighted** binary citation
    structure — edge weights are not passed, so the partition is invariant to
    ``--edge-weight-strategy``, like ``KCORE``. ``POISSON`` /
    ``EXPONENTIAL`` fit a **weighted SBM** with the edge weights as covariates (Peixoto 2018,
    "Nonparametric weighted stochastic block models"): POISSON models discrete counts (pair
    with ``--edge-weight-strategy TOTAL``), EXPONENTIAL positive reals (pair with the
    ratio-valued ``PARTIAL_*`` strategies). The covariate is the raw tie weight
    (``weight_raw``, see :func:`tie_weight_key`), not the per-graph ×10/max ``weight``, so
    TOTAL's counts stay integers. The weight model is validated against the actual edge
    weights before graph-tool is imported.

    ``mode``: ``NESTED`` (default) fits the nested SBM (Peixoto 2017) and takes the partition
    at the bottom (finest) hierarchy level — better model selection on large graphs, avoiding
    the underfitting of the flat model; ``FLAT`` fits a single-level SBM.

    The point estimate is the lowest description length of :data:`SBM_FIT_RESTARTS` fits, each
    refined by :data:`SBM_REFINE_SWEEPS` zero-temperature merge-split sweeps (graph-tool's advice:
    a single agglomerative fit can stop in a poor local minimum); ``diagnostics_out`` receives how
    the fits agree, on the channels with a tie, and ``stability_out`` where (:class:`AssignmentStability`).
    With ``refine=MCMC`` both report their agreement with the posterior partition actually reported
    (:func:`_record_posterior_agreement`).

    ``refine``: empty (default) reports that point estimate. ``MCMC`` follows the
    best fit with multiflip MCMC equilibration and collects ``SBM_MCMC_SAMPLES`` posterior
    partitions; the reported partition is then each node's **maximum-marginal** block after
    label alignment (Peixoto 2021, "Revealing consensus and dissensus between network
    partitions", via ``PartitionModeState``), and the third return value maps each node to
    its **assignment confidence** — the share of posterior samples agreeing with the reported
    block (1.0 = the data pin the channel down; low values = structurally ambiguous). Without
    ``MCMC`` the third return value is ``None``.

    graph-tool's inference is stochastic (agglomerative + multiflip MCMC); each fit is seeded on its
    own (:func:`sbm_fit`) for a reproducible partition. ``fits`` holds the fits when they were handed
    to worker processes (:func:`hand_out_sbm_fits`); they are made here otherwise. Requires the
    ``graph-tool`` package (conda-forge / system packages — it is *not* installable from pip; see
    docs/community-detection.md).
    """
    refine = (refine or "").upper()
    if not graph.number_of_nodes():
        return {}, {}, None
    model = sbm_model(graph, mode, weights)
    nested = model.nested
    node_ids, _ = _node_id_index(graph)
    tied = _tied_indices(graph, node_ids)
    runs = _sbm_runs(model, fits)
    agreements: list[_FitAgreement] = []
    best = _best_sbm_run(runs, diagnostics_out=diagnostics_out, compare_on=tied, agreement_out=agreements)

    confidence: dict[str, float] | None = None
    community_map: CommunityMap
    if refine == "MCMC":
        community_map, confidence = _sbm_posterior(model, best, node_ids, lambda s: s.levels[0].b if nested else s.b)
        agreements.append(_record_posterior_agreement(diagnostics_out, community_map, node_ids, runs, tied))
        confidence = _tied_confidence(graph, confidence)
    else:
        blocks = runs[best][1]
        community_map = {node_ids[index]: int(blocks[index]) for index in range(len(node_ids))}

    final_map, palette = _finalize_partition(graph, community_map, palette_name, reverse=reverse)
    _publish_stability(stability_out, agreements[-1] if agreements else None, node_ids, final_map, graph)
    return final_map, palette, confidence


def sbm_model(graph: nx.DiGraph, mode: str = SBM_DEFAULT_MODE, weights: str = SBM_DEFAULT_WEIGHTS) -> SbmModel:
    """The :class:`SbmModel` of an ``SBM`` detection on ``graph``. Raises ``ValueError`` when the edge weights
    do not fit the weight model asked for, before graph-tool is needed."""
    weights = (weights or "").upper()
    node_ids, node_id_map = _node_id_index(graph)
    edge_weights: list[float] = []
    if weights:
        # Raw tie weights: the per-graph ×10/max ``weight`` would turn TOTAL's integer counts into
        # non-integers (rejected by POISSON) and put every graph's covariates on its own scale.
        weight_key = tie_weight_key(graph)
        edge_weights = [float(graph.edges[s, t].get(weight_key, 1.0)) for s, t in graph.edges()]
        if weights == "POISSON":
            bad = next((w for w in edge_weights if w < 0 or not w.is_integer()), None)
            if bad is not None:
                raise ValueError(
                    "SBM(weights=POISSON) models edge weights as discrete counts, but the graph carries "
                    f"non-integer weights (e.g. {bad!r}). Use --edge-weight-strategy TOTAL (raw counts), "
                    "or switch to weights=EXPONENTIAL for the ratio-valued PARTIAL_* strategies."
                )
        elif weights == "EXPONENTIAL":
            bad = next((w for w in edge_weights if w <= 0), None)
            if bad is not None:
                raise ValueError(
                    "SBM(weights=EXPONENTIAL) models edge weights as positive reals, but the graph carries "
                    f"a non-positive weight ({bad!r}). Check --edge-weight-strategy."
                )
        else:  # defensive — parse_strategies already validated the enum
            raise ValueError(f"Unknown SBM weights model: {weights!r}. Choose POISSON or EXPONENTIAL.")
    return SbmModel(
        strategy="SBM",
        nodes=len(node_ids),
        edges=tuple((node_id_map[s], node_id_map[t]) for s, t in graph.edges()),
        nested=mode.upper() != "FLAT",
        weight_model=weights,
        weights=tuple(edge_weights),
    )


def assortative_model(graph: nx.DiGraph) -> SbmModel:
    """The :class:`SbmModel` of an ``SBM_ASSORTATIVE`` detection on ``graph``: the planted partition on the
    undirected W+Wᵀ projection, unweighted."""
    node_ids, node_id_map = _node_id_index(graph)
    undirected = to_undirected_sum(graph)
    return SbmModel(
        strategy="SBM_ASSORTATIVE",
        nodes=len(node_ids),
        edges=tuple((node_id_map[s], node_id_map[t]) for s, t in undirected.edges()),
    )


def is_sbm_family(strategy_name: str) -> bool:
    """Whether a strategy is fitted by graph-tool, many times over: ``SBM`` and ``SBM_ASSORTATIVE``."""
    return strategy_name.upper() in ("SBM", "SBM_ASSORTATIVE")


def hand_out_sbm_fits(pool: Any, instance: "StrategyInstance", graph: nx.DiGraph) -> list[Any]:
    """Hand the :data:`SBM_FIT_RESTARTS` fits of an SBM-family detection to the worker processes of ``pool``
    (``network.workers``): the tasks to give :func:`detect` as ``sbm_fits``. Each fit has its own seed
    (:func:`sbm_fit`), so the detection reports what it reports in one process. Raises what the detection
    would raise on weights that do not fit the model."""
    if not graph.number_of_nodes():
        return []
    if instance.name == "SBM":
        params = instance.params_dict
        model = sbm_model(
            graph, str(params.get("mode", SBM_DEFAULT_MODE)), str(params.get("weights", SBM_DEFAULT_WEIGHTS) or "")
        )
    else:
        model = assortative_model(graph)
    return [pool.submit(sbm_fit, model, index) for index in range(SBM_FIT_RESTARTS)]


def detect_sbm_assortative(
    graph: nx.DiGraph,
    palette_name: str,
    refine: str = SBM_DEFAULT_REFINE,
    *,
    reverse: bool = False,
    diagnostics_out: "dict[str, Any] | None" = None,
    stability_out: "AssignmentStability | None" = None,
    fits: "list[Any] | None" = None,
) -> tuple[CommunityMap, CommunityPalette, "dict[str, float] | None"]:
    """Bayesian planted-partition communities (Zhang & Peixoto 2020) via graph-tool's ``PPBlockState``.

    The **inferential counterpart of Leiden**: like the modularity family it looks only for
    *assortative* structure — groups denser inside than out — but as a generative model selected
    by description length it places a community boundary only where the data statistically
    support one. Zhang & Peixoto show this "succeeds in finding statistically significant
    assortative modules … unlike alternatives such as modularity maximization, which
    systematically overfits", with no resolution limit. Where ``SBM`` answers "which channels
    play the same role?", this answers Leiden's question — "where are the cohesive blocs?" —
    with statistical backing: a partition boundary that survives here is evidence, not an
    optimiser's preference. Read the two side by side in the partition-comparison matrices.

    Fitted on the **undirected W+Wᵀ projection** (assortativity is a symmetric notion — the
    same projection the Leiden family uses) and **unweighted** (binary citation structure, so
    the partition is invariant to ``--edge-weight-strategy``, like ``KCORE`` and the binary
    ``SBM``). Parameter-free and seeded. Each fit starts from graph-tool's multilevel
    ``minimize_blockmodel_dl(state=PPBlockState)`` and is refined by ``PP_GREEDY_NITER``
    zero-temperature merge-split sweeps; the lowest description length of
    :data:`SBM_FIT_RESTARTS` fits is reported (``diagnostics_out`` receives how they agree,
    ``stability_out`` where). A
    single greedy sweep from a random start — the earlier procedure — routinely stopped in a poor
    local minimum, reporting fewer, coarser communities than the data support.

    ``refine``: empty (default) reports that point estimate. ``MCMC`` equilibrates and
    samples the posterior exactly like ``SBM(refine=MCMC)`` — the reported partition becomes
    each channel's max-marginal community and the third return value carries the per-channel
    assignment confidence (share of posterior samples agreeing); ``None`` without MCMC.

    Requires the ``graph-tool`` package (conda-forge / system packages — not pip-installable);
    a clear ``ValueError`` is raised when it is absent.
    """
    refine = (refine or "").upper()
    if not graph.number_of_nodes():
        return {}, {}, None
    model = assortative_model(graph)
    node_ids, _ = _node_id_index(graph)
    tied = _tied_indices(graph, node_ids)
    runs = _sbm_runs(model, fits)
    agreements: list[_FitAgreement] = []
    best = _best_sbm_run(runs, diagnostics_out=diagnostics_out, compare_on=tied, agreement_out=agreements)

    confidence: dict[str, float] | None = None
    community_map: CommunityMap
    if refine == "MCMC":
        community_map, confidence = _sbm_posterior(model, best, node_ids, lambda s: s.get_blocks())
        agreements.append(_record_posterior_agreement(diagnostics_out, community_map, node_ids, runs, tied))
        confidence = _tied_confidence(graph, confidence)
    else:
        blocks = runs[best][1]
        community_map = {node_ids[index]: int(blocks[index]) for index in range(len(node_ids))}

    if diagnostics_out is not None:
        diagnostics_out.update(_cohesion_reading(model, [community_map[node_id] for node_id in node_ids]))
    final_map, palette = _finalize_partition(graph, community_map, palette_name, reverse=reverse)
    _publish_stability(stability_out, agreements[-1] if agreements else None, node_ids, final_map, graph)
    return final_map, palette, confidence


def _cohesion_reading(model: SbmModel, labels: Sequence[Any]) -> dict[str, Any]:
    """Whether the groups of a planted-partition result are communities: figures of its fit summary.

    The planted-partition model gives each group a rate of ties inside it and all of them one rate between
    groups, and nothing in it asks the first to be the higher: where the channels divide into those that cite
    and those that are cited, the shortest description is that division, two groups with fewer ties inside
    than between. Read on the graph the model was fitted on (undirected, unweighted), against the ties each
    group's degrees give it (``PP_COHESION_RULE``): ``modularity_fitted``, the share of ties inside the groups
    less the share expected; ``groups_not_cohesive``, of the ``groups_compared`` groups of two channels or more,
    those holding no more ties inside than expected; and ``assortative``, whether the modularity is above zero
    (``None`` with a single group, which claims no community at all).
    """
    inside: Counter = Counter()
    degree: Counter = Counter()
    tied: set[int] = set()
    for source, target in model.edges:
        if source == target:
            continue
        tied.update((source, target))
        degree[labels[source]] += 1
        degree[labels[target]] += 1
        if labels[source] == labels[target]:
            inside[labels[source]] += 1
    ties = sum(degree.values()) / 2
    if not ties:
        return {}
    members = Counter(labels[position] for position in tied)
    # A single group claims no community: there is nothing to hold against the ties expected.
    compared = [group for group in degree if members[group] >= 2] if len(degree) > 1 else []
    modularity = sum(inside[group] / ties - (degree[group] / (2 * ties)) ** 2 for group in degree)
    return {
        "modularity_fitted": round(modularity, 4),
        "groups_compared": len(compared),
        "groups_not_cohesive": sum(1 for group in compared if inside[group] <= degree[group] ** 2 / (4 * ties)),
        "assortative": None if len(degree) < 2 else bool(modularity > 0),
    }


def not_cohesive_partitions(graph: nx.DiGraph) -> set[str]:
    """The partition keys of ``graph`` whose detection says its groups are not communities: an
    ``SBM_ASSORTATIVE`` result that is not assortative (:func:`_cohesion_reading`, from the fit summaries
    :func:`write_assignment_stability` left on the graph). Such a partition is no input for CONSENSUS and no
    automatic basis for the module roles."""
    return {
        key
        for key, entry in (graph.graph.get(COMMUNITY_STABILITY_KEY) or {}).items()
        if (entry.get("fit") or {}).get("assortative") is False
    }


def _write_confidence(
    graph: nx.DiGraph,
    channel_dict: dict[str, Any],
    instance: "StrategyInstance",
    confidence: "dict[str, float] | None",
) -> None:
    """Attach an SBM-family ``refine=MCMC`` confidence map to the node data and channel_dict.

    The confidence companion rides on the node data like a measure column, under the instance's
    parameter-suffixed key (:func:`sbm_confidence_key`); exporters probe the nodes for its presence.
    No-op when ``confidence`` is ``None``/empty (no MCMC refinement ran).
    """
    if not confidence:
        return
    conf_key = sbm_confidence_key(instance.key)
    for node_id, value in confidence.items():
        if node_id in graph.nodes:
            graph.nodes[node_id].setdefault("data", {})[conf_key] = value
        entry = channel_dict.get(node_id)
        if entry is not None:
            entry["data"][conf_key] = value


def write_assignment_stability(
    graph: nx.DiGraph,
    channel_dict: dict[str, Any],
    strategy_key: str,
    stability: "AssignmentStability | None",
    fit: "dict[str, Any] | None" = None,
) -> None:
    """Attach one partition's stability to the graph the export is written from.

    Each channel's assignment stability rides on the node data like a measure column, under
    :func:`assignment_stability_key`; each community's stability and the fit summary go to
    ``graph.graph[COMMUNITY_STABILITY_KEY][strategy_key]`` as ``{"communities": {id: value}, "fit": {…}}`` for
    the community table. The other fits' partitions go to ``graph.graph[COMMUNITY_FITS_KEY][strategy_key]`` as
    ``{"nodes": [channel ids], "fits": [labels per fit]}`` (:func:`network.utils.fit_partitions` reads them back). No-op
    without per-channel figures (a deterministic strategy, a single fit).
    """
    if stability is None or not stability.channels:
        return
    if stability.fits:
        graph.graph.setdefault(COMMUNITY_FITS_KEY, {})[strategy_key] = {
            "nodes": list(stability.fit_nodes),
            "fits": stability.fits,
        }
    key = assignment_stability_key(strategy_key)
    for node_id, value in stability.channels.items():
        if node_id in graph.nodes:
            graph.nodes[node_id].setdefault("data", {})[key] = value
        entry = channel_dict.get(node_id)
        if entry is not None:
            entry["data"][key] = value
    graph.graph.setdefault(COMMUNITY_STABILITY_KEY, {})[strategy_key] = {
        "communities": dict(stability.communities),
        "fit": dict(fit or {}),
    }


def _no_confidence(found: tuple[CommunityMap, CommunityPalette]) -> tuple[CommunityMap, CommunityPalette, None]:
    """What a detector without a confidence found, as :func:`_detect`'s three values."""
    return (*found, None)


def _detect(
    instance: "StrategyInstance",
    palette_name: str,
    graph: nx.DiGraph,
    channel_dict: dict[str, Any],
    *,
    reverse: bool = False,
    diagnostics_out: "dict[str, Any] | None" = None,
    stability_out: "AssignmentStability | None" = None,
    sbm_fits: "list[Any] | None" = None,
) -> "tuple[CommunityMap, CommunityPalette, dict[str, float] | None]":
    """The detection behind :func:`detect` and :func:`detect_apart`: ``(community_map, community_palette,
    confidence)``, the last the SBM family's per-channel confidence under ``refine=MCMC`` and ``None``
    otherwise. It reads ``graph`` and ``channel_dict`` and writes on neither. ``sbm_fits``: the fits of an
    SBM-family detection when they were handed to worker processes (:func:`hand_out_sbm_fits`)."""
    strategy = instance.name
    params = instance.params_dict
    if strategy == "CONSENSUS":
        # Derived from the other strategies' partitions — the export pipeline dispatches it to
        # detect_consensus() after every other strategy has run; it cannot be detected standalone.
        raise ValueError(
            "CONSENSUS is computed from the other selected strategies' partitions and is "
            "dispatched separately by the export pipeline (detect_consensus), not by detect()."
        )
    if strategy == "LEIDEN_TEMPORAL":
        # Needs every timeline year's slice at once — the export pipeline precomputes it via
        # detect_leiden_temporal() and applies the per-period / plurality maps directly.
        raise ValueError(
            "LEIDEN_TEMPORAL is computed over the per-period timeline slices and is dispatched "
            "separately by the export pipeline (detect_leiden_temporal), not by detect()."
        )
    if strategy == "KCORE":
        return _no_confidence(detect_kcore(graph, palette_name, reverse=reverse))
    if strategy == "LEIDEN":
        return _no_confidence(
            detect_leiden(
                graph, palette_name, reverse=reverse, diagnostics_out=diagnostics_out, stability_out=stability_out
            )
        )
    if strategy == "LEIDEN_DIRECTED":
        return _no_confidence(
            detect_leiden_directed(
                graph, palette_name, reverse=reverse, diagnostics_out=diagnostics_out, stability_out=stability_out
            )
        )
    if strategy == "LEIDEN_CPM":
        # An omitted / auto resolution reaches the detector as None → the graph's own density.
        return _no_confidence(
            detect_leiden_cpm(
                graph,
                palette_name,
                instance_resolution(instance),
                reverse=reverse,
                diagnostics_out=diagnostics_out,
                stability_out=stability_out,
            )
        )
    if strategy == "LOUVAIN":
        return _no_confidence(
            detect_louvain(
                graph, palette_name, reverse=reverse, diagnostics_out=diagnostics_out, stability_out=stability_out
            )
        )
    if strategy == "SBM":
        community_map, community_palette, confidence = detect_sbm(
            graph,
            palette_name,
            str(params.get("mode", SBM_DEFAULT_MODE)),
            str(params.get("weights", SBM_DEFAULT_WEIGHTS) or ""),
            str(params.get("refine", SBM_DEFAULT_REFINE) or ""),
            reverse=reverse,
            diagnostics_out=diagnostics_out,
            stability_out=stability_out,
            fits=sbm_fits,
        )
        return community_map, community_palette, confidence
    if strategy == "SBM_ASSORTATIVE":
        community_map, community_palette, confidence = detect_sbm_assortative(
            graph,
            palette_name,
            str(params.get("refine", SBM_DEFAULT_REFINE) or ""),
            reverse=reverse,
            diagnostics_out=diagnostics_out,
            stability_out=stability_out,
            fits=sbm_fits,
        )
        return community_map, community_palette, confidence
    gid = labelgroup_id(strategy)
    if gid is not None:
        # LABELGROUP<id> builds its palette from each Label's own colour directly, so the
        # palette_name / reverse flags don't apply.
        return _no_confidence(detect_labelgroup(gid, channel_dict))
    raise ValueError(f"Unknown community strategy: {strategy!r}. Choose from {sorted(VALID_STRATEGIES)}.")


def detect(
    instance: "StrategyInstance | str",
    palette_name: str,
    graph: nx.DiGraph,
    channel_dict: dict[str, Any],
    *,
    reverse: bool = False,
    diagnostics_out: "dict[str, Any] | None" = None,
    stability_out: "AssignmentStability | None" = None,
    sbm_fits: "list[Any] | None" = None,
) -> tuple[CommunityMap, CommunityPalette]:
    """Run community detection for one strategy instance. Returns (community_map, community_palette).

    ``instance`` is a :class:`StrategyInstance`; a bare strategy-name string is also accepted (wrapped
    as a parameter-free instance) for convenience. Parameterised strategies read their tunable values
    from the instance — LEIDEN_CPM its ``resolution`` γ, which when omitted (auto) is the weighted edge
    density of ``graph`` (:func:`cpm_resolution` reports the γ used).

    ``diagnostics_out``, when given, receives the fit summary of the stochastic detectors — how many
    seeded fits ran, the best and worst objective value, and how far the fits agree with the reported
    partition (:func:`_select_best_run`). ``stability_out`` receives where they agree: each channel's
    assignment stability and each community's stability (:class:`AssignmentStability`; the caller attaches them
    with :func:`write_assignment_stability`). KCORE and the label-group partitions are deterministic and leave
    both empty.

    An SBM-family ``refine=MCMC`` confidence is written to the node data and ``channel_dict``
    (:func:`_write_confidence`); :func:`detect_apart` is the same detection without that write. ``sbm_fits``
    holds the fits of an SBM-family detection when they were handed to worker processes
    (:func:`hand_out_sbm_fits`).
    """
    if isinstance(instance, str):
        instance = StrategyInstance(instance.upper())
    community_map, community_palette, confidence = _detect(
        instance,
        palette_name,
        graph,
        channel_dict,
        reverse=reverse,
        diagnostics_out=diagnostics_out,
        stability_out=stability_out,
        sbm_fits=sbm_fits,
    )
    _write_confidence(graph, channel_dict, instance, confidence)
    return community_map, community_palette


class Detection(NamedTuple):
    """What one detection found, as plain values: what :func:`detect_apart` returns and :func:`take_detection`
    takes. ``fit`` is the fit summary (``diagnostics_out``), ``stability`` where the fits agree, ``confidence``
    the SBM family's per-channel confidence or ``None``."""

    community_map: CommunityMap
    palette: CommunityPalette
    fit: dict[str, Any]
    stability: AssignmentStability
    confidence: "dict[str, float] | None"


def detect_apart(
    instance: "StrategyInstance",
    palette_name: str,
    graph: nx.DiGraph,
    channel_dict: dict[str, Any],
    *,
    reverse: bool = False,
) -> Detection:
    """One detection that changes nothing it is given: everything it found comes back as a :class:`Detection`.
    It is what a worker process runs (``network.workers``), on its own copy of the graph; the analysis then
    writes the result onto the real one (:func:`take_detection`). The same computation as :func:`detect`."""
    fit: dict[str, Any] = {}
    stability = AssignmentStability()
    community_map, palette, confidence = _detect(
        instance, palette_name, graph, channel_dict, reverse=reverse, diagnostics_out=fit, stability_out=stability
    )
    return Detection(community_map, palette, fit, stability, confidence)


def take_detection(
    graph: nx.DiGraph, channel_dict: dict[str, Any], instance: "StrategyInstance", detection: Detection
) -> None:
    """Write onto the graph what :func:`detect` writes while it detects: the SBM family's confidence."""
    _write_confidence(graph, channel_dict, instance, detection.confidence)


def worth_a_worker(strategy_name: str) -> bool:
    """Whether a detection is long enough to be handed to a worker process as a whole: the detectors that
    fit many times, but for the SBM family, whose fits are handed out one by one instead
    (:func:`hand_out_sbm_fits`). A label group and the k-core shells are read off the graph in no time, and a
    label group reads the labels from the database."""
    name = strategy_name.upper()
    return name != "KCORE" and not is_metadata_strategy(name) and not is_sbm_family(name)


def apply_to_graph(
    graph: nx.DiGraph,
    channel_dict: dict[str, Any],
    community_map: CommunityMap,
    community_palette: CommunityPalette,
    strategy: "StrategyInstance | str",
) -> None:
    """Write this strategy instance's community label into each node's communities dict, plus colours.

    ``strategy`` is a :class:`StrategyInstance` (a bare name string is also accepted); the partition is
    stored under ``instance.key`` — the parameter-suffixed key for parameterised strategies, the plain
    lowercase name otherwise.
    """
    instance = strategy if isinstance(strategy, StrategyInstance) else StrategyInstance(str(strategy).upper())
    strategy_name = instance.name
    strategy_key = instance.key
    metadata = is_metadata_strategy(strategy_name)
    if metadata:
        label_ids = set(community_map.values())
        label_names = {lbl.pk: lbl.name for lbl in Label.objects.filter(pk__in=label_ids)}

    for node_id, node_data in graph.nodes(data="data"):
        community_id = community_map.get(node_id)
        if community_id is not None:
            detected_community = (
                label_names.get(community_id, str(community_id))
                if metadata
                else build_community_label(community_id, strategy_name)
            )
            node_data.setdefault("communities", {})[strategy_key] = detected_community
            channel_dict[node_id]["data"].setdefault("communities", {})[strategy_key] = detected_community
        community_color = community_palette.get(community_id) if community_id is not None else DEFAULT_FALLBACK_COLOR
        if community_color is None:
            community_color = DEFAULT_FALLBACK_COLOR
        rgb_color = ",".join(str(value) for value in community_color)
        node_data["color"] = rgb_color
        channel_dict[node_id]["data"]["color"] = rgb_color


def apply_edge_colors(graph: nx.DiGraph, edge_list: list[list[str | float]], channel_dict: dict[str, Any]) -> None:
    """Assign averaged colors to graph edges."""
    for edge in edge_list:
        source_color = channel_dict[edge[0]]["data"]["color"]
        target_color = channel_dict[edge[1]]["data"]["color"]
        color = rgb_avg(parse_color(source_color), parse_color(target_color))
        color_strs = [str(int(c * 0.75)) for c in color]
        graph.edges[edge[0], edge[1]]["color"] = ",".join(color_strs)


def build_communities_payload(
    strategies: list["StrategyInstance"],
    results: dict[str, tuple[CommunityMap, CommunityPalette]],
    detection_graph: "nx.DiGraph | None" = None,
) -> dict[str, Any]:
    """Build the communities metadata dict for the accessory JSON file, covering all strategy instances.

    ``results`` is keyed by ``StrategyInstance.key`` (the parameter-suffixed partition key); the
    returned dict is keyed the same way. With ``detection_graph`` (the graph the detections ran on) an
    algorithmic strategy's entry also names the groups that are not communities (:func:`groups_apart`), by
    their labels: ``single_groups`` and ``no_tie_group`` — the maps' legends list each kind on one line.
    """
    communities_data: dict[str, Any] = {}
    apart: dict[str, dict[str, Any]] = {}
    for instance in strategies:
        strategy = instance.name
        strategy_key = instance.key
        community_map, community_palette = results[strategy_key]
        if strategy in COMMUNITY_ALGORITHMS:
            community_counts = Counter(community_map.values())
            groups = []
            for community_id, count in community_counts.items():
                rgb = community_palette.get(community_id, DEFAULT_FALLBACK_COLOR)
                detected_community = build_community_label(community_id, strategy)
                groups.append((str(community_id), count, detected_community, rgb_to_hex(rgb)))
            main_groups = {
                str(community_id): build_community_label(community_id, strategy) for community_id in community_counts
            }
            if detection_graph is not None:
                single, residual = groups_apart(detection_graph, community_map, strategy)
                apart[strategy_key] = {
                    "single_groups": [build_community_label(group, strategy) for group in sorted(single)],
                    "no_tie_group": build_community_label(residual, strategy) if residual is not None else None,
                }
        else:
            # LABELGROUP<id>: counts come from the resolved per-window community map (consistent with
            # node colouring), not a raw membership count — only labels that actually own a node appear.
            community_counts = Counter(community_map.values())
            label_objs = {lbl.pk: lbl for lbl in Label.objects.filter(pk__in=list(community_counts))}
            groups = [
                (label_id, count, label_objs[label_id].name, label_objs[label_id].color)
                for label_id, count in community_counts.items()
                if label_id in label_objs
            ]
            main_groups = {
                label_objs[label_id].key: label_objs[label_id].name
                for label_id in community_counts
                if label_id in label_objs
            }
        if strategy == "KCORE":
            groups = sorted(groups, key=lambda x: int(x[0]))
        else:
            groups = sorted(groups, key=lambda x: -x[1])
        communities_data[strategy_key] = {"groups": groups, "main_groups": main_groups, **apart.get(strategy_key, {})}
    return communities_data
