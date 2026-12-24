"""Native Signal widgets: shared colour, typography, layout and transient presentation state."""
import sys


BG = "#151b1f"
FRAME = "#11191d"
PANEL = "#1a2227"
HERO = "#18272b"
SLOT = "#101b1e"
LINE = "#34434a"
EDGE = "#39585d"
TEXT = "#e6eeee"
MUTED = "#a2b4bc"
ACCENT = "#7be7de"
TINT = "#203b3c"
INK = "#0b292b"
WARN = "#ffc0ba"
FACE = "Segoe UI" if sys.platform == "win32" else ("Helvetica Neue" if sys.platform == "darwin" else "DejaVu Sans")
MONO = "Consolas" if sys.platform == "win32" else ("Menlo" if sys.platform == "darwin" else "DejaVu Sans Mono")


def short(value, limit):
    value = str(value).replace("\n", " ").replace("\r", " ")
    return value if len(value) <= limit else value[:max(1, limit - 1)] + "…"


def play_meow(path):
    """Play only the supplied local WAV; no fallback beep, no network or volume changes."""
    if sys.platform != "win32" or path is None:
        return False
    try:
        if not path.is_file():
            return False
        import winsound
        winsound.PlaySound(str(path), winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT)
        return True
    except (ImportError, OSError, RuntimeError):
        return False


def stop_meow():
    if sys.platform != "win32":
        return
    try:
        import winsound
        winsound.PlaySound(None, 0)
    except (ImportError, OSError, RuntimeError):
        pass


