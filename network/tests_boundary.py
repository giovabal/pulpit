"""Tests of the boundary analysis (network.boundary): the scores of the environment channels as candidates for
the target, and the check that says how well each score finds in-target channels."""

import datetime

from django.test import SimpleTestCase, TestCase

from network import boundary
from network.boundary import (
    _auc,
    _found_again,
    _Network,
    _reached,
    _seed_pagerank,
    citations_made,
    compute_boundary,
    wilson_lower,
)
from network.graph_builder import build_graph
from network.utils import DEAD_LEAVES_KEY
from webapp.models import Channel, Message
from webapp.test_helpers import make_channel, make_label

import networkx as nx
import numpy as np
from scipy import sparse


def _graph(edges: dict[tuple[str, str], int], depth: dict[str, int]) -> nx.DiGraph:
    """A graph as ``build_graph`` leaves it: ``edges`` = citations by (citing, cited), ``depth`` per channel."""
    graph = nx.DiGraph()
    for node, level in depth.items():
        graph.add_node(node, data={"environment_depth": level, "label": f"Channel {node}"})
    for (citing, cited), count in edges.items():
        graph.add_edge(citing, cited, weight=1.0, weight_raw=1.0, weight_forwards=float(count), weight_mentions=0.0)
    return graph


class ScoreTests(SimpleTestCase):
    def test_wilson_lower_end(self) -> None:
        low = wilson_lower(np.array([1, 90, 0, 0]), np.array([1, 100, 10, 0]))
        self.assertAlmostEqual(low[0], 0.2065, places=3)  # one citation, of the target: 100%, at least 21%
        self.assertAlmostEqual(low[1], 0.8256, places=3)
        self.assertEqual(low[2], 0.0)
        self.assertTrue(np.isnan(low[3]))  # no citation, no share
        # The same share on more citations stands higher.
        self.assertLess(wilson_lower(np.array([2]), np.array([4]))[0], wilson_lower(np.array([50]), np.array([100]))[0])

    def test_seed_pagerank_is_networkx_personalised_pagerank(self) -> None:
        rng = np.random.default_rng(0)
        dense = np.triu(rng.random((12, 12)) * (rng.random((12, 12)) < 0.4), 1)
        dense[:, 11] = 0  # a channel without a tie: the walk goes back to the seeds
        dense[11, :] = 0
        walk = sparse.csr_matrix(dense + dense.T)
        seeds = np.zeros(12, dtype=bool)
        seeds[[0, 3, 7]] = True
        rank = _seed_pagerank(walk, seeds)
        self.assertAlmostEqual(rank.sum(), 1.0, places=9)
        graph = nx.from_scipy_sparse_array(walk)
        start = {node: float(seeds[node]) for node in graph}
        expected = nx.pagerank(
            graph, alpha=boundary.SEED_PAGERANK_DAMPING, personalization=start, dangling=start, tol=1e-12
        )
        np.testing.assert_allclose(rank, [expected[node] for node in range(12)], atol=1e-8)
        self.assertEqual(rank[11], 0.0)
        self.assertEqual(_seed_pagerank(walk, np.zeros(12, dtype=bool)).sum(), 0.0)

    def test_found_again_shares_the_places_of_a_tie(self) -> None:
        hidden = np.array([True, False, True, False])
        # Two hidden channels, so the first two places count. The first holds one; the two channels tied for the
        # second place, one of them hidden, share it.
        self.assertAlmostEqual(_found_again(np.array([3.0, 2.0, 2.0, 1.0]), hidden), 0.75)
        self.assertEqual(_found_again(np.array([4.0, 1.0, 3.0, 2.0]), hidden), 1.0)
        self.assertEqual(_found_again(np.array([1.0, 4.0, 2.0, 3.0]), hidden), 0.0)
        # A score that tells nothing finds them at the rate of chance.
        self.assertAlmostEqual(_found_again(np.zeros(4), hidden), 0.5)

    def test_auc(self) -> None:
        hidden = np.array([True, True, False, False])
        self.assertEqual(_auc(np.array([4.0, 3.0, 2.0, 1.0]), hidden), 1.0)
        self.assertEqual(_auc(np.array([1.0, 2.0, 3.0, 4.0]), hidden), 0.0)
        self.assertEqual(_auc(np.ones(4), hidden), 0.5)
        self.assertTrue(np.isnan(_auc(np.ones(2), np.array([True, True]))))

    def test_reached_follows_the_citations_hop_by_hop(self) -> None:
        graph = _graph(
            {("s", "a"): 1, ("a", "b"): 1, ("b", "c"): 1, ("x", "s"): 1}, {"s": 0, "a": 1, "b": 2, "c": 3, "x": 1}
        )
        network = _Network(graph)
        seeds = np.array([node == "s" for node in network.ids])
        names = lambda mask: {network.ids[i] for i in np.flatnonzero(mask)}  # noqa: E731
        self.assertEqual(names(_reached(network, seeds, 1)), {"a"})
        self.assertEqual(names(_reached(network, seeds, 2)), {"a", "b"})
        # A channel that cites the seeds without being cited is never reached: the crawl follows citations out.
        self.assertNotIn("x", names(_reached(network, seeds, 5)))


