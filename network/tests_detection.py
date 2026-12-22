"""Measures and community detection at the edges of their definitions: channels without a tie, how the fits of
a detector are compared and where they agree, the random graphs of the modularity test, module roles where the participation is
undefined or on a threshold, a copied album, and the option checks."""

import datetime
import importlib.util
import io
from unittest import mock

from django.core.management.base import CommandError, OutputWrapper
from django.test import TestCase

from network import (
    community,
    community_stats,
    data_dictionary,
    exporter,
    measures as measures_module,
    parameters,
    robustness,
    tables,
)
from network.community import parse_strategies
from network.graph_builder import build_graph
from network.management.commands.structural_analysis import (
    Command,
    _fit_summary_text,
    _groups_text,
    _not_cohesive_text,
    _resolve_community_basis,
)
from network.measures import _centrality as centrality, canonical_measure_key, parse_measures
from network.measures._base import compute_neighbour_community_participation
from network.measures._centrality import apply_in_degree_centrality, apply_module_role, apply_out_degree_centrality
from network.measures._registry import BEHAVIOURAL_MEASURE_KEYS
from network.robustness.null_model import (
    MUTUAL_WEIGHT_CLASSES,
    bh_adjust,
    rewire_profile_preserving,
)
from network.utils import COMMUNITY_FITS_KEY, fit_partitions, has_tie
from webapp.models import Message, MessagePicture, MessageVideo
from webapp.test_helpers import make_channel, make_label

import networkx as nx
import numpy as np

HAS_GRAPH_TOOL = importlib.util.find_spec("graph_tool") is not None
UTC = datetime.UTC
TIE_LESS = ("lone1", "lone2", "self")


def two_blocs_and_leftovers() -> nx.DiGraph:
    """Two triangles joined by one tie, two channels citing nobody and one citing only itself."""
    graph = nx.DiGraph()
    for source, target in [("a", "b"), ("b", "c"), ("c", "a"), ("d", "e"), ("e", "f"), ("f", "d"), ("c", "d")]:
        graph.add_edge(source, target, weight=1.0, weight_raw=1.0)
    graph.add_nodes_from(["lone1", "lone2"])
    graph.add_edge("self", "self", weight=1.0, weight_raw=1.0)
    return graph


def structureless(seed: int) -> nx.DiGraph:
    """A random graph without communities, weighted as shares of each citing channel's citations."""
    graph = nx.relabel_nodes(nx.gnm_random_graph(120, 360, seed=seed, directed=True), str)
    rng = np.random.default_rng(seed)
    for source, target in graph.edges():
        graph.edges[source, target]["weight"] = float(rng.integers(1, 6))
    out = dict(graph.out_degree(weight="weight"))
    for source, _target, data in graph.edges(data=True):
        data["weight"] /= out[source]
    return graph


class TieTests(TestCase):
    def test_a_self_citation_is_not_a_tie(self) -> None:
        graph = two_blocs_and_leftovers()
        self.assertTrue(has_tie(graph, "a"))
        self.assertTrue(has_tie(graph, "d"))  # cited by c, cites e
        for node in TIE_LESS:
            self.assertFalse(has_tie(graph, node), node)
        self.assertFalse(has_tie(graph.to_undirected(), "self"))


class ResidualCommunityTests(TestCase):
    """Channels without a tie share one community of their own, whatever the detector did with them."""

    def _assert_residual(self, community_map: dict) -> None:
        residual = {community_map[node] for node in TIE_LESS}
        self.assertEqual(len(residual), 1, community_map)
        self.assertNotIn(residual.pop(), {community_map[node] for node in "abcdef"})

    def test_they_leave_the_block_a_block_model_parked_them_in(self) -> None:
        graph = two_blocs_and_leftovers()
        parked = dict.fromkeys(graph, 1) | dict.fromkeys("def", 2)  # the tie-less ones inside block 1
        self._assert_residual(community._merge_isolated_nodes(graph, parked))

    def test_a_single_one_leaves_its_block_too(self) -> None:
        graph = two_blocs_and_leftovers()
        graph.remove_nodes_from(["lone2", "self"])
        merged = community._merge_isolated_nodes(graph, dict.fromkeys(graph, 1) | dict.fromkeys("def", 2))
        self.assertNotIn(merged["lone1"], {merged[node] for node in "abcdef"})

    def test_nothing_changes_without_one(self) -> None:
        graph = two_blocs_and_leftovers()
        graph.remove_nodes_from(TIE_LESS)
        mapping = dict.fromkeys("abc", 1) | dict.fromkeys("def", 2)
        self.assertEqual(community._merge_isolated_nodes(graph, dict(mapping)), mapping)

    def test_every_detector_reports_them_apart(self) -> None:
        tokens = ["LEIDEN", "LEIDEN_DIRECTED", "LOUVAIN", "LEIDEN_CPM(resolution=0.5)"]
        if HAS_GRAPH_TOOL:
            tokens += ["SBM(mode=FLAT)", "SBM", "SBM_ASSORTATIVE"]
        for token in tokens:
            graph = two_blocs_and_leftovers()
            (instance,) = parse_strategies([token])
            with self.subTest(token):
                community_map, _palette = community.detect(instance, "viridis", graph, {n: {"data": {}} for n in graph})
                self._assert_residual(community_map)


class FitAgreementTests(TestCase):
    def test_fits_are_compared_on_the_channels_with_a_tie(self) -> None:
        # Two fits that differ only where a channel without a tie was parked (the last position).
        runs = [(1.0, [0, 0, 1, 1, 5]), (0.9, [0, 0, 1, 1, 0])]
        whole: dict = {}
        tied: dict = {}
        community._select_best_run(runs, objective="quality", diagnostics_out=whole)
        community._select_best_run(runs, objective="quality", diagnostics_out=tied, compare_on=[0, 1, 2, 3])
        self.assertLess(whole["stability"], 1.0)
        self.assertEqual((tied["stability"], tied["identical_share"]), (1.0, 1.0))

    def test_no_channel_with_a_tie_compares_every_channel(self) -> None:
        diagnostics: dict = {}
        community._select_best_run(
            [(1.0, [0, 1]), (0.5, [0, 0])], objective="quality", diagnostics_out=diagnostics, compare_on=[]
        )
        self.assertEqual(diagnostics["identical_share"], 0.5)

    def test_the_detectors_pass_the_channels_with_a_tie(self) -> None:
        graph = two_blocs_and_leftovers()
        node_ids = list(graph)
        self.assertEqual([node_ids[i] for i in community._tied_indices(graph, node_ids)], list("abcdef"))

    def test_a_posterior_partition_is_compared_with_every_point_fit(self) -> None:
        # Both point fits found one block; the partition reported after sampling has two.
        diagnostics = {"runs": 2, "stability": 1.0, "identical_share": 1.0, "settled": 4}
        fits = [(10.0, [0, 0, 0, 0]), (11.0, [0, 0, 0, 0])]
        agreement = community._record_posterior_agreement(
            diagnostics, {"a": 0, "b": 0, "c": 1, "d": 1}, list("abcd"), fits, None
        )
        self.assertEqual(diagnostics["reported"], community.SBM_MCMC_REPORTED)
        self.assertEqual(diagnostics["identical_share"], 0.0)
        self.assertLess(diagnostics["stability"], 1.0)
        # The one block of the fits is matched to one of the two reported: the other two channels are unsettled.
        self.assertEqual(sorted(agreement.channel), [0.0, 0.0, 1.0, 1.0])
        self.assertEqual(diagnostics["settled"], 2)
        self.assertIsNone(community._record_posterior_agreement(diagnostics, {}, [], [], None))

    def test_sampling_names_what_it_reports_and_rates_only_placed_channels(self) -> None:
        if not HAS_GRAPH_TOOL:
            self.skipTest("graph-tool not installed")
        graph = two_blocs_and_leftovers()
        channel_dict = {node: {"data": {}} for node in graph}
        (instance,) = parse_strategies(["SBM_ASSORTATIVE(refine=MCMC)"])
        diagnostics: dict = {}
        community.detect(instance, "viridis", graph, channel_dict, diagnostics_out=diagnostics)
        self.assertEqual(diagnostics["reported"], community.SBM_MCMC_REPORTED)
        key = community.sbm_confidence_key(instance.key)
        self.assertIn(key, channel_dict["a"]["data"])
        for node in TIE_LESS:
            self.assertNotIn(key, channel_dict[node]["data"], node)

    def test_a_block_model_of_no_channel_is_empty(self) -> None:
        self.assertEqual(community.detect_sbm(nx.DiGraph(), "viridis", "NESTED"), ({}, {}, None))
        self.assertEqual(community.detect_sbm_assortative(nx.DiGraph(), "viridis"), ({}, {}, None))


