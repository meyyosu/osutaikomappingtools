"""Search UI components."""

import os
import tkinter as tk
from scrollbars import AutoHideScrollbar
from .scrolling import (
    _wheel_belongs_to_page,
)
from .theme import (
    FRONT_BG,
    FRONT_BORDER,
    FRONT_CARD_BG,
    FRONT_TEXT,
    FRONT_TEXT_MUTED,
    LIGHT_ACCENT,
    LIGHT_ACCENT_SOFT,
)
from .widgets import (
    _make_ghost_button,
    _position_over_window,
)


class SongSearchResultsWindow(tk.Toplevel):
    """A scrollable list of search results, each showing a small background
    thumbnail plus "Artist - Title", so the user can quickly spot and pick
    the song they meant even among similarly-named results. Clicking a row
    selects that map and closes the window."""

    THUMB_W, THUMB_H = 64, 36
    MAX_ROWS_VISIBLE = 8
    ROW_BG = FRONT_CARD_BG
    ROW_HOVER_BG = LIGHT_ACCENT_SOFT

    def __init__(self, app, matches, on_select):
        super().__init__(app)
        # Stay hidden until every row is built and the window is
        # positioned — otherwise the WM maps it at a default spot/size
        # first, so it visibly flashes there and jumps into place
        # ("ghost window"). Shown via deiconify() at the very end.
        self.withdraw()
        self.title(f"Search results ({len(matches)})")
        self.configure(bg=FRONT_BG)
        self.resizable(False, True)
        self.on_select = on_select
        self._thumb_images = []  # keep references so Tk doesn't GC them
        self._row_labels = []    # (entry, text_label) pairs, for the あ toggle
        self.use_romanised = False

        top = tk.Frame(self, bg=FRONT_BG)
        top.pack(fill="x")
        n = len(matches)
        tk.Label(top, text=f"{n} result{'s' if n != 1 else ''}", bg=FRONT_BG, fg=FRONT_TEXT,
                 font=("Segoe UI", 12, "bold")).pack(side="left", padx=12, pady=10)
        _make_ghost_button(top, "あ", self.toggle_display, width=3).pack(side="right", padx=10, pady=8)

        tk.Frame(self, bg=FRONT_BORDER, height=1).pack(fill="x")

        outer = tk.Frame(self, bg=FRONT_BG)
        outer.pack(fill="both", expand=True)

        self._canvas = canvas = tk.Canvas(outer, width=480, highlightthickness=0, bg=FRONT_BG)
        scrollbar = AutoHideScrollbar(outer, command=canvas.yview, target=canvas)
        inner = tk.Frame(canvas, bg=FRONT_BG)
        inner.bind("<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.create_window((0, 0), window=inner, anchor="nw")
        canvas.configure(yscrollcommand=scrollbar.set)
        canvas.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")

        # Mouse wheel scrolling (Windows/Mac send <MouseWheel>; X11 sends
        # <Button-4>/<Button-5>). Binding only on the bare canvas doesn't
        # work in practice — the canvas is almost entirely covered by the
        # embedded row content, so the pointer is essentially never
        # directly over the canvas itself. bind_all while the pointer is
        # anywhere over this window (toggled on Enter/Leave) catches wheel
        # events regardless of which child widget is actually under it.
        def _on_wheel(event):
            if not _wheel_belongs_to_page(event, canvas):
                return
            if getattr(event, "num", None) == 4 or getattr(event, "delta", 0) > 0:
                canvas.yview_scroll(-3, "units")
            elif getattr(event, "num", None) == 5 or getattr(event, "delta", 0) < 0:
                canvas.yview_scroll(3, "units")

        def _bind_wheel(_event=None):
            self.bind_all("<MouseWheel>", _on_wheel)
            self.bind_all("<Button-4>", _on_wheel)
            self.bind_all("<Button-5>", _on_wheel)

        def _unbind_wheel(_event=None):
            self.unbind_all("<MouseWheel>")
            self.unbind_all("<Button-4>")
            self.unbind_all("<Button-5>")

        self.bind("<Enter>", _bind_wheel)
        self.bind("<Leave>", _unbind_wheel, add="+")
        self.bind("<Destroy>", _unbind_wheel)
        self.bind("<Escape>", lambda e: self.destroy())

        for entry in matches:
            self._add_row(inner, entry)

        row_h = 58
        visible_rows = min(len(matches), self.MAX_ROWS_VISIBLE)
        _position_over_window(self, app, width=500, height=visible_rows * row_h + 48)

        # Bring the window to front and give it real keyboard/focus so it
        # doesn't open silently behind the main window, and so the mouse
        # wheel binding above (scoped to <Enter>) actually gets a chance
        # to engage as soon as the pointer is over it. grab_set() keeps it
        # focused/on top for as long as it's open, matching the other
        # popups (Settings, BG/Video preview, troubleshoot).
        self.transient(app)
        self.deiconify()
        self.lift()
        self.focus_force()
        self.grab_set()

    def toggle_display(self):
        """Switches every result row between original (unicode) and
        romanised artist/title, matching the main window's あ button."""
        self.use_romanised = not self.use_romanised
        for entry, label in self._row_labels:
            text = entry.get("display_romanised") if self.use_romanised else entry.get("display")
            label.configure(text=text or entry.get("display", ""))

    def _add_row(self, parent, entry):
        row = tk.Frame(parent, cursor="hand2", bg=self.ROW_BG)
        row.pack(fill="x", pady=(0, 1))

        thumb_label = tk.Label(row, bg="black")
        thumb_label.pack(side="left", padx=6, pady=6)
        # Always set a same-size placeholder image *before* attempting the
        # real thumbnail — a bare tk.Label's width/height are in character/
        # line units until an image is actually assigned, so without this
        # a failed or missing thumbnail left the label sized as "64
        # characters by 36 text lines", a huge black rectangle that could
        # cover the whole row's text.
        self._set_placeholder_thumbnail(thumb_label)
        self._load_thumbnail(thumb_label, entry.get("bg_path"))

        initial_text = entry.get("display_romanised") if self.use_romanised else entry.get("display")
        text = tk.Label(row, text=initial_text or entry.get("display", ""), anchor="w", justify="left",
                         bg=self.ROW_BG, fg=FRONT_TEXT, font=("Segoe UI", 12))
        text.pack(side="left", fill="x", expand=True, padx=6)
        self._row_labels.append((entry, text))

        def select(_event=None, folder=entry["folder"]):
            self.on_select(folder)
            self.destroy()

        for widget in (row, thumb_label, text):
            widget.bind("<Button-1>", select)
            widget.bind("<Enter>", lambda e, r=row, t=text: (r.configure(bg=self.ROW_HOVER_BG),
                                                              t.configure(bg=self.ROW_HOVER_BG)))
            widget.bind("<Leave>", lambda e, r=row, t=text: (r.configure(bg=self.ROW_BG),
                                                              t.configure(bg=self.ROW_BG)))

    def _set_placeholder_thumbnail(self, label):
        from PIL import Image, ImageTk
        blank = Image.new("RGB", (self.THUMB_W, self.THUMB_H), (0, 0, 0))
        tk_img = ImageTk.PhotoImage(blank)
        self._thumb_images.append(tk_img)
        label.configure(image=tk_img, width=self.THUMB_W, height=self.THUMB_H)

    def _load_thumbnail(self, label, bg_path):
        if not bg_path or not os.path.exists(bg_path):
            return  # keep the pixel-sized placeholder already set
        try:
            from PIL import Image, ImageTk
            img = Image.open(bg_path).convert("RGB")
            img.thumbnail((self.THUMB_W, self.THUMB_H))
            canvas_img = Image.new("RGB", (self.THUMB_W, self.THUMB_H), (0, 0, 0))
            paste_x = (self.THUMB_W - img.width) // 2
            paste_y = (self.THUMB_H - img.height) // 2
            canvas_img.paste(img, (paste_x, paste_y))
            tk_img = ImageTk.PhotoImage(canvas_img)
            self._thumb_images.append(tk_img)
            label.configure(image=tk_img, width=self.THUMB_W, height=self.THUMB_H)
        except Exception:
            pass  # keep the (already correctly-sized) placeholder on any read/decode error



class SongSearchDropdown(tk.Toplevel):
    """Search-as-you-type results panel anchored directly beneath the
    title-bar search field. Borderless (`overrideredirect`), `-topmost`,
    and deliberately **never** grabs focus or the keyboard — the search
    Entry keeps every key (Up/Down move the highlight, Enter picks, Esc
    closes) and this window is a pure mouse-driven display that repaints
    live as `main.py` feeds it fresh matches via `set_results()`.

    Replaces the old modal `SongSearchResultsWindow` for the common
    "type and pick" case. main.py owns the single instance and drives it:
    `set_results()` → `present()` to show/refresh, `move_active(±1)` /
    `activate()` for keyboard nav, `reposition()` on a window move/resize,
    `destroy()` to close.

    A small "あ" button in the header toggles romanised artist/title for
    every row — wired to `app.toggle_metadata_display()` so it stays in
    lockstep with the title bar's own あ button. Long entries wrap onto a
    second line (`wraplength` on the row label) rather than being clipped,
    so row height is variable and geometry is measured, not computed from
    a fixed per-row constant.

    Thumbnails are loaded lazily on an idle callback (and memoised in
    `_thumb_cache`, keyed by bg path, for the whole widget lifetime) so a
    keystroke that rebuilds 25 rows paints instantly and the image decode
    doesn't stutter typing."""

    THUMB_W, THUMB_H = 56, 32
    WIDTH = 460
    LABEL_WRAP = 372          # px before a row's title wraps to a 2nd line
    MAX_BODY_H = 320          # px; taller result lists scroll
    ROW_BG = FRONT_CARD_BG
    ROW_ACTIVE_BG = LIGHT_ACCENT_SOFT

    def __init__(self, app, anchor_widget, on_select):
        super().__init__(app)
        self.withdraw()
        self.overrideredirect(True)
        try:
            self.attributes("-topmost", True)
        except tk.TclError:
            pass
        # 1px hairline border: the toplevel's own bg shows through the
        # padx/pady=1 gap around the inner FRONT_BG frame.
        self.configure(bg=FRONT_BORDER)
        self.app = app
        self.anchor_widget = anchor_widget
        self.on_select = on_select
        self._thumb_images = []          # live PhotoImage refs (this rebuild)
        self._thumb_cache = {}           # bg_path -> PhotoImage, whole lifetime
        self._rows = []                  # list of row dicts
        self._entries = []
        self._romanised = bool(getattr(app, "use_romanised_display", False))
        self._visible = False
        self._thumb_job = None
        self.active_index = -1

        outer = tk.Frame(self, bg=FRONT_BG)
        outer.pack(fill="both", expand=True, padx=1, pady=1)

        # Header: result count on the left, あ romanisation toggle on the
        # right. Plain clickable tk.Label (not _make_ghost_button) — a
        # classic tk.Button grabs OS focus on click, which would pull it
        # off the search Entry; a Label never does.
        self._header = tk.Frame(outer, bg=FRONT_BG)
        self._header.pack(side="top", fill="x")
        self._count_label = tk.Label(self._header, text="", bg=FRONT_BG,
                                      fg=FRONT_TEXT_MUTED, font=("Segoe UI", 9))
        self._count_label.pack(side="left", padx=12, pady=(8, 6))
        self._roman_btn = tk.Label(self._header, text="あ", font=("Segoe UI", 11, "bold"),
                                    bg=LIGHT_ACCENT_SOFT, fg=LIGHT_ACCENT,
                                    cursor="hand2", padx=10, pady=2)
        self._roman_btn.pack(side="right", padx=8, pady=(6, 6))
        self._roman_btn.bind("<Button-1>", self._on_roman_click)
        self._roman_btn.bind(
            "<Enter>", lambda e: self._roman_btn.configure(bg=LIGHT_ACCENT, fg="#ffffff"))
        self._roman_btn.bind(
            "<Leave>", lambda e: self._roman_btn.configure(bg=LIGHT_ACCENT_SOFT, fg=LIGHT_ACCENT))
        tk.Frame(outer, bg=FRONT_BORDER, height=1).pack(side="top", fill="x")

        body = tk.Frame(outer, bg=FRONT_BG)
        body.pack(side="top", fill="both", expand=True)
        self._canvas = tk.Canvas(body, width=self.WIDTH, highlightthickness=0, bg=FRONT_BG)
        self._sb = AutoHideScrollbar(body, command=self._canvas.yview, target=self._canvas)
        self._inner = tk.Frame(self._canvas, bg=FRONT_BG)
        self._inner.bind(
            "<Configure>",
            lambda e: self._canvas.configure(scrollregion=self._canvas.bbox("all")))
        self._canvas.create_window((0, 0), window=self._inner, anchor="nw", width=self.WIDTH)
        self._sb.pack(side="right", fill="y")
        self._canvas.configure(yscrollcommand=self._sb.set)
        self._canvas.pack(side="left", fill="both", expand=True)
        self._msg_label = None

        def _on_wheel(event):
            if getattr(event, "num", None) == 4 or getattr(event, "delta", 0) > 0:
                self._canvas.yview_scroll(-2, "units")
            elif getattr(event, "num", None) == 5 or getattr(event, "delta", 0) < 0:
                self._canvas.yview_scroll(2, "units")
            return "break"
        self._wheel_handler = _on_wheel
        for seq in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            self._canvas.bind(seq, _on_wheel)
            self._inner.bind(seq, _on_wheel)

        self.bind("<Destroy>", self._on_destroy)

    # -- public API used by main.py -------------------------------------
    def set_results(self, entries, romanised=False):
        self._entries = list(entries)
        self._romanised = romanised
        self.active_index = -1
        if self._thumb_job is not None:
            try:
                self.app.after_cancel(self._thumb_job)
            except Exception:
                pass
            self._thumb_job = None
        for r in self._rows:
            r["frame"].destroy()
        self._rows = []
        self._thumb_images = []
        if self._msg_label is not None:
            self._msg_label.destroy()
            self._msg_label = None

        n = len(self._entries)
        self._count_label.configure(
            text=f"{n} result{'s' if n != 1 else ''}" if n else "No matches")

        if not self._entries:
            self._msg_label = tk.Label(self._inner, text="No songs matched.",
                                        bg=FRONT_BG, fg=FRONT_TEXT_MUTED,
                                        font=("Segoe UI", 11), anchor="w")
            self._msg_label.pack(fill="x", padx=14, pady=12)
            for seq in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
                self._msg_label.bind(seq, self._wheel_handler)
        else:
            for i, entry in enumerate(self._entries):
                self._build_row(i, entry)
            self._thumb_job = self.app.after(1, self._hydrate_thumbnails)

        self._canvas.yview_moveto(0.0)
        self._update_geometry()

    def present(self):
        self._update_geometry()
        if not self._visible:
            self._visible = True
            self.deiconify()
            try:
                self.lift()
            except tk.TclError:
                pass

    def reposition(self):
        if self._visible:
            self._update_geometry()

    def move_active(self, delta):
        if not self._rows:
            return
        n = len(self._rows)
        if self.active_index < 0:
            self.active_index = 0 if delta > 0 else n - 1
        else:
            self.active_index = max(0, min(n - 1, self.active_index + delta))
        self._paint()
        self._scroll_to(self.active_index)

    def activate(self):
        """The folder of the highlighted row (or the first row if nothing
        is highlighted yet); None if there are no results."""
        if not self._rows:
            return None
        idx = self.active_index if self.active_index >= 0 else 0
        return self._rows[idx]["entry"]["folder"]

    # -- internals -----------------------------------------------------
    def _on_destroy(self, event=None):
        if event is not None and event.widget is not self:
            return
        if self._thumb_job is not None:
            try:
                self.app.after_cancel(self._thumb_job)
            except Exception:
                pass
            self._thumb_job = None

    def _build_row(self, index, entry):
        row = tk.Frame(self._inner, bg=self.ROW_BG, cursor="hand2")
        row.pack(fill="x")

        thumb = tk.Label(row, bg="black")
        thumb.pack(side="left", padx=(8, 8), pady=7, anchor="n")
        self._set_placeholder_thumbnail(thumb)

        display = entry.get("display_romanised") if self._romanised else entry.get("display")
        lbl = tk.Label(row, text=display or entry.get("display", ""), anchor="w",
                        justify="left", wraplength=self.LABEL_WRAP,
                        bg=self.ROW_BG, fg=FRONT_TEXT, font=("Segoe UI", 11))
        lbl.pack(side="left", fill="x", expand=True, padx=(0, 10), pady=7)

        rec = {"frame": row, "label": lbl, "thumb": thumb, "entry": entry, "index": index}
        self._rows.append(rec)

        for w in (row, thumb, lbl):
            w.bind("<Button-1>", lambda e, i=index: self._pick(i))
            w.bind("<Enter>", lambda e, i=index: self._hover(i))
            for seq in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
                w.bind(seq, self._wheel_handler)

    _set_placeholder_thumbnail = SongSearchResultsWindow._set_placeholder_thumbnail

    def _make_thumb(self, bg_path):
        if not bg_path or not os.path.exists(bg_path):
            return None
        try:
            from PIL import Image, ImageTk
            img = Image.open(bg_path).convert("RGB")
            img.thumbnail((self.THUMB_W, self.THUMB_H))
            canvas_img = Image.new("RGB", (self.THUMB_W, self.THUMB_H), (0, 0, 0))
            canvas_img.paste(img, ((self.THUMB_W - img.width) // 2,
                                    (self.THUMB_H - img.height) // 2))
            return ImageTk.PhotoImage(canvas_img)
        except Exception:
            return None

    def _hydrate_thumbnails(self):
        self._thumb_job = None
        for r in self._rows:
            if not r["thumb"].winfo_exists():
                continue
            bg = r["entry"].get("bg_path")
            if not bg:
                continue
            img = self._thumb_cache.get(bg)
            if img is None:
                img = self._make_thumb(bg)
                if img is None:
                    continue
                self._thumb_cache[bg] = img
            r["thumb"].configure(image=img, width=self.THUMB_W, height=self.THUMB_H)

    def _on_roman_click(self, _event=None):
        self._toggle_romanised()
        return "break"   # keep the search Entry's focus / the dropdown open

    def _toggle_romanised(self):
        # Drive the app-wide toggle so this and the title bar's あ button
        # never disagree, then repaint every row's title.
        try:
            self.app.toggle_metadata_display()
        except Exception:
            pass
        self._romanised = bool(getattr(self.app, "use_romanised_display", False))
        for r in self._rows:
            entry = r["entry"]
            txt = entry.get("display_romanised") if self._romanised else entry.get("display")
            r["label"].configure(text=txt or entry.get("display", ""))
        self._update_geometry()

    def _hover(self, index):
        self.active_index = index
        self._paint()

    def _paint(self):
        for r in self._rows:
            bg = self.ROW_ACTIVE_BG if r["index"] == self.active_index else self.ROW_BG
            r["frame"].configure(bg=bg)
            r["label"].configure(bg=bg)

    def _pick(self, index):
        if not (0 <= index < len(self._rows)):
            return
        folder = self._rows[index]["entry"]["folder"]
        # Defer past this child-widget event so on_select can tear the
        # whole dropdown down without "application has been destroyed".
        self.app.after_idle(lambda: self.on_select(folder))

    def _scroll_to(self, index):
        """Scroll the just-highlighted row fully into view. Row heights are
        variable (text wraps), so this reads real widget geometry rather
        than multiplying by a fixed row height."""
        if not (0 <= index < len(self._rows)):
            return
        self._canvas.update_idletasks()
        fr = self._rows[index]["frame"]
        row_top = fr.winfo_y()
        row_bot = row_top + fr.winfo_height()
        total = max(1, self._inner.winfo_height())
        view_h = self._canvas.winfo_height()
        top_px = self._canvas.yview()[0] * total
        if row_top < top_px:
            self._canvas.yview_moveto(row_top / total)
        elif row_bot > top_px + view_h:
            self._canvas.yview_moveto((row_bot - view_h) / total)

    def _chrome_height(self):
        try:
            self._header.update_idletasks()
            return self._header.winfo_reqheight() + 1   # + 1px divider
        except tk.TclError:
            return 33

    def _update_geometry(self):
        aw = self.anchor_widget
        if not aw.winfo_exists():
            return
        try:
            aw.update_idletasks()
            self._inner.update_idletasks()
        except tk.TclError:
            return
        has_content = bool(self._rows) or self._msg_label is not None
        content_h = self._inner.winfo_reqheight() if has_content else 40
        body_h = min(content_h, self.MAX_BODY_H)
        self._canvas.configure(height=body_h)
        need_sb = content_h > body_h + 1
        w = self.WIDTH + self._sb.winfo_reqwidth() + 2
        x = aw.winfo_rootx()
        y = aw.winfo_rooty() + aw.winfo_height() + 2
        self.geometry(f"{w}x{self._chrome_height() + body_h + 2}+{x}+{y}")
