"""The export as one small web site, assembled once all of its files are written.

:func:`finalise` runs last in ``structural_analysis`` (after ``summary.json``) and again in ``compare_analysis``.
It reads what is actually on disk, so no link points at a page or a file the export does not hold:

* ``methods.html``: ``PARAMETERS.md`` as a page;
* ``AGENTS.md``: the guide for AI assistants, and the ``CLAUDE.md`` that points at it (``network.ai_guide``);
* ``data.html`` and ``DATA.md``: the data dictionary (``network.data_dictionary``);
* ``index.html``: the study header, the cards grouped by research question (``network.pages``), the
  timeline's periods, the *Data and methods* file list and *How to cite*;
* in every page: the navigation (a breadcrumb and the *Contents* menu, the current page marked) between the
  ``<!-- pulpit:sitenav -->`` markers, and the page's method link and downloads between the
  ``<!-- pulpit:pagetools -->`` markers (the maps carry the navigation only);
* then the search-engine / crawler policy (``network.publication.publish``).

Each step replaces what an earlier run put between its markers, so running it twice gives the same pages.
"""

from __future__ import annotations

import datetime
import html
import json
import logging
import os
import re
from dataclasses import dataclass, field
from typing import Any

from django.conf import settings
from django.template.loader import render_to_string

from network import ai_guide, data_dictionary, pages, publication, workbooks
from network.parameters import PARAMETERS_FILENAME

logger = logging.getLogger(__name__)

METHODS_PAGE = "methods.html"
DATA_PAGE = data_dictionary.DATA_PAGE
DATA_AND_METHODS = "Data and methods"
# Where compare_analysis copies the compared analysis' data/ folder and its summary.json.
COMPARED_DATA_DIR = publication.COMPARED_DATA_DIR
# The compared analysis' methods record (compare_analysis copies its PARAMETERS.md in as PARAMETERS_2.md).
COMPARED_PARAMETERS = pages.compared_name(PARAMETERS_FILENAME)
COMPARED_METHODS_PAGE = pages.compared_name(METHODS_PAGE)
# Pages outside the catalogue (they have no card): their titles and the records they render.
RECORD_PAGES: dict[str, str] = {
    METHODS_PAGE: "Methods record",
    COMPARED_METHODS_PAGE: "Methods record (compared analysis)",
    DATA_PAGE: "Data dictionary",
}
SCOPE_FILE = pages.SCOPE_FILE
RECORD_DOWNLOADS: dict[str, tuple[tuple[str, str], ...]] = {
    METHODS_PAGE: (
        (PARAMETERS_FILENAME, "Methods record"),
        ("summary.json", "Run options"),
        (SCOPE_FILE, "Scope decisions"),
    ),
    COMPARED_METHODS_PAGE: ((COMPARED_PARAMETERS, "Methods record"),),
    DATA_PAGE: (
        (data_dictionary.DATA_MD, "Data dictionary"),
        (data_dictionary.GUIDE_MD, "Guide for AI assistants"),
    ),
}

SITENAV = ("<!-- pulpit:sitenav -->", "<!-- /pulpit:sitenav -->")
PAGETOOLS = ("<!-- pulpit:pagetools -->", "<!-- /pulpit:pagetools -->")
# In a map's screen-reader summary: where the same information can be read as tables.
TABLELINKS = ("<!-- pulpit:tablelinks -->", "<!-- /pulpit:tablelinks -->")
# The tables a map's summary points at, with how the sentence names each.
MAP_TABLES: tuple[tuple[str, str], ...] = (
    ("channel_table.html", "per-channel measures"),
    ("community_table.html", "community statistics"),
    ("network_table.html", "whole-network statistics"),
)

# Format badges of the downloads, by extension.
FORMATS: dict[str, str] = {
    ".xlsx": "XLSX",
    ".csv": "CSV",
    ".gexf": "GEXF",
    ".graphml": "GraphML",
    ".md": "Markdown",
    ".json": "JSON",
}


def _esc(text: object) -> str:
    return html.escape(str(text), quote=True)


def human_size(size: int) -> str:
    """``size`` bytes as a short figure: ``812 B``, ``14 kB``, ``3.2 MB`` (decimal units)."""
    if size < 1000:
        return f"{size} B"
    value = float(size)
    for unit in ("kB", "MB", "GB"):
        value /= 1000
        # Compare what will be printed, so 999,999 B reads "1.0 MB" and never "1000 kB".
        if round(value) < 1000 or unit == "GB":
            return f"{value:.0f} {unit}" if round(value, 1) >= 10 else f"{value:.1f} {unit}"
    return f"{value:.1f} GB"  # pragma: no cover - the loop always returns


def format_of(name: str) -> str:
    return FORMATS.get(os.path.splitext(name)[1].lower(), os.path.splitext(name)[1].lstrip(".").upper())


# ── What the export holds ────────────────────────────────────────────────────


@dataclass
class Inventory:
    """The files at the root of an export, and the facts its metadata records."""

    root: str
    names: list[str]
    summary: dict[str, Any] = field(default_factory=dict)
    meta: dict[str, Any] = field(default_factory=dict)
    timeline: dict[str, Any] = field(default_factory=dict)

    @property
    def version(self) -> str:
        """The Pulpit version that made the export (the running one for an export that records none)."""
        return str(self.summary.get("pulpit_version") or getattr(settings, "APP_VERSION", ""))

    @property
    def created(self) -> str:
        """The day the export was made, ISO."""
        return _date(self.summary.get("created_at")) or datetime.date.today().isoformat()

    def has(self, name: str) -> bool:
        return name in self.names

    def size(self, name: str) -> int:
        try:
            return os.path.getsize(os.path.join(self.root, name))
        except OSError:
            return 0

    def html_pages(self) -> list[str]:
        return [name for name in self.names if name.endswith(".html")]


