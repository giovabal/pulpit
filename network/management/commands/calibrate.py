"""``calibrate``: check, on this project's network, the values fixed in Pulpit's code.

The checks are :mod:`network.calibration`'s. The network is the one an analysis would build: every option that
shapes the graph has the name it has in ``structural_analysis`` and, when it is not given, the Operations
panel's default (``configuration/.operations-structural``) or, with ``--like-export``, the value an export was
made with. The result is printed, and kept as a :class:`~webapp.models.CalibrationRun` (Manage → Calibration).
"""

import argparse
import json
import os
import re
import time
from pathlib import Path
from typing import Any

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connections
from django.utils import timezone

from network import calibration, graph_builder, periods, robustness
from network.graph_builder import VALID_EDGE_WEIGHT_STRATEGIES
from network.management.commands import structural_analysis
from runner.control import sigterm_exits
from runner.tmp_dir import exports_root
from webapp.models import CalibrationRun
from webapp_engine.command_logging import styled_warning_logs

#: The options that shape the network, by the name ``structural_analysis`` gives them, with the setting each
#: falls back on (the Operations panel's default); ``None`` = the analysis' own fallback.
GRAPH_OPTIONS: dict[str, str | None] = {
    "startdate": None,
    "enddate": None,
    "channel_types": None,
    "filter_labels": None,
    "edge_weight_strategy": "SA_EDGE_WEIGHT_STRATEGY",
    "include_mentions": "SA_INCLUDE_MENTIONS",
    "include_self_references": "SA_INCLUDE_SELF_REFERENCES",
    "near_copy_edges": "SA_NEAR_COPY_EDGES",
    "near_copy_threshold": None,
    "near_copy_min_tokens": None,
    "near_copy_shingle_size": None,
    "image_copy_edges": "SA_IMAGE_COPY_EDGES",
    "image_copy_distance": None,
    "draw_dead_leaves": "SA_DRAW_DEAD_LEAVES",
    "include_lost": "SA_INCLUDE_LOST",
    "include_private": "SA_INCLUDE_PRIVATE",
    "environment_depth": "SA_ENVIRONMENT_DEPTH",
    "community_backbone_alpha": "SA_COMMUNITY_BACKBONE_ALPHA",
    "robustness_alpha": "SA_ROBUSTNESS_ALPHA",
    "backbone_single_ties": "SA_BACKBONE_SINGLE_TIES",
    "robustness_null_model": "SA_ROBUSTNESS_NULL_MODEL",
    "robustness_null": "SA_ROBUSTNESS_NULL",
    "robustness_sample": "SA_ROBUSTNESS_SAMPLE",
    # The timeline: with one, the networks of its periods are checked as well as the whole range's.
    "timeline_step": "SA_TIMELINE_STEP",
    "timeline_window": "SA_TIMELINE_WINDOW",
}
#: What an export made before an option existed was built with. A run modelled on such an export takes this
#: value, never the panel's default: the default may say otherwise, and `network_signature` reads the missing
#: option the same way, so the run checks the export's own network and is recognised as such.
BEFORE_THE_OPTION: dict[str, Any] = {"backbone_single_ties": robustness.SINGLE_TIES_DEFAULT}
#: Seconds between two signs of life written to the run's row while a check computes.
HEARTBEAT_SECONDS = 60
_EXPORT_NAME = re.compile(r"^[\w\-]+$")


def network_options(opts: "structural_analysis.ResolvedOptions") -> dict[str, Any]:
    """The options that shape the networks of a run, as resolved, under the names ``summary.json`` gives them:
    what a calibration run records, and what :func:`network_signature` compares."""
    return {
        "startdate": opts.start_date.isoformat() if opts.start_date else None,
        "enddate": opts.end_date.isoformat() if opts.end_date else None,
        "channel_types": ",".join(opts.channel_types),
        "filter_labels": ",".join(str(pk) for pk in opts.filter_labels) or None,
        "edge_weight_strategy": opts.edge_weight_strategy,
        "include_mentions": opts.include_mentions,
        "include_self_references": opts.include_self_references,
        "near_copy_edges": opts.include_near_copies,
        "near_copy_threshold": opts.near_copy_threshold,
        "near_copy_min_tokens": opts.near_copy_min_tokens,
        "near_copy_shingle_size": opts.near_copy_shingle_size,
        "image_copy_edges": opts.include_image_copies,
        "image_copy_distance": opts.image_copy_distance,
        "draw_dead_leaves": opts.draw_dead_leaves,
        "include_lost": opts.include_lost,
        "include_private": opts.include_private,
        "environment_depth": opts.environment_depth,
        "community_backbone_alpha": opts.community_backbone_alpha,
        "robustness_alpha": opts.robustness_alpha,
        "backbone_single_ties": opts.backbone_single_ties,
        "robustness_null_model": opts.robustness_null_model,
        "robustness_null": opts.robustness_null,
        "robustness_sample": opts.robustness_sample,
        "timeline_step": opts.timeline_step,
        "timeline_window": opts.timeline_window,
    }


