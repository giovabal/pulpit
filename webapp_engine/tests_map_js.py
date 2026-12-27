"""Checks on the scripts' source: a value read from the data is never written into markup as it is.

There is no browser in the test suite, so these read the files. They cover the places where a name anyone
may type (a label group's) or a value of an export's data files (which, for a compared analysis, may come
from someone else) is put into an HTML string, and what keeps the two maps answering at once on a large network.
"""

import json
import re
from pathlib import Path

from django.test import SimpleTestCase

ROOT = Path(__file__).resolve().parent.parent
MAP_JS = ROOT / "webapp_engine" / "map" / "js"
SIGMA = ROOT / "webapp_engine" / "static" / "vendor" / "sigma"


def _source(path: Path) -> str:
    return path.read_text(encoding="utf-8")


class ValuesInMarkupTests(SimpleTestCase):
    def test_every_option_built_from_a_value_escapes_it(self) -> None:
        # '<option value="' + key + '">' with a strategy, measure or layout key straight from the data.
        unescaped = re.compile(r"""'<option value="' \+ (?!escHtml\()""")
        for name in ("graph.js", "graph3d.js"):
            for number, line in enumerate(_source(MAP_JS / name).splitlines(), 1):
                self.assertIsNone(unescaped.search(line), f"{name}:{number}: {line.strip()}")

    def test_the_strategy_selector_escapes_the_label_groups_name(self) -> None:
        for name in ("graph.js", "graph3d.js"):
            self.assertIn("escHtml(strategy_label(s))", _source(MAP_JS / name), name)

    def test_a_colour_from_the_data_is_escaped_in_a_style_attribute(self) -> None:
        raw_colour = re.compile(r"""style="color: ?' \+ (?!escHtml\()(?!color \+)""")
        for name in ("graph.js", "graph3d.js"):
            source = _source(MAP_JS / name)
            for number, line in enumerate(source.splitlines(), 1):
                if 'style="color' not in line:
                    continue
                self.assertIsNone(raw_colour.search(line), f"{name}:{number}: {line.strip()}")
                if "' + color + '" in line:
                    # The one place a bare `color` stands is after `var color = escHtml(group.color)`.
                    self.assertIn("var color = escHtml(group.color);", source, name)

    def test_a_link_from_the_data_is_followed_only_as_a_web_address(self) -> None:
        self.assertIn("export function webUrl(url)", _source(MAP_JS / "utils.js"))
        whole_url = re.compile(r"\.href = (?:node|ch)\.url\b")
        for name in ("channel_table.js", "community_table.js", "community_alluvial.js"):
            self.assertIsNone(whole_url.search(_source(MAP_JS / name)), name)

    def test_the_operations_chip_sets_its_label_as_an_attribute(self) -> None:
        source = _source(ROOT / "runner" / "static" / "runner" / "js" / "token_builder.js")
        self.assertNotIn("""aria-label="Remove ' +""", source)
        self.assertIn('setAttribute("aria-label", "Remove " + meta.label)', source)