def _planted(members: int = 6, sources: int = 30, target: int = 30) -> tuple[nx.DiGraph, dict[int, int]]:
    """A target of channels citing each other, with two kinds of environment channel around it: *members in all
    but the label*, which cite the target and little else, and *sources*, which the target cites and which cite
    the rest of Telegram. Ids are numbers, as in a real graph; returns the graph and every citation each channel
    makes."""
    rng = np.random.default_rng(7)
    depth: dict[str, int] = {}
    edges: dict[tuple[str, str], int] = {}
    made: dict[int, int] = {}
    core = [str(i) for i in range(1, target + 1)]
    alike = [str(i) for i in range(101, 101 + members)]
    apart = [str(i) for i in range(201, 201 + sources)]
    for node in core:
        depth[node] = 0
        for other in rng.choice([n for n in core if n != node], size=6, replace=False):
            edges[(node, str(other))] = int(rng.integers(2, 9))
        for other in rng.choice(apart, size=4, replace=False):
            edges[(node, str(other))] = int(rng.integers(1, 6))
    for node in alike:
        depth[node] = 1
        for other in rng.choice(core, size=8, replace=False):
            edges[(node, str(other))] = int(rng.integers(3, 9))
        for other in rng.choice(core, size=3, replace=False):
            edges[(str(other), node)] = int(rng.integers(1, 4))
    for node in apart:
        depth[node] = 1
        edges[(node, str(rng.choice(core)))] = 1
    graph = _graph(edges, depth)
    for node in graph:
        inside = sum(count for (citing, _cited), count in edges.items() if citing == node)
        # A source cites a thousand channels the analysis never saw; the others cite inside it.
        made[int(node)] = inside + (1000 if node in apart else 2)
    return graph, made


