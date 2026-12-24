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
