"""Calibration (Manage → Calibration): what can be checked, the command's run, the results kept, and the
calibrations saved.

The page lists the parameters :mod:`network.calibration` can check, launches ``python manage.py calibrate`` as
a task (``runner.tasks``, like the Operations panel's commands), follows its log, and shows the runs kept in
the database (:class:`~webapp.models.CalibrationRun`). A set of values for those parameters is saved under a
name (:class:`~webapp.models.Calibration`), to be chosen in the Structural Analysis form.
"""

from __future__ import annotations

import json
import os
import re
from datetime import timedelta
from typing import Any

from django.utils import timezone

from network import calibration, periods
from network.graph_builder import VALID_EDGE_WEIGHT_STRATEGIES
from network.management.commands.calibrate import GRAPH_OPTIONS, default_jobs
from network.robustness import SINGLE_TIES_RULES
from runner import tasks
from runner.tmp_dir import exports_root
from webapp.models import Calibration, CalibrationRun
from webapp.utils.channel_types import VALID_CHANNEL_TYPES

from rest_framework import status
from rest_framework.decorators import api_view
from rest_framework.response import Response

TASK = "calibrate"
#: A run still marked as running this long after its last sign of life, with no task running, was killed.
STALE_AFTER = timedelta(minutes=15)
#: Runs listed under the latest one.
LISTED_RUNS = 30
MAX_WEIGHT_CLASSES = 50
NAME_LENGTH = 80


def _saved(row: Calibration) -> dict[str, Any]:
    """A saved calibration as the page and the Structural Analysis form read it."""
    return {
        "id": row.pk,
        "name": row.name,
        "description": row.description,
        "values": row.checked_values,
        "summary": row.summary,
        "timeline_step": row.timeline_step or "none",
        "timeline_window": row.timeline_window,
        "timeline": row.timeline,
        "run": row.run_id,
        "run_started": row.run.started.isoformat() if row.run_id else None,
        "created": row._created.isoformat(),
    }


def saved_calibrations() -> list[dict[str, Any]]:
    """Every saved calibration, by name."""
    return [_saved(row) for row in Calibration.objects.select_related("run")]


def _timeline(data: Any) -> tuple[str, int | None]:
    """A timeline's step and window as a request names them, checked as an analysis checks them."""
    step = data.get("timeline_step") or "none"
    if step not in ("none", *periods.STEPS):
        raise ValueError(f"Unknown timeline step '{step}'.")
    window = data.get("timeline_window")
    if window in (None, "", 0, "0"):
        return step, None
    try:
        months = int(window)
    except (TypeError, ValueError) as error:
        raise ValueError("The window is a whole number of months.") from error
    if step == "none":
        raise ValueError("A sliding window needs a timeline step (year, quarter or month).")
    try:
        periods.validate(step, months)
    except ValueError as error:
        raise ValueError(str(error)[:1].upper() + str(error)[1:] + ".") from error
    return step, months


def _name(raw: Any, *, taken_by_other_than: int | None = None) -> str:
    """A calibration's name, checked. It reaches the command line as a value of its own, so it cannot begin
    with a dash, and it is what an analysis is run with, so it cannot be another's."""
    if not isinstance(raw, str):
        raise ValueError("A calibration needs a name.")
    name = " ".join(raw.split())
    if not name:
        raise ValueError("A calibration needs a name.")
    if len(name) > NAME_LENGTH:
        raise ValueError(f"The name is too long ({NAME_LENGTH} characters at most).")
    if name.startswith("-") or not name.isprintable():
        raise ValueError("The name cannot begin with a dash, nor hold a character that does not print.")
    others = Calibration.objects.filter(name=name)
    if taken_by_other_than is not None:
        others = others.exclude(pk=taken_by_other_than)
    if others.exists():
        raise ValueError(f"A calibration named '{name}' is already saved.")
    return name


