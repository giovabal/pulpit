import datetime
import logging
from collections import defaultdict
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any

from django.db.models import Count, F, Q, QuerySet

from network.community import (
    COMMUNITY_STABILITY_KEY,
    MODULARITY_RESOLUTION,
    UNDIRECTED_BASIS_STRATEGIES,
    best_louvain_modularity,
    best_modularity,
    canonical_strategy_key,
    labelgroup_display_labels,
    merges_isolated,
    sets_single_channels_apart,
)
from network.label_mixing import compute_label_mixing
from network.measures._registry import BEHAVIOURAL_MEASURE_KEYS, CENTRALITY_MEASURE_KEYS, canonical_measure_key
from network.near_copies import forward_header_q
from network.network_nulls import NULL_LABELS, network_significance
from network.parameters import FixedParameter
from network.robustness.null_model import rewire_profile_preserving, upper_p, z_score
from network.utils import (
    CommunityTableData,
    GraphData,
    channel_cutoff_q,
    dead_leaf_ids,
    has_tie,
    make_date_q,
    to_undirected_sum,
    without_self_loops,
)
from webapp.models import LabelGroup, Message

import networkx as nx
import numpy as np
from scipy import sparse
from scipy.stats import rankdata

logger = logging.getLogger(__name__)

# Minimum community size for which avg_path_length / diameter are computed.
# Tiny communities (singletons, pairs) are trivially O(1) but incur WCC setup overhead;
# skipping them avoids calling weakly_connected_components on many 1–2 node subgraphs.
_PATH_LENGTH_MIN_NODES = 3

# Strategies dropped from the partition-comparison matrices: connectivity/shell decompositions
# that are not community detections (the consensus balloon plot also excludes them, plus the
# label-group partitions and the derived CONSENSUS partition — whereas these matrices keep the
# label groups *and* CONSENSUS: detection-vs-manual-labels and consensus-vs-inputs are exactly
# the comparisons they exist for).
_COMPARISON_EXCLUDED_STRATEGIES: frozenset[str] = frozenset({"kcore"})

# Pairwise partition-comparison indices rendered as strategy×strategy matrices on the network page
# (and as labelled blocks in the XLSX). Tuple order is the display order. Each entry is
# ``(key, abbreviation, full name, is_distance)``; ``is_distance`` flags Variation of Information,
# the one index where *lower* means more similar (0 = identical). Mirrored by
# ``PARTITION_COMPARISON_METRICS`` in webapp_engine/map/js/network_table.js.
PARTITION_COMPARISON_METRICS: tuple[tuple[str, str, str, bool], ...] = (
    ("ari", "ARI", "Adjusted Rand Index", False),
    ("ami", "AMI", "Adjusted Mutual Information", False),
    ("nmi", "NMI", "Normalised Mutual Information", False),
    ("vi", "VI", "Variation of Information", True),
)

#: Logarithm base Variation of Information is reported in: 2 = bits, with the intuitive upper bound log2(N).
VI_LOG_BASE = 2.0
# Natural-log → bits conversion (mutual information and entropies are computed in nats).
_LOG2 = float(np.log(VI_LOG_BASE))
#: Normalisation of AMI and NMI — the arithmetic mean of the two partitions' entropies (scikit-learn's own
#: default, passed explicitly).
PARTITION_MI_AVERAGE_METHOD = "arithmetic"
#: Average clustering (whole network and per community): unweighted (``weight=None``) and averaged over every
#: node, those with zero clustering included — networkx's own defaults, passed explicitly.
CLUSTERING_WEIGHT = None
CLUSTERING_COUNT_ZEROS = True
#: Algebraic connectivity (Fiedler value) of the largest connected component of the W+Wᵀ projection:
#: eigensolver, its seed and tolerance, Laplacian normalisation and the edge attribute weighting it. The
#: tolerance, normalisation and weight are networkx's own defaults, passed explicitly.
ALGEBRAIC_CONNECTIVITY_METHOD = "tracemin_pcg"
ALGEBRAIC_CONNECTIVITY_SEED = 42
ALGEBRAIC_CONNECTIVITY_TOL = 1e-08
ALGEBRAIC_CONNECTIVITY_NORMALIZED = False
ALGEBRAIC_CONNECTIVITY_WEIGHT = "weight"
#: Delta degrees of freedom of the standard deviation in the in/out-degree coefficient of variation
#: (0 = population standard deviation, numpy's own default, passed explicitly).
DEGREE_CV_DDOF = 0
#: Where the whole-network path lengths are measured (``_network_summary``).
PATH_COMPONENT_RULE = (
    "average path length and diameter on the largest weakly connected component, edges taken as undirected; "
    "directed average path length and diameter on the largest strongly connected component"
)
#: The centralisation of the two degree centralities (:func:`_centralization`): Freeman's (1978) index.
FREEMAN_CENTRALIZATION_KEYS: frozenset[str] = frozenset({"in_degree_centrality", "out_degree_centrality"})
FREEMAN_CENTRALIZATION_FORMULA = (
    "Σ_i (C_max − C_i) / (n − 1), over the nodes with a value; undefined when n < 2 or C_max = 0"
)
#: The centralisation of the other centrality measures (PageRank, HITS): the gaps read against the top score.
TOP_SCORE_CENTRALIZATION_FORMULA = (
    "Σ_i (C_max − C_i) / ((n − 1) · C_max) = 1 − mean score of the other nodes ÷ the top score, over the nodes "
    "with a value; undefined when n < 2 or C_max = 0"
)
#: What the network table says, after each centralisation's name, of the index it is.
CENTRALIZATION_FREEMAN_NOTE = "Freeman"
CENTRALIZATION_TOP_SCORE_NOTE = "against the top score"
#: How a partition that leaves some nodes unassigned (label groups, LEIDEN_TEMPORAL's plurality column) is read.
UNASSIGNED_NODE_RULE = (
    "modularity: each unassigned node is a singleton community; inter-community edge ratio: an edge with an "
    "unassigned endpoint is a crossing edge; partition comparison: each pair of partitions is compared on the "
    "nodes both assign"
)
#: Which channels the partition-comparison matrices compare (``compute_community_metrics``).
PARTITION_COMPARISON_NODE_RULE = (
    "the channels with at least one tie in the graph the detections ran on; channels without one sit in a shared "
    "residual community in every algorithmic partition, which would read as agreement"
)
#: Transitivity: the global clustering coefficient of the undirected projection (``_transitivity``).
TRANSITIVITY_FORMULA = (
    "Σ_v triangles(v) / Σ_v d_v(d_v − 1)/2 on the undirected projection without self-loops, over the triples "
    "centred on observed channels (= 3 × triangles / connected triples when there are no dead leaves)"
)
#: Whole-network and per-community statistics that skip dead leaves (``_network_summary``, ``_subgraph_metrics``).
DEAD_LEAF_STATS_RULE = (
    "reciprocity on the subgraph of observed channels; average clustering and transitivity over observed channels; "
    "out-degree CV over observed channels; degree assortativity over ties between observed channels — a dead leaf's "
    "own citations are never read, so it would add one-way ties and zero out-degrees by construction"
)
#: Modularity significance (``_modularity_significance``): random graphs per test, the optimiser runs the best
#: modularity of the data and of each random graph is taken from, and the generator seed. A hundred graphs put
#: the p-value's floor under 0.01 and the excess modularity within ±0.001; a large z is known to about
#: z / √(2K) only, 7% of itself at a hundred (its error is the null standard deviation's), which is why its
#: standard error is reported with it.
MODULARITY_NULL_SAMPLES = 100
MODULARITY_NULL_RUNS = 5
MODULARITY_NULL_SEED = 42
#: The strategies whose modularity is tested: those that maximise it, so the data's best modularity is compared
#: with the random graphs' best. CPM, the SBM family, KCORE, CONSENSUS and the label groups optimise (or encode)
#: something else; against the random graphs' *best* modularity they would always look insignificant.
MODULARITY_SIGNIFICANCE_STRATEGIES: frozenset[str] = frozenset({"leiden", "leiden_directed", "louvain"})
#: What the random graphs of the modularity significance test keep (``_null_modularities``).
MODULARITY_NULL_RULE = (
    "every channel's in- and out-degree, its mutual and its one-way ties, its out-strength and every tie's weight, "
    "exactly: ties are rewired by degree-preserving swaps, mutual pairs among mutual pairs and one-way ties among "
    "one-way ties, the two in turn, and each channel's weights go back to its new targets in the order of their "
    "in-degree, mutual and one-way ties apart (in-strengths are left to chance; self-loops stay in place)"
)
#: The statistic of the modularity significance test (``_null_modularities``).
MODULARITY_TEST_STATISTIC = (
    "the best modularity of MODULARITY_NULL_RUNS seeded runs of the strategy's own optimiser, on the data and on "
    "each random graph alike — not the modularity of the reported partition, which is the best of many more runs"
)
#: How a group's ties are set against chance (``_group_flows``): cohesion and the group-to-group flows.
GROUP_FLOW_RULE = (
    "ties from group g to group h expected by chance = (ties sent by g's channels) × (ties received by h's "
    "channels) / (all ties): the count the channels' own in- and out-degrees give when who cites whom is random; "
    "ties are counted once each, unweighted, self-citations left out"
)
#: Behavioural equivalence: the features that are shares, compared on their own 0–1 scale; every other
#: behavioural feature has no upper bound and is compared by rank (``_compute_behavioural_equivalence``).
BEHAVIOURAL_SHARE_KEYS: frozenset[str] = frozenset({"content_originality", "visual_originality"})
#: Behavioural equivalence: how a feature that is not a share is put on a 0–1 scale.
BEHAVIOURAL_RANK_RULE = (
    "the rank among the channels that have a value, tied channels sharing the mean of their ranks, from 0 "
    "(lowest) to 1 (highest)"
)
#: Behavioural equivalence: the features that say how large a channel is, not what it does. They are part of
#: a profile, and no profile on their own (``BEHAVIOURAL_MISSING_RULE``).
BEHAVIOURAL_VOLUME_KEYS: frozenset[str] = frozenset({"fans", "messages_count"})
#: Behavioural equivalence: what a pair of channels is compared on when one of them lacks a feature.
BEHAVIOURAL_MISSING_RULE = (
    "a feature either channel lacks is left out of that pair's mean; a pair with no feature in common has no "
    "similarity, and neither has one whose only features in common are the two volumes (followers, message "
    "count) when the run computed a measure of behaviour"
)
#: Behavioural equivalence: the similarity of two feature profiles (``_compute_behavioural_equivalence``).
BEHAVIOURAL_SIMILARITY_FORMULA = (
    "Gower similarity: 1 − mean of |x_i − x_j| over the features both channels have, each feature on a 0–1 scale"
)
#: Behavioural equivalence: the percentiles of the similarities the heat map's colours run between; the
#: values beyond them take the end colours. Presentation only: the similarities written are not clipped.
BEHAVIOURAL_COLOUR_PERCENTILES: tuple[float, float] = (2.0, 98.0)
#: Structural equivalence: how the pair's own ties enter its comparison (``_compute_structural_equivalence``).
STRUCTURAL_EQUIVALENCE_PAIR_RULE = (
    "cosine of the in + out tie profiles over third channels only: the entries for the tie between the two "
    "channels being compared are left out of both profiles"
)
_SOURCE = "network/community_stats.py"