def _read_json(path: str) -> dict[str, Any]:
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def inventory(root: str) -> Inventory:
    names = sorted(
        name for name in os.listdir(root) if not name.startswith(".") and os.path.isfile(os.path.join(root, name))
    )
    return Inventory(
        root=root,
        names=names,
        summary=_read_json(os.path.join(root, "summary.json")),
        meta=_read_json(os.path.join(root, "data", "meta.json")),
        timeline=_read_json(os.path.join(root, "data", "timeline.json")),
    )


def is_site(root: str) -> bool:
    """Whether the export at *root* was written as a site by this layout: its landing page carries the
    navigation markers the site pass fills. An export of an earlier version does not."""
    try:
        with open(os.path.join(root, pages.LANDING_PAGE), encoding="utf-8") as f:
            return SITENAV[0] in f.read()
    except OSError:
        return False


def compared_inventory(inv: Inventory) -> Inventory:
    """The records of the compared analysis (``compare_analysis`` copies them into ``data_2/``): what the
    About sheet of a ``*_2.xlsx`` workbook states, which is that analysis' scope and not this export's."""
    folder = os.path.join(inv.root, COMPARED_DATA_DIR)
    return Inventory(
        root=inv.root,
        names=inv.names,
        summary=_read_json(os.path.join(folder, "summary.json")),
        meta=_read_json(os.path.join(folder, "meta.json")),
        timeline=_read_json(os.path.join(folder, "timeline.json")),
    )


@dataclass(frozen=True)
class NavEntry:
    file: str
    title: str


def site_pages(inv: Inventory) -> list[tuple[str, list[NavEntry]]]:
    """The export's pages as the *Contents* menu lists them: ``(group title, entries)`` in reading order."""
    present = set(inv.names)
    groups: list[tuple[str, list[NavEntry]]] = []
    for key, title in pages.GROUPS:
        entries = [
            NavEntry(page.file, page.title)
            for card in pages.CARDS
            if card.group == key
            for page in card.pages
            if page.file in present
        ]
        if key == "comparison":
            entries += [
                NavEntry(copy, pages.page_title(copy))
                for card in pages.CARDS
                for page in card.pages
                if (copy := pages.compared_name(page.file)) in present
            ]
        if entries:
            groups.append((title, entries))
    methods = [NavEntry(name, title) for name, title in RECORD_PAGES.items()]
    groups.append(
        (
            DATA_AND_METHODS,
            [NavEntry(pages.LANDING_PAGE + "#data", "All files")] + [e for e in methods if e.file in present],
        )
    )
    return groups


# ── Navigation and page tools ────────────────────────────────────────────────


def _crumb_root(project_title: str) -> str:
    return project_title or "Overview"


def nav_html(inv: Inventory, current: str, project_title: str) -> str:
    """The breadcrumb and the *Contents* menu of *current*, as inserted between the sitenav markers."""
    title = pages.page_title(current) or RECORD_PAGES.get(current, "")
    if current == pages.LANDING_PAGE or not title:
        crumbs = f'<li aria-current="page">{_esc(_crumb_root(project_title))}</li>'
    else:
        crumbs = (
            f'<li><a href="{pages.LANDING_PAGE}">{_esc(_crumb_root(project_title))}</a></li>'
            f'<li aria-current="page">{_esc(title)}</li>'
        )
    groups = []
    for group_title, entries in site_pages(inv):
        links = []
        for entry in entries:
            here = entry.file == current
            attrs = ' aria-current="page"' if here else ""
            links.append(
                f'<a class="dropdown-item{" active" if here else ""}" href="{_esc(entry.file)}"{attrs}>{_esc(entry.title)}</a>'
            )
        groups.append(
            f'<div class="export-contents-group"><p class="export-contents-head">{_esc(group_title)}</p>{"".join(links)}</div>'
        )
    overview_attrs = ' aria-current="page"' if current == pages.LANDING_PAGE else ""
    return (
        f'<ol class="export-crumbs" aria-label="Breadcrumb">{crumbs}</ol>'
        '<div class="dropdown export-contents">'
        '<button type="button" class="btn btn-sm export-contents-toggle dropdown-toggle" data-bs-toggle="dropdown" '
        'aria-expanded="false"><i class="bi bi-list" aria-hidden="true"></i> Contents</button>'
        '<div class="dropdown-menu dropdown-menu-end export-contents-menu">'
        f'<a class="dropdown-item export-contents-overview" href="{pages.LANDING_PAGE}"{overview_attrs}>'
        '<i class="bi bi-house" aria-hidden="true"></i> Overview</a>'
        f'<div class="export-contents-grid">{"".join(groups)}</div>'
        "</div></div>"
    )


def page_downloads(inv: Inventory, page: str) -> list[tuple[str, str]]:
    """``(file, label)`` of the downloads of *page* (its card's files that exist), in catalogue order."""
    found = pages.lookup(page)
    if found is None:
        return [(name, label) for name, label in RECORD_DOWNLOADS.get(page, ()) if inv.has(name)]
    card, _entry, compared = found
    return pages.downloads_of(card, inv.names, compared=compared)


def _download_item(inv: Inventory, name: str, label: str) -> str:
    return (
        f'<li><a class="dropdown-item export-download" href="{_esc(name)}" download>'
        f'<span class="export-format">{_esc(format_of(name))}</span>'
        f'<span class="export-download-name">{_esc(label)}<span class="export-download-file">{_esc(name)}</span></span>'
        f'<span class="export-size">{_esc(human_size(inv.size(name)))}</span></a></li>'
    )


