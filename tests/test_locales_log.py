import json
import runpy
from tests import ENTRY, ROOT
import shutil
import sys
import unittest
from contextlib import chdir
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import MagicMock, patch

from recognition_log import RecognitionLog
from session import Session
from translations import Catalog, KEYS, LOCALES, read_locale


class Locales(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.folder = self.root / "Мови"
        shutil.copytree(LOCALES, self.folder)
        self.uk = self.folder / "uk.json"

    def write_uk(self, obj):
        self.uk.write_text(json.dumps(obj), encoding="utf-8")

    def test_complete_catalogs_independent_of_working_directory(self):
        with chdir(self.root):
            catalog = Catalog()
        self.assertEqual(catalog.unavailable, [])
        self.assertEqual(list(catalog.languages), ["ua", "ru", "en"])
        for code, title in (("ua", "Головне"), ("ru", "Главное"), ("en", "Main")):
            self.assertEqual(catalog.get(code, "tabs")[0], title)
            self.assertEqual(catalog.languages[code].keys(), KEYS)
            for key in KEYS:
                self.assertTrue(catalog.get(code, key))
            warning = catalog.get(code, "locale_warning").format(files="例.json", language=code)
            self.assertIn("例.json", warning)
            self.assertIn(code, warning)

    def test_duplicates_corrupt_and_utf8(self):
        raw = self.uk.read_bytes()
        for invalid in [b'{"start":"extra",' + raw[1:], raw[:-10], b"\xff", b"[]"]:
            with self.subTest(prefix=invalid[:20]):
                self.uk.write_bytes(invalid)
                with self.assertRaises(ValueError):
                    read_locale(self.uk)
                self.assertEqual(Catalog(self.folder).unavailable, ["uk.json"])

    def test_schema_and_placeholders(self):
        valid = read_locale(self.uk)
        missing = valid.copy()
        del missing["idle"]
        for obj in (missing, dict(valid, extra="unexpected"), dict(valid, tabs=["a"] * 4),
                    dict(valid, tabs=["a", "b", "c"]), dict(valid, start=3),
                    dict(valid, start=" "), dict(valid, stop="{x}"), dict(valid, stop="{"),
                    dict(valid, locale_warning="{files}"), dict(valid, locale_warning="{language!r}{files}"),
                    dict(valid, locale_warning="{files.__class__} {language}"),
                    dict(valid, locale_warning="{files}{language}{files}")):
            self.write_uk(obj)
            with self.assertRaises(ValueError):
                read_locale(self.uk)
        self.write_uk(dict(valid, locale_warning="{language} — {files}", start="Розпочати 🎙"))
        self.assertEqual(read_locale(self.uk)["start"], "Розпочати 🎙")

    def test_missing_files_and_no_partial_mix(self):
        self.uk.unlink()
        catalog = Catalog(self.folder)
        self.assertEqual(catalog.resolve("ua"), "en")
        for key in KEYS:
            self.assertEqual(catalog.get("ua", key), catalog.get("en", key))
        with self.assertRaises(ValueError):
            catalog.resolve("../../unknown")
        (self.folder / "en.json").unlink()
        self.assertEqual(Catalog(self.folder).resolve("ua"), "ru")
        (self.folder / "ru.json").unlink()
        with self.assertRaisesRegex(ValueError, "No valid UI translations"):
            Catalog(self.folder)

    def test_ui_warning_preserves_preference_and_keeps_transcripts_in_memory(self):
        self.uk.unlink()
        settings = self.root / "settings.json"
        settings.write_text('{"ui_lang":"ua","phrases":["cat"]}', encoding="utf-8")
        tk = MagicMock()
        marker = "перевірка_私_931"
        with (patch.dict(sys.modules, customtkinter=MagicMock(), speech_recognition=MagicMock(),
                         tkinter=tk), patch("translations.LOCALES", self.folder),
              patch("storage.portable_path", return_value=settings), patch.object(Session, "start")):
            ui = runpy.run_path(str(ENTRY), run_name="__main__")
            self.addCleanup(ui["diagnostics"].close)
            tk.messagebox.showwarning.assert_called_once()
            self.assertIn("uk.json", tk.messagebox.showwarning.call_args.args[1])
            self.assertEqual(ui["get_text"]("tabs")[0], "Main")
            ui["apply_message"]("text", "cat " + marker)
            ui["apply_message"]("error", marker)
            ui["save_data"]()
            self.assertIn(marker, ui["log_lines"])
            saved = json.loads(settings.read_text(encoding="utf-8"))
            self.assertEqual((saved["ui_lang"], saved["count"]), ("ua", 1))
            ui["set_ui_lang"]("ru")
            self.assertEqual(ui["get_text"]("tabs")[0], "Главное")
            self.assertIn(marker, ui["log_lines"])
            ui["diagnostics"].close()
        for file in self.root.iterdir():
            if file.is_file():
                self.assertNotIn(b"_931", file.read_bytes(), file.name)


class LogTests(unittest.TestCase):
    def test_last_40_multiline_and_rebind(self):
        log = RecognitionLog({"log_enabled": True})
        log.write("\r\n".join(f"рядок {i}" for i in range(500)))
        self.assertEqual(list(log.lines), [f"рядок {i}" for i in range(460, 500)])
        old, new = MagicMock(), MagicMock()
        log.attach(old)
        log.attach(new)
        log.write("Привіт 世界")
        self.assertEqual(len(log.lines), 40)
        old.insert.assert_called_once()
        new.insert.assert_called_with("end", "\n".join(log.lines) + "\n")
        self.assertEqual(log.lines[-1], "Привіт 世界")

    def test_off_clear_and_enable(self):
        settings = {"log_enabled": False}
        log = RecognitionLog(settings)
        widget = MagicMock()
        log.attach(widget)
        log.write("hidden")
        widget.insert.assert_not_called()
        log.set_enabled(True)
        log.write("shown")
        self.assertTrue(settings["log_enabled"])
        log.set_enabled(False)
        widget.delete.assert_called_with("1.0", "end")
        self.assertFalse(settings["log_enabled"])
        self.assertFalse(log.lines)
        log.write("hidden again")
        log.set_enabled(True)
        log.write("new")
        self.assertEqual(list(log.lines), ["new"])
