"""Tests of the two tools at the repository root: rerun_export.py and compare_exports.py."""

import io
import json
import shlex
import tempfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from django.core.management.base import CommandError, OutputWrapper
from django.test import SimpleTestCase, TestCase

import compare_exports
import rerun_export
from network import exporter
from network.management.commands.structural_analysis import Command


class RerunExportTests(TestCase):
    """The options an export records give the same analysis back."""

    ARGV = [
        "--graph-2d",
        "--html",
        "--measures",
        "PAGERANK,DIFFUSIONLAG(window=90)",
        "--community-strategies",
        "LEIDEN_DIRECTED",
        "--edge-weight-strategy",
        "TOTAL",
        "--no-mentions",
        "--robustness",
        "--robustness-alpha",
        "0.1",
        "--backbone-single-ties",
        "test",
        "--links",
        "--colinking-fixed-degrees",
        "--timeline-step",
        "quarter",
        "--include-lost",
        "--startdate",
        "2024-01-01",
    ]

    def _command(self) -> Command:
        command = Command()
        command.stdout = OutputWrapper(io.StringIO())
        return command

    def _resolved(self, argv: list[str]) -> tuple[dict, dict]:
        command = self._command()
        options = vars(command.create_parser("manage.py", "structural_analysis").parse_args(argv))
        resolved = command._resolve_options(dict(options)).to_options_dict()
        return {**options, **resolved}, resolved

    def test_the_recorded_options_resolve_to_the_same_analysis(self) -> None:
        options, resolved = self._resolved(self.ARGV)
        with tempfile.TemporaryDirectory() as root:
            exporter.write_summary_json(root, "study", options, 3, 2)
            recorded = json.loads(Path(root, "summary.json").read_text())["options"]
        parser = self._command().create_parser("manage.py", "structural_analysis")
        again, unrecorded = rerun_export.arguments(recorded, parser)
        _options, resolved_again = self._resolved(again)
        self.assertEqual(resolved_again, resolved)
        # What the summary leaves out is presentation only: it changes no result.
        self.assertEqual(
            set(unrecorded), {"--dead-leaves-color", "--community-palette", "--community-palette-reversed"}
        )
        for flag in ("--backbone-single-ties", "--include-lost", "--no-mentions", "--colinking-fixed-degrees"):
            self.assertIn(flag, again)

    def test_an_older_export_names_what_it_does_not_record(self) -> None:
        parser = self._command().create_parser("manage.py", "structural_analysis")
        argv, unrecorded = rerun_export.arguments(
            {"html": True, "measures": "PAGERANK", "csv": False, "enddate": None}, parser
        )
        self.assertEqual(argv, ["--html", "--no-csv", "--measures", "PAGERANK"])
        self.assertIn("--backbone-single-ties", unrecorded)
        self.assertNotIn("--name", unrecorded)  # never taken from a record, never asked of it

    def test_an_export_made_before_the_two_options_were_recorded_says_so(self) -> None:
        # Null was a flag left out: that run took the configuration of its day, which the export does not hold.
        parser = self._command().create_parser("manage.py", "structural_analysis")
        argv, unrecorded = rerun_export.arguments(
            {"measures": "PAGERANK", "channel_types": None, "edge_weight_strategy": None, "startdate": None}, parser
        )
        self.assertEqual(argv, ["--measures", "PAGERANK"])
        self.assertIn("--channel-types", unrecorded)
        self.assertIn("--edge-weight-strategy", unrecorded)
        self.assertNotIn("--startdate", unrecorded)  # null there is no start date

    def test_a_recorded_value_cannot_pass_for_an_option(self) -> None:
        # Django honours --settings and --pythonpath wherever they stand in the command: a summary.json from
        # someone else must not be able to name the code that runs.
        from django.core.management.base import CommandParser

        parser = self._command().create_parser("manage.py", "structural_analysis")
        argv, _unrecorded = rerun_export.arguments(
            {"measures": "--settings=evil", "edge_weight_strategy": "--pythonpath=/tmp/evil", "startdate": "-x"},
            parser,
        )
        self.assertIn("--measures=--settings=evil", argv)
        self.assertIn("--edge-weight-strategy=--pythonpath=/tmp/evil", argv)
        self.assertFalse([part for part in argv if part.startswith(("--settings", "--pythonpath", "-x"))])
        # What Django's own first pass over the command line reads from it.
        first_pass = CommandParser(prog="manage.py", add_help=False, allow_abbrev=False)
        first_pass.add_argument("--settings")
        first_pass.add_argument("--pythonpath")
        first_pass.add_argument("args", nargs="*")
        read, _rest = first_pass.parse_known_args(["structural_analysis", *argv])
        self.assertIsNone(read.settings)
        self.assertIsNone(read.pythonpath)
        # The value still reaches its own option, as a value: here one the option refuses.
        self.assertEqual(parser.parse_args(["--measures=--settings=evil"]).measures, "--settings=evil")
        with self.assertRaisesMessage(CommandError, "--edge-weight-strategy: invalid choice"):
            parser.parse_args(argv)

    def test_the_printed_command_is_quoted_for_a_shell(self) -> None:
        # Hence `eval "$(…)"` in the docs: a bare `$(…)` hands the quotes themselves to the command.
        measures = "PAGERANK,DIFFUSIONLAG(window=90)"
        with tempfile.TemporaryDirectory() as root:
            Path(root, "summary.json").write_text(json.dumps({"options": {"measures": measures}}))
            printed = io.StringIO()
            with redirect_stdout(printed), redirect_stderr(io.StringIO()):
                rerun_export.main([root, "--name", "again"])
        command = printed.getvalue().strip()
        self.assertIn(f"'{measures}'", command)
        self.assertEqual(
            shlex.split(command),
            ["python", "manage.py", "structural_analysis", "--name", "again", "--measures", measures],
        )

    def test_an_export_is_found_by_name_or_folder(self) -> None:
        with tempfile.TemporaryDirectory() as root:
            Path(root, "summary.json").write_text("{}")
            self.assertEqual(rerun_export.export_folder(root), Path(root))
        with self.assertRaises(SystemExit):
            rerun_export.export_folder("no-such-export-anywhere")