def downloads_menu(inv: Inventory, files: list[tuple[str, str]], label: str = "Download", *, chip: bool = False) -> str:
    """A menu of downloads. ``chip``: the compact form of a landing card, whose label is a file format."""
    if not files:
        return ""
    items = "".join(_download_item(inv, name, file_label) for name, file_label in files)
    if chip:
        button = (
            '<button type="button" class="btn btn-outline-secondary btn-sm dropdown-toggle" data-bs-toggle="dropdown" '
            f'aria-expanded="false" title="Download {_esc(label)}" aria-label="Download {_esc(label)} files">'
            f"{_esc(label)}</button>"
        )
    else:
        button = (
            '<button type="button" class="btn btn-outline-secondary btn-sm dropdown-toggle" data-bs-toggle="dropdown" '
            f'aria-expanded="false"><i class="bi bi-download" aria-hidden="true"></i> {_esc(label)}</button>'
        )
    return (
        f'<div class="dropdown d-inline-block">{button}'
        f'<ul class="dropdown-menu dropdown-menu-end export-downloads">{items}</ul></div>'
    )


def _method_url(inv: Inventory, card: pages.Card) -> str:
    """The card's method document as it stood in the version that made the export, whatever version re-runs
    the site pass later (``compare_analysis``)."""
    return pages.docs_url(getattr(settings, "REPOSITORY_URL", ""), inv.version, card.doc)


def tools_html(inv: Inventory, page: str) -> str:
    """The method link and the downloads of *page*, as inserted between the pagetools markers."""
    found = pages.lookup(page)
    parts = []
    if found is not None:
        url = _method_url(inv, found[0])
        if url:
            parts.append(
                f'<a href="{_esc(url)}" target="_blank" rel="noopener noreferrer" class="btn btn-outline-secondary btn-sm">'
                '<i class="bi bi-book" aria-hidden="true"></i> Method</a>'
            )
    parts.append(downloads_menu(inv, page_downloads(inv, page)))
    return "".join(parts)


def table_links_html(inv: Inventory, page: str) -> str:
    """Where a map's content can be read as tables: the tables the export holds (a compared map points at the
    compared copies), else the overview page, so the sentence never links to a page that is not there."""
    compared = pages.original_name(page) is not None
    links = []
    for name, text in MAP_TABLES:
        target = pages.compared_name(name) if compared else name
        if inv.has(target):
            links.append(f'<a href="{_esc(target)}">{_esc(text)}</a>')
    if not links:
        return f'from the <a href="{pages.LANDING_PAGE}">overview page</a>'
    listed = links[0] if len(links) == 1 else ", ".join(links[:-1]) + " and " + links[-1]
    return f"in {'this table' if len(links) == 1 else 'these tables'}: {listed}"


def _replace_between(content: str, markers: tuple[str, str], inner: str) -> str:
    start, end = markers
    pattern = re.compile(re.escape(start) + r".*?" + re.escape(end), re.S)
    return pattern.sub(lambda _m: start + inner + end, content, count=1)


def apply_navigation(inv: Inventory, project_title: str) -> None:
    """Fill the sitenav and pagetools markers of every page of the export."""
    for page in inv.html_pages():
        path = os.path.join(inv.root, page)
        with open(path, encoding="utf-8") as f:
            content = f.read()
        updated = _replace_between(content, SITENAV, nav_html(inv, page, project_title))
        if page != pages.LANDING_PAGE:
            updated = _replace_between(updated, PAGETOOLS, tools_html(inv, page))
        updated = _replace_between(updated, TABLELINKS, table_links_html(inv, page))
        if updated != content:
            with open(path, "w", encoding="utf-8") as f:
                f.write(updated)


# ── The landing page ─────────────────────────────────────────────────────────


def _date(value: str | None) -> str:
    return (value or "")[:10]


def _period_label(inv: Inventory) -> str:
    """The days the analysis covers: the requested bounds, an open side filled with the analysed messages'
    own first / last day (never a timeline period's calendar edge, which can lie beyond the data)."""
    start, end = publication.analysed_range(inv.summary)
    if start and end:
        return f"{start} – {end}"
    if start:
        return f"from {start}"
    if end:
        return f"up to {end}"
    return "all stored messages"


def _ties_counted(options: dict[str, Any]) -> str:
    kinds = ["forwards"]
    if options.get("include_mentions"):
        kinds.append("mentions")
    if options.get("near_copy_edges"):
        kinds.append("near-copies of text")
    if options.get("image_copy_edges"):
        kinds.append("image copies")
    text = ", ".join(kinds[:-1]) + (" and " if len(kinds) > 1 else "") + kinds[-1]
    return text[0].upper() + text[1:]


def study_facts(inv: Inventory) -> list[tuple[str, str]]:
    """The landing page's study header, as ``(label, value)`` rows."""
    options = inv.summary.get("options") or {}
    facts: list[tuple[str, str]] = []
    nodes = inv.summary.get("nodes", inv.meta.get("total_nodes"))
    edges = inv.summary.get("edges", inv.meta.get("total_edges"))
    if isinstance(nodes, int):
        facts.append(("Channels", f"{nodes:,}"))
    if isinstance(edges, int):
        facts.append(("Ties", f"{edges:,}"))
    facts.append(("Period", _period_label(inv)))
    facts.append(("A tie is", f"{_ties_counted(options)}, from the citing channel to the cited one"))
    if inv.meta.get("edge_weight_label"):
        facts.append(("Tie weight", str(inv.meta["edge_weight_label"]).capitalize()))
    periods = inv.timeline.get("periods") or []
    if periods:
        step = inv.timeline.get("step") or "year"
        window = inv.timeline.get("window_months")
        per = f"{len(periods)} periods by {step}" + (f", {window}-month sliding windows" if window else "")
        facts.append(("Timeline", per))
    facts.append(("Generated", f"{inv.created} with Pulpit {inv.version}".strip()))
    return facts


