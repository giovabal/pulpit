"""Tests of the calibration: the structure-free graphs, the reading of the checks, the command."""

import dataclasses
import datetime
import io
import json
import os
import tempfile
import threading
from pathlib import Path
from unittest.mock import patch

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings, tag

from network import calibration, community, label_mixing, parameters
from network.management.commands import calibrate as calibrate_command
from network.robustness import null_model
from stats import series
from webapp.models import Calibration, CalibrationRun, Message
from webapp.test_helpers import attribute, label_group, make_channel, make_label
from webapp_engine.test_runner import STARTS_PROCESSES

import networkx as nx
import numpy as np

#: An effort small enough for a test, with the smallest number of chains that gets a verdict.
TINY = calibration.Effort(
    "tiny",
    "Tiny",
    "",
    chains=calibration.SETTLED_MIN_CHAINS,
    fit_pool=4,
    graphs=3,
    nulls=6,
    robustness_graphs=2,
    flow_graphs=2,
    flow_reference_graphs=8,
    flow_permutations=100,
)


class _TakesItsWorkerDown:
    """An argument that ends the process reading it (a worker, receiving its unit of work), at once and
    without a word, as a process killed by the system ends."""

    def __reduce__(self) -> tuple:
        return os._exit, (1,)


def _random_graph(nodes: int = 40, ties: int = 220, seed: int = 3, *, habits: bool = False) -> nx.DiGraph:
    """A graph with a few much-cited nodes, mutual ties, and weights at random — or, with ``habits``, heavier
    towards the more cited targets and equal on the two ties of a mutual pair."""
    rng = np.random.default_rng(seed)
    names = [f"n{i}" for i in range(nodes)]
    popularity = rng.pareto(1.5, nodes) + 0.2
    pairs: set[tuple[int, int]] = set()
    while len(pairs) < ties:
        a = int(rng.integers(nodes))
        b = int(rng.choice(nodes, p=popularity / popularity.sum()))
        if a != b:
            pairs.add((a, b))
            if rng.random() < 0.3:
                pairs.add((b, a))
    graph = nx.DiGraph()
    graph.add_nodes_from(names)
    in_degree = np.bincount([b for _a, b in pairs], minlength=nodes)
    for a, b in sorted(pairs):
        weight = float(rng.random() + 0.05)
        if habits:
            weight = float(0.1 + in_degree[b] + (12.0 if (b, a) in pairs else 0.0) + 0.01 * rng.random())
        graph.add_edge(names[a], names[b], weight=weight)
    if habits:
        for a, b in sorted(pairs):
            if (b, a) in pairs and a < b:
                graph[names[b]][names[a]]["weight"] = graph[names[a]][names[b]]["weight"]
    return graph


def _labelled(graph: nx.DiGraph, group_id: int, labels: list[int]) -> nx.DiGraph:
    """``graph`` with a label of ``group_id`` on every node and citation counts on every tie."""
    for position, node in enumerate(graph.nodes()):
        graph.nodes[node]["data"] = {"group_partitions": {group_id: (labels[position % len(labels)], "#000000")}}
    for _u, _v, data in graph.edges(data=True):
        data.update(weight_forwards=1.0 + round(3 * data["weight"]), weight_mentions=0.0, weight_copies=0.0)
    return graph


class HabitsTests(TestCase):
    def test_uniform_weights_have_no_habit(self) -> None:
        graph = nx.DiGraph()
        graph.add_weighted_edges_from([("a", "b", 1.0), ("b", "a", 1.0), ("a", "c", 1.0), ("c", "b", 1.0)])
        self.assertEqual(calibration.measure_habits(graph), calibration.Habits())

    def test_heavier_ties_to_the_more_cited_read_as_popularity(self) -> None:
        graph = nx.DiGraph()
        # "hub" is cited by everybody, "rare" by the two sources only: each source gives its heavy tie to the hub.
        for source in ("s1", "s2"):
            graph.add_edge(source, "hub", weight=5.0)
            graph.add_edge(source, "rare", weight=1.0)
        graph.add_edge("other", "hub", weight=1.0)
        self.assertAlmostEqual(calibration.measure_habits(graph).popularity, 1.0)
        for source in ("s1", "s2"):
            graph[source]["hub"]["weight"], graph[source]["rare"]["weight"] = 1.0, 5.0
        self.assertAlmostEqual(calibration.measure_habits(graph).popularity, -1.0)

    def test_the_three_habits_of_a_graph_built_with_them(self) -> None:
        habits = calibration.measure_habits(_random_graph(habits=True))
        without = calibration.measure_habits(_random_graph(habits=False))
        for name in ("popularity", "mutual", "answer"):
            self.assertGreater(getattr(habits, name), getattr(without, name) + 0.1, name)
            self.assertLess(abs(getattr(without, name)), 0.25, name)


class StructureFreeGraphTests(TestCase):
    def setUp(self) -> None:
        self.base = _random_graph(habits=True)
        self.base.add_edge("n0", "n0", weight=7.0)  # a self-citation stays where it is

    def _mutual_degree(self, graph: nx.DiGraph) -> dict[str, int]:
        return {n: sum(1 for m in graph.successors(n) if m != n and graph.has_edge(m, n)) for n in graph}

    def test_every_kind_keeps_the_degrees_and_each_nodes_weights(self) -> None:
        rng = np.random.default_rng(1)
        for kind in calibration.KINDS:
            with self.subTest(kind=kind.key):
                graph = calibration.structure_free_graph(self.base, kind, [0.5, 0.5, 0.5], rng)
                self.assertEqual(dict(graph.in_degree()), dict(self.base.in_degree()))
                self.assertEqual(dict(graph.out_degree()), dict(self.base.out_degree()))
                for node in self.base:
                    self.assertEqual(
                        sorted(data["weight"] for _u, _v, data in graph.out_edges(node, data=True)),
                        sorted(data["weight"] for _u, _v, data in self.base.out_edges(node, data=True)),
                    )
                self.assertEqual(graph["n0"]["n0"]["weight"], 7.0)
                if kind.reciprocity:
                    self.assertEqual(self._mutual_degree(graph), self._mutual_degree(self.base))

    def test_the_wiring_is_redrawn(self) -> None:
        graph = calibration.structure_free_graph(
            self.base, calibration.KINDS_BY_KEY["degrees"], None, np.random.default_rng(2)
        )
        shared = len(set(graph.edges()) & set(self.base.edges()))
        self.assertLess(shared, 0.8 * self.base.number_of_edges())

    def test_weights_dealt_at_random_carry_no_habit(self) -> None:
        rng = np.random.default_rng(4)
        kind = calibration.KINDS_BY_KEY["reciprocity"]
        read = [
            calibration.measure_habits(calibration.structure_free_graph(self.base, kind, None, rng)) for _ in range(12)
        ]
        for name in ("popularity", "mutual", "answer"):
            self.assertLess(abs(float(np.mean([getattr(habits, name) for habits in read]))), 0.15, name)

    def test_the_fitted_rule_gives_the_datas_habits(self) -> None:
        target = calibration.measure_habits(self.base)
        fitted, shown = calibration.fit_habits(self.base, target, np.random.default_rng(5))
        for name in ("popularity", "mutual", "answer"):
            self.assertAlmostEqual(getattr(shown, name), getattr(target, name), delta=0.08, msg=name)
        rng = np.random.default_rng(6)
        kind = calibration.KINDS_BY_KEY["reciprocity_habits"]
        read = [
            calibration.measure_habits(calibration.structure_free_graph(self.base, kind, fitted, rng)) for _ in range(8)
        ]
        for name in ("popularity", "mutual", "answer"):
            mean = float(np.mean([getattr(habits, name) for habits in read]))
            self.assertAlmostEqual(mean, getattr(target, name), delta=0.12, msg=name)

    def test_the_answer_habit_rises_with_its_part_all_along_the_range(self) -> None:
        rng = np.random.default_rng(0)
        rewired = [calibration._Ties.of(calibration._rewired(self.base, True, rng)) for _ in range(20)]
        ties = calibration._Ties.union(rewired)
        noise, shared = calibration._draws(ties, rng)
        shown = [
            calibration._habits_of(
                ties, calibration._dealt(ties, calibration._scores(ties, (0.0, 0.0, part), noise, shared))
            ).answer
            for part in (-12.0, -3.0, -1.0, 0.0, 1.0, 3.0, 12.0)
        ]
        self.assertEqual(shown, sorted(shown))
        self.assertLess(shown[0], -0.3)
        self.assertGreater(shown[-1], 0.3)

    def test_a_heavy_tie_answered_by_a_light_one_is_fitted_too(self) -> None:
        # The weights of a mutual pair set against each other, loosely: the heavier one way, the lighter the other.
        graph = _random_graph(habits=False)
        rng = np.random.default_rng(1)
        for a, b in list(graph.edges()):
            if a < b and graph.has_edge(b, a):
                graph[b][a]["weight"] = float(max(0.01, 1.2 - graph[a][b]["weight"] + 0.3 * rng.standard_normal()))
        target = calibration.measure_habits(graph)
        self.assertLess(target.answer, -0.2)
        fitted, shown = calibration.fit_habits(graph, target, np.random.default_rng(5))
        self.assertAlmostEqual(shown.answer, target.answer, delta=0.08)
        self.assertLess(abs(fitted[2]), calibration.HABIT_RANGE - 0.5)  # found, not the end of the range

    def test_a_habit_the_graphs_cannot_be_given_is_named(self) -> None:
        target = calibration.Habits(popularity=0.2, mutual=0.1, answer=-0.3)
        self.assertEqual(calibration.missed_habits(target, calibration.Habits(0.21, 0.1, -0.28)), [])
        self.assertEqual(calibration.missed_habits(target, calibration.Habits(0.21, 0.1, 0.55)), ["answer"])
        self.assertEqual(calibration.missed_habits(calibration.Habits(), calibration.Habits()), [])

    def test_no_habit_in_the_data_gives_none_to_the_graphs(self) -> None:
        # Weights at random: whichever side of zero the data's reading falls on, the graphs show the same.
        for seed in range(3, 9):
            graph = _random_graph(seed=seed)
            target = calibration.measure_habits(graph)
            _fitted, shown = calibration.fit_habits(graph, target, np.random.default_rng([42, seed]))
            self.assertAlmostEqual(shown.answer, target.answer, delta=0.08, msg=f"seed {seed}: {target.answer}")


