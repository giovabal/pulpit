"""Label mixing: homophily and citation flows between the labels of each partition label group.

For every *partition* label group (Nation, Continent, …) the analyst's labels are set against the
citation ties between the channels that carry them, and every p-value comes from one null: **label
permutation** — the labels are shuffled over the labelled channels while the graph stays fixed (the
node-label permutation of the quadratic assignment procedure; Hubert & Schultz 1976; Krackhardt 1988;
also the permutation test UCINET runs on the E-I index, which Krackhardt & Stern 1988 define without a test
or an expected value). Group sizes and the whole tie structure
are preserved, so every citation of a channel moves with it, and the test asks only whether *which
label a channel carries* predicts whom it cites.

Per group:

* **Nominal assortativity** *r* (Newman 2003, directed form) on ties and on citations — 1 = every tie
  stays inside its label, 0 = labels unrelated to ties, negative = ties prefer other labels.
* **E-I index** over labelled ties (Krackhardt & Stern 1988) next to its permutation expectation — the
  size-corrected reading: a large label is inward-looking under the null too.
* **Ties inside labels** next to the number the channels' degrees give (the diagonal of the flow matrix
  below, taken together), with the same test as the flows: the reading of the E-I index that also discounts
  how active and how cited each label's channels are.

Per label:

* **Inbreeding homophily** ``IH = (H − w) / (1 − w)`` (Coleman 1958; Currarini, Jackson & Pin 2009),
  where ``H`` is the share of the label's sent (``out``) or received (``in``) ties that stay inside it
  and ``w = (n − 1) / (N − 1)`` the share expected when partners are chosen regardless of label. A
  label holding half the channels has ``w ≈ 0.5``, so its raw internal share is discounted accordingly.
* **Net-exporter index** ``(cross-label received − given) / (received + given)``: positive = the
  label's channels are cited from other labels more than they cite them.
* **Out-of-scope share**: the share of the label's sent ties / citations that go to channels holding
  no label in the group, or to dead leaves (descriptive; not part of the null).

Per ordered label pair: the **flow matrix** of ties and citations. A shuffled labelling expects of a
pair of labels the ties their *sizes* give, whatever their channels do: a label of few, much-cited
channels then reads as sought after by every other, and a label of busy channels as fond of all. The
expected flows therefore come from random graphs in which every labelled channel keeps the ties it
sends and receives among the labelled channels (:func:`_flow_reference`), and the test is still label
permutation, of the flow's distance from that expectation (:class:`_FlowDeviation`): a flow is flagged
when the labels as they are put it further from what the channels' degrees give than shuffled labels
do. Benjamini–Hochberg control across the tested flows, a family read off the labels' sizes alone
(:func:`_tested_flows`).

A flow between two labels is read a second time, **among the ties that leave a label**. Every label's
ties are fixed, so those it keeps inside are missing from all its other flows: where half the ties stay
inside the labels, a flow between two of them starts well under what the degrees give, and reads as
avoidance. The second reading holds the ties inside each label where they are and redraws only which
other label a tie reaches (:func:`_leaving_reference`); its z is judged against the first reading's z
of the shuffled labellings, under which no label keeps to itself and the two readings are one.

Only observed channels enter (dead leaves' own citations are never read, so they could not be
permuted like the rest); self-loops are left out.
"""

import logging
from dataclasses import dataclass
from typing import Any, NamedTuple

from network.pages import PERIOD_HEADER
from network.parameters import FixedParameter
from network.robustness.null_model import bh_adjust, empirical_p, rewire_profile_preserving, z_score
from network.utils import citation_count, dead_leaf_ids

import networkx as nx
import numpy as np

logger = logging.getLogger(__name__)

#: Label permutations behind every p-value: the two-sided floor is 2/(K+1), low enough for the
#: Benjamini–Hochberg correction over a few hundred flow cells to reach q < 0.05.
LABEL_PERMUTATIONS = 10_000
#: Permutations evaluated per vectorised batch (capped further on very large graphs to bound memory).
LABEL_PERMUTATION_BATCH = 500
#: Upper bound on batch × ties, the size of the index array one batch builds.
_BATCH_CELLS = 4_000_000
#: Seed of the label permutations (each group draws from its own stream, seeded by this and its id).
LABEL_MIXING_SEED = 42
#: Labels with fewer channels get no inbreeding homophily: with one channel there is no partner inside.
HOMOPHILY_MIN_LABEL_SIZE = 2
#: A flow is tested when the sizes of its two labels alone would give it this many ties; a label's flow to
#: itself also when the label's channels make this many ordered pairs (three channels).
FLOW_MIN_TIES = 3
#: Random graphs behind the expected flows: the mean of a flow over them is known to its spread / √K, a
#: fourteenth of it with 200.
FLOW_REFERENCE_GRAPHS = 200
#: Decimals a flow's deviation is rounded to before it is compared with the permuted ones, so that two
#: labellings that are one and the same for a flow compare as equal whatever the order of the sums.
_DEVIATION_DECIMALS = 8

NODE_RULE = (
    "observed channels (dead leaves excluded) holding a label in the group; ties between two of them, "
    "self-loops excluded"
)
UNIT_RULE = (
    "ties = distinct citing → cited channel pairs; citations = the raw forwards + mentions (+ near-copies and "
    "image copies, when those edges are on) on them, whatever --edge-weight-strategy"
)
NULL_RULE = "labels shuffled over the labelled channels with the graph fixed (node-label permutation, QAP)"
FLOW_REFERENCE_RULE = (
    "random graphs in which every labelled channel sends and receives as many ties among the labelled channels "
    "as in the data, as many of them mutual, and keeps its own citation counts (the modularity test's rewiring, "
    "citations as weights)"
)
FLOW_TESTED_RULE = (
    "all ties × the ordered pairs of channels between the two labels / all ordered pairs of channels reaches the "
    "minimum; a label's flow to itself also when its channels make that many ordered pairs"
)
FLOW_LEAVING_RULE = (
    "random graphs as for the expected flows, in which every tie also keeps its status, inside a label or between "
    "two: every channel keeps the ties it sends inside its label and those it sends outside it, every label the "
    "ties inside it; expected = the mean of the flow over them, spread = its standard deviation over them; "
    "tested: the flows between two labels of the tested family that expect the minimum of ties in this reading too"
)
FLOW_DEVIATION_RULE = (
    "(ties − expected) / spread; expected = the mean over the random graphs; spread² = the sum over the pairs of "
    "channels of the flow of f × (1 − f), f the share of the random graphs in which the one cites the other, "
    "× (1 − the citing label's share of all ties sent) × (1 − the cited label's share of all ties received)"
)

