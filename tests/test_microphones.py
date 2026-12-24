"""Windows capture endpoints regression; all audio interfaces are inert fixtures.

Real OS device enumeration is a separate read-only check, not a prerequisite
for these tests and never an attempt to open or record from a microphone.
"""
from pathlib import Path
import runpy
from tests import ENTRY, ROOT
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import MagicMock, patch

import devices
import session


MIC_ALPHA = "Microphone (Synthetic USB Interface Alpha)"
MIC_BETA = "Microphone (Synthetic Virtual Stream Input)"
MIC_GAMMA = "Bridge Output (Synthetic Audio Cable Capture)"
ACTIVE = [MIC_ALPHA, MIC_BETA, MIC_GAMMA]


def windows_names(names):
    return {devices.normalize_audio_name(name): name for name in names}


def row(index, name, host, inputs=2):
    return dict(index=index, name=name, hostApi=host, maxInputChannels=inputs)


def routes():
    """Synthetic three-endpoint fixture with three routes each and mapper aliases."""
    return [
        row(0, "Microsoft Sound Mapper - Input", 0),
        row(1, MIC_ALPHA[:31], 0), row(2, MIC_BETA[:31], 0), row(3, MIC_GAMMA[:31], 0),
        row(10, "Primary Sound Capture Driver", 1),
        row(11, MIC_ALPHA, 1), row(12, MIC_BETA, 1), row(13, MIC_GAMMA, 1),
        row(25, MIC_ALPHA, 2), row(26, MIC_BETA, 2), row(27, MIC_GAMMA, 2),
    ]


