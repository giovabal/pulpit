"""The boundary of the target: which channels of the environment behave like its members?

With ``--environment-depth`` an analysis holds, beside the in-target channels, the out-of-target channels they
cite (``crawl_channels --environment``). Those channels were found one way only, a citation *by* a monitored
channel, and that way favours the large general sources everybody cites. Their own messages, which the
environment crawl stores, give the other direction: what *they* cite. This module reads both directions and
ranks the environment channels as candidates for the target. It labels nothing: the list is for the analyst
to read.

**Scores** (:data:`SCORES`), per environment channel, on the citation events of the graph (forwards and
mentions, and the text and image copies when those edges are on; self-citations left out):

* ``share_to_target`` — its citations of in-target channels over all the citations it makes, of a channel of
  the graph or not (:func:`citations_made`): how far its attention goes to the target;
* ``share_low`` — the lower end of the 95% Wilson score interval of that share (Wilson 1927): the share with
  the evidence behind it counted. One citation, of an in-target channel, is a share of 100% and at least 21%;
  ninety of a hundred, 90% and at least 83%. Citations are not independent draws (a channel forwards in
  bursts), so this is a way to order shares that rest on unequal counts, not a confidence statement;
* ``seed_pagerank`` — personalised PageRank with the in-target channels as the seed set: the stationary share
  of a walk that restarts on a random in-target channel and steps along ties in either direction, a tie
  weighing the share of the citing channel's citations it carries. The ranking Kloumann & Kleinberg (2014)
  found best at recovering the members of a community from some of them, not divided by the degree;
* ``mutual``, ``cited_by``, ``cites`` — the in-target channels tied to it both ways, citing it, cited by it.
  ``cited_by`` is all a dead leaf shows, and what the environment crawl selected the channel on.

**Which score to trust is measured on the network itself** (:func:`_holdout`). A share of the in-target
channels is hidden: the rest is the seed set, and the candidates are the channels a crawl of that many
citation hops from the seed set would have reached, the hidden channels among them. Each score then ranks the
candidates, and is read on how many of the hidden channels stand among the first *k*, *k* being their
number (recall among a fixed number of first guesses, as Kloumann & Kleinberg measure it), and on how often a
hidden channel outranks an environment channel (the area under the ROC curve). The export orders the candidates by the score that found most, and
the page shows the figures of all of them. The share of hidden channels the crawl would have reached at all
says how many members an environment crawl of this depth can find.

What the figures cannot say: how many of the first candidates belong to the target. That depends on how many
members the environment holds, which is what is not known. And a channel that cites the target without being
cited by it was never crawled: the ranking is of the channels the target cites.
"""

from __future__ import annotations

import datetime
from typing import Any

from django.db.models import Count, F

from network.parameters import FixedParameter
from network.utils import (
    channel_cutoff_q,
    citation_count,
    dead_leaf_ids,
    int_id,
    make_date_q,
    without_self_loops,
)

import networkx as nx
import numpy as np
from scipy import sparse
from scipy.stats import rankdata

#: Chance of following a tie rather than restarting on the seed set (as the PageRank measure's).
SEED_PAGERANK_DAMPING = 0.85
SEED_PAGERANK_TOLERANCE = 1e-10
SEED_PAGERANK_MAX_ITERATIONS = 500
#: Share of the in-target channels hidden in each run of the check.
HOLDOUT_SHARE = 0.2
HOLDOUT_RUNS = 30
HOLDOUT_SEED = 42
#: Fewer in-target channels with a tie than this and the check is not run: a fifth of them is too few to rank.
HOLDOUT_MIN_TARGET = 20

#: Normal quantile of the Wilson score interval whose lower end orders the shares (95%, two-sided).
SHARE_INTERVAL_Z = 1.959964

#: (key, label), in the order a tie between two scores of the check is settled.
SCORES: tuple[tuple[str, str], ...] = (
    ("share_low", "Share to target, at least"),
    ("share_to_target", "Share to target"),
    ("seed_pagerank", "Seed PageRank"),
    ("mutual", "Mutual"),
    ("cited_by", "Cited by"),
    ("cites", "Cites"),
)
SCORE_LABELS: dict[str, str] = dict(SCORES)
#: The order of the candidates when the check cannot run.
DEFAULT_ORDER = "share_low"
#: What a share is a share of: every citation the channel makes, or — for a graph that comes with no such
#: count — its citations of channels of the graph.
SHARE_BASIS_MADE = "citations_made"
SHARE_BASIS_EVENTS = "graph_events"

