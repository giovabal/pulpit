"""Measures and community detection at the edges of their definitions: channels without a tie, how the fits of
a detector are compared, the random graphs of the modularity test, module roles where the participation is
undefined or on a threshold, a copied album, and the option checks."""

import datetime
import importlib.util
import io
from unittest import mock

from django.core.management.base import CommandError
from django.test import TestCase

from network import community, community_stats, exporter
from network.community import parse_strategies
from network.graph_builder import build_graph
from network.management.commands.structural_analysis import Command, _resolve_community_basis
from network.measures import parse_measures
from network.measures._base import compute_neighbour_community_participation
from network.measures._centrality import apply_in_degree_centrality, apply_module_role, apply_out_degree_centrality
from network.robustness.null_model import rewire_strength_preserving
from network.utils import has_tie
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
        diagnostics = {"runs": 2, "stability": 1.0, "identical_share": 1.0}
        community._record_posterior_agreement(
            diagnostics, {"a": 0, "b": 0, "c": 1, "d": 1}, list("abcd"), [[0, 0, 0, 0], [0, 0, 0, 0]], None
        )
        self.assertEqual(diagnostics["reported"], community.SBM_MCMC_REPORTED)
        self.assertEqual(diagnostics["identical_share"], 0.0)
        self.assertLess(diagnostics["stability"], 1.0)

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


class ModularityNullTests(TestCase):
    """The random graphs of the modularity test keep the data's weights, and Louvain is tested against Louvain."""

    def test_random_graphs_keep_every_weight_and_each_citing_channels_strength(self) -> None:
        graph = structureless(1)
        random_graph = rewire_strength_preserving(
            graph, weight="weight", rng=np.random.default_rng(1), fit_strengths=False
        )
        weights = sorted(data["weight"] for _, _, data in graph.edges(data=True))
        self.assertEqual(sorted(data["weight"] for _, _, data in random_graph.edges(data=True)), weights)
        self.assertEqual(dict(random_graph.in_degree()), dict(graph.in_degree()))
        self.assertEqual(dict(random_graph.out_degree()), dict(graph.out_degree()))
        for node, strength in graph.out_degree(weight="weight"):
            self.assertAlmostEqual(random_graph.out_degree(node, weight="weight"), strength)
        self.assertNotEqual(set(random_graph.edges()), set(graph.edges()))

    def test_the_weights_are_not_refitted(self) -> None:
        with mock.patch("network.robustness.null_model._ipf_rescale") as refit:
            community_stats._null_modularities(structureless(1), directed=True)
        refit.assert_not_called()

    def test_a_graph_without_communities_is_not_less_modular_than_its_random_versions(self) -> None:
        # With the weights refitted to the in-strengths, these graphs read four to five standard deviations
        # below their own random versions.
        for seed in (0, 2):
            graph = structureless(seed)
            modularity = community.best_modularity(graph, directed=True, runs=community_stats.MODULARITY_NULL_RUNS)
            z = community_stats._modularity_significance(modularity, graph, directed=True, cache={})["modularity_z"]
            self.assertGreater(z, -2.0, seed)

    def test_louvain_is_compared_with_louvain(self) -> None:
        graph = structureless(1)
        cache: dict = {}
        samples = community_stats.MODULARITY_NULL_SAMPLES
        with (
            mock.patch.object(community_stats, "best_louvain_modularity", return_value=0.3) as louvain,
            mock.patch.object(community_stats, "best_modularity", return_value=0.3) as leiden,
        ):
            community_stats._modularity_significance(0.3, graph, directed=False, cache=cache, optimiser="louvain")
            self.assertEqual((louvain.call_count, leiden.call_count), (samples, 0))
            community_stats._modularity_significance(0.3, graph, directed=False, cache=cache)
            self.assertEqual((louvain.call_count, leiden.call_count), (samples, samples))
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

    def test_a_tiny_resolution_reads_as_written(self) -> None:
        (instance,) = parse_strategies(["LEIDEN_CPM(resolution=0.00005)"])
        self.assertEqual(community.strategy_display_label(instance.key), "Leiden CPM (resolution=5e-05)")
        self.assertEqual(community.strategy_display_label("leiden_cpm_resolution_0_05"), "Leiden CPM (resolution=0.05)")
        self.assertEqual(
            community.strategy_display_label("sbm_mode_nested_refine_mcmc"),
            "Stochastic block model (mode=nested, refine=mcmc)",
        )