# Facts of the landing page's study header the comparison page leaves out: it compares the two whole periods.
_NOT_COMPARED_FACTS = ("Timeline",)


def compared_facts(inv: Inventory) -> list[tuple[str, str, str]]:
    """The comparison page's header: ``(label, this analysis, compared analysis)`` rows, the export names first,
    then the study header of each (:func:`study_facts`), a fact only one of them has left blank on the other."""
    this, other = dict(study_facts(inv)), dict(study_facts(compared_inventory(inv)))
    labels = list(dict.fromkeys([*this, *other]))
    rows = [("Export", str(inv.summary.get("name") or ""), str(compared_inventory(inv).summary.get("name") or ""))]
    rows += [(label, this.get(label, ""), other.get(label, "")) for label in labels if label not in _NOT_COMPARED_FACTS]
    return rows


SOFTWARE_TITLE = "Pulpit"


def _cff_authors() -> tuple[list[str], str]:
    """The software's authors (``Family, G.``) and its title, from the repository's ``CITATION.cff``.

    Only names and the title are read: the file's contact details never reach an export.
    """
    try:
        with open(os.path.join(str(settings.BASE_DIR), "CITATION.cff"), encoding="utf-8") as f:
            lines = f.read().splitlines()
    except OSError:
        return [], SOFTWARE_TITLE
    authors: list[list[str]] = []
    title = SOFTWARE_TITLE
    in_authors = False
    for line in lines:
        if not line.startswith((" ", "-")):
            in_authors = line.startswith("authors:")
            if line.startswith("title:"):
                title = line.partition(":")[2].strip().strip('"') or SOFTWARE_TITLE
            continue
        if not in_authors:
            continue
        if line.lstrip().startswith("- "):
            authors.append(["", ""])
            line = line.replace("- ", "", 1)
        key, _, value = line.strip().partition(":")
        if authors and key in ("family-names", "given-names"):
            authors[-1][0 if key == "family-names" else 1] = value.strip().strip('"')
    names = []
    for family, given in authors:
        if family:
            initials = " ".join(f"{part[0]}." for part in given.split())
            names.append(f"{family}, {initials}" if initials else family)
    return names, title


def project_author(inv: Inventory) -> str:
    """The study's author as the export recorded it (``summary.json``), never the live project dossier's."""
    author = inv.summary.get("project_author")
    return author.strip() if isinstance(author, str) else ""


def project_description(inv: Inventory) -> str:
    """The study's description as the export recorded it (``summary.json``)."""
    text = inv.summary.get("project_description")
    return text.strip() if isinstance(text, str) else ""


# Tags that end a block: replaced by a space when a text loses its markup, so words never run together.
_BLOCK_TAG = re.compile(r"</?(?:p|li|ul|ol|h[1-6]|div|table|thead|tbody|tr|td|th|br)\b[^>]*>", re.I)


def markdown_to_text(text: str) -> str:
    """The project's own text without its Markdown, on one line: what a meta description, a link preview or a
    spreadsheet cell shows ("# Aims", "**club**", "[the report](…)" read "Aims", "club", "the report")."""
    rendered = _BLOCK_TAG.sub(" ", markdown_to_html(text, heading_shift=2))
    return " ".join(html.unescape(re.sub(r"<[^>]+>", "", rendered)).split())


def _plain_summary(text: str, limit: int = 300) -> str:
    """*text* on one line and at most *limit* characters, cut at a word: a page's meta description."""
    flat = " ".join(text.split())
    if len(flat) <= limit:
        return flat
    return flat[:limit].rsplit(" ", 1)[0].rstrip(",;:") + "…"


def citations(inv: Inventory, project_title: str, public_url: str) -> dict[str, str]:
    """Suggested citations of the analysis and of the software that produced it. With an author the analysis
    reads as references usually do: *Author (year). Title. …*"""
    created, version = inv.created, inv.version
    nodes = inv.summary.get("nodes")
    subject = f"Network analysis of {nodes:,} Telegram channels" if isinstance(nodes, int) else "Network analysis"
    analysis = f"{project_title or 'Untitled analysis'}. {subject}, {_period_label(inv)}. Generated {created} with Pulpit {version}."
    if project_author(inv):
        # The author as entered: "Rossi, M." keeps the stop of its initial, as references print it.
        analysis = f"{project_author(inv)} ({created[:4]}). {analysis}"
    if public_url:
        analysis += f" {public_url}"
    authors, title = _cff_authors()
    repository = getattr(settings, "REPOSITORY_URL", "")
    who = " & ".join(authors) if authors else "Pulpit contributors"
    # The year and the version are those of the build that made the export, which is what a reader must cite
    # to find the same methods (the citation file's own date is that of the last tagged release).
    software = f"{who} ({created[:4]}). {title} (Version {version}) [Computer software]. {repository}".strip()
    return {"analysis": analysis, "software": software}


