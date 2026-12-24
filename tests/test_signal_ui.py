"""Native Signal UI regression. The app uses temporary settings and no audio, network or global shortcut.

Run in the same Python environment as the desktop application:
    python -m unittest test_signal_ui
Each case gets a fresh Tk interpreter in a subprocess. May skip only if Tk has no display.
"""
from contextlib import ExitStack
import inspect

import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

# Also executed as a standalone child process by the native UI test.
if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tests import ROOT, ENTRY
HERE = ROOT


def flush(app, duration=0.16):
    stop = time.monotonic() + duration
    while time.monotonic() < stop:
        app.update()
        time.sleep(.008)
    app.update_idletasks()


def inside(root, widget):
    x, y = widget.winfo_rootx() - root.winfo_rootx(), widget.winfo_rooty() - root.winfo_rooty()
    w, h = widget.winfo_width(), widget.winfo_height()
    return bool(widget.winfo_ismapped() and w > 1 and h > 1 and
                x >= -1 and y >= -1 and x + w <= root.winfo_width() + 1 and
                y + h <= root.winfo_height() + 1), (x, y, w, h)


def children(widget):
    for child in widget.winfo_children():
        yield child
        yield from children(child)


def get_button(root, command):
    import customtkinter as ctk
    return next(w for w in children(root) if isinstance(w, ctk.CTkButton)
                and w.cget("command") is command)


def replace(entry, text):
    entry.delete(0, "end")
    entry.insert(0, text)


def save_test_window(app, name):
    """Optional Windows evidence: render only this freshly created Tk client, never the desktop."""
    import ctypes as c
    import ctypes.wintypes as w
    import struct
    import zlib

    u, g = c.windll.user32, c.windll.gdi32

    def api(dll, name, restype, *types):
        fn = getattr(dll, name)
        fn.argtypes, fn.restype = types, restype
        return fn

    getdc = api(u, "GetDC", w.HDC, w.HWND)
    release = api(u, "ReleaseDC", c.c_int, w.HWND, w.HDC)
    compatible_dc = api(g, "CreateCompatibleDC", w.HDC, w.HDC)
    bitmap = api(g, "CreateCompatibleBitmap", w.HBITMAP, w.HDC, c.c_int, c.c_int)
    select = api(g, "SelectObject", w.HGDIOBJ, w.HDC, w.HGDIOBJ)
    printwindow = api(u, "PrintWindow", w.BOOL, w.HWND, w.HDC, w.UINT)
    dibits = api(g, "GetDIBits", c.c_int, w.HDC, w.HBITMAP, w.UINT, w.UINT, c.c_void_p, c.c_void_p, w.UINT)
    delete = api(g, "DeleteObject", w.BOOL, w.HGDIOBJ)
    delete_dc = api(g, "DeleteDC", w.BOOL, w.HDC)
    hwnd = app.winfo_id()
    width, height = app.winfo_width(), app.winfo_height()
    assert width > 10 and height > 10
    dc = getdc(hwnd)
    memory = compatible_dc(dc)
    bmp = bitmap(dc, width, height)
    old = select(memory, bmp)
    try:
        assert printwindow(hwnd, memory, 3), "Cannot capture the test window"
        select(memory, old)
        info = c.create_string_buffer(struct.pack("<IiiHHIIiiII", 40, width, -height, 1, 32, 0, 0, 0, 0, 0, 0))
        pixels = c.create_string_buffer(width * height * 4)
        assert dibits(dc, bmp, 0, height, pixels, info, 0) == height
    finally:
        select(memory, old)
        delete(bmp)
        delete_dc(memory)
        release(hwnd, dc)
    pixels = pixels.raw
    rgb = bytearray(width * height * 3)
    rgb[0::3], rgb[1::3], rgb[2::3] = pixels[2::4], pixels[1::4], pixels[0::4]
    colors = set(zip(rgb[0::3], rgb[1::3], rgb[2::3]))
    assert len(colors) > 40, ("Unusable native screenshot", name, len(colors))
    raw = b"".join(b"\0" + rgb[y*width*3:(y+1)*width*3] for y in range(height))

    def chunk(key, data):
        return struct.pack(">I", len(data)) + key + data + struct.pack(">I", zlib.crc32(key + data) & 0xffffffff)
    prefix = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
    path = HERE / "work" / "signal-qa" / (name + ".png")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(prefix + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))
    print("Native capture:", path.name, width, height, len(colors), "colors")



