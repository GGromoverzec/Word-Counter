"""Transient credit for automatic increments in one recognition session."""


class UndoHistory:
    def __init__(self):
        self.available = 0

    def clear(self):
        self.available = 0

    def add(self, count, matches):
        if matches < 0:
            raise ValueError("Negative match count")
        self.available += matches
        return count + matches

    def undo(self, count, presses=1):
        steps = min(max(0, presses), self.available, count)
        self.available -= steps
        return count - steps