#: The values fixed in this module (and the community-detection constants it reports against) that shape
#: the whole-network and per-community statistics (``PARAMETERS.md``).
FIXED_PARAMETERS: tuple[FixedParameter, ...] = (
    FixedParameter(
        name="Minimum community size for path lengths",
        value=_PATH_LENGTH_MIN_NODES,
        scope="community_stats",
        affects="A community's average path length and diameter are computed only when it has at least this "
        "many channels; smaller communities report none.",
        source=f"{_SOURCE}: _PATH_LENGTH_MIN_NODES",
    ),
    FixedParameter(
        name="Reported modularity resolution γ",
        value=MODULARITY_RESOLUTION,
        scope="community_stats",
        affects="Resolution of the reported modularity, headline and per-community contributions alike; 1 = "
        "standard modularity, the objective LEIDEN, LEIDEN_DIRECTED and LOUVAIN optimise.",
        source="network/community.py: MODULARITY_RESOLUTION",
        note="networkx's own default, passed explicitly.",
    ),
    FixedParameter(
        name="Strategies reported against the undirected null",
        value=UNDIRECTED_BASIS_STRATEGIES,
        scope="community_stats",
        affects="These strategies' modularity is computed on the undirected W+Wᵀ projection (null k_i·k_j/2m), "
        "the graph they were optimised on; every other partition against the directed null (k_out_i·k_in_j/m).",
        source="network/community.py: UNDIRECTED_BASIS_STRATEGIES",
    ),
    FixedParameter(
        name="Unassigned-node convention",
        value=UNASSIGNED_NODE_RULE,
        scope="community_stats",
        affects="How modularity, the inter-community edge ratio and the partition-comparison matrices treat "
        "channels a partition leaves without a community (label groups, LEIDEN_TEMPORAL's full-range column).",
        source=f"{_SOURCE}: UNASSIGNED_NODE_RULE",
    ),
    FixedParameter(
        name="Average clustering weight",
        value=CLUSTERING_WEIGHT,
        scope="community_stats",
        affects="Average clustering, whole network and per community, counts directed triangles unweighted "
        "(None), so it is invariant to --edge-weight-strategy.",
        source=f"{_SOURCE}: CLUSTERING_WEIGHT",
        note="networkx's own default, passed explicitly.",
    ),
    FixedParameter(
        name="Average clustering counts zeros",
        value=CLUSTERING_COUNT_ZEROS,
        scope="community_stats",
        affects="Channels with zero clustering, those with fewer than two neighbours included, enter the average.",
        source=f"{_SOURCE}: CLUSTERING_COUNT_ZEROS",
        note="networkx's own default, passed explicitly.",
    ),
    FixedParameter(
        name="Path-length components",
        value=PATH_COMPONENT_RULE,
        scope="community_stats",
        affects="Whole-network path lengths describe the largest component only (marked † / ‡ when it is not "
        "the whole graph), so unreachable pairs never enter the averages.",
        source=f"{_SOURCE}: PATH_COMPONENT_RULE",
    ),
    FixedParameter(
        name="Algebraic connectivity eigensolver",
        value=ALGEBRAIC_CONNECTIVITY_METHOD,
        scope="community_stats",
        affects="Method networkx uses to find the Fiedler value of the largest connected component.",
        source=f"{_SOURCE}: ALGEBRAIC_CONNECTIVITY_METHOD",
    ),
    FixedParameter(
        name="Algebraic connectivity seed",
        value=ALGEBRAIC_CONNECTIVITY_SEED,
        scope="community_stats",
        affects="Seeds the eigensolver's random starting vectors, so the Fiedler value is reproducible.",
        source=f"{_SOURCE}: ALGEBRAIC_CONNECTIVITY_SEED",
    ),
    FixedParameter(
        name="Algebraic connectivity tolerance",
        value=ALGEBRAIC_CONNECTIVITY_TOL,
        scope="community_stats",
        affects="Convergence tolerance of the eigensolver computing the Fiedler value.",
        source=f"{_SOURCE}: ALGEBRAIC_CONNECTIVITY_TOL",
        note="networkx's own default, passed explicitly.",
    ),
    FixedParameter(
        name="Algebraic connectivity normalised Laplacian",
        value=ALGEBRAIC_CONNECTIVITY_NORMALIZED,
        scope="community_stats",
        affects="The Fiedler value is taken from the unnormalised Laplacian L = D − W (False), not the normalised one.",
        source=f"{_SOURCE}: ALGEBRAIC_CONNECTIVITY_NORMALIZED",
        note="networkx's own default, passed explicitly.",
    ),
    FixedParameter(
        name="Algebraic connectivity edge weight",
        value=ALGEBRAIC_CONNECTIVITY_WEIGHT,
        scope="community_stats",
        affects="The Laplacian is weighted by this edge attribute — the per-graph rescaled tie weight "
        "(10·w/max), summed over both directions — so the Fiedler value is on that scale.",
        source=f"{_SOURCE}: ALGEBRAIC_CONNECTIVITY_WEIGHT",
        note="networkx's own default, passed explicitly.",
    ),
    FixedParameter(
        name="Degree CV standard deviation ddof",
        value=DEGREE_CV_DDOF,
        scope="community_stats",
        affects="The in/out-degree coefficient of variation divides the population standard deviation (ddof 0) "
        "by the mean degree.",
        source=f"{_SOURCE}: DEGREE_CV_DDOF",
        note="numpy's own default, passed explicitly.",
    ),
    FixedParameter(
        name="Centralisation of the degree centralities",
        value=FREEMAN_CENTRALIZATION_FORMULA,
        scope="community_stats",
        affects="The centralisation of in- and out-degree centrality: Freeman's (1978) index, the gaps between "
        "the top channel and each of the others over the largest sum any network of that size can give, n − 1 "
        "for a degree divided by n − 1 (a star).",
        source=f"{_SOURCE}: FREEMAN_CENTRALIZATION_FORMULA",
        note="Until 0.31 these two were divided by (n − 1) · C_max like the others: Freeman's value divided by "
        "the top channel's centrality, hence always above it. Not comparable with earlier exports.",
    ),
    FixedParameter(
        name="Centralisation of PageRank and HITS",
        value=TOP_SCORE_CENTRALIZATION_FORMULA,
        scope="community_stats",
        affects="The centralisation of PageRank and of the HITS scores: how far the other channels stand below "
        "the top one, 0 when all are equal, 1 when one channel holds everything.",
        source=f"{_SOURCE}: TOP_SCORE_CENTRALIZATION_FORMULA",
        note="Not Freeman's (1978) index, which divides by the largest sum any network can give: no such "
        "maximum is established for these scores, so the gaps are read against the top score observed. A "
        "network without structure reads well above 0: compare networks, or read it against random ones "
        "(SIGNIFICANCE), never against published degree centralisations.",
    ),
    FixedParameter(
        name="AMI / NMI normalisation",
        value=PARTITION_MI_AVERAGE_METHOD,
        scope="community_stats",
        affects="AMI and NMI divide mutual information by the arithmetic mean of the two partitions' entropies.",
        source=f"{_SOURCE}: PARTITION_MI_AVERAGE_METHOD",
        note="Arithmetic-mean NMI: Kvalseth (1987); scikit-learn's own default, passed explicitly.",
    ),
    FixedParameter(
        name="Variation of Information log base",
        value=VI_LOG_BASE,
        scope="community_stats",
        affects="Variation of Information is reported in bits, with upper bound log2 N.",
        source=f"{_SOURCE}: VI_LOG_BASE",
    ),
    FixedParameter(
        name="Behavioural equivalence features compared as they are",
        value=BEHAVIOURAL_SHARE_KEYS,
        scope="community_stats",
        affects="These features are shares between 0 and 1 and are compared on that scale: where the channels "
        "hardly differ on one, it hardly tells them apart.",
        source=f"{_SOURCE}: BEHAVIOURAL_SHARE_KEYS",
    ),
    FixedParameter(
        name="Behavioural equivalence features compared by rank",
        value=BEHAVIOURAL_RANK_RULE,
        scope="community_stats",
        affects="Every other behavioural feature (followers, message count, amplification factor, diffusion lag) "
        "has no upper bound: on its own scale one very large channel sets the range and the others cannot be "
        "told apart, so the difference of two channels is the share of the channels that stand between them.",
        source=f"{_SOURCE}: BEHAVIOURAL_RANK_RULE",
        note="Ranks in Gower's coefficient: Podani (1999).",
    ),
    FixedParameter(
        name="Behavioural equivalence missing values",
        value=BEHAVIOURAL_MISSING_RULE,
        scope="community_stats",
        affects="A channel without a behavioural measure (e.g. diffusion lag without dated forwards) is compared "
        "on the measures it has; no value is made up for it. A channel without a message in the analysis has "
        "none but its two volumes, and its cells are empty: two audience and message counts alike are not two "
        "channels behaving alike.",
        source=f"{_SOURCE}: BEHAVIOURAL_MISSING_RULE",
        note="Gower (1971) for the measures left out; the floor on what a pair shares is Pulpit's own.",
    ),
    FixedParameter(
        name="Behavioural equivalence similarity",
        value=BEHAVIOURAL_SIMILARITY_FORMULA,
        scope="community_stats",
        affects="Two channels score 1 only when every behavioural feature they share matches; unlike a cosine it "
        "tells a uniformly low profile from a uniformly high one.",
        source=f"{_SOURCE}: BEHAVIOURAL_SIMILARITY_FORMULA",
        note="Gower (1971).",
    ),
    FixedParameter(
        name="Behavioural equivalence colour scale",
        value=BEHAVIOURAL_COLOUR_PERCENTILES,
        scope="community_stats",
        affects="The colours of the behavioural equivalence heat map run between these percentiles of the "
        "similarities, the values beyond them taking the end colours; the similarities themselves are untouched.",
        source=f"{_SOURCE}: BEHAVIOURAL_COLOUR_PERCENTILES",
    ),
    FixedParameter(
        name="Structural equivalence: the pair's own tie",
        value=STRUCTURAL_EQUIVALENCE_PAIR_RULE,
        scope="community_stats",
        affects="Two channels that cite each other are compared on their ties to everyone else, so the mutual tie "
        "neither lowers nor raises their equivalence.",
        source=f"{_SOURCE}: STRUCTURAL_EQUIVALENCE_PAIR_RULE",
        note="Burt (1976); Wasserman & Faust (1994) §9.4.",
    ),
    FixedParameter(
        name="Transitivity",
        value=TRANSITIVITY_FORMULA,
        scope="community_stats",
        affects="The whole-network transitivity (global clustering coefficient), comparable with the undirected "
        "values reported in the literature.",
        source=f"{_SOURCE}: TRANSITIVITY_FORMULA",
        note="Newman (2003); Wasserman & Faust (1994).",
    ),
    FixedParameter(
        name="Dead leaves in network statistics",
        value=DEAD_LEAF_STATS_RULE,
        scope="community_stats",
        affects="With dead leaves drawn, the statistics that read a channel's own citations describe the observed "
        "channels only; path lengths, efficiency, components and density keep every node.",
        source=f"{_SOURCE}: DEAD_LEAF_STATS_RULE",
    ),
    FixedParameter(
        name="Partition-comparison channels",
        value=PARTITION_COMPARISON_NODE_RULE,
        scope="community_stats",
        affects="Which channels the ARI / AMI / NMI / VI matrices compare.",
        source=f"{_SOURCE}: PARTITION_COMPARISON_NODE_RULE",
    ),
    FixedParameter(
        name="Ties between groups expected by chance",
        value=GROUP_FLOW_RULE,
        scope="community_stats",
        affects="A group's cohesion (ties inside ÷ expected) and the group-to-group flows of the community table "
        "(observed ÷ expected): above 1 = more ties than the channels' degrees give, below 1 = fewer.",
        source=f"{_SOURCE}: GROUP_FLOW_RULE",
        note="The expectation of the directed configuration model, the one modularity subtracts (Leicht & Newman "
        "2008). No test goes with it for a detected partition: the groups were fitted on these same ties.",
    ),
    FixedParameter(
        name="Modularity significance: random graphs",
        value=MODULARITY_NULL_SAMPLES,
        scope="community_stats",
        affects="The best modularity of each tested strategy's optimiser on the data is compared with the best "
        "it reaches on this many random graphs; more graphs = a finer p-value (floor 1/(K+1)) and a more exact "
        "excess modularity. z improves little: its standard error, reported with it, is about z / √(2K).",
        source=f"{_SOURCE}: MODULARITY_NULL_SAMPLES",
        note="Guimerà, Sales-Pardo & Amaral (2004): random graphs reach high modularity too; Reichardt & "
        "Bornholdt (2006).",
    ),
    FixedParameter(
        name="Modularity significance: what the random graphs keep",
        value=MODULARITY_NULL_RULE,
        scope="community_stats",
        affects="What a significant modularity is significant against: the degrees, the reciprocity, each citing "
        "channel's weights and the way it deals them among more and less cited channels are the data's, only "
        "who is tied to whom is redrawn.",
        source=f"{_SOURCE}: MODULARITY_NULL_RULE",
        note="Maslov & Sneppen (2002) swaps within dyad classes (the reciprocity constraint of Squartini & "
        "Garlaschelli 2011) with each channel's own weights (the local reshuffle of Opsahl et al. 2008), dealt in "
        "the order of the targets' in-degree. On graphs with the degrees of a real corpus and no group structure "
        "the test read z within half a standard deviation of zero and flagged up to 2% at p < 0.05 (about 3% "
        "expected), whether the heavier ties went to much-cited channels, to mutual ones or to neither; random "
        "graphs that only carry the weights read such graphs from 2 sd too low to 4 sd too high "
        "(validation/modularity_structure_free.py). It stays cautious when weights follow popularity very "
        "closely, and a z of 2 or 3 is weak evidence.",
    ),
    FixedParameter(
        name="Modularity significance: statistic",
        value=MODULARITY_TEST_STATISTIC,
        scope="community_stats",
        affects="The data and the random graphs get the same optimiser effort, so the comparison is like for "
        "like; excess, z and p are about the graph, and the reported partition's own modularity can be a little "
        "higher than the tested one.",
        source=f"{_SOURCE}: MODULARITY_TEST_STATISTIC",
        note="More runs on the data than on the random graphs read a group-less graph about 0.3 sd too high.",
    ),
    FixedParameter(
        name="Modularity significance: strategies tested",
        value=MODULARITY_SIGNIFICANCE_STRATEGIES,
        scope="community_stats",
        affects="Only these modularity-maximising strategies get a z-score and p-value: their best modularity is "
        "compared like for like with the best modularity of the random graphs. The other strategies' modularity "
        "stays descriptive.",
        source=f"{_SOURCE}: MODULARITY_SIGNIFICANCE_STRATEGIES",
    ),
    FixedParameter(
        name="Modularity significance: optimiser runs per graph",
        value=MODULARITY_NULL_RUNS,
        scope="community_stats",
        affects="The modularity of the data and of each random graph is the best of this many seeded runs of the "
        "tested strategy's own optimiser: Leiden for LEIDEN and LEIDEN_DIRECTED, Louvain for LOUVAIN.",
        source=f"{_SOURCE}: MODULARITY_NULL_RUNS",
    ),
    FixedParameter(
        name="Modularity significance: seed",
        value=MODULARITY_NULL_SEED,
        scope="community_stats",
        affects="Seeds the rewiring of the random graphs, so the z-scores and p-values are reproducible.",
        source=f"{_SOURCE}: MODULARITY_NULL_SEED",
    ),
)

