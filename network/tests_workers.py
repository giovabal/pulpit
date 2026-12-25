"""The worker processes of a structural analysis (``network.workers``), and the rule they stand on: an analysis
writes the same files whatever the number of workers."""

import datetime
import importlib.util
import io
import json
import logging
import os
import pickle
import shutil
import tempfile
import threading
import time
from pathlib import Path
from unittest.mock import patch

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase, TestCase, override_settings, tag

from network import community, label_mixing, workers
from network.management.commands.structural_analysis import Command
from webapp.models import LabelGroup, Message
from webapp.test_helpers import make_channel, make_label
from webapp_engine.test_runner import STARTS_PROCESSES

# graph-tool, which the block models need, is not installable by pip: a test that fits one does without it.
HAS_GRAPH_TOOL = importlib.util.find_spec("graph_tool") is not None


def _swaps_per_edge() -> int:
    """What a worker reads of a calibrated constant."""
    from network.robustness import null_model

    return null_model.SWAPS_PER_EDGE


def _warn_and_answer(value: int) -> int:
    logging.disable(logging.NOTSET)  # the test settings silence logging, in a worker of the tests too
    logging.getLogger("network.tests_workers").warning("a warning from a worker")
    return value * 2


def _fail() -> None:
    raise ValueError("no such thing")


def _die_or_answer(number: int) -> int:
    """The first computation kills its worker, as the system does to a process that takes too much memory."""
    if number == 0:
        os._exit(1)
    time.sleep(0.2)
    return number


class TaskTests(SimpleTestCase):
    def test_one_job_computes_here_when_the_result_is_asked_for(self) -> None:
        done: list[int] = []
        pool = workers.Workers(1)
        self.assertFalse(pool.spread)
        task = pool.submit(lambda value: done.append(value) or value + 1, 41)
        # Nothing yet: a run in one process computes each thing where it always did.
        self.assertEqual(done, [])
        self.assertEqual(task.result(), 42)
        self.assertEqual(task.result(), 42)
        self.assertEqual(done, [41])
        pool.close()  # nothing to stop

    def test_the_libraries_are_told_one_thread_unless_someone_chose(self) -> None:
        environment = {"OMP_NUM_THREADS": "4"}
        told = workers.one_thread_each(environment)
        self.assertEqual(told["OMP_NUM_THREADS"], "4")
        self.assertEqual({told[name] for name in workers.THREAD_VARIABLES if name != "OMP_NUM_THREADS"}, {"1"})
        self.assertEqual(set(environment), set(workers.THREAD_VARIABLES))

    def test_half_the_processors_eight_at_most(self) -> None:
        for processors, jobs in ((1, 1), (2, 1), (4, 2), (24, 8), (None, 1)):
            with patch("network.workers.os.cpu_count", return_value=processors):
                self.assertEqual(workers.default_jobs(), jobs, processors)

    def test_a_worker_leaves_when_the_analysis_is_gone(self) -> None:
        looks = iter([100, 100, 7])  # the third look finds another parent: the analysis has ended

        class Left(Exception):
            pass

        def leave(code: int) -> None:
            raise Left(code)

        with (
            patch("network.workers.time.sleep"),
            patch("network.workers.os.getppid", lambda: next(looks)),
            patch("network.workers.os._exit", leave),
            self.assertRaises(Left),
        ):
            workers._leave_with_the_analysis(100)