def check_layout(app, ui):
    import customtkinter as ctk
    checked = 0
    for scaling, resolution in ((1.0, "600x500"), (1.5, "600x500"), (1.0, "840x650"), (1.0, "475x465")):
        ctk.set_widget_scaling(scaling)
        ctk.set_window_scaling(scaling)
        app.geometry(resolution)
        flush(app)
        for language in ("ua", "ru", "en"):
            ui["set_ui_lang"](language)
            flush(app)
            tabs = ui["get_text"]("tabs") + [ui["get_text"]("engine_tab")]
            assert len(set(tabs)) == 5
            for tab, widget in zip(tabs, ["start_button", "mic_menu", "phrases_box", "log_box", "engine_panel"]):
                book = ui["tabview"]
                if hasattr(book, "buttons"):
                    book.buttons[tab].invoke()
                else:
                    book.set(tab)
                flush(app)
                element = ui[widget].notice if widget == "engine_panel" else ui[widget]
                assert element.winfo_ismapped(), (scaling, language, tab, widget)
                assert ui["tabview"].get() == tab
                # Traverse only mapped widgets: hidden Settings text must not pollute Main/tab chrome.
                def labels(root):
                    result = []
                    for item in children(root):
                        if isinstance(item, ctk.CTkLabel) and item.winfo_ismapped():
                            result.append((item, item.cget("text")))
                    return result
                mast_labels = labels(ui["mast"])
                assert [label for _, label in mast_labels if label] == ["WordCounter"], mast_labels
                assert inside(app, ui["mast"])[0]
                from tkinter import Canvas
                logo = [item for item in children(ui["mast"]) if isinstance(item, Canvas) and item.find_withtag("badge")]
                assert len(logo) == 1 and inside(app, logo[0])[0], (language, resolution, logo)
                assert logo[0].winfo_width() >= 24 and logo[0].winfo_height() >= 24
                assert len(logo[0].find_withtag("badge")) == 4
                assert ui["status_label"].cget("text") == ui["get_text"]("idle")
                texts = labels(app)
                assert all("SIGNAL / 01" not in str(label) for _, label in texts)
                if widget != "mic_menu":
                    assert not ui["version_label"].winfo_ismapped() and not ui["portable_label"].winfo_ismapped()
                    assert all(ui["APP_VERSION"] not in str(label) and "PORTABLE" not in str(label).upper()
                               for _, label in texts), (language, tab, texts)
                if widget == "mic_menu":
                    version = [(item, label) for item, label in texts if ui["APP_VERSION"] in str(label)]
                    assert version and all(inside(app, item)[0] for item, _ in version), (language, texts)
                    assert ui["version_label"].winfo_ismapped()
                    assert ui["portable_label"].winfo_ismapped()
                    assert ui["portable_label"].cget("text") == ui["get_text"]("portable_label")
                    assert inside(app, ui["portable_label"])[0]
                if widget == "start_button":
                    assert ui["start_button"].cget("text") == {"ua": "Старт", "ru": "Старт", "en": "Start"}[language]
                    assert not any(ui["get_text"]("cloud_notice") in str(label) for _, label in texts)
                    if "cloud_label" in ui:
                        assert not ui["cloud_label"].winfo_ismapped()
                    positions = {}
                    for action in ("start", "stop", "reset_counter", "undo_last", "toggle_overlay_mode", "set_counter"):
                        button = get_button(app, ui[action])
                        visible, positions[action] = inside(app, button)
                        assert visible, (scaling, language, resolution, action, positions[action], app.geometry())
                        label = getattr(button, "_text_label", None)
                        if label is not None:
                            available = button.winfo_width()
                            assert label.winfo_reqwidth() <= available, (
                                "Clipped action label", language, resolution, action,
                                button.cget("text"), label.winfo_reqwidth(), available)
                    assert inside(app, ui["count_entry"])[0]
                    if "count_value" in ui:
                        assert inside(app, ui["count_value"])[0]
                        assert ui["count_value"].cget("text_color").lower() == "#7be7de"
                    sx, sy, sw, sh = positions["start"]
                    tx, ty, tw, th = positions["stop"]
                    assert sx + sw <= tx and abs(sy - ty) <= 3, ("Signal transport row", positions)
                    assert len({p for p in positions.values()}) == len(positions)
                if (sys.platform == "win32" and os.environ.get("WORDCOUNTER_TEST_PNG") == "1" and
                        language == "ua" and scaling == 1 and resolution == "600x500"):
                    save_test_window(app, "signal-600x500-" + widget)
                checked += 1
    print("Layout: %d locale/tab/size combinations; all Main actions fit, Start and Stop share one row." % checked)
    assert checked == 60


