"""Tests for webapp_engine.exports: an export named in a URL is looked up among the folders exports/ lists."""

import tempfile
from pathlib import Path

from django.test import SimpleTestCase, override_settings

from webapp_engine.exports import export_folder


class ExportFolderTests(SimpleTestCase):
    def setUp(self) -> None:
        self._dir = tempfile.TemporaryDirectory()
        self.base = Path(self._dir.name)
        (self.base / "exports" / "good").mkdir(parents=True)
        (self.base / "exports" / "good.tmp").mkdir()
        (self.base / "exports" / "stray.txt").write_text("")
        (self.base / "outside").mkdir()
        settings = override_settings(BASE_DIR=self.base)
        settings.enable()
        self.addCleanup(settings.disable)
        self.addCleanup(self._dir.cleanup)

    def test_finds_an_export_by_its_name(self) -> None:
        self.assertEqual(export_folder("good"), self.base / "exports" / "good")

    def test_names_nothing_outside_exports(self) -> None:
        for name in ("../outside", "..", ".", "good/../../outside", "/etc", "good/x"):
            with self.subTest(name=name):
                self.assertIsNone(export_folder(name))

    def test_a_trailing_newline_names_nothing(self) -> None:
        # ``^...$`` lets a final newline through ``re.match``: the name is matched whole.
        self.assertIsNone(export_folder("good\n"))

    def test_a_working_copy_a_file_or_a_missing_folder_is_no_export(self) -> None:
        for name in ("good.tmp", "stray.txt", "missing"):
            with self.subTest(name=name):
                self.assertIsNone(export_folder(name))

    def test_no_exports_folder_names_nothing(self) -> None:
        with override_settings(BASE_DIR=self.base / "outside"):
            self.assertIsNone(export_folder("good"))