class AssignmentStabilityTests(TestCase):
    """Where the seeded fits agree with the reported partition: channel by channel, community by community."""

    REPORTED = [0, 0, 0, 1, 1, 1]
    MOVED = [0, 0, 0, 1, 1, 0]  # the last channel in the other community

    def test_a_channel_is_rated_by_the_fits_that_keep_it_in_its_community(self) -> None:
        # One fit moves the third channel to the other community; the other repeats the partition.
        channel, community_stability = community._assignment_stability(
            self.REPORTED, [[0, 0, 1, 1, 1, 1], self.REPORTED]
        )
        self.assertEqual(channel, [1.0, 1.0, 0.5, 1.0, 1.0, 1.0])
        # Jaccard with the most similar community of each fit: 2/3 and 1 for the first, 3/4 and 1 for the second.
        self.assertAlmostEqual(community_stability[0], (2 / 3 + 1) / 2)
        self.assertAlmostEqual(community_stability[5], (3 / 4 + 1) / 2)
        self.assertEqual(community_stability[0], community_stability[2])  # one figure per community

    def test_community_ids_mean_nothing_across_fits(self) -> None:
        channel, community_stability = community._assignment_stability(self.REPORTED, [[7, 7, 7, 3, 3, 3]])
        self.assertEqual((channel, community_stability), ([1.0] * 6, [1.0] * 6))

    def test_a_community_the_fits_split_keeps_the_larger_part(self) -> None:
        channel, community_stability = community._assignment_stability([0, 0, 0, 0, 0], [[4, 4, 4, 9, 9]])
        self.assertEqual(channel, [1.0, 1.0, 1.0, 0.0, 0.0])
        self.assertEqual(community_stability, [0.6] * 5)

    def test_nothing_to_rate_without_another_fit(self) -> None:
        self.assertEqual(community._assignment_stability(self.REPORTED, []), ([], []))
        diagnostics: dict = {}
        community._select_best_run([(1.0, self.REPORTED)], objective="quality", diagnostics_out=diagnostics)
        self.assertEqual(
            {key: diagnostics[key] for key in ("compared", "settled", "split_half", "split_half_settled")},
            {"compared": 6, "settled": None, "split_half": None, "split_half_settled": None},
        )

    def test_two_halves_of_the_fits_can_disagree_only_where_channels_are_unsettled(self) -> None:
        # The even-numbered fits found the reported partition, the odd-numbered ones move its last channel.
        runs = [(1.0, self.REPORTED), (0.9, self.MOVED), (0.5, self.REPORTED), (0.4, self.MOVED), (0.3, self.REPORTED)]
        diagnostics: dict = {}
        agreements: list = []
        best = community._select_best_run(
            runs, objective="quality", diagnostics_out=diagnostics, agreement_out=agreements
        )
        self.assertEqual(best, 0)
        self.assertEqual(agreements[0].channel, [1.0, 1.0, 1.0, 1.0, 1.0, 0.5])
        self.assertEqual((diagnostics["compared"], diagnostics["settled"]), (6, 5))
        self.assertEqual(diagnostics["settled_at"], community.SETTLED_STABILITY)
        self.assertLess(diagnostics["split_half"], 1.0)
        self.assertEqual(diagnostics["split_half_settled"], 1.0)

    def test_the_halves_keep_their_lowest_description_length(self) -> None:
        # Even-numbered fits: 1.0 and 9.0; odd-numbered: 2.0 and 8.0. Only the 9.0 holds another partition.
        runs = [(1.0, self.MOVED), (2.0, self.MOVED), (9.0, self.REPORTED), (8.0, self.MOVED)]
        diagnostics: dict = {}
        community._select_best_run(runs, objective="nats", minimise=True, diagnostics_out=diagnostics)
        self.assertEqual(diagnostics["split_half"], 1.0)  # lowest of each half: 1.0 and 2.0
        diagnostics = {}
        community._select_best_run(runs, objective="quality", diagnostics_out=diagnostics)
        self.assertLess(diagnostics["split_half"], 1.0)  # highest of each half: 9.0 and 8.0

    def test_every_best_of_n_detector_rates_the_channels_with_a_tie(self) -> None:
        tokens = ["LEIDEN", "LEIDEN_DIRECTED", "LOUVAIN", "LEIDEN_CPM(resolution=0.5)"]
        if HAS_GRAPH_TOOL:
            tokens += ["SBM(mode=FLAT)", "SBM_ASSORTATIVE", "SBM_ASSORTATIVE(refine=MCMC)"]
        for token in tokens:
            graph = two_blocs_and_leftovers()
            (instance,) = parse_strategies([token])
            stability = community.AssignmentStability()
            with self.subTest(token):
                community_map, _palette = community.detect(
                    instance, "viridis", graph, {n: {"data": {}} for n in graph}, stability_out=stability
                )
                self.assertEqual(sorted(stability.channels), list("abcdef"))
                self.assertTrue(all(0.0 <= value <= 1.0 for value in stability.channels.values()))
                # One figure per community holding a channel with a tie; none for the residual one.
                self.assertEqual(set(stability.communities), {community_map[node] for node in "abcdef"})

    def test_a_deterministic_strategy_rates_nothing(self) -> None:
        graph = two_blocs_and_leftovers()
        stability = community.AssignmentStability()
        community.detect("KCORE", "viridis", graph, {n: {"data": {}} for n in graph}, stability_out=stability)
        self.assertEqual((stability.channels, stability.communities), ({}, {}))

    def test_a_single_fit_rates_nothing(self) -> None:
        graph = two_blocs_and_leftovers()
        stability = community.AssignmentStability()
        with mock.patch.object(community, "LEIDEN_RUNS", 1):
            community.detect_leiden(graph, "viridis", stability_out=stability)
        self.assertEqual(stability.channels, {})

    def test_the_temporal_detector_rates_each_period(self) -> None:
        periods = {"2023": two_blocs_and_leftovers(), "2024": two_blocs_and_leftovers()}
        periods["2024"].remove_node("lone2")
        stability: dict = {}
        with mock.patch.object(community, "LEIDEN_RUNS", 4):
            per_period, _plurality, _palette = community.detect_leiden_temporal(
                periods, "viridis", 0.5, 1.0, stability_out=stability
            )
        self.assertEqual(sorted(stability), ["2023", "2024"])
        for key, graph in periods.items():
            self.assertEqual(set(stability[key].channels), set(graph), key)
            self.assertLessEqual(set(stability[key].communities), set(per_period[key].values()), key)

    def test_it_reaches_the_channels_and_the_community_table(self) -> None:
        graph = two_blocs_and_leftovers()
        channel_dict = {node: {"data": {}} for node in graph}
        stability = community.AssignmentStability(
            channels=dict.fromkeys("abc", 1.0) | dict.fromkeys("def", 0.5), communities={1: 0.9, 2: 0.4}
        )
        fit = {"runs": 100, "settled": 3, "compared": 6}
        community.write_assignment_stability(graph, channel_dict, "leiden", stability, fit)
        key = community.assignment_stability_key("leiden")
        self.assertEqual(key, "assignment_stability_leiden")
        self.assertEqual(channel_dict["d"]["data"][key], 0.5)
        self.assertNotIn(key, channel_dict["lone1"]["data"])

        labels = (
            dict.fromkeys("abc", "1-leiden") | dict.fromkeys("def", "2-leiden") | dict.fromkeys(TIE_LESS, "3-leiden")
        )
        nodes = [{"id": n, "label": n, "communities": {"leiden": labels[n]}, **channel_dict[n]["data"]} for n in graph]
        groups = {
            "leiden": {
                "groups": [
                    ("1", 3, "1-leiden", "#ff0000"),
                    ("2", 3, "2-leiden", "#00ff00"),
                    ("3", 3, "3-leiden", "#0000ff"),
                ]
            }
        }
        graph_data = {"nodes": nodes, "edges": []}
        with mock.patch.object(community_stats, "_modularity_significance", return_value={}):
            entry = community_stats.compute_community_metrics(graph_data, groups, graph, ["leiden"])["strategies"][
                "leiden"
            ]
        self.assertEqual([row["metrics"]["stability"] for row in entry["rows"]], [0.9, 0.4, None])
        self.assertEqual(entry["fit"], fit)

        headers, rows = exporter.channel_table(graph_data, [], ["leiden"])
        column = headers.index("Assignment stability: Leiden")
        by_channel = {row[headers.index("Channel")]: row[column] for row in rows}
        self.assertEqual((by_channel["a"], by_channel["d"], by_channel["lone1"]), (1.0, 0.5, None))

    def test_nothing_is_written_without_a_rated_channel(self) -> None:
        graph = two_blocs_and_leftovers()
        channel_dict = {node: {"data": {}} for node in graph}
        community.write_assignment_stability(graph, channel_dict, "kcore", community.AssignmentStability())
        community.write_assignment_stability(graph, channel_dict, "kcore", None)
        self.assertNotIn(community.COMMUNITY_STABILITY_KEY, graph.graph)
        self.assertEqual(channel_dict["a"]["data"], {})
        nodes = [{"id": n, "label": n, "communities": {"kcore": "1-kcore"}} for n in graph]
        groups = {"kcore": {"groups": [("1", len(nodes), "1-kcore", "#ff0000")]}}
        entry = community_stats.compute_community_metrics({"nodes": nodes, "edges": []}, groups, graph, ["kcore"])
        self.assertNotIn("stability", entry["strategies"]["kcore"]["rows"][0]["metrics"])
        self.assertNotIn("fit", entry["strategies"]["kcore"])

    def test_the_run_log_and_the_parameters_page_say_how_settled_the_partition_is(self) -> None:
        fit = {
            "runs": 100,
            "stability": 0.853,
            "compared": 377,
            "settled": 340,
            "settled_at": 0.75,
            "split_half": 0.9321,
            "split_half_settled": 1.0,
        }
        self.assertEqual(
            _fit_summary_text(fit),
            "best of 100 fits, stability 0.85; 340 of 377 channels settled; split-half 0.93 (1.00 on the settled)",
        )
        self.assertEqual(_fit_summary_text({}), "")
        self.assertEqual(_fit_summary_text({"runs": 1, "stability": None, "settled": None}), "best of 1 fits")
        text = parameters._settled_text(fit, unit="channels")
        self.assertIn("340 of 377 channels settled (at least 0.75 of the other fits", text)
        self.assertIn("split-half = 0.9321", text)
        self.assertIn("1 over the settled channels", text)
        self.assertEqual(parameters._settled_text({"runs": 1}, unit="channels"), "")

    def test_the_new_columns_are_described(self) -> None:
        described = data_dictionary.describe_column(
            data_dictionary.column_key(community.assignment_stability_display_label("leiden_directed")),
            "nodes.csv",
        )
        self.assertIn("seeded fits", described)
        self.assertIn("Jaccard", data_dictionary.describe_column("stability", "community_table.xlsx", "Communities"))


def with_returned_ties(graph: nx.DiGraph, share: float, seed: int, factor: float = 3.0) -> nx.DiGraph:
    """``graph`` with that share of its one-way ties returned, and both ties of such a pair made heavier: the
    tie ``factor`` times its weight, the return ``factor`` times one of the returning channel's own weights (so
    every weight differs a little from the others and a channel's weights stay on its own scale)."""
    rng = np.random.default_rng(seed)
    out = graph.copy()
    for source, target, data in list(graph.edges(data=True)):
        if not graph.has_edge(target, source) and rng.random() < share:
            own = [d["weight"] for _, _, d in graph.out_edges(target, data=True)] or [data["weight"]]
            out.edges[source, target]["weight"] = factor * data["weight"] * (1 + 0.01 * rng.random())
            out.add_edge(target, source, weight=factor * float(rng.choice(own)) * (1 + 0.01 * rng.random()))
    return out


def mutual_ties(graph: nx.DiGraph, node: str) -> int:
    return sum(1 for target in graph.successors(node) if target != node and graph.has_edge(target, node))


def weights_by_kind(graph: nx.DiGraph, node: str, mutual: bool) -> list[float]:
    return sorted(
        data["weight"]
        for _, target, data in graph.out_edges(node, data=True)
        if target != node and graph.has_edge(target, node) == mutual
    )


class ProfilePreservingRewiringTests(TestCase):
    """The random graphs of the modularity test: who is tied to whom is redrawn, every channel's habits are kept."""

    def setUp(self) -> None:
        self.graph = with_returned_ties(structureless(1), 0.3, seed=1)
        self.graph.add_edge("0", "0", weight=0.7)
        self.random_graph = rewire_profile_preserving(self.graph, rng=np.random.default_rng(1))

    def test_degrees_reciprocity_and_each_channels_weights_are_kept(self) -> None:
        graph, random_graph = self.graph, self.random_graph
        self.assertEqual(dict(random_graph.in_degree()), dict(graph.in_degree()))
        self.assertEqual(dict(random_graph.out_degree()), dict(graph.out_degree()))
        for node in graph:
            self.assertEqual(mutual_ties(random_graph, node), mutual_ties(graph, node), node)
            for mutual in (True, False):
                np.testing.assert_allclose(
                    weights_by_kind(random_graph, node, mutual), weights_by_kind(graph, node, mutual), err_msg=node
                )
        self.assertEqual(random_graph.edges["0", "0"]["weight"], 0.7)  # a self-loop stays where it is
        self.assertNotEqual(set(random_graph.edges()), set(graph.edges()))

    def test_the_data_are_left_alone_and_a_seed_repeats_the_draw(self) -> None:
        before = {(u, v): data["weight"] for u, v, data in self.graph.edges(data=True)}
        again = rewire_profile_preserving(self.graph, rng=np.random.default_rng(1))
        self.assertEqual({(u, v): data["weight"] for u, v, data in self.graph.edges(data=True)}, before)
        self.assertEqual(
            {(u, v): data["weight"] for u, v, data in again.edges(data=True)},
            {(u, v): data["weight"] for u, v, data in self.random_graph.edges(data=True)},
        )

    def test_groups_keep_every_tie_inside_or_between_them(self) -> None:
        # Three groups; one node in seven is in none, so all its ties are between groups.
        groups = {node: int(node) % 3 for node in self.graph if int(node) % 7}

        def sent_inside(graph: nx.DiGraph, node: str) -> int:
            return sum(
                1
                for target in graph.successors(node)
                if target != node and groups.get(node, -1) == groups.get(target, -2)
            )

        def flows(graph: nx.DiGraph) -> dict[tuple, int]:
            counts: dict[tuple, int] = {}
            for source, target in graph.edges():
                if source != target:
                    pair = (groups.get(source), groups.get(target))
                    counts[pair] = counts.get(pair, 0) + 1
            return counts

        random_graph = rewire_profile_preserving(self.graph, rng=np.random.default_rng(1), groups=groups)
        self.assertEqual(dict(random_graph.in_degree()), dict(self.graph.in_degree()))
        self.assertEqual(dict(random_graph.out_degree()), dict(self.graph.out_degree()))
        for node in self.graph:
            self.assertEqual(mutual_ties(random_graph, node), mutual_ties(self.graph, node), node)
            self.assertEqual(sent_inside(random_graph, node), sent_inside(self.graph, node), node)
        before, after = flows(self.graph), flows(random_graph)
        for group in (0, 1, 2):
            self.assertEqual(after[group, group], before[group, group])  # the ties inside each group
            for side in (0, 1):  # the ties it sends to the other groups, and those it receives from them
                self.assertEqual(
                    sum(n for pair, n in after.items() if pair[side] == group and pair[1 - side] != group),
                    sum(n for pair, n in before.items() if pair[side] == group and pair[1 - side] != group),
                )
        self.assertNotEqual(after, before)  # which other group a tie reaches is redrawn
        self.assertNotEqual(set(random_graph.edges()), set(self.graph.edges()))

    def test_three_groups_are_enough_for_a_tie_to_reach_another_group(self) -> None:
        # Every tie between groups goes to the next group. A swap of two ties cannot send one elsewhere without
        # turning a tie between groups into one inside a group; a rotation of three can.
        graph = nx.DiGraph()
        groups = {f"{side}{i}": side for side in "abc" for i in range(12)}
        following = {"a": "b", "b": "c", "c": "a"}
        for node, side in groups.items():
            i = int(node[1:])
            graph.add_edge(node, f"{side}{(i + 1) % 12}", weight=1.0)
            graph.add_edge(node, f"{following[side]}{i}", weight=1.0)
            graph.add_edge(node, f"{following[side]}{(i + 5) % 12}", weight=1.0)
        random_graph = rewire_profile_preserving(graph, rng=np.random.default_rng(3), groups=groups)
        self.assertEqual(dict(random_graph.out_degree()), dict(graph.out_degree()))
        self.assertEqual(dict(random_graph.in_degree()), dict(graph.in_degree()))
        to_the_other = sum(1 for u, v in random_graph.edges() if groups[v] not in (groups[u], following[groups[u]]))
        inside = sum(1 for u, v in random_graph.edges() if groups[u] == groups[v])
        self.assertEqual(inside, 36)
        self.assertGreater(to_the_other, 10)  # of 72 ties between groups, about half once settled

    def test_a_channel_keeps_giving_its_heavier_ties_to_the_more_cited(self) -> None:
        # Every tie weighs its target's in-degree, so each channel's weights rise with its targets' in-degree.
        # Its new targets are other channels, but among its one-way ties the more cited must still get the more.
        graph = structureless(2)
        in_degree = dict(graph.in_degree())
        for _source, target, data in graph.edges(data=True):
            data["weight"] = float(in_degree[target])
        random_graph = rewire_profile_preserving(graph, rng=np.random.default_rng(2))
        self.assertNotEqual(set(random_graph.edges()), set(graph.edges()))
        compared = 0
        for node in random_graph:
            one_way = sorted(
                (in_degree[target], data["weight"])
                for _, target, data in random_graph.out_edges(node, data=True)
                if not random_graph.has_edge(target, node)
            )
            for (degree, weight), (next_degree, next_weight) in zip(one_way, one_way[1:], strict=False):
                if degree < next_degree:
                    compared += 1
                    self.assertLessEqual(weight, next_weight, node)
        self.assertGreater(compared, 50)

    def test_a_mutual_pair_keeps_how_heavy_it_is_for_each_member(self) -> None:
        # Weight classes of the mutual ties, as the rewiring sorts them: every weight differs, so no ties.
        def classes(graph: nx.DiGraph) -> dict:
            out = {}
            for node in graph:
                ties = sorted(
                    (data["weight"], target)
                    for _, target, data in graph.out_edges(node, data=True)
                    if target != node and graph.has_edge(target, node)
                )
                for rank, (_weight, target) in enumerate(ties):
                    out[node, target] = int((rank + 0.5) * MUTUAL_WEIGHT_CLASSES / len(ties))
            return out

        def pair_classes(graph: nx.DiGraph) -> list:
            held = classes(graph)
            return sorted(tuple(sorted((held[a, b], held[b, a]))) for a, b in held if a < b)

        # Equal weights are ranked in random order by the rewiring, so the weights are first made to differ.
        graph = self.graph.copy()
        for position, (_source, _target, data) in enumerate(graph.edges(data=True)):
            data["weight"] += position * 1e-7
        for seed in range(3):
            random_graph = rewire_profile_preserving(graph, rng=np.random.default_rng(seed))
            self.assertEqual(pair_classes(random_graph), pair_classes(graph), seed)
        self.assertGreater(len(set(pair_classes(graph))), 5)  # the pairs do spread over the classes

    def test_mutual_pairs_are_re_paired_every_way_equally(self) -> None:
        # Four channels in two mutual pairs can be paired three ways, each as likely as the others. The swaps
        # used to propose only one of the two re-pairings, so the pairing they started from never came back.
        pairings: dict = {}
        for seed in range(600):
            graph = nx.DiGraph()
            for source, target in (("1", "2"), ("2", "1"), ("3", "4"), ("4", "3")):
                graph.add_edge(source, target, weight=1.0)
            random_graph = rewire_profile_preserving(graph, rng=np.random.default_rng(seed))
            pairing = tuple(sorted(tuple(sorted(tie)) for tie in random_graph.to_undirected().edges()))
            pairings[pairing] = pairings.get(pairing, 0) + 1
        self.assertEqual(len(pairings), 3)
        self.assertGreater(min(pairings.values()), 150)

    def test_a_graph_of_one_tie_is_returned_as_it_is(self) -> None:
        graph = nx.DiGraph([("a", "b")])
        graph.edges["a", "b"]["weight"] = 2.0
        random_graph = rewire_profile_preserving(graph)
        self.assertEqual(list(random_graph.edges(data="weight")), [("a", "b", 2.0)])