class Enumeration(unittest.TestCase):
    def enumerate(self, records, active_names=ACTIVE, platform="win32"):
        sr = MagicMock()
        host = [{ "name": "MME", "type": 2 }, { "name": "Windows DirectSound", "type": 1 },
                { "name": "Windows WASAPI", "type": 13 }, { "name": "Windows WDM-KS", "type": 11 }]
        audio = sr.Microphone.get_pyaudio().PyAudio.return_value
        last = max((r["index"] for r in records), default=-1)
        mapping = {r["index"]: r for r in records}
        audio.get_device_count.return_value = last + 1
        audio.get_device_info_by_index.side_effect = lambda n: mapping.get(n, row(n, "Output endpoint", 0, 0))
        audio.get_host_api_count.return_value = len(host)
        audio.get_host_api_info_by_index.side_effect = lambda n: host[n]
        active = [{"id": "endpoint_" + str(i), "name": name} for i, name in enumerate(active_names or ())]
        wave = [{"id": item["id"], "name": item["name"][:31]} for item in active]
        with patch.object(devices, "get_windows_active_capture_endpoints",
                          return_value=active if active_names is not None else None), \
             patch.object(devices, "get_windows_wave_inputs", return_value=wave), \
             patch.object(sys, "platform", platform), patch.dict(sys.modules, speech_recognition=sr):
            opts = devices.get_microphone_options()
        if platform != "win32" or active_names:
            audio.terminate.assert_called_once()
        else:
            audio.terminate.assert_not_called()
        audio.open.assert_not_called()
        sr.Microphone.assert_not_called()
        return opts

    @staticmethod
    def named(opt):
        return {label: item for label, item in opt.items() if item["index"] is not None}

    def test_synthetic_fixture_collapses_three_api_routes(self):
        choices = self.enumerate(routes())
        named = self.named(choices)
        self.assertEqual(set(named), set(ACTIVE))
        self.assertEqual([named[name]["index"] for name in ACTIVE], [25, 26, 27])
        self.assertEqual(named[MIC_ALPHA]["legacy_indices"], [1, 11, 25])
        self.assertTrue(all(not item.get("duplicate") for item in named.values()))
        self.assertIn("default_microphone", choices)

    def test_disabled_unplugged_and_playback_not_offered(self):
        records = routes() + [row(30, "Disabled microphone", 2),
                             row(31, "Monitor output", 2, 0)]
        named = self.named(self.enumerate(records, [MIC_ALPHA, MIC_GAMMA]))
        self.assertEqual(set(named), {MIC_ALPHA, MIC_GAMMA})
        self.assertEqual({item["index"] for item in named.values()}, {25, 27})

    def test_no_false_substring_match_or_prefix(self):
        named = self.named(self.enumerate([
            row(2, "USB", 2), row(3, "USB Microphone Pro", 2),
            row(4, "USB Microphone", 1), row(5, "USB Microphone 2", 2)
        ], ["USB Microphone"]))
        self.assertEqual(set(named), {"USB Microphone"})
        self.assertEqual(named["USB Microphone"]["index"], 4)

    def test_unique_exact_name_falls_back_to_directsound(self):
        records = [r for r in routes() if r["index"] != 25]
        named = self.named(self.enumerate(records))
        self.assertEqual(named[MIC_ALPHA]["index"], 11)

    def test_identical_friendly_names_are_not_merged(self):
        name = "Microphone (USB Audio)"
        choices = self.enumerate([
            row(1, name, 0), row(2, name, 0),
            row(11, name, 1), row(12, name, 1),
            row(25, name, 2), row(26, name, 2),
        ], [name, name])
        named = [item for item in choices.values() if item.get("endpoint_id")]
        self.assertEqual(len(named), 2)
        self.assertEqual(len({item["endpoint_id"] for item in named}), 2)
        self.assertTrue(all(item.get("duplicate") for item in named))
        self.assertFalse(any(item.get("available") for item in named))
        for item in named:
            with self.assertRaises(OSError):
                session.select_device(choices, name, None, True, item["endpoint_id"])

    def test_no_active_endpoints(self):
        choices = self.enumerate(routes(), [])
        self.assertEqual(list(choices), ["default_microphone", "no_microphones"])

    def test_com_unavailable_fails_closed(self):
        choices = self.enumerate(routes(), None)
        self.assertEqual(set(choices), {"default_microphone", "no_microphones"})
        self.assertFalse(choices["default_microphone"]["available"])
        with self.assertRaises(OSError):
            session.select_device(choices, None, None)

    def test_endpoint_change_during_enumeration_fails_closed(self):
        sr = MagicMock()
        audio = sr.Microphone.get_pyaudio().PyAudio.return_value
        audio.get_device_count.return_value = 1
        audio.get_device_info_by_index.return_value = row(0, "USB", 2)
        audio.get_host_api_info_by_index.return_value = {"type": 13}
        scans = [[{"id": "usb-a", "name": "USB"}], [{"id": "usb-b", "name": "USB"}]]
        with patch.object(devices, "get_windows_active_capture_endpoints", side_effect=scans), \
             patch.object(devices, "get_windows_wave_inputs", return_value=[]), \
             patch.object(sys, "platform", "win32"), \
             patch.dict(sys.modules, speech_recognition=sr):
            opts = devices.get_microphone_options()
        self.assertEqual(set(opts), {"default_microphone", "no_microphones"})
        self.assertFalse(opts["default_microphone"]["available"])
        audio.terminate.assert_called_once()

    def test_portaudio_unavailable_clean_no_devices(self):
        sr = MagicMock()
        sr.Microphone.get_pyaudio.side_effect = OSError("missing")
        with patch.object(devices, "get_windows_active_capture_endpoints", return_value=None), \
             patch.dict(sys.modules, speech_recognition=sr):
            choices = devices.get_microphone_options()
        self.assertEqual(list(choices), ["default_microphone", "no_microphones"])
        sr.Microphone.assert_not_called()

    def test_nonwindows_distinct_inputs_retained(self):
        # Pulse/etc. names can coincide. Avoid Windows alias heuristics on other systems.
        choices = self.enumerate([row(1, "USB", 0), row(2, "USB", 0)], None, "linux")
        self.assertEqual({item["index"] for item in self.named(choices).values()}, {1, 2})