_SOURCE = "network/label_mixing.py"

#: The values fixed in this module (``PARAMETERS.md``).
FIXED_PARAMETERS: tuple[FixedParameter, ...] = (
    FixedParameter(
        name="Label-mixing channels and ties",
        value=NODE_RULE,
        scope="homophily",
        affects="Which channels and ties the homophily statistics and the label flow matrices describe.",
        source=f"{_SOURCE}: NODE_RULE",
    ),
    FixedParameter(
        name="Label-mixing units",
        value=UNIT_RULE,
        scope="homophily",
        affects="Assortativity, inbreeding homophily and flows are reported on ties; assortativity and flows "
        "also on citations.",
        source=f"{_SOURCE}: UNIT_RULE",
    ),
    FixedParameter(
        name="Label-mixing null model",
        value=NULL_RULE,
        scope="homophily",
        affects="Every homophily p and q compares the data with these permutations, and so do the z and the "
        "expected value of assortativity and of the E-I index. The expected flows do not: see the random graphs.",
        source=f"{_SOURCE}: NULL_RULE",
        note="Hubert & Schultz (1976); Krackhardt (1988). The E-I index is Krackhardt & Stern's (1988), who give "
        "it no test: this permutation is the one UCINET runs on it (Hanneman & Riddle 2005).",
    ),
    FixedParameter(
        name="Label flows: random graphs",
        value=FLOW_REFERENCE_RULE,
        scope="homophily",
        affects="The expected ties and citations of a label → label flow are its mean over these graphs, so a "
        "flow is set against what its channels' own activity and popularity give, not against the labels' sizes.",
        source=f"{_SOURCE}: FLOW_REFERENCE_RULE",
        note="Under shuffled labels the expected flow follows the labels' sizes alone: on graphs wired by the "
        "degrees of a real corpus, with its labels, a test of the counts flagged a flow in nearly every one under two "
        "of its three label groups (validation/label_flows_null.py).",
    ),
    FixedParameter(
        name="Label flows: number of random graphs",
        value=FLOW_REFERENCE_GRAPHS,
        scope="homophily",
        affects="Random graphs behind the expected flows of each set of labelled channels (label groups covering "
        "the same channels share them).",
        source=f"{_SOURCE}: FLOW_REFERENCE_GRAPHS",
    ),
    FixedParameter(
        name="Label flows: tested deviation",
        value=FLOW_DEVIATION_RULE,
        scope="homophily",
        affects="The z of a flow. Its p is twice the share of shuffled labellings whose z, computed the same "
        "way, lies at least as far on the same side (add-one, at most 1); the z is never read against a normal "
        "curve.",
        source=f"{_SOURCE}: FLOW_DEVIATION_RULE",
        note="Pulpit's own construction. The spread formula stood within 11% of the spread across the random "
        "graphs for nine flows in ten on a real corpus, under a group of 37 labels (validation/label_flows_graphs.py).",
    ),
    FixedParameter(
        name="Label permutations",
        value=LABEL_PERMUTATIONS,
        scope="homophily",
        affects="Random relabellings per label group; the smallest two-sided p is 2/(K+1).",
        source=f"{_SOURCE}: LABEL_PERMUTATIONS",
        note="Add-one Monte-Carlo p-values (Phipson & Smyth 2010).",
    ),
    FixedParameter(
        name="Label permutation seed",
        value=LABEL_MIXING_SEED,
        scope="homophily",
        affects="Seeds the permutations (one stream per label group), so every p-value is reproducible.",
        source=f"{_SOURCE}: LABEL_MIXING_SEED",
    ),
    FixedParameter(
        name="Minimum label size for inbreeding homophily",
        value=HOMOPHILY_MIN_LABEL_SIZE,
        scope="homophily",
        affects="Labels with fewer channels report no inbreeding homophily (no partner can share the label).",
        source=f"{_SOURCE}: HOMOPHILY_MIN_LABEL_SIZE",
    ),
    FixedParameter(
        name="Label flows: among the ties that leave a label",
        value=FLOW_LEAVING_RULE,
        scope="homophily",
        affects="The second reading of a flow between two labels (expected ties, ratio, z, p and q marked "
        "'leaving'): the ties a label keeps inside are held where they are, so a flow is not read as low only "
        "because its labels keep to themselves. As many random graphs as for the expected flows, per label group.",
        source=f"{_SOURCE}: FLOW_LEAVING_RULE",
        note="Quasi-independence (Goodman 1968), with the degrees in place of equal odds and random graphs in "
        "place of a fitted table. The p of this z is the share of shuffled labellings whose flow lies as far "
        "from its own expected ties, in the first reading: under shuffled labels no label keeps to itself, and "
        "the two readings are one.",
    ),
    FixedParameter(
        name="Minimum ties for a tested flow",
        value=FLOW_MIN_TIES,
        scope="homophily",
        affects="A label → label flow is tested (p, BH q) only when the sizes of its two labels alone would give it "
        "this many ties, or, for a label's flow to itself, when the label holds three channels; the others are "
        "listed untested.",
        source=f"{_SOURCE}: FLOW_MIN_TIES",
        note="Benjamini & Hochberg (1995) over the tested flows of each group.",
    ),
    FixedParameter(
        name="Label flows: which are tested",
        value=FLOW_TESTED_RULE,
        scope="homophily",
        affects="The family of flows that share one Benjamini–Hochberg correction. It is read off the labels' "
        "sizes, which no shuffled labelling changes, never off the ties of the flow.",
        source=f"{_SOURCE}: FLOW_TESTED_RULE",
        note="Testing the flows whose observed or expected count reached the minimum flagged a flow in 7 to 10% "
        "of the graphs of a real corpus where none should be, under a group of 37 labels.",
    ),
)


def _assortativity(mixing: np.ndarray) -> float | None:
    """Newman's (2003) nominal assortativity of a directed mixing matrix (counts or weights)."""
    total = float(mixing.sum())
    if total <= 0:
        return None
    e = mixing / total
    ab = float(e.sum(axis=1) @ e.sum(axis=0))
    if ab >= 1.0:
        return None
    return (float(np.trace(e)) - ab) / (1.0 - ab)


