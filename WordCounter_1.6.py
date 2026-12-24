import multiprocessing as mp

if __name__ == "__main__":
    mp.freeze_support()

# Source checkouts keep the implementation modules in src/. Frozen builds use
# PyInstaller's bundled module paths; keep the same portable root as before.
import sys
from pathlib import Path

if not getattr(sys, "frozen", False):
    modules = str(Path(__file__).resolve().parent / "src")
    if modules not in sys.path:
        sys.path.insert(0, modules)

import hotkey
from undo import UndoHistory
from matcher import count_matches
from session import Session, select_device
import customtkinter as ctk
from devices import get_microphone_options
import threading
from recognition_log import RecognitionLog
from translations import Catalog
from copy import deepcopy
import storage
from diagnostics import Diagnostics
from tkinter import Menu, messagebox, PhotoImage, TclError
from engine_ui import EnginePanel
import signal_ui as sig
kit = sig.Kit(ctk)

ctk.set_appearance_mode("dark")

APP_NAME = "WordCounter"
APP_VERSION = "1.6.0-rc7"
APP_DIR = storage.portable_root(sys.executable if getattr(sys, "frozen", False) else __file__,
                                sys.platform)
DATA_FILE = storage.portable_path(APP_DIR)
SELF_TEST = __name__ == "__main__" and sys.argv[1:] == ["--self-test"]

# ---------- ДАНІ ----------
store = storage.Store(DATA_FILE)
data = store.load() if __name__ == "__main__" and not SELF_TEST else storage.defaults()
diagnostics = Diagnostics(DATA_FILE.parent)
save_warning = False
confirm_cloud = bool(store.notice or data["google_consent_pending"])
engine_issue = None
engine_panel = None
start_button = stop_button = None
count_value = counter_title = signal_state = None
engine_read = mic_read = lang_read = None
tabview = None
logo_egg = None

try:
    catalog = Catalog()
except ValueError as error:
    if __name__ == "__main__":
        messagebox.showerror(APP_NAME, str(error))
    raise SystemExit(1) from error


def get_text(key):
    return catalog.get(data["ui_lang"], key)


def record(code):
    diagnostics.record(code, data["log_enabled"] and not store.blocked)


def warn(code):
    record(code)
    messagebox.showwarning(APP_NAME, get_text(code), parent=app)


def save_data():
    global save_warning
    if store.blocked:
        return
    try:
        with state_lock:
            snapshot = deepcopy(data)
        store.save(snapshot)
        save_warning = False
    except (OSError, ValueError, RecursionError):
        if not save_warning:
            save_warning = True
            warn("save_failed")


# ---------- ГОЛОС ----------
session = Session()
history = UndoHistory()
shortcut = hotkey.Shortcut()
undo_button = None
status = "idle"
state_lock = threading.Lock()
mic_choices = {}

recognition_log = RecognitionLog(data)
log_lines = recognition_log.lines
write_log = recognition_log.write


def localized_options(options):
    default = next((item for label, item in options.items()
                    if item.get("kind") == "default" or label == "default_microphone"),
                   {"index": None, "name": None, "available": True})
    result = {get_text("default_microphone"): {**default, "kind": "default"}}
    for label, item in options.items():
        if item.get("index") is None and item.get("endpoint_id") is None:
            continue
        base = item.get("label", label)
        visible = base if item.get("available", True) else f"{base} · {get_text('microphone_unavailable')}"
        title = visible
        n = 2
        while title in result:
            title = f"{visible} ({n})"
            n += 1
        result[title] = {**item, "label": base}
    if options and len(result) == 1:
        result[get_text("no_microphones")] = {"index": None, "name": None,
                                             "kind": "empty", "available": False}
    return result


def microphone_config():
    return (data.get("mic_name"), data.get("mic_index"),
            data.get("mic_duplicate", False), data.get("mic_endpoint_id"), data["language"])


def get_current_microphone_label():
    endpoint_id = data.get("mic_endpoint_id")
    if endpoint_id is not None:
        labels = [label for label, item in mic_choices.items()
                  if item.get("endpoint_id") == endpoint_id]
        if len(labels) == 1:
            return labels[0]
    try:
        index = select_device(mic_choices, *microphone_config()[:-1])
    except OSError:
        old = data.get("mic_name") or (data["mic_index"] if data.get("mic_index") is not None
                                       else get_text("default_microphone"))
        return f"{old} · {get_text('microphone_unavailable')}"
    if index is None:
        return get_text("default_microphone")
    return next(label for label, item in mic_choices.items() if item.get("index") == index)


