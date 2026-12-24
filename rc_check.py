"""Opt-in frozen smoke test of the real Google request path with no network or mic."""
import importlib.util
import json
import multiprocessing as mp
import os
from pathlib import Path
import sys
import time
from urllib.parse import parse_qs, urlsplit


def deny_network(event, args):
    if event in ("socket.connect", "socket.getaddrinfo", "socket.sendto", "socket.sendmsg"):
        raise PermissionError("Network forbidden in packaged self-test")


def check_endpoint_counts(pyaudio, enumerate_devices, result):
    """Opt-in actual Windows endpoint enumeration; never capture or log names/IDs."""
    from devices import get_windows_active_capture_endpoints, endpoint_signature
    original_open = pyaudio.PyAudio.open
    opened = 0

    def deny_open(*args, **kwargs):
        nonlocal opened
        opened += 1
        raise PermissionError("No input streams in endpoint self-test")

    pyaudio.PyAudio.open = deny_open
    try:
        before = get_windows_active_capture_endpoints()
        choices = enumerate_devices()
        after = get_windows_active_capture_endpoints()
        assert before is not None and after is not None
        assert endpoint_signature(before) == endpoint_signature(after)
        expected = {e["id"] for e in after}
        endpoints = [entry for entry in choices.values() if entry.get("endpoint_id")]
        assert len(endpoints) == len(expected)
        assert {e["endpoint_id"] for e in endpoints} == expected
        assert "default_microphone" in choices
        assert len(choices) == 1 + len(endpoints) + (not expected)
        assert opened == 0
        result["active_endpoint_count"] = len(expected)
        result["listed_endpoint_count"] = len(endpoints)
        result["available_endpoint_count"] = sum(bool(e["available"]) for e in endpoints)
        result["streams_opened"] = opened
        result["endpoint_count_match"] = True
    except Exception:
        # No labels or Windows IDs may appear in the test report.
        raise RuntimeError("Read-only endpoint count verification failed") from None
    finally:
        pyaudio.PyAudio.open = original_open


def probe(pipe, enumerate_devices, check_devices=False):
    sys.addaudithook(deny_network)
    result = {"ok": False, "stage": "import"}
    try:
        import pyaudio
        import speech_recognition as sr
        from speech_recognition.audio import get_flac_converter
        from speech_recognition.recognizers import google
        from session import GOOGLE_ENDPOINT

        result["devices_imported"] = callable(enumerate_devices) and bool(pyaudio.PyAudio)
        assert result["devices_imported"]
        try:
            sys.audit("socket.connect")
        except PermissionError:
            result["network_guard"] = True
        else:
            raise RuntimeError("Missing network guard")
        banned = ("faster_whisper", "ctranslate2", "onnxruntime", "av", "numpy",
                  "huggingface_hub", "tokenizers", "whisper", "torch", "vosk")
        result["no_offline_runtime"] = all(importlib.util.find_spec(name) is None for name in banned)
        assert result["no_offline_runtime"]
        if check_devices and sys.platform == "win32":
            result["stage"] = "endpoints"
            check_endpoint_counts(pyaudio, enumerate_devices, result)

        result["stage"] = "flac"
        converter = Path(get_flac_converter()).resolve()
        assert converter.is_relative_to(Path(sys._MEIPASS).resolve()) and converter.is_file()
        result["bundled_flac"] = True
        audio = sr.AudioData(bytes(32000), 16000, 2)
        assert audio.get_flac_data().startswith(b"fLaC")

        result["stage"] = "google_mock"
        langs = ("uk-UA", "ru-RU", "en-US")
        seen = []

        def mock(request, timeout):
            parts = urlsplit(request.full_url)
            assert parts.scheme == "https" and parts.hostname == "www.google.com"
            assert parts.path == "/speech-api/v2/recognize"
            assert request.data.startswith(b"fLaC")
            assert request.get_header("Content-type") == "audio/x-flac; rate=16000"
            seen.append(parse_qs(parts.query)["lang"][0])
            assert timeout == 5
            return '{"result":[{"alternative":[{"transcript":"Mock phrase","confidence":0.99}]}]}'

        recognizer = sr.Recognizer()
        recognizer.operation_timeout = 5
        old = google.obtain_transcription
        try:
            google.obtain_transcription = mock
            for lang in langs:
                assert recognizer.recognize_google(
                    audio, language=lang,
                    endpoint=GOOGLE_ENDPOINT) == "Mock phrase"
        finally:
            google.obtain_transcription = old
        assert seen == list(langs)
        result["mock_google_languages"] = seen
        result["stage"] = "complete"
        result["ok"] = True
    except Exception as error:
        result["exception"] = type(error).__name__
        result["details"] = str(error)[:400]
    finally:
        pipe.send(result)
        pipe.close()


def run_check(root, catalog, enumerate_devices, icon_ok):
    if not getattr(sys, "frozen", False):
        return 2
    started = time.monotonic()
    ctx = mp.get_context("spawn")
    rx, tx = ctx.Pipe(False)
    proc = ctx.Process(target=probe, args=(tx, enumerate_devices, os.environ.get("WC_RC_CHECK_DEVICES") == "1"))
    proc.start()
    tx.close()
    try:
        result = rx.recv() if rx.poll(60) else {"ok": False, "stage": "timeout"}
    except EOFError:
        result = {"ok": False, "stage": "worker exited"}
    finally:
        rx.close()
        proc.join(3)
        if proc.is_alive():
            proc.terminate()
            proc.join()
    result.update(ui=True, icon=bool(icon_ok), languages=list(catalog.languages), exitcode=proc.exitcode,
                  seconds=round(time.monotonic() - started, 3))
    result["ok"] = result["ok"] and bool(icon_ok) and not catalog.unavailable and proc.exitcode == 0
    proc.close()
    with (root / "self-test.json").open("w", encoding="utf-8") as out:
        json.dump(result, out, indent=2)
    return 0 if result["ok"] else 1