def _exports() -> list[dict[str, Any]]:
    """The exports whose options a calibration can take, newest first."""
    found: list[dict[str, Any]] = []
    try:
        folders = sorted(exports_root().iterdir())
    except OSError:
        return found
    for folder in folders:
        if not folder.is_dir() or folder.name.endswith((".tmp", ".old")):
            continue
        try:
            summary = json.loads((folder / "summary.json").read_text())
        except (OSError, ValueError):
            continue
        options = summary.get("options") or {}
        found.append(
            {
                "name": folder.name,
                "created_at": summary.get("created_at"),
                "nodes": summary.get("nodes"),
                "edges": summary.get("edges"),
                "options": {key: options[key] for key in GRAPH_OPTIONS if options.get(key) not in (None, "", False)},
            }
        )
    found.sort(key=lambda export: export.get("created_at") or "", reverse=True)
    return found


def _run(run: CalibrationRun, *, task_running: bool, full: bool = False) -> dict[str, Any]:
    """A kept calibration as the page reads it; with ``full``, its tables too."""
    payload = run.payload or {}
    state = run.status
    if state == CalibrationRun.RUNNING and not task_running and timezone.now() - run._updated > STALE_AFTER:
        state = "interrupted"
    row: dict[str, Any] = {
        "id": run.pk,
        "started": run.started.isoformat(),
        "finished": run.finished.isoformat() if run.finished else None,
        "status": state,
        "pulpit_version": run.pulpit_version,
        "effort": run.effort,
        "checks": run.checks,
        "options": run.options,
        "summary": run.summary,
        "error": run.error,
        "seconds": payload.get("seconds"),
        "network": calibration.network_line(payload) if payload.get("graph") else None,
        "timeline_step": (run.options or {}).get("timeline_step") or "none",
        "timeline_window": (run.options or {}).get("timeline_window"),
        "timeline": calibration.timeline_label(
            (run.options or {}).get("timeline_step"), (run.options or {}).get("timeline_window")
        ),
    }
    if full:
        # A calibration kept by a version that laid its result out otherwise keeps its conclusions, not its tables.
        current = payload.get("version") == calibration.PAYLOAD_VERSION
        row.update(
            {
                "parameters": payload.get("parameters", []),
                "tests": payload.get("tests", []),
                # What the run argues for, to start a calibration from; and the values it checked.
                "proposed": calibration.proposed_values(payload),
                "values": payload.get("values") or {},
                "tables": calibration.tables(payload) if current and payload.get("checks") else [],
                "outdated": bool(payload.get("checks")) and not current,
                "skipped": payload.get("skipped", {}),
                "habits": payload.get("habits", {}),
                "done_checks": list(payload.get("checks", {})),
                # A timeline: what each parameter needs network by network, and the periods one can look into.
                "networks": calibration.timeline_table(payload) if current else None,
                "periods": [
                    {
                        "key": period["key"],
                        "label": period["label"],
                        "checked": bool(period.get("checks")),
                        "skipped_reason": period.get("skipped_reason"),
                    }
                    for period in payload.get("periods", [])
                ],
            }
        )
    return row


def _period(run: CalibrationRun, key: str) -> dict[str, Any] | None:
    """What the checks found on one period's network of a kept run: its tests and tables, as for the whole range."""
    payload = run.payload or {}
    entry = next((period for period in payload.get("periods", []) if period.get("key") == key), None)
    if entry is None:
        return None
    current = payload.get("version") == calibration.PAYLOAD_VERSION
    checked = bool(entry.get("checks"))
    return {
        "key": entry["key"],
        "label": entry["label"],
        "network": calibration.network_line(entry) if entry.get("graph") else None,
        "skipped_reason": entry.get("skipped_reason"),
        "parameters": entry.get("parameters", []),
        "tests": entry.get("tests", []),
        "tables": calibration.tables(entry) if current and checked else [],
        "skipped": entry.get("skipped", {}),
    }


@api_view(["GET"])
def calibration_info(request: Any) -> Response:
    """Everything the page shows on arrival: the catalogue, the task's state, the latest result, the runs kept."""
    state = tasks.get_status(TASK)
    running = state["status"] == "running"
    runs = list(CalibrationRun.objects.all()[:LISTED_RUNS])
    return Response(
        {
            **calibration.catalogue(),
            "exports": _exports(),
            "default_jobs": default_jobs(),
            "max_jobs": os.cpu_count() or 1,
            "task": state,
            "latest": _run(runs[0], task_running=running, full=True) if runs else None,
            "runs": [_run(run, task_running=running) for run in runs],
            "saved": saved_calibrations(),
        }
    )