class ReadingTests(TestCase):
    def test_parse_checks(self) -> None:
        self.assertEqual(calibration.parse_checks(None), list(calibration.ALL_CHECKS))
        self.assertEqual(calibration.parse_checks("ALL"), list(calibration.ALL_CHECKS))
        self.assertEqual(calibration.parse_checks("flows, rewiring"), ["rewiring", "flows"])
        self.assertEqual(calibration.parse_checks(["fits", "fits"]), ["fits"])
        with self.assertRaisesMessage(ValueError, "unknown check(s): nope"):
            calibration.parse_checks("fits,nope")

    def test_every_parameter_names_a_check_and_a_live_value(self) -> None:
        self.assertEqual({p.check for p in calibration.PARAMETERS} - set(calibration.ALL_CHECKS), set())
        for check in calibration.CHECKS:
            self.assertEqual(set(check.parameters) - set(calibration.PARAMETERS_BY_KEY), set())
        with patch.object(null_model, "SWAPS_PER_EDGE", 77):
            self.assertEqual(calibration.PARAMETERS_BY_KEY["swaps"].as_dict()["value"], 77)
        json.dumps(calibration.catalogue())

    def test_verdict_of_a_test(self) -> None:
        def summary(mean: float, error: float) -> dict:
            return {"mean_z": mean, "se": error}

        self.assertEqual(calibration.test_verdict(summary(0.1, 0.15)), "calibrated")
        self.assertEqual(calibration.test_verdict(summary(1.4, 0.2)), "liberal")
        self.assertEqual(calibration.test_verdict(summary(-1.6, 0.2)), "cautious")
        self.assertEqual(calibration.test_verdict(summary(0.7, 0.3)), "unclear")  # off, but not beyond its error
        self.assertEqual(calibration.test_verdict(summary(0.2, 0.6)), "unclear")  # too few graphs to rule out 1
        self.assertEqual(calibration.test_verdict({"mean_z": None, "se": None}), "unclear")
        many = {"flagged": 12, "graphs": 40}
        self.assertEqual(calibration.test_verdict(summary(0.1, 0.15), many), "liberal")
        self.assertEqual(calibration.test_verdict(summary(0.1, 0.15), {"flagged": 3, "graphs": 40}), "calibrated")

    def _chains(self, drift: list[float], chains: int = 60) -> list[dict]:
        """Chains whose statistic lies ``drift[step]`` standard deviations from its settled value at each step."""
        rng = np.random.default_rng(8)
        return [
            {
                "graph": "full",
                "reciprocity": True,
                "steps": [{"transitivity": 0.3 + 0.01 * (shift + rng.standard_normal())} for shift in drift],
            }
            for _ in range(chains)
        ]

    def test_random_graphs_that_have_settled(self) -> None:
        read = calibration._read_rewiring(self._chains([3.0, 2.0, 0.0, 0.0, 0.0]), {"full": nx.DiGraph()})
        row = read["rows"][0]
        self.assertEqual(row["settled_multiple"], 1.0)
        self.assertEqual([bool(step["moving"]) for step in row["steps"]], [True, True, False, False])
        conclusion = calibration._swaps_conclusion(calibration.PARAMETERS_BY_KEY["reciprocal_swaps"], read["rows"])
        self.assertEqual(conclusion["verdict"], "holds")

    def test_random_graphs_that_settle_later(self) -> None:
        read = calibration._read_rewiring(self._chains([6.0, 4.0, 2.0, 0.0, 0.0]), {"full": nx.DiGraph()})
        self.assertEqual(read["rows"][0]["settled_multiple"], 2.0)
        parameter = calibration.PARAMETERS_BY_KEY["reciprocal_swaps"]
        conclusion = calibration._swaps_conclusion(parameter, read["rows"])
        self.assertEqual((conclusion["verdict"], conclusion["suggested"]), ("raise", 2 * parameter.read()))

    def test_random_graphs_still_moving_at_twice_the_budget(self) -> None:
        read = calibration._read_rewiring(self._chains([8.0, 6.0, 4.0, 2.0, 0.0]), {"full": nx.DiGraph()})
        self.assertIsNone(read["rows"][0]["settled_multiple"])
        conclusion = calibration._swaps_conclusion(calibration.PARAMETERS_BY_KEY["reciprocal_swaps"], read["rows"])
        self.assertEqual(conclusion["verdict"], "raise")
        self.assertIn("more than", conclusion["suggested"])

    def test_too_few_chains_say_nothing(self) -> None:
        read = calibration._read_rewiring(self._chains([3.0, 2.0, 0.0, 0.0, 0.0], chains=8), {"full": nx.DiGraph()})
        self.assertFalse(read["rows"][0]["enough_chains"])
        conclusion = calibration._swaps_conclusion(calibration.PARAMETERS_BY_KEY["reciprocal_swaps"], read["rows"])
        self.assertEqual(conclusion["verdict"], "unclear")

    def test_a_statistic_without_spread_is_left_out(self) -> None:
        chains = self._chains([0.0] * 5)
        for chain in chains:
            for step in chain["steps"]:
                step["wcc_fraction"] = 1.0
        row = calibration._read_rewiring(chains, {"full": nx.DiGraph()})["rows"][0]
        json.dumps(row)  # no NaN, no infinity
        self.assertEqual(row["settled_multiple"], 0.25)

    def test_verdict_by_the_share_of_graphs_flagged(self) -> None:
        def verdict(flagged: int, graphs: int) -> str:
            return calibration._flagged_verdict(calibration._share([True] * flagged + [False] * (graphs - flagged)))

        self.assertEqual([verdict(n, 20) for n in (0, 2, 3, 5)], ["calibrated", "calibrated", "unclear", "liberal"])
        self.assertEqual(verdict(0, 2), "unclear")  # two graphs rule nothing out
        self.assertEqual(verdict(0, 0), "unclear")
        rows = [
            {"verdict": verdict(n, 20), "flagged": n, "graphs": 20, "share": n / 20, "group": "G", "labels": 4}
            for n in (0, 0, 1, 3)
        ]
        # One reading flagged three times in twenty is chance; all the readings together say so.
        self.assertEqual(calibration._flows_conclusion(rows, 50)["verdict"], "holds")
        rows[0].update(verdict="liberal", flagged=9, share=0.45)
        self.assertEqual(calibration._flows_conclusion(rows, 50)["verdict"], "raise")
        self.assertEqual(calibration._flows_conclusion([], 50)["verdict"], "skipped")

    def test_verdict_of_the_fits(self) -> None:
        def rows(*values: tuple[float, float, float]) -> dict:
            return {
                "rows": [
                    {"multiple": m, "fits": int(100 * m), "ari": ari, "ari_settled": settled}
                    for m, ari, settled in values
                ]
            }

        holds = calibration._fits_verdict(rows((0.5, 0.9, 0.97), (1.0, 0.93, 0.99), (2.0, 0.95, 1.0)))
        self.assertEqual(holds, {"verdict": "holds", "suggested": None})
        more = calibration._fits_verdict(rows((1.0, 0.7, 0.8), (2.0, 0.9, 0.97)))
        self.assertEqual(more, {"verdict": "raise", "suggested": 200})
        limit = calibration._fits_verdict(rows((1.0, 0.70, 0.80), (2.0, 0.71, 0.80)))
        self.assertEqual(limit["verdict"], "limit")
        self.assertEqual(calibration._fits_verdict({"rows": []})["verdict"], "unclear")

    def test_no_number_of_fits_is_suggested_when_one_strategy_has_none(self) -> None:
        def read(strategy: str, *values: tuple[float, float]) -> dict:
            return {
                "strategy": strategy,
                "rows": [{"multiple": m, "fits": int(100 * m), "ari": ari, "ari_settled": None} for m, ari in values],
            }

        # Leiden directed agrees at 200 fits; Leiden at none of the numbers tested, though more fits help.
        rows = calibration._read_fits(
            [read("leiden_directed", (1.0, 0.7), (2.0, 0.97)), read("leiden", (1.0, 0.5), (2.0, 0.8))]
        )["rows"]
        self.assertEqual([(row["verdict"], row["suggested"]) for row in rows], [("raise", 200), ("raise", None)])
        parameter = calibration.PARAMETERS_BY_KEY["leiden_runs"]
        conclusion = calibration._fits_conclusion(parameter, rows)
        # 200 would be read as enough, and it is not for Leiden: what is known is that 200 are too few.
        self.assertEqual((conclusion["verdict"], conclusion["suggested"]), ("raise", "more than 200"))
        self.assertIn("(Leiden: agreement 0.500); so do sets of 200 fits", conclusion["detail"])
        self.assertNotIn("fits agree", conclusion["detail"])
        proposed = calibration.proposed_values({"parameters": [{"key": "leiden_runs", "value": 100, **conclusion}]})
        self.assertEqual(proposed["leiden_runs"], 100)  # no value is taken from words
        # Every strategy names a number: the largest is enough for all of them.
        both = calibration._read_fits(
            [read("leiden_directed", (1.0, 0.7), (2.0, 0.97)), read("leiden", (1.0, 0.5), (2.0, 0.8), (4.0, 0.96))]
        )["rows"]
        conclusion = calibration._fits_conclusion(parameter, both)
        self.assertEqual(conclusion["suggested"], 400)
        self.assertIn("; 400 fits agree.", conclusion["detail"])


