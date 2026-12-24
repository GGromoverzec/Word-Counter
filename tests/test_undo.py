import json
from pathlib import Path
from queue import Empty, SimpleQueue
import runpy
from tests import ENTRY, ROOT
import sys
from tempfile import TemporaryDirectory
from threading import get_ident
import time
import unittest
from unittest.mock import MagicMock, patch

import hotkey
from undo import UndoHistory


class FakeAPI:
    def __init__(self, free=True):
        self.free = free
        self.now = 100
        self.messages = SimpleQueue()
        self.calls = []

    def register(self, window, ident, flags, key):
        self.calls.append(("register", get_ident(), window, ident, flags, key))
        return self.free

    def unregister(self, window, ident):
        self.calls.append(("unregister", get_ident(), window, ident))

    def ticks(self):
        return self.now

    def next_press(self):
        try:
            return self.messages.get_nowait()
        except Empty:
            return None


class ShortcutTests(unittest.TestCase):
    def test_opt_in_conflict_change_and_shutdown(self):
        first, busy, second = FakeAPI(), FakeAPI(False), FakeAPI()
        backend = MagicMock(side_effect=[first, busy, second])
        keys = hotkey.Shortcut(backend, "win32")
        self.addCleanup(keys.close)
        for chord in ("Z", "Ctrl+Shift+F12", "Alt+F4", None, [], "Ctrl+Shift+"):
            self.assertFalse(keys.configure(chord))
        backend.assert_not_called()
        self.assertTrue(keys.configure("Ctrl+Shift+Z"))
        old = keys.binding
        self.assertTrue(keys.configure("Ctrl+Shift+Z"))
        self.assertEqual(first.calls[0][2:], (None, 1, 0x4006, ord("Z")))
        self.assertFalse(keys.configure("Ctrl+Alt+F8"))
        self.assertIs(old, keys.binding)
        self.assertTrue(old.is_alive())
        self.assertEqual(len(busy.calls), 1)
        self.assertTrue(keys.configure("Ctrl+Alt+F9"))
        self.assertFalse(old.is_alive())
        self.assertEqual(second.calls[0][4:], (0x4003, 0x78))
        keys.close()
        keys.close()
        for api in (first, second):
            self.assertEqual(api.calls[1], ("unregister", api.calls[0][1], None, 1))
            self.assertNotEqual(api.calls[0][1], get_ident())

    def test_rapid_and_stale_messages(self):
        api = FakeAPI()
        keys = hotkey.Shortcut(lambda: api, "win32")
        self.addCleanup(keys.close)
        self.assertTrue(keys.configure(hotkey.DEFAULT))
        api.messages.put(101)
        api.now = 110
        keys.discard_pending()
        for stamp in range(111, 211):
            api.messages.put(stamp)
        end = time.monotonic() + 2
        while keys.binding.events.qsize() < 101 and time.monotonic() < end:
            time.sleep(.005)
        self.assertEqual([keys.take() for _ in range(5)], [31, 32, 32, 5, 0])
        api.now = 0xFFFFFFF0
        keys.discard_pending()
        keys.binding.events.put(2)
        self.assertEqual(keys.take(), 1)
        keys.close()
        self.assertEqual(keys.take(), 0)

    def test_unavailable(self):
        backend = MagicMock(side_effect=OSError)
        for platform in ("linux", "darwin"):
            keys = hotkey.Shortcut(backend, platform)
            self.assertFalse(keys.supported)
            self.assertFalse(keys.configure(hotkey.DEFAULT))
        backend.assert_not_called()
        self.assertFalse(hotkey.Shortcut(backend, "win32").configure(hotkey.DEFAULT))

    def test_zero_floor(self):
        history = UndoHistory()
        self.assertEqual(history.undo(0), 0)
        self.assertEqual(history.undo(12), 12)
        self.assertEqual(history.undo(history.add(0, 3), 100), 0)
        self.assertEqual(history.available, 0)