class InterleavedSwapTests(TestCase):
    """A reciprocity-keeping rewiring swaps mutual pairs and one-way ties in turn, not all of one and then all of
    the other: each kind moves only within what the other leaves free."""

    @staticmethod
    def _blocked() -> nx.DiGraph:
        # Two mutual pairs, a⇄b and c⇄d. Each way of re-pairing them is barred by a one-way tie from "a"
        # (a→d bars {a, d}; a→c bars {a, c}), and both of those can be swapped away among the other one-way ties.
        graph = nx.DiGraph()
        for source, target in (("a", "b"), ("b", "a"), ("c", "d"), ("d", "c")):
            graph.add_edge(source, target, weight=1.0)
        for source, target in (("a", "d"), ("a", "c"), ("x", "y"), ("z", "w"), ("u", "v"), ("y", "z"), ("w", "u")):
            graph.add_edge(source, target, weight=1.0)
        return graph

    @staticmethod
    def _mutual_pairs(graph: nx.DiGraph) -> set:
        return {frozenset((source, target)) for source, target in graph.edges() if graph.has_edge(target, source)}

    def test_a_pair_swap_that_needs_a_one_way_swap_first_is_reached(self) -> None:
        graph = self._blocked()
        start = self._mutual_pairs(graph)
        moved = 0
        for seed in range(40):
            random_graph = rewire_profile_preserving(graph, rng=np.random.default_rng(seed))
            pairs = self._mutual_pairs(random_graph)
            self.assertEqual(len(pairs), 2)
            self.assertEqual(dict(random_graph.out_degree()), dict(graph.out_degree()))
            self.assertEqual(dict(random_graph.in_degree()), dict(graph.in_degree()))
            moved += pairs != start
        # With all the pair swaps tried before any one-way swap, the pairs could never move in one call.
        self.assertGreater(moved, 10)

    def test_each_rewiring_has_its_own_number_of_attempts(self) -> None:
        graph = with_returned_ties(structureless(3), 0.3, seed=3)
        ties = set(graph.edges())
        with mock.patch("network.robustness.null_model.RECIPROCAL_SWAPS_PER_EDGE", 0):
            self.assertEqual(set(rewire_profile_preserving(graph, rng=np.random.default_rng(1)).edges()), ties)
            plain = rewire_profile_preserving(graph, rng=np.random.default_rng(1), reciprocity=False)
            self.assertNotEqual(set(plain.edges()), ties)
        with mock.patch("network.robustness.null_model.SWAPS_PER_EDGE", 0):
            plain = rewire_profile_preserving(graph, rng=np.random.default_rng(1), reciprocity=False)
            self.assertEqual(set(plain.edges()), ties)
            self.assertNotEqual(set(rewire_profile_preserving(graph, rng=np.random.default_rng(1)).edges()), ties)


class DegreeKeepingProfileTests(TestCase):
    """The profile rule without reciprocity: degrees and every channel's own weights, nothing of the pairs."""

    def setUp(self) -> None:
        self.graph = with_returned_ties(structureless(4), 0.3, seed=4)
        self.graph.add_edge("0", "0", weight=0.7)
        self.random_graph = rewire_profile_preserving(self.graph, rng=np.random.default_rng(4), reciprocity=False)

    def test_degrees_and_each_channels_weights_are_kept_and_reciprocity_is_not(self) -> None:
        graph, random_graph = self.graph, self.random_graph
        self.assertEqual(dict(random_graph.in_degree()), dict(graph.in_degree()))
        self.assertEqual(dict(random_graph.out_degree()), dict(graph.out_degree()))
        for node in graph:
            np.testing.assert_allclose(
                sorted(data["weight"] for _, _target, data in random_graph.out_edges(node, data=True)),
                sorted(data["weight"] for _, _target, data in graph.out_edges(node, data=True)),
                err_msg=node,
            )
        self.assertEqual(random_graph.edges["0", "0"]["weight"], 0.7)
        self.assertNotEqual(set(random_graph.edges()), set(graph.edges()))
        # A third of the ties are returned in the data; random wiring with these degrees returns far fewer.
        self.assertLess(
            sum(mutual_ties(random_graph, node) for node in graph),
            0.6 * sum(mutual_ties(graph, node) for node in graph),
        )

    def test_the_weights_are_not_refitted(self) -> None:
        weights = sorted(data["weight"] for _, _, data in self.graph.edges(data=True))
        self.assertEqual(sorted(data["weight"] for _, _, data in self.random_graph.edges(data=True)), weights)

    def test_a_channel_keeps_giving_its_heavier_ties_to_the_more_cited(self) -> None:
        graph = structureless(2)
        in_degree = dict(graph.in_degree())
        for _source, target, data in graph.edges(data=True):
            data["weight"] = float(in_degree[target])
        random_graph = rewire_profile_preserving(graph, rng=np.random.default_rng(2), reciprocity=False)
        compared = 0
        for node in random_graph:
            ties = sorted(
                (in_degree[target], data["weight"]) for _, target, data in random_graph.out_edges(node, data=True)
            )
            for (degree, weight), (next_degree, next_weight) in zip(ties, ties[1:], strict=False):
                if degree < next_degree:
                    compared += 1
                    self.assertLessEqual(weight, next_weight, node)
        self.assertGreater(compared, 50)


class ModularityNullTests(TestCase):
    """The modularity test: like-for-like best modularity on the data and on random graphs that keep its habits."""

    def test_the_weights_are_not_refitted(self) -> None:
        graph = structureless(1)
        weights = sorted(data["weight"] for _, _, data in graph.edges(data=True))
        tested: list = []
        with mock.patch.object(community_stats, "best_modularity", side_effect=lambda g, **_: tested.append(g) or 0.3):
            community_stats._null_modularities(graph, directed=True)
        for random_graph in tested[1:4]:
            self.assertEqual(sorted(data["weight"] for _, _, data in random_graph.edges(data=True)), weights)

    def test_the_data_get_the_same_optimiser_runs_as_the_random_graphs(self) -> None:
        graph = structureless(1)
        samples, runs = community_stats.MODULARITY_NULL_SAMPLES, community_stats.MODULARITY_NULL_RUNS
        with mock.patch.object(community_stats, "best_modularity", return_value=0.3) as best:
            tested, null = community_stats._null_modularities(graph, directed=True)
        self.assertEqual((tested, len(null)), (0.3, samples))
        self.assertEqual(best.call_count, samples + 1)
        self.assertEqual({call.kwargs["runs"] for call in best.call_args_list}, {runs})
        # The first call is the data's: the same ties and weights.
        tested_graph = best.call_args_list[0].args[0]
        self.assertEqual(set(tested_graph.edges()), set(graph.edges()))

    def test_a_graph_without_communities_reads_as_its_random_versions(self) -> None:
        # Group-less graphs: plain, and with a third of the ties returned and heavier. Random graphs that only
        # carried the weights read the second kind 2 to 4 standard deviations too high.
        for name, graph in (
            ("plain", structureless(0)),
            ("plain", structureless(2)),
            ("mutual ties heavier", with_returned_ties(structureless(0), 0.3, seed=0)),
            ("mutual ties heavier", with_returned_ties(structureless(2), 0.3, seed=2)),
        ):
            with self.subTest(name):
                result = community_stats._modularity_significance(graph, directed=True, cache={})
                self.assertLess(abs(result["modularity_z"]), 3.0, result)
                self.assertGreater(result["modularity_p"], 0.01, result)

    def test_the_figures_of_the_test_hang_together(self) -> None:
        graph = structureless(1)
        result = community_stats._modularity_significance(graph, directed=True, cache={})
        self.assertEqual(set(result), set(community_stats.MODULARITY_SIGNIFICANCE_KEYS))
        self.assertAlmostEqual(
            result["modularity_excess"], result["modularity_tested"] - result["modularity_null_mean"], places=5
        )
        self.assertAlmostEqual(result["modularity_z"], result["modularity_excess"] / result["modularity_null_sd"], 1)
        samples = community_stats.MODULARITY_NULL_SAMPLES
        expected = np.sqrt(1 / samples + result["modularity_z"] ** 2 / (2 * (samples - 1)))
        self.assertAlmostEqual(result["modularity_z_se"], expected, places=2)

    def test_louvain_is_compared_with_louvain(self) -> None:
        graph = structureless(1)
        cache: dict = {}
        fits = community_stats.MODULARITY_NULL_SAMPLES + 1  # the random graphs and the data
        with (
            mock.patch.object(community_stats, "best_louvain_modularity", return_value=0.3) as louvain,
            mock.patch.object(community_stats, "best_modularity", return_value=0.3) as leiden,
        ):
            community_stats._modularity_significance(graph, directed=False, cache=cache, optimiser="louvain")
            self.assertEqual((louvain.call_count, leiden.call_count), (fits, 0))
            community_stats._modularity_significance(graph, directed=False, cache=cache)
            self.assertEqual((louvain.call_count, leiden.call_count), (fits, fits))
        self.assertEqual(len(cache), 2)

    def test_best_louvain_modularity_is_the_best_of_its_seeded_runs(self) -> None:
        graph = two_blocs_and_leftovers()
        undirected = community.to_undirected_sum(graph)
        expected = max(community._louvain_run(undirected, community.LOUVAIN_SEED + run)[0] for run in range(3))
        self.assertEqual(community.best_louvain_modularity(graph, runs=3), expected)
        self.assertEqual(community.best_louvain_modularity(nx.DiGraph(), runs=3), 0.0)

    def test_each_strategy_is_tested_with_its_own_optimiser(self) -> None:
        graph = nx.DiGraph()
        graph.add_edges_from([("1", "2"), ("2", "3"), ("3", "1")])
        for strategy, optimiser in (("louvain", "louvain"), ("leiden", "leiden")):
            nodes = [{"id": n, "communities": {strategy: "c1"}} for n in graph]
            groups = {strategy: {"groups": [(1, 3, "c1", "#ff0000")]}}
            with mock.patch.object(community_stats, "_modularity_significance", return_value={}) as significance:
                community_stats.compute_community_metrics({"nodes": nodes, "edges": []}, groups, graph, [strategy])
            self.assertEqual(significance.call_args.kwargs["optimiser"], optimiser)


class ConsensusMatrixRowsTests(TestCase):
    def test_a_channel_without_a_tie_is_marked_for_the_consensus_matrix(self) -> None:
        graph = nx.DiGraph()
        graph.add_edges_from([("1", "2"), ("2", "3"), ("3", "1")])
        graph.add_node("4")
        communities = {"1": "c1", "2": "c1", "3": "c1", "4": "c2"}
        nodes = [{"id": n, "label": f"Channel {n}", "communities": {"leiden": communities[n]}} for n in graph]
        groups = {"leiden": {"groups": [(1, 3, "c1", "#ff0000"), (2, 1, "c2", "#00ff00")]}}
        result = community_stats.compute_community_metrics({"nodes": nodes, "edges": []}, groups, graph, ["leiden"])
        marked = {
            channel["pk"]: channel.get("no_tie", False)
            for row in result["strategies"]["leiden"]["rows"]
            for channel in row["channels"]
        }
        self.assertEqual(marked, {"1": False, "2": False, "3": False, "4": True})


def sources_amplifiers_and_a_clique() -> tuple[nx.DiGraph, dict]:
    """Three amplifiers that each cite two sources, and a triangle one of whose channels cites a source; with
    the partition that groups them so, and two channels citing nobody."""
    graph = nx.DiGraph()
    for amplifier in ("a1", "a2", "a3"):
        for source in ("s1", "s2"):
            graph.add_edge(amplifier, source, weight=1.0)
    for source, target in (("c1", "c2"), ("c2", "c3"), ("c3", "c1"), ("c1", "s1")):
        graph.add_edge(source, target, weight=1.0)
    graph.add_nodes_from(["lone1", "lone2"])
    groups = (
        dict.fromkeys(("a1", "a2", "a3"), "1-sbm")
        | dict.fromkeys(("s1", "s2"), "2-sbm")
        | dict.fromkeys(("c1", "c2", "c3"), "3-sbm")
        | dict.fromkeys(("lone1", "lone2"), "4-sbm")
    )
    return graph, groups


