"""Information only: Google is the sole recognizer."""
from signal_ui import Kit, ACCENT, MUTED


class EnginePanel:
    def __init__(self, ctk, parent, text, kit=None):
        k = kit or Kit(ctk)
        card = k.panel(parent)
        k.section(card, text("engine_tab"))
        self.label = k.label(card, text("engine_google"), size=18, color=ACCENT, bold=True)
        self.label.pack(fill="x", pady=(0, 6))
        self.notice = k.label(card, text("cloud_notice"), size=12, color="#f4d2b7",
                              fg_color="#302921", wraplength=390, justify="left")
        self.notice.pack(fill="x", pady=(2, 0), ipady=6)
        self.feedback = k.label(card, text("idle"), size=12, color=MUTED,
                                wraplength=390, justify="left")
        self.feedback.pack(fill="x", pady=(9,0))
