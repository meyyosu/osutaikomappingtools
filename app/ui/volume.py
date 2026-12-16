"""Volume UI components."""

import tkinter as tk
import osu_parser
import tools_logic as logic
from .base import (
    BaseToolFrame,
)
from .copy_tools import (
    CopySection,
)
from .dialogs import (
    _show_alert,
)
from .inputs import (
    _paste_time_field,
    _validate_partial_time,
)
from .theme import (
    FRONT_BG,
    FRONT_TEXT,
    FRONT_TEXT_MUTED,
)
from .widgets import (
    InfoIcon,
    LightCheckbox,
    LightDropdown,
    RoundedCard,
    _make_accent_button,
    _make_light_entry,
    _style_light_body,
)


# =============================================================================
class EarlyVolumeSettingFrame(BaseToolFrame):
    def __init__(self, master, app, *, include_copy=False):
        super().__init__(master, app)
        _style_light_body(self)

        self.volume_section = None
        if include_copy:
            tk.Label(self.body, text="Volume Editor", bg=FRONT_BG, fg=FRONT_TEXT,
                     font=("Segoe UI", 20, "bold")).pack(anchor="w", padx=24, pady=(20, 4))
            self.volume_section = CopySection(
                self.body, self, "Copy Volume", "Copy volume from:", logic.copy_volumes, "Volume",
                info_text="Copy the volume changes of a difficulty and apply them "
                           "to any difficulties in the set.",
                light=True)
            self.volume_section.pack(fill="x", padx=24, pady=(10, 4))

        header_row = tk.Frame(self.body, bg=FRONT_BG)
        header_row.pack(fill="x", padx=24, pady=(20, 4))
        tk.Label(header_row, text="Early Volume Settings", bg=FRONT_BG, fg=FRONT_TEXT,
                 font=("Segoe UI", 13 if include_copy else 20, "bold")).pack(side="left")
        header_info = InfoIcon(header_row,
                                "Shift the volume lines backward to keep hitsounds "
                                "synchronized when players hit notes too early.")
        header_info.configure(bg=FRONT_BG)
        header_info.pack(side="left", padx=(6, 0))

        vcmd_time = (self.register(_validate_partial_time), "%P")

        diff_row = tk.Frame(self.body, bg=FRONT_BG)
        diff_row.pack(fill="x", padx=24, pady=(4, 16))
        tk.Label(diff_row, text="Selected diff:", bg=FRONT_BG, fg=FRONT_TEXT,
                 font=("Segoe UI", 11)).pack(side="left")
        self.diff_var = tk.StringVar()
        self.diff_combo = LightDropdown(diff_row, self.diff_var, width=25, page_bg=FRONT_BG)
        self.diff_combo.pack(side="left", padx=(10, 0))
        self.diff_map = {}

        # Restores whatever was last set here (see _persist_settings) —
        # this whole form otherwise reset to the same hardcoded defaults
        # every relaunch, forcing a re-enter of thresholds/section range
        # that's usually the same across sessions for a given mapper.
        saved = self.app.early_volume_settings
        self.volume_threshold_var = tk.StringVar(value=saved["volume_threshold"])
        self.early_threshold_var = tk.StringVar(value=saved["early_threshold"])
        self.section_only_var = tk.BooleanVar(value=saved["section_only"])
        self.from_var = tk.StringVar(value=saved["from"])
        self.to_var = tk.StringVar(value=saved["to"])
        for var in (self.volume_threshold_var, self.early_threshold_var,
                    self.section_only_var, self.from_var, self.to_var):
            var.trace_add("write", self._persist_settings)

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

        # Independently packed rows, not a shared grid — same label width
        # on both (fixed to the longer text's own character count,
        # left-anchored) so the two dropdowns' left edges still line up
        # despite that, same fix as MetadataManagerFrame's Preview Point
        # misalignment (see CLAUDE.md).
        THRESHOLD_LABEL_W = len("Volume change threshold")

        r1 = row()
        label(r1, "Volume change threshold", width=THRESHOLD_LABEL_W, anchor="w").pack(side="left")
        LightDropdown(r1, self.volume_threshold_var, values=logic.VOLUME_THRESHOLD_CHOICES,
                      width=6, page_bg=FRONT_BG).pack(side="left", padx=8)
        info(r1, "Sets the minimum volume change required to move a "
                 "volume line backward.").pack(side="left")

        r2 = row()
        label(r2, "Early volume threshold", width=THRESHOLD_LABEL_W, anchor="w").pack(side="left")
        LightDropdown(r2, self.early_threshold_var, values=logic.EARLY_THRESHOLD_CHOICES,
                      width=6, page_bg=FRONT_BG).pack(side="left", padx=8)
        info(r2, "Sets how far a volume line is shifted backward "
                 "relative to the note.").pack(side="left")

        r3 = row(pady=(14, 6))
        self.section_only_cb = LightCheckbox(
            r3, "Apply to this section only", self.section_only_var,
            command=self._sync_section_state, bg=FRONT_BG)
        self.section_only_cb.pack(side="left")

        r4 = row(indent=24)
        self.from_label = label(r4, "From", fg=FRONT_TEXT_MUTED)
        self.from_label.pack(side="left")
        self.from_entry = _make_light_entry(
            r4, textvariable=self.from_var, width=15,
            validate="key", validatecommand=vcmd_time, state="disabled", bg=FRONT_BG)
        self.from_entry.pack(side="left", padx=5, ipady=4)
        self.from_entry.bind("<<Paste>>", lambda e: _paste_time_field(self, self.from_var))
        self.to_label = label(r4, "to", fg=FRONT_TEXT_MUTED)
        self.to_label.pack(side="left")
        self.to_entry = _make_light_entry(
            r4, textvariable=self.to_var, width=15,
            validate="key", validatecommand=vcmd_time, state="disabled", bg=FRONT_BG)
        self.to_entry.pack(side="left", padx=5, ipady=4)
        self.to_entry.bind("<<Paste>>", lambda e: _paste_time_field(self, self.to_var))

        btn_row = tk.Frame(opts, bg=FRONT_BG)
        btn_row.pack(fill="x", pady=(8, 0))
        _make_accent_button(btn_row, "Apply", self.apply).pack(side="right")

        # section_only_cb's own command= only fires on a user click — this
        # syncs the From/To fields' enabled state to match whatever was
        # actually loaded from disk above, since that can now be True on a
        # fresh open with nothing clicked yet.
        self._sync_section_state()

    def on_shown(self):
        self.refresh()

    def on_map_changed(self):
        self.refresh(sync_to_current=True)

    def refresh(self, sync_to_current=False):
        if self.volume_section is not None:
            self.volume_section.refresh()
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

    def _sync_section_state(self):
        enabled = self.section_only_var.get()
        state = "normal" if enabled else "disabled"
        self.from_entry.configure(state=state)
        self.to_entry.configure(state=state)
        fg = FRONT_TEXT if enabled else FRONT_TEXT_MUTED
        self.from_label.configure(fg=fg)
        self.to_label.configure(fg=fg)

    def _persist_settings(self, *_args):
        self.app.save_early_volume_settings({
            "volume_threshold": self.volume_threshold_var.get(),
            "early_threshold": self.early_threshold_var.get(),
            "section_only": self.section_only_var.get(),
            "from": self.from_var.get(),
            "to": self.to_var.get(),
        })

    def apply(self):
        if not self.require_map():
            return
        folder, _ = self.app.get_diff_files()
        fname = self.diff_map.get(self.diff_var.get())
        if not fname:
            _show_alert(self, "No difficulty", "Choose a difficulty.")
            return
        targets = [fname]

        volume_threshold = float(self.volume_threshold_var.get().replace("%", ""))
        early_threshold = float(self.early_threshold_var.get().replace("ms", ""))

        section = None
        if self.section_only_var.get():
            from_result = logic.parse_time_input(self.from_var.get())
            to_result = logic.parse_time_input(self.to_var.get())
            if from_result is None or to_result is None:
                _show_alert(self, "Warning", "Invalid timestamp input")
                return
            from_ms, from_clean = from_result
            to_ms, to_clean = to_result
            self.from_var.set(from_clean)
            self.to_var.set(to_clean)
            section = (min(from_ms, to_ms), max(from_ms, to_ms))

        logic.apply_early_volume_setting(folder, targets, volume_threshold, early_threshold, section)
        self.notify_done("Early volume setting applied.")



class VolumeEditorFrame(EarlyVolumeSettingFrame):
    """Volume copying and early-volume adjustments in one scrollable tool."""

    def __init__(self, master, app):
        super().__init__(master, app, include_copy=True)
