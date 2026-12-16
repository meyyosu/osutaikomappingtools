"""Timing controls UI components."""

import os
import tkinter as tk
import osu_parser
from .theme import (
    FRONT_BG,
    FRONT_TEXT,
)
from .widgets import (
    LightSpinner,
    _make_light_entry,
)


class TimingOffsetControls(tk.Frame):
    """Uniform offset fields, independent of advanced redline edits."""
    def __init__(self, master, app, on_change=None):
        super().__init__(master, bg=FRONT_BG)
        self.app = app
        self.on_change = on_change
        form = tk.Frame(self, bg=FRONT_BG)
        form.pack(fill="x", pady=(0, 12))
        tk.Label(form, text="Current offset:", bg=FRONT_BG, fg=FRONT_TEXT,
                 font=("Segoe UI", 11)).grid(row=0, column=0, sticky="w", pady=6)
        self.current_entry = _make_light_entry(form, width=15, state="readonly", bg=FRONT_BG)
        self.current_entry.grid(row=0, column=1, sticky="w", pady=6, padx=(10, 0), ipady=4, ipadx=6)

        tk.Label(form, text="New offset:", bg=FRONT_BG, fg=FRONT_TEXT,
                 font=("Segoe UI", 11)).grid(row=1, column=0, sticky="w", pady=6)
        self.new_var = tk.StringVar()
        self.new_entry = LightSpinner(form, self.new_var, from_=-10_000_000, to=10_000_000,
                                       increment=1, width=13, bg=FRONT_BG)
        self.new_entry.grid(row=1, column=1, sticky="w", pady=6, padx=(10, 0))
        self.new_var.trace_add("write", self._on_new_changed)

        tk.Label(form, text="Change:", bg=FRONT_BG, fg=FRONT_TEXT,
                 font=("Segoe UI", 11)).grid(row=2, column=0, sticky="w", pady=6)
        self.change_var = tk.StringVar(value="0")
        self.change_entry = LightSpinner(form, self.change_var, from_=-10_000_000, to=10_000_000,
                                          increment=1, width=13, bg=FRONT_BG)
        self.change_entry.grid(row=2, column=1, sticky="w", pady=6, padx=(10, 0))
        self.change_var.trace_add("write", self._on_change_changed)

        self._updating = False
        self.base_offset = 0

    def refresh(self):
        folder, diffs = self.app.get_diff_files()
        if diffs:
            bm = osu_parser.Beatmap(os.path.join(folder, diffs[0]))
            tp = sorted(bm.timing_points, key=lambda t: t.time)
            self.base_offset = int(tp[0].time) if tp else 0
        else:
            self.base_offset = 0
        self.current_entry.configure(state="normal")
        self.current_entry.delete(0, "end")
        self.current_entry.insert(0, str(self.base_offset))
        self.current_entry.configure(state="readonly")
        self._updating = True
        self.new_var.set(str(self.base_offset))
        self.change_var.set("0")
        self._updating = False

    def _on_new_changed(self, *args):
        if self._updating:
            return
        try:
            new_val = int(float(self.new_var.get()))
        except ValueError:
            return
        self._updating = True
        self.change_var.set(str(new_val - self.base_offset))
        self._updating = False
        if self.on_change:
            self.on_change()

    def _on_change_changed(self, *args):
        if self._updating:
            return
        try:
            change = int(float(self.change_var.get()))
        except ValueError:
            return
        self._updating = True
        self.new_var.set(str(self.base_offset + change))
        self._updating = False
        if self.on_change:
            self.on_change()
