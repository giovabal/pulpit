"""Checks on the scripts' source: a value read from the data is never written into markup as it is.

There is no browser in the test suite, so these read the files. They cover the places where a name anyone
may type (a label group's) or a value of an export's data files (which, for a compared analysis, may come
from someone else) is put into an HTML string.
"""

import re
from pathlib import Path

from django.test import SimpleTestCase

ROOT = Path(__file__).resolve().parent.parent
MAP_JS = ROOT / "webapp_engine" / "map" / "js"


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
