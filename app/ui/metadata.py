"""Metadata UI components."""

import tkinter as tk
import tools_logic as logic
from scrollbars import AutoHideScrollbar
from .base import (
    BaseToolFrame,
    DiffCheckList,
)
from .dialogs import (
    _confirm_partial_diff_apply,
    _show_alert,
)
from .theme import (
    FRONT_BG,
    FRONT_BORDER,
    FRONT_TEXT,
    FRONT_TEXT_MUTED,
    LIGHT_ACCENT,
)
from .widgets import (
    InfoIcon,
    LightCheckbox,
    _make_accent_button,
    _make_ghost_button,
    _make_light_entry,
    _style_light_body,
)


# =============================================================================
class MetadataManagerFrame(BaseToolFrame):
    NAME_MAX_CHARS = 81
    # osu!'s own Tags field has no hard server-side cap this app is aware
    # of — 1000 is a local warning threshold, not an enforced cap or a
    # value mirrored from the game itself.
    TAGS_MAX_CHARS = 1000

    def __init__(self, master, app):
        super().__init__(master, app)
        _style_light_body(self)

        header_row = tk.Frame(self.body, bg=FRONT_BG)
        header_row.pack(fill="x", padx=24, pady=(20, 4))
        tk.Label(header_row, text="Metadata Manager", bg=FRONT_BG, fg=FRONT_TEXT,
                 font=("Segoe UI", 20, "bold")).pack(side="left")
        info_icon = InfoIcon(header_row,
                              "Import metadata from selected mapset, and apply changed "
                              "metadata to all difficulties in the set (or a few of "
                              "them, if you're into it)")
        info_icon.configure(bg=FRONT_BG)
        info_icon.pack(side="left", padx=(6, 0))

        row0 = tk.Frame(self.body, bg=FRONT_BG)
        row0.pack(anchor="w", padx=24, pady=(4, 16))
        _make_ghost_button(row0, "Import Meta", self.import_meta).pack(side="left")
        self.autofill_var = tk.BooleanVar(value=self.app.metadata_autofill)
        LightCheckbox(row0, "Auto-fill", self.autofill_var, bg=FRONT_BG,
                      command=self._on_autofill_changed).pack(side="left", padx=(12, 0))

        form = tk.Frame(self.body, bg=FRONT_BG)
        form.pack(fill="x", padx=24)
        self.fields = {}
        self.name_vars = {}
        self.name_counters = {}
        labels = [
            ("Artist", "Artist"),
            ("Romanised Artist", "RomanisedArtist"),
            ("Title", "Title"),
            ("Romanised Title", "RomanisedTitle"),
            ("Source", "Source"),
            ("Mapper", "Mapper"),
        ]
        for i, (label, key) in enumerate(labels):
            tk.Label(form, text=label, bg=FRONT_BG, fg=FRONT_TEXT,
                     font=("Segoe UI", 11)).grid(row=i, column=0, sticky="w", pady=8)
            e = _make_light_entry(form, width=60, bg=FRONT_BG)
            e.grid(row=i, column=1, sticky="we", pady=8, padx=(12, 0), ipadx=8, ipady=6)
            self.fields[key] = e
            if key in ("Artist", "RomanisedArtist", "Title", "RomanisedTitle"):
                var = tk.StringVar(master=self)
                self.name_vars[key] = var
                e.entry.configure(textvariable=var)
                counter = tk.Label(form, text=f"0/{self.NAME_MAX_CHARS}",
                                   bg=FRONT_BG, fg=FRONT_TEXT_MUTED,
                                   font=("Segoe UI", 9))
                counter.grid(row=i, column=2, sticky="e", padx=(8, 0))
                self.name_counters[key] = counter
                var.trace_add("write", lambda *_args, key=key: self._update_name_count(key))
        form.columnconfigure(1, weight=1)

        # Tags gets its own multi-line box (room for ~5 lines of text)
        tags_row = len(labels)
        tk.Label(form, text="Tags", bg=FRONT_BG, fg=FRONT_TEXT,
                 font=("Segoe UI", 11)).grid(row=tags_row, column=0, sticky="nw", pady=8)
        tags_frame = tk.Frame(form, bg=FRONT_BG, highlightthickness=1,
                               highlightbackground=FRONT_BORDER, highlightcolor=LIGHT_ACCENT)
        self.tags_frame = tags_frame
        tags_frame.grid(row=tags_row, column=1, sticky="we", pady=8, padx=(12, 0))
        self.tags_text = tk.Text(tags_frame, width=60, height=5, wrap="word", font=("Segoe UI", 11),
                                  relief="flat", bd=0, bg=FRONT_BG, fg=FRONT_TEXT,
                                  insertbackground=FRONT_TEXT, padx=8, pady=6)
        tags_scroll = AutoHideScrollbar(tags_frame, command=self.tags_text.yview, target=self.tags_text)
        self.tags_text.configure(yscrollcommand=tags_scroll.set)
        self.tags_text.pack(side="left", fill="both", expand=True)
        tags_scroll.pack(side="right", fill="y")
        self.tags_text.bind("<<Modified>>", self._on_tags_modified)

        self.tags_count_var = tk.StringVar(value=f"0 / {self.TAGS_MAX_CHARS}")
        self.tags_counter = tk.Label(form, textvariable=self.tags_count_var, bg=FRONT_BG,
                                     fg=FRONT_TEXT_MUTED, font=("Segoe UI", 9))
        self.tags_counter.grid(row=tags_row + 1, column=1, sticky="e", pady=(2, 8))

        # Preview Point shares the same grid/column as Artist/Title/etc.
        # (rather than its own separately-packed row) so its box's left
        # edge lines up with every other field's — a pack-based row here
        # sized itself off "Preview Point" 's own label width instead of
        # the grid's shared column-0 width, which visibly misaligned it
        # against the rest once every field got a distinct rounded box.
        preview_row = tags_row + 2
        tk.Label(form, text="Preview Point", bg=FRONT_BG, fg=FRONT_TEXT,
                 font=("Segoe UI", 11)).grid(row=preview_row, column=0, sticky="w", pady=(4, 8))
        self.preview_point = _make_light_entry(form, width=15, bg=FRONT_BG)
        self.preview_point.grid(row=preview_row, column=1, sticky="w", pady=(4, 8), padx=(12, 0))

        self.diff_list = DiffCheckList(self.body, app, light=True)
        self.diff_list.pack(fill="both", expand=True, padx=24, pady=(16, 8))

        apply_row = tk.Frame(self.body, bg=FRONT_BG)
        apply_row.pack(fill="x", padx=24, pady=(4, 20))
        _make_accent_button(apply_row, "Apply", self.apply).pack(side="right")

    def _update_name_count(self, key):
        """Warn about long artist/title values without limiting edits or imports."""
        count = len(self.name_vars[key].get())
        over_limit = count > self.NAME_MAX_CHARS
        self.name_counters[key].configure(
            text=f"{count}/{self.NAME_MAX_CHARS}",
            fg="#dc2626" if over_limit else FRONT_TEXT_MUTED)
        self.fields[key].entry.configure(fg="#dc2626" if over_limit else FRONT_TEXT)
        self.fields[key].set_invalid(over_limit)

    def _on_tags_modified(self, _event=None):
        """Update the counter and warning outline without trimming Tags."""
        if not self.tags_text.edit_modified():
            return
        text = self.tags_text.get("1.0", "end-1c")
        over_limit = len(text) > self.TAGS_MAX_CHARS
        self.tags_frame.configure(
            highlightbackground="#dc2626" if over_limit else FRONT_BORDER,
            highlightcolor="#dc2626" if over_limit else LIGHT_ACCENT)
        self.tags_counter.configure(fg="#dc2626" if over_limit else FRONT_TEXT_MUTED)
        self.tags_count_var.set(f"{len(text)} / {self.TAGS_MAX_CHARS}")
        self.tags_text.edit_modified(False)

    def on_shown(self):
        self.diff_list.refresh()
        self._auto_import()

    def on_map_changed(self):
        self.diff_list.refresh()
        self._auto_import()

    def _on_autofill_changed(self):
        self.app.save_metadata_autofill(self.autofill_var.get())

    def _auto_import(self):
        """Silently fills the fields from whatever map is currently
        loaded — called whenever this tool is shown or the loaded map
        changes (picked up from osu!, browsed to manually, or found via
        search), so the fields are never stale/empty without the user
        having to remember to click Import Meta. Does nothing (no warning
        popup) if no map is loaded yet, or if the "Auto-fill" checkbox is
        unticked — Import Meta still works manually either way."""
        if not self.autofill_var.get():
            return
        folder, diffs = self.app.get_diff_files()
        if not folder or not diffs:
            return
        self._fill_fields(logic.import_metadata_from(folder, diffs[0]))

    def import_meta(self):
        if not self.require_map():
            return
        folder, diffs = self.app.get_diff_files()
        self._fill_fields(logic.import_metadata_from(folder, diffs[0]))

    def _fill_fields(self, meta):
        for key, entry in self.fields.items():
            entry.delete(0, "end")
            entry.insert(0, meta.get(key, ""))
        self.tags_text.delete("1.0", "end")
        self.tags_text.insert("1.0", meta.get("Tags", ""))
        self.preview_point.delete(0, "end")
        self.preview_point.insert(0, meta.get("PreviewTime", ""))

    def apply(self):
        if not self.require_map():
            return
        folder, _ = self.app.get_diff_files()
        targets = self.diff_list.selected()
        if not targets:
            _show_alert(self, "Nothing selected", "Tick at least one difficulty.")
            return
        meta = {k: e.get() for k, e in self.fields.items()}
        # Tags is stored as a single line in the .osu file; collapse any
        # newlines the user typed into the multi-line box down to spaces.
        tags_raw = self.tags_text.get("1.0", "end").strip()
        meta["Tags"] = " ".join(tags_raw.split())
        meta["PreviewTime"] = self.preview_point.get()
        if not _confirm_partial_diff_apply(self, self.diff_list, "metadata"):
            return
        logic.apply_metadata_to_diffs(folder, targets, meta)
        self.notify_done(f"Metadata applied to {len(targets)} difficulty file(s).")
