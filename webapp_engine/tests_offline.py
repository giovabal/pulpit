"""No page asks another host for anything: an export opens with the network off, and so does the web app.

There is no browser in the test suite, so these read the files. The rule they hold:

- **What a page loads is local.** A page *loads* the address of a ``<script src>``, of a ``<link>`` that brings
  something in (a stylesheet, an icon, a preload: :data:`LOADING_RELS`), of an ``<img>``, ``<source>``,
  ``<video>``, ``<audio>``, ``<track>``, ``<iframe>``, ``<embed>``, ``<object>`` or image button, every address
  of an import map, every ``url()`` and ``@import`` of a stylesheet, and every module a script imports. None
  of them names a host (``http://``, ``https://`` or ``//host``).
- **What a page links to is free.** The address of an ``<a>``, of a form, of a ``<link rel="canonical">`` or
  of metadata is where a reader may choose to go: the repository, the documentation, a channel on Telegram.
  So that a script cannot bring a host back in unnoticed, every absolute address written in a first-party
  page, script or stylesheet is on a host of :data:`LINK_HOSTS`, none of which serves a script, a style, a
  font or an image.
- **Every local file named exists** in what an export copies (``exporter.SHARED_ASSETS`` and ``vendor/``),
  or, for the web app, among its static files.

The libraries themselves (``webapp_engine/static/vendor/``, written by ``vendor.py``) are checked against
``vendor.lock.json``: the versions, every file's SHA-256, a licence beside each.
"""

import datetime
import hashlib
import importlib.util
import io
import json
import os
import re
import shutil
import tempfile
from html.parser import HTMLParser
from pathlib import Path
from unittest import mock

from django.contrib.staticfiles import finders
from django.core.management import call_command
from django.test import SimpleTestCase, TestCase, override_settings

from network import exporter
from webapp.models import Message
from webapp.test_helpers import make_channel, make_label

ROOT = Path(__file__).resolve().parent.parent
MAP = ROOT / "webapp_engine" / "map"
VENDOR = ROOT / "webapp_engine" / "static" / "vendor"
LOCK = ROOT / "vendor.lock.json"

# The folders of first-party pages, scripts and stylesheets.
TEMPLATE_DIRS = sorted(p for p in ROOT.glob("*/templates") if p.is_dir())
STATIC_DIRS = sorted(p for p in ROOT.glob("*/static") if p.is_dir())

# Hosts a first-party file may write an absolute address of: places a reader is sent to, XML namespaces and
# the examples of a help text. A script, a style, a font or an image never comes from one of them. Adding a
# host here is saying that nothing is loaded from it.
LINK_HOSTS = {
    "github.com",  # the repository and its documentation
    "t.me",  # a channel or a message on Telegram
    "www.w3.org",  # the SVG and XHTML namespaces
    "localhost",  # "serve the folder and open http://localhost:8000"
    "example.com",
    "example.org",
    # the map's share menu
    "twitter.com",
    "www.facebook.com",
    "www.linkedin.com",
    "wa.me",
    "bsky.app",
}

# <link rel> values that make the browser fetch the address (the others, canonical or alternate, are links).
LOADING_RELS = {
    "stylesheet",
    "icon",
    "apple-touch-icon",
    "manifest",
    "preload",
    "modulepreload",
    "prefetch",
    "preconnect",
    "dns-prefetch",
}
# element → the attributes whose address the browser fetches.
LOADING_ATTRIBUTES = {
    "script": ("src",),
    "img": ("src", "srcset"),
    "source": ("src", "srcset"),
    "video": ("src", "poster"),
    "audio": ("src",),
    "track": ("src",),
    "iframe": ("src",),
    "embed": ("src",),
    "object": ("data",),
    "input": ("src",),
}

ABSOLUTE_URL = re.compile(r"""https?://([A-Za-z0-9.-]+)""")
CSS_URL = re.compile(r"""url\(\s*['"]?([^'")]+)['"]?\s*\)|@import\s+['"]([^'"]+)['"]""")
# The modules a script names: its import / export statements, which follow a line start or a semicolon (an
# example in a comment follows a "*"; the files esbuild writes are one long line), and its dynamic imports.
MODULE_IMPORT = re.compile(
    r"""(?:^|[;\n])[ \t]*(?:import|export)\b\s*(?:[\w*${},\s]+?\bfrom\s*)?['"]([^'"]+)['"]|\bimport\(\s*['"]([^'"]+)['"]\s*\)"""
)
STATIC_TAG = re.compile(r"""\{%\s*v?static\s+(['"])([^'"]+)\1\s*%\}""")