# Exceptions networkx routines may raise on graphs that are too small, empty,
# or disconnected for a given metric. Centralised so a new "expected failure"
# exception type only needs to be added in one place.
_SAFE_METRIC_EXC: tuple[type[BaseException], ...] = (
    nx.NetworkXError,
    nx.NetworkXAlgorithmError,
    ZeroDivisionError,
)


@contextmanager
def _swallow_metric(label: str, *extra_excs: type[BaseException]) -> Iterator[None]:
    """Run a metric computation, swallowing & logging the usual networkx failure modes.

    Use as ``with _swallow_metric("avg_clustering"): ...`` — any variable
    assigned inside the block stays at its previously-initialised value when an
    expected exception fires.  Extra exception types can be passed positionally
    for metrics that raise outside the standard set (e.g. ``ValueError`` for
    modularity).
    """
    try:
        yield
    except (*_SAFE_METRIC_EXC, *extra_excs) as exc:
        logger.debug("%s unavailable: %s", label, exc)


def _transitivity(graph: nx.DiGraph, centres: "list[str]") -> float:
    """Global clustering coefficient of ``graph``'s undirected projection, over the triples centred on ``centres``.

    ``Σ_v triangles(v) / Σ_v d_v(d_v − 1)/2`` for v in ``centres`` — with every node as a centre this is the
    classic ``3 × triangles / connected triples`` (Newman 2003), the value the literature reports.
    ``nx.transitivity`` cannot be used on the citation graph itself: on a DiGraph it reads successors only,
    measuring how often two channels cited by the same channel cite each other (a directed 3-cycle scores 0).
    ``graph`` must be free of self-loops.
    """
    undirected = nx.Graph(graph)
    triangles = nx.triangles(undirected, nodes=centres)
    triples = sum(d * (d - 1) / 2 for _, d in undirected.degree(centres))
    return sum(triangles.values()) / triples if triples else 0.0


def tie_statistics(
    graph: nx.DiGraph, dead: "frozenset[str]", selected_groups: "frozenset[str] | None" = None
) -> dict[str, Any]:
    """The whole-network statistics of the citation ties themselves, unrounded — the part of the network summary
    a random graph with the same nodes can be compared on (:mod:`network.network_nulls` calls it on every null graph,
    so the observed and the null values share one definition).

    ``dead`` are the graph's dead leaves (:func:`network.utils.dead_leaf_ids`, passed explicitly because a rewired
    copy carries no graph attributes). Computed per selected group: PATHS → ``reciprocity``, ``avg_clustering``;
    COHESION → ``transitivity``, ``in_degree_cv``, ``out_degree_cv``; COMPONENTS → ``wcc_count``, ``wcc_fraction``,
    ``scc_count``, ``scc_fraction``; DEGCORRELATION → ``assortativity`` (four directed coefficients). Self-loops and
    dead leaves are handled as in :func:`_network_summary` (``DEAD_LEAF_STATS_RULE``).
    """

    def _sel(key: str) -> bool:
        return selected_groups is None or key in selected_groups

    n = graph.number_of_nodes()
    loop_free = without_self_loops(graph)
    observed = [node for node in graph if node not in dead]
    observed_graph = loop_free.subgraph(observed) if dead else loop_free
    stats: dict[str, Any] = {
        "reciprocity": None,
        "avg_clustering": None,
        "transitivity": None,
        "in_degree_cv": None,
        "out_degree_cv": None,
        "wcc_count": None,
        "wcc_fraction": None,
        "scc_count": None,
        "scc_fraction": None,
        "assortativity": {"in_in": None, "in_out": None, "out_in": None, "out_out": None},
    }
    if _sel("PATHS"):
        with _swallow_metric("reciprocity"):
            stats["reciprocity"] = (
                nx.overall_reciprocity(observed_graph) if observed_graph.number_of_edges() > 0 else 0.0
            )
        with _swallow_metric("avg_clustering"):
            stats["avg_clustering"] = nx.average_clustering(
                graph,
                nodes=observed if dead else None,
                weight=CLUSTERING_WEIGHT,
                count_zeros=CLUSTERING_COUNT_ZEROS,
            )
    if _sel("COMPONENTS") and n >= 2:
        with _swallow_metric("wcc"):
            wccs = list(nx.weakly_connected_components(graph))
            stats["wcc_count"] = len(wccs)
            stats["wcc_fraction"] = len(max(wccs, key=len)) / n
        with _swallow_metric("scc"):
            sccs = list(nx.strongly_connected_components(graph))
            stats["scc_count"] = len(sccs)
            stats["scc_fraction"] = len(max(sccs, key=len)) / n
    if _sel("COHESION"):
        with _swallow_metric("transitivity"):
            stats["transitivity"] = _transitivity(loop_free, observed)
        if n >= 2:
            # In-degrees are observed for every node (a dead leaf's citers are monitored); out-degrees
            # only for observed channels — a dead leaf's 0 is a boundary fact, not a degree.
            in_arr = np.array([d for _, d in loop_free.in_degree()], dtype=float)
            out_arr = np.array([d for _, d in loop_free.out_degree(observed)], dtype=float)
            in_mean = float(in_arr.mean()) if in_arr.size else 0.0
            out_mean = float(out_arr.mean()) if out_arr.size else 0.0
            if in_mean > 0:
                stats["in_degree_cv"] = float(in_arr.std(ddof=DEGREE_CV_DDOF) / in_mean)
            if out_mean > 0:
                stats["out_degree_cv"] = float(out_arr.std(ddof=DEGREE_CV_DDOF) / out_mean)
    # Ties between observed channels, each endpoint at its loop-free degree in the whole graph (a dead
    # leaf's out-degree is unobserved, so a tie to one cannot enter the out-degree correlations).
    assort_edges = list(observed_graph.edges())
    if _sel("DEGCORRELATION") and len(assort_edges) >= 2:
        try:
            in_deg = dict(loop_free.in_degree())
            out_deg = dict(loop_free.out_degree())
            src_in = np.array([in_deg[u] for u, v in assort_edges], dtype=float)
            src_out = np.array([out_deg[u] for u, v in assort_edges], dtype=float)
            tgt_in = np.array([in_deg[v] for u, v in assort_edges], dtype=float)
            tgt_out = np.array([out_deg[v] for u, v in assort_edges], dtype=float)
            for key, x, y in [
                ("in_in", src_in, tgt_in),
                ("in_out", src_in, tgt_out),
                ("out_in", src_out, tgt_in),
                ("out_out", src_out, tgt_out),
            ]:
                if x.std() > 0 and y.std() > 0:
                    stats["assortativity"][key] = float(np.corrcoef(x, y)[0, 1])
        except (ValueError, ZeroDivisionError, np.linalg.LinAlgError) as exc:
            logger.debug("assortativity unavailable: %s", exc)
    return stats