class UndoUI(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "settings.json"
        self.enterContext(patch("storage.portable_path", return_value=self.path))
        self.enterContext(patch.dict(sys.modules, customtkinter=MagicMock(),
                                     tkinter=MagicMock(), speech_recognition=MagicMock()))
        self.ui = self.open_ui()
        self.ui["data"].update(count=20, phrases=["кіт"])

    def open_ui(self):
        ui = runpy.run_path(str(ENTRY))["apply_message"].__globals__
        ui.update(app=MagicMock(), count_label=MagicMock(), count_entry=MagicMock(),
                  status_label=MagicMock(), undo_button=MagicMock(), shortcut_switch=MagicMock(),
                  modifier_menu=MagicMock(), key_menu=MagicMock(), settings_tab=MagicMock())
        ui["data"].update(ui["store"].load())
        ui["session"].start = MagicMock()
        self.addCleanup(ui["diagnostics"].close)
        self.addCleanup(ui["shortcut"].close)
        return ui

    def test_repeats_manual_floor_and_two_sessions(self):
        ui = self.ui
        ui["start"]()
        ui["apply_message"]("text", "кіт, кіт кіт")
        self.assertEqual(ui["data"]["count"], 23)
        for expected in (22, 21, 20, 20):
            ui["undo_last"]()
            self.assertEqual(ui["data"]["count"], expected)
        ui["apply_message"]("text", "кіт")
        ui["stop"]()
        ui["start"]()
        ui["undo_last"]()
        self.assertEqual(ui["data"]["count"], 21)
        ui["apply_message"]("text", "кіт, кіт")
        ui["undo_last"](100)
        self.assertEqual(ui["data"]["count"], 21)
        ui["apply_message"]("text", "кіт")
        ui["apply_message"]("status", "idle")
        ui["undo_last"]()
        self.assertEqual(ui["data"]["count"], 22)
        self.assertEqual(json.loads(self.path.read_bytes())["count"], 22)

    def test_manual_change_invalid_input_reset(self):
        ui = self.ui
        ui["apply_message"]("text", "кіт кіт")
        ui["count_entry"].get.return_value = "-1"
        ui["set_counter"]()
        ui["undo_last"]()
        self.assertEqual(ui["data"]["count"], 21)
        ui["count_entry"].get.return_value = "47"
        ui["set_counter"]()
        ui["undo_last"]()
        self.assertEqual(ui["data"]["count"], 47)
        ui["apply_message"]("text", "кіт кіт")
        ui["messagebox"].askyesno.return_value = False
        ui["reset_counter"]()
        ui["undo_last"]()
        self.assertEqual(ui["data"]["count"], 48)
        ui["messagebox"].askyesno.return_value = True
        ui["reset_counter"]()
        ui["undo_last"]()
        self.assertEqual(ui["data"]["count"], 0)
        self.assertEqual(ui["history"].available, 0)

    def test_disabled_by_default_and_platforms(self):
        ui = self.ui
        for platform in ("linux", "darwin", "win32"):
            factory = MagicMock()
            ui["shortcut"] = hotkey.Shortcut(factory, platform)
            ui["restore_shortcut"]()
            ui["build_shortcut_controls"]()
            factory.assert_not_called()
            if platform != "win32":
                self.assertEqual(ui["ctk"].CTkLabel.call_args.kwargs["text"],
                                 ui["get_text"]("undo_unavailable"))
        ui["data"].update(undo_hotkey_enabled="true", undo_hotkey=hotkey.DEFAULT)
        ui["restore_shortcut"]()
        factory.assert_not_called()

    def test_startup_conflict_and_invalid_combo(self):
        ui = self.ui
        factory = MagicMock(return_value=FakeAPI(False))
        ui["shortcut"] = hotkey.Shortcut(factory, "win32")
        self.addCleanup(ui["shortcut"].close)
        ui["data"].update(undo_hotkey_enabled=True, undo_hotkey="Ctrl+Shift+F12")
        ui["restore_shortcut"]()
        factory.assert_not_called()
        self.assertFalse(ui["data"]["undo_hotkey_enabled"])
        ui["data"].update(undo_hotkey_enabled=True, undo_hotkey=hotkey.DEFAULT)
        ui["restore_shortcut"]()
        self.assertIsNone(ui["shortcut"].binding)
        self.assertFalse(ui["data"]["undo_hotkey_enabled"])
        self.assertEqual(ui["messagebox"].showwarning.call_count, 2)

    def test_queued_undo_cannot_cross_reset_or_stop(self):
        ui = self.ui
        api = FakeAPI()
        ui["shortcut"] = hotkey.Shortcut(lambda: api, "win32")
        self.addCleanup(ui["shortcut"].close)
        self.assertTrue(ui["shortcut"].configure(hotkey.DEFAULT))
        ui["messagebox"].askyesno.return_value = True
        for boundary in ("reset_counter", "stop"):
            ui["apply_message"]("text", "кіт")
            ui["shortcut"].binding.events.put(api.now + 1)
            api.now += 5
            ui[boundary]()
            if boundary == "stop":
                ui["start"]()
            before = ui["data"]["count"]
            ui["apply_message"]("text", "кіт")
            ui["poll_session"]()
            self.assertEqual(ui["data"]["count"], before + 1)
            ui["shortcut"].binding.events.put(api.now + 2)
            ui["poll_session"]()
            self.assertEqual(ui["data"]["count"], before)

    def test_shortcut_poll_conflict_close_and_reopen(self):
        ui = self.ui
        api = FakeAPI()
        ui["shortcut"] = hotkey.Shortcut(MagicMock(side_effect=[api, FakeAPI(False)]), "win32")
        self.addCleanup(ui["shortcut"].close)
        ui["modifier_menu"].get.return_value = "Ctrl+Shift"
        ui["key_menu"].get.return_value = "F9"
        ui["shortcut_switch"].get.return_value = True
        ui["change_shortcut"]()
        ui["key_menu"].get.return_value = "F8"
        ui["change_shortcut"]()
        self.assertEqual(ui["data"]["undo_hotkey"], "Ctrl+Shift+F9")
        ui["key_menu"].set.assert_called_with("F9")
        ui["messagebox"].showwarning.assert_called_once()
        ui["apply_message"]("text", "кіт кіт кіт")
        binding = ui["shortcut"].binding
        for time_ms in (110, 115):
            binding.events.put(time_ms)
        ui["poll_session"]()
        self.assertEqual(ui["data"]["count"], 21)
        ui["app"].geometry.return_value = "600x500"
        ui["on_close"]()
        self.assertFalse(binding.is_alive())
        ui["diagnostics"].close()
        reopened = self.open_ui()
        reopened["shortcut"] = hotkey.Shortcut(FakeAPI, "win32")
        self.addCleanup(reopened["shortcut"].close)
        reopened["restore_shortcut"]()
        self.assertEqual(reopened["shortcut"].binding.chord, hotkey.DEFAULT)
        reopened["undo_last"]()
        self.assertEqual(reopened["data"]["count"], 21)
        reopened["shortcut_switch"].get.return_value = False
        reopened["modifier_menu"].get.return_value = "Ctrl+Shift"
        reopened["key_menu"].get.return_value = "F9"
        reopened["change_shortcut"]()
        self.assertIsNone(reopened["shortcut"].binding)
        self.assertFalse(json.loads(self.path.read_bytes())["undo_hotkey_enabled"])
