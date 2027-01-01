import json
import logging
import os
import re
import shlex
import shutil
from pathlib import Path
from typing import Any

from django.conf import settings
from django.core.management.base import CommandError
from django.db.models import Max
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import render
from django.utils.decorators import method_decorator
from django.views import View
from django.views.decorators.csrf import ensure_csrf_cookie

from network import (
    calibration as net_calibration,
    community as net_community,
    measures as net_measures,
    publication as net_publication,
    robustness as net_robustness,
    site as net_site,
    vacancy_analysis,
    workers as net_workers,
)
from network.tokens import split_tokens
from runner import tasks
from webapp.models import Calibration, CalibrationRun, Channel, ChannelVacancy, LabelGroup, SearchTerm
from webapp.utils import colors as palette_utils
from webapp_engine.config import (
    CRAWL_DEFAULTS,
    STRUCTURAL_DEFAULTS,
    list_defaults,
    load_payload_by_id,
    save_named,
)
from webapp_engine.exports import EXPORT_NAME_RE, export_folder, exports_root

logger = logging.getLogger(__name__)

TASK_DEFINITIONS: dict[str, dict[str, str]] = {
    "search_channels": {
        "title": "Search Channels",
        "description": (
            "Search Telegram for channels matching each SearchTerm in the database, "
            "and add specific channels by link, username, or ID."
        ),
        "icon": "bi-search",
    },
    "crawl_channels": {
        "title": "Crawl Channels",
        "description": "Crawl all in-target channels and resolve cross-channel references.",
        "icon": "bi-cloud-download",
    },
    "structural_analysis": {
        "title": "Structural Analysis",
        "description": "Build the graph, compute measures, detect communities, and write output files.",
        "icon": "bi-diagram-3",
    },
    "compare_analysis": {
        "title": "Compare Analysis",
        "description": "Compare this structural analysis with a previous one and generate side-by-side comparison tables and scatter plots.",
        "icon": "bi-intersect",
    },
}


# The page renders no {% csrf_token %} (the base template's logout form is absent under
# WEB_ACCESS=ALL), so set the cookie explicitly: the Delete buttons send it as X-CSRFToken.
@method_decorator(ensure_csrf_cookie, name="dispatch")
class AnalysisPageView(View):
    def get(self, request: HttpRequest) -> HttpResponse:
        return render(request, "runner/analysis.html")