def _network_summary(graph: nx.DiGraph, selected_groups: "frozenset[str] | None" = None) -> dict[str, Any]:
    """Compute structural metrics for the whole graph.

    ``selected_groups`` controls which metric groups are computed.
    ``None`` means all groups (backward-compatible default).

    Self-loops (``--self-references``) are left out of the statistics that describe ties between channels
    (reciprocity, clustering, transitivity, degree CV, assortativity). Dead leaves — whose own citations are
    never read — are left out of those that read a channel's outgoing ties (``DEAD_LEAF_STATS_RULE``);
    ``dead_leaves`` reports how many there are.
    """

    def _sel(key: str) -> bool:
        return selected_groups is None or key in selected_groups

    n = graph.number_of_nodes()
    e = graph.number_of_edges()
    density = nx.density(graph)
    dead = dead_leaf_ids(graph)
    ties = tie_statistics(graph, dead, selected_groups)

    # ── PATHS — WCC/SCC path lengths (reciprocity and clustering come from tie_statistics) ──
    avg_path_length: float | None = None
    diameter: int | None = None
    path_on_full = True  # True = no footnote dagger when paths not computed
    avg_path_length_directed: float | None = None
    diameter_directed: int | None = None
    scc_path_on_full = True

    if n >= 2 and _sel("PATHS"):
        with _swallow_metric("wcc/path_length/diameter"):
            largest_wcc = max(nx.weakly_connected_components(graph), key=len)
            path_on_full = len(largest_wcc) == n
            if len(largest_wcc) >= 2:
                ug = graph.subgraph(largest_wcc).to_undirected()
                avg_path_length = nx.average_shortest_path_length(ug)
                diameter = nx.diameter(ug)
        with _swallow_metric("scc"):
            largest_scc = max(nx.strongly_connected_components(graph), key=len)
            scc_path_on_full = len(largest_scc) == n
            if len(largest_scc) >= 2:
                scc_sub = graph.subgraph(largest_scc)
                avg_path_length_directed = nx.average_shortest_path_length(scc_sub)
                diameter_directed = nx.diameter(scc_sub)

    # ── COHESION — global efficiency, algebraic connectivity (transitivity, degree CV from tie_statistics) ──
    # Global Efficiency — mean reciprocal path length (O(n*(n+m)))
    # Latora & Marchiori (2001): E = (1/n(n-1)) * Σ_{i≠j} 1/d(i,j).
    # Directed BFS, unreachable pairs contribute 0.
    global_efficiency: float | None = None
    # Algebraic Connectivity — Fiedler value (O(n²) approx.)
    # Fiedler (1973): second-smallest eigenvalue λ₂ of the Laplacian.
    # λ₂ = 0 for disconnected graphs; larger = stronger cohesion.
    algebraic_connectivity: float | None = None
    if _sel("COHESION") and n >= 2:
        with _swallow_metric("global_efficiency"):
            total_inv_dist = 0.0
            for source in graph.nodes():
                lengths = nx.single_source_shortest_path_length(graph, source)
                total_inv_dist += sum(1.0 / d for target, d in lengths.items() if target != source)
            global_efficiency = round(total_inv_dist / (n * (n - 1)), 6)
        with _swallow_metric("algebraic_connectivity"):
            # Sum reciprocal weights (W + Wᵀ) so the Fiedler value reflects full
            # mutual-tie strength; plain to_undirected() would drop one direction.
            ug_ac = to_undirected_sum(graph)
            lcc_nodes = max(nx.connected_components(ug_ac), key=len)
            lcc_ac = ug_ac.subgraph(lcc_nodes)
            if len(lcc_ac) >= 2:
                algebraic_connectivity = round(
                    nx.algebraic_connectivity(
                        lcc_ac,
                        weight=ALGEBRAIC_CONNECTIVITY_WEIGHT,
                        normalized=ALGEBRAIC_CONNECTIVITY_NORMALIZED,
                        tol=ALGEBRAIC_CONNECTIVITY_TOL,
                        method=ALGEBRAIC_CONNECTIVITY_METHOD,
                        seed=ALGEBRAIC_CONNECTIVITY_SEED,
                    ),
                    6,
                )

    def _round(value: float | None, digits: int) -> float | None:
        return round(value, digits) if value is not None else None

    return {
        "n": n,
        "e": e,
        "density": density,
        "reciprocity": ties["reciprocity"],
        "avg_clustering": ties["avg_clustering"],
        "avg_path_length": avg_path_length,
        "diameter": diameter,
        "path_on_full": path_on_full,
        "wcc_count": ties["wcc_count"],
        "wcc_fraction": ties["wcc_fraction"],
        "scc_count": ties["scc_count"],
        "scc_fraction": ties["scc_fraction"],
        "avg_path_length_directed": avg_path_length_directed,
        "diameter_directed": diameter_directed,
        "scc_path_on_full": scc_path_on_full,
        "transitivity": _round(ties["transitivity"], 6),
        "global_efficiency": global_efficiency,
        "algebraic_connectivity": algebraic_connectivity,
        "in_degree_cv": _round(ties["in_degree_cv"], 4),
        "out_degree_cv": _round(ties["out_degree_cv"], 4),
        "assortativity": ties["assortativity"],
        "dead_leaves": len(dead),
        "_selected_groups": selected_groups,
    }


def _subgraph_metrics(
    nodes_set: set[str],
    graph: nx.DiGraph,
    mod_graph: "nx.DiGraph | nx.Graph | None" = None,
    dead_leaves: "frozenset[str]" = frozenset(),
) -> dict[str, Any]:
    """Compute structural metrics for a community defined by nodes_set.

    ``mod_graph`` is the graph the modularity *contribution* is computed against:
    the undirected ``W + Wᵀ`` projection for strategies optimised on it, else the
    directed graph (the default when ``None``). All other metrics always describe
    the directed community, so the contribution stays consistent with the overall
    modularity reported for the same strategy.

    ``dead_leaves`` (:func:`network.utils.dead_leaf_ids`) are left out of the reciprocity
    and the average clustering, which read a channel's own citations — as in the
    whole-network statistics (``DEAD_LEAF_STATS_RULE``); self-loops never count as
    reciprocated ties.
    """
    subgraph = graph.subgraph(nodes_set)
    n = subgraph.number_of_nodes()
    internal_edges = subgraph.number_of_edges()
    total_deg = sum(graph.in_degree(nd) + graph.out_degree(nd) for nd in nodes_set)
    external_edges = total_deg - 2 * internal_edges
    density = nx.density(subgraph)
    reciprocity: float | None = None
    avg_clustering: float | None = None
    avg_path_length = None
    diameter = None
    observed_members = [nd for nd in nodes_set if nd not in dead_leaves]
    with _swallow_metric("reciprocity (subgraph)"):
        observed_sub = without_self_loops(nx.DiGraph(subgraph.subgraph(observed_members)))
        reciprocity = nx.overall_reciprocity(observed_sub) if observed_sub.number_of_edges() > 0 else 0.0
    with _swallow_metric("avg_clustering (subgraph)"):
        avg_clustering = nx.average_clustering(
            subgraph,
            nodes=observed_members if len(observed_members) < n else None,
            weight=CLUSTERING_WEIGHT,
            count_zeros=CLUSTERING_COUNT_ZEROS,
        )
    if n >= _PATH_LENGTH_MIN_NODES:
        with _swallow_metric("wcc/path_length/diameter (subgraph)"):
            wccs = list(nx.weakly_connected_components(subgraph))
            largest_wcc = max(wccs, key=len)
            if len(largest_wcc) >= 2:
                ug = subgraph.subgraph(largest_wcc).to_undirected()
                avg_path_length = nx.average_shortest_path_length(ug)
                diameter = nx.diameter(ug)
    # Weighted modularity contribution, replicating networkx's per-community
    # ``community_contribution`` (weight="weight") so the values sum to the weighted
    # headline modularity reported for the same strategy (which community detection
    # itself optimises). ``m`` is the total edge weight; ``l_c`` the internal weight.
    mg = mod_graph if mod_graph is not None else graph
    m = mg.size(weight="weight")
    modularity_contribution = None
    if m > 0:
        l_c = sum(w for _u, v, w in mg.edges(nodes_set, data="weight", default=1.0) if v in nodes_set)
        if mg.is_directed():
            s_out = sum(d for _, d in mg.out_degree(nodes_set, weight="weight"))
            s_in = sum(d for _, d in mg.in_degree(nodes_set, weight="weight"))
            modularity_contribution = round(l_c / m - MODULARITY_RESOLUTION * (s_out * s_in) / (m * m), 6)
        else:
            k_c = sum(d for _, d in mg.degree(nodes_set, weight="weight"))
            modularity_contribution = round(l_c / m - MODULARITY_RESOLUTION * (k_c / (2 * m)) ** 2, 6)
    # ── E-I Index — Krackhardt & Stern (1988) ────────────────────────────────
    # (external_ties − internal_ties) / (external_ties + internal_ties)
    # Range −1 (every tie inside the group) to +1 (every tie leaving it).
    ei_denom = external_edges + internal_edges
    ei_index = round((external_edges - internal_edges) / ei_denom, 4) if ei_denom > 0 else None

    return {
        "internal_edges": internal_edges,
        "external_edges": external_edges,
        "ei_index": ei_index,
        "density": density,
        "reciprocity": reciprocity,
        "avg_clustering": avg_clustering,
        "avg_path_length": avg_path_length,
        "diameter": diameter,
        "modularity_contribution": modularity_contribution,
    }


def _centralization(values: list[float], key: str | None = None) -> float | None:
    """The centralisation of the centrality measure ``key`` over ``values``, in [0, 1].

    Freeman's (1978) index is ``Σ_i (C_max − C_i)`` over the largest value that sum can take on any network of
    the same size. For the two degree centralities (:data:`FREEMAN_CENTRALIZATION_KEYS`) that maximum is known:
    a star, where the centre's normalised degree is 1 and every other's 0, gives ``n − 1``. They get Freeman's
    index, :data:`FREEMAN_CENTRALIZATION_FORMULA`.

    For PageRank and HITS no such maximum is established, and the scores alone do not give it. Their index
    (also what any other ``key`` gets) divides by ``(n − 1) · C_max``, the largest the sum can be *given the
    top score observed*: ``1 − mean of the others ÷ the top score``
    (:data:`TOP_SCORE_CENTRALIZATION_FORMULA`). It is Freeman's value divided by the top score where both
    exist, hence at or above it, and well above 0 on a network without structure: it compares networks, and
    random versions of one network, on one measure; it is not a published per-measure figure.

    ``None`` when undefined (fewer than two values, or a top score of 0). ``None`` entries are ignored.
    """
    clean = [v for v in values if v is not None]
    n = len(clean)
    if n < 2:
        return None
    c_max = max(clean)
    if c_max == 0:
        return None
    spread = sum(c_max - v for v in clean)
    if key is not None and canonical_measure_key(key) in FREEMAN_CENTRALIZATION_KEYS:
        return spread / (n - 1)
    return spread / ((n - 1) * c_max)


def _count_channel_types(channel_qs: QuerySet) -> dict[str, int]:
    """Count channels per entity type (CHANNEL, GROUP, USER)."""
    return {
        "CHANNEL": channel_qs.filter(is_user_account=False, megagroup=False, gigagroup=False).count(),
        "GROUP": channel_qs.filter(Q(megagroup=True) | Q(gigagroup=True), is_user_account=False).count(),
        "USER": channel_qs.filter(is_user_account=True).count(),
    }


def _network_content_metrics(
    channel_qs: QuerySet,
    start_date: datetime.date | None = None,
    end_date: datetime.date | None = None,
    environment_depth: int | None = None,
) -> dict[str, float | None]:
    """Compute network-wide content originality and amplification ratio from the DB."""
    channel_pks = list(channel_qs.values_list("pk", flat=True))
    cutoff_q = channel_cutoff_q(environment_depth=environment_depth)
    msg_q = Q(channel_id__in=channel_pks) & make_date_q(start_date, end_date) & cutoff_q
    # ``.alive()`` (exclude lost messages) to match the per-channel CONTENTORIGINALITY /
    # AMPLIFICATION measures, which run on ``Message.objects.alive()``; otherwise the
    # whole-network aggregate would not reconcile with the per-channel column. Forwarded =
    # any forward header (resolved, private, hidden-user or pending source), the same
    # ``forward_header_q`` numerator as the per-channel CONTENTORIGINALITY.
    agg = (
        Message.objects.alive()
        .filter(msg_q)
        .aggregate(
            total=Count("id"),
            forwarded_out=Count("id", filter=forward_header_q()),
        )
    )
    total = agg["total"]
    if total == 0:
        return {"network_originality": None, "network_amplification": None}
    forwarded_out = agg["forwarded_out"]
    # ~Q(channel=forwarded_from): self-reposts are not network amplification (the
    # per-channel AMPLIFICATION measure and the graph exclude them the same way).
    fwd_in_q = (
        Q(forwarded_from_id__in=channel_pks, channel_id__in=channel_pks)
        & ~Q(channel_id=F("forwarded_from_id"))
        & make_date_q(start_date, end_date)
        & cutoff_q
    )
    forwards_received = Message.objects.alive().filter(fwd_in_q).count()
    return {
        "network_originality": round(1 - forwarded_out / total, 4),
        "network_amplification": round(forwards_received / total, 4),
    }


def _entropy_nats(labels: "np.ndarray") -> float:
    """Shannon entropy (in nats) of a discrete label array."""
    _, counts = np.unique(labels, return_counts=True)
    p = counts / counts.sum()
    return float(-np.sum(p * np.log(p)))