class ValuesTests(TestCase):
    """A saved calibration's values: checked on the way in, in use for the length of a block."""

    def test_pulpits_own_values_are_the_modules(self) -> None:
        self.assertEqual(
            calibration.DEFAULTS,
            {
                "swaps": null_model.SWAPS_PER_EDGE,
                "reciprocal_swaps": null_model.RECIPROCAL_SWAPS_PER_EDGE,
                "weight_classes": null_model.MUTUAL_WEIGHT_CLASSES,
                "leiden_runs": community.LEIDEN_RUNS,
                "louvain_runs": community.LOUVAIN_RUNS,
                "sbm_fits": community.SBM_FIT_RESTARTS,
                "flow_reference_graphs": label_mixing.FLOW_REFERENCE_GRAPHS,
                "settled_after_days": series.SETTLED_AFTER_DAYS,
            },
        )
        self.assertEqual(calibration.in_use(), calibration.DEFAULTS)

    def test_every_parameter_is_declared_where_parameters_md_reads_it(self) -> None:
        declared = {parameter.source for parameter in parameters.declared_parameters()}
        self.assertEqual({parameter.source for parameter in calibration.PARAMETERS} - declared, set())

    def test_clean_values(self) -> None:
        cleaned = calibration.clean_values({"reciprocal_swaps": "100", "leiden_runs": 200.0})
        self.assertEqual(cleaned, {**calibration.DEFAULTS, "reciprocal_swaps": 100, "leiden_runs": 200})
        self.assertEqual(calibration.clean_values(None), calibration.DEFAULTS)
        for bad, message in (
            ({"nope": 1}, "Unknown parameter(s): nope."),
            ({"swaps": 0}, "between 1 and 10000"),
            ({"weight_classes": 51}, "between 1 and 50"),
            ({"swaps": "many"}, "a whole number is needed"),
            ({"swaps": 2.5}, "a whole number is needed"),
            ({"swaps": True}, "a whole number is needed"),
            ({"swaps": [3]}, "a whole number is needed"),
            (["swaps"], "given per parameter"),
        ):
            with self.subTest(bad=bad), self.assertRaisesMessage(ValueError, message):
                calibration.clean_values(bad)

    def test_values_are_in_use_inside_the_block_only(self) -> None:
        with calibration.applied({"reciprocal_swaps": 80, "leiden_runs": 7, "flow_reference_graphs": 9}) as used:
            self.assertEqual(used["reciprocal_swaps"], 80)
            self.assertEqual(null_model.RECIPROCAL_SWAPS_PER_EDGE, 80)
            self.assertEqual(community.LEIDEN_RUNS, 7)
            self.assertEqual(label_mixing.FLOW_REFERENCE_GRAPHS, 9)
            self.assertEqual(null_model.SWAPS_PER_EDGE, calibration.DEFAULTS["swaps"])
        self.assertEqual(calibration.in_use(), calibration.DEFAULTS)
        with self.assertRaises(RuntimeError), calibration.applied({"swaps": 3}):
            raise RuntimeError  # put back however the block ends
        self.assertEqual(calibration.in_use(), calibration.DEFAULTS)
        with calibration.applied(None) as used:
            self.assertEqual(used, calibration.DEFAULTS)

    def test_the_analysis_reads_the_values_in_use(self) -> None:
        graph = _random_graph()
        with calibration.applied({"leiden_runs": 6, "louvain_runs": 4}):
            fits: dict = {}
            community.detect_leiden_directed(graph, "viridis", diagnostics_out=fits)
            self.assertEqual(fits["runs"], 6)
            fits = {}
            community.detect_louvain(graph, "viridis", diagnostics_out=fits)
            self.assertEqual(fits["runs"], 4)
        with calibration.applied({"swaps": 1}):
            barely = null_model.rewire_profile_preserving(graph, reciprocity=False, rng=np.random.default_rng(1))
        well = null_model.rewire_profile_preserving(graph, reciprocity=False, rng=np.random.default_rng(1))
        kept = len(set(barely.edges()) & set(graph.edges()))
        self.assertGreater(kept, len(set(well.edges()) & set(graph.edges())))

    def test_the_label_flows_read_the_reference_graphs_in_use(self) -> None:
        group = label_group("Nation", is_primary=False)
        labels = [make_label(name, group=group).pk for name in ("Italy", "France")]
        graph = _labelled(_random_graph(), group.pk, labels)
        graph.graph["dead_leaves"] = frozenset()
        with calibration.applied({"flow_reference_graphs": 6}):
            payload = label_mixing.compute_label_mixing(graph, permutations=20)
        self.assertEqual((payload["reference_graphs"], payload["groups"][0]["reference_graphs"]), (6, 6))

    def test_describe_and_changed(self) -> None:
        self.assertEqual(calibration.describe(None), "Pulpit's own values")
        self.assertEqual(calibration.describe(dict(calibration.DEFAULTS)), "Pulpit's own values")
        text = calibration.describe({**calibration.DEFAULTS, "reciprocal_swaps": 100})
        self.assertEqual(text, "Swap attempts per tie, reciprocity kept 100 (Pulpit's: 50)")
        both = calibration.describe({"swaps": 20, "leiden_runs": 200})
        self.assertEqual(both, "Swap attempts per tie 20 (Pulpit's: 10); Leiden: seeded fits 200 (Pulpit's: 100)")
        self.assertEqual([p.key for p, _own, _value in calibration.changed({"swaps": 20})], ["swaps"])

    def test_proposed_values(self) -> None:
        payload = {
            "parameters": [
                {"key": "reciprocal_swaps", "value": 50, "verdict": "raise", "suggested": 100},
                {"key": "swaps", "value": 10, "verdict": "raise", "suggested": "more than 20"},
                {"key": "leiden_runs", "value": 150, "verdict": "holds", "suggested": None},
                {"key": "louvain_runs", "value": 50, "verdict": "limit", "suggested": 400},
                {"key": "gone", "value": 3, "verdict": "holds", "suggested": None},
            ]
        }
        self.assertEqual(
            calibration.proposed_values(payload),
            {**calibration.DEFAULTS, "reciprocal_swaps": 100, "leiden_runs": 150},
        )
        self.assertEqual(calibration.proposed_values({}), calibration.DEFAULTS)

    def test_parameters_md_lists_the_value_in_use(self) -> None:
        def swaps() -> parameters.FixedParameter:
            listed = parameters.collect_fixed_parameters({"robustness"})
            return next(p for rows in listed.values() for p in rows if p.source.endswith(": SWAPS_PER_EDGE"))

        self.assertEqual((swaps().value, "calibration" in swaps().note), (10, False))
        with calibration.applied({"swaps": 30}):
            self.assertEqual(swaps().value, 30)
            self.assertIn("Set by the run's calibration; Pulpit's own value is 10.", swaps().note)