def _card_context(inv: Inventory, card: pages.Card) -> dict[str, Any] | None:
    present = [page for page in card.pages if inv.has(page.file)]
    downloads = pages.downloads_of(card, inv.names)
    if not present and not downloads:
        return None
    by_format: dict[str, list[tuple[str, str]]] = {}
    for name, label in downloads:
        by_format.setdefault(format_of(name), []).append((name, label))
    formats = []
    for fmt, files in by_format.items():
        if len(files) == 1:
            formats.append({"label": fmt, "href": files[0][0], "menu": ""})
        else:
            formats.append({"label": fmt, "href": "", "menu": downloads_menu(inv, files, label=fmt, chip=True)})
    return {
        "key": card.key,
        "title": card.title,
        "icon": card.icon,
        "summary": card.summary,
        "pages": [
            {
                "href": page.file,
                "label": "Open" if len(present) == 1 else ("Open 3D" if "(3D)" in page.title else "Open 2D"),
            }
            for page in present
        ],
        "formats": formats,
        "doc_url": _method_url(inv, card),
    }


def _compared_card(inv: Inventory) -> dict[str, Any] | None:
    entries = [
        {"href": pages.compared_name(page.file), "label": page.title}
        for card in pages.CARDS
        for page in card.pages
        if inv.has(pages.compared_name(page.file))
    ]
    if inv.has(COMPARED_METHODS_PAGE):
        entries.append({"href": COMPARED_METHODS_PAGE, "label": RECORD_PAGES[METHODS_PAGE]})
    downloads = [
        (pages.compared_name(d.pattern), f"{d.label} (compared analysis)")
        for card in pages.CARDS
        for d in card.downloads
        if inv.has(pages.compared_name(d.pattern))
    ]
    if not entries and not downloads:
        return None
    return {
        "key": "compared",
        "title": "The compared analysis",
        "icon": "layers",
        "summary": "The other analysis' own pages and tables, copied in so the two can be read side by side.",
        "links": entries,
        "formats": [{"label": "Download", "href": "", "menu": downloads_menu(inv, downloads)}] if downloads else [],
        "pages": [],
        "doc_url": "",
    }


# Above this many periods the landing page's period table starts folded: a monthly timeline over several
# years would otherwise push the file list far down the page.
PERIODS_OPEN_MAX = 12


def _count(value: Any) -> str:
    return f"{value:,}" if isinstance(value, int) and not isinstance(value, bool) else "—"


def _periods(inv: Inventory) -> dict[str, Any] | None:
    """The timeline as the landing page lists it; ``None`` without a timeline.

    ``key`` is what the *Period* column of the spreadsheets and CSVs holds and what names the period's
    ``data_<key>/`` folder: for sliding windows it is the step the window ends with, so it is listed beside
    the window's label and dates.
    """
    periods = inv.timeline.get("periods") or []
    if not periods:
        return None
    rows = [
        {
            "key": str(period.get("key") or ""),
            "label": period.get("label") or period.get("key"),
            "start": _date(period.get("start")),
            "end": _date(period.get("end")),
            "nodes": _count(period.get("nodes")),
            "edges": _count(period.get("edges")),
        }
        for period in periods
    ]
    step = inv.timeline.get("step") or "year"
    window = inv.timeline.get("window_months")
    return {
        "rows": rows,
        "summary": f"{len(rows)} periods by {step}" + (f", {window}-month sliding windows" if window else ""),
        "show_key": any(row["key"] != row["label"] for row in rows),
        "open": len(rows) <= PERIODS_OPEN_MAX,
        "overlapping": bool(inv.timeline.get("overlapping")),
    }


def _file_rows(inv: Inventory) -> list[dict[str, Any]]:
    """The *Data and methods* table: every downloadable file of the export, grouped by kind."""
    kinds = data_dictionary.file_groups(inv.root, inv.names)
    rows = []
    for kind, files in kinds:
        rows.append({"group": kind})
        for name in files:
            # A row is a file, a folder, or a family of them listed once ("data_<period>/"): a file is
            # downloaded, anything else opens its entry in the data dictionary.
            row = data_dictionary.listed_file(inv.root, name)
            rows.append(
                {
                    "name": name,
                    "href": row["download"] or f"{DATA_PAGE}#{row['anchor']}",
                    "download": bool(row["download"]),
                    "format": "Folder" if row["folder"] else format_of(name),
                    "size": human_size(row["size"]),
                    "description": row["description"],
                    "dictionary": f"{DATA_PAGE}#{row['anchor']}" if row["columns"] else "",
                }
            )
    return rows


def selection_criteria_html(inv: Inventory) -> str:
    """The channel selection criteria the export recorded (``summary.json``), as HTML; ``""`` without any.

    They are read from the export, never from the project dossier, which may have changed since the run.
    """
    text = inv.summary.get("selection_criteria")
    return (
        markdown_to_html(text, heading_shift=2, id_prefix="criteria-") if isinstance(text, str) and text.strip() else ""
    )


def write_index(inv: Inventory, *, project_title: str, seo: bool, public_url: str) -> None:
    from network import tables  # imported here: tables imports pages, and site is imported by the commands only

    groups = []
    for key, title in pages.GROUPS:
        cards = [ctx for card in pages.CARDS if card.group == key and (ctx := _card_context(inv, card))]
        if key == "comparison" and (compared := _compared_card(inv)):
            cards.append(compared)
        if cards:
            groups.append({"key": key, "title": title, "cards": cards})
    description = project_description(inv)
    context = {
        **tables.page_context(
            pages.LANDING_PAGE,
            project_title,
            title="Overview",
            description=_plain_summary(markdown_to_text(description)) if description else "",
            generated=inv.created,
            app_version=inv.version,
        ),
        "title": project_title or "Network analysis",
        "author": project_author(inv),
        # "project-": a prefix the page frame never uses ("about-modal" is its About box's).
        "lede": markdown_to_html(description, heading_shift=2, id_prefix="project-") if description else "",
        "scope_file": SCOPE_FILE if inv.has(SCOPE_FILE) else "",
        "robots_meta": publication.robots_content(seo),
        "groups": groups,
        "timeline": _periods(inv),
        "facts": study_facts(inv),
        "criteria": selection_criteria_html(inv),
        "files": _file_rows(inv),
        "has_methods": inv.has(METHODS_PAGE),
        "has_data_page": inv.has(DATA_PAGE),
        "citations": citations(inv, project_title, public_url),
    }
    with open(os.path.join(inv.root, pages.LANDING_PAGE), "w", encoding="utf-8") as f:
        f.write(render_to_string("network/index.html", context))