def _compare_partitions(labels_a: list, labels_b: list) -> "dict[str, float] | None":
    """Four standard partition-comparison indices between two label sequences over the same nodes.

    Returns a dict keyed by ``ari``/``ami``/``nmi``/``vi`` (see ``PARTITION_COMPARISON_METRICS``):

    * **ARI** — Adjusted Rand Index (Hubert & Arabie 1985): chance-corrected pair-counting agreement.
      1 = identical, 0 = random, < 0 = worse than random.
    * **AMI** — Adjusted Mutual Information (Vinh, Epps & Bailey 2010): mutual information corrected
      for the agreement expected by chance. 1 = identical, ≈ 0 = random.
    * **NMI** — Normalised Mutual Information, arithmetic mean (Kvalseth 1987): ``2·I /(H_a + H_b)`` in
      [0, 1]. 1 = identical, 0 = independent.
    * **VI** — Variation of Information (Meilă 2003), in **bits**: ``H(a) + H(b) − 2·I``. A true metric
      on the space of partitions; 0 = identical, larger = more different (upper bound log2(N)).

    All four are invariant to how the communities are labelled (permutation-invariant). Returns None
    for empty input. scikit-learn supplies the chance-corrected indices — their expected-index
    correction is the non-trivial part — and VI is derived from the same mutual information and the
    plain label entropies. Both labelings being constant yields perfect agreement (1/1/1/0) by
    scikit-learn's convention.
    """
    if not labels_a:
        return None
    from sklearn.metrics import adjusted_mutual_info_score, adjusted_rand_score, normalized_mutual_info_score
    from sklearn.metrics.cluster import mutual_info_score

    a = np.asarray(labels_a)
    b = np.asarray(labels_b)
    mi = float(mutual_info_score(a, b))  # nats
    vi_bits = max((_entropy_nats(a) + _entropy_nats(b) - 2.0 * mi) / _LOG2, 0.0)
    # ``round(...) or 0.0`` normalises -0.0 (and exact 0.0) to a clean 0.0 for JSON/XLSX.
    return {
        "ari": round(float(adjusted_rand_score(a, b)), 4) or 0.0,
        "ami": round(float(adjusted_mutual_info_score(a, b, average_method=PARTITION_MI_AVERAGE_METHOD)), 4) or 0.0,
        "nmi": round(float(normalized_mutual_info_score(a, b, average_method=PARTITION_MI_AVERAGE_METHOD)), 4) or 0.0,
        "vi": round(vi_bits, 4) or 0.0,
    }


def _lower_triangle(sim: np.ndarray, n: int) -> "list[list[float | None]]":
    """Lower triangle (row i → values for j = 0..i) of a symmetric matrix, to halve JSON size.

    A cell without a value (NaN) is written ``None``.
    """
    return [[None if np.isnan(sim[i, j]) else round(float(sim[i, j]), 4) for j in range(i + 1)] for i in range(n)]


def _compute_structural_equivalence(
    graph: nx.DiGraph,
    graph_data: GraphData,
    measures_labels: "list[tuple[str, str]]",
) -> "dict | None":
    """Lorrain & White (1971) structural equivalence: cosine similarity of each
    channel's weighted tie *profile*.

    A channel's profile is its weighted out-adjacency row concatenated with its
    weighted in-adjacency column (self-ties dropped), so two channels score 1.0 only
    when they cite — and are cited by — the same channels with the same relative
    intensity. This is genuinely relational (it uses the ties themselves), unlike the
    earlier "centrality fingerprint" cosine it replaces, where two channels could score
    1.0 while sharing no neighbours. Built with sparse linear algebra
    (``P = [A | Aᵀ]``, ``S_ij = P_i·P_j / (‖P_i‖‖P_j‖)``) so it stays cheap on large graphs.

    Two channels are compared on their ties to *third* channels only (Burt 1976;
    Wasserman & Faust 1994 §9.4): the entries for the tie between ``i`` and ``j`` sit at
    different positions in the two profiles (``i``'s profile holds it at ``j``, ``j``'s at
    ``i``), so they never add to the dot product but would inflate both norms — two
    channels that cite each other would look *less* equivalent for it. They are removed
    from both norms: ``‖P_i‖² − A_ij² − A_ji²``.

    ``measures_labels`` is carried through only to populate the page's sort-by-measure
    control. Returns None for fewer than two nodes.
    """
    nodes = graph_data["nodes"]
    n = len(nodes)
    if n < 2:
        return None

    node_ids = [node["id"] for node in nodes]
    adj = nx.to_scipy_sparse_array(graph, nodelist=node_ids, weight="weight", format="lil").astype(float)
    adj.setdiag(0.0)  # a self-loop says nothing about whom a channel is equivalent to
    adj = adj.tocsr()
    adj.eliminate_zeros()

    # Profile = [out-ties | in-ties]. The dot product of two profiles already skips the pair's own tie
    # (it meets a zero diagonal entry); the squared norms drop it here (see docstring). In-place array
    # arithmetic keeps the dense n×n working set to three matrices.
    profile = sparse.hstack([adj, adj.transpose().tocsr()], format="csr")
    sq_norms = np.asarray(profile.multiply(profile).sum(axis=1)).ravel()
    dot = (profile @ profile.transpose()).toarray()
    adj_sq = adj.multiply(adj)
    pair_sq = (adj_sq + adj_sq.transpose()).toarray()
    denom = np.clip(sq_norms[:, None] - pair_sq, 0.0, None)
    np.subtract(sq_norms[None, :], pair_sq, out=pair_sq)
    np.clip(pair_sq, 0.0, None, out=pair_sq)
    np.multiply(denom, pair_sq, out=denom)
    np.sqrt(denom, out=denom)
    sim = np.divide(dot, denom, out=np.zeros_like(dot), where=denom > 0.0)
    np.clip(sim, 0.0, 1.0, out=sim)
    np.fill_diagonal(sim, 1.0)

    return {
        "node_ids": node_ids,
        "node_labels": [node.get("label") or node["id"] for node in nodes],
        "measures": measures_labels,
        "note": (
            "Structural equivalence (Lorrain & White 1971): cosine similarity of each channel's "
            "weighted in + out tie profile, over third channels (the tie between the two channels "
            "compared is left out). 1.0 = identical neighbours with identical tie strengths; "
            "0 = no shared neighbours. Lower triangle; diagonal = 1 (self)."
        ),
        "cells_lower": _lower_triangle(sim, n),
    }


def _compute_behavioural_equivalence(
    graph_data: GraphData,
    measures_labels: "list[tuple[str, str]]",
) -> "dict | None":
    """Behavioural equivalence: Gower similarity of channels' behavioural-measure profiles.

    Features are the behavioural measures present in ``measures_labels`` (amplification,
    content and visual originality, diffusion lag, plus audience/activity volume — followers
    and message count; see ``BEHAVIOURAL_MEASURE_KEYS``). Each is put on a 0–1 scale:

    - a share (``BEHAVIOURAL_SHARE_KEYS``) is on one already and is compared as it is, so a
      share on which the channels hardly differ hardly tells them apart;
    - any other feature has no upper bound and is replaced by its rank among the channels
      that have a value (``BEHAVIOURAL_RANK_RULE``; Podani 1999). On its own scale one
      channel sets the range: an amplification factor in the hundreds beside a median under
      one leaves nearly every channel at the bottom of the scale, telling none from another.

    The similarity of two channels is Gower's (1971): ``1 − mean_k |x_ik − x_jk|`` over the
    features both have, in [0, 1]. A feature either lacks (e.g. diffusion lag without dated
    forwards) is left out of that pair's mean, as in Gower's coefficient; a value imputed to
    the median made the channels lacking it identical on it. A pair with no feature in common
    has no similarity (``None``), and neither has a pair whose only common features are the
    volumes (``BEHAVIOURAL_VOLUME_KEYS``) when a measure of behaviour was computed: a channel
    without a message in the analysis has nothing else, and its cells said how alike two
    audience sizes are under the name of behaviour. Unlike the cosine it replaces — which
    compares only the *direction* of the profiles — it reads 1 only when the features match.

    ``measures_present`` says which features each channel has (the page tells on how many a
    pair was compared) and ``color_range`` the similarities the heat map's colours run between
    (``BEHAVIOURAL_COLOUR_PERCENTILES``; absent when they do not differ).

    Returns None for fewer than two nodes or when no behavioural measure was computed.
    """
    nodes = graph_data["nodes"]
    n = len(nodes)
    # One feature per behavioural concept. A measure requested more than once (e.g. two DIFFUSIONLAG
    # windows) canonicalises to the same concept; keep the first instance so the matrix stays a
    # fixed per-concept profile rather than double-counting a doubled-up measure.
    behavioural = []
    _seen_behavioural: set[str] = set()
    for k, lbl in measures_labels:
        canon = canonical_measure_key(k)
        if canon in BEHAVIOURAL_MEASURE_KEYS and canon not in _seen_behavioural:
            _seen_behavioural.add(canon)
            behavioural.append((k, lbl))
    if n < 2 or not behavioural:
        return None

    keys = [k for k, _ in behavioural]
    m = len(keys)
    raw = np.full((n, m), np.nan, dtype=float)
    for i, node in enumerate(nodes):
        for j, key in enumerate(keys):
            val = node.get(key)
            if val is not None:
                raw[i, j] = float(val)
    present = ~np.isnan(raw)

    # Gower similarity: 1 − the mean absolute difference over the features both channels have.
    distance = np.zeros((n, n), dtype=float)
    shared = np.zeros((n, n), dtype=float)
    shared_behaviour = np.zeros((n, n), dtype=float)
    volumes = [canonical_measure_key(key) in BEHAVIOURAL_VOLUME_KEYS for key in keys]
    for j, key in enumerate(keys):
        has = present[:, j]
        if not has.any():
            continue
        column = np.zeros(n, dtype=float)
        if canonical_measure_key(key) in BEHAVIOURAL_SHARE_KEYS:
            column[has] = raw[has, j]
        else:
            ranks = rankdata(raw[has, j])  # tied channels share the mean of their ranks
            span = ranks.max() - ranks.min()
            column[has] = (ranks - ranks.min()) / span if span > 0 else 0.0
        both = has[:, None] & has[None, :]
        distance += np.where(both, np.abs(column[:, None] - column[None, :]), 0.0)
        shared += both
        if not volumes[j]:
            shared_behaviour += both
    # With a measure of behaviour among the features, a pair is compared when it has one in common.
    comparable = shared_behaviour > 0 if not all(volumes) else shared > 0
    sim = np.full((n, n), np.nan, dtype=float)
    sim[comparable] = np.clip(1.0 - distance[comparable] / shared[comparable], 0.0, 1.0)
    np.fill_diagonal(sim, 1.0)

    result = {
        "node_ids": [node["id"] for node in nodes],
        "node_labels": [node.get("label") or node["id"] for node in nodes],
        "measures": behavioural,
        "measures_present": [[bool(flag) for flag in row] for row in present],
        "note": (
            "Behavioural equivalence: Gower similarity of channels' behavioural-measure profiles — 1 minus "
            "the mean absolute difference over the measures both channels have (a share compared as it is, "
            "any other measure by its rank among the channels). 1.0 = same behavioural fingerprint, "
            "regardless of network position. Lower triangle; diagonal = 1 (self)."
        ),
        "cells_lower": _lower_triangle(sim, n),
    }
    pairs = sim[np.tril_indices(n, -1)]
    pairs = pairs[~np.isnan(pairs)]
    if pairs.size:
        low, high = (round(float(v), 2) for v in np.percentile(pairs, BEHAVIOURAL_COLOUR_PERCENTILES))
        if high > low:
            result["color_range"] = [low, high]
            first, last = BEHAVIOURAL_COLOUR_PERCENTILES
            result["note"] += (
                f" The colours run between percentiles {first:g} and {last:g} of the similarities "
                f"({low:.2f} and {high:.2f}); a cell beyond them takes the end colour."
            )
    return result


