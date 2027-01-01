"""Calibration: do the values fixed in Pulpit's code hold on *this* project's network?

Several results of an analysis rest on values that were chosen by checking them on one real corpus: how many
swap attempts make a rewired graph a random one, how many seeded fits make a reported partition reproducible,
how the random graphs carry the weights. The code that uses them runs on each project's own data, but the
evidence that they are *enough* was measured once. This module repeats those checks on the network at hand
(``python manage.py calibrate``, Manage → Calibration) and says, for every value it can check, whether it holds.

Seven checks (:data:`CHECKS`), each a list of independent units of work (:func:`run_unit`) that
:func:`calibrate` spreads over worker processes:

``rewiring``
    Do the random graphs settle? Chains of swaps are followed from the data to four times the swap budget in
    use, and the statistics of the graphs they pass through at a quarter, a half, once and twice the budget are
    set against those at four times (:data:`BUDGET_STEPS`). Calibrates ``SWAPS_PER_EDGE`` and
    ``RECIPROCAL_SWAPS_PER_EDGE``.
``fits``
    Would other seeds have reported the same partition? More fits than an analysis runs are drawn, and two
    separate sets of N of them are compared on the partition each would report. Calibrates ``LEIDEN_RUNS`` and
    ``LOUVAIN_RUNS``.
``modularity``, ``baselines``, ``robustness``
    Does a test read nothing where there is nothing? *Structure-free graphs* are built with the network's own
    degrees and weights and no groups (:func:`structure_free_graph`), and the analysis' own test is run on each:
    a calibrated test reads z ≈ 0 on them and flags about one in twenty. ``modularity`` also calibrates
    ``MUTUAL_WEIGHT_CLASSES``.
``flows``
    The label flows, on graphs whose ties follow the degrees alone with the labels left where they are, and on
    graphs in which labels keep to themselves and nothing else. Calibrates ``FLOW_REFERENCE_GRAPHS``.
``counts``
    Not about the network but about its posts: do they have, at the age their views, shares and reactions are taken
    for settled, nearly what they have later (:mod:`stats.settling`)? Calibrates ``SETTLED_AFTER_DAYS``, which the
    export's Activity page reads. Read once, on the whole range (:attr:`Check.per_network`).

**Structure-free graphs.** The wiring is the data's, rewired (degrees kept, and the mutual ties with them in two
of the four :data:`KINDS`). The weights are each channel's own, dealt again by a rule that is *not* the random
graphs' own (which hand a channel's weights back in the order of its targets' in-degree): every tie gets a
score — a part for how cited its target is, a part for being returned, a part shared by the two ties of a
mutual pair, and noise — and a channel's heaviest weight goes to its highest score. The three parts are fitted
(:func:`fit_habits`) until the graphs show the three habits as strongly as the data does (:class:`Habits`):
heavier ties to the more cited channels, heavier ties to the channels that cite back, a heavy tie answered by a
heavy one. A graph of this kind has the network's habits and no group, by a construction the tests do not know.

**A timeline.** An analysis with a timeline computes on the network of every period as well as on the whole
range, and a small network may need other values than a large one. :func:`calibrate_timeline` runs the checks
on each of them (:data:`PERIOD_MIN_CHANNELS`, :data:`PERIOD_MIN_TIES`) and :func:`combine_parameters` says what
each parameter needs across them all.

A check changes nothing in an analysis. A set of values saved under a name (``webapp.models.Calibration``) does,
when an analysis is run with it (:func:`applied`); every export records the values it read in its
``PARAMETERS.md``. See docs/calibration.md.
"""

import math
import os
import time
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from typing import Any

from network import community, community_stats, label_mixing, network_nulls
from network.audience_layer import observed_channel_ids
from network.robustness import null_model
from network.robustness.attacks import parse_strategy
from network.robustness.disparity_filter import SINGLE_TIES_DEFAULT, disparity_filter, has_uniform_weights
from network.robustness.null_model import empirical_p, rewire_profile_preserving, upper_p, z_score
from network.robustness.runner import strategy_r_indices
from network.utils import DEAD_LEAVES_KEY, citation_count, dead_leaf_ids
from stats import series, settling

import networkx as nx
import numpy as np
from scipy import stats as sp_stats

PAYLOAD_VERSION = 1

# ── What is judged, and how ───────────────────────────────────────────────────────────────────────────────

#: Swap budgets a chain is read at, as multiples of the value in use; the last is the reference.
BUDGET_STEPS: tuple[float, ...] = (0.25, 0.5, 1.0, 2.0, 4.0)
#: A statistic of the random graphs has settled when it lies within this many of its standard deviations of
#: its value at the reference budget — or within what the number of chains can tell apart, if that is wider.
SETTLED_TOLERANCE = 0.1
#: Chance of calling one graph's random graphs unsettled when they have settled: every statistic is read at
#: every budget, so a deviation counts only beyond the standard errors that keep the whole family at this.
SETTLED_ALPHA = 0.01
#: Fewer chains than this say nothing either way (the spread itself is too rough).
SETTLED_MIN_CHAINS = 30
#: The structure-free graphs are rewired with this many times the swap budget in use, so that a budget that
#: turns out too small does not leave the data's structure in them.
KIND_SWAP_FACTOR = 4
#: A test is calibrated when its mean z on structure-free graphs is within this of zero (beyond what the
#: number of graphs can tell apart): the range a real corpus' calibration found for the present nulls.
Z_TOLERANCE = 0.5
#: … with a mean z beyond this ruled out, by two standard errors …
Z_RULED_OUT = 1.0
#: … and when it does not flag significantly more than this share of them at its nominal 5%.
FLAGGED_CEILING = 0.10
#: The label flows are read by the share of graphs with a flow flagged: off when that share is significantly
#: above the ceiling, calibrated when it is at most the ceiling and its 95% interval rules out a third of the
#: graphs; in between, more graphs would tell.
FLAGGED_RULED_OUT = 1 / 3
#: The three readings of the label flows, as the tables name them.
FLOW_READINGS: dict[str, str] = {
    "first": "against the degrees",
    "leaving": "among the ties that leave a label",
    "inside": "ties inside labels",
}
FLOW_CASES: dict[str, str] = {"degrees": "ties by the degrees alone", "keeps": "labels keep to themselves"}
#: Two separate sets of fits report the same partition when the Adjusted Rand Index of the two, over the
#: channels the fits settle, reaches this.
REPRODUCIBLE_ARI = 0.95
#: Below this gain in that index from doubling the fits, more fits do not help.
FITS_GAIN = 0.02
#: Pairs of separate sets of fits compared per number of fits.
FIT_RESAMPLES = 200
#: Rounds and steps of the search for the weights' rule (:func:`fit_habits`), and the range of its three parts.
HABIT_ROUNDS = 4
HABIT_STEPS = 16
HABIT_RANGE = 12.0
#: How far from the data's a habit of the structure-free graphs may end before the log says so.
HABIT_MISSED = 0.1
#: The rule is fitted on as many rewirings as hold this many ties between them, three at least: on a small
#: network a habit read off three graphs is too rough, and the rule would fit their chance.
HABIT_TIES = 20_000
HABIT_WIRINGS = 3
HABIT_MAX_WIRINGS = 60
#: A period's network is checked from this size up, in channels with a tie and in ties: below it the checks
#: have too little to read, and the analysis' own tests too little power to be calibrated.
PERIOD_MIN_CHANNELS = 20
PERIOD_MIN_TIES = 50
#: The whole range among the networks of a timeline.
WHOLE_RANGE = "Whole range"
#: Attacks the robustness check reads: the ranked ones that are computed once per graph.
ROBUSTNESS_ATTACKS: tuple[str, ...] = ("in_strength", "out_strength", "pagerank", "betweenness", "collective_influence")
#: Centralisations the baselines check reads: the three that read the weights.
BASELINE_CENTRALITIES: tuple[str, ...] = ("pagerank", "hits_hub", "hits_authority")
#: Strategies of the fits check and the constant each is the best of.
FIT_STRATEGIES: dict[str, tuple[str, str, Callable[[], int], Callable[[], int]]] = {
    "leiden_directed": (
        "Leiden directed",
        "leiden_runs",
        lambda: community.LEIDEN_RUNS,
        lambda: community.LEIDEN_SEED,
    ),
    "leiden": ("Leiden", "leiden_runs", lambda: community.LEIDEN_RUNS, lambda: community.LEIDEN_SEED),
    "louvain": ("Louvain", "louvain_runs", lambda: community.LOUVAIN_RUNS, lambda: community.LOUVAIN_SEED),
    # The block models (community.SEEDED_SBM_FITS): read only where graph-tool is installed.
    "sbm": ("SBM", "sbm_fits", lambda: community.SBM_FIT_RESTARTS, lambda: community.SBM_SEED),
    "sbm_assortative": (
        "Assortative SBM",
        "sbm_fits",
        lambda: community.SBM_FIT_RESTARTS,
        lambda: community.SBM_SEED,
    ),
}
#: Why a strategy of the fits check was not read (``_unit_fits``'s ``unavailable``).
NO_GRAPH_TOOL = "graph-tool is not installed"
#: Optimisers of the modularity check: (label, directed, optimiser of ``_null_modularities``).
MODULARITY_OPTIMISERS: dict[str, tuple[str, bool, str]] = {
    "leiden_directed": ("Leiden directed", True, "leiden"),
    "leiden": ("Leiden", False, "leiden"),
    "louvain": ("Louvain", False, "louvain"),
}
DEFAULT_OPTIMISERS: tuple[str, ...] = ("leiden_directed", "leiden")

VERDICT_LABELS: dict[str, str] = {
    "holds": "Holds",
    "raise": "Too low",
    "limit": "No value settles it",
    "calibrated": "Calibrated",
    "cautious": "Reads low",
    "liberal": "Reads high",
    "unclear": "Cannot tell",
    "skipped": "Not checked",
}


@dataclass(frozen=True)
class Effort:
    """How much a calibration computes. More graphs tell smaller deviations apart."""

    key: str
    label: str
    summary: str
    chains: int  # rewiring: chains per graph and mode
    fit_pool: int  # fits: fits drawn, as a multiple of the number an analysis runs
    graphs: int  # modularity, baselines: structure-free graphs per kind
    nulls: int  # … and random graphs each is tested against
    robustness_graphs: int  # robustness: structure-free graphs per kind
    flow_graphs: int  # flows: graphs per case
    flow_reference_graphs: int | None  # None = the analysis' own number
    flow_permutations: int | None


EFFORTS: dict[str, Effort] = {
    effort.key: effort
    for effort in (
        Effort(
            "quick",
            "Quick",
            "A first look: tells apart only what is clearly off.",
            chains=60,
            fit_pool=4,
            graphs=8,
            nulls=20,
            robustness_graphs=4,
            flow_graphs=8,
            flow_reference_graphs=40,
            flow_permutations=1000,
        ),
        Effort(
            "standard",
            "Standard",
            "Enough to tell a calibrated test from one that reads half a standard deviation off.",
            chains=200,
            fit_pool=4,
            graphs=20,
            nulls=30,
            robustness_graphs=10,
            flow_graphs=20,
            flow_reference_graphs=50,
            flow_permutations=2000,
        ),
        Effort(
            "thorough",
            "Thorough",
            "The effort behind the figures in the documentation. Hours on one processor.",
            chains=600,
            fit_pool=8,
            graphs=50,
            nulls=50,
            robustness_graphs=22,
            flow_graphs=40,
            flow_reference_graphs=None,
            flow_permutations=None,
        ),
    )
}
DEFAULT_EFFORT = "standard"


@dataclass(frozen=True)
class Parameter:
    """A value fixed in the code that a check can test on the network at hand, and that a saved calibration
    can set for a run (:func:`applied`). ``holder`` is the module whose ``constant`` it is; ``minimum`` and
    ``maximum`` bound what a saved calibration may hold."""

    key: str
    name: str
    short: str
    holder: Any
    constant: str
    function: str
    depends: str
    check: str
    minimum: int = 1
    maximum: int = 10_000
    #: Whether a larger value can only be safer (the swaps, the fits). Not so the weight classes, of which a
    #: network needs its own number: a value that is not enough somewhere says nothing of the larger ones.
    more_is_safer: bool = True

    @property
    def source(self) -> str:
        """Where the value is set, as ``PARAMETERS.md`` names it (a ``FixedParameter``'s ``source``)."""
        return f"{self.holder.__name__.replace('.', '/')}.py: {self.constant}"

    def read(self) -> Any:
        """The value in use: the module's own, live."""
        return getattr(self.holder, self.constant)

    def as_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "name": self.name,
            "source": self.source,
            "value": self.read(),
            "default": DEFAULTS.get(self.key, self.read()),
            "minimum": self.minimum,
            "maximum": self.maximum,
            "function": self.function,
            "depends": self.depends,
            "check": self.check,
        }


