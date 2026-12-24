"""Opt-in Windows shortcut. Only the registering thread reads WM_HOTKEY."""
import ctypes
from ctypes import wintypes
from queue import Empty, SimpleQueue
import string
import sys
import threading


MOD_NOREPEAT = 0x4000
WM_HOTKEY = 0x0312
HOTKEY_ID = 1
MODIFIERS = {"Ctrl+Shift": 6, "Ctrl+Alt": 3, "Alt+Shift": 5, "Ctrl+Alt+Shift": 7}
KEYS = {f"F{i}": 0x6F + i for i in range(1, 12)}  # F12 is reserved.
KEYS.update({key: ord(key) for key in string.ascii_uppercase + string.digits})
DEFAULT = "Ctrl+Shift+F9"


def valid(chord):
    if not isinstance(chord, str):
        return False
    modifiers, _, key = chord.rpartition("+")
    return modifiers in MODIFIERS and key in KEYS


class WindowsAPI:
    def __init__(self):
        user = ctypes.WinDLL("user32", use_last_error=True)
        self.register = user.RegisterHotKey
        self.unregister = user.UnregisterHotKey
        self.peek = user.PeekMessageW
        self.ticks = ctypes.WinDLL("kernel32").GetTickCount
        self.ticks.restype = wintypes.DWORD
        self.register.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
        self.unregister.argtypes = [wintypes.HWND, ctypes.c_int]
        self.peek.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND,
                              wintypes.UINT, wintypes.UINT, wintypes.UINT]

    def next_press(self):
        msg = wintypes.MSG()
        if self.peek(ctypes.byref(msg), None, WM_HOTKEY, WM_HOTKEY, 1):
            if msg.message == WM_HOTKEY and msg.wParam == HOTKEY_ID:
                return msg.time
        return None


class _Binding(threading.Thread):
    def __init__(self, api, chord):
        super().__init__(name="WordCounter-Undo", daemon=True)
        self.api = api
        self.chord = chord
        self.ready = threading.Event()
        self.stopping = threading.Event()
        self.events = SimpleQueue()
        self.registered = False

    def run(self):
        mods, _, key = self.chord.rpartition("+")
        try:
            try:
                self.registered = bool(self.api.register(
                    None, HOTKEY_ID, MODIFIERS[mods] | MOD_NOREPEAT, KEYS[key]))
            except OSError:
                return
            self.ready.set()
            if not self.registered:
                return
            while not self.stopping.is_set():
                stamp = self.api.next_press()
                if stamp is None:
                    self.stopping.wait(0.015)
                else:
                    self.events.put(stamp)
        finally:
            self.ready.set()
            if self.registered:
                self.api.unregister(None, HOTKEY_ID)

    def close(self):
        self.stopping.set()
        self.join()


class Shortcut:
    def __init__(self, factory=WindowsAPI, platform=sys.platform):
        self.supported = platform == "win32"
        self.factory = factory
        self.binding = None

    def configure(self, chord):
        if not self.supported or not valid(chord):
            return False
        if self.binding and self.binding.chord == chord:
            return True
        try:
            candidate = _Binding(self.factory(), chord)
            candidate.start()
        except (AttributeError, OSError, RuntimeError):
            return False
        if not candidate.ready.wait(1) or not candidate.registered:
            candidate.close()
            return False
        # Keep the previous registration if the new combination is taken.
        self.close()
        self.binding = candidate
        self.discard_pending()
        return True

    def discard_pending(self):
        if self.binding:
            self.cutoff = self.binding.api.ticks()

    def take(self):
        if not self.binding:
            return 0
        presses = 0
        for _ in range(32):
            try:
                stamp = self.binding.events.get_nowait()
            except Empty:
                break
            # Compare DWORD ticks across wraparound, excluding earlier sessions.
            elapsed = (stamp - self.cutoff) & 0xFFFFFFFF
            if 0 < elapsed < 0x80000000:
                presses += 1
        return presses

    def close(self):
        if self.binding:
            self.binding.close()
            self.binding = None