class Map2dCostTests(SimpleTestCase):
    """What keeps a control of the 2D map from costing a pass of sigma over every channel and every edge."""

    def setUp(self) -> None:
        self.source = _source(MAP_JS / "graph.js")

    def _function(self, name: str) -> str:
        start = self.source.index(f"\nfunction {name}(")
        return self.source[start : self.source.index("\n}\n", start)]

    def test_no_attribute_is_set_item_by_item(self) -> None:
        # Each of these is an event on the graph, which sigma answers by reading that item again: a change of
        # colouring made three per edge, and took a second on 75,000 edges.
        for call in (
            "setEdgeAttribute(",
            "mergeEdgeAttributes(",
            "updateEdgeAttribute(",
            "replaceEdgeAttributes(",
            "setNodeAttribute(",
            "mergeNodeAttributes(",
            "updateNodeAttribute(",
            "replaceNodeAttributes(",
            "removeEdgeAttribute(",
            "removeNodeAttribute(",
            "updateEdgeAttributes(",
            "updateNodeAttributes(",
            "dropNode(",
            "dropEdge(",
            "clearEdges(",
        ):
            self.assertNotIn(call, self.source, call)

    def test_a_graph_is_built_away_from_sigma_and_handed_over_whole(self) -> None:
        # Added to the graph sigma listens to, every channel and every edge is an event and a redraw of its own.
        installed = self._function("install_graph")
        for call in (".addNode(", ".addEdge("):
            self.assertEqual(self.source.count(call), 1, call)
            self.assertIn("next" + call, installed)
        self.assertIn("var next = new Graph(", installed)
        self.assertEqual(self.source.count("sigma_instance.setGraph("), 1)
        self.assertLess(installed.index("next.addEdge("), installed.index("sigma_instance.setGraph(next);"))

    def test_one_function_writes_the_edges(self) -> None:
        painter = self._function("paint_edges")
        self.assertIn("ints[edge_position[i] * stride + offset] = edge_rgba[i];", painter)
        self.assertIn("program.invalidateBuffers();", painter)
        self.assertEqual(self.source.count("invalidateBuffers();"), 1)
        self.assertEqual(self.source.count("texture.updateEdge("), 1)
        self.assertIn("texture.updateEdge(", painter)
        # Sigma's own way, for a sigma that is not laid out as expected: one event for all the edges.
        self.assertEqual(self.source.count("updateEachEdgeAttributes("), 1)
        self.assertIn("graph.updateEachEdgeAttributes(", self._function("paint_edges_by_attribute"))
        # Sigma rewrites its buffers when it places the edges again: they are painted over before that frame,
        # and only then (a pass that moved the channels alone leaves the buffer as paint_edges left it).
        start = self.source.index("sigma_instance.on('afterProcess', function() {")
        handler = self.source[start : self.source.index("\n});\n", start)]
        self.assertIn("program.bufferGeneration === edges_painted_generation) return;", handler)
        self.assertLess(handler.index("map_edges();"), handler.index("paint_edges(true, true);"))
        self.assertIn("edges_painted_generation = program.bufferGeneration;", painter)

    def test_the_direct_writes_can_be_switched_off_and_check_what_they_rely_on(self) -> None:
        self.assertIn("\nvar EDGE_WRITES_DIRECT = true;", self.source)
        access = self._function("direct_edge_access")
        self.assertIn("if (!EDGE_WRITES_DIRECT) return null;", access)
        for name in ("edgeProgram", "edgeDataTexture", "edgePositions", "edgeData", "bufferGeneration", "ATTRIBUTES"):
            self.assertIn(name, access)
        self.assertIn("if (!edge_access) {", self._function("paint_edges"))

    def test_the_vendored_sigma_keeps_its_edges_where_the_map_writes_them(self) -> None:
        # The fields are sigma's own, not its interface: read in the source of this version. A new version is
        # read again (.claude/rules/map-2d.md) before this number changes.
        lock = json.loads(_source(ROOT / "vendor.lock.json"))
        self.assertEqual(lock["npm"]["sigma"]["version"], "4.1.3")
        built = "".join(_source(path) for path in sorted(SIGMA.glob("*.js")))
        for name in (
            "edgeProgram",
            "edgeDataTexture",
            "edgePositions",
            "bufferGeneration",
            "invalidateBuffers",
            "resolveEdgeIds",
            "a_color",
            "updateEdge(",
            "getIndex(",
            "labelRenderedSizeThreshold",
        ):
            self.assertIn(name, built, name)

    def test_no_style_is_computed_by_a_function(self) -> None:
        # Sigma evaluates a style that has a function again for every item when the pointer enters or leaves a
        # channel and when the camera starts or stops moving.
        start = self.source.index("\n    styles: {")
        styles = self.source[start : self.source.index("\n});\n", start)]
        self.assertIn("borderColor: { attribute: 'ringColor'", styles)
        self.assertNotIn("function", styles)
        self.assertNotIn("=>", styles)

    def test_sigma_is_told_which_channels_changed(self) -> None:
        # A refresh with no list indexes and reads the whole graph again; so does a change of setting.
        refreshes = re.findall(r"sigma_instance\.refresh\(([^\n]*)", self.source)
        self.assertEqual(len(refreshes), 3)
        for arguments in refreshes:
            self.assertTrue(arguments.startswith("{ partialGraph: { nodes: "), arguments)
        self.assertEqual(self.source.count("sigma_instance.setSetting("), 1)
        self.assertIn("sigma_instance.setSetting(", self._function("set_label_threshold"))

    def test_a_selection_writes_only_the_channels_whose_state_changes(self) -> None:
        dimming = self._function("set_dimming")
        self.assertIn("if (node_dim[i] === dim && !(dim && refade)) continue;", dimming)
        self.assertIn("refresh_nodes(changed, false);", dimming)
        self.assertIn("paint_edges(false);", dimming)
        self.assertIn("set_dimming(kept);", self._function("select_node"))

    def test_the_periods_are_read_ahead_only_on_a_small_map(self) -> None:
        self.assertRegex(self.source, r"\nvar PRELOAD_MAX_CHANNELS = \d+;")
        self.assertIn("periods_on_demand = pos.ids.length > PRELOAD_MAX_CHANNELS;", self.source)
        self.assertIn("if (!periods_on_demand) return;", self._function("trim_period_cache"))
        # Each file of a period is asked for once, and the positions are kept as typed arrays.
        files = self._function("period_files")
        self.assertIn("fetchJson(data_dir + 'channel_position.json').then(compact_positions)", files)
        self.assertEqual(self.source.count("'channels.json'"), 1)
        self.assertEqual(self.source.count("'communities.json'"), 1)

    def test_what_arrives_for_a_period_no_longer_on_show_is_dropped(self) -> None:
        # On a large map a period is read when it is asked for, so the reader can ask for another meanwhile.
        self.assertIn("if (serial === transition_serial) animate_year_transition(", self._function("reload_graph"))
        accessory = self._function("load_accessory")
        self.assertLess(
            accessory.index("if (data_dir !== current_data_dir) return;"),
            accessory.index("_apply_accessory(results[0]"),
        )
        self.assertIn("if (period_fetches[data_dir] !== files) return;", self._function("preload_year"))
        # No channel is selected on the period before while the next one is being read.
        self.assertIn("if (animation_frame_id || !graph_loaded || !graph.hasNode(nodeId)) return false;", self.source)

    def test_the_order_n_and_p_walk_is_kept_until_what_it_depends_on_changes(self) -> None:
        ranked = self._function("ranked_nodes")
        self.assertIn("var key = metric + '|' + current_data_dir + '|' + graph.order;", ranked)
        # Not kept while a period is being put on the map: its channels still carry the period before's figures.
        self.assertIn("var settled = graph_loaded && accessory_loaded;", ranked)
        self.assertIn("if (rank_cache.key !== key || !rank_cache.settled) {", ranked)

    def test_every_edge_is_drawn(self) -> None:
        # Nothing thins or hides the edges of a large map: what that would buy is in the note, for the maintainer.
        self.assertNotIn("hidden", self._function("paint_edges"))
        self.assertNotIn("visibility", self._function("install_graph"))