def network_signature(options: dict[str, Any]) -> tuple:
    """What tells one run's networks from another's, read off recorded options — an export's ``summary.json``
    or a calibration run's — whichever way each spells an option left at its default.

    Two runs with the same signature computed on the same networks, period by period: the scope, the edges,
    the community backbone (its threshold and, when it is on, its rule for single ties) and the timeline. The
    robustness options are left out (they shape one check's backbone, not the network), and the parameters of
    the near-copies and image copies count only when on.
    """

    def text_list(value: Any, default: list[str]) -> tuple[str, ...]:
        parts = value.split(",") if isinstance(value, str) else list(value or default)
        return tuple(sorted(str(part).strip().upper() for part in parts if str(part).strip()))

    def number_list(value: Any) -> tuple[int, ...]:
        parts = value.split(",") if isinstance(value, str) else list(value or [])
        return tuple(sorted(int(part) for part in parts if str(part).strip()))

    near_copies = bool(options.get("near_copy_edges"))
    image_copies = bool(options.get("image_copy_edges"))
    step = options.get("timeline_step") or "none"
    return (
        options.get("startdate") or None,
        options.get("enddate") or None,
        text_list(options.get("channel_types"), list(settings.DEFAULT_CHANNEL_TYPES)),
        number_list(options.get("filter_labels")),
        options.get("edge_weight_strategy") or settings.SA_EDGE_WEIGHT_STRATEGY or "PARTIAL_REFERENCES",
        bool(options.get("include_mentions")),
        bool(options.get("include_self_references")),
        (
            float(options.get("near_copy_threshold") or 0),
            int(options.get("near_copy_min_tokens") or 0),
            int(options.get("near_copy_shingle_size") or 0),
        )
        if near_copies
        else None,
        int(options.get("image_copy_distance") or 0) if image_copies else None,
        bool(options.get("draw_dead_leaves")),
        bool(options.get("include_lost")),
        bool(options.get("include_private")),
        int(options.get("environment_depth") or 0),
        float(options.get("community_backbone_alpha") or 0),
        # An export made before the option existed kept every single tie.
        (options.get("backbone_single_ties") or robustness.SINGLE_TIES_DEFAULT)
        if float(options.get("community_backbone_alpha") or 0)
        else None,
        step,
        (int(options.get("timeline_window") or 0) or None) if step != "none" else None,
    )