PARAMETERS: tuple[Parameter, ...] = (
    Parameter(
        key="swaps",
        name="Swap attempts per tie",
        short="Swaps",
        holder=null_model,
        constant="SWAPS_PER_EDGE",
        function="A random graph that keeps the degrees is made by swapping the targets of two ties, again and "
        "again. This is the number of swap attempts per tie. It is behind the configuration baseline of the "
        "whole-network statistics and the default random graphs of the robustness analysis.",
        depends="With too few attempts the random graphs still resemble the data, and every comparison with "
        "them reads less than there is. How many are enough grows with how often a swap is refused: on a dense "
        "graph, or one with a few channels cited by nearly all.",
        check="rewiring",
    ),
    Parameter(
        key="reciprocal_swaps",
        name="Swap attempts per tie, reciprocity kept",
        short="Swaps, reciprocity kept",
        holder=null_model,
        constant="RECIPROCAL_SWAPS_PER_EDGE",
        function="The same for the random graphs that also keep every channel's mutual ties: two mutual pairs "
        "exchange partners, or two one-way ties exchange targets. They are behind the modularity test, the "
        "reciprocal baseline, the label flows and the reciprocal choice of the robustness analysis.",
        depends="The two kinds of swap stand in each other's way, so these graphs take longer to settle, and "
        "longer still where many ties are mutual.",
        check="rewiring",
    ),
    Parameter(
        key="weight_classes",
        name="Weight classes of mutual ties",
        short="Weight classes",
        holder=null_model,
        constant="MUTUAL_WEIGHT_CLASSES",
        function="In the random graphs that keep reciprocity, each channel's mutual ties are sorted by weight "
        "into this many classes, and two mutual pairs exchange partners only when they hold the same two "
        "classes. It keeps a heavy tie answered by a heavy one as often as in the data.",
        depends="Where the two members of a mutual pair give each other matching weights, random graphs that "
        "lose the habit make a network without groups look modular. More classes keep more of it and leave "
        "fewer pairs to exchange; how many are needed follows how strong the habit is.",
        check="modularity",
        maximum=50,
        more_is_safer=False,
    ),
    Parameter(
        key="leiden_runs",
        name="Leiden: seeded fits",
        short="Leiden fits",
        holder=community,
        constant="LEIDEN_RUNS",
        function="Every Leiden detection runs this many times from different seeds and reports the fit with "
        "the highest quality. The same fits say which channels the method settles.",
        depends="A network can have many partitions of nearly the same quality. With too few fits the reported "
        "one depends on the seeds; where several are equally good, no number of fits picks one.",
        check="fits",
    ),
    Parameter(
        key="louvain_runs",
        name="Louvain: seeded fits",
        short="Louvain fits",
        holder=community,
        constant="LOUVAIN_RUNS",
        function="The same for Louvain, which stops at lower-quality partitions than Leiden and varies more "
        "from one seed to the next.",
        depends="As for Leiden.",
        check="fits",
    ),
    Parameter(
        key="sbm_fits",
        name="SBM: seeded fits",
        short="SBM fits",
        holder=community,
        constant="SBM_FIT_RESTARTS",
        function="Every stochastic block model, the assortative one included, is fitted this many times from "
        "different seeds, and the fit with the shortest description length is reported.",
        depends="A fit stops at the first partition it cannot improve by its own moves, and on a network of a "
        "few hundred channels few fits stop near the shortest description there is. With too few of them the "
        "reported blocks depend on the seeds, and a longer search would find a more probable partition.",
        check="fits",
    ),
    Parameter(
        key="flow_reference_graphs",
        name="Label flows: reference graphs",
        short="Flow reference graphs",
        holder=label_mixing,
        constant="FLOW_REFERENCE_GRAPHS",
        function="The ties each label is expected to send to each other label are the mean over this many "
        "rewirings of the ties between the labelled channels.",
        depends="The expected ties of a flow between two small labels rest on few pairs of channels, each tied "
        "in few of the random graphs: with too few graphs they are rough, and the flows read against them too.",
        check="flows",
    ),
    Parameter(
        key="settled_after_days",
        name="Days for a post's counts to settle",
        short="Days to settle",
        holder=series,
        constant="SETTLED_AFTER_DAYS",
        function="Views, shares and reactions keep growing after a post is published, and stay as they were last "
        "read. Counts read before this many days are read too early: an export's Activity page marks the "
        "months with too many such posts as provisional. The home page and the Operations panel keep Pulpit's own "
        "value.",
        depends="How long a post goes on being read and shared differs from one audience to another. With too few "
        "days, months whose counts are still short pass for settled.",
        check="counts",
        maximum=180,
    ),
)
PARAMETERS_BY_KEY: dict[str, Parameter] = {parameter.key: parameter for parameter in PARAMETERS}
#: Pulpit's own values: read when this module is first imported, before any calibration sets another.
DEFAULTS: dict[str, Any] = {parameter.key: parameter.read() for parameter in PARAMETERS}


def clean_values(values: Any) -> dict[str, int]:
    """A calibration's values, checked: a whole number within the parameter's bounds for every parameter, a
    parameter left out taking Pulpit's own value. ``ValueError`` names what is wrong."""
    if values is None:
        values = {}
    if not isinstance(values, dict):
        raise ValueError("The values of a calibration are given per parameter.")
    unknown = sorted(set(values) - set(PARAMETERS_BY_KEY))
    if unknown:
        raise ValueError(f"Unknown parameter(s): {', '.join(unknown)}.")
    cleaned: dict[str, int] = {}
    for parameter in PARAMETERS:
        value = values.get(parameter.key, DEFAULTS[parameter.key])
        if isinstance(value, bool) or not isinstance(value, int | float | str):
            raise ValueError(f"{parameter.name}: a whole number is needed.")
        try:
            number = int(value) if isinstance(value, float) and value.is_integer() else int(str(value).strip())
        except ValueError as error:
            raise ValueError(f"{parameter.name}: a whole number is needed, not {value!r}.") from error
        if not parameter.minimum <= number <= parameter.maximum:
            raise ValueError(f"{parameter.name}: between {parameter.minimum} and {parameter.maximum}, not {number}.")
        cleaned[parameter.key] = number
    return cleaned


def in_use() -> dict[str, Any]:
    """The value of every parameter as the code reads it now."""
    return {parameter.key: parameter.read() for parameter in PARAMETERS}


def apply(values: dict[str, Any] | None) -> dict[str, Any]:
    """Set the parameters to ``values`` (cleaned) from here on in this process, and return what was in use.

    The analysis code reads these constants when it runs, so setting them is all a calibration takes. A
    command is a process of its own; anything longer-lived uses :func:`applied`, which puts the values back.
    """
    previous = in_use()
    for key, value in clean_values(values).items():
        parameter = PARAMETERS_BY_KEY[key]
        setattr(parameter.holder, parameter.constant, value)
    return previous


@contextmanager
def applied(values: dict[str, Any] | None) -> Iterator[dict[str, int]]:
    """Run the block with a calibration's ``values`` in place of Pulpit's own, and put back what was in use.
    ``None`` or an empty dict leaves everything as it is. Yields the values in use inside the block."""
    if not values:
        yield in_use()
        return
    previous = apply(values)
    try:
        yield in_use()
    finally:
        for key, value in previous.items():
            setattr(PARAMETERS_BY_KEY[key].holder, PARAMETERS_BY_KEY[key].constant, value)


def changed(values: dict[str, Any] | None) -> list[tuple[Parameter, Any, Any]]:
    """The parameters ``values`` sets to something other than Pulpit's own: ``(parameter, Pulpit's, the value)``."""
    return [
        (parameter, DEFAULTS[parameter.key], (values or {}).get(parameter.key, DEFAULTS[parameter.key]))
        for parameter in PARAMETERS
        if (values or {}).get(parameter.key, DEFAULTS[parameter.key]) != DEFAULTS[parameter.key]
    ]


def describe(values: dict[str, Any] | None) -> str:
    """What a calibration sets, in a line: every value that is not Pulpit's own."""
    different = changed(values)
    if not different:
        return "Pulpit's own values"
    return "; ".join(f"{parameter.name} {value} (Pulpit's: {default})" for parameter, default, value in different)


def values_by_source() -> dict[str, tuple[Any, Any]]:
    """``{where a parameter is set: (the value in use, Pulpit's own)}``, for ``PARAMETERS.md``."""
    return {parameter.source: (parameter.read(), DEFAULTS[parameter.key]) for parameter in PARAMETERS}


def proposed_values(payload: dict[str, Any]) -> dict[str, int]:
    """The values a calibration run argues for: the one it suggests where a value was too low, else the value
    it checked, else Pulpit's own."""
    proposed = dict(DEFAULTS)
    for row in (payload or {}).get("parameters", []):
        key = row.get("key")
        if key not in PARAMETERS_BY_KEY:
            continue
        suggested = row.get("suggested")
        value = suggested if row.get("verdict") == "raise" and isinstance(suggested, int) else row.get("value")
        parameter = PARAMETERS_BY_KEY[key]
        if isinstance(value, int) and not isinstance(value, bool) and parameter.minimum <= value <= parameter.maximum:
            proposed[key] = value
    return proposed


@dataclass(frozen=True)
class Check:
    """One question the calibration asks of the network."""

    key: str
    title: str
    question: str
    method: str
    parameters: tuple[str, ...] = ()
    #: Whether it reads the network, and so each period's of a timeline. The posts' counts are read once.
    per_network: bool = True

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


CHECKS: tuple[Check, ...] = (
    Check(
        key="rewiring",
        title="Random graphs settle",
        question="Are the swap attempts enough to turn this network into a random one?",
        method="Chains of swaps are followed from the data to four times the number of attempts in use. The "
        "statistics of the graphs at a quarter, a half, once and twice that number are set against those at "
        "four times. A statistic has settled when it no longer moves.",
        parameters=("swaps", "reciprocal_swaps"),
    ),
    Check(
        key="fits",
        title="Partitions are reproducible",
        question="Would other seeds have reported the same communities?",
        method="More fits are drawn than an analysis runs. Two separate sets of N fits are taken, many times "
        "over, and the partitions the two would report are compared, over all channels and over those the "
        "fits settle.",
        parameters=("leiden_runs", "louvain_runs", "sbm_fits"),
    ),
    Check(
        key="modularity",
        title="Modularity test",
        question="Does the modularity test read nothing on a network without groups?",
        method="Graphs are built with this network's degrees and weights and no groups, and the test is run "
        "on each. A calibrated test reads z near 0 and flags about one graph in twenty.",
        parameters=("weight_classes",),
    ),
    Check(
        key="baselines",
        title="Whole-network baselines",
        question="Do the statistics of the SIGNIFICANCE group read nothing on a network without structure?",
        method="The same graphs, each set against the baseline that keeps what it was built with: the "
        "configuration baseline for those that keep the degrees, the reciprocal one for those that also keep "
        "the mutual ties.",
    ),
    Check(
        key="robustness",
        title="Robustness null",
        question="Do the attacks read a network without structure as no more robust or fragile than random?",
        method="The same graphs, built from the backbone the robustness analysis runs on, each put through "
        "the ranked attacks against its own random graphs.",
    ),
    Check(
        key="flows",
        title="Label flows",
        question="Do the flows between labels stay unflagged where the labels explain nothing?",
        method="Two cases. The ties are redrawn by the degrees alone with the labels left where they are: no "
        "flow should be flagged. Then every tie keeps its status, inside a label or between two, and the rest "
        "is redrawn: among the ties that leave a label, no flow should be flagged.",
        parameters=("flow_reference_graphs",),
    ),
    Check(
        key="counts",
        title="Counts have settled",
        question="Do posts have nearly all their views, shares and reactions at the age they are taken for settled?",
        method="What posts have when read at each age is set against what they have at two to four times the value "
        "in use: the same posts where their first counts were kept, a channel's other posts elsewhere. It reads "
        "the posts, not the network: no effort changes it, and a timeline does not repeat it.",
        parameters=("settled_after_days",),
        per_network=False,
    ),
)
CHECKS_BY_KEY: dict[str, Check] = {check.key: check for check in CHECKS}
ALL_CHECKS: tuple[str, ...] = tuple(check.key for check in CHECKS)


def parse_checks(raw: str | Sequence[str] | None) -> list[str]:
    """The checks named in ``raw`` (comma-separated or a list, ``ALL`` or empty for every one), in their order."""
    tokens = [raw] if isinstance(raw, str) else list(raw or [])
    names = [part.strip().lower() for token in tokens for part in token.split(",") if part.strip()]
    if not names or "all" in names:
        return list(ALL_CHECKS)
    unknown = sorted(set(names) - set(ALL_CHECKS))
    if unknown:
        raise ValueError(f"unknown check(s): {', '.join(unknown)}. Available: {', '.join(ALL_CHECKS)}, ALL.")
    return [key for key in ALL_CHECKS if key in names]


def catalogue() -> dict[str, Any]:
    """The parameters, checks and efforts as the page and the CLI list them (live values)."""
    return {
        "parameters": [parameter.as_dict() for parameter in PARAMETERS],
        "checks": [check.as_dict() for check in CHECKS],
        "efforts": [
            {"key": effort.key, "label": effort.label, "summary": effort.summary} for effort in EFFORTS.values()
        ],
        "default_effort": DEFAULT_EFFORT,
        "defaults": dict(DEFAULTS),
        "verdicts": VERDICT_LABELS,
        "optimisers": {key: label for key, (label, _directed, _optimiser) in MODULARITY_OPTIMISERS.items()},
    }


# ── The graphs a calibration reads ────────────────────────────────────────────────────────────────────────


def _light(graph: nx.DiGraph) -> nx.DiGraph:
    """``graph``'s nodes and weighted ties only: what the rewirings and the tests read."""
    light = nx.DiGraph()
    light.add_nodes_from(graph.nodes())
    light.add_weighted_edges_from((u, v, float(data.get("weight", 1.0))) for u, v, data in graph.edges(data=True))
    return light


def _citation_graph(graph: nx.DiGraph) -> nx.DiGraph:
    """``graph`` as the label flows read it: citation counts on the ties, each channel's labels on its node,
    the dead leaves on the graph."""
    cited = nx.DiGraph()
    cited.graph[DEAD_LEAVES_KEY] = list(dead_leaf_ids(graph))
    for node, attrs in graph.nodes(data=True):
        partitions = (attrs.get("data") or {}).get("group_partitions") or {}
        held = {
            int(group): int(resolved[0])
            for group, resolved in partitions.items()
            if resolved and resolved[0] is not None
        }
        cited.add_node(node, data={"group_partitions": {group: [label] for group, label in held.items()}})
    cited.add_weighted_edges_from((u, v, float(citation_count(data))) for u, v, data in graph.edges(data=True))
    return cited


def _mutual_share(graph: nx.DiGraph) -> float | None:
    ties = [(u, v) for u, v in graph.edges() if u != v]
    return round(sum(1 for u, v in ties if graph.has_edge(v, u)) / len(ties), 4) if ties else None


@dataclass
class Graphs:
    """The graphs of one project a calibration reads, as an analysis with the same options builds them."""

    full: nx.DiGraph  # what the whole-network statistics read
    detection: nx.DiGraph  # what the communities are detected on (the full graph, or its backbone)
    backbone: nx.DiGraph  # what the robustness analysis runs on
    citations: nx.DiGraph  # the full graph with citation counts and labels, for the label flows
    dead: frozenset[str]
    facts: dict[str, Any]

    @classmethod
    def build(
        cls,
        graph: nx.DiGraph,
        *,
        community_backbone_alpha: float = 0.0,
        robustness_alpha: float | None = 0.05,
        single_ties: str = SINGLE_TIES_DEFAULT,
    ) -> "Graphs":
        """From ``build_graph``'s graph: the detection graph is its disparity-filter backbone when
        ``community_backbone_alpha`` is set, the robustness one when ``robustness_alpha`` is in (0, 1) — neither
        when every tie weighs the same, as in an analysis. ``single_ties`` is the backbone's rule for a tie one
        of whose ends has no other (``--backbone-single-ties``)."""
        uniform = has_uniform_weights(graph)
        full = _light(graph)

        def filtered(alpha: float | None) -> nx.DiGraph:
            if alpha and 0 < alpha < 1 and not uniform:
                return _light(disparity_filter(graph, alpha=alpha, single_ties=single_ties))
            return full

        detection = filtered(community_backbone_alpha)
        backbone = filtered(robustness_alpha)
        dead = dead_leaf_ids(graph)
        facts = {
            "nodes": graph.number_of_nodes(),
            "ties": graph.number_of_edges(),
            "mutual_share": _mutual_share(full),
            "dead_leaves": len(dead),
            "uniform_weights": uniform,
            "detection_ties": detection.number_of_edges(),
            "backbone_ties": backbone.number_of_edges(),
        }
        return cls(full, detection, backbone, _citation_graph(graph), dead, facts)

    def named(self) -> dict[str, nx.DiGraph]:
        """The distinct graphs the random graphs are drawn from, by the name of what reads them."""
        named = {"full": self.full}
        if self.detection is not self.full:
            named["detection"] = self.detection
        if self.backbone is not self.full:
            named["backbone"] = self.backbone
        return named