def check_actions(app, ui):

    ui["set_ui_lang"]("ua")
    flush(app)
    s = get_button(app, ui["start"])
    t = get_button(app, ui["stop"])
    session = ui["session"]
    # Model a live process without spawning a worker, polling a device or sending audio.
    session.poll = Mock()
    session.cancel = Mock()
    session.start.side_effect = lambda *args: setattr(session, "process", Mock())
    n = session.start.call_count
    with patch.object(ui["messagebox"], "askyesno", return_value=False) as ask:
        s.invoke()
        ask.assert_called_once()
    assert ui["session"].start.call_count == n, "Denied first-use consent started recording"
    with patch.object(ui["messagebox"], "askyesno", return_value=True) as ask:
        s.invoke()
        ask.assert_called_once()
    assert ui["session"].start.call_count == n + 1
    assert len(ui["session"].start.call_args.args) == 2
    ui["apply_message"]("status", "listening")
    assert ui["get_text"]("listening") == ui["status_label"].cget("text")
    if "signal_state" in ui:
        assert s.cget("state") == "disabled" and t.cget("state") == "normal"
    s.invoke()
    assert session.start.call_count == n + 1, "Repeated Start launched a second session"
    ui["data"]["phrases"] = ["кіт"]
    ui["apply_message"]("text", "кітель, кіт, кіт, КІТ")
    assert ui["count_entry"].get() == "3"
    ui["undo_button"].invoke()
    assert ui["count_entry"].get() == "2"
    get_button(app, ui["toggle_overlay_mode"]).invoke()
    flush(app)
    assert ui["overlay_mode"]
    assert app.cget("fg_color").lower() == "#00ff00"
    app.geometry("230x80")
    flush(app)
    assert app.winfo_width() < 400 and app.winfo_height() < 180, (
        "OBS overlay inherited the full control panel minimum", app.geometry())
    tab_widget = getattr(ui["tabview"], "frame", ui["tabview"])
    assert not tab_widget.winfo_ismapped()
    with patch.object(ui["overlay_actions"], "tk_popup"):
        event = type("Point", (), {"x_root": 0, "y_root": 0})()
        ui["overlay_menu"](event)
    ui["overlay_actions"].invoke(0)
    assert ui["data"]["count"] == 1
    ui["toggle_overlay_mode"]()
    flush(app)
    assert not ui["overlay_mode"] and tab_widget.winfo_ismapped()
    assert app.cget("fg_color").lower() != "#00ff00"
    assert app.winfo_width() >= 475 and app.winfo_height() >= 465, (
        "Returning from compact OBS overlay did not restore usable controls", app.geometry())
    assert inside(app, ui["start_button"])[0] and inside(app, ui["count_entry"])[0]
    t.invoke()
    session.cancel.set.assert_called_once()
    session.process = None
    assert not ui["history"].available
    assert ui["get_text"]("idle") == ui["status_label"].cget("text")
    for value in ("-1", "1.5", ""):
        replace(ui["count_entry"], value)
        with patch.object(ui["messagebox"], "showerror") as error:
            get_button(app, ui["set_counter"]).invoke()
            error.assert_called_once()
        assert ui["data"]["count"] == 1
    replace(ui["count_entry"], "431")
    get_button(app, ui["set_counter"]).invoke()
    assert ui["data"]["count"] == 431
    with patch.object(ui["messagebox"], "askyesno", return_value=False):
        get_button(app, ui["reset_counter"]).invoke()
    assert ui["data"]["count"] == 431
    with patch.object(ui["messagebox"], "askyesno", return_value=True):
        get_button(app, ui["reset_counter"]).invoke()
    assert ui["data"]["count"] == 0


