"""Google-only recognition regression, with fake speech and no cloud or real devices."""
import inspect
import json
from pathlib import Path
import runpy
from tests import ENTRY, ROOT
import sys
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import MagicMock, patch
from types import SimpleNamespace as NS

from session import Session, capture, worker, GOOGLE_ENDPOINT
from tests.test_wordcounter import until
import storage


def fake_sr():
    return NS(Recognizer=MagicMock(), Microphone=MagicMock(),
              WaitTimeoutError=type("Silence", (Exception,), {}),
              UnknownValueError=type("Noise", (Exception,), {}),
              RequestError=type("Network", (Exception,), {}))


def google_session(cancel, pipe):
    sr = fake_sr()
    recognizer = sr.Recognizer.return_value
    recognizer.recognize_google.return_value = "cat cat cat"
    def done():
        yield MagicMock()
        cancel.set()
        yield None
    recognizer.listen.side_effect = done()
    with patch.dict(sys.modules, speech_recognition=sr):
        worker(cancel, pipe, (None, None, False, None, "uk-UA"), dict)
    recognizer.recognize_google.assert_called_once()


def stalled(cancel, pipe, state):
    pipe.send(("status", state))
    cancel.wait(5)
    pipe.send(("text", "late"))
    pipe.close()


def crash(cancel, pipe):
    pipe.close()
    raise SystemExit(3)


class GoogleRecognition(unittest.TestCase):
    def setUp(self):
        self.cancel = Event()
        self.audio = MagicMock()
        self.sr = fake_sr()
        self.rec = self.sr.Recognizer.return_value
        self.pipe = MagicMock()
        self.pipe.poll.return_value = False

    def test_spawned_session_final_and_restart(self):
        session = Session(google_session)
        for _ in range(2):
            events = []
            session.start()
            until(lambda: session.process is None,
                  lambda: session.poll(lambda *event: events.append(event)))
            self.assertEqual([v for k, v in events if k == "text"], ["cat cat cat"])
            self.assertEqual([v for k, v in events if k in ("error", "engine_error")], [])
            self.assertEqual(events[-1], ("status", "idle"))

    def test_selected_languages_forwarded_unmodified(self):
        for lang in ("uk-UA", "ru-RU", "en-US"):
            self.rec.listen.side_effect = [self.audio, OSError()]
            self.rec.recognize_google.return_value = "recognized"
            with self.assertRaises(OSError):
                capture(self.sr, None, lang, self.cancel, self.pipe)
            self.rec.recognize_google.assert_called_with(self.audio, language=lang, endpoint=GOOGLE_ENDPOINT)
            self.pipe.send.assert_any_call(("text", "recognized"))
        self.assertEqual(self.rec.recognize_google.call_count, 3)

    def test_one_final_per_phrase_and_language_switch(self):
        self.rec.listen.side_effect = [self.audio, self.audio, self.audio, OSError()]
        self.rec.recognize_google.side_effect = ["one two", "", "three"]
        self.pipe.poll.side_effect = [False, False, True, False]
        self.pipe.recv.return_value = "ru-RU"
        with self.assertRaises(OSError):
            capture(self.sr, None, "en-US", self.cancel, self.pipe)
        self.sr.Microphone.assert_called_once()
        self.rec.adjust_for_ambient_noise.assert_called_once()
        self.assertEqual([c.kwargs["language"] for c in self.rec.recognize_google.call_args_list],
                         ["en-US", "en-US", "ru-RU"])
        self.assertEqual([c.args[0] for c in self.pipe.send.call_args_list if c.args[0][0] == "text"],
                         [("text", "one two"), ("text", "three")])

    def test_scan_only_never_captures_or_transmits(self):
        enumerate_devices = MagicMock(return_value={"Default": {"index": None}})
        with patch.dict(sys.modules, speech_recognition=self.sr):
            worker(self.cancel, self.pipe, None, enumerate_devices)
        enumerate_devices.assert_called_once()
        self.sr.Microphone.assert_not_called()
        self.rec.recognize_google.assert_not_called()
        self.pipe.send.assert_called_once_with(("devices", enumerate_devices.return_value))
        self.pipe.close.assert_called_once()

    def test_already_cancelled_never_opens_microphone(self):
        self.cancel.set()
        capture(self.sr, None, "uk-UA", self.cancel, self.pipe)
        self.sr.Microphone.assert_not_called()
        self.rec.recognize_google.assert_not_called()

    def test_cancel_before_recognition_discards_sound(self):
        self.pipe.poll.side_effect = lambda: self.cancel.set() or False
        capture(self.sr, None, "uk-UA", self.cancel, self.pipe)
        self.rec.recognize_google.assert_not_called()

    def test_late_google_result_is_not_counted(self):
        self.rec.recognize_google.side_effect = lambda *a, **kw: self.cancel.set() or "late"
        capture(self.sr, None, "uk-UA", self.cancel, self.pipe)
        self.assertFalse(any(c.args[0][0] == "text" for c in self.pipe.send.call_args_list))

    def test_network_failure_returns_no_transcript_and_no_fallback(self):
        self.rec.listen.side_effect = [self.audio, OSError()]
        self.rec.recognize_google.side_effect = self.sr.RequestError("private detail")
        with self.assertRaises(OSError):
            capture(self.sr, None, "uk-UA", self.cancel, self.pipe)
        self.rec.recognize_google.assert_called_once()
        self.pipe.send.assert_any_call(("engine_error", "google_unavailable"))
        self.assertNotIn("private detail", str(self.pipe.send.call_args_list))
        self.assertFalse(any(c.args[0][0] == "text" for c in self.pipe.send.call_args_list))
        self.rec.recognize_sphinx.assert_not_called()
        self.rec.recognize_whisper.assert_not_called()
        self.rec.recognize_whisper_api.assert_not_called()

    def test_worker_has_no_offline_engine_parameter(self):
        self.assertNotIn("engine", inspect.signature(worker).parameters)
        self.assertNotIn("config", inspect.signature(capture).parameters)
        with self.assertRaises(TypeError):
            capture(self.sr, None, "uk-UA", self.cancel, self.pipe, "faster_whisper")
        self.sr.Microphone.assert_not_called()