GRAPH_LABELS: dict[str, str] = {
    "full": "Whole network",
    "detection": "Community backbone",
    "backbone": "Robustness backbone",
}


# ── Structure-free graphs ─────────────────────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Habits:
    """How a network's channels deal their weights: three figures, each ``None`` where it cannot be read.

    ``popularity``: the correlation, over the ties, of a tie's rank among its channel's weights with its
    target's rank by in-degree among that channel's targets. ``mutual``: the mean rank of a channel's mutual
    ties less that of its one-way ties, over the channels that have both. ``answer``: the correlation, over
    the mutual pairs, of the tie's rank among its channel's mutual ties with the rank of the tie that answers it.
    Ranks are within the channel, from 0 to 1.
    """

    popularity: float | None = None
    mutual: float | None = None
    answer: float | None = None

    def as_dict(self) -> dict[str, float | None]:
        return {key: (None if value is None else round(value, 4)) for key, value in asdict(self).items()}


@dataclass
class _Ties:
    """The ties of a graph between two different channels, as arrays over one tie order."""

    nodes: list[Any]
    source: np.ndarray
    target: np.ndarray
    weight: np.ndarray
    reverse: np.ndarray  # position of the tie that answers a mutual tie, −1 for a one-way tie
    loops: list[tuple[Any, Any, float]]

    @classmethod
    def of(cls, graph: nx.DiGraph) -> "_Ties":
        nodes = list(graph.nodes())
        index = {node: position for position, node in enumerate(nodes)}
        ties = [(index[u], index[v], float(w)) for u, v, w in graph.edges(data="weight", default=1.0) if u != v]
        loops = [(u, v, float(w)) for u, v, w in graph.edges(data="weight", default=1.0) if u == v]
        source = np.array([tie[0] for tie in ties], dtype=np.int64)
        target = np.array([tie[1] for tie in ties], dtype=np.int64)
        weight = np.array([tie[2] for tie in ties], dtype=float)
        position = {(int(a), int(b)): place for place, (a, b) in enumerate(zip(source, target, strict=True))}
        reverse = np.array(
            [position.get((int(b), int(a)), -1) for a, b in zip(source, target, strict=True)], dtype=np.int64
        )
        return cls(nodes, source, target, weight, reverse, loops)

    @classmethod
    def union(cls, parts: Sequence["_Ties"]) -> "_Ties":
        """Several graphs side by side as one, their channels kept apart: what is read off the union is read
        off all of them at once."""
        nodes: list[Any] = []
        sources, targets, weights, reverses = [], [], [], []
        ties = 0
        for part in parts:
            sources.append(part.source + len(nodes))
            targets.append(part.target + len(nodes))
            weights.append(part.weight)
            reverses.append(np.where(part.reverse >= 0, part.reverse + ties, -1))
            nodes.extend(part.nodes)
            ties += len(part.weight)
        return cls(
            nodes,
            np.concatenate(sources),
            np.concatenate(targets),
            np.concatenate(weights),
            np.concatenate(reverses),
            [],
        )

    def __post_init__(self) -> None:
        self.mutual = self.reverse >= 0
        in_degree = np.bincount(self.target, minlength=len(self.nodes)).astype(float)
        #: How cited each tie's target is among its channel's targets: its rank by in-degree, from 0 to 1.
        self.cited = _rank_within(in_degree[self.target], self.source)
        #: Ties of the channels that have both mutual and one-way ties.
        self.both = np.isin(self.source, np.intersect1d(self.source[self.mutual], self.source[~self.mutual]))
        #: One tie of every mutual pair.
        self.pairs = np.flatnonzero(self.mutual & (self.source < self.target))


def _rank_within(values: np.ndarray, groups: np.ndarray, members: np.ndarray | None = None) -> np.ndarray:
    """Each value's rank among the values of its group, from 0 to 1 — ``(rank − ½) / size``, equal values sharing
    their mean rank; NaN for a value alone in its group and outside ``members`` (a mask of the positions ranked)."""
    ranks = np.full(len(values), np.nan)
    positions = np.arange(len(values)) if members is None else np.flatnonzero(members)
    if not len(positions):
        return ranks
    positions = positions[np.lexsort((values[positions], groups[positions]))]
    group, value, count = groups[positions], values[positions], len(positions)
    place = np.arange(count)
    opens = np.r_[True, group[1:] != group[:-1]]  # first position of every group
    starts = np.flatnonzero(opens)
    size = np.repeat(np.diff(np.r_[starts, count]), np.diff(np.r_[starts, count]))
    within = place - np.repeat(starts, np.diff(np.r_[starts, count]))
    run_opens = opens | np.r_[True, value[1:] != value[:-1]]  # first position of every run of equal values
    run_starts = np.flatnonzero(run_opens)
    run_length = np.diff(np.r_[run_starts, count])
    mean_place = np.repeat(within[run_starts] + (run_length - 1) / 2, run_length)
    ranks[positions] = np.where(size > 1, (mean_place + 0.5) / size, np.nan)
    return ranks


def _correlation(first: np.ndarray, second: np.ndarray) -> float | None:
    keep = np.isfinite(first) & np.isfinite(second)
    if keep.sum() < 3 or np.ptp(first[keep]) == 0 or np.ptp(second[keep]) == 0:
        return None
    return float(np.corrcoef(first[keep], second[keep])[0, 1])


def _habits_of(ties: _Ties, weight: np.ndarray) -> Habits:
    rank = _rank_within(weight, ties.source)
    popularity = _correlation(rank, ties.cited)
    mutual: float | None = None
    keep = ties.both & np.isfinite(rank)
    if (keep & ties.mutual).any() and (keep & ~ties.mutual).any():
        mutual = float(rank[keep & ties.mutual].mean() - rank[keep & ~ties.mutual].mean())
    among_mutual = _rank_within(weight, ties.source, ties.mutual)
    answer = _correlation(among_mutual[ties.pairs], among_mutual[ties.reverse[ties.pairs]]) if len(ties.pairs) else None
    return Habits(popularity, mutual, answer)


def measure_habits(graph: nx.DiGraph) -> Habits:
    """The three habits of ``graph`` (:class:`Habits`); all ``None`` when every tie weighs the same."""
    ties = _Ties.of(graph)
    if not len(ties.weight) or np.ptp(ties.weight) == 0:
        return Habits()
    return _habits_of(ties, ties.weight)


def _scores(ties: _Ties, coefficients: Sequence[float], noise: np.ndarray, shared: np.ndarray) -> np.ndarray:
    """The score every tie is dealt its weight by: ``coefficients`` weigh how cited the target is (its rank by
    in-degree among the channel's targets, at unit variance), being returned, and ``shared``, a draw common to
    the two ties of a mutual pair — which a negative third coefficient sets against each other, for a network
    that answers a heavy tie with a light one; ``noise`` is the tie's own."""
    cited = np.where(np.isfinite(ties.cited), (ties.cited - 0.5) * math.sqrt(12.0), 0.0)
    popularity, mutual, answer = coefficients
    # One tie of a mutual pair takes the shared draw as it is; its answer takes it as it is too under a positive
    # part and reversed under a negative one. The habit then rises with the part all along its range: taken as
    # it is by both whatever the sign, c and −c gave the same habit and a search for a habit at or below zero
    # ran to the end of the range.
    answering = np.where(ties.source > ties.target, math.copysign(1.0, answer), 1.0)
    return (
        popularity * cited + mutual * ties.mutual + abs(answer) * answering * np.where(ties.mutual, shared, 0.0) + noise
    )


def _dealt(ties: _Ties, scores: np.ndarray) -> np.ndarray:
    """Every channel's weights, dealt again: its heaviest to its highest score."""
    weight = np.empty_like(ties.weight)
    weight[np.lexsort((scores, ties.source))] = ties.weight[np.lexsort((ties.weight, ties.source))]
    return weight


def _draws(ties: _Ties, rng: np.random.Generator) -> tuple[np.ndarray, np.ndarray]:
    """A tie's own noise and the draw the two ties of a mutual pair share."""
    noise = rng.standard_normal(len(ties.weight))
    shared = rng.standard_normal(len(ties.weight))
    answered = np.flatnonzero(ties.mutual & (ties.source > ties.target))
    shared[answered] = shared[ties.reverse[answered]]
    return noise, shared


def _rewired(base: nx.DiGraph, reciprocity: bool, rng: np.random.Generator) -> nx.DiGraph:
    """``base`` rewired well past the swap budget in use (:data:`KIND_SWAP_FACTOR`)."""
    per_tie = null_model.RECIPROCAL_SWAPS_PER_EDGE if reciprocity else null_model.SWAPS_PER_EDGE
    return rewire_profile_preserving(
        base, rng=rng, reciprocity=reciprocity, n_swaps=KIND_SWAP_FACTOR * per_tie * base.number_of_edges()
    )


def fit_habits(
    base: nx.DiGraph, target: Habits, rng: np.random.Generator, *, reciprocity: bool = True
) -> tuple[list[float], Habits]:
    """The three parts of the weights' rule under which rewired versions of ``base`` show ``target``'s habits,
    and the habits they then show. ``reciprocity`` is that of the rewiring: the rule is fitted on the wiring
    it will deal the weights of.

    Each part moves its own habit most, so they are searched one at a time by bisection, a few rounds over
    (:data:`HABIT_ROUNDS`), on rewirings whose random draws are held fixed — as many as hold
    :data:`HABIT_TIES` ties between them, read as one graph. A habit that cannot be read in the data leaves
    its part at zero.
    """
    drawn = math.ceil(HABIT_TIES / max(1, base.number_of_edges()))
    wirings = min(HABIT_MAX_WIRINGS, max(HABIT_WIRINGS, drawn))
    ties = _Ties.union([_Ties.of(_rewired(base, reciprocity, rng)) for _ in range(wirings)])
    noise, shared = _draws(ties, rng)
    names = ("popularity", "mutual", "answer")
    goals = [getattr(target, name) for name in names]

    def shown(coefficients: Sequence[float]) -> Habits:
        return _habits_of(ties, _dealt(ties, _scores(ties, coefficients, noise, shared)))

    coefficients = [0.0, 0.0, 0.0]
    for _ in range(HABIT_ROUNDS):
        for part, (name, goal) in enumerate(zip(names, goals, strict=True)):
            if goal is None:
                continue
            low, high = -HABIT_RANGE, HABIT_RANGE
            for _ in range(HABIT_STEPS):
                coefficients[part] = (low + high) / 2
                value = getattr(shown(coefficients), name)
                if value is None:
                    coefficients[part] = 0.0
                    break
                if value < goal:
                    low = coefficients[part]
                else:
                    high = coefficients[part]
    return [round(value, 4) for value in coefficients], shown(coefficients)


def missed_habits(target: Habits, shown: Habits) -> list[str]:
    """The habits the fitted graphs show more than :data:`HABIT_MISSED` away from the data's: a habit stronger
    than any rule of this kind gives (the search then ends at :data:`HABIT_RANGE`)."""
    pairs = zip(target.as_dict().items(), shown.as_dict().values(), strict=True)
    return [
        name
        for (name, goal), value in pairs
        if goal is not None and (value is None or abs(value - goal) > HABIT_MISSED)
    ]


@dataclass(frozen=True)
class Kind:
    """A kind of structure-free graph: what its wiring keeps, and how its weights are dealt."""

    key: str
    label: str
    reciprocity: bool
    habits: bool

    @property
    def baseline(self) -> str:
        """The whole-network baseline that keeps what the kind was built with."""
        return "reciprocal" if self.reciprocity else "configuration"


KINDS: tuple[Kind, ...] = (
    Kind("degrees", "Degrees kept, weights dealt at random", reciprocity=False, habits=False),
    Kind("degrees_habits", "Degrees kept, weights dealt as in the data", reciprocity=False, habits=True),
    Kind("reciprocity", "Mutual ties kept too, weights dealt at random", reciprocity=True, habits=False),
    Kind("reciprocity_habits", "Mutual ties kept too, weights dealt as in the data", reciprocity=True, habits=True),
)
KINDS_BY_KEY: dict[str, Kind] = {kind.key: kind for kind in KINDS}


def structure_free_graph(
    base: nx.DiGraph, kind: Kind, coefficients: Sequence[float] | None, rng: np.random.Generator
) -> nx.DiGraph:
    """A graph with ``base``'s degrees and each channel's own weights, and no groups (module docstring).

    The wiring is ``base`` rewired, with its mutual ties kept or not (``kind.reciprocity``); every channel's
    weights are then dealt again over its ties, at random or by ``coefficients`` (``kind.habits``,
    :func:`fit_habits`). Self-citations stay where they are, with their weight.
    """
    ties = _Ties.of(_rewired(base, kind.reciprocity, rng))
    noise, shared = _draws(ties, rng)
    weight = _dealt(ties, _scores(ties, (coefficients if kind.habits else None) or (0.0, 0.0, 0.0), noise, shared))
    graph = nx.DiGraph()
    graph.add_nodes_from(ties.nodes)
    graph.add_weighted_edges_from(
        (ties.nodes[a], ties.nodes[b], float(w))
        for a, b, w in zip(ties.source.tolist(), ties.target.tolist(), weight.tolist(), strict=True)
    )
    graph.add_weighted_edges_from(ties.loops)
    return graph


# ── Units of work ─────────────────────────────────────────────────────────────────────────────────────────