class Selection(unittest.TestCase):
    def test_unique_old_index_migrates_to_preferred_route(self):
        choices = {"USB": {"index": 25, "name": "USB", "duplicate": False,
                            "endpoint_id": "usb-a", "available": True, "legacy_indices": [11, 25]}}
        self.assertEqual(session.select_device(choices, "USB", 11, False), 25)
        with self.assertRaises(OSError):
            session.select_device(choices, "USB", 11, True)
        with self.assertRaises(OSError):
            session.select_device(choices, "USB", 8, False)
        self.assertEqual(session.select_device(choices, "USB", 8, False, "usb-a"), 25)

    def test_same_name_conflict_never_silently_selects_other_device(self):
        options = {"USB [A]": {"index": 25, "name": "USB", "duplicate": True},
                   "USB [B]": {"index": 26, "name": "USB", "duplicate": True}}
        with self.assertRaises(OSError):
            session.select_device(options, "USB", 11, True)
        with self.assertRaises(OSError):
            session.select_device(options, "USB", 11, False)

    def test_legacy_index_without_name_does_not_choose_reused_index(self):
        options = {"USB": {"index": 25, "name": "USB", "duplicate": False},
                   "Unrelated": {"index": 11, "name": "Unrelated", "duplicate": False}}
        with self.assertRaises(OSError):
            session.select_device(options, None, 11, False)

    def test_unplugged_has_no_fallback_to_default_or_old_index(self):
        options = {"default_microphone": {"index": None, "name": None},
                   "Different Mic": {"index": 25, "name": "Different Mic"}}
        with self.assertRaises(OSError):
            session.select_device(options, "USB", 25, False)
        self.assertIsNone(session.select_device(options, None, None, False))


class WorkerIdentity(unittest.TestCase):
    def test_verified_route_remains_leased_through_capture_and_stale_ids_fail(self):
        from contextlib import contextmanager
        from threading import Event
        active = False
        events = []
        opts = {"default_microphone": {"index": None, "name": None, "kind": "default", "available": True},
                "USB": {"index": 25, "name": "USB", "endpoint_id": "usb-a", "available": True,
                        "legacy_indices": [11, 25]}}
        @contextmanager
        def inventory():
            nonlocal active
            active = True
            events.append("lease")
            try:
                yield opts
            finally:
                active = False
                events.append("release")
        def capture(sr, index, language, cancel, pipe):
            self.assertTrue(active, "PortAudio enumeration lease released before opening capture")
            self.assertEqual((index, language), (25, "uk-UA"))
            events.append("capture")
        with patch.object(session, "device_snapshot", side_effect=inventory), \
             patch.object(session, "capture", side_effect=capture) as fake_capture, \
             patch.dict(sys.modules, speech_recognition=MagicMock()):
            pipe = MagicMock()
            session.worker(Event(), pipe, ("USB", 8, True, "usb-a", "uk-UA"),
                           session.get_microphone_options)
            self.assertEqual(events, ["lease", "capture", "release"])
            self.assertFalse(active)
            fake_capture.assert_called_once()
            pipe.close.assert_called_once()
            for config in (("USB", 25, False, "usb-missing", "uk-UA"),
                           ("USB", 11, True, None, "uk-UA")):
                fake_capture.reset_mock()
                pipe.reset_mock()
                session.worker(Event(), pipe, config, session.get_microphone_options)
                fake_capture.assert_not_called()
                pipe.send.assert_any_call(("engine_error", "microphone_reselect"))
                self.assertFalse(active)
            opts.clear()
            opts["default_microphone"] = {"index": None, "name": None, "kind": "default", "available": False}
            fake_capture.reset_mock()
            pipe.reset_mock()
            session.worker(Event(), pipe, (None, None, False, None, "uk-UA"), session.get_microphone_options)
            fake_capture.assert_not_called()
            pipe.send.assert_any_call(("engine_error", "microphone_reselect"))
            self.assertFalse(active)


