import datetime
import html as _html
import json
import logging
import os
import re
import shutil
from collections import Counter
from collections.abc import Iterable
from math import sqrt
from typing import TYPE_CHECKING, Any

from django.conf import settings
from django.db.models import Q, QuerySet
from django.utils import timezone

from network.community import (
    ASSIGNMENT_STABILITY_BASE_KEY,
    CUSTOM_LABEL_SUFFIX,
    SBM_CONFIDENCE_BASE_KEY,
    assignment_stability_display_label,
    assignment_stability_key,
    canonical_strategy_key,
    labelgroup_id,
    sbm_confidence_display_label,
    sbm_confidence_key,
    strategy_display_label,
)
from network.data_dictionary import column_key
from network.measures._registry import role_companions
from network.pages import SCOPE_FILE, page_description, page_title
from network.publication import set_robots_meta
from network.utils import GraphData, csv_writer, inline_json
from webapp.models import Channel
from webapp.utils.colors import parse_color, rgb_avg

import networkx as nx
from networkx.readwrite.gexf import GEXFWriter

if TYPE_CHECKING:
    from network.activity_layer import ActivityExport
    from network.audience_layer import AudienceExport
    from network.coordination import CoordinationResult

logger = logging.getLogger(__name__)

_ISOLATED_GRID_DIVISIONS: int = 200


def build_graph_data(
    graph: nx.DiGraph,
    positions: dict[str, tuple[float, float]],
) -> GraphData:
    """Serialize graph nodes and edges into the output dict."""
    graph_data: GraphData = {"nodes": [], "edges": []}

    for node_id, node_data in graph.nodes(data=True):
        pos = positions.get(node_data["data"]["pk"])
        node_info: dict[str, Any] = {
            "id": node_id,
            "x": float(pos[0]) if pos is not None else 0.0,
            "y": float(pos[1]) if pos is not None else 0.0,
        }
        for key in (
            "label",
            "organization",
            "communities",
            "color",
            "pic",
            "url",
            "activity_period",
            "fans",
            "in_deg",
            "is_lost",
            "is_private",
            "messages_count",
            "out_deg",
        ):
            node_info[key] = node_data["data"][key]
        # 0 in target, k for an environment channel, 1 for a dead leaf (build_graph); absent on a graph
        # assembled without it.
        if "environment_depth" in node_data["data"]:
            node_info["environment_depth"] = node_data["data"]["environment_depth"]
        # Companions of the community columns — written onto the node data by community detection (which
        # runs before this serialisation): the assignment stability of every best-of-N strategy, one key per
        # partition, and the SBM(refine=MCMC) assignment confidence, one per refined SBM instance.
        for key, value in node_data["data"].items():
            if key.startswith(_COMPANION_BASE_KEYS):
                node_info[key] = value
        graph_data["nodes"].append(node_info)

    for index, (source, target, edge_data) in enumerate(graph.edges(data=True)):
        graph_data["edges"].append(
            {
                "source": source,
                "target": target,
                "weight": edge_data.get("weight", 0),
                "color": edge_data.get("color", ""),
                "id": index,
            }
        )

    return graph_data


def find_main_component(graph: nx.DiGraph) -> set[str]:
    return max(nx.weakly_connected_components(graph), key=len, default=set())


def reposition_isolated_nodes(graph_data: GraphData, main_component: set[str]) -> None:
    """Move isolated nodes (outside the main component) into a grid near the main cluster."""
    main_nodes = [node for node in graph_data["nodes"] if node["id"] in main_component]
    isolated_nodes = [index for index, node in enumerate(graph_data["nodes"]) if node["id"] not in main_component]
    if not main_nodes:
        return
    max_x = max(node["x"] for node in main_nodes)
    min_x = min(node["x"] for node in main_nodes)
    max_y = max(node["y"] for node in main_nodes)
    d = abs(max_x - min_x) / _ISOLATED_GRID_DIVISIONS if max_x != min_x else 1.0
    col = int(sqrt(len(isolated_nodes))) + 1
    for i in range(col):
        for j in range(col):
            idx = i * col + j
            if len(isolated_nodes) > idx:
                graph_data["nodes"][isolated_nodes[idx]]["x"] = max_x - i * d
                graph_data["nodes"][isolated_nodes[idx]]["y"] = max_y - j * d


# The assets every export page shares, copied from webapp_engine/map/. The map pages themselves are copied
# only when their map is written (copy_map_page), so an export holds no page it has no data for.
SHARED_ASSETS: tuple[str, ...] = ("css", "js", "favicon.ico", "pulpit_logo.svg")

# The libraries and fonts the pages load, so that an export asks no other host for anything: the folder
# vendor.py writes (the web app serves the same files as /static/vendor/), copied as <export>/vendor/ with
# each library's licence. What only the web app uses is left out.
VENDOR_FOLDER = "vendor"
VENDOR_NOT_IN_EXPORT: tuple[str, ...] = ("lottie-web",)


def _map_src() -> str:
    return str(settings.BASE_DIR / "webapp_engine" / "map")


def _vendor_src() -> str:
    return str(settings.BASE_DIR / "webapp_engine" / "static" / VENDOR_FOLDER)


def ensure_graph_root(root_target: str) -> None:
    """Empty (or create) the export folder and copy the shared assets (:data:`SHARED_ASSETS`) into it."""
    if os.path.isdir(root_target):
        for entry in os.scandir(root_target):
            if entry.is_dir(follow_symlinks=False):
                shutil.rmtree(entry.path)
            else:
                os.remove(entry.path)
    else:
        os.makedirs(root_target)
    copy_shared_assets(root_target)


def copy_shared_assets(root_target: str) -> None:
    """Copy (or refresh) :data:`SHARED_ASSETS` and the libraries into the export folder, leaving its other
    files alone. The ``vendor/`` folder is replaced whole: its modules name one another by content hash, and
    an export refreshed by a later version must not keep the modules of the earlier one. It is copied beside
    its place and swapped in, and a copy that fails part-way is an error: without its libraries no page of the
    export works, and an export being refreshed keeps the folder it had."""
    for name in SHARED_ASSETS:
        src = os.path.join(_map_src(), name)
        dst = os.path.join(root_target, name)
        try:
            if os.path.isdir(src):
                shutil.copytree(src, dst, dirs_exist_ok=True)
            else:
                shutil.copy2(src, dst)
        except OSError as e:
            logger.warning("Could not copy %s to %s: %s", name, root_target, e)
    vendor = os.path.join(root_target, VENDOR_FOLDER)
    incoming = vendor + ".incoming"
    if not os.path.isdir(_vendor_src()):
        # As for a shared asset that is not there: said, and what the export holds is left as it is.
        logger.warning("Could not copy the libraries to %s: %s is missing", root_target, _vendor_src())
        return
    try:
        if os.path.isdir(incoming):
            shutil.rmtree(incoming)
        shutil.copytree(_vendor_src(), incoming, ignore=shutil.ignore_patterns(*VENDOR_NOT_IN_EXPORT))
        if os.path.isdir(vendor):
            shutil.rmtree(vendor)
        os.replace(incoming, vendor)
    except OSError:
        shutil.rmtree(incoming, ignore_errors=True)
        logger.error("Could not copy the libraries (%s) to %s", VENDOR_FOLDER, root_target)
        raise


def copy_map_page(root_target: str, name: str) -> None:
    """Copy the map page template *name* (``graph.html`` / ``graph3d.html``) into the export folder."""
    try:
        shutil.copy2(os.path.join(_map_src(), name), os.path.join(root_target, name))
    except OSError as e:
        logger.warning("Could not copy map page %s to %s: %s", name, root_target, e)