class OperationsView(View):
    def get(self, request: HttpRequest) -> HttpResponse:
        task_info = []
        for name, defn in TASK_DEFINITIONS.items():
            status = tasks.get_status(name)
            # A paused run is still running (its process is alive): only the badge says "paused".
            badge = "paused" if status["pause"] == "paused" else status["status"]
            task_info.append({**defn, "name": name, **status, "badge": badge, "pausable": name in tasks.PAUSABLE_TASKS})
        has_vacancies = ChannelVacancy.objects.exists()
        # Lost channels can be analysed as vacancies too (--vacancy-lost-channels), so they open the fieldset as well.
        has_lost_channels = Channel.objects.filter(is_lost=True, is_user_account=False).exists()
        # Environment level field of the Structural Analysis form (Outputs): capped at the deepest
        # channel the crawler's environment pass has registered (0 when it never ran).
        deepest_environment = Channel.objects.aggregate(deepest=Max("environment_depth"))["deepest"] or 0
        # Partition label groups: each is selectable in the "Label groups" fieldset and participates
        # like a detected community (its LABELGROUP<id> token is merged into --community-strategies).
        partition_groups = list(LabelGroup.objects.filter(is_partition=True).order_by("name"))
        # Container groups feed the Scope filter: selecting container labels limits the whole
        # analysis to the channels holding a label assigned under them (--filter-labels).
        container_groups = list(
            LabelGroup.objects.filter(is_container=True, labels__isnull=False)
            .prefetch_related("labels")
            .distinct()
            .order_by("name")
        )

        def _expand(raw: str, all_set: set) -> set:
            items = {s.strip().upper() for s in raw.split(",") if s.strip()}
            return all_set if "ALL" in items else items

        ad = {
            # Crawl defaults
            "CRAWL_GET_CHANNELS_INFO": settings.CRAWL_GET_CHANNELS_INFO,
            "CRAWL_UPDATE_TYPE_EXCLUDED_INFO": settings.CRAWL_UPDATE_TYPE_EXCLUDED_INFO,
            "CRAWL_MINE_ABOUT_TEXTS": settings.CRAWL_MINE_ABOUT_TEXTS,
            "CRAWL_FETCH_RECOMMENDED": settings.CRAWL_FETCH_RECOMMENDED,
            "CRAWL_RETRY_LOST_AND_PRIVATE": settings.CRAWL_RETRY_LOST_AND_PRIVATE,
            "CRAWL_GET_NEW_MESSAGES": settings.CRAWL_GET_NEW_MESSAGES,
            "CRAWL_FETCH_REPLIES": settings.CRAWL_FETCH_REPLIES,
            "CRAWL_REFRESH_MESSAGES_STATS": settings.CRAWL_REFRESH_MESSAGES_STATS,
            "CRAWL_FIX_HOLES": settings.CRAWL_FIX_HOLES,
            "CRAWL_FIX_MISSING_MEDIA": settings.CRAWL_FIX_MISSING_MEDIA,
            "CRAWL_RETRY_LOST_MESSAGES": settings.CRAWL_RETRY_LOST_MESSAGES,
            "CRAWL_SEARCH_WAYBACK": settings.CRAWL_SEARCH_WAYBACK,
            "CRAWL_RETRY_REFERENCES": settings.CRAWL_RETRY_REFERENCES,
            "CRAWL_FORCE_RETRY_UNRESOLVED_REFERENCES": settings.CRAWL_FORCE_RETRY_UNRESOLVED_REFERENCES,
            "CRAWL_DOWNLOAD_IMAGES": settings.TELEGRAM_CRAWLER_DOWNLOAD_IMAGES,
            "CRAWL_DOWNLOAD_VIDEO": settings.TELEGRAM_CRAWLER_DOWNLOAD_VIDEO,
            "CRAWL_DOWNLOAD_AUDIO": settings.TELEGRAM_CRAWLER_DOWNLOAD_AUDIO,
            "CRAWL_DOWNLOAD_STICKERS": settings.TELEGRAM_CRAWLER_DOWNLOAD_STICKERS,
            "CRAWL_DOWNLOAD_OTHER_MEDIA": settings.TELEGRAM_CRAWLER_DOWNLOAD_OTHER_MEDIA,
            "CRAWL_DOWNLOAD_TIMEOUT": settings.TELEGRAM_CRAWLER_DOWNLOAD_TIMEOUT,
            "CRAWL_IN_DEGREES": settings.CRAWL_IN_DEGREES,
            "CRAWL_OUT_DEGREES": settings.CRAWL_OUT_DEGREES,
            "CRAWL_HASH_IMAGES": settings.CRAWL_HASH_IMAGES,
            "CRAWL_INDEX_DOMAINS": settings.CRAWL_INDEX_DOMAINS,
            "CRAWL_ENVIRONMENT": settings.CRAWL_ENVIRONMENT,
            "CRAWL_ENVIRONMENT_DEPTH": settings.CRAWL_ENVIRONMENT_DEPTH,
            "CRAWL_ENVIRONMENT_DOWNLOAD_IMAGES": settings.CRAWL_ENVIRONMENT_DOWNLOAD_IMAGES,
            "CRAWL_ENVIRONMENT_DOWNLOAD_VIDEO": settings.CRAWL_ENVIRONMENT_DOWNLOAD_VIDEO,
            "CRAWL_ENVIRONMENT_DOWNLOAD_AUDIO": settings.CRAWL_ENVIRONMENT_DOWNLOAD_AUDIO,
            "CRAWL_ENVIRONMENT_DOWNLOAD_STICKERS": settings.CRAWL_ENVIRONMENT_DOWNLOAD_STICKERS,
            "CRAWL_ENVIRONMENT_DOWNLOAD_OTHER_MEDIA": settings.CRAWL_ENVIRONMENT_DOWNLOAD_OTHER_MEDIA,
            # SA outputs
            "SA_OUTPUT_GRAPH": settings.SA_OUTPUT_GRAPH,
            "SA_OUTPUT_3DGRAPH": settings.SA_OUTPUT_3DGRAPH,
            "SA_OUTPUT_HTML": settings.SA_OUTPUT_HTML,
            "SA_OUTPUT_XLSX": settings.SA_OUTPUT_XLSX,
            "SA_OUTPUT_GEXF": settings.SA_OUTPUT_GEXF,
            "SA_OUTPUT_GRAPHML": settings.SA_OUTPUT_GRAPHML,
            "SA_OUTPUT_CSV": settings.SA_OUTPUT_CSV,
            "SA_SEO": settings.SA_SEO,
            "SA_PUBLIC_URL": settings.SA_PUBLIC_URL,
            "SA_VERTICAL_LAYOUT": settings.SA_VERTICAL_LAYOUT,
            "SA_DRAW_DEAD_LEAVES": settings.SA_DRAW_DEAD_LEAVES,
            "SA_DEAD_LEAVES_COLOR": settings.DEAD_LEAVES_COLOR,
            "SA_COMMUNITY_PALETTE": settings.COMMUNITY_PALETTE,
            "SA_COMMUNITY_PALETTE_REVERSED": settings.COMMUNITY_PALETTE_REVERSED,
            "SA_STRUCTURAL_SIMILARITY": settings.SA_STRUCTURAL_SIMILARITY,
            "SA_BEHAVIOURAL_EQUIVALENCE": settings.SA_BEHAVIOURAL_EQUIVALENCE,
            "SA_CONSENSUS_MATRIX": settings.SA_CONSENSUS_MATRIX,
            "SA_INTEREST_STRUCTURAL": settings.SA_INTEREST_STRUCTURAL,
            "SA_TIMELINE_STEP": settings.SA_TIMELINE_STEP,
            "SA_TIMELINE_WINDOW": settings.SA_TIMELINE_WINDOW,
            "SA_EVENT_IMPACT": settings.SA_EVENT_IMPACT,
            "SA_EVENT_WINDOW_WEEKS": settings.SA_EVENT_WINDOW_WEEKS,
            "SA_LINKS": settings.SA_LINKS,
            "SA_COLINKING_FIXED_DEGREES": settings.SA_COLINKING_FIXED_DEGREES,
            "SA_AUDIENCE": settings.SA_AUDIENCE,
            "SA_ACTIVITY": settings.SA_ACTIVITY,
            "SA_INCLUDE_MENTIONS": settings.SA_INCLUDE_MENTIONS,
            "SA_INCLUDE_SELF_REFERENCES": settings.SA_INCLUDE_SELF_REFERENCES,
            "SA_INCLUDE_LOST": settings.SA_INCLUDE_LOST,
            "SA_INCLUDE_PRIVATE": settings.SA_INCLUDE_PRIVATE,
            "SA_ENVIRONMENT_DEPTH": settings.SA_ENVIRONMENT_DEPTH,
            # SA numeric params
            "SA_FA2_ITERATIONS": settings.SA_FA2_ITERATIONS,
            "SA_DIFFUSION_WINDOW": settings.SA_DIFFUSION_WINDOW,
            "SA_DOMINANCE": settings.SA_DOMINANCE,
            "SA_DOMINANCE_MIN_EVENTS": settings.SA_DOMINANCE_MIN_EVENTS,
            "SA_DOMINANCE_PERMUTATIONS": settings.SA_DOMINANCE_PERMUTATIONS,
            "SA_MRQAP": settings.SA_MRQAP,
            "SA_MRQAP_PERMUTATIONS": settings.SA_MRQAP_PERMUTATIONS,
            # Worker processes: the saved choice (0 = left to Pulpit), what Pulpit takes then, and the most
            # this machine has.
            "SA_JOBS": settings.SA_JOBS,
            "SA_JOBS_AUTO": net_workers.default_jobs(),
            "SA_JOBS_MAX": os.cpu_count() or 1,
            "SA_DYADIC_EXPORT": settings.SA_DYADIC_EXPORT,
            "SA_COMMUNITY_DISTRIBUTION_THRESHOLD": settings.SA_COMMUNITY_DISTRIBUTION_THRESHOLD,
            "SA_COMMUNITY_BACKBONE_ALPHA": settings.SA_COMMUNITY_BACKBONE_ALPHA,
            "SA_BACKBONE_SINGLE_TIES": settings.SA_BACKBONE_SINGLE_TIES,
            "SA_CALIBRATION": settings.SA_CALIBRATION,
            "SA_VACANCY_MONTHS_BEFORE": settings.SA_VACANCY_MONTHS_BEFORE,
            "SA_VACANCY_MONTHS_AFTER": settings.SA_VACANCY_MONTHS_AFTER,
            "SA_VACANCY_MAX_CANDIDATES": settings.SA_VACANCY_MAX_CANDIDATES,
            "SA_VACANCY_LOST_CHANNELS": settings.SA_VACANCY_LOST_CHANNELS,
            # SA robustness params
            "SA_ROBUSTNESS": settings.SA_ROBUSTNESS,
            "SA_ROBUSTNESS_ALPHA": settings.SA_ROBUSTNESS_ALPHA,
            "SA_ROBUSTNESS_RUNS": settings.SA_ROBUSTNESS_RUNS,
            "SA_ROBUSTNESS_NULL": settings.SA_ROBUSTNESS_NULL,
            "SA_ROBUSTNESS_NULL_MODEL": settings.SA_ROBUSTNESS_NULL_MODEL,
            "SA_ROBUSTNESS_SEED": settings.SA_ROBUSTNESS_SEED,
            "SA_ROBUSTNESS_SAMPLE": settings.SA_ROBUSTNESS_SAMPLE,
            "SA_ROBUSTNESS_ALPHA_GRID": settings.SA_ROBUSTNESS_ALPHA_GRID,
            "SA_ROBUSTNESS_REPLAY": settings.SA_ROBUSTNESS_REPLAY,
            # SA interest (per-message structural reach)
            "SA_INTEREST_WINDOW_DAYS": settings.SA_INTEREST_WINDOW_DAYS,
            "SA_INTEREST_INCLUDE_MENTIONS": settings.SA_INTEREST_INCLUDE_MENTIONS,
            # SA coordination (temporal co-forwarding maps)
            "SA_COORDINATION_2D": settings.SA_COORDINATION_2D,
            "SA_COORDINATION_3D": settings.SA_COORDINATION_3D,
            "SA_COORDINATION_WINDOW": settings.SA_COORDINATION_WINDOW,
            "SA_COORDINATION_MIN_EVENTS": settings.SA_COORDINATION_MIN_EVENTS,
            "SA_COORDINATION_BACKBONE_ALPHA": settings.SA_COORDINATION_BACKBONE_ALPHA,
            # SA string params
            "SA_EDGE_WEIGHT_STRATEGY": settings.SA_EDGE_WEIGHT_STRATEGY,
            # SA near-copy edges (Edge weights fieldset)
            "SA_NEAR_COPY_EDGES": settings.SA_NEAR_COPY_EDGES,
            "SA_NEAR_COPY_THRESHOLD": settings.SA_NEAR_COPY_THRESHOLD,
            "SA_IMAGE_COPY_EDGES": settings.SA_IMAGE_COPY_EDGES,
            "SA_IMAGE_COPY_DISTANCE": settings.SA_IMAGE_COPY_DISTANCE,
            # SA expanded sets for checkbox groups
            # sa_measure_tokens / sa_strategy_tokens seed the drag-and-drop builders; passed at top
            # level (below) so the templates' json_script tags can read them.
            "sa_stat_groups": _expand(settings.SA_NETWORK_STAT_GROUPS, set(net_measures.ALL_NETWORK_STAT_GROUPS)),
            "sa_layouts_2d": {s.strip().upper() for s in settings.SA_LAYOUTS_2D.split(",") if s.strip()},
            "sa_layouts_3d": {s.strip().upper() for s in settings.SA_LAYOUTS_3D.split(",") if s.strip()},
            "sa_vacancy_measures": _expand(settings.SA_VACANCY_MEASURES, set(vacancy_analysis.ALL_VACANCY_MEASURES)),
            "sa_robustness_strategies": _expand(
                settings.SA_ROBUSTNESS_STRATEGIES, {s.upper() for s in net_robustness.ALL_STRATEGIES}
            ),
        }

        return render(
            request,
            "runner/operations.html",
            {
                "tasks": task_info,
                "default_channel_types": set(settings.DEFAULT_CHANNEL_TYPES),
                "container_groups": container_groups,
                "has_vacancies": has_vacancies,
                "has_lost_channels": has_lost_channels,
                "environment_deepest": deepest_environment,
                # The Calibration box of the Structural Analysis form: the saved calibrations, and Pulpit's own
                # values, which the form starts on.
                "calibrations": list(Calibration.objects.all()),
                "calibration_own_values": "; ".join(
                    f"{parameter.name} {net_calibration.DEFAULTS[parameter.key]}"
                    for parameter in net_calibration.PARAMETERS
                ),
                # MODULEROLE basis choices: every algorithmic strategy but KCORE (k-shells are nested
                # connectivity layers, not modules — the command rejects it) plus each manual LABELGROUP<id>
                # partition (so a within-module role can be computed against a label group too).
                "all_basis_choices": sorted(
                    [
                        (key, net_community.COMMUNITY_STRATEGY_LABELS.get(key, key))
                        for key in net_community.VALID_STRATEGIES
                        if key != "KCORE"
                    ]
                    # Label groups are tagged "(label group)" here — outside their own picker the
                    # option needs to read as a manual partition, not an algorithm.
                    + [(g.token, net_community.custom_label_display(g.name)) for g in partition_groups],
                    key=lambda kv: kv[1],
                ),
                # One chip per partition label group, feeding the "Label groups" fieldset's builder (the
                # manual-partition strategies that replaced the single ORGANIZATION strategy).
                "community_metadata_strategies": [{"token": g.token, "label": g.name} for g in partition_groups],
                "palette_names": palette_utils.list_palette_names(),
                # Ordered token lists seeding the drag-and-drop builders (measures + community
                # strategies); each token may carry parameters, e.g. "DIFFUSIONLAG(window=60)" /
                # "LEIDEN_CPM(resolution=0.05)".
                # split_tokens, not str.split: the comma inside a multi-parameter token
                # ("LEIDEN_TEMPORAL(resolution=0.05,interslice=1.0)") must not split it.
                "sa_measure_tokens": split_tokens(settings.SA_MEASURES),
                "sa_strategy_tokens": split_tokens(settings.SA_COMMUNITY_STRATEGIES),
                "sa_labelgroup_tokens": split_tokens(settings.SA_LABEL_GROUPS),
                "ad": ad,
            },
        )


