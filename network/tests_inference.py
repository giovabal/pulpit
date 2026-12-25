"""Tests of the inference layer: label mixing, whole-network significance, MRQAP and the dyadic export."""

import csv
import datetime
import io
import json
import tempfile
from collections import Counter
from pathlib import Path
from unittest.mock import patch

from django.core.management import call_command
from django.test import TestCase, override_settings

from network import community_stats, dyads, label_mixing, mrqap, network_nulls
from network.graph_builder import build_graph
from network.utils import citation_count, dead_leaf_ids
from webapp.models import Message
from webapp.test_helpers import attribute, label_group, make_channel, make_label

import networkx as nx
import numpy as np


def _labelled_graph(edges: list[tuple[str, str]], labels: dict[str, int], group_id: int = 1) -> nx.DiGraph:
    """A hand-built citation graph whose nodes carry ``group_partitions`` like ``build_graph``'s."""
    graph = nx.DiGraph()
    for node, label in labels.items():
        graph.add_node(node, data={"group_partitions": {group_id: (label, "#000000")}})
    for u, v in edges:
        graph.add_edge(u, v, weight=1.0, weight_raw=1.0, weight_forwards=2.0, weight_mentions=0.0, weight_copies=0.0)
    return graph


def _mixing(graph: nx.DiGraph, labels: dict[str, int], permutations: int = 500, seed: int = 7) -> dict:
    return label_mixing._group_mixing(
        graph, 1, "Group", labels, {1: "A", 2: "B", 3: "C"}, permutations=permutations, seed=seed, reference_graphs=40
    )


class LabelMixingTests(TestCase):
    def setUp(self) -> None:
        self.labels = {"a1": 1, "a2": 1, "a3": 1, "b1": 2, "b2": 2, "b3": 2}

    def test_perfect_homophily(self) -> None:
        edges = [("a1", "a2"), ("a2", "a3"), ("a3", "a1"), ("b1", "b2"), ("b2", "b3"), ("b3", "b1")]
        result = _mixing(_labelled_graph(edges, self.labels), self.labels)
        self.assertAlmostEqual(result["assortativity"]["ties"]["value"], 1.0)
        self.assertAlmostEqual(result["ei_index"]["value"], -1.0)
        for row in result["rows"]:
            self.assertAlmostEqual(row["baseline_share"], 0.4)  # (3 − 1) / (6 − 1)
            self.assertAlmostEqual(row["ih_out"], 1.0)
            self.assertAlmostEqual(row["ih_in"], 1.0)

    def test_planted_homophily_is_significant(self) -> None:
        # Six channels allow only ten distinct relabellings; twenty per label give the test power.
        labels = {f"{side}{i}": label for side, label in (("a", 1), ("b", 2)) for i in range(20)}
        edges = [(f"{s}{i}", f"{s}{(i + k) % 20}") for s in "ab" for i in range(20) for k in (1, 2)]
        edges += [("a0", "b0"), ("b5", "a5")]
        result = _mixing(_labelled_graph(edges, labels), labels, permutations=400)
        self.assertGreater(result["assortativity"]["ties"]["value"], 0.9)
        self.assertLess(result["assortativity"]["ties"]["p"], 0.05)
        self.assertTrue(all(row["ih_out_q"] < 0.05 for row in result["rows"]))

    def test_heterophily_is_negative(self) -> None:
        edges = [("a1", "b1"), ("a2", "b2"), ("a3", "b3"), ("b1", "a2"), ("b2", "a3"), ("b3", "a1")]
        result = _mixing(_labelled_graph(edges, self.labels), self.labels)
        self.assertLess(result["assortativity"]["ties"]["value"], 0)
        self.assertAlmostEqual(result["ei_index"]["value"], 1.0)
        for row in result["rows"]:
            self.assertAlmostEqual(row["ih_out"], (0 - 0.4) / (1 - 0.4), places=4)

    def test_assortativity_matches_networkx(self) -> None:
        rng = np.random.default_rng(3)
        nodes = [f"n{i}" for i in range(30)]
        labels = {n: int(rng.integers(1, 4)) for n in nodes}
        edges = sorted({(u, v) for u, v in rng.choice(nodes, size=(120, 2)).tolist() if u != v})
        graph = _labelled_graph(edges, labels)
        result = _mixing(graph, labels, permutations=200)
        check = nx.DiGraph(graph)
        for node, label in labels.items():
            check.nodes[node]["lab"] = label
        self.assertAlmostEqual(
            result["assortativity"]["ties"]["value"], nx.attribute_assortativity_coefficient(check, "lab"), places=5
        )
        # Random labels: no homophily to find.
        self.assertGreater(result["assortativity"]["ties"]["p"], 0.05)

    def test_inbreeding_homophily_hand_computed(self) -> None:
        labels = {"a1": 1, "a2": 1, "b1": 2, "b2": 2, "b3": 2}
        # a1 cites a2 and b1 → H_out(A) = 1/2 over A's two sent ties … plus a2 → b2: H_out(A) = 1/3.
        edges = [("a1", "a2"), ("a1", "b1"), ("a2", "b2"), ("b1", "b2"), ("b2", "b3"), ("b3", "a1")]
        result = _mixing(_labelled_graph(edges, labels), labels, permutations=100)
        row_a = next(r for r in result["rows"] if r["label"] == "A")
        w = (2 - 1) / (5 - 1)
        self.assertAlmostEqual(row_a["h_out"], round(1 / 3, 4))
        self.assertAlmostEqual(row_a["ih_out"], round((1 / 3 - w) / (1 - w), 4))
        self.assertAlmostEqual(row_a["h_in"], round(1 / 2, 4))  # A receives a1→a2 and b3→a1

    def test_flows_sum_to_the_ties_and_citations(self) -> None:
        edges = [("a1", "a2"), ("a1", "b1"), ("b1", "b2"), ("b2", "a3"), ("a3", "a1")]
        result = _mixing(_labelled_graph(edges, self.labels), self.labels, permutations=100)
        flows = result["flows"]
        self.assertEqual(sum(map(sum, flows["ties"])), len(edges))
        self.assertEqual(sum(map(sum, flows["citations"])), 2 * len(edges))
        expected = sum(v for row in flows["expected_ties"] for v in row)
        self.assertAlmostEqual(expected, len(edges), places=2)  # the random graphs move ties, never add any
        expected_citations = sum(v for row in flows["expected_citations"] for v in row)
        self.assertAlmostEqual(expected_citations, 2 * len(edges), places=1)  # nor citations

    def test_seeded_results_are_reproducible(self) -> None:
        edges = [("a1", "a2"), ("a2", "b1"), ("b1", "b2"), ("b3", "a1"), ("a3", "b3")]
        graph = _labelled_graph(edges, self.labels)
        self.assertEqual(_mixing(graph, self.labels, seed=11), _mixing(graph, self.labels, seed=11))

    def test_single_channel_label_has_no_inbreeding_homophily(self) -> None:
        labels = {**self.labels, "c1": 3}
        edges = [("a1", "a2"), ("c1", "a1"), ("b1", "c1"), ("b2", "b3")]
        result = _mixing(_labelled_graph(edges, labels), labels, permutations=100)
        row_c = next(r for r in result["rows"] if r["label"] == "C")
        self.assertEqual(row_c["channels"], 1)
        self.assertIsNone(row_c["ih_out"])
        self.assertIsNone(row_c["ih_in_q"])

    def test_a_label_with_no_share_to_test_stays_out_of_the_correction(self) -> None:
        """A label of two channels that cite nobody has no share of sent ties inside: nothing is tested on that
        side, so it gives no p-value to the Benjamini–Hochberg family of the other labels."""
        from network.robustness import bh_adjust

        labels = {"a1": 1, "a2": 1, "a3": 1, "b1": 2, "b2": 2, "b3": 2, "c1": 3, "c2": 3}
        # C is cited (by a3 and b3) and cites nobody.
        edges = [("a1", "a2"), ("a2", "a3"), ("a3", "a1"), ("b1", "b2"), ("b2", "b3"), ("a3", "c1"), ("b3", "c2")]
        result = _mixing(_labelled_graph(edges, labels), labels, permutations=400)
        rows = {row["label"]: row for row in result["rows"]}
        self.assertIsNone(rows["C"]["h_out"])
        self.assertIsNone(rows["C"]["ih_out_p"])
        self.assertIsNone(rows["C"]["ih_out_q"])
        tested = [(name, side) for name in "ABC" for side in ("out", "in") if rows[name][f"ih_{side}_p"] is not None]
        self.assertEqual(len(tested), 5)  # every side of every label but C's sent ties
        # The q-values are the Benjamini–Hochberg adjustment of the p-values reported, and of no other.
        # (Both are rounded to four decimals in the rows: compared to three.)
        expected = bh_adjust([rows[name][f"ih_{side}_p"] for name, side in tested])
        for (name, side), q in zip(tested, expected, strict=True):
            self.assertAlmostEqual(rows[name][f"ih_{side}_q"], q, places=3)

    def test_row_layouts_match_their_columns(self) -> None:
        edges = [("a1", "a2"), ("a1", "b1"), ("b1", "b2")]
        payload = {"permutations": 50, "groups": [_mixing(_labelled_graph(edges, self.labels), self.labels, 50)]}
        for rows, columns in (
            (label_mixing.group_rows(payload, "All"), label_mixing.GROUP_COLUMNS),
            (label_mixing.label_rows(payload, "All"), label_mixing.LABEL_COLUMNS),
            (label_mixing.flow_rows(payload, "All"), label_mixing.FLOW_COLUMNS),
        ):
            self.assertTrue(rows)
            self.assertTrue(all(len(row) == len(columns) for row in rows))


