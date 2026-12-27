"""Checks on the source of the export's tables: the shared sort, the window of rows and the filter box.

There is no browser in the test suite, so these read the files, as `tests_map_js` does. What they hold in
place is what a browser cannot be asked here: that a page script does not go round the shared code, and that
the fixed values a reader sees the effect of stay named and explained.
"""

import re
from pathlib import Path

from django.test import SimpleTestCase

ROOT = Path(__file__).resolve().parent.parent
MAP = ROOT / "webapp_engine" / "map"
TEMPLATES = ROOT / "network" / "templates" / "network"


def _source(path: Path) -> str:
    return path.read_text(encoding="utf-8")


class SharedSortTests(SimpleTestCase):
    def setUp(self) -> None:
        self.sort = _source(MAP / "js" / "tables_sort.js")

    def test_the_fixed_values_are_named_and_explained(self) -> None:
        for name in ("WINDOW_ROWS", "WINDOW_OVERSCAN", "ROW_HEIGHT_GUESS", "SIZER_CANDIDATES", "FILTER_ANNOUNCE_MS"):
            declared = re.search(rf"((?:^//[^\n]*\n)+)var {name} = \d+;", self.sort, re.MULTILINE)
            self.assertIsNotNone(declared, f"{name} is not a constant with a comment above it")
        # The threshold's comment gives the measurement it comes from.
        threshold = re.search(r"((?:^//[^\n]*\n)+)var WINDOW_ROWS = (\d+);", self.sort, re.MULTILINE)
        self.assertIn("Measured", threshold.group(1))
        self.assertEqual(threshold.group(2), "1000")

    def test_text_is_ordered_as_it_was(self) -> None:
        # The order of localeCompare(…, "en", {numeric, sensitivity: "base"}), from one collator.
        collator = re.search(r"new Intl\.Collator\(([^)]*)\)", self.sort)
        self.assertIsNotNone(collator)
        for part in ('"en"', "numeric: true", 'sensitivity: "base"'):
            self.assertIn(part, collator.group(1))
        self.assertNotIn(".localeCompare(", self.sort)

    def test_a_sort_moves_the_rows_in_one_pass(self) -> None:
        # Not one appendChild on the table per row: the rows go back through a fragment.
        body = self.sort[self.sort.index("function sortRows(") :]
        body = body[: body.index("\n}\n")]
        self.assertIn("createDocumentFragment", body)

    def test_a_windowed_table_says_how_many_rows_it_has(self) -> None:
        for attribute in ("aria-rowcount", "aria-rowindex"):
            self.assertIn(attribute, self.sort)

    def test_a_windowed_table_is_printed_whole(self) -> None:
        for event in ("beforeprint", "afterprint"):
            self.assertIn(f'"{event}"', self.sort)
        css = _source(MAP / "css" / "tables.css")
        printed = css[css.index("@media print") :]
        self.assertIn("max-height: none", printed)

    def test_the_filter_box_is_labelled_and_announced(self) -> None:
        self.assertIn('setAttribute("role", "search")', self.sort)
        self.assertRegex(self.sort, r"label\.htmlFor = ")
        self.assertIn("PulpitA11y.announce", self.sort)

    def test_no_name_from_any_data_is_written_as_markup(self) -> None:
        # The shared code moves rows and copies cells; it builds no markup from a string.
        self.assertNotRegex(self.sort, r"\.innerHTML\s*=\s*[^\"';]*\+")


class PagesUseTheSharedCodeTests(SimpleTestCase):
    def test_the_channel_table_builds_only_the_rows_it_shows(self) -> None:
        source = _source(MAP / "js" / "channel_table.js")
        self.assertIn("window.PulpitTables.setRows(", source)
        for key in ("count:", "renderRow:", "cells:", "sortValue:"):
            self.assertIn(key, source)
        self.assertIn("initSortableTables()", source)

    def test_no_page_script_sorts_a_table_by_itself(self) -> None:
        # A script that moved rows on a heading's click would leave a windowed table half sorted.
        for path in sorted((MAP / "js").glob("*.js")):
            if path.name == "tables_sort.js":
                continue
            self.assertNotIn("data-sort-direction", _source(path), path.name)

    def test_every_sortable_table_is_in_a_scrolling_wrapper_or_small(self) -> None:
        # Only a table inside a .table-responsive can be windowed; the templates' own sortable tables are.
        opening = re.compile(r"<table\b[^>]*\bsortable\b[^>]*>")
        for path in sorted(TEMPLATES.glob("*.html")):
            source = _source(path)
            for match in opening.finditer(source):
                before = source[: match.start()]
                self.assertGreater(
                    before.rfind("table-responsive"), before.rfind("</div>") - 400, f"{path.name}: {match.group(0)}"
                )

    def test_the_filter_attribute_holds_a_known_value(self) -> None:
        values: dict[str, set[str]] = {}
        for path in sorted(TEMPLATES.glob("*.html")):
            for value in re.findall(r'data-row-filter="([^"]*)"', _source(path)):
                values.setdefault(path.name, set()).add(value)
        self.assertEqual(values.get("channel_table.html"), {"always"})
        # A page with its own search or row filter does not get a second box.
        for name in ("boundary.html", "links.html", "dominance.html"):
            self.assertEqual(values.get(name), {"own"}, name)
        self.assertLessEqual(set().union(*values.values()), {"always", "own"})

    def test_a_sort_button_is_a_large_enough_target(self) -> None:
        # The heading hands its padding to the button: the target is the cell (WCAG 2.2, 2.5.8).
        css = _source(MAP / "css" / "tables.css")
        self.assertRegex(css, r"\.table thead th\.th-sortable \{\s*padding: 0;")
        self.assertRegex(css, r"th\.th-sortable \.th-sort-btn \{\s*padding: 0\.35rem 0\.65rem;")