class RunTaskView(View):
    def post(self, request: HttpRequest, task: str) -> JsonResponse:
        if task not in TASK_DEFINITIONS:
            return JsonResponse({"error": "Unknown task"}, status=404)
        if tasks.get_status(task)["status"] == "running":
            return JsonResponse({"error": "Task already running"}, status=409)
        try:
            _validate_post_constraints(task, request.POST, launching=True)
            args = _build_args(task, request.POST)
        except ValueError as exc:
            return JsonResponse({"error": str(exc)}, status=400)
        # Persist any new search terms only after validation passes; otherwise a
        # 400 leaves the DB written despite the user-visible failure.
        if task == "search_channels" and request.POST.get("save_terms"):
            extra_raw = request.POST.get("extra_terms", "")
            for line in extra_raw.splitlines():
                word = " ".join(line.split()).lower()
                if word:
                    SearchTerm.objects.get_or_create(word=word)
        try:
            tasks.launch(task, args)
        except RuntimeError:  # another run of it started between the check above and the launch
            return JsonResponse({"error": "Task already running"}, status=409)
        except (ValueError, OSError):
            # The OS's text names the paths of this installation: it goes to the server log, not to the page.
            logger.exception("Could not launch an Operations task")
            return JsonResponse(
                {"error": "The task could not be started; the details are in the server log."}, status=500
            )
        return JsonResponse({"status": "started", "args": args})


class WriteCliCommandView(View):
    """Produce the `python manage.py <task> --flag ...` line for the current form.

    Reuses `_validate_post_constraints` + `_build_args` so the displayed
    command is exactly what the Run endpoint would launch. Validation
    errors return 400 with the same message as Save/Run.
    """

    def post(self, request: HttpRequest, task: str) -> JsonResponse:
        if task not in TASK_DEFINITIONS:
            return JsonResponse({"error": "Unknown task"}, status=404)
        try:
            _validate_post_constraints(task, request.POST)
            args = _build_args(task, request.POST)
        except ValueError as exc:
            return JsonResponse({"error": str(exc)}, status=400)
        # shlex.quote each arg so multi-word values (e.g. search_channels
        # --extra-term "hello world") remain executable when copy-pasted.
        command_parts = ["python", "manage.py", task] + [shlex.quote(a) for a in args]
        command = " ".join(command_parts)
        return JsonResponse({"command": command, "args": args})


class CalibrationSettingsView(View):
    """The network the Structural Analysis form would build, as the options a calibration takes.

    Behind the form's *Calibrate these settings*: the form is validated and turned into the command's
    arguments exactly as Run does, and the arguments are read back through the command's own parser, so the
    calibration checks the network this very form analyses — its scope, its edges, its community backbone, its
    timeline — whatever the form's fields are called. Nothing is launched. Response: ``{"network": {option:
    value}, "calibration": the saved calibration chosen in the form or ""}``.
    """

    def post(self, request: HttpRequest) -> JsonResponse:
        from network.management.commands import calibrate, structural_analysis

        try:
            _validate_post_constraints("structural_analysis", request.POST)
            args = _build_args("structural_analysis", request.POST)
            parser = structural_analysis.Command().create_parser("manage.py", "structural_analysis")
            given = vars(parser.parse_args(args))
        except (ValueError, CommandError) as exc:
            return JsonResponse({"error": str(exc)}, status=400)
        network = {key: given[key] for key in calibrate.GRAPH_OPTIONS if given.get(key) is not None}
        return JsonResponse({"network": network, "calibration": (request.POST.get("calibration") or "").strip()})


class TaskResourcesView(View):
    """The processor and memory readings of a task's current or last run, for the graphs under its log
    (``runner.resources``): ``{"status", "start_time", "resources": the readings or null}``. Any task the web
    interface launches, the ones with a page of their own included."""

    def get(self, request: HttpRequest, task: str) -> JsonResponse:
        if task not in tasks.TASK_NAMES:
            return JsonResponse({"error": "Unknown task"}, status=404)
        status = tasks.get_status(task)
        return JsonResponse(
            {
                "status": status["status"],
                "start_time": status["start_time"],
                "resources": tasks.get_resources(task),
            }
        )


class AbortTaskView(View):
    def post(self, request: HttpRequest, task: str) -> JsonResponse:
        if task not in TASK_DEFINITIONS:
            return JsonResponse({"error": "Unknown task"}, status=404)
        sent = tasks.abort(task)
        return JsonResponse({"sent": sent})


class PauseTaskView(View):
    """Ask a running crawl / search to pause at its next checkpoint (see runner.control)."""

    def post(self, request: HttpRequest, task: str) -> JsonResponse:
        if task not in TASK_DEFINITIONS:
            return JsonResponse({"error": "Unknown task"}, status=404)
        if task not in tasks.PAUSABLE_TASKS:
            return JsonResponse({"error": "This task cannot be paused"}, status=400)
        requested = tasks.request_pause(task)
        return JsonResponse({"requested": requested, "pause": tasks.get_status(task)["pause"]})


class CancelPauseTaskView(View):
    """Withdraw a pause request: before the checkpoint nothing happens, once paused the run resumes."""

    def post(self, request: HttpRequest, task: str) -> JsonResponse:
        if task not in TASK_DEFINITIONS:
            return JsonResponse({"error": "Unknown task"}, status=404)
        if task not in tasks.PAUSABLE_TASKS:
            return JsonResponse({"error": "This task cannot be paused"}, status=400)
        cancelled = tasks.cancel_pause(task)
        return JsonResponse({"cancelled": cancelled, "pause": tasks.get_status(task)["pause"]})


class ResetTaskView(View):
    def post(self, request: HttpRequest, task: str) -> JsonResponse:
        if task not in TASK_DEFINITIONS:
            return JsonResponse({"error": "Unknown task"}, status=404)
        ok = tasks.reset(task)
        return JsonResponse({"reset": ok})


class TaskStatusView(View):
    def get(self, request: HttpRequest, task: str) -> JsonResponse:
        if task not in TASK_DEFINITIONS:
            return JsonResponse({"error": "Unknown task"}, status=404)
        try:
            offset = max(0, int(request.GET.get("offset", 0)))
        except (ValueError, TypeError):
            return JsonResponse({"error": "invalid offset"}, status=400)
        since = request.GET.get("since") or None
        status = tasks.get_status(task)
        lines, new_offset = tasks.get_log_lines(task, offset, since=since)
        return JsonResponse({**status, "lines": lines, "next_offset": new_offset})


class GraphDirsView(View):
    """Scan for valid export directories usable as compare-analysis targets."""

    def get(self, request: HttpRequest) -> JsonResponse:
        current_graph = Path(settings.BASE_DIR) / settings.GRAPH_OUTPUT_DIR
        found: list[dict] = []
        seen: set[str] = set()

        def _check(path: Path) -> None:
            key = str(path.resolve())
            if key in seen:
                return
            seen.add(key)
            if path.name.endswith((".tmp", ".old")):
                return  # staging or backup directory from an in-progress / interrupted export
            if path.resolve() == current_graph.resolve():
                return  # cannot compare a network with itself
            if not (path / "index.html").exists():
                return
            if not net_site.is_site(str(path)):
                return  # an export of an earlier layout: compare_analysis refuses it
            entry: dict = {
                "path": str(path),
                "title": None,
                "export_date": None,
                "total_nodes": None,
                "total_edges": None,
            }
            meta_path = path / "data" / "meta.json"
            if meta_path.exists():
                try:
                    meta = json.loads(meta_path.read_text())
                    entry["title"] = meta.get("project_title") or None
                    entry["export_date"] = meta.get("export_date") or None
                    entry["total_nodes"] = meta.get("total_nodes")
                    entry["total_edges"] = meta.get("total_edges")
                except (json.JSONDecodeError, OSError):
                    pass
            found.append(entry)

        # Scan named exports in BASE_DIR/exports/
        exports_root = Path(settings.BASE_DIR) / "exports"
        try:
            for item in sorted(exports_root.iterdir()):
                if item.is_dir():
                    _check(item)
        except (PermissionError, OSError):
            pass

        # Scan sibling directories of BASE_DIR for other Pulpit projects.
        # Cap the scan so a workstation with hundreds of unrelated sibling
        # directories doesn't stall the request thread on meta.json reads.
        parent = Path(settings.BASE_DIR).parent
        _SIBLING_SCAN_CAP = 100
        try:
            inspected = 0
            for item in sorted(parent.iterdir()):
                if not item.is_dir():
                    continue
                if inspected >= _SIBLING_SCAN_CAP:
                    break
                inspected += 1
                # Direct graph/ dir (e.g. sibling_project/graph/)
                _check(item / settings.GRAPH_OUTPUT_DIR)
                # Or the directory itself if it looks like a graph export
                _check(item)
        except (PermissionError, OSError):
            pass

        found.sort(key=lambda d: (d.get("export_date") or "", d["path"]), reverse=True)
        return JsonResponse({"dirs": found})


#: What in an export rests on the values a calibration checks, by the option that asks for it.
_CALIBRATED_STRATEGIES = frozenset({"LEIDEN", "LEIDEN_DIRECTED", "LOUVAIN"})

#: The results of an export that are read against random networks, and the check of a calibration that reads
#: each of them on graphs without structure.
_RESULT_CHECKS = {
    "the modularity test": "modularity",
    "the whole-network baselines": "baselines",
    "the label flows": "flows",
    "the robustness z-scores": "robustness",
}


def _recorded_names(value: Any) -> set[str]:
    """A list option of an export — recorded as comma-separated tokens or as a list — as upper-case names,
    their parameters dropped."""
    parts = value if isinstance(value, (list, tuple)) else split_tokens(str(value or ""))
    return {str(part).split("(", 1)[0].strip().upper() for part in parts} - {""}