_SOURCE = "network/boundary.py"

#: The values fixed in this module (``PARAMETERS.md``).
FIXED_PARAMETERS: tuple[FixedParameter, ...] = (
    FixedParameter(
        name="Boundary: lower bound of the share to target",
        value=f"lower end of the Wilson score interval, z = {SHARE_INTERVAL_Z} (95%)",
        scope="boundary",
        affects="The share an environment channel's citations support, by their number: the score that sets a "
        "share resting on a hundred citations above the same share resting on two.",
        source=f"{_SOURCE}: SHARE_INTERVAL_Z",
        note="Wilson (1927); the interval Brown, Cai & DasGupta (2001) recommend for small counts. An ordering "
        "device: citations are not independent draws.",
    ),
    FixedParameter(
        name="Boundary: seed PageRank damping",
        value=SEED_PAGERANK_DAMPING,
        scope="boundary",
        affects="How far the walk goes from the in-target channels before it restarts on one of them: the seed "
        "PageRank of every environment channel.",
        source=f"{_SOURCE}: SEED_PAGERANK_DAMPING",
        note="The damping factor of the PageRank measure. The walk steps along ties in either direction, a tie "
        "weighing the share of the citing channel's citations it carries, whatever --edge-weight-strategy; the "
        "score is not divided by the degree (Kloumann & Kleinberg 2014).",
    ),
    FixedParameter(
        name="Boundary: seed PageRank convergence",
        value=f"change under {SEED_PAGERANK_TOLERANCE:g} (L1), at most {SEED_PAGERANK_MAX_ITERATIONS} iterations",
        scope="boundary",
        affects="When the power iteration of the seed PageRank stops.",
        source=f"{_SOURCE}: SEED_PAGERANK_TOLERANCE, SEED_PAGERANK_MAX_ITERATIONS",
    ),
    FixedParameter(
        name="Boundary: in-target channels hidden in the check",
        value=f"{HOLDOUT_SHARE:.0%} of them, drawn {HOLDOUT_RUNS} times (seed {HOLDOUT_SEED})",
        scope="boundary",
        affects="The figures that say how well each score finds in-target channels among the environment, and "
        "through them the score the candidates are ordered by.",
        source=f"{_SOURCE}: HOLDOUT_SHARE, HOLDOUT_RUNS, HOLDOUT_SEED",
        note="The candidates of a run are the channels within the analysis' environment level of the channels "
        "left as seeds, by citation hops: what a crawl from those seeds would have reached.",
    ),
    FixedParameter(
        name="Boundary: fewest in-target channels for the check",
        value=HOLDOUT_MIN_TARGET,
        scope="boundary",
        affects="Below it the check is not run and the candidates are ordered by the lower bound of their share "
        "to target.",
        source=f"{_SOURCE}: HOLDOUT_MIN_TARGET",
    ),
)


# ── Every citation a channel makes ────────────────────────────────────────────────────────────────────────


