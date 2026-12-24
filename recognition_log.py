"""Session-only recognition text. All widget access is on the Tk thread."""
from collections import deque


class RecognitionLog:
    def __init__(self, settings):
        self.settings = settings
        self.lines = deque(maxlen=40)
        self.widget = None

    def attach(self, widget):
        """Rebind after a language change without losing the last lines."""
        self.widget = widget
        self._refresh()

    def set_enabled(self, enabled):
        self.settings["log_enabled"] = enabled
        if not enabled:
            self.lines.clear()
        self._refresh()

    def write(self, text):
        if self.settings["log_enabled"]:
            self.lines.extend(text.splitlines())
            self._refresh()

    def _refresh(self):
        if self.widget is None:
            return
        self.widget.delete("1.0", "end")
        if self.settings["log_enabled"] and self.lines:
            self.widget.insert("end", "\n".join(self.lines) + "\n")
            self.widget.see("end")