def update_undo_button():
    if undo_button is not None:
        undo_button.configure(state="normal" if history.available else "disabled")


def clear_undo():
    history.clear()
    shortcut.discard_pending()
    update_undo_button()


def undo_last(presses=1):
    if session.closing or not history.available:
        return
    data["count"] = history.undo(data["count"], presses)
    update_ui()
    update_count_entry()
    save_data()


def apply_message(kind, value):
    global mic_choices
    if kind == "status":
        if value == "idle":
            clear_undo()
        set_status(value)
    elif kind == "devices":
        mic_choices = localized_options(value)
        mic_menu.configure(values=list(mic_choices))
        mic_menu.set(get_current_microphone_label())
        try:
            index = select_device(mic_choices, *microphone_config()[:-1])
        except OSError:
            record("device_missing")
            write_log(get_current_microphone_label())
            show_engine_issue("microphone_reselect")
        else:
            if index is not None:
                set_microphone(get_current_microphone_label(), restart=False)
            elif engine_issue == "microphone_reselect":
                show_engine_issue(None)
        refresh_signal_summary()
    elif kind == "engine_error":
        record("session_error")
        write_log(get_text(value))
        show_engine_issue(value)
    elif kind == "error":
        record("session_error")
        write_log(value)
    elif kind == "text":
        if engine_issue is not None:
            show_engine_issue(None)
        write_log(value)
        delta = count_matches(value, data["phrases"])
        if delta:
            if not history.available:
                shortcut.discard_pending()
            data["count"] = history.add(data["count"], delta)
            update_ui()
            update_count_entry()
            save_data()


def poll_session():
    try:
        presses = shortcut.take()
        if presses:
            undo_last(presses)
        session.poll(apply_message)
    finally:
        if session.closing and session.process is None:
            record("stopped")
            diagnostics.close()
            app.destroy()
        else:
            app.after(40, poll_session)


def mascot_sound_allowed():
    # Never allow the egg's sound to enter an active/pending microphone session.
    return (status == "idle" and not session.closing and not session.scanning and session.process is None
            and session.pending is None and session.deadline is None)


def configure_window_icon(app):
    """Use the same Signal waveform as the window, taskbar and packaged EXE."""
    icon_dir = APP_DIR / "assets"
    png = icon_dir / "signal-icon.png"
    ico = icon_dir / "signal-icon.ico"
    png_ok = ico_ok = False
    if png.is_file():
        try:
            app.signal_icon = PhotoImage(master=app, file=str(png))
            app.iconphoto(True, app.signal_icon)
            png_ok = bool(app.signal_icon.width() and app.signal_icon.height())
        except (TclError, OSError):
            # The platform may not support Tk iconphoto.
            pass
    if sys.platform == "win32" and ico.is_file():
        try:
            app.iconbitmap(default=str(ico))
            app.iconbitmap(str(ico))
            # Tk on Windows returns an empty bitmap query even with a valid native HICON.
            ico_ok = True
        except (TclError, OSError):
            pass
    return png_ok and ico_ok if sys.platform == "win32" else png_ok


if __name__ == "__main__":
    app = ctk.CTk()
    if SELF_TEST:
        app.withdraw()
    app.title(APP_NAME)
    icon_ok = configure_window_icon(app)
    try:
        app.geometry(data.get("window_geometry", "600x500"))
    except Exception:
        app.geometry("600x500")

    app.minsize(475, 465)
    app.configure(fg_color=sig.BG)
    chrome = kit.frame(app, sig.BG)
    chrome.pack(fill="both", expand=True)
    mast = kit.frame(chrome, sig.BG, height=48)
    mast.pack(fill="x")
    mast.pack_propagate(False)
    logo_holder = kit.brand(mast, APP_DIR / "assets" / "mascot-head.png",
                            APP_DIR / "assets" / "mascot-meow.wav", mascot_sound_allowed)
    logo_egg = logo_holder.egg
    logo_holder.pack(side="left", padx=(16,9))
    kit.label(mast, APP_NAME, 16, bold=True).pack(side="left")
    kit.rule(chrome)
    footer = kit.frame(chrome, sig.FRAME)
    footer.pack(side="bottom", fill="x")
    kit.rule(footer)
    status_label = kit.label(footer, size=11, color=sig.MUTED, wraplength=430, justify="left")
    status_label.pack(fill="x", padx=16, pady=6)
    # The OBS surface is entirely separate from the dark interface, including its counter.
    count_label = ctk.CTkLabel(app, font=(sig.FACE, 50, "bold"), text_color="#101010",
                               fg_color="#00ff00", wraplength=450)


