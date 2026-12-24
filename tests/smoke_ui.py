from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import inspect
import multiprocessing as mp
import sys
if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tests import ENTRY
import storage
import runpy

import customtkinter as ctk
from session import Session


real_loop = ctk.CTk.mainloop


def smoke(app):
    ui = inspect.currentframe().f_back.f_globals
    assert not ui["history"].available
    assert ui["undo_button"].cget("state") == "disabled"
    assert ui["shortcut"].binding is None
    if ui["DATA_FILE"].exists():
        assert ui["data"]["stt_engine"] == "google"
        assert ui["data"].get("google_consent_pending")
        assert "whisper_model" not in ui["data"]
        assert ui["data"]["count"] == 47 and not ui["data"]["log_enabled"]
    app.withdraw()
    langs = iter(("en", "ru", "ua"))
    errors = []

    def check():
        lang = next(langs, None)
        if lang:
            previous = list(ui["log_lines"])
            ui["set_ui_lang"](lang)
            title = {"ua": "Головне", "ru": "Главное", "en": "Main"}[lang]
            assert ui["tabview"].get() == title
            assert ui["status_label"].cget("text") == ui["get_text"]("idle")
            assert ui["log_switch"].cget("text") == ui["get_text"]("log_enabled")
            assert ui["log_box"].get("1.0", "end").splitlines()[:len(previous)] == previous
            assert ui["undo_button"].cget("text") == ui["get_text"]("undo")
            if ui["shortcut"].supported:
                assert not ui["shortcut_switch"].get()
            ui["tabview"].set(ui["get_text"]("engine_tab"))
            assert not hasattr(ui["engine_panel"], "menu")
            assert ui["engine_panel"].notice.cget("text") == ui["get_text"]("cloud_notice")
            assert ui["start_button"].cget("text") == ui["get_text"]("start")
            assert ui["session"].start.call_count == 1  # Initial device scan only.
            ui["tabview"].set(title)
            ui["data"].update(count=0, phrases=["cat"])
            ui["apply_message"]("text", "cat, CAT cat")
            assert ui["count_entry"].get() == "3"
            visible = ui["log_box"].get("1.0", "end").strip()
            assert bool(visible) == ui["data"]["log_enabled"]
            assert ui["undo_button"].cget("state") == "normal"
            ui["undo_button"].invoke()
            assert ui["count_entry"].get() == "2"
            ui["toggle_overlay_mode"]()
            with patch.object(ui["overlay_actions"], "tk_popup"):
                ui["overlay_menu"](type("Event", (), {"x_root": 0, "y_root": 0})())
            assert ui["overlay_actions"].entrycget(0, "label") == ui["get_text"]("undo")
            ui["overlay_actions"].invoke(0)
            assert ui["data"]["count"] == 1
            ui["toggle_overlay_mode"]()
            ui["undo_button"].invoke()
            assert ui["count_entry"].get() == "0"
            assert ui["undo_button"].cget("state") == "disabled"
            app.after(350, check)
            return
        field = ui["count_entry"]
        field.delete(0, "end")
        field.insert(0, "47")
        ui["set_counter"]()
        assert ui["data"]["count"] == 47
        ui["undo_last"]()
        assert ui["data"]["count"] == 47
        ui["log_switch"].deselect()
        ui["toggle_log"]()
        ui["write_log"]("hidden")
        assert not ui["log_lines"]
        assert not ui["log_box"].get("1.0", "end").strip()

        ui["on_close"]()

    def fail(kind, value, traceback):
        errors.append(value)
        app.quit()

    app.report_callback_exception = fail
    app.after(350, check)
    real_loop(app)
    if errors:
        raise errors[0]
    saved = storage.Store(ui["DATA_FILE"]).load()
    assert saved["count"] == 47 and not saved["log_enabled"]
    assert saved["window_geometry"]
    print("Tk smoke PASS")


def launch(temp, restart):
    path = Path(temp) / "settings.json"
    assert path.exists() == restart
    with (patch("storage.portable_path", return_value=path),
          patch.object(Session, "start"), patch.object(ctk.CTk, "mainloop", smoke)):
        runpy.run_path(str(ENTRY), run_name="__main__")


if __name__ == "__main__":
    with TemporaryDirectory() as temp:
        for restart in (False, True):
            process = mp.Process(target=launch, args=(temp, restart))
            process.start()
            process.join(15)
            if process.is_alive():
                process.terminate()
                process.join()
                raise TimeoutError("Tk did not close")
            assert process.exitcode == 0
            process.close()