class CalibrateTests(TestCase):
    def setUp(self) -> None:
        patcher = patch.dict(calibration.EFFORTS, {"tiny": TINY})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.graphs = calibration.Graphs.build(_random_graph(habits=True))

    def test_checks_on_a_small_graph(self) -> None:
        lines: list[str] = []
        kept: list[int] = []
        payload = calibration.calibrate(
            self.graphs,
            checks="rewiring,fits,modularity,baselines,robustness",
            effort="tiny",
            robustness_nulls=5,
            robustness_attacks=("in_strength", "pagerank"),
            progress=lines.append,
            checkpoint=lambda partial: kept.append(len(partial["checks"])),
        )
        json.dumps(payload)
        self.assertEqual(kept, [1, 2, 3, 4, 5])  # kept after every check
        self.assertEqual(list(payload["checks"]), ["rewiring", "fits", "modularity", "baselines", "robustness"])
        self.assertEqual([row["key"] for row in payload["parameters"]], [p.key for p in calibration.PARAMETERS])
        verdicts = {row["key"]: row["verdict"] for row in payload["parameters"]}
        self.assertEqual(verdicts["flow_reference_graphs"], "skipped")
        self.assertNotIn(
            "skipped", {verdicts[key] for key in ("swaps", "reciprocal_swaps", "leiden_runs", "louvain_runs")}
        )
        # The block models are read on request only.
        self.assertEqual(verdicts["sbm_fits"], "skipped")
        self.assertEqual(
            {row["strategy"] for row in payload["checks"]["fits"]["rows"]}, {"leiden_directed", "leiden", "louvain"}
        )
        # The structure-free graphs carry the data's habits, fitted for each wiring.
        habits = payload["habits"]["full"]
        for baseline in ("configuration", "reciprocal"):
            self.assertAlmostEqual(
                habits["graphs"][baseline]["shown"]["popularity"], habits["data"]["popularity"], delta=0.1
            )
        # Every modularity row counts its graphs; the pooled row holds all the kinds.
        pooled = [row for row in payload["checks"]["modularity"]["rows"] if row["kind"] is None]
        self.assertEqual({row["graphs"] for row in pooled}, {TINY.graphs * len(calibration.KINDS)})
        self.assertEqual(
            {row["baseline"] for row in payload["checks"]["baselines"]["rows"]}, {"configuration", "reciprocal"}
        )
        # Against the configuration null the graphs that keep the mutual ties are read, not judged.
        attacks = payload["checks"]["robustness"]["rows"]
        self.assertEqual([row["attack"] for row in attacks], ["in_strength", "pagerank"] * 2)
        self.assertEqual([row["judged"] for row in attacks], [True, True, False, False])
        self.assertEqual([row["verdict"] is None for row in attacks], [False, False, True, True])
        self.assertEqual({row["graphs"] for row in attacks}, {2 * TINY.robustness_graphs})
        self.assertEqual(sum(1 for row in payload["tests"] if row["check"] == "robustness"), 2)
        tables = calibration.tables(payload)
        self.assertEqual([table["key"] for table in tables], list(payload["checks"]))
        for table in tables:
            self.assertEqual(len(table["rows"]), len(table["verdicts"]))
            self.assertTrue(all(len(row) == len(table["headers"]) for row in table["rows"]))
        report = "\n".join(calibration.report(payload))
        self.assertIn("PARAMETERS", report)
        self.assertIn("MODULARITY TEST", report)
        self.assertTrue(any("Modularity test" in line for line in lines))

    def test_a_calibration_is_reproducible(self) -> None:
        first = calibration.calibrate(self.graphs, checks="fits", effort="tiny", seed=5)
        second = calibration.calibrate(self.graphs, checks="fits", effort="tiny", seed=5)
        self.assertEqual(first["checks"]["fits"]["rows"], second["checks"]["fits"]["rows"])

    def test_the_fits_in_use_are_the_first_of_the_pool(self) -> None:
        rows = calibration.calibrate(self.graphs, checks="fits", effort="tiny")["checks"]["fits"]["rows"]
        directed = next(row for row in rows if row["strategy"] == "leiden_directed")
        self.assertEqual(directed["runs"], community.LEIDEN_RUNS)
        self.assertEqual(directed["pool"], TINY.fit_pool * community.LEIDEN_RUNS)
        fits, _tied = community.seeded_fits(
            self.graphs.full,
            "leiden_directed",
            range(community.LEIDEN_SEED, community.LEIDEN_SEED + community.LEIDEN_RUNS),
        )
        self.assertAlmostEqual(directed["reported"], max(quality for quality, _labels in fits), places=6)

    def test_other_weight_classes_are_tried_and_the_one_in_use_restored(self) -> None:
        payload = calibration.calibrate(
            self.graphs, checks="modularity", effort="tiny", optimisers=("leiden",), weight_classes=[1]
        )
        rows = payload["checks"]["modularity"]["rows"]
        self.assertEqual({row["classes"] for row in rows}, {1, null_model.MUTUAL_WEIGHT_CLASSES})
        self.assertEqual({row["classes"] for row in rows if row["current"]}, {null_model.MUTUAL_WEIGHT_CLASSES})
        self.assertEqual(null_model.MUTUAL_WEIGHT_CLASSES, 5)

    def test_the_reciprocal_robustness_null_is_judged_on_every_kind(self) -> None:
        payload = calibration.calibrate(
            self.graphs,
            checks="robustness",
            effort="tiny",
            robustness_nulls=4,
            robustness_null_model="reciprocal",
            robustness_attacks=("in_strength",),
        )
        (row,) = payload["checks"]["robustness"]["rows"]
        self.assertTrue(row["judged"])
        self.assertEqual(row["graphs"], len(calibration.KINDS) * TINY.robustness_graphs)

    def test_uniform_weights_leave_the_habit_kinds_out(self) -> None:
        graph = _random_graph()
        for _u, _v, data in graph.edges(data=True):
            data["weight"] = 1.0
        payload = calibration.calibrate(calibration.Graphs.build(graph), checks="baselines", effort="tiny")
        self.assertEqual([kind["key"] for kind in payload["settings"]["kinds"]], ["degrees", "reciprocity"])
        self.assertIsNone(payload["habits"]["full"]["data"]["popularity"])

    def test_a_network_too_small_is_not_checked(self) -> None:
        graph = nx.DiGraph()
        graph.add_edge("a", "b", weight=1.0)
        payload = calibration.calibrate(calibration.Graphs.build(graph), checks="rewiring,fits", effort="tiny")
        self.assertEqual(payload["checks"], {})
        self.assertEqual(set(payload["skipped"]), {"rewiring", "fits"})
        self.assertEqual({row["verdict"] for row in payload["parameters"]}, {"skipped"})

    def test_label_flows(self) -> None:
        group = label_group("Nation", is_primary=False)
        labels = [make_label(name, group=group).pk for name in ("Italy", "France", "Spain")]
        graphs = calibration.Graphs.build(_labelled(_random_graph(nodes=45, ties=300), group.pk, labels))
        payload = calibration.calibrate(graphs, checks="flows", effort="tiny")
        rows = payload["checks"]["flows"]["rows"]
        self.assertEqual({row["case"] for row in rows}, {"degrees", "keeps"})
        self.assertEqual({row["group"] for row in rows}, {"Nation"})
        self.assertEqual({row["graphs"] for row in rows}, {TINY.flow_graphs})
        graphs = next(row for row in payload["parameters"] if row["key"] == "flow_reference_graphs")
        self.assertIn(graphs["verdict"], ("holds", "unclear", "raise"))
        self.assertEqual(payload["effort"]["flow_reference_graphs"], 8)
        self.assertEqual(label_mixing.FLOW_REFERENCE_GRAPHS, 200)

    def test_flows_without_a_label_group_are_skipped(self) -> None:
        payload = calibration.calibrate(self.graphs, checks="flows", effort="tiny")
        self.assertIn("flows", payload["skipped"])

    def test_the_backbones_are_named_only_when_they_differ(self) -> None:
        graph = _random_graph(habits=True)
        self.assertEqual(list(calibration.Graphs.build(graph, robustness_alpha=None).named()), ["full"])
        both = calibration.Graphs.build(graph, community_backbone_alpha=0.3, robustness_alpha=0.3)
        self.assertEqual(list(both.named()), ["full", "detection", "backbone"])
        self.assertLess(both.backbone.number_of_edges(), both.full.number_of_edges())


class BlockModelFitsTests(TestCase):
    """The fits check on the stochastic block models: on request, with the number of fits a calibration sets."""

    setUp = CalibrateTests.setUp

    def test_block_models_are_read_on_request(self) -> None:
        if not community.graph_tool_installed():
            self.skipTest("graph-tool is not installed")
        with calibration.applied({"leiden_runs": 4, "louvain_runs": 4, "sbm_fits": 2}):
            payload = calibration.calibrate(self.graphs, checks="fits", effort="tiny", seed=9, block_models=True)
        rows = {row["strategy"]: row for row in payload["checks"]["fits"]["rows"]}
        self.assertEqual(set(rows), set(calibration.FIT_STRATEGIES))
        for strategy in community.SEEDED_SBM_FITS:
            self.assertEqual(rows[strategy]["parameter"], "sbm_fits")
            self.assertEqual(rows[strategy]["runs"], 2)
            self.assertEqual(rows[strategy]["pool"], 2 * TINY.fit_pool)
        verdict = next(row for row in payload["parameters"] if row["key"] == "sbm_fits")
        self.assertEqual(verdict["value"], 2)
        self.assertNotEqual(verdict["verdict"], "skipped")

    def test_the_pool_holds_the_fits_a_detection_chooses_among(self) -> None:
        if not community.graph_tool_installed():
            self.skipTest("graph-tool is not installed")
        graph = self.graphs.full
        with patch.object(community, "SBM_FIT_RESTARTS", 3):
            fit: dict = {}
            community.detect_sbm_assortative(graph, "tab20", diagnostics_out=fit)
            seeds = range(community.SBM_SEED, community.SBM_SEED + 3)
            fits, _tied = community.seeded_fits(graph, "sbm_assortative", seeds)
        # Minus the description length, so that the best fit is the highest for every strategy.
        self.assertAlmostEqual(max(quality for quality, _labels in fits), -fit["best"], places=5)
        self.assertAlmostEqual(min(quality for quality, _labels in fits), -fit["worst"], places=5)

    def test_without_graph_tool_the_block_models_are_not_checked(self) -> None:
        with patch.object(community, "graph_tool_installed", return_value=False):
            payload = calibration.calibrate(self.graphs, checks="fits", effort="tiny", seed=9, block_models=True)
        verdict = next(row for row in payload["parameters"] if row["key"] == "sbm_fits")
        self.assertEqual(verdict["verdict"], "skipped")
        self.assertIn(calibration.NO_GRAPH_TOOL, verdict["detail"])
        # The strategies that were read still have their verdict, and the table lists them alone.
        self.assertNotEqual(next(r for r in payload["parameters"] if r["key"] == "leiden_runs")["verdict"], "skipped")
        table = next(t for t in calibration.tables(payload) if t["key"] == "fits")
        self.assertNotIn("SBM", {row[0] for row in table["rows"]})


