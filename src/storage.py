"""Portable settings. Only the GUI process owns a Store."""
import json
import os
import sys
import tempfile
import threading
from contextlib import contextmanager
from copy import deepcopy
from pathlib import Path
from uuid import uuid4


def portable_root(entry, platform):
    """Writable data accompanies the executable, or the whole signed macOS bundle."""
    root = Path(entry).absolute().parent
    if (platform == "darwin" and root.parts[-2:] == ("Contents", "MacOS")
            and root.parent.parent.suffix == ".app"):
        return root.parent.parent.parent
    return root


def portable_path(directory):
    path = os.path.abspath(directory)
    if os.name == "nt" and not path.startswith("\\\\?\\") and len(path) >= 190:
        path = "\\\\?\\UNC\\" + path[2:] if path.startswith("\\\\") else "\\\\?\\" + path
    return Path(path) / "settings.json"


def defaults():
    return dict(count=0, phrases=["плюс одна смерть"], overlay_text="Смерті",
                mic_index=None, mic_name=None, mic_endpoint_id=None, language="ru-RU", ui_lang="ua",
                log_enabled=True, window_geometry="600x500",
                stt_engine="google", google_consent_pending=True)


def unique_object(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate JSON keys")
    return result


def decode(raw):
    obj = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique_object)
    if not isinstance(obj, dict):
        raise ValueError("Expected an object")
    data = defaults() | obj
    index = data["mic_index"]
    if not (type(data["count"]) is int and data["count"] >= 0
            and isinstance(data["phrases"], list)
            and all(isinstance(p, str) for p in data["phrases"])
            and isinstance(data["overlay_text"], str)
            and isinstance(data["window_geometry"], str)
            and (index is None or type(index) is int and index >= 0)
            and (data["mic_name"] is None or isinstance(data["mic_name"], str))
            and (data["mic_endpoint_id"] is None or (isinstance(data["mic_endpoint_id"], str)
                 and bool(data["mic_endpoint_id"].strip()) and "\x00" not in data["mic_endpoint_id"]))
            and isinstance(data.get("mic_duplicate", False), bool)
            and isinstance(data["log_enabled"], bool)
            and isinstance(data["google_consent_pending"], bool)
            and data["ui_lang"] in ("ua", "ru", "en")
            and data["language"] in ("uk-UA", "ru-RU", "en-US")):
        raise ValueError("Invalid settings")
    encode(data)  # Validate extensions before discarding obsolete engine fields.
    if data["stt_engine"] != "google":
        data["google_consent_pending"] = True
    data["stt_engine"] = "google"
    data.pop("whisper_device", None)
    data.pop("whisper_model", None)
    return data


def encode(data):
    return json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2).encode("utf8")


def read(path):
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None


def replace(path, raw):
    stream = tempfile.NamedTemporaryFile(dir=path.parent, prefix="settings.json.",
                                         suffix=".tmp", delete=False)
    temp = Path(stream.name)
    try:
        with stream:
            if stream.write(raw) != len(raw):
                raise OSError("Short write")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


@contextmanager
def writer_lock(path):
    # Serialize independent app instances as well as threads.
    with path.open("a+b") as handle:
        handle.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield  # Closing the handle releases the lock.


class Store:
    def __init__(self, path):
        self.path = Path(path)
        self.backup = self.path.with_suffix(".json.bak")
        self.lock = threading.RLock()
        self.blocked = True
        self.notice = None

    def load(self):
        with self.lock:
            self.blocked = True
            self.notice = None
            try:
                self.original = read(self.path)
                if self.original is not None:
                    try:
                        data = decode(self.original)
                    except (ValueError, RecursionError):
                        data = None
                else:
                    data = None
                if data is None:
                    backup = read(self.backup)
                    if backup is None and self.original is None:
                        data = defaults()
                    elif backup is None:
                        raise ValueError("Missing backup")
                    else:
                        data = decode(backup)
                        self.notice = "recovered"
                        data["google_consent_pending"] = True
                self.blocked = False
                return data
            except (OSError, ValueError, RecursionError):
                self.notice = "blocked"
                return defaults()

    def save(self, data):
        with self.lock:
            if self.blocked:
                raise PermissionError("Settings are read-only")
            raw = encode(decode(encode(deepcopy(data))))
            with writer_lock(self.path.with_suffix(".json.lock")):
                if read(self.path) != self.original:
                    raise OSError("Settings changed externally")
                if self.notice == "recovered":
                    if self.original is not None:
                        archive = self.path.with_suffix(".json.corrupt-" + uuid4().hex)
                        replace(archive, self.original)
                elif self.original != raw or read(self.backup) is None:
                    replace(self.backup, self.original or raw)
                if self.original != raw:
                    replace(self.path, raw)
                self.original = raw
                self.notice = None