def _degree_wired(seed: int, hubs: int = 3, others: int = 24) -> tuple[list[tuple[str, str]], dict[str, int]]:
    """Ties drawn by popularity alone: a few much-cited channels in a label of their own, two plain labels."""
    rng = np.random.default_rng(seed)
    plain = [f"{side}{i}" for side in "ab" for i in range(others)]
    labels = {**{f"h{i}": 3 for i in range(hubs)}, **{n: 1 if n[0] == "a" else 2 for n in plain}}
    nodes = list(labels)
    pull = np.array([12.0 if n[0] == "h" else 1.0 for n in nodes])
    edges = set()
    for node in plain:
        for target in rng.choice(nodes, size=5, replace=False, p=pull / pull.sum()).tolist():
            if target != node:
                edges.add((node, target))
    return sorted(edges), labels


def _inward_labels(seed: int, to_the_next: bool = False) -> tuple[list[tuple[str, str]], dict[str, int]]:
    """Three labels of twenty channels that cite four of their own each, and one or two channels of another label:
    any other channel at random, or (``to_the_next``) only channels of the label that follows."""
    rng = np.random.default_rng(seed)
    labels = {f"{side}{i}": label for label, side in enumerate("abc", start=1) for i in range(20)}
    edges = {(f"{s}{i}", f"{s}{(i + k) % 20}") for s in "abc" for i in range(20) for k in (1, 2, 3, 4)}
    following = {"a": "b", "b": "c", "c": "a"}
    for node in labels:
        others = [n for n in labels if n[0] != node[0] and (not to_the_next or n[0] == following[node[0]])]
        for target in rng.choice(others, size=2, replace=False).tolist():
            edges.add((node, target))
    return sorted(edges), labels