class Workers(unittest.TestCase):
    def run_worker(self, target, *args):
        self.now = 0
        self.messages = []
        self.session = Session(target, clock=lambda: self.now)
        self.session.start(*args)
        self.addCleanup(self.finish, self.session)

    def finish(self, session):
        session.stop(close=True)
        self.now += 3
        until(lambda: session.process is None, lambda: session.poll(lambda *_: None))

    def tick(self):
        self.session.poll(lambda *pair: self.messages.append(pair))

    def test_crash_does_not_auto_restart(self):
        self.run_worker(crash)
        until(lambda: self.session.process is None, self.tick)
        self.assertEqual(self.messages[-1], ("status", "idle"))
        self.assertIsNone(self.session.pending)
        self.assertIn(("engine_error", "session_crash"), self.messages)

    def test_listening_watchdog_and_late_result_dropped(self):
        self.run_worker(stalled, "listening")
        until(lambda: self.messages, self.tick)
        self.now = 19
        self.tick()
        self.assertIsNone(self.session.deadline)
        self.now = 21
        self.tick()
        self.assertIn(("engine_error", "session_timeout"), self.messages)
        until(lambda: self.session.process is None, self.tick)
        self.assertNotIn(("text", "late"), self.messages)

    def test_processing_watchdog_and_late_result_dropped(self):
        self.run_worker(stalled, "processing")
        until(lambda: self.messages, self.tick)
        self.now = 19
        self.tick()
        self.assertIsNone(self.session.deadline)
        self.now = 21
        self.tick()
        self.assertIn(("engine_error", "session_timeout"), self.messages)
        until(lambda: self.session.process is None, self.tick)
        self.assertNotIn(("text", "late"), self.messages)