# ── methods.html: PARAMETERS.md as a page ────────────────────────────────────

# Bold and italics need text right inside their stars: "2 * 3 = 6 and 4 * 5" is arithmetic, not emphasis.
_BOLD = re.compile(r"\*\*([^\s*](?:[^*]*[^\s*])?)\*\*")
_EM = re.compile(r"(?<![*\w])\*([^\s*](?:[^*\n]*[^\s*])?)\*(?![*\w])")
# The inline tokens, found in ONE pass over the raw text, before anything is escaped: a code span, a Markdown
# link (its address may hold balanced brackets, as Wikipedia's do), an address written <https://…>, a bare web
# address (the criteria cite their sources so). Each becomes a placeholder, so no later step ever reads markup
# an earlier one built — a link's address is never scanned for another address, nor its label.
_TOKEN = re.compile(
    r"`(?P<code>[^`]+)`"
    r"|\[(?P<label>[^\]]+)\]\((?P<href>(?:[^()\s]|\([^()\s]*\))+)\)"
    r"|<(?P<auto>https?://[^\s<>]+)>"
    r"|(?<![\w/@])(?P<bare>https?://[^\s<>\"'`\[\]“”‘’«»‹›]+)",
    re.I,
)
# Punctuation that closes a sentence rather than an address ("see https://example.org."), full-width CJK
# punctuation included; closing quotes and guillemets are never part of a bare address at all.
_URL_TRAILING = ".,;:!?*_…。、，．；：！？）】」』"
_SAFE_HREF = re.compile(r"^(https?://|mailto:|#|[\w./-]+$)", re.I)


def _emphasis(text: str) -> str:
    """Escaped *text* with bold and italics."""
    return _EM.sub(r"<em>\1</em>", _BOLD.sub(r"<strong>\1</strong>", html.escape(text, quote=False)))


def _label(text: str) -> str:
    """A link's label: code spans, bold and italics, but never another link."""
    parts = re.split(r"`([^`]+)`", text)  # odd positions hold the code spans
    return "".join(
        f"<code>{html.escape(part)}</code>" if index % 2 else _emphasis(part) for index, part in enumerate(parts)
    )


def _split_address(url: str) -> tuple[str, str]:
    """A bare address and the text after it: trailing punctuation and an unbalanced ``)`` (the address written
    in brackets) are left out of it."""
    tail = ""
    while url:
        last = url[-1]
        if last in _URL_TRAILING or (last == ")" and url.count("(") < url.count(")")):
            url, tail = url[:-1], last + tail
        else:
            break
    return url, tail


def _anchor(href: str, label_html: str) -> str:
    return f'<a href="{html.escape(href, quote=True)}">{label_html}</a>'


def _inline(text: str) -> str:
    """Escaped *text* with the inline Markdown the records and the project's texts use: code, bold, italics,
    links, and bare web addresses as links. Links go only to web, mail, anchor and relative addresses (label
    names and the project's own texts reach these pages, so nothing here may become a ``javascript:`` link)."""
    text = text.replace("\x00", "")  # the placeholders' own marker can never come from the text
    kept: list[str] = []

    def keep(markup: str) -> str:
        kept.append(markup)
        return f"\x00{len(kept) - 1}\x00"

    def token(match: re.Match) -> str:
        if match.group("code") is not None:
            return keep(f"<code>{html.escape(match.group('code'))}</code>")
        if match.group("label") is not None:
            href = match.group("href")
            if not _SAFE_HREF.match(href):
                return keep(html.escape(match.group(0), quote=False))  # shown as written, never a link
            return keep(_anchor(href, _label(match.group("label"))))
        if match.group("auto") is not None:
            url = match.group("auto")
            return keep(_anchor(url, html.escape(url, quote=False)))
        url, tail = _split_address(match.group("bare"))
        return keep(_anchor(url, html.escape(url, quote=False))) + tail

    text = _TOKEN.sub(token, text)
    text = _emphasis(text)
    return re.sub(r"\x00(\d+)\x00", lambda m: kept[int(m.group(1))], text)


def _split_row(line: str) -> list[str]:
    cells = re.split(r"(?<!\\)\|", line.strip().strip("|"))
    return [cell.strip().replace("\\|", "|") for cell in cells]


# A list item: its indentation, its marker (a bullet "-", "*" or "+", or a number with "." or ")"), its text.
_LIST_ITEM = re.compile(r"^(?P<indent>[ \t]*)(?P<marker>[-*+]|\d{1,9}[.)])[ \t]+(?P<text>\S.*)$")
# A horizontal rule: three or more "-", "*" or "_", spaces allowed between them ("---", "* * *").
_RULE = re.compile(r"^ {0,3}([-*_])(?:[ \t]*\1){2,}[ \t]*$")
# Lines that end a list even without a blank line before them: a heading, a table row.
_BLOCK_START = re.compile(r"^(#{1,6}\s|\|)")


def _indent(line: str) -> int:
    """How far *line* is indented, a tab counting as four spaces."""
    return len(line[: len(line) - len(line.lstrip(" \t"))].expandtabs(4))


def _ordered(item: re.Match) -> bool:
    return item.group("marker")[0].isdigit()