def _patch_html_file(
    path: str,
    seo: bool,
    project_title: str,
    vertical_layout: bool = False,
    extra_layouts: "list[str] | None" = None,
    extra_layouts_3d: "list[str] | None" = None,
    node_count: int = 0,
    edge_count: int = 0,
    strategy_labels: "dict[str, str] | None" = None,
    data_dir: "str | None" = None,
    page_name: str = "",
    about_title: "str | None" = None,
    app_version: "str | None" = None,
) -> None:
    """Patch the robots meta tag, title, and layout flags in a static HTML file in-place.

    The ``<title>`` reads ``"<project_title> | <page_name>"`` (either alone when the other is empty), so
    no two pages of an export share one; the About dialog shows *about_title*, by default *project_title*.
    *app_version* is the version the page states, by default the running one (``compare_analysis`` writes a
    compared map with the version that analysis was made with).
    """
    if not os.path.exists(path):
        return
    with open(path) as f:
        content = f.read()
    # The provisional policy tag: publication.publish() sets every page's head once the export is complete.
    content = set_robots_meta(content, seo)
    page_title = " | ".join(part for part in (project_title, page_name) if part)
    if page_title:
        escaped_title = _html.escape(page_title)
        # Function replacements, never a replacement *string*: re.sub would read backslash escapes in the
        # user-supplied title ("\B" raises, "\1" is a group reference, "\n" silently becomes a newline).
        content = re.sub(r"<title>[^<]*</title>", lambda _m: f"<title>{escaped_title}</title>", content)
    about_title = project_title if about_title is None else about_title
    if about_title:
        escaped = _html.escape(about_title)
        content = re.sub(
            r'(<h2 class="modal-title h4" id="about_modalLabel">)[^<]*(</h2>)',
            lambda m: f"{m.group(1)}{escaped}{m.group(2)}",
            content,
        )
    if page_name:
        # The map's own heading (read by screen readers and search engines; the canvas shows no title).
        escaped_name = _html.escape(page_name)
        content = re.sub(
            r'(<h1 id="map-title">)[^<]*(</h1>)', lambda m: f"{m.group(1)}{escaped_name}{m.group(2)}", content
        )
    repo_url = getattr(settings, "REPOSITORY_URL", "")
    if app_version is None:
        app_version = getattr(settings, "APP_VERSION", "")
    if repo_url:
        content = content.replace("https://github.com/giovabal/pulpit", repo_url)
    # Accessibility: replace placeholders in the screen-reader-only network summary.
    content = content.replace("__NODE_COUNT__", f"{node_count:,}")
    content = content.replace("__EDGE_COUNT__", f"{edge_count:,}")
    vl_value = "true" if vertical_layout else "false"
    # Every value goes through inline_json: a name holding "</script>" can't break out of this inline
    # script (a compared map's values are read from an export that may come from someone else).
    layouts_json = inline_json(extra_layouts or [])
    layouts_3d_json = inline_json(extra_layouts_3d or [])
    version_js = inline_json(app_version)
    # Display names for the manual LABELGROUP<id> partitions, keyed by their lowercase community key
    # (labelgroup<id>). The static viewer (js/labels.js) folds these into STRATEGY_LABELS so the
    # colour-by selector and legend show the group's real name instead of a title-cased key.
    strategy_labels_json = inline_json(strategy_labels or {})
    # A non-default data_dir turns the page into a viewer for a sibling data
    # directory (e.g. data_coordination/) — same JS, different payload.
    data_dir_js = f"window.DATA_DIR = {inline_json(data_dir)}; " if data_dir else ""
    injection = (
        f"<script>{data_dir_js}window.VERTICAL_LAYOUT = {vl_value}; "
        f"window.EXTRA_LAYOUTS = {layouts_json}; "
        f"window.EXTRA_LAYOUTS_3D = {layouts_3d_json}; "
        f"window.STRATEGY_LABELS = {strategy_labels_json}; "
        f"window.APP_VERSION = {version_js};</script>\n"
    )
    for marker in ('<script src="js/', '<script type="module" src="js/'):
        idx = content.find(marker)
        if idx != -1:
            content = content[:idx] + injection + content[idx:]
            break
    else:
        # Neither marker found — the template's script-include format
        # diverged from what _patch_html_file knows about. The export will
        # be written without the window.* shims and the viewer JS will
        # behave as if every flag were unset (no vertical layout, no extra
        # layouts, label-group colour-by options shown by their raw key, blank
        # version chip). Log loud so the regression is caught instead of
        # silently shipping a broken export.
        logger.error(
            'Could not find a <script src="js/…"> marker in %s; window.* shims (VERTICAL_LAYOUT / '
            "EXTRA_LAYOUTS / EXTRA_LAYOUTS_3D / STRATEGY_LABELS / APP_VERSION) not injected.",
            path,
        )
    with open(path, "w") as f:
        f.write(content)


# The page part of each map page's <title> ("<project> | <page name>"), so that no two pages share a title.
MAP_PAGE_NAMES: dict[str, str] = {
    name: page_title(name) for name in ("graph.html", "graph3d.html", "coordination.html", "coordination3d.html")
}


def apply_robots_to_graph_html(
    root_target: str,
    seo: bool,
    project_title: str = "",
    include_3d: bool = False,
    vertical_layout: bool = False,
    extra_layouts: "list[str] | None" = None,
    extra_layouts_3d: "list[str] | None" = None,
    node_count: int = 0,
    edge_count: int = 0,
    strategy_labels: "dict[str, str] | None" = None,
    include_2d: bool = True,
) -> None:
    """Copy the map pages that were asked for and patch their robots tag, title and layout flags."""
    for included, name in ((include_2d, "graph.html"), (include_3d, "graph3d.html")):
        if not included:
            continue
        copy_map_page(root_target, name)
        _patch_html_file(
            os.path.join(root_target, name),
            seo,
            project_title,
            vertical_layout,
            extra_layouts,
            extra_layouts_3d,
            node_count=node_count,
            edge_count=edge_count,
            strategy_labels=strategy_labels,
            page_name=MAP_PAGE_NAMES[name],
        )


_EXPORT_SKIP = frozenset({"id", "x", "y", "color", "pic", "activity_period"})
#: Prefixes of the node-data keys community detection writes beside a community column.
_COMPANION_BASE_KEYS = (ASSIGNMENT_STABILITY_BASE_KEY, SBM_CONFIDENCE_BASE_KEY)


def _prepare_export_graph(graph: nx.DiGraph, graph_data: GraphData) -> nx.DiGraph:
    """Return an annotated copy of *graph* with node attributes from *graph_data*.

    Numeric attributes are type-harmonised per key: the GEXF writer declares each
    attribute's type from the first node serialized and ``write_graphml`` emits one
    ``<key>`` per (name, type) pair, so a column holding int on some nodes and float
    on others (e.g. a measure that yields exact 0 for isolated nodes) would produce
    schema-invalid GEXF or duplicate GraphML keys depending on DB row order.

    Graph-level attributes are cut down to scalars: ``build_graph`` always stores the
    near-copy and image-copy links as lists on ``graph.graph["near_copies"]`` /
    ``["image_copies"]`` (empty when the option is off), and ``write_graphml`` rejects
    any non-scalar data value. Only the copy is
    pruned — the caller's graph keeps them for the content measures and the audit CSV.
    """
    g = graph.copy()
    for key in [key for key, value in g.graph.items() if not isinstance(value, (str, int, float, bool))]:
        del g.graph[key]
    node_by_id = {n["id"]: n for n in graph_data["nodes"]}
    float_keys: set[str] = set()
    for node_id in g.nodes():
        node = node_by_id.get(node_id)
        if node is None:
            continue
        attrs = g.nodes[node_id]
        attrs.pop("data", None)
        for key, value in node.items():
            if key in _EXPORT_SKIP:
                continue
            if key == "communities":
                for strategy, label in (value or {}).items():
                    if label is not None:
                        attrs[f"community_{strategy}"] = str(label)
            elif value is not None:
                attrs[key] = value
                if isinstance(value, float):
                    float_keys.add(key)
    for _node_id, attrs in g.nodes(data=True):
        for key in float_keys:
            value = attrs.get(key)
            if type(value) is int:  # bool is an int subclass — leave it alone
                attrs[key] = float(value)
    return g


def write_gexf(graph: nx.DiGraph, graph_data: GraphData, output_filename: str) -> None:
    """Write a GEXF file with all computed node attributes embedded."""
    g = _prepare_export_graph(graph, graph_data)
    writer = GEXFWriter()
    meta = writer.xml.find("meta")
    if meta is not None:
        creator_el = meta.find("creator")
        if creator_el is not None:
            creator_el.text = "Pulpit"
    writer.add_graph(g)
    with open(output_filename, "wb") as fh:
        writer.write(fh)


def write_graphml(graph: nx.DiGraph, graph_data: GraphData, output_filename: str) -> None:
    """Write a GraphML file with all computed node attributes embedded."""
    g = _prepare_export_graph(graph, graph_data)
    nx.write_graphml(g, output_filename)


_CSV_BASE_KEYS: frozenset[str] = frozenset({"in_deg", "out_deg", "fans", "messages_count"})


def _label_param_annotation(label: str) -> str:
    """Trailing ``" (param=value)"`` of a measure label, else ``""``.

    A role measure's base label ("Within-module z", "Brokerage") carries no parentheses, so the
    only parenthetical on its numeric column label is the per-instance parameter annotation —
    reused verbatim on the categorical companion columns so they stay aligned with their numeric
    column when a role measure is requested more than once.
    """
    idx = label.find(" (")
    return label[idx:] if idx != -1 else ""


def _role_companion_groups(measures_labels: list[tuple[str, str]]) -> list[tuple[dict, str]]:
    """Categorical companion column groups (the module role), one per role-measure instance,
    derived from each ``within_module_z*`` column."""
    groups: list[tuple[dict, str]] = []
    for key, label in measures_labels:
        comp = role_companions(key)
        if comp:
            groups.append((comp, _label_param_annotation(label)))
    return groups