class Map3dCostTests(SimpleTestCase):
    """What keeps the 3D map's cost per frame independent of the number of channels."""

    def setUp(self) -> None:
        self.source = _source(MAP_JS / "graph3d.js")

    def _function(self, name: str) -> str:
        start = self.source.index(f"\nfunction {name}(")
        return self.source[start : self.source.index("\n}\n", start)]

    def test_the_channels_are_instances_of_one_mesh(self) -> None:
        # A mesh or a material per channel is a draw call per channel: 20,000 of them took a second a frame.
        self.assertNotIn("new THREE.Mesh(", self.source)
        self.assertEqual(self.source.count("new THREE.MeshLambertMaterial("), 1)
        self.assertEqual(self.source.count("new THREE.InstancedMesh("), 2, "the channels and the arrowheads")
        # Nor is the pointer tested against a mesh per channel.
        self.assertNotIn("intersectObjects", self.source)

    def test_the_page_holds_a_bounded_number_of_labels(self) -> None:
        self.assertRegex(self.source, r"\nvar LABEL_MAX_DOM = \d+;")
        self.assertEqual(self.source.count("new CSS2DObject("), 1)
        self.assertIn("new CSS2DObject(", self._function("_set_labels"))
        chosen = self._function("select_labels")
        self.assertIn("i < count && shown.length < LABEL_MAX_DOM;", chosen)
        self.assertIn("_set_labels(shown);", chosen)

    def test_a_frame_is_drawn_only_when_something_changed(self) -> None:
        drawn = re.findall(r"(?<!label_)renderer\.render\(", self.source)
        self.assertEqual(len(drawn), 1, "one place draws, render_frame")
        frame = self._function("render_frame")
        self.assertLess(frame.index("if (draw_pending) {"), frame.index("renderer.render(scene, camera);"))
        # The frame asks for the next one only while the camera has not rested or its damping may still move it.
        self.assertEqual(frame.count("requestAnimationFrame(render_frame)"), 1)
        self.assertIn("if ((coast_frames > 0 || !camera_at_rest) && frame_id === null)", frame)

    def test_the_pixel_ratio_is_capped(self) -> None:
        self.assertRegex(self.source, r"\nvar MAX_PIXEL_RATIO = \d+;")
        self.assertIn("renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, MAX_PIXEL_RATIO));", self.source)

    def test_every_edge_is_drawn_unless_the_maintainer_says_otherwise(self) -> None:
        # Hiding the edges while the camera moves is there to be switched on, and is off.
        self.assertIn("\nvar EDGES_REST_ONLY_ABOVE = Infinity;", self.source)

    def test_a_selection_is_announced_and_the_canvas_takes_the_keyboard(self) -> None:
        self.assertIn("window.PulpitA11y.announce(text)", self.source)
        selection = self._function("select_node")
        self.assertIn("selection_announcement = shown.label + ' selected.", selection)
        self.assertIn("announce(selection_announcement);", selection)
        keyboard = self._function("init_canvas_keyboard")
        for line in ("canvas.tabIndex = 0;", "canvas.setAttribute('aria-label', CANVAS_LABEL);"):
            self.assertIn(line, keyboard)
        # A channel in a list is a button that selects it, as on the 2D map, not a link to nowhere.
        self.assertIn('<button type="button" class="node-link"', self._function("node_anchor"))
        self.assertNotIn('href="#"', self.source)
        # The panel's own link is hidden when the channel has no handle, and its picture is decorative.
        panel = self._function("show_node_info")
        self.assertIn("url_el.hidden = !key;", panel)
        self.assertIn("alt=''", panel)