def _list(lines: list[str], i: int, floor: int = -1) -> tuple[str, int]:
    """The list starting at ``lines[i]`` as HTML, and the index of the line after it.

    A numbered list keeps its first number, and blank lines between items keep one list. Each item is a sequence
    of blocks in the order written: its text, the lists inside it (a more indented marker), a further paragraph
    after a blank line. An indented line, or an unindented one that is no marker (a wrapped line), continues the
    item's current paragraph. A heading, a table row or a horizontal rule ends the list. *floor* is the enclosing
    list's indentation: an item indented more than it but no more than this list's first item is one of this list's
    (siblings need not line up), one indented no more than it belongs to the enclosing list.
    """
    first = _LIST_ITEM.match(lines[i])
    if first is None:  # only ever called on an item's line
        return "", i + 1
    base = _indent(lines[i])
    ordered = _ordered(first)
    start = int(first.group("marker")[:-1]) if ordered else 1
    # Each item: its blocks, ("text", [lines]) or ("list", html), in the order written.
    items: list[list[tuple[str, Any]]] = []
    new_paragraph = False  # a blank line came: the next text opens a new paragraph of the item
    while i < len(lines):
        line = lines[i]
        item = _LIST_ITEM.match(line)
        width = _indent(line)
        if _RULE.match(line):
            break
        if item and floor < width <= base and _ordered(item) == ordered:
            items.append([("text", [item.group("text").strip()])])
            new_paragraph = False
            i += 1
            continue
        if item and width > base and items:
            nested, i = _list(lines, i, floor=base)
            items[-1].append(("list", nested))
            new_paragraph = True  # text after a nested list is a paragraph of its own, after it
            continue
        if item:  # an item of an enclosing list, or a list of the other kind
            break
        if not line.strip():
            j = i + 1
            while j < len(lines) and not lines[j].strip():
                j += 1
            following = _LIST_ITEM.match(lines[j]) if j < len(lines) else None
            if (
                j < len(lines)
                and items
                and (
                    (following and floor < _indent(lines[j]) <= base and _ordered(following) == ordered)
                    or _indent(lines[j]) > base
                )
            ):
                i = j  # a blank line inside the list: between two items, or before a part of the last one
                new_paragraph = True
                continue
            break
        if width <= base and _BLOCK_START.match(line.strip()):
            break
        blocks = items[-1]
        if blocks[-1][0] == "text" and not new_paragraph:
            blocks[-1][1].append(line.strip())
        else:
            blocks.append(("text", [line.strip()]))
        new_paragraph = False
        i += 1
    tag = "ol" if ordered else "ul"
    attributes = f' start="{start}"' if ordered and start != 1 else ""
    return f"<{tag}{attributes}>{''.join(_list_item(blocks) for blocks in items)}</{tag}>", i


def _list_item(blocks: list[tuple[str, Any]]) -> str:
    """One ``<li>``: a lone paragraph as bare text (a tight item), several as paragraphs, lists where written."""
    paragraphs = sum(1 for kind, _ in blocks if kind == "text")
    parts = []
    for kind, value in blocks:
        if kind == "list":
            parts.append(value)
        elif paragraphs > 1:
            parts.append(f"<p>{_inline(' '.join(value))}</p>")
        else:
            parts.append(_inline(" ".join(value)))
    return f"<li>{''.join(parts)}</li>"


def markdown_to_html(text: str, *, heading_shift: int = 0, id_prefix: str = "") -> str:
    """The Markdown subset of ``PARAMETERS.md`` and of the project's own texts as HTML: headings, paragraphs,
    bullet and numbered lists (:func:`_list`) and pipe tables.

    A record (``heading_shift`` 0) gives its "#" title to the page and keeps "##" as the page's h2. Text written
    in the project dossier sits inside a page's own sections, so its headings are shifted down (``heading_shift``
    2: "#" → h3) and their ids carry ``id_prefix``: no heading of the analyst's can drop out of the page, outrank
    its sections or reuse one of the page's ids.
    """
    out: list[str] = []
    lines = text.replace("\x00", "").splitlines()
    i = 0
    paragraph: list[str] = []
    used_ids: set[str] = set()
    section = ""  # slug of the current "##" section: sub-headings repeat across sections ("Measures", "Layout")

    def flush() -> None:
        if paragraph:
            out.append(f"<p>{_inline(' '.join(paragraph))}</p>")
            paragraph.clear()

    while i < len(lines):
        line = lines[i]
        stripped = line.strip()
        heading = re.match(r"^(#{1,6})\s+(.*)$", stripped)
        if not stripped:
            flush()
        elif heading:
            flush()
            # The record's own title is the page title: its "#" is dropped, "##" becomes the page's h2.
            level = len(heading.group(1))
            if level > 1 or heading_shift:
                slug = re.sub(r"[^a-z0-9]+", "-", heading.group(2).lower()).strip("-") or "section"
                if heading_shift:
                    slug = id_prefix + slug
                elif level == 2:
                    section = slug
                elif section:
                    slug = f"{section}-{slug}"
                base, n = slug, 2
                while slug in used_ids:
                    slug, n = f"{base}-{n}", n + 1
                used_ids.add(slug)
                level = min(6, level + heading_shift)
                out.append(f'<h{level} id="{slug}">{_inline(heading.group(2))}</h{level}>')
        elif stripped.startswith("|") and i + 1 < len(lines) and re.match(r"^\|?\s*:?-{3,}", lines[i + 1].strip()):
            flush()
            header = _split_row(stripped)
            i += 2
            body = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                body.append(_split_row(lines[i]))
                i += 1
            head_html = "".join(f"<th>{_inline(cell)}</th>" for cell in header)
            rows_html = "".join("<tr>" + "".join(f"<td>{_inline(c)}</td>" for c in row) + "</tr>" for row in body)
            out.append(
                '<div class="table-responsive"><table class="table table-sm export-record-table">'
                f"<thead><tr>{head_html}</tr></thead><tbody>{rows_html}</tbody></table></div>"
            )
            continue
        elif _RULE.match(line):
            flush()
            out.append("<hr>")
        elif (
            (item := _LIST_ITEM.match(line))
            and _indent(line) <= 3
            and not (
                # As in CommonMark, a numbered line interrupts a paragraph only when it is "1." ("The threshold is
                # / 100. channels are kept." stays one paragraph).
                paragraph and _ordered(item) and int(item.group("marker")[:-1]) != 1
            )
        ):
            flush()
            html_list, i = _list(lines, i)
            out.append(html_list)
            continue
        else:
            paragraph.append(stripped)
        i += 1
    flush()
    return "\n".join(out)