class GroupKindTests(TestCase):
    """What a method's groups are: cohesive or not, cited or citing; and the group of the channels without a tie."""

    def _entry(self, key: str = "sbm") -> dict:
        graph, groups = sources_amplifiers_and_a_clique()
        labels = {node: label.replace("sbm", key) for node, label in groups.items()}
        nodes = [{"id": node, "label": node, "communities": {key: labels[node]}} for node in graph]
        listed = [
            (str(n), sum(1 for v in labels.values() if v == f"{n}-{key}"), f"{n}-{key}", "#000000") for n in range(1, 5)
        ]
        with mock.patch.object(community_stats, "_modularity_significance", return_value={}):
            return community_stats.compute_community_metrics(
                {"nodes": nodes, "edges": []}, {key: {"groups": listed}}, graph, [key]
            )["strategies"][key]

    def test_a_group_is_read_by_its_ties_inside_and_across(self) -> None:
        amplifiers, sources, clique, lone = (row["metrics"] for row in self._entry()["rows"])
        # The amplifiers only cite, the sources are only cited: neither holds a tie inside.
        self.assertEqual(
            (amplifiers["ties_sent"], amplifiers["ties_received"], amplifiers["citation_balance"]), (6, 0, -1.0)
        )
        self.assertEqual((sources["ties_sent"], sources["ties_received"], sources["citation_balance"]), (0, 7, 1.0))
        self.assertIsNone(amplifiers["cohesion"])  # chance gives a group that is never cited no tie inside
        self.assertIsNone(sources["cohesion"])
        # The triangle: 3 ties inside where its 4 ties sent and 3 received give 4 × 3 / 10 by chance.
        self.assertAlmostEqual(clique["cohesion"], 3 / 1.2, places=3)
        self.assertEqual((clique["ties_sent"], clique["ties_received"], clique["citation_balance"]), (1, 0, -1.0))
        self.assertEqual((lone["ties_sent"], lone["ties_received"], lone["citation_balance"]), (0, 0, None))

    def test_the_group_of_the_channels_without_a_tie_is_marked(self) -> None:
        rows = self._entry()["rows"]
        self.assertEqual([bool(row.get("residual")) for row in rows], [False, False, False, True])
        # K-core keeps no such group: its channels without a tie sit in its outermost shell.
        self.assertFalse(any(row.get("residual") for row in self._entry("kcore")["rows"]))

    def test_who_cites_whom_between_the_groups_is_set_against_chance(self) -> None:
        flows = self._entry()["flows"]
        self.assertEqual(flows["labels"], ["1-sbm", "2-sbm", "3-sbm"])  # the group without ties is left out
        self.assertEqual(flows["observed"], [[0, 6, 0], [0, 0, 0], [0, 1, 3]])
        # Amplifiers → sources: 6 ties sent × 7 received / 10 ties.
        self.assertAlmostEqual(flows["expected"][0][1], 4.2)
        self.assertAlmostEqual(flows["expected"][2][2], 1.2)

    def test_the_workbook_lists_the_groups_and_the_flows(self) -> None:
        import os
        import tempfile

        import openpyxl

        entry = self._entry()
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "community_table.xlsx")
            tables.write_community_table_xlsx({"strategies": {"sbm": entry}}, ["sbm"], path)
            workbook = openpyxl.load_workbook(path)
        sheet = [list(row) for row in workbook["Communities"].iter_rows(values_only=True)]
        column = sheet[0].index
        self.assertEqual([row[column("Without ties")] for row in sheet[1:]], [0, 0, 0, 1])
        self.assertEqual([row[column("Citation balance")] for row in sheet[1:]], [-1, 1, -1, None])
        flows = [list(row) for row in workbook["Group flows"].iter_rows(values_only=True)]
        self.assertEqual(flows[0], tables.GROUP_FLOW_HEADERS)
        by_pair = {(row[1], row[2]): row[3:] for row in flows[1:]}
        self.assertEqual(by_pair[1, 2], [6, 4.2, round(6 / 4.2, 4)])
        self.assertEqual(by_pair[3, 3][0], 3)
        # A pair without a tie is listed when chance gives it one or more (triangle → sources: 4 × 7 / 10).
        self.assertNotIn((2, 1), by_pair)
        self.assertEqual(by_pair[3, 2][0], 1)

    def test_the_log_counts_the_groups_and_names_them(self) -> None:
        graph = two_blocs_and_leftovers()
        leiden, _ = community.detect("LEIDEN", "viridis", graph, {n: {"data": {}} for n in graph})
        self.assertEqual(_groups_text("LEIDEN", leiden, graph), "2 communities, 3 channels without a tie")
        self.assertEqual(community.residual_group(graph, leiden, "LEIDEN"), (leiden["lone1"], 3))
        kcore, _ = community.detect("KCORE", "viridis", graph, {n: {"data": {}} for n in graph})
        self.assertEqual(community.residual_group(graph, kcore, "KCORE"), (None, 0))
        self.assertEqual(_groups_text("SBM", {"a": 1, "b": 1}, nx.DiGraph([("a", "b")])), "1 block")
        self.assertEqual(
            (community.group_noun("SBM"), community.group_noun("SBM_ASSORTATIVE")), ("blocks", "communities")
        )


class TemporalStartTests(TestCase):
    """Each temporal fit is the best of three starts: the two computed ones, and what the fit records of them."""

    @staticmethod
    def _period(groups: "list[str]", bridges: "list[tuple[str, str]]" = ()) -> nx.DiGraph:
        """A period whose channels cite every other channel of their group, plus a few ties between groups."""
        graph = nx.DiGraph()
        for group in groups:
            for source in group:
                for target in group:
                    if source != target:
                        graph.add_edge(source, target, weight=1.0)
        for source, target in bridges:
            graph.add_edge(source, target, weight=1.0)
        return graph

    def test_a_community_takes_the_id_of_the_one_it_continues(self) -> None:
        chained = community._chain_period_partitions(
            [
                (["a", "b", "c", "d", "e"], [0, 0, 0, 1, 1]),
                # The second period numbers its communities the other way round, and has a new one.
                (["a", "b", "c", "d", "e", "x", "y"], [1, 1, 1, 0, 0, 2, 2]),
                # Both of the third period's communities share channels with the first one of the second: the
                # larger overlap continues it, the other is new; "d" and "e" are gone and their id with them.
                (["a", "b", "c", "x", "y", "z"], [5, 5, 7, 7, 7, 7]),
            ]
        )
        self.assertEqual(chained[0], [0, 0, 0, 1, 1])
        self.assertEqual(chained[1], [0, 0, 0, 1, 1, 2, 2])
        self.assertEqual(chained[2], [0, 0, 2, 2, 2, 2])

    def test_the_pairing_is_one_to_one_and_the_best_overall(self) -> None:
        # Both later communities overlap most with the first earlier one; only one can continue it, and the
        # pairing with the largest total overlap gives it to the first (3 + 1 against 2 + 0).
        chained = community._chain_period_partitions(
            [
                (["a", "b", "c", "d", "e", "f"], [0, 0, 0, 0, 0, 1]),
                (["a", "b", "c", "d", "e", "f"], [4, 4, 4, 9, 9, 9]),
            ]
        )
        self.assertEqual(chained[1], [0, 0, 0, 1, 1, 1])

    def test_a_period_without_a_channel_in_common_starts_afresh(self) -> None:
        chained = community._chain_period_partitions([(["a", "b"], [0, 0]), (["x", "y"], [0, 1]), ([], [])])
        self.assertEqual(chained, [[0, 0], [1, 2], []])

    def test_one_community_per_channel_over_the_periods(self) -> None:
        import igraph as ig

        def as_slice(graph: nx.DiGraph) -> "ig.Graph":
            ids = sorted(graph.nodes())
            where = {node_id: index for index, node_id in enumerate(ids)}
            undirected = {tuple(sorted((where[s], where[t]))) for s, t in graph.edges()}
            slice_graph = ig.Graph(n=len(ids), edges=sorted(undirected), directed=False)
            slice_graph.vs["id"] = ids
            slice_graph.es["weight"] = [1.0] * slice_graph.ecount()
            return slice_graph

        # "x" is with a, b, c in the first period only, then absent; "d" is only in the second.
        slices = [as_slice(self._period(["abcx", "efg"])), as_slice(self._period(["abcd", "efg"]))]
        channels, layers = community._channel_layers(slices)
        self.assertEqual(channels, ["a", "b", "c", "d", "e", "f", "g", "x"])
        self.assertEqual(layers[0].vs["node_size"], [1, 1, 1, 0, 1, 1, 1, 1])  # no "d" in the first period
        self.assertEqual(layers[1].vs["node_size"], [1, 1, 1, 1, 1, 1, 1, 0])  # no "x" in the second
        self.assertEqual([layer.ecount() for layer in layers], [9, 9])
        membership = dict(zip(channels, community._channel_partition(layers, [0.5, 0.5], range(3)), strict=True))
        # One community per channel whatever the period: the channel present in one period joins its group there.
        self.assertEqual(len({membership[c] for c in "abcdx"}), 1)
        self.assertEqual(len({membership[c] for c in "efg"}), 1)
        self.assertNotEqual(membership["a"], membership["e"])

    def test_a_fit_is_never_below_the_usual_start_and_says_where_it_came_from(self) -> None:
        periods = {
            2020: self._period(["abcd", "efgh", "ijk"], [("d", "e"), ("h", "i")]),
            2021: self._period(["abcd", "efgh", "ijk"], [("d", "e"), ("k", "a")]),
            2022: self._period(["abef", "cdgh", "ijk"], [("f", "c")]),
        }
        for omega in (0.0, 1.0, 20.0):
            with self.subTest(omega=omega), mock.patch.object(community, "LEIDEN_RUNS", 6):
                fit: dict = {}
                per_period, _plurality, _palette = community.detect_leiden_temporal(
                    periods, "vaporwave", 0.5, omega, diagnostics_out=fit
                )
                self.assertEqual(set(fit["starts"]), set(community.TEMPORAL_STARTS))
                self.assertEqual(sum(fit["starts"].values()), 6)
                self.assertIn(fit["reported_start"], community.TEMPORAL_STARTS)
                self.assertGreater(fit["starts"][fit["reported_start"]], 0)
                usual: dict = {}
                with mock.patch.object(community, "TEMPORAL_STARTS", ("singletons",)):
                    community.detect_leiden_temporal(periods, "vaporwave", 0.5, omega, diagnostics_out=usual)
                # The usual start is one of the three, with the same seeds: fit by fit, nothing is lost.
                self.assertGreaterEqual(fit["best"], usual["best"] - 1e-9)
                self.assertGreaterEqual(fit["worst"], usual["worst"] - 1e-9)
                self.assertEqual(usual["starts"], {"singletons": 6})
                again, _, _ = community.detect_leiden_temporal(periods, "vaporwave", 0.5, omega)
                self.assertEqual(again, per_period)

    def test_without_coupling_a_community_keeps_its_id_where_it_continues(self) -> None:
        # The same three groups in every period. At interslice=0 the identity links weigh nothing and the joint
        # quality cannot tell one labelling across the periods from another: the ids are carried by largest
        # overlap all the same, from whichever start the fit is kept.
        periods = {year: self._period(["abcd", "efgh", "ijk"], [("d", "e"), ("h", "i")]) for year in (2020, 2021, 2022)}
        for starts in (community.TEMPORAL_STARTS, ("singletons",)):
            with (
                self.subTest(starts=starts),
                mock.patch.object(community, "LEIDEN_RUNS", 6),
                mock.patch.object(community, "TEMPORAL_STARTS", starts),
            ):
                fit: dict = {}
                per_period, _plurality, _palette = community.detect_leiden_temporal(
                    periods, "vaporwave", 0.5, 0.0, diagnostics_out=fit
                )
                self.assertEqual(per_period[2020], per_period[2021])
                self.assertEqual(per_period[2021], per_period[2022])
                self.assertEqual(len(set(per_period[2020].values())), 3)
                self.assertEqual(fit["stability"], 1.0)

    def test_each_start_alone_gives_a_partition_of_every_period(self) -> None:
        periods = {
            2020: self._period(["abcd", "efgh"], [("d", "e")]),
            2021: self._period(["abcd", "efgh"], [("a", "h")]),
        }
        periods[2021].add_node("lonely")
        for start in community.TEMPORAL_STARTS:
            with (
                self.subTest(start=start),
                mock.patch.object(community, "TEMPORAL_STARTS", (start,)),
                mock.patch.object(community, "LEIDEN_RUNS", 3),
            ):
                fit: dict = {}
                per_period, _, _ = community.detect_leiden_temporal(periods, "vaporwave", 0.5, 1.0, diagnostics_out=fit)
                self.assertEqual(fit["starts"], {start: 3})
                self.assertEqual(set(per_period[2021]), set("abcdefgh") | {"lonely"})
                for year in periods:
                    self.assertEqual(len({per_period[year][c] for c in "abcd"}), 1)
                    self.assertNotEqual(per_period[year]["a"], per_period[year]["e"])
                # The identity links keep each group's number from one year to the next.
                self.assertEqual(per_period[2020]["a"], per_period[2021]["a"])

    def test_relinking_never_lowers_a_fit(self) -> None:
        periods = {
            2020: self._period(["abcd", "efgh", "ijk"], [("d", "e"), ("h", "i")]),
            2021: self._period(["abef", "cdgh", "ijk"], [("f", "c")]),
            2022: self._period(["abcd", "efgh", "ijk"], [("d", "e"), ("k", "a")]),
        }
        for omega in (0.5, 2.0):
            with self.subTest(omega=omega), mock.patch.object(community, "LEIDEN_RUNS", 6):
                relinked: dict = {}
                community.detect_leiden_temporal(periods, "vaporwave", 0.5, omega, diagnostics_out=relinked)
                plain: dict = {}
                with mock.patch.object(community, "TEMPORAL_RELINK_ROUNDS", 0):
                    community.detect_leiden_temporal(periods, "vaporwave", 0.5, omega, diagnostics_out=plain)
                # Same seeds, and every optimisation only ever gains from being re-linked and run again.
                self.assertGreaterEqual(relinked["best"], plain["best"] - 1e-9)
                self.assertGreaterEqual(relinked["worst"], plain["worst"] - 1e-9)

    def test_the_fits_are_compared_within_the_periods_and_across_them(self) -> None:
        # Two fits with the same communities in every period: one keeps a community's name from the first
        # period to the second, the other gives the second period's communities names of their own. They agree
        # fully within the periods and not across them.
        reported = [0, 0, 1, 1, 0, 0, 1, 1]
        other = [0, 0, 1, 1, 2, 2, 3, 3]
        across = community._agreement(reported, [other], None)
        self.assertLess(across.stability, 1.0)
        for positions in ([0, 1, 2, 3], [4, 5, 6, 7]):
            within = community._agreement(reported, [other], positions)
            self.assertEqual(within.stability, 1.0)
            self.assertEqual(within.channel, [1.0] * 4)

    def test_the_fit_summary_carries_both_comparisons(self) -> None:
        periods = {
            2020: self._period(["abcd", "efgh"], [("d", "e")]),
            2021: self._period(["abcd", "efgh"], [("a", "h")]),
        }
        periods[2021].add_node("lonely")
        fit: dict = {}
        stability: dict = {}
        with mock.patch.object(community, "LEIDEN_RUNS", 6):
            per_period, _, _ = community.detect_leiden_temporal(
                periods, "vaporwave", 0.5, 1.0, diagnostics_out=fit, stability_out=stability
            )
        # Two plain groups in both years: every fit finds them, within the years and with their identities.
        self.assertEqual(fit["compared"], 17)  # 8 channels, then 8 and the one without a tie
        self.assertEqual((fit["stability"], fit["stability_within"]), (1.0, 1.0))
        self.assertEqual((fit["settled"], fit["settled_within"]), (17, 17))
        for year, graph in periods.items():
            self.assertEqual(set(stability[year].channels), set(graph.nodes()))
            self.assertEqual(set(stability[year].channels.values()), {1.0})
            self.assertEqual(set(stability[year].communities), set(per_period[year].values()))
        # A community is one object over the years: its stability is the same figure in both.
        group = per_period[2020]["a"]
        self.assertEqual(stability[2020].communities[group], stability[2021].communities[group])

    def test_a_period_without_ties_does_not_break_the_starts(self) -> None:
        empty = nx.DiGraph()
        empty.add_nodes_from("ab")
        periods = {2020: self._period(["abc"]), 2021: empty}
        with mock.patch.object(community, "LEIDEN_RUNS", 2):
            per_period, _, _ = community.detect_leiden_temporal(periods, "vaporwave", 0.5, 1.0)
        self.assertEqual(set(per_period[2021]), {"a", "b"})