def _batched_assortativity(mixing: np.ndarray) -> np.ndarray:
    """:func:`_assortativity` over a stack of mixing matrices of shape (B, L, L); NaN where undefined."""
    totals = mixing.sum(axis=(1, 2))
    with np.errstate(invalid="ignore", divide="ignore"):
        e = mixing / totals[:, None, None]
        ab = np.einsum("bi,bi->b", e.sum(axis=2), e.sum(axis=1))
        trace = np.trace(e, axis1=1, axis2=2)
        r = (trace - ab) / (1.0 - ab)
    r[(totals <= 0) | (ab >= 1.0)] = np.nan
    return r


def _ei(trace: np.ndarray | float, total: float) -> np.ndarray | float:
    return (total - 2.0 * trace) / total


def _rounded(value: float | None, digits: int = 6) -> float | None:
    if value is None or not np.isfinite(value):
        return None
    return round(float(value), digits)


def _test(observed: float | None, null: list[float]) -> dict[str, float | None]:
    """``{value, null_mean, z, p}`` of a scalar statistic against its permutation draws."""
    finite = [v for v in null if np.isfinite(v)]
    if observed is None or not finite:
        return {"value": _rounded(observed), "null_mean": None, "z": None, "p": None}
    z, mean, _sd = z_score(observed, finite)
    return {
        "value": _rounded(observed),
        "null_mean": _rounded(mean),
        "z": _rounded(z, 2),
        "p": _rounded(empirical_p(observed, finite), 4),
    }


class _Tally:
    """Streaming sum / sum of squares / tail counts of a statistic array across permutations."""

    def __init__(self, observed: np.ndarray) -> None:
        self.observed = observed
        self.n = np.zeros(observed.shape)
        self.total = np.zeros(observed.shape)
        self.squares = np.zeros(observed.shape)
        self.ge = np.zeros(observed.shape)
        self.le = np.zeros(observed.shape)

    def add(self, batch: np.ndarray) -> None:
        finite = np.isfinite(batch)
        values = np.where(finite, batch, 0.0)
        self.n += finite.sum(axis=0)
        self.total += values.sum(axis=0)
        self.squares += (values * values).sum(axis=0)
        self.ge += (finite & (batch >= self.observed)).sum(axis=0)
        self.le += (finite & (batch <= self.observed)).sum(axis=0)

    def mean(self) -> np.ndarray:
        with np.errstate(invalid="ignore", divide="ignore"):
            return self.total / self.n

    def z(self) -> np.ndarray:
        with np.errstate(invalid="ignore", divide="ignore"):
            mean = self.total / self.n
            var = (self.squares - self.n * mean * mean) / (self.n - 1)
            sd = np.sqrt(np.clip(var, 0.0, None))
            z = (self.observed - mean) / sd
        z[~np.isfinite(z)] = np.nan
        return z

    def p(self) -> np.ndarray:
        """Two-sided add-one p (the :func:`empirical_p` convention); NaN without draws, and without an observed
        value — nothing is tested then, and no comparison with it holds, which would otherwise read as the
        smallest p there is and take a place in the family the q-values are adjusted over."""
        with np.errstate(invalid="ignore", divide="ignore"):
            low = (self.le + 1.0) / (self.n + 1.0)
            high = (self.ge + 1.0) / (self.n + 1.0)
            p = np.minimum(1.0, 2.0 * np.minimum(low, high))
        p[(self.n == 0) | ~np.isfinite(self.observed)] = np.nan
        return p