class BehindTests(SimpleTestCase):
    """What is handed out behind everything else goes to a worker only when one has nothing to do."""

    def setUp(self) -> None:
        from concurrent.futures import Future

        self.pool = workers.Workers(2)
        self.addCleanup(self.pool.close)
        self.given: list[tuple[str, Future]] = []
        self.givers: set[str] = set()

        class Executor:
            def submit(_self, _call, payload):
                _function, args, _kwargs = pickle.loads(payload)
                future: Future = Future()
                self.givers.add(threading.current_thread().name)
                self.given.append((args[0], future))
                return future

            def shutdown(_self, **_kwargs):
                pass

        executor = Executor()
        self.pool._executor = lambda: executor  # the scheduling alone: nothing is computed

    def _finish(self, name: str) -> None:
        next(future for given, future in self.given if given == name).set_result((name.upper(), [], ""))

    def _names(self, expected: list[str]) -> list[str]:
        """What the workers were given, once the thread that gives out has had the time to give
        ``expected``: it works on its own time."""
        deadline = time.monotonic() + 5
        while [name for name, _ in self.given] != expected and time.monotonic() < deadline:
            time.sleep(0.01)
        time.sleep(0.05)  # and nothing more than that
        return [name for name, _ in self.given]

    def test_only_as_many_as_there_are_workers_and_what_is_asked_plainly_does_not_wait(self) -> None:
        behind = [self.pool.submit_behind(str, name) for name in ("a", "b", "c", "d")]
        self.assertEqual(self._names(["a", "b"]), ["a", "b"])  # two workers: two given, two wait
        plain = self.pool.submit(str, "now")
        # Asked plainly, it is with the workers at once, ahead of what waits behind.
        self.assertEqual(self._names(["a", "b", "now"]), ["a", "b", "now"])
        self._finish("a")
        self.assertEqual(self._names(["a", "b", "now"]), ["a", "b", "now"])  # both workers are still taken
        self._finish("now")
        self.assertEqual(plain.result(), "NOW")
        self.assertEqual(self._names(["a", "b", "now", "c"]), ["a", "b", "now", "c"])
        for name in ("b", "c"):
            self._finish(name)
        self.assertEqual(self._names(["a", "b", "now", "c", "d"])[-1], "d")
        self._finish("d")
        self.assertEqual([task.result() for task in behind], ["A", "B", "C", "D"])
        # What waited was given by a thread of this object, never by whoever told of a finished task: the
        # pool tells from its own thread, sometimes while holding its lock.
        self.assertEqual(self.givers, {threading.current_thread().name, "pulpit-workers-behind"})

    def test_what_still_waits_when_the_run_ends_is_dropped(self) -> None:
        from concurrent.futures import CancelledError

        tasks = [self.pool.submit_behind(str, name) for name in ("a", "b", "c")]
        self.assertEqual(self._names(["a", "b"]), ["a", "b"])
        self.pool.close()
        with self.assertRaises(CancelledError):
            tasks[2].result()
        self._finish("a")  # a worker finishing after the end gives nothing more out
        self.assertEqual(self._names(["a", "b"]), ["a", "b"])
        with self.assertRaises(CancelledError):  # nor is anything taken behind after the end
            self.pool.submit_behind(str, "late").result()

    def test_a_task_that_cannot_be_sent_fails_alone(self) -> None:
        unsendable = self.pool.submit_behind(str, lambda: None)  # a lambda cannot be turned into bytes
        with self.assertRaises(Exception) as caught:
            unsendable.result()
        # The refusal is pickle's own. Its class and its words change with the Python (3.13 says "Can't get
        # local object", without the word pickle), so it is read beside what pickle says here of such a task.
        with self.assertRaises(type(caught.exception)) as refused:
            pickle.dumps(lambda: None)
        said, expected = (str(error.exception).partition("<lambda>")[0] for error in (caught, refused))
        self.assertEqual(said, expected)
        fine = self.pool.submit_behind(str, "a")
        self.assertEqual(self._names(["a"]), ["a"])
        self._finish("a")
        self.assertEqual(fine.result(), "A")

    def test_one_process_hands_nothing_out(self) -> None:
        done: list[str] = []
        task = workers.Workers(1).submit_behind(done.append, "computed here")
        self.assertEqual(done, [])
        task.result()
        self.assertEqual(done, ["computed here"])