class SingleChannelTests(TestCase):
    """A channel a detection method leaves alone is attached to no group: it is not a community."""

    def setUp(self) -> None:
        # Two triangles joined by one tie; f is put alone, the three channels without a tie in a group of theirs.
        self.graph = two_blocs_and_leftovers()
        self.partition = dict.fromkeys("abc", 1) | dict.fromkeys("de", 2) | {"f": 3} | dict.fromkeys(TIE_LESS, 4)

    def test_the_groups_that_are_not_communities_are_told_apart(self) -> None:
        self.assertEqual(community.groups_apart(self.graph, self.partition, "LEIDEN_CPM"), ({3}, 4))
        # Temporal Leiden keeps no group of the channels without a tie: alone, they are single channels.
        alone = dict.fromkeys("abcdef", 1) | {"lone1": 2, "lone2": 3, "self": 4}
        self.assertEqual(community.groups_apart(self.graph, alone, "LEIDEN_TEMPORAL"), ({2, 3, 4}, None))
        # A k-core shell or a label holding one channel is what it says.
        for strategy in ("KCORE", "LABELGROUP3"):
            self.assertEqual(community.groups_apart(self.graph, self.partition, strategy), (set(), None))

    def test_the_log_counts_them_apart(self) -> None:
        self.assertEqual(
            _groups_text("LEIDEN_CPM", self.partition, self.graph),
            "2 communities, 1 single channel, 3 channels without a tie",
        )
        self.assertEqual(_groups_text("KCORE", self.partition, self.graph), "4 communities")

    def test_they_take_no_colour_of_the_palette(self) -> None:
        colours = ["#ff0000", "#00ff00", "#0000ff", "#ffff00"]
        with mock.patch.object(community, "palette_colors", return_value=colours):
            palette = community.build_community_palette(self.partition, "P", neutral={3, 4})
            self.assertEqual((palette[1], palette[2]), ((255, 0, 0), (0, 255, 0)))
            self.assertEqual((palette[3], palette[4]), (community.DEFAULT_FALLBACK_COLOR,) * 2)
            # A detector's own closing does the same: the single channel and the group without ties are neutral.
            raw = dict.fromkeys("abc", 7) | dict.fromkeys("de", 5) | {"f": 9, "lone1": 5, "lone2": 7, "self": 9}
            final, palette = community._finalize_partition(self.graph, raw, "P")
        self.assertEqual(palette[final["a"]], (255, 0, 0))
        self.assertEqual(palette[final["d"]], (0, 255, 0))
        self.assertEqual(palette[final["f"]], community.DEFAULT_FALLBACK_COLOR)
        self.assertEqual(palette[final["lone1"]], community.DEFAULT_FALLBACK_COLOR)

    def test_the_tables_mark_them_and_leave_them_out_of_the_flows(self) -> None:
        import os
        import tempfile

        import openpyxl

        labels = {node: f"{group}-leiden_cpm" for node, group in self.partition.items()}
        nodes = [{"id": n, "label": n, "communities": {"leiden_cpm": labels[n]}} for n in self.graph]
        groups = [
            (str(g), sum(1 for v in self.partition.values() if v == g), f"{g}-leiden_cpm", "#000000")
            for g in (1, 2, 3, 4)
        ]
        entry = community_stats.compute_community_metrics(
            {"nodes": nodes, "edges": []}, {"leiden_cpm": {"groups": groups}}, self.graph, ["leiden_cpm"]
        )["strategies"]["leiden_cpm"]
        self.assertEqual([bool(row.get("single")) for row in entry["rows"]], [False, False, True, False])
        self.assertEqual([bool(row.get("residual")) for row in entry["rows"]], [False, False, False, True])
        self.assertEqual(entry["flows"]["labels"], ["1-leiden_cpm", "2-leiden_cpm"])
        # The single channel's own ties stay in its row: f cites d and is cited by e.
        single = entry["rows"][2]["metrics"]
        self.assertEqual((single["ties_received"], single["ties_sent"]), (1, 1))
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "community_table.xlsx")
            tables.write_community_table_xlsx({"strategies": {"leiden_cpm": entry}}, ["leiden_cpm"], path)
            sheet = [list(row) for row in openpyxl.load_workbook(path)["Communities"].iter_rows(values_only=True)]
        self.assertEqual([row[sheet[0].index("Single channel")] for row in sheet[1:]], [0, 0, 1, 0])

    def test_the_maps_are_told_which_groups_to_list_on_one_line(self) -> None:
        (instance,) = parse_strategies(["LEIDEN_CPM(resolution=0.5)"])
        palette = dict.fromkeys(range(1, 5), (1, 2, 3))
        payload = community.build_communities_payload([instance], {instance.key: (self.partition, palette)}, self.graph)
        entry = payload[instance.key]
        self.assertEqual((entry["single_groups"], entry["no_tie_group"]), (["3-leiden_cpm"], "4-leiden_cpm"))
        # Without the graph the detection ran on, nothing is said (the groups are listed as before).
        self.assertNotIn(
            "single_groups",
            community.build_communities_payload([instance], {instance.key: (self.partition, palette)})[instance.key],
        )

    def test_a_channel_alone_in_every_period_takes_no_colour(self) -> None:
        first, second = two_blocs_and_leftovers(), two_blocs_and_leftovers()
        with (
            mock.patch.object(community, "LEIDEN_RUNS", 3),
            mock.patch.object(community, "palette_colors", return_value=["#ff0000", "#00ff00", "#0000ff"]),
        ):
            per_period, _plurality, palette = community.detect_leiden_temporal(
                {"2023": first, "2024": second}, "P", 0.5, 1.0
            )
        self.assertEqual(palette[per_period["2023"]["lone1"]], community.DEFAULT_FALLBACK_COLOR)
        self.assertNotEqual(palette[per_period["2023"]["a"]], community.DEFAULT_FALLBACK_COLOR)


class ConsensusInputTests(TestCase):
    def test_the_same_partition_twice_is_found_whatever_the_ids(self) -> None:
        graph = two_blocs_and_leftovers()
        one = dict.fromkeys("abc", 1) | dict.fromkeys("def", 2) | dict.fromkeys(TIE_LESS, 3)
        renumbered = dict.fromkeys("abc", 7) | dict.fromkeys("def", 5) | {"lone1": 5, "lone2": 9, "self": 7}
        other = dict.fromkeys("abcd", 1) | dict.fromkeys("ef", 2) | dict.fromkeys(TIE_LESS, 3)
        same = community.identical_partitions({"first": one, "second": renumbered, "third": other}, graph)
        self.assertEqual(same, [["first", "second"]])  # where the channels without a tie sit does not count
        self.assertEqual(community.identical_partitions({"first": one, "third": other}, graph), [])

    def test_the_consensus_says_when_two_inputs_are_one(self) -> None:
        graph = two_blocs_and_leftovers()
        for node in graph:
            graph.nodes[node]["data"] = {}
        channel_dict = {node: {"data": graph.nodes[node]["data"]} for node in graph}
        strategies = parse_strategies(["LEIDEN", "LEIDEN_DIRECTED", "CONSENSUS"])
        command = Command()
        out = io.StringIO()
        command.stdout = OutputWrapper(out)
        fits: dict = {}
        options = {"community_palette": "viridis", "community_palette_reversed": False, "community_backbone_alpha": 0.0}
        command._compute_communities(graph, channel_dict, [], strategies, options, fits_out=fits)
        self.assertEqual(fits[strategies[2].key]["identical_inputs"], [["Leiden", "Leiden directed"]])
        self.assertIn("Leiden and Leiden directed are the same partition here", out.getvalue())
        self.assertIn("2 communities, 3 channels without a tie", out.getvalue())


class FitsWithinReachTests(TestCase):
    """A block model's fits are not all witnesses of the same standing: a description length is a log-probability."""

    REPORTED = [0, 0, 0, 1, 1, 1]
    MOVED = [0, 0, 0, 1, 1, 0]
    ONE_BLOCK = [0, 0, 0, 0, 0, 0]

    def test_only_the_fits_the_model_does_not_rule_out_are_counted(self) -> None:
        # The best fit, one fit half a nat above it, and three that stopped at a single block ten nats above.
        runs = [(100.0, self.REPORTED), (100.5, self.MOVED), *[(110.0, self.ONE_BLOCK)] * 3]
        diagnostics: dict = {}
        best = community._best_sbm_run(runs, diagnostics_out=diagnostics, compare_on=None, agreement_out=None)
        self.assertEqual(best, 0)
        self.assertEqual(diagnostics["within_reach"], 1)
        self.assertAlmostEqual(diagnostics["reach_nats"], 4.6052)
        # The stability over all four other fits is dragged down by the three that found nothing.
        self.assertLess(diagnostics["stability"], 0.2)
        self.assertGreater(diagnostics["stability_within_reach"], diagnostics["stability"])

    def test_a_fit_that_stands_alone_has_no_stability_within_reach(self) -> None:
        runs = [(100.0, self.REPORTED), (105.0, self.MOVED), (130.0, self.ONE_BLOCK)]
        diagnostics: dict = {}
        community._best_sbm_run(runs, diagnostics_out=diagnostics, compare_on=None, agreement_out=None)
        self.assertEqual(diagnostics["within_reach"], 0)
        self.assertIsNone(diagnostics["stability_within_reach"])
        self.assertIn("0 of the other fits within 4.6 nats", _fit_summary_text(diagnostics))

    def test_a_modularity_detector_has_no_such_figure(self) -> None:
        diagnostics: dict = {}
        community._select_best_run(
            [(0.4, self.REPORTED), (0.3, self.MOVED)], objective="modularity", diagnostics_out=diagnostics
        )
        self.assertNotIn("within_reach", diagnostics)
        self.assertNotIn("within", _fit_summary_text(diagnostics))