class UI(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(TemporaryDirectory())
        self.path = Path(tmp) / "settings.json"
        self.enterContext(patch("storage.portable_path", return_value=self.path))
        self.enterContext(patch.dict(sys.modules, customtkinter=MagicMock(),
                                     tkinter=MagicMock(), speech_recognition=MagicMock()))
        self.enterContext(patch.object(session.Session, "start"))
        self.ui = runpy.run_path(str(ENTRY), run_name="__main__")["start"].__globals__
        self.addCleanup(self.ui["diagnostics"].close)
        self.ui["session"].start.reset_mock()

    def test_selected_active_mic_survives_unplug_and_replug(self):
        ui = self.ui
        usb = {"USB": {"index": 25, "name": "USB", "duplicate": False, "endpoint_id": "usb-a", "available": True}}
        ui["apply_message"]("devices", usb)
        ui["set_microphone"]("USB")
        self.assertEqual(ui["data"]["mic_index"], 25)
        ui["set_microphone"]("Stale unavailable choice")
        self.assertEqual(ui["data"]["mic_name"], "USB")
        self.assertEqual(ui["data"]["mic_index"], 25)
        ui["apply_message"]("devices", {})
        self.assertEqual(ui["data"]["mic_name"], "USB")
        self.assertEqual(ui["data"]["mic_index"], 25)
        ui["set_microphone"]("Stale unavailable choice")
        self.assertEqual(ui["data"]["mic_name"], "USB")
        self.assertEqual(ui["data"]["mic_index"], 25)
        self.assertIn(ui["get_text"]("microphone_unavailable"), ui["get_current_microphone_label"]())
        ui["apply_message"]("devices", {"USB": {"index": 31, "name": "USB", "duplicate": False, "endpoint_id": "usb-a", "available": True}})
        self.assertEqual(ui["get_current_microphone_label"](), "USB")
        self.assertEqual(ui["data"]["mic_index"], 31)
        self.assertEqual(ui["data"]["mic_name"], "USB")
        ui["session"].start.assert_not_called()

    def test_ambiguous_legacy_profile_requires_explicit_reselection(self):
        ui = self.ui
        ui["data"].update(mic_name="USB", mic_index=11, mic_duplicate=True)
        usb = {"USB": {"index": 25, "name": "USB", "duplicate": False,
                       "endpoint_id": "usb-a", "available": True, "legacy_indices": [11, 25]}}
        ui["apply_message"]("devices", usb)
        self.assertEqual(ui["data"]["mic_index"], 11)
        self.assertNotEqual(ui["get_current_microphone_label"](), "USB")
        ui["set_microphone"]("USB")
        self.assertEqual(ui["data"]["mic_index"], 25)
        self.assertEqual(ui["get_current_microphone_label"](), "USB")
        self.assertFalse(ui["data"]["mic_duplicate"])
        ui["session"].start.assert_not_called()

    def test_system_default_preserved_and_no_cloud_start(self):
        ui = self.ui
        ui["apply_message"]("devices", {"USB": {"index": 25, "name": "USB", "duplicate": False, "endpoint_id": "usb-a", "available": True}})
        self.assertEqual(ui["get_current_microphone_label"](), ui["get_text"]("default_microphone"))
        self.assertIsNone(ui["data"]["mic_index"])
        ui["set_microphone"]("USB")
        ui["set_microphone"](ui["get_text"]("default_microphone"))
        self.assertIsNone(ui["data"]["mic_index"])
        self.assertIsNone(ui["data"]["mic_name"])
        self.assertEqual(ui["get_current_microphone_label"](), ui["get_text"]("default_microphone"))
        ui["session"].start.assert_not_called()