#: The network's on/off options, with the flag of each.
_NETWORK_TOGGLES: dict[str, str] = {
    "include_mentions": "mentions",
    "include_self_references": "self-references",
    "near_copy_edges": "near-copy-edges",
    "image_copy_edges": "image-copy-edges",
    "draw_dead_leaves": "draw-dead-leaves",
    "include_lost": "include-lost",
    "include_private": "include-private",
}
#: Its numbers: flag, type, smallest and largest value.
_NETWORK_NUMBERS: dict[str, tuple[str, type, float, float]] = {
    "near_copy_threshold": ("near-copy-threshold", float, 0.01, 1),
    "near_copy_min_tokens": ("near-copy-min-tokens", int, 1, 10_000),
    "near_copy_shingle_size": ("near-copy-shingle-size", int, 1, 100),
    "image_copy_distance": ("image-copy-distance", int, 0, 64),
    "environment_depth": ("environment-depth", int, 0, 100),
    "community_backbone_alpha": ("community-backbone-alpha", float, 0, 0.99),
    "robustness_alpha": ("robustness-alpha", float, 0, 1),
    "robustness_null": ("robustness-null", int, 0, 100_000),
    "robustness_sample": ("robustness-sample", int, 1, 10_000_000),
}
_DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _network_arguments(network: Any) -> list[str]:
    """The command's arguments for a network given option by option (the one a Structural Analysis form set:
    ``runner.views.CalibrationSettingsView``). Every value is checked here, being a request's; what the options
    mean together is checked by the command, as for an analysis. The timeline is not read here: a run names it
    on its own."""
    if not isinstance(network, dict):
        raise ValueError("The network's options are given one by one.")
    unknown = sorted(set(network) - set(GRAPH_OPTIONS))
    if unknown:
        raise ValueError(f"Unknown network option(s): {', '.join(unknown)}.")
    arguments: list[str] = []
    for key, flag in _NETWORK_TOGGLES.items():
        if network.get(key) is not None:
            if not isinstance(network[key], bool):
                raise ValueError(f"{key.replace('_', ' ')}: yes or no.")
            arguments.append(f"--{flag}" if network[key] else f"--no-{flag}")
    for key in ("startdate", "enddate"):
        if network.get(key) not in (None, ""):
            if not isinstance(network[key], str) or not _DAY.match(network[key]):
                raise ValueError(f"{key}: a date as YYYY-MM-DD.")
            arguments += [f"--{key}", network[key]]
    if network.get("channel_types") not in (None, ""):
        types = [part.strip().upper() for part in str(network["channel_types"]).split(",") if part.strip()]
        if not types or set(types) - set(VALID_CHANNEL_TYPES):
            raise ValueError("Unknown channel type.")
        arguments += ["--channel-types", ",".join(types)]
    if network.get("filter_labels") not in (None, ""):
        try:
            labels = [int(part) for part in str(network["filter_labels"]).split(",") if part.strip()]
        except ValueError as error:
            raise ValueError("The scope filter is a list of label ids.") from error
        if any(label < 1 for label in labels):
            raise ValueError("The scope filter is a list of label ids.")
        arguments += ["--filter-labels", ",".join(str(label) for label in labels)]
    if network.get("edge_weight_strategy") not in (None, ""):
        strategy = network["edge_weight_strategy"]
        if not isinstance(strategy, str) or strategy not in VALID_EDGE_WEIGHT_STRATEGIES:
            raise ValueError("Unknown edge weight strategy.")
        arguments += ["--edge-weight-strategy", network["edge_weight_strategy"]]
    if network.get("robustness_null_model") not in (None, ""):
        model = network["robustness_null_model"]
        if not isinstance(model, str) or model not in ("configuration", "reciprocal"):
            raise ValueError("Unknown robustness null model.")
        arguments += ["--robustness-null-model", network["robustness_null_model"]]
    if network.get("backbone_single_ties") not in (None, ""):
        rule = network["backbone_single_ties"]
        if not isinstance(rule, str) or rule not in SINGLE_TIES_RULES:
            raise ValueError("Unknown rule for the backbone's single ties.")
        arguments += ["--backbone-single-ties", rule]
    for key, (flag, kind, low, high) in _NETWORK_NUMBERS.items():
        value = network.get(key)
        if value in (None, ""):
            continue
        if isinstance(value, bool) or not isinstance(value, int | float):
            raise ValueError(f"{key.replace('_', ' ')}: a number.")
        if kind is int and int(value) != value:
            raise ValueError(f"{key.replace('_', ' ')}: a whole number.")
        if not low <= value <= high:
            raise ValueError(f"{key.replace('_', ' ')}: between {low} and {high}.")
        arguments += [f"--{flag}", str(kind(value))]
    return arguments