def citations_made(
    channel_ids: list[int],
    *,
    start_date: datetime.date | None = None,
    end_date: datetime.date | None = None,
    environment_depth: int | None = None,
    include_mentions: bool = True,
) -> dict[int, int]:
    """The citations each channel makes of *any* other channel, in the graph or not: its forwards of another
    channel's posts and, with ``include_mentions``, its mentions — the events ``build_graph`` counts between the
    channels of the graph (same messages, same gates: alive, the date window, the channel's in-target periods or
    the environment window), without the condition that the cited channel be one of them. The denominator of
    the share to target: a channel that cites the target ten times and the rest of Telegram a thousand times is
    not turned toward the target."""
    from webapp.models import Message

    made: dict[int, int] = {}
    gates = (make_date_q(start_date, end_date), channel_cutoff_q(environment_depth=environment_depth))
    forwards = (
        Message.objects.alive()
        .filter(*gates, channel_id__in=channel_ids, forwarded_from_id__isnull=False)
        .exclude(forwarded_from_id=F("channel_id"))
        .values("channel_id")
        .annotate(total=Count("id"))
    )
    for row in forwards:
        made[row["channel_id"]] = row["total"]
    if include_mentions:
        mentions = (
            Message.references.through.objects.filter(
                channel_cutoff_q("message__channel", "message__date", environment_depth=environment_depth),
                make_date_q(start_date, end_date, field="message__date"),
                message__is_lost=False,
                message__channel_id__in=channel_ids,
            )
            .exclude(message__forwarded_from=F("channel"))
            .exclude(channel=F("message__channel"))
            .values("message__channel_id")
            .annotate(total=Count("id"))
        )
        for row in mentions:
            made[row["message__channel_id"]] = made.get(row["message__channel_id"], 0) + row["total"]
    return made


def observed_channels(graph: nx.DiGraph) -> tuple[list[int], int]:
    """``(the ids of the graph's observed channels, how many of them are environment channels)``: what
    :func:`citations_made` is asked for, and whether there is a boundary to read at all."""
    dead = dead_leaf_ids(graph)
    observed = [node for node in graph if node not in dead]
    environment = sum(1 for node in observed if ((graph.nodes[node].get("data") or {}).get("environment_depth") or 0))
    return [value for value in (_as_int(node) for node in observed) if value is not None], environment


# ── The network as arrays ─────────────────────────────────────────────────────────────────────────────────


class _Network:
    """The observed channels of a graph and their citation counts, as arrays (dead leaves left out: their own
    citations are not read, so they have no other direction to show). ``made`` = every citation each channel
    makes (:func:`citations_made`), by channel id; without it the citations inside the graph stand in."""

    def __init__(self, graph: nx.DiGraph, made: dict[int, int] | None = None) -> None:
        dead = dead_leaf_ids(graph)
        graph = without_self_loops(graph)
        self.ids: list[Any] = sorted((n for n in graph if n not in dead), key=lambda n: (str(type(n)), int_id(n)))
        position = {node: i for i, node in enumerate(self.ids)}
        n = len(self.ids)
        data = [graph.nodes[node].get("data") or {} for node in self.ids]
        self.depth = np.array([int(d.get("environment_depth") or 0) for d in data], dtype=int)
        rows, cols, counts = [], [], []
        copies = np.zeros(n)  # text and image copies, which the graph counts and citations_made does not
        for citing, cited, edge in graph.edges(data=True):
            if citing in position and cited in position:
                count = citation_count(edge)
                if count > 0:
                    rows.append(position[citing])
                    cols.append(position[cited])
                    counts.append(float(count))
            if citing in position:
                copies[position[citing]] += float(edge.get("weight_copies") or 0) + float(
                    edge.get("weight_image_copies") or 0
                )
        #: Citation events, citing channel in rows.
        self.counts = sparse.csr_matrix((counts, (rows, cols)), shape=(n, n))
        self.ties = (self.counts > 0).astype(float).tocsr()
        self.mutual = self.ties.multiply(self.ties.T).tocsr()
        events = np.asarray(self.counts.sum(axis=1)).ravel()
        self.share_basis = SHARE_BASIS_EVENTS if made is None else SHARE_BASIS_MADE
        #: Every citation a channel makes: never fewer than those the graph holds.
        self.made = events.copy()
        if made is not None:
            everywhere = np.array([float(made.get(_as_int(node), 0)) for node in self.ids]) + copies
            self.made = np.maximum(everywhere, events)
        scale = np.divide(1.0, self.made, out=np.zeros(n), where=self.made > 0)
        shares = sparse.diags(scale) @ self.counts
        #: Tie weights of the walk: the share of the citing channel's citations on the tie, both directions summed.
        self.walk = (shares + shares.T).tocsr()


