#!/usr/bin/env python3
"""Print the command that makes an export again, with the options it was made with.

An export records its options in `summary.json`; a Structural Analysis has some eighty of them. This turns
the record back into the command line, so that the same analysis can be run again — after a change of code, an
upgrade or a new crawl — and the two exports compared (`compare_exports.py`).

    python rerun_export.py 20260101-120000                      # the command, under a name of today
    python rerun_export.py 20260101-120000 --name after-fix     # … under this name
    python rerun_export.py exports/20260101-120000 -- --jobs 4 --calibration NAME   # more options, which win

    eval "$(python rerun_export.py 20260101-120000 --name again)"   # run it (the command is quoted for a shell)

The export is named, or given as a folder. What follows `--` is added at the end as it is: an option given
there takes the place of the recorded one. An option the export does not record — one added to Pulpit since it
was made — is left out, and takes today's default: the command says which.
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import shlex
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
#: Options of the command that are not part of what an analysis computes, never taken from a record.
NOT_REPEATED = frozenset({"name", "help", "version", "verbosity", "settings", "pythonpath", "traceback"})
NOT_REPEATED |= {"no_color", "force_color", "skip_checks", "confirm_calibration", "jobs"}
#: Options a summary records as the run resolved them since 0.34 only: null in an earlier export says that the
#: flag was left out, and the run took the configuration of its day, which the export does not hold.
RESOLVED_SINCE_034 = frozenset({"channel_types", "edge_weight_strategy"})


def arguments(options: dict[str, Any], parser: argparse.ArgumentParser) -> tuple[list[str], list[str]]:
    """The command-line arguments that give ``options`` (an export's recorded options) back through ``parser``
    (the command's own), and the options of the command the record does not hold."""
    argv: list[str] = []
    unrecorded: list[str] = []
    for action in parser._actions:
        if action.dest in NOT_REPEATED or not action.option_strings:
            continue
        if action.help == argparse.SUPPRESS:
            continue  # an option kept for old command lines only
        if action.dest not in options:
            unrecorded.append(action.option_strings[0])
            continue
        value = options[action.dest]
        if value is None and action.dest in RESOLVED_SINCE_034:
            unrecorded.append(action.option_strings[0])
            continue
        if isinstance(action, argparse.BooleanOptionalAction):
            if value is None:
                continue
            wanted = [flag for flag in action.option_strings if flag.startswith("--no-") != bool(value)]
            argv.append(wanted[0])
        elif isinstance(action, argparse._StoreTrueAction):
            if value:
                argv.append(action.option_strings[0])
        elif value is not None and value != "":
            flag, text = action.option_strings[0], str(value)
            # A value starting with "-" is written as one argument, --flag=value: standing alone it would be
            # read as an option, and Django honours --settings and --pythonpath wherever they stand, so the
            # summary.json of an export received from someone else could name the code the command runs.
            argv += [f"{flag}={text}"] if text.startswith("-") else [flag, text]
    return argv, unrecorded


def export_folder(named: str) -> Path:
    given = Path(named)
    for folder in (given, ROOT / "exports" / named):
        if (folder / "summary.json").is_file():
            return folder
    raise SystemExit(f"No export found as '{named}': neither a folder with a summary.json nor a name under exports/.")


def command_parser() -> argparse.ArgumentParser:
    """The parser of ``structural_analysis`` itself: what turns a dest back into its flag."""
    sys.path.insert(0, str(ROOT))
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "webapp_engine.settings")
    import django

    django.setup()
    from network.management.commands.structural_analysis import Command

    return Command().create_parser("manage.py", "structural_analysis")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("export", help="the export's name under exports/, or its folder")
    parser.add_argument("--name", help="the name of the new export (default: rerun-<today>-<the export's name>)")
    parser.add_argument("more", nargs="*", help="after --: options added at the end, as they are")
    args = parser.parse_args(argv)

    folder = export_folder(args.export)
    summary = json.loads((folder / "summary.json").read_text())
    recorded, unrecorded = arguments(summary.get("options") or {}, command_parser())
    name = args.name or f"rerun-{datetime.date.today():%Y%m%d}-{folder.name}"
    command = ["python", "manage.py", "structural_analysis", "--name", name, *recorded, *args.more]
    print(" ".join(shlex.quote(part) for part in command))
    if unrecorded:
        print(
            f"# Not recorded by this export (made with Pulpit {summary.get('pulpit_version', '?')}), left at "
            f"today's defaults: {', '.join(unrecorded)}",
            file=sys.stderr,
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