def _arguments(data: Any) -> list[str]:
    """The command's arguments for a request, every value checked: nothing a request sends reaches the command
    line unless it is one of the values the command names."""
    checks = data.get("checks") or []
    if not isinstance(checks, list) or not all(isinstance(check, str) for check in checks):
        raise ValueError("checks must be a list of names.")
    if not checks:
        raise ValueError("Choose at least one check.")
    selected = calibration.parse_checks(checks)
    effort = data.get("effort") or calibration.DEFAULT_EFFORT
    if effort not in calibration.EFFORTS:
        raise ValueError(f"Unknown effort '{effort}'.")
    arguments = ["--checks", ",".join(selected), "--effort", effort]

    jobs = data.get("jobs")
    if jobs not in (None, ""):
        try:
            jobs = int(jobs)
        except (TypeError, ValueError) as error:
            raise ValueError("The number of worker processes must be a whole number.") from error
        if not 1 <= jobs <= (os.cpu_count() or 1):
            raise ValueError(f"The number of worker processes must be between 1 and {os.cpu_count() or 1}.")
        arguments += ["--jobs", str(jobs)]

    # Both always said, the window as 0 when there is none: a flag left out is read off the export the run
    # is modelled on (--like-export), or off the panel's defaults, which may hold another window.
    step, months = _timeline(data)
    arguments += ["--timeline-step", step, "--timeline-window", str(months or 0)]

    export = data.get("like_export") or ""
    if export:
        if export not in {entry["name"] for entry in _exports()}:
            raise ValueError(f"There is no export named '{export}'.")
        arguments += ["--like-export", export]
    if data.get("network") is not None:
        if export:
            raise ValueError("The network is that of an export or the one set option by option, not both.")
        arguments += _network_arguments(data["network"])

    saved = data.get("calibration") or ""
    if saved:
        if not isinstance(saved, str) or not Calibration.objects.filter(name=saved).exists():
            raise ValueError(f"There is no saved calibration named '{saved}'.")
        arguments += ["--calibration", saved]

    optimisers = data.get("optimisers")
    if optimisers:
        if not isinstance(optimisers, list) or set(optimisers) - set(calibration.MODULARITY_OPTIMISERS):
            raise ValueError("Unknown optimiser.")
        arguments += ["--optimisers", ",".join(key for key in calibration.MODULARITY_OPTIMISERS if key in optimisers)]

    if data.get("block_models"):
        arguments += ["--block-models"]

    classes = data.get("weight_classes")
    if classes:
        try:
            numbers = sorted(
                {int(value) for value in (classes if isinstance(classes, list) else str(classes).split(","))}
            )
        except (TypeError, ValueError) as error:
            raise ValueError("The weight classes to try must be whole numbers.") from error
        if not all(1 <= value <= MAX_WEIGHT_CLASSES for value in numbers):
            raise ValueError(f"The weight classes to try must be between 1 and {MAX_WEIGHT_CLASSES}.")
        arguments += ["--weight-classes", ",".join(str(value) for value in numbers)]
    return arguments


@api_view(["POST"])
def calibration_run(request: Any) -> Response:
    """Launch a calibration. 400 for a request that names something unknown, 409 while one runs."""
    try:
        arguments = _arguments(request.data)
    except ValueError as error:
        return Response({"detail": str(error)}, status=status.HTTP_400_BAD_REQUEST)
    try:
        tasks.launch(TASK, arguments)
    except RuntimeError:
        return Response({"detail": "A calibration is already running."}, status=status.HTTP_409_CONFLICT)
    return Response({"task": tasks.get_status(TASK), "arguments": arguments})


@api_view(["POST"])
def calibration_abort(request: Any) -> Response:
    """Stop the running calibration: the checks it finished are kept."""
    return Response({"sent": tasks.abort(TASK)})


