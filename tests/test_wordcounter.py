from pathlib import Path
from tempfile import TemporaryDirectory
import multiprocessing as mp
import runpy
from tests import ENTRY, ROOT, SRC
import sys
import time
import unittest
from threading import Event
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from matcher import count_matches
from session import Session, capture, select_device, worker


def fake_worker(cancel, pipe, mode):
    pipe.send(("text", mode))
    if mode == "hang":
        time.sleep(30)
    elif mode == "old":
        cancel.wait(5)
        pipe.send(("text", "late"))
    pipe.close()


def until(predicate, tick):
    end = time.monotonic() + 6
    while not predicate():
        if time.monotonic() >= end:
            raise AssertionError("Timed out")
        tick()
        time.sleep(.01)


class Matching(unittest.TestCase):
    def test_words(self):
        self.assertEqual(count_matches("кіт, КІТ, кіт! кітель", ["кіт", "КІТ", ""]), 3)
        self.assertEqual(count_matches("кот котик CAT cat's", ["кот", "cat"]), 2)

    def test_unicode(self):
        self.assertEqual(count_matches("п’ять ПʼЯТЬ п'ять", ["п'ять", "ять"]), 3)
        self.assertEqual(count_matches("і\u0308жак", ["Їжак"]), 1)

    def test_overlap(self):
        self.assertEqual(count_matches("a b c d", ["a b", "b c d", "a"]), 2)
        self.assertEqual(count_matches("a b c", ["a b", "b c", "c"]), 2)
        self.assertEqual(count_matches("так, так\nтак так так", ["так так", "так"]), 3)
        self.assertEqual(count_matches("a a a", ["a a"]), 1)