@tag(STARTS_PROCESSES)
class RealWorkersTests(SimpleTestCase):
    """Two real worker processes. They are fresh interpreters: what they run is named, never sent."""

    def setUp(self) -> None:
        self.pool = workers.Workers(2, calibration_values={"swaps": 23})
        self.addCleanup(self.pool.close)

    def test_the_results_the_calibration_the_warnings_and_the_failures(self) -> None:
        self.assertTrue(self.pool.spread)
        tasks = [self.pool.submit(pow, 2, exponent) for exponent in range(6)]
        self.assertEqual([task.result() for task in tasks], [1, 2, 4, 8, 16, 32])
        # The run's calibration is set in every worker: its values are module constants of this process only.
        self.assertEqual(self.pool.submit(_swaps_per_edge).result(), 23)
        self.assertNotEqual(_swaps_per_edge(), 23)
        # A worker's warning is said again here, by the analysis' own logging.
        logging.disable(logging.NOTSET)
        self.addCleanup(logging.disable, logging.CRITICAL)
        with self.assertLogs("network.tests_workers", level="WARNING") as logs:
            self.assertEqual(self.pool.submit(_warn_and_answer, 21).result(), 42)
        self.assertEqual(logs.output, ["WARNING:network.tests_workers:a warning from a worker"])
        # What a computation raises is raised where its result is taken.
        with self.assertRaisesMessage(ValueError, "no such thing"):
            self.pool.submit(_fail).result()
        # Handed out behind, more than there are workers: all are computed, each answer where it is taken.
        behind = [self.pool.submit_behind(pow, 3, exponent) for exponent in range(7)]
        self.assertEqual(self.pool.submit(pow, 2, 10).result(), 1024)
        self.assertEqual([task.result() for task in behind], [1, 3, 9, 27, 81, 243, 729])
        with self.assertRaisesMessage(ValueError, "no such thing"):
            self.pool.submit_behind(_fail).result()
        # A worker receives what it is handed as it is when handed out, whatever is done to it next: the
        # pool itself would read it later, from a thread of its own.
        handed = {"as": "handed out"}
        task = self.pool.submit(dict, handed)
        handed["changed"] = "afterwards"
        self.assertEqual(task.result(), {"as": "handed out"})

    def test_a_worker_that_dies_fails_the_run_instead_of_stalling_it(self) -> None:
        from concurrent.futures.process import BrokenProcessPool

        # More behind than there are workers, and the first one takes its worker down with it: what waits
        # must be told, not left waiting for a pool that gives nothing back any more.
        tasks = [self.pool.submit_behind(_die_or_answer, number) for number in range(8)]
        outcomes: list[str] = []

        def take_all() -> None:
            for task in tasks:
                try:
                    outcomes.append(str(task.result()))
                except BrokenProcessPool:
                    outcomes.append("broken")

        taker = threading.Thread(target=take_all, daemon=True)
        taker.start()
        taker.join(timeout=60)
        self.assertFalse(taker.is_alive(), "the run stalled on a dead worker")
        self.assertEqual(len(outcomes), 8)
        self.assertIn("broken", outcomes)
        closing = threading.Thread(target=lambda: self.pool.close(at_once=True), daemon=True)
        closing.start()
        closing.join(timeout=30)
        self.assertFalse(closing.is_alive(), "closing stalled on a dead worker")


class AsIfApart(workers.Workers):
    """Workers without processes: a computation is handed out as it would be — named, its arguments copied
    through ``pickle`` — and computed at once in this process, which has the tests' database."""

    spread = True

    def __init__(self, jobs: int = 1, *, calibration_values: dict | None = None) -> None:
        super().__init__(1, calibration_values=calibration_values)
        self.handed: list[str] = []

    def submit(self, function, /, *args, **kwargs) -> workers.Task:
        self.handed.append(function.__name__)
        function, args, kwargs = pickle.loads(pickle.dumps((function, args, kwargs)))
        value = pickle.loads(pickle.dumps(function(*args, **kwargs)))
        return workers.Task(lambda: value)

    submit_behind = submit