@api_view(["GET"])
def calibration_status(request: Any) -> Response:
    """The task's state and the lines its log gained since ``offset`` (``since`` = the run they belong to)."""
    try:
        offset = max(0, int(request.query_params.get("offset", 0)))
    except (TypeError, ValueError):
        return Response({"detail": "invalid offset"}, status=status.HTTP_400_BAD_REQUEST)
    lines, next_offset = tasks.get_log_lines(TASK, offset, since=request.query_params.get("since") or None)
    return Response({**tasks.get_status(TASK), "lines": lines, "next_offset": next_offset})


@api_view(["GET", "DELETE"])
def calibration_detail(request: Any, pk: int) -> Response:
    """One kept calibration with its tables — with ``?period=<key>``, what it found on that period's network —
    or its removal (not while it is the one running)."""
    try:
        run = CalibrationRun.objects.get(pk=pk)
    except CalibrationRun.DoesNotExist:
        return Response({"detail": "Not found."}, status=status.HTTP_404_NOT_FOUND)
    running = tasks.get_status(TASK)["status"] == "running"
    if request.method == "DELETE":
        if run.status == CalibrationRun.RUNNING and running:
            return Response({"detail": "This calibration is running."}, status=status.HTTP_409_CONFLICT)
        run.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)
    wanted = request.query_params.get("period")
    if wanted:
        period = _period(run, wanted)
        if period is None:
            return Response({"detail": "This run has no such period."}, status=status.HTTP_404_NOT_FOUND)
        return Response(period)
    return Response(_run(run, task_running=running, full=True))


def _fields(data: Any, *, row: Calibration | None = None) -> dict[str, Any]:
    """The fields of a saved calibration a request sets, checked: on creation all of them, on a change those sent."""
    fields: dict[str, Any] = {}
    if row is None or "name" in data:
        fields["name"] = _name(data.get("name"), taken_by_other_than=row.pk if row else None)
    if row is None or "description" in data:
        description = data.get("description") or ""
        if not isinstance(description, str):
            raise ValueError("The description is a text.")
        fields["description"] = description.strip()
    if row is None or "values" in data:
        fields["values"] = calibration.clean_values(data.get("values"))
    if row is None or "timeline_step" in data or "timeline_window" in data:
        merged = (
            data
            if row is None
            else {"timeline_step": row.timeline_step, "timeline_window": row.timeline_window, **data}
        )
        fields["timeline_step"], fields["timeline_window"] = _timeline(merged)
    if "run" in data:
        run = data.get("run")
        if run in (None, ""):
            fields["run"] = None
        else:
            try:
                fields["run"] = CalibrationRun.objects.get(pk=int(run))
            except (TypeError, ValueError, CalibrationRun.DoesNotExist) as error:
                raise ValueError("The calibration run named does not exist.") from error
    return fields


@api_view(["GET", "POST"])
def calibrations(request: Any) -> Response:
    """The saved calibrations, or a new one: ``name``, ``description``, ``values`` (a value per parameter, those
    left out taking Pulpit's own) and ``run``, the kept run the values come from."""
    if request.method == "GET":
        return Response(saved_calibrations())
    try:
        fields = _fields(request.data)
    except ValueError as error:
        return Response({"detail": str(error)}, status=status.HTTP_400_BAD_REQUEST)
    return Response(_saved(Calibration.objects.create(**fields)), status=status.HTTP_201_CREATED)


@api_view(["PATCH", "DELETE"])
def calibration_saved(request: Any, pk: int) -> Response:
    """Change a saved calibration's name, description or values, or delete it. An export made with it keeps
    its own record of the values (``summary.json``, ``PARAMETERS.md``)."""
    try:
        row = Calibration.objects.get(pk=pk)
    except Calibration.DoesNotExist:
        return Response({"detail": "Not found."}, status=status.HTTP_404_NOT_FOUND)
    if request.method == "DELETE":
        row.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)
    try:
        fields = _fields(request.data, row=row)
    except ValueError as error:
        return Response({"detail": str(error)}, status=status.HTTP_400_BAD_REQUEST)
    for name, value in fields.items():
        setattr(row, name, value)
    row.save()
    return Response(_saved(row))
