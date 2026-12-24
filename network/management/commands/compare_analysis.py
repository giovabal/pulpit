import argparse
import contextlib
import json
import os
import re
from pathlib import Path
from typing import Any

from django.core.management.base import BaseCommand, CommandError

from network import exporter, publication, site, tables
from runner.tmp_dir import LOCK_SUFFIX, STAGING_SUFFIX, LockHeldError, exports_root, held_lock
from webapp.models import Project
from webapp_engine.command_logging import styled_warning_logs

# What the comparison page reads of each analysis besides its channels: the whole-network statistics and the
# modularity of each grouping method, written by a structural analysis with HTML or Excel output.
NETWORK_METRICS = os.path.join("data", "network_metrics.json")


class Command(BaseCommand):
    help = "Compare this structural analysis with a previous one and generate side-by-side comparison tables."

    def add_arguments(self, parser: Any) -> None:
        parser.add_argument(
            "project_dir",
            metavar="PROJECT_DIR",
            help=(
                "Path to a graph/ output directory from a previous structural_analysis run "
                "(the directory that contains index.html). "
                "Its data/, graph files, *_table.html, and *.xlsx files are copied with _2 suffixes; "
                "network_compare_table.html is generated with side-by-side metrics tables and scatter plots."
            ),
        )
        parser.add_argument(
            "--seo",
            action=argparse.BooleanOptionalAction,
            default=None,
            help=(
                "Optimise the export for search engines once it is published (--seo), or keep search engines "
                "and AI crawlers out (--no-seo). Applied to every page of the target export, the compared "
                "copies included. Defaults to the choice its structural_analysis run recorded in summary.json. "
                "See docs/export-formats.md#publishing-an-export."
            ),
        )
        parser.add_argument(
            "--public-url",
            dest="public_url",
            default=None,
            metavar="URL",
            help=(
                "The address the target export will be published at (canonical links and sitemap.xml with "
                "--seo). Defaults to the one its structural_analysis run recorded in summary.json."
            ),
        )
        parser.add_argument(
            "--target",
            dest="target",
            default="",
            help=(
                "Name of the export to write comparison files into (exports/<name>/): an existing export, made "
                "by structural_analysis. Required."
            ),
        )

    def handle(self, *args: Any, **options: Any) -> None:
        # Route logger.warning/error lines (e.g. exporter HTML patching) through
        # self.style so they carry severity colour in the Operations panel.
        with styled_warning_logs(self.style):
            self._handle(*args, **options)

    def _handle(self, *args: Any, **options: Any) -> None:
        compare_dir = os.path.abspath(options["project_dir"])
        if not os.path.isdir(compare_dir):
            raise CommandError(f"Not a directory: {compare_dir!r}")
        if not os.path.isfile(os.path.join(compare_dir, "index.html")):
            raise CommandError(
                f"{compare_dir!r} does not look like a graph/ output directory "
                "(no index.html found). Point to the directory that contains index.html."
            )
        if os.path.basename(compare_dir).endswith((STAGING_SUFFIX, ".old")):
            raise CommandError(
                f"{compare_dir!r} is the unfinished or backup copy of an export, not an export: "
                "point to the published one."
            )

        target_name = re.sub(r"[^\w\-]", "-", (options.get("target") or "").strip()).strip("-")
        if not target_name:
            raise CommandError("--target is required: specify the name of the export to write comparison files into.")
        root_target = str(exports_root() / target_name)
        # The target is "this analysis" of the comparison page: its own data/ is what the compared copies are set
        # against, so it has to be a finished export, never a folder made here.
        if not os.path.isfile(os.path.join(root_target, "summary.json")):
            raise CommandError(
                f"There is no export named {target_name!r} (exports/{target_name}/ with its summary.json): "
                "run a structural analysis with that name first, or pick an existing export."
            )
        if os.path.realpath(compare_dir) == os.path.realpath(root_target):
            raise CommandError(f"exports/{target_name}/ cannot be compared with itself: pick another export.")
        # Both exports must be this version's kind of site: the pages of the two are combined under one set of
        # scripts and styles, and an export made before pages carried the shared navigation has neither the
        # markers the site pass fills nor the scripts its own pages were written for.
        for role, folder in (("target", root_target), ("compared", compare_dir)):
            if not site.is_site(folder):
                raise CommandError(
                    f"The {role} export ({folder}) was made by an earlier version of Pulpit and cannot be combined "
                    "with this version's pages. Run its structural analysis again, then compare."
                )

        with contextlib.ExitStack() as held:
            # A structural analysis of the same name renames exports/<name>/ away when it publishes, and one of the
            # compared export's name rewrites what is being copied: neither may run while this one does.
            for name in dict.fromkeys((target_name, _export_name(compare_dir))):
                if not name:
                    continue
                try:
                    held.enter_context(held_lock(exports_root() / f"{name}{LOCK_SUFFIX}"))
                except LockHeldError as e:
                    raise CommandError(
                        f"An analysis is writing exports/{name}/: wait for it to end, then compare."
                    ) from e
            self._compare(compare_dir, root_target, options)

    def _compare(self, compare_dir: str, root_target: str, options: dict[str, Any]) -> None:
        project_title: str = Project.load().title
        recorded = _recorded_options(root_target)
        seo = options["seo"]
        if seo is None:
            seo = recorded.get("seo") is True
        raw_public_url = options.get("public_url")
        if raw_public_url is None:
            raw_public_url = _recorded_public_url(root_target)
        try:
            public_url = publication.normalise_public_url(raw_public_url)
        except ValueError as exc:
            raise CommandError(f"--public-url: {exc}") from exc
        for role, folder in (("This", root_target), ("The compared", compare_dir)):
            if not os.path.isfile(os.path.join(folder, NETWORK_METRICS)):
                self.stdout.write(
                    self.style.WARNING(
                        f"{role} analysis has no whole-network statistics ({NETWORK_METRICS}): it was made "
                        "without HTML or Excel output, so the comparison shows its channels only."
                    )
                )

        self.stdout.write("- compare analysis files")
        exporter.copy_shared_assets(root_target)
        try:
            tables.copy_compare_project(compare_dir, root_target, project_title=project_title, seo=seo)
        except tables.ComparedExportError as e:
            raise CommandError(f"The compared export cannot be used: {e}") from e
        self.stdout.write("- comparison table (html)")
        tables.write_network_compare_table_html(
            output_filename=os.path.join(root_target, "network_compare_table.html"),
            seo=seo,
            project_title=project_title,
        )
        # The landing page, the navigation and the data dictionary are rebuilt from the files now on disk, the
        # compared copies included, and the publication policy is applied to every page.
        self.stdout.write("- overview, navigation, methods record and data dictionary")
        written = site.finalise(root_target, project_title=project_title, seo=seo, public_url=public_url)
        self.stdout.write(f"- publication: {'search-optimised' if seo else 'private'} — {', '.join(written)}")

        self.stdout.write(self.style.SUCCESS("\nDone."))


def _export_name(folder: str) -> str:
    """The name of *folder* when it is an export in exports/ (whose runs take ``exports/<name>.lock``), else ``""``."""
    path = Path(folder).resolve()
    return path.name if path.parent == exports_root().resolve() else ""


def _recorded_options(root_target: str) -> dict[str, Any]:
    """The options the target export's own run recorded in its summary.json, ``{}`` without them."""
    try:
        with open(os.path.join(root_target, "summary.json"), encoding="utf-8") as f:
            summary = json.load(f)
    except (OSError, ValueError):
        return {}
    options = summary.get("options") if isinstance(summary, dict) else None
    return options if isinstance(options, dict) else {}


def _recorded_public_url(root_target: str) -> str:
    """The ``--public-url`` the target export's own run recorded in its summary.json, ``""`` without one."""
    value = _recorded_options(root_target).get("public_url")
    return value if isinstance(value, str) else ""