def write_methods_page(inv: Inventory, *, project_title: str, seo: bool) -> bool:
    """Write ``methods.html`` from ``PARAMETERS.md``; ``False`` when the export has no parameters record."""
    return _write_record_page(
        inv,
        METHODS_PAGE,
        PARAMETERS_FILENAME,
        inv,
        project_title=project_title,
        seo=seo,
        description="Every parameter behind the numbers of this analysis: the run options, the fixed parameters "
        "and the software versions.",
        question="Which options, fixed parameters and software produced these numbers?",
    )


def write_compared_methods_page(inv: Inventory, *, project_title: str, seo: bool) -> bool:
    """Write ``methods_2.html`` from the compared analysis' ``PARAMETERS_2.md``, dated and versioned as that
    analysis; without the record, remove a page an earlier comparison left. ``False`` when there is none."""
    if not _write_record_page(
        inv,
        COMPARED_METHODS_PAGE,
        COMPARED_PARAMETERS,
        compared_inventory(inv),
        project_title=project_title,
        seo=seo,
        description="Every parameter behind the numbers of the compared analysis: the run options, the fixed "
        "parameters and the software versions.",
        question="Which options, fixed parameters and software produced the compared analysis' numbers?",
    ):
        if inv.has(COMPARED_METHODS_PAGE):
            os.remove(os.path.join(inv.root, COMPARED_METHODS_PAGE))
        return False
    return True


def _write_record_page(
    inv: Inventory,
    page: str,
    source: str,
    scope: Inventory,
    *,
    project_title: str,
    seo: bool,
    description: str,
    question: str,
) -> bool:
    """Write the record page *page* from the Markdown file *source*, with the date and version of the analysis
    *scope* describes; ``False`` when *source* is missing."""
    from network import tables

    path = os.path.join(inv.root, source)
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read()
    except OSError:
        return False
    context = {
        **tables.page_context(
            page,
            project_title,
            title=RECORD_PAGES[page],
            description=description,
            generated=scope.created,
            app_version=scope.version,
        ),
        "robots_meta": publication.robots_content(seo),
        "body": markdown_to_html(text),
        "source": source,
    }
    context["page"]["question"] = question
    with open(os.path.join(inv.root, page), "w", encoding="utf-8") as f:
        f.write(render_to_string("network/methods.html", context))
    return True


# ── Workbooks ────────────────────────────────────────────────────────────────


def finish_workbooks(inv: Inventory, project_title: str) -> None:
    """Format every workbook of the export and give it its About sheet (``network.workbooks``)."""
    compared = compared_inventory(inv)
    for name in inv.names:
        if not name.endswith(".xlsx"):
            continue
        found = None
        is_compared = pages.original_name(name) is not None
        original = pages.original_name(name) or name
        for card in pages.CARDS:
            if any(d.pattern == original for d in card.downloads):
                found = card
                break
        title = found.title if found else os.path.splitext(name)[0].replace("_", " ").capitalize()
        if is_compared:
            title += " (compared analysis)"
        # A compared workbook describes the analysis it came from, not the export it was copied into.
        scope = compared if is_compared else inv
        about = {
            "title": " — ".join(part for part in (project_title, title) if part),
            "author": project_author(scope),
            "project_description": markdown_to_text(project_description(scope)),
            "description": data_dictionary.describe_file(name),
            "facts": study_facts(scope),
            "method_url": _method_url(scope, found) if found else "",
            "dictionary_url": f"{DATA_PAGE}#{data_dictionary.anchor(name)}",
        }
        try:
            workbooks.finish(os.path.join(inv.root, name), name, about)
        except Exception as exc:  # a workbook that cannot be reopened keeps its plain layout
            logger.warning("Could not finish workbook %s: %s", name, exc)


# ── Everything, in order ─────────────────────────────────────────────────────


def finalise(root: str, *, project_title: str = "", seo: bool = False, public_url: str = "") -> list[str]:
    """Assemble the export at *root* as a site, then apply the publication policy.

    Returns the server files the publication pass wrote (``robots.txt``, …).
    """
    if not os.path.isdir(root):
        return []
    write_methods_page(inventory(root), project_title=project_title, seo=seo)
    write_compared_methods_page(inventory(root), project_title=project_title, seo=seo)
    finish_workbooks(inventory(root), project_title)
    ai_guide.write(root, project_title=project_title, seo=seo)
    data_dictionary.write(root, project_title=project_title, seo=seo)
    write_index(inventory(root), project_title=project_title, seo=seo, public_url=public_url)
    apply_navigation(inventory(root), project_title)
    return publication.publish(root, seo=seo, public_url=public_url, site_name=project_title)