def check_privacy(app, ui):
    import storage
    initial_calls = ui["session"].start.call_count
    assert not ui["shortcut"].binding
    # Editing text in the real widgets must survive tab/language rebuilds.
    ui["tabview"].set(ui["get_text"]("tabs")[2])
    replace(ui["entry"], "Тестовий лічильник")
    ui["phrases_box"].delete("1.0", "end")
    ui["phrases_box"].insert("1.0", "біла ніч\nжук")
    get_button(app, ui["save_overlay"]).invoke()
    get_button(app, ui["save_phrases"]).invoke()
    assert ui["data"]["overlay_text"] == "Тестовий лічильник"
    assert ui["data"]["phrases"] == ["біла ніч", "жук"]
    ui["set_speech_lang"]("uk-UA")
    ui["set_ui_lang"]("en")
    assert ui["data"]["language"] == "uk-UA"
    ui["tabview"].set(ui["get_text"]("engine_tab"))
    flush(app)
    panel = ui["engine_panel"]
    assert not any(hasattr(panel, field) for field in ("menu", "device", "path"))
    assert not any(key in ui for key in ("change_engine", "choose_model", "current_engine"))
    assert panel.notice.cget("text") == ui["get_text"]("cloud_notice")
    assert inside(app, panel.notice)[0]
    assert ui["start_button"].cget("text") == ui["get_text"]("start")
    assert ui["session"].start.call_count == initial_calls
    for i in range(52):
        ui["apply_message"]("text", "recognition-only-private-%03d" % i)
    assert len(ui["log_lines"]) == 40
    assert "private-051" in ui["log_box"].get("1.0", "end")
    ui["log_switch"].deselect()
    ui["toggle_log"]()
    assert not ui["log_lines"] and not ui["log_box"].get("1.0", "end").strip()
    ui["apply_message"]("engine_error", "google_unavailable")
    ui["apply_message"]("status", "idle")
    assert ui["status_label"].cget("text") == ui["get_text"]("google_unavailable")
    assert ui["engine_panel"].feedback.cget("text") == ui["get_text"]("google_unavailable")
    assert not ui["log_lines"]
    ui["apply_message"]("text", "recognition-only-private-disabled")
    assert not ui["log_lines"]
    assert ui["status_label"].cget("text") == ui["get_text"]("idle")
    saved = storage.Store(ui["DATA_FILE"]).load()
    assert not saved["log_enabled"] and saved["language"] == "uk-UA"
    assert saved["ui_lang"] == "en" and not ui["shortcut"].binding
    assert saved["overlay_text"] == ui["entry"].get() == "Тестовий лічильник"
    assert saved["phrases"] == ui["phrases_box"].get("1.0", "end").strip().splitlines()
    for path in ui["DATA_FILE"].parent.iterdir():
        if path.is_file():
            assert b"recognition-only-private" not in path.read_bytes(), path.name