class LabelFlowTests(TestCase):
    """The flow matrix: expected ties from the channels' degrees, the test by label permutation."""

    def test_reference_graphs_keep_every_channels_ties_and_citations(self) -> None:
        rng = np.random.default_rng(2)
        pairs = sorted({(int(u), int(v)) for u, v in rng.integers(0, 14, size=(60, 2)) if u != v})
        src, dst = np.array([u for u, _v in pairs]), np.array([v for _u, v in pairs])
        cites = rng.integers(1, 9, size=len(pairs)).astype(float)
        reference = label_mixing._flow_reference(14, src, dst, cites, graphs=30, seed=3)
        np.testing.assert_allclose(reference.ties.sum(axis=1), np.bincount(src, minlength=14))
        np.testing.assert_allclose(reference.ties.sum(axis=0), np.bincount(dst, minlength=14))
        np.testing.assert_allclose(reference.citations.sum(axis=1), np.bincount(src, weights=cites, minlength=14))
        self.assertTrue(np.all(np.diagonal(reference.ties) == 0))

    def test_reference_graphs_keep_mutual_ties_mutual(self) -> None:
        ring = [(i, (i + k) % 12) for i in range(12) for k in (1, 2)]
        pairs = sorted(set(ring) | {(v, u) for u, v in ring})  # every tie returned
        src, dst = np.array([u for u, _v in pairs]), np.array([v for _u, v in pairs])
        reference = label_mixing._flow_reference(12, src, dst, np.ones(len(pairs)), graphs=20, seed=5)
        np.testing.assert_allclose(reference.ties, reference.ties.T)
        self.assertLess(reference.ties.max(), 1.0)  # and the pairs did move

    def test_deviation_matches_the_sums_over_pairs(self) -> None:
        rng = np.random.default_rng(4)
        n, n_labels = 11, 3
        ties = rng.random((n, n)) * 0.6
        np.fill_diagonal(ties, 0.0)
        reference = label_mixing._FlowReference(ties=ties, spread=ties * (1 - ties), citations=ties * 3.0, graphs=10)
        labels = np.array([0, 2, 1, 1, 0, 2, 2, 1, 0, 1, 2])
        sizes = np.bincount(labels, minlength=n_labels)
        observed = rng.integers(0, 6, size=(n_labels, n_labels)).astype(float)
        deviation = label_mixing._FlowDeviation(reference, sizes, int(observed.sum()))
        expected, citations = deviation.expected(labels)
        z, inside = deviation.of(labels, observed)
        inside_variance = 0.0
        for a in range(n_labels):
            for b in range(n_labels):
                block = ties[np.ix_(labels == a, labels == b)]
                self.assertAlmostEqual(expected[a, b], block.sum())
                self.assertAlmostEqual(citations[a, b], 3.0 * block.sum())
                variance = (
                    (block * (1 - block)).sum()
                    * (1 - observed[a].sum() / observed.sum())
                    * (1 - observed[:, b].sum() / observed.sum())
                )
                self.assertAlmostEqual(z[a, b], (observed[a, b] - block.sum()) / variance**0.5, places=6)
                if a == b:
                    inside_variance += variance
        self.assertAlmostEqual(inside, (np.trace(observed) - np.trace(expected)) / inside_variance**0.5, places=6)

    def test_expected_flows_keep_each_labels_ties(self) -> None:
        edges, labels = _degree_wired(1)
        flows = _mixing(_labelled_graph(edges, labels), labels, permutations=50)["flows"]
        ties, expected = np.array(flows["ties"], dtype=float), np.array(flows["expected_ties"], dtype=float)
        np.testing.assert_allclose(expected.sum(axis=1), ties.sum(axis=1), atol=0.01)
        np.testing.assert_allclose(expected.sum(axis=0), ties.sum(axis=0), atol=0.01)

    def test_a_much_cited_label_is_not_read_as_sought_after(self) -> None:
        # Nobody prefers anybody: the three much-cited channels draw ties by their popularity alone.
        edges, labels = _degree_wired(1)
        result = _mixing(_labelled_graph(edges, labels), labels, permutations=400)
        names = result["labels"]
        hub = names.index("C")
        flows = result["flows"]
        n, m = len(labels), len(edges)
        for citing in (names.index("A"), names.index("B")):
            by_size = m * 24 * 3 / (n * (n - 1))  # what the labels' sizes give the flow
            self.assertGreater(flows["ties"][citing][hub], 2 * by_size)
            self.assertAlmostEqual(flows["ratio"][citing][hub], 1.0, delta=0.15)
            self.assertGreater(flows["q"][citing][hub], 0.05)

    def test_ties_inside_labels_are_tested_with_the_degrees_held(self) -> None:
        # Two labels of busy channels that keep to themselves, a third whose channels are only cited.
        labels = {f"{side}{i}": label for side, label in (("a", 1), ("b", 2)) for i in range(12)}
        labels.update({f"c{i}": 3 for i in range(6)})
        edges = [(f"{s}{i}", f"{s}{(i + k) % 12}") for s in "ab" for i in range(12) for k in (1, 2, 3)]
        edges += [(f"{s}{i}", f"c{i % 6}") for s in "ab" for i in range(12)]
        result = _mixing(_labelled_graph(edges, labels), labels, permutations=400)
        self.assertEqual(result["ties_inside"], 72)
        self.assertLess(result["ties_inside_expected"], 50)
        self.assertGreater(result["ties_inside_z"], 5)
        self.assertLess(result["ties_inside_p"], 0.05)
        # With no preference, the ties inside labels sit where the degrees put them.
        plain_edges, plain_labels = _degree_wired(1)
        plain = _mixing(_labelled_graph(plain_edges, plain_labels), plain_labels, permutations=400)
        self.assertAlmostEqual(plain["ties_inside"] / plain["ties_inside_expected"], 1.0, delta=0.2)
        self.assertGreater(plain["ties_inside_p"], 0.05)

    def test_a_planted_flow_is_flagged(self) -> None:
        # Every channel sends and receives four ties; each label cites the next one only.
        size, labels = 15, {}
        for label, side in enumerate("abc", start=1):
            labels.update({f"{side}{i}": label for i in range(size)})
        edges = [
            (f"{side}{i}", f"{following}{(i + k) % size}")
            for side, following in zip("abc", "bca", strict=True)
            for i in range(size)
            for k in range(4)
        ]
        result = _mixing(_labelled_graph(edges, labels), labels, permutations=400)
        flows = result["flows"]
        a, b, c = (result["labels"].index(name) for name in "ABC")
        self.assertEqual(flows["ties"][a][b], 4 * size)
        self.assertAlmostEqual(flows["expected_ties"][a][b], 4 * size / 3, delta=4)
        self.assertGreater(flows["z"][a][b], 5)
        self.assertLess(flows["q"][a][b], 0.05)
        self.assertLess(flows["z"][a][c], -5)  # the ties that went to B are missing from A's other flows
        self.assertLess(flows["q"][a][c], 0.05)

    def test_tested_flows_are_read_off_the_labels_sizes(self) -> None:
        # 37 channels, 90 ties: a pair of channels is worth 90 / (37 × 36) = 0.068 ties.
        tested = label_mixing._tested_flows(90, np.array([20, 12, 3, 2]))
        self.assertTrue(tested[0, 1])  # 240 pairs of channels: the sizes give 16 ties
        self.assertTrue(tested[0, 2])  # 60 pairs: 4.1 ties
        self.assertFalse(tested[1, 2])  # 36 pairs: 2.4 ties
        self.assertFalse(tested[0, 3])  # 40 pairs: 2.7 ties
        self.assertFalse(tested[2, 3])
        self.assertTrue(tested[0, 0] and tested[1, 1])
        self.assertTrue(tested[2, 2])  # a label's own flow, from three channels on, whatever its size gives
        self.assertFalse(tested[3, 3])  # two channels make two ordered pairs
        np.testing.assert_array_equal(tested, tested.T)

    def test_a_flow_between_two_small_labels_is_listed_untested(self) -> None:
        # Two labels of two channels citing each other on every pair, in a network of two large labels.
        labels = {f"{side}{i}": label for side, label in (("a", 1), ("b", 2)) for i in range(15)}
        edges = [(f"{s}{i}", f"{s}{(i + k) % 15}") for s in "ab" for i in range(15) for k in (1, 2)]
        labels.update({"c0": 3, "c1": 3, "d0": 4, "d1": 4})
        edges += [("c0", "d0"), ("c0", "d1"), ("c1", "d0"), ("c1", "d1"), ("d0", "a0"), ("a1", "c0")]
        result = label_mixing._group_mixing(
            _labelled_graph(edges, labels),
            1,
            "Group",
            labels,
            {1: "A", 2: "B", 3: "C", 4: "D"},
            200,
            7,
            reference_graphs=40,
        )
        c, d = result["labels"].index("C"), result["labels"].index("D")
        flows = result["flows"]
        self.assertEqual(flows["ties"][c][d], 4)
        self.assertLess(flows["expected_ties"][c][d], 1)
        self.assertGreater(flows["ratio"][c][d], 4)
        self.assertIsNone(flows["q"][c][d])  # too small for a test, whatever the count
        self.assertIsNone(flows["z"][c][d])
        self.assertIsNotNone(flows["q"][result["labels"].index("A")][result["labels"].index("A")])

    def test_leaving_reference_holds_the_ties_inside_every_label(self) -> None:
        edges, labels = _inward_labels(seed=3)
        nodes = sorted(labels)
        index = {node: position for position, node in enumerate(nodes)}
        codes = np.array([labels[node] - 1 for node in nodes])
        src, dst = np.array([index[u] for u, _v in edges]), np.array([index[v] for _u, v in edges])
        observed = np.bincount(codes[src] * 3 + codes[dst], minlength=9).reshape(3, 3).astype(float)
        expected, spread = label_mixing._leaving_reference(len(nodes), src, dst, np.ones(len(edges)), codes, 30, 5)
        np.testing.assert_allclose(np.diagonal(expected), np.diagonal(observed))  # held where they are
        np.testing.assert_allclose(np.diagonal(spread), 0.0)
        np.testing.assert_allclose(expected.sum(axis=1), observed.sum(axis=1))  # and so what each label sends
        np.testing.assert_allclose(expected.sum(axis=0), observed.sum(axis=0))  # and receives outside itself
        self.assertGreater(spread[0, 1], 0)  # which other label a tie reaches is redrawn

    def test_a_flow_low_because_its_labels_keep_to_themselves_is_not_low_among_the_ties_that_leave(self) -> None:
        # Three labels citing mostly inside; the few ties that leave a label land on the others by chance.
        edges, labels = _inward_labels(seed=3)
        result = _mixing(_labelled_graph(edges, labels), labels, permutations=400)
        flows = result["flows"]
        a, b = result["labels"].index("A"), result["labels"].index("B")
        self.assertLess(flows["ratio"][a][b], 0.7)  # against the degrees: too few ties from A to B
        self.assertLess(flows["q"][a][b], 0.05)
        self.assertAlmostEqual(flows["ratio_leaving"][a][b], 1.0, delta=0.35)  # among those that leave A: as many
        self.assertGreater(flows["q_leaving"][a][b], 0.05)
        self.assertIsNone(flows["expected_leaving"][a][a])  # a label's own flow is not part of this reading
        self.assertIsNone(flows["q_leaving"][a][a])

    def test_a_planted_flow_shows_among_the_ties_that_leave(self) -> None:
        # The same labels, but every tie that leaves a label goes to the next one.
        edges, labels = _inward_labels(seed=3, to_the_next=True)
        result = _mixing(_labelled_graph(edges, labels), labels, permutations=400)
        flows = result["flows"]
        a, b, c = (result["labels"].index(name) for name in "ABC")
        self.assertEqual(flows["ties"][a][c], 0)
        self.assertAlmostEqual(flows["expected_leaving"][a][b], flows["ties"][a][b] / 2, delta=3)
        self.assertGreater(flows["z_leaving"][a][b], 3)
        self.assertLess(flows["q_leaving"][a][b], 0.05)
        self.assertLess(flows["z_leaving"][a][c], -3)
        self.assertLess(flows["q_leaving"][a][c], 0.05)

    def test_a_flow_expecting_few_ties_among_those_that_leave_is_not_tested_there(self) -> None:
        # Three labels citing inside, and two ties from each label to each of the others: twelve ties leave.
        labels = {f"{side}{i}": label for label, side in enumerate("abc", start=1) for i in range(20)}
        edges = {(f"{s}{i}", f"{s}{(i + k) % 20}") for s in "abc" for i in range(20) for k in (1, 2, 3, 4)}
        for citing in "abc":
            for cited in "abc":
                if citing != cited:
                    edges |= {(f"{citing}{i}", f"{cited}{i + 7}") for i in (ord(cited) % 5, ord(cited) % 5 + 9)}
        flows = _mixing(_labelled_graph(sorted(edges), labels), labels, permutations=100)["flows"]
        self.assertEqual(flows["ties"][0][1], 2)
        self.assertIsNotNone(flows["q"][0][1])  # tested against the degrees: the labels are large enough
        self.assertLess(flows["expected_leaving"][0][1], 3)  # listed with its expected ties in the second reading,
        self.assertIsNone(flows["q_leaving"][0][1])  # and not tested there: under three ties expected
        self.assertIsNone(flows["z_leaving"][0][1])

    def test_two_labels_have_no_reading_among_the_ties_that_leave(self) -> None:
        # A tie that leaves one of two labels can only reach the other: nothing is left to chance.
        labels = {f"{side}{i}": label for side, label in (("a", 1), ("b", 2)) for i in range(15)}
        edges = [(f"{s}{i}", f"{s}{(i + k) % 15}") for s in "ab" for i in range(15) for k in (1, 2)]
        edges += [(f"a{i}", f"b{(3 * i) % 15}") for i in range(15)] + [
            (f"b{i}", f"a{(2 * i + 1) % 15}") for i in range(15)
        ]
        flows = _mixing(_labelled_graph(sorted(set(edges)), labels), labels, permutations=100)["flows"]
        self.assertTrue(all(value is None for row in flows["expected_leaving"] for value in row))
        self.assertTrue(all(value is None for row in flows["q_leaving"] for value in row))
        self.assertIsNotNone(flows["q"][0][1])  # the first reading is there

    def test_a_flow_the_random_graphs_cannot_move_is_not_tested(self) -> None:
        labels = {"a1": 1, "a2": 1, "b1": 2, "b2": 2}
        result = _mixing(_labelled_graph([("a1", "b1")], labels), labels, permutations=50)
        flows = result["flows"]
        a, b = result["labels"].index("A"), result["labels"].index("B")
        self.assertEqual(flows["expected_ties"][a][b], 1.0)
        self.assertEqual(flows["ratio"][a][b], 1.0)
        self.assertTrue(all(q is None for row in flows["q"] for q in row))
        self.assertIsNone(result["ties_inside_p"])

    def test_groups_on_the_same_channels_share_the_random_graphs(self) -> None:
        first, second, partial = (label_group(name, is_primary=False) for name in ("Guild", "Region", "Rank"))
        guilds = [make_label(name, group=first) for name in ("Smiths", "Weavers")]
        regions = [make_label(name, group=second) for name in ("North", "South")]
        ranks = [make_label(name, group=partial) for name in ("Master", "Novice")]
        graph = nx.DiGraph()
        for i in range(8):
            partitions = {first.pk: (guilds[i % 2].pk, "#000"), second.pk: (regions[i // 4].pk, "#000")}
            if i < 6:
                partitions[partial.pk] = (ranks[i % 2].pk, "#000")
            graph.add_node(str(i), data={"group_partitions": partitions})
        for i in range(8):
            for k in (1, 3):
                graph.add_edge(str(i), str((i + k) % 8), weight=1.0, weight_forwards=1.0)
        with patch.object(label_mixing, "_flow_reference", wraps=label_mixing._flow_reference) as built:
            result = label_mixing.compute_label_mixing(graph, permutations=20, reference_graphs=5)
        self.assertEqual({g["group"] for g in result["groups"]}, {"Guild", "Region", "Rank"})
        self.assertEqual(built.call_count, 2)  # Guild and Region label the same eight channels, Rank six of them
        self.assertEqual(result["reference_graphs"], 5)
        self.assertTrue(all(g["reference_graphs"] == 5 for g in result["groups"]))


class ComputeLabelMixingTests(TestCase):
    def test_dead_leaves_stay_out_and_count_as_out_of_scope(self) -> None:
        group = label_group("Nation", is_primary=False)
        italy, france = make_label("Italy", group=group), make_label("France", group=group)
        labels = {"1": italy.pk, "2": italy.pk, "3": france.pk, "4": france.pk}
        graph = _labelled_graph([("1", "2"), ("3", "4"), ("1", "3"), ("1", "dead")], labels, group.pk)
        graph.nodes["dead"]["data"] = {"group_partitions": {group.pk: (italy.pk, "#000")}}
        graph.graph["dead_leaves"] = frozenset({"dead"})
        result = label_mixing.compute_label_mixing(graph, permutations=50)
        self.assertEqual([g["group"] for g in result["groups"]], ["Nation"])
        nation = result["groups"][0]
        self.assertEqual(nation["channels"], 4)  # the dead leaf is not a labelled channel
        self.assertEqual(nation["ties"], 3)
        row_italy = next(r for r in nation["rows"] if r["label"] == "Italy")
        self.assertAlmostEqual(row_italy["out_of_scope_ties_share"], round(1 / 3, 4))

    def test_no_partition_labels_returns_no_group(self) -> None:
        graph = nx.DiGraph([("1", "2")])
        self.assertEqual(label_mixing.compute_label_mixing(graph)["groups"], [])


class NetworkNullsTests(TestCase):
    def setUp(self) -> None:
        rng = np.random.default_rng(5)
        nodes = [str(i) for i in range(25)]
        self.graph = nx.DiGraph()
        self.graph.add_nodes_from(nodes)
        for u, v in rng.choice(nodes, size=(90, 2)).tolist():
            if u != v:
                self.graph.add_edge(u, v, weight=float(rng.integers(1, 5)))
        self.graph.add_edge("0", "dead", weight=1.0)
        self.graph.add_edge("1", "dead", weight=1.0)
        self.dead = frozenset({"dead"})

    def test_random_digraph_respects_the_boundary(self) -> None:
        rng = np.random.default_rng(1)
        observed_ties = sum(1 for u, v in self.graph.edges() if u != v)
        for _ in range(5):
            random_graph = network_nulls.random_boundary_digraph(self.graph, self.dead, rng)
            self.assertEqual(random_graph.number_of_edges(), observed_ties)
            self.assertEqual(random_graph.out_degree("dead"), 0)
            self.assertFalse(list(nx.selfloop_edges(random_graph)))

    def test_significance_marks_what_each_baseline_holds_fixed(self) -> None:
        result = network_nulls.network_significance(
            self.graph,
            self.dead,
            statistics=community_stats.tie_statistics,
            centralization=community_stats._centralization,
            selected_groups=frozenset({"PATHS", "COHESION", "CENTRALIZATION"}),
            centrality_keys=["pagerank", "in_degree_centrality"],
            samples=15,
        )
        self.assertEqual(result["reciprocity"]["reciprocal"], {"fixed": True})
        self.assertEqual(result["in_degree_cv"]["configuration"], {"fixed": True})
        self.assertEqual(result["centralization.in_degree_centrality"]["configuration"], {"fixed": True})
        self.assertIn("z", result["centralization.in_degree_centrality"]["random"])
        self.assertIn("p", result["transitivity"]["configuration"])
        self.assertNotIn("assortativity.in_in", result)  # DEGCORRELATION not selected

    def test_the_rewired_baselines_carry_the_weights_and_refit_nothing(self) -> None:
        from network.robustness import null_model

        drawn: list[tuple[bool, nx.DiGraph]] = []
        real = null_model.rewire_profile_preserving

        def spy(graph: nx.DiGraph, **kwargs: object) -> nx.DiGraph:
            random_graph = real(graph, **kwargs)
            drawn.append((bool(kwargs.get("reciprocity", True)), random_graph))
            return random_graph

        with patch.object(network_nulls, "rewire_profile_preserving", side_effect=spy):
            network_nulls.network_significance(
                self.graph,
                self.dead,
                statistics=community_stats.tie_statistics,
                centralization=community_stats._centralization,
                selected_groups=frozenset({"PATHS", "CENTRALIZATION"}),
                centrality_keys=["pagerank", "hits_authority"],
                samples=4,
            )
        # Four random graphs for the configuration baseline, without reciprocity, then four that keep it.
        self.assertEqual([kept for kept, _graph in drawn], [False] * 4 + [True] * 4)
        weights = sorted(data["weight"] for _, _, data in self.graph.edges(data=True))
        mutual = sum(1 for u, v in self.graph.edges() if self.graph.has_edge(v, u))
        for kept, random_graph in drawn:
            self.assertEqual(sorted(data["weight"] for _, _, data in random_graph.edges(data=True)), weights)
            self.assertEqual(
                dict(random_graph.out_degree(weight="weight")), dict(self.graph.out_degree(weight="weight"))
            )
            if kept:
                self.assertEqual(sum(1 for u, v in random_graph.edges() if random_graph.has_edge(v, u)), mutual)

    def test_tie_statistics_match_the_network_summary(self) -> None:
        self.graph.graph["dead_leaves"] = self.dead
        summary = community_stats._network_summary(self.graph)
        ties = community_stats.tie_statistics(self.graph, self.dead)
        self.assertEqual(summary["reciprocity"], ties["reciprocity"])
        self.assertEqual(summary["transitivity"], round(ties["transitivity"], 6))
        self.assertEqual(summary["assortativity"], ties["assortativity"])

    def test_summary_rows_carry_the_significance(self) -> None:
        summary = community_stats._network_summary(self.graph)
        summary["centralizations"] = {}
        summary["significance"] = {"reciprocity": {"configuration": {"mean": 0.1, "z": 2.0, "p": 0.04}}}
        rows = {label: sig for label, _value, _group, sig in community_stats.network_summary_rows(summary)}
        self.assertEqual(rows["Reciprocity (0–1)"]["configuration"]["z"], 2.0)
        self.assertIsNone(rows["Channels"])


class MrqapTests(TestCase):
    def _planted(self, seed: int = 2) -> tuple[nx.DiGraph, dict]:
        group = label_group("Region", is_primary=False)
        regions = [make_label(f"R{i}", group=group) for i in range(3)]
        rng = np.random.default_rng(seed)
        nodes = [str(i) for i in range(36)]
        region_of = {n: regions[i % 3].pk for i, n in enumerate(nodes)}
        graph = nx.DiGraph()
        for n in nodes:
            graph.add_node(n, data={"group_partitions": {group.pk: (region_of[n], "#000")}})
        for u in nodes:
            for v in nodes:
                if u != v and rng.random() < (0.35 if region_of[u] == region_of[v] else 0.05):
                    graph.add_edge(u, v, weight=1.0, weight_forwards=float(rng.integers(1, 4)))
        graph_data = {
            "nodes": [
                {"id": n, "messages_count": int(rng.integers(5, 200)), "fans": int(rng.integers(10, 5000))}
                for n in nodes
            ],
            "edges": [],
        }
        return graph, graph_data

    def test_recovers_a_planted_homophily_effect(self) -> None:
        graph, graph_data = self._planted()
        result = mrqap.compute_mrqap(graph, graph_data, permutations=200, seed=1)
        self.assertIsNone(result["skipped"])
        tie = next(m for m in result["models"] if m["dependent"] == "tie")
        same = next(c for c in tie["coefficients"] if c["key"].startswith("same_labelgroup"))
        self.assertGreater(same["coef"], 0.15)
        self.assertLess(same["p"], 0.05)
        audience = next(c for c in tie["coefficients"] if c["key"] == "sender_audience")
        self.assertGreater(audience["p"], 0.05)  # random covariate: no effect

    def test_coefficients_equal_least_squares(self) -> None:
        graph, graph_data = self._planted()
        design = mrqap.build_design(graph, graph_data)
        result = mrqap.compute_mrqap(graph, graph_data, permutations=0, design=design)
        full = np.column_stack([np.ones(design.predictors.shape[0]), design.predictors])
        beta, *_ = np.linalg.lstsq(full, design.dependents["log_citations"], rcond=None)
        model = next(m for m in result["models"] if m["dependent"] == "log_citations")
        self.assertAlmostEqual(model["intercept"], round(beta[0], 6))
        for k, coefficient in enumerate(model["coefficients"]):
            self.assertAlmostEqual(coefficient["coef"], round(beta[k + 1], 6))
            self.assertIsNone(coefficient["p"])

    def test_no_tie_between_the_actors_is_not_fitted(self) -> None:
        # Labelled channels whose only citations go to a dead leaf: every dependent variable is constant.
        # Each predictor then read p = 1/(N + 1), the smallest there is, beside a coefficient of 0.
        graph, graph_data = self._planted()
        graph.remove_edges_from(list(graph.edges()))
        graph.add_node("leaf", data={"group_partitions": {}})
        graph.add_edges_from((n, "leaf") for n in list(graph) if n != "leaf")
        nx.set_edge_attributes(graph, 1.0, "weight")
        nx.set_edge_attributes(graph, 1.0, "weight_forwards")
        graph.graph["dead_leaves"] = {"leaf"}
        graph_data["nodes"].append({"id": "leaf", "messages_count": 0, "fans": 0})
        result = mrqap.compute_mrqap(graph, graph_data, permutations=50)
        self.assertEqual(result, {"skipped": "no tie between the actors", "models": []})

    def test_skips_tiny_graphs(self) -> None:
        graph = nx.DiGraph([("1", "2")])
        result = mrqap.compute_mrqap(graph, {"nodes": [], "edges": []}, permutations=10)
        self.assertTrue(result["skipped"])
        self.assertEqual(result["models"], [])

    def _fitted(self, edges: list[tuple[int, int, float]], channels: int) -> dict:
        rng = np.random.default_rng(6)
        graph = nx.DiGraph()
        for n in range(channels):
            graph.add_node(str(n), data={"group_partitions": {}})
        for citing, cited, count in edges:
            graph.add_edge(str(citing), str(cited), weight=1.0, weight_forwards=count)
        nodes = [
            {"id": str(n), "messages_count": int(rng.integers(5, 400)), "fans": int(rng.integers(10, 9000))}
            for n in range(channels)
        ]
        result = mrqap.compute_mrqap(graph, {"nodes": nodes, "edges": []}, permutations=200)
        self.assertIsNone(result["skipped"])
        return {model["dependent"]: model for model in result["models"]}

    def test_an_outcome_fitted_exactly_is_not_tested(self) -> None:
        # Every tie mutual and of one citation: the tie is the reverse tie, R² is 1 and no error is left. The
        # other coefficients are 0, and each read p = 1/201, the smallest there is.
        ties = [(0, 1), (2, 3), (4, 5), (0, 2), (1, 5)]
        models = self._fitted([(a, b, 1.0) for pair in ties for a, b in (pair, pair[::-1])], channels=6)
        for model in models.values():
            self.assertEqual(model["r2"], 1.0)
            self.assertEqual({(c["t"], c["p"]) for c in model["coefficients"]}, {(None, None)})
        self.assertEqual(models["tie"]["coefficients"][0]["coef"], 1.0)  # the reverse tie, still reported

    def test_an_outcome_that_does_not_vary_is_not_tested(self) -> None:
        # Every pair tied: nothing varies in the tie model; the citations still do, and are tested.
        rng = np.random.default_rng(7)
        edges = [(a, b, float(rng.integers(1, 9))) for a in range(5) for b in range(5) if a != b]
        models = self._fitted(edges, channels=5)
        self.assertIsNone(models["tie"]["r2"])
        self.assertEqual({(c["t"], c["p"]) for c in models["tie"]["coefficients"]}, {(None, None)})
        self.assertTrue(all(c["p"] is not None for c in models["log_citations"]["coefficients"]))

    def test_three_channels_leave_no_degree_of_freedom(self) -> None:
        # Six ordered pairs for five predictors and the intercept: nothing is left to estimate an error from.
        graph = nx.DiGraph()
        for n in ("1", "2", "3"):
            graph.add_node(n, data={"group_partitions": {}})
        graph.add_edge("1", "2", weight=1.0, weight_forwards=3.0)
        graph.add_edge("2", "3", weight=1.0, weight_forwards=1.0)
        graph.add_edge("3", "2", weight=1.0, weight_forwards=2.0)
        graph_data = {
            "nodes": [
                {"id": "1", "messages_count": 10, "fans": 900},
                {"id": "2", "messages_count": 45, "fans": 120},
                {"id": "3", "messages_count": 160, "fans": 3000},
            ],
            "edges": [],
        }
        result = mrqap.compute_mrqap(graph, graph_data, permutations=10)
        self.assertEqual(result["skipped"], "6 pairs of channels are too few for 5 predictors")
        self.assertEqual(result["models"], [])


class DyadicExportTests(TestCase):
    def setUp(self) -> None:
        self.nation = label_group("Nation", is_primary=False)
        org = make_label("Org")
        italy, france = make_label("Italy", group=self.nation), make_label("France", group=self.nation)
        self.channels = []
        for i, nation in enumerate((italy, italy, france, france), start=1):
            channel = make_channel(telegram_id=i, label=org, title=f"C{i}", username=f"c{i}")
            attribute(channel, nation)
            self.channels.append(channel)
        c1, c2, c3, c4 = self.channels
        base = datetime.datetime(2024, 3, 1, 12, tzinfo=datetime.UTC)
        for k, (channel, source) in enumerate(((c2, c1), (c2, c1), (c3, c1), (c4, c3), (c1, c4))):
            Message.objects.create(
                telegram_id=100 + k, channel=channel, forwarded_from=source, date=base + datetime.timedelta(hours=k)
            )
        mention = Message.objects.create(telegram_id=200, channel=c3, date=base + datetime.timedelta(days=1))
        mention.references.add(c2)
        for channel in self.channels:
            channel.save()

    def test_events_reconcile_with_the_edge_counts(self) -> None:
        graph, *_ = build_graph(include_mentions=True)
        events = dyads.citation_events(
            graph, start_date=None, end_date=None, environment_depth=None, include_mentions=True
        )
        per_pair = Counter((str(sender), str(receiver), kind) for sender, receiver, _t, kind, _id in events)
        for u, v, data in graph.edges(data=True):
            self.assertEqual(per_pair[(u, v, "forward")], int(data["weight_forwards"]))
            self.assertEqual(per_pair[(u, v, "mention")], int(data["weight_mentions"]))
        self.assertEqual(len(events), sum(citation_count(d) for _u, _v, d in graph.edges(data=True)))
        timestamps = [t for _s, _r, t, _k, _i in events]
        self.assertEqual(timestamps, sorted(timestamps))

    def test_bundle_files_and_waves(self) -> None:
        graph, *_ = build_graph(include_mentions=True)
        graph_data = {"nodes": [{"id": n, "messages_count": 1, "fans": 1} for n in graph], "edges": []}
        wave = dyads.wave_of(2024, graph)
        with tempfile.TemporaryDirectory() as tmp:
            directory = dyads.write_dyadic_bundle(
                tmp,
                graph,
                graph_data,
                start_date=None,
                end_date=None,
                environment_depth=None,
                include_mentions=True,
                waves=[wave],
            )
            names = {p.name for p in Path(directory).iterdir()}
            self.assertTrue({"actors.csv", "edgelist.csv", "events.csv", "README.md", "waves"} <= names)
            with open(Path(directory) / "actors.csv", encoding="utf-8") as handle:
                actors = list(csv.DictReader(handle))
            self.assertEqual({a["Nation"] for a in actors}, {"Italy", "France"})
            with open(Path(directory) / "waves" / "wave_2024.csv", encoding="utf-8") as handle:
                matrix = list(csv.reader(handle))
            ties = sum(int(x) for row in matrix[1:] for x in row[1:])
            self.assertEqual(ties, len(wave[2]))
            self.assertEqual(ties, graph.number_of_edges() - len(list(nx.selfloop_edges(graph))))


class InferenceCommandTests(TestCase):
    def test_export_with_every_inference_option(self) -> None:
        nation = label_group("Nation", is_primary=False)
        org = make_label("Org")
        nations = [make_label(name, group=nation) for name in ("Italy", "France", "Spain")]
        channels = []
        for i in range(9):
            channel = make_channel(telegram_id=i + 1, label=org, title=f"C{i}")
            attribute(channel, nations[i % 3])
            channels.append(channel)
        rng = np.random.default_rng(4)
        date = datetime.datetime(2024, 5, 1, tzinfo=datetime.UTC)
        telegram_id = 1
        for channel in channels:
            for source in rng.choice(channels, size=4, replace=False):
                if source.pk != channel.pk:
                    Message.objects.create(telegram_id=telegram_id, channel=channel, forwarded_from=source, date=date)
                    telegram_id += 1
        for channel in channels:
            channel.save()

        out = io.StringIO()
        with tempfile.TemporaryDirectory() as tmpdir, override_settings(BASE_DIR=Path(tmpdir)):
            call_command(
                "structural_analysis",
                measures="PAGERANK,INDEGCENTRALITY",
                network_stat_groups="ALL,SIGNIFICANCE",
                mrqap=True,
                mrqap_permutations=20,
                dyadic_export=True,
                html=True,
                xlsx=True,
                csv=True,
                name="inference-e2e",
                stdout=out,
                stderr=io.StringIO(),
            )
            export_dir = Path(tmpdir) / "exports" / "inference-e2e"
            metrics = json.loads((export_dir / "data" / "network_metrics.json").read_text())
            mrqap_payload = json.loads((export_dir / "data" / "mrqap.json").read_text())
            summary = json.loads((export_dir / "summary.json").read_text())
            parameters_md = (export_dir / "PARAMETERS.md").read_text(encoding="utf-8")
            self.assertTrue((export_dir / "network_label_flows.csv").is_file())
            self.assertTrue((export_dir / "dyads" / "events.csv").is_file())
            self.assertTrue((export_dir / "dyads" / "dyads.csv").is_file())
            import openpyxl

            sheets = openpyxl.load_workbook(export_dir / "network_table.xlsx").sheetnames

        groups = [g["group"] for g in metrics["label_mixing"]["groups"]]
        self.assertIn("Nation", groups)
        self.assertEqual([c[0] for c in metrics["significance_columns"]][-1], "label_permutation")
        self.assertIn("configuration", [c[0] for c in metrics["significance_columns"]])
        self.assertIsNone(mrqap_payload["skipped"])
        self.assertEqual(metrics["mrqap"]["dyads"], 9 * 8)
        self.assertTrue(summary["options"]["mrqap"])
        self.assertIn("Nation", [h["group"] for h in summary["homophily"]])
        self.assertTrue(
            {"Homophily", "Homophily by label", "Label flows", "MRQAP models", "MRQAP coefficients"} <= set(sheets)
        )
        self.assertIn("Label permutations", parameters_md)
        self.assertIn("Network significance: random graphs per baseline", parameters_md)
        self.assertIn("MRQAP permutations", parameters_md)

    def test_all_does_not_imply_significance(self) -> None:
        from network.measures import ALL_NETWORK_STAT_GROUPS

        self.assertIn("HOMOPHILY", ALL_NETWORK_STAT_GROUPS)
        self.assertNotIn("SIGNIFICANCE", ALL_NETWORK_STAT_GROUPS)

    def test_dead_leaf_helper_reads_build_graph_output(self) -> None:
        # Guard for the label-mixing / MRQAP node rule: build_graph's dead leaves are what both exclude.
        graph = nx.DiGraph([("1", "2")])
        graph.graph["dead_leaves"] = frozenset({"2"})
        self.assertEqual(dead_leaf_ids(graph), frozenset({"2"}))