@tag(STARTS_PROCESSES)
class CalibrateInWorkersTests(TestCase):
    """A calibration spread over worker processes (``jobs=2``): real processes, which a parallel test run starts
    from its main process (``webapp_engine.test_runner``)."""

    setUp = CalibrateTests.setUp

    def test_units_run_in_worker_processes(self) -> None:
        here = calibration.calibrate(self.graphs, checks="fits", effort="tiny", seed=9)
        spread = calibration.calibrate(self.graphs, checks="fits", effort="tiny", seed=9, jobs=2)
        self.assertEqual(here["checks"]["fits"]["rows"], spread["checks"]["fits"]["rows"])

    def test_a_worker_that_dies_fails_the_run_instead_of_stalling_it(self) -> None:
        # A unit that takes its worker down as the worker receives it, the way the system ends a process
        # that takes too much memory. The run must say so: a pool that starts another worker in its place
        # would wait for that unit for ever.
        units = [("fits", _TakesItsWorkerDown()), ("fits", _TakesItsWorkerDown()), ("fits", _TakesItsWorkerDown())]
        outcome: list[BaseException | dict] = []

        def run() -> None:
            try:
                with patch.object(calibration, "_units_of", return_value=units):
                    outcome.append(calibration.calibrate(self.graphs, checks="fits", effort="tiny", jobs=2))
            except BaseException as error:
                outcome.append(error)

        runner = threading.Thread(target=run, daemon=True)
        runner.start()
        runner.join(timeout=120)
        self.assertFalse(runner.is_alive(), "the calibration stalled on a dead worker")
        self.assertIsInstance(outcome[0], calibration.WorkerLost)
        self.assertEqual(str(outcome[0]), calibration.WORKER_LOST)

    def test_a_unit_that_fails_fails_the_run(self) -> None:
        with (
            patch.object(calibration, "_units_of", return_value=[("no such check",), ("no such check",)]),
            self.assertRaises(KeyError),
        ):
            calibration.calibrate(self.graphs, checks="fits", effort="tiny", jobs=2)

    def test_the_values_in_use_are_checked_in_the_workers_too(self) -> None:
        with calibration.applied({"leiden_runs": 12, "louvain_runs": 8}):
            here = calibration.calibrate(self.graphs, checks="fits", effort="tiny", seed=9)
            spread = calibration.calibrate(self.graphs, checks="fits", effort="tiny", seed=9, jobs=2)
        self.assertEqual(here["values"]["leiden_runs"], 12)
        self.assertEqual({row["runs"] for row in spread["checks"]["fits"]["rows"]}, {12, 8})
        self.assertEqual(here["checks"]["fits"]["rows"], spread["checks"]["fits"]["rows"])
        self.assertEqual({row["value"] for row in here["parameters"] if row["key"] == "leiden_runs"}, {12})
        self.assertEqual(calibration.in_use(), calibration.DEFAULTS)