class Integration(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        redirect = patch("storage.portable_path", return_value=Path(temp.name) / "settings.json")
        redirect.start()
        self.addCleanup(redirect.stop)
        with patch.dict(sys.modules, customtkinter=MagicMock(), speech_recognition=MagicMock(),
                        tkinter=MagicMock()):
            self.ui = runpy.run_path(str(ENTRY))["apply_message"].__globals__
        self.addCleanup(self.ui["diagnostics"].close)
        self.ui.update(save_data=MagicMock(), count_label=MagicMock(), count_entry=MagicMock(),
                       mic_menu=MagicMock(), status_label=MagicMock())
        self.ui["data"].update(count=0, phrases=["кіт"], log_enabled=True, ui_lang="ua")

    def test_entry(self):
        gui = MagicMock()
        gui.CTkTabview.return_value.add.return_value.winfo_children.return_value = []
        with patch.dict(sys.modules, customtkinter=gui, speech_recognition=MagicMock(),
                        tkinter=MagicMock()), patch.object(Session, "start") as start:
            namespace = runpy.run_path(str(ENTRY), run_name="__main__")
            namespace["diagnostics"].close()
            gui.CTk.return_value.mainloop.assert_called_once()
            gui.CTk.return_value.bind.assert_called_once()
            start.assert_called_once()
            self.assertIsNone(start.call_args.args[0])

    def test_root_launcher_works_from_an_unrelated_directory(self):
        # Exercise the same top-level file a source user launches, with no
        # preconfigured PYTHONPATH and no real microphone/Google access.
        from contextlib import chdir
        gui, tk = MagicMock(), MagicMock()
        search = [path for path in sys.path if Path(path or ".").resolve() != SRC]
        self.assertNotIn(str(SRC), search)
        with TemporaryDirectory() as unrelated, chdir(unrelated), \
                patch.object(sys, "path", search), \
                patch.dict(sys.modules, customtkinter=gui, tkinter=tk,
                           speech_recognition=MagicMock()), patch.object(Session, "start") as start:
            ns = runpy.run_path(str(ENTRY), run_name="__main__")
            self.assertEqual(ns["APP_DIR"], ROOT)
            self.assertIn(str(SRC), sys.path)
            self.assertEqual(ns["DATA_FILE"], self.ui["DATA_FILE"])
            self.assertEqual(ns["catalog"].unavailable, [])
            self.assertEqual(set(ns["catalog"].languages), {"ua", "ru", "en"})
            self.assertTrue((ns["APP_DIR"] / "assets" / "signal-icon.ico").is_file())
            self.assertTrue((SRC / "locales" / "uk.json").is_file())
            start.assert_called_once()
            self.assertIsNone(start.call_args.args[0])
            gui.CTk.return_value.mainloop.assert_called_once()
            ns["diagnostics"].close()

    def test_corrupt_warning_and_read_only(self):
        path = self.ui["DATA_FILE"]
        path.write_bytes(b"broken")
        gui, tk = MagicMock(), MagicMock()
        with patch.dict(sys.modules, customtkinter=gui, speech_recognition=MagicMock(),
                        tkinter=tk), patch.object(Session, "start"):
            ui = runpy.run_path(str(ENTRY), run_name="__main__")
            tk.messagebox.showwarning.assert_called_once()
            ui["save_data"]()
            ui["diagnostics"].close()
        self.assertEqual(path.read_bytes(), b"broken")

    def test_log_privacy_and_toggle(self):
        ui = self.ui
        ui["store"].load()
        ui["apply_message"]("text", "private words")
        ui["apply_message"]("error", "private words")
        path = ui["DATA_FILE"].parent / "wordcounter.log"
        before = path.read_bytes()
        self.assertNotIn(b"private", before)
        self.assertIn(b"session_error", before)
        ui["log_switch"] = MagicMock()
        ui["log_switch"].get.return_value = False
        ui["toggle_log"]()
        ui["apply_message"]("error", "another error")
        self.assertFalse(ui["log_lines"])
        self.assertEqual(path.read_bytes(), before)

    def test_ui(self):
        ui = self.ui
        ui["apply_message"]("text", "КІТ кіт, кіт")
        self.assertEqual(ui["data"]["count"], 3)
        ui["count_entry"].insert.assert_called_with(0, "3")
        ui["save_data"].assert_called_once()
        for i in range(45):
            ui["write_log"](str(i))
        ui["data"]["log_enabled"] = False
        ui["write_log"]("hidden")
        self.assertEqual(list(ui["log_lines"]), list(map(str, range(5, 45))))

    def test_devices(self):
        ui = self.ui
        sr = MagicMock()
        self.enterContext(patch.dict(sys.modules, speech_recognition=sr))
        device_globals = ui["get_microphone_options"].__globals__
        self.enterContext(patch.dict(device_globals,
            get_windows_active_capture_endpoints=lambda: [{"id": "usb-endpoint", "name": "USB"}],
            get_windows_wave_inputs=lambda: [{"id": "usb-endpoint", "name": "USB"}]))
        audio = sr.Microphone.get_pyaudio().PyAudio()
        audio.get_device_count.return_value = 4
        audio.get_host_api_info_by_index.side_effect = lambda i: {"type": (2, 13)[i]}
        audio.get_device_info_by_index.side_effect = [
            dict(index=i, name=name, maxInputChannels=n, hostApi=host) for i, (name, n, host) in enumerate(
                [("USB", 0, 0), ("USB", 1, 0), ("Disabled", 1, 1), ("USB", 2, 1)])]
        options = ui["get_microphone_options"]()
        audio.terminate.assert_called_once()
        self.assertEqual(len(options), 2)
        self.assertEqual(select_device(options, "USB", 3), 3)
        self.assertIsNone(select_device(options, None, None))
        with self.assertRaises(OSError):
            select_device(options, "USB", 7)
        with self.assertRaises(OSError):
            select_device(options, "Lost", 1)
        ui["data"].update(mic_name="USB", mic_index=3)
        ui["apply_message"]("devices", options)
        self.assertEqual(ui["get_current_microphone_label"](), "USB")
        ui["apply_message"]("devices", {})
        self.assertEqual(ui["data"]["mic_index"], 3)
        ui["apply_message"]("devices", options)
        self.assertEqual(ui["data"]["mic_index"], 3)

    def test_reindex(self):
        options = {"USB": dict(name="USB", index=8, endpoint_id="unique", available=True,
                               legacy_indices=[4, 8])}
        self.assertEqual(select_device(options, "USB", 4), 8)
        with self.assertRaises(OSError):
            select_device(options, "USB", 7, True)
        self.assertEqual(select_device(options, "USB", 7, True, "unique"), 8)

class Capture(unittest.TestCase):
    def setUp(self):
        self.sr = SimpleNamespace(Recognizer=MagicMock(), Microphone=MagicMock(),
                                  WaitTimeoutError=type("Silence", (Exception,), {}),
                                  UnknownValueError=type("Noise", (Exception,), {}),
                                  RequestError=type("Network", (Exception,), {}))
        self.engine = self.sr.Recognizer.return_value
        self.event = Event()
        self.pipe = MagicMock()
        self.pipe.poll.return_value = False

    def run_capture(self):
        capture(self.sr, 3, "uk-UA", self.event, self.pipe)

    def test_stop_listen(self):
        self.engine.listen.side_effect = lambda *a, **kw: self.event.set()
        self.run_capture()
        self.engine.recognize_google.assert_not_called()

    def test_stop_recognition(self):
        self.engine.recognize_google.side_effect = lambda *a, **kw: self.event.set() or "late"
        self.run_capture()
        self.assertNotIn((("text", "late"),), [c.args for c in self.pipe.send.call_args_list])

    def test_silence_noise_network(self):
        sr = self.sr
        self.engine.listen.side_effect = [sr.WaitTimeoutError(), 1, 2, 3, OSError()]
        self.engine.recognize_google.side_effect = [sr.UnknownValueError(), sr.RequestError(), "ok"]
        with self.assertRaises(OSError):
            self.run_capture()
        sr.Microphone.assert_called_once_with(device_index=3)
        self.engine.adjust_for_ambient_noise.assert_called_once()
        self.assertEqual(self.engine.operation_timeout, 5)
        self.assertEqual(self.engine.listen.call_args.kwargs, dict(timeout=1, phrase_time_limit=6))
        self.pipe.send.assert_any_call(("engine_error", "google_unavailable"))
        self.pipe.send.assert_any_call(("text", "ok"))
        sr.Microphone.return_value.__exit__.assert_called_once()

    def test_denied(self):
        self.sr.Microphone.side_effect = PermissionError()
        with patch.dict(sys.modules, speech_recognition=self.sr):
            worker(self.event, self.pipe, (None, None, False, None, "uk-UA"), dict)
        self.pipe.send.assert_any_call(("engine_error", "microphone_error"))
        self.pipe.close.assert_called_once()


class Lifecycle(unittest.TestCase):
    def setUp(self):
        self.now = 0
        self.session = Session(fake_worker, lambda: self.now)
        self.messages = []

    def tick(self):
        self.session.poll(lambda *pair: self.messages.append(pair))

    def tearDown(self):
        self.session.stop(close=True)
        self.now += 4
        until(lambda: self.session.process is None, self.tick)

    def test_restart(self):
        s = self.session
        s.start("old")
        old = s.process
        until(s.pipe.poll, lambda: None)
        for _ in range(100):
            s.stop()
            s.start("new")
            self.assertIs(old, s.process)
        until(lambda: s.process is None, self.tick)
        self.assertEqual([v for k, v in self.messages if k == "text"], ["new"])

    def test_close(self):
        s = self.session
        s.start("hang")
        until(s.pipe.poll, lambda: None)
        pid = s.process.pid
        s.stop()
        s.start("new")
        s.stop(close=True)
        self.now = 3
        until(lambda: s.process is None, self.tick)
        self.assertNotIn(pid, [p.pid for p in mp.active_children()])
        self.assertEqual(self.messages, [("status", "idle")])

    def test_timeout(self):
        s = self.session
        s.start("hang")
        until(s.pipe.poll, lambda: None)
        self.tick()
        self.now = 21
        self.tick()
        self.assertIn(("engine_error", "session_timeout"), self.messages)