def check_microphone_menu(app, ui):
    # Three fictional endpoint display names; never enumerate or open audio here.
    names = ("Microphone (Synthetic USB Interface Alpha)", "Microphone (Synthetic Virtual Stream Input)",
             "Bridge Output (Synthetic Audio Cable Capture)")
    options = {name: {"name": name, "index": index, "duplicate": False}
               for name, index in zip(names, (25, 26, 27))}
    ui["apply_message"]("devices", options)
    for language in ("ua", "ru", "en"):
        ui["set_ui_lang"](language)
        ui["tabview"].set(ui["get_text"]("tabs")[1])
        flush(app)
        menu = ui["mic_menu"]
        expected = [ui["get_text"]("default_microphone"), *names]
        assert menu.cget("values") == expected, (language, menu.cget("values"))
        assert len(set(menu.cget("values"))) == 4 and not any("[#" in item for item in menu.cget("values"))
        assert inside(app, menu)[0]
        for name in names:
            menu.set(name)
            menu.cget("command")(name)
            assert ui["data"]["mic_name"] == name
            assert ui["get_current_microphone_label"]() == name
        assert ui["session"].start.call_count == 1  # Only mocked launch-time scan.
        menu.set(expected[0])
        menu.cget("command")(expected[0])
        assert ui["data"]["mic_name"] is None
        assert ui["get_current_microphone_label"]() == expected[0]


def check_easter_egg(app, ui):
    import customtkinter as ctk
    from tkinter import Canvas
    egg = ui["logo_egg"]
    canvas = next(w for w in children(ui["mast"]) if isinstance(w, Canvas) and w.find_withtag("badge"))
    pos = inside(app, canvas)[1]
    assert egg.clicks == 0 and not egg.showing_mascot
    def click(n, widget=canvas):
        for _ in range(n):
            widget.event_generate("<ButtonPress-1>", x=5, y=5)
            widget.event_generate("<ButtonRelease-1>", x=5, y=5)
        app.update_idletasks()
    session = ui["session"]
    prior = dict(ui["data"])
    starts = session.start.call_count
    session.poll = Mock()
    # Patch player at the egg object; no actual sound ever leaves this process.
    with patch.object(ui["sig"], "play_meow", return_value=True) as player:
        click(9)
        assert egg.clicks == 9 and not egg.showing_mascot
        player.assert_not_called()
        title = next(w for w in children(ui["mast"]) if isinstance(w, ctk.CTkLabel)
                     and w.cget("text") == "WordCounter")
        click(3, title)
        canvas.event_generate("<ButtonRelease-3>", x=5, y=5)
        canvas.event_generate("<ButtonRelease-1>", x=5, y=5)  # No press.
        canvas.event_generate("<ButtonPress-1>", x=5, y=5)
        canvas.event_generate("<ButtonRelease-1>", x=canvas.winfo_width()+15, y=5)  # Drag out.
        assert egg.clicks == 9 and not egg.showing_mascot
        click(1)
        assert egg.showing_mascot and egg.clicks == 0
        assert canvas.find_withtag("mascot"), "Mascot flag true but image missing"
        player.assert_called_once()
        assert inside(app, canvas)[1] == pos
        assert inside(app, ui["start_button"])[0] and inside(app, ui["count_entry"])[0]
        if sys.platform == "win32" and os.environ.get("WORDCOUNTER_TEST_PNG") == "1":
            flush(app)
            save_test_window(app, "signal-mascot-600x500")
        click(1)
        assert egg.showing_mascot and egg.clicks == 1
        player.assert_called_once()
        # Resize, language rebuilding and exiting OBS overlay never reset or increment click count.
        for language in ("ru", "en", "ua"):
            ui["set_ui_lang"](language)
            assert egg.showing_mascot and egg.clicks == 1
        ctk.set_widget_scaling(1.5)
        ctk.set_window_scaling(1.5)
        app.geometry("600x500")
        flush(app)
        assert egg.showing_mascot and egg.clicks == 1
        assert inside(app, canvas)[0]
        ui["toggle_overlay_mode"]()
        flush(app)
        assert not canvas.winfo_ismapped()
        ui["toggle_overlay_mode"]()
        flush(app)
        assert egg.showing_mascot and egg.clicks == 1
        click(9)
        assert not egg.showing_mascot and egg.clicks == 0, "Second ten clicks must restore original"
        assert not canvas.find_withtag("mascot") and len(canvas.find_withtag("badge")) == 4
        player.assert_called_once()  # Restore silently.
        # The visual egg remains accessible, but audible feedback must not be captured by a mic.
        for busy in ("scanning", "listening", "pending", "deadline", "closing", "status"):
            session.process = Mock() if busy in ("listening", "scanning", "deadline") else None
            session.scanning = busy == "scanning"
            session.deadline = 1.0 if busy == "deadline" else None
            session.closing = busy == "closing"
            if busy == "status":
                ui["set_status"]("listening")
            session.pending = ("queued",) if busy == "pending" else None
            click(10)
            assert egg.showing_mascot
            player.assert_called_once()
            click(10)
            assert not egg.showing_mascot
            session.process = session.pending = None
            session.scanning = False
            session.deadline = None
            session.closing = False
            ui["set_status"]("idle")
        click(10)
        assert egg.showing_mascot
        assert player.call_count == 2  # Only two idle reveals; no delayed sound.
    assert session.start.call_count == starts
    def check_stop_before_capture(*args):
        assert not egg._playing, "Speech capture started before Easter sound stopped"
    session.start.side_effect = check_stop_before_capture
    with patch.object(ui["messagebox"], "askyesno", return_value=True):
        ui["start"]()
    assert session.start.call_count == starts + 1
    assert not egg._playing
    assert ui["data"]["count"] == prior["count"]
    assert ui["data"]["phrases"] == prior["phrases"]
    assert ui["data"]["mic_index"] == prior["mic_index"]
    assert not ui["overlay_mode"]
    ui["save_data"]()
    # Session-only; after saving no custom egg state key or mascot selection leaks into settings.
    assert set(ui["data"]) == set(prior)
    saved = ui["DATA_FILE"].read_text(encoding="utf8")
    assert "mascot" not in saved.casefold() and "logo_egg" not in saved.casefold()