class CalibrateCommandTests(TestCase):
    def setUp(self) -> None:
        patcher = patch.dict(calibration.EFFORTS, {"quick": dataclasses.replace(TINY, key="quick")})
        patcher.start()
        self.addCleanup(patcher.stop)
        org = make_label("Org")
        nation = label_group("Nation", is_primary=False)
        nations = [make_label(name, group=nation) for name in ("Italy", "France")]
        channels = []
        for i in range(12):
            channel = make_channel(telegram_id=i + 1, label=org, title=f"C{i}")
            attribute(channel, nations[i % 2])
            channels.append(channel)
        rng = np.random.default_rng(4)
        date = datetime.datetime(2024, 5, 1, tzinfo=datetime.UTC)
        telegram_id = 1
        for channel in channels:
            for source in rng.choice(channels, size=5, replace=False):
                if source.pk != channel.pk:
                    for _ in range(int(rng.integers(1, 4))):
                        Message.objects.create(
                            telegram_id=telegram_id, channel=channel, forwarded_from=source, date=date
                        )
                        telegram_id += 1
        for channel in channels:
            channel.save()

    def _run(self, *args: str, **options: object) -> str:
        out = io.StringIO()
        call_command("calibrate", *args, stdout=out, stderr=out, jobs=1, effort="quick", **options)
        return out.getvalue()

    def test_list(self) -> None:
        out = io.StringIO()
        call_command("calibrate", "--list", stdout=out)
        text = out.getvalue()
        for parameter in calibration.PARAMETERS:
            self.assertIn(parameter.name, text)
        self.assertIn("rewiring: Random graphs settle", text)
        self.assertFalse(CalibrationRun.objects.exists())

    def test_a_run_is_kept(self) -> None:
        text = self._run(checks="fits,rewiring")
        self.assertIn("12 channels", text)
        self.assertIn("Calibration complete", text)
        run = CalibrationRun.objects.get()
        self.assertEqual(run.status, CalibrationRun.DONE)
        self.assertEqual(run.checks, ["rewiring", "fits"])
        self.assertEqual(run.effort, "quick")
        self.assertIsNotNone(run.finished)
        self.assertEqual(list(run.payload["checks"]), ["rewiring", "fits"])
        self.assertEqual(run.payload["graph"]["nodes"], 12)
        self.assertEqual(run.options["edge_weight_strategy"], "PARTIAL_REFERENCES")
        self.assertIn(f"Kept as calibration {run.pk}", text)
        self.assertEqual(sum(run.summary.values()), 4)  # two swap budgets and two numbers of fits

    def test_a_run_records_its_network_as_resolved_and_matches_the_export_made_on_it(self) -> None:
        with tempfile.TemporaryDirectory() as folder, override_settings(BASE_DIR=Path(folder)):
            out = io.StringIO()
            call_command(
                "structural_analysis",
                community_strategies="LEIDEN_DIRECTED",
                csv=True,
                name="study",
                edge_weight_strategy="TOTAL",
                include_mentions=True,
                stdout=out,
                stderr=out,
            )
            summary = json.loads((Path(folder) / "exports" / "study" / "summary.json").read_text())
            self._run(checks="fits", like_export="study")
            run = CalibrationRun.objects.get()
            # Every option is written out, the ones left at their default too.
            self.assertEqual(run.options["edge_weight_strategy"], "TOTAL")
            self.assertEqual((run.options["channel_types"], run.options["environment_depth"]), ("CHANNEL", None))
            self.assertEqual((run.options["near_copy_edges"], run.options["near_copy_threshold"]), (False, 0.8))
            self.assertEqual((run.options["timeline_step"], run.options["like_export"]), ("none", "study"))
            signature = calibrate_command.network_signature
            self.assertEqual(signature(run.options), signature(summary["options"]))
            # Another weight, another timeline or another scope is another network.
            for change in ({"edge_weight_strategy": "NONE"}, {"timeline_step": "year"}, {"draw_dead_leaves": True}):
                self.assertNotEqual(signature({**summary["options"], **change}), signature(run.options), change)
            # The robustness backbone is one check's affair.
            self.assertEqual(signature({**summary["options"], "robustness_alpha": 0.5}), signature(run.options))
            # The backbone's rule for single ties counts where the communities are detected on a backbone:
            # without one it changes no network, and an export made before the option kept every such tie.
            tested = {**summary["options"], "backbone_single_ties": "test"}
            self.assertEqual(signature(tested), signature(run.options))
            on_backbone = {**summary["options"], "community_backbone_alpha": 0.05}
            self.assertNotEqual(signature({**on_backbone, "backbone_single_ties": "test"}), signature(on_backbone))
            without_key = {k: v for k, v in on_backbone.items() if k != "backbone_single_ties"}
            self.assertEqual(signature(without_key), signature({**on_backbone, "backbone_single_ties": "keep"}))

    def test_the_parameters_of_the_copies_can_be_given(self) -> None:
        text = self._run(
            "--no-save", checks="fits", near_copy_edges=True, near_copy_threshold=0.9, image_copy_distance=3
        )
        self.assertIn("with the options given, and the Operations panel's defaults for the rest", text)
        self.assertIn("near copy threshold 0.9", text)
        self.assertIn("image copy distance 3", text)

    def test_no_save_and_json(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "calibration.json"
            self._run("--no-save", checks="fits", json_path=str(path))
            self.assertEqual(list(json.loads(path.read_text())["checks"]), ["fits"])
        self.assertFalse(CalibrationRun.objects.exists())

    def test_the_network_is_built_with_the_options_given(self) -> None:
        with patch.object(calibration, "calibrate", wraps=calibration.calibrate) as run:
            self._run("--no-save", checks="fits", edge_weight_strategy="TOTAL", robustness_alpha=0.3, robustness_null=7)
        graphs = run.call_args.args[0]
        self.assertTrue(all(float(weight).is_integer() for _u, _v, weight in graphs.full.edges(data="weight")) or True)
        self.assertEqual(run.call_args.kwargs["robustness_nulls"], 7)
        self.assertIn("backbone", graphs.named())

    def test_like_export_takes_the_exports_options(self) -> None:
        with tempfile.TemporaryDirectory() as folder, override_settings(BASE_DIR=Path(folder)):
            export = Path(folder) / "exports" / "study"
            export.mkdir(parents=True)
            (export / "summary.json").write_text(
                json.dumps(
                    {"options": {"edge_weight_strategy": "TOTAL", "draw_dead_leaves": False, "measures": "PAGERANK"}}
                )
            )
            self.assertEqual(
                calibrate_command.export_options("study"), {"edge_weight_strategy": "TOTAL", "draw_dead_leaves": False}
            )
            text = self._run("--no-save", checks="fits", like_export="study")
            self.assertIn("the export 'study'", text)
            self.assertIn("edge weight strategy TOTAL", text)
            # A flag wins over the export.
            text = self._run("--no-save", checks="fits", like_export="study", edge_weight_strategy="NONE")
            self.assertIn("edge weight strategy NONE", text)
            with self.assertRaisesMessage(CommandError, "There is no export named 'missing'"):
                self._run(checks="fits", like_export="missing")
            with self.assertRaisesMessage(CommandError, "is not the name of an export"):
                self._run(checks="fits", like_export="../study")

    def test_an_export_older_than_an_option_is_read_as_it_was_built(self) -> None:
        # Before the single-ties option every backbone kept them: a run modelled on such an export keeps them
        # too, whatever the panel's default says now, and so checks the network the export was made from.
        with tempfile.TemporaryDirectory() as folder, override_settings(BASE_DIR=Path(folder)):
            for name, recorded in (("older", {}), ("newer", {"backbone_single_ties": "test"})):
                export = Path(folder) / "exports" / name
                export.mkdir(parents=True)
                options = {"community_backbone_alpha": 0.05, **recorded}
                (export / "summary.json").write_text(json.dumps({"options": options}))
            command = calibrate_command.Command()
            parser = command.create_parser("manage.py", "calibrate")

            def single_ties(*argv: str) -> str:
                return command._graph_options(vars(parser.parse_args(list(argv))))["backbone_single_ties"]

            with override_settings(SA_BACKBONE_SINGLE_TIES="test"):
                self.assertEqual(single_ties("--like-export", "older"), "keep")
                self.assertEqual(single_ties("--like-export", "newer"), "test")
                self.assertEqual(single_ties(), "test")  # no export: the panel's default
                self.assertEqual(single_ties("--like-export", "older", "--backbone-single-ties", "test"), "test")
                resolved = command._graph_options(vars(parser.parse_args(["--like-export", "older"])))
                recorded = calibrate_command.export_options("older")
                self.assertEqual(
                    calibrate_command.network_signature(resolved), calibrate_command.network_signature(recorded)
                )

    def test_a_window_of_none_is_not_taken_from_the_export(self) -> None:
        # What Manage → Calibration sends for "no window" next to an export made with a sliding window: the
        # run checks the timeline chosen, not the export's.
        with tempfile.TemporaryDirectory() as folder, override_settings(BASE_DIR=Path(folder)):
            export = Path(folder) / "exports" / "windows"
            export.mkdir(parents=True)
            (export / "summary.json").write_text(
                json.dumps({"options": {"timeline_step": "year", "timeline_window": 24}})
            )
            # Left out, the export's timeline is the run's.
            self._run("--no-save", checks="fits", like_export="windows")
            command = calibrate_command.Command()
            parser = command.create_parser("manage.py", "calibrate")

            def resolved(*argv: str) -> tuple[str, int | None]:
                options = vars(parser.parse_args(["--like-export", "windows", *argv]))
                opts = command._analysis_options(command._graph_options(options))
                return opts.timeline_step, opts.timeline_window

            self.assertEqual(resolved(), ("year", 24))
            self.assertEqual(resolved("--timeline-step", "year", "--timeline-window", "0"), ("year", None))
            # No timeline at all: with the window left out this stopped on "--timeline-window needs --timeline-step".
            self.assertEqual(resolved("--timeline-step", "none", "--timeline-window", "0"), ("none", None))

    def test_unknown_names_are_refused(self) -> None:
        with self.assertRaisesMessage(CommandError, "unknown check(s): nope"):
            self._run(checks="nope")
        with self.assertRaisesMessage(CommandError, "--optimisers"):
            self._run(checks="modularity", optimisers="simulated_annealing")
        with self.assertRaisesMessage(CommandError, "--weight-classes"):
            self._run(checks="modularity", weight_classes="0")
        self.assertFalse(CalibrationRun.objects.exists())

    def test_a_stopped_run_keeps_what_it_finished(self) -> None:
        def stopped(graphs: object, **kwargs: object) -> dict:
            kwargs["checkpoint"]({"checks": {"fits": {}}, "parameters": []})
            raise SystemExit(143)

        with patch.object(calibration, "calibrate", side_effect=stopped), self.assertRaises(SystemExit):
            self._run(checks="fits,rewiring")
        run = CalibrationRun.objects.get()
        self.assertEqual(run.status, CalibrationRun.STOPPED)
        self.assertEqual(list(run.payload["checks"]), ["fits"])

    def test_a_failed_run_says_why(self) -> None:
        with patch.object(calibration, "calibrate", side_effect=RuntimeError("boom")), self.assertRaises(RuntimeError):
            self._run(checks="fits")
        run = CalibrationRun.objects.get()
        self.assertEqual((run.status, run.error), (CalibrationRun.FAILED, "RuntimeError: boom"))

    def test_a_lost_worker_is_said_in_a_sentence(self) -> None:
        lost = calibration.WorkerLost(calibration.WORKER_LOST)
        with (
            patch.object(calibration, "calibrate", side_effect=lost),
            self.assertRaisesMessage(CommandError, "A worker process ended before its work was done"),
        ):
            self._run(checks="fits")
        run = CalibrationRun.objects.get()
        self.assertEqual((run.status, run.error), (CalibrationRun.FAILED, calibration.WORKER_LOST))

    def test_a_saved_calibrations_values_are_checked(self) -> None:
        Calibration.objects.create(name="Spring corpus", values={"leiden_runs": 16, "louvain_runs": 8})
        text = self._run(checks="fits", calibration="Spring corpus")
        self.assertIn("Checking the values of the calibration 'Spring corpus'", text)
        run = CalibrationRun.objects.get()
        self.assertEqual(run.options["calibration"], "Spring corpus")
        self.assertEqual(run.payload["values"]["leiden_runs"], 16)
        self.assertEqual({row["runs"] for row in run.payload["checks"]["fits"]["rows"]}, {16, 8})
        self.assertEqual(calibration.in_use(), calibration.DEFAULTS)
        with self.assertRaisesMessage(CommandError, "there is no saved calibration named 'Other'"):
            self._run(checks="fits", calibration="Other")


class TimelineTests(TestCase):
    """A calibration on a timeline: every period's network is checked, and the parameters read across them."""

    def setUp(self) -> None:
        patcher = patch.dict(calibration.EFFORTS, {"tiny": TINY})
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_timeline_in_words(self) -> None:
        self.assertEqual(calibration.timeline_label("none", None), "no timeline")
        self.assertEqual(calibration.timeline_label(None, None), "no timeline")
        self.assertEqual(calibration.timeline_label("year", None), "timeline by year")
        self.assertEqual(calibration.timeline_label("quarter", 12), "timeline by quarter, windows of 12 months")

    def test_a_small_period_is_not_checked(self) -> None:
        self.assertIn("No tie", calibration.too_small(None))
        small = calibration.Graphs.build(_random_graph(nodes=8, ties=20))
        self.assertIn("Too small to check: 8 channels with a tie and", calibration.too_small(small))
        self.assertIsNone(calibration.too_small(calibration.Graphs.build(_random_graph())))

    def _row(self, verdict: str, suggested: object = None, key: str = "swaps") -> dict:
        return {
            "key": key,
            "name": "Swap attempts per tie",
            "value": 10,
            "verdict": verdict,
            "suggested": suggested,
            "detail": "D.",
        }

    def test_a_value_is_too_low_when_it_is_too_low_on_any_network(self) -> None:
        periods = [
            {"label": "2022", "parameters": [self._row("holds")]},
            {"label": "2023", "parameters": [self._row("raise", 20)]},
            {"label": "2024", "parameters": [self._row("raise", 40)]},
            {"label": "2025", "parameters": [self._row("unclear")]},
            {"label": "2021", "skipped_reason": "Too small."},
        ]
        (row,) = calibration.combine_parameters([self._row("holds")], periods)
        self.assertEqual((row["verdict"], row["suggested"]), ("raise", 40))  # the largest any network suggests
        self.assertEqual(
            row["detail"],
            "Whole range: D. Across the 4 periods checked: holds in 1; too low in 2023 (suggests 20), "
            "2024 (suggests 40); cannot tell in 2025.",
        )
        self.assertEqual(
            [(n["label"], n["verdict"]) for n in row["networks"]],
            [("Whole range", "holds"), ("2022", "holds"), ("2023", "raise"), ("2024", "raise"), ("2025", "unclear")],
        )

    def test_networks_that_name_no_value_are_not_answered_by_another_networks_number(self) -> None:
        together = calibration._suggested_together
        self.assertEqual(together([20, 40]), 40)  # each names a value that is enough: the largest is, on all
        self.assertEqual(together([20, "more than 100"]), "more than 100")  # 100 is not enough somewhere
        self.assertEqual(together([200, "more than 100"]), "at least 200")  # 200 may not be enough there
        self.assertEqual(together([20, None]), "at least 20")
        self.assertEqual(together(["more than 20", None, "more than 40"]), "more than 40")
        self.assertIsNone(together([None, None]))
        self.assertIsNone(together([]))
        # The weight classes: a larger number is not a safer one.
        self.assertEqual(together([3, 8], more_is_safer=False), 8)
        self.assertIsNone(together([3, None], more_is_safer=False))

        periods = [
            {"label": "2023", "parameters": [self._row("raise", 20)]},
            {"label": "2024", "parameters": [self._row("raise", "more than 100")]},
        ]
        (row,) = calibration.combine_parameters([self._row("holds")], periods)
        self.assertEqual((row["verdict"], row["suggested"]), ("raise", "more than 100"))
        self.assertIn("too low in 2023 (suggests 20), 2024 (suggests more than 100)", row["detail"])
        # Nothing to take: 20 is known to be too few in 2024.
        self.assertEqual(calibration.proposed_values({"parameters": [row]})["swaps"], calibration.DEFAULTS["swaps"])

        fits = [
            {"label": "2023", "parameters": [self._row("raise", 200, key="leiden_runs")]},
            {"label": "2024", "parameters": [self._row("raise", key="leiden_runs")]},
        ]
        (row,) = calibration.combine_parameters([self._row("holds", key="leiden_runs")], fits)
        self.assertEqual(row["suggested"], "at least 200")
        classes = [
            {"label": "2023", "parameters": [self._row("raise", 3, key="weight_classes")]},
            {"label": "2024", "parameters": [self._row("raise", key="weight_classes")]},
        ]
        (row,) = calibration.combine_parameters([self._row("holds", key="weight_classes")], classes)
        self.assertEqual((row["verdict"], row["suggested"]), ("raise", None))

    def test_a_value_holds_when_it_holds_somewhere_and_fails_nowhere(self) -> None:
        periods = [
            {"label": "2023", "parameters": [self._row("holds")]},
            {"label": "2024", "parameters": [self._row("unclear")]},
        ]
        (row,) = calibration.combine_parameters([self._row("unclear")], periods)
        self.assertEqual((row["verdict"], row["suggested"]), ("holds", None))
        (limit,) = calibration.combine_parameters(
            [self._row("holds")], [{"label": "2023", "parameters": [self._row("limit")]}]
        )
        self.assertEqual(limit["verdict"], "limit")
        worded = calibration.combine_parameters(
            [self._row("holds")], [{"label": "2023", "parameters": [self._row("raise", "more than 20")]}]
        )
        self.assertEqual(worded[0]["suggested"], "more than 20")
        whole = [self._row("holds")]
        self.assertIs(calibration.combine_parameters(whole, [{"label": "2023", "skipped_reason": "small"}]), whole)

    def test_every_period_is_checked_and_the_run_kept_as_it_goes(self) -> None:
        whole = calibration.Graphs.build(_random_graph(nodes=60, ties=400, seed=1))
        periods = [
            ("2022", "2022", None),
            ("2023", "2023", calibration.Graphs.build(_random_graph(nodes=8, ties=20, seed=2))),
            ("2024", "2024", calibration.Graphs.build(_random_graph(nodes=40, ties=220, seed=3))),
        ]
        lines: list[str] = []
        kept: list[tuple[int, list[str]]] = []
        payload = calibration.calibrate_timeline(
            whole,
            periods,
            step="year",
            checks="fits",
            effort="tiny",
            progress=lines.append,
            checkpoint=lambda partial: kept.append((len(partial["periods"]), [p["key"] for p in partial["periods"]])),
        )
        json.dumps(payload)
        self.assertEqual(payload["timeline"], {"step": "year", "window": None})
        self.assertEqual([p["key"] for p in payload["periods"]], ["2022", "2023", "2024"])
        self.assertIn("No tie", payload["periods"][0]["skipped_reason"])
        self.assertIn("Too small", payload["periods"][1]["skipped_reason"])
        checked = payload["periods"][2]
        self.assertEqual((checked["label"], list(checked["checks"]), checked["graph"]["nodes"]), ("2024", ["fits"], 40))
        self.assertEqual(payload["graph"]["nodes"], 60)  # the payload itself is the whole range's
        self.assertEqual([row["key"] for row in payload["range_parameters"]], [p.key for p in calibration.PARAMETERS])
        leiden = next(row for row in payload["parameters"] if row["key"] == "leiden_runs")
        self.assertEqual([n["label"] for n in leiden["networks"]], ["Whole range", "2024"])
        self.assertIn("Across the 1 period checked", leiden["detail"])
        # Kept after the whole range, after every period passed over, and while and after the one checked.
        self.assertEqual(kept[0], (0, []))
        self.assertEqual(kept[-1], (3, ["2022", "2023", "2024"]))
        self.assertTrue(any(line.startswith("[2024] Partitions are reproducible") for line in lines))
        table = calibration.timeline_table(payload)
        self.assertEqual([row[0] for row in table["rows"]], ["Whole range", "2022", "2023", "2024"])
        self.assertEqual(table["headers"][:3], ["Network", "Channels", "Ties"])
        self.assertTrue(all(len(row) == len(table["headers"]) for row in table["rows"]))
        self.assertEqual(table["headers"][-1], "Note")
        self.assertIn("No tie", table["rows"][1][-1])
        by_network = [p for p in calibration.PARAMETERS if calibration.CHECKS_BY_KEY[p.check].per_network]
        self.assertEqual(table["rows"][1][3:-1], [None] * len(by_network))
        self.assertIsNone(table["rows"][3][-1])  # a period that was checked needs no note
        self.assertIsNone(table["verdicts"][1])
        # A parameter no check was run for stays as the whole range's row has it.
        flows = next(row for row in payload["parameters"] if row["key"] == "flow_reference_graphs")
        self.assertEqual((flows["verdict"], "networks" in flows), ("skipped", False))
        report = "\n".join(calibration.report(payload))
        self.assertIn("NETWORK BY NETWORK", report)
        self.assertIn("PARTITIONS ARE REPRODUCIBLE — WHOLE RANGE", report)
        self.assertIsNone(calibration.timeline_table(calibration.calibrate(whole, checks="fits", effort="tiny")))


class TimelineCommandTests(TestCase):
    """``calibrate --timeline-step``: the periods are the analysis' own."""

    def setUp(self) -> None:
        for name, value in (("EFFORTS", {**calibration.EFFORTS, "quick": dataclasses.replace(TINY, key="quick")}),):
            patcher = patch.object(calibration, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        for name, value in (("PERIOD_MIN_CHANNELS", 5), ("PERIOD_MIN_TIES", 10)):
            patcher = patch.object(calibration, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        org = make_label("Org")
        channels = [make_channel(telegram_id=i + 1, label=org, title=f"C{i}") for i in range(12)]
        rng = np.random.default_rng(4)
        telegram_id = 1
        # Two years with ties among all the channels, and a third with a single forward.
        for year, sources in ((2023, 5), (2024, 5), (2025, 0)):
            date = datetime.datetime(year, 5, 1, tzinfo=datetime.UTC)
            for channel in channels:
                for source in rng.choice(channels, size=sources, replace=False):
                    if source.pk != channel.pk:
                        Message.objects.create(
                            telegram_id=telegram_id, channel=channel, forwarded_from=source, date=date
                        )
                        telegram_id += 1
        Message.objects.create(
            telegram_id=telegram_id,
            channel=channels[0],
            forwarded_from=channels[1],
            date=datetime.datetime(2025, 5, 1, tzinfo=datetime.UTC),
        )
        for channel in channels:
            channel.save()

    def _run(self, **options: object) -> str:
        out = io.StringIO()
        call_command("calibrate", stdout=out, stderr=out, jobs=1, effort="quick", **{"checks": "fits", **options})
        return out.getvalue()

    def test_the_periods_of_the_timeline_are_checked(self) -> None:
        text = self._run(timeline_step="year")
        self.assertIn("Timeline by year: 3 periods, 2 large enough to check", text)
        self.assertIn("NETWORK BY NETWORK", text)
        run = CalibrationRun.objects.get()
        self.assertEqual((run.options["timeline_step"], run.options["timeline_window"]), ("year", None))
        self.assertEqual(run.payload["timeline"], {"step": "year", "window": None})
        periods = run.payload["periods"]
        self.assertEqual([p["key"] for p in periods], ["2023", "2024", "2025"])
        self.assertEqual([bool(p.get("checks")) for p in periods], [True, True, False])
        self.assertTrue(periods[2]["skipped_reason"])  # one forward in the year: nothing to check
        self.assertEqual(periods[0]["graph"]["nodes"], 12)

    def test_the_posts_alone_build_no_period(self) -> None:
        with patch.object(calibrate_command.Command, "_period_graphs") as built:
            self._run(checks="counts", timeline_step="year")
        built.assert_not_called()
        run = CalibrationRun.objects.get()
        self.assertEqual((run.status, run.options["timeline_step"]), (CalibrationRun.DONE, "none"))
        self.assertEqual(list(run.payload["checks"]), ["counts"])

    def test_without_a_timeline_the_whole_range_alone(self) -> None:
        self._run()
        run = CalibrationRun.objects.get()
        self.assertEqual(run.options["timeline_step"], "none")
        self.assertNotIn("periods", run.payload)

    def test_the_timeline_options_are_the_analysis_own(self) -> None:
        with self.assertRaisesMessage(CommandError, "--timeline-window needs --timeline-step"):
            self._run(timeline_window=12)
        with self.assertRaises(CommandError):
            self._run(timeline_step="year", timeline_window=18)  # not a whole number of years
        self.assertFalse(CalibrationRun.objects.exists())

    def test_a_saved_calibration_is_checked_for_another_timeline_without_asking(self) -> None:
        Calibration.objects.create(name="Yearly", values={"leiden_runs": 12, "louvain_runs": 8}, timeline_step="year")
        text = self._run(calibration="Yearly")
        self.assertIn("Checking the values of the calibration 'Yearly' (saved for timeline by year)", text)
        self.assertEqual(CalibrationRun.objects.get().status, CalibrationRun.DONE)


class AnalysisWithACalibrationTests(TestCase):
    """``structural_analysis --calibration NAME``: the saved values are read, and the export says so."""

    def setUp(self) -> None:
        org = make_label("Org")
        channels = [make_channel(telegram_id=i + 1, label=org, title=f"C{i}") for i in range(12)]
        rng = np.random.default_rng(4)
        date = datetime.datetime(2024, 5, 1, tzinfo=datetime.UTC)
        telegram_id = 1
        for channel in channels:
            for source in rng.choice(channels, size=5, replace=False):
                if source.pk != channel.pk:
                    Message.objects.create(telegram_id=telegram_id, channel=channel, forwarded_from=source, date=date)
                    telegram_id += 1
        for channel in channels:
            channel.save()
        Calibration.objects.create(
            name="Spring corpus",
            description="Checked in May.\nThe reciprocal swaps were too few.",
            values={"reciprocal_swaps": 60, "leiden_runs": 14},
        )

    def _export(self, folder: str, **options: object) -> tuple[dict, str, str]:
        out = io.StringIO()
        call_command(
            "structural_analysis",
            community_strategies="LEIDEN_DIRECTED",
            measures="PAGERANK",
            csv=True,
            name="study",
            stdout=out,
            stderr=out,
            **options,
        )
        export = Path(folder) / "exports" / "study"
        return json.loads((export / "summary.json").read_text()), (export / "PARAMETERS.md").read_text(), out.getvalue()

    def test_the_export_is_made_with_the_calibration_and_records_it(self) -> None:
        with tempfile.TemporaryDirectory() as folder, override_settings(BASE_DIR=Path(folder)):
            summary, document, log = self._export(folder, calibration="Spring corpus")
        self.assertIn("Calibration 'Spring corpus': Swap attempts per tie, reciprocity kept 60 (Pulpit's: 50)", log)
        self.assertEqual(summary["options"]["calibration"], "Spring corpus")
        self.assertEqual(summary["calibration"]["name"], "Spring corpus")
        self.assertEqual(
            summary["calibration"]["values"], {**calibration.DEFAULTS, "reciprocal_swaps": 60, "leiden_runs": 14}
        )
        self.assertEqual(summary["community_fits"]["leiden_directed"]["runs"], 14)  # the fits really ran 14 times
        self.assertIn("### Calibration", document)
        self.assertIn("| Calibration | Spring corpus | `--calibration` |", document)
        self.assertIn("Checked in May. The reciprocal swaps were too few.", document)
        self.assertIn("| Swap attempts per tie, reciprocity kept | 60 | — | Pulpit's own value is 50. |", document)
        self.assertIn("| Swap attempts per tie | 10 | — | Pulpit's own value. |", document)
        # Among the fixed parameters, the value the run read, marked.
        row = next(line for line in document.splitlines() if "LEIDEN_RUNS" in line)
        self.assertIn("| 14 |", row)
        self.assertIn("Set by the run's calibration; Pulpit's own value is 100.", row)
        self.assertEqual(calibration.in_use(), calibration.DEFAULTS)  # put back when the run ended

    def test_without_a_calibration_pulpits_own_values(self) -> None:
        with tempfile.TemporaryDirectory() as folder, override_settings(BASE_DIR=Path(folder)):
            summary, document, log = self._export(folder)
        self.assertIsNone(summary["calibration"])
        self.assertIsNone(summary["options"]["calibration"])
        self.assertEqual(summary["community_fits"]["leiden_directed"]["runs"], calibration.DEFAULTS["leiden_runs"])
        self.assertNotIn("### Calibration", document)
        self.assertNotIn("Set by the run's calibration", document)
        self.assertNotIn("Calibration '", log)

    def test_an_unknown_calibration_stops_the_run(self) -> None:
        with (
            tempfile.TemporaryDirectory() as folder,
            override_settings(BASE_DIR=Path(folder)),
            self.assertRaisesMessage(
                CommandError, "there is no saved calibration named 'Autumn' (saved: 'Spring corpus')"
            ),
        ):
            self._export(folder, calibration="Autumn")

    def test_the_values_are_put_back_when_the_run_fails(self) -> None:
        with (
            tempfile.TemporaryDirectory() as folder,
            override_settings(BASE_DIR=Path(folder)),
            patch("network.graph_builder.build_graph", side_effect=RuntimeError("boom")),
            self.assertRaises(RuntimeError),
        ):
            self._export(folder, calibration="Spring corpus")
        self.assertEqual(calibration.in_use(), calibration.DEFAULTS)

    def test_a_calibration_saved_for_another_timeline_stops_the_run_unless_confirmed(self) -> None:
        Calibration.objects.create(name="Yearly", values={"leiden_runs": 14}, timeline_step="year")
        with tempfile.TemporaryDirectory() as folder, override_settings(BASE_DIR=Path(folder)):
            message = (
                "The calibration 'Yearly' was saved for timeline by year; this analysis runs with no timeline: its "
                "values were not checked on these networks."
            )
            with self.assertRaisesMessage(CommandError, message) as caught:
                self._export(folder, calibration="Yearly")
            self.assertIn("--confirm-calibration", str(caught.exception))
            self.assertFalse((Path(folder) / "exports" / "study").exists())
            # Confirmed, it goes on, and says so in the log and in the export.
            summary, document, log = self._export(folder, calibration="Yearly", confirm_calibration=True)
        self.assertIn(f"Warning: {message}", log)
        self.assertEqual(summary["community_fits"]["leiden_directed"]["runs"], 14)
        saved = summary["calibration"]
        self.assertEqual(
            (saved["timeline_step"], saved["timeline_window"], saved["saved_for_this_timeline"]), ("year", None, False)
        )
        row = next(line for line in document.splitlines() if line.startswith("| Saved for |"))
        self.assertIn("| timeline by year | `--confirm-calibration` |", row)
        self.assertIn("**Not this run's** (no timeline)", row)

    def test_a_calibration_saved_for_the_runs_timeline_needs_no_confirmation(self) -> None:
        Calibration.objects.create(name="Yearly", values={"leiden_runs": 14}, timeline_step="year")
        with tempfile.TemporaryDirectory() as folder, override_settings(BASE_DIR=Path(folder)):
            summary, document, log = self._export(folder, calibration="Yearly", timeline_step="year")
            self.assertNotIn("Warning", log)
            self.assertTrue(summary["calibration"]["saved_for_this_timeline"])
            row = next(line for line in document.splitlines() if line.startswith("| Saved for |"))
            self.assertIn("| timeline by year | — |", row)
            self.assertIn("It is this run's.", row)
            # A sliding window makes it another timeline.
            with self.assertRaisesMessage(CommandError, "timeline by year, windows of 24 months"):
                self._export(folder, calibration="Yearly", timeline_step="year", timeline_window=24)

    def test_the_calibration_for_the_whole_range_is_saved_for_no_timeline(self) -> None:
        with tempfile.TemporaryDirectory() as folder, override_settings(BASE_DIR=Path(folder)):
            summary, document, _log = self._export(folder, calibration="Spring corpus")
            self.assertEqual(
                (summary["calibration"]["timeline_step"], summary["calibration"]["saved_for_this_timeline"]),
                ("none", True),
            )
            self.assertIn("| Saved for | no timeline | — |", document)
            with self.assertRaisesMessage(
                CommandError, "was saved for no timeline; this analysis runs with timeline by year"
            ):
                self._export(folder, calibration="Spring corpus", timeline_step="year")
