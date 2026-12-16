"""Widgets UI components."""

import tkinter as tk
from tkinter import ttk
from tkinter import font as tkfont
from .theme import (
    FRONT_BG,
    FRONT_BORDER,
    FRONT_CARD_BG,
    FRONT_GRADIENT_END,
    FRONT_GRADIENT_START,
    FRONT_TEXT,
    FRONT_TEXT_MUTED,
    LIGHT_ACCENT,
    LIGHT_ACCENT_HOVER,
    LIGHT_ACCENT_SOFT,
)


def _style_light_body(base_frame):
    """Overrides `base_frame`'s (a BaseToolFrame) scrolling canvas + body
    background to the light-card palette above, instead of the default
    ttk frame background every tool screen gets otherwise. Call once at
    the top of a screen's __init__ to opt it into the light look."""
    base_frame._scroll_canvas.configure(bg=FRONT_BG)
    base_frame._scrollbar.configure(bg=FRONT_BG)
    ttk.Style().configure("FrontBody.TFrame", background=FRONT_BG)
    base_frame.body.configure(style="FrontBody.TFrame")



def _make_light_entry(parent, **kwargs):
    """Returns a `LightEntry` (see its own class docstring, further down
    this file) — kept as a separate factory function rather than having
    every call site construct `LightEntry` directly, purely for historical
    continuity: this used to build a plain flat-bordered `tk.Entry`, and
    every existing call site already goes through this function."""
    return LightEntry(parent, **kwargs)



# highlightthickness=0 + takefocus=0: these are flat, custom-styled buttons
# meant to read like web buttons — no OS focus ring / dotted focus rectangle
# left behind after a mouse click (the app is mouse-driven; Tab-to-button
# nav isn't expected on these).
def _kill_button_focus(btn):
    """`takefocus=0` only stops Tab traversal — a mouse click on a classic
    `tk.Button` (Windows) still focuses it and it then draws a dotted
    "default" focus rectangle inside itself that no widget option suppresses.
    So the moment one of these gets focus, hand it straight back to the
    toplevel (unless focus has already legitimately moved on to e.g. an
    Entry the user clicked next)."""
    def _bounce(_e):
        def go():
            try:
                if btn.winfo_exists() and btn.focus_get() is btn:
                    btn.winfo_toplevel().focus_set()
            except (tk.TclError, KeyError):
                pass
        btn.after_idle(go)
    btn.bind("<FocusIn>", _bounce, add="+")
    return btn



def _make_accent_button(parent, text, command, **kwargs):
    defaults = dict(font=("Segoe UI", 11, "bold"), bg=LIGHT_ACCENT,
                     activebackground=LIGHT_ACCENT_HOVER, fg="#ffffff",
                     activeforeground="#ffffff", relief="flat", bd=0,
                     highlightthickness=0, takefocus=0, cursor="hand2", padx=18, pady=9)
    defaults.update(kwargs)
    return _kill_button_focus(tk.Button(parent, text=text, command=command, **defaults))



def _make_ghost_button(parent, text, command, **kwargs):
    defaults = dict(font=("Segoe UI", 10, "bold"), bg=LIGHT_ACCENT_SOFT,
                     activebackground=LIGHT_ACCENT_SOFT, fg=LIGHT_ACCENT,
                     activeforeground=LIGHT_ACCENT, relief="flat", bd=0,
                     highlightthickness=0, takefocus=0, cursor="hand2", padx=14, pady=8)
    defaults.update(kwargs)
    return _kill_button_focus(tk.Button(parent, text=text, command=command, **defaults))



def _render_gradient_text(text, font_size=30, bold=True,
                           color1=FRONT_GRADIENT_START, color2=FRONT_GRADIENT_END):
    """Renders `text` as a left-to-right gradient image (purple -> indigo),
    for FrontPage's title. A one-row gradient stretched to full height is
    used instead of a per-pixel double loop, since only the gradient's
    width actually varies. Returns None (caller falls back to a plain
    solid-color ttk.Label) if PIL or a usable font isn't available."""
    try:
        from PIL import Image, ImageDraw, ImageFont, ImageTk
        font_path = "segoeuib.ttf" if bold else "segoeui.ttf"
        try:
            font = ImageFont.truetype(font_path, font_size)
        except OSError:
            font = ImageFont.load_default()
        probe = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
        bbox = probe.textbbox((0, 0), text, font=font)
        pad = 4
        w = bbox[2] - bbox[0] + pad * 2
        h = bbox[3] - bbox[1] + pad * 2
        gradient_row = Image.new("RGBA", (w, 1))
        for x in range(w):
            t = x / max(1, w - 1)
            r = int(color1[0] + (color2[0] - color1[0]) * t)
            g = int(color1[1] + (color2[1] - color1[1]) * t)
            b = int(color1[2] + (color2[2] - color1[2]) * t)
            gradient_row.putpixel((x, 0), (r, g, b, 255))
        gradient = gradient_row.resize((w, h))
        mask = Image.new("L", (w, h), 0)
        ImageDraw.Draw(mask).text((pad - bbox[0], pad - bbox[1]), text, font=font, fill=255)
        result = Image.composite(gradient, Image.new("RGBA", (w, h), (0, 0, 0, 0)), mask)
        return ImageTk.PhotoImage(result)
    except Exception:
        return None



# =============================================================================
class InfoIcon(tk.Label):
    """A small "(i)" icon that shows a floating tooltip with help text on
    hover. Drop one next to any control that could use a short explanation.
    `align="right"` lines the tooltip's right edge up with the icon's right
    edge instead of its left — useful for icons sitting near the right
    edge of a window, where a left-aligned tooltip could run off-screen."""

    def __init__(self, master, text: str, align: str = "left"):
        super().__init__(master, text="(i)", fg="#3366cc", font=("Segoe UI", 10, "bold"),
                          cursor="hand2", padx=2)
        self.help_text = text
        self.align = align
        self._tip = None
        self.bind("<Enter>", self._show)
        self.bind("<Leave>", self._hide)
        self.bind("<Destroy>", self._hide)

    def _show(self, _event=None):
        if self._tip is not None:
            return
        self._tip = tw = tk.Toplevel(self)
        tw.wm_overrideredirect(True)
        tw.attributes("-topmost", True)
        tk.Label(tw, text=self.help_text, justify="left", background="#ffffe0",
                 relief="solid", borderwidth=1, wraplength=340, font=("Segoe UI", 12),
                 padx=8, pady=6).pack()
        tw.update_idletasks()
        y = self.winfo_rooty() + self.winfo_height() + 4
        if self.align == "right":
            x = self.winfo_rootx() + self.winfo_width() - tw.winfo_reqwidth()
        else:
            x = self.winfo_rootx() + 16
        tw.wm_geometry(f"+{x}+{y}")

    def _hide(self, _event=None):
        if self._tip is not None:
            self._tip.destroy()
            self._tip = None



def _add_hover_tooltip(widget, text):
    """Same floating-tooltip behaviour as InfoIcon, but attachable to any
    existing widget directly (no separate "(i)" icon needed) — used for
    things like showing a pattern's millisecond duration only on hover, to
    keep the normal view uncluttered."""
    state = {"tip": None}

    def show(_event=None):
        if state["tip"] is not None:
            return
        tw = tk.Toplevel(widget)
        tw.wm_overrideredirect(True)
        tw.attributes("-topmost", True)
        tk.Label(tw, text=text, justify="left", background="#ffffe0",
                 relief="solid", borderwidth=1, wraplength=260, font=("Segoe UI", 11),
                 padx=6, pady=4).pack()
        tw.update_idletasks()
        x = widget.winfo_rootx()
        y = widget.winfo_rooty() + widget.winfo_height() + 4
        tw.wm_geometry(f"+{x}+{y}")
        state["tip"] = tw

    def hide(_event=None):
        if state["tip"] is not None:
            state["tip"].destroy()
            state["tip"] = None

    widget.bind("<Enter>", show)
    widget.bind("<Leave>", hide)
    widget.bind("<Destroy>", hide)