def refresh_signal_summary():
    if mic_read is not None:
        mic_read.configure(text=sig.short(get_current_microphone_label(), 25))
        lang_read.configure(text=data["language"].upper())


def refresh_transport():
    if stop_button is None:
        return
    busy = session.process is not None and not session.scanning and session.deadline is None
    requested = session.pending is not None
    start_button.configure(state="disabled" if busy or requested else "normal")
    stop_button.configure(state="normal" if busy or requested else "disabled")


def set_status(state):
    global status
    status = state
    key = engine_issue or state
    if signal_state is not None:
        signal_state.configure(text=(get_text("attention") if engine_issue else get_text(key)),
                               text_color=sig.WARN if engine_issue else sig.MUTED if state == "idle" else sig.ACCENT)
    refresh_transport()
    if engine_panel is not None:
        engine_panel.feedback.configure(text=get_text(key))
    status_label.configure(text=get_text(key))


def show_engine_issue(code):
    global engine_issue
    engine_issue = code
    set_status(status)


def refresh_engine_controls():
    label = get_text("engine_google")
    start_button.configure(text=get_text("start"))
    engine_read.configure(text=label)


def build_tabs():
    global engine_panel, tabview, main_tab, settings_tab, phrases_tab, log_tab, log_box, log_switch

    if tabview is not None:
        tabview.destroy()
    tabview = sig.SignalBook(kit, chrome)
    tabview.pack(fill="both", expand=True)
    main, settings, phrases, log = get_text("tabs")
    main_tab = tabview.add(main)
    settings_tab = tabview.add(settings)
    phrases_tab = tabview.add(phrases)
    engine_tab = tabview.add(get_text("engine_tab"))
    log_tab = tabview.add(log)

    build_ui()
    engine_panel = EnginePanel(ctk, engine_tab, get_text, kit)
    refresh_engine_controls()
    refresh_signal_summary()
    update_ui()

    panel = kit.panel(log_tab, stretch=True)
    top = kit.frame(panel)
    top.pack(fill="x", pady=(0,5))
    kit.label(top, "LOG / 40", 11, sig.ACCENT, mono=True, bold=True).pack(side="left")
    log_switch = kit.switch(top, get_text("log_enabled"), toggle_log)
    log_switch.pack(side="right")
    if data.get("log_enabled", True):
        log_switch.select()
    else:
        log_switch.deselect()
    log_box = kit.box(panel, height=100)
    log_box.pack(fill="both", expand=True, pady=(0,5))
    recognition_log.attach(log_box)
    kit.label(panel, get_text("log_memory"), 11, sig.MUTED).pack(fill="x")


def sync_shortcut_controls():
    chord = data.get("undo_hotkey")
    if not hotkey.valid(chord):
        chord = hotkey.DEFAULT
    mods, _, key = chord.rpartition("+")
    modifier_menu.set(mods)
    key_menu.set(key)
    if shortcut.binding:
        shortcut_switch.select()
    else:
        shortcut_switch.deselect()


def change_shortcut(_choice=None):
    if session.closing:
        return
    enabled = bool(shortcut_switch.get())
    chord = modifier_menu.get() + "+" + key_menu.get()
    if enabled and not shortcut.configure(chord):
        sync_shortcut_controls()
        messagebox.showwarning(APP_NAME, get_text("undo_conflict"), parent=app)
        return
    if not enabled:
        shortcut.close()
    data.update(undo_hotkey_enabled=enabled, undo_hotkey=chord)
    save_data()


def build_shortcut_controls():
    global modifier_menu, key_menu, shortcut_switch
    panel = kit.panel(settings_tab)
    kit.section(panel, get_text("undo_global"))
    if not shortcut.supported:
        ctk.CTkLabel(panel, text=get_text("undo_unavailable"), text_color=sig.MUTED,
                     wraplength=365).pack(anchor="w")
        return
    row = kit.frame(panel)
    row.pack(fill="x")
    shortcut_switch = kit.switch(row, get_text("enabled"), change_shortcut)
    shortcut_switch.pack(side="left")
    key_menu = kit.option(row, list(hotkey.KEYS), width=74, command=change_shortcut)
    key_menu.pack(side="right")
    modifier_menu = kit.option(row, list(hotkey.MODIFIERS), width=144, command=change_shortcut)
    modifier_menu.pack(side="right", padx=8)
    sync_shortcut_controls()