def _calibrated_results(summary: dict) -> list[str]:
    """The results of an export that are read against random networks: those a calibration speaks of. Empty for
    an export that carries none.

    The modularity test, the whole-network baselines and the label flows are computed with the tables (HTML,
    Excel or the consensus matrix), so an export without them has none; the label flows also need a partition
    label group, which ``summary.json``'s ``homophily`` tells where it is recorded."""
    options = summary.get("options") or {}
    results = []
    if options.get("html") or options.get("xlsx") or options.get("consensus_matrix"):
        if _recorded_names(options.get("community_strategies")) & _CALIBRATED_STRATEGIES:
            results.append("the modularity test")
        groups = _recorded_names(options.get("network_stat_groups"))
        if "SIGNIFICANCE" in groups:
            results.append("the whole-network baselines")
        if summary["homophily"] if "homophily" in summary else groups & {"HOMOPHILY", "ALL"}:
            results.append("the label flows")
    if options.get("robustness") and options.get("robustness_null") != 0:
        results.append("the robustness z-scores")
    return results


def _calibration_state(summary: dict, checked: dict) -> dict | None:
    """Whether an export's results were calibrated on its own networks; ``None`` when it carries none to calibrate.

    ``state`` is ``"saved"`` (made with a saved calibration, for its timeline), ``"other_timeline"`` (made with
    one saved for another timeline), ``"checked"`` (finished calibration runs read each of its results on the
    same networks: ``checked`` is :func:`_checked_networks`) or ``"none"``, with the results no run read in
    ``missing``. The Analysis page notes the second and the last.
    """
    from network.management.commands.calibrate import network_signature

    options = summary.get("options") or {}
    results = _calibrated_results(summary)
    if not results:
        return None
    state: dict = {"results": results, "state": "none"}
    used = summary.get("calibration")
    if used:
        fits = used.get("saved_for_this_timeline", True)
        state.update(state="saved" if fits else "other_timeline", name=used.get("name") or "")
        if not fits:
            state["timeline"] = net_calibration.timeline_label(used.get("timeline_step"), used.get("timeline_window"))
        return state
    try:
        read = checked.get(network_signature(options), {})
    except (TypeError, ValueError):
        read = {}  # options written by another version, in another shape
    state["missing"] = [result for result in results if _RESULT_CHECKS[result] not in read]
    if not state["missing"]:
        state.update(state="checked", run_started=max(read[_RESULT_CHECKS[result]] for result in results))
    return state


def _checked_networks() -> dict:
    """``{network signature: {check: when}}`` over the finished calibration runs: the checks run on each
    network, and the latest run of each."""
    from network.management.commands.calibrate import network_signature

    checked: dict = {}
    runs = CalibrationRun.objects.filter(status=CalibrationRun.DONE).order_by("started")
    for options, checks, started in runs.values_list("options", "checks", "started"):
        try:
            signature = network_signature(options or {})
        except (TypeError, ValueError):
            continue
        checked.setdefault(signature, {}).update(dict.fromkeys(checks or [], started.isoformat()))
    return checked


class ExportsListView(View):
    """List all named exports (BASE_DIR/exports/*/summary.json)."""

    def get(self, request: HttpRequest) -> JsonResponse:
        exports: list[dict] = []
        exports_root = Path(settings.BASE_DIR) / "exports"
        checked = _checked_networks()
        try:
            for item in sorted(exports_root.iterdir()):
                if not item.is_dir() or item.name.endswith((".tmp", ".old")):
                    continue
                summary_path = item / "summary.json"
                if not summary_path.exists():
                    continue
                try:
                    data = json.loads(summary_path.read_text())
                except (json.JSONDecodeError, OSError):
                    continue
                exports.append(
                    {
                        "name": item.name,
                        "created_at": data.get("created_at"),
                        "pulpit_version": data.get("pulpit_version", ""),
                        "nodes": data.get("nodes"),
                        "edges": data.get("edges"),
                        "options": data.get("options", {}),
                        # In-target channels flagged for review when the analysis ran (absent before it was recorded).
                        "scope_review": data.get("scope_review"),
                        # Whether what it reads against random networks was calibrated on its own networks.
                        "calibration": _calibration_state(data, checked),
                    }
                )
        except (PermissionError, OSError):
            pass
        exports.sort(key=lambda e: e.get("created_at") or "", reverse=True)
        return JsonResponse({"exports": exports})


class ExportDetailView(View):
    """Return the full summary.json for a named export, or delete the export directory."""

    @staticmethod
    def _folder(name: str) -> Path | JsonResponse:
        """The export's folder, or the response refusing the name (``webapp_engine.exports``)."""
        if not EXPORT_NAME_RE.fullmatch(name):
            return JsonResponse({"error": "invalid name"}, status=400)
        folder = export_folder(name)
        if folder is None:
            return JsonResponse({"error": "not found"}, status=404)
        # A folder that is a link to somewhere outside exports/ is not an export to read or delete.
        if not folder.resolve().is_relative_to(exports_root().resolve()):
            return JsonResponse({"error": "invalid path"}, status=400)
        return folder

    def get(self, request: HttpRequest, name: str) -> JsonResponse:
        folder = self._folder(name)
        if isinstance(folder, JsonResponse):
            return folder
        path = folder / "summary.json"
        if not path.exists():
            return JsonResponse({"error": "not found"}, status=404)
        try:
            data = json.loads(path.read_text())
        except (json.JSONDecodeError, OSError):
            return JsonResponse({"error": "unreadable"}, status=500)
        return JsonResponse(data)

    def delete(self, request: HttpRequest, name: str) -> JsonResponse:
        folder = self._folder(name)
        if isinstance(folder, JsonResponse):
            return folder
        if not (folder / "summary.json").exists():
            return JsonResponse({"error": "not a valid export directory"}, status=400)
        shutil.rmtree(folder)
        return JsonResponse({"deleted": name})


# ── Per-task arg specs ────────────────────────────────────────────────────────
# Each spec is a tuple starting with a kind keyword that names the translation
# from POST data to a CLI argument. Adding a flag is a one-line table edit.
#
#   ("flag",          post_key, cli_flag)              "if post.get(key): args += [cli_flag]"
#   ("value",         post_key, cli_flag)              ".strip()-d value; skipped when empty"
#   ("csv",           post_key, cli_flag)              "post.getlist(key) joined by ','"
#   ("csv_unique",    post_key, cli_flag)              "csv with order-preserving dedupe"
#   ("const",         post_key, cli_flag, const_value) "fixed second arg when post[key] is truthy"
#   ("bool_explicit", post_key, on_flag, off_flag)     "always emit on/off form (tri-state CLI)"
#   ("tristate",      post_key, on_flag, off_flag)     "'1' → on_flag, '0' → off_flag, anything else → nothing"
#   ("channel_types", cli_flag)                        "CHANNEL/GROUP/USER triplet → csv"
#   ("extra_terms",   post_key)                        "one --extra-term per non-blank line"
#   ("lines",         post_key, cli_flag)              "one '<cli_flag> <line>' per non-blank line"
#   ("positional",    post_key)                        "a bare argument (no flag) when set"

_CHANNEL_TYPE_KEYS = ("CHANNEL", "GROUP", "USER")

# Every form value lands in the subprocess argv as its own element, and Django's ManagementUtility
# pre-parses --settings / --pythonpath with parse_known_args before the command's argparse runs, so
# an element spelling either option is honoured from *any* position: export_name
# "--pythonpath=<a crawled zip>" plus dead_leaves_color "--settings=evil" would make django.setup()
# import attacker code before argparse rejects anything. A value may therefore start with "-" only
# when it is a dash followed by a digit and nothing but digits, separators and dashes — a negative
# number ("-1001234567890", "-0.5") or a crawl_channels --ids range ("-30, 50-80") — which cannot
# spell an option name.
_SAFE_DASH_VALUE = re.compile(r"-\d[\d\s,.\-]*")


class UnsafeArgumentError(ValueError):
    """A form value would be read as a command-line option by the launched command."""


def _arg_value(value: str, key: str) -> str:
    """Return *value* for use as an argv element, refusing one that would parse as an option."""
    if value.startswith("-") and not _SAFE_DASH_VALUE.fullmatch(value):
        raise UnsafeArgumentError(f"Field '{key}': value {value!r} must not start with '-' (only negative numbers may)")
    return value


