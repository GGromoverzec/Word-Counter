"""Read complete UI catalogs from resources beside this module."""
import json
from pathlib import Path
from string import Formatter


import sys

if getattr(sys, "frozen", False):
    from storage import portable_root
    LOCALES = portable_root(sys.executable, sys.platform) / "locales"
else:
    LOCALES = Path(__file__).resolve().with_name("locales")
FILES = {"ua": "uk.json", "ru": "ru.json", "en": "en.json"}
KEYS = frozenset("""
    current_count attention enabled one_per_line log_memory
    tabs start stop reset set_count_label set_count_btn count_error_title count_error_text
    log_enabled overlay ui_lang speech_lang microphone default_microphone no_microphones
    counter_text_label phrases_label save_text_btn save_phrases_btn listening idle processing
    reset_title reset_text recovered blocked save_failed locale_warning
    undo undo_global undo_unavailable undo_conflict
    engine_tab engine_google cloud_notice cloud_confirm version_label portable_label
    google_unavailable microphone_error microphone_reselect microphone_unavailable session_timeout session_crash
""".split())


def _unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate translation key")
    return result


def read_locale(path):
    texts = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=_unique)
    if not isinstance(texts, dict) or texts.keys() != KEYS:
        raise ValueError("Unexpected translation keys")
    tabs = texts["tabs"]
    if not isinstance(tabs, list) or len(tabs) != 4:
        raise ValueError("Expected four tab names")
    for key, value in texts.items():
        expected = ["files", "language"] if key == "locale_warning" else []
        for text in tabs if key == "tabs" else [value]:
            if not isinstance(text, str) or not text.strip() or "\x00" in text:
                raise ValueError(f"Invalid text for {key}")
            text.encode("utf-8")  # JSON escapes may contain lone surrogates.
            fields = []
            for _, field, spec, conversion in Formatter().parse(text):
                if spec or conversion:
                    raise ValueError(f"Unexpected formatting for {key}")
                if field is not None:
                    fields.append(field)
            if sorted(fields) != expected:
                raise ValueError(f"Invalid placeholders for {key}")
    if len(set(tabs + [texts["engine_tab"]])) != 5:
        raise ValueError("Duplicate tab names")
    return texts


class Catalog:
    def __init__(self, directory=None):
        directory = LOCALES if directory is None else Path(directory)
        self.languages = {}
        self.unavailable = []
        for code, filename in FILES.items():
            try:
                self.languages[code] = read_locale(directory / filename)
            except (OSError, ValueError, RecursionError):
                self.unavailable.append(filename)
        if not self.languages:
            raise ValueError("No valid UI translations. Restore uk.json, ru.json and en.json in locales/.")

    def resolve(self, code):
        if code not in FILES:
            raise ValueError("Unsupported UI language")
        if code in self.languages:
            return code
        return next(lang for lang in ("ua", "en", "ru") if lang in self.languages)

    def get(self, code, key):
        return self.languages[self.resolve(code)][key]