#: What every unit reads: set once per process (:func:`share`).
_SHARED: dict[str, Any] = {}
_CHECK_CODES: dict[str, int] = {key: code for code, key in enumerate(ALL_CHECKS)}


def share(shared: dict[str, Any]) -> None:
    """Give this process the graphs and settings the units read (the main process, and each worker at start),
    and the values of the parameters the calibration is run with: a worker is a fresh interpreter, which would
    otherwise check Pulpit's own."""
    _SHARED.clear()
    _SHARED.update(shared)
    if shared.get("values"):
        apply(shared["values"])


def _rng(check: str, *parts: int) -> np.random.Generator:
    """The random stream of one unit: its own whatever the order the units run in."""
    return np.random.default_rng([int(_SHARED["seed"]), _CHECK_CODES[check], *parts])


def _text_code(text: str) -> int:
    """A stable number for a name (Python's ``hash`` of a string changes from one process to the next)."""
    return sum((position + 1) * ord(character) for position, character in enumerate(text)) % 1_000_003


@contextmanager
def _weight_classes(classes: int) -> Iterator[None]:
    """Draw the reciprocity-keeping random graphs with ``classes`` weight classes inside the block."""
    previous = null_model.MUTUAL_WEIGHT_CLASSES
    null_model.MUTUAL_WEIGHT_CLASSES = classes
    try:
        yield
    finally:
        null_model.MUTUAL_WEIGHT_CLASSES = previous


def _wiring_statistics(
    graph: nx.DiGraph, dead: frozenset[str], *, reciprocity: bool, modularity: bool
) -> dict[str, float]:
    """The statistics a chain is read on: those the whole-network baselines test, less the ones the rewiring
    holds fixed, and the best modularity as the modularity test computes it."""
    flat = network_nulls._flatten(community_stats.tie_statistics(graph, dead, None))
    fixed = network_nulls.FIXED_BY_NULL["reciprocal" if reciprocity else "configuration"]
    values = {
        key: float(value)
        for key, value in flat.items()
        if key not in fixed and value is not None and np.isfinite(value)
    }
    if modularity:
        values["modularity"] = community.best_modularity(
            graph, directed=True, runs=community_stats.MODULARITY_NULL_RUNS
        )
    return values


def _unit_rewiring(name: str, reciprocity: bool, chain: int) -> dict[str, Any]:
    """One chain of swaps from the data, read at every budget of :data:`BUDGET_STEPS`."""
    base: nx.DiGraph = _SHARED["graphs"][name]
    dead: frozenset[str] = _SHARED["dead"]
    rng = _rng("rewiring", _text_code(name), int(reciprocity), chain)
    per_tie = null_model.RECIPROCAL_SWAPS_PER_EDGE if reciprocity else null_model.SWAPS_PER_EDGE
    ties = base.number_of_edges()
    read_modularity = reciprocity and name == _SHARED["modularity_graph"]
    current, done, steps = base, 0.0, []
    for step in BUDGET_STEPS:
        current = rewire_profile_preserving(
            current, rng=rng, reciprocity=reciprocity, n_swaps=max(1, round((step - done) * per_tie * ties))
        )
        done = step
        steps.append(_wiring_statistics(current, dead, reciprocity=reciprocity, modularity=read_modularity))
    return {"graph": name, "reciprocity": reciprocity, "steps": steps}


def _unit_fits(strategy: str) -> dict[str, Any]:
    """The pool of fits of one strategy, and what separate sets of N of them would report."""
    _label, _parameter, read_runs, read_seed = FIT_STRATEGIES[strategy]
    runs = read_runs()
    pool_size = int(_SHARED["effort"]["fit_pool"]) * runs
    if strategy in community.SEEDED_SBM_FITS and not community.graph_tool_installed():
        return {"strategy": strategy, "runs": runs, "pool": 0, "compared": 0, "rows": [], "unavailable": NO_GRAPH_TOOL}
    fits, tied = community.seeded_fits(
        _SHARED["graphs"][_SHARED["modularity_graph"]], strategy, range(read_seed(), read_seed() + pool_size)
    )
    quality = np.array([float(value) for value, _labels in fits])
    labels = (
        np.array([[fit[position] for position in tied] for _value, fit in fits]) if tied else np.zeros((pool_size, 0))
    )
    result: dict[str, Any] = {"strategy": strategy, "runs": runs, "pool": pool_size, "compared": len(tied), "rows": []}
    if len(tied) < 2:
        return result
    from sklearn.metrics import adjusted_rand_score

    best = int(np.argmax(quality))
    agreement = community._agreement(
        labels[best].tolist(), [row.tolist() for row in np.delete(labels, best, axis=0)], None
    )
    settled = np.flatnonzero(np.array(agreement.channel) >= community.SETTLED_STABILITY)
    reported = int(np.argmax(quality[:runs]))
    result.update(
        {
            "best": round(float(quality[best]), 6),
            "reported": round(float(quality[reported]), 6),
            "reported_is_best": bool(quality[reported] >= quality[best] - 1e-12),
            "settled": int(len(settled)),
            "settled_at": community.SETTLED_STABILITY,
        }
    )
    rng = _rng("fits", _text_code(strategy))
    for multiple in (0.25, 0.5, 1.0, 2.0, 4.0):
        size = round(multiple * runs)
        if size < 1 or 2 * size > pool_size:
            continue
        overall, on_settled, found = [], [], 0
        for _ in range(FIT_RESAMPLES):
            drawn = rng.permutation(pool_size)[: 2 * size]
            first = drawn[:size][int(np.argmax(quality[drawn[:size]]))]
            second = drawn[size:][int(np.argmax(quality[drawn[size:]]))]
            overall.append(float(adjusted_rand_score(labels[first], labels[second])))
            if len(settled) >= 2:
                on_settled.append(float(adjusted_rand_score(labels[first][settled], labels[second][settled])))
            found += int(quality[first] >= quality[best] - 1e-12)
        result["rows"].append(
            {
                "fits": size,
                "multiple": multiple,
                "ari": round(float(np.mean(overall)), 4),
                "ari_settled": round(float(np.mean(on_settled)), 4) if on_settled else None,
                "found_best": round(found / FIT_RESAMPLES, 4),
            }
        )
    return result


def _kind_graph(check: str, base_name: str, kind_key: str, index: int) -> tuple[nx.DiGraph, np.random.Generator]:
    """The ``index``-th structure-free graph of a kind — one graph whatever is then run on it — and the stream
    the unit goes on with."""
    kind = KINDS_BY_KEY[kind_key]
    graph = structure_free_graph(
        _SHARED["graphs"][base_name],
        kind,
        _SHARED["coefficients"].get(f"{base_name}/{kind.baseline}"),
        np.random.default_rng([int(_SHARED["seed"]), 1_000 + _text_code(base_name), _text_code(kind_key), index]),
    )
    return graph, _rng(check, _text_code(kind_key), index)


def _unit_modularity(kind_key: str, index: int, optimiser: str, classes: int) -> dict[str, Any]:
    """The modularity test, as an analysis runs it, on one structure-free graph."""
    graph, rng = _kind_graph("modularity", _SHARED["modularity_graph"], kind_key, index)
    _label, directed, engine = MODULARITY_OPTIMISERS[optimiser]
    with _weight_classes(classes):
        tested, null = community_stats._null_modularities(
            graph,
            directed=directed,
            optimiser=engine,
            samples=int(_SHARED["effort"]["nulls"]),
            seed=int(rng.integers(0, 2**31)),
        )
    result: dict[str, Any] = {"kind": kind_key, "optimiser": optimiser, "classes": classes, "z": None, "p": None}
    if tested is not None and null:
        z, mean, _sd = z_score(tested, null)
        result.update(
            {
                "z": float(z) if np.isfinite(z) else None,
                "p": upper_p(tested, null),
                "excess": float(tested - mean),
            }
        )
    return result


def _unit_baselines(kind_key: str, index: int) -> dict[str, Any]:
    """The whole-network statistics of one structure-free graph against the baseline of its kind."""
    graph, rng = _kind_graph("baselines", "full", kind_key, index)
    baseline = KINDS_BY_KEY[kind_key].baseline
    tested = network_nulls.network_significance(
        graph,
        _SHARED["dead"],
        statistics=community_stats.tie_statistics,
        centralization=community_stats._centralization,
        selected_groups=None,
        centrality_keys=list(BASELINE_CENTRALITIES),
        samples=int(_SHARED["effort"]["nulls"]),
        seed=int(rng.integers(0, 2**31)),
        baselines=(baseline,),
    )
    statistics = {
        key: {"z": cell.get("z"), "p": cell.get("p")}
        for key, cells in tested.items()
        for cell in [cells.get(baseline) or {}]
        if not cell.get("fixed")
    }
    return {"kind": kind_key, "baseline": baseline, "statistics": statistics}


def _unit_robustness(kind_key: str, index: int) -> dict[str, Any]:
    """The ranked attacks on one structure-free backbone, against its own random graphs."""
    graph, rng = _kind_graph("robustness", "backbone" if "backbone" in _SHARED["graphs"] else "full", kind_key, index)
    settings = _SHARED["robustness"]
    arguments = {"n_random_runs": 1, "reach_sample": int(settings["reach_sample"]), "rng": rng}
    observed = strategy_r_indices(graph, settings["strategies"], **arguments)
    drawn: dict[str, dict[str, list[float]]] = {
        strategy: {metric: [] for metric in metrics} for strategy, metrics in observed.items()
    }
    for _ in range(int(settings["nulls"])):
        random_graph = rewire_profile_preserving(graph, rng=rng, reciprocity=settings["null_model"] == "reciprocal")
        for strategy, metrics in strategy_r_indices(random_graph, settings["strategies"], **arguments).items():
            for metric, value in metrics.items():
                drawn[strategy][metric].append(value)
    cells: dict[str, dict[str, dict[str, float | None]]] = {}
    for strategy, metrics in observed.items():
        cells[strategy] = {}
        for metric, value in metrics.items():
            z, _mean, _sd = z_score(value, drawn[strategy][metric])
            cells[strategy][metric] = {
                "z": float(z) if np.isfinite(z) else None,
                "p": float(empirical_p(value, drawn[strategy][metric])),
            }
    return {"kind": kind_key, "cells": cells}


def _flagged(matrix: list[list[float | None]] | None) -> bool | None:
    """Whether a matrix of q-values holds one below 0.05; ``None`` when no flow of it was tested."""
    values = [value for row in matrix or [] for value in row if value is not None and np.isfinite(value)]
    return (min(values) < 0.05) if values else None


def _unit_flows(case: str, group_id: int | None, index: int) -> dict[str, Any]:
    """The label flows of one graph without label structure: ties by the degrees alone (``case`` =
    ``"degrees"``, every label group), or every tie keeping its status under one group (``"keeps"``)."""
    cited: nx.DiGraph = _SHARED["graphs"]["citations"]
    rng = _rng("flows", _text_code(case), group_id or 0, index)
    groups = None
    if case == "keeps":
        groups = {
            node: attrs["data"]["group_partitions"][group_id][0]
            for node, attrs in cited.nodes(data=True)
            if group_id in attrs["data"]["group_partitions"] and node not in _SHARED["dead"]
        }
    per_tie = null_model.RECIPROCAL_SWAPS_PER_EDGE
    rewired = rewire_profile_preserving(
        cited, rng=rng, groups=groups, n_swaps=KIND_SWAP_FACTOR * per_tie * cited.number_of_edges()
    )
    for _u, _v, data in rewired.edges(data=True):
        data["weight_forwards"] = data["weight"]
    effort = _SHARED["effort"]
    payload = label_mixing.compute_label_mixing(
        rewired,
        permutations=effort["flow_permutations"] or label_mixing.LABEL_PERMUTATIONS,
        reference_graphs=effort["flow_reference_graphs"] or label_mixing.FLOW_REFERENCE_GRAPHS,
        seed=int(rng.integers(0, 2**31)),
        only_group=group_id,
    )
    groups_read = []
    for group in payload["groups"]:
        inside = group.get("ties_inside_p")
        groups_read.append(
            {
                "group_id": group["group_id"],
                "group": group["group"],
                "labels": len(group["labels"]),
                "first": _flagged(group["flows"]["q"]),
                "leaving": _flagged(group["flows"]["q_leaving"]),
                "inside": None if inside is None else bool(inside < 0.05),
            }
        )
    return {"case": case, "groups": groups_read}


def _unit_counts(scope: str, channel_ids: tuple[int, ...]) -> dict[str, Any]:
    """The counts of some channels' posts at each age (:func:`stats.settling.read`)."""
    return settling.read(scope, channel_ids, *_SHARED["dates"], int(series.SETTLED_AFTER_DAYS))


_UNITS: dict[str, Callable[..., dict[str, Any]]] = {
    "rewiring": _unit_rewiring,
    "fits": _unit_fits,
    "modularity": _unit_modularity,
    "baselines": _unit_baselines,
    "robustness": _unit_robustness,
    "flows": _unit_flows,
    "counts": _unit_counts,
}


def run_unit(unit: tuple[Any, ...]) -> dict[str, Any]:
    """Run one unit of work: ``(check, *arguments)``."""
    return _UNITS[unit[0]](*unit[1:])


# ── Reading the units ─────────────────────────────────────────────────────────────────────────────────────


def _mean_z(values: Sequence[float | None]) -> dict[str, Any]:
    """Mean, spread and standard error of the z-scores read, and the share of them beyond 2."""
    read = np.array([value for value in values if value is not None and np.isfinite(value)], dtype=float)
    if not len(read):
        return {"graphs": 0, "mean_z": None, "sd_z": None, "se": None, "beyond_2": None}
    spread = float(read.std(ddof=1)) if len(read) > 1 else None
    return {
        "graphs": int(len(read)),
        "mean_z": round(float(read.mean()), 3),
        "sd_z": None if spread is None else round(spread, 3),
        "se": None if spread is None else round(spread / math.sqrt(len(read)), 3),
        "beyond_2": round(float((np.abs(read) > 2).mean()), 4),
    }


def _share(flags: Sequence[bool | None]) -> dict[str, Any]:
    """How many of the graphs read were flagged, with the 95% Wilson interval of the share."""
    read = [flag for flag in flags if flag is not None]
    if not read:
        return {"graphs": 0, "flagged": 0, "share": None, "low": None, "high": None}
    flagged, total = sum(read), len(read)
    interval = sp_stats.binomtest(flagged, total).proportion_ci(confidence_level=0.95, method="wilson")
    return {
        "graphs": total,
        "flagged": int(flagged),
        "share": round(flagged / total, 4),
        "low": round(float(interval.low), 4),
        "high": round(float(interval.high), 4),
    }