def assignment_stability_columns(graph_data: GraphData, strategies: list[str]) -> list[tuple[str, str]]:
    """(node_key, header) pairs of the assignment-stability companion columns.

    One per strategy in ``strategies`` whose nodes carry the ``assignment_stability_<partition key>``
    attribute — every best-of-N strategy that ran more than one fit; never a label group or KCORE. Shared by
    the CSV and XLSX channel-table writers (the browser table derives the same columns client-side in
    channel_table.js).
    """
    cols: list[tuple[str, str]] = []
    for s in strategies:
        key = assignment_stability_key(s)
        if any(key in n for n in graph_data["nodes"]):
            cols.append((key, assignment_stability_display_label(s)))
    return cols


def sbm_confidence_columns(graph_data: GraphData, strategies: list[str]) -> list[tuple[str, str]]:
    """(node_key, header) pairs of the SBM assignment-confidence companion columns.

    One per SBM instance in ``strategies`` whose nodes actually carry the suffixed
    ``sbm_confidence_*`` attribute — i.e. instances that ran with ``refine=MCMC``. Shared by
    the CSV and XLSX channel-table writers (the browser table derives the same columns
    client-side in channel_table.js).
    """
    cols: list[tuple[str, str]] = []
    for s in strategies:
        if canonical_strategy_key(s) not in ("sbm", "sbm_assortative"):
            continue
        key = sbm_confidence_key(s)
        if any(key in n for n in graph_data["nodes"]):
            cols.append((key, sbm_confidence_display_label(s)))
    return cols


def community_value(value: Any, strategy: str) -> Any:
    """A channel's community as the tables show it: the number of an algorithmic community (its stored label is
    ``"<n>-<strategy>"``), the label itself for a label group, ``None`` when the channel has none."""
    if value is None or value == "":
        return None
    text = str(value)
    # The stored label carries the strategy *family* ("3-leiden_cpm"), whatever the instance's parameters
    # ("leiden_cpm_resolution_0_05"); the instance key is tried too for labels written under it.
    for suffix in (f"-{canonical_strategy_key(strategy)}", f"-{strategy}"):
        if text.endswith(suffix):
            number = text[: -len(suffix)]
            return int(number) if number.isdigit() else number
    return text


def community_header(strategy: str) -> str:
    """Header of a channel's community column: ``Community: Leiden directed``, or ``Label: Nation`` for a label group."""
    label = strategy_display_label(strategy)
    if labelgroup_id(strategy) is not None:
        return "Label: " + label.removesuffix(CUSTOM_LABEL_SUFFIX)
    return "Community: " + label


def channel_table(
    graph_data: GraphData, measures_labels: list[tuple[str, str]], strategies: list[str]
) -> tuple[list[str], list[list[Any]]]:
    """The channel table as ``(headers, rows)``: one row per channel, most cited first.

    The single layout of ``channel_table.xlsx`` (readable headers) and ``nodes.csv`` (the same headers in
    snake_case, :func:`network.data_dictionary.column_key`). A role measure requested with several community
    bases contributes one companion column group per instance, each carrying its parameter annotation.
    """
    extra = [(k, lbl) for k, lbl in measures_labels if k not in _CSV_BASE_KEYS]
    pagerank_col = next(((k, lbl) for k, lbl in extra if k == "pagerank"), None)
    other_extra = [(k, lbl) for k, lbl in extra if k != "pagerank"]
    role_groups = _role_companion_groups(measures_labels)
    conf_cols = assignment_stability_columns(graph_data, strategies) + sbm_confidence_columns(graph_data, strategies)

    headers = [
        "Channel ID",
        "Channel",
        "URL",
        "Label",
        "Environment depth",
        "Subscribers",
        "Messages",
        "In-strength",
        "Out-strength",
    ]
    if pagerank_col:
        headers.append(pagerank_col[1])
    headers += [lbl for _, lbl in other_extra]
    for comp, annot in role_groups:
        headers.append(comp["role_label"] + annot)
        headers += [cl + annot for cl in comp["count_labels"]]
    headers += [community_header(s) for s in strategies]
    headers += [lbl for _, lbl in conf_cols]
    headers += ["Activity start", "Activity end"]

    rows: list[list[Any]] = []
    for node in sorted(graph_data["nodes"], key=lambda n: n.get("in_deg") or 0, reverse=True):
        communities = node.get("communities") or {}
        row: list[Any] = [
            int(node["id"]) if str(node["id"]).isdigit() else node["id"],
            node.get("label") or node["id"],
            node.get("url") or None,
            node.get("organization") or None,
            node.get("environment_depth"),
            node.get("fans"),
            node.get("messages_count"),
            node.get("in_deg"),
            node.get("out_deg"),
        ]
        if pagerank_col:
            row.append(node.get(pagerank_col[0]))
        for key, _ in other_extra:
            row.append(node.get(key))
        for comp, _annot in role_groups:
            row.append(node.get(comp["role_key"]) or None)
            for count_key in comp["count_keys"]:
                row.append(node.get(count_key))
        for s in strategies:
            row.append(community_value(communities.get(s), s))
        for key, _ in conf_cols:
            row.append(node.get(key))
        row.append(node.get("activity_start") or None)
        row.append(node.get("activity_end") or None)
        rows.append(row)
    return headers, rows


def csv_header(headers: "Iterable[str]") -> list[str]:
    """The CSV column names of *headers* (``data_dictionary.column_key``), kept distinct: two headers that
    reduce to one key (label groups named alike once punctuation is dropped) get ``_2``, ``_3``… so no
    reader of the file silently loses a column."""
    seen: dict[str, int] = {}
    names = []
    for header in headers:
        key = column_key(header)
        seen[key] = seen.get(key, 0) + 1
        names.append(key if seen[key] == 1 else f"{key}_{seen[key]}")
    return names


def write_csv(
    graph_data: GraphData,
    edge_list: list[list],
    measures_labels: list[tuple[str, str]],
    strategies: list[str],
    output_dir: str,
) -> None:
    """Write nodes.csv and edges.csv to output_dir.

    nodes.csv is the channel table (:func:`channel_table`) with snake_case headers. edges.csv: one row per tie,
    from the citing channel (``source_id``, ``source``) to the cited one (``target_id``, ``target``), with its
    ``weight`` and the raw forward / mention / near-copy / image-copy counts (the copy columns are 0 unless
    near-copy or image-copy edges were on).
    """
    os.makedirs(output_dir, exist_ok=True)

    label_by_id = {node["id"]: node.get("label") or node["id"] for node in graph_data["nodes"]}

    headers, rows = channel_table(graph_data, measures_labels, strategies)
    with open(os.path.join(output_dir, "nodes.csv"), "w", newline="", encoding="utf-8") as fh:
        writer = csv_writer(fh)
        writer.writerow(csv_header(headers))
        for row in rows:
            writer.writerow(row)

    with open(os.path.join(output_dir, "edges.csv"), "w", newline="", encoding="utf-8") as fh:
        writer = csv_writer(fh)
        writer.writerow(
            [
                "source_id",
                "source",
                "target_id",
                "target",
                "weight",
                "weight_forwards",
                "weight_mentions",
                "weight_copies",
                "weight_image_copies",
            ]
        )
        for edge in edge_list:
            source_label = label_by_id.get(str(edge[0]), str(edge[0]))
            target_label = label_by_id.get(str(edge[1]), str(edge[1]))
            weight = edge[2]
            weight_forwards = edge[3]
            weight_mentions = edge[4]
            weight_copies = edge[5] if len(edge) > 5 else 0.0
            weight_image_copies = edge[6] if len(edge) > 6 else 0.0
            writer.writerow(
                [
                    edge[0],
                    source_label,
                    edge[1],
                    target_label,
                    weight,
                    weight_forwards,
                    weight_mentions,
                    weight_copies,
                    weight_image_copies,
                ]
            )


SCOPE_CSV = SCOPE_FILE
# The scope table's fixed columns; one "Label: <group>" column per label group sits between the two.
SCOPE_COLUMNS_BEFORE = ("Channel ID", "Channel", "URL", "In target", "In-target periods")
SCOPE_COLUMNS_AFTER = ("In graph", "Needs review", "Scope note")


def _period_text(start: "datetime.date | None", end: "datetime.date | None") -> str:
    if start is None and end is None:
        return "always"
    return f"{start.isoformat() if start else '…'} – {end.isoformat() if end else '…'}"


def _active_on(cl: Any, day: datetime.date) -> bool:
    return (cl.start is None or cl.start <= day) and (cl.end is None or cl.end >= day)


def _scope_label(channel: Any, group: Any) -> str | None:
    """The channel's label in *group* today, for :func:`scope_table`.

    A group allowing several labels: every label active today, joined by "; ". Any other group, container groups
    included: ``Channel.representative_label`` (the one active today, else the most recent, else the earliest; a
    container through the labels held below it, one parent, as nodes.csv resolves it).
    """
    if not group.is_partition and not group.is_container:
        today = timezone.localdate()
        held = channel.channel_labels.all()
        active = sorted({cl.label.name for cl in held if cl.label.group_id == group.pk and _active_on(cl, today)})
        if active:
            return "; ".join(active)
    label = channel.representative_label(group)
    return label.name if label else None