class DetectionApartTests(TestCase):
    def test_a_detection_apart_finds_what_the_detection_writes(self) -> None:
        import networkx as nx

        graph = nx.DiGraph()
        for group in (range(0, 6), range(6, 12)):
            for u in group:
                for v in group:
                    if u != v:
                        graph.add_edge(str(u), str(v), weight=1.0, weight_raw=1.0)
        graph.add_edge("0", "6", weight=0.1, weight_raw=0.1)
        channel_dict = {node: {"data": {}} for node in graph}
        instance = community.StrategyInstance("LEIDEN")
        fit: dict = {}
        stability = community.AssignmentStability()
        expected = community.detect(
            instance, "vaporwave", graph, channel_dict, diagnostics_out=fit, stability_out=stability
        )
        found = community.detect_apart(instance, "vaporwave", graph, channel_dict)
        self.assertEqual((found.community_map, found.palette), expected)
        self.assertEqual((found.fit, found.stability), (fit, stability))
        self.assertIsNone(found.confidence)
        self.assertTrue(community.worth_a_worker("LEIDEN") and community.worth_a_worker("LOUVAIN"))
        self.assertFalse(community.worth_a_worker("KCORE") or community.worth_a_worker("LABELGROUP3"))
        # A block model is not handed out whole: its fits are, one by one.
        self.assertFalse(community.worth_a_worker("SBM") or community.worth_a_worker("SBM_ASSORTATIVE"))
        self.assertTrue(community.is_sbm_family("SBM") and community.is_sbm_family("sbm_assortative"))
        # A block model's confidence comes back as a value and is written by the analysis.
        confidence = {"0": 0.75}
        sbm = community.StrategyInstance("SBM")
        community.take_detection(graph, channel_dict, sbm, community.Detection({}, {}, {}, stability, confidence))
        self.assertEqual(channel_dict["0"]["data"][community.sbm_confidence_key(sbm.key)], 0.75)


class BlockModelFitsTests(SimpleTestCase):
    """The fits of a block model each have a seed of their own: a fit is the same wherever it is made, and a
    detection reports the same partition whether its fits are made in a row or handed out."""

    def setUp(self) -> None:
        if not HAS_GRAPH_TOOL:
            self.skipTest("graph-tool not installed")
        import networkx as nx
        import numpy as np

        rng = np.random.default_rng(8)
        self.graph = nx.DiGraph()
        self.graph.add_nodes_from(str(i) for i in range(36))
        while self.graph.number_of_edges() < 260:
            u, v = (int(x) for x in rng.integers(36, size=2))
            if u != v and (u % 3 == v % 3 or rng.random() < 0.12):  # three knots and a few ties across
                self.graph.add_edge(str(u), str(v), weight=1.0, weight_raw=1.0)

    def test_a_fit_does_not_depend_on_the_fits_before_it(self) -> None:
        model = community.sbm_model(self.graph, "NESTED")
        in_a_row = [community.sbm_fit(model, index) for index in (0, 1, 2, 3)]
        alone = community.sbm_fit(model, 3)
        self.assertEqual(in_a_row[3][0], alone[0])
        self.assertEqual(in_a_row[3][1].tolist(), alone[1].tolist())

    def test_a_detection_from_handed_out_fits_is_the_detection(self) -> None:
        with patch.object(community, "SBM_FIT_RESTARTS", 6):
            for instance in (
                community.StrategyInstance("SBM", (("mode", "NESTED"),)),
                community.StrategyInstance("SBM", (("mode", "FLAT"), ("refine", "MCMC"))),
                community.StrategyInstance("SBM_ASSORTATIVE"),
            ):
                channel_dict = {node: {"data": {}} for node in self.graph}
                fit: dict = {}
                alone = community.detect(instance, "vaporwave", self.graph, channel_dict, diagnostics_out=fit)
                pool = AsIfApart()
                handed = community.hand_out_sbm_fits(pool, instance, self.graph)
                self.assertEqual(pool.handed, ["sbm_fit"] * 6, instance.token())
                apart_dict = {node: {"data": {}} for node in self.graph}
                apart_fit: dict = {}
                apart = community.detect(
                    instance, "vaporwave", self.graph, apart_dict, diagnostics_out=apart_fit, sbm_fits=handed
                )
                self.assertEqual(apart, alone, instance.token())
                self.assertEqual(apart_fit, fit, instance.token())
                self.assertEqual(apart_dict, channel_dict, instance.token())  # the MCMC's confidence too
                self.assertEqual(fit["runs"], 6)