class CohesionReadingTests(TestCase):
    """The planted-partition model does not ask its groups to be communities: its result is read for it."""

    @staticmethod
    def _model(edges: list[tuple[int, int]], nodes: int) -> community.SbmModel:
        return community.SbmModel(strategy="SBM_ASSORTATIVE", nodes=nodes, edges=tuple(edges))

    def test_two_triangles_are_communities(self) -> None:
        model = self._model([(0, 1), (1, 2), (2, 0), (3, 4), (4, 5), (5, 3), (2, 3)], 6)
        reading = community._cohesion_reading(model, [0, 0, 0, 1, 1, 1])
        # Six of seven ties inside; each group holds half the degrees: 6/7 − 2 · (1/2)².
        self.assertAlmostEqual(reading["modularity_fitted"], round(6 / 7 - 0.5, 4))
        self.assertEqual((reading["groups_compared"], reading["groups_not_cohesive"]), (2, 0))
        self.assertIs(reading["assortative"], True)

    def test_those_that_cite_and_those_that_are_cited_are_not(self) -> None:
        # Every tie runs from one side to the other: no tie inside either group.
        model = self._model([(source, target) for source in (0, 1, 2) for target in (3, 4, 5)], 6)
        reading = community._cohesion_reading(model, [0, 0, 0, 1, 1, 1])
        self.assertAlmostEqual(reading["modularity_fitted"], -0.5)
        self.assertEqual((reading["groups_compared"], reading["groups_not_cohesive"]), (2, 2))
        self.assertIs(reading["assortative"], False)
        self.assertIn("fewer ties inside", _not_cohesive_text(reading))

    def test_one_group_among_cohesive_ones_is_counted_and_the_partition_stays_assortative(self) -> None:
        # Two groups of five channels all tied to one another, and two channels tied to three of each group
        # and not to each other.
        first, second = range(5), range(5, 10)
        edges = [(a, b) for group in (first, second) for a in group for b in group if a < b]
        edges += [(hub, other) for hub in (10, 11) for other in (0, 1, 2, 5, 6, 7)]
        reading = community._cohesion_reading(self._model(edges, 12), [0] * 5 + [1] * 5 + [2] * 2)
        self.assertIs(reading["assortative"], True)
        self.assertEqual((reading["groups_compared"], reading["groups_not_cohesive"]), (3, 1))
        self.assertEqual(_not_cohesive_text(reading), "")

    def test_a_single_group_claims_nothing(self) -> None:
        model = self._model([(0, 1), (1, 2), (2, 0)], 4)
        reading = community._cohesion_reading(model, [0, 0, 0, 0])
        self.assertIsNone(reading["assortative"])
        self.assertEqual((reading["groups_compared"], reading["groups_not_cohesive"]), (0, 0))
        self.assertEqual(community._cohesion_reading(self._model([], 3), [0, 1, 2]), {})

    def test_a_result_without_communities_is_no_automatic_basis_for_the_roles(self) -> None:
        graph = nx.DiGraph()
        graph.graph[community.COMMUNITY_STABILITY_KEY] = {
            "sbm_assortative": {"communities": {}, "fit": {"assortative": False}},
            "leiden": {"communities": {}, "fit": {}},
        }
        flagged = community.not_cohesive_partitions(graph)
        self.assertEqual(flagged, {"sbm_assortative"})
        (auto,) = parse_measures(["MODULEROLE"])
        self.assertEqual(_resolve_community_basis(auto, ["sbm_assortative", "labelgroup3"], flagged), "labelgroup3")
        self.assertEqual(_resolve_community_basis(auto, ["sbm_assortative", "labelgroup3"]), "sbm_assortative")
        (explicit,) = parse_measures(["MODULEROLE(basis=SBM_ASSORTATIVE)"])
        self.assertEqual(_resolve_community_basis(explicit, ["sbm_assortative"], flagged), "sbm_assortative")

    def _consensus(self, tokens: list[str]) -> tuple[dict, str, list]:
        graph = two_blocs_and_leftovers()
        for node in graph:
            graph.nodes[node]["data"] = {}
        channel_dict = {node: {"data": graph.nodes[node]["data"]} for node in graph}
        strategies = parse_strategies(tokens)
        command = Command()
        out = io.StringIO()
        command.stdout = OutputWrapper(out)
        fits: dict = {}
        options = {"community_palette": "viridis", "community_palette_reversed": False, "community_backbone_alpha": 0.0}
        not_communities = {
            "modularity_fitted": -0.1,
            "groups_compared": 2,
            "groups_not_cohesive": 2,
            "assortative": False,
        }
        with mock.patch.object(community, "_cohesion_reading", return_value=not_communities):
            command._compute_communities(graph, channel_dict, [], strategies, options, fits_out=fits)
        return fits, out.getvalue(), strategies

    def test_a_result_without_communities_is_no_vote_in_the_consensus(self) -> None:
        if not HAS_GRAPH_TOOL:
            self.skipTest("graph-tool not installed")
        fits, log, strategies = self._consensus(["LEIDEN", "LEIDEN_DIRECTED", "SBM_ASSORTATIVE", "CONSENSUS"])
        self.assertEqual(fits[strategies[3].key]["inputs_left_out"], [strategies[2].label])
        self.assertIn("(from 2 partitions)", log)
        self.assertIn(f"{strategies[2].label} left out", log)
        self.assertIn("fewer ties inside", log)

    def test_it_stays_when_fewer_than_two_other_inputs_remain(self) -> None:
        if not HAS_GRAPH_TOOL:
            self.skipTest("graph-tool not installed")
        fits, log, strategies = self._consensus(["LEIDEN", "SBM_ASSORTATIVE", "CONSENSUS"])
        self.assertNotIn("inputs_left_out", fits[strategies[2].key])
        self.assertIn("(from 2 partitions)", log)
        self.assertIn("counts all the same", log)


class RobustnessPartitionTests(TestCase):
    """The group a detector puts its channels without a tie in is no community: no block of a ban wave."""

    def _partitions(self, token: str, community_map: dict) -> dict:
        (instance,) = parse_strategies([token])
        partitions = Command._robustness_partitions(
            [instance], {instance.key: (community_map, {})}, two_blocs_and_leftovers()
        )
        return partitions.get(instance.key, {})

    def test_the_group_without_ties_is_left_out_of_a_detected_partition(self) -> None:
        detected = dict.fromkeys("abc", 1) | dict.fromkeys("def", 2) | dict.fromkeys(TIE_LESS, 3)
        partition = self._partitions("LEIDEN", detected)
        self.assertEqual(set(partition), set("abcdef"))
        self.assertEqual(set(partition.values()), {1, 2})
        rows = robustness.ban_wave_rows(two_blocs_and_leftovers(), partition, {})
        self.assertEqual({row["community"] for row in rows}, {"1", "2"})

    def test_a_label_group_keeps_every_channel_that_holds_a_label(self) -> None:
        labelled = dict.fromkeys("abc", 1) | dict.fromkeys("def", 2) | dict.fromkeys(TIE_LESS, 3)
        self.assertEqual(set(self._partitions("LABELGROUP1", labelled)), set(labelled))

    def test_a_partition_of_one_community_and_the_group_without_ties_is_no_partition(self) -> None:
        one = dict.fromkeys("abcdef", 1) | dict.fromkeys(TIE_LESS, 2)
        self.assertEqual(self._partitions("LEIDEN", one), {})


class ModuleRoleEdgeTests(TestCase):
    def test_no_role_without_a_neighbour_in_any_community(self) -> None:
        # Under a label group, x cites only channels that hold no label; y and z cite each other.
        graph = nx.DiGraph()
        graph.add_edges_from([("x", "d1"), ("x", "d2"), ("x", "d3"), ("y", "z"), ("z", "y")])
        for node in "xyz":
            graph.nodes[node]["data"] = {"communities": {"labelgroup1": "1-lg"}}
        graph_data: dict = {"nodes": [{"id": node} for node in graph], "edges": []}
        apply_module_role(graph_data, graph, "labelgroup1")
        by_id = {node["id"]: node for node in graph_data["nodes"]}
        self.assertIsNotNone(by_id["x"]["within_module_z"])
        self.assertIsNone(by_id["x"]["participation"])
        self.assertIsNone(by_id["x"]["participation_weighted"])
        self.assertIsNone(by_id["x"]["module_role"])
        self.assertEqual((by_id["y"]["participation"], by_id["y"]["module_role"]), (0.0, "Ultra-peripheral"))

    def test_participation_is_undefined_not_zero_there(self) -> None:
        graph = nx.DiGraph([("x", "d1"), ("y", "z")])
        participation = compute_neighbour_community_participation(graph, {"x": 1, "y": 1, "z": 1})
        self.assertIsNone(participation["x"])
        self.assertEqual(participation["y"], 0.0)

    def test_a_value_on_a_threshold_keeps_its_side(self) -> None:
        # v's 30 neighbours split 17 / 6 / 3 / 2 / 2 over five communities: P = 1 − 342/900 = 0.62 exactly, which
        # floating point computes as 0.6200000000000001. At most 0.62 is "Peripheral".
        graph = nx.DiGraph()
        module = {"v": "1"}
        for community_id, size in (("1", 17), ("2", 6), ("3", 3), ("4", 2), ("5", 2)):
            for index in range(size):
                neighbour = f"n{community_id}_{index}"
                module[neighbour] = community_id
                graph.add_edge("v", neighbour)
        own = [node for node, community_id in module.items() if community_id == "1" and node != "v"]
        # v's own community is a clique, so everybody there has v's within-module degree: z = 0, not a hub.
        graph.add_edges_from((s, t) for s in own for t in own if s < t)
        for node, community_id in module.items():
            graph.nodes[node]["data"] = {"communities": {"leiden": community_id}}
        graph_data: dict = {"nodes": [{"id": node} for node in graph], "edges": []}
        apply_module_role(graph_data, graph, "leiden")
        v = next(node for node in graph_data["nodes"] if node["id"] == "v")
        self.assertEqual((v["within_module_z"], v["participation"], v["module_role"]), (0.0, 0.62, "Peripheral"))

    def test_a_graph_of_one_channel_has_no_degree_centrality(self) -> None:
        graph = nx.DiGraph()
        graph.add_edge("a", "a")
        graph_data: dict = {"nodes": [{"id": "a"}], "edges": []}
        apply_in_degree_centrality(graph_data, graph)
        apply_out_degree_centrality(graph_data, graph)
        self.assertEqual(graph_data["nodes"][0]["in_degree_centrality"], 0.0)
        self.assertEqual(graph_data["nodes"][0]["out_degree_centrality"], 0.0)


def bridged_groups() -> tuple[nx.DiGraph, dict]:
    """Two groups of four channels, each a ring, joined by the ties of ``a1`` to ``b1`` and ``b2``; ``lone``
    cites nobody. Returns the graph, its node data carrying the two groups as partition ``basis``, and the map."""
    graph = nx.DiGraph()
    groups = {"1": ["a1", "a2", "a3", "a4"], "2": ["b1", "b2", "b3", "b4"]}
    for members in groups.values():
        for source, target in zip(members, members[1:] + members[:1], strict=True):
            graph.add_edge(source, target, weight=1.0)
    graph.add_edge("a1", "b1", weight=1.0)
    graph.add_edge("b2", "a1", weight=1.0)
    graph.add_node("lone")
    partition = {node: group for group, members in groups.items() for node in members} | {"lone": "1"}
    for node, group in partition.items():
        graph.nodes[node]["data"] = {"communities": {"basis": group}}
    return graph, partition


def role_rows(graph: nx.DiGraph, key: str = "basis", **kwargs) -> tuple[dict, list]:
    graph_data: dict = {"nodes": [{"id": node} for node in graph], "edges": []}
    labels = apply_module_role(graph_data, graph, key, **kwargs)
    return {node["id"]: node for node in graph_data["nodes"]}, labels