def wilson_lower(hits: np.ndarray, trials: np.ndarray, z: float = SHARE_INTERVAL_Z) -> np.ndarray:
    """Lower end of the Wilson score interval of ``hits / trials``; ``nan`` where there is no trial."""
    hits = np.asarray(hits, dtype=float)
    trials = np.asarray(trials, dtype=float)
    some = trials > 0
    n = np.where(some, trials, 1.0)
    share = hits / n
    centre = share + z * z / (2 * n)
    spread = z * np.sqrt(share * (1 - share) / n + z * z / (4 * n * n))
    return np.where(some, np.clip((centre - spread) / (1 + z * z / n), 0.0, 1.0), np.nan)


def _as_int(node: Any) -> Any:
    value = int_id(node)
    return value if isinstance(value, int) else None


def _seed_pagerank(walk: sparse.csr_matrix, seeds: np.ndarray) -> np.ndarray:
    """Personalised PageRank on the symmetric weights ``walk``, restarting on the channels of ``seeds`` (a mask),
    each with the same chance. A channel without a tie sends the walk back to the seeds."""
    n = walk.shape[0]
    if not seeds.any():
        return np.zeros(n)
    strength = np.asarray(walk.sum(axis=1)).ravel()
    scale = np.divide(1.0, strength, out=np.zeros(n), where=strength > 0)
    transition = (sparse.diags(scale) @ walk).T.tocsr()
    restart = seeds / seeds.sum()
    stuck = strength <= 0
    rank = restart.copy()
    for _ in range(SEED_PAGERANK_MAX_ITERATIONS):
        walked = transition @ rank + rank[stuck].sum() * restart
        updated = SEED_PAGERANK_DAMPING * walked + (1.0 - SEED_PAGERANK_DAMPING) * restart
        moved = float(np.abs(updated - rank).sum())
        rank = updated
        if moved < SEED_PAGERANK_TOLERANCE:
            break
    return rank


def _scores(network: _Network, seeds: np.ndarray, members: np.ndarray) -> dict[str, np.ndarray]:
    """Every score, and the counts behind them, for all channels, read against the seed set ``seeds`` (a mask) on
    the channels of ``members`` (a mask holding the seeds and the candidates)."""
    seed = seeds.astype(float)
    citations_to = network.counts @ seed
    # No share for a channel that cites nobody: nothing of its attention is known.
    share = np.divide(citations_to, network.made, out=np.full(citations_to.size, np.nan), where=network.made > 0)
    inside = np.flatnonzero(members)
    rank = np.zeros(len(network.ids))
    rank[inside] = _seed_pagerank(network.walk[inside][:, inside], seeds[inside])
    return {
        "share_low": wilson_lower(citations_to, network.made),
        "share_to_target": share,
        "seed_pagerank": rank,
        "mutual": network.mutual @ seed,
        "cited_by": network.ties.T @ seed,
        "cites": network.ties @ seed,
        "citations_to": citations_to,
        "citations_from": network.counts.T @ seed,
    }


# ── The check: hidden in-target channels ──────────────────────────────────────────────────────────────────


def _reached(network: _Network, seeds: np.ndarray, hops: int) -> np.ndarray:
    """The channels a crawl of ``hops`` citation hops from the seed set would have reached (a mask, the seeds
    left out): the channels the seeds cite, then those cited by the channels found, and so on."""
    found = seeds.copy()
    frontier = seeds.astype(float)
    for _ in range(max(1, hops)):
        cited = (network.ties.T @ frontier) > 0
        new = cited & ~found
        if not new.any():
            break
        found |= new
        frontier = new.astype(float)
    return found & ~seeds


def _found_again(score: np.ndarray, hidden: np.ndarray) -> float:
    """Share of the hidden channels among the first *k* candidates by ``score``, *k* their number. Candidates
    with the same score at the cut share the places left, as on average over every order of them."""
    k = int(hidden.sum())
    if not k:
        return float("nan")
    cut = np.sort(score)[::-1][k - 1]
    above = score > cut
    tied = score == cut
    places = k - int(above.sum())
    return float((hidden[above].sum() + places * hidden[tied].sum() / tied.sum()) / k)


def _auc(score: np.ndarray, hidden: np.ndarray) -> float:
    """Chance that a hidden channel has a higher score than an environment channel, a tie counting one half."""
    positives = int(hidden.sum())
    negatives = hidden.size - positives
    if not positives or not negatives:
        return float("nan")
    ranks = rankdata(score)
    return float((ranks[hidden].sum() - positives * (positives + 1) / 2) / (positives * negatives))


