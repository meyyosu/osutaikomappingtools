"""Base UI components."""

import os
import tkinter as tk
from tkinter import ttk
import osu_parser
from scrollbars import AutoHideScrollbar
from .dialogs import (
    _show_alert,
)
from .notifications import (
    show_toast,
)
from .scrolling import (
    _wheel_belongs_to_page,
)
from .theme import (
    FRONT_BG,
    FRONT_TEXT,
)
from .widgets import (
    LightCheckbox,
    LightRadiobutton,
)


# =============================================================================
class _DiffSelectionGroup(tk.Frame):
    """A background-matched fieldset with a single-pixel border and legend.

    Frame geometry follows the rows directly, avoiding stale card space
    after a selector is refreshed.
    """

    def __init__(self, master, label, surface):
        try:
            bg = surface.cget("background")
        except tk.TclError:
            style = surface.cget("style") or "TFrame"
            bg = ttk.Style(surface).lookup(style, "background") or FRONT_BG
        super().__init__(master, bg=bg)
        self._border = tk.Canvas(self, bg=bg, highlightthickness=0, bd=0)
        self._border.place(x=0, y=0, relwidth=1, relheight=1)
        self.body = tk.Frame(self, bg=bg)
        self.body.pack(fill="both", expand=True, padx=10, pady=(30, 12))
        self._legend = tk.Label(
            self, text=label.rstrip(":").strip(), bg=bg, fg=FRONT_TEXT,
            font=("Segoe UI", 11, "bold"), padx=5, pady=0, bd=0)
        self._legend.place(x=8, y=0)
        self._border.bind("<Configure>", self._draw_border)

    def _draw_border(self, event):
        self._border.delete("border")
        top = self._legend.winfo_reqheight() // 2
        self._border.create_rectangle(
            0, top, event.width - 1, event.height - 1,
            outline="#d8d8e0", width=1, tags="border")



class DiffCheckList(ttk.LabelFrame):
    """Priority-sorted difficulty checkboxes, selected by default.

    Light mode uses a thin fieldset matching its surrounding background.
    ``label_inside`` and ``nested`` remain accepted for older callers.
    """

    def __init__(self, master, app, label="Apply to:", light=False, label_inside=True, nested=False):
        self.light = light
        if light:
            ttk.Frame.__init__(self, master)
            self._group = _DiffSelectionGroup(self, label, surface=master)
            self._group.pack(fill="both", expand=True)
            self.inner = self._group.body
        else:
            super().__init__(master, text=label)
            self.inner = ttk.Frame(self)
            self.inner.pack(fill="both", expand=True)
        self.app = app
        self.vars = {}          # display label -> BooleanVar
        self.label_to_file = {}  # display label -> filename

    MAX_ROWS_PER_COLUMN = 3

    def refresh(self, preselect_files=None):
        """Rebuild the list, optionally ticking only the given filenames.

        ``None`` preserves the long-standing default of ticking every diff;
        an iterable (including an empty one) is treated as an explicit
        selection.
        """
        for w in self.inner.winfo_children():
            w.destroy()
        if self.light:
            self.inner.configure(width=1, height=1)
        self.vars.clear()
        folder, diffs = self.app.get_diff_files()
        self.label_to_file = osu_parser.get_diff_display_map(folder, diffs) if folder else {}
        selected = None if preselect_files is None else {
            os.path.normcase(name) for name in preselect_files
        }
        ordered_labels = sorted(self.label_to_file.keys(), key=osu_parser.taiko_diff_sort_key)
        for i, label in enumerate(ordered_labels):
            filename = self.label_to_file[label]
            v = tk.BooleanVar(value=(selected is None or os.path.normcase(filename) in selected))
            if self.light:
                cb = LightCheckbox(self.inner, label, v, bg=self.inner.cget("bg"),
                                   font=("Segoe UI", 11))
            else:
                cb = ttk.Checkbutton(self.inner, text=label, variable=v)
            row = i % self.MAX_ROWS_PER_COLUMN
            col = i // self.MAX_ROWS_PER_COLUMN
            cb.grid(row=row, column=col, sticky="w", padx=(0, 16), pady=1)
            self.vars[label] = v

    def selected(self):
        return [self.label_to_file[label] for label, v in self.vars.items() if v.get()]



class DiffRadioList(ttk.LabelFrame):
    """Single-select counterpart of DiffCheckList, with live-diff preselection."""

    def __init__(self, master, app, label="Apply to:", light=False, label_inside=True):
        self.light = light
        if light:
            ttk.Frame.__init__(self, master)
            self._group = _DiffSelectionGroup(self, label, surface=master)
            self._group.pack(fill="both", expand=True)
            self.inner = self._group.body
        else:
            super().__init__(master, text=label)
            self.inner = ttk.Frame(self)
            self.inner.pack(fill="both", expand=True)
        self.app = app
        self.label_to_file = {}
        self.var = tk.StringVar()

    MAX_ROWS_PER_COLUMN = 3

    def refresh(self, preselect_file: str = None):
        for w in self.inner.winfo_children():
            w.destroy()
        if self.light:
            self.inner.configure(width=1, height=1)
        folder, diffs = self.app.get_diff_files()
        self.label_to_file = osu_parser.get_diff_display_map(folder, diffs) if folder else {}
        ordered_labels = sorted(self.label_to_file.keys(), key=osu_parser.taiko_diff_sort_key)
        for i, label in enumerate(ordered_labels):
            if self.light:
                rb = LightRadiobutton(self.inner, label, self.var, label,
                                      bg=self.inner.cget("bg"))
            else:
                rb = ttk.Radiobutton(self.inner, text=label, value=label, variable=self.var)
            row = i % self.MAX_ROWS_PER_COLUMN
            col = i // self.MAX_ROWS_PER_COLUMN
            rb.grid(row=row, column=col, sticky="w", padx=(0, 16), pady=1)

        preselect_label = None
        if preselect_file:
            for label, fname in self.label_to_file.items():
                if fname == preselect_file:
                    preselect_label = label
                    break
        if preselect_label is None and ordered_labels:
            preselect_label = ordered_labels[0]
        self.var.set(preselect_label or "")

    def selected(self):
        return self.label_to_file.get(self.var.get())



