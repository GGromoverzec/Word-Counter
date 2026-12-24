"""Google-only portable release contracts. Uses inert fixtures, never connects or records."""
import json
from pathlib import Path
import runpy
from tests import ENTRY, ROOT
import shutil
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import MagicMock, patch

import storage


class PortablePaths(unittest.TestCase):
    def setUp(self):
        self.source = Path(self.enterContext(TemporaryDirectory(dir="."))).absolute() / "Папка A"
        self.source.mkdir()
        self.target = Path(self.enterContext(TemporaryDirectory())) / "Новий ПК 例"
        self.enterContext(patch.dict(sys.modules, customtkinter=MagicMock(),
                                     tkinter=MagicMock(), speech_recognition=MagicMock()))
        self.enterContext(patch("session.Session.start"))

    def launch(self, root):
        with patch("storage.portable_root", return_value=root):
            ui = runpy.run_path(str(ENTRY), run_name="__main__")["start"].__globals__
        self.addCleanup(ui["diagnostics"].close)
        ui["session"].start.reset_mock()
        return ui

    def test_google_preferences_survive_directory_move(self):
        ui = self.launch(self.source)
        ui["data"].update(count=37, extension={"keep": 1}, phrases=["кіт"], language="uk-UA")
        ui["save_data"]()
        ui["diagnostics"].close()
        shutil.copytree(self.source, self.target)
        self.source.rename(self.source.with_name("Unavailable"))
        self.assertFalse(self.source.exists())
        moved = self.launch(self.target)
        self.assertEqual(moved["data"]["count"], 37)
        self.assertEqual(moved["data"]["extension"], {"keep": 1})
        self.assertEqual(moved["data"]["phrases"], ["кіт"])
        self.assertEqual(moved["data"]["language"], "uk-UA")
        self.assertEqual(moved["data"]["stt_engine"], "google")
        moved["save_data"]()
        self.assertEqual(json.loads((self.target / "settings.json").read_bytes())["stt_engine"], "google")
        self.assertEqual(moved["diagnostics"].handler.baseFilename, str(self.target / "wordcounter.log"))

    def test_legacy_absolute_model_path_is_discarded_without_access(self):
        model = self.source / "models" / "base"
        payload = {"stt_engine": "faster_whisper", "whisper_model": str(model), "whisper_device": "cpu"}
        (self.source / "settings.json").write_text(json.dumps(payload), encoding="utf8")
        ui = self.launch(self.source)
        self.assertFalse(model.exists())
        self.assertNotIn("whisper_model", ui["data"])
        self.assertNotIn("whisper_device", ui["data"])
        ui["save_data"]()
        saved = json.loads((self.source / "settings.json").read_bytes())
        self.assertNotIn("whisper_model", saved)
        self.assertNotIn("whisper_device", saved)
        self.assertTrue(saved["google_consent_pending"])

    def test_legacy_external_path_never_selected_or_required(self):
        bogus = "Z:/nonexistent/model-path"
        (self.source / "settings.json").write_text(
            json.dumps({"whisper_model": bogus, "stt_engine": "faster_whisper"}), encoding="utf8")
        ui = self.launch(self.source)
        self.assertNotIn("whisper_model", ui["data"])
        ui["session"].start.assert_not_called()
        self.assertFalse(hasattr(ui["engine_panel"], "path"))
        ui["save_data"]()
        self.assertNotIn(bogus, (self.source / "settings.json").read_text(encoding="utf8"))

    def test_relative_model_escape_does_not_access_path_or_remove_old_data(self):
        outsider = self.source.parent / "marker.txt"
        outsider.write_text("unchanged")
        for bad in ("models/../../marker.txt", "./../marker.txt", "base", "https://example.invalid"):
            decoded = storage.decode(json.dumps({"whisper_model": bad, "stt_engine": "faster_whisper",
                                                 "extension": "keep"}).encode("utf8"))
            self.assertNotIn("whisper_model", decoded)
            self.assertEqual(decoded["extension"], "keep")
            self.assertEqual(decoded["stt_engine"], "google")
        self.assertEqual(outsider.read_text(), "unchanged")
        self.assertFalse(hasattr(storage, "model_directory"))

    def test_platform_roots(self):
        for platform, entry in (("win32", "WordCounter.exe"), ("linux", "WordCounter"),
                                ("darwin", "WordCounter.app/Contents/MacOS/WordCounter"),
                                ("darwin", "WordCounter_1.6.py")):
            self.assertEqual(storage.portable_root(self.source / entry, platform), self.source)