def _apply_spec(spec: tuple, post: Any, args: list[str]) -> None:
    kind = spec[0]
    if kind == "flag":
        _, key, flag = spec
        if post.get(key):
            args.append(flag)
    elif kind == "value":
        _, key, flag = spec
        val = post.get(key, "").strip()
        if val:
            args += [flag, _arg_value(val, key)]
    elif kind == "csv":
        _, key, flag = spec
        val = ",".join(post.getlist(key))
        if val:
            args += [flag, _arg_value(val, key)]
    elif kind == "csv_unique":
        _, key, flag = spec
        val = ",".join(dict.fromkeys(post.getlist(key)))
        if val:
            args += [flag, _arg_value(val, key)]
    elif kind == "community_strategies":
        # Manual label-group partitions (their own "Label groups" fieldset, name="label_groups")
        # and the algorithmic strategies (name="community_strategies") share one CLI flag: the
        # management command already accepts LABELGROUP<id> tokens inside --community-strategies. Label
        # groups lead so their partitions sort first, matching the ALL-expansion order in community.py.
        _, flag = spec
        val = ",".join(post.getlist("label_groups") + post.getlist("community_strategies"))
        if val:
            args += [flag, _arg_value(val, "community_strategies")]
    elif kind == "const":
        _, key, flag, const_value = spec
        if post.get(key):
            args += [flag, const_value]
    elif kind == "bool_explicit":
        _, key, on_flag, off_flag = spec
        args.append(on_flag if post.get(key) else off_flag)
    elif kind == "tristate":
        _, key, on_flag, off_flag = spec
        val = (post.get(key) or "").strip()
        if val in ("1", "0"):
            args.append(on_flag if val == "1" else off_flag)
    elif kind == "channel_types":
        _, flag = spec
        types = [ct for ct in _CHANNEL_TYPE_KEYS if post.get(f"channel_type_{ct.lower()}")]
        if types:
            args += [flag, ",".join(types)]
    elif kind == "robustness_strategies":
        # Multi-select checkboxes. The strategy list doubles as the master switch: at least one
        # strategy checked ⇒ pass --robustness, none checked ⇒ pass --no-robustness
        # (BooleanOptionalAction). The .operations-structural file has no separate
        # `enabled` key — SA_ROBUSTNESS is derived from bool(strategies) in settings.
        _, flag = spec
        tokens = post.getlist("robustness_strategies")
        if tokens:
            args += ["--robustness", flag, _arg_value(",".join(tokens), "robustness_strategies")]
        else:
            args.append("--no-robustness")
    elif kind == "extra_terms":
        _, key = spec
        for line in post.get(key, "").splitlines():
            word = " ".join(line.split()).lower()
            if word:
                args += ["--extra-term", _arg_value(word, key)]
    elif kind == "lines":
        # Unlike extra_terms, lines are passed verbatim (no lowercasing/space
        # collapsing): the management command normalises identifiers itself.
        _, key, flag = spec
        for line in post.get(key, "").splitlines():
            item = line.strip()
            if item:
                args += [flag, _arg_value(item, key)]
    elif kind == "positional":
        _, key = spec
        val = post.get(key, "").strip()
        if val:
            args.append(_arg_value(val, key))
    else:
        raise ValueError(f"Unknown arg-spec kind: {kind!r}")


TASK_ARG_SPECS: dict[str, list[tuple]] = {
    "crawl_channels": [
        # Channels — every toggle uses bool_explicit so an unchecked Operations
        # panel checkbox sends --no-<flag>, which overrides any configuration
        # default that would otherwise re-enable the operation.
        ("bool_explicit", "get_channels_info", "--get-channels-info", "--no-get-channels-info"),
        (
            "bool_explicit",
            "update_type_excluded_info",
            "--update-type-excluded-info",
            "--no-update-type-excluded-info",
        ),
        ("bool_explicit", "mine_about_texts", "--mine-about-texts", "--no-mine-about-texts"),
        ("bool_explicit", "fetch_recommended", "--fetch-recommended", "--no-fetch-recommended"),
        ("bool_explicit", "retry_lost_and_private", "--retry-lost-and-private", "--no-retry-lost-and-private"),
        # Messages
        ("bool_explicit", "get_new_messages", "--get-new-messages", "--no-get-new-messages"),
        ("bool_explicit", "fetch_replies", "--fetch-replies", "--no-fetch-replies"),
        (
            "bool_explicit",
            "refresh_messages_stats",
            "--refresh-messages-stats",
            "--no-refresh-messages-stats",
        ),
        ("value", "refresh_limit", "--refresh-limit"),
        ("value", "refresh_from", "--refresh-from"),
        ("value", "refresh_to", "--refresh-to"),
        ("bool_explicit", "fix_holes", "--fix-holes", "--no-fix-holes"),
        ("bool_explicit", "fix_missing_media", "--fix-missing-media", "--no-fix-missing-media"),
        ("bool_explicit", "retry_lost_messages", "--retry-lost-messages", "--no-retry-lost-messages"),
        ("bool_explicit", "search_wayback", "--search-wayback", "--no-search-wayback"),
        ("bool_explicit", "retry_references", "--retry-references", "--no-retry-references"),
        (
            "bool_explicit",
            "force_retry_unresolved_references",
            "--force-retry-unresolved-references",
            "--no-force-retry-unresolved-references",
        ),
        # Media types
        ("bool_explicit", "download_images", "--download-images", "--no-download-images"),
        ("bool_explicit", "download_video", "--download-video", "--no-download-video"),
        ("bool_explicit", "download_audio", "--download-audio", "--no-download-audio"),
        ("bool_explicit", "download_stickers", "--download-stickers", "--no-download-stickers"),
        ("bool_explicit", "download_other_media", "--download-other-media", "--no-download-other-media"),
        ("value", "download_timeout", "--download-timeout"),
        # Degrees
        ("bool_explicit", "in_degrees", "--in-degrees", "--no-in-degrees"),
        ("bool_explicit", "out_degrees", "--out-degrees", "--no-out-degrees"),
        # Offline index steps
        ("bool_explicit", "hash_images", "--hash-images", "--no-hash-images"),
        ("bool_explicit", "index_domains", "--index-domains", "--no-index-domains"),
        # Environment
        ("bool_explicit", "environment", "--environment", "--no-environment"),
        ("value", "environment_depth", "--environment-depth"),
        (
            "bool_explicit",
            "environment_download_images",
            "--environment-download-images",
            "--no-environment-download-images",
        ),
        (
            "bool_explicit",
            "environment_download_video",
            "--environment-download-video",
            "--no-environment-download-video",
        ),
        (
            "bool_explicit",
            "environment_download_audio",
            "--environment-download-audio",
            "--no-environment-download-audio",
        ),
        (
            "bool_explicit",
            "environment_download_stickers",
            "--environment-download-stickers",
            "--no-environment-download-stickers",
        ),
        (
            "bool_explicit",
            "environment_download_other_media",
            "--environment-download-other-media",
            "--no-environment-download-other-media",
        ),
        # Scope
        ("value", "ids", "--ids"),
        ("channel_types", "--channel-types"),
        ("csv", "filter_labels", "--filter-labels"),
    ],
    "search_channels": [
        ("value", "amount", "--amount"),
        ("extra_terms", "extra_terms"),
        ("lines", "add_channels", "--add-channel"),
    ],
    "structural_analysis": [
        ("value", "export_name", "--name"),
        # Output toggles: bool_explicit (paired with BooleanOptionalAction in argparse)
        # so unchecking the box in the panel emits --no-X and beats the saved-true
        # default. Same fix as commit 5737cac applied to the crawl side.
        ("bool_explicit", "graph", "--graph-2d", "--no-graph-2d"),
        ("bool_explicit", "graph_3d", "--graph-3d", "--no-graph-3d"),
        ("bool_explicit", "html", "--html", "--no-html"),
        ("bool_explicit", "xlsx", "--xlsx", "--no-xlsx"),
        ("bool_explicit", "gexf", "--gexf", "--no-gexf"),
        ("bool_explicit", "graphml", "--graphml", "--no-graphml"),
        ("bool_explicit", "csv", "--csv", "--no-csv"),
        ("bool_explicit", "seo", "--seo", "--no-seo"),
        ("value", "public_url", "--public-url"),
        ("bool_explicit", "vertical_layout", "--vertical-layout", "--no-vertical-layout"),
        ("csv_unique", "layouts_2d", "--layouts-2d"),
        ("csv_unique", "layouts_3d", "--layouts-3d"),
        ("value", "fa2_iterations", "--fa2-iterations"),
        ("value", "startdate", "--startdate"),
        ("value", "enddate", "--enddate"),
        ("bool_explicit", "draw_dead_leaves", "--draw-dead-leaves", "--no-draw-dead-leaves"),
        ("value", "dead_leaves_color", "--dead-leaves-color"),
        ("value", "community_palette", "--community-palette"),
        (
            "bool_explicit",
            "community_palette_reversed",
            "--community-palette-reversed",
            "--no-community-palette-reversed",
        ),
        # One hidden <input name="measures"> per selected chip, in order; each value is a full
        # token carrying its parameters (e.g. "DIFFUSIONLAG(window=60)"). csv joins them with commas.
        ("csv", "measures", "--measures"),
        # Combines the "Label groups" fieldset (label_groups) with the algorithmic Community
        # strategies into one --community-strategies value. See the community_strategies arg kind.
        ("community_strategies", "--community-strategies"),
        ("value", "community_backbone_alpha", "--community-backbone-alpha"),
        # The saved calibration's name; left out for Pulpit's own values. The second: the form's answer to
        # "it was saved for another timeline, run with it anyway?".
        ("value", "calibration", "--calibration"),
        ("flag", "confirm_calibration", "--confirm-calibration"),
        ("csv", "network_stat_groups", "--network-stat-groups"),
        ("bool_explicit", "include_mentions", "--mentions", "--no-mentions"),
        ("bool_explicit", "include_self_references", "--self-references", "--no-self-references"),
        ("value", "edge_weight_strategy", "--edge-weight-strategy"),
        ("bool_explicit", "near_copy_edges", "--near-copy-edges", "--no-near-copy-edges"),
        ("value", "near_copy_threshold", "--near-copy-threshold"),
        ("bool_explicit", "image_copy_edges", "--image-copy-edges", "--no-image-copy-edges"),
        ("value", "image_copy_distance", "--image-copy-distance"),
        ("value", "diffusion_window", "--diffusion-window"),
        ("bool_explicit", "consensus_matrix", "--consensus-matrix", "--no-consensus-matrix"),
        ("bool_explicit", "structural_similarity", "--structural-similarity", "--no-structural-similarity"),
        ("bool_explicit", "behavioural_equivalence", "--behavioural-equivalence", "--no-behavioural-equivalence"),
        ("bool_explicit", "dominance", "--dominance", "--no-dominance"),
        ("value", "dominance_min_events", "--dominance-min-events"),
        ("value", "dominance_permutations", "--dominance-permutations"),
        ("bool_explicit", "mrqap", "--mrqap", "--no-mrqap"),
        ("value", "mrqap_permutations", "--mrqap-permutations"),
        ("value", "jobs", "--jobs"),
        ("bool_explicit", "dyadic_export", "--dyadic-export", "--no-dyadic-export"),
        ("bool_explicit", "interest_structural", "--interest-structural", "--no-interest-structural"),
        ("value", "interest_window_days", "--interest-window-days"),
        (
            "bool_explicit",
            "interest_include_mentions",
            "--interest-include-mentions",
            "--no-interest-include-mentions",
        ),
        ("value", "community_distribution_threshold", "--community-distribution-threshold"),
        # CPM resolution now rides inside the community-strategy tokens
        # (e.g. "LEIDEN_CPM(resolution=0.05)"), so it is not a separate CLI flag from the panel.
        ("channel_types", "--channel-types"),
        ("csv", "filter_labels", "--filter-labels"),
        ("value", "environment_depth", "--environment-depth"),
        ("bool_explicit", "include_lost", "--include-lost", "--no-include-lost"),
        ("bool_explicit", "include_private", "--include-private", "--no-include-private"),
        ("value", "timeline_step", "--timeline-step"),
        ("value", "timeline_window", "--timeline-window"),
        ("bool_explicit", "event_impact", "--event-impact", "--no-event-impact"),
        ("value", "event_window_weeks", "--event-window-weeks"),
        ("bool_explicit", "links", "--links", "--no-links"),
        (
            "bool_explicit",
            "colinking_fixed_degrees",
            "--colinking-fixed-degrees",
            "--no-colinking-fixed-degrees",
        ),
        ("bool_explicit", "audience", "--audience", "--no-audience"),
        ("bool_explicit", "activity", "--activity", "--no-activity"),
        ("csv", "vacancy_measures", "--vacancy-measures"),
        ("value", "vacancy_months_before", "--vacancy-months-before"),
        ("value", "vacancy_months_after", "--vacancy-months-after"),
        ("value", "vacancy_max_candidates", "--vacancy-max-candidates"),
        ("bool_explicit", "vacancy_lost_channels", "--vacancy-lost-channels", "--no-vacancy-lost-channels"),
        ("value", "robustness_alpha", "--robustness-alpha"),
        ("robustness_strategies", "--robustness-strategies"),
        ("value", "robustness_runs", "--robustness-runs"),
        ("value", "robustness_null", "--robustness-null"),
        ("value", "robustness_null_model", "--robustness-null-model"),
        ("value", "backbone_single_ties", "--backbone-single-ties"),
        ("value", "robustness_seed", "--robustness-seed"),
        ("value", "robustness_sample", "--robustness-sample"),
        ("value", "robustness_alpha_grid", "--robustness-alpha-grid"),
        ("bool_explicit", "robustness_replay", "--robustness-replay", "--no-robustness-replay"),
        ("bool_explicit", "coordination_2d", "--coordination-2d", "--no-coordination-2d"),
        ("bool_explicit", "coordination_3d", "--coordination-3d", "--no-coordination-3d"),
        ("value", "coordination_window", "--coordination-window"),
        ("value", "coordination_min_events", "--coordination-min-events"),
        ("value", "coordination_backbone_alpha", "--coordination-backbone-alpha"),
    ],
    "compare_analysis": [
        ("positional", "project_dir"),
        ("value", "compare_target", "--target"),
        # Unset keeps the target export's own choice (compare_analysis reads it from its summary.json).
        ("tristate", "seo", "--seo", "--no-seo"),
    ],
}


