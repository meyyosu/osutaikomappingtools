"""Copy tools UI components."""

import tkinter as tk
from tkinter import ttk
import osu_parser
import tools_logic as logic
from .base import (
    BaseToolFrame,
    DiffCheckList,
)
from .dialogs import (
    _confirm_partial_diff_apply,
    _show_alert,
)
from .inputs import (
    add_header,
)
from .theme import (
    FRONT_BG,
    FRONT_TEXT,
    LIGHT_ACCENT,
)
from .widgets import (
    InfoIcon,
    LightDropdown,
    RoundedCard,
    _make_accent_button,
    _style_light_body,
)


# =============================================================================
class CopySection(ttk.Frame):
    """Reusable 'big header (i) / Copy X from: [dropdown] / Apply to:
    [checklist] / Apply' block — same layout used for both volume and kiai
    copying, each as its own section.

    `light=True` (opt-in, default off so every other caller is unaffected)
    renders the section as a RoundedCard instead of a native
    ttk.Frame(relief="groove") box — same rationale as DiffCheckList's own
    light mode (see its docstring)."""

    def __init__(self, master, owner, title, source_label_text, copy_func, noun,
                 info_text=None, light=False):
        self.light = light
        if light:
            ttk.Frame.__init__(self, master)
            self._card = RoundedCard(self, flat=True)
            self._card.pack(fill="x")
            body = self._card.body
        else:
            super().__init__(master, relief="groove", borderwidth=1)
            body = self
        self.owner = owner  # hosting BaseToolFrame (for require_map/notify_done/app)
        self.copy_func = copy_func
        self.noun = noun

        if light:
            header_row = tk.Frame(body, bg=FRONT_BG)
            header_row.pack(fill="x", pady=(0, 6))
            tk.Label(header_row, text=title, bg=FRONT_BG, fg=LIGHT_ACCENT,
                     font=("Segoe UI", 13, "bold")).pack(side="left")
            if info_text:
                info_icon = InfoIcon(header_row, info_text)
                info_icon.configure(bg=FRONT_BG)
                info_icon.pack(side="left", padx=(6, 0))

            row = tk.Frame(body, bg=FRONT_BG)
            row.pack(fill="x", pady=(0, 8))
            tk.Label(row, text=source_label_text, bg=FRONT_BG, fg=FRONT_TEXT,
                     font=("Segoe UI", 11)).pack(side="left")
            self.source_var = tk.StringVar()
            self.source_combo = LightDropdown(row, self.source_var, width=25, page_bg=FRONT_BG)
            self.source_combo.pack(side="left", padx=(10, 0))
            self.diff_map = {}

            self.diff_list = DiffCheckList(body, owner.app, light=True)
            self.diff_list.pack(fill="both", expand=True, pady=(0, 8))

            btn_row = tk.Frame(body, bg=FRONT_BG)
            btn_row.pack(fill="x")
            _make_accent_button(btn_row, "Apply", self.apply).pack(side="right")
        else:
            add_header(self, title, info_text)

            row = ttk.Frame(self)
            row.pack(fill="x", padx=10, pady=(0, 10))
            ttk.Label(row, text=source_label_text).pack(side="left")
            self.source_var = tk.StringVar()
            self.source_combo = ttk.Combobox(row, textvariable=self.source_var, state="readonly", width=25)
            self.source_combo.pack(side="left", padx=5)
            self.diff_map = {}

            self.diff_list = DiffCheckList(self, owner.app)
            self.diff_list.pack(fill="both", expand=True, padx=10, pady=5)

            ttk.Button(self, text="Apply", command=self.apply).pack(anchor="e", padx=10, pady=10)

    def refresh(self):
        folder, diffs = self.owner.app.get_diff_files()
        self.diff_map = osu_parser.get_diff_display_map(folder, diffs) if folder else {}
        labels = sorted(self.diff_map.keys(), key=osu_parser.taiko_diff_sort_key)
        if self.light:
            self.source_combo.set_values(labels)
        else:
            self.source_combo["values"] = labels
        if labels and self.source_var.get() not in labels:
            self.source_var.set(labels[0])
        self.diff_list.refresh()
        if self.light:
            # The outer card's own body just resized (the diff list is no
            # longer its own separate card — see the nested=True note
            # above — so there's nothing further to redraw() for it here).
            self._card.redraw()

    def apply(self):
        if not self.owner.require_map():
            return
        folder, _ = self.owner.app.get_diff_files()
        source_label = self.source_var.get()
        source = self.diff_map.get(source_label)
        targets = self.diff_list.selected()
        if not source:
            _show_alert(self, "No source", f"Choose a difficulty to copy {self.noun.lower()} from.")
            return
        if not targets:
            _show_alert(self, "Nothing selected", "Tick at least one difficulty.")
            return
        if not _confirm_partial_diff_apply(self, self.diff_list, self.noun.lower()):
            return
        self.copy_func(folder, source, targets)
        self.owner.notify_done(f"{self.noun} copied from {source_label} to {len(targets)} difficulty file(s).")



# =============================================================================
class KiaiEditorFrame(BaseToolFrame):
    def __init__(self, master, app):
        super().__init__(master, app)
        _style_light_body(self)

        tk.Label(self.body, text="Kiai Editor", bg=FRONT_BG, fg=FRONT_TEXT,
                 font=("Segoe UI", 20, "bold")).pack(anchor="w", padx=24, pady=(20, 4))
        self.kiai_section = CopySection(
            self.body, self, "Copy Kiai", "Copy kiai from:", logic.copy_kiai, "Kiai",
            info_text="Copy the kiai portions of a difficulty and apply them "
                       "to any difficulties in the set.",
            light=True)
        self.kiai_section.pack(fill="x", padx=24, pady=(10, 16))

    def on_shown(self):
        self.refresh()

    def on_map_changed(self):
        self.refresh()

    def refresh(self):
        self.kiai_section.refresh()
