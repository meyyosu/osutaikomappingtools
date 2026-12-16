"""Filename UI components."""

import tkinter as tk
import tools_logic as logic
from .base import (
    BaseToolFrame,
    DiffCheckList,
)
from .theme import (
    FRONT_BG,
    FRONT_BORDER,
    FRONT_TEXT,
    FRONT_TEXT_MUTED,
)
from .widgets import (
    InfoIcon,
    RoundedCard,
    _make_accent_button,
    _make_ghost_button,
    _style_light_body,
)


# =============================================================================
class FileNameCheckerFrame(BaseToolFrame):
    def __init__(self, master, app):
        super().__init__(master, app)
        _style_light_body(self)

        header_row = tk.Frame(self.body, bg=FRONT_BG)
        header_row.pack(fill="x", padx=24, pady=(20, 4))
        tk.Label(header_row, text="Filename Checker", bg=FRONT_BG, fg=FRONT_TEXT,
                 font=("Segoe UI", 20, "bold")).pack(side="left")
        header_info = InfoIcon(header_row,
                                "Check and rename the mismatched capitalisation in file "
                                "name compared to the map's metadata.")
        header_info.configure(bg=FRONT_BG)
        header_info.pack(side="left", padx=(6, 0))

        tk.Label(self.body, text="Only use this tool if your file names' capitalisation is "
                                  "mismatched from the map's metadata.",
                 bg=FRONT_BG, fg=FRONT_TEXT_MUTED, font=("Segoe UI", 11),
                 justify="left").pack(anchor="w", padx=24, pady=(4, 16))

        self.card = RoundedCard(self.body, flat=True)
        self.card.pack(fill="x", padx=24, pady=(0, 20))
        body = self.card.body

        self.diff_list = DiffCheckList(body, app, light=True)
        self.diff_list.pack(fill="both", expand=True, pady=(0, 16))

        # "word" wrap can't break a single unbroken "word" — and a file
        # name here often has no spaces (underscores instead), so a long
        # one would just run past the widget's right edge instead of
        # wrapping. "char" guarantees a wrap point regardless.
        result_frame = tk.Frame(body, bg=FRONT_BG, highlightthickness=1,
                                 highlightbackground=FRONT_BORDER, highlightcolor=FRONT_BORDER)
        result_frame.pack(fill="both", expand=False, pady=(0, 16))
        self.result_text = tk.Text(result_frame, height=10, wrap="char", font=("Segoe UI", 11),
                                    relief="flat", bd=0, bg=FRONT_BG, fg=FRONT_TEXT,
                                    insertbackground=FRONT_TEXT, padx=10, pady=8)
        self.result_text.pack(fill="both", expand=True)

        btns = tk.Frame(body, bg=FRONT_BG)
        btns.pack(fill="x")
        _make_accent_button(btns, "Rename", self.apply).pack(side="right")
        _make_ghost_button(btns, "Check", self.check).pack(side="right", padx=(0, 8))

    def on_shown(self):
        self.diff_list.refresh()
        self.card.redraw()
        self.result_text.delete("1.0", "end")

    def on_map_changed(self):
        self.diff_list.refresh()
        self.card.redraw()

    def check(self):
        if not self.require_map():
            return
        folder, _ = self.app.get_diff_files()
        targets = self.diff_list.selected()
        results = logic.check_filenames(folder, targets)
        self.result_text.delete("1.0", "end")
        for r in results:
            if r["ok"]:
                self.result_text.insert("end", f"OK: {r['file']}\n")
            else:
                self.result_text.insert("end", f"MISMATCH: {r['file']}\n")
                for issue in r["issues"]:
                    self.result_text.insert("end", f"    - {issue}\n")
                self.result_text.insert("end", f"    expected: {r['expected']}\n")

    def apply(self):
        if not self.require_map():
            return
        folder, _ = self.app.get_diff_files()
        targets = self.diff_list.selected()
        renamed = logic.apply_filename_fixes(folder, targets)
        self.notify_done(f"Renamed {renamed} file(s) to match metadata capitalisation.")
        self.diff_list.refresh()
        self.card.redraw()
        self.result_text.delete("1.0", "end")