def _compute_cross_tab(
    nodes: list[dict],
    strategy_rows: list[dict],
    strategy_key: str,
    pk_to_group: "dict[str, str]",
) -> "dict | None":
    """Cross-tabulation of an arbitrary node grouping vs. community groups.

    ``pk_to_group`` maps node id → its row-dimension label (an organisation name, or — for a
    label-group partition — its label in that group). Returns None when fewer than two distinct
    row labels are present in the graph. The returned dict has:
      ``orgs``           — sorted list of row labels (the grouping's values)
      ``communities``    — community labels in strategy_rows order (column labels)
      ``comm_colors``    — hex colour per community column
      ``pct_by_org``     — matrix[row_idx][comm_idx]: % of that row's nodes in the community
      ``pct_by_community``— matrix[row_idx][comm_idx]: % of that community's nodes from the row
    """
    # Each row has a "group" tuple of (id, count, label, hex_color).
    community_labels = [row["group"][2] for row in strategy_rows]
    if not community_labels:
        return None
    counts: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    org_names_seen: set[str] = set()
    for node in nodes:
        org_name = pk_to_group.get(node["id"])
        if org_name is None:
            continue
        comm_label = (node.get("communities") or {}).get(strategy_key)
        if comm_label is None:
            continue
        counts[org_name][comm_label] += 1
        org_names_seen.add(org_name)
    if len(org_names_seen) < 2:
        return None
    orgs = sorted(org_names_seen)
    org_totals = {org: sum(counts[org][c] for c in community_labels) for org in orgs}
    comm_totals = {c: sum(counts[org][c] for org in orgs) for c in community_labels}
    comm_colors = {row["group"][2]: row["group"][3] for row in strategy_rows}
    pct_by_org: list[list[float | None]] = []
    pct_by_community: list[list[float | None]] = []
    for org in orgs:
        row_by_org: list[float | None] = []
        row_by_comm: list[float | None] = []
        for comm in community_labels:
            cnt = counts[org][comm]
            row_by_org.append(round(cnt / org_totals[org] * 100, 1) if org_totals[org] else None)
            row_by_comm.append(round(cnt / comm_totals[comm] * 100, 1) if comm_totals[comm] else None)
        pct_by_org.append(row_by_org)
        pct_by_community.append(row_by_comm)
    return {
        "orgs": orgs,
        "communities": community_labels,
        "comm_colors": [comm_colors.get(c, "#cccccc") for c in community_labels],
        "pct_by_org": pct_by_org,
        "pct_by_community": pct_by_community,
    }


def _modularity_partition(mod_graph: "nx.DiGraph | nx.Graph", label_to_nodes: dict[str, set[str]]) -> list[set[str]]:
    """The communities of ``label_to_nodes`` completed into a partition of ``mod_graph``'s nodes.

    A partition may leave nodes unassigned — a label-group partition has no label for dead
    leaves, environment nodes or unlabelled channels, and LEIDEN_TEMPORAL's full-range plurality
    has none for a channel absent from every year slice — and ``nx.community.modularity``
    rejects anything that is not an exact partition. Each unassigned node therefore counts as a
    singleton community, the standard convention: it keeps its degree in the null model and its
    edges count as between-community edges, for the directed and undirected variants alike.
    """
    nodes = set(mod_graph)
    communities = [members & nodes for members in label_to_nodes.values()]
    assigned = set().union(*communities)
    communities = [members for members in communities if members]
    communities.extend({node} for node in mod_graph if node not in assigned)
    return communities


def _null_modularities(
    graph: nx.DiGraph,
    *,
    directed: bool,
    optimiser: str = "leiden",
    samples: int = MODULARITY_NULL_SAMPLES,
    seed: int = MODULARITY_NULL_SEED,
) -> tuple[float | None, list[float]]:
    """The two sides of the modularity significance test: the best modularity ``optimiser`` reaches on ``graph``
    and on ``MODULARITY_NULL_SAMPLES`` random versions of it (``samples`` and ``seed`` are the analysis' own
    unless ``network.calibration`` runs the test on many graphs with fewer random versions each).

    Each random graph keeps every channel's in/out-degree, its mutual and one-way ties, its own weights and how
    it deals them among more and less cited channels (:data:`MODULARITY_NULL_RULE`,
    :func:`network.robustness.null_model.rewire_profile_preserving`) but no group structure. Every modularity,
    the data's included, is the best of ``MODULARITY_NULL_RUNS`` seeded runs of the optimiser the tested
    partition came from (:data:`MODULARITY_TEST_STATISTIC`): Leiden, directed or on the undirected projection,
    or ``"louvain"`` (undirected). ``(None, [])`` when the graph is too small to rewire (fewer than 3 nodes or
    2 edges).
    """
    if graph.number_of_nodes() < 3 or graph.number_of_edges() < 2:
        return None, []
    base = nx.DiGraph()
    base.add_nodes_from(graph.nodes())
    base.add_weighted_edges_from((u, v, float(data.get("weight", 1.0))) for u, v, data in graph.edges(data=True))
    rng = np.random.default_rng(seed)

    def best(tested: nx.DiGraph) -> float:
        if optimiser == "louvain":
            return best_louvain_modularity(tested, runs=MODULARITY_NULL_RUNS)
        return best_modularity(tested, directed=directed, runs=MODULARITY_NULL_RUNS)

    return best(base), [best(rewire_profile_preserving(base, weight="weight", rng=rng)) for _ in range(samples)]


def hand_out_modularity_tests(
    pool: Any, strategies: list[str], graph: nx.DiGraph, detection_graph: "nx.DiGraph | None" = None
) -> dict[tuple[int, bool, str], Any]:
    """Hand the modularity tests of ``strategies`` to the worker processes of ``pool`` (``network.workers``):
    the ``null_cache`` to give :func:`compute_community_metrics`, holding a task where the result would be.

    A test is about the graph, not about a partition (:func:`_modularity_significance`), so it can start
    before the detections end; each task is :func:`_null_modularities` as the metrics would call it, on the
    graph the strategy is reported on and with the same seed. One test per graph, objective and optimiser,
    as in a run in one process."""
    tested_graph = graph if detection_graph is None else detection_graph
    cache: dict[tuple[int, bool, str], Any] = {}
    for strategy_key in strategies:
        canonical = canonical_strategy_key(strategy_key)
        if canonical not in MODULARITY_SIGNIFICANCE_STRATEGIES:
            continue
        directed = canonical not in UNDIRECTED_BASIS_STRATEGIES
        optimiser = "louvain" if canonical == "louvain" else "leiden"
        key = (id(tested_graph), directed, optimiser)
        if key not in cache:
            cache[key] = pool.submit(_null_modularities, tested_graph, directed=directed, optimiser=optimiser)
    return cache


#: The keys :func:`_modularity_significance` returns, ``None`` each when the graph cannot be tested.
MODULARITY_SIGNIFICANCE_KEYS = (
    "modularity_tested",
    "modularity_null_mean",
    "modularity_null_sd",
    "modularity_excess",
    "modularity_z",
    "modularity_z_se",
    "modularity_p",
)


def _modularity_significance(
    graph: nx.DiGraph,
    *,
    directed: bool,
    cache: "dict[tuple[int, bool, str], tuple[float | None, list[float]]]",
    optimiser: str = "leiden",
    samples: int = MODULARITY_NULL_SAMPLES,
    seed: int = MODULARITY_NULL_SEED,
) -> dict[str, float | None]:
    """How far a graph's best modularity exceeds what random graphs with the same habits can be made to reach.

    Sparse, tree-like graphs score high modularity even without community structure — random graphs with
    the degrees of a real network routinely reach 0.3–0.8 (Guimerà, Sales-Pardo & Amaral 2004) — so a raw Q
    says little on its own. The best modularity ``optimiser`` finds on ``graph`` (``modularity_tested``) is set
    against the null distribution of the best it finds on random versions of ``graph`` that keep its degrees,
    reciprocity and weights (:func:`_null_modularities`, computed once per graph, objective and optimiser and
    cached):

    - ``modularity_null_mean`` / ``modularity_null_sd`` — that distribution;
    - ``modularity_excess`` = tested − mean, the size of the effect in modularity units: steady from one set
      of random graphs to the next (its standard error is sd / √K);
    - ``modularity_z`` = excess / sd, with ``modularity_z_se`` its standard error, √(1/K + z² / (2(K − 1))):
      the sd is itself estimated from K graphs, so a large z is known to about z / √(2K) only;
    - ``modularity_p`` the one-sided add-one Monte-Carlo p-value (#null ≥ tested + 1) / (K + 1), a random
      graph that reaches the tested value but for its last decimals counting as reaching it
      (``null_model.upper_p``).

    Run only for the modularity-maximising strategies (``MODULARITY_SIGNIFICANCE_STRATEGIES``). The test is
    about the graph, with one optimiser effort on both sides: the reported partition's own modularity, the
    best of many more runs, is not what is compared.
    """
    key = (id(graph), directed, optimiser)
    if key not in cache:
        cache[key] = _null_modularities(graph, directed=directed, optimiser=optimiser, samples=samples, seed=seed)
    elif not isinstance(cache[key], tuple):
        cache[key] = cache[key].result()  # handed to a worker process (hand_out_modularity_tests)
    tested, null = cache[key]
    if tested is None or not null:
        return dict.fromkeys(MODULARITY_SIGNIFICANCE_KEYS)
    z, mean, sd = z_score(tested, null)
    samples = len(null)
    testable = bool(np.isfinite(z))
    return {
        "modularity_tested": round(tested, 6),
        "modularity_null_mean": round(mean, 6),
        "modularity_null_sd": round(sd, 6),
        "modularity_excess": round(tested - mean, 6),
        "modularity_z": round(z, 2) if testable else None,
        "modularity_z_se": round(float(np.sqrt(1 / samples + z * z / (2 * (samples - 1)))), 2) if testable else None,
        "modularity_p": round(upper_p(tested, null), 4),
    }


def _group_flows(graph: nx.DiGraph, node_to_community: dict[str, str], order: list[str]) -> dict[str, Any]:
    """Who cites whom between the groups of one partition, in ties, and what chance gives (:data:`GROUP_FLOW_RULE`).

    ``order`` lists the groups (their labels); a tie with an endpoint in no listed group still counts in the
    other endpoint's totals. Returns ``labels`` (= ``order``), ``observed`` (ties from row group to column
    group), ``expected`` (sent × received / all ties) and, per group, ``sent`` and ``received`` (ties to and
    from channels outside the group). Self-citations are left out throughout.
    """
    index = {label: position for position, label in enumerate(order)}
    size = len(order)
    observed = np.zeros((size, size))
    out_total = np.zeros(size)
    in_total = np.zeros(size)
    ties = 0
    for source, target in graph.edges():
        if source == target:
            continue
        ties += 1
        row = index.get(node_to_community.get(source, ""))
        column = index.get(node_to_community.get(target, ""))
        if row is not None:
            out_total[row] += 1
        if column is not None:
            in_total[column] += 1
        if row is not None and column is not None:
            observed[row, column] += 1
    expected = np.outer(out_total, in_total) / ties if ties else np.zeros((size, size))
    inside = np.diag(observed)
    return {
        "labels": list(order),
        "observed": observed,
        "expected": expected,
        "sent": out_total - inside,
        "received": in_total - inside,
    }


def _flow_metrics(flows: dict[str, Any], position: int) -> dict[str, Any]:
    """One group's reading of :func:`_group_flows`: ``ties_received`` from and ``ties_sent`` to the other
    channels, ``citation_balance`` = (received − sent) / (received + sent) — +1 a group only cited by the
    others, −1 one that only cites them, ``None`` without a tie across its boundary — and ``cohesion`` = ties
    inside ÷ the ties inside its channels' degrees give by chance (``None`` when chance gives none)."""
    received, sent = int(flows["received"][position]), int(flows["sent"][position])
    expected = float(flows["expected"][position, position])
    return {
        "ties_received": received,
        "ties_sent": sent,
        "citation_balance": round((received - sent) / (received + sent), 4) if received + sent else None,
        "cohesion": round(float(flows["observed"][position, position]) / expected, 4) if expected > 0 else None,
    }