class ComputeBoundaryTests(SimpleTestCase):
    def test_the_channels_turned_to_the_target_come_first(self) -> None:
        graph, made = _planted()
        payload = compute_boundary(graph, made=made)
        self.assertEqual((payload["target"], payload["environment"]), (30, 36))
        self.assertEqual(payload["depths"], [{"depth": 1, "channels": 36}])
        self.assertEqual(payload["share_basis"], "citations_made")
        first = [channel["id"] for channel in payload["channels"][:6]]
        self.assertEqual({int(i) // 100 for i in first}, {1})  # the six look-alikes, before any source
        self.assertEqual([channel["rank"] for channel in payload["channels"]], list(range(1, 37)))
        top = payload["channels"][0]
        self.assertGreater(top["share_to_target"], 0.9)
        self.assertLess(top["share_low"], top["share_to_target"])
        self.assertEqual(top["cites"], 8)
        self.assertEqual(top["label"], f"Channel {top['id']}")
        source = next(channel for channel in payload["channels"] if channel["id"] == "201")
        self.assertLess(source["share_to_target"], 0.01)  # one citation of the target in a thousand
        self.assertEqual(source["citations_made"], 1001)
        self.assertTrue(all(0.0 <= channel["share_to_target"] <= 1.0 for channel in payload["channels"]))

    def test_the_check_says_which_score_finds_in_target_channels(self) -> None:
        # Sources only around the target: with look-alikes among them, the check would count each one found
        # before a hidden in-target channel as a miss, though it is what the page is for.
        graph, made = _planted(members=0)
        payload = compute_boundary(graph, made=made)
        check = payload["check"]
        self.assertEqual((check["runs"], check["hidden"], check["target"]), (boundary.HOLDOUT_RUNS, 6, 30))
        self.assertEqual(set(check["scores"]), {key for key, _label in boundary.SCORES})
        self.assertIn(payload["order_by"], check["scores"])
        best = check["scores"][payload["order_by"]]
        self.assertEqual(best["found"], max(figures["found"] for figures in check["scores"].values()))
        # In-target channels cite each other; a source cites the target once in a thousand: the share tells them.
        self.assertGreater(check["scores"]["share_low"]["found"], 0.6)
        self.assertGreater(check["scores"]["share_low"]["auc"], 0.9)
        self.assertGreater(check["scores"]["share_low"]["found"], check["scores"]["cited_by"]["found"])
        self.assertGreater(check["reached"], 0.9)  # each in-target channel is cited by some of the others
        for figures in check["scores"].values():
            self.assertLessEqual(figures["found_min"], figures["found"])
            self.assertLessEqual(figures["found"], figures["found_max"])
            self.assertEqual(len(figures["hidden_quartiles"]), 3)
        # The same graph, the same figures: the draws are seeded.
        self.assertEqual(compute_boundary(graph, made=made)["check"], check)

    def test_rows_follow_their_columns(self) -> None:
        graph, made = _planted()
        payload = compute_boundary(graph, made=made)
        rows = boundary.channel_rows(payload)
        self.assertEqual(len(rows), 36)
        self.assertTrue(all(len(row) == len(boundary.CHANNEL_COLUMNS) for row in rows))
        self.assertIsInstance(rows[0][boundary.CHANNEL_COLUMNS.index("Channel ID")], int)
        check = boundary.check_rows(payload)
        self.assertEqual([row[0] for row in check], [label for _key, label in boundary.SCORES])
        self.assertTrue(all(len(row) == len(boundary.CHECK_COLUMNS) for row in check))

    def test_no_environment_no_boundary(self) -> None:
        graph = _graph({("1", "2"): 3, ("2", "1"): 1}, {"1": 0, "2": 0})
        self.assertIsNone(compute_boundary(graph))
        self.assertEqual(boundary.observed_channels(graph), ([1, 2], 0))

    def test_a_small_target_is_ranked_without_the_check(self) -> None:
        graph = _graph(
            {("1", "2"): 3, ("2", "1"): 1, ("1", "9"): 2, ("9", "2"): 4, ("2", "8"): 1},
            {"1": 0, "2": 0, "9": 1, "8": 1},
        )
        payload = compute_boundary(graph)
        self.assertEqual(payload["check"], {"skipped": "too_few", "target": 2, "minimum": boundary.HOLDOUT_MIN_TARGET})
        self.assertEqual(payload["order_by"], boundary.DEFAULT_ORDER)
        self.assertEqual(payload["share_basis"], "graph_events")
        self.assertEqual([channel["id"] for channel in payload["channels"]], ["9", "8"])
        nine, eight = payload["channels"]
        self.assertEqual((nine["share_to_target"], nine["cited_by"], nine["cites"], nine["mutual"]), (1.0, 1, 1, 0))
        # A channel that cites nobody has no share, and is listed last.
        self.assertIsNone(eight["share_to_target"])
        self.assertIsNone(eight["share_low"])
        self.assertEqual(boundary.check_rows(payload), [])

    def test_dead_leaves_are_no_candidates(self) -> None:
        graph = _graph({("1", "2"): 3, ("1", "9"): 2, ("9", "2"): 4, ("2", "7"): 5}, {"1": 0, "2": 0, "9": 1, "7": 1})
        graph.graph[DEAD_LEAVES_KEY] = frozenset({"7"})  # cited only: its own citations were never read
        payload = compute_boundary(graph)
        self.assertEqual([channel["id"] for channel in payload["channels"]], ["9"])
        self.assertEqual(boundary.observed_channels(graph), ([1, 2, 9], 1))

    def test_self_citations_count_for_nothing(self) -> None:
        graph = _graph({("1", "2"): 3, ("1", "9"): 2, ("9", "2"): 4, ("9", "9"): 50}, {"1": 0, "2": 0, "9": 1})
        (nine,) = compute_boundary(graph)["channels"]
        self.assertEqual((nine["citations_to"], nine["citations_made"], nine["share_to_target"]), (4, 4, 1.0))


def _at(month: int, day: int) -> datetime.datetime:
    return datetime.datetime(2023, month, day, 12, tzinfo=datetime.UTC)


class CitationsMadeTests(TestCase):
    """Every citation a channel makes, in the graph or not: the denominator of the share to target."""

    def setUp(self) -> None:
        label = make_label("Org")
        self.a = make_channel(telegram_id=1, label=label, title="A")
        self.b = make_channel(telegram_id=2, label=label, title="B")
        self.e = make_channel(telegram_id=10, title="E", environment_depth=1, in_degree=1)
        self.far = Channel.objects.create(telegram_id=99, title="Far")  # never crawled: outside every graph
        self._telegram_id = 100

    def _post(self, channel, when, forwarded_from=None, mentions=()) -> Message:
        self._telegram_id += 1
        message = Message.objects.create(
            telegram_id=self._telegram_id, channel=channel, date=when, forwarded_from=forwarded_from
        )
        message.references.set(mentions)
        return message

    def test_counts_citations_of_channels_outside_the_graph(self) -> None:
        self._post(self.a, _at(3, 1), forwarded_from=self.e)
        self._post(self.e, _at(3, 2), forwarded_from=self.a)  # of the target
        self._post(self.e, _at(3, 3), forwarded_from=self.far)  # of a channel no graph holds
        self._post(self.e, _at(3, 4), mentions=[self.b, self.far])  # two mentions, two citations
        self._post(self.e, _at(3, 5), forwarded_from=self.far, mentions=[self.far])  # the forward, counted once
        self._post(self.e, _at(3, 6), forwarded_from=self.e)  # itself: no citation
        self._post(self.e, _at(3, 7), mentions=[self.e])
        self._post(self.e, _at(3, 8))  # no citation at all
        ids = [self.a.pk, self.b.pk, self.e.pk]
        made = citations_made(ids, environment_depth=1)
        self.assertEqual(made, {self.a.pk: 1, self.e.pk: 5})
        self.assertEqual(citations_made(ids, environment_depth=1, include_mentions=False)[self.e.pk], 3)
        # Without an environment level the environment's messages are outside the analysis.
        self.assertEqual(citations_made(ids), {self.a.pk: 1})
        self.assertEqual(citations_made(ids, environment_depth=1, start_date=datetime.date(2023, 3, 4))[self.e.pk], 3)

    def test_the_share_counts_what_leaves_the_graph(self) -> None:
        self._post(self.a, _at(3, 1), forwarded_from=self.e)
        self._post(self.a, _at(3, 1), forwarded_from=self.b)
        self._post(self.b, _at(3, 1), forwarded_from=self.a)
        self._post(self.e, _at(3, 2), forwarded_from=self.a)
        for day in range(3, 6):
            self._post(self.e, _at(3, day), forwarded_from=self.far)
        graph, *_ = build_graph(environment_depth=1)
        ids, environment = boundary.observed_channels(graph)
        self.assertEqual((sorted(ids), environment), (sorted([self.a.pk, self.b.pk, self.e.pk]), 1))
        payload = compute_boundary(graph, made=citations_made(ids, environment_depth=1))
        (candidate,) = payload["channels"]
        self.assertEqual((candidate["citations_to"], candidate["citations_made"]), (1, 4))
        self.assertEqual(candidate["share_to_target"], 0.25)
        # Read inside the graph alone, the same channel would look wholly turned to the target.
        self.assertEqual(compute_boundary(graph)["channels"][0]["share_to_target"], 1.0)