def _position_over_window(win, reference_widget, width=None, height=None):
    """Positions `win` near wherever the app's main window currently is,
    rather than letting the OS/window manager fall back to whichever
    monitor it considers "primary" — matters if the main window has been
    moved to a different monitor. Centers horizontally over the main
    window and sits a bit below its top edge."""
    top = reference_widget.winfo_toplevel()
    top.update_idletasks()
    px, py = top.winfo_x(), top.winfo_y()
    pw, ph = top.winfo_width(), top.winfo_height()
    win.update_idletasks()
    ww = width if width is not None else win.winfo_reqwidth()
    wh = height if height is not None else win.winfo_reqheight()
    x = px + max(0, (pw - ww) // 2)
    y = py + max(0, (ph - wh) // 3)
    win.geometry(f"{ww}x{wh}+{x}+{y}")



def _rounded_rect_points(x1, y1, x2, y2, r):
    """Point list for a smoothed create_polygon rounded rectangle — the
    standard tkinter recipe (a polygon with a corner point pulled in by
    the radius on each side, then smoothed so Tk bows each corner pair
    into an arc)."""
    r = min(r, (x2 - x1) / 2, (y2 - y1) / 2)
    return [
        x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r,
        x2, y2 - r, x2, y2, x2 - r, y2, x1 + r, y2,
        x1, y2, x1, y2 - r, x1, y1 + r, x1, y1,
    ]



def _draw_rounded_rect(canvas, x1, y1, x2, y2, r=12, **kwargs):
    return canvas.create_polygon(_rounded_rect_points(x1, y1, x2, y2, r), smooth=True, **kwargs)



class _IndexProgressBar(tk.Canvas):
    """A thin rounded-pill determinate progress bar — plain ttk.Progressbar
    can't get real rounded ends or a custom track/fill color pair without
    fighting native theme chrome (same "native chrome can't be restyled"
    wall this theme hits everywhere else), so this draws two stacked
    rounded rects on a Canvas instead. Used by main.py's compact indexing
    indicator; lives here (not in main.py) purely so it can share
    `_draw_rounded_rect` directly instead of importing a lone function for
    one shape. Pass `width` for a fixed-size bar packed with `side=`
    (e.g. sitting inline in a title bar corner); omit it to have the bar
    size itself to whatever width its parent hands it via `fill="x"`."""

    HEIGHT = 10
    TRACK_COLOR = "#e7e8f0"
    FILL_COLOR = "#22c55e"

    def __init__(self, parent, bg, width=None):
        super().__init__(parent, width=width, height=self.HEIGHT, highlightthickness=0, bg=bg)
        self._frac = 0.0
        self.bind("<Configure>", lambda _e: self._redraw())

    def set_progress(self, frac: float):
        self._frac = max(0.0, min(1.0, frac))
        self._redraw()

    def _redraw(self):
        self.delete("all")
        w = self.winfo_width()
        h = self.HEIGHT
        if w <= 1:
            return
        r = h / 2
        _draw_rounded_rect(self, 0, 0, w, h, r, fill=self.TRACK_COLOR, outline="")
        fill_w = w * self._frac
        if fill_w >= 1:
            _draw_rounded_rect(self, 0, 0, max(fill_w, h), h, r, fill=self.FILL_COLOR, outline="")



# Module-level "currently open" tracking for _show_light_context_menu, mirroring
# LightDropdown._open_instance — only one of these popups is ever open at a
# time, and the outside-click dismiss handler below is bound to bind_all
# exactly ONCE, permanently (add="+"), never unbound. Per CLAUDE.md's own
# warning, Tk's unbind_all clears *every* handler for a sequence on the "all"
# bindtag, not just this one — calling it here would silently wipe out other
# unrelated app-wide Button-1 handlers (main.py's click-unfocus, LightDropdown's
# own dismiss handler, etc.), so this never unbinds; it just no-ops once no
# menu is open.
_open_context_menu = {"popup": None, "close": None}

_context_menu_global_bound = False



def _close_any_open_context_menu():
    if _open_context_menu["popup"] is not None:
        close = _open_context_menu["close"]
        if close is not None:
            close()



def _on_any_click_for_context_menu(event):
    popup = _open_context_menu["popup"]
    if popup is None:
        return
    w = event.widget
    try:
        if str(w).startswith(str(popup)):
            return  # a row click on the popup itself — its own handler deals with it
    except Exception:
        pass
    _close_any_open_context_menu()



def _monitor_work_area(widget, x_root, y_root):
    """Desktop coordinates of the monitor containing a popup's anchor."""
    import sys
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        class MonitorInfo(ctypes.Structure):
            _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                        ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]

        try:
            user32 = ctypes.WinDLL("user32", use_last_error=True)
            user32.MonitorFromPoint.argtypes = (wintypes.POINT, wintypes.DWORD)
            user32.MonitorFromPoint.restype = wintypes.HANDLE
            user32.GetMonitorInfoW.argtypes = (wintypes.HANDLE, ctypes.POINTER(MonitorInfo))
            user32.GetMonitorInfoW.restype = wintypes.BOOL
            monitor = user32.MonitorFromPoint(wintypes.POINT(int(x_root), int(y_root)), 2)
            info = MonitorInfo()
            info.cbSize = ctypes.sizeof(info)
            if user32.GetMonitorInfoW(monitor, ctypes.byref(info)):
                rect = info.rcWork
                return rect.left, rect.top, rect.right, rect.bottom
        except (OSError, AttributeError):
            pass
    left, top = widget.winfo_vrootx(), widget.winfo_vrooty()
    return left, top, left + widget.winfo_vrootwidth(), top + widget.winfo_vrootheight()


def _show_light_context_menu(parent, x_root, y_root, items):
    """A rounded, custom-drawn right-click context menu positioned at
    (x_root, y_root) — replaces a plain tk.Menu (native OS chrome that
    can't be restyled to match this theme's rounded white cards, same
    "native chrome ignores styling" reasoning as LightDropdown/
    LightCheckbox elsewhere in this file).

    `items` is a list where each entry is either:
      - "separator" — a thin horizontal divider
      - (label, command) — a normal row in the default text color
      - (label, command, color) — a row in a custom color (e.g. a
        destructive "Delete" row)

    Dismissed by clicking a row (which also runs its command), clicking
    anywhere else, or Escape/losing focus — no grab_set(), same reasoning
    as LightDropdown's own popup: grabbing would block the very outside
    click this relies on to close."""
    _close_any_open_context_menu()

    ROW_H = 32
    SEP_H = 11
    PAD_Y = 6
    PAD_X = 16
    RADIUS = 10
    font = ("Segoe UI", 11)
    fnt = tkfont.Font(font=font)

    rows = []
    y = PAD_Y
    max_text_w = 0
    for item in items:
        if item == "separator":
            rows.append({"sep": True, "y1": y, "y2": y + SEP_H})
            y += SEP_H
        else:
            label, command = item[0], item[1]
            color = item[2] if len(item) > 2 else FRONT_TEXT
            max_text_w = max(max_text_w, fnt.measure(label))
            rows.append({"label": label, "command": command, "color": color,
                         "y1": y, "y2": y + ROW_H})
            y += ROW_H
    total_h = y + PAD_Y
    width = max(160, max_text_w + PAD_X * 2)

    popup = tk.Toplevel(parent)
    popup.withdraw()
    popup.overrideredirect(True)
    popup.attributes("-topmost", True)
    left, top, right, bottom = _monitor_work_area(parent, x_root, y_root)
    x = max(left, min(x_root, right - width - 4))
    y_pos = max(top, min(y_root, bottom - total_h - 4))
    popup.geometry(f"{width}x{total_h}+{x}+{y_pos}")

    canvas = tk.Canvas(popup, width=width, height=total_h, highlightthickness=0, bg=FRONT_BG)
    canvas.pack()

    state = {"hover": None, "closed": False}

    def redraw():
        canvas.delete("all")
        _draw_rounded_rect(canvas, 1, 1, width - 1, total_h - 1, RADIUS,
                            fill=FRONT_CARD_BG, outline=FRONT_BORDER, width=1.5)
        for i, row in enumerate(rows):
            if row.get("sep"):
                ym = (row["y1"] + row["y2"]) // 2
                canvas.create_line(PAD_X, ym, width - PAD_X, ym, fill=FRONT_BORDER)
                continue
            if i == state["hover"]:
                _draw_rounded_rect(canvas, 5, row["y1"] + 1, width - 5, row["y2"] - 1, 8,
                                    fill=LIGHT_ACCENT_SOFT, outline="")
            canvas.create_text(PAD_X, (row["y1"] + row["y2"]) // 2, text=row["label"],
                                anchor="w", fill=row["color"], font=font)

    def row_at(y):
        for i, row in enumerate(rows):
            if not row.get("sep") and row["y1"] <= y <= row["y2"]:
                return i
        return None

    def on_motion(event):
        idx = row_at(event.y)
        if idx != state["hover"]:
            state["hover"] = idx
            redraw()

    def close():
        if state["closed"]:
            return
        state["closed"] = True
        if _open_context_menu["popup"] is popup:
            _open_context_menu["popup"] = None
            _open_context_menu["close"] = None
        popup.destroy()

    def on_click(event):
        idx = row_at(event.y)
        close()
        if idx is not None:
            rows[idx]["command"]()

    canvas.bind("<Motion>", on_motion)
    canvas.bind("<Leave>", lambda _e: (state.update(hover=None), redraw()))
    canvas.bind("<Button-1>", on_click)
    popup.bind("<Escape>", lambda _e: close())
    popup.bind("<FocusOut>", lambda _e: close())

    global _context_menu_global_bound
    if not _context_menu_global_bound:
        _context_menu_global_bound = True
        parent.bind_all("<Button-1>", _on_any_click_for_context_menu, add="+")

    _open_context_menu["popup"] = popup
    _open_context_menu["close"] = close
    redraw()
    popup.deiconify()
    popup.focus_force()



# =============================================================================
class RoundedCard(ttk.Frame):
    """A generic rounded white card container for the light theme — the
    building block behind every "grouped box" the light theme needs
    (DiffCheckList, CopySection, and any future one). Built on a Canvas
    since ttk has no real rounded-corner/shadow support and native
    LabelFrame/theme chrome can't be reskinned to match on this theme (see
    DiffCheckList's docstring for the specifics that were confirmed the
    hard way).

    ``flat=True`` blends the body and outline into ``page_bg`` for tool
    sections that need layout padding without a visible panel. Flat
    sections use normal frame geometry rather than an embedded canvas.

    Pack arbitrary content into `.body` — the card
    resizes to fit body's own requested height when the canvas or content
    changes size. `.redraw()` can also request an update explicitly;
    repeated requests are combined into one idle callback so nested cards
    settle without recursively processing the whole window's layout."""

    RADIUS = 14
    PAD_X = 18
    PAD_Y_TOP = 12
    PAD_Y_BOTTOM = 14

    def __init__(self, master, page_bg=FRONT_BG, flat=False):
        self._surface_bg = page_bg if flat else FRONT_CARD_BG
        self._outline = page_bg if flat else FRONT_BORDER
        ttk.Frame.__init__(self, master)
        self._flat = flat
        self._redraw_job = None
        if flat:
            # Invisible sections follow their children's natural height.
            # A canvas's default request and expanding packs can otherwise
            # leave large gaps before its first visible redraw settles.
            ttk.Style(self).configure("FlatSection.TFrame", background=page_bg)
            self.configure(style="FlatSection.TFrame")
            self.body = tk.Frame(self, bg=page_bg)
            self.body.pack(fill="x", padx=self.PAD_X,
                           pady=(self.PAD_Y_TOP, self.PAD_Y_BOTTOM))
            return
        self._canvas = tk.Canvas(self, highlightthickness=0, bg=page_bg)
        self._canvas.pack(fill="both", expand=True)
        self.body = tk.Frame(self._canvas, bg=self._surface_bg)
        self._window_item = self._canvas.create_window(
            self.PAD_X, self.PAD_Y_TOP, anchor="nw", window=self.body)
        self._redraw_job = None
        self._card_size = None
        self._background_item = None
        self._canvas.bind("<Configure>", lambda e: self.redraw())
        self.body.bind("<Configure>", lambda e: self.redraw())
        self.bind("<Destroy>", self._cancel_redraw, add="+")

    def _cancel_redraw(self, event):
        if event.widget is self and self._redraw_job is not None:
            self.after_cancel(self._redraw_job)
            self._redraw_job = None

    def redraw(self):
        """Coalesce layout changes without recursively flushing Tk's idle queue."""
        if not self._flat and self._redraw_job is None:
            self._redraw_job = self.after_idle(self._redraw)

    def _redraw(self):
        self._redraw_job = None
        canvas = self._canvas
        w = canvas.winfo_width()
        if w <= 1:
            return
        body_width = max(1, w - self.PAD_X * 2)
        if int(float(canvas.itemcget(self._window_item, "width"))) != body_width:
            canvas.itemconfig(self._window_item, width=body_width)
        h = self.body.winfo_reqheight() + self.PAD_Y_TOP + self.PAD_Y_BOTTOM
        if canvas.winfo_pixels(canvas.cget("height")) != h:
            canvas.configure(height=h)
        if self._card_size == (w, h):
            return
        self._card_size = (w, h)
        points = _rounded_rect_points(1, 1, w - 2, h - 1, self.RADIUS)
        if self._background_item is None:
            self._background_item = canvas.create_polygon(
                points, smooth=True, fill=self._surface_bg,
                outline=self._outline, tags="card_bg")
            canvas.tag_lower(self._background_item)
        else:
            canvas.coords(self._background_item, *points)



# =============================================================================
_checkbox_icon_cache = {}



def _render_checkbox_icon(checked: bool, enabled: bool, size: int, accent: str):
    """Renders a smooth, anti-aliased rounded-square checkbox glyph via
    PIL — supersampled at 4x then downsampled with LANCZOS. Replaces an
    earlier version that drew the box+tick straight on a `tk.Canvas`
    (`create_polygon`/`create_line`, no anti-aliasing at all): confirmed
    via a raw-pixel screenshot zoom that it rendered as a near-square box
    (the corner radius was too small relative to the box to read as a
    curve at all at 16px) with a visibly stair-stepped, blocky checkmark
    — not a rendering bug exactly, just the hard ceiling of drawing
    diagonal lines on an unantialiased Canvas at that size. Same
    "Tk can't do this, fall back to PIL" reasoning as `_render_gradient_text`
    above. Cached by (checked, enabled, size, accent): this app only ever
    uses a handful of distinct combinations, so every LightCheckbox
    sharing the same state reuses the same rendered image."""
    key = (checked, enabled, size, accent)
    cached = _checkbox_icon_cache.get(key)
    if cached is not None:
        return cached
    from PIL import Image, ImageDraw, ImageTk
    supersample = 4
    s = size * supersample
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    radius = round(s * 0.28)
    if checked:
        fill = accent if enabled else "#eceef4"
        draw.rounded_rectangle([0, 0, s - 1, s - 1], radius=radius, fill=fill)
        tick_color = "#ffffff" if enabled else "#c7c7d6"
        pts = [(0.24 * s, 0.52 * s), (0.42 * s, 0.70 * s), (0.76 * s, 0.30 * s)]
        draw.line(pts, fill=tick_color, width=round(s * 0.11), joint="curve")
    else:
        border = max(1, round(s * 0.09))
        fill = "#ffffff" if enabled else "#f7f7fa"
        draw.rounded_rectangle([border / 2, border / 2, s - 1 - border / 2, s - 1 - border / 2],
                                radius=radius, fill=fill, outline=FRONT_BORDER, width=border)
    img = img.resize((size, size), Image.LANCZOS)
    icon = ImageTk.PhotoImage(img)
    _checkbox_icon_cache[key] = icon
    return icon



class LightCheckbox(tk.Frame):
    """A custom checkbox (PIL-rendered icon Label + text Label), used by
    DiffCheckList in light mode instead of tk.Checkbutton. Tk's classic
    Checkbutton indicator on Windows draws its checkmark glyph in a fixed
    color that ignores every color-related option (confirmed empirically:
    `selectcolor` does recolor the box fill, as used before this widget
    existed, but there is no equivalent for the tick itself) — the same
    "native chrome ignores styling" wall hit elsewhere in this redesign,
    so a fully custom box+tick is the only reliable way to get a legible
    white tick against the indigo fill. See `_render_checkbox_icon` for
    why the box itself is a rendered image rather than Canvas drawing.

    `command`, if given, is called (no args) after every toggle — same
    shape as ttk.Checkbutton's own `command=`, used for the recurring
    "child options disabled until parent checked" pattern (see CLAUDE.md).
    `set_enabled(bool)` grays the box/text out and ignores clicks while
    disabled, mirroring `.configure(state="disabled")` on the native
    ttk.Checkbutton this replaces — MapCleanerFrame's various `_sync_*`
    methods call this instead."""

    SIZE = 18
    DISABLED_FG = FRONT_TEXT_MUTED

    def __init__(self, master, text, variable, bg=FRONT_CARD_BG, fg=FRONT_TEXT,
                 accent=LIGHT_ACCENT, font=("Segoe UI", 11), command=None):
        super().__init__(master, bg=bg)
        self.variable = variable
        self.accent = accent
        self.command = command
        self._fg = fg
        self.enabled = True
        self.icon = tk.Label(self, bg=bg, bd=0, cursor="hand2")
        self.icon.pack(side="left", padx=(0, 8))
        self.label = tk.Label(self, text=text, bg=bg, fg=fg, font=font, cursor="hand2")
        self.label.pack(side="left")
        self.icon.bind("<Button-1>", self._toggle)
        self.label.bind("<Button-1>", self._toggle)
        # Redraws whenever the variable changes for *any* reason, not just
        # this checkbox's own click — needed for e.g. a "mutually exclusive
        # checkboxes" pattern (see VideoOffsetShifterFrame's Resizer/SB
        # Code checkboxes) where one checkbox's command handler sets
        # *another* checkbox's variable directly. Without this trace, that
        # other checkbox's own widget is never told to redraw and stays
        # visually stuck on its last-clicked state even though the
        # variable underneath it already changed (confirmed for real: the
        # variable was correctly False but the box still rendered checked).
        self._trace_id = variable.trace_add("write", lambda *_a: self._redraw())
        self.bind("<Destroy>", self._on_destroy)
        self._redraw()

    def _on_destroy(self, _event=None):
        try:
            self.variable.trace_remove("write", self._trace_id)
        except Exception:
            pass

    def _toggle(self, _event=None):
        if not self.enabled:
            return
        self.variable.set(not self.variable.get())  # redraw happens via the trace above
        if self.command:
            self.command()

    def set_enabled(self, enabled: bool):
        if self.enabled == enabled:
            return
        self.enabled = enabled
        cursor = "hand2" if enabled else "arrow"
        self.icon.configure(cursor=cursor)
        self.label.configure(cursor=cursor, fg=self._fg if enabled else self.DISABLED_FG)
        self._redraw()

    def _redraw(self):
        img = _render_checkbox_icon(self.variable.get(), self.enabled, self.SIZE, self.accent)
        self.icon.configure(image=img)
        self._icon_ref = img  # extra reference alongside the module-level cache



# =============================================================================
class LightRadiobutton(tk.Frame):
    """Custom-drawn radio button (Canvas circle + Label) — same rationale
    as LightCheckbox: a native ttk.Radiobutton's indicator dot on this
    theme ignores color styling the same way the checkbox tick does, so a
    legible indigo-filled dot needs a fully custom-drawn circle instead.

    Every radio button in a group must share the same `variable` (a
    StringVar) — a trace on it redraws this button whenever a *sibling*
    radio button changes it too, matching how a native radio group
    deselects the others automatically. `command`/`set_enabled` mirror
    LightCheckbox's own (see its docstring)."""

    SIZE = 16

    def __init__(self, master, text, variable, value, bg=FRONT_CARD_BG, fg=FRONT_TEXT,
                 accent=LIGHT_ACCENT, font=("Segoe UI", 11), command=None):
        super().__init__(master, bg=bg)
        self.variable = variable
        self.value = value
        self.accent = accent
        self.command = command
        self._fg = fg
        self.enabled = True
        self.canvas = tk.Canvas(self, width=self.SIZE, height=self.SIZE,
                                 bg=bg, highlightthickness=0, cursor="hand2")
        self.canvas.pack(side="left", padx=(0, 8))
        self.label = tk.Label(self, text=text, bg=bg, fg=fg, font=font, cursor="hand2")
        self.label.pack(side="left")
        self.canvas.bind("<Button-1>", self._select)
        self.label.bind("<Button-1>", self._select)
        self._trace_id = variable.trace_add("write", lambda *_a: self._redraw())
        self.bind("<Destroy>", self._on_destroy)
        self._redraw()

    def _on_destroy(self, _event=None):
        try:
            self.variable.trace_remove("write", self._trace_id)
        except Exception:
            pass

    def _select(self, _event=None):
        if not self.enabled:
            return
        self.variable.set(self.value)
        if self.command:
            self.command()

    def set_enabled(self, enabled: bool):
        self.enabled = enabled
        cursor = "hand2" if enabled else "arrow"
        self.canvas.configure(cursor=cursor)
        self.label.configure(cursor=cursor, fg=self._fg if enabled else LightCheckbox.DISABLED_FG)
        self._redraw()

    def _redraw(self):
        self.canvas.delete("all")
        selected = self.variable.get() == self.value
        if self.enabled:
            outline = self.accent if selected else FRONT_BORDER
            dot = self.accent
        else:
            outline = FRONT_BORDER
            dot = "#c7c7d6"
        self.canvas.create_oval(1, 1, self.SIZE - 1, self.SIZE - 1,
                                 fill="#ffffff", outline=outline, width=1.5)
        if selected:
            pad = 4
            self.canvas.create_oval(pad, pad, self.SIZE - pad, self.SIZE - pad,
                                     fill=dot, outline="")



# =============================================================================
class LightSpinner(tk.Frame):
    """A numeric Entry + up/down stepper, replacing tk.Spinbox on the light
    theme. tk.Spinbox keeps a visible native seam/border around its
    button area no matter how flat its `buttonuprelief`/`buttondownrelief`
    are configured (confirmed empirically: even fully flattened, the
    button area still reads as a separate glued-on box next to the entry,
    sticking out against the rest of the flat light-themed card) — so
    this wraps a single shared border around a plain Entry plus two tiny
    Canvas-drawn triangle buttons instead, rendering as one seamless box
    like every other light-themed input.

    `fmt`, if given, is an old-style `%`-format string (e.g. "%.1f",
    "%d") applied to the value after each step, matching tk.Spinbox's own
    `format=` option. `on_change`, if given, is called (no args) after
    every step. `validate=(mode, command)` is forwarded to the inner
    Entry's own `validate`/`validatecommand`, same shape as tk.Spinbox's
    own key-validation. `.entry` is exposed directly for callers that
    need to bind their own events (e.g. `<FocusOut>` clamping) the way
    they would on a plain Entry — **always pass `add="+"`** when doing so,
    since this widget already binds its own `<FocusIn>`/`<FocusOut>` on
    `.entry` (for the focus-highlight border below) using `add="+"`
    itself; a plain non-additive `.bind()` would silently replace *both*
    bindings with just the caller's own.

    The border is drawn on a `tk.Canvas` (rounded rect, same construction
    as `RoundedCard`/`LightEntry`) rather than via a plain
    `highlightthickness` square border — `tk.Spinbox`'s square corners
    were never the actual reason this widget exists (see the class's own
    reasoning above about the seam/border around Spinbox's button area),
    but leaving this one square while every text field around it went
    rounded would look inconsistent."""

    RADIUS = 8
    BOX_H = 36
    # See LightEntry.TEXT_Y_NUDGE/BOX_SHIFT — a real tk.Entry embedded on
    # a canvas and centered by pure geometry renders visibly higher than
    # a sibling Label centered the same way; this widget embeds a real
    # Entry the same way LightEntry does, so it needs the identical
    # two-part correction (and the same place()-based BOX_SHIFT technique
    # to move the box itself without a caller's own centering halving it).
    TEXT_Y_NUDGE = 0
    BOX_SHIFT = 0

    def __init__(self, master, textvariable, from_, to, increment=1, width=5,
                 fmt=None, bg=FRONT_CARD_BG, fg=FRONT_TEXT, accent=LIGHT_ACCENT,
                 font=("Segoe UI", 11), on_change=None, validate=None, parse=None):
        super().__init__(master, bg=bg, highlightthickness=0)
        self.bg = bg
        self.accent = accent
        self._border_color = FRONT_BORDER
        self.textvariable = textvariable
        self.from_ = from_
        self.to = to
        self.increment = increment
        # `fmt` may be a `%`-style string (like tk.Spinbox's `format=`) or a
        # callable value->str; `parse` is the inverse (str->number), for a
        # field whose displayed text isn't a bare number (e.g. an mm:ss:mmm
        # timestamp). Both default to plain float/str round-tripping.
        self.fmt = fmt
        self._parse = parse or float
        self.on_change = on_change
        self.enabled = True

        self.canvas = tk.Canvas(self, height=self.BOX_H, highlightthickness=0, bg=bg)
        inner = tk.Frame(self.canvas, bg=bg)

        entry_kwargs = dict(textvariable=textvariable, width=width, relief="flat", bd=0,
                             bg=bg, fg=fg, insertbackground=fg, font=font, highlightthickness=0,
                             disabledbackground=bg, readonlybackground=bg)
        if validate is not None:
            entry_kwargs["validate"] = validate[0]
            entry_kwargs["validatecommand"] = validate[1]
        self.entry = tk.Entry(inner, **entry_kwargs)
        self.entry.pack(side="left", padx=(4, 2))

        arrows = tk.Frame(inner, bg=bg)
        arrows.pack(side="left", padx=(0, 2))
        self.up_canvas = tk.Canvas(arrows, width=12, height=8, bg=bg, highlightthickness=0, cursor="hand2")
        self.up_canvas.pack(side="top")
        self.down_canvas = tk.Canvas(arrows, width=12, height=8, bg=bg, highlightthickness=0, cursor="hand2")
        self.down_canvas.pack(side="top")
        self.up_canvas.bind("<Button-1>", lambda e: self._step(1))
        self.down_canvas.bind("<Button-1>", lambda e: self._step(-1))
        self._draw_arrows()

        inner.update_idletasks()
        self._inner_w = inner.winfo_reqwidth()
        self.canvas.create_window(8, self.BOX_H // 2 + self.TEXT_Y_NUDGE, window=inner, anchor="w")
        box_w = self._inner_w + 16
        self.canvas.configure(width=box_w)
        self.configure(width=box_w, height=self.BOX_H)
        self._position_canvas()
        # See LightEntry._position_canvas for why this re-centers on every
        # real <Configure> instead of trusting a fixed y=BOX_SHIFT offset
        # — a caller's `ipady` on its own grid()/pack() call genuinely
        # resizes this widget beyond BOX_H, same as it does for LightEntry.
        self.bind("<Configure>", lambda e: self._position_canvas(e.height))

        self.entry.bind("<FocusIn>", lambda _e: self._set_focused(True), add="+")
        self.entry.bind("<FocusOut>", lambda _e: self._set_focused(False), add="+")
        self._redraw()

    def _position_canvas(self, height=None):
        # Use the <Configure> event's own height when we have it — calling
        # update_idletasks() from inside a Configure handler forces a
        # re-entrant relayout of the whole parent, which is O(n^2) when a
        # tableful of these re-lay-out at once.
        if height is None:
            self.update_idletasks()
            height = self.winfo_height()
        y = max(0, (height - self.BOX_H) // 2) + self.BOX_SHIFT
        self.canvas.place(x=0, y=y)

    def _set_focused(self, focused):
        self._border_color = self.accent if focused else FRONT_BORDER
        self._redraw()

    def _redraw(self):
        c = self.canvas
        w = self._inner_w + 16
        c.delete("box")
        _draw_rounded_rect(c, 1, 1, w - 1, self.BOX_H - 1, self.RADIUS,
                            fill=self.bg, outline=self._border_color, width=1.5, tags="box")
        c.tag_lower("box")

    def _draw_arrows(self):
        color = FRONT_TEXT_MUTED if self.enabled else "#d7d7e0"
        ids = getattr(self, "_arrow_ids", None)
        if ids:
            # recolor the existing triangles rather than delete + recreate —
            # this is on the hot path for bulk enable/disable (S-cascade).
            self.up_canvas.itemconfigure(ids[0], fill=color)
            self.down_canvas.itemconfigure(ids[1], fill=color)
            return
        up = self.up_canvas.create_polygon(1, 7, 6, 1, 11, 7, fill=color, outline="")
        # Not a literal mirror of the up triangle's coordinates (1,1 / 6,7 /
        # 11,1) — confirmed empirically (screenshot + per-row pixel count)
        # that Tk's polygon scan-fill rasterizes a flat-top triangle
        # differently from a flat-bottom one: the exact mirror rendered as
        # 6 filled rows / 35px versus the up triangle's 5 rows / 25px, a
        # visibly "bigger" down arrow despite identical-looking coordinates.
        # These coordinates (base narrowed to 1.5-10.5, base row at y=2
        # instead of y=1) were the one candidate, out of several tried,
        # that rasterized to an exact pixel-for-pixel mirror of the up
        # triangle (25px, 5 rows, row-width profile 9,7,5,3,1 vs up's
        # 1,3,5,7,9) — don't "simplify" this back to a clean mirror of the
        # up coordinates, that's the version confirmed to look bigger.
        dn = self.down_canvas.create_polygon(1.5, 2, 6, 7, 10.5, 2, fill=color, outline="")
        self._arrow_ids = (up, dn)

    def _step(self, direction):
        if not self.enabled:
            return
        try:
            val = self._parse(self.textvariable.get())
        except (ValueError, TypeError):
            val = None
        if val is None:
            val = self.from_
        val = round(val + direction * self.increment, 6)
        val = max(self.from_, min(self.to, val))
        if callable(self.fmt):
            text = self.fmt(val)
        elif self.fmt:
            text = self.fmt % val
        elif val == int(val):
            # Without an explicit fmt, `val` is still a float internally
            # (see the float() conversion above) even for an
            # integer-only field like a plain +/-1 offset stepper — left
            # as str(val) this prints a stray ".0" on every whole number
            # (confirmed for real: stepping "New offset" turned 17500 into
            # "17500.0"). Only reaching for int() when the value actually
            # *is* whole keeps a genuinely fractional value (e.g. an
            # increment=0.1 field with no fmt given) printing normally.
            text = str(int(val))
        else:
            text = str(val)
        self.textvariable.set(text)
        if self.on_change:
            self.on_change()

    def set_enabled(self, enabled: bool):
        if self.enabled == enabled:
            return
        self.enabled = enabled
        self.entry.configure(state="normal" if enabled else "disabled")
        cursor = "hand2" if enabled else "arrow"
        self.up_canvas.configure(cursor=cursor)
        self.down_canvas.configure(cursor=cursor)
        self._draw_arrows()



# =============================================================================
class LightDropdown(tk.Frame):
    """Read-only dropdown/picker, replacing ttk.Combobox(state="readonly")
    on the light theme. Every ttk.Combobox this replaces was already
    read-only (a picker, not free-text entry) — this widget only supports
    that mode, same "custom-drawn because native chrome can't be
    controlled" reasoning as LightCheckbox/LightRadiobutton: ttk's native
    popdown listbox is a plain unstyled rectangle (selectbackground/
    selectforeground/font are about the only things you can touch) with
    no rounded corners and no per-row hover highlight, so matching a
    rounded-corner panel with a lavender hover bar needs a fully custom
    popup instead.

    Backed by a `textvariable` StringVar the same way ttk.Combobox is
    (`.get()`/`.set()` on it work exactly the same), and generates the
    same `<<ComboboxSelected>>` virtual event on selection so an existing
    `.bind("<<ComboboxSelected>>", ...)` call site doesn't need to change.
    `.set_values(values)` replaces ttk.Combobox's `combo["values"] = ...`
    bracket-assignment idiom — "values" isn't a real Tk widget option, so
    plain item assignment doesn't apply to a hand-built widget like this.

    Only one dropdown's popup can be open at a time app-wide — opening a
    second closes whichever one was already open, tracked via the
    `_open_instance` class attribute (mirrors a native `<select>`).

    Dismissed the same way a native `<select>` would be, via three
    independent mechanisms since no single Tk event reliably covers every
    case (see `_ensure_global_handlers`):
    - Selecting a row, or `<Escape>`/`<FocusOut>` on the popup itself.
    - Clicking anywhere else *in this app* — a permanent, app-wide
      `bind_all("<Button-1>", ..., add="+")` installed once (not per
      dropdown) and never removed, so it can't ever clash with or clobber
      main.py's own pre-existing global click-unfocus handler.
    - The window *hosting the dropdown* losing OS-level activation (e.g.
      Alt-Tab, or clicking a different application) — `<FocusOut>` on the
      borderless popup itself was found not to fire reliably for this in
      practice, so each real (decorated) Toplevel that ever hosts a
      dropdown also gets a `<Deactivate>` binding, lazily, the first time
      one is created inside it."""

    ROW_H = 32
    RADIUS = 10
    PAD_Y = 6

    _open_instance = None
    _global_click_bound = False
    _deactivate_bound_toplevels = set()  # str(toplevel) already wired up

    def __init__(self, master, textvariable, values=(), width=20,
                 bg=FRONT_CARD_BG, page_bg=FRONT_BG, fg=FRONT_TEXT,
                 accent=LIGHT_ACCENT, font=("Segoe UI", 11)):
        super().__init__(master, bg=page_bg, highlightthickness=0)
        self.textvariable = textvariable
        self.values = list(values)
        self.bg = bg
        self.page_bg = page_bg
        self.fg = fg
        self.accent = accent
        self.font = font
        self._is_open = False
        self._destroying = False
        self._popup = None
        self._popup_canvas = None
        self._hover_index = None
        self._current_idx = None
        self._box_h = 32
        # This widget draws its own box on a Canvas (for real rounded
        # corners, unlike a plain Entry/ttk.Combobox) rather than wrapping
        # a real Entry, so it has no built-in "width in characters" the
        # way tk.Entry does — approximated here from the given char count
        # instead, close enough to match how wide the ttk.Combobox call
        # sites this replaces used to size themselves.
        self._box_w = max(60, width * 8 + 34)

        self.canvas = tk.Canvas(self, width=self._box_w, height=self._box_h,
                                 highlightthickness=0, bg=page_bg, cursor="hand2")
        self.canvas.pack()
        self.canvas.bind("<Button-1>", self._toggle)
        self._trace_id = textvariable.trace_add("write", lambda *_a: self._redraw())
        self.bind("<Destroy>", self._on_destroy)
        self._ensure_global_handlers()
        self._redraw()

    def _ensure_global_handlers(self):
        cls = LightDropdown
        if not cls._global_click_bound:
            cls._global_click_bound = True
            # add="+" so this coexists with any other app-wide Button-1
            # handler (main.py's App already installs one for a different
            # reason) rather than overwriting it — and since this is only
            # ever *added*, never removed, there's no matching unbind_all
            # to ever risk wiping that other handler out either (unlike
            # bind_all, Tk's unbind_all clears *every* handler for a
            # sequence on the "all" bindtag, not just this one — see
            # CLAUDE.md).
            self.bind_all("<Button-1>", LightDropdown._on_any_click, add="+")
        top = self.winfo_toplevel()
        key = str(top)
        if key not in cls._deactivate_bound_toplevels:
            cls._deactivate_bound_toplevels.add(key)
            top.bind("<Deactivate>", lambda _e: LightDropdown._close_open_instance(), add="+")

    @staticmethod
    def _close_open_instance():
        inst = LightDropdown._open_instance
        if inst is not None:
            inst._close_popup()

    @staticmethod
    def _on_any_click(event):
        inst = LightDropdown._open_instance
        if inst is None:
            return
        w = event.widget
        if w is inst.canvas:
            return  # the box's own <Button-1> handler already deals with this click
        if inst._popup is not None:
            try:
                if str(w).startswith(str(inst._popup)):
                    return  # a row click — the popup canvas's own handler deals with it
            except Exception:
                pass
        inst._close_popup()

    def _on_destroy(self, _event=None):
        self._destroying = True
        try:
            self.textvariable.trace_remove("write", self._trace_id)
        except Exception:
            pass
        self._close_popup()

    def set_values(self, values):
        self.values = list(values)

    def _redraw(self):
        c = self.canvas
        c.delete("all")
        border = self.accent if self._is_open else FRONT_BORDER
        _draw_rounded_rect(c, 1, 1, self._box_w - 1, self._box_h - 1, self.RADIUS,
                            fill=self.bg, outline=border, width=1.5)
        c.create_text(12, self._box_h // 2, text=self.textvariable.get(), anchor="w",
                       fill=self.fg, font=self.font)
        # Chevron flips to point up while the popup is open, matching a
        # native <select>'s own convention for signalling open/closed.
        cx, cy = self._box_w - 18, self._box_h // 2
        pts = (cx - 5, cy + 2, cx + 5, cy + 2, cx, cy - 3) if self._is_open \
            else (cx - 5, cy - 2, cx + 5, cy - 2, cx, cy + 3)
        c.create_polygon(pts, fill=FRONT_TEXT_MUTED, outline="")

    def _toggle(self, _event=None):
        if self._is_open:
            self._close_popup()
        else:
            self._open_popup()

    def _open_popup(self):
        if LightDropdown._open_instance is not None and LightDropdown._open_instance is not self:
            LightDropdown._open_instance._close_popup()
        if not self.values:
            return
        self._is_open = True
        LightDropdown._open_instance = self
        self._redraw()

        popup = tk.Toplevel(self)
        popup.overrideredirect(True)
        popup.attributes("-topmost", True)
        self._popup = popup

        w = self._box_w
        h = len(self.values) * self.ROW_H + self.PAD_Y * 2
        x = self.winfo_rootx()
        y = self.winfo_rooty() + self._box_h + 4
        popup.geometry(f"{w}x{h}+{x}+{y}")

        canvas = tk.Canvas(popup, width=w, height=h, highlightthickness=0, bg=self.page_bg)
        canvas.pack()
        self._popup_canvas = canvas
        self._hover_index = None
        try:
            self._current_idx = self.values.index(self.textvariable.get())
        except ValueError:
            self._current_idx = None
        self._draw_popup_rows()

        canvas.bind("<Motion>", self._on_popup_motion)
        canvas.bind("<Leave>", lambda _e: self._set_hover(None))
        canvas.bind("<Button-1>", self._on_popup_click)
        # No grab_set() — this is a transient popup, not a modal dialog;
        # grabbing would block the outside click this relies on to close.
        popup.bind("<Escape>", lambda _e: self._close_popup())
        popup.bind("<FocusOut>", lambda _e: self._close_popup())
        popup.focus_force()

    def _draw_popup_rows(self):
        c = self._popup_canvas
        c.delete("all")
        w = self._box_w
        h = len(self.values) * self.ROW_H + self.PAD_Y * 2
        _draw_rounded_rect(c, 1, 1, w - 1, h - 1, self.RADIUS,
                            fill=self.bg, outline=FRONT_BORDER, width=1.5)
        for i, val in enumerate(self.values):
            y1 = self.PAD_Y + i * self.ROW_H
            y2 = y1 + self.ROW_H
            if i == self._hover_index:
                _draw_rounded_rect(c, 5, y1 + 2, w - 5, y2 - 2, 8,
                                    fill=LIGHT_ACCENT_SOFT, outline="")
            selected = i == self._current_idx
            text_color = self.accent if selected else self.fg
            text_font = (self.font[0], self.font[1], "bold") if selected else self.font
            c.create_text(16, (y1 + y2) // 2, text=str(val), anchor="w",
                           fill=text_color, font=text_font)

    def _on_popup_motion(self, event):
        idx = (event.y - self.PAD_Y) // self.ROW_H
        self._set_hover(idx if 0 <= idx < len(self.values) else None)

    def _set_hover(self, idx):
        if idx != self._hover_index:
            self._hover_index = idx
            self._draw_popup_rows()

    def _on_popup_click(self, event):
        idx = (event.y - self.PAD_Y) // self.ROW_H
        if 0 <= idx < len(self.values):
            self.textvariable.set(self.values[idx])
            self._close_popup()
            self.event_generate("<<ComboboxSelected>>")

    def _close_popup(self):
        if self._popup is not None:
            self._popup.destroy()
            self._popup = None
            self._popup_canvas = None
        if self._is_open:
            self._is_open = False
            if not self._destroying:
                self._redraw()
        if LightDropdown._open_instance is self:
            LightDropdown._open_instance = None



# =============================================================================
class LightEntry(tk.Frame):
    """Rounded-corner text field, replacing the flat `highlightthickness`-
    bordered `tk.Entry` that `_make_light_entry` used to return directly.
    A plain `tk.Entry` has no border-radius option of its own — same
    structural limit as everything else on this theme — so this wraps a
    real, borderless `tk.Entry` inside a `tk.Canvas`-drawn rounded
    rectangle instead, the same "Canvas background + embedded real
    widget" construction `RoundedCard`/`LightSpinner` already use. Applies
    equally to a typeable field (`state="normal"`, the default) and an
    untypeable one (`state="readonly"`/`"disabled"`) — the rounded box
    itself doesn't care which; only the embedded `Entry`'s own state does.

    Drop-in replacement for what `_make_light_entry` used to return —
    every existing call site already only ever used `.get()`/`.insert()`/
    `.delete()`/`.bind()` (all forwarded here to the real inner `Entry`,
    `.entry`) and `.configure(state=...)` (the one configure kwarg any
    call site actually used post-construction, forwarded the same way).
    `.pack()`/`.grid()` work as normal since this is a real `tk.Frame`.

    Supports being stretched via `.grid(sticky="we")` in a weighted
    column (used by Metadata Manager's tag fields) — the rounded rect and
    the embedded `Entry`'s own width both track the canvas's actual
    allocated width on `<Configure>`, the same resize-tracking
    `RoundedCard` already needs for its own body.

    Border turns `accent`-colored while the `Entry` has keyboard focus,
    matching `LightSpinner`/`LightDropdown`'s own focus-highlight
    convention."""

    RADIUS = 8
    PAD_X = 10
    BOX_H = 36
    # A real tk.Entry, embedded on a canvas via create_window and centered
    # purely by geometry (BOX_H // 2), renders its text visibly *higher*
    # than a tk.Label centered the same way with the same font — Tk's two
    # widget implementations don't vertically position text within their
    # own box identically. TEXT_Y_NUDGE closes *that* gap on its own,
    # independently of BOX_SHIFT below, which moves the box (and this
    # already-centered text riding along inside it) as one rigid unit
    # relative to a sibling Label, purely for visual taste. Don't "solve"
    # BOX_SHIFT by adjusting this instead (or vice versa) — that
    # reintroduces the very gap TEXT_Y_NUDGE exists to close, just
    # relative to the box instead of the Label; keep the two independent.
    # Tuned by real screenshot + pixel measurement each time, not guessed
    # — most recently nudged back up slightly (6 -> 4) per direct visual
    # feedback that text sat a touch low within the box's own borders.
    TEXT_Y_NUDGE = 0
    # Shifts the drawn box (and everything on its canvas — border *and*
    # embedded Entry together) down within this widget's own row-alignment
    # bounding box, via `place()` rather than pack()'d padding. A caller's
    # grid/pack centers *this whole widget* against a sibling Label using
    # this widget's own declared height (BOX_H, unchanged) — so ordinary
    # padding added on just one side gets *halved* by that same centering
    # (half the added space ends up above the old center, half below,
    # diluting a desired D-pixel shift down to only D/2). `place()` here
    # sidesteps that: the canvas is deliberately allowed to render
    # BOX_SHIFT px past this Frame's own declared bottom edge, which
    # doesn't disturb the Frame's own declared size (still exactly BOX_H,
    # so it keeps centering against the Label exactly as it always did)
    # while still visibly moving the box itself down by the full,
    # undiluted BOX_SHIFT. Since this Frame has no visible content of its
    # own (bg matches the canvas's), the overflow is seamless. Purely a
    # deliberate visual offset from the Label's exact center, requested
    # directly — the box+text unit still keeps its own internal centering
    # (via TEXT_Y_NUDGE above) exactly as before.
    BOX_SHIFT = 0

    def __init__(self, parent, bg=FRONT_CARD_BG, fg=FRONT_TEXT,
                 accent=LIGHT_ACCENT, font=("Segoe UI", 11), **entry_kwargs):
        super().__init__(parent, bg=bg, highlightthickness=0)
        self.bg = bg
        self.accent = accent
        self._border_color = FRONT_BORDER
        self._focused = False
        self._invalid = False

        self.canvas = tk.Canvas(self, height=self.BOX_H, highlightthickness=0, bg=bg)

        defaults = dict(relief="flat", bd=0, highlightthickness=0,
                         bg=bg, fg=fg, font=font, insertbackground=fg,
                         disabledbackground=bg, readonlybackground=bg)
        defaults.update(entry_kwargs)
        self.entry = tk.Entry(self.canvas, **defaults)
        self.entry.update_idletasks()
        self._entry_w = self.entry.winfo_reqwidth()
        self._window_id = self.canvas.create_window(
            self.PAD_X, self.BOX_H // 2 + self.TEXT_Y_NUDGE, window=self.entry, anchor="w")

        self._current_w = self._entry_w + self.PAD_X * 2
        self.canvas.configure(width=self._current_w)
        self.configure(width=self._current_w, height=self.BOX_H)
        self._position_canvas()

        # bind() is overridden below to forward to the inner Entry (so
        # external callers can do e.g. `light_entry.bind("<<Paste>>", ...)`
        # without reaching into `.entry` themselves) — this Frame-level
        # <Configure> binding needs the real tk.Frame.bind underneath that
        # override, not the override itself.
        tk.Frame.bind(self, "<Configure>", self._on_configure)
        # add="+" so an external `.bind("<FocusOut>", ...)` call (e.g. a
        # numeric field clamping its value on focus-out) coexists with
        # this instead of silently replacing it — see LightSpinner's own
        # docstring note about the identical hazard.
        self.entry.bind("<FocusIn>", lambda _e: self._set_focused(True), add="+")
        self.entry.bind("<FocusOut>", lambda _e: self._set_focused(False), add="+")
        self._redraw()

    def _position_canvas(self, width=None, height=None):
        # Centers the canvas within this widget's *actual* current height
        # before applying BOX_SHIFT — NOT a hardcoded y=BOX_SHIFT assuming
        # self stays exactly BOX_H tall. A caller's `ipady` on its own
        # grid()/pack() call genuinely *resizes* this widget (confirmed
        # for real: unlike pady, which only adds external margin around an
        # unchanged-size widget, ipady inflates the widget's own allocated
        # rectangle) — Metadata Manager's fields use ipady=6, making self
        # 48px tall, not 36.
        #
        # `height` comes from the <Configure> event when available —
        # calling update_idletasks() from inside a Configure handler forces
        # a re-entrant relayout of the parent, which is O(n^2) when a
        # tableful of these re-lay-out at once (delete-undo in the Timing
        # Editor). Only fall back to the live query when called directly.
        if height is None:
            self.update_idletasks()
            height = self.winfo_height()
        y = max(0, (height - self.BOX_H) // 2) + self.BOX_SHIFT
        kwargs = {"x": 0, "y": y}
        if width is not None:
            kwargs["width"] = width
        self.canvas.place(**kwargs)

    def _on_configure(self, event):
        if event.width == self._current_w:
            # only moved (or height changed) — no need to recut the border
            # or resize the embedded entry. This matters when a tableful of
            # these shift on a row show/hide.
            self._position_canvas(width=None, height=event.height)
            return
        self._current_w = event.width
        self._position_canvas(width=event.width, height=event.height)
        self.canvas.itemconfig(self._window_id,
                                width=max(self._entry_w, event.width - self.PAD_X * 2))
        self._redraw()

    def _set_focused(self, focused):
        self._focused = focused
        self._update_border()

    def set_invalid(self, invalid):
        self._invalid = invalid
        self._update_border()

    def _update_border(self):
        self._border_color = ("#dc2626" if self._invalid else
                              self.accent if self._focused else FRONT_BORDER)
        self._redraw()

    def _redraw(self):
        c = self.canvas
        c.delete("box")
        _draw_rounded_rect(c, 1, 1, self._current_w - 1, self.BOX_H - 1, self.RADIUS,
                            fill=self.bg, outline=self._border_color, width=1.5, tags="box")
        c.tag_lower("box")

    # --- Entry-compatible surface, forwarded to the real inner Entry ---
    def get(self, *args, **kwargs):
        return self.entry.get(*args, **kwargs)

    def insert(self, *args, **kwargs):
        return self.entry.insert(*args, **kwargs)

    def delete(self, *args, **kwargs):
        return self.entry.delete(*args, **kwargs)

    def bind(self, *args, **kwargs):
        return self.entry.bind(*args, **kwargs)

    def configure(self, **kwargs):
        if "state" in kwargs:
            self.entry.configure(state=kwargs.pop("state"))
        if kwargs:
            super().configure(**kwargs)

    config = configure



# =============================================================================
class LightSwitch(tk.Canvas):
    """Compact on/off switch with a keyboard-accessible focus target."""
    def __init__(self, master, variable, command=None, bg=FRONT_BG):
        super().__init__(master, width=34, height=20, bg=bg, bd=0,
                         highlightthickness=1, highlightbackground=bg,
                         highlightcolor=LIGHT_ACCENT, takefocus=True, cursor="hand2")
        self.variable = variable
        self.command = command
        self._trace_id = variable.trace_add("write", lambda *_: self._redraw())
        self.bind("<Button-1>", self._toggle)
        self.bind("<space>", self._toggle)
        self.bind("<Return>", self._toggle)
        self.bind("<Destroy>", self._on_destroy)
        self._redraw()

    def _toggle(self, _event=None):
        self.focus_set()
        self.variable.set(not self.variable.get())
        if self.command:
            self.command()
        return "break"

    def _redraw(self):
        from PIL import Image, ImageDraw, ImageTk
        scale = 8
        # Composite onto the actual canvas background before downsampling:
        # Tk's handling of translucent image edges can otherwise look jagged.
        image = Image.new("RGB", (34 * scale, 20 * scale), self.cget("bg"))
        draw = ImageDraw.Draw(image)
        enabled = self.variable.get()
        draw.rounded_rectangle((scale, scale, 33 * scale, 19 * scale), radius=9 * scale,
                               fill=LIGHT_ACCENT if enabled else "#c9cbd6")
        left = 16 if enabled else 2
        draw.ellipse((left * scale, 2 * scale, (left + 16) * scale, 18 * scale), fill="white")
        self._image = ImageTk.PhotoImage(
            image.resize((34, 20), Image.Resampling.LANCZOS), master=self)
        self.delete("all")
        self.create_image(0, 0, anchor="nw", image=self._image)

    def _on_destroy(self, event):
        if event.widget is self:
            self.variable.trace_remove("write", self._trace_id)



class _TransportButton(tk.Canvas):
    """Small canvas-drawn rewind/play/pause/forward icon button, used by
    VideoPreviewWindow's seek row instead of the Unicode "media control"
    glyphs (ffff/f8/e9) — those render with a built-in square frame baked
    right into the glyph itself on Windows (Segoe UI Emoji), which a
    ttk.Button's own border used to mask but a borderless flat button
    exposes as an unwanted box around each icon. Drawing the triangles/bars
    directly sidesteps the font entirely, matching the rest of this theme's
    "native rendering can't be controlled, draw it ourselves" approach
    (see LightCheckbox/LightRadiobutton)."""

    def __init__(self, parent, kind, command, size=26, bg=FRONT_BG,
                 fg=FRONT_TEXT, hover_fg=LIGHT_ACCENT):
        super().__init__(parent, width=size, height=size, bg=bg,
                          highlightthickness=0, cursor="hand2")
        self.kind = kind
        self.fg = fg
        self.hover_fg = hover_fg
        self._draw(fg)
        self.bind("<Button-1>", lambda _e: command())
        self.bind("<Enter>", lambda _e: self._draw(self.hover_fg))
        self.bind("<Leave>", lambda _e: self._draw(self.fg))

    def set_kind(self, kind):
        self.kind = kind
        self._draw(self.fg)

    def _draw(self, color):
        self.delete("icon")
        cx, cy = int(self["width"]) / 2, int(self["height"]) / 2
        if self.kind == "back":
            self.create_polygon(cx + 1, cy - 7, cx + 1, cy + 7, cx - 6, cy,
                                 fill=color, outline=color, tags="icon")
            self.create_polygon(cx + 8, cy - 7, cx + 8, cy + 7, cx + 1, cy,
                                 fill=color, outline=color, tags="icon")
        elif self.kind == "forward":
            self.create_polygon(cx - 8, cy - 7, cx - 8, cy + 7, cx - 1, cy,
                                 fill=color, outline=color, tags="icon")
            self.create_polygon(cx - 1, cy - 7, cx - 1, cy + 7, cx + 6, cy,
                                 fill=color, outline=color, tags="icon")
        elif self.kind == "play":
            self.create_polygon(cx - 5, cy - 7, cx - 5, cy + 7, cx + 6, cy,
                                 fill=color, outline=color, tags="icon")
        elif self.kind == "pause":
            self.create_rectangle(cx - 6, cy - 7, cx - 2, cy + 7, fill=color,
                                   outline=color, tags="icon")
            self.create_rectangle(cx + 2, cy - 7, cx + 6, cy + 7, fill=color,
                                   outline=color, tags="icon")