def default_jobs() -> int:
    """Half the processors, between one and eight: a calibration should leave the machine usable."""
    return max(1, min(8, (os.cpu_count() or 2) // 2))


def export_options(name: str) -> dict[str, Any]:
    """The graph-shaping options an export was made with (``exports/<name>/summary.json``)."""
    if not _EXPORT_NAME.match(name):
        raise ValueError(f"'{name}' is not the name of an export.")
    summary = exports_root() / name / "summary.json"
    try:
        recorded = json.loads(summary.read_text()).get("options") or {}
    except FileNotFoundError as error:
        raise ValueError(f"There is no export named '{name}' (no exports/{name}/summary.json).") from error
    except (OSError, ValueError) as error:
        raise ValueError(f"exports/{name}/summary.json cannot be read: {error}") from error
    return {key: recorded[key] for key in GRAPH_OPTIONS if key in recorded}


class Command(BaseCommand):
    help = (
        "Check, on this project's network, the values fixed in Pulpit's code: whether the random graphs settle, "
        "whether the partitions are reproducible, whether the tests read nothing where there is nothing, and "
        "whether the posts' counts have settled when they are taken for settled. "
        "See docs/calibration.md."
    )

    def add_arguments(self, parser: Any) -> None:
        parser.add_argument(
            "--list",
            action="store_true",
            help="List the parameters that can be calibrated and the checks, and stop.",
        )
        parser.add_argument(
            "--checks",
            default="ALL",
            metavar="CHECKS",
            help=f"Comma-separated checks to run: {', '.join(calibration.ALL_CHECKS)}, or ALL (default).",
        )
        parser.add_argument(
            "--effort",
            default=calibration.DEFAULT_EFFORT,
            choices=sorted(calibration.EFFORTS),
            help="How much to compute: more graphs tell smaller deviations apart (default: standard).",
        )
        parser.add_argument(
            "--jobs",
            type=int,
            default=None,
            metavar="N",
            help="Worker processes (default: half the processors, at most 8).",
        )
        parser.add_argument("--seed", type=int, default=42, help="Seed of every random draw (default: 42).")
        parser.add_argument(
            "--like-export",
            dest="like_export",
            default=None,
            metavar="NAME",
            help="Build the network with the options the export exports/NAME/ was made with.",
        )
        parser.add_argument(
            "--calibration",
            dest="calibration",
            default=None,
            metavar="NAME",
            help="Check the values of a saved calibration (Manage → Calibration) in place of Pulpit's own.",
        )
        parser.add_argument(
            "--optimisers",
            default=",".join(calibration.DEFAULT_OPTIMISERS),
            metavar="NAMES",
            help=f"Optimisers the modularity check tests: {', '.join(calibration.MODULARITY_OPTIMISERS)} "
            "(default: leiden_directed,leiden; louvain is slow).",
        )
        parser.add_argument(
            "--block-models",
            dest="block_models",
            action="store_true",
            help="Also check the number of fits of the stochastic block models (SBM, SBM_ASSORTATIVE): slow, "
            "and it needs graph-tool. For a network analysed with one of them.",
        )
        parser.add_argument(
            "--weight-classes",
            dest="weight_classes",
            default="",
            metavar="NUMBERS",
            help="Other numbers of weight classes of mutual ties for the modularity check to try, e.g. 1,3,8.",
        )
        parser.add_argument(
            "--save",
            action=argparse.BooleanOptionalAction,
            default=True,
            help="Keep the result (Manage → Calibration). On by default.",
        )
        parser.add_argument(
            "--json", dest="json_path", default=None, metavar="PATH", help="Also write the result here."
        )

        graph = parser.add_argument_group(
            "the network",
            "As in structural_analysis. An option left out takes the Operations panel's default, or the "
            "export's with --like-export.",
        )
        graph.add_argument("--startdate", default=None, metavar="YYYY-MM-DD")
        graph.add_argument("--enddate", default=None, metavar="YYYY-MM-DD")
        graph.add_argument("--channel-types", dest="channel_types", default=None, metavar="TYPES")
        graph.add_argument("--filter-labels", dest="filter_labels", default=None, metavar="IDS")
        graph.add_argument(
            "--edge-weight-strategy",
            dest="edge_weight_strategy",
            default=None,
            choices=sorted(VALID_EDGE_WEIGHT_STRATEGIES),
            metavar="STRATEGY",
        )
        for flag, dest in (
            ("--mentions", "include_mentions"),
            ("--self-references", "include_self_references"),
            ("--near-copy-edges", "near_copy_edges"),
            ("--image-copy-edges", "image_copy_edges"),
            ("--draw-dead-leaves", "draw_dead_leaves"),
            ("--include-lost", "include_lost"),
            ("--include-private", "include_private"),
        ):
            graph.add_argument(flag, dest=dest, action=argparse.BooleanOptionalAction, default=None)
        graph.add_argument("--near-copy-threshold", dest="near_copy_threshold", type=float, default=None, metavar="S")
        graph.add_argument("--near-copy-min-tokens", dest="near_copy_min_tokens", type=int, default=None, metavar="N")
        graph.add_argument(
            "--near-copy-shingle-size", dest="near_copy_shingle_size", type=int, default=None, metavar="K"
        )
        graph.add_argument("--image-copy-distance", dest="image_copy_distance", type=int, default=None, metavar="BITS")
        graph.add_argument("--environment-depth", dest="environment_depth", type=int, default=None, metavar="N")
        graph.add_argument(
            "--community-backbone-alpha", dest="community_backbone_alpha", type=float, default=None, metavar="α"
        )
        graph.add_argument("--robustness-alpha", dest="robustness_alpha", type=float, default=None, metavar="α")
        graph.add_argument(
            "--backbone-single-ties",
            dest="backbone_single_ties",
            choices=list(robustness.SINGLE_TIES_RULES),
            default=None,
        )
        graph.add_argument(
            "--robustness-null-model",
            dest="robustness_null_model",
            default=None,
            choices=("configuration", "reciprocal"),
        )
        graph.add_argument("--robustness-null", dest="robustness_null", type=int, default=None, metavar="K")
        graph.add_argument("--robustness-sample", dest="robustness_sample", type=int, default=None, metavar="N")
        graph.add_argument(
            "--timeline-step",
            dest="timeline_step",
            default=None,
            choices=["none", *periods.STEPS],
            help="Also check the network of every year, quarter or month, as an analysis with that timeline "
            "computes on each of them. 'none' checks the whole range only.",
        )
        graph.add_argument(
            "--timeline-window",
            dest="timeline_window",
            type=int,
            default=None,
            metavar="MONTHS",
            help="With --timeline-step: sliding windows of this many months, as in structural_analysis.",
        )

    # ── Options ───────────────────────────────────────────────────────────────

    def _graph_options(self, options: dict[str, Any]) -> dict[str, Any]:
        """Every graph-shaping option: the flag, else the export's value, else the panel's default."""
        recorded: dict[str, Any] = {}
        if options["like_export"]:
            try:
                recorded = export_options(options["like_export"])
            except ValueError as error:
                raise CommandError(str(error)) from error
        resolved: dict[str, Any] = {}
        for key, setting in GRAPH_OPTIONS.items():
            if options.get(key) is not None:
                resolved[key] = options[key]
            elif key in recorded:
                resolved[key] = recorded[key]
            elif options["like_export"] and key in BEFORE_THE_OPTION:
                resolved[key] = BEFORE_THE_OPTION[key]
            else:
                resolved[key] = getattr(settings, setting) if setting else None
        return resolved

    def _analysis_options(self, graph_options: dict[str, Any]) -> "structural_analysis.ResolvedOptions":
        """The options as ``structural_analysis`` resolves them: its parser's defaults with the graph-shaping
        ones filled in, through its own validation."""
        self._analysis = structural_analysis.Command(stdout=self.stdout, stderr=self.stderr)
        defaults = vars(self._analysis.create_parser("manage.py", "structural_analysis").parse_args([]))
        return self._analysis._resolve_options({**defaults, **graph_options})

    def _period_graphs(
        self, opts: "structural_analysis.ResolvedOptions"
    ) -> list[tuple[str, str, calibration.Graphs | None]]:
        """The network of every period of the timeline, built as the analysis builds it (``None`` where a
        period has no tie)."""
        networks = []
        timeline = structural_analysis._timeline_periods(
            opts.timeline_step, opts.timeline_window, opts.start_date, opts.end_date
        )
        for period in timeline:
            graph = self._analysis._build_period_graph(opts, period)
            built = (
                calibration.Graphs.build(
                    graph,
                    community_backbone_alpha=opts.community_backbone_alpha,
                    robustness_alpha=opts.robustness_alpha,
                    single_ties=opts.backbone_single_ties,
                )
                if graph is not None
                else None
            )
            networks.append((period.key, period.label, built))
        return networks

    def _list(self) -> None:
        catalogue = calibration.catalogue()
        checks = {check["key"]: check for check in catalogue["checks"]}
        self.stdout.write("Parameters that can be calibrated\n")
        for parameter in catalogue["parameters"]:
            self.stdout.write(self.style.SUCCESS(f"{parameter['name']} = {parameter['value']}"))
            self.stdout.write(f"  {parameter['source']}")
            self.stdout.write(f"  What it does: {parameter['function']}")
            self.stdout.write(f"  Why it depends on the network: {parameter['depends']}")
            self.stdout.write(f"  Checked by: {parameter['check']} ({checks[parameter['check']]['title']})\n")
        self.stdout.write("Checks\n")
        for check in catalogue["checks"]:
            self.stdout.write(self.style.SUCCESS(f"{check['key']}: {check['title']}"))
            self.stdout.write(f"  {check['question']}")
            self.stdout.write(f"  {check['method']}\n")
        self.stdout.write("Efforts\n")
        for effort in catalogue["efforts"]:
            self.stdout.write(f"  {effort['key']}: {effort['summary']}")

    # ── Run ───────────────────────────────────────────────────────────────────

    def handle(self, *args: Any, **options: Any) -> None:
        if options["list"]:
            self._list()
            return
        # The values checked are a saved calibration's when one is named, in this process and in every worker.
        saved, values = structural_analysis.Command._resolve_calibration(options.get("calibration"))
        with styled_warning_logs(self.style), sigterm_exits(), calibration.applied(values):
            if saved:
                self.stdout.write(
                    f"Checking the values of the calibration '{saved.name}' (saved for {saved.timeline}): "
                    f"{calibration.describe(values)}."
                )
            self._handle(saved.name if saved else "", **options)

    def _handle(self, saved: str, **options: Any) -> None:
        try:
            checks = calibration.parse_checks(options["checks"])
            weight_classes = [int(part) for part in str(options["weight_classes"]).split(",") if part.strip()]
        except ValueError as error:
            raise CommandError(str(error)) from error
        if any(value < 1 for value in weight_classes):
            raise CommandError("--weight-classes takes whole numbers from 1 up.")
        optimisers = [part.strip().lower() for part in str(options["optimisers"]).split(",") if part.strip()]
        unknown = sorted(set(optimisers) - set(calibration.MODULARITY_OPTIMISERS))
        if unknown or not optimisers:
            raise CommandError(
                f"--optimisers: unknown {', '.join(unknown) or '(none given)'}. "
                f"Available: {', '.join(calibration.MODULARITY_OPTIMISERS)}."
            )
        jobs = options["jobs"] if options["jobs"] is not None else default_jobs()
        if jobs < 1:
            raise CommandError("--jobs takes a whole number from 1 up.")

        graph_options = self._graph_options(options)
        if not any(calibration.CHECKS_BY_KEY[check].per_network for check in checks):
            # Nothing asked for reads a period's network: none is built, and the run claims none.
            graph_options.update(timeline_step="none", timeline_window=None)
        opts = self._analysis_options(graph_options)
        # Recorded as resolved: an option left at its default is written out, so that the run can be matched
        # with the exports made on the same networks (network_signature).
        recorded = {**network_options(opts), "like_export": options["like_export"], "calibration": saved or None}
        given = sorted(key for key in GRAPH_OPTIONS if options.get(key) is not None)
        if options["like_export"]:
            source = f"the options of the export '{options['like_export']}'"
        else:
            source = "the Operations panel's defaults"
        if given:
            source = f"the options given, and {source} for the rest"
        self.stdout.write(f"The network is built as an analysis builds it, with {source}:")
        self.stdout.write(
            "  "
            + ", ".join(
                f"{key.replace('_', ' ')} {value}"
                for key, value in recorded.items()
                if key not in ("like_export", "calibration") and value is not None
            )
        )

        self.stdout.write("Create graph … ", ending="")
        self.stdout.flush()
        try:
            graph, *_ = graph_builder.build_graph(
                start_date=opts.start_date, end_date=opts.end_date, **opts.graph_arguments()
            )
        except ValueError as error:
            raise CommandError(str(error)) from error
        self.stdout.write(f"{len(graph.nodes)} channels, {len(graph.edges)} ties")
        graphs = calibration.Graphs.build(
            graph,
            community_backbone_alpha=opts.community_backbone_alpha,
            robustness_alpha=opts.robustness_alpha,
            single_ties=opts.backbone_single_ties,
        )
        for name, built in graphs.named().items():
            if name != "full":
                self.stdout.write(f"  {calibration.GRAPH_LABELS[name]}: {built.number_of_edges()} ties")
        networks = []
        if opts.do_timeline:
            networks = self._period_graphs(opts)
            checked = sum(1 for _key, _label, built in networks if calibration.too_small(built) is None)
            self.stdout.write(
                f"  {calibration.timeline_label(opts.timeline_step, opts.timeline_window).capitalize()}: "
                f"{len(networks)} period{'s' if len(networks) != 1 else ''}, {checked} large enough to check"
            )
        level = calibration.EFFORTS[options["effort"]]
        self.stdout.write(
            f"Effort: {level.label.lower()}. Checks: {', '.join(checks)}. "
            f"{jobs} worker process{'es' if jobs != 1 else ''}. Seed {options['seed']}.\n"
        )

        run: CalibrationRun | None = None
        if options["save"]:
            run = CalibrationRun.objects.create(
                started=timezone.now(),
                pulpit_version=str(settings.APP_VERSION),
                effort=level.key,
                checks=checks,
                options=recorded,
            )
        posts = calibration.posts_of(graph, opts.start_date, opts.end_date) if "counts" in checks else None
        # This process does not read the database again until a check ends: a connection left open for the length
        # of one can be dropped by the server.
        connections.close_all()
        beat = [time.time()]

        def keep(payload: dict[str, Any] | None = None, **fields: Any) -> None:
            if run is None:
                return
            if payload is not None:
                run.payload = payload
            for name, value in fields.items():
                setattr(run, name, value)
            run.save()
            connections.close_all()
            beat[0] = time.time()

        def say(line: str) -> None:
            self.stdout.write(line)
            self.stdout.flush()
            if time.time() - beat[0] >= HEARTBEAT_SECONDS:
                keep()

        settings_of_the_run = {
            "checks": checks,
            "effort": level.key,
            "seed": options["seed"],
            "jobs": jobs,
            "optimisers": optimisers,
            "block_models": bool(options["block_models"]),
            "weight_classes": weight_classes,
            "robustness_null_model": opts.robustness_null_model,
            "robustness_nulls": opts.robustness_null,
            "robustness_sample": opts.robustness_sample,
            "posts": posts,
            "progress": say,
            "checkpoint": keep,
        }
        try:
            if opts.do_timeline:
                payload = calibration.calibrate_timeline(
                    graphs, networks, step=opts.timeline_step, window=opts.timeline_window, **settings_of_the_run
                )
            else:
                payload = calibration.calibrate(graphs, **settings_of_the_run)
        except (KeyboardInterrupt, SystemExit):
            keep(status=CalibrationRun.STOPPED, finished=timezone.now())
            self.stdout.write(self.style.WARNING("\nStopped. The checks that had ended are kept."))
            raise
        except calibration.WorkerLost as error:  # nothing wrong in the code: said as a sentence, no traceback
            keep(status=CalibrationRun.FAILED, finished=timezone.now(), error=str(error))
            raise CommandError(str(error)) from error
        except Exception as error:
            keep(status=CalibrationRun.FAILED, finished=timezone.now(), error=f"{type(error).__name__}: {error}")
            raise
        payload["options"] = recorded
        keep(payload, status=CalibrationRun.DONE, finished=timezone.now())

        self.stdout.write("")
        for line in calibration.report(payload):
            self.stdout.write(line)
        if options["json_path"]:
            Path(options["json_path"]).write_text(json.dumps(payload, indent=2))
            self.stdout.write(f"\nWritten to {options['json_path']}")
        self.stdout.write("")
        off = [row for row in payload["parameters"] if row["verdict"] in ("raise", "limit")]
        reading_off = [row for row in payload["tests"] if row["verdict"] in ("liberal", "cautious")]
        for row in off:
            self.stdout.write(self.style.WARNING(f"{row['name']} ({row['value']}): {row['detail']}"))
        for row in reading_off:
            self.stdout.write(
                self.style.WARNING(
                    f"{row['test']}: {calibration.VERDICT_LABELS[row['verdict']].lower()} — {row['detail']}"
                )
            )
        if not off and not reading_off:
            self.stdout.write(self.style.SUCCESS("Calibration complete: nothing checked is off on this network."))
        else:
            self.stdout.write(
                self.style.SUCCESS("Calibration complete.") + " See docs/calibration.md § When a value does not hold."
            )
        if run is not None:
            self.stdout.write(f"Kept as calibration {run.pk} (Manage → Calibration).")