class BrandEgg:
    """Hidden, session-only state belonging to precisely one header Canvas."""
    def __init__(self, canvas, mascot=None, meow=None, can_play=None):
        self.canvas = canvas
        self.mascot = mascot
        self.meow = meow
        self.can_play = can_play or (lambda: False)
        self.clicks = 0
        self.showing_mascot = False
        self._armed = False
        self._playing = False
        self._source = None
        self._image = None
        self._image_size = None
        canvas.bind("<Configure>", self.paint)
        canvas.bind("<ButtonPress-1>", self.press)
        canvas.bind("<ButtonRelease-1>", self.release)
        canvas.bind("<Unmap>", self.disarm)

    def inside(self, event):
        return (event.widget is self.canvas and self.canvas.winfo_ismapped()
                and 0 <= event.x < self.canvas.winfo_width()
                and 0 <= event.y < self.canvas.winfo_height())

    def press(self, event):
        self._armed = self.inside(event)

    def disarm(self, _event=None):
        self._armed = False

    def release(self, event):
        accepted = self._armed and self.inside(event)
        self.disarm()
        if accepted:
            self.click()

    def click(self):
        self.clicks += 1
        if self.clicks != 10:
            return
        self.clicks = 0
        if self.showing_mascot:
            self.showing_mascot = False
            self.stop_sound()
            self.paint()
        elif self.load_mascot():
            self.showing_mascot = True
            self.paint()
            if self.showing_mascot and self.can_play():
                self._playing = play_meow(self.meow)

    def stop_sound(self):
        if self._playing:
            stop_meow()
            self._playing = False

    def load_mascot(self):
        if self._source is not None:
            return True
        if self.mascot is None:
            return False
        from tkinter import PhotoImage, TclError
        try:
            if not self.mascot.is_file():
                return False
            source = PhotoImage(master=self.canvas, file=str(self.mascot))
            if 0 < source.width() <= 1024 and 0 < source.height() <= 1024:
                self._source = source
                return True
        except (TclError, OSError):
            pass
        return False

    def fit(self, width, height):
        size = (width, height)
        if size == self._image_size:
            return self._image
        # The bundled small transparent PNG can be scaled with Tk itself, avoiding
        # new imaging dependencies. Keep every intermediate image tiny as well.
        ow, oh = self._source.width(), self._source.height()
        best = None
        for sub in range(1, max(ow, oh) + 1):
            w, h = (ow + sub - 1) // sub, (oh + sub - 1) // sub
            zoom = min(width // w, height // h, 2)
            if zoom < 1:
                continue
            rank = (w*h*zoom*zoom, -zoom, -sub)
            if best is None or rank > best[0]:
                best = (rank, sub, zoom)
        if best is None:
            return None
        _, sub, zoom = best
        image = self._source.subsample(sub, sub) if sub > 1 else self._source
        self._image = image.zoom(zoom, zoom) if zoom > 1 else image
        self._image_size = size
        return self._image

    def paint(self, event=None):
        from tkinter import TclError
        canvas = self.canvas
        width, height = ((event.width, event.height) if event is not None else
                         (canvas.winfo_width(), canvas.winfo_height()))
        if width < 2 or height < 2:
            return
        canvas.delete("badge")
        canvas.delete("mascot")
        if self.showing_mascot:
            try:
                image = self.fit(width, height)
                if image is not None:
                    canvas.create_image(width/2, height/2, image=image, tags="mascot")
                    return
            except (TclError, OSError):
                pass
            self.showing_mascot = False
            self.stop_sound()

        def points(*coords):
            return [v * (width if n % 2 == 0 else height)/32 for n, v in enumerate(coords)]
        canvas.create_rectangle(*points(1,1,31,31), outline="#5fb8b2", tags="badge")
        canvas.create_line(*points(4,9,8,9,11,23,16,13,21,23,24,9,28,9),
                           width=max(1,width/17), fill=ACCENT, tags="badge")
        canvas.create_line(*points(5,27,10,27), fill="#487d7f", tags="badge")
        canvas.create_line(*points(22,4,27,4), fill="#487d7f", tags="badge")


class Kit:
    def __init__(self, ctk):
        self.c = ctk
        self.menus = []

    def brand(self, parent, mascot=None, meow=None, can_play=None):
        # The badge remains scale-independent and its holder never grows or shrinks.
        from tkinter import Canvas
        holder = self.frame(parent, BG, width=30, height=30)
        holder.pack_propagate(False)
        canvas = Canvas(holder, highlightthickness=0, bd=0, bg="#182a2e", takefocus=0)
        canvas.pack(fill="both", expand=True)
        holder.egg = BrandEgg(canvas, mascot, meow, can_play)
        return holder

    def frame(self, parent, bg="transparent", border=None, **kwargs):
        return self.c.CTkFrame(parent, fg_color=bg, corner_radius=0,
                               border_width=int(border is not None), border_color=border or LINE, **kwargs)

    def label(self, parent, text="", size=13, color=TEXT, mono=False, bold=False, **kwargs):
        font = (MONO if mono else FACE, size, "bold" if bold else "normal")
        return self.c.CTkLabel(parent, text=text, font=font, text_color=color, height=18,
                               anchor="w", **kwargs)

    def button(self, parent, text, command, *, primary=False, **kwargs):
        options = dict(width=1, height=34, corner_radius=0, border_width=1,
                       fg_color=ACCENT if primary else "#20292e",
                       hover_color="#a7fff4" if primary else "#2d3b41",
                       border_color=ACCENT if primary else LINE,
                       text_color=INK if primary else TEXT, text_color_disabled="#819299",
                       font=(FACE, 12, "bold" if primary else "normal"))
        options.update(kwargs)
        btn = self.c.CTkButton(parent, text=text, command=command, **options)
        # CTk's drawn buttons do not normally participate in Tab/Space traversal.
        self.keys(btn, btn.invoke, options["border_color"])
        return btn

    def keys(self, widget, activate, base_border):
        node = widget._canvas
        node.configure(takefocus=1)
        def key(_):
            activate()
            return "break"
        node.bind("<space>", key, add="+")
        node.bind("<Return>", key, add="+")
        node.bind("<FocusIn>", lambda _: widget.configure(border_color=TEXT), add="+")
        node.bind("<FocusOut>", lambda _: widget.configure(border_color=base_border), add="+")

    def entry(self, parent, **kwargs):
        return self.c.CTkEntry(parent, corner_radius=0, height=33, fg_color=SLOT,
                               border_width=1, border_color=LINE, text_color=TEXT,
                               font=(MONO, 13), **kwargs)

    def box(self, parent, **kwargs):
        return self.c.CTkTextbox(parent, corner_radius=0, border_width=1, border_color=LINE,
                                 fg_color=SLOT, text_color=TEXT, font=(MONO, 13),
                                 scrollbar_button_color=LINE, scrollbar_button_hover_color=MUTED,
                                 **kwargs)

    def option(self, parent, values, *, command=None, width=180):
        menu = self.c.CTkOptionMenu(parent, values=values, command=command, width=width,
                                    height=32, corner_radius=0, dynamic_resizing=False,
                                    fg_color=SLOT, button_color="#2b3b41", button_hover_color=EDGE,
                                    text_color=TEXT, dropdown_fg_color=PANEL,
                                    dropdown_hover_color=EDGE, dropdown_text_color=TEXT,
                                    font=(FACE, 12), dropdown_font=(FACE, 12))

        self.menus.append(menu)
        return menu

    def unregister_menus(self):
        # CTk 5.2.x DropdownMenu.destroy removes the appearance hook but omits the DPI hook.
        # Only detach the child menus owned by this outgoing set of application tabs.
        for option in self.menus:
            dropdown = option._dropdown_menu
            self.c.ScalingTracker.remove_widget(dropdown._set_scaling, dropdown)
        self.menus.clear()

    def switch(self, parent, text, command):
        return self.c.CTkSwitch(parent, text=text, command=command, width=1, height=27,
                                switch_width=33, switch_height=17, corner_radius=2,
                                button_length=1, border_width=2, progress_color=TINT,
                                fg_color=FRAME, border_color=LINE, button_color=ACCENT,
                                button_hover_color="#abfff4", text_color=TEXT, font=(FACE, 12))

    def rule(self, parent, **pack):
        self.frame(parent, LINE, height=1).pack(fill="x", **pack)

    def panel(self, parent, stretch=False):
        card = self.frame(parent, PANEL, LINE)
        card.pack(fill="both" if stretch else "x", expand=stretch, pady=(0, 9))
        inner = self.frame(card, PANEL)
        inner.pack(fill="both", expand=True, padx=12, pady=10)
        return inner

    def section(self, parent, text):
        self.label(parent, text.upper(), 11, ACCENT, mono=True, bold=True).pack(anchor="w", pady=(0,5))


class SignalBook:
    """A five-column, keyboard-accessible tab strip with a thin selection rail."""
    def __init__(self, kit, parent):
        self.k = kit
        self.frame = kit.frame(parent, BG)
        self.bar = kit.frame(self.frame, FRAME)
        self.bar.pack(fill="x")
        self.nav = kit.frame(self.bar, FRAME)
        self.nav.pack(fill="x", padx=12)
        kit.rule(self.bar)
        self.body = kit.frame(self.frame, BG)
        self.body.pack(fill="both", expand=True, padx=16, pady=(13, 5))
        self.pages = {}
        self.buttons = {}
        self.rails = {}
        self.selected = None

    def add(self, name):
        index = len(self.pages)
        self.nav.grid_columnconfigure(index, weight=1, uniform="nav")
        wrap = self.k.frame(self.nav, FRAME)
        wrap.grid(row=0, column=index, sticky="ew")
        tab = self.k.button(wrap, name, lambda: self.set(name), height=33, border_width=1,
                            fg_color=FRAME, border_color=FRAME, text_color=MUTED, font=(FACE,12))
        tab.pack(fill="x")
        rail = self.k.frame(wrap, FRAME, height=2)
        rail.pack(fill="x")
        page = self.k.frame(self.body, BG)
        self.buttons[name], self.pages[name], self.rails[name] = tab, page, rail
        for key, direction in (("Right",1), ("Left",-1), ("Home","home"), ("End","end")):
            tab._canvas.bind("<"+key+">", lambda _, d=direction: self.travel(d), add="+")
        if self.selected is None:
            self.set(name)
        return page

    def travel(self, step):
        names = list(self.pages)
        idx = (0 if step == "home" else len(names)-1 if step == "end"
               else (names.index(self.selected) + step) % len(names))
        self.set(names[idx])
        self.buttons[names[idx]]._canvas.focus_set()
        return "break"

    def get(self):
        return self.selected

    def set(self, name):
        if name not in self.pages:
            raise ValueError("Unknown tab")
        if self.selected == name:
            return
        if self.selected is not None:
            old = self.selected
            self.pages[old].pack_forget()
            self.buttons[old].configure(text_color=MUTED, fg_color=FRAME)
            self.rails[old].configure(fg_color=FRAME)
        self.selected = name
        self.buttons[name].configure(text_color=ACCENT, fg_color="#202c31")
        self.rails[name].configure(fg_color=ACCENT)
        self.pages[name].pack(fill="both", expand=True)

    def pack(self, **opts):
        self.frame.pack(**opts)

    def destroy(self):
        self.k.unregister_menus()
        self.frame.destroy()