class RoleFirmnessTests(TestCase):
    """What a role rests on: the inside share, the other fits of the basis, any one neighbour."""

    def test_the_detectors_leave_their_other_fits_on_the_graph(self) -> None:
        graph = two_blocs_and_leftovers()
        channel_dict = {node: {"data": {}} for node in graph}
        stability, fit = community.AssignmentStability(), {}
        with mock.patch.object(community, "LEIDEN_RUNS", 5):
            community.detect_leiden(graph, "viridis", diagnostics_out=fit, stability_out=stability)
        community.write_assignment_stability(graph, channel_dict, "leiden", stability, fit)
        fits = fit_partitions(graph, "leiden")
        self.assertEqual(len(fits), 4)  # every fit but the reported one
        self.assertTrue(all(sorted(partition) == list("abcdef") for partition in fits))  # the channels with a tie
        self.assertEqual(fit_partitions(graph, "kcore"), [])

    def test_the_temporal_detector_leaves_each_period_its_fits(self) -> None:
        periods = {"2023": two_blocs_and_leftovers(), "2024": two_blocs_and_leftovers()}
        stability: dict = {}
        with mock.patch.object(community, "LEIDEN_RUNS", 4):
            community.detect_leiden_temporal(periods, "viridis", 0.5, 1.0, stability_out=stability)
        for key, graph in periods.items():
            self.assertEqual(sorted(stability[key].fit_nodes), sorted(graph), key)
            self.assertEqual([len(labels) for labels in stability[key].fits], [len(graph)] * 3, key)

    def test_role_stability_is_the_share_of_the_fits_giving_the_role(self) -> None:
        graph, partition = bridged_groups()
        tied = [node for node in partition if node != "lone"]
        same = [partition[node] for node in tied]
        renamed = ["x" if group == "1" else "y" for group in same]  # the reported partition under other labels
        merged = ["one"] * len(tied)  # a fit that sees a single group: nobody bridges anything
        graph.graph[COMMUNITY_FITS_KEY] = {"basis": {"nodes": tied, "fits": [same, renamed, renamed, merged]}}
        rows, labels = role_rows(graph)
        self.assertIn(("role_stability", "Role stability"), labels)
        # a1 has two neighbours in each group: Peripheral, and Ultra-peripheral in the merged fit.
        self.assertEqual((rows["a1"]["module_role"], rows["a1"]["role_stability"]), ("Peripheral", 0.75))
        # a3 has both its neighbours inside under every fit.
        self.assertEqual((rows["a3"]["module_role"], rows["a3"]["role_stability"]), ("Ultra-peripheral", 1.0))
        self.assertIsNone(rows["lone"]["role_stability"])

    def test_a_channel_outside_the_fits_keeps_its_reported_group(self) -> None:
        # b2 was not among the channels the fits were compared on (no tie in the graph the detection ran on):
        # under each fit it stays where it is reported, so a1's two neighbours of group 2 fall in two groups.
        graph, partition = bridged_groups()
        tied = [node for node in partition if node not in ("lone", "b2")]
        graph.graph[COMMUNITY_FITS_KEY] = {"basis": {"nodes": tied, "fits": [[partition[node] for node in tied]]}}
        rows, _labels = role_rows(graph)
        self.assertEqual(rows["a3"]["role_stability"], 1.0)
        self.assertEqual(rows["a1"]["role_stability"], 0.0)  # 2 / 1 / 1 over three groups: P = 0.625, a Connector

    def test_no_stability_column_without_fits(self) -> None:
        graph, _partition = bridged_groups()
        rows, labels = role_rows(graph)
        self.assertEqual(
            [key for key, _label in labels],
            ["within_module_z", "participation", "participation_weighted", "inside_share", "role_leave_one_out"],
        )
        self.assertNotIn("role_stability", rows["a1"])
        self.assertNotIn("inside_share_q", rows["a1"])

    def test_one_neighbour_less_is_the_tie_removed_from_the_graph(self) -> None:
        # Against the definition itself: take the tie out of the graph, read the role again.
        for seed in range(6):
            graph = nx.relabel_nodes(nx.gnm_random_graph(40, 110, seed=seed, directed=True), str)
            graph.add_edge("0", "leaf")  # a channel with a single neighbour
            rng = np.random.default_rng(seed)
            partition = {node: str(rng.integers(0, 4)) for node in graph}
            for node in ("3", "7"):
                del partition[node]  # channels holding no group
            graph.graph["dead_leaves"] = frozenset({"5"})
            for node, group in partition.items():
                graph.nodes[node]["data"] = {"communities": {"basis": group}}
            rows, _labels = role_rows(graph)
            censored = frozenset({"5"})
            for node, row in rows.items():
                if row["module_role"] is None:
                    self.assertIsNone(row["role_leave_one_out"], (seed, node))
                    continue
                neighbours = centrality._neighbour_map(graph)[node]
                kept = 0
                for neighbour in neighbours:
                    without = graph.copy()
                    without.remove_edges_from([(node, neighbour), (neighbour, node)])
                    roles = centrality._standings(centrality._neighbour_map(without), partition, censored).roles
                    kept += roles.get(node) == row["module_role"]
                self.assertEqual(row["role_leave_one_out"], round(kept / len(neighbours), 4), (seed, node))
            self.assertEqual(rows["leaf"]["role_leave_one_out"], 0.0)

    def test_the_inside_share_says_where_the_neighbours_are(self) -> None:
        graph, _partition = bridged_groups()
        rows, _labels = role_rows(graph)
        self.assertEqual(rows["a1"]["inside_share"], 0.5)  # a2, a4 inside; b1, b2 outside
        self.assertEqual(rows["a3"]["inside_share"], 1.0)
        self.assertIsNone(rows["lone"]["inside_share"])
        # All the neighbours in one group that is not the channel's own: P = 0, and nothing inside.
        graph.nodes["a3"]["data"]["communities"]["basis"] = "3"
        rows, _labels = role_rows(graph)
        self.assertEqual((rows["a3"]["participation"], rows["a3"]["inside_share"]), (0.0, 0.0))
        self.assertEqual(rows["a3"]["module_role"], "Ultra-peripheral")

    def test_a_label_group_is_tested_against_the_composition(self) -> None:
        from scipy.stats import hypergeom

        graph, partition = bridged_groups()
        rows, labels = role_rows(graph, composition_test=True)
        self.assertEqual(
            [key for key, _label in labels][3:6], ["inside_share", "inside_share_expected", "inside_share_q"]
        )
        # Nine channels hold a label; a3's group has five (lone included), so four of the other eight share it.
        self.assertEqual(rows["a3"]["inside_share_expected"], 0.5)
        self.assertEqual(rows["b3"]["inside_share_expected"], round(3 / 8, 4))
        # a3: both its neighbours inside. One tail is 6/28, the other 1: doubled, then corrected over 8 channels.
        self.assertAlmostEqual(float(hypergeom.sf(1, 8, 4, 2)), 6 / 28)
        p_values = {}
        for node in rows:
            if node == "lone":
                continue
            same = sum(1 for other in partition if partition[other] == partition[node]) - 1
            neighbours = centrality._neighbour_map(graph)[node]
            inside = sum(1 for other in neighbours if partition[other] == partition[node])
            upper = hypergeom.sf(inside - 1, 8, same, len(neighbours))
            lower = hypergeom.cdf(inside, 8, same, len(neighbours))
            p_values[node] = min(1.0, 2 * min(upper, lower))
        expected = dict(zip(p_values, bh_adjust(list(p_values.values())), strict=True))
        for node, q in expected.items():
            self.assertAlmostEqual(rows[node]["inside_share_q"], q, msg=node)
        self.assertIsNone(rows["lone"]["inside_share_q"])

    def test_a_dead_leaf_has_no_role_and_stays_out_of_its_group_statistics(self) -> None:
        graph, _partition = bridged_groups()
        graph.add_edge("a1", "a3", weight=1.0)  # a1 and a3 now have three neighbours inside, a2 and a4 two
        rows, _labels = role_rows(graph)
        before = rows["a2"]["within_module_z"]
        graph.graph["dead_leaves"] = frozenset({"a3"})
        rows, _labels = role_rows(graph)
        for key in ("within_module_z", "participation", "inside_share", "role_leave_one_out", "module_role"):
            self.assertIsNone(rows["a3"][key], key)
        # It is still a neighbour of a2 and a4, but its own degree no longer enters the group's mean and SD.
        self.assertEqual(rows["a2"]["inside_share"], 1.0)
        self.assertNotEqual(rows["a2"]["within_module_z"], before)
        self.assertIn("MODULEROLE", centrality._DEAD_LEAF_CENSORED_MEASURES)

    def test_the_summary_counts_the_roles_and_the_firm_ones(self) -> None:
        graph, partition = bridged_groups()
        tied = [node for node in partition if node != "lone"]
        same = [partition[node] for node in tied]
        graph.graph[COMMUNITY_FITS_KEY] = {"basis": {"nodes": tied, "fits": [same, same, same, ["one"] * len(tied)]}}
        summary: dict = {}
        rows, _labels = role_rows(graph, summary_out=summary, composition_test=True)
        self.assertEqual((summary["channels"], summary["fits"], summary["firm_at"]), (8, 4, 0.75))
        counted = {role: sum(1 for row in rows.values() if row["module_role"] == role) for role in summary["roles"]}
        self.assertEqual({role: entry["channels"] for role, entry in summary["roles"].items()}, counted)
        firm = sum(
            1
            for row in rows.values()
            if row["module_role"] and row["role_leave_one_out"] == 1.0 and row["role_stability"] >= 0.75
        )
        self.assertEqual(summary["firm"], firm)
        self.assertEqual(summary["firm"], sum(entry["firm"] for entry in summary["roles"].values()))
        self.assertEqual(summary["inside_share"]["tested"], 8)
        self.assertEqual(centrality.ROLE_FIRM_STABILITY, community.SETTLED_STABILITY)

    def test_the_new_columns_keep_their_names_under_a_basis(self) -> None:
        for base in ("inside_share", "inside_share_expected", "inside_share_q", "role_stability", "role_leave_one_out"):
            self.assertEqual(canonical_measure_key(f"{base}_basis_labelgroup2"), base)

    def test_the_command_tests_a_label_group_only_and_records_the_roles(self) -> None:
        graph, _partition = bridged_groups()
        for data in dict(graph.nodes(data="data")).values():
            data["communities"]["labelgroup7"] = data["communities"]["basis"]
        graph_data: dict = {"nodes": [{"id": node} for node in graph], "edges": []}
        channel_dict = {node: {"data": graph.nodes[node]["data"]} for node in graph}
        out, notes, roles = io.StringIO(), {}, {}
        strategies = [mock.Mock(key="basis", label="Basis"), mock.Mock(key="labelgroup7", label="Guild")]
        with mock.patch.object(measures_module, "apply_base_node_measures", return_value=[]):
            Command(stdout=out)._compute_measures(
                graph,
                graph_data,
                channel_dict,
                parse_measures(["MODULEROLE(basis=LABELGROUP7)"]),
                None,
                None,
                False,
                False,
                strategy_instances=strategies,
                notes_out=notes,
                roles_out=roles,
            )
        self.assertEqual(list(roles), ["MODULEROLE(basis=LABELGROUP7)"])
        self.assertIn("inside_share", roles["MODULEROLE(basis=LABELGROUP7)"])
        self.assertIn("roles firm (the same without any one neighbour)", out.getvalue())
        self.assertIn("inside share above the composition's for", notes["MODULEROLE(basis=LABELGROUP7)"])
        node = next(node for node in graph_data["nodes"] if node["id"] == "a1")
        self.assertIn("inside_share_q_basis_labelgroup7", node)
        self.assertIn("role_leave_one_out_basis_labelgroup7", node)


class CopiedPostTests(TestCase):
    """A re-posted album is one re-post, and an image keeps its first channel when that channel has no tie."""

    def setUp(self) -> None:
        self.label = make_label("Org", color="#ff0000")
        self.first = make_channel(label=self.label, telegram_id=1, title="First")
        self.second = make_channel(label=self.label, telegram_id=2, title="Second")
        self.t0 = datetime.datetime(2024, 3, 1, 12, tzinfo=UTC)
        self._next_id = 10

    def _message(self, channel, date, **fields) -> Message:
        self._next_id += 1
        return Message.objects.create(telegram_id=self._next_id, channel=channel, date=date, **fields)

    def _measures(self, graph, channel_dict, tokens, **kwargs) -> dict:
        graph_data = exporter.build_graph_data(graph, {})
        instances = parse_measures(tokens, defaults={"DIFFUSIONLAG": {"window": 30}})
        Command(stdout=io.StringIO())._compute_measures(
            graph, graph_data, channel_dict, instances, None, None, False, False, strategy_instances=[], **kwargs
        )
        return {node["id"]: node for node in graph_data["nodes"]}

    def test_an_album_whose_caption_and_picture_are_two_messages_is_one_re_post(self) -> None:
        caption = "the quick brown fox jumps over the lazy dog near the river bank today at noon"
        later = self.t0 + datetime.timedelta(hours=6)
        for channel, date, album, video in ((self.first, self.t0, 100, 9001), (self.second, later, 200, 9002)):
            MessageVideo.objects.create(
                message=self._message(channel, date, message=caption, grouped_id=album), telegram_id=video
            )
            MessagePicture.objects.create(message=self._message(channel, date, grouped_id=album), telegram_id=777)
        self._message(self.first, self.t0, forwarded_from=self.second, fwd_from_date=self.t0)
        graph, channel_dict, _edges, _qs = build_graph(
            include_near_copies=True, include_image_copies=True, image_copy_distance=0
        )
        self.assertEqual((len(graph.graph["near_copies"]), len(graph.graph["image_copies"])), (1, 1))
        self.assertNotEqual(graph.graph["near_copies"][0].copy_id, graph.graph["image_copies"][0].copy_id)
        second = channel_dict[str(self.second.pk)]
        self.assertEqual(second["data"]["citing_messages"], 1)
        nodes = self._measures(graph, channel_dict, ["AMPLIFICATION", "DIFFUSIONLAG"])
        self.assertEqual(nodes[str(self.first.pk)]["amplification_factor"], round(1 / 3, 4))
        self.assertEqual(nodes[str(self.second.pk)]["diffusion_lag_window_30"], 6.0)

    def test_a_copied_album_citing_in_its_caption_is_one_citing_message(self) -> None:
        later = self.t0 + datetime.timedelta(hours=6)
        MessagePicture.objects.create(message=self._message(self.first, self.t0), telegram_id=777)
        caption = self._message(self.second, later, message="see t.me/First", grouped_id=200)
        MessageVideo.objects.create(message=caption, telegram_id=9002)
        caption.references.add(self.first)
        MessagePicture.objects.create(message=self._message(self.second, later, grouped_id=200), telegram_id=777)
        _graph, channel_dict, _edges, _qs = build_graph(include_image_copies=True, image_copy_distance=0)
        self.assertEqual(channel_dict[str(self.second.pk)]["data"]["citing_messages"], 1)

    def test_visual_originality_is_the_same_with_image_copy_edges_on_or_off(self) -> None:
        start = datetime.date(2024, 1, 1)
        citing = make_channel(label=self.label, telegram_id=3, title="Citing", attribution_start=start)
        cited = make_channel(label=self.label, telegram_id=4, title="Cited", attribution_start=start)
        outside = make_channel(telegram_id=5, title="Outside", environment_depth=1)
        MessagePicture.objects.create(message=self._message(outside, self.t0), telegram_id=555)
        copied = self._message(citing, self.t0 + datetime.timedelta(hours=3))
        MessagePicture.objects.create(message=copied, telegram_id=555)
        MessagePicture.objects.create(
            message=self._message(citing, self.t0 + datetime.timedelta(hours=4)), telegram_id=556
        )
        self._message(citing, self.t0, forwarded_from=cited, fwd_from_date=self.t0)
        values = []
        for edges_on in (False, True):
            graph, channel_dict, _edges, _qs = build_graph(
                environment_depth=1, include_image_copies=edges_on, image_copy_distance=6
            )
            self.assertEqual(str(outside.pk) in graph, edges_on)  # without the edge it has no tie and is swept
            nodes = self._measures(graph, channel_dict, ["VISUALORIGINALITY"], environment_depth=1)
            values.append(nodes[str(citing.pk)]["visual_originality"])
        self.assertEqual(values, [0.5, 0.5])


