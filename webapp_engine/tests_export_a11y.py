"""Checks on the export's pages for a reader with a phone, a keyboard or a screen reader.

There is no browser in the test suite, so these read the files: what a browser check found once (a page that
cannot be zoomed, a map the keyboard cannot reach, a list a screen reader reads as loose links) is pinned here
where it is written.
"""

import re
from pathlib import Path

from django.test import SimpleTestCase

ROOT = Path(__file__).resolve().parent.parent
MAP = ROOT / "webapp_engine" / "map"
WEBAPP_STATIC = ROOT / "webapp" / "static" / "webapp"
MAP_PAGES = ("graph.html", "graph3d.html")


def _source(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _function(source: str, name: str) -> str:
    """The text of a top-level function of a script."""
    start = source.index(f"\nfunction {name}(")
    return source[start : source.index("\n}\n", start)]


class MapPagesOnAPhoneTests(SimpleTestCase):
    def test_the_page_can_be_zoomed(self) -> None:
        # WCAG 1.4.4: a viewport that forbids zooming locks out a reader who needs larger text.
        for name in MAP_PAGES:
            viewport = re.search(r'<meta name="viewport" content="([^"]*)"', _source(MAP / name))
            self.assertIsNotNone(viewport, name)
            self.assertNotIn("user-scalable", viewport.group(1), name)
            self.assertNotIn("maximum-scale", viewport.group(1), name)

    def test_two_fingers_on_the_map_zoom_the_map(self) -> None:
        # The map's own gestures, not the page's: without this a pinch on the canvas zooms the whole page.
        css = _source(MAP / "css" / "graph.css")
        rule = re.search(r"\.sigma-expand,\s*#canvas-container\s*\{[^}]*\}", css)
        self.assertIsNotNone(rule)
        self.assertIn("touch-action: none", rule.group(0))

    def test_the_controls_and_the_panel_share_the_dock(self) -> None:
        # On a phone the dock is the bottom of the screen; the panel must be inside it to sit above the controls.
        for name in MAP_PAGES:
            page = _source(MAP / name)
            dock = page.index('<div id="map-dock">')
            end = page.index("</aside>", dock)
            self.assertLess(dock, page.index('<nav id="menu_container"'), name)
            self.assertLess(page.index('<aside id="infobar"'), end, name)
        self.assertIn("#map-dock", _source(MAP / "css" / "graph.css"))

    def test_small_targets_have_a_floor(self) -> None:
        # WCAG 2.2, 2.5.8: 24 CSS pixels; the main controls take 44 on a small screen.
        css = _source(MAP / "css" / "graph.css")
        self.assertIn("--c-target-min: 24px", css)
        self.assertIn("--c-target-touch: 44px", css)
        self.assertIn("min-height: 24px", _source(MAP / "css" / "site.css"))


class MapPagesStructureTests(SimpleTestCase):
    def test_one_heading_one_main_and_a_skip_link_to_the_map(self) -> None:
        for name, target in (("graph.html", "sigma-canvas"), ("graph3d.html", "canvas-container")):
            page = _source(MAP / name)
            self.assertEqual(len(re.findall(r"<h1[ >]", page)), 1, name)
            self.assertEqual(len(re.findall(r"<main[ >]", page)), 1, name)
            self.assertIn('<html lang="en">', page, name)
            self.assertIn(f'<a class="skip-link sr-only-focusable" href="#{target}">', page, name)
            self.assertIn(f'id="{target}"', page, name)

    def test_the_pages_carry_the_live_regions(self) -> None:
        # In the page from the start: a region added at the moment of the first message is not always read.
        for name in MAP_PAGES:
            page = _source(MAP / name)
            self.assertIn('id="a11y-live-polite" class="sr-only" aria-live="polite"', page, name)
            self.assertIn('id="a11y-live-assertive" class="sr-only" aria-live="assertive"', page, name)
            self.assertLess(page.index('src="js/a11y.js"'), page.index('type="module" src="js/graph'), name)

    def test_the_2d_map_takes_the_keyboard_with_a_name_and_its_keys(self) -> None:
        canvas = re.search(r'<div class="sigma-expand" id="sigma-canvas"[^>]*>', _source(MAP / "graph.html")).group(0)
        for attribute in (
            'tabindex="0"',
            'role="application"',
            'aria-labelledby="map-title"',
            'aria-describedby="map-keys"',
        ):
            self.assertIn(attribute, canvas)
        self.assertIn('<p id="map-keys"', _source(MAP / "graph.html"))

    def test_the_neighbour_lists_are_named_lists(self) -> None:
        for name in MAP_PAGES:
            page = _source(MAP / name)
            for list_id, heading in (
                ("node_mutual_list", "headingOne"),
                ("node_in_list", "headingTwo"),
                ("node_out_list", "headingThree"),
            ):
                self.assertRegex(page, rf'<ul id="{list_id}"[^>]*role="list"[^>]*aria-labelledby="{heading}"', name)

    def test_the_loading_notice_leaves_the_focus_at_the_top_of_the_page(self) -> None:
        # A dialog that takes the focus and then goes leaves the first Tab at the end of the page.
        for name in MAP_PAGES:
            self.assertRegex(_source(MAP / name), r'id="loading_modal"[^>]*data-bs-focus="false"', name)

    def test_the_search_field_and_the_close_button_are_named(self) -> None:
        for name in MAP_PAGES:
            page = _source(MAP / name)
            self.assertRegex(page, r'<input id="search_input" type="search"[^>]*aria-label="[^"]+"', name)
            self.assertRegex(page, r'class="infobar-toggle infobar-close" aria-label="[^"]+"', name)


class Map2dKeyboardTests(SimpleTestCase):
    def setUp(self) -> None:
        self.source = _source(MAP / "js" / "graph.js")

    def test_the_map_answers_its_keys(self) -> None:
        keys = _function(self.source, "map_keydown")
        for key in ("'ArrowLeft'", "'ArrowUp'", "'+'", "'-'", "'0'", "'n'", "'p'", "'Home'", "'End'", "'Enter'", "'/'"):
            self.assertIn(key, keys, key)
        # A key pressed with Ctrl or Alt is the browser's or the screen reader's, never the map's.
        self.assertRegex(keys, r"event\.(ctrlKey|altKey|metaKey)")
        self.assertIn("addEventListener('keydown', map_keydown)", self.source)

    def test_a_selection_is_announced_however_it_was_made(self) -> None:
        self.assertIn("window.PulpitA11y.announce", _function(self.source, "announce"))
        self.assertIn("announce(", _function(self.source, "announce_selection"))
        # The click on the map, the keyboard and the panel's lists, the search.
        self.assertGreaterEqual(self.source.count("announce_selection("), 4)
        self.assertIn("announce_selection(", _function(self.source, "choose_node"))

    def test_a_channel_in_a_list_is_a_button(self) -> None:
        anchor = _function(self.source, "get_anchor")
        self.assertIn('<button type="button" class="node-link" data-node-id="', anchor)
        self.assertNotIn('href="#"', anchor)
        # The colour says the group to the eye; the name says it to a screen reader.
        self.assertIn('class="sr-only"', anchor)

    def test_closing_the_panel_gives_the_focus_back_to_the_map(self) -> None:
        close = _function(self.source, "close_panel")
        self.assertIn(".focus()", close)
        self.assertIn("announce(", close)

    def test_reduced_motion_cuts_the_transitions(self) -> None:
        self.assertIn("(prefers-reduced-motion: reduce)", self.source)
        self.assertIn("reduce_motion", _function(self.source, "motion_ms"))
        self.assertGreaterEqual(self.source.count("motion_ms("), 3)
        self.assertIn("@media (prefers-reduced-motion: reduce)", _source(MAP / "css" / "graph.css"))
        self.assertIn("@media (prefers-reduced-motion: reduce)", _source(MAP / "css" / "a11y.css"))


class SharedHelpersTests(SimpleTestCase):
    def test_the_two_copies_of_the_helpers_offer_the_same_functions(self) -> None:
        # The export's copy and the web app's: a page written against one must run with the other.
        api = re.compile(r"global\.PulpitA11y = \{(.*?)\};", re.DOTALL)
        names = []
        for path in (MAP / "js" / "a11y.js", WEBAPP_STATIC / "js" / "a11y.js"):
            block = api.search(_source(path))
            self.assertIsNotNone(block, path)
            names.append(sorted(re.findall(r"^\s*(\w+):", block.group(1), re.MULTILINE)))
        self.assertEqual(names[0], names[1])
        self.assertIn("announce", names[0])
        self.assertIn("prefersReducedMotion", names[0])
        self.assertIn("rovingGrid", names[0])

    def test_a_matrix_is_a_grid_of_rows_with_one_tab_stop(self) -> None:
        # A gridcell outside a row is not read as a cell, and a Tab stop per cell (tens of thousands) leaves a
        # keyboard no way past the matrix.
        for name, group in (("equivalence_matrix.js", "rectG"), ("consensus_matrix.js", "circleG")):
            script = _source(MAP / "js" / name)
            self.assertIn('setAttribute("role", "grid")', script, name)
            self.assertIn(f'{group}.setAttribute("role", "rowgroup")', script, name)
            self.assertIn('rowG.setAttribute("role", "row")', script, name)
            self.assertIn(f"window.PulpitA11y.rovingGrid({group}, cellSize)", script, name)
        helper = _source(MAP / "js" / "a11y.js")
        self.assertIn('cells[i].setAttribute("tabindex", "-1")', helper)
        for key in ('"ArrowLeft"', '"ArrowDown"', '"Home"', '"End"'):
            self.assertIn(key, helper)

    def test_a_scroll_box_without_a_control_takes_the_keyboard(self) -> None:
        page = _source(MAP / "js" / "page.js")
        self.assertIn('"data-scroll-region"', page)
        self.assertIn('setAttribute("tabindex", "0")', page)
        self.assertIn('setAttribute("aria-label"', page)

    def test_the_focus_indicator_is_put_back_on_the_library_controls(self) -> None:
        css = _source(MAP / "css" / "a11y.css")
        self.assertIn("--focus-ring:", css)
        for selector in (".btn:focus-visible", ".form-control:focus-visible", ".dropdown-item:focus-visible"):
            self.assertIn(selector, css)
        # A page's own "outline: none" on a focused control does not win.
        self.assertRegex(css, r"button:focus-visible,[^{]*\{\s*outline: 2px solid var\(--focus-ring\) !important;")
