"""The documentation holds together: every page is in the index, ends the same way, and its links lead somewhere.

``docs/README.md`` is the index a reader starts from, grouped by what they want to do; a page that is not listed
there is found by nobody. Every other page ends with one footer (:data:`FOOTER`), which leads back to the index
and to the three pages a newcomer needs. The relative links of ``README.md``, ``CHANGELOG.md`` and the pages are
followed: the file exists, and a ``#fragment`` is a heading of it, slugged as GitHub does.
"""

import re
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase

ROOT = Path(settings.BASE_DIR)
DOCS = ROOT / "docs"
INDEX = DOCS / "README.md"
FOOTER = (
    "← [Pulpit](../README.md) · [Documentation](README.md) · [Getting started](getting-started.md)"
    " · [Your first map](first-map.md) · [Workflow](workflow.md)"
)

_MARKDOWN_LINK = re.compile(r"\]\(([^)\s]+)\)")
_HTML_LINK = re.compile(r'(?:src|href)="([^"]+)"')
_HEADING = re.compile(r"#{1,6}\s+(.*?)\s*$")
_EXTERNAL = re.compile(r"[a-z][a-z0-9+.-]*:|//")


def _prose(path: Path) -> list[tuple[int, str]]:
    """The numbered lines of *path* outside its fenced code blocks."""
    lines, fenced = [], False
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if line.startswith("```"):
            fenced = not fenced
        elif not fenced:
            lines.append((number, line))
    return lines


def slug(heading: str) -> str:
    """The fragment GitHub gives a heading: lower case, punctuation dropped, each space a hyphen."""
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", heading).strip().lower()
    return re.sub(r"[^\w\- ]", "", text).replace(" ", "-")


def fragments(path: Path) -> set[str]:
    """Every fragment a link may name in *path*; a repeated heading takes ``-1``, ``-2``, … as on GitHub."""
    found: set[str] = set()
    seen: dict[str, int] = {}
    for _, line in _prose(path):
        heading = _HEADING.match(line)
        if heading:
            name = slug(heading.group(1))
            found.add(f"{name}-{seen[name]}" if name in seen else name)
            seen[name] = seen.get(name, 0) + 1
    return found


def _pages() -> list[Path]:
    return sorted(DOCS.glob("*.md"))


class DocumentationTests(SimpleTestCase):
    def test_slug_follows_github(self):
        self.assertEqual(slug("Step 3 — Collect messages"), "step-3--collect-messages")
        self.assertEqual(slug("Channel detail — `/channel/<id>/`"), "channel-detail--channelid")
        self.assertEqual(slug("Where a crawl's time goes"), "where-a-crawls-time-goes")
        self.assertEqual(slug("See [the index](README.md)"), "see-the-index")

    def test_every_page_is_in_the_index(self):
        listed = {url.partition("#")[0] for _, line in _prose(INDEX) for url in _MARKDOWN_LINK.findall(line)}
        missing = [page.name for page in _pages() if page != INDEX and page.name not in listed]
        self.assertEqual(missing, [], "Give each of these pages a line in docs/README.md, under the group it fits.")

    def test_every_page_ends_with_the_footer(self):
        without = [page.name for page in _pages() if page != INDEX and FOOTER not in page.read_text(encoding="utf-8")]
        self.assertEqual(without, [], f"End each of these pages as the others end: {FOOTER}")

    def test_relative_links_lead_somewhere(self):
        known: dict[Path, set[str]] = {}
        broken = []
        for source in (ROOT / "README.md", ROOT / "CHANGELOG.md", *_pages()):
            for number, line in _prose(source):
                for url in _MARKDOWN_LINK.findall(line) + _HTML_LINK.findall(line):
                    if _EXTERNAL.match(url):
                        continue
                    path, _, fragment = url.partition("#")
                    target = (source.parent / path).resolve() if path else source
                    where = f"{source.relative_to(ROOT)}:{number}: {url}"
                    if not target.exists():
                        broken.append(f"{where} (no such file)")
                    elif fragment and target.suffix == ".md":
                        if target not in known:
                            known[target] = fragments(target)
                        if fragment not in known[target]:
                            broken.append(f"{where} (no such heading)")
        self.assertEqual(broken, [])