def scope_table(graph_node_ids: Iterable[Any]) -> tuple[list[str], list[list[Any]]]:
    """The project's scope decisions as ``(headers, rows)``: every channel with a scope note or a needs-review
    flag (the channel editor's), in target or not, in target first, then by name.

    Read from the database when the export is written, so a later edit never changes an export.

    - *In target*: the channel holds an in-target label period (it belongs to the population the project studies).
    - *In-target periods*: those periods, ``always`` for an undated one.
    - ``Label: <group>``: one column per label group, container groups included (:func:`_scope_label`).
    - *In graph*: the channel is a node of this export's graph (*graph_node_ids*, the graph's node ids: Pulpit's
      channel ids, as ``channel_id`` in nodes.csv).
    """
    from webapp.models import LabelGroup

    groups = list(LabelGroup.objects.order_by("-is_primary", "name"))
    headers = [*SCOPE_COLUMNS_BEFORE, *(f"Label: {group.name}" for group in groups), *SCOPE_COLUMNS_AFTER]
    in_graph = {str(node_id) for node_id in graph_node_ids}
    channels = Channel.objects.filter(Q(needs_review=True) | ~Q(scope_note="")).prefetch_related(
        "channel_labels__label__group"
    )
    rows: list[list[Any]] = []
    for channel in channels:
        periods = sorted(
            {(cl.start, cl.end) for cl in channel.channel_labels.all() if cl.label.is_in_target},
            key=lambda p: (p[0] or datetime.date.min, p[1] or datetime.date.max),
        )
        rows.append(
            [
                channel.pk,
                channel.title or None,
                channel.telegram_url,
                bool(periods),
                "; ".join(_period_text(start, end) for start, end in periods) or None,
                *(_scope_label(channel, group) for group in groups),
                str(channel.pk) in in_graph,
                channel.needs_review,
                channel.scope_note or None,
            ]
        )
    rows.sort(key=lambda row: (not row[3], (row[1] or "").casefold()))
    return headers, rows


def scope_review(headers: list[str], rows: list[list[Any]], selection: "set[int] | None" = None) -> dict[str, int]:
    """How many in-target channels of a :func:`scope_table` need review, and how many of them are graph nodes.

    *selection* (the channel ids a ``--filter-labels`` run covers) limits the count to the run's channels.
    """
    at = {name: i for i, name in enumerate(headers)}
    flagged = [
        row
        for row in rows
        if row[at["In target"]]
        and row[at["Needs review"]]
        and (selection is None or row[at["Channel ID"]] in selection)
    ]
    return {"in_target": len(flagged), "in_graph": sum(1 for row in flagged if row[at["In graph"]])}


def write_scope_csv(output_dir: str, headers: list[str], rows: list[list[Any]]) -> str:
    """Write :data:`SCOPE_CSV` (the :func:`scope_table`) at the export root, header only when no channel has a
    note or a flag; returns its path."""
    os.makedirs(output_dir, exist_ok=True)
    path = os.path.join(output_dir, SCOPE_CSV)
    with open(path, "w", newline="", encoding="utf-8") as fh:
        writer = csv_writer(fh)
        writer.writerow(csv_header(headers))
        writer.writerows(rows)
    return path


NEAR_COPIES_CSV = "near_copies.csv"
# Root CSVs named after the page they belong to (network_table.html, links.html), like every download.
LABEL_FLOWS_CSV = "network_label_flows.csv"
CHANNEL_SITES_CSV = "links_channel_sites.csv"
INTERESTING_MESSAGES_JSON = "interesting_messages.json"
_NEAR_COPY_COLUMNS = (
    "copy_channel",
    "copy_channel_id",
    "copy_message_id",
    "copy_date",
    "origin_channel",
    "origin_channel_id",
    "origin_message_id",
    "origin_date",
    "lag_hours",
    "similarity",
    "copy_tokens",
    "origin_tokens",
    "cluster_size",
    "self_copy",
)


def write_near_copies_csv(graph: nx.DiGraph, graph_data: GraphData, data_dir: str) -> str:
    """Write the near-copy audit list (``data/near_copies.csv``): one row per copy → origin link
    ``build_graph`` detected, with its similarity, publication lag and text-cluster size, so an
    analyst can check what counted as a copy. Written whenever near-copy edges are on (self-copies
    included and flagged, whether or not self-references entered the graph). Returns the path.
    """
    label_by_pk = {str(node["id"]): node.get("label") or str(node["id"]) for node in graph_data["nodes"]}
    os.makedirs(data_dir, exist_ok=True)
    path = os.path.join(data_dir, NEAR_COPIES_CSV)
    with open(path, "w", newline="", encoding="utf-8") as fh:
        writer = csv_writer(fh)
        writer.writerow(_NEAR_COPY_COLUMNS)
        for link in graph.graph.get("near_copies") or []:
            writer.writerow(
                [
                    label_by_pk.get(str(link.copy_channel_id), str(link.copy_channel_id)),
                    link.copy_channel_id,
                    link.copy_id,
                    link.copy_date.isoformat(timespec="seconds"),
                    label_by_pk.get(str(link.origin_channel_id), str(link.origin_channel_id)),
                    link.origin_channel_id,
                    link.origin_id,
                    link.origin_date.isoformat(timespec="seconds"),
                    round(link.lag_hours, 2),
                    link.similarity,
                    link.copy_tokens,
                    link.origin_tokens,
                    link.cluster_size,
                    int(link.is_self_copy),
                ]
            )
    return path


IMAGE_COPIES_CSV = "image_copies.csv"
_IMAGE_COPY_COLUMNS = (
    "copy_channel",
    "copy_channel_id",
    "copy_message_id",
    "copy_date",
    "origin_channel",
    "origin_channel_id",
    "origin_message_id",
    "origin_date",
    "lag_hours",
    "distance",
    "cluster_size",
    "self_copy",
)


def write_image_copies_csv(graph: nx.DiGraph, graph_data: GraphData, data_dir: str) -> str:
    """Write the image-copy audit list (``data/image_copies.csv``): one row per copy → origin post link
    ``build_graph`` detected (a post is identified by its first message), with the pHash distance of the
    match (0 = same Telegram photo), publication lag and image-cluster size. Written whenever image-copy
    edges are on, self-copies included and flagged. Returns the path.
    """
    label_by_pk = {str(node["id"]): node.get("label") or str(node["id"]) for node in graph_data["nodes"]}
    os.makedirs(data_dir, exist_ok=True)
    path = os.path.join(data_dir, IMAGE_COPIES_CSV)
    with open(path, "w", newline="", encoding="utf-8") as fh:
        writer = csv_writer(fh)
        writer.writerow(_IMAGE_COPY_COLUMNS)
        for link in graph.graph.get("image_copies") or []:
            writer.writerow(
                [
                    label_by_pk.get(str(link.copy_channel_id), str(link.copy_channel_id)),
                    link.copy_channel_id,
                    link.copy_id,
                    link.copy_date.isoformat(timespec="seconds"),
                    label_by_pk.get(str(link.origin_channel_id), str(link.origin_channel_id)),
                    link.origin_channel_id,
                    link.origin_id,
                    link.origin_date.isoformat(timespec="seconds"),
                    round(link.lag_hours, 2),
                    link.distance,
                    link.cluster_size,
                    int(link.is_self_copy),
                ]
            )
    return path


# Key of the environment-depth colouring in communities.json ("colorings", not "strategies" — it
# is not a community partition and never enters the community tables or the comparison matrices);
# the viewers merge it into their colour-by selector. Mirrors ENV_DEPTH_KEY in map/js/utils.js.
ENVIRONMENT_DEPTH_KEY = "environment_depth"


def environment_depth_label(depth: int) -> str:
    """Legend label of one environment-depth value; mirrors envDepthLabel in map/js/utils.js."""
    return "In target" if depth == 0 else f"Depth {depth}"


def environment_depth_coloring(nodes: list[dict[str, Any]]) -> "dict[str, Any] | None":
    """The environment-depth colouring entry for communities.json, or ``None`` when it would be trivial.

    Groups are ``[depth, count, label, ""]`` rows in the same shape as a strategy's — the colour is
    left empty on purpose: the viewers derive it at runtime from the active theme's canvas so the
    depths stay apart from each other *and* from the background. Offered only when the nodes span
    more than one depth value (an in-target-only export has nothing to colour by).
    """
    counts = Counter(n.get("environment_depth") for n in nodes if n.get("environment_depth") is not None)
    if len(counts) < 2:
        return None
    return {"groups": [[depth, counts[depth], environment_depth_label(depth), ""] for depth in sorted(counts)]}