def _too_many(flagged: int, total: int, ceiling: float = FLAGGED_CEILING) -> bool:
    """Whether ``flagged`` of ``total`` is significantly more than ``ceiling``."""
    return total > 0 and sp_stats.binomtest(flagged, total, ceiling, alternative="greater").pvalue < 0.05


def _flagged_verdict(share: dict[str, Any]) -> str:
    """How a test reads by the share of graphs it flags alone (:data:`FLAGGED_RULED_OUT`)."""
    if not share["graphs"]:
        return "unclear"
    if _too_many(share["flagged"], share["graphs"]):
        return "liberal"
    return "calibrated" if share["share"] <= FLAGGED_CEILING and share["high"] <= FLAGGED_RULED_OUT else "unclear"


def test_verdict(summary: dict[str, Any], flagged: dict[str, Any] | None = None) -> str:
    """How a test reads on graphs without structure: ``calibrated``, ``liberal`` (reads structure that is not
    there), ``cautious`` (reads low: a test read on one side, the modularity test, misses some and what it
    flags stands; one read on both sides, the baselines and the robustness z, flags on the low side what is not
    there) or ``unclear``.

    ``summary`` is :func:`_mean_z`'s, ``flagged`` :func:`_share`'s for the test's own p below 0.05. The test is
    off when its mean z lies beyond :data:`Z_TOLERANCE` by more than two of its standard errors, or when it
    flags too many graphs (:data:`FLAGGED_CEILING`); calibrated when the mean is within the tolerance and two
    standard errors rule out a mean beyond :data:`Z_RULED_OUT`; unclear in between, where more graphs would tell.
    """
    mean, error = summary.get("mean_z"), summary.get("se")
    if mean is None or error is None:
        return "unclear"
    if mean - 2 * error > Z_TOLERANCE or (flagged and _too_many(flagged["flagged"], flagged["graphs"])):
        return "liberal"
    if mean + 2 * error < -Z_TOLERANCE:
        return "cautious"
    if abs(mean) > Z_TOLERANCE or abs(mean) + 2 * error > Z_RULED_OUT:
        return "unclear"
    return "calibrated"


_WORST: tuple[str, ...] = ("liberal", "cautious", "unclear", "calibrated")


def _worst(verdicts: Sequence[str]) -> str:
    return next((verdict for verdict in _WORST if verdict in verdicts), "unclear")


def _read_rewiring(results: list[dict[str, Any]], named: dict[str, nx.DiGraph]) -> dict[str, Any]:
    rows: list[dict[str, Any]] = []
    for name in named:
        for reciprocity in (False, True):
            chains = [r["steps"] for r in results if r["graph"] == name and r["reciprocity"] == reciprocity]
            if len(chains) < 2:
                continue
            per_tie = null_model.RECIPROCAL_SWAPS_PER_EDGE if reciprocity else null_model.SWAPS_PER_EDGE
            keys = sorted(set.intersection(*(set(step) for chain in chains for step in chain)))
            values = np.array([[[step[key] for key in keys] for step in chain] for chain in chains])
            reference = values[:, -1, :]
            spread = reference.std(axis=0, ddof=1)
            # Bonferroni over the statistics and the budgets read (two-sided).
            comparisons = max(1, len(keys) * (len(BUDGET_STEPS) - 1))
            critical = float(sp_stats.norm.isf(SETTLED_ALPHA / (2 * comparisons)))
            steps = []
            for place, multiple in enumerate(BUDGET_STEPS[:-1]):
                at = values[:, place, :]
                # A statistic the reference graphs all agree on has no spread to measure a deviation in.
                with np.errstate(invalid="ignore", divide="ignore"):
                    deviation = (at.mean(axis=0) - reference.mean(axis=0)) / spread
                    error = np.sqrt((at.var(axis=0, ddof=1) + reference.var(axis=0, ddof=1)) / len(chains)) / spread
                read = np.isfinite(deviation) & np.isfinite(error)
                apart = np.where(read, np.maximum(SETTLED_TOLERANCE, critical * error), np.nan)
                moving = read & (np.abs(deviation) > apart)
                worst = int(np.nanargmax(np.where(read, np.abs(deviation), np.nan))) if read.any() else None
                steps.append(
                    {
                        "multiple": multiple,
                        "attempts": round(multiple * per_tie, 2),
                        "worst": None if worst is None else round(float(deviation[worst]), 3),
                        "worst_statistic": None if worst is None else keys[worst],
                        "resolution": round(float(np.nanmax(apart)), 3) if read.any() else None,
                        "moving": [keys[position] for position in np.flatnonzero(moving)],
                    }
                )
            settled = None
            for place in range(len(steps) - 1, -1, -1):
                if steps[place]["moving"]:
                    break
                settled = steps[place]["multiple"]
            enough = len(chains) >= SETTLED_MIN_CHAINS
            rows.append(
                {
                    "graph": name,
                    "graph_label": GRAPH_LABELS[name],
                    "ties": named[name].number_of_edges(),
                    "reciprocity": reciprocity,
                    "parameter": "reciprocal_swaps" if reciprocity else "swaps",
                    "value": per_tie,
                    "chains": len(chains),
                    "statistics": keys,
                    "steps": steps,
                    "enough_chains": enough,
                    "settled_multiple": settled if enough else None,
                    "settled_attempts": round(settled * per_tie, 2) if enough and settled is not None else None,
                }
            )
    return {"rows": rows, "reference_multiple": BUDGET_STEPS[-1]}


def _read_fits(results: list[dict[str, Any]]) -> dict[str, Any]:
    rows = []
    for result in results:
        label, parameter, _runs, _seed = FIT_STRATEGIES[result["strategy"]]
        rows.append({**result, "label": label, "parameter": parameter, **_fits_verdict(result)})
    return {"rows": rows, "resamples": FIT_RESAMPLES, "reproducible_at": REPRODUCIBLE_ARI, "gain": FITS_GAIN}


def _fits_verdict(result: dict[str, Any]) -> dict[str, Any]:
    """Whether the fits an analysis runs are enough for one strategy: ``holds`` when two separate sets report
    the same partition over the settled channels (or over all, where none can be told settled); ``raise`` to
    the smallest number tested that does; ``limit`` when doubling the fits gains nothing."""
    if result.get("unavailable"):
        return {"verdict": "skipped", "suggested": None}
    by_size = {row["multiple"]: row for row in result.get("rows", [])}
    at = by_size.get(1.0)
    if at is None:
        return {"verdict": "unclear", "suggested": None}

    def agreement(row: dict[str, Any]) -> float:
        return row["ari_settled"] if row["ari_settled"] is not None else row["ari"]

    if agreement(at) >= REPRODUCIBLE_ARI:
        return {"verdict": "holds", "suggested": None}
    for multiple in sorted(by_size):
        if multiple > 1.0 and agreement(by_size[multiple]) >= REPRODUCIBLE_ARI:
            return {"verdict": "raise", "suggested": by_size[multiple]["fits"]}
    largest = by_size[max(by_size)]
    if max(by_size) > 1.0 and largest["ari"] - at["ari"] < FITS_GAIN and agreement(largest) - agreement(at) < FITS_GAIN:
        return {"verdict": "limit", "suggested": None}
    return {"verdict": "raise", "suggested": None}


def _read_modularity(results: list[dict[str, Any]], kinds: list[Kind], current: int) -> dict[str, Any]:
    rows = []
    for optimiser in dict.fromkeys(r["optimiser"] for r in results):
        for classes in sorted({r["classes"] for r in results}):
            for kind in [*kinds, None]:
                read = [
                    r
                    for r in results
                    if r["optimiser"] == optimiser
                    and r["classes"] == classes
                    and (kind is None or r["kind"] == kind.key)
                ]
                summary = _mean_z([r["z"] for r in read])
                flagged = _share([None if r["p"] is None else r["p"] < 0.05 for r in read])
                rows.append(
                    {
                        "optimiser": optimiser,
                        "optimiser_label": MODULARITY_OPTIMISERS[optimiser][0],
                        "classes": classes,
                        "current": classes == current,
                        "kind": kind.key if kind else None,
                        "kind_label": kind.label if kind else "All kinds",
                        **summary,
                        "flagged": flagged,
                        "verdict": test_verdict(summary, flagged),
                    }
                )
    return {"rows": rows}


def _read_baselines(results: list[dict[str, Any]]) -> dict[str, Any]:
    rows = []
    for baseline in ("configuration", "reciprocal"):
        read = [r for r in results if r["baseline"] == baseline]
        for key in dict.fromkeys(key for r in read for key in r["statistics"]):
            cells = [r["statistics"][key] for r in read if key in r["statistics"]]
            summary = _mean_z([cell["z"] for cell in cells])
            if not summary["graphs"]:
                continue  # a statistic every random graph agrees on (a network in one piece) has no z
            flagged = _share([None if cell["p"] is None else cell["p"] < 0.05 for cell in cells])
            rows.append(
                {
                    "baseline": baseline,
                    "statistic": key,
                    "weighted": key.startswith("centralization."),
                    **summary,
                    "flagged": flagged,
                    "verdict": test_verdict(summary, flagged),
                }
            )
    return {"rows": rows}


def _read_robustness(results: list[dict[str, Any]], settings: dict[str, Any]) -> dict[str, Any]:
    """One row per attack over the graphs the null can account for, judged; and, against the configuration
    null, one over the graphs that also keep the mutual ties, not judged. To a null that redraws the mutual
    ties they are structure: those rows say how far the network's mutual ties alone move each attack."""
    reciprocal = settings["null_model"] == "reciprocal"
    rows = []
    for judged in (True, False):
        read = [r for r in results if (reciprocal or not KINDS_BY_KEY[r["kind"]].reciprocity) == judged]
        for strategy in dict.fromkeys(strategy for r in read for strategy in r["cells"]):
            metrics = {}
            for metric in dict.fromkeys(metric for r in read for metric in r["cells"].get(strategy, {})):
                cells = [r["cells"][strategy][metric] for r in read if metric in r["cells"].get(strategy, {})]
                summary = _mean_z([cell["z"] for cell in cells])
                metrics[metric] = {**summary, "verdict": test_verdict(summary) if judged else None}
            rows.append(
                {
                    "attack": strategy,
                    "judged": judged,
                    "graphs": len(read),
                    "metrics": metrics,
                    "verdict": _worst([cell["verdict"] for cell in metrics.values()]) if judged else None,
                }
            )
    return {"rows": rows, "null_model": settings["null_model"], "nulls": settings["nulls"]}


def _read_flows(results: list[dict[str, Any]]) -> dict[str, Any]:
    rows = []
    for case, readings in (("degrees", ("first", "leaving", "inside")), ("keeps", ("leaving",))):
        read = [group for r in results if r["case"] == case for group in r["groups"]]
        for group_id in dict.fromkeys(group["group_id"] for group in read):
            of_group = [group for group in read if group["group_id"] == group_id]
            for reading in readings:
                share = _share([group[reading] for group in of_group])
                if not share["graphs"]:
                    continue
                rows.append(
                    {
                        "case": case,
                        "group_id": group_id,
                        "group": of_group[0]["group"],
                        "labels": of_group[0]["labels"],
                        "reading": reading,
                        **share,
                        "verdict": _flagged_verdict(share),
                    }
                )
    return {"rows": rows}


# ── The calibration ───────────────────────────────────────────────────────────────────────────────────────

#: What a run says when one of its worker processes is gone before its work was done.
WORKER_LOST = (
    "A worker process ended before its work was done: the system stopped it, most often for want of memory, "
    "or it was killed. Run the calibration again, with fewer worker processes if memory was short."
)


class WorkerLost(RuntimeError):
    """A worker process of the calibration ended before its work was done (:data:`WORKER_LOST`)."""


@contextmanager
def _workers(
    shared: dict[str, Any], jobs: int
) -> Iterator[Callable[[list[tuple[Any, ...]], Callable[[int, int], None]], list]]:
    """A function running a list of units and returning their results in the units' order: in this process,
    or over ``jobs`` workers (fresh interpreters: ``network.calibration_worker``)."""
    if jobs <= 1:
        share(shared)

        def run_here(units: list[tuple[Any, ...]], tick: Callable[[int, int], None]) -> list:
            results = []
            for unit in units:
                results.append(run_unit(unit))
                tick(len(results), len(units))
            return results

        yield run_here
        return

    from concurrent.futures import as_completed
    from concurrent.futures.process import BrokenProcessPool

    from network import calibration_worker, workers

    pool = workers.process_pool(jobs, calibration_worker.start, (shared, os.getpid()))

    def run_spread(units: list[tuple[Any, ...]], tick: Callable[[int, int], None]) -> list:
        results: list[Any] = [None] * len(units)
        try:
            handed_out = [pool.submit(calibration_worker.run, numbered) for numbered in enumerate(units)]
            for done, unit in enumerate(as_completed(handed_out), 1):
                number, result = unit.result()
                results[number] = result
                tick(done, len(units))
        except BrokenProcessPool as error:
            # A worker is gone and its unit with it. The pool says so; a pool that started another worker
            # in its place would leave the run waiting for that unit for ever.
            raise WorkerLost(WORKER_LOST) from error
        return results

    try:
        yield run_spread
    except BaseException:  # a unit that failed, a worker lost, the run stopped (SIGTERM, Ctrl-C)
        workers.stop(pool, at_once=True)
        raise
    workers.stop(pool)


def _units_of(check: str, graphs: Graphs, kinds: list[Kind], effort: Effort, settings: dict[str, Any]) -> list[tuple]:
    if check == "rewiring":
        return [
            ("rewiring", name, reciprocity, chain)
            for name in graphs.named()
            for reciprocity in (False, True)
            for chain in range(effort.chains)
        ]
    if check == "fits":
        # The block models are read on request only: a fit of theirs takes seconds where a Leiden one takes
        # milliseconds, and an analysis without them has nothing to learn from it.
        return [
            ("fits", strategy)
            for strategy in FIT_STRATEGIES
            if settings["block_models"] or strategy not in community.SEEDED_SBM_FITS
        ]
    if check == "modularity":
        return [
            ("modularity", kind.key, index, optimiser, classes)
            for optimiser in settings["optimisers"]
            for classes in settings["weight_classes"]
            for kind in kinds
            for index in range(effort.graphs)
        ]
    if check == "baselines":
        return [("baselines", kind.key, index) for kind in kinds for index in range(effort.graphs)]
    if check == "robustness":
        return [("robustness", kind.key, index) for kind in kinds for index in range(effort.robustness_graphs)]
    if check == "flows":
        units: list[tuple] = [("flows", "degrees", None, index) for index in range(effort.flow_graphs)]
        units.extend(
            ("flows", "keeps", group_id, index)
            for group_id in settings["label_groups"]
            for index in range(effort.flow_graphs)
        )
        return units
    if check == "counts":
        return [("counts", scope, channel_ids) for scope, channel_ids in settings["posts"].parts()]
    raise ValueError(check)