class SameExportTests(TestCase):
    """The rule: the files of an analysis do not depend on the worker processes."""

    def setUp(self) -> None:
        group = LabelGroup.objects.filter(is_primary=True).first()
        if group is not None and not group.is_partition:
            group.is_partition = True
            group.save()
        labels = [make_label("North", color="#FF0000"), make_label("South", color="#0000FF")]
        channels = [make_channel(telegram_id=1000 + i, label=labels[i % 2], title=f"C{i}") for i in range(8)]
        n = 1
        for year in (2023, 2024):
            day = datetime.datetime(year, 3, 1, tzinfo=datetime.UTC)
            for i, a in enumerate(channels):
                for j, b in enumerate(channels):
                    # Two knots of channels and a few ties across, the second year a little denser.
                    if i != j and ((i < 4) == (j < 4) or (i + j + year) % 5 == 0):
                        Message.objects.create(
                            telegram_id=n, channel=a, date=day + datetime.timedelta(hours=n), forwarded_from=b
                        )
                        n += 1
                # Three sites of five for each channel: pairs of channels share sites, for the co-linking tests.
                sites = " ".join(f"https://site{k}.example/page" for k in (i % 3, (i + 1) % 3, 3 + i % 2))
                Message.objects.create(telegram_id=n, channel=a, date=day + datetime.timedelta(hours=n), message=sites)
                n += 1

    FLAGS = (
        "--graph-2d",
        "--graph-3d",
        "--layouts-2d",
        "FA2,KAMADA_KAWAI,CIRCULAR",
        "--layouts-3d",
        "FA2,KAMADA_KAWAI,SPECTRAL",
        "--html",
        "--csv",
        "--community-strategies",
        # Without graph-tool the two runs are compared on everything but the block models.
        "LEIDEN,LEIDEN_DIRECTED" + (",SBM(mode=FLAT),SBM_ASSORTATIVE" if HAS_GRAPH_TOOL else ""),
        "--measures",
        "PAGERANK",
        "--network-stat-groups",
        "SIZE,HOMOPHILY",
        "--robustness",
        "--robustness-runs",
        "3",
        "--robustness-null",
        "2",
        "--mrqap",
        "--mrqap-permutations",
        "20",
        "--links",
        "--colinking-fixed-degrees",
        "--timeline-step",
        "year",
    )

    def _export(self, name: str) -> dict[str, object]:
        """Run the analysis into a folder of its own and return its data files, read."""
        tmpdir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmpdir)
        out = io.StringIO()
        with override_settings(BASE_DIR=Path(tmpdir)):
            os.symlink(Path(__file__).resolve().parent.parent / "webapp_engine", Path(tmpdir) / "webapp_engine")
            call_command("structural_analysis", *self.FLAGS, name=name, stdout=out, stderr=io.StringIO())
        root = Path(tmpdir) / "exports" / name
        files: dict[str, object] = {"log": [line for line in out.getvalue().splitlines() if "Worker" not in line]}
        for path in sorted(root.rglob("*")):
            relative = str(path.relative_to(root))
            if path.suffix == ".json" and relative != "summary.json":
                files[relative] = json.loads(path.read_text(encoding="utf-8"))
            elif path.suffix == ".csv":
                files[relative] = path.read_text(encoding="utf-8")
        return files

    def test_the_files_are_those_of_a_run_in_one_process(self) -> None:
        alone = self._export("alone")
        pools: list[AsIfApart] = []

        def pool(*args, **kwargs) -> AsIfApart:
            pools.append(AsIfApart(*args, **kwargs))
            return pools[-1]

        with patch("network.management.commands.structural_analysis.workers.Workers", pool):
            apart = self._export("apart")
        handed = set(pools[0].handed)
        # Everything that can be handed out was: the detections, the fits of the block models, the maps and an extra layout, the random
        # networks of the modularity tests and of the label flows, the attack curves of the robustness
        # analysis, the regression, the activity, the chains of the co-linking pairs' fixed-degree test, and each
        # period of the timeline.
        self.assertLessEqual(
            {
                "detect_apart",
                *(["sbm_fit"] if HAS_GRAPH_TOOL else []),
                "map_positions",
                "map_positions_3d",
                "circular_positions",
                "spectral_positions",
                "_null_modularities",
                "_flow_reference",
                "_leaving_reference",
                "order_curves",
                "design_and_mrqap",
                "compute_activity",
                "curveball_chain",
                "export_period_apart",
            },
            handed,
        )
        self.assertEqual(pools[0].handed.count("export_period_apart"), 2)
        self.assertEqual(sorted(alone), sorted(apart))
        self.assertIn("data_2023/channels.json", alone)
        self.assertGreater(alone["data/links.json"]["colinking"]["fixed"]["graphs"], 0)
        self.assertTrue(alone["data_2023/links.json"]["colinking"]["pairs"])
        for name in alone:
            self.assertEqual(alone[name], apart[name], name)

    def test_the_label_flows_from_handed_out_random_graphs(self) -> None:
        from network import graph_builder

        graph, *_ = graph_builder.build_graph(channel_types=["CHANNEL"])
        plain = label_mixing.compute_label_mixing(graph, permutations=50, reference_graphs=5)
        self.assertTrue(plain["groups"])
        pool = AsIfApart()
        handed = label_mixing.hand_out(pool, graph, reference_graphs=5)
        self.assertEqual(sorted(set(pool.handed)), ["_flow_reference", "_leaving_reference"])
        self.assertEqual(
            label_mixing.compute_label_mixing(graph, permutations=50, reference_graphs=5, handed=handed), plain
        )


