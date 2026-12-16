"""Map cleaner UI components."""

import os
import tkinter as tk
import osu_parser
import tools_logic as logic
from .base import (
    BaseToolFrame,
)
from .coordinates import (
    CoordinateEditorWindow,
)
from .dialogs import (
    _show_alert,
)
from .inputs import (
    _paste_time_field,
    _validate_partial_time,
)
from .theme import (
    DIVISORS,
    FRONT_BG,
    FRONT_TEXT,
    FRONT_TEXT_MUTED,
)
from .widgets import (
    InfoIcon,
    LightCheckbox,
    LightDropdown,
    LightRadiobutton,
    LightSpinner,
    RoundedCard,
    _make_accent_button,
    _make_ghost_button,
    _make_light_entry,
    _style_light_body,
)


# =============================================================================
class MapCleanerFrame(BaseToolFrame):
    def __init__(self, master, app):
        super().__init__(master, app)
        _style_light_body(self)

        header_row = tk.Frame(self.body, bg=FRONT_BG)
        header_row.pack(fill="x", padx=24, pady=(20, 4))
        tk.Label(header_row, text="Map Cleaner", bg=FRONT_BG, fg=FRONT_TEXT,
                 font=("Segoe UI", 20, "bold")).pack(side="left")
        header_info = InfoIcon(header_row,
                                "Make the map looks prettier and snappier in the editor "
                                "without fundamentally changing how the map is played.")
        header_info.configure(bg=FRONT_BG)
        header_info.pack(side="left", padx=(6, 0))

        diff_row = tk.Frame(self.body, bg=FRONT_BG)
        diff_row.pack(fill="x", padx=24, pady=(4, 16))
        tk.Label(diff_row, text="Selected diff:", bg=FRONT_BG, fg=FRONT_TEXT,
                 font=("Segoe UI", 11)).pack(side="left")
        self.diff_var = tk.StringVar()
        self.diff_combo = LightDropdown(diff_row, self.diff_var, width=25, page_bg=FRONT_BG)
        self.diff_combo.pack(side="left", padx=(10, 0))
        self.diff_map = {}

        self.resnap_notes_var = tk.BooleanVar(value=False)
        self.snap_divisor_var = tk.StringVar(value="1/4")
        self.resnap_section_only_var = tk.BooleanVar(value=False)
        self.resnap_from_var = tk.StringVar()
        self.resnap_to_var = tk.StringVar()
        self.remove_unused_green_var = tk.BooleanVar(value=False)
        self.resnap_important_green_var = tk.BooleanVar(value=False)
        self.kat_var = tk.BooleanVar(value=False)
        self.sampleset_var = tk.BooleanVar(value=False)
        self.conflicts_var = tk.BooleanVar(value=False)
        self.center_notes_var = tk.BooleanVar(value=False)

        self.set_base_sv_var = tk.BooleanVar(value=False)
        self.base_sv_other_var = tk.BooleanVar(value=False)
        self.base_sv_val_var = tk.StringVar(value="1.4")
        self.push_green_var = tk.BooleanVar(value=False)
        self.push_green_ms_var = tk.StringVar(value="5")

        vcmd_int = (self.register(self._validate_int), "%P")
        vcmd_float = (self.register(self._validate_float), "%P")
        vcmd_time = (self.register(_validate_partial_time), "%P")

        card = RoundedCard(self.body, flat=True)
        card.pack(fill="x", padx=24, pady=(0, 16))
        opts = card.body

        def info(parent, text, **kw):
            icon = InfoIcon(parent, text, **kw)
            icon.configure(bg=FRONT_BG)
            return icon

        def row(indent=0, pady=6):
            r = tk.Frame(opts, bg=FRONT_BG)
            r.pack(fill="x", anchor="w", padx=(indent, 0), pady=pady)
            return r

        def label(parent, text, **kw):
            defaults = dict(bg=FRONT_BG, fg=FRONT_TEXT, font=("Segoe UI", 11))
            defaults.update(kw)
            return tk.Label(parent, text=text, **defaults)

        r1 = row()
        LightCheckbox(r1, "Resnap all notes", self.resnap_notes_var,
                      command=self._sync_resnap_notes_state, bg=FRONT_BG).pack(side="left")
        self.divisor_combo = LightDropdown(r1, self.snap_divisor_var, values=DIVISORS,
                                            width=8, page_bg=FRONT_BG)
        self.divisor_combo.pack(side="left", padx=8)
        info(r1, "- 1/12 = 1/4 + 1/6\n- 1/24 = 1/8 + 1/12\n- 1/36 = 1/4 + 1/6 + 1/9\n"
                 "- 1/48 = 1/12 + 1/16").pack(side="left")

        # Resnap Child Option: Apply to this section only
        r1_section = row(indent=24)
        self.resnap_section_only_cb = LightCheckbox(
            r1_section, "Apply to this section only", self.resnap_section_only_var,
            command=self._sync_resnap_section_state, bg=FRONT_BG)
        self.resnap_section_only_cb.pack(side="left")
        self.resnap_section_only_cb.set_enabled(False)

        r1_section_fields = row(indent=24)
        self.resnap_from_label = label(r1_section_fields, "From", fg=FRONT_TEXT_MUTED)
        self.resnap_from_label.pack(side="left")
        self.resnap_from_entry = _make_light_entry(
            r1_section_fields, textvariable=self.resnap_from_var, width=15,
            validate="key", validatecommand=vcmd_time, state="disabled", bg=FRONT_BG)
        self.resnap_from_entry.pack(side="left", padx=5, ipady=4)
        self.resnap_from_entry.bind("<<Paste>>", lambda e: _paste_time_field(self, self.resnap_from_var))
        self.resnap_to_label = label(r1_section_fields, "to", fg=FRONT_TEXT_MUTED)
        self.resnap_to_label.pack(side="left")
        self.resnap_to_entry = _make_light_entry(
            r1_section_fields, textvariable=self.resnap_to_var, width=15,
            validate="key", validatecommand=vcmd_time, state="disabled", bg=FRONT_BG)
        self.resnap_to_entry.pack(side="left", padx=5, ipady=4)
        self.resnap_to_entry.bind("<<Paste>>", lambda e: _paste_time_field(self, self.resnap_to_var))

        r2 = row()
        LightCheckbox(r2, "Remove unused green lines", self.remove_unused_green_var, bg=FRONT_BG).pack(side="left")
        info(r2, "Remove all redundant lines that have no meaningful "
                 "effect on the map.").pack(side="left", padx=(6, 0))

        r3 = row()
        LightCheckbox(r3, "Snap Kiai Toggles", self.resnap_important_green_var, bg=FRONT_BG).pack(side="left")
        info(r3, "Resolve the occasional kiai unsnaps.").pack(side="left", padx=(6, 0))

        r4 = row()
        LightCheckbox(r4, "Turn all Kat's whistle to clap", self.kat_var, bg=FRONT_BG).pack(side="left")
        info(r4, "Remove all whistle hitsounds and replace them with claps.").pack(side="left", padx=(6, 0))

        r5 = row()
        LightCheckbox(r5, "Set all green/red lines to Normal Sampleset", self.sampleset_var, bg=FRONT_BG).pack(side="left")
        info(r5, "Make sure the entire map is in Normal Sampleset so it "
                 "won't play funny hitsounds for some skins. Be careful "
                 "when using custom hitsounds.").pack(side="left", padx=(6, 0))

        r6 = row()
        LightCheckbox(r6, "Resolve red/green line conflicts", self.conflicts_var, bg=FRONT_BG).pack(side="left")
        info(r6, "Resolve the mismatched kiai and volume setting between "
                 "green line and red line on the same timestamp. Green "
                 "line takes priority over red line.").pack(side="left", padx=(6, 0))

        # Base SV Option
        r_base_sv = row()
        self.set_base_sv_cb = LightCheckbox(r_base_sv, "Set base SV setting to 1.4", self.set_base_sv_var,
                                             command=self._sync_base_sv_state, bg=FRONT_BG)
        self.set_base_sv_cb.pack(side="left")
        info(r_base_sv, "Use this tool if your map's base SV got rounding error.").pack(side="left", padx=(6, 10))

        # Base SV Child Option: Other
        r_base_sv_other = row(indent=24)
        self.base_sv_other_cb = LightCheckbox(r_base_sv_other, "Other", self.base_sv_other_var,
                                               command=self._sync_base_sv_state, bg=FRONT_BG)
        self.base_sv_other_cb.pack(side="left", padx=(0, 5))
        self.base_sv_other_cb.set_enabled(False)

        self.base_sv_spinbox = LightSpinner(
            r_base_sv_other, self.base_sv_val_var, from_=0.4, to=3.6, increment=0.1,
            width=5, fmt="%.1f", validate=("key", vcmd_float), bg=FRONT_BG)
        self.base_sv_spinbox.pack(side="left")
        self.base_sv_spinbox.set_enabled(False)
        self.base_sv_spinbox.entry.bind("<FocusOut>", self._on_base_sv_focus_out, add="+")

        # Push Green Option
        r_push_green = row()
        self.push_green_cb = LightCheckbox(r_push_green, "Push all green lines by ", self.push_green_var,
                                            command=self._sync_push_green_state, bg=FRONT_BG)
        self.push_green_cb.pack(side="left")
        self.push_green_spinbox = LightSpinner(
            r_push_green, self.push_green_ms_var, from_=5, to=20, increment=1,
            width=4, fmt="%d", validate=("key", vcmd_int), bg=FRONT_BG)
        self.push_green_spinbox.pack(side="left", padx=2)
        self.push_green_spinbox.set_enabled(False)
        self.push_green_spinbox.entry.bind("<FocusOut>", self._on_push_green_focus_out, add="+")
        label(r_push_green, " ms").pack(side="left")
        info(r_push_green, "This does not affect kiai toggles and red-line-supported green lines."
             ).pack(side="left", padx=(5, 0))

        r7 = row(pady=(14, 6))
        LightCheckbox(r7, "Reposition all notes in playfield", self.center_notes_var,
                      command=self._sync_center_children_state, bg=FRONT_BG).pack(side="left")

        self.note_position_mode_var = tk.StringVar(value="default")

        r_center = row(indent=24, pady=3)
        self.center_radio = LightRadiobutton(
            r_center, "All notes in center", self.note_position_mode_var, "default",
            command=self._sync_coord_buttons_state, bg=FRONT_BG)
        self.center_radio.pack(side="left")
        self.center_radio.set_enabled(False)
        info(r_center, "Move all the notes scattered around the screen to the "
                       "clean middle of the screen.").pack(side="left", padx=(2, 0))

        r8 = row(indent=24, pady=3)
        self.separate_finishers_radio = LightRadiobutton(
            r8, "Separate finishers", self.note_position_mode_var, "separate_finishers",
            command=self._sync_coord_buttons_state, bg=FRONT_BG)
        self.separate_finishers_radio.pack(side="left")
        self.separate_finishers_radio.set_enabled(False)
        info(r8, "Finisher notes will be placed at their own position "
                 "for easier differentiation.").pack(side="left", padx=(2, 6))
        self.finisher_coord_btn = _make_ghost_button(r8, "Change Coordinate", self._open_finisher_coord_editor)
        self.finisher_coord_btn.configure(state="disabled")
        self.finisher_coord_btn.pack(side="left")

        r9 = row(indent=24, pady=3)
        self.separate_note_types_radio = LightRadiobutton(
            r9, "Separate note types", self.note_position_mode_var, "separate_note_types",
            command=self._sync_coord_buttons_state, bg=FRONT_BG)
        self.separate_note_types_radio.pack(side="left")
        self.separate_note_types_radio.set_enabled(False)
        info(r9, "Don, Kat, Don Finisher, and Kat Finisher notes will "
                 "each be placed at their own position for easier "
                 "differentiation.").pack(side="left", padx=(2, 6))
        self.note_type_coord_btn = _make_ghost_button(r9, "Change Coordinate", self._open_note_type_coord_editor)
        self.note_type_coord_btn.configure(state="disabled")
        self.note_type_coord_btn.pack(side="left")

        apply_row = tk.Frame(self.body, bg=FRONT_BG)
        apply_row.pack(fill="x", padx=24, pady=(0, 20))
        _make_accent_button(apply_row, "Apply", self.apply).pack(side="right")

    def _sync_resnap_notes_state(self):
        self.resnap_section_only_cb.set_enabled(self.resnap_notes_var.get())
        self._sync_resnap_section_state()

    def _sync_resnap_section_state(self):
        enabled = self.resnap_notes_var.get() and self.resnap_section_only_var.get()
        state = "normal" if enabled else "disabled"
        self.resnap_from_entry.configure(state=state)
        self.resnap_to_entry.configure(state=state)
        fg = FRONT_TEXT if enabled else FRONT_TEXT_MUTED
        self.resnap_from_label.configure(fg=fg)
        self.resnap_to_label.configure(fg=fg)

    def _sync_center_children_state(self):
        enabled = self.center_notes_var.get()
        self.center_radio.set_enabled(enabled)
        self.separate_finishers_radio.set_enabled(enabled)
        self.separate_note_types_radio.set_enabled(enabled)
        self._sync_coord_buttons_state()

    def _sync_coord_buttons_state(self):
        enabled = self.center_notes_var.get()
        mode = self.note_position_mode_var.get()
        self.finisher_coord_btn.configure(
            state="normal" if (enabled and mode == "separate_finishers") else "disabled")
        self.note_type_coord_btn.configure(
            state="normal" if (enabled and mode == "separate_note_types") else "disabled")

    def _sync_base_sv_state(self):
        if self.set_base_sv_var.get():
            self.base_sv_other_cb.set_enabled(True)
            self.base_sv_spinbox.set_enabled(self.base_sv_other_var.get())
        else:
            self.base_sv_other_cb.set_enabled(False)
            self.base_sv_spinbox.set_enabled(False)

    def _sync_push_green_state(self):
        self.push_green_spinbox.set_enabled(self.push_green_var.get())

    def _validate_int(self, P):
        if P == "":
            return True
        return P.isdigit()

    def _validate_float(self, P):
        if P == "":
            return True
        if P.count('.') > 1:
            return False
        return all(c.isdigit() or c == '.' for c in P)

    def _on_base_sv_focus_out(self, _event=None):
        try:
            val = float(self.base_sv_val_var.get())
        except ValueError:
            val = 1.4
        val = max(0.4, min(3.6, val))
        self.base_sv_val_var.set(f"{val:.1f}")

    def _on_push_green_focus_out(self, _event=None):
        try:
            val = int(float(self.push_green_ms_var.get()))
        except ValueError:
            val = 5
        val = max(5, min(20, val))
        self.push_green_ms_var.set(str(val))

    def _open_finisher_coord_editor(self):
        existing = getattr(self, "_finisher_coord_win", None)
        if existing is not None and existing.winfo_exists():
            existing.lift()
            existing.focus_force()
            return
        points_spec = [
            {"key": "finisher", "label": "Finisher", "color": "red", "big": True},
            {"key": "normal", "label": "Normal", "color": "red", "big": False},
        ]
        self._finisher_coord_win = CoordinateEditorWindow(
            self, "Change Coordinate — Separate Finishers", points_spec,
            self.app.finisher_coords, self.app.update_finisher_coords)

    def _open_note_type_coord_editor(self):
        existing = getattr(self, "_note_type_coord_win", None)
        if existing is not None and existing.winfo_exists():
            existing.lift()
            existing.focus_force()
            return
        points_spec = [
            {"key": "don", "label": "Don", "color": "red", "big": False},
            {"key": "kat", "label": "Kat", "color": "#00AEEF", "big": False},
            {"key": "don_finisher", "label": "Don Finisher", "color": "red", "big": True},
            {"key": "kat_finisher", "label": "Kat Finisher", "color": "#00AEEF", "big": True},
        ]
        self._note_type_coord_win = CoordinateEditorWindow(
            self, "Change Coordinate — Separate Note Types", points_spec,
            self.app.note_type_coords, self.app.update_note_type_coords)

    def on_shown(self):
        self.refresh()

    def on_map_changed(self):
        self.refresh(sync_to_current=True)

    def refresh(self, sync_to_current=False):
        folder, diffs = self.app.get_diff_files()
        self.diff_map = osu_parser.get_diff_display_map(folder, diffs) if folder else {}
        labels = sorted(self.diff_map.keys(), key=osu_parser.taiko_diff_sort_key)
        self.diff_combo.set_values(labels)

        target_label = None
        if sync_to_current:
            current_fname = getattr(self.app, "current_diff_filename", None)
            if current_fname:
                for label, fname in self.diff_map.items():
                    if fname == current_fname:
                        target_label = label
                        break

        if target_label:
            self.diff_var.set(target_label)
        elif labels and self.diff_var.get() not in labels:
            self.diff_var.set(labels[0])

    def apply(self):
        if not self.require_map():
            return
        folder, _ = self.app.get_diff_files()
        fname = self.diff_map.get(self.diff_var.get())
        if not fname:
            _show_alert(self, "No difficulty", "Choose a difficulty to clean.")
            return

        # Validate base SV
        base_sv_val = 1.4
        if self.set_base_sv_var.get():
            if self.base_sv_other_var.get():
                try:
                    val = float(self.base_sv_val_var.get())
                    val = round(val, 1)
                    if not (0.4 <= val <= 3.6):
                        raise ValueError()
                    base_sv_val = val
                except ValueError:
                    _show_alert(self, "Invalid value", "Base SV must be a number between 0.4 and 3.6.")
                    return
            else:
                base_sv_val = 1.4

        # Validate push green ms
        push_green_ms = 5
        if self.push_green_var.get():
            try:
                val = int(float(self.push_green_ms_var.get()))
                if not (5 <= val <= 20):
                    raise ValueError()
                push_green_ms = val
            except ValueError:
                _show_alert(self, "Invalid value", "Push milliseconds must be an integer between 5 and 20.")
                return

        # Validate resnap section range
        resnap_section = None
        if self.resnap_notes_var.get() and self.resnap_section_only_var.get():
            from_result = logic.parse_time_input(self.resnap_from_var.get())
            to_result = logic.parse_time_input(self.resnap_to_var.get())
            if from_result is None or to_result is None:
                _show_alert(self, "Warning", "Invalid timestamp input")
                return
            from_ms, from_clean = from_result
            to_ms, to_clean = to_result
            self.resnap_from_var.set(from_clean)
            self.resnap_to_var.set(to_clean)
            resnap_section = (min(from_ms, to_ms), max(from_ms, to_ms))

        options = {
            "resnap_notes": self.resnap_notes_var.get(),
            "snap_divisor": self.snap_divisor_var.get(),
            "resnap_notes_section": resnap_section,
            "remove_unused_green": self.remove_unused_green_var.get(),
            "resnap_important_green": self.resnap_important_green_var.get(),
            "kat_whistle_to_clap": self.kat_var.get(),
            "normal_sampleset": self.sampleset_var.get(),
            "resolve_conflicts": self.conflicts_var.get(),
            "center_notes": self.center_notes_var.get(),
            "note_position_mode": self.note_position_mode_var.get(),
            "finisher_coords": self.app.finisher_coords,
            "note_type_coords": self.app.note_type_coords,
            "set_base_sv_val": base_sv_val if self.set_base_sv_var.get() else None,
            "push_green_ms": push_green_ms if self.push_green_var.get() else None,
        }
        bm = osu_parser.Beatmap(os.path.join(folder, fname))
        logic.run_map_cleaner(bm, options)
        bm.save()
        self.notify_done(f"Map cleaner applied to {fname}.")