def _internal_shares(mixing: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Per label, the share of sent (rows) and received (columns) ties that stay inside it; NaN when none."""
    diagonal = np.diagonal(mixing, axis1=-2, axis2=-1)
    with np.errstate(invalid="ignore", divide="ignore"):
        out_share = diagonal / mixing.sum(axis=-1)
        in_share = diagonal / mixing.sum(axis=-2)
    return out_share, in_share


def _matrix(values: np.ndarray, digits: int = 4, mask: np.ndarray | None = None) -> list[list[float | None]]:
    rows: list[list[float | None]] = []
    for i in range(values.shape[0]):
        row: list[float | None] = []
        for j in range(values.shape[1]):
            if mask is not None and not mask[i, j]:
                row.append(None)
            else:
                row.append(_rounded(values[i, j], digits))
        rows.append(row)
    return rows


def _tested_flows(n_ties: int, sizes: np.ndarray) -> np.ndarray:
    """The flows that get a test (:data:`FLOW_TESTED_RULE`): a boolean (L, L) matrix read off the labels' sizes.

    The family must not depend on the labelling at hand. A rule that tests the flows whose observed count, or
    whose expected ties from the degrees, reach the floor picks the flows with the widest deviations of that
    labelling, and compares them with shuffled labellings in which the same flow is an ordinary one: on a
    real corpus, under a group of 37 labels, such rules flagged a flow in 7 to 10% of the graphs where none
    should be. The labels' sizes are the same under every shuffled labelling, so a family read off them is
    fixed before any tie is looked at (3.5% of those graphs).
    """
    n_nodes = int(sizes.sum())
    pairs = np.outer(sizes, sizes) - np.diag(sizes)
    by_size = n_ties * pairs / (n_nodes * (n_nodes - 1))
    own = np.diag(np.diagonal(pairs) >= FLOW_MIN_TIES)
    return (by_size >= FLOW_MIN_TIES) | own


@dataclass(frozen=True)
class _FlowReference:
    """What the random graphs say of every ordered pair of labelled channels (arrays of shape (N, N))."""

    #: Share of the random graphs in which the row's channel cites the column's.
    ties: np.ndarray
    #: ``ties × (1 − ties)``: the variance of that one tie taken on its own.
    spread: np.ndarray
    #: Mean citations from the row's channel to the column's.
    citations: np.ndarray
    graphs: int


def _flow_reference(
    n_nodes: int, src: np.ndarray, dst: np.ndarray, cites: np.ndarray, graphs: int, seed: int
) -> _FlowReference:
    """The random graphs behind the expected flows of one set of labelled channels (:data:`FLOW_REFERENCE_RULE`).

    The ties between the labelled channels are rewired ``graphs`` times, each from the data, by
    :func:`~network.robustness.null_model.rewire_profile_preserving` with the citation counts as weights: every
    channel keeps the number of ties it sends and receives among the labelled channels, the number of them
    that are mutual, and its own citation counts, which go back onto its new ties in the order of their
    targets' in-degree. What is kept of them is how often each ordered pair of channels is tied and how many
    citations it carries on average: summed over the pairs of a flow, that is the flow's exact mean over the
    graphs, under any labelling of the channels.
    """
    base = nx.DiGraph()
    base.add_nodes_from(range(n_nodes))
    base.add_weighted_edges_from(zip(src.tolist(), dst.tolist(), cites.tolist(), strict=True))
    ties = np.zeros((n_nodes, n_nodes))
    citations = np.zeros((n_nodes, n_nodes))
    rng = np.random.default_rng([seed, 0, graphs])
    for _ in range(graphs):
        rewired = rewire_profile_preserving(base, rng=rng)
        tails, heads, weights = zip(*rewired.edges(data="weight"), strict=True)
        ties[tails, heads] += 1.0
        citations[tails, heads] += weights
    if graphs:
        ties /= graphs
        citations /= graphs
    return _FlowReference(ties=ties, spread=ties * (1.0 - ties), citations=citations, graphs=graphs)


class _FlowDeviation:
    """How far each label → label flow lies from what the channels' degrees give, under any labelling.

    The tested statistic of the flow matrix (:data:`FLOW_DEVIATION_RULE`). The expected ties of a flow are the
    sum of the reference frequencies over its pairs of channels; its spread starts from the pairs' own
    variances and is narrowed by the two margins the random graphs hold fixed, the ties the citing label sends
    and those the cited label receives (the finite-population factor of a hypergeometric count: a flow that
    takes most of a label's ties has little room to vary). It is the statistic that is permuted, not the raw
    count: a count is exchangeable under shuffled labels only around the labels' sizes. Dividing by the spread
    keeps the test indifferent to which flows are tested: undivided, the deviation read 4.5% on the family in
    use and 16 to 18% on families that let in the flows of small labels with much-cited channels (graphs wired
    by the degrees of a real corpus, a group of 37 labels).
    """

    def __init__(self, reference: _FlowReference, sizes: np.ndarray, n_ties: int) -> None:
        self.stack = np.stack((reference.ties, reference.spread))
        self.citations = reference.citations
        # Every labelling has the same label sizes, so the channels sorted by label fall in the same runs.
        self.starts = np.concatenate(([0], np.cumsum(sizes)[:-1]))
        self.n_ties = float(n_ties)

    def _sums(self, stack: np.ndarray, labels: np.ndarray) -> np.ndarray:
        """Block sums of each (N, N) layer of ``stack`` over the labels of its rows and columns."""
        order = np.argsort(labels, kind="stable")
        rows = np.add.reduceat(stack[:, order, :], self.starts, axis=1)
        return np.add.reduceat(rows[:, :, order], self.starts, axis=2)

    def expected(self, labels: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """Expected ties and citations of every flow under ``labels``."""
        ties, _spread = self._sums(self.stack, labels)
        (citations,) = self._sums(self.citations[None, :, :], labels)
        return ties, citations

    def of(self, labels: np.ndarray, ties: np.ndarray) -> tuple[np.ndarray, float]:
        """The deviation of every flow of the mixing matrix ``ties`` under ``labels`` (NaN where it has no
        spread), and that of the ties inside labels taken together: the diagonal's ties minus those expected,
        over the root of the diagonal's summed variances."""
        expected, spread = self._sums(self.stack, labels)
        sent = ties.sum(axis=1, keepdims=True) / self.n_ties
        received = ties.sum(axis=0, keepdims=True) / self.n_ties
        variance = spread * (1.0 - sent) * (1.0 - received)
        with np.errstate(invalid="ignore", divide="ignore"):
            deviation = (ties - expected) / np.sqrt(variance)
        deviation[~(variance > 1e-12)] = np.nan
        inside_variance = float(np.trace(variance))
        inside = (
            float(np.trace(ties) - np.trace(expected)) / inside_variance**0.5 if inside_variance > 1e-12 else np.nan
        )
        return np.round(deviation, _DEVIATION_DECIMALS), round(inside, _DEVIATION_DECIMALS)


def _leaving_reference(
    n_nodes: int,
    src: np.ndarray,
    dst: np.ndarray,
    cites: np.ndarray,
    labels: np.ndarray,
    graphs: int,
    seed: int,
) -> tuple[np.ndarray, np.ndarray]:
    """Expected ties and spread of every label → label flow among the ties that leave a label
    (:data:`FLOW_LEAVING_RULE`), as two (L, L) arrays.

    Every label's ties are fixed, so those it keeps inside are missing from all its other flows, and a flow
    between two labels can lie under what the degrees give for that reason alone. Here the random graphs hold
    the ties inside each label where they are, and the ties between labels are rewired among themselves
    (:func:`~network.robustness.null_model.rewire_profile_preserving` with the labels as ``groups``): every
    channel keeps the ties it sends inside its label and those it sends outside it, as many of each mutual,
    and only which other label a tie reaches is redrawn. The mean and the standard deviation of a
    flow are taken over the graphs themselves. Unlike the first reading's, these graphs belong to one
    labelling, so they are not shared between label groups and cannot be built for every shuffled labelling.

    A fit was tried in their place and set aside: rescaling the first reading's expected flows until every
    label, or every channel, sends and receives outside its label what it does gives single pairs of
    much-cited channels more than one tie, which no graph holds, and stood up to five spreads from these
    graphs' mean on the largest flows of a real corpus.
    """
    n_labels = int(labels.max()) + 1
    cells = n_labels * n_labels
    leaves = labels[src] != labels[dst]
    inside = np.bincount(labels[src[~leaves]] * n_labels + labels[dst[~leaves]], minlength=cells).astype(float)
    counts = np.tile(inside, (max(graphs, 1), 1))
    if leaves.sum() >= 2:
        # Only the ties between labels are rewired: those inside a label stay where they are, and no swap of
        # two ties between labels asks where they are (it only looks at pairs of channels of different labels).
        base = nx.DiGraph()
        base.add_nodes_from(range(n_nodes))
        base.add_weighted_edges_from(
            zip(src[leaves].tolist(), dst[leaves].tolist(), cites[leaves].tolist(), strict=True)
        )
        groups = dict(enumerate(labels.tolist()))
        rng = np.random.default_rng([seed, 1, graphs])
        for k in range(graphs):
            rewired = rewire_profile_preserving(base, rng=rng, groups=groups)
            tails, heads = (np.fromiter(side, dtype=np.int64) for side in zip(*rewired.edges(), strict=True))
            counts[k] += np.bincount(labels[tails] * n_labels + labels[heads], minlength=cells)
    else:
        counts += np.bincount(labels[src[leaves]] * n_labels + labels[dst[leaves]], minlength=cells)
    counts = counts.reshape(-1, n_labels, n_labels)
    spread = counts.std(axis=0, ddof=1) if graphs > 1 else np.zeros((n_labels, n_labels))
    return counts.mean(axis=0), spread


class _LabelledTies(NamedTuple):
    """The channels of one partition group and the ties between them, as arrays: what its statistics and its
    random graphs are computed from. ``labels`` is each channel's label as a position in ``label_ids``;
    ``src`` / ``dst`` / ``cites`` the ties between two labelled channels, as positions in ``nodes``, with their
    citation counts; the four last, per label, the ties and citations sent to channels outside the group's
    labels (``out_scope_*``) and sent in all (``sent_*_all``)."""

    nodes: list[str]
    label_ids: list[int]
    labels: np.ndarray
    src: np.ndarray
    dst: np.ndarray
    cites: np.ndarray
    out_scope_ties: np.ndarray
    out_scope_cites: np.ndarray
    sent_ties_all: np.ndarray
    sent_cites_all: np.ndarray


def _labelled_ties(graph: nx.DiGraph, node_labels: dict[str, int], label_names: dict[int, str]) -> _LabelledTies | None:
    """The :class:`_LabelledTies` of one group, or ``None`` when it has fewer than two labels or no tie
    between labelled channels."""
    nodes = sorted(node_labels)
    label_ids = sorted({node_labels[n] for n in nodes}, key=lambda pk: (label_names.get(pk, ""), pk))
    if len(label_ids) < 2:
        return None
    label_index = {pk: i for i, pk in enumerate(label_ids)}
    node_index = {n: i for i, n in enumerate(nodes)}
    labels = np.array([label_index[node_labels[n]] for n in nodes], dtype=np.int64)
    n_labels = len(label_ids)

    src, dst, cites = [], [], []
    out_scope_ties = np.zeros(n_labels)
    out_scope_cites = np.zeros(n_labels)
    sent_ties_all = np.zeros(n_labels)
    sent_cites_all = np.zeros(n_labels)
    for u, v, data in graph.edges(data=True):
        if u == v or u not in node_index:
            continue
        count = citation_count(data)
        li = labels[node_index[u]]
        sent_ties_all[li] += 1
        sent_cites_all[li] += count
        if v in node_index:
            src.append(node_index[u])
            dst.append(node_index[v])
            cites.append(count)
        else:  # unlabelled in this group, a dead leaf, or an environment channel
            out_scope_ties[li] += 1
            out_scope_cites[li] += count
    if not src:
        return None
    return _LabelledTies(
        nodes,
        label_ids,
        labels,
        np.array(src, dtype=np.int64),
        np.array(dst, dtype=np.int64),
        np.array(cites, dtype=float),
        out_scope_ties,
        out_scope_cites,
        sent_ties_all,
        sent_cites_all,
    )


def _group_mixing(
    graph: nx.DiGraph,
    group_id: int,
    group_name: str,
    node_labels: dict[str, int],
    label_names: dict[int, str],
    permutations: int,
    seed: int,
    *,
    reference_graphs: int | None = None,
    references: "dict[tuple[str, ...], Any] | None" = None,
    leaving: "dict[int, Any] | None" = None,
) -> dict[str, Any] | None:
    """The label-mixing payload of one partition group, or ``None`` when it has < 2 labels or no tie.

    ``references`` holds the random graphs of the sets of labelled channels already met in this run: two
    groups labelling the same channels read the same ones. ``reference_graphs`` is
    :data:`FLOW_REFERENCE_GRAPHS` unless given, read when this runs (a calibration may have set it).

    Both sets of random graphs of a group may have been handed to worker processes (:func:`hand_out`):
    ``references`` then holds, for the group's channels, the task computing :func:`_flow_reference`, and
    ``leaving`` the task computing :func:`_leaving_reference` under the group's id. A task is the very call
    made here otherwise, with the same seed.
    """
    if reference_graphs is None:
        reference_graphs = FLOW_REFERENCE_GRAPHS
    ties = _labelled_ties(graph, node_labels, label_names)
    if ties is None:
        return None
    nodes, label_ids, labels, src_arr, dst_arr, cite_arr = ties[:6]
    out_scope_ties, out_scope_cites, sent_ties_all, sent_cites_all = ties[6:]
    n_labels = len(label_ids)
    n_nodes = len(nodes)
    n_ties = len(src_arr)
    cells = n_labels * n_labels

    def mixing_of(lab: np.ndarray, weights: np.ndarray | None) -> np.ndarray:
        codes = lab[src_arr] * n_labels + lab[dst_arr]
        return np.bincount(codes, weights=weights, minlength=cells).reshape(n_labels, n_labels).astype(float)

    ties_obs = mixing_of(labels, None)
    cites_obs = mixing_of(labels, cite_arr)
    out_share_obs, in_share_obs = _internal_shares(ties_obs)
    r_ties_obs = _assortativity(ties_obs)
    r_cites_obs = _assortativity(cites_obs)
    ei_obs = float(_ei(np.trace(ties_obs), n_ties))

    sizes = np.bincount(labels, minlength=n_labels)
    references = {} if references is None else references
    reference = references.get(tuple(nodes))
    if reference is None:
        reference = _flow_reference(n_nodes, src_arr, dst_arr, cite_arr, reference_graphs, seed)
    elif not isinstance(reference, _FlowReference):
        reference = reference.result()  # handed to a worker process
    references[tuple(nodes)] = reference
    deviation = _FlowDeviation(reference, sizes, n_ties)
    deviation_obs, inside_obs = deviation.of(labels, ties_obs)

    # The flows between two labels again, among the ties that leave a label: the random graphs hold the ties
    # inside each label where they are. Its z is judged against the first reading's z of the shuffled
    # labellings, under which no label keeps to itself and the two readings are one.
    between = ~np.eye(n_labels, dtype=bool)
    if leaving and group_id in leaving:
        expected_leaving, spread_leaving = leaving[group_id].result()  # handed to a worker process
    else:
        expected_leaving, spread_leaving = _leaving_reference(
            n_nodes, src_arr, dst_arr, cite_arr, labels, reference_graphs, seed
        )
    with np.errstate(invalid="ignore", divide="ignore"):
        leaving_obs = np.round((ties_obs - expected_leaving) / spread_leaving, _DEVIATION_DECIMALS)
    leaving_obs[~(between & (spread_leaving > 1e-6))] = np.nan
    if not np.isfinite(leaving_obs).any():
        # Nothing to read: with two labels a tie that leaves one can only reach the other, and on a graph too
        # small or too dense no tie between labels can be moved.
        expected_leaving = np.full(ties_obs.shape, np.nan)

    cell_tally = _Tally(deviation_obs)
    inside_tally = _Tally(np.array([inside_obs]))
    leaving_tally = _Tally(leaving_obs)
    out_tally = _Tally(out_share_obs)
    in_tally = _Tally(in_share_obs)
    r_ties_null: list[float] = []
    r_cites_null: list[float] = []
    ei_null: list[float] = []

    rng = np.random.default_rng([seed, group_id])
    batch = max(1, min(LABEL_PERMUTATION_BATCH, _BATCH_CELLS // n_ties))
    done = 0
    while done < permutations:
        size = min(batch, permutations - done)
        perm = rng.permuted(np.broadcast_to(labels, (size, n_nodes)), axis=1)
        offsets = (np.arange(size, dtype=np.int64) * cells)[:, None]
        codes = (perm[:, src_arr] * n_labels + perm[:, dst_arr] + offsets).ravel()
        ties_b = np.bincount(codes, minlength=size * cells).reshape(size, n_labels, n_labels).astype(float)
        cites_b = np.bincount(codes, weights=np.tile(cite_arr, size), minlength=size * cells).reshape(
            size, n_labels, n_labels
        )
        deviations, insides = zip(*(deviation.of(perm[k], ties_b[k]) for k in range(size)), strict=True)
        deviations_b = np.stack(deviations)
        cell_tally.add(deviations_b)
        leaving_tally.add(deviations_b)
        inside_tally.add(np.array(insides)[:, None])
        out_b, in_b = _internal_shares(ties_b)
        out_tally.add(out_b)
        in_tally.add(in_b)
        r_ties_null.extend(_batched_assortativity(ties_b).tolist())
        r_cites_null.extend(_batched_assortativity(cites_b).tolist())
        ei_null.extend(_ei(np.trace(ties_b, axis1=1, axis2=2), n_ties).tolist())
        done += size

    # ── per label ──
    out_p, in_p = out_tally.p(), in_tally.p()
    eligible = [i for i in range(n_labels) if sizes[i] >= HOMOPHILY_MIN_LABEL_SIZE]
    family: list[float] = []
    slots: list[tuple[str, int]] = []
    for i in eligible:
        for side, pvals in (("out", out_p), ("in", in_p)):
            if np.isfinite(pvals[i]):
                family.append(float(pvals[i]))
                slots.append((side, i))
    qvals = dict(zip(slots, bh_adjust(family), strict=True)) if family else {}

    rows: list[dict[str, Any]] = []
    for i, pk in enumerate(label_ids):
        n_i = int(sizes[i])
        baseline = (n_i - 1) / (n_nodes - 1) if n_nodes > 1 else None
        row: dict[str, Any] = {
            "label_id": pk,
            "label": label_names.get(pk, str(pk)),
            "channels": n_i,
            "baseline_share": _rounded(baseline, 4),
            "ties_sent": int(ties_obs[i].sum()),
            "ties_received": int(ties_obs[:, i].sum()),
            "citations_sent": int(cites_obs[i].sum()),
            "citations_received": int(cites_obs[:, i].sum()),
        }
        for side, share, pvals in (("out", out_share_obs, out_p), ("in", in_share_obs, in_p)):
            h = share[i]
            ih = None
            if i in eligible and baseline is not None and baseline < 1.0 and np.isfinite(h):
                ih = (h - baseline) / (1.0 - baseline)
            row[f"h_{side}"] = _rounded(h, 4)
            row[f"ih_{side}"] = _rounded(ih, 4)
            row[f"ih_{side}_p"] = _rounded(pvals[i], 4) if ih is not None else None
            row[f"ih_{side}_q"] = _rounded(qvals.get((side, i)), 4) if ih is not None else None
        for unit, mixing in (("ties", ties_obs), ("citations", cites_obs)):
            given = float(mixing[i].sum() - mixing[i, i])
            received = float(mixing[:, i].sum() - mixing[i, i])
            row[f"net_exporter_{unit}"] = (
                _rounded((received - given) / (received + given), 4) if received + given else None
            )
        row["out_of_scope_ties_share"] = _rounded(out_scope_ties[i] / sent_ties_all[i], 4) if sent_ties_all[i] else None
        row["out_of_scope_citations_share"] = (
            _rounded(out_scope_cites[i] / sent_cites_all[i], 4) if sent_cites_all[i] else None
        )
        rows.append(row)

    # ── flows: set against the random graphs, judged by the permutations ──
    expected, expected_cites = deviation.expected(labels)
    cell_p = np.where(np.isfinite(deviation_obs), cell_tally.p(), np.nan)
    tested = _tested_flows(n_ties, sizes) & np.isfinite(cell_p)
    cell_q = np.full(cell_p.shape, np.nan)
    tested_idx = [(i, j) for i in range(n_labels) for j in range(n_labels) if tested[i, j]]
    if tested_idx:
        for (i, j), q in zip(tested_idx, bh_adjust([float(cell_p[i, j]) for i, j in tested_idx]), strict=True):
            cell_q[i, j] = q
    with np.errstate(invalid="ignore", divide="ignore"):
        ratio = np.where(expected > 0, ties_obs / expected, np.nan)

    # ── the flows between two labels again, among the ties that leave a label ──
    leaving_p = np.where(np.isfinite(leaving_obs), leaving_tally.p(), np.nan)
    # Tested: the flows between two labels of the first reading's family that expect the minimum of ties here
    # too. Where this reading expects next to none, two or three ties lie many spreads out, which the shuffled
    # labellings' deviations do not reproduce: without the floor, graphs with a real corpus' labels keeping to
    # themselves and nothing else read 12% under a group of 37 labels, with it 4%.
    with np.errstate(invalid="ignore"):
        enough = expected_leaving >= FLOW_MIN_TIES
    leaving_tested = _tested_flows(n_ties, sizes) & between & enough & np.isfinite(leaving_p)
    leaving_q = np.full(leaving_p.shape, np.nan)
    leaving_idx = [(i, j) for i in range(n_labels) for j in range(n_labels) if leaving_tested[i, j]]
    if leaving_idx:
        for (i, j), q in zip(leaving_idx, bh_adjust([float(leaving_p[i, j]) for i, j in leaving_idx]), strict=True):
            leaving_q[i, j] = q
    with np.errstate(invalid="ignore", divide="ignore"):
        ratio_leaving = np.where(expected_leaving > 0, ties_obs / expected_leaving, np.nan)

    return {
        "group_id": group_id,
        "group": group_name,
        "key": f"labelgroup{group_id}",
        "labels": [label_names.get(pk, str(pk)) for pk in label_ids],
        "channels": n_nodes,
        "ties": n_ties,
        "citations": int(cite_arr.sum()),
        "permutations": permutations,
        "reference_graphs": reference.graphs,
        # What every flow between two labels is read against: the ties that stay inside a label are missing
        # from all its other flows.
        "ties_inside": int(np.trace(ties_obs)),
        "ties_inside_expected": _rounded(float(np.trace(expected)), 2),
        "ties_inside_z": _rounded(inside_obs, 2),
        "ties_inside_p": _rounded(float(inside_tally.p()[0]), 4) if np.isfinite(inside_obs) else None,
        "assortativity": {"ties": _test(r_ties_obs, r_ties_null), "citations": _test(r_cites_obs, r_cites_null)},
        "ei_index": _test(ei_obs, ei_null),
        "rows": rows,
        "flows": {
            "ties": ties_obs.astype(int).tolist(),
            "citations": cites_obs.astype(int).tolist(),
            "expected_ties": _matrix(expected, 3),
            "expected_citations": _matrix(expected_cites, 2),
            "ratio": _matrix(ratio, 3),
            "z": _matrix(deviation_obs, 2, tested),
            "p": _matrix(cell_p, 4, tested),
            "q": _matrix(cell_q, 4, tested),
            # Among the ties that leave a label: flows between two labels only (None on the diagonal).
            "expected_leaving": _matrix(expected_leaving, 3, between),
            "ratio_leaving": _matrix(ratio_leaving, 3, between),
            "z_leaving": _matrix(leaving_obs, 2, leaving_tested),
            "p_leaving": _matrix(leaving_p, 4, leaving_tested),
            "q_leaving": _matrix(leaving_q, 4, leaving_tested),
        },
    }


def _partition_groups() -> list[tuple[int, str]]:
    """``(id, name)`` of every partition label group, the primary group first."""
    from webapp.models import LabelGroup

    return list(LabelGroup.objects.filter(is_partition=True).order_by("-is_primary", "name").values_list("pk", "name"))


def compute_label_mixing(
    graph: nx.DiGraph,
    *,
    permutations: int = LABEL_PERMUTATIONS,
    seed: int = LABEL_MIXING_SEED,
    reference_graphs: int | None = None,
    only_group: int | None = None,
    handed: "HandedOut | None" = None,
) -> dict[str, Any]:
    """Homophily statistics and label flow matrices of every partition label group (module docstring), or of
    the one group ``only_group`` names (its id).

    Labels are the window-resolved ones ``build_graph`` writes to ``node["data"]["group_partitions"]``
    for every partition group, so no ``LABELGROUP<id>`` strategy needs to be selected. Returns
    ``{"permutations": K, "reference_graphs": R, "groups": [payload, …]}``, groups with fewer than two
    labels among the observed channels, or without a tie between labelled channels, left out.

    ``handed`` holds the random graphs of the groups as tasks given to worker processes (:func:`hand_out`,
    called on the same graph with the same ``seed`` and ``reference_graphs``).
    """
    if reference_graphs is None:
        reference_graphs = FLOW_REFERENCE_GRAPHS  # read now: a calibration may have set it for this run
    empty = {"permutations": permutations, "reference_graphs": reference_graphs, "groups": []}
    per_group, label_names = _labels_by_group(graph)
    if not per_group:
        return empty
    groups: list[dict[str, Any]] = []
    references: dict[tuple[str, ...], Any] = dict(handed.references) if handed else {}
    for group_id, group_name in _partition_groups():
        node_labels = per_group.get(group_id)
        if not node_labels or (only_group is not None and group_id != only_group):
            continue
        payload = _group_mixing(
            graph,
            group_id,
            group_name,
            node_labels,
            label_names,
            permutations,
            seed,
            reference_graphs=reference_graphs,
            references=references,
            leaving=handed.leaving if handed else None,
        )
        if payload is not None:
            groups.append(payload)
    return {**empty, "groups": groups}


def _labels_by_group(graph: nx.DiGraph) -> tuple[dict[int, dict[str, int]], dict[int, str]]:
    """``({group id: {channel: label id}}, {label id: name})`` over the observed channels of ``graph``."""
    from webapp.models import Label

    dead = dead_leaf_ids(graph)
    observed = {n for n in graph if n not in dead}
    per_group: dict[int, dict[str, int]] = {}
    for node in observed:
        for group_id, resolved in ((graph.nodes[node].get("data") or {}).get("group_partitions") or {}).items():
            if resolved and resolved[0] is not None:
                per_group.setdefault(int(group_id), {})[node] = int(resolved[0])
    if not per_group:
        return {}, {}
    label_ids = {pk for labels in per_group.values() for pk in labels.values()}
    return per_group, dict(Label.objects.filter(pk__in=label_ids).values_list("pk", "name"))


class HandedOut(NamedTuple):
    """The random graphs of a graph's label groups, as tasks given to worker processes: ``references`` by the
    labelled channels (:func:`_flow_reference`; two groups labelling the same channels share one), ``leaving``
    by group id (:func:`_leaving_reference`)."""

    references: dict[tuple[str, ...], Any]
    leaving: dict[int, Any]


def hand_out(
    pool: Any, graph: nx.DiGraph, *, seed: int = LABEL_MIXING_SEED, reference_graphs: int | None = None
) -> HandedOut:
    """Hand the random graphs behind the label flows of ``graph`` to the worker processes of ``pool``
    (``network.workers``): they are most of what :func:`compute_label_mixing` costs, and none needs another.
    Each task is the call :func:`_group_mixing` would make itself, with the same seed, so the figures are
    those of a run in one process."""
    if reference_graphs is None:
        reference_graphs = FLOW_REFERENCE_GRAPHS  # read now: a calibration may have set it for this run
    per_group, label_names = _labels_by_group(graph)
    handed = HandedOut({}, {})
    for group_id, _name in _partition_groups():
        node_labels = per_group.get(group_id)
        ties = _labelled_ties(graph, node_labels, label_names) if node_labels else None
        if ties is None:
            continue
        key, n_nodes = tuple(ties.nodes), len(ties.nodes)
        if key not in handed.references:
            handed.references[key] = pool.submit(
                _flow_reference, n_nodes, ties.src, ties.dst, ties.cites, reference_graphs, seed
            )
        handed.leaving[group_id] = pool.submit(
            _leaving_reference, n_nodes, ties.src, ties.dst, ties.cites, ties.labels, reference_graphs, seed
        )
    return handed


# ── Flat row layouts shared by the XLSX sheets and network_label_flows.csv ─────────────────────────────

# Readable headers, as the spreadsheet shows them; network_label_flows.csv writes them in snake_case. The first column
# is the timeline period ("All periods" for the full range).
GROUP_COLUMNS: tuple[str, ...] = (
    PERIOD_HEADER,
    "Group",
    "Labelled channels",
    "Ties",
    "Citations",
    "Assortativity r (ties)",
    "Null mean (ties)",
    "z (ties)",
    "p (ties)",
    "Assortativity r (citations)",
    "Null mean (citations)",
    "z (citations)",
    "p (citations)",
    "E-I index (labelled ties)",
    "Expected E-I",
    "z (E-I)",
    "p (E-I)",
    "Ties inside labels",
    "Expected ties inside labels",
    "z (ties inside labels)",
    "p (ties inside labels)",
)
LABEL_COLUMNS: tuple[str, ...] = (
    PERIOD_HEADER,
    "Group",
    "Label",
    "Channels",
    "Baseline share w",
    "Internal share of sent ties",
    "Inbreeding homophily (out)",
    "p (out)",
    "q (out)",
    "Internal share of received ties",
    "Inbreeding homophily (in)",
    "p (in)",
    "q (in)",
    "Net exporter (ties)",
    "Net exporter (citations)",
    "Out-of-scope share (ties)",
    "Out-of-scope share (citations)",
    "Ties sent",
    "Ties received",
    "Citations sent",
    "Citations received",
)
FLOW_COLUMNS: tuple[str, ...] = (
    PERIOD_HEADER,
    "Group",
    "Citing label",
    "Cited label",
    "Ties",
    "Expected ties",
    "Ratio",
    "z",
    "p",
    "q",
    "Expected ties (leaving)",
    "Ratio (leaving)",
    "z (leaving)",
    "p (leaving)",
    "q (leaving)",
    "Citations",
    "Expected citations",
)


#: The flow matrices of the second reading, in the order of their columns.
LEAVING_KEYS: tuple[str, ...] = ("expected_leaving", "ratio_leaving", "z_leaving", "p_leaving", "q_leaving")


def group_rows(payload: dict[str, Any], year: str) -> list[list[Any]]:
    """One :data:`GROUP_COLUMNS` row per label group of a :func:`compute_label_mixing` payload."""
    rows = []
    for group in payload.get("groups") or []:
        r_ties, r_cites, ei = group["assortativity"]["ties"], group["assortativity"]["citations"], group["ei_index"]
        rows.append(
            [
                year,
                group["group"],
                group["channels"],
                group["ties"],
                group["citations"],
                *(r_ties[k] for k in ("value", "null_mean", "z", "p")),
                *(r_cites[k] for k in ("value", "null_mean", "z", "p")),
                *(ei[k] for k in ("value", "null_mean", "z", "p")),
                *(group.get(k) for k in ("ties_inside", "ties_inside_expected", "ties_inside_z", "ties_inside_p")),
            ]
        )
    return rows


def label_rows(payload: dict[str, Any], year: str) -> list[list[Any]]:
    """One :data:`LABEL_COLUMNS` row per label of every group of a :func:`compute_label_mixing` payload."""
    keys = (
        "label",
        "channels",
        "baseline_share",
        "h_out",
        "ih_out",
        "ih_out_p",
        "ih_out_q",
        "h_in",
        "ih_in",
        "ih_in_p",
        "ih_in_q",
        "net_exporter_ties",
        "net_exporter_citations",
        "out_of_scope_ties_share",
        "out_of_scope_citations_share",
        "ties_sent",
        "ties_received",
        "citations_sent",
        "citations_received",
    )
    return [
        [year, group["group"], *(row.get(k) for k in keys)]
        for group in payload.get("groups") or []
        for row in group["rows"]
    ]


def flow_rows(payload: dict[str, Any], year: str) -> list[list[Any]]:
    """One :data:`FLOW_COLUMNS` row per label pair with a tie observed or expected (long format)."""
    rows = []
    for group in payload.get("groups") or []:
        flows, labels = group["flows"], group["labels"]
        for i, citing in enumerate(labels):
            for j, cited in enumerate(labels):
                expected = flows["expected_ties"][i][j]
                if not flows["ties"][i][j] and not expected:
                    continue
                rows.append(
                    [
                        year,
                        group["group"],
                        citing,
                        cited,
                        flows["ties"][i][j],
                        expected,
                        flows["ratio"][i][j],
                        flows["z"][i][j],
                        flows["p"][i][j],
                        flows["q"][i][j],
                        *(flows[key][i][j] for key in LEAVING_KEYS),
                        flows["citations"][i][j],
                        flows["expected_citations"][i][j],
                    ]
                )
    return rows