def _build_args(task: str, post: Any) -> list[str]:
    """Translate the Operations-panel POST into the command's argv.

    Raises UnsafeArgumentError (a ValueError) when a form value would be read as an option.
    """
    args: list[str] = []
    for spec in TASK_ARG_SPECS.get(task, []):
        _apply_spec(spec, post, args)
    return args


# ── Save-as-defaults specs ────────────────────────────────────────────────────
# Translate Operations-panel form fields into nested paths inside
# .operations-crawl / .operations-structural. Each entry is
# (post_key | (key1, key2, …), "section.field", kind).
#
# kinds:
#   "bool"                     post.get(key) truthy → True else False
#   "list"                     post.getlist(key) verbatim
#   "value"                    post.get(key, "").strip()
#   "int" / "float"            cast; empty → fall back to defaults.py value
#   "bool_to_enum:<off>,<on>"  checkbox → on-string or off-string
#   "enum:<a>,<b>,…"           select value, kept only when it is one of the choices (else the default)
#   "channel_types_triplet"    three checkboxes (CHANNEL/GROUP/USER) → list

TASK_DEFAULT_SPECS: dict[str, list[tuple]] = {
    "crawl_channels": [
        ("get_channels_info", "channels.get_channels_info", "bool"),
        ("update_type_excluded_info", "channels.update_type_excluded_info", "bool"),
        ("mine_about_texts", "channels.mine_about_texts", "bool"),
        ("fetch_recommended", "channels.fetch_recommended", "bool"),
        ("retry_lost_and_private", "channels.retry_lost_and_private", "bool"),
        ("get_new_messages", "messages.get_new_messages", "bool"),
        ("fetch_replies", "messages.fetch_replies", "bool"),
        ("refresh_messages_stats", "messages.refresh_messages_stats", "bool"),
        ("fix_holes", "messages.fix_holes", "bool"),
        ("fix_missing_media", "messages.fix_missing_media", "bool"),
        ("retry_lost_messages", "messages.retry_lost_messages", "bool"),
        ("search_wayback", "messages.search_wayback", "bool"),
        ("retry_references", "messages.retry_references", "bool"),
        ("force_retry_unresolved_references", "messages.force_retry_unresolved_references", "bool"),
        ("in_degrees", "degrees.in_degrees", "bool"),
        ("out_degrees", "degrees.out_degrees", "bool"),
        ("hash_images", "index.hash_images", "bool"),
        ("index_domains", "index.domains", "bool"),
        ("download_images", "downloads.images", "bool"),
        ("download_video", "downloads.video", "bool"),
        ("download_audio", "downloads.audio", "bool"),
        ("download_stickers", "downloads.stickers", "bool"),
        ("download_other_media", "downloads.other_media", "bool"),
        ("environment", "environment.enabled", "bool"),
        ("environment_depth", "environment.depth", "int"),
        ("environment_download_images", "environment.images", "bool"),
        ("environment_download_video", "environment.video", "bool"),
        ("environment_download_audio", "environment.audio", "bool"),
        ("environment_download_stickers", "environment.stickers", "bool"),
        ("environment_download_other_media", "environment.other_media", "bool"),
        (
            ("channel_type_channel", "channel_type_group", "channel_type_user"),
            "scope.channel_types",
            "channel_types_triplet",
        ),
    ],
    "structural_analysis": [
        ("graph", "outputs.graph", "bool"),
        ("graph_3d", "outputs.graph_3d", "bool"),
        ("html", "outputs.html", "bool"),
        ("xlsx", "outputs.xlsx", "bool"),
        ("gexf", "outputs.gexf", "bool"),
        ("graphml", "outputs.graphml", "bool"),
        ("csv", "outputs.csv", "bool"),
        ("seo", "outputs.seo", "bool"),
        ("public_url", "outputs.public_url", "value"),
        ("vertical_layout", "outputs.vertical_layout", "bool"),
        ("structural_similarity", "outputs.structural_similarity", "bool"),
        ("behavioural_equivalence", "outputs.behavioural_equivalence", "bool"),
        ("dominance", "outputs.dominance", "bool"),
        ("dominance_min_events", "computation.dominance_min_events", "int"),
        ("dominance_permutations", "computation.dominance_permutations", "int"),
        ("mrqap", "outputs.mrqap", "bool"),
        ("mrqap_permutations", "computation.mrqap_permutations", "int"),
        ("jobs", "computation.jobs", "int"),
        ("dyadic_export", "outputs.dyadic_export", "bool"),
        ("consensus_matrix", "outputs.consensus_matrix", "bool"),
        ("draw_dead_leaves", "outputs.draw_dead_leaves", "bool"),
        ("dead_leaves_color", "graph.dead_leaves_color", "value"),
        ("community_palette", "graph.community_palette", "palette_name"),
        ("community_palette_reversed", "graph.community_palette_reversed", "bool"),
        ("timeline_step", "outputs.timeline_step", "enum:none,year,quarter,month"),
        ("timeline_window", "outputs.timeline_window", "int"),
        ("event_impact", "outputs.event_impact", "bool"),
        ("event_window_weeks", "computation.event_window_weeks", "int"),
        ("links", "outputs.links", "bool"),
        ("colinking_fixed_degrees", "computation.colinking_fixed_degrees", "bool"),
        ("audience", "outputs.audience", "bool"),
        ("activity", "outputs.activity", "bool"),
        ("edge_weight_strategy", "edges.weight_strategy", "value"),
        ("include_mentions", "edges.include_mentions", "bool"),
        ("include_self_references", "edges.include_self_references", "bool"),
        ("near_copy_edges", "edges.near_copy_edges", "bool"),
        ("near_copy_threshold", "edges.near_copy_threshold", "float"),
        ("image_copy_edges", "edges.image_copy_edges", "bool"),
        ("image_copy_distance", "edges.image_copy_distance", "int"),
        ("include_lost", "scope.include_lost", "bool"),
        ("include_private", "scope.include_private", "bool"),
        ("environment_depth", "scope.environment_depth", "int"),
        ("fa2_iterations", "computation.fa2_iterations", "fa2_iterations"),
        ("community_distribution_threshold", "computation.community_distribution_threshold", "int"),
        ("diffusion_window", "computation.diffusion_window", "int"),
        ("layouts_2d", "layouts.layouts_2d", "list"),
        ("layouts_3d", "layouts.layouts_3d", "list"),
        ("measures", "measures.selected", "list"),
        ("community_strategies", "communities.strategies", "list"),
        ("label_groups", "communities.label_groups", "list"),
        ("community_backbone_alpha", "communities.backbone_alpha", "float"),
        ("calibration", "computation.calibration", "value"),
        ("network_stat_groups", "network_stats.groups", "list"),
        ("vacancy_measures", "vacancy.measures", "list"),
        ("vacancy_months_before", "vacancy.months_before", "int"),
        ("vacancy_months_after", "vacancy.months_after", "int"),
        ("vacancy_max_candidates", "vacancy.max_candidates", "int"),
        ("vacancy_lost_channels", "vacancy.lost_channels", "bool"),
        ("robustness_alpha", "robustness.alpha", "float"),
        ("robustness_strategies", "robustness.strategies", "list"),
        ("robustness_runs", "robustness.runs", "int"),
        ("robustness_null", "robustness.null", "int"),
        ("robustness_null_model", "robustness.null_model", "value"),
        ("backbone_single_ties", "computation.backbone_single_ties", "value"),
        ("robustness_seed", "robustness.seed", "int"),
        ("robustness_sample", "robustness.sample", "int"),
        ("robustness_alpha_grid", "robustness.alpha_grid", "float_list"),
        ("robustness_replay", "robustness.replay", "bool"),
        ("interest_structural", "interest.structural", "bool"),
        ("interest_window_days", "interest.window_days", "int"),
        ("interest_include_mentions", "interest.include_mentions", "bool"),
        ("coordination_2d", "coordination.map_2d", "bool"),
        ("coordination_3d", "coordination.map_3d", "bool"),
        ("coordination_window", "coordination.window_seconds", "int"),
        ("coordination_min_events", "coordination.min_events", "int"),
        ("coordination_backbone_alpha", "coordination.backbone_alpha", "float"),
    ],
}