def restore_shortcut():
    if shortcut.supported and data.get("undo_hotkey_enabled") is True:
        if not shortcut.configure(data.get("undo_hotkey")):
            data["undo_hotkey_enabled"] = False
            messagebox.showwarning(APP_NAME, get_text("undo_conflict"), parent=app)


def build_ui():
    global entry, phrases_box, mic_choices, count_entry, mic_menu, undo_button, start_button

    global stop_button, counter_title, count_value, signal_state, engine_read, mic_read, lang_read
    global version_label, portable_label

    hero = kit.frame(main_tab, sig.HERO, sig.EDGE, height=157)
    hero.pack(fill="x", pady=(0,9))
    hero.grid_propagate(False)
    hero.grid_columnconfigure(0, weight=1)
    hero.grid_rowconfigure(0, weight=1)
    counter = kit.frame(hero, sig.HERO, width=1)
    counter.grid(row=0, column=0, sticky="nsew", padx=1, pady=1)
    counter.pack_propagate(False)
    kit.frame(counter, sig.ACCENT, width=35, height=3).pack(anchor="nw")
    counter_title = kit.label(counter, size=12, color="#b6ced0", mono=True)
    counter_title.pack(fill="x", padx=15, pady=(13,0))
    count_value = ctk.CTkLabel(counter, text="", width=1, height=68, anchor="w",
                               font=(sig.MONO, 68, "bold"), text_color=sig.ACCENT)
    count_value.pack(fill="x", padx=13)
    kit.label(counter, get_text("current_count"), 11, sig.MUTED).pack(anchor="w", padx=15)
    signal = kit.frame(hero, sig.SLOT, width=168)
    signal.grid(row=0, column=1, sticky="ns", padx=(0,1), pady=1)
    signal.pack_propagate(False)
    signal_state = kit.label(signal, size=11, color=sig.MUTED, mono=True, bold=True)
    signal_state.pack(fill="x", padx=10, pady=(7,3))
    def readout(caption, color=sig.TEXT):
        kit.label(signal, get_text(caption).upper(), 10, sig.MUTED).pack(fill="x", padx=10)
        value = kit.label(signal, size=12, color=color, mono=(caption == "speech_lang"))
        value.pack(fill="x", padx=10)
        return value
    engine_read = readout("engine_tab")
    mic_read = readout("microphone")
    lang_read = readout("speech_lang", sig.ACCENT)

    transport = kit.frame(main_tab)
    transport.pack(fill="x", pady=(0,8))
    transport.grid_columnconfigure(0, weight=6, uniform="transport")
    transport.grid_columnconfigure(1, weight=4, uniform="transport")
    start_button = kit.button(transport, get_text("start"), start, primary=True, height=40)
    start_button.grid(row=0, column=0, sticky="ew", padx=(0,4))
    stop_button = kit.button(transport, "■  " + get_text("stop"), stop, height=40)
    stop_button.grid(row=0, column=1, sticky="ew", padx=(4,0))
    actions = kit.frame(main_tab)
    actions.pack(fill="x", pady=(0,12))
    for col in range(3):
        actions.grid_columnconfigure(col, weight=1, uniform="actions")
    undo_button = kit.button(actions, get_text("undo"), undo_last)
    reset_button = kit.button(actions, get_text("reset"), reset_counter)
    overlay_button = kit.button(actions, get_text("overlay"), toggle_overlay_mode)
    for i, b in enumerate((undo_button, reset_button, overlay_button)):
        b.grid(row=0, column=i, sticky="ew", padx=(4 if i else 0,4 if i != 2 else 0))
    update_undo_button()
    kit.rule(main_tab)
    manual = kit.frame(main_tab)
    manual.pack(fill="x", pady=(10,0))
    kit.label(manual, get_text("set_count_label"), 12, sig.MUTED).pack(side="left")
    kit.button(manual, get_text("set_count_btn"), set_counter).pack(side="right", ipadx=8)
    count_entry = kit.entry(manual, width=88)
    count_entry.insert(0, str(data["count"]))
    count_entry.pack(side="right", padx=8)
    count_entry.bind("<Return>", lambda _: set_counter())

    settings = kit.panel(settings_tab)
    kit.section(settings, get_text("tabs")[1])
    def setting(label, values, value, callback):
        row = kit.frame(settings)
        row.pack(fill="x", pady=3)
        kit.label(row, get_text(label), 12, sig.MUTED).pack(side="left")
        menu = kit.option(row, values, command=callback, width=215)
        menu.set(value)
        menu.pack(side="right")
        return menu
    names = {"ua":"Українська", "ru":"Русский", "en":"English"}
    codes = {names[code]: code for code in catalog.languages}
    setting("ui_lang", list(codes), names[catalog.resolve(data["ui_lang"])], lambda v: set_ui_lang(codes[v]))
    setting("speech_lang", ["uk-UA", "en-US", "ru-RU"], data["language"], set_speech_lang)
    mic_choices = localized_options(mic_choices)
    mic_menu = setting("microphone", list(mic_choices), get_current_microphone_label(), set_microphone)
    build_shortcut_controls()
    info = kit.panel(settings_tab)
    version_label = kit.label(info, f"{get_text('version_label')}: {APP_VERSION}",
                              size=11, color=sig.MUTED, mono=True)
    version_label.pack(side="left")
    portable_label = kit.label(info, get_text("portable_label"), size=10, color=sig.ACCENT,
                               mono=True, fg_color=sig.TINT)
    portable_label.pack(side="right", ipadx=6)

    words = kit.panel(phrases_tab)
    kit.section(words, get_text("counter_text_label"))
    labels = kit.frame(words)
    labels.pack(fill="x")
    kit.button(labels, get_text("save_text_btn"), save_overlay, primary=True).pack(side="right", ipadx=8)
    entry = kit.entry(labels, width=100)
    entry.insert(0, data["overlay_text"])
    entry.pack(side="left", fill="x", expand=True, padx=(0,8))
    panel = kit.panel(phrases_tab, stretch=True)
    kit.section(panel, get_text("phrases_label"))
    kit.label(panel, get_text("one_per_line"), 12, sig.MUTED).pack(anchor="w")
    kit.button(panel, get_text("save_phrases_btn"), save_phrases).pack(side="bottom", fill="x", pady=(5,0))
    phrases_box = kit.box(panel, height=64)
    phrases_box.pack(fill="both", expand=True)
    phrases_box.insert("end", "\n".join(data["phrases"]))