def check_easter_missing_assets(app, ui):
    egg = ui["logo_egg"]
    canvas = egg.canvas
    prior = egg.mascot
    with tempfile.TemporaryDirectory() as temp:
        bad = Path(temp) / "missing.png"
        egg.mascot = bad
        with patch.object(ui["sig"], "play_meow") as player:
            for _ in range(10):
                egg.click()
            assert not egg.showing_mascot and egg.clicks == 0
            assert len(canvas.find_withtag("badge")) == 4
            player.assert_not_called()
            bad.write_bytes(b"malformed png")
            for _ in range(10):
                egg.click()
            assert not egg.showing_mascot
            assert len(canvas.find_withtag("badge")) == 4
            player.assert_not_called()
        egg.mascot = prior
        egg.meow = Path(temp) / "missing.wav"
        fake_winsound = Mock()
        with patch.dict(sys.modules, winsound=fake_winsound):
            for _ in range(10):
                egg.click()
            assert egg.showing_mascot and not egg._playing
            fake_winsound.PlaySound.assert_not_called()
        assert canvas.find_withtag("mascot")
        # A fresh badge starts in the original state regardless of the active badge.
        from tkinter import Canvas
        other = Canvas(app, width=30, height=30)
        fresh = ui["sig"].BrandEgg(other, prior, egg.meow)
        assert fresh.clicks == 0 and not fresh.showing_mascot and not fresh._playing
        other.destroy()