class BaseToolFrame(ttk.Frame):
    """Common scaffolding: `self.body` (where subclasses parent their
    widgets) plus hooks that refresh diff lists when shown. `body` sits in
    a vertically-scrolling canvas — a tool with enough options (or a large
    enough font size, see Settings #3) that its content no longer fits the
    window stays fully reachable via scrollbar/mouse wheel instead of
    clipping whatever falls below the bottom edge. The scrollbar only
    appears once content actually overflows (see _update_scroll_state), so
    a tool that already fits looks exactly as it did before."""

    def __init__(self, master, app):
        super().__init__(master)
        self.app = app

        bg = ttk.Style().lookup("TFrame", "background") or None
        canvas = tk.Canvas(self, highlightthickness=0, bg=bg)
        scrollbar = AutoHideScrollbar(self, command=canvas.yview, target=canvas)
        scrollbar.pack(side="right", fill="y")
        canvas.configure(yscrollcommand=scrollbar.set)
        canvas.pack(side="left", fill="both", expand=True)
        self._scroll_canvas = canvas
        self._scrollbar = scrollbar

        self.body = ttk.Frame(canvas)
        self._body_window = canvas.create_window((0, 0), window=self.body, anchor="nw")

        self.body.bind("<Configure>", lambda _e: self._update_scroll_state())
        canvas.bind("<Configure>", self._on_scroll_canvas_configure)

        def _on_wheel(event):
            # Only the tool actually on top should react — every
            # BaseToolFrame instance stays alive while hidden, so this
            # guards against a hidden tool's own binding stealing the
            # scroll.
            if self.app.frames.get(getattr(self.app, "_current_frame_name", None)) is not self:
                return
            if not _wheel_belongs_to_page(event, canvas):
                return
            # Nothing to scroll if this tool's content already fits —
            # recomputed fresh rather than trusting the last Configure-
            # triggered state, since a width change (from resizing the
            # window) can reflow wrapped labels and change body's actual
            # height before its own <Configure> has a chance to catch up.
            # Without this, a tool that fits could still creep a few
            # pixels on every wheel tick even with the scrollbar hidden.
            self._update_scroll_state()
            if not self._scrollbar.can_scroll:
                return
            if getattr(event, "num", None) == 4 or getattr(event, "delta", 0) > 0:
                canvas.yview_scroll(-3, "units")
            elif getattr(event, "num", None) == 5 or getattr(event, "delta", 0) < 0:
                canvas.yview_scroll(3, "units")

        def _bind_wheel(_event=None):
            canvas.bind_all("<MouseWheel>", _on_wheel)
            canvas.bind_all("<Button-4>", _on_wheel)
            canvas.bind_all("<Button-5>", _on_wheel)

        def _unbind_wheel(_event=None):
            canvas.unbind_all("<MouseWheel>")
            canvas.unbind_all("<Button-4>")
            canvas.unbind_all("<Button-5>")

        self.bind("<Enter>", _bind_wheel)
        self.bind("<Leave>", _unbind_wheel)

    def _on_scroll_canvas_configure(self, event):
        # Stretch body to the canvas's own width so content only ever
        # needs to scroll vertically, never horizontally.
        self._scroll_canvas.itemconfig(self._body_window, width=event.width)
        self._update_scroll_state()

    def _update_scroll_state(self):
        canvas = self._scroll_canvas
        canvas_h = canvas.winfo_height()
        # body is stretched to at least the canvas's own visible height
        # (not just its own natural content height) so a tool with sparse
        # content and its own side="bottom"-anchored widgets (e.g.
        # FrontPage's footer) still sits at the true bottom of the visible
        # area — matching how it looked before body lived inside a
        # scrolling canvas. Content genuinely taller than the canvas is
        # unaffected, since max() just leaves it at its own larger height.
        target_h = max(self.body.winfo_reqheight(), canvas_h)
        canvas.itemconfig(self._body_window, height=target_h)
        bbox = canvas.bbox("all")
        canvas.configure(scrollregion=bbox if bbox else (0, 0, 0, 0))
        content_h = bbox[3] if bbox else 0
        if content_h <= canvas_h:
            canvas.yview_moveto(0)
        self._scrollbar.set(*canvas.yview())

    def on_shown(self):
        pass

    def on_map_changed(self):
        pass

    def require_map(self) -> bool:
        folder, diffs = self.app.get_diff_files()
        if not folder:
            _show_alert(self, "No map selected", "Please select a map first!")
            return False
        if not diffs:
            _show_alert(self, "No difficulties found", f"No .osu files found in:\n{folder}")
            return False
        return True

    def notify_done(self, message: str):
        """Shows the standard completion banner. Every save already
        renames the file away and back (see osu_parser.touch_reload) so
        osu!'s file watcher picks it up as a change — a simple F5 at song
        select is enough to see it, no extra reminder needed here."""
        show_toast(self, message)