# ---------- OVERLAY ----------
overlay_mode = False


def toggle_overlay_mode():
    global overlay_mode
    overlay_mode = not overlay_mode

    if overlay_mode:
        app.minsize(1, 1)  # A cropped OBS source need not fit the control panel.
        app.attributes("-topmost", True)
        app.configure(fg_color="#00FF00")
        chrome.pack_forget()
        count_label.pack(fill="both", expand=True)
    else:
        app.minsize(475, 465)
        app.attributes("-topmost", False)
        app.configure(fg_color=sig.BG)
        count_label.pack_forget()
        chrome.pack(fill="both", expand=True)


def overlay_menu(event):
    if not overlay_mode:
        return
    menu = overlay_actions
    menu.entryconfigure(0, label=get_text("undo"),
                        state="normal" if history.available else "disabled")
    try:
        menu.tk_popup(event.x_root, event.y_root)
    finally:
        menu.grab_release()


if __name__ == "__main__":
    overlay_actions = Menu(app, tearoff=False)
    overlay_actions.add_command(label=get_text("undo"), command=undo_last)
    if sys.platform == "darwin":
        count_label.bind("<Button-2>", overlay_menu)
        count_label.bind("<Control-Button-1>", overlay_menu)
    else:
        count_label.bind("<Button-3>", overlay_menu)
    app.bind("<Double-Button-1>", lambda e: toggle_overlay_mode() if overlay_mode else None)


# ---------- ФУНКЦІЇ ----------
def update_ui():
    update_undo_button()
    count_label.configure(text=f"{data['overlay_text']}: {data['count']}")
    if count_value is not None:
        digits = str(data["count"])
        size = 68 if len(digits) <= 6 else 44 if len(digits) <= 10 else 28
        count_value.configure(text=sig.short(digits, 15), font=(sig.MONO, size, "bold"))
        counter_title.configure(text=sig.short(data["overlay_text"], 42))