def _communities_json_payload(communities_data: "dict[str, Any] | None", nodes: list[dict[str, Any]]) -> dict:
    payload: dict[str, Any] = {"strategies": communities_data or {}}
    coloring = environment_depth_coloring(nodes)
    if coloring is not None:
        payload["colorings"] = {ENVIRONMENT_DEPTH_KEY: coloring}
    return payload


def write_graph_files(
    graph_data: GraphData,
    communities_data: dict[str, Any],
    measures_labels: list[tuple[str, str]],
    channel_qs: "QuerySet[Channel]",
    graph_dir: str,
    include_positions: bool = True,
    positions_3d: dict | None = None,
    extra_positions: "dict[str, dict] | None" = None,
    extra_positions_3d: "dict[str, dict] | None" = None,
) -> None:
    data_dir = os.path.join(graph_dir, "data")
    os.makedirs(data_dir, exist_ok=True)

    if include_positions:
        # channel_position.json — spatial layout + edges
        position_payload = {
            "nodes": [{"id": n["id"], "x": n["x"], "y": n["y"]} for n in graph_data["nodes"]],
            "edges": graph_data["edges"],
        }
        with open(os.path.join(data_dir, "channel_position.json"), "w") as f:
            f.write(json.dumps(position_payload))

    if positions_3d is not None:
        # channel_position_3d.json — 3D spatial layout + edges
        nodes_3d = []
        for n in graph_data["nodes"]:
            pos = positions_3d.get(n["id"])
            nodes_3d.append(
                {
                    "id": n["id"],
                    "x": float(pos[0]) if pos is not None else 0.0,
                    "y": float(pos[1]) if pos is not None else 0.0,
                    "z": float(pos[2]) if pos is not None else 0.0,
                }
            )
        position_3d_payload = {"nodes": nodes_3d, "edges": graph_data["edges"]}
        with open(os.path.join(data_dir, "channel_position_3d.json"), "w") as f:
            f.write(json.dumps(position_3d_payload))

    if extra_positions and include_positions:
        # channel_position_<algo>.json — 2D extra layouts for the browser switcher (z=0 for 2D-only algos)
        for algo, pos in extra_positions.items():
            nodes_extra = []
            for n in graph_data["nodes"]:
                p = pos.get(n["id"])
                nodes_extra.append(
                    {
                        "id": n["id"],
                        "x": float(p[0]) if p is not None else 0.0,
                        "y": float(p[1]) if p is not None else 0.0,
                        "z": float(p[2]) if p is not None and len(p) > 2 else 0.0,
                    }
                )
            extra_payload = {"nodes": nodes_extra, "edges": graph_data["edges"]}
            with open(os.path.join(data_dir, f"channel_position_{algo}.json"), "w") as f:
                f.write(json.dumps(extra_payload))

    if extra_positions_3d and (include_positions or positions_3d is not None):
        # channel_position_3d_<algo>.json — 3D extra layouts for the 3D graph viewer
        for algo, pos in extra_positions_3d.items():
            nodes_extra = []
            for n in graph_data["nodes"]:
                p = pos.get(n["id"])
                nodes_extra.append(
                    {
                        "id": n["id"],
                        "x": float(p[0]) if p is not None else 0.0,
                        "y": float(p[1]) if p is not None else 0.0,
                        "z": float(p[2]) if p is not None and len(p) > 2 else 0.0,
                    }
                )
            extra_payload = {"nodes": nodes_extra, "edges": graph_data["edges"]}
            with open(os.path.join(data_dir, f"channel_position_3d_{algo}.json"), "w") as f:
                f.write(json.dumps(extra_payload))

    # channels.json — per-node metadata, computed measures, community assignments, measure labels.
    # The numeric measure keys come straight from measures_labels; each role measure's categorical
    # companion (the parameter-suffixed module_role label, kept in the payload / CSV / GEXF /
    # GraphML, not surfaced as a channel-table column) is derived per instance from its
    # within_module_z* column.
    node_keys: set[str] = {
        "id",
        "label",
        "organization",
        "color",
        "pic",
        "url",
        "activity_period",
        "fans",
        "in_deg",
        "is_lost",
        "messages_count",
        "out_deg",
        "activity_start",
        "activity_end",
        "environment_depth",
    } | {k for k, _ in measures_labels}
    for measure_key, _label in measures_labels:
        comp = role_companions(measure_key)
        if comp:
            node_keys.add(comp["role_key"])
            node_keys.update(comp["count_keys"])
    # The community columns' companions, present on nodes when their strategy ran: assignment stability
    # (best-of-N strategies) and SBM(refine=MCMC) assignment confidence.
    node_keys |= {k for n in graph_data["nodes"] for k in n if k.startswith(_COMPANION_BASE_KEYS)}
    channels_payload: dict[str, Any] = {
        "nodes": [
            {**{k: n[k] for k in node_keys if k in n}, "communities": n.get("communities", {})}
            for n in graph_data["nodes"]
        ],
        "measures": measures_labels,
        "total_pages_count": channel_qs.count(),
    }
    with open(os.path.join(data_dir, "channels.json"), "w") as f:
        f.write(json.dumps(channels_payload))

    # communities.json — strategy group definitions (metrics rows added later by
    # write_community_metrics_json) plus the runtime-coloured environment-depth colouring.
    with open(os.path.join(data_dir, "communities.json"), "w") as f:
        f.write(json.dumps(_communities_json_payload(communities_data, graph_data["nodes"])))


def write_meta_json(
    graph_dir: str,
    *,
    project_title: str = "",
    edge_weight_strategy: str = "COMBINED",
    start_date: "datetime.date | None" = None,
    end_date: "datetime.date | None" = None,
    total_nodes: int = 0,
    total_edges: int = 0,
    community_distribution_threshold: int = 10,
    has_consensus_matrix: bool = False,
    community_backbone_alpha: float = 0.0,
) -> None:
    """Write data/meta.json with export metadata consumed by table preambles.

    The graph orientation is fixed to citing→cited (amplifier→source) — the
    citation convention that ``build_graph`` uses — so ``edge_direction`` is a
    constant string rather than a parameter.
    """
    # Noun phrases: the pages read "its weight is the <label>", the landing page "Tie weight: <Label>".
    _weight_labels = {
        "NONE": "same for every tie (unweighted)",
        "TOTAL": "number of citations",
        "PARTIAL_MESSAGES": "number of citations divided by the citing channel's messages",
        "PARTIAL_REFERENCES": "number of citations divided by the citing channel's citing messages",
    }
    payload: dict[str, object] = {
        "export_date": datetime.date.today().isoformat(),
        "project_title": project_title,
        "edge_direction": "edges point from citing channel to cited channel",
        "edge_weight_strategy": edge_weight_strategy,
        "edge_weight_label": _weight_labels.get(edge_weight_strategy, edge_weight_strategy),
        "start_date": start_date.isoformat() if start_date else None,
        "end_date": end_date.isoformat() if end_date else None,
        "total_nodes": total_nodes,
        "total_edges": total_edges,
        "community_distribution_threshold": community_distribution_threshold,
        "has_consensus_matrix": has_consensus_matrix,
        # α of the disparity-filter backbone the algorithmic community detections ran on
        # (0 = detection ran on the full graph). Surfaced in the community-table preamble.
        "community_backbone_alpha": community_backbone_alpha,
    }
    data_dir = os.path.join(graph_dir, "data")
    with open(os.path.join(data_dir, "meta.json"), "w") as f:
        f.write(json.dumps(payload))


