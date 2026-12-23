"""The validation scripts' own housekeeping: the table that says which script backs which figure, and the
snapshot of the corpus they read.

The analysis pages quote figures and do not name the script behind each: ``validation/README.md`` is where a
figure's script is found, so its table has a row for every script and every row leads to a page that exists.
The scripts that read a corpus read one frozen copy of it (``validation/snapshot.py``, ``_setup.project``).
"""

import hashlib
import importlib.util
import json
import os
import re
import sqlite3
import sys
import tempfile
from pathlib import Path
from types import ModuleType

from django.test import SimpleTestCase

from webapp_engine.tests_docs import _EXTERNAL, _MARKDOWN_LINK, DOCS, ROOT, _prose, fragments

VALIDATION = ROOT / "validation"
README = VALIDATION / "README.md"
#: Scripts that back no figure: the module the others share and the tool that freezes the corpus.
NOT_IN_THE_TABLE = frozenset({"_setup.py", "snapshot.py"})

_ROW = re.compile(r"\| `([a-z_]+\.py)` \|")
_SCRIPT_IN_A_PAGE = re.compile(r"validation/[a-z_]+\.py")


def _load(name: str) -> ModuleType:
    """A script of ``validation/`` as a module (the folder is no package; its scripts import ``_setup`` by name)."""
    sys.path.insert(0, str(VALIDATION))
    try:
        spec = importlib.util.spec_from_file_location(f"validation_{name}", VALIDATION / f"{name}.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    finally:
        sys.path.remove(str(VALIDATION))
    return module


class ValidationTableTests(SimpleTestCase):
    def test_every_script_has_a_row_and_every_row_a_script(self):
        scripts = {path.name for path in VALIDATION.glob("*.py")} - NOT_IN_THE_TABLE
        rows = [name for _, line in _prose(README) for name in _ROW.findall(line)]
        self.assertEqual(sorted(rows), sorted(set(rows)), "A script has two rows in validation/README.md.")
        self.assertEqual(set(rows) - scripts, set(), "validation/README.md names scripts that are not there.")
        self.assertEqual(
            scripts - set(rows), set(), "Give each of these scripts a row in validation/README.md: what it backs."
        )

    def test_every_row_leads_to_a_page_that_exists(self):
        known: dict[Path, set[str]] = {}
        broken, without = [], []
        for number, line in _prose(README):
            links = [url for url in _MARKDOWN_LINK.findall(line) if not _EXTERNAL.match(url)]
            if _ROW.match(line) and not any(
                DOCS in (README.parent / url.partition("#")[0]).resolve().parents for url in links
            ):
                without.append(_ROW.match(line).group(1))
            for url in links:
                path, _, fragment = url.partition("#")
                target = (README.parent / path).resolve() if path else README
                if not target.exists():
                    broken.append(f"validation/README.md:{number}: {url} (no such file)")
                elif fragment and target.suffix == ".md":
                    if target not in known:
                        known[target] = fragments(target)
                    if fragment not in known[target]:
                        broken.append(f"validation/README.md:{number}: {url} (no such heading)")
        self.assertEqual(broken, [])
        self.assertEqual(without, [], "These rows name no page of the documentation.")

    def test_the_pages_leave_the_scripts_to_the_table(self):
        named = [
            f"{page.relative_to(ROOT)}:{number}"
            for page in sorted(DOCS.glob("*.md"))
            for number, line in _prose(page)
            if _SCRIPT_IN_A_PAGE.search(line)
        ]
        self.assertEqual(
            named, [], "A page quotes the figure; validation/README.md says which script gives it, not the page."
        )
        # Each page a row backs says where its scripts are listed.
        backed = {
            (README.parent / url.partition("#")[0]).resolve()
            for _, line in _prose(README)
            if _ROW.match(line)
            for url in _MARKDOWN_LINK.findall(line)
            if not _EXTERNAL.match(url)
        }
        silent = [
            page.name
            for page in sorted(backed)
            if page.parent == DOCS and "../validation/README.md" not in page.read_text()
        ]
        self.assertEqual(silent, [], "These pages quote figures of validation scripts and do not point to their table.")


class SnapshotFolderTests(SimpleTestCase):
    """Which database the scripts read (``_setup.snapshot_folder``)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.setup = _load("_setup")

    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.default = self.folder / "default"
        self.default.mkdir()
        self.addCleanup(setattr, self.setup, "SNAPSHOT_FOLDER", self.setup.SNAPSHOT_FOLDER)
        self.setup.SNAPSHOT_FOLDER = self.default

    def _snapshot(self, folder: Path, **record: object) -> Path:
        folder.mkdir(exist_ok=True)
        (folder / self.setup.SNAPSHOT_DATABASE).write_bytes(b"")
        (folder / self.setup.SNAPSHOT_RECORD).write_text(json.dumps(record))
        return folder

    def test_without_a_snapshot_the_scripts_read_the_installation(self):
        self.assertIsNone(self.setup.snapshot_folder({}))
        self.assertIn("installation's own database", self.setup.reading(None))

    def test_a_snapshot_made_is_read_from_then_on(self):
        self._snapshot(self.default, made_at="2026-01-02T03:04:05+01:00")
        self.assertEqual(self.setup.snapshot_folder({}), self.default)
        self.assertIn("2026-01-02T03:04:05+01:00", self.setup.reading(self.default))
        # … unless the installation's database is asked for.
        self.assertIsNone(self.setup.snapshot_folder({self.setup.SNAPSHOT_VARIABLE: "live"}))
        self.assertIsNone(self.setup.snapshot_folder({self.setup.SNAPSHOT_VARIABLE: " LIVE "}))

    def test_the_variable_names_another_folder(self):
        self._snapshot(self.default)
        elsewhere = self._snapshot(self.folder / "elsewhere")
        self.assertEqual(self.setup.snapshot_folder({self.setup.SNAPSHOT_VARIABLE: str(elsewhere)}), elsewhere)
        # A folder without a snapshot is an error, never a silent return to another database.
        with self.assertRaises(SystemExit) as refused:
            self.setup.snapshot_folder({self.setup.SNAPSHOT_VARIABLE: str(self.folder / "nothing")})
        self.assertIn("holds no db.sqlite3", str(refused.exception))

    def test_a_record_that_cannot_be_read_is_no_record(self):
        self._snapshot(self.default)
        (self.default / self.setup.SNAPSHOT_RECORD).write_text("{not json")
        self.assertEqual(self.setup.snapshot_record(self.default), {})
        self.assertIn("unrecorded time", self.setup.reading(self.default))

    def test_a_snapshot_left_unfinished_is_not_read(self):
        # The record is written last: a database without it is a copy that was cut short.
        self._snapshot(self.default)
        (self.default / self.setup.SNAPSHOT_RECORD).unlink()
        for environ in ({}, {self.setup.SNAPSHOT_VARIABLE: str(self.default)}):
            with self.assertRaises(SystemExit) as refused:
                self.setup.snapshot_folder(environ)
            self.assertIn("left unfinished", str(refused.exception))
        self.assertIsNone(self.setup.snapshot_folder({self.setup.SNAPSHOT_VARIABLE: "live"}))


class SnapshotToolTests(SimpleTestCase):
    """The parts of ``snapshot.py make``: the copy, what is recorded of it, the pictures, and what it refuses."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.tool = _load("snapshot")

    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()

    def _database(self) -> Path:
        path = self.folder / "source.sqlite3"
        connection = sqlite3.connect(path)
        connection.executescript(
            """
            CREATE TABLE c (id INTEGER PRIMARY KEY);
            CREATE TABLE m (id INTEGER PRIMARY KEY, date TEXT);
            CREATE TABLE p (id INTEGER PRIMARY KEY, picture TEXT);
            INSERT INTO c VALUES (1), (2), (3);
            INSERT INTO m VALUES (1, '2024-03-01 10:00:00'), (2, '2024-05-07 23:59:00'), (3, NULL);
            INSERT INTO p VALUES (1, 'photos/3.jpg'), (2, ''), (3, 'photos/1.jpg'), (4, 'photos/3.jpg');
            """
        )
        connection.commit()
        connection.close()
        return path

    def test_the_copy_holds_what_the_database_held(self):
        source, copy = self._database(), self.folder / "copy.sqlite3"
        self.tool.copy_database(source, copy)
        figures, pictures = self.tool.counts(copy, {"channel": "c", "message": "m", "picture": "p"})
        self.assertEqual(figures, {"channels": 3, "messages": 3, "last_message": "2024-05-07"})
        # A picture forwarded twice is one file.
        self.assertEqual(pictures, ["photos/1.jpg", "photos/3.jpg"])
        self.assertEqual(self.tool.sha256(copy), hashlib.sha256(copy.read_bytes()).hexdigest())
        # The source is read only: it is as it was.
        self.assertEqual(sqlite3.connect(source).execute("SELECT COUNT(*) FROM m").fetchone()[0], 3)

    def test_the_pictures_are_linked_or_copied_and_the_missing_counted(self):
        media = self.folder / "media"
        (media / "photos").mkdir(parents=True)
        (media / "photos" / "1.jpg").write_bytes(b"one")
        names = ["photos/1.jpg", "photos/3.jpg"]
        linked = self.tool.place_pictures(names, media, self.folder / "linked", "link")
        self.assertEqual(linked, {"placed": 1, "missing": 1, "how": "link"})
        # Placing them again, after a run cut short, changes nothing.
        self.assertEqual(self.tool.place_pictures(names, media, self.folder / "linked", "link"), linked)
        self.assertTrue(os.path.samefile(media / "photos" / "1.jpg", self.folder / "linked" / "photos" / "1.jpg"))
        copied = self.tool.place_pictures(names, media, self.folder / "copied", "copy")
        self.assertEqual(copied, {"placed": 1, "missing": 1, "how": "copy"})
        copy = self.folder / "copied" / "photos" / "1.jpg"
        self.assertEqual(copy.read_bytes(), b"one")
        self.assertFalse(os.path.samefile(media / "photos" / "1.jpg", copy))
        # A link keeps the picture when the installation deletes its own.
        (media / "photos" / "1.jpg").unlink()
        self.assertEqual((self.folder / "linked" / "photos" / "1.jpg").read_bytes(), b"one")

    def test_only_a_snapshot_is_ever_replaced(self):
        record = self.tool._setup.SNAPSHOT_RECORD
        installation = self.folder / "installation"
        (installation / "media").mkdir(parents=True)
        source, media = installation / "db.sqlite3", installation / "media"
        source.write_bytes(b"")
        refusal = self.tool.refusal
        # The installation itself, whatever is asked.
        for folder in (installation, media, self.folder):
            self.assertIn("installation itself", refusal(folder, source, media, True), folder)
        # A new or an empty folder may hold a snapshot.
        new = self.folder / "snapshots" / "new"
        self.assertIsNone(refusal(new, source, media, False))
        new.mkdir(parents=True)
        self.assertIsNone(refusal(new, source, media, False))
        # A folder holding something else never does.
        (new / "notes.txt").write_text("mine")
        self.assertIn("something else", refusal(new, source, media, True))
        # A snapshot is replaced on purpose only.
        (new / "notes.txt").unlink()
        (new / record).write_text(json.dumps({"made_at": "2026-01-02"}))
        self.assertIn("already holds a snapshot, made 2026-01-02", refusal(new, source, media, False))
        self.assertIsNone(refusal(new, source, media, True))

    def test_an_unfinished_snapshot_is_made_again_in_the_tools_own_folder_only(self):
        setup = self.tool._setup
        installation = self.folder / "installation"
        (installation / "media").mkdir(parents=True)
        source, media = installation / "db.sqlite3", installation / "media"
        own = self.folder / "own"
        self.addCleanup(setattr, setup, "SNAPSHOT_FOLDER", setup.SNAPSHOT_FOLDER)
        setup.SNAPSHOT_FOLDER = own
        for folder in (own, self.folder / "other"):
            (folder / setup.SNAPSHOT_MEDIA).mkdir(parents=True)
            (folder / setup.SNAPSHOT_DATABASE).write_bytes(b"")
        self.assertIsNone(self.tool.refusal(own, source, media, False))
        self.assertIn("something else", self.tool.refusal(self.folder / "other", source, media, False))
        # … and never with anything of somebody else's in it.
        (own / "notes.txt").write_text("mine")
        self.assertIn("something else", self.tool.refusal(own, source, media, True))