def start():
    global confirm_cloud
    if session.closing or (session.process is not None and not session.scanning
                           and session.deadline is None):
        return
    if confirm_cloud or data.get("google_consent_pending"):
        if not messagebox.askyesno(APP_NAME, get_text("cloud_confirm"), parent=app):
            return
        confirm_cloud = False
        data["google_consent_pending"] = False
        save_data()
    # An immediate Start after revealing the mascot also silences the async effect.
    if logo_egg is not None:
        logo_egg.stop_sound()
    show_engine_issue(None)
    if session.scanning:
        session.stop()
    if session.process is None or session.deadline is not None:
        clear_undo()
    session.start(microphone_config(), get_microphone_options)
    refresh_transport()


def stop():
    session.stop()
    clear_undo()
    show_engine_issue(None)
    set_status("idle")


def reset_counter():
    if messagebox.askyesno(get_text("reset_title"), get_text("reset_text")):
        with state_lock:
            data["count"] = 0
        clear_undo()
        update_ui()
        update_count_entry()
        save_data()


def update_count_entry():
    def update_entry():
        if "count_entry" in globals() and count_entry.winfo_exists():
            count_entry.delete(0, "end")
            count_entry.insert(0, str(data["count"]))

    update_entry()


def set_counter():
    try:
        new_count = int(count_entry.get().strip())

        if new_count < 0:
            raise ValueError
    except ValueError:
        messagebox.showerror(get_text("count_error_title"), get_text("count_error_text"))
        return

    with state_lock:
        data["count"] = new_count

    clear_undo()
    update_ui()
    update_count_entry()
    save_data()


def set_ui_lang(choice):
    if choice not in catalog.languages:
        return
    old_titles = [*get_text("tabs"), get_text("engine_tab")]
    old = tabview.get() if tabview is not None else None
    selected = old_titles.index(old) if old in old_titles else 0
    with state_lock:
        data["ui_lang"] = choice

    save_data()
    build_tabs()
    tabview.set([*get_text("tabs"), get_text("engine_tab")][selected])
    set_status(status)


def set_speech_lang(choice):
    with state_lock:
        data["language"] = choice
    session.language(choice)
    refresh_signal_summary()

    save_data()


def set_microphone(choice, restart=True):
    microphone = mic_choices.get(choice)
    if microphone is None:
        # Dropdown callbacks can outlive a device refresh. Never switch to default.
        mic_menu.set(get_current_microphone_label())
        return
    if (microphone.get("kind") == "empty" or not microphone.get("available", True)
            or (microphone.get("endpoint_id") is not None and microphone.get("index") is None)):
        mic_menu.set(get_current_microphone_label())
        show_engine_issue("microphone_reselect")
        return
    with state_lock:
        data["mic_index"] = microphone.get("index")
        data["mic_name"] = microphone.get("name")
        data["mic_duplicate"] = microphone.get("duplicate", False)
        data["mic_endpoint_id"] = microphone.get("endpoint_id")

    if engine_issue == "microphone_reselect":
        show_engine_issue(None)
    refresh_signal_summary()
    if restart and session.process is not None and not session.scanning and session.deadline is None:
        stop()
        start()

    save_data()


def toggle_log():
    enabled = bool(log_switch.get())

    with state_lock:
        recognition_log.set_enabled(enabled)
    save_data()


def save_overlay():
    with state_lock:
        data["overlay_text"] = entry.get()

    update_ui()
    save_data()


def save_phrases():
    phrases = phrases_box.get("1.0", "end").strip().split("\n")

    with state_lock:
        data["phrases"] = phrases

    save_data()


def save_window_geometry():
    try:
        geometry = app.geometry()
    except Exception:
        return

    with state_lock:
        data["window_geometry"] = geometry

    save_data()


def on_close():
    if logo_egg is not None:
        logo_egg.stop_sound()
    session.stop(close=True)
    shortcut.close()
    clear_undo()
    save_window_geometry()


if __name__ == "__main__":
    restore_shortcut()
    build_tabs()
    update_ui()
    set_status("idle")
    if SELF_TEST:
        from rc_check import run_check
        app.update_idletasks()
        app.destroy()
        raise SystemExit(run_check(APP_DIR, catalog, get_microphone_options, icon_ok))
    if catalog.unavailable:
        messagebox.showwarning(APP_NAME, get_text("locale_warning").format(
            files=", ".join(catalog.unavailable), language=catalog.resolve(data["ui_lang"])),
            parent=app)
    if store.notice:
        warn(store.notice)
    record("started")
    session.start(None, get_microphone_options)
    app.protocol("WM_DELETE_WINDOW", on_close)
    app.after(40, poll_session)
    try:
        app.mainloop()
    finally:
        shortcut.close()