class CompareExportsTests(SimpleTestCase):
    def _export(self, root: Path, *, reciprocity: str, validated: int, role: str, community: str) -> Path:
        (root / "data").mkdir(parents=True)
        (root / "summary.json").write_text(
            json.dumps({"pulpit_version": "1", "nodes": 3, "edges": 2, "options": {"timeline_step": "none"}})
        )
        rows = [
            {"label": "Reciprocity (0–1)", "value": reciprocity, "group": "Cohesion", "significance": None},
            {"label": "PageRank centralisation (approx., 0–1)", "value": "0.9000", "group": "Centralisation"},
        ]
        (root / "data" / "network_metrics.json").write_text(json.dumps({"summary_rows": rows, "modularity_rows": []}))
        dominance = {
            "meta": {"links": 9, "tested_links": 4, "validated_links": validated, "relations": {}, "roles": {}},
            "nodes": [
                {"id": n, "david_score": score, "springrank": score, "role": role}
                for n, score in (("a", 1.0), ("b", 0.0), ("c", -1.0))
            ],
        }
        (root / "data" / "dominance.json").write_text(json.dumps(dominance))
        nodes = [
            {"id": "a", "pagerank": 0.5, "communities": {"leiden": "1"}},
            {"id": "b", "pagerank": 0.3, "communities": {"leiden": "1"}},
            {"id": "c", "pagerank": 0.2, "communities": {"leiden": community}},
        ]
        (root / "data" / "channels.json").write_text(
            json.dumps({"nodes": nodes, "measures": [["pagerank", "PageRank"]]})
        )
        return root

    def test_two_exports_alike_have_no_difference(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            same = {"reciprocity": "0.3100", "validated": 4, "role": "allied", "community": "2"}
            old = self._export(Path(folder, "old"), **same)
            new = self._export(Path(folder, "new"), **same)
            report = compare_exports.compare(old, new)
            self.assertEqual(report.differences, 0)
            self.assertIn("the same", report.text())

    def test_an_option_one_export_never_recorded_is_no_difference(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            same = {"reciprocity": "0.3100", "validated": 4, "role": "allied", "community": "2"}
            old = self._export(Path(folder, "old"), **same)
            new = self._export(Path(folder, "new"), **same)
            for root, types, weights in ((old, None, None), (new, "CHANNEL", "PARTIAL_REFERENCES")):
                summary = json.loads((root / "summary.json").read_text())
                summary["options"] |= {"channel_types": types, "edge_weight_strategy": weights}
                (root / "summary.json").write_text(json.dumps(summary))
            self.assertEqual(compare_exports.compare(old, new).differences, 0)
            # Two recorded values that differ are a difference still.
            summary["options"]["edge_weight_strategy"] = "TOTAL"
            (old / "summary.json").write_text(json.dumps(summary | {"options": summary["options"]}))
            self.assertEqual(compare_exports.compare(old, new).differences, 1)

    def test_what_moved_is_listed_where_it_belongs(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            old = self._export(Path(folder, "old"), reciprocity="0.3100", validated=4, role="allied", community="2")
            new = self._export(Path(folder, "new"), reciprocity="0.2500", validated=1, role="peripheral", community="1")
            report = compare_exports.compare(old, new)
            lines = dict(report.sections)
            self.assertIn(
                "Reciprocity (0–1): 0.3100 -> 0.2500",
                lines["Whole-network statistics, modularity, homophily, dyadic regression"],
            )
            self.assertIn("links validated: 4 -> 1", lines["Dominance"])
            self.assertIn("roles changed for 3 channels: allied -> peripheral (3)", lines["Dominance"])
            self.assertTrue(
                any(
                    line.startswith("partition leiden: Adjusted Rand Index")
                    for line in lines["Channel measures and communities"]
                )
            )
            self.assertEqual(lines["Robustness"], [])  # neither export has the file: nothing to say

    def test_the_tests_against_the_environment_are_compared(self) -> None:
        def export(root: Path, placebo: float, control: float | None) -> Path:
            (root / "data").mkdir(parents=True)
            (root / "summary.json").write_text(json.dumps({"pulpit_version": "1", "nodes": 3, "edges": 2}))

            def metric(p: float) -> dict:
                effect = {"p_placebo": p, "q": p}
                return {"key": "messages", "label": "Messages posted", "level": effect, "slope": effect}

            event = {"id": 7, "subject": "Ban", "metrics": [metric(placebo)]}
            if control is not None:
                event["control"] = {"comparison": "environment", "metrics": [metric(control)]}
            (root / "data" / "event_impact.json").write_text(json.dumps({"events": [event]}))
            return root

        with tempfile.TemporaryDirectory() as folder:
            alone = export(Path(folder, "alone"), 0.01, None)
            around = export(Path(folder, "around"), 0.01, 0.6)
            later = export(Path(folder, "later"), 0.01, 0.2)
            lines = dict(compare_exports.compare(alone, around).sections)["Event impact"]
            self.assertEqual(lines, ["Ban: tested against the environment in the new one only"])
            lines = dict(compare_exports.compare(around, later).sections)["Event impact"]
            self.assertEqual(len(lines), 2)  # the level and the slope of the second test; the first did not move
            self.assertTrue(all("Messages posted, against the environment" in line for line in lines))
            self.assertEqual(dict(compare_exports.compare(around, around).sections)["Event impact"], [])

    def test_an_assortativity_without_a_p_value_is_compared(self) -> None:
        # Every labelled tie inside one label: no assortativity, and no p-value to set against the threshold.
        def group(value: float | None, p: float | None) -> dict:
            reading = {"value": value, "p": p}
            return {"groups": [{"group": "Side", "assortativity": {"ties": reading, "citations": reading}, "rows": []}]}

        lines: list[str] = []
        compare_exports.homophily(group(None, None), group(None, None), lines)
        self.assertEqual(lines, [])
        compare_exports.homophily(group(None, None), group(0.4, 0.01), lines)
        self.assertEqual(len(lines), 2)
        self.assertIn("Side: r (ties)", lines[0])

    def test_figures_are_read_as_the_pages_write_them(self) -> None:
        self.assertEqual(compare_exports.number("7,734"), 7734.0)
        self.assertEqual(compare_exports.number("12.5%"), 12.5)
        self.assertIsNone(compare_exports.number("—"))
        self.assertTrue(compare_exports.same("0.3100", 0.31))
        self.assertFalse(compare_exports.same("0.3100", "0.3200"))
        self.assertEqual(compare_exports.flagged([[0.01, None], [0.2, 0.04]]), 2)
        # A statistic renamed since an older export is matched; the degree centralisations, another quantity, are not.
        renamed = compare_exports.current_label("PageRank centralisation (approx., 0–1)")
        self.assertEqual(renamed, "PageRank centralisation (against the top score, 0–1)")
        degree = "In-degree centrality centralisation (approx., 0–1)"
        self.assertEqual(compare_exports.current_label(degree), degree)

    def test_the_command_refuses_a_folder_that_is_not_an_export(self) -> None:
        with tempfile.TemporaryDirectory() as folder, self.assertRaises(SystemExit), redirect_stdout(io.StringIO()):
            compare_exports.main([folder, folder])
