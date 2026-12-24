"""Google-only frozen portable release contracts with no live model, microphone or network."""

import json
from pathlib import Path
import pickle
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from tests import ROOT, SRC
from devices import get_microphone_options
from packaging_rc import assemble
import storage


class PortableReleaseTests(unittest.TestCase):
    def test_google_defaults_in_frozen_mode_and_relocation(self):
        with TemporaryDirectory() as temp, patch.object(sys, "frozen", True, create=True):
            root = Path(temp) / "Лічильник"
            root.mkdir()
            store = storage.Store(root / "settings.json")
            prefs = store.load()
            self.assertEqual(prefs["stt_engine"], "google")
            self.assertNotIn("whisper_model", prefs)
            self.assertNotIn("whisper_device", prefs)
            prefs.update(count=19, language="en-US")
            store.save(prefs)
            moved = root.rename(Path(temp) / "Moved 例")
            prefs = storage.Store(moved / "settings.json").load()
            self.assertEqual(prefs["count"], 19)
            self.assertEqual(prefs["language"], "en-US")
            self.assertEqual(prefs["stt_engine"], "google")
            self.assertFalse((moved / "models").exists())

    def test_explicit_google_preserved(self):
        with TemporaryDirectory() as temp, patch.object(sys, "frozen", True, create=True):
            path = Path(temp) / "settings.json"
            path.write_text(json.dumps({"stt_engine": "google"}), encoding="utf8")
            self.assertEqual(storage.Store(path).load()["stt_engine"], "google")

    def test_legacy_offline_consent_is_required_and_persistent(self):
        with TemporaryDirectory() as temp, patch.object(sys, "frozen", True, create=True):
            path = Path(temp) / "settings.json"
            path.write_text(json.dumps({"stt_engine": "faster_whisper", "whisper_model": "models/base"}),
                            encoding="utf8")
            store = storage.Store(path)
            prefs = store.load()
            self.assertEqual(prefs["stt_engine"], "google")
            self.assertTrue(prefs["google_consent_pending"])
            store.save(prefs)
            self.assertTrue(storage.Store(path).load()["google_consent_pending"])
            self.assertNotIn("whisper_model", prefs)

    def test_release_has_no_local_engine_module_or_model_inputs(self):
        # The removed backend must not be importable from the checkout. The assembler
        # can produce a standalone Google build without any model or weights input.
        import inspect
        self.assertFalse((SRC / "engines.py").exists() or (ROOT / "engines.py").exists())
        self.assertNotIn("model", inspect.signature(assemble.assemble).parameters)
        self.assertFalse((assemble.HERE / "model-lock.json").exists())

    def test_release_payload_rejects_offline_or_personal_files(self):
        rejected = (
            "models/base/model.bin", "_internal/faster_whisper/__init__.py",
            "_internal/CTranslate2/_ext.pyd", "cache/huggingface/token",
            "_internal/onnxruntime/capi", "_internal/tokenizers/tokenizers.pyd",
            "_internal/Silero-VAD.onnx", "Any.gguf", "_internal/cublas64.dll",
            "settings.json", "settings.json.bak", "wordcounter.log.2", "self-test.json",
        )
        for name in rejected:
            self.assertTrue(assemble.unexpected_payload(name), name)
        for name in ("WordCounter.exe", "_internal/python312.dll", "locales/uk.json",
                     "LICENSES/Tk.txt", "_internal/speech_recognition/flac-win32.exe"):
            self.assertFalse(assemble.unexpected_payload(name), name)

    def test_signal_icon_assets_share_vector_and_png_frame(self):
        import struct
        root = ROOT / "assets"
        png = (root / "signal-icon.png").read_bytes()
        ico = (root / "signal-icon.ico").read_bytes()
        self.assertEqual(png[:8], b"\x89PNG\r\n\x1a\n")
        self.assertEqual(struct.unpack_from(">II", png, 16), (32, 32))
        reserved, icon_type, count = struct.unpack_from("<HHH", ico)
        self.assertEqual((reserved, icon_type), (0, 1))
        entries = [struct.unpack_from("<BBBBHHII", ico, 6 + 16 * i) for i in range(count)]
        sizes = [w or 256 for w, *_ in entries]
        self.assertEqual(sizes, [16, 24, 32, 48, 64, 128, 256])
        import zlib
        chunks, cursor = [], 8
        while cursor < len(png):
            length, kind = struct.unpack_from(">I4s", png, cursor)
            if kind == b"IDAT":
                chunks.append(png[cursor+8:cursor+8+length])
            cursor += 12 + length
        raw = zlib.decompress(b"".join(chunks))
        self.assertEqual(len(raw), (32*4+1)*32)
        self.assertTrue(all(raw[row*(32*4+1)] == 0 for row in range(32)))
        rgba = b"".join(raw[row*(32*4+1)+1:(row+1)*(32*4+1)] for row in range(32))
        for w, h, _, _, planes, bits, length, offset in entries:
            self.assertEqual(w, h)
            self.assertEqual((planes, bits), (1, 32))
            self.assertLessEqual(offset + length, len(ico))
            frame = ico[offset:offset+length]
            size = w or 256
            header, width, height, planes, bits, comp, pixels = struct.unpack_from("<IiiHHII", frame)
            self.assertEqual((header, width, height, planes, bits, comp, pixels),
                             (40, size, size*2, 1, 32, 0, size*size*4))
            bgra = frame[40:40+pixels]
            self.assertTrue(all(value == 255 for value in bgra[3::4]))
            self.assertEqual(set(frame[40+pixels:]), {0})
            if size == 32:
                top_down = b"".join(bgra[row*size*4:(row+1)*size*4] for row in range(size-1,-1,-1))
                self.assertEqual(rgba[0::4], top_down[2::4])
                self.assertEqual(rgba[1::4], top_down[1::4])
                self.assertEqual(rgba[2::4], top_down[0::4])
                self.assertEqual(rgba[3::4], top_down[3::4])
        svg = (root / "signal-icon.svg").read_text(encoding="utf8").lower()
        self.assertIn("#7be7de", svg)
        self.assertIn("#182a2e", svg)
        self.assertIn("polyline", svg)

    def test_mascot_assets_are_small_and_decode_without_playback(self):
        import hashlib
        import struct
        import wave
        assets = ROOT / "assets"
        raw = (assets / "mascot-head.png").read_bytes()
        self.assertEqual(raw[:8], b"\x89PNG\r\n\x1a\n")
        self.assertEqual(struct.unpack_from(">II", raw, 16), (816, 816))
        self.assertEqual(len(raw), 66076)
        # Hash of the approved distributable PNG.
        expected_png = "f694104f8673e21830af19169f34f75421a3ff1e30bae565b7adace88a8fdd7a"
        self.assertEqual(hashlib.sha256(raw).hexdigest(), expected_png)
        wav = assets / "mascot-meow.wav"
        expected_wav = "8bee38896474d424cc34c7ec95cf757f88c1355de963698af50b0a30cd1c5782"
        self.assertEqual(hashlib.sha256(wav.read_bytes()).hexdigest(), expected_wav)
        with wave.open(str(wav), "rb") as sound:
            self.assertEqual(sound.getcomptype(), "NONE")
            self.assertEqual((sound.getnchannels(), sound.getsampwidth(), sound.getframerate(), sound.getnframes()),
                             (1, 2, 48000, 40681))
            pcm = sound.readframes(sound.getnframes())
            values = [abs(v) for (v,) in struct.iter_unpack("<h", pcm)]
            self.assertGreater(max(values), 0)
            self.assertLess(max(values), 32767)
        provenance = (assets / "mascot-attribution.txt").read_text(encoding="utf8")
        self.assertIn("confirmed permission to redistribute", provenance)
        self.assertIn("supplied mascot assets", provenance)
        self.assertIn("does not establish a public-domain dedication", provenance)
        self.assertIn("MIT software license applies to the software code", provenance)

    def test_device_function_resolves_outside_main(self):
        self.assertEqual(get_microphone_options.__module__, "devices")
        self.assertIs(pickle.loads(pickle.dumps(get_microphone_options)), get_microphone_options)