def _read_default(defaults: dict, dotted_path: str):
    cur: Any = defaults
    for part in dotted_path.split("."):
        cur = cur[part]
    return cur


def _set_nested(d: dict, dotted_path: str, value: Any) -> None:
    parts = dotted_path.split(".")
    for p in parts[:-1]:
        d = d.setdefault(p, {})
    d[parts[-1]] = value


_FORM_PAYLOAD_MISSING = object()


def _validate_post_constraints(task: str, post: Any, *, launching: bool = False) -> None:
    """Cross-field validation shared by Save and Run.

    Raises ValueError on inconsistent input. Both DefaultsListView.post
    (save) and RunTaskView.post (run) call this before doing any work, so
    a bad POST is rejected with HTTP 400 + a human-readable message rather
    than reaching the management command and surfacing as a cryptic
    subprocess error.

    Per-task rules:

    * ``structural_analysis``:
        - A MODULEROLE basis, when set, must be among the selected
          community_strategies.
        - consensus_matrix requires ≥2 non-metadata (non-LABELGROUP) strategies.
        - public_url, when set, must be an absolute http(s) address.

    * ``compare_analysis``: ``project_dir`` and ``compare_target`` are both
      required (the management command would otherwise reject them with a
      CommandError surfaced as a 500 from the runner).

    * ``search_channels``: ``amount``, when set, must be a positive integer.
      QuerySet slicing with non-positive values silently returns an empty
      or counterintuitive (negative-index) slice.

    * ``crawl_channels``: ``download_timeout``, when set, must be zero
      (no limit) or a positive integer number of seconds;
      ``environment_depth``, when set, must be zero or a positive integer (crawl: positive); when
      *launching* a run it must also be no deeper than the deepest environment level the crawler
      has registered — a saved snapshot may legitimately name a level not crawled yet.
    """
    if not hasattr(post, "getlist"):
        return

    if task == "structural_analysis":
        try:
            net_publication.normalise_public_url(post.get("public_url", ""))
        except ValueError as exc:
            raise ValueError(f"Public URL: {exc}") from exc
        jobs = (post.get("jobs") or "").strip()
        if jobs:
            most = os.cpu_count() or 1
            if not jobs.isdigit() or not 1 <= int(jobs) <= most:
                raise ValueError(
                    f"Worker processes: a whole number between 1 and {most}, this machine's processors "
                    "(empty = left to Pulpit)."
                )
        measure_tokens = post.getlist("measures") or []
        # The manual label-group partitions (their own fieldset) and the algorithmic strategies are
        # one combined --community-strategies value, so validate them together — a MODULEROLE basis
        # may name a label group, and a LABELGROUP partition counts as a (metadata) strategy.
        strategy_tokens = (post.getlist("label_groups") or []) + (post.getlist("community_strategies") or [])

        # Parse measure + strategy tokens up-front for a friendly error (syntax / unknown param /
        # range / duplicate) before the subprocess launches.
        try:
            parsed_measures = net_measures.parse_measures(measure_tokens)
        except ValueError as exc:
            raise ValueError(f"Measures: {exc}") from exc
        try:
            parsed_strategies = net_community.parse_strategies(strategy_tokens)
        except ValueError as exc:
            raise ValueError(f"Community strategies: {exc}") from exc
        weights_error = net_community.sbm_weights_error(parsed_strategies, post.get("edge_weight_strategy") or "")
        if weights_error:
            raise ValueError(f"Community strategies: {weights_error}")
        # A measure basis names a strategy *family* or one instance's key; check it against the selection.
        strategies = {inst.name for inst in parsed_strategies}

        # A MODULEROLE basis, when set, must be among the selected community strategies.
        present = ", ".join(sorted(strategies)) or "none selected"
        for inst in parsed_measures:
            if inst.measure == "MODULEROLE":
                basis = inst.params_dict.get("basis") or ""
                if basis and not net_community.is_selected_basis(basis, parsed_strategies):
                    raise ValueError(
                        f"{inst.measure} basis '{basis}' must be one of the selected community strategies "
                        f"(currently: {present}), or left blank to auto-resolve"
                    )

        # The behavioural equivalence matrix compares what the channels do: with none of the measures of
        # behaviour it would compare their sizes (net_measures.behavioural_matrix_error, as the command checks).
        if post.get("behavioural_equivalence"):
            matrix_error = net_measures.behavioural_matrix_error({inst.measure for inst in parsed_measures})
            if matrix_error:
                raise ValueError(f"Behavioural equivalence: {matrix_error}")

        # The consensus matrix and the CONSENSUS strategy aggregate the same inputs: the
        # algorithmic partitions minus KCORE (a shell decomposition), SBM (blocks of channels that cite and are
        # cited alike, not cohesive groups), LEIDEN_TEMPORAL and CONSENSUS itself
        # (a derived partition must not feed its own aggregation). net_community.consensus_eligible
        # is the single source of that rule.
        eligible = [inst for inst in parsed_strategies if net_community.consensus_eligible(inst.name)]
        if post.get("consensus_matrix") and len(eligible) < 2:
            raise ValueError(
                "Consensus matrix requires at least two consensus-eligible community strategies "
                f"(algorithmic, excluding K-core, the stochastic block model and Leiden temporal; currently: {len(eligible)})"
            )
        if any(inst.name == "CONSENSUS" for inst in parsed_strategies) and len(eligible) < 2:
            raise ValueError(
                "The Consensus strategy requires at least two other algorithmic community strategies "
                f"(excluding K-core, the stochastic block model and Leiden temporal; currently: {len(eligible)})"
            )

        # Leiden temporal couples consecutive timeline slices — meaningless without a timeline of disjoint periods.
        step = (post.get("timeline_step") or "none").strip()
        window = (post.get("timeline_window") or "").strip()
        sliding = window not in ("", "0")
        if sliding and step == "none":
            raise ValueError("A sliding window needs a timeline step (year, quarter or month)")
        if any(inst.name == "LEIDEN_TEMPORAL" for inst in parsed_strategies) and (step == "none" or sliding):
            raise ValueError(
                "Leiden temporal requires a timeline of disjoint periods (a timeline step without a sliding window)"
            )

        saved_calibration = (post.get("calibration") or "").strip()
        if saved_calibration:
            chosen = Calibration.objects.filter(name=saved_calibration).first()
            if chosen is None:
                raise ValueError(
                    f"There is no saved calibration named '{saved_calibration}': choose another, or Pulpit's own values"
                )
            # A calibration saved for another timeline runs only once that has been confirmed (the form asks).
            run_window = int(window) if sliding and window.isdigit() else None
            if launching and not chosen.fits_timeline(step, run_window) and not post.get("confirm_calibration"):
                raise ValueError(
                    f"The calibration '{chosen.name}' was saved for {chosen.timeline}, and this analysis runs with "
                    f"{net_calibration.timeline_label(step, run_window)}: confirm to run with it anyway"
                )

        raw_threshold = (post.get("near_copy_threshold") or "").strip()
        if raw_threshold:
            try:
                threshold = float(raw_threshold)
            except ValueError as exc:
                raise ValueError(f"Near-copy similarity must be a number, got {raw_threshold!r}") from exc
            if not 0 < threshold <= 1:
                raise ValueError(f"Near-copy similarity must be above 0 and at most 1, got {raw_threshold}")

        raw_distance = (post.get("image_copy_distance") or "").strip()
        if raw_distance:
            try:
                distance = int(raw_distance)
            except ValueError as exc:
                raise ValueError(f"Image-copy distance must be a whole number of bits, got {raw_distance!r}") from exc
            if not 0 <= distance <= 64:
                raise ValueError(f"Image-copy distance must be between 0 and 64 bits, got {distance}")

        raw_depth = (post.get("environment_depth") or "").strip()
        if raw_depth:
            try:
                depth = int(raw_depth)
            except ValueError as exc:
                raise ValueError(f"Environment depth must be an integer number of hops, got {raw_depth!r}") from exc
            if depth < 0:
                raise ValueError(f"Environment level must be zero (none) or positive, got {depth}")
            if depth > 0 and launching:
                deepest = Channel.objects.aggregate(deepest=Max("environment_depth"))["deepest"] or 0
                if depth > deepest:
                    raise ValueError(
                        f"Environment level {depth} exceeds the deepest level crawled so far ({deepest}); "
                        "run Crawl Channels with the Environment option first"
                    )
        return

    if task == "compare_analysis":
        if not (post.get("project_dir") or "").strip():
            raise ValueError("Source export (project_dir) is required")
        if not (post.get("compare_target") or "").strip():
            raise ValueError("Target export name is required")
        return

    if task == "search_channels":
        raw_amount = (post.get("amount") or "").strip()
        if raw_amount:
            try:
                amount = int(raw_amount)
            except ValueError as exc:
                raise ValueError(f"Amount must be an integer, got {raw_amount!r}") from exc
            if amount < 0:
                raise ValueError(f"Amount must be zero or a positive integer, got {amount}")
        return

    if task == "crawl_channels":
        raw_timeout = (post.get("download_timeout") or "").strip()
        if raw_timeout:
            try:
                timeout = int(raw_timeout)
            except ValueError as exc:
                raise ValueError(f"Download timeout must be an integer number of seconds, got {raw_timeout!r}") from exc
            if timeout < 0:
                raise ValueError(f"Download timeout must be zero (no limit) or positive, got {timeout}")
        raw_depth = (post.get("environment_depth") or "").strip()
        if raw_depth:
            try:
                depth = int(raw_depth)
            except ValueError as exc:
                raise ValueError(f"Environment depth must be an integer number of hops, got {raw_depth!r}") from exc
            if depth < 1:
                raise ValueError(f"Environment depth must be a positive integer, got {depth}")
        return