def names_a_host(address: str) -> bool:
    return bool(re.match(r"\s*(?:https?:)?//", address, re.I))


def is_local_file(address: str) -> bool:
    """Whether *address* is a path to check: not a host, a data: / blob: address, an anchor or a template value."""
    return (
        bool(address) and not names_a_host(address) and not re.match(r"\s*(?:[a-z][a-z0-9+.-]*:|#|\{)", address, re.I)
    )


def without_query(address: str) -> str:
    return re.split(r"[?#]", address, maxsplit=1)[0]


class Loads(HTMLParser):
    """The addresses a page loads: ``(what, address)`` pairs, in page order."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.found: list[tuple[str, str]] = []
        self._inside: str | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = {name: value or "" for name, value in attrs}
        if tag == "link":
            if LOADING_RELS & set(values.get("rel", "").lower().split()) and "href" in values:
                self.found.append((f"link rel={values['rel']}", values["href"]))
        elif tag in LOADING_ATTRIBUTES and (tag != "input" or values.get("type", "").lower() == "image"):
            for name in LOADING_ATTRIBUTES[tag]:
                if values.get(name):
                    # srcset: "a.png 1x, b.png 2x"
                    parts = [p.split()[0] for p in values[name].split(",") if p.split()] if name == "srcset" else []
                    for address in parts or [values[name]]:
                        self.found.append((f"{tag} {name}", address))
        if "style" in values:
            self._css("style attribute", values["style"])
        if tag == "style":
            self._inside = "style"
        elif tag == "script" and values.get("type", "").lower() == "importmap":
            self._inside = "importmap"

    def handle_endtag(self, tag: str) -> None:
        self._inside = None

    def handle_data(self, data: str) -> None:
        if self._inside == "style":
            self._css("style", data)
        elif self._inside == "importmap" and data.strip():
            self.found.extend(("importmap", address) for address in json.loads(data).get("imports", {}).values())

    def _css(self, what: str, text: str) -> None:
        self.found.extend((what, a or b) for a, b in CSS_URL.findall(text))


def loads_of(html: str) -> list[tuple[str, str]]:
    parser = Loads()
    parser.feed(html)
    parser.close()
    return parser.found


def imports_of(path: Path) -> set[str]:
    """What the module at *path* imports."""
    return {a or b for a, b in MODULE_IMPORT.findall(path.read_text(encoding="utf-8"))}


def first_party_files() -> list[Path]:
    files = [p for p in MAP.rglob("*") if p.suffix in (".html", ".js", ".css")]
    for folder in TEMPLATE_DIRS:
        files += folder.rglob("*.html")
    for folder in STATIC_DIRS:
        files += [p for p in folder.rglob("*") if p.suffix in (".js", ".css") and VENDOR not in p.parents]
    return sorted(files)


def export_file(address: str) -> Path | None:
    """The file an export holds at *address* (relative to its root), read from the repository; ``None`` when
    the export copies no such file."""
    path = without_query(address).removeprefix("./")
    top = path.split("/", 1)[0]
    if top == exporter.VENDOR_FOLDER:
        inner = path.split("/")[1:]
        if inner and inner[0] in exporter.VENDOR_NOT_IN_EXPORT:
            return None
        found = VENDOR.joinpath(*inner)
    elif top in exporter.SHARED_ASSETS:
        found = MAP / path
    else:
        return None
    return found if found.is_file() else None


class SourcesTests(SimpleTestCase):
    """The pages, templates, scripts and stylesheets as written in the repository."""

    def test_every_absolute_address_is_a_link(self) -> None:
        self.assertGreater(len(first_party_files()), 100)
        for path in first_party_files():
            for host in ABSOLUTE_URL.findall(path.read_text(encoding="utf-8")):
                self.assertIn(host.lower(), LINK_HOSTS, f"{path.relative_to(ROOT)} names {host}")

    def test_no_page_or_template_loads_from_another_host(self) -> None:
        # Read as text, not parsed: a template's tags are not HTML. The element is the last one opened
        # before the attribute.
        attribute = re.compile(r"""\b(src|srcset|poster|data|href)\s*=\s*["']\s*((?:https?:)?//[^"']*)""", re.I)
        opened = re.compile(r"<([a-zA-Z][\w-]*)\b[^<]*\Z", re.S)
        pages = [p for p in first_party_files() if p.suffix == ".html"]
        self.assertGreater(len(pages), 40)
        for path in pages:
            text = path.read_text(encoding="utf-8")
            for match in attribute.finditer(text):
                element = opened.search(text[: match.start()])
                tag = element.group(1).lower() if element else ""
                where = f"{path.relative_to(ROOT)}: <{tag} {match.group(1)}={match.group(2)}>"
                if tag == "link":
                    rel = re.search(
                        r"""\brel\s*=\s*["']([^"']*)""", text[element.start() : text.index(">", match.end())]
                    )
                    self.assertFalse(rel is None or LOADING_RELS & set(rel.group(1).lower().split()), where)
                else:
                    # An address in an inline script (the share menu's) is under <script> but is no src.
                    self.assertNotIn(match.group(1).lower(), LOADING_ATTRIBUTES.get(tag, ()), where)
            # The import maps and the inline styles of the static pages; a template's <style> has no tag in it.
            for what, address in loads_of(text) if path.parent == MAP else []:
                self.assertFalse(names_a_host(address), f"{path.relative_to(ROOT)}: {what} {address}")

    def test_no_stylesheet_or_script_loads_from_another_host(self) -> None:
        for path in first_party_files():
            text = path.read_text(encoding="utf-8")
            if path.suffix == ".css":
                for a, b in CSS_URL.findall(text):
                    self.assertFalse(names_a_host(a or b), f"{path.relative_to(ROOT)}: {a or b}")
            elif path.suffix == ".js":
                for specifier in imports_of(path):
                    self.assertFalse(names_a_host(specifier), f"{path.relative_to(ROOT)} imports {specifier}")

    def test_every_file_a_page_of_an_export_names_is_copied_into_it(self) -> None:
        pages = sorted(MAP.glob("*.html")) + sorted((ROOT / "network" / "templates" / "network").glob("*.html"))
        named = 0
        for path in pages:
            for what, address in loads_of(path.read_text(encoding="utf-8")):
                if what == "importmap" and address.endswith("/"):
                    continue  # a folder of modules: the scripts' own imports are checked below
                if is_local_file(address):
                    named += 1
                    self.assertIsNotNone(export_file(address), f"{path.relative_to(ROOT)}: {what} {address}")
        self.assertGreater(named, 60)

    def test_every_module_a_map_script_imports_is_in_its_pages_import_map(self) -> None:
        for page, script in (("graph.html", "graph.js"), ("graph3d.html", "graph3d.js")):
            html = (MAP / page).read_text(encoding="utf-8")
            self.assertIn(f'src="js/{script}"', html)
            names = json.loads(re.search(r'<script type="importmap">(.*?)</script>', html, re.S).group(1))["imports"]
            bare = sorted(s for s in imports_of(MAP / "js" / script) if not s.startswith("."))
            self.assertTrue(bare, script)
            for specifier in bare:
                prefix = next((k for k in names if k.endswith("/") and specifier.startswith(k)), None)
                address = names[specifier] if specifier in names else names[prefix] + specifier[len(prefix) :]
                self.assertIsNotNone(export_file(address), f"{script} imports {specifier}: {address}")

    def test_every_static_file_a_template_names_exists(self) -> None:
        named = 0
        for folder in TEMPLATE_DIRS:
            for path in sorted(folder.rglob("*.html")):
                for _quote, name in STATIC_TAG.findall(path.read_text(encoding="utf-8")):
                    named += 1
                    self.assertIsNotNone(finders.find(name), f"{path.relative_to(ROOT)}: {name}")
        self.assertGreater(named, 30)

    def test_the_animation_library_is_found_beside_the_script_that_loads_it(self) -> None:
        # custom_emoji.js is <static>/webapp/js/custom_emoji.js and asks for a path relative to itself.
        script = ROOT / "webapp" / "static" / "webapp" / "js" / "custom_emoji.js"
        relative = re.search(r'new URL\("([^"]+)", document\.currentScript\.src\)', script.read_text(encoding="utf-8"))
        self.assertIsNotNone(relative)
        served = os.path.normpath(os.path.join("webapp/js", relative.group(1)))
        self.assertTrue(served.startswith("vendor" + os.sep), served)
        self.assertIsNotNone(finders.find(served), served)


class VendoredFilesTests(SimpleTestCase):
    """``webapp_engine/static/vendor/`` is what ``vendor.py`` wrote, whole and closed on itself."""

    def setUp(self) -> None:
        self.lock = json.loads(LOCK.read_text(encoding="utf-8"))
        self.files = {p.relative_to(VENDOR).as_posix(): p for p in VENDOR.rglob("*") if p.is_file()}

    def test_the_folder_is_the_one_the_lock_records(self) -> None:
        # A file edited by hand, reformatted, added or lost: run `python vendor.py` (or undo the change).
        on_disk = {name: hashlib.sha256(path.read_bytes()).hexdigest() for name, path in self.files.items()}
        self.assertEqual(sorted(set(on_disk) ^ set(self.lock["files"])), [])
        self.assertEqual([name for name, digest in on_disk.items() if digest != self.lock["files"][name]], [])

    def test_the_lock_holds_the_versions_the_script_pins(self) -> None:
        spec = importlib.util.spec_from_file_location("pulpit_vendor", ROOT / "vendor.py")
        vendor = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(vendor)
        self.assertEqual({name: entry["version"] for name, entry in self.lock["npm"].items()}, vendor.PACKAGES)
        self.assertEqual(self.lock["esbuild"], vendor.ESBUILD)
        # README.md, which travels with every export, states the same versions.
        readme = self.files["README.md"].read_text(encoding="utf-8")
        for name, version in vendor.PACKAGES.items():
            self.assertIn(f"{name} {version}", readme)

    def test_every_library_has_its_licence_beside_it(self) -> None:
        folders = {name.split("/", 1)[0] for name in self.files if "/" in name}
        self.assertEqual(folders, {"bootstrap", "bootstrap-icons", "chartjs", "fonts", "lottie-web", "sigma", "three"})
        for folder in sorted(folders):
            licences = [n for n in self.files if n.startswith(folder + "/") and re.search(r"/(LICENSE|OFL)", n)]
            self.assertTrue(licences, folder)
            for name in licences:
                self.assertRegex(self.files[name].read_text(encoding="utf-8"), r"(?i)permission|licen[sc]e")

    def test_no_vendored_stylesheet_or_module_reaches_outside_the_folder(self) -> None:
        checked = 0
        for name, path in sorted(self.files.items()):
            if path.suffix == ".css":
                for a, b in CSS_URL.findall(path.read_text(encoding="utf-8")):
                    address = a or b
                    if address.startswith("data:"):
                        continue
                    self.assertFalse(names_a_host(address), f"{name}: {address}")
                    self.assertTrue((path.parent / without_query(address)).is_file(), f"{name}: {address}")
                    checked += 1
            elif path.suffix == ".js" and name.startswith(("sigma/", "three/")):
                for specifier in imports_of(path):
                    if specifier.startswith("."):
                        self.assertTrue((path.parent / specifier).is_file(), f"{name} imports {specifier}")
                        checked += 1
                    else:
                        # An add-on of three.js imports three itself, which the 3D page's import map names.
                        self.assertEqual((name.startswith("three/addons/"), specifier), (True, "three"), name)
        self.assertGreater(checked, 80)

    def test_what_an_export_gets_is_the_size_the_docs_say(self) -> None:
        # docs/technology-stack.md and docs/export-formats.md: "about 2.8 MB". A bump that moves it: say so there.
        copied = sum(
            path.stat().st_size
            for name, path in self.files.items()
            if name.split("/", 1)[0] not in exporter.VENDOR_NOT_IN_EXPORT
        )
        self.assertAlmostEqual(copied / 1e6, 2.8, delta=0.15)
        for page in ("technology-stack.md", "export-formats.md"):
            self.assertIn("about 2.8 MB", (ROOT / "docs" / page).read_text(encoding="utf-8"), page)

    def test_no_source_map_is_asked_for(self) -> None:
        for name, path in self.files.items():
            if path.suffix in (".js", ".css"):
                self.assertNotIn("sourceMappingURL=", path.read_text(encoding="utf-8"), name)

    def test_the_fonts_cover_latin_and_cyrillic_in_every_weight_the_pages_use(self) -> None:
        css = self.files["fonts/ibm-plex.css"].read_text(encoding="utf-8")
        faces = re.findall(
            r"/\* ([a-z0-9-]+) \*/\s*@font-face \{\s*font-family: '([^']+)';\s*font-style: (\w+);\s*font-weight: (\d+);",
            css,
        )
        have = {(family, style, weight, subset) for subset, family, style, weight in faces}
        wanted = {"IBM Plex Sans": "400 500 600 700", "IBM Plex Mono": "400 500 700", "IBM Plex Serif": "400 500 700"}
        for family, weights in wanted.items():
            for weight in weights.split():
                for subset in ("latin", "latin-ext", "cyrillic", "cyrillic-ext"):
                    self.assertIn((family, "normal", weight, subset), have)
        self.assertIn(("IBM Plex Serif", "italic", "400", "cyrillic"), have)


class ExportCopyTests(SimpleTestCase):
    def test_an_export_gets_the_libraries_but_what_only_the_web_app_uses(self) -> None:
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        root = os.path.join(tmp, "export")
        exporter.ensure_graph_root(root)
        vendor = Path(root, exporter.VENDOR_FOLDER)
        self.assertTrue((vendor / "bootstrap" / "bootstrap.min.css").is_file())
        self.assertTrue((vendor / "bootstrap" / "LICENSE").is_file())
        self.assertTrue((vendor / "README.md").is_file())
        for name in exporter.VENDOR_NOT_IN_EXPORT:
            self.assertTrue((VENDOR / name).is_dir(), name)
            self.assertFalse((vendor / name).exists(), name)
        # A refresh (compare_analysis) replaces the folder: a module of an earlier version does not stay.
        stale = vendor / "sigma" / "chunk-EARLIER.js"
        stale.write_text("", encoding="utf-8")
        exporter.copy_shared_assets(root)
        self.assertFalse(stale.exists())
        self.assertTrue((vendor / "sigma" / "sigma.js").is_file())

    def test_a_copy_that_fails_part_way_is_an_error_and_leaves_the_folder_the_export_had(self) -> None:
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        root = os.path.join(tmp, "export")
        exporter.ensure_graph_root(root)
        vendor = Path(root, exporter.VENDOR_FOLDER)
        before = sorted(path.relative_to(vendor).as_posix() for path in vendor.rglob("*") if path.is_file())

        def half_a_copy(src, dst, **kwargs):
            # The libraries' copy stops part-way; the copies of the other shared folders go on as they do.
            if str(dst).endswith(".incoming"):
                os.makedirs(os.path.join(dst, "bootstrap"))
                raise OSError("no space left on device")
            return real_copytree(src, dst, **kwargs)

        real_copytree = shutil.copytree
        with mock.patch.object(exporter.shutil, "copytree", half_a_copy), self.assertRaises(OSError):
            exporter.copy_shared_assets(root)
        after = sorted(path.relative_to(vendor).as_posix() for path in vendor.rglob("*") if path.is_file())
        self.assertEqual(after, before)
        self.assertFalse(os.path.exists(str(vendor) + ".incoming"))


class WrittenExportTests(TestCase):
    """A real export, both maps and the pages: what each written page loads is a file of the export."""

    def setUp(self) -> None:
        label = make_label("Org", color="#FF0000")
        channels = [make_channel(telegram_id=2000 + i, label=label, title=f"C{i}") for i in range(1, 5)]
        day = datetime.datetime(2024, 3, 1, tzinfo=datetime.UTC)
        n = 1
        for i, a in enumerate(channels):
            for b in channels[i + 1 :]:
                Message.objects.create(
                    telegram_id=n, channel=a, date=day + datetime.timedelta(days=n), forwarded_from=b
                )
                n += 1

    def test_no_written_page_loads_from_another_host_and_every_file_it_names_is_there(self) -> None:
        tmpdir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmpdir)
        with override_settings(BASE_DIR=Path(tmpdir)):
            os.symlink(ROOT / "webapp_engine", Path(tmpdir) / "webapp_engine")
            call_command(
                "structural_analysis",
                "--graph-2d",
                "--graph-3d",
                "--html",
                "--seo",
                "--public-url",
                "https://example.org/report/",
                "--community-strategies",
                "LEIDEN",
                "--measures",
                "PAGERANK",
                name="offline",
                stdout=io.StringIO(),
                stderr=io.StringIO(),
            )
        root = Path(tmpdir, "exports", "offline")
        pages = sorted(root.glob("*.html"))
        self.assertTrue({"index.html", "graph.html", "graph3d.html", "channel_table.html"} <= {p.name for p in pages})
        named = 0
        for page in pages:
            for what, address in loads_of(page.read_text(encoding="utf-8")):
                self.assertFalse(names_a_host(address), f"{page.name}: {what} {address}")
                if is_local_file(address) and not address.endswith("/"):
                    named += 1
                    self.assertTrue((root / without_query(address)).is_file(), f"{page.name}: {what} {address}")
        self.assertGreater(named, 50)
        # The stylesheets the pages name, and the modules those name in turn.
        for sheet in sorted(root.rglob("*.css")):
            for a, b in CSS_URL.findall(sheet.read_text(encoding="utf-8")):
                address = a or b
                self.assertFalse(names_a_host(address), f"{sheet.relative_to(root)}: {address}")
                if is_local_file(address):
                    self.assertTrue((sheet.parent / without_query(address)).is_file(), f"{sheet.name}: {address}")
        for module in sorted((root / exporter.VENDOR_FOLDER).rglob("*.js")):
            for specifier in imports_of(module) if module.parts[-2] != "bootstrap" else ():
                if specifier.startswith("."):
                    self.assertTrue((module.parent / specifier).is_file(), f"{module.name} imports {specifier}")
        self.assertFalse((root / exporter.VENDOR_FOLDER / "lottie-web").exists())