def _compute_strategy_entry(
    strategy_key: str,
    strategy_data: dict[str, Any],
    graph_data: GraphData,
    graph: nx.DiGraph,
    id_to_node: dict[str, dict],
    pk_to_org: dict[str, str],
    label_group_labels: "dict[str, str] | None" = None,
    detection_graph: "nx.DiGraph | None" = None,
    null_cache: "dict[tuple[int, bool, str], tuple[float | None, list[float]]] | None" = None,
    primary_group: "tuple[str, str] | None" = None,
) -> dict[str, Any]:
    """Compute metrics for a single community-detection strategy.

    ``primary_group`` — ``(partition key, name)`` of the primary label group, whose labels ``pk_to_org`` holds.

    ``detection_graph`` is the graph community detection actually ran on when it differs from
    ``graph`` — the disparity-filtered backbone under ``--community-backbone-alpha``. Reported
    modularity (headline + per-community contributions) is computed against it so the number
    describes the objective the algorithms optimised; every other metric keeps describing the
    full graph. Manual label-group partitions are not detections, so their modularity stays on
    the full graph.

    For the modularity-maximising strategies the graph's best modularity is also tested against random graphs
    with the same degrees, reciprocity and weights (:func:`_modularity_significance`; ``null_cache`` shares
    the random graphs across strategies).

    A best-of-N strategy also carries what its seeded fits left on ``graph.graph[COMMUNITY_STABILITY_KEY]``
    (:func:`network.community.write_assignment_stability`): each community's ``stability`` among its row
    metrics — its mean Jaccard similarity with the most similar community of each other fit — and the fit
    summary as ``fit`` on the entry. Absent for a deterministic strategy.
    """
    label_to_nodes: dict[str, set[str]] = defaultdict(set)
    for node in graph_data["nodes"]:
        lbl = (node.get("communities") or {}).get(strategy_key)
        if lbl is not None:
            label_to_nodes[lbl].add(node["id"])

    # Report modularity against the projection the strategy was optimised on:
    # the undirected W+Wᵀ graph for undirected-basis strategies, the directed
    # graph otherwise — of the graph detection ran on (the backbone when one was
    # used). Computed once per strategy and reused for the per-community
    # contributions so they stay consistent with the overall value.
    is_labelgroup = strategy_key in (label_group_labels or {})
    det_graph = graph if (detection_graph is None or is_labelgroup) else detection_graph
    undirected_basis = canonical_strategy_key(strategy_key) in UNDIRECTED_BASIS_STRATEGIES
    mod_graph: "nx.DiGraph | nx.Graph" = to_undirected_sum(det_graph) if undirected_basis else det_graph
    dead_leaves = dead_leaf_ids(graph)
    fit_stability = (graph.graph.get(COMMUNITY_STABILITY_KEY) or {}).get(strategy_key) or {}
    community_stability = fit_stability.get("communities") or {}
    group_labels = [str(group[2]) for group in strategy_data["groups"]]
    flows = _group_flows(
        graph, {node: str(label) for label, nodes in label_to_nodes.items() for node in nodes}, group_labels
    )
    residual_expected = not is_labelgroup and merges_isolated(canonical_strategy_key(strategy_key))
    singles_apart = not is_labelgroup and sets_single_channels_apart(canonical_strategy_key(strategy_key))

    rows = []
    for position, group in enumerate(strategy_data["groups"]):
        community_id, _count, label, _hex_color = group
        nodes_set = label_to_nodes.get(str(label), set())
        metrics = (
            _subgraph_metrics(nodes_set, graph, mod_graph, dead_leaves)
            if nodes_set
            else {
                "internal_edges": 0,
                "external_edges": 0,
                "ei_index": None,
                "density": 0.0,
                "reciprocity": 0.0,
                "avg_clustering": None,
                "avg_path_length": None,
                "diameter": None,
                "modularity_contribution": None,
            }
        )
        # ``no_tie`` marks a channel without a tie in the graph the detection ran on: the consensus matrix page
        # leaves it out, as the consensus clustering and the partition comparisons do (it sits in the shared
        # residual community of every method, which would read as unanimous agreement).
        channels = sorted(
            (
                {
                    "pk": nid,
                    "label": id_to_node[nid].get("label") or nid,
                    "url": id_to_node[nid].get("url") or "",
                    **({} if nid in det_graph and has_tie(det_graph, nid) else {"no_tie": True}),
                }
                for nid in nodes_set
                if nid in id_to_node
            ),
            key=lambda c: c["label"].lower(),
        )
        if fit_stability:
            # None for the residual community of the channels without a tie: the fits are not compared on them.
            metrics["stability"] = community_stability.get(int(community_id)) if str(community_id).isdigit() else None
        metrics.update(_flow_metrics(flows, position))
        row = {"group": group, "node_count": len(nodes_set), "metrics": metrics, "channels": channels}
        # The groups that are not communities, shown apart (``community.groups_apart``): the group a merging
        # detector put its channels without a tie in, and a channel alone in its group.
        if residual_expected and channels and all(channel.get("no_tie") for channel in channels):
            row["residual"] = True
        elif singles_apart and len(nodes_set) == 1:
            row["single"] = True
        rows.append(row)

    modularity = None
    if label_to_nodes:
        with _swallow_metric(f"modularity (strategy {strategy_key})", ValueError):
            modularity = nx.community.modularity(
                mod_graph,
                _modularity_partition(mod_graph, label_to_nodes),
                weight="weight",
                resolution=MODULARITY_RESOLUTION,
            )

    # ── Inter-community edge ratio ────────────────────────────────────────────
    # Fraction of all directed edges whose source and target belong to different
    # communities (or are unassigned).  High = fragmented; low = cohesive.
    total_edges = graph.number_of_edges()
    inter_community_edge_ratio: float | None = None
    if total_edges > 0 and label_to_nodes:
        node_to_community: dict[str, str] = {}
        for lbl, nodes in label_to_nodes.items():
            for nd in nodes:
                node_to_community[nd] = str(lbl)
        # An unassigned endpoint (no label in this partition) must make the edge
        # *crossing*, per the comment above. Default each missing node to a per-node
        # tuple sentinel: it never equals a real (string) community label, and two
        # distinct unassigned endpoints still compare unequal (whereas `None != None`
        # would wrongly count a both-unassigned edge as intra-community).
        cross = sum(
            1 for u, v in graph.edges() if node_to_community.get(u, ("", u)) != node_to_community.get(v, ("", v))
        )
        inter_community_edge_ratio = round(cross / total_edges, 4)

    # ── Mean E-I index (weighted by community connection volume) ─────────────
    mean_ei_index: float | None = None
    ei_weights = [
        (row["metrics"]["ei_index"], row["metrics"]["internal_edges"] + row["metrics"]["external_edges"])
        for row in rows
        if row["metrics"].get("ei_index") is not None
    ]
    if ei_weights:
        total_w = sum(w for _, w in ei_weights)
        if total_w > 0:
            mean_ei_index = round(sum(ei * w for ei, w in ei_weights) / total_w, 4)

    entry: dict[str, Any] = {
        "modularity": modularity,
        "inter_community_edge_ratio": inter_community_edge_ratio,
        "mean_ei_index": mean_ei_index,
        "rows": rows,
    }
    if fit_stability.get("fit"):
        entry["fit"] = fit_stability["fit"]
    # Who cites whom between the groups, against chance: for the detected partitions only (a label group's
    # flows are in the network table, with a test, which a partition fitted on these ties cannot have). The
    # groups that are not communities are left out: the one without ties, and the single channels, whose ties
    # are in their own rows.
    if not is_labelgroup:
        kept = [position for position, row in enumerate(rows) if not row.get("residual") and not row.get("single")]
        if len(kept) >= 2:
            entry["flows"] = {
                "labels": [group_labels[position] for position in kept],
                "observed": flows["observed"][np.ix_(kept, kept)].astype(int).tolist(),
                "expected": np.round(flows["expected"][np.ix_(kept, kept)], 3).tolist(),
            }
    if modularity is not None and canonical_strategy_key(strategy_key) in MODULARITY_SIGNIFICANCE_STRATEGIES:
        with _swallow_metric(f"modularity significance (strategy {strategy_key})", ValueError):
            entry.update(
                _modularity_significance(
                    det_graph,
                    directed=not undirected_basis,
                    cache=null_cache if null_cache is not None else {},
                    optimiser="louvain" if canonical_strategy_key(strategy_key) == "louvain" else "leiden",
                )
            )
    # Distribution cross-tabs shown under the strategy table: the primary label group first (under its
    # own name), then one per label-group partition (Area, Nation, …) so the analyst sees how this
    # strategy's communities overlap each grouping. Skipped for the label-group partitions themselves —
    # cross-tabbing a label partition against the primary-group labels (or another label partition) is
    # uninformative. A primary group that is itself among the selected partitions is tabulated once.
    label_group_labels = label_group_labels or {}
    primary_key, primary_name = primary_group or ("", "")
    if strategy_key not in label_group_labels:
        cross_tabs: list[dict] = []
        if pk_to_org and primary_key not in label_group_labels:
            org_ct = _compute_cross_tab(graph_data["nodes"], rows, strategy_key, pk_to_org)
            if org_ct is not None:
                org_ct["label"] = org_ct["label_lc"] = primary_name or "Label"
                cross_tabs.append(org_ct)
        for lg_key, lg_name in label_group_labels.items():
            pk_to_label = {
                node["id"]: label
                for node in graph_data["nodes"]
                if (label := (node.get("communities") or {}).get(lg_key)) is not None
            }
            lg_ct = _compute_cross_tab(graph_data["nodes"], rows, strategy_key, pk_to_label)
            if lg_ct is not None:
                lg_ct["label"], lg_ct["label_lc"] = lg_name, lg_name
                cross_tabs.append(lg_ct)
        if cross_tabs:
            entry["cross_tabs"] = cross_tabs
    return entry