def _holdout(network: _Network, target: np.ndarray, hops: int) -> dict[str, Any]:
    """How well each score finds in-target channels among the environment, measured by hiding some (module
    docstring). ``target`` is the mask of the in-target channels."""
    tied = target & (np.asarray(network.ties.sum(axis=1)).ravel() + np.asarray(network.ties.sum(axis=0)).ravel() > 0)
    members = np.flatnonzero(tied)
    if members.size < HOLDOUT_MIN_TARGET:
        return {"skipped": "too_few", "target": int(members.size), "minimum": HOLDOUT_MIN_TARGET}
    hide = max(1, round(HOLDOUT_SHARE * members.size))
    rng = np.random.default_rng(HOLDOUT_SEED)
    keys = [key for key, _label in SCORES]
    found: dict[str, list[float]] = {key: [] for key in keys}
    auc: dict[str, list[float]] = {key: [] for key in keys}
    of_hidden: dict[str, list[np.ndarray]] = {key: [] for key in keys}
    of_others: dict[str, list[np.ndarray]] = {key: [] for key in keys}
    reached_share: list[float] = []
    candidates_count: list[int] = []
    for _ in range(HOLDOUT_RUNS):
        hidden = np.zeros(target.size, dtype=bool)
        hidden[rng.choice(members, size=hide, replace=False)] = True
        seeds = target & ~hidden
        candidates = _reached(network, seeds, hops)
        reached_share.append(float((hidden & candidates).sum() / hide))
        inside = np.flatnonzero(candidates)
        truth = hidden[inside]
        if not truth.any() or truth.all():
            continue
        candidates_count.append(int(inside.size))
        scores = _scores(network, seeds, seeds | candidates)
        for key in keys:
            values = np.nan_to_num(scores[key][inside], nan=0.0)
            found[key].append(_found_again(values, truth))
            auc[key].append(_auc(values, truth))
            of_hidden[key].append(values[truth])
            of_others[key].append(values[~truth])
    if not candidates_count:
        return {"skipped": "not_reached", "target": int(members.size), "reached": _mean(reached_share)}

    def quartiles(parts: list[np.ndarray]) -> list[float]:
        return [float(v) for v in np.quantile(np.concatenate(parts), [0.25, 0.5, 0.75])]

    result = {
        "runs": len(candidates_count),
        "hidden": int(hide),
        "hidden_share": HOLDOUT_SHARE,
        "target": int(members.size),
        "candidates": _mean(candidates_count),
        "reached": _mean(reached_share),
        "reached_min": float(min(reached_share)),
        "scores": {
            key: {
                "found": _mean(found[key]),
                "found_min": float(min(found[key])),
                "found_max": float(max(found[key])),
                "auc": _mean(auc[key]),
                "hidden_quartiles": quartiles(of_hidden[key]),
                "environment_quartiles": quartiles(of_others[key]),
            }
            for key in keys
        },
    }
    result["order_by"] = max(keys, key=lambda key: (round(result["scores"][key]["found"], 6), -keys.index(key)))
    return result


def _mean(values: list[float] | list[int]) -> float:
    return float(np.mean(values)) if values else float("nan")


# ── The payload ───────────────────────────────────────────────────────────────────────────────────────────