class UptakeLagTests(TestCase):
    """The uptake lag times a channel's posts: how long the other channels take to forward them."""

    def setUp(self) -> None:
        label = make_label("Org", color="#ff0000")
        self.source = make_channel(label=label, telegram_id=1, title="Source")
        self.early = make_channel(label=label, telegram_id=2, title="Early")
        self.late = make_channel(label=label, telegram_id=3, title="Late")
        self.t0 = datetime.datetime(2024, 3, 1, 12, tzinfo=UTC)
        self._next_id = 10

    def _message(self, channel, date, **fields) -> Message:
        self._next_id += 1
        return Message.objects.create(telegram_id=self._next_id, channel=channel, date=date, **fields)

    def _forward(self, channel, posted, hours) -> Message:
        """``channel`` forwards a post the source made at ``posted``, ``hours`` later."""
        return self._message(
            channel, posted + datetime.timedelta(hours=hours), forwarded_from=self.source, fwd_from_date=posted
        )

    def _last_day(self, days) -> None:
        """A post of the source ``days`` after ``t0``: the last day the analysis has a message of."""
        self._message(self.source, self.t0 + datetime.timedelta(days=days), message="the last post in the data")

    def _uptake(self, **kwargs) -> dict:
        graph, channel_dict, _edges, _qs = build_graph(
            start_date=kwargs.get("start_date"), end_date=kwargs.get("end_date")
        )
        graph_data = exporter.build_graph_data(graph, {})
        self.cohort: dict = {}
        measures_module.apply_uptake_lag(graph_data, graph, channel_dict, cohort_out=self.cohort, **kwargs)
        measures_module.apply_diffusion_lag(
            graph_data, graph, channel_dict, **{k: v for k, v in kwargs.items() if k != "window_days"}
        )
        return {node["id"]: node for node in graph_data["nodes"]}

    def test_the_lag_goes_to_the_channel_that_wrote_the_post(self) -> None:
        self._forward(self.early, self.t0, 6)
        self._forward(self.late, self.t0, 10)
        self._last_day(60)
        nodes = self._uptake()
        self.assertEqual(nodes[str(self.source.pk)]["uptake_lag"], 8.0)  # the median of 6 and 10 hours
        self.assertEqual(nodes[str(self.source.pk)]["uptake_forwards"], 2)
        self.assertIsNone(nodes[str(self.early.pk)]["uptake_lag"])  # nobody forwarded its posts
        self.assertEqual(nodes[str(self.early.pk)]["uptake_forwards"], 0)
        self.assertEqual(nodes[str(self.early.pk)]["diffusion_lag"], 6.0)  # the same forward, read from its side
        self.assertIsNone(nodes[str(self.source.pk)]["diffusion_lag"])
        self.assertEqual(self.cohort["channels"], 1)

    def test_a_post_of_the_last_days_has_not_had_its_window(self) -> None:
        # The data stop 40 days after t0. A post made 30 days before that has had its 30 days; one made
        # 10 days before has not: it could only show a short lag, and is left out.
        self._forward(self.early, self.t0, 50)
        recent = self.t0 + datetime.timedelta(days=30)
        self._forward(self.late, recent, 1)
        self._last_day(40)
        nodes = self._uptake()
        self.assertEqual(nodes[str(self.source.pk)]["uptake_lag"], 50.0)
        self.assertEqual((self.cohort["from"], self.cohort["until"], self.cohort["empty"]), (None, "2024-03-11", False))
        # A week is short enough for both posts to have had it: the median of 50 hours and 1.
        self.assertEqual(self._uptake(window_days=7)[str(self.source.pk)]["uptake_lag"], 25.5)
        self.assertEqual(self.cohort["until"], "2024-04-03")

    def test_without_a_window_a_forward_of_an_old_post_counts(self) -> None:
        self._forward(self.early, self.t0, 2)
        self._forward(self.late, self.t0, 24 * 400)
        nodes = self._uptake(window_days=0)
        self.assertEqual(nodes[str(self.source.pk)]["uptake_lag"], (2 + 24 * 400) / 2)
        self.assertEqual((self.cohort["from"], self.cohort["until"]), (None, None))
        self.assertEqual(self._uptake()[str(self.source.pk)]["uptake_lag"], 2.0)  # 400 days is past the 30

    def test_a_post_made_before_the_dates_is_left_out(self) -> None:
        # Forwarded inside the dates, but made before them: its early forwards are not in the data.
        before = self.t0 - datetime.timedelta(days=5)
        self._forward(self.early, before, 24 * 6)
        self._forward(self.late, self.t0, 4)
        self._last_day(60)
        start = self.t0.date()
        nodes = self._uptake(start_date=start, end_date=start + datetime.timedelta(days=60))
        self.assertEqual(nodes[str(self.source.pk)]["uptake_lag"], 4.0)
        self.assertEqual((self.cohort["from"], self.cohort["until"]), ("2024-03-01", "2024-03-31"))

    def test_a_window_longer_than_the_dates_follows_no_post(self) -> None:
        self._forward(self.early, self.t0, 4)
        self._last_day(2)
        start = self.t0.date()
        nodes = self._uptake(start_date=start, end_date=start + datetime.timedelta(days=9))
        self.assertIsNone(nodes[str(self.source.pk)]["uptake_lag"])
        self.assertTrue(self.cohort["empty"])

    def test_a_channel_forwarding_its_own_post_is_not_uptake(self) -> None:
        self._forward(self.source, self.t0, 3)
        self._forward(self.early, self.t0, 5)
        self._last_day(60)
        self.assertEqual(self._uptake()[str(self.source.pk)]["uptake_lag"], 5.0)

    def test_the_command_names_the_column_by_its_window_and_says_which_posts_it_followed(self) -> None:
        self._forward(self.early, self.t0, 6)
        self._last_day(60)
        graph, channel_dict, _edges, _qs = build_graph()
        graph_data = exporter.build_graph_data(graph, {})
        instances = parse_measures(["UPTAKELAG", "UPTAKELAG(window=0)"], defaults={"UPTAKELAG": {"window": 30}})
        notes: dict[str, str] = {}
        out = io.StringIO()
        labels = Command(stdout=out)._compute_measures(
            graph, graph_data, channel_dict, instances, None, None, False, False, strategy_instances=[], notes_out=notes
        )
        labels = dict(labels)
        source = next(node for node in graph_data["nodes"] if node["id"] == str(self.source.pk))
        self.assertEqual((source["uptake_lag_window_30"], source["uptake_lag_window_0"]), (6.0, 6.0))
        self.assertEqual(labels["uptake_lag_window_30"], "Uptake lag (h) (window=30)")
        self.assertEqual(labels["uptake_forwards_window_0"], "Forwards timed (window=0)")
        self.assertEqual(source["uptake_forwards_window_30"], 1)
        self.assertEqual(
            notes,
            {"UPTAKELAG(window=30)": "posts made up to 2024-03-31, each followed for 30 days; a value for 1 channel"},
        )
        self.assertIn("uptake lag (window=30) … posts made up to 2024-03-31", out.getvalue())

    def test_the_command_warns_when_the_window_does_not_fit_in_the_dates(self) -> None:
        self._forward(self.early, self.t0, 6)
        self._last_day(2)
        start = self.t0.date()
        end = start + datetime.timedelta(days=9)
        graph, channel_dict, _edges, _qs = build_graph(start_date=start, end_date=end)
        graph_data = exporter.build_graph_data(graph, {})
        out = io.StringIO()
        instances = parse_measures(["UPTAKELAG"])
        Command(stdout=out)._compute_measures(
            graph, graph_data, channel_dict, instances, start, end, False, False, strategy_instances=[]
        )
        self.assertIn("no post has 30 days left inside the analysis dates: use a shorter window", out.getvalue())

    def test_it_is_a_parameterised_measure_like_the_diffusion_lag(self) -> None:
        (instance,) = parse_measures(["UPTAKELAG"], defaults={"UPTAKELAG": {"window": 45}})
        self.assertEqual(instance.token(), "UPTAKELAG(window=45)")
        self.assertEqual(canonical_measure_key("uptake_lag_window_7"), "uptake_lag")
        self.assertEqual(canonical_measure_key("uptake_forwards_window_7"), "uptake_forwards")
        self.assertIn("UPTAKELAG", [i.measure for i in parse_measures(["ALL"])])
        # It times what others do with a channel's posts, not what the channel does: no behavioural feature.
        self.assertNotIn("uptake_lag", BEHAVIOURAL_MEASURE_KEYS)


class OptionCheckTests(TestCase):
    def test_a_parameter_must_be_a_finite_number(self) -> None:
        for token in ("LEIDEN_CPM(resolution=nan)", "LEIDEN_CPM(resolution=inf)", "CONSENSUS(threshold=nan)"):
            with self.subTest(token), self.assertRaisesRegex(ValueError, "finite"):
                parse_strategies([token])

    def test_a_default_from_the_command_meets_the_same_range(self) -> None:
        with self.assertRaisesRegex(ValueError, "below the minimum"):
            parse_measures(["DIFFUSIONLAG"], defaults={"DIFFUSIONLAG": {"window": -5}})
        (instance,) = parse_measures(["DIFFUSIONLAG"], defaults={"DIFFUSIONLAG": {"window": 45}})
        self.assertEqual(instance.params_dict["window"], 45)

    def test_a_module_role_can_name_one_instance_of_a_repeated_strategy(self) -> None:
        strategies = parse_strategies(["LEIDEN_CPM(resolution=0.01)", "LEIDEN_CPM(resolution=0.05)"])
        (role,) = parse_measures(["MODULEROLE(basis=LEIDEN_CPM_RESOLUTION_0_05)"])
        Command()._validate_settings(strategies, [role], [], ["CHANNEL"], "PARTIAL_REFERENCES", [])
        self.assertEqual(_resolve_community_basis(role, [s.key for s in strategies]), "leiden_cpm_resolution_0_05")
        (missing,) = parse_measures(["MODULEROLE(basis=LEIDEN_CPM_RESOLUTION_0_09)"])
        with self.assertRaisesRegex(CommandError, "not in --community-strategies"):
            Command()._validate_settings(strategies, [missing], [], ["CHANNEL"], "PARTIAL_REFERENCES", [])
        self.assertTrue(community.is_selected_basis("LEIDEN_CPM", strategies))
        self.assertFalse(community.is_selected_basis("LEIDEN", strategies))

    def test_the_behavioural_matrix_is_refused_without_a_measure_of_behaviour(self) -> None:
        from network.community_stats import BEHAVIOURAL_VOLUME_KEYS

        # The measures of behaviour and the two volumes are the matrix's features, and nothing else is.
        features = set(measures_module.BEHAVIOUR_MEASURES.values()) | BEHAVIOURAL_VOLUME_KEYS
        self.assertEqual(features, BEHAVIOURAL_MEASURE_KEYS)
        self.assertLessEqual(set(measures_module.BEHAVIOUR_MEASURES), measures_module.VALID_MEASURES)
        strategies = parse_strategies(["LEIDEN"])

        def validate(tokens: list[str], **asked: bool) -> None:
            Command()._validate_settings(strategies, parse_measures(tokens), [], ["CHANNEL"], "", [], **asked)

        for tokens in ([], ["PAGERANK", "UPTAKELAG"]):
            with self.subTest(tokens=tokens), self.assertRaisesRegex(CommandError, "--behavioural-equivalence"):
                validate(tokens, do_behavioural_equivalence=True)
        for tokens in (["VISUALORIGINALITY"], ["PAGERANK", "DIFFUSIONLAG(window=7)"], ["ALL"]):
            validate(tokens, do_behavioural_equivalence=True)
        validate(["PAGERANK"])  # not asked for: nothing to check

    def test_counts_cannot_be_modelled_on_shares(self) -> None:
        strategies = parse_strategies(["SBM(weights=POISSON)"])
        for weighting in ("PARTIAL_REFERENCES", "PARTIAL_MESSAGES"):
            with self.subTest(weighting), self.assertRaisesRegex(CommandError, "counts"):
                Command()._validate_settings(strategies, [], [], ["CHANNEL"], weighting, [])
        for weighting in ("TOTAL", "NONE"):
            self.assertIsNone(community.sbm_weights_error(strategies, weighting))
        self.assertIsNone(
            community.sbm_weights_error(parse_strategies(["SBM(weights=EXPONENTIAL)"]), "PARTIAL_REFERENCES")
        )

    def _resolve(self, *argv: str):
        command = Command()
        command.stdout = OutputWrapper(io.StringIO())
        options = vars(command.create_parser("manage.py", "structural_analysis").parse_args(list(argv)))
        return command._resolve_options(options)

    def test_a_number_no_analysis_can_run_with_is_refused_before_anything_is_built(self) -> None:
        # Each was clamped in silence, or stopped the run after the graph was built.
        refused = {
            ("--dominance-min-events", "0"): "at least 1",
            ("--dominance-permutations", "-5"): "zero .* or positive",
            ("--mrqap-permutations", "-1"): "zero .* or positive",
            ("--vacancy-months-before", "0"): "at least 1 month",
            ("--vacancy-months-after", "-2"): "at least 1 month",
            ("--vacancy-max-candidates", "0"): "at least 1",
            ("--robustness-runs", "0"): "at least 1",
            ("--robustness-null", "-1"): "zero .* or positive",
            ("--robustness-sample", "0"): "at least 1",
            ("--robustness-seed", "-1"): "zero or positive",
            ("--robustness-alpha", "1.5"): "between 0 .* and 1",
            ("--event-window-weeks", "4"): "at least 8",
            ("--interest-window-days", "-1"): "zero .* or positive",
            ("--community-distribution-threshold", "101"): "from 0 to 100",
            ("--fa2-iterations", "abc"): "positive whole number",
            ("--fa2-iterations", "0x"): "positive whole number",
            ("--fa2-iterations", "-5"): "positive whole number",
            ("--fa2-iterations", "2.5"): "positive whole number",
        }
        for (flag, value), message in refused.items():
            with (
                self.subTest(flag=flag, value=value),
                self.assertRaisesRegex(CommandError, f"{flag} must be .*{message}"),
            ):
                self._resolve(flag, value)

    def test_the_values_that_switch_a_part_off_are_accepted(self) -> None:
        resolved = self._resolve(
            "--dominance-permutations", "0", "--mrqap-permutations", "0", "--robustness-null", "0",
            "--robustness-alpha", "0", "--interest-window-days", "0", "--fa2-iterations", "2.5x",
            "--event-window-weeks", "8", "--community-distribution-threshold", "100",
        )  # fmt: skip
        self.assertEqual(
            (resolved.robustness_null, resolved.robustness_alpha, resolved.fa2_iterations), (0, 0.0, "2.5x")
        )
        self.assertEqual(self._resolve("--fa2-iterations", "5000").fa2_iterations, "5000")

    def test_an_end_date_before_the_start_date_is_refused(self) -> None:
        with self.assertRaisesRegex(CommandError, "--enddate .2023-01-01. is before --startdate .2024-01-01."):
            self._resolve("--startdate", "2024-01-01", "--enddate", "2023-01-01")
        resolved = self._resolve("--startdate", "2024-01-01", "--enddate", "2024-01-01")
        self.assertEqual(resolved.start_date, resolved.end_date)

    def test_a_tiny_resolution_reads_as_written(self) -> None:
        (instance,) = parse_strategies(["LEIDEN_CPM(resolution=0.00005)"])
        self.assertEqual(community.strategy_display_label(instance.key), "Leiden CPM (resolution=5e-05)")
        self.assertEqual(community.strategy_display_label("leiden_cpm_resolution_0_05"), "Leiden CPM (resolution=0.05)")
        self.assertEqual(
            community.strategy_display_label("sbm_mode_nested_refine_mcmc"),
            "Stochastic block model (mode=nested, refine=mcmc)",
        )