def write_summary_json(
    graph_dir: str,
    name: "str | None",
    options: dict,
    nodes: int,
    edges: int,
    near_copies: int | None = None,
    community_resolutions: dict[str, Any] | None = None,
    community_fits: dict[str, Any] | None = None,
    homophily: list[dict[str, Any]] | None = None,
    module_roles: dict[str, Any] | None = None,
    image_copies: int | None = None,
    message_span: tuple[str, str] | None = None,
    selection_criteria: str = "",
    scope_review: dict[str, int] | None = None,
    project_author: str = "",
    project_description: str = "",
    calibration: dict[str, Any] | None = None,
) -> None:
    """Write summary.json at the export root with name, timestamp, result counts, and all CLI options.

    ``calibration`` — the saved calibration the run read its fixed values from (``--calibration``): ``{"name",
    "description", "values", "timeline_step", "timeline_window", "saved_for_this_timeline"}``, a value per
    parameter a calibration checks (``network.calibration``), the timeline it was saved for and whether that is
    the run's; ``null`` when the run used Pulpit's own.

    ``scope_review`` — the in-target channels flagged *needs review* when the analysis ran (:func:`scope_review`):
    ``{"in_target": n, "in_graph": k}``, k of them nodes of the graph; the Analysis page notes an export with any.
    ``project_author`` / ``project_description`` — the project dossier's author and description when the analysis
    ran (``null`` when empty): the landing page's byline, lede and citation, the workbooks' About sheets and every
    page's ``author`` meta read them from here.
    ``selection_criteria`` — the project dossier's criteria (Manage → Project) as they stood when the
    analysis ran: which channels the corpus admits. ``null`` when the dossier states none. The landing
    page shows them (``network.site``), read from here so a later edit of the dossier never rewrites an
    export's own record.

    ``message_span`` — the first and last local day of the analysed messages (``build_graph``'s
    ``graph.graph["message_span"]``), written as ``first_message`` / ``last_message``: the period an export
    states where no ``--startdate`` / ``--enddate`` bounds it.

    ``near_copies`` — number of copy → origin links the graph was built with (``None`` = option off);
    ``image_copies`` the same for image copies.
    ``community_resolutions`` — the CPM resolution γ each CPM-family partition of the full-range
    graph was computed with, keyed by partition key: a float for a LEIDEN_CPM instance (its explicit
    γ, or the network density when the token omits it), ``{"<year>": γ}`` for a LEIDEN_TEMPORAL
    instance (one per year slice). Written as ``{}`` when no such strategy ran; the per-year
    LEIDEN_CPM values travel in each ``data/timeline.json`` entry instead.
    ``community_fits`` — per partition key, the fit summary of each stochastic community strategy
    (``community.detect``'s ``diagnostics_out``): ``objective``, ``runs`` (seeded fits), ``best`` /
    ``worst`` objective value, ``stability`` (mean Adjusted Rand Index of the other fits to the reported
    partition) and ``identical_share``; LEIDEN_TEMPORAL's adds the absolute ``interslice_weight``. The
    per-year summaries travel in each ``data/timeline.json`` entry.
    ``module_roles`` — per ``MODULEROLE`` instance (its token with the basis resolved), the full-range count of
    each role and of the firm ones (``measures.apply_module_role``'s ``summary_out``): ``channels``, ``firm``,
    ``fits`` (the basis's other fits the roles were read under, 0 for a label group), ``firm_at``, ``roles``
    ``{role: {channels, firm}}`` and, under a label-group basis, ``inside_share`` ``{tested, above, below,
    alpha}``. ``{}`` when the measure was not computed.
    ``homophily`` — per partition label group, the headline label-mixing tests of the full range
    (nominal assortativity on ties and citations, E-I over labelled ties, each with its label-permutation
    null mean, z and p; ``network.label_mixing``); ``[]`` when the HOMOPHILY group was not computed.
    """
    _OPTION_KEYS = (
        "graph",
        "graph_3d",
        "html",
        "xlsx",
        "gexf",
        "graphml",
        "csv",
        "seo",
        "public_url",
        "vertical_layout",
        "consensus_matrix",
        "structural_similarity",
        "behavioural_equivalence",
        "draw_dead_leaves",
        "include_lost",
        "include_private",
        "environment_depth",
        "timeline_step",
        "timeline_window",
        "startdate",
        "enddate",
        "fa2_iterations",
        "layouts_2d",
        "layouts_3d",
        "diffusion_window",
        "community_distribution_threshold",
        "leiden_cpm_resolution",
        "community_backbone_alpha",
        "calibration",
        "measures",
        "community_strategies",
        "network_stat_groups",
        "edge_weight_strategy",
        "include_mentions",
        "include_self_references",
        "near_copy_edges",
        "near_copy_threshold",
        "near_copy_min_tokens",
        "near_copy_shingle_size",
        "image_copy_edges",
        "image_copy_distance",
        "channel_types",
        "filter_labels",
        "vacancy_measures",
        "vacancy_months_before",
        "vacancy_months_after",
        "vacancy_max_candidates",
        "vacancy_lost_channels",
        "robustness",
        "robustness_alpha",
        "robustness_strategies",
        "robustness_runs",
        "robustness_null",
        "robustness_null_model",
        "backbone_single_ties",
        "robustness_seed",
        "robustness_sample",
        "robustness_alpha_grid",
        "robustness_replay",
        "interest_structural",
        "interest_window_days",
        "interest_include_mentions",
        "coordination_2d",
        "coordination_3d",
        "coordination_window",
        "coordination_min_events",
        "coordination_backbone_alpha",
        "dominance",
        "dominance_min_events",
        "dominance_permutations",
        "mrqap",
        "mrqap_permutations",
        "dyadic_export",
        "event_impact",
        "event_window_weeks",
        "links",
        "colinking_fixed_degrees",
        "audience",
        "activity",
    )
    opts: dict = {}
    for key in _OPTION_KEYS:
        val = options.get(key)
        if val is None:
            opts[key] = None
        elif isinstance(val, bool):
            opts[key] = val
        else:
            opts[key] = val if val != "" else None
    payload = {
        "name": name,
        "created_at": datetime.datetime.now().isoformat(timespec="seconds"),
        "pulpit_version": getattr(settings, "APP_VERSION", ""),
        "project_author": project_author.strip() or None,
        "project_description": project_description.strip() or None,
        "selection_criteria": selection_criteria.strip() or None,
        "scope_review": scope_review or {"in_target": 0, "in_graph": 0},
        "nodes": nodes,
        "edges": edges,
        "first_message": message_span[0] if message_span else None,
        "last_message": message_span[1] if message_span else None,
        "near_copies": near_copies,
        "image_copies": image_copies,
        "community_resolutions": community_resolutions or {},
        "community_fits": community_fits or {},
        "module_roles": module_roles or {},
        "homophily": homophily or [],
        "calibration": calibration,
        "options": opts,
    }
    os.makedirs(graph_dir, exist_ok=True)
    with open(os.path.join(graph_dir, "summary.json"), "w", encoding="utf-8") as f:
        f.write(json.dumps(payload, indent=2))


def write_event_impact_json(payload: dict, graph_dir: str) -> None:
    """Write data/event_impact.json from the :func:`network.event_impact.compute_event_impact` payload."""
    data_dir = os.path.join(graph_dir, "data")
    os.makedirs(data_dir, exist_ok=True)
    with open(os.path.join(data_dir, "event_impact.json"), "w") as f:
        f.write(json.dumps(_sanitize_nan_inf(payload)))


def write_event_impact_csv(payload: dict, output_dir: str) -> None:
    """Write event_impact.csv: one row per event × metric with its level and slope changes and p-values."""
    from network.event_impact import EFFECT_COLUMNS, effect_rows

    with open(os.path.join(output_dir, "event_impact.csv"), "w", newline="", encoding="utf-8") as f:
        writer = csv_writer(f)
        writer.writerow(csv_header(EFFECT_COLUMNS))
        writer.writerows(effect_rows(payload))


def write_boundary_json(payload: dict, graph_dir: str) -> None:
    """Write data/boundary.json from the :func:`network.boundary.compute_boundary` payload."""
    data_dir = os.path.join(graph_dir, "data")
    os.makedirs(data_dir, exist_ok=True)
    with open(os.path.join(data_dir, "boundary.json"), "w") as f:
        f.write(json.dumps(_sanitize_nan_inf(payload), allow_nan=False))


def write_boundary_csv(payload: dict, output_dir: str) -> None:
    """Write boundary.csv: one row per environment channel with its scores as a candidate for the target."""
    from network.boundary import CHANNEL_COLUMNS, channel_rows

    with open(os.path.join(output_dir, "boundary.csv"), "w", newline="", encoding="utf-8") as f:
        writer = csv_writer(f)
        writer.writerow(csv_header(CHANNEL_COLUMNS))
        writer.writerows(channel_rows(payload))


def write_mrqap_json(payload: dict, graph_dir: str) -> None:
    """Write data/mrqap.json from the :func:`network.mrqap.compute_mrqap` payload."""
    data_dir = os.path.join(graph_dir, "data")
    os.makedirs(data_dir, exist_ok=True)
    with open(os.path.join(data_dir, "mrqap.json"), "w") as f:
        f.write(json.dumps(_sanitize_nan_inf(payload)))


def write_label_flows_csv(periods: list[tuple[str, dict[str, Any]]], output_dir: str) -> None:
    """Write network_label_flows.csv: the label → label citation flows of every partition label group, one row per
    label pair with a tie observed or expected, for the full range (``All periods``) and each timeline period."""
    from network.label_mixing import FLOW_COLUMNS, flow_rows

    with open(os.path.join(output_dir, LABEL_FLOWS_CSV), "w", newline="", encoding="utf-8") as f:
        writer = csv_writer(f)
        writer.writerow(csv_header(FLOW_COLUMNS))
        for period, payload in periods:
            writer.writerows(flow_rows(payload, period))


def write_vacancy_analysis_json(payload: dict, graph_dir: str) -> None:
    """Write data/vacancy_analysis.json from the compute_vacancy_analysis payload."""
    data_dir = os.path.join(graph_dir, "data")
    os.makedirs(data_dir, exist_ok=True)
    with open(os.path.join(data_dir, "vacancy_analysis.json"), "w") as f:
        f.write(json.dumps(payload))