def compute_boundary(
    graph: nx.DiGraph, graph_data: dict[str, Any] | None = None, made: dict[int, int] | None = None
) -> dict[str, Any] | None:
    """The boundary payload (module docstring): the check of the scores and one row per environment channel,
    ordered by the score that found most hidden in-target channels. ``made`` = :func:`citations_made` for the
    graph's channels. ``None`` for a graph without an environment channel: there is no boundary to look
    across."""
    network = _Network(graph, made)
    environment = network.depth >= 1
    target = network.depth == 0
    if not environment.any() or not target.any():
        return None
    depths = sorted({int(d) for d in network.depth[environment]})
    check = _holdout(network, target, depths[-1])
    order_by = check.get("order_by") or DEFAULT_ORDER
    scores = _scores(network, target, np.ones(len(network.ids), dtype=bool))

    described = {str(node["id"]): node for node in (graph_data or {}).get("nodes", [])}
    keys = [key for key, _label in SCORES]
    preference = [order_by, *(key for key in keys if key != order_by)]

    def standing(i: int) -> tuple:
        return (*(-float(np.nan_to_num(scores[key][i], nan=-1.0)) for key in preference), str(network.ids[i]))

    channels = []
    for rank, i in enumerate(sorted(np.flatnonzero(environment), key=standing), start=1):
        node = network.ids[i]
        about = described.get(str(node)) or graph.nodes[node].get("data") or {}
        share, share_low = scores["share_to_target"][i], scores["share_low"][i]
        channels.append(
            {
                "rank": rank,
                "id": str(node),
                "label": about.get("label") or str(node),
                "url": about.get("url") or "",
                "depth": int(network.depth[i]),
                "share_low": None if np.isnan(share_low) else round(float(share_low), 6),
                "share_to_target": None if np.isnan(share) else round(float(share), 6),
                "seed_pagerank": round(float(scores["seed_pagerank"][i]), 8),
                "mutual": int(scores["mutual"][i]),
                "cited_by": int(scores["cited_by"][i]),
                "cites": int(scores["cites"][i]),
                "citations_to": int(round(scores["citations_to"][i])),
                "citations_made": int(round(network.made[i])),
                "citations_from": int(round(scores["citations_from"][i])),
                "messages": about.get("messages_count"),
                "subscribers": about.get("fans"),
            }
        )
    return {
        "target": int(target.sum()),
        "environment": int(environment.sum()),
        "depths": [{"depth": depth, "channels": int((network.depth == depth).sum())} for depth in depths],
        "scores": [{"key": key, "label": label} for key, label in SCORES],
        "order_by": order_by,
        "share_basis": network.share_basis,
        "check": check,
        "channels": channels,
    }


# ── Flat rows for XLSX / CSV ──────────────────────────────────────────────────────────────────────────────

# Readable headers, as boundary.xlsx shows them; boundary.csv writes them in snake_case.
CHANNEL_COLUMNS: tuple[str, ...] = (
    "Rank",
    "Channel ID",
    "Channel",
    "URL",
    "Environment depth",
    "Share to target, at least",
    "Share to target",
    "Seed PageRank",
    "Mutual",
    "Cited by",
    "Cites",
    "Citations to target",
    "Citations made",
    "Citations from target",
    "Messages",
    "Subscribers",
)
CHECK_COLUMNS: tuple[str, ...] = (
    "Score",
    "Found again",
    "Found again (lowest run)",
    "Found again (highest run)",
    "Above an environment channel",
    "Hidden in-target: lower quartile",
    "Hidden in-target: median",
    "Hidden in-target: upper quartile",
    "Environment: lower quartile",
    "Environment: median",
    "Environment: upper quartile",
)


def channel_rows(payload: dict[str, Any]) -> list[list[Any]]:
    """One :data:`CHANNEL_COLUMNS` row per environment channel, in the payload's order."""
    return [
        [
            channel["rank"],
            int_id(channel["id"]),
            channel["label"],
            channel["url"],
            channel["depth"],
            channel["share_low"],
            channel["share_to_target"],
            channel["seed_pagerank"],
            channel["mutual"],
            channel["cited_by"],
            channel["cites"],
            channel["citations_to"],
            channel["citations_made"],
            channel["citations_from"],
            channel["messages"],
            channel["subscribers"],
        ]
        for channel in payload.get("channels") or []
    ]


def check_rows(payload: dict[str, Any]) -> list[list[Any]]:
    """One :data:`CHECK_COLUMNS` row per score; none when the check did not run."""
    figures = (payload.get("check") or {}).get("scores") or {}
    return [
        [
            SCORE_LABELS[key],
            figures[key]["found"],
            figures[key]["found_min"],
            figures[key]["found_max"],
            figures[key]["auc"],
            *figures[key]["hidden_quartiles"],
            *figures[key]["environment_quartiles"],
        ]
        for key, _label in SCORES
        if key in figures
    ]