def compute_community_metrics(
    graph_data: GraphData,
    communities_data: dict[str, Any],
    graph: nx.DiGraph,
    strategies: list[str],
    measures_labels: "list[tuple[str, str]] | None" = None,
    status_callback: "Callable[[str], None] | None" = None,
    channel_qs: "QuerySet | None" = None,
    start_date: datetime.date | None = None,
    end_date: datetime.date | None = None,
    selected_network_groups: "frozenset[str] | None" = None,
    detection_graph: "nx.DiGraph | None" = None,
    environment_depth: int | None = None,
    null_cache: "dict[tuple[int, bool, str], Any] | None" = None,
    label_mixing_handed: "Any | None" = None,
) -> CommunityTableData:
    """Pre-compute all structural metrics needed for community table outputs.

    ``measures_labels`` is the list of (node_key, display_label) pairs returned by the
    apply_* functions; when provided, the centralisation of each centrality measure is computed.
    ``status_callback`` is called with a short label after each step completes
    so the caller can emit progress output between steps.
    ``channel_qs`` enables whole-network content originality and amplification ratio metrics.
    ``selected_network_groups`` restricts which whole-network stat groups are computed;
    ``None`` means all groups (backward-compatible default).
    ``detection_graph`` is the disparity-filtered backbone community detection ran on when
    ``--community-backbone-alpha`` was set; reported modularity for the algorithmic strategies
    is computed against it (see ``_compute_strategy_entry``). ``None`` = detection ran on
    ``graph`` itself.
    """

    def _grp(key: str) -> bool:
        return selected_network_groups is None or key in selected_network_groups

    network_summary = _network_summary(graph, selected_network_groups)

    centralizations: dict[str, tuple[float | None, str]] = {}
    if _grp("CENTRALIZATION") and measures_labels:
        for key, label in measures_labels:
            # A centralisation is only meaningful for genuine centrality
            # indices; skip audience/activity attributes, local coefficients, and
            # behavioural metrics (see CENTRALITY_MEASURE_KEYS). canonical_measure_key strips a
            # parameter suffix so a parameterised instance still qualifies.
            if canonical_measure_key(key) not in CENTRALITY_MEASURE_KEYS:
                continue
            values = [node[key] for node in graph_data["nodes"] if key in node]
            centralizations[key] = (_centralization(values, key), label)
    network_summary["centralizations"] = centralizations

    if _grp("CENTRALIZATION"):
        constraint_vals = [
            node["burt_constraint"] for node in graph_data["nodes"] if node.get("burt_constraint") is not None
        ]
        network_summary["mean_burt_constraint"] = (
            sum(constraint_vals) / len(constraint_vals) if constraint_vals else None
        )
    else:
        network_summary["mean_burt_constraint"] = None

    # ── Significance against random graphs (opt-in: never implied by a None / ALL selection) ──
    if selected_network_groups is not None and "SIGNIFICANCE" in selected_network_groups:
        network_summary["significance"] = network_significance(
            graph,
            dead_leaf_ids(graph),
            statistics=tie_statistics,
            centralization=_centralization,
            selected_groups=selected_network_groups,
            centrality_keys=list(centralizations) if _grp("CENTRALIZATION") else [],
        )

    # ── Homophily by label group: assortativity, inbreeding homophily, label flows ──
    label_mixing: dict[str, Any] | None = None
    if _grp("HOMOPHILY"):
        label_mixing = compute_label_mixing(graph, handed=label_mixing_handed)
        network_summary["homophily"] = [
            {
                "group": group["group"],
                "key": group["key"],
                "assortativity": group["assortativity"],
                "ei_index": group["ei_index"],
            }
            for group in label_mixing["groups"]
        ]

    pk_to_org: dict[str, str] = {}
    if channel_qs is not None:
        if _grp("CONTENT"):
            network_summary.update(_network_content_metrics(channel_qs, start_date, end_date, environment_depth))
        type_counts = _count_channel_types(channel_qs)
        types_present = {k: v for k, v in type_counts.items() if v > 0}
        if len(types_present) > 1:
            network_summary["channel_type_counts"] = types_present
        pk_to_org = {node["id"]: node["organization"] for node in graph_data["nodes"] if node.get("organization")}
    result: CommunityTableData = {"network_summary": network_summary, "strategies": {}}
    if label_mixing is not None:
        result["label_mixing"] = label_mixing
    id_to_node: dict[str, dict] = {node["id"]: node for node in graph_data["nodes"]}
    # Label-group partitions selected in this run, keyed by partition key → display name. Each becomes
    # an extra "<group> × community distribution" cross-tab under every non-label-group strategy table.
    strategy_set = set(strategies)
    label_group_labels = {k: v for k, v in labelgroup_display_labels().items() if k in strategy_set}
    # The primary label group: its labels are every channel's "organization", tabulated under the group's name.
    primary = LabelGroup.objects.filter(is_primary=True).values_list("pk", "name").first()
    primary_group = (f"labelgroup{primary[0]}", primary[1]) if primary else None
    if status_callback:
        status_callback("network")
    # Random graphs behind the modularity significance, shared by every strategy reported on the same graph;
    # the caller's when it handed the tests to worker processes (hand_out_modularity_tests).
    null_cache = {} if null_cache is None else null_cache
    for strategy_key in strategies:
        strategy_data = communities_data.get(strategy_key)
        if not strategy_data:
            if status_callback:
                status_callback(strategy_key)
            continue
        result["strategies"][strategy_key] = _compute_strategy_entry(
            strategy_key,
            strategy_data,
            graph_data,
            graph,
            id_to_node,
            pk_to_org,
            label_group_labels,
            detection_graph,
            null_cache=null_cache,
            primary_group=primary_group,
        )
        if status_callback:
            status_callback(strategy_key)

    # ── Partition-comparison matrices ─────────────────────────────────────────────
    # Pairwise agreement between every community strategy and every label-group partition, under the
    # four indices in PARTITION_COMPARISON_METRICS (ARI, AMI, NMI, VI). Each pair is computed on the
    # nodes assigned by *both* partitions (their intersection); this matters for partitions that leave
    # some nodes unassigned — e.g. a label group only a subset of channels carry — whose unassigned
    # nodes are silently skipped for that pair but not for others. Channels without a tie in the graph
    # the detections ran on are left out for every pair (PARTITION_COMPARISON_NODE_RULE): each algorithm
    # parks them in one shared residual community, which would read as agreement. KCORE is a shell decomposition, not
    # a community detection, so partition-similarity against it is uninformative — dropped, matching
    # the consensus matrix. Label-group partitions are deliberately *kept*: validating detected
    # communities against the analyst's manual labels is exactly what these matrices are for.
    comparison_strategies = [s for s in strategies if s not in _COMPARISON_EXCLUDED_STRATEGIES]
    if len(comparison_strategies) >= 2:
        reference_graph = detection_graph if detection_graph is not None else graph
        node_comms: dict[str, dict[str, Any]] = {
            n["id"]: (n.get("communities") or {})
            for n in graph_data["nodes"]
            if n["id"] in reference_graph and has_tie(reference_graph, n["id"])
        }
        k = len(comparison_strategies)
        # Self-comparison is the identity: 1 for the similarity indices, 0 for the VI distance.
        matrices: dict[str, list[list[float | None]]] = {}
        for metric_key, _abbr, _name, is_distance in PARTITION_COMPARISON_METRICS:
            cells: list[list[float | None]] = [[None] * k for _ in range(k)]
            for i in range(k):
                cells[i][i] = 0.0 if is_distance else 1.0
            matrices[metric_key] = cells
        for i, sk_a in enumerate(comparison_strategies):
            for j in range(i + 1, k):
                sk_b = comparison_strategies[j]
                pairs = [
                    (comms[sk_a], comms[sk_b])
                    for comms in node_comms.values()
                    if comms.get(sk_a) is not None and comms.get(sk_b) is not None
                ]
                scores = _compare_partitions([p[0] for p in pairs], [p[1] for p in pairs]) if pairs else None
                for metric_key, _abbr, _name, _is_distance in PARTITION_COMPARISON_METRICS:
                    v = scores[metric_key] if scores else None
                    matrices[metric_key][i][j] = v
                    matrices[metric_key][j][i] = v
        result["partition_comparison"] = {"strategies": comparison_strategies, "metrics": matrices}

    return result


_CHANNEL_TYPE_LABELS: dict[str, str] = {
    "CHANNEL": "Broadcast channels",
    "GROUP": "Groups",
    "USER": "User accounts",
}

# Maps display group labels (used in row tuples) to network stat group keys.
_DISPLAY_GROUP_TO_KEY: dict[str, str] = {
    "Size": "SIZE",
    "Transitivity & paths": "PATHS",
    "Cohesion": "COHESION",
    "Component structure": "COMPONENTS",
    "Degree correlation": "DEGCORRELATION",
    "Centralisation": "CENTRALIZATION",
    "Content": "CONTENT",
    "Homophily": "HOMOPHILY",
}

#: The baselines a whole-network row can be tested against, in column order: the three random-graph nulls of
#: :mod:`network.network_nulls` and the label permutation behind the homophily rows (:mod:`network.label_mixing`).
SIGNIFICANCE_COLUMNS: tuple[tuple[str, str], ...] = (
    *NULL_LABELS.items(),
    ("label_permutation", "vs label permutation"),
)

type SummaryRow = tuple[str, Any, str, "dict[str, dict[str, Any]] | None"]


def _permutation_test(test: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {"label_permutation": {"mean": test.get("null_mean"), "z": test.get("z"), "p": test.get("p")}}


def network_summary_rows(summary: dict[str, Any]) -> list[SummaryRow]:
    """Return ``(label, value, group, significance)`` rows for whole-network metrics.

    ``significance`` is ``None``, or ``{baseline: {"mean", "z", "p"} | {"fixed": True}}`` keyed by the
    :data:`SIGNIFICANCE_COLUMNS` keys: the random-graph tests of the ``SIGNIFICANCE`` group for the tie
    statistics, the label-permutation test for the homophily rows.

    Rows belonging to groups absent from ``summary["_selected_groups"]`` are
    omitted.  When ``_selected_groups`` is absent or ``None`` all rows are returned.
    """
    sel: "frozenset[str] | None" = summary.get("_selected_groups")
    tests: dict[str, dict[str, Any]] = summary.get("significance") or {}

    def _include(display_group: str) -> bool:
        if sel is None:
            return True
        return _DISPLAY_GROUP_TO_KEY.get(display_group) in sel

    rows: list[SummaryRow] = []

    def _row(label: str, value: Any, group: str, stat: str | None = None) -> None:
        rows.append((label, value, group, tests.get(stat) if stat else None))

    path_marker = " †" if not summary["path_on_full"] else ""
    scc_has_directed = summary.get("avg_path_length_directed") is not None
    scc_path_marker = " ‡" if (scc_has_directed and not summary.get("scc_path_on_full", True)) else ""
    if _include("Size"):
        _row("Channels", summary["n"], "Size")
        for type_name, count in summary.get("channel_type_counts", {}).items():
            _row(_CHANNEL_TYPE_LABELS.get(type_name, type_name), count, "Size")
        if summary.get("dead_leaves"):
            # Their own citations are never read: reciprocity, clustering, transitivity, out-degree CV and
            # assortativity describe the other channels (DEAD_LEAF_STATS_RULE).
            _row("Dead leaves (own citations not observed)", summary["dead_leaves"], "Size")
        _row("Ties", summary["e"], "Size")
        _row("Ties per channel", round(summary["e"] / summary["n"], 4) if summary["n"] else None, "Size")
        _row("Density (0–1)", summary["density"], "Size")
    if _include("Transitivity & paths"):
        _row("Reciprocity (0–1)", summary["reciprocity"], "Transitivity & paths", "reciprocity")
        _row("Mean clustering (0–1)", summary["avg_clustering"], "Transitivity & paths", "avg_clustering")
        _row(f"Mean path length{path_marker}", summary["avg_path_length"], "Transitivity & paths")
        _row(f"Diameter{path_marker}", summary["diameter"], "Transitivity & paths")
        _row(
            f"Directed mean path length{scc_path_marker}",
            summary.get("avg_path_length_directed"),
            "Transitivity & paths",
        )
        _row(f"Directed diameter{scc_path_marker}", summary.get("diameter_directed"), "Transitivity & paths")
    if _include("Cohesion"):
        _row("Transitivity (0–1)", summary.get("transitivity"), "Cohesion", "transitivity")
        _row("Global efficiency (0–1)", summary.get("global_efficiency"), "Cohesion")
        _row(f"Algebraic connectivity{path_marker}", summary.get("algebraic_connectivity"), "Cohesion")
        _row("In-degree CV", summary.get("in_degree_cv"), "Cohesion", "in_degree_cv")
        _row("Out-degree CV", summary.get("out_degree_cv"), "Cohesion", "out_degree_cv")
    if _include("Component structure"):
        _row("Weakly connected components", summary["wcc_count"], "Component structure")
        _row(
            "Largest weakly connected component, share (0–1)",
            summary["wcc_fraction"],
            "Component structure",
            "wcc_fraction",
        )
        _row("Strongly connected components", summary["scc_count"], "Component structure")
        _row(
            "Largest strongly connected component, share (0–1)",
            summary["scc_fraction"],
            "Component structure",
            "scc_fraction",
        )
    if _include("Degree correlation"):
        for assort_key, assort_label in [
            ("in_in", "Assortativity in→in (−1–1)"),
            ("in_out", "Assortativity in→out (−1–1)"),
            ("out_in", "Assortativity out→in (−1–1)"),
            ("out_out", "Assortativity out→out (−1–1)"),
        ]:
            _row(
                assort_label,
                summary.get("assortativity", {}).get(assort_key),
                "Degree correlation",
                f"assortativity.{assort_key}",
            )
    if _include("Centralisation"):
        if summary.get("mean_burt_constraint") is not None:
            _row("Mean Burt's constraint (~0–1)", summary["mean_burt_constraint"], "Centralisation")
        for key, (c_val, c_label) in summary.get("centralizations", {}).items():
            # The degree centralities get Freeman's index; PageRank and HITS, which have no established
            # maximum, are read against the top score observed. See _centralization.
            how = (
                CENTRALIZATION_FREEMAN_NOTE
                if canonical_measure_key(key) in FREEMAN_CENTRALIZATION_KEYS
                else CENTRALIZATION_TOP_SCORE_NOTE
            )
            _row(f"{c_label} centralisation ({how}, 0–1)", c_val, "Centralisation", f"centralization.{key}")
    if _include("Content"):
        if summary.get("network_originality") is not None:
            _row("Content originality (0–1)", summary["network_originality"], "Content")
        if summary.get("network_amplification") is not None:
            _row("Amplification ratio", summary["network_amplification"], "Content")
    if _include("Homophily"):
        # One block per partition label group, tested against label permutations (network.label_mixing).
        for group in summary.get("homophily") or []:
            name = group["group"]
            for unit in ("ties", "citations"):
                test = group["assortativity"][unit]
                rows.append(
                    (f"{name}: assortativity r, {unit} (−1–1)", test["value"], "Homophily", _permutation_test(test))
                )
            test = group["ei_index"]
            rows.append(
                (f"{name}: E-I index, labelled ties (−1–1)", test["value"], "Homophily", _permutation_test(test))
            )
    return rows