def probe(case):
    import customtkinter as ctk
    import devices
    import signal_ui
    from session import Session
    import socket
    import storage
    import tkinter as tk

    real_init = ctk.CTk.__init__

    def transparent(app, *args, **kwargs):
        real_init(app, *args, **kwargs)
        app.attributes("-alpha", 0)

    icon_calls = []
    real_bitmap = ctk.CTk.iconbitmap
    real_iconphoto = ctk.CTk.iconphoto

    def bitmap(app, *args, **kwargs):
        path = kwargs.get("default", args[0] if args else "")
        if path:
            icon_calls.append(("bitmap", Path(path).name))
        return real_bitmap(app, *args, **kwargs)

    def iconphoto(app, default, *photos):
        icon_calls.append(("photo", tuple((photo.width(), photo.height()) for photo in photos)))
        return real_iconphoto(app, default, *photos)

    def check(app):
        ui = inspect.currentframe().f_back.f_globals
        try:
            scenarios = {"layout": check_layout, "actions": check_actions, "privacy": check_privacy, "microphone": check_microphone_menu, "easter": check_easter_egg, "easter_missing": check_easter_missing_assets}
            flush(app)
            assert ui["icon_ok"], "Native app reported missing/invalid icon"
            assert ("photo", ((32, 32),)) in icon_calls, icon_calls
            if sys.platform == "win32":
                assert ("bitmap", "signal-icon.ico") in icon_calls, icon_calls
                import ctypes as c
                import ctypes.wintypes as w
                get_parent = c.windll.user32.GetParent
                get_parent.argtypes, get_parent.restype = [w.HWND], w.HWND
                get_icon = c.windll.user32.SendMessageW
                get_icon.argtypes = (w.HWND, w.UINT, w.WPARAM, w.LPARAM)
                get_icon.restype = c.c_ssize_t
                flush(app, duration=0.45)  # CTk has time to replace its default icon, if it ever would.
                top_level = get_parent(app.winfo_id())
                assert top_level and all(get_icon(top_level, 0x007F, kind, 0) for kind in (0, 1))
                assert app._iconbitmap_method_called
            scenarios[case](app, ui)
        finally:
            ui["on_close"]()
            ui["diagnostics"].close()
            app.destroy()

    with tempfile.TemporaryDirectory(prefix="wordcounter-signal-ui-") as temp, ExitStack() as patches:
        patches.enter_context(patch.object(ctk.CTk, "__init__", transparent))
        patches.enter_context(patch.object(ctk.CTk, "iconbitmap", bitmap))
        patches.enter_context(patch.object(ctk.CTk, "iconphoto", iconphoto))
        patches.enter_context(patch.object(ctk.CTk, "mainloop", check))
        path = Path(temp) / "settings.json"
        patches.enter_context(patch.object(storage, "portable_path", return_value=path))
        patches.enter_context(patch.object(Session, "start"))
        patches.enter_context(patch.object(signal_ui, "stop_meow"))
        forbidden = []
        for name, owner, key in (
                ("network", socket.socket, "connect"), ("DNS", socket, "getaddrinfo"),
                ("device scan", devices, "get_microphone_options")):
            forbidden.append(patches.enter_context(patch.object(owner, key,
                side_effect=AssertionError(name + " attempted in isolated UI test"))))
        try:
            runpy.run_path(str(ENTRY), run_name="__main__")
        except tk.TclError as e:
            if "no display name" in str(e) or "couldn't connect to display" in str(e):
                print("SKIP:no Tk display available", file=sys.stderr)
                raise SystemExit(77)
            raise
        for forbidden_call in forbidden:
            forbidden_call.assert_not_called()


class SignalNativeTests(unittest.TestCase):
    def run_case(self, name):
        p = subprocess.run([sys.executable, str(Path(__file__).resolve()), "--probe", name],
            cwd=HERE, capture_output=True, text=True, encoding="utf8", errors="replace",
            timeout=85, env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1"))
        if p.returncode == 77:
            self.skipTest("No Tk display available")
        self.assertEqual(p.returncode, 0, p.stdout + "\n" + p.stderr)
        if p.stdout.strip():
            print(p.stdout.strip())

    def test_layout(self):
        self.run_case("layout")

    def test_count_and_transport(self):
        self.run_case("actions")

    def test_settings_and_privacy(self):
        self.run_case("privacy")

    def test_microphone_dropdown_unique_entries(self):
        self.run_case("microphone")

    def test_hidden_mascot_exact_clicks_and_no_audio_while_busy(self):
        self.run_case("easter")

    def test_hidden_mascot_missing_assets_and_fresh_session(self):
        self.run_case("easter_missing")


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--probe":
        probe(sys.argv[2])
    else:
        unittest.main()