class RobustnessCurvesTests(SimpleTestCase):
    """The robustness battery draws everything random itself, in one stream, and lets the curves be computed
    anywhere: its figures are those of one process."""

    @staticmethod
    def _graph(nodes: int = 40, ties: int = 220):
        import networkx as nx
        import numpy as np

        rng = np.random.default_rng(3)
        graph = nx.DiGraph()
        graph.add_nodes_from(str(i) for i in range(nodes))
        while graph.number_of_edges() < ties:
            u, v = (str(int(x)) for x in rng.integers(nodes, size=2))
            if u != v:
                graph.add_edge(u, v, weight=float(rng.pareto(2.0) + 0.05))
        return graph

    def test_the_stream_is_moved_past_a_curve_as_the_curve_moves_it(self) -> None:
        from network.robustness.metrics import attack_curve, reach_draws

        import numpy as np

        graph = self._graph()
        order = list(graph.nodes())[::-1] + ["not a node"]
        for sample, draws in ((12, True), (40, False), (500, False), (None, False)):
            computed, moved = np.random.default_rng(9), np.random.default_rng(9)
            attack_curve(graph, order, "REACH", reach_sample=sample, rng=computed)
            self.assertEqual(reach_draws(graph, order, sample, moved), draws, sample)
            self.assertEqual(computed.bit_generator.state, moved.bit_generator.state, sample)

    def test_reachable_pairs_through_components_are_those_of_a_search_per_node(self) -> None:
        from network.robustness import metrics

        import networkx as nx
        import numpy as np

        rng = np.random.default_rng(5)
        for nodes, ties in ((1, 0), (12, 0), (30, 25), (30, 90), (60, 400)):
            graph = nx.DiGraph()
            graph.add_nodes_from(range(nodes))
            while graph.number_of_edges() < ties:
                u, v = (int(x) for x in rng.integers(nodes, size=2))
                graph.add_edge(u, v)  # self-loops and cycles included
            counts = metrics._reach_counts(graph)
            self.assertEqual(counts, {node: len(nx.descendants(graph, node)) for node in graph}, (nodes, ties))
        # The curve is the same number for number, exact or sampled, whichever way the pairs are counted.
        graph = self._graph()
        order = list(graph.nodes())
        for sample in (12, 500):
            through_components = metrics.attack_curve(
                graph, order, "REACH", reach_sample=sample, rng=np.random.default_rng(2)
            )
            with patch.object(metrics, "REACH_COMPONENTS_MAX_NODES", 0):
                node_by_node = metrics.attack_curve(
                    graph, order, "REACH", reach_sample=sample, rng=np.random.default_rng(2)
                )
            self.assertEqual(through_components, node_by_node, sample)

    def test_the_curves_of_one_pass_are_the_curves_computed_one_by_one(self) -> None:
        from network.robustness import metrics

        import networkx as nx
        import numpy as np

        rng = np.random.default_rng(6)
        for nodes, ties, quarters in ((1, 0, True), (9, 0, True), (25, 30, True), (40, 160, True), (40, 160, False)):
            graph = nx.DiGraph()
            graph.add_nodes_from(str(i) for i in range(nodes))
            while graph.number_of_edges() < ties:
                u, v = (str(int(x)) for x in rng.integers(nodes, size=2))  # self-loops included
                # Quarters add up exactly in any order; any other weight is compared to the last digits.
                weight = float(rng.integers(1, 9)) / 4 if quarters else float(rng.pareto(2.0) + 0.05)
                graph.add_edge(u, v, weight=weight)
            order = [str(int(x)) for x in rng.permutation(nodes)] + ["not a node"]
            wcc, strength = metrics._component_curves(graph, order)
            # Step by step, as the two figures were computed before: on a networkx copy, one view per component.
            g, w0 = graph.copy(), graph.size(weight="weight")
            old_wcc = [metrics._wcc_size(g, nodes)]
            old_strength = [metrics._strength_size(g, w0)]
            for node in order:
                if g.has_node(node):
                    g.remove_node(node)
                old_wcc.append(metrics._wcc_size(g, nodes))
                old_strength.append(metrics._strength_size(g, w0))
            self.assertEqual(wcc, old_wcc, (nodes, ties))
            if quarters:
                self.assertEqual(strength, old_strength, (nodes, ties))
            else:
                np.testing.assert_allclose(strength, old_strength, rtol=1e-12, atol=0)
            # The four curves at once are the four curves asked one by one.
            together = metrics.attack_curves(graph, order, reach_sample=12, rng=np.random.default_rng(3))
            for metric in ("WCC", "SCC", "STRENGTH", "REACH"):
                alone = metrics.attack_curve(graph, order, metric, reach_sample=12, rng=np.random.default_rng(3))
                self.assertEqual(together[metric], alone, (metric, nodes, ties))
            with patch.object(metrics, "REACH_COMPONENTS_MAX_NODES", 0):
                self.assertEqual(metrics.attack_curve(graph, order, "SCC"), together["SCC"], (nodes, ties))

    def test_the_battery_with_workers_gives_the_figures_of_one_process(self) -> None:
        from network.robustness import RobustnessConfig, run_robustness, runner

        graph = self._graph()
        partitions = {"thirds": {node: int(node) % 3 for node in graph}}
        # More nodes than the REACH sample (curves that draw), no random strategy (the ban waves draw their
        # own baseline), an alpha grid: every place the battery draws from its stream.
        for strategies in (["random", "pagerank"], ["in_strength"]):
            config = RobustnessConfig(
                alpha=None, strategies=strategies, n_random_runs=5, n_null=2, reach_sample=12, alpha_grid=[0.5], seed=4
            )
            alone_steps: list[str] = []
            alone = run_robustness(graph, partitions, config, progress=alone_steps.append)
            pool = AsIfApart()
            steps: list[str] = []
            with patch.object(runner, "ORDERS_PER_TASK", 2):  # five orders in three computations
                apart = run_robustness(graph, partitions, config, progress=steps.append, pool=pool)
            self.assertEqual(set(pool.handed), {"order_curves"})
            self.assertEqual(apart, alone)
            self.assertEqual(steps, alone_steps)
            # Begun early, as an analysis begins it when its graph is built, and finished once the communities
            # are known: the same figures and the same steps.
            early_steps: list[str] = []
            with patch.object(runner, "ORDERS_PER_TASK", 2):
                battery = runner.Battery(graph, config, pool=AsIfApart())
            self.assertEqual(battery.finish(partitions, early_steps.append), alone)
            self.assertEqual(early_steps, alone_steps)

    def test_the_battery_keeps_little_and_hands_out_nothing_it_still_reads(self) -> None:
        from network.robustness import RobustnessConfig, run_robustness, runner

        graph = self._graph()
        config = RobustnessConfig(alpha=None, strategies=["random", "pagerank"], n_random_runs=4, n_null=7, seed=4)
        shipped: list[tuple[int, int]] = []
        hand_out = runner._StrategyCurves.hand_out

        def record(curves, pool, graph_handed, **kwargs):
            shipped.append((id(graph_handed), len(curves.orders)))
            return hand_out(curves, pool, graph_handed, **kwargs)

        pool = AsIfApart()  # one job: two null graphs are kept ahead
        with patch.object(runner._StrategyCurves, "hand_out", record):
            battery = runner.Battery(graph, config, pool=pool)
            backbone = battery._prepared[0]
            # Begun: the observed graph's two strategies, and two null graphs of the seven. The others are
            # not rewired yet: on a large network a hundred of them at once would not fit in memory.
            self.assertEqual(len(shipped), 2 + 2 * 2)
            self.assertEqual(len(battery._nulls_ahead), 2)
            # What is handed out is turned into bytes later, by another thread: the observed graph goes as a
            # copy, which the battery never reads, and the two strategies share it.
            self.assertEqual(len({graph_id for graph_id, _ in shipped[:2]}), 1)
            self.assertNotEqual(shipped[0][0], id(backbone))
            # Only the observed graph's orders are kept (the efficiency and modular curves read them).
            self.assertEqual([len(curves.orders) for curves in battery._observed], [4, 1])
            null_curves = [curves for batch in battery._nulls_ahead for _label, _strategy, curves in batch]
            self.assertEqual([curves.orders for curves in null_curves], [[]] * 4)
            payload = battery.finish()
        self.assertEqual(len(shipped), 2 + 7 * 2)
        self.assertEqual(payload, run_robustness(graph, config=config))
        # In one process a null graph's curves are computed as it is rewired, and its orders let go at once.
        alone = runner.Battery(graph, config)
        alone._prepare(lambda _label: None)
        first = next(alone._null_plans())
        self.assertEqual(
            [(label, curves.orders) for label, _strategy, curves in first],
            [("null/random/1", []), ("null/pagerank/1", [])],
        )


class JobsOptionTests(SimpleTestCase):
    def test_the_number_given_the_saved_default_and_what_pulpit_takes_itself(self) -> None:
        self.assertEqual(Command._resolve_jobs(3), 3)
        with override_settings(SA_JOBS=5):
            self.assertEqual(Command._resolve_jobs(None), 5)
        # 0 in the saved defaults: left to Pulpit.
        with override_settings(SA_JOBS=0), patch("network.workers.os.cpu_count", return_value=12):
            self.assertEqual(Command._resolve_jobs(None), 6)
        for wrong in (0, -2):
            with self.assertRaisesMessage(CommandError, "--jobs takes a whole number from 1 up."):
                Command._resolve_jobs(wrong)

    def test_under_the_tests_an_analysis_runs_in_one_process(self) -> None:
        from django.conf import settings

        self.assertEqual(settings.SA_JOBS, 1)