def _sanitize_nan_inf(obj):
    """Replace NaN and Inf floats with None so the result is strict-JSON safe.

    The robustness pipeline can legitimately emit NaN z-scores (when the null
    model's stddev collapses to zero) and Inf values from divisions; Python's
    json.dumps writes them as the literal tokens NaN / Infinity / -Infinity by
    default (allow_nan=True), but those are not valid JSON and JSON.parse()
    rejects them in browsers.
    """
    import math

    if isinstance(obj, float):
        return None if (math.isnan(obj) or math.isinf(obj)) else obj
    if isinstance(obj, dict):
        return {k: _sanitize_nan_inf(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_sanitize_nan_inf(v) for v in obj]
    if isinstance(obj, tuple):
        return tuple(_sanitize_nan_inf(v) for v in obj)
    return obj


def write_interest_structural_json(payload: dict, graph_dir: str) -> None:
    """Write data/interesting_messages.json from compute_interest_structural."""
    data_dir = os.path.join(graph_dir, "data")
    os.makedirs(data_dir, exist_ok=True)
    with open(os.path.join(data_dir, INTERESTING_MESSAGES_JSON), "w") as f:
        f.write(json.dumps(_sanitize_nan_inf(payload), allow_nan=False))


def write_robustness_json(payload: dict, graph_dir: str) -> None:
    """Write data/robustness.json from the run_robustness payload."""
    data_dir = os.path.join(graph_dir, "data")
    os.makedirs(data_dir, exist_ok=True)
    with open(os.path.join(data_dir, "robustness.json"), "w") as f:
        # allow_nan=False ensures we fail loudly if any NaN/Inf slips through
        # the sanitizer rather than silently producing JSON the browser cannot
        # parse (cf. SyntaxError: Unexpected token 'N' on JSON.parse).
        f.write(json.dumps(_sanitize_nan_inf(payload), allow_nan=False))


def write_dominance_json(payload: dict, graph_dir: str) -> None:
    """Write data/dominance.json from compute_dominance."""
    data_dir = os.path.join(graph_dir, "data")
    os.makedirs(data_dir, exist_ok=True)
    with open(os.path.join(data_dir, "dominance.json"), "w") as f:
        f.write(json.dumps(_sanitize_nan_inf(payload), allow_nan=False))


def write_links_json(payload: dict, graph_dir: str) -> None:
    """Write data/links.json from :func:`network.link_layer.compute_links`."""
    data_dir = os.path.join(graph_dir, "data")
    os.makedirs(data_dir, exist_ok=True)
    with open(os.path.join(data_dir, "links.json"), "w") as f:
        f.write(json.dumps(_sanitize_nan_inf(payload), allow_nan=False))


def write_channel_sites_csv(payload: dict, output_dir: str) -> None:
    """Write links_channel_sites.csv: one row per (channel, linked site) with the messages linking to it, plus
    links_colinking.csv with the listed co-linking pairs."""
    from network.link_layer import CHANNEL_SITE_COLUMNS, channel_site_rows, flat_rows, pair_columns

    os.makedirs(output_dir, exist_ok=True)
    with open(os.path.join(output_dir, CHANNEL_SITES_CSV), "w", newline="", encoding="utf-8") as fh:
        writer = csv_writer(fh)
        writer.writerow(csv_header(CHANNEL_SITE_COLUMNS))
        writer.writerows(channel_site_rows(payload))
    headers, rows = flat_rows(pair_columns(payload), payload.get("colinking", {}).get("pairs", []))
    with open(os.path.join(output_dir, "links_colinking.csv"), "w", newline="", encoding="utf-8") as fh:
        writer = csv_writer(fh)
        writer.writerow(csv_header(headers))
        writer.writerows(rows)


def write_audience_json(payload: dict, graph_dir: str) -> None:
    """Write data/audience.json from :func:`network.audience_layer.compute_audience`."""
    data_dir = os.path.join(graph_dir, "data")
    os.makedirs(data_dir, exist_ok=True)
    with open(os.path.join(data_dir, "audience.json"), "w") as f:
        f.write(json.dumps(_sanitize_nan_inf(payload), allow_nan=False))


def write_audience_csv(result: "AudienceExport", output_dir: str) -> None:
    """Write one ``audience_<section>.csv`` per Audience section — the page's CSVs, over the export's scope."""
    from network.audience_layer import csv_tables

    os.makedirs(output_dir, exist_ok=True)
    for filename, columns, rows in csv_tables(result):
        with open(os.path.join(output_dir, filename), "w", newline="", encoding="utf-8") as fh:
            writer = csv_writer(fh)
            writer.writerow(columns)
            writer.writerows(rows)


def write_activity_json(payload: dict, graph_dir: str) -> None:
    """Write data/activity.json from :func:`network.activity_layer.compute_activity`."""
    data_dir = os.path.join(graph_dir, "data")
    os.makedirs(data_dir, exist_ok=True)
    with open(os.path.join(data_dir, "activity.json"), "w", encoding="utf-8") as f:
        f.write(json.dumps(_sanitize_nan_inf(payload), allow_nan=False, ensure_ascii=False))


def write_activity_csv(result: "ActivityExport", output_dir: str) -> None:
    """Write ``activity_monthly.csv``, ``activity_reactions.csv`` and ``activity_totals.csv``: the home page's
    charts and cards over the export's scope, every label on a row of its own."""
    from network.activity_layer import TABLES

    os.makedirs(output_dir, exist_ok=True)
    for stem, _sheet in TABLES:
        headers, rows = result.tables[stem]
        with open(os.path.join(output_dir, f"activity_{stem}.csv"), "w", newline="", encoding="utf-8") as fh:
            writer = csv_writer(fh)
            writer.writerow(csv_header(headers))
            writer.writerows(rows)


def write_dominance_csv(payload: dict, output_dir: str) -> None:
    """Write dominance_channels.csv (one row per ranked channel) and dominance_pairs.csv (one row
    per connected pair) next to nodes.csv / edges.csv."""
    from network.dominance import flat_node_rows, flat_pair_rows

    os.makedirs(output_dir, exist_ok=True)
    for filename, (headers, rows) in (
        ("dominance_channels.csv", flat_node_rows(payload)),
        ("dominance_pairs.csv", flat_pair_rows(payload)),
    ):
        with open(os.path.join(output_dir, filename), "w", newline="", encoding="utf-8") as fh:
            writer = csv_writer(fh)
            writer.writerow(csv_header(headers))
            writer.writerows(rows)


_COORDINATION_DATA_DIR = "data_coordination"


def build_coordination_graph_data(
    graph_data: GraphData,
    coord_result: "CoordinationResult",
    positions: dict[str, tuple[float, float]],
) -> GraphData:
    """Serialize the coordination network, reusing the main graph's node dicts.

    Every participating channel is already a node of the main export (the
    coordination query runs over the citation graph's channel set), so its
    fully-enriched node dict — colour, communities, metadata, computed measures
    — is copied verbatim and only the position and the coordination scores are
    added. Each tie is emitted in both directions so the viewer renders and
    lists it as the mutual relation it is; edge colours follow the citation
    map's convention (dimmed average of the endpoint colours).
    """
    node_by_id = {n["id"]: n for n in graph_data["nodes"]}
    out: GraphData = {"nodes": [], "edges": []}
    for node_id in coord_result.node_ids:
        source = node_by_id.get(node_id)
        if source is None:  # defensive: scores for a channel outside the export
            continue
        node = dict(source)
        pos = positions.get(node_id)
        node["x"] = float(pos[0]) if pos is not None else 0.0
        node["y"] = float(pos[1]) if pos is not None else 0.0
        scores = coord_result.node_scores.get(node_id, {})
        node["coordination_strength"] = int(scores.get("strength", 0))
        node["coordination_partners"] = int(scores.get("partners", 0))
        node["coordination_ratio"] = float(scores.get("ratio", 0.0))
        out["nodes"].append(node)

    color_by_id = {n["id"]: n.get("color") or "" for n in out["nodes"]}
    index = 0
    for a, b, n_events in coord_result.edges:
        if a not in color_by_id or b not in color_by_id:
            continue
        avg = rgb_avg(parse_color(color_by_id[a]), parse_color(color_by_id[b]))
        color = ",".join(str(int(c * 0.75)) for c in avg)
        for source, target in ((a, b), (b, a)):
            out["edges"].append(
                {"source": source, "target": target, "weight": float(n_events), "color": color, "id": index}
            )
            index += 1
    return out


def write_coordination_files(
    coord_graph_data: GraphData,
    positions_3d: "dict[str, tuple[float, float, float]] | None",
    measures_labels: list[tuple[str, str]],
    graph_dir: str,
    *,
    communities_data: "dict[str, Any] | None" = None,
    dir_name: str = _COORDINATION_DATA_DIR,
) -> None:
    """Write a coordination data directory (``data_coordination/`` or a per-year sibling).

    Same file contract as ``data/`` (``channel_position.json``,
    ``channel_position_3d.json``, ``channels.json``, ``communities.json``), so
    the standard 2D/3D viewers render it unmodified once ``window.DATA_DIR``
    points here — the 2D viewer needs the first, third and fourth files, the
    3D viewer the last three. ``positions_3d`` is ``None`` when the 3D
    coordination map was not requested; ``channel_position_3d.json`` is then
    skipped, mirroring the main export's optional 3D positions file.
    ``communities_data`` is the strategy payload of the matching citation-graph
    scope (full range or one year), so community colouring and the legend work
    on the coordination map too. ``dir_name`` selects the directory: the
    default full-range ``data_coordination``, or ``data_coordination_<year>``
    for timeline years (the year switcher derives that name from the page's
    base directory).
    """
    data_dir = os.path.join(graph_dir, dir_name)
    os.makedirs(data_dir, exist_ok=True)

    position_payload = {
        "nodes": [{"id": n["id"], "x": n["x"], "y": n["y"]} for n in coord_graph_data["nodes"]],
        "edges": coord_graph_data["edges"],
    }
    with open(os.path.join(data_dir, "channel_position.json"), "w") as f:
        f.write(json.dumps(position_payload))

    if positions_3d is not None:
        nodes_3d = []
        for n in coord_graph_data["nodes"]:
            pos = positions_3d.get(n["id"])
            nodes_3d.append(
                {
                    "id": n["id"],
                    "x": float(pos[0]) if pos is not None else 0.0,
                    "y": float(pos[1]) if pos is not None else 0.0,
                    "z": float(pos[2]) if pos is not None else 0.0,
                }
            )
        with open(os.path.join(data_dir, "channel_position_3d.json"), "w") as f:
            f.write(json.dumps({"nodes": nodes_3d, "edges": coord_graph_data["edges"]}))

    channels_payload = {
        "nodes": coord_graph_data["nodes"],
        "measures": measures_labels,
        "total_pages_count": len(coord_graph_data["nodes"]),
    }
    with open(os.path.join(data_dir, "channels.json"), "w") as f:
        f.write(json.dumps(channels_payload))

    with open(os.path.join(data_dir, "communities.json"), "w") as f:
        f.write(json.dumps(_communities_json_payload(communities_data, coord_graph_data["nodes"])))


COORDINATION_TIES_CSV = "ties.csv"
#: The columns of ``data_coordination/ties.csv`` (:func:`write_coordination_ties_csv`).
COORDINATION_TIE_COLUMNS: tuple[str, ...] = (
    "Channel A ID",
    "Channel A",
    "Label A",
    "Channel B ID",
    "Channel B",
    "Label B",
    "In-step origins",
    "Shared origins",
    "Expected in step",
    "Ratio",
    "p",
)


def write_coordination_ties_csv(
    coord_graph_data: GraphData,
    coord_result: "CoordinationResult",
    graph_dir: str,
    *,
    dir_name: str = _COORDINATION_DATA_DIR,
) -> str:
    """Write the list of the coordination ties (``data_coordination/ties.csv``, or a period's own): one row per
    tie of the map, heaviest first, with the origins the two channels forwarded in step, those they both
    forwarded at any distance, and what chance gives the tie (``network.coordination.CHANCE_RULE``: the in-step
    origins expected, the ratio of the observed ones to them, the p of the count). The chance columns describe
    the ties; the map holds every row of the list. Returns the path.
    """
    node_by_id = {str(node["id"]): node for node in coord_graph_data["nodes"]}

    def who(node_id: str) -> list[Any]:
        node = node_by_id.get(node_id) or {}
        return [int(node_id), node.get("label") or node_id, node.get("organization") or ""]

    data_dir = os.path.join(graph_dir, dir_name)
    os.makedirs(data_dir, exist_ok=True)
    path = os.path.join(data_dir, COORDINATION_TIES_CSV)
    ties = sorted(coord_result.edges, key=lambda tie: (-tie[2], int(tie[0]), int(tie[1])))
    with open(path, "w", newline="", encoding="utf-8") as fh:
        writer = csv_writer(fh)
        writer.writerow(csv_header(COORDINATION_TIE_COLUMNS))
        for a, b, in_step in ties:
            if a not in node_by_id or b not in node_by_id:  # as build_coordination_graph_data: not on the map
                continue
            chance = coord_result.chance.get((a, b))
            figures = [chance.shared, chance.expected, chance.ratio, chance.p] if chance else [None] * 4
            writer.writerow([*who(a), *who(b), in_step, *figures])
    return path


def write_coordination_timeline_json(
    timeline_entries: list[dict],
    graph_dir: str,
    *,
    step: str = "year",
    window_months: int | None = None,
    overlapping: bool = False,
    events: list[dict] | None = None,
) -> None:
    """Write ``data_coordination/timeline.json`` — the coordination map's period switcher.

    Lists only the periods whose coordination network survived the thresholds
    (``has_coordination``), so the switcher never offers a period whose data
    directory does not exist. Same shape as ``data/timeline.json`` (the viewers
    read each period's ``key``, ``label`` and ``has_graph``).
    """
    data_dir = os.path.join(graph_dir, _COORDINATION_DATA_DIR)
    os.makedirs(data_dir, exist_ok=True)
    periods = [
        {
            "key": e["key"],
            "label": e["label"],
            "start": e["start"],
            "end": e["end"],
            "nodes": e.get("coordination_nodes", 0),
            "edges": e.get("coordination_ties", 0),
            "has_graph": True,
        }
        for e in timeline_entries
        if e.get("has_coordination")
    ]
    payload = {
        "step": step,
        "window_months": window_months,
        "overlapping": overlapping,
        "periods": periods,
        "events": events or [],
    }
    with open(os.path.join(data_dir, "timeline.json"), "w") as f:
        f.write(json.dumps(payload))


_DESCRIPTION_META_RE = re.compile(r'(<meta name="description" content=")[^"]*(")')


def write_coordination_pages(
    root_target: str,
    *,
    seo: bool,
    project_title: str = "",
    vertical_layout: bool = False,
    node_count: int = 0,
    tie_count: int = 0,
    strategy_labels: "dict[str, str] | None" = None,
    include_2d: bool = True,
    include_3d: bool = True,
) -> None:
    """Write ``coordination.html`` and/or ``coordination3d.html`` into the export root.

    ``include_2d`` / ``include_3d`` mirror the ``--coordination-2d`` /
    ``--coordination-3d`` output toggles. Each page is the pristine map
    template re-pointed at ``data_coordination/`` via ``window.DATA_DIR``, with
    title, About heading and description reworded for the coordination layer. ``tie_count``
    is the number of *unordered* pairs — the figure quoted in the
    screen-reader summary ("mutual co-forwarding ties"). No extra layouts are
    advertised (FA2 only), so the layout switcher stays hidden; the year
    switcher appears only when ``data_coordination/timeline.json`` exists.
    """
    map_src = _map_src()
    coord_title = f"{project_title} — Coordination" if project_title else "Co-forwarding coordination"
    page_specs = (
        (
            include_2d,
            "graph.html",
            "coordination.html",
            page_description("coordination.html"),
        ),
        (
            include_3d,
            "graph3d.html",
            "coordination3d.html",
            page_description("coordination3d.html"),
        ),
    )
    for included, src_name, dst_name, desc_new in page_specs:
        if not included:
            continue
        src_path = os.path.join(map_src, src_name)
        dst_path = os.path.join(root_target, dst_name)
        try:
            with open(src_path) as f:
                content = f.read()
        except OSError as e:
            logger.warning("Could not read map template %s: %s", src_path, e)
            continue
        # The structural map's description, whatever its wording, becomes the coordination map's.
        description = _html.escape(desc_new)
        content = _DESCRIPTION_META_RE.sub(lambda m, d=description: f"{m.group(1)}{d}{m.group(2)}", content)
        content = content.replace("</strong> ties between them", "</strong> mutual co-forwarding ties between them")
        with open(dst_path, "w") as f:
            f.write(content)
        _patch_html_file(
            dst_path,
            seo,
            project_title,
            vertical_layout=vertical_layout,
            extra_layouts=[],
            extra_layouts_3d=[],
            node_count=node_count,
            edge_count=tie_count,
            strategy_labels=strategy_labels,
            data_dir=f"{_COORDINATION_DATA_DIR}/",
            page_name=MAP_PAGE_NAMES[dst_name],
            about_title=coord_title,
        )


def copy_channel_media(channel_qs: QuerySet[Channel], root_target: str) -> None:
    for username, telegram_id in channel_qs.values_list("username", "telegram_id"):
        channel_dir = username or str(telegram_id)
        src = os.path.join(settings.MEDIA_ROOT, "channels", channel_dir, "profile")
        dst = os.path.join(root_target, "media", "channels", channel_dir, "profile")
        try:
            shutil.copytree(src, dst, dirs_exist_ok=True)
        except FileNotFoundError:
            pass
        except OSError as e:
            logger.warning("Could not copy media for channel %s: %s", channel_dir, e)