class UI(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "settings.json"
        self.enterContext(patch("storage.portable_path", return_value=self.path))
        self.enterContext(patch.dict(sys.modules, customtkinter=MagicMock(),
                                     tkinter=MagicMock(), speech_recognition=MagicMock()))
        self.enterContext(patch("session.Session.start"))

    def launch(self, expect_scan=True):
        Session.start.reset_mock()
        ui = runpy.run_path(str(ENTRY), run_name="__main__")["start"].__globals__
        self.addCleanup(ui["diagnostics"].close)
        if expect_scan:
            ui["session"].start.assert_called_once()
            self.assertIsNone(ui["session"].start.call_args.args[0])
        ui["session"].start.reset_mock()
        return ui

    def test_explicit_google_start_only_and_no_selector(self):
        ui = self.launch()
        self.assertFalse("change_engine" in ui or "choose_model" in ui)
        self.assertFalse("current_engine" in ui)
        self.assertFalse(hasattr(ui["engine_panel"], "menu") or hasattr(ui["engine_panel"], "device"))
        ui["messagebox"].askyesno.return_value = True
        ui["start"]()
        args = ui["session"].start.call_args.args
        self.assertEqual(len(args), 2)
        self.assertEqual(args[0][-1], ui["data"]["language"])

    def test_fresh_portable_profile_requires_first_cloud_consent(self):
        ui = self.launch()
        self.assertTrue(ui["data"]["google_consent_pending"])
        ui["messagebox"].askyesno.reset_mock()
        ui["messagebox"].askyesno.return_value = False
        ui["start"]()
        ui["messagebox"].askyesno.assert_called_once()
        ui["session"].start.assert_not_called()
        ui["save_data"]()
        ui["diagnostics"].close()
        ui = self.launch()
        self.assertTrue(ui["data"]["google_consent_pending"])
        ui["messagebox"].askyesno.reset_mock()
        ui["messagebox"].askyesno.return_value = True
        ui["start"]()
        ui["messagebox"].askyesno.assert_called_once()
        ui["session"].start.assert_called_once()
        self.assertFalse(json.loads(self.path.read_bytes())["google_consent_pending"])
        ui["diagnostics"].close()
        ui = self.launch()
        ui["messagebox"].askyesno.reset_mock()
        ui["start"]()
        ui["messagebox"].askyesno.assert_not_called()
        ui["session"].start.assert_called_once()

    def test_legacy_offline_prompt_survives_save_and_restart(self):
        marker = {"stt_engine": "faster_whisper", "whisper_model": "Z:/missing",
                  "whisper_device": "cuda", "count": 22, "phrases": ["кіт"], "extension": {"keep": True}}
        self.path.write_text(json.dumps(marker), encoding="utf8")
        ui = self.launch()
        self.assertEqual(ui["data"].get("stt_engine"), "google")
        self.assertNotIn("whisper_model", ui["data"])
        self.assertNotIn("whisper_device", ui["data"])
        ui["save_data"]()
        ui["diagnostics"].close()
        ui = self.launch()
        self.assertEqual(ui["data"]["count"], 22)
        self.assertEqual(ui["data"]["extension"], {"keep": True})
        self.assertEqual(ui["data"]["phrases"], ["кіт"])
        ui["messagebox"].askyesno.return_value = False
        ui["start"]()
        ui["messagebox"].askyesno.assert_called()
        ui["session"].start.assert_not_called()
        ui["save_data"]()
        ui["diagnostics"].close()
        ui = self.launch()
        ui["messagebox"].askyesno.reset_mock()
        ui["messagebox"].askyesno.return_value = True
        ui["start"]()
        ui["messagebox"].askyesno.assert_called_once()
        ui["session"].start.assert_called_once()
        self.assertEqual(len(ui["session"].start.call_args.args), 2)
        self.assertFalse(json.loads(self.path.read_bytes())["google_consent_pending"])
        ui["diagnostics"].close()
        ui = self.launch()
        ui["messagebox"].askyesno.reset_mock()
        ui["start"]()
        ui["messagebox"].askyesno.assert_not_called()
        ui["session"].start.assert_called_once()

    def test_scan_mic_selection_does_not_start_cloud(self):
        ui = self.launch()
        session = ui["session"]
        session.process = MagicMock()
        session.scanning = True
        ui["apply_message"]("devices", {"USB": {"index": 7, "name": "USB"}})
        ui["set_microphone"]("USB")
        self.assertEqual(ui["data"]["mic_index"], 7)
        self.assertEqual(ui["data"]["mic_name"], "USB")
        session.start.assert_not_called()
        self.assertIsNone(session.deadline)

    def test_localized_errors_visible_with_log_off_until_success(self):
        ui = self.launch()
        ui["data"]["log_enabled"] = False
        for code in ("google_unavailable", "microphone_error", "session_timeout", "session_crash"):
            ui["apply_message"]("engine_error", code)
            ui["apply_message"]("status", "idle")
            ui["status_label"].configure.assert_any_call(text=ui["get_text"](code))
            self.assertFalse(ui["log_lines"])
            self.assertEqual(ui["engine_issue"], code)
            ui["apply_message"]("text", "recognized")
            self.assertIsNone(ui["engine_issue"])
        ui["session"].start.assert_not_called()

    def test_final_result_undo_privacy(self):
        ui = self.launch()
        ui["data"]["phrases"] = ["cat"]
        ui["apply_message"]("text", "cat cat cat private_marker")
        self.assertEqual(ui["data"]["count"], 3)
        ui["undo_last"]()
        self.assertEqual(ui["data"]["count"], 2)
        self.assertIn("private_marker", ui["log_lines"][-1])
        ui["diagnostics"].close()
        for file in self.path.parent.iterdir():
            self.assertNotIn(b"private_marker", file.read_bytes())

    def test_unknown_engine_migrates_without_automatic_cloud(self):
        self.path.write_text(json.dumps({"stt_engine": "unknown", "count": 5}), encoding="utf8")
        ui = self.launch()
        self.assertEqual(ui["data"].get("stt_engine"), "google")
        ui["messagebox"].askyesno.return_value = False
        ui["start"]()
        ui["messagebox"].askyesno.assert_called()
        ui["session"].start.assert_not_called()
        self.assertEqual(ui["data"]["count"], 5)

    def test_recovery_requires_consent_before_google(self):
        ui = self.launch()
        ui["confirm_cloud"] = True
        ui["messagebox"].askyesno.return_value = False
        ui["start"]()
        ui["session"].start.assert_not_called()