def _read_nested(d: Any, dotted_path: str) -> Any:
    cur: Any = d
    for part in dotted_path.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return _FORM_PAYLOAD_MISSING
        cur = cur[part]
    return cur


def _toml_to_form_payload(task: str, merged: dict) -> dict:
    """Reverse of `_form_to_toml_payload`: project a merged TOML dict onto the
    flat ``{form_field_name: value}`` shape the client can apply uniformly.

    Walks the same `TASK_DEFAULT_SPECS` entries used by saving so the field
    mapping stays single-sourced. Fields missing from the merged dict are
    omitted (the client leaves those inputs untouched).
    """
    out: dict = {}
    for post_key, toml_path, kind in TASK_DEFAULT_SPECS[task]:
        value = _read_nested(merged, toml_path)
        if value is _FORM_PAYLOAD_MISSING:
            continue
        if kind == "channel_types_triplet":
            labels = ("CHANNEL", "GROUP", "USER")
            selected = set(value or [])
            for i, name in enumerate(post_key):
                out[name] = labels[i] in selected
        elif kind.startswith("bool_to_enum:"):
            _off, on = kind.split(":", 1)[1].split(",", 1)
            out[post_key] = value == on
        elif kind == "float_list":
            # TOML list of floats → comma-separated string for the text field.
            out[post_key] = ",".join(str(a) for a in value) if isinstance(value, list) else value
        else:
            out[post_key] = value
    return out


def _form_to_toml_payload(task: str, post: Any) -> dict:
    _validate_post_constraints(task, post)
    defaults = CRAWL_DEFAULTS if task == "crawl_channels" else STRUCTURAL_DEFAULTS
    payload: dict = {}
    for post_key, toml_path, kind in TASK_DEFAULT_SPECS[task]:
        if kind == "bool":
            value = bool(post.get(post_key))
        elif kind == "list":
            value = list(post.getlist(post_key))
        elif kind == "float_list":
            # Comma-separated text field → list of floats (empties skipped).
            value = [float(tok) for tok in post.get(post_key, "").split(",") if tok.strip()]
        elif kind == "value":
            value = post.get(post_key, "").strip()
        elif kind == "palette_name":
            value = post.get(post_key, "").strip()
            if value and not palette_utils.is_known_palette(value):
                raise ValueError(f"Unknown palette: {value!r}")
            if not value:
                value = _read_default(defaults, toml_path)
        elif kind == "int":
            raw = post.get(post_key, "").strip()
            try:
                value = int(raw) if raw else _read_default(defaults, toml_path)
            except (ValueError, TypeError):
                value = _read_default(defaults, toml_path)
        elif kind == "float":
            raw = post.get(post_key, "").strip()
            try:
                value = float(raw) if raw else _read_default(defaults, toml_path)
            except (ValueError, TypeError):
                value = _read_default(defaults, toml_path)
        elif kind == "fa2_iterations":
            # Either an integer (saved as int) or "Nx" multiplier (saved as str).
            # Empty input falls back to the schema default (which is also "7x").
            raw = post.get(post_key, "").strip().lower()
            if not raw:
                value = _read_default(defaults, toml_path)
            elif raw.endswith("x"):
                try:
                    float(raw[:-1])  # validate the number part
                    value = raw
                except (ValueError, TypeError):
                    value = _read_default(defaults, toml_path)
            else:
                try:
                    value = int(float(raw))
                except (ValueError, TypeError):
                    value = _read_default(defaults, toml_path)
        elif kind == "channel_types_triplet":
            labels = ("CHANNEL", "GROUP", "USER")
            value = [labels[i] for i, k in enumerate(post_key) if post.get(k)]
        elif kind.startswith("bool_to_enum:"):
            off, on = kind.split(":", 1)[1].split(",", 1)
            value = on if post.get(post_key) else off
        elif kind.startswith("enum:"):
            choices = kind.split(":", 1)[1].split(",")
            raw = (post.get(post_key) or "").strip()
            value = raw if raw in choices else _read_default(defaults, toml_path)
        else:
            raise ValueError(f"Unknown default-spec kind: {kind!r}")
        _set_nested(payload, toml_path, value)
    return payload


class PaletteColorsView(View):
    """Return the colour list of a single pypalettes palette so the Operations form
    can render a live swatch preview without embedding the whole 2707-palette catalogue."""

    def get(self, request: HttpRequest, name: str) -> JsonResponse:
        if not palette_utils.is_known_palette(name):
            return JsonResponse({"error": "unknown palette"}, status=404)
        reverse = request.GET.get("reverse", "").lower() in {"1", "true", "on", "yes"}
        try:
            raw = palette_utils.palette_colors(name, reverse=reverse)
        except (ValueError, KeyError):
            logger.exception("Could not read the colours of a known palette")
            return JsonResponse({"error": "The palette's colours could not be read."}, status=500)
        hex_list = [palette_utils.rgb_to_hex(palette_utils.parse_color(c)) for c in raw]
        return JsonResponse({"name": name, "reverse": reverse, "colors": hex_list})


class DefaultsListView(View):
    """List defaults snapshots for a task (GET) or create a new one (POST).

    GET response shape: ``{"items": [{id, title, pulpit_version,
    generated_at_iso, generated_at_human, is_base}, ...]}``. The bare baseline
    file appears first (id=``"base"``) followed by user snapshots, newest-first.

    POST: the request body is the same FormData the Run endpoint accepts, plus
    a required ``title`` field. The server allocates a fresh timestamped
    filename and returns the new item's metadata.
    """

    def get(self, request: HttpRequest, task: str) -> JsonResponse:
        if task not in TASK_DEFAULT_SPECS:
            return JsonResponse({"error": "Unknown task"}, status=404)
        return JsonResponse({"items": list_defaults(task)})

    # Match the HTML form's `<input maxlength="120">` so a script that bypasses
    # the browser can't seed huge titles that would bloat the on-disk TOML.
    MAX_TITLE_LENGTH = 120

    def post(self, request: HttpRequest, task: str) -> JsonResponse:
        if task not in TASK_DEFAULT_SPECS:
            return JsonResponse({"error": "Unknown task"}, status=404)
        title = (request.POST.get("title") or "").strip()
        if not title:
            return JsonResponse({"error": "title is required"}, status=400)
        if len(title) > self.MAX_TITLE_LENGTH:
            return JsonResponse(
                {"error": f"title must be at most {self.MAX_TITLE_LENGTH} characters"},
                status=400,
            )
        try:
            payload = _form_to_toml_payload(task, request.POST)
        except ValueError as exc:
            return JsonResponse({"error": str(exc)}, status=400)
        try:
            item = save_named(task, payload, title)
        except OSError as exc:
            # The OS's reason ("Permission denied") without the absolute path its full text names.
            logger.exception("Could not write a defaults snapshot")
            return JsonResponse({"error": f"write failed: {exc.strerror or 'see the server log'}"}, status=500)
        return JsonResponse({"saved": True, "item": item})


class DefaultsItemView(View):
    """Load one defaults snapshot, projecting it onto the form-field name space.

    Response shape: ``{"values": {form_field_name: value, ...}}``. Returns 404
    if the file is absent or the id is malformed.
    """

    def get(self, request: HttpRequest, task: str, snapshot_id: str) -> JsonResponse:
        if task not in TASK_DEFAULT_SPECS:
            return JsonResponse({"error": "Unknown task"}, status=404)
        merged = load_payload_by_id(task, snapshot_id)
        if merged is None:
            return JsonResponse({"file_present": False}, status=404)
        return JsonResponse({"values": _toml_to_form_payload(task, merged)})