def posts_of(graph: nx.DiGraph, start: Any = None, end: Any = None) -> settling.Posts:
    """The posts the ``counts`` check reads for an analysis: those of its observed channels between its dates, as
    its Activity page counts them, and those of every channel collected."""
    return settling.Posts.of(observed_channel_ids(graph), start, end)


def _label_groups(cited: nx.DiGraph, dead: frozenset[str]) -> list[int]:
    """The label groups with at least two labels among the observed channels, by id."""
    held: dict[int, set[Any]] = {}
    for node, attrs in cited.nodes(data=True):
        if node in dead:
            continue
        for group_id, resolved in attrs["data"]["group_partitions"].items():
            held.setdefault(group_id, set()).add(resolved[0])
    return sorted(group_id for group_id, labels in held.items() if len(labels) >= 2)


def calibrate(
    graphs: Graphs,
    *,
    checks: Sequence[str] | None = None,
    effort: str = DEFAULT_EFFORT,
    seed: int = 42,
    jobs: int = 1,
    optimisers: Sequence[str] = DEFAULT_OPTIMISERS,
    weight_classes: Sequence[int] | None = None,
    block_models: bool = False,
    robustness_null_model: str = "configuration",
    robustness_nulls: int = 20,
    robustness_sample: int = 500,
    robustness_attacks: Sequence[str] = ROBUSTNESS_ATTACKS,
    posts: settling.Posts | None = None,
    progress: Callable[[str], None] | None = None,
    checkpoint: Callable[[dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    """Run ``checks`` on ``graphs`` and return the calibration's payload (JSON-serialisable).

    ``weight_classes`` are the numbers of weight classes the modularity check tries (the one in use always);
    ``optimisers`` the modularity optimisers it tests (:data:`MODULARITY_OPTIMISERS`); with ``block_models``
    the fits check also reads the stochastic block models (``sbm_fits``; slow). The ``robustness_*``
    arguments are the analysis' run options of the same names. ``posts`` are those the counts check reads
    (:func:`posts_of`; without them it is skipped). ``progress`` receives lines for the log,
    ``checkpoint`` the payload after every check, so that a calibration that is stopped keeps what it finished.
    """
    level = EFFORTS[effort]
    selected = parse_checks(checks)
    say = progress or (lambda _line: None)
    current_classes = int(null_model.MUTUAL_WEIGHT_CLASSES)
    classes = sorted({current_classes, *(int(value) for value in weight_classes or [])})
    for name in optimisers:
        if name not in MODULARITY_OPTIMISERS:
            raise ValueError(f"unknown optimiser {name!r}. Available: {', '.join(MODULARITY_OPTIMISERS)}.")
    attacks = [parse_strategy(token) for token in robustness_attacks]
    started = time.time()
    named = graphs.named()
    payload: dict[str, Any] = {
        "version": PAYLOAD_VERSION,
        "effort": {**asdict(level)},
        "seed": seed,
        "jobs": jobs,
        "requested": selected,
        "values": in_use(),
        "graph": dict(graphs.facts),
        "habits": {},
        "checks": {},
        "skipped": {},
        "parameters": [],
        "tests": [],
    }

    # What cannot be checked on this network.
    label_groups = _label_groups(graphs.citations, graphs.dead)
    testable = graphs.full.number_of_nodes() >= 3 and sum(1 for u, v in graphs.full.edges() if u != v) >= 2
    for key in list(selected):
        reason = None
        if key == "counts":
            if posts is None or not posts.parts():
                reason = "There are no posts to read."
        elif not testable:
            reason = "The network has fewer than three channels or two ties."
        elif key == "flows" and not label_groups:
            reason = "No partition label group has two labels among the channels of the network."
        if reason:
            payload["skipped"][key] = reason
            selected.remove(key)
            say(f"Skipping {CHECKS_BY_KEY[key].title.lower()}: {reason}")

    # The weights' rule of the structure-free graphs, per graph they are built from.
    built_from = {
        "modularity": "detection" if "detection" in named else "full",
        "baselines": "full",
        "robustness": "backbone" if "backbone" in named else "full",
    }
    needed = [name for name in named if name in {built_from[key] for key in selected if key in built_from}]
    rng = np.random.default_rng([seed, 999])
    coefficients: dict[str, list[float]] = {}
    kinds = list(KINDS)
    if needed:
        for name in needed:
            graph = named[name]
            target = measure_habits(graph)
            entry: dict[str, Any] = {"label": GRAPH_LABELS[name], "data": target.as_dict(), "graphs": {}}
            payload["habits"][name] = entry
            if target == Habits():
                continue
            # One rule per wiring: the same parts show other habits where few ties are mutual.
            for baseline, reciprocity in (("configuration", False), ("reciprocal", True)):
                fitted, shown = fit_habits(graph, target, rng, reciprocity=reciprocity)
                coefficients[f"{name}/{baseline}"] = fitted
                entry["graphs"][baseline] = {
                    "shown": shown.as_dict(),
                    "coefficients": fitted,
                    "missed": missed_habits(target, shown),
                }
            shown = entry["graphs"]["reciprocal"]["shown"]
            say(
                f"Weights of the structure-free graphs ({GRAPH_LABELS[name].lower()}): "
                + ", ".join(
                    f"{habit} {_fmt(shown[habit])} (data {_fmt(target.as_dict()[habit])})"
                    for habit in ("popularity", "mutual", "answer")
                )
            )
            missed = sorted({habit for fit in entry["graphs"].values() for habit in fit["missed"]})
            if missed:
                say(
                    f"  The graphs could not be given the data's {' and '.join(missed)} habit "
                    f"({GRAPH_LABELS[name].lower()}): the kinds dealt as in the data differ from it there."
                )
        if graphs.facts["uniform_weights"]:
            kinds = [kind for kind in KINDS if not kind.habits]

    settings = {
        "optimisers": list(optimisers),
        "block_models": bool(block_models),
        "weight_classes": classes,
        "label_groups": label_groups,
        "robustness": {
            "strategies": attacks,
            "null_model": robustness_null_model,
            "nulls": robustness_nulls,
            "reach_sample": robustness_sample,
        },
    }
    payload["settings"] = {**settings, "kinds": [asdict(kind) for kind in kinds]}
    shared = {
        "graphs": {**named, "citations": graphs.citations},
        "dead": graphs.dead,
        "seed": seed,
        "values": in_use(),
        "effort": asdict(level),
        "coefficients": coefficients,
        "modularity_graph": "detection" if "detection" in named else "full",
        "robustness": settings["robustness"],
        # Two dates and no Posts: a worker reads this before Django is set up, and that class imports the models.
        "dates": (posts.start, posts.end) if posts is not None else (None, None),
    }
    settings["posts"] = posts  # for the units only: the channels' ids have no place in what is kept

    with _workers(shared, jobs) as run:
        for key in selected:
            check = CHECKS_BY_KEY[key]
            units = _units_of(key, graphs, kinds, level, settings)
            say(f"{check.title}: {len(units)} unit{'s' if len(units) != 1 else ''} of work …")
            began = time.time()
            last = [began]

            def tick(done: int, total: int, title: str = check.title, last: list[float] = last) -> None:
                if done == total or time.time() - last[0] >= 20:
                    last[0] = time.time()
                    say(f"  {title}: {done}/{total}")

            results = run(units, tick)
            if key == "rewiring":
                read = _read_rewiring(results, named)
            elif key == "fits":
                read = _read_fits(results)
            elif key == "modularity":
                read = _read_modularity(results, kinds, current_classes)
            elif key == "baselines":
                read = _read_baselines(results)
            elif key == "robustness":
                read = _read_robustness(results, settings["robustness"])
            elif key == "counts":
                read = settling.summarise(results, int(series.SETTLED_AFTER_DAYS))
            else:
                read = _read_flows(results)
            read["seconds"] = round(time.time() - began, 1)
            payload["checks"][key] = read
            payload["parameters"], payload["tests"] = _conclusions(payload)
            payload["seconds"] = round(time.time() - started, 1)
            if checkpoint is not None:
                checkpoint(payload)
    payload["parameters"], payload["tests"] = _conclusions(payload)
    payload["seconds"] = round(time.time() - started, 1)
    return payload


# ── A timeline ────────────────────────────────────────────────────────────────────────────────────────────


def timeline_label(step: str | None, window: int | None) -> str:
    """A timeline's two options in words, as the forms name them."""
    if not step or step == "none":
        return "no timeline"
    return f"timeline by {step}" + (f", windows of {window} months" if window else "")


def too_small(graphs: Graphs | None) -> str | None:
    """Why a period's network is not checked, or ``None`` when it is."""
    if graphs is None:
        return "No tie between channels in this period."
    tied = sum(1 for node in graphs.full if graphs.full.degree(node) > 0)
    if tied < PERIOD_MIN_CHANNELS or graphs.full.number_of_edges() < PERIOD_MIN_TIES:
        return (
            f"Too small to check: {tied} channels with a tie and {graphs.full.number_of_edges()} ties "
            f"(at least {PERIOD_MIN_CHANNELS} and {PERIOD_MIN_TIES} are needed)."
        )
    return None


_PARAMETER_ORDER: tuple[str, ...] = ("raise", "limit", "holds", "unclear", "skipped")


#: How a suggestion begins when nothing tested was enough: only a value that is not enough is known.
MORE_THAN = "more than "
#: How one begins when a value is enough on some networks and others name none.
AT_LEAST = "at least "


def _not_enough(suggestion: Any) -> int | None:
    """The value a ``"more than N"`` suggestion says is not enough; ``None`` for anything else."""
    if isinstance(suggestion, str) and suggestion.startswith(MORE_THAN):
        number = suggestion[len(MORE_THAN) :].strip()
        return int(number) if number.isdigit() else None
    return None


def _suggested_together(suggestions: Sequence[Any], *, more_is_safer: bool = True) -> int | str | None:
    """What the networks on which a value is too low suggest, taken together.

    Each of them names a value that is enough there (a number), says only that more than a value is needed
    (``"more than N"``: nothing tested was enough), or names nothing. When every one names a number, the
    largest is enough on all of them. Otherwise no value is known to be, and the answer must not read as one:
    it is put in words — ``"more than N"`` when the largest value known is one that is not enough, ``"at least
    N"`` when it is one that is enough somewhere — which :func:`proposed_values` does not take for a value.
    Where a larger value is not a safer one (``more_is_safer`` false: the weight classes) nothing is suggested
    then; and when every network names a number there, the largest is only the value to try next — enough on
    the network that named it, not known to be on the others — which checking the saved calibration settles.
    """
    if not suggestions:
        return None
    numbers = [value for value in suggestions if isinstance(value, int) and not isinstance(value, bool)]
    if len(numbers) == len(suggestions):
        return max(numbers)
    if not more_is_safer:
        return None
    enough = max(numbers, default=None)
    not_enough = max((bound for bound in map(_not_enough, suggestions) if bound is not None), default=None)
    if not_enough is not None and (enough is None or not_enough >= enough):
        return f"{MORE_THAN}{not_enough}"
    if enough is not None:
        return f"{AT_LEAST}{enough}"
    return next((value for value in suggestions if isinstance(value, str)), None)


def combine_parameters(whole: list[dict[str, Any]], periods: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """What every parameter needs across the networks of a timeline: the whole range's and each checked period's.

    A value is too low when it is too low on any of them, and the value suggested is the largest any of them
    suggests — a number only when each of them names one (:func:`_suggested_together`); failing that it holds
    when it holds somewhere and nowhere fails. Each row keeps the whole range's wording, says where the periods
    differ, and lists every network's verdict under ``networks``.
    """
    checked = [period for period in periods if period.get("parameters")]
    if not checked:
        return whole
    combined = []
    for row in whole:
        known = PARAMETERS_BY_KEY.get(row["key"])
        if known is not None and not CHECKS_BY_KEY[known.check].per_network:
            combined.append(row)  # read once, on the whole range
            continue
        read = [(WHOLE_RANGE, row)]
        for period in checked:
            read.extend((period["label"], other) for other in period["parameters"] if other["key"] == row["key"])
        verdicts = [other["verdict"] for _label, other in read]
        if set(verdicts) == {"skipped"}:
            combined.append(row)  # its check was not run on any network
            continue
        verdict = next(name for name in _PARAMETER_ORDER if name in verdicts)
        suggested = _suggested_together(
            [other.get("suggested") for _label, other in read if other["verdict"] == "raise"],
            more_is_safer=known is None or known.more_is_safer,
        )
        parts = []
        for name, wording in (
            ("raise", "too low in"),
            ("limit", "no value settles it in"),
            ("unclear", "cannot tell in"),
        ):
            where = [
                label + (f" (suggests {other['suggested']})" if name == "raise" and other.get("suggested") else "")
                for label, other in read[1:]
                if other["verdict"] == name
            ]
            if where:
                parts.append(f"{wording} {', '.join(where)}")
        holding = sum(1 for _label, other in read[1:] if other["verdict"] == "holds")
        of_periods = f"Across the {len(checked)} period{'s' if len(checked) != 1 else ''} checked: holds in {holding}"
        combined.append(
            {
                **row,
                "verdict": verdict,
                "suggested": suggested,
                "detail": f"{WHOLE_RANGE}: {row['detail']} {of_periods}{'; ' if parts else ''}{'; '.join(parts)}.",
                "networks": [
                    {"label": label, "verdict": other["verdict"], "suggested": other.get("suggested")}
                    for label, other in read
                ],
            }
        )
    return combined


def calibrate_timeline(
    whole: Graphs,
    periods: Sequence[tuple[str, str, Graphs | None]],
    *,
    step: str,
    window: int | None = None,
    checks: str | Sequence[str] | None = None,
    posts: settling.Posts | None = None,
    progress: Callable[[str], None] | None = None,
    checkpoint: Callable[[dict[str, Any]], None] | None = None,
    **settings: Any,
) -> dict[str, Any]:
    """Run the checks on the whole range and on every period's network, as an analysis with that timeline
    computes on them, and return one payload.

    ``periods`` are ``(key, label, graphs)``, ``graphs`` ``None`` for a period without a tie. The payload is the
    whole range's (:func:`calibrate`) with three additions: ``timeline`` (``step``, ``window``), ``periods`` (one
    entry per period: its key and label, then either its own payload or ``skipped_reason``) and
    ``range_parameters`` (the whole range's own conclusions); ``parameters`` becomes what the parameters need
    across all the networks (:func:`combine_parameters`). A check that does not read the network
    (:attr:`Check.per_network`) is run on the whole range only. ``settings`` are :func:`calibrate`'s; ``checkpoint``
    receives the payload after every check of every network.
    """
    say = progress or (lambda _line: None)
    started = time.time()
    done: list[dict[str, Any]] = []
    selected = parse_checks(checks)
    by_period = [key for key in selected if CHECKS_BY_KEY[key].per_network]

    def together(range_payload: dict[str, Any], current: dict[str, Any] | None = None) -> dict[str, Any]:
        entries = [*done, *([current] if current else [])]
        return {
            **range_payload,
            "timeline": {"step": step, "window": window},
            "periods": entries,
            "range_parameters": range_payload.get("parameters", []),
            "parameters": combine_parameters(range_payload.get("parameters", []), entries),
            "seconds": round(time.time() - started, 1),
        }

    def keep(payload: dict[str, Any]) -> None:
        if checkpoint is not None:
            checkpoint(payload)

    say(f"{WHOLE_RANGE}: {whole.facts['nodes']} channels, {whole.facts['ties']} ties")
    range_payload = calibrate(
        whole,
        checks=selected,
        posts=posts,
        progress=say,
        checkpoint=lambda partial: keep(together(partial)),
        **settings,
    )
    for key, label, graphs in periods:
        entry: dict[str, Any] = {"key": key, "label": label, "graph": dict(graphs.facts) if graphs else None}
        reason = too_small(graphs) if by_period else "Nothing to check by period: the posts are read once."
        if reason:
            say(f"\n{label}: {reason}")
            done.append({**entry, "skipped_reason": reason})
            keep(together(range_payload))
            continue
        say(f"\n{label}: {graphs.facts['nodes']} channels, {graphs.facts['ties']} ties")
        result = calibrate(
            graphs,
            checks=by_period,
            progress=lambda line, label=label: say(f"[{label}] {line}"),
            checkpoint=lambda partial, entry=entry: keep(together(range_payload, {**partial, **entry})),
            **settings,
        )
        done.append({**result, **entry})
        keep(together(range_payload))
    return together(range_payload)


def timeline_table(payload: dict[str, Any]) -> dict[str, Any] | None:
    """One row per network of a timeline — the whole range, then each period — with what the checks found there
    for every parameter; ``None`` without a timeline."""
    if not payload.get("periods"):
        return None
    listed = [parameter for parameter in PARAMETERS if CHECKS_BY_KEY[parameter.check].per_network]
    headers = ["Network", "Channels", "Ties", *(parameter.short for parameter in listed), "Note"]
    rows, verdicts = [], []

    def add(label: str, graph: dict[str, Any] | None, parameters: list[dict[str, Any]] | None, note: str = "") -> None:
        keys = {parameter.key for parameter in listed}
        by_key = {row["key"]: row for row in parameters or [] if row["key"] in keys}
        cells = []
        for parameter in listed:
            row = by_key.get(parameter.key)
            if row is None:
                cells.append(None)
            else:
                suggested = f" → {row['suggested']}" if row.get("suggested") else ""
                cells.append(VERDICT_LABELS[row["verdict"]] + suggested)
        rows.append([label, graph["nodes"] if graph else None, graph["ties"] if graph else None, *cells, note or None])
        read = [row["verdict"] for row in by_key.values()]
        verdicts.append(next((name for name in _PARAMETER_ORDER if name in read), None) if parameters else None)

    add(WHOLE_RANGE, payload.get("graph"), payload.get("range_parameters") or payload.get("parameters"))
    for period in payload["periods"]:
        note = period.get("skipped_reason") or ("" if period.get("parameters") else "Still running.")
        add(period["label"], period.get("graph"), period.get("parameters"), note)
    return {
        "key": "timeline",
        "title": "Network by network",
        "note": f"What each parameter needs on the whole range and on every period ({timeline_label(**payload['timeline'])}). "
        "An analysis with this timeline reads one set of values on all of them: a value is too low when it is too "
        "low on any of them, and the value suggested is the largest any of them suggests.",
        "headers": headers,
        "rows": [[None if cell is None else str(cell) for cell in row] for row in rows],
        "verdicts": verdicts,
    }


# ── Conclusions ───────────────────────────────────────────────────────────────────────────────────────────


def _fmt(value: float | None, digits: int = 2) -> str:
    return "–" if value is None else f"{value:+.{digits}f}"


def _swaps_conclusion(parameter: Parameter, rows: list[dict[str, Any]]) -> dict[str, Any]:
    rows = [row for row in rows if row["parameter"] == parameter.key]
    if not rows:
        return {"verdict": "skipped", "suggested": None, "detail": "Not checked."}
    value = parameter.read()
    if not all(row["enough_chains"] for row in rows):
        return {
            "verdict": "unclear",
            "suggested": None,
            "detail": f"Too few chains to tell ({min(row['chains'] for row in rows)}; "
            f"at least {SETTLED_MIN_CHAINS} are needed).",
        }
    unsettled = [row for row in rows if row["settled_multiple"] is None]
    needed = max((row["settled_multiple"] or 0.0) for row in rows)
    resolution = max((step["resolution"] or 0.0) for row in rows for step in row["steps"])
    if unsettled:
        where = ", ".join(row["graph_label"].lower() for row in unsettled)
        return {
            "verdict": "raise",
            "suggested": f"{MORE_THAN}{round(2 * value)}",
            "detail": f"The random graphs are still moving at twice the value ({where}): the reference at four "
            "times may not have settled either.",
        }
    if needed > 1.0:
        return {
            "verdict": "raise",
            "suggested": round(needed * value),
            "detail": f"The random graphs settle at {round(needed * value)} attempts per tie, not at {value}.",
        }
    chains = min(row["chains"] for row in rows)
    return {
        "verdict": "holds",
        "suggested": None,
        "detail": f"The random graphs have settled at {value} attempts per tie: no statistic moves beyond what "
        f"{chains} chains can tell apart ({resolution:g} of its standard deviations at most).",
    }


def _fits_conclusion(parameter: Parameter, rows: list[dict[str, Any]]) -> dict[str, Any]:
    rows = [row for row in rows if row["parameter"] == parameter.key]
    if not rows:
        return {"verdict": "skipped", "suggested": None, "detail": "Not checked."}
    if all(row.get("unavailable") for row in rows):
        return {"verdict": "skipped", "suggested": None, "detail": f"Not checked: {rows[0]['unavailable']}."}
    rows = [row for row in rows if not row.get("unavailable")]
    order = ("raise", "limit", "unclear", "holds")
    # Several strategies share the parameter. One for which no number of fits tested is enough has none to
    # suggest, and then the parameter has none either: the number that is enough for another strategy is not
    # enough for this one. What is known is the largest number tested, which is not enough.
    without = [row for row in rows if row["verdict"] == "raise" and row["suggested"] is None]
    worst = without[0] if without else min(rows, key=lambda row: order.index(row["verdict"]))
    at = next((r for r in worst.get("rows", []) if r["multiple"] == 1.0), None)
    agreement = None if at is None else (at["ari_settled"] if at["ari_settled"] is not None else at["ari"])
    suggested: int | str | None
    if without:
        tested = max((r["fits"] for row in without for r in row.get("rows", [])), default=None)
        suggested = None if tested is None else f"{MORE_THAN}{tested}"
        more = f"; so do sets of {tested} fits" if tested else "; so do larger sets"
        more += ", though more fits still help."
    else:
        suggested = max((row["suggested"] or 0) for row in rows) or None
        more = f"; {suggested} fits agree."
    read = "" if agreement is None else f" ({worst['label']}: agreement {agreement:.3f})"
    details = {
        "holds": f"Two separate sets of {parameter.read()} fits report the same partition where the fits settle{read}.",
        "raise": f"Two separate sets of {parameter.read()} fits report different partitions{read}{more}",
        "limit": f"Two separate sets of fits report different partitions{read}, and more fits do not help: the "
        "network has several partitions of nearly the same quality. Read the settled channels.",
        "unclear": "Too few channels with a tie to compare the fits.",
    }
    return {
        "verdict": worst["verdict"],
        "suggested": suggested if worst["verdict"] == "raise" else None,
        "detail": details[worst["verdict"]],
    }


def _classes_conclusion(parameter: Parameter, rows: list[dict[str, Any]]) -> dict[str, Any]:
    """The weight classes are judged on the graphs that carry the habit they keep: mutual ties kept, weights
    dealt as in the data (all kinds where the weights are uniform)."""
    kind = "reciprocity_habits" if any(row["kind"] == "reciprocity_habits" for row in rows) else None
    judged = [row for row in rows if row["kind"] == kind]
    current = [row for row in judged if row["current"]]
    if not current:
        return {"verdict": "skipped", "suggested": None, "detail": "Not checked."}
    worst = min(current, key=lambda row: _WORST.index(row["verdict"]))
    verdict = {"calibrated": "holds", "liberal": "raise", "cautious": "raise"}.get(worst["verdict"], "unclear")
    read = f"mean z {_fmt(worst['mean_z'])} on {worst['graphs']} graphs ({worst['optimiser_label']})"
    suggested = None
    others = [row for row in judged if not row["current"] and row["verdict"] == "calibrated"]
    if verdict == "raise" and others:
        suggested = min(others, key=lambda row: abs(row["mean_z"]))["classes"]
    details = {
        "holds": f"On graphs without groups that answer a heavy tie with a heavy one as this network does, the "
        f"modularity test reads nothing: {read}.",
        "raise": f"On graphs without groups that answer a heavy tie with a heavy one as this network does, the "
        f"modularity test reads {'structure that is not there' if worst['verdict'] == 'liberal' else 'low'}: {read}."
        + (f" With {suggested} classes it reads nothing." if suggested else " Try other numbers (--weight-classes)."),
        "unclear": f"Too few graphs to tell: {read}.",
    }
    return {"verdict": verdict, "suggested": suggested, "detail": details[verdict]}


def _flows_conclusion(rows: list[dict[str, Any]], reference_graphs: int) -> dict[str, Any]:
    """The reference graphs are enough when no reading of any label group flags too many graphs, and all the
    readings together flag no more than the ceiling: one reading alone, on a few graphs, is flagged twice by
    chance too often to be asked for more."""
    if not rows:
        return {"verdict": "skipped", "suggested": None, "detail": "Not checked."}
    off = [row for row in rows if row["verdict"] == "liberal"]
    in_use = label_mixing.FLOW_REFERENCE_GRAPHS
    # A lower effort reads fewer reference graphs than an analysis uses: the verdict is about that number.
    at = f"with {reference_graphs} reference graphs" + (
        f" (an analysis uses {in_use})" if reference_graphs != in_use else ""
    )
    if off:
        worst = max(off, key=lambda row: row["share"])
        return {
            "verdict": "raise",
            "suggested": None,
            "detail": f"Flows are flagged where none should be, {at}: in {worst['flagged']} of {worst['graphs']} "
            f"graphs under {worst['group']} ({worst['labels']} labels).",
        }
    together = _share(
        [True] * sum(row["flagged"] for row in rows) + [False] * sum(row["graphs"] - row["flagged"] for row in rows)
    )
    read = f"{together['flagged']} of the {together['graphs']} readings of a graph flag a flow"
    taken_together = _flagged_verdict(together)
    if taken_together == "liberal":  # no reading is off alone, all of them together are
        return {
            "verdict": "raise",
            "suggested": None,
            "detail": f"Flows are flagged where none should be, {at}: {read}, more than chance gives.",
        }
    if taken_together != "calibrated":
        return {"verdict": "unclear", "suggested": None, "detail": f"Too few graphs to tell, {at}: {read}."}
    return {
        "verdict": "holds",
        "suggested": None,
        "detail": f"Where the labels explain nothing no more flows are flagged than chance gives, {at}: {read}.",
    }


def _at_age(step: dict[str, Any], figures: Sequence[str] = settling.FIGURES, *, interval: bool = False) -> str:
    """What posts have at an age, in words: ``95% of the views, 91% of the shares``."""
    parts = []
    for figure in figures:
        read = step["figures"][figure]
        if read["low"] is not None:
            between = f" ({read['low']:.0%}–{read['high']:.0%})" if interval else ""
            parts.append(f"{read['share']:.0%}{between} of the {figure}")
    return ", ".join(parts[:-1]) + (" and " if len(parts) > 1 else "") + parts[-1] if parts else ""


def _counts_conclusion(read: dict[str, Any]) -> dict[str, Any]:
    """Whether the age at which counts are taken for settled is late enough, on the reading judged."""
    value, row = read["value"], read["rows"][read["judged"]]
    at = next(step for step in row["steps"] if step["current"])
    channels = at["figures"]["views"]["channels"]
    # A post read twice is set against its own last reading, however late.
    late = f"at {read['late_from']} " + ("days or later" if row["way"] == "twice" else f"to {read['late_to']} days")
    source = f"{settling.SCOPES[row['scope']]}, {settling.WAYS[row['way']]}"
    ages = f"Read at {at['from']} to {at['to']} days"
    nine = f"{read['settled_at']:.0%}"
    if at["figures"]["views"]["low"] is None:
        return {
            "verdict": "unclear",
            "suggested": None,
            "detail": f"Too few channels to tell ({channels}): a channel needs posts read at {at['from']} to "
            f"{at['to']} days and others, or the same ones, read {late}. Crawls and refreshes at other ages add them.",
        }
    if at["verdict"] == "unclear":
        return {
            "verdict": "unclear",
            "suggested": None,
            "detail": f"{ages} posts have {_at_age(at, interval=True)} they have {late}. {nine} is asked for, and "
            f"{channels} channels do not tell on which side of it they are ({source}).",
        }
    if at["verdict"] == "holds":
        # Only where each post is compared with itself: by posts of different ages a real corpus seemed settled at
        # 30 days, when its posts read twice had 88% of their views.
        earliest = settling.enough_from(row["steps"], value) if row["way"] == "twice" else None
        sooner = f" {earliest} days would do here." if earliest is not None and earliest < value else ""
        return {
            "verdict": "holds",
            "suggested": None,
            "detail": f"{ages} posts have {_at_age(at)} they have {late} ({channels} channels: {source}).{sooner}",
        }
    short = [figure for figure, found in at["figures"].items() if found["verdict"] == "raise"]
    later = [step for step in row["steps"] if step["from"] > value]
    enough = next((step["from"] for step in later if step["verdict"] == "holds"), None)
    not_enough = max([value, *(step["from"] for step in later if step["verdict"] == "raise")])
    return {
        "verdict": "raise",
        "suggested": enough if enough is not None and enough > not_enough else f"{MORE_THAN}{not_enough}",
        "detail": f"{ages} posts have only {_at_age(at, short)} they have {late}, where {nine} is asked for "
        f"({channels} channels: {source}).",
    }


def _conclusions(payload: dict[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """What the checks run so far say of each parameter, and of each test."""
    checks = payload["checks"]
    parameters = []
    for parameter in PARAMETERS:
        read = checks.get(parameter.check)
        if read is None:
            reason = payload["skipped"].get(parameter.check)
            conclusion = {"verdict": "skipped", "suggested": None, "detail": reason or "Not checked in this run."}
        elif parameter.check == "rewiring":
            conclusion = _swaps_conclusion(parameter, read["rows"])
        elif parameter.check == "fits":
            conclusion = _fits_conclusion(parameter, read["rows"])
        elif parameter.check == "modularity":
            conclusion = _classes_conclusion(parameter, read["rows"])
        elif parameter.check == "counts":
            conclusion = _counts_conclusion(read)
        else:
            reference = payload["effort"]["flow_reference_graphs"] or label_mixing.FLOW_REFERENCE_GRAPHS
            conclusion = _flows_conclusion(read["rows"], reference)
        parameters.append({"key": parameter.key, "name": parameter.name, "value": parameter.read(), **conclusion})

    tests = []
    if "modularity" in checks:
        for row in checks["modularity"]["rows"]:
            if row["kind"] is None and row["current"]:
                tests.append(
                    {
                        "check": "modularity",
                        "test": f"Modularity test, {row['optimiser_label']}",
                        "verdict": row["verdict"],
                        "detail": f"mean z {_fmt(row['mean_z'])} over {row['graphs']} graphs without groups, "
                        f"{row['flagged']['flagged']} flagged at p < 0.05",
                    }
                )
    if "baselines" in checks:
        for baseline in ("configuration", "reciprocal"):
            rows = [row for row in checks["baselines"]["rows"] if row["baseline"] == baseline]
            if rows:
                off = [row for row in rows if row["verdict"] in ("liberal", "cautious")]
                means = [row["mean_z"] for row in rows if row["mean_z"] is not None]
                detail = f"mean z between {_fmt(min(means))} and {_fmt(max(means))} over {len(rows)} statistics"
                if off:
                    detail += "; off: " + ", ".join(f"{row['statistic']} ({_fmt(row['mean_z'])})" for row in off)
                tests.append(
                    {
                        "check": "baselines",
                        "test": f"Whole-network statistics, {baseline} baseline",
                        "verdict": _worst([row["verdict"] for row in rows]),
                        "detail": detail,
                    }
                )
    if "robustness" in checks:
        for row in checks["robustness"]["rows"]:
            if not row["judged"]:
                continue
            means = [cell["mean_z"] for cell in row["metrics"].values() if cell["mean_z"] is not None]
            tests.append(
                {
                    "check": "robustness",
                    "test": f"Robustness, {row['attack'].replace('_', ' ')} attack",
                    "verdict": row["verdict"],
                    "detail": f"mean z between {_fmt(min(means))} and {_fmt(max(means))} over the damage metrics"
                    if means
                    else "no z could be read",
                }
            )
    if "flows" in checks:
        for row in checks["flows"]["rows"]:
            tests.append(
                {
                    "check": "flows",
                    "test": f"Label flows, {row['group']}: {FLOW_READINGS[row['reading']]}",
                    "verdict": row["verdict"],
                    "detail": f"{row['flagged']} of {row['graphs']} graphs flagged ({FLOW_CASES[row['case']]})",
                }
            )
    return parameters, tests


# ── The report in words ───────────────────────────────────────────────────────────────────────────────────


def tables(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """Each check's table, as the command prints it and the page draws it: ``{key, title, note, headers, rows,
    verdicts}``, the cells as text (``None`` for none) and one verdict per row (``None`` where a row has none)."""
    checks = payload["checks"]
    listed: list[dict[str, Any]] = []

    def add(
        key: str, title: str, headers: Sequence[str], rows: list[tuple], verdicts: list[str | None], note: str = ""
    ) -> None:
        listed.append(
            {
                "key": key,
                "title": title,
                "note": note,
                "headers": list(headers),
                "rows": [[None if cell is None else str(cell) for cell in row] for row in rows],
                "verdicts": verdicts,
            }
        )

    if "rewiring" in checks:
        rows, verdicts = [], []
        for row in checks["rewiring"]["rows"]:
            for step in row["steps"]:
                rows.append(
                    (
                        row["graph_label"],
                        "kept" if row["reciprocity"] else "not kept",
                        f"{step['attempts']:g}" + (" *" if step["multiple"] == 1.0 else ""),
                        _fmt(step["worst"]),
                        step["worst_statistic"],
                        step["resolution"],
                        ", ".join(step["moving"]) or "settled",
                    )
                )
                verdicts.append(("raise" if step["moving"] else "holds") if row["enough_chains"] else "unclear")
        add(
            "rewiring",
            "Random graphs settle",
            ("Graph", "Reciprocity", "Attempts per tie", "Furthest", "Statistic", "Told apart from", "Still moving"),
            rows,
            verdicts,
            "Furthest: the statistic of the random graphs that lies furthest from its value at four times the "
            "attempts in use, in its standard deviations. Told apart from: the smallest deviation this many "
            "chains can tell from none. * the value in use.",
        )
    if "fits" in checks:
        rows, verdicts = [], []
        for row in checks["fits"]["rows"]:
            for at in row.get("rows", []):
                rows.append(
                    (
                        row["label"],
                        f"{at['fits']}" + (" *" if at["multiple"] == 1.0 else ""),
                        f"{at['ari']:.3f}",
                        None if at["ari_settled"] is None else f"{at['ari_settled']:.3f}",
                        f"{at['found_best']:.0%}",
                    )
                )
                verdicts.append(row["verdict"] if at["multiple"] == 1.0 else None)
        add(
            "fits",
            "Partitions are reproducible",
            ("Strategy", "Fits", "All channels", "Settled channels", "Found the best fit known"),
            rows,
            verdicts,
            "Agreement (Adjusted Rand Index) between the partitions two separate sets of fits would report. "
            "* the number in use.",
        )
    if "modularity" in checks:
        add(
            "modularity",
            "Modularity test",
            ("Optimiser", "Classes", "Graphs without groups", "n", "Mean z", "± se", "p < 0.05", "Reading"),
            [
                (
                    row["optimiser_label"],
                    f"{row['classes']}" + (" *" if row["current"] else ""),
                    row["kind_label"],
                    row["graphs"],
                    _fmt(row["mean_z"]),
                    row["se"],
                    f"{row['flagged']['flagged']}/{row['flagged']['graphs']}",
                    VERDICT_LABELS[row["verdict"]],
                )
                for row in checks["modularity"]["rows"]
            ],
            [row["verdict"] for row in checks["modularity"]["rows"]],
            "A calibrated test reads a mean z near 0 and flags about one graph in twenty. * the number of weight "
            "classes in use.",
        )
    if "baselines" in checks:
        add(
            "baselines",
            "Whole-network baselines",
            ("Baseline", "Statistic", "n", "Mean z", "± se", "|z| > 2", "Reading"),
            [
                (
                    row["baseline"],
                    row["statistic"],
                    row["graphs"],
                    _fmt(row["mean_z"]),
                    row["se"],
                    None if row["beyond_2"] is None else f"{row['beyond_2']:.0%}",
                    VERDICT_LABELS[row["verdict"]],
                )
                for row in checks["baselines"]["rows"]
            ],
            [row["verdict"] for row in checks["baselines"]["rows"]],
            "On graphs without structure, each against the baseline that keeps what it was built with.",
        )
    if "robustness" in checks:
        metrics = list(dict.fromkeys(metric for row in checks["robustness"]["rows"] for metric in row["metrics"]))
        add(
            "robustness",
            f"Robustness null ({checks['robustness']['null_model']})",
            ("Attack", "Graphs", "n", *(metric.upper() for metric in metrics), "Reading"),
            [
                (
                    row["attack"],
                    "without structure" if row["judged"] else "with the mutual ties only",
                    row["graphs"],
                    *(_fmt(row["metrics"].get(metric, {}).get("mean_z")) for metric in metrics),
                    VERDICT_LABELS[row["verdict"]] if row["judged"] else "the mutual ties' doing",
                )
                for row in checks["robustness"]["rows"]
            ],
            [row["verdict"] for row in checks["robustness"]["rows"]],
            "Mean z of the R-index per attack and damage metric, on backbones without structure."
            + (
                " The configuration null redraws the mutual ties, so to it they are structure: the rows with the "
                "mutual ties only say how far this network's mutual ties alone move each attack. A z of that size "
                "in an analysis is no evidence of more; the reciprocal null keeps them."
                if any(not row["judged"] for row in checks["robustness"]["rows"])
                else ""
            ),
        )
    if "flows" in checks:
        add(
            "flows",
            "Label flows",
            ("Case", "Label group", "Labels", "Reading", "Flagged", "Share", "95% interval", "Verdict"),
            [
                (
                    FLOW_CASES[row["case"]],
                    row["group"],
                    row["labels"],
                    FLOW_READINGS[row["reading"]],
                    f"{row['flagged']}/{row['graphs']}",
                    f"{row['share']:.0%}",
                    f"{row['low']:.0%}–{row['high']:.0%}",
                    VERDICT_LABELS[row["verdict"]],
                )
                for row in checks["flows"]["rows"]
            ],
            [row["verdict"] for row in checks["flows"]["rows"]],
            "Graphs with at least one flow flagged (q < 0.05) where none should be. The target is 5%.",
        )
    if "counts" in checks:
        read = checks["counts"]
        # The reading judged at every age, then the others at the value in use.
        order = [read["judged"], *(place for place in range(len(read["rows"])) if place != read["judged"])]
        rows, verdicts = [], []
        for place in order:
            row = read["rows"][place]
            for step in row["steps"]:
                if place != read["judged"] and not step["current"]:
                    continue
                cells = []
                for figure in settling.FIGURES:
                    found = step["figures"][figure]
                    between = "" if found["low"] is None else f" ({found['low']:.0%}–{found['high']:.0%})"
                    cells.append(None if found["share"] is None else f"{found['share']:.0%}{between}")
                rows.append(
                    (
                        settling.SCOPES[row["scope"]].capitalize(),
                        settling.WAYS[row["way"]],
                        f"{step['from']}–{step['to']} days" + (" *" if step["current"] else ""),
                        step["figures"]["views"]["channels"],
                        *cells,
                    )
                )
                verdicts.append(step["verdict"] if step["figures"]["views"]["channels"] else None)
        add(
            "counts",
            "Counts have settled",
            ("Posts of", "Reading", "Age when read", "Channels", "Views", "Shares", "Reactions"),
            rows,
            verdicts,
            f"What the median channel's posts have when read at each age, of what they have at {read['late_from']} to "
            f"{read['late_to']} days (or later, for the posts read twice), with the 95% interval. Settled: "
            f"{read['settled_at']:.0%} or more, with less than {read['ruled_out']:.0%} ruled out. The first reading is "
            f"the one judged: the first with enough channels at the value in use ({settling.ENOUGH_CHANNELS['twice']} "
            f"for posts read twice, {settling.ENOUGH_CHANNELS['ages']} for posts of different ages), or the nearest to "
            "it; the others are given at that value. * the value in use.",
        )
    return listed


def _text_table(headers: Sequence[str], rows: Sequence[Sequence[Any]]) -> list[str]:
    cells = [
        [str(header) for header in headers],
        *[["–" if cell is None else str(cell) for cell in row] for row in rows],
    ]
    widths = [max(len(row[column]) for row in cells) for column in range(len(headers))]
    lines = [
        "  " + "  ".join(cell.ljust(width) for cell, width in zip(row, widths, strict=True)).rstrip() for row in cells
    ]
    lines.insert(1, "  " + "  ".join("-" * width for width in widths))
    return lines


def network_line(payload: dict[str, Any]) -> str:
    """The network a calibration read, in a line."""
    graph = payload["graph"]
    return (
        f"{graph['nodes']} channels, {graph['ties']} ties"
        + (f", {graph['mutual_share']:.0%} of them mutual" if graph.get("mutual_share") is not None else "")
        + (f", {graph['dead_leaves']} dead leaves" if graph.get("dead_leaves") else "")
    )


def report(payload: dict[str, Any]) -> list[str]:
    """The calibration as lines of text: the parameters, the tests, then each check's table."""
    lines = [
        f"Network: {network_line(payload)}",
        f"Effort: {payload['effort']['label'].lower()}. Seed {payload['seed']}.",
        "",
        "PARAMETERS",
        *_text_table(
            ("Parameter", "Value", "On this network", "Suggested", "Why"),
            [
                (row["name"], row["value"], VERDICT_LABELS[row["verdict"]], row["suggested"], row["detail"])
                for row in payload["parameters"]
            ],
        ),
    ]
    networks = timeline_table(payload)
    if networks:
        lines += ["", "NETWORK BY NETWORK", *_text_table(networks["headers"], networks["rows"])]
    if payload["tests"]:
        lines += [
            "",
            "TESTS ON GRAPHS WITHOUT STRUCTURE" + (f" — {WHOLE_RANGE.upper()}" if networks else ""),
            *_text_table(
                ("Test", "Reading", "Figures"),
                [(row["test"], VERDICT_LABELS[row["verdict"]], row["detail"]) for row in payload["tests"]],
            ),
        ]
    for table in tables(payload):
        title = table["title"].upper() + (f" — {WHOLE_RANGE.upper()}" if networks else "")
        lines += ["", title, *_text_table(table["headers"], table["rows"])]
        if table["note"]:
            lines.append(f"  {table['note']}")
    for key, reason in payload["skipped"].items():
        lines += ["", f"{CHECKS_BY_KEY[key].title} was not checked: {reason}"]
    return lines
