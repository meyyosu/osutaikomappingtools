"""Mapset-wide section planning and a song-time split editor."""

import bisect
import hashlib
import json
import os
import tempfile
import tkinter as tk
from tkinter import ttk

import osu_parser
import tools_logic as logic
from bass_audio import BassPlayer
from logic.sections import section_plan_at_start, section_start_ms
from playback_audio import PreparedAudioCache
from scrollbars import AutoHideScrollbar
from .base import BaseToolFrame
from .dialogs import _ask_yesno, _show_alert
from .inputs import _fmt_ms_timestamp
from .theme import (FRONT_BG, FRONT_BORDER, FRONT_CARD_BG, FRONT_TEXT,
                    FRONT_TEXT_MUTED, LIGHT_ACCENT, LIGHT_ACCENT_SOFT)
from .widgets import (InfoIcon, LightDropdown, LightRadiobutton, RoundedCard, _TransportButton,
                      _make_accent_button, _make_ghost_button, _position_over_window,
                      _show_light_context_menu, _style_light_body, _draw_rounded_rect)


SECTION_FILE = ".osu_taiko_sections.json"
SECTION_PLANS_DIR = os.path.join(os.path.expanduser("~"), ".osu_taiko_helper", "sections")


def section_plan_path(folder):
    """One per-user plan per canonical mapset folder, outside Songs."""
    identity = os.path.normcase(os.path.realpath(os.path.abspath(folder)))
    key = hashlib.sha256(identity.encode("utf-8")).hexdigest()
    return os.path.join(SECTION_PLANS_DIR, key + ".json")


def _write_section_plan(folder, data):
    destination = section_plan_path(folder)
    os.makedirs(os.path.dirname(destination), exist_ok=True)
    path = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8",
                                         dir=os.path.dirname(destination),
                                         prefix=".osu_taiko_sections_", suffix=".tmp",
                                         delete=False) as stream:
            path = stream.name
            json.dump(data, stream, indent=2, allow_nan=False)
            stream.write("\n")
        os.replace(path, destination)
    finally:
        if path and os.path.exists(path):
            os.unlink(path)


def _remove_legacy_plan(folder):
    try:
        os.unlink(os.path.join(folder, SECTION_FILE))
    except FileNotFoundError:
        pass


def delete_section_plan(folder):
    """Clear divisions and all dependent settings, including any legacy copy."""
    # Remove the legacy copy first so it cannot be imported again after deletion.
    _remove_legacy_plan(folder)
    try:
        os.unlink(section_plan_path(folder))
    except FileNotFoundError:
        pass


def load_section_plan(folder):
    """Read the shared plan, migrating legacy song-folder files after validation."""
    legacy = False
    try:
        with open(section_plan_path(folder), encoding="utf-8") as stream:
            data = json.load(stream)
    except FileNotFoundError:
        try:
            with open(os.path.join(folder, SECTION_FILE), encoding="utf-8") as stream:
                data = json.load(stream)
            legacy = True
        except FileNotFoundError:
            return None
    if not isinstance(data, dict) or data.get("version") != 1:
        raise ValueError("Unsupported section division file.")
    duration = data.get("duration_ms")
    if isinstance(duration, bool) or not isinstance(duration, (int, float)):
        raise ValueError("Invalid saved song duration.")
    data["splits_ms"] = logic.normalize_section_splits(data.get("splits_ms"), duration)
    data["groups"] = logic.normalize_section_groups(data.get("groups", []), len(data["splits_ms"]) + 1)
    if "density_targets" in data:
        data["density_targets"] = logic.normalize_density_targets(
            data["density_targets"], len(data["splits_ms"]) + 1)
    if data.get("density_group_mode", "copy") not in ("copy", "progression"):
        raise ValueError("Invalid saved density group mode.")
    if legacy:
        _write_section_plan(folder, data)
    _remove_legacy_plan(folder)
    return data


def load_division(folder):
    """None means not configured; [] means a saved single-section song."""
    data = load_section_plan(folder)
    return None if data is None else data["splits_ms"]


def section_source_filename(display):
    """Use the same reference difficulty for every section view in the mapset."""
    return display[min(display, key=osu_parser.taiko_diff_sort_key)]


def save_division(folder, splits, duration_ms, groups=None, density_targets=None,
                  density_group_mode=None, *, start_ms=0):
    """Atomically save one plan shared by every difficulty in the folder."""
    splits = logic.normalize_section_splits(splits, duration_ms)
    if splits and splits[0] <= start_ms:
        raise ValueError("Split marks must be after the first red line.")
    existing = load_section_plan(folder)
    data = dict(existing or {})
    if existing is not None:
        existing = section_plan_at_start(existing, start_ms)
    if groups is None:
        groups = (logic.remap_section_groups(existing["groups"], existing["splits_ms"],
                                             existing["duration_ms"], splits, duration_ms)
                  if existing else [])
    groups = logic.normalize_section_groups(groups, len(splits) + 1)
    if density_targets is None and existing and "density_targets" in existing:
        density_targets = logic.remap_density_targets(
            existing["density_targets"], existing["splits_ms"], existing["duration_ms"],
            splits, duration_ms)
    if density_targets is not None:
        data["density_targets"] = logic.normalize_density_targets(density_targets, len(splits) + 1)
    if density_group_mode is not None:
        if density_group_mode not in ("copy", "progression"):
            raise ValueError("Invalid density group mode.")
        data["density_group_mode"] = density_group_mode
    data.update(version=1, duration_ms=duration_ms, splits_ms=splits, groups=groups)
    _write_section_plan(folder, data)


class SectionDividerFrame(BaseToolFrame):
    def __init__(self, master, app):
        super().__init__(master, app)
        _style_light_body(self)
        self._division_win = None
        self._groups_win = None
        self._density_win = None
        self._folder = None
        self.splits = None
        self.groups = []
        self.density_targets = None
        self.density_group_mode = "copy"
        self._load_error = None

        header = tk.Frame(self.body, bg=FRONT_BG)
        header.pack(fill="x", padx=24, pady=(20, 4))
        tk.Label(header, text="Section Division", bg=FRONT_BG, fg=FRONT_TEXT,
                 font=("Segoe UI", 20, "bold")).pack(side="left")
        info = InfoIcon(header, "Divide the song into sections shared by every difficulty in the mapset.")
        info.configure(bg=FRONT_BG)
        info.pack(side="left", padx=(6, 0))
        tk.Label(self.body, text="Plan song sections for the whole mapset.",
                 bg=FRONT_BG, fg=FRONT_TEXT_MUTED, font=("Segoe UI", 11)).pack(
                     anchor="w", padx=24, pady=(4, 20))

        self.card = RoundedCard(self.body)
        self.card.pack(fill="x", padx=24, pady=(0, 20))
        body = self.card.body
        tk.Label(body, text="Mapset sections", bg=FRONT_CARD_BG, fg=FRONT_TEXT,
                 font=("Segoe UI", 12, "bold")).pack(anchor="w", pady=(2, 12))
        rows = tk.Frame(body, bg=FRONT_CARD_BG)
        rows.pack(fill="x")
        rows.columnconfigure(2, weight=1)
        self.status_var = tk.StringVar(value="Part division not set")
        self.group_status_var = tk.StringVar(value="No groups set")
        self.density_status_var = tk.StringVar(value="Density target not set")
        self.buttons = []
        tasks = (
            ("Set song sections", self.open_division),
            ("Group identical sections", self.open_groups),
            ("Set density target", self.open_density),
        )
        for i, (label, command) in enumerate(tasks):
            tk.Label(rows, text=label, bg=FRONT_CARD_BG, fg=FRONT_TEXT,
                     font=("Segoe UI", 11)).grid(row=i, column=0, sticky="w", pady=10, padx=(0, 24))
            actions = tk.Frame(rows, bg=FRONT_CARD_BG)
            actions.grid(row=i, column=1, sticky="w", pady=10)
            button = _make_ghost_button(actions, "Set", command)
            button.pack(side="left")
            self.buttons.append(button)
            if i == 0:
                self.delete_button = _make_ghost_button(actions, "Delete", self.delete_division)
                self.delete_button.pack(side="left", padx=(6, 0))
                self.delete_button.configure(state="disabled")
                self.status_label = tk.Label(rows, textvariable=self.status_var,
                                            bg=FRONT_CARD_BG, fg="#d65365", font=("Segoe UI", 10))
                self.status_label.grid(row=i, column=2, sticky="w", padx=(18, 0))
            elif i == 1:
                tk.Label(rows, textvariable=self.group_status_var, bg=FRONT_CARD_BG,
                         fg=FRONT_TEXT_MUTED, font=("Segoe UI", 10)).grid(
                             row=i, column=2, sticky="w", padx=(18, 0))
            else:
                tk.Label(rows, textvariable=self.density_status_var, bg=FRONT_CARD_BG,
                         fg=FRONT_TEXT_MUTED, font=("Segoe UI", 10)).grid(
                             row=i, column=2, sticky="w", padx=(18, 0))
        _make_ghost_button(body, "Difficulty Strain Analysis",
                           lambda: self.app.show_frame("Difficulty Strain Analysis")).pack(
                               anchor="w", pady=(10, 4))

    def on_shown(self):
        self._refresh()

    def on_map_changed(self):
        folder, _ = self.app.get_diff_files()
        same_mapset = (folder and self._folder and
                       os.path.normcase(os.path.abspath(folder)) ==
                       os.path.normcase(os.path.abspath(self._folder)))
        if not same_mapset:
            self._close_editors()
        self._refresh()

    def on_hidden(self):
        self._close_editors()

    def _close_editors(self):
        for win in (self._division_win, self._groups_win, self._density_win):
            if win is not None and win.winfo_exists():
                win.close()

    def _refresh(self, *, load_source=False):
        self._folder, diffs = self.app.get_diff_files()
        self.splits = None
        self.groups = []
        self.density_targets = None
        self.density_group_mode = "copy"
        self._load_error = None
        source = None
        saved_plan = None
        if self._folder:
            try:
                saved_plan = load_section_plan(self._folder)
                if diffs and (load_source or saved_plan is not None):
                    display = osu_parser.get_diff_display_map(self._folder, diffs)
                    source = osu_parser.Beatmap(os.path.join(self._folder, section_source_filename(display)))
                if saved_plan is not None:
                    plan = saved_plan
                    if source is not None:
                        start = section_start_ms(source.timing_points, plan["duration_ms"])
                        plan = section_plan_at_start(plan, start)
                    self.splits, self.groups = plan["splits_ms"], plan["groups"]
                    self.density_targets = plan.get("density_targets")
                    self.density_group_mode = plan.get("density_group_mode", "copy")
            except (OSError, ValueError) as error:
                self._load_error = str(error)
        self._update_status()
        return source, saved_plan

    def _update_status(self):
        if self._load_error:
            text, color = "Could not load part division", "#d65365"
        elif self.splits is None:
            text, color = "Part division not set", "#d65365"
        else:
            count = len(self.splits) + 1
            text = f"Part division set · {count} section{'s' if count != 1 else ''}"
            color = "#25966a"
        self.status_var.set(text)
        self.status_label.configure(fg=color)
        self.group_status_var.set(f"{len(self.groups)} group{'s' if len(self.groups) != 1 else ''} set"
                                  if self.groups else "No groups set")
        self.density_status_var.set("Density target set" if self.density_targets is not None
                                    else "Density target not set")
        self.delete_button.configure(state="normal" if self._folder and
                                     (self.splits is not None or self._load_error) else "disabled")

    def delete_division(self):
        if not self.require_map():
            return
        folder, _ = self.app.get_diff_files()
        if not _ask_yesno(self, "Delete song sections",
                          "Delete all section splits, groups and density targets for this mapset?",
                          yes_label="Delete", no_label="Cancel"):
            return
        self._close_editors()
        try:
            delete_section_plan(folder)
        except OSError as error:
            _show_alert(self, "Could not delete division", str(error))
            self._refresh()
            return
        self._refresh()
        self.notify_done("Song sections deleted for the whole mapset.")

    def open_division(self):
        self._open_editor(grouping=False)

    def open_groups(self):
        self._open_editor(grouping=True)

    def open_density(self):
        self._open_editor(grouping=False, density=True)

    def _open_editor(self, grouping, density=False):
        existing = self._density_win if density else self._groups_win if grouping else self._division_win
        if existing is not None and existing.winfo_exists():
            existing.lift()
            existing.focus_force()
            return
        if not self.require_map():
            return
        bm, saved_plan = self._refresh(load_source=True)
        if self._load_error:
            _show_alert(self, "Section Division", self._load_error)
            return
        if grouping and (saved_plan is None or not saved_plan["splits_ms"]):
            _show_alert(self, "Group identical sections",
                        "Set at least two song sections first.")
            return
        if density and saved_plan is None:
            _show_alert(self, "Set density target", "Set song sections first.")
            return
        try:
            if bm is None:
                raise ValueError("Couldn't find a reference difficulty for this mapset.")
            audio = bm.get_kv("General", "AudioFilename")
            audio_path = os.path.join(self._folder, audio) if audio else None
            if not audio_path or not os.path.isfile(audio_path):
                raise ValueError("Couldn't find this mapset's audio file.")
            # BASS's prescanned source length includes the quiet outro, rather
            # than guessing song length from the final hit object.
            probe = None
            try:
                probe = BassPlayer(audio_path, decode=True)
                duration = probe.duration_ms
            finally:
                if probe is not None:
                    probe.close()
            start = section_start_ms(bm.timing_points, duration)
            plan = section_plan_at_start(saved_plan, start) if saved_plan is not None else {}
            splits = logic.normalize_section_splits(plan.get("splits_ms", []), duration)
        except Exception as error:
            _show_alert(self, "Section Division", str(error))
            return
        if grouping and not splits:
            _show_alert(self, "Group identical sections",
                        "Set at least two song sections first.")
            return
        if density:
            win = SectionDensityWindow(self, bm.timing_points, audio_path, duration, splits,
                                       plan["groups"], plan.get("density_targets"),
                                       plan.get("density_group_mode", "copy"))
            self._density_win = win
        elif grouping:
            win = SectionGroupsWindow(self, bm.timing_points, audio_path, duration, splits, plan["groups"])
            self._groups_win = win
        else:
            win = SongPartDivisionWindow(self, bm.timing_points, audio_path, duration, splits)
            self._division_win = win
        win.deiconify()
        win.lift()
        win.focus_force()
        win.grab_set()

    def commit_division(self, splits, duration, *, start_ms=0):
        try:
            save_division(self._folder, splits, duration, start_ms=start_ms)
        except (OSError, ValueError) as error:
            _show_alert(self._division_win or self, "Could not save division", str(error))
            return False
        self._refresh()
        return True

    def commit_groups(self, splits, duration, groups, *, start_ms=0):
        try:
            current = load_section_plan(self._folder)
            if current is not None:
                current = section_plan_at_start(current, start_ms)
            if current is None or current["splits_ms"] != splits:
                raise ValueError("Song divisions changed. Reopen Group identical sections before saving.")
            save_division(self._folder, splits, duration, groups=groups, start_ms=start_ms)
        except (OSError, ValueError) as error:
            _show_alert(self._groups_win or self, "Could not save groups", str(error))
            return False
        self._refresh()
        return True

    def commit_density(self, splits, duration, groups, targets, mode, *, start_ms=0):
        try:
            current = load_section_plan(self._folder)
            if current is not None:
                current = section_plan_at_start(current, start_ms)
            if current is None or current["splits_ms"] != splits or current["groups"] != groups:
                raise ValueError("Song divisions or groups changed. Reopen Set density target before saving.")
            save_division(self._folder, splits, duration, density_targets=targets,
                          density_group_mode=mode, start_ms=start_ms)
        except (OSError, ValueError) as error:
            _show_alert(self._density_win or self, "Could not save density targets", str(error))
            return False
        self._refresh()
        return True


class SongPartDivisionWindow(tk.Toplevel):
    """Edit a private draft of the song sections."""

    PX_PER_MS = .12
    TIMELINE_HEIGHT = 142
    # On Windows Mod1 (0x8) is Num Lock, not Alt.
    ALT_MASK = 0x20000 if os.name == "nt" else 0x0008
    RATES = ("25%", "50%", "75%", "100%")
    SNAP_OPTIONS = logic.SECTION_DIVISORS
    WINDOW_TITLE = "Set song sections"
    SCOPE_LABEL = "Entire mapset"
    DESCRIPTION = "Seek to a point in the song, then Split to start a new section."
    HELP_TEXT = ("Drag a split to snap it to the ticks · Alt-drag to move freely\n"
                 "Wheel: move cursor · Shift-wheel: scroll · Alt-wheel: zoom\n"
                 "Ctrl-wheel: snap · Tab / Shift-Tab: next / previous section\n"
                 "Right-click a split to delete it · Space to play / pause · ← → to step")

    def __init__(self, owner, timing_points, audio_path, duration_ms, splits, *, start_ms=None):
        super().__init__(owner)
        # Keep every Section Division dialog hidden while building
        # and positioning it, including update_idletasks in geometry helpers.
        self.withdraw()
        self.transient(owner.winfo_toplevel())
        self.owner = owner
        self.app = owner.app
        self.title(self.WINDOW_TITLE)
        self.configure(bg=FRONT_BG)
        self.timing_points = timing_points
        self.audio_path = audio_path
        self.duration_ms = duration_ms
        self.start_ms = section_start_ms(timing_points, duration_ms) if start_ms is None else start_ms
        self.splits = list(splits)
        self.cursor_ms = 0
        self.view_start = 0
        self.px_per_ms = self.PX_PER_MS
        self._drag_index = None
        self._player = None
        self._playing = False
        self._play_job = None
        self._closed = False
        self._preparing = False
        self._prepare_cancel = None
        self._rate_cache = PreparedAudioCache()
        self.snap_var = tk.StringVar(self, value="1/1")
        self.rate_var = tk.StringVar(self, value="100%")
        self.volume_var = tk.DoubleVar(self, value=70)
        self.time_var = tk.StringVar(self, value=_fmt_ms_timestamp(0))
        self.count_var = tk.StringVar(self)

        header = tk.Frame(self, bg=FRONT_BG)
        header.pack(fill="x", padx=24, pady=(20, 6))
        tk.Label(header, text=self.WINDOW_TITLE, bg=FRONT_BG, fg=FRONT_TEXT,
                 font=("Segoe UI", 18, "bold")).pack(side="left")
        info = InfoIcon(header, self.HELP_TEXT)
        info.configure(bg=FRONT_BG)
        info.pack(side="left", padx=(6, 0))
        tk.Label(header, text=self.SCOPE_LABEL, bg=LIGHT_ACCENT_SOFT, fg=LIGHT_ACCENT,
                 padx=10, pady=5, font=("Segoe UI", 10)).pack(side="right")
        tk.Label(self, text=self.DESCRIPTION,
                 bg=FRONT_BG, fg=FRONT_TEXT_MUTED, font=("Segoe UI", 11)).pack(
                     anchor="w", padx=24, pady=(0, 16))
        # Real frames own the editor's geometry. Embedding all controls as a
        # canvas window can leave them mapped but clipped by a stale card height.
        # The canvas here only paints the rounded border and never owns children.
        card = tk.Frame(self, bg=FRONT_BG)
        card.pack(fill="x", padx=24)
        border = tk.Canvas(card, bg=FRONT_BG, bd=0, highlightthickness=0)
        border.place(x=0, y=0, relwidth=1, relheight=1)
        body = tk.Frame(card, bg=FRONT_CARD_BG)
        body.pack(fill="x", padx=18, pady=(12, 14))

        def draw_border(event):
            border.delete("all")
            _draw_rounded_rect(border, 1, 1, event.width - 2, event.height - 1, 14,
                               fill=FRONT_CARD_BG, outline=FRONT_BORDER)

        card.bind("<Configure>", draw_border)
        summary = tk.Frame(body, bg=FRONT_CARD_BG)
        summary.pack(fill="x", pady=(0, 8))
        tk.Label(summary, textvariable=self.count_var, bg=FRONT_CARD_BG, fg=FRONT_TEXT,
                 font=("Segoe UI", 11, "bold")).pack(side="left")
        tk.Label(summary, textvariable=self.time_var, bg=FRONT_CARD_BG, fg=LIGHT_ACCENT,
                 font=("Consolas", 11)).pack(side="right")
        self.timeline = tk.Canvas(body, height=self.TIMELINE_HEIGHT, bg=FRONT_BG,
                                  highlightthickness=1, highlightbackground=FRONT_BORDER,
                                  cursor="crosshair", takefocus=1)
        self.timeline.pack(fill="x")
        self.scrollbar = AutoHideScrollbar(body, orient="horizontal", command=self._scroll,
                                           target=self.timeline, bg=FRONT_CARD_BG)
        self.scrollbar.pack(fill="x", pady=(4, 12))
        controls = tk.Frame(body, bg=FRONT_CARD_BG)
        controls.pack(fill="x")
        self.split_button = _make_accent_button(controls, "Split", self.split)
        self.split_button.pack(side="left", padx=(0, 20))
        self.play_button = _TransportButton(controls, "play", self.toggle_play,
                                            bg=FRONT_CARD_BG, fg=LIGHT_ACCENT)
        self.play_button.pack(side="left", padx=4)
        self.back_button = _TransportButton(controls, "back", lambda: self.step(-1),
                                             bg=FRONT_CARD_BG, fg=LIGHT_ACCENT)
        self.back_button.pack(side="left", padx=4)
        self.forward_button = _TransportButton(controls, "forward", lambda: self.step(1),
                                                bg=FRONT_CARD_BG, fg=LIGHT_ACCENT)
        self.forward_button.pack(side="left", padx=(4, 12))
        tk.Label(controls, text="Volume", bg=FRONT_CARD_BG, fg=FRONT_TEXT_MUTED,
                 font=("Segoe UI", 10)).pack(side="left")
        volume_style = "SectionVolume.Horizontal.TScale"
        ttk.Style(controls).configure(volume_style, background=FRONT_CARD_BG)
        self.volume_scale = ttk.Scale(controls, from_=0, to=100, variable=self.volume_var,
                                      command=self._volume_changed, length=90, style=volume_style)
        self.volume_scale.pack(side="left", padx=8)

        options = tk.Frame(body, bg=FRONT_CARD_BG)
        # Keep the snap selector above the timeline, where it cannot be
        # clipped by the transport/footer at larger display scaling.
        options.pack(fill="x", before=self.timeline, pady=(0, 12))
        for label, var, values in (("Rate", self.rate_var, self.RATES),
                                    ("Snap", self.snap_var, self.SNAP_OPTIONS)):
            tk.Label(options, text=label, bg=FRONT_CARD_BG, fg=FRONT_TEXT,
                     font=("Segoe UI", 10, "bold")).pack(side="left", padx=(0, 8))
            _make_ghost_button(options, "‹", lambda v=var, a=values: self._cycle(v, a, -1),
                               padx=9, pady=5).pack(side="left")
            picker = LightDropdown(options, var, values=values, width=6, page_bg=FRONT_CARD_BG)
            if label == "Snap":
                self.snap_dropdown = picker
            else:
                self.rate_dropdown = picker
            picker.pack(side="left", padx=4)
            _make_ghost_button(options, "›", lambda v=var, a=values: self._cycle(v, a, 1),
                               padx=9, pady=5).pack(side="left", padx=(0, 20))
        self._build_extra_controls(body)
        footer = tk.Frame(self, bg=FRONT_BG)
        footer.pack(side="bottom", before=header, fill="x", padx=24, pady=(0, 20))
        self.set_button = _make_accent_button(footer, "Set", self.commit)
        self.set_button.pack(side="right")
        _make_ghost_button(footer, "Cancel", self.close).pack(side="right", padx=(0, 8))
        self._build_footer_shortcut(footer)
        self.timeline.bind("<Configure>", lambda _e: self.redraw())
        self.timeline.bind("<Button-1>", self._press)
        self.timeline.bind("<B1-Motion>", self._motion)
        self.timeline.bind("<ButtonRelease-1>", self._release)
        self.timeline.bind("<Button-3>", self._context)
        self.timeline.bind("<MouseWheel>", self._wheel)
        self.timeline.bind("<Shift-MouseWheel>", self._pan_wheel)
        self.timeline.bind("<Alt-MouseWheel>", self._zoom_wheel)
        self.timeline.bind("<Control-MouseWheel>", self._snap_wheel)
        self.bind("<space>", self._space)
        self.bind("<Left>", lambda _e: self.step(-1))
        self.bind("<Right>", lambda _e: self.step(1))
        self.bind("<Tab>", lambda _e: self._jump_split(1))
        self.bind("<Shift-Tab>", lambda _e: self._jump_split(-1))
        self.bind("<Escape>", lambda _e: self.close())
        if os.name == "nt":
            # Stop bare Alt before Tk's global binding enters the Windows menu loop.
            for key in ("Alt_L", "Alt_R"):
                self.bind(f"<KeyPress-{key}>", lambda _e: "break")
                self.bind(f"<KeyRelease-{key}>", lambda _e: "break")
        self.bind("<Destroy>", self._destroyed, add="+")
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.snap_var.trace_add("write", lambda *_a: self.redraw())
        self.rate_var.trace_add("write", self._rate_changed)
        self.update_idletasks()
        # The gap above the footer also makes room for the taller Group button.
        height = self.winfo_reqheight() + 12
        _position_over_window(self, owner, width=920, height=height)
        self.minsize(740, height)
        self.redraw()

    def _build_extra_controls(self, body):
        """Optional native controls sharing the timeline and playback shell."""

    def _build_footer_shortcut(self, footer):
        self.group_sections_button = self._add_footer_shortcut(
            footer, SectionGroupsWindow.WINDOW_TITLE, lambda: self.commit(open_groups=True))

    def _add_footer_shortcut(self, footer, label, command):
        blue = "#3366cc"
        outline = tk.Frame(footer, bg=blue, padx=1, pady=1)
        outline.pack(side="left")
        button = _make_ghost_button(
            outline, label, command, bg=FRONT_CARD_BG, fg=blue, activeforeground=blue)
        button.pack()
        return button

    def _section_fill(self, index):
        return LIGHT_ACCENT_SOFT if index % 2 == 0 else "#f6f3ff"

    def _section_bounds(self):
        return [self.start_ms, *self.splits, self.duration_ms]

    def _section_index(self, time):
        return bisect.bisect_right(self.splits, time) if time >= self.start_ms else None

    @staticmethod
    def _cycle(var, values, direction):
        index = max(0, min(len(values) - 1, values.index(var.get()) + direction))
        var.set(values[index])

    def _visible_ms(self):
        return max(1, self.timeline.winfo_width() - 2) / self.px_per_ms

    def _x(self, time_ms):
        return (time_ms - self.view_start) * self.px_per_ms

    def _time_at(self, x, free=False):
        value = max(0, min(self.duration_ms, self.view_start + x / self.px_per_ms))
        if not free:
            value = logic.snap_section_time(value, self.timing_points, self.snap_var.get())
        return max(0, min(self.duration_ms, osu_parser.stable_round(value)))

    def redraw(self):
        canvas = self.timeline
        canvas.delete("all")
        visible = self._visible_ms()
        self.view_start = max(0, min(self.view_start, max(0, self.duration_ms - visible)))
        end = min(self.duration_ms, self.view_start + visible)
        height = self.TIMELINE_HEIGHT
        boundaries = self._section_bounds()
        first = max(0, bisect.bisect_right(boundaries, self.view_start) - 1)
        for index in range(first, len(boundaries) - 1):
            start, stop = boundaries[index:index + 2]
            if start > end:
                break
            left, right = max(0, self._x(start)), min(canvas.winfo_width(), self._x(stop))
            canvas.create_rectangle(left, 0, right, height,
                                    fill=self._section_fill(index), outline="")
            if right - left > 24:
                canvas.create_text(left + 12, 18, text=str(index + 1), anchor="nw",
                                   fill=FRONT_TEXT, font=("Segoe UI", 16, "bold"))
        # Coarsen only the drawing at extreme BPMs; snapping retains full precision.
        ticks = logic.section_grid_ticks(self.timing_points, self.snap_var.get(), self.view_start, end,
                                         min_spacing_ms=3 / self.px_per_ms)
        for tick, kind in ticks:
            x = self._x(tick)
            tick_height = {"bar": 66, "beat": 34, "subdivision": 20}[kind]
            canvas.create_line(x, height - tick_height, x, height,
                               fill="#a8abc9" if kind == "subdivision" else FRONT_TEXT,
                               width=2 if kind == "bar" else 1, tags=("grid", kind))
        for split in self.splits:
            x = self._x(split)
            if -8 <= x <= canvas.winfo_width() + 8:
                canvas.create_line(x, 0, x, height, fill=LIGHT_ACCENT, width=2)
                canvas.create_polygon(x - 5, 0, x + 5, 0, x, 8, fill=LIGHT_ACCENT)
                canvas.create_text(x + 7, 56, text=_fmt_ms_timestamp(split), anchor="nw",
                                   fill=LIGHT_ACCENT, font=("Segoe UI", 9), tags="split-label")
        self._draw_cursor()
        self.count_var.set(f"{len(self.splits) + 1} section{'s' if self.splits else ''}")
        self.scrollbar.set(self.view_start / self.duration_ms,
                           min(1, (self.view_start + visible) / self.duration_ms))

    def _draw_cursor(self):
        self.timeline.delete("cursor")
        x = self._x(self.cursor_ms)
        height = self.TIMELINE_HEIGHT
        self.timeline.create_line(x, 0, x, height, fill="#ec7388", width=2, tags="cursor")
        self.timeline.create_polygon(x - 5, height, x + 5, height, x, height - 8,
                                     fill="#ec7388", tags="cursor")
        self.time_var.set(_fmt_ms_timestamp(self.cursor_ms))

    def _set_cursor(self, value, seek=True):
        self.cursor_ms = max(0, min(self.duration_ms, value))
        visible = self._visible_ms()
        if not self.view_start <= self.cursor_ms <= self.view_start + visible * .92:
            self.view_start = max(0, self.cursor_ms - visible * .2)
            self.redraw()
        else:
            self._draw_cursor()
        if seek and self._player is not None:
            try:
                self._player.seek(self.cursor_ms)
            except Exception as error:
                self._playback_error(error)

    def _hit_split(self, x):
        return next((i for i, split in enumerate(self.splits) if abs(self._x(split) - x) <= 7), None)

    def _press(self, event):
        self.timeline.focus_set()
        self._drag_index = self._hit_split(event.x)
        if self._drag_index is None:
            self._set_cursor(self._time_at(event.x, bool(event.state & self.ALT_MASK)))

    def _motion(self, event):
        if self._drag_index is None:
            self._set_cursor(self._time_at(event.x, bool(event.state & self.ALT_MASK)))
            return
        index = self._drag_index
        # Keep section order stable and reject collisions instead of silently
        # merging two marks as they pass one another during a drag.
        if event.x < 15:
            self.view_start = max(0, self.view_start - 150)
        elif event.x > self.timeline.winfo_width() - 15:
            self.view_start += 150
        value = self._time_at(event.x, bool(event.state & self.ALT_MASK))
        lower = self.splits[index - 1] if index else max(0, self.start_ms)
        upper = self.splits[index + 1] if index + 1 < len(self.splits) else self.duration_ms
        if lower < value < upper:
            self.splits[index] = value
        self.redraw()

    def _release(self, _event):
        self._drag_index = None

    def _context(self, event):
        index = self._hit_split(event.x)
        if index is not None:
            value = self.splits[index]
            _show_light_context_menu(self, event.x_root, event.y_root,
                                      [("Delete split", lambda: self.delete_split(value), "#d65365")])

    def delete_split(self, value):
        if value in self.splits:
            self.splits.remove(value)
            self.redraw()

    def split(self):
        value = osu_parser.stable_round(self.cursor_ms)
        if (0 < value < self.duration_ms and self.start_ms < min(self.cursor_ms, value)
                and value not in self.splits):
            bisect.insort(self.splits, value)
            self.redraw()

    def step(self, direction):
        # Use the rendered grid's same timing anchors, including a BPM change
        # just ahead of the current cursor. Expand only as far as necessary.
        span = 1000
        while span < max(2000, self.duration_ms * 2):
            ticks = logic.section_grid_ticks(self.timing_points, self.snap_var.get(),
                                             max(0, self.cursor_ms - span),
                                             min(self.duration_ms, self.cursor_ms + span))
            candidates = [t for t, _ in ticks if (t - self.cursor_ms) * direction > .01]
            if candidates:
                self._set_cursor(min(candidates) if direction > 0 else max(candidates))
                return "break"
            span *= 2
        self._set_cursor(self.duration_ms if direction > 0 else 0)
        return "break"

    def _scroll(self, action, value, units=None):
        if action == "moveto":
            self.view_start = float(value) * self.duration_ms
        else:
            self.view_start += int(value) * self._visible_ms() * (.9 if units == "pages" else .1)
        self.redraw()

    def _wheel(self, event):
        if not event.delta:
            return "break"
        direction = -1 if event.delta > 0 else 1
        notches = max(1, abs(event.delta) // 120)
        for _ in range(notches):
            self.step(direction)
        self.scrollbar.reveal()
        return "break"

    def _pan_wheel(self, event):
        if event.delta:
            direction = -1 if event.delta > 0 else 1
            self._scroll("scroll", direction * max(1, abs(event.delta) // 120), "units")
            self.scrollbar.reveal()
        return "break"

    def _zoom_wheel(self, event):
        if event.delta:
            factor = 1.25 if event.delta > 0 else 1 / 1.25
            self._zoom(factor ** max(1, abs(event.delta) // 120))
            self.scrollbar.reveal()
        return "break"

    def _snap_wheel(self, event):
        if event.delta:
            direction = 1 if event.delta > 0 else -1
            notches = max(1, abs(event.delta) // 120)
            self._cycle(self.snap_var, self.SNAP_OPTIONS, direction * notches)
        return "break"

    def _jump_split(self, direction):
        starts = self._section_bounds()[:-1]
        if direction > 0:
            index = bisect.bisect_right(starts, self.cursor_ms)
            if index < len(starts):
                self._set_cursor(starts[index])
        else:
            # Include the first section's implicit start. Skip the section
            # containing the cursor, even when playback is midway through it.
            index = bisect.bisect_right(starts, self.cursor_ms) - 2
            if index >= 0:
                self._set_cursor(starts[index])
        return "break"

    def _zoom_floor(self):
        return .004

    def _zoom(self, factor):
        visible = self._visible_ms()
        anchor = (self.cursor_ms if self.view_start <= self.cursor_ms <= self.view_start + visible
                  else self.view_start + visible / 2)
        anchor_x = self._x(anchor)
        self.px_per_ms = max(self._zoom_floor(), min(4.0, self.px_per_ms * factor))
        self.view_start = anchor - anchor_x / self.px_per_ms
        self.redraw()

    def _space(self, _event):
        self.toggle_play()
        return "break"

    def _volume_changed(self, _value=None):
        if self._player is not None:
            try:
                self._player.set_volume(self.volume_var.get())
            except Exception as error:
                self._playback_error(error)

    def _rate_changed(self, *_args):
        resume = self._playing
        self._stop_player()
        if resume:
            self.toggle_play()

    def toggle_play(self):
        if self._playing:
            self._pause()
            return
        if self._preparing or self._closed:
            return
        rate = int(self.rate_var.get().rstrip("%")) / 100
        path = self._rate_cache.get(self.audio_path, rate)
        if path is None:
            self._prepare_audio(rate)
            return
        try:
            if self._player is None:
                self._player = BassPlayer(path, rate=rate, prepared_song=rate != 1)
            if self.cursor_ms >= self.duration_ms:
                self._set_cursor(0, seek=False)
            self._player.set_volume(self.volume_var.get())
            self._player.seek(self.cursor_ms)
            self._player.play()
            self._playing = True
            self.play_button.set_kind("pause")
            self._tick()
        except Exception as error:
            self._playback_error(error)

    def _prepare_audio(self, rate):
        if not logic.ffmpeg_available():
            _show_alert(self, "Playback rate", "Install FFmpeg through Settings for pitch-preserving slow playback.")
            return
        self._preparing = True

        # The shared progress popup belongs to the app, outside this modal's
        # widget subtree. Release the grab so its Cancel button can receive clicks.
        self.grab_release()

        def restore_grab():
            if not self._closed and self.grab_current() is None:
                self.lift()
                self.focus_force()
                self.grab_set()

        def ready(_path):
            self._preparing = False
            restore_grab()
            if not self._closed and rate == int(self.rate_var.get().rstrip("%")) / 100:
                self.toggle_play()

        def failed(message):
            self._preparing = False
            restore_grab()
            if not self._closed:
                _show_alert(self, "Playback rate", message)

        def cancelled():
            self._preparing = False
            restore_grab()

        def prepare(cancel):
            self._prepare_cancel = cancel
            if self._closed:
                cancel.set()
            return self._rate_cache.prepare(self.audio_path, rate, ffmpeg, cancel)

        ffmpeg = logic._resolve_binary("ffmpeg")
        self.app.run_cancellable_job(
            f"Preparing {int(rate * 100)}% playback…",
            prepare,
            on_success=ready, on_error=failed, on_cancel=cancelled,
            cancelled_toast="Playback preparation cancelled.")

    def _tick(self):
        self._play_job = None
        if not self._playing or self._closed:
            return
        try:
            self._set_cursor(self._player.get_time(), seek=False)
            if self._player.ended():
                self._pause()
            else:
                self._play_job = self.after(16, self._tick)
        except Exception as error:
            self._playback_error(error)

    def _pause(self):
        if self._player is not None:
            try:
                self._player.pause()
                self._set_cursor(self._player.get_time(), seek=False)
            except Exception as error:
                self._playback_error(error)
                return
        self._playing = False
        self.play_button.set_kind("play")
        if self._play_job is not None:
            self.after_cancel(self._play_job)
            self._play_job = None

    def _stop_player(self):
        self._playing = False
        if self._play_job is not None:
            self.after_cancel(self._play_job)
            self._play_job = None
        if self._player is not None:
            try:
                self._player.close()
            finally:
                self._player = None
        if not self._closed:
            self.play_button.set_kind("play")

    def _playback_error(self, error):
        self._stop_player()
        _show_alert(self, "Playback error", str(error))

    def commit(self, *, open_groups=False):
        if open_groups and not self.splits:
            _show_alert(self, SectionGroupsWindow.WINDOW_TITLE, "Set at least two song sections first.")
            return
        if self.owner.commit_division(self.splits, self.duration_ms, start_ms=self.start_ms):
            self.close()
            self.owner.notify_done("Song sections saved for the whole mapset.")
            if open_groups:
                self.owner.open_groups()

    def _destroyed(self, event):
        if event.widget is self:
            self._cleanup()

    def _cleanup(self):
        if self._closed:
            return
        self._closed = True
        if self._prepare_cancel is not None:
            self._prepare_cancel.set()
        self._stop_player()
        self._rate_cache.clear()

    def close(self):
        self._cleanup()
        self.destroy()


class SectionOverviewWindow(SongPartDivisionWindow):
    """Shared full-song view with group colors and locked division marks."""

    GROUP_FILLS = ("#e4edff", "#dcf4eb", "#fff0d6", "#f6e5fa", "#deeff4")
    GROUP_COLORS = ("#4670c8", "#258260", "#a77822", "#9456a3", "#327d94")

    def __init__(self, owner, timing_points, audio_path, duration_ms, splits, groups, *, start_ms=None):
        self.groups = [list(group) for group in groups]
        self._fit_overview = True
        super().__init__(owner, timing_points, audio_path, duration_ms, splits, start_ms=start_ms)

    def _build_footer_shortcut(self, footer):
        pass

    def _group_for_section(self, number):
        return next((index for index, group in enumerate(self.groups) if number in group), None)

    def _section_fill(self, index):
        group = self._group_for_section(index + 1)
        return (self.GROUP_FILLS[group % len(self.GROUP_FILLS)] if group is not None
                else super()._section_fill(index))

    def redraw(self):
        minimum = self._zoom_floor()
        if self._fit_overview or self.px_per_ms <= minimum:
            self.px_per_ms = minimum
            self.view_start = 0
            self._fit_overview = True
        super().redraw()
        # Full-song overview can put many boundaries only a few pixels apart.
        last_right = -10
        for item in self.timeline.find_withtag("split-label"):
            left, _top, right, _bottom = self.timeline.bbox(item)
            if left < last_right + 6 or right > self.timeline.winfo_width() - 4:
                self.timeline.delete(item)
            else:
                last_right = right

    def _context(self, _event):
        return "break"

    def split(self):
        pass

    def delete_split(self, _value):
        pass

    def _zoom_floor(self):
        return max(1, self.timeline.winfo_width() - 2) / self.duration_ms

    def _zoom(self, factor):
        self._fit_overview = False
        super()._zoom(factor)


class SectionGroupsWindow(SectionOverviewWindow):
    """Zoomable grouping timeline with immutable divisions and a private draft."""

    WINDOW_TITLE = "Group identical sections"
    DESCRIPTION = "Create a group, then click sections on the timeline to select or deselect them."
    HELP_TEXT = ("Alt-wheel: zoom · Shift-wheel: pan · Split marks are locked\n"
                 "A section belongs to one group · Set saves groups for the whole mapset")

    def __init__(self, owner, timing_points, audio_path, duration_ms, splits, groups):
        self.selected_sections = set()
        self._selecting = False
        self._editing_group = None
        super().__init__(owner, timing_points, audio_path, duration_ms, splits, groups)

    def _build_extra_controls(self, body):
        self.split_button.pack_forget()
        toolbar = tk.Frame(body, bg=FRONT_CARD_BG)
        toolbar.pack(fill="x", pady=(12, 8))
        self.create_group_button = _make_ghost_button(
            toolbar, "Create Group", self._toggle_selection,
            bg=FRONT_CARD_BG, highlightthickness=1, highlightbackground=FRONT_BORDER)
        self.create_group_button.pack(side="left")
        self.group_button = _make_accent_button(toolbar, "Group", self.apply_group)
        self.selection_var = tk.StringVar(self, value="")
        tk.Label(body, textvariable=self.selection_var, bg=FRONT_CARD_BG,
                 fg=FRONT_TEXT_MUTED, font=("Segoe UI", 10), anchor="w",
                 justify="left", wraplength=620, height=2).pack(fill="x", pady=(0, 6))

        listing = tk.Frame(body, bg=FRONT_CARD_BG)
        listing.pack(fill="x")
        self.group_list = tk.Canvas(listing, height=100, bg=FRONT_CARD_BG, bd=0,
                                    highlightthickness=0)
        self.group_scrollbar = AutoHideScrollbar(listing, command=self.group_list.yview,
                                                 target=self.group_list)
        self.group_scrollbar.pack(side="right", fill="y")
        self.group_list.configure(yscrollcommand=self.group_scrollbar.set)
        self.group_list.pack(side="left", fill="x", expand=True)
        self.group_list.bind("<Configure>", lambda _e: self._render_group_list())
        self.group_list.bind("<Button-1>", self._group_list_click)
        self.group_list.bind("<MouseWheel>", self._group_list_wheel)
        self._sync_selection()
        self._render_group_list()

    def _build_footer_shortcut(self, footer):
        self.song_sections_button = self._add_footer_shortcut(
            footer, SongPartDivisionWindow.WINDOW_TITLE, lambda: self.commit(open_division=True))

    def _section_fill(self, index):
        if index + 1 in self.selected_sections:
            return "#d8d2ff"
        return super()._section_fill(index)

    def redraw(self):
        super().redraw()
        bounds = self._section_bounds()
        for number in self.selected_sections:
            left, right = self._x(bounds[number - 1]), self._x(bounds[number])
            self.timeline.create_rectangle(left + 1, 1, max(left + 1, right - 1), 141,
                                            outline=LIGHT_ACCENT, width=2, tags="selected-section")
        self.timeline.tag_raise("cursor")

    def _press(self, event):
        self.timeline.focus_set()
        value = max(0, min(self.duration_ms, self.view_start + event.x / self.px_per_ms))
        if self._selecting:
            index = self._section_index(value)
            if index is None:
                return
            number = index + 1
            group = self._group_for_section(number)
            if group is not None and group != self._editing_group:
                self.selection_var.set(f"Section {number} is in Group {group + 1}. Use its gear to edit it.")
                return
            if number in self.selected_sections:
                self.selected_sections.remove(number)
            else:
                self.selected_sections.add(number)
            self._sync_selection()
            self.redraw()
        else:
            self._set_cursor(value)

    def _motion(self, _event):
        pass

    def _sync_selection(self):
        self.create_group_button.configure(text="Cancel selection" if self._selecting else "Create Group")
        self.group_button.configure(text="Update Group" if self._editing_group is not None else "Group")
        if self._selecting and len(self.selected_sections) >= 2:
            self.group_button.pack(side="right")
        else:
            self.group_button.pack_forget()
        if self._selecting:
            prefix = f"Editing Group {self._editing_group + 1}" if self._editing_group is not None else "New group"
            self.selection_var.set(f"{prefix} · {len(self.selected_sections)} selected · Select at least two sections")
        else:
            self.selection_var.set("Click Create Group, then click sections to select or deselect.")

    def _toggle_selection(self):
        self._selecting = not self._selecting
        self._editing_group = None
        self.selected_sections.clear()
        self._sync_selection()
        self.redraw()
        self._render_group_list()

    def apply_group(self):
        if not self._selecting or len(self.selected_sections) < 2:
            return
        groups = [list(group) for group in self.groups]
        if self._editing_group is None:
            groups.append(sorted(self.selected_sections))
        else:
            groups[self._editing_group] = sorted(self.selected_sections)
        try:
            self.groups = logic.normalize_section_groups(groups, len(self.splits) + 1)
        except ValueError as error:
            self.selection_var.set(str(error))
            return
        self._selecting = False
        self._editing_group = None
        self.selected_sections.clear()
        self._sync_selection()
        self._render_group_list()
        self.redraw()

    def edit_group(self, index):
        self._selecting = True
        self._editing_group = index
        self.selected_sections = set(self.groups[index])
        self._sync_selection()
        self._render_group_list()
        self.redraw()

    def delete_group(self, index):
        del self.groups[index]
        if self._editing_group == index:
            self._selecting = False
            self._editing_group = None
            self.selected_sections.clear()
        elif self._editing_group is not None and self._editing_group > index:
            self._editing_group -= 1
        self._sync_selection()
        self._render_group_list()
        self.redraw()

    def _render_group_list(self):
        canvas = self.group_list
        canvas.delete("all")
        width = max(200, canvas.winfo_width())
        self._group_rows = []
        y = 0
        if not self.groups:
            canvas.create_text(4, 12, text="No groups yet", anchor="nw",
                                fill=FRONT_TEXT_MUTED, font=("Segoe UI", 10))
            y = 40
        for index, group in enumerate(self.groups):
            label = f"Group {index + 1}: " + ", ".join(f"Section {number}" for number in group)
            item = canvas.create_text(20, y + 8, text=label, width=max(60, width - 110),
                                      anchor="nw", fill=FRONT_TEXT, font=("Segoe UI", 11))
            height = max(38, canvas.bbox(item)[3] - y + 8)
            if index == self._editing_group:
                tint = canvas.create_rectangle(0, y, width, y + height,
                                                fill=LIGHT_ACCENT_SOFT, outline="")
                canvas.tag_lower(tint)
            center = y + height / 2
            color = self.GROUP_COLORS[index % len(self.GROUP_COLORS)]
            canvas.create_oval(3, center - 4, 11, center + 4, fill=color, outline="")
            canvas.create_text(width - 57, center, text="⚙", fill=LIGHT_ACCENT,
                                font=("Segoe UI Symbol", 16))
            canvas.create_text(width - 23, center, text="×", fill="#d65365",
                                font=("Segoe UI", 18))
            self._group_rows.append((y, y + height))
            y += height
        # A shorter scroll region lets Tk move the rows within the empty space.
        canvas.configure(scrollregion=(0, 0, width, max(y, canvas.winfo_height())))

    def _group_list_click(self, event):
        y = self.group_list.canvasy(event.y)
        for index, (top, bottom) in enumerate(self._group_rows):
            if top <= y < bottom:
                if event.x >= self.group_list.winfo_width() - 40:
                    self.delete_group(index)
                elif event.x >= self.group_list.winfo_width() - 78:
                    self.edit_group(index)
                break

    def _group_list_wheel(self, event):
        if event.delta and self.group_scrollbar.can_scroll:
            self.group_list.yview_scroll(-1 if event.delta > 0 else 1, "units")
            self.group_scrollbar.reveal()
        return "break"

    def commit(self, *, open_division=False):
        if self._selecting:
            self.selection_var.set("Finish with Group / Update Group, or cancel the selection before saving.")
            return
        if self.owner.commit_groups(self.splits, self.duration_ms, self.groups, start_ms=self.start_ms):
            self.close()
            self.owner.notify_done("Section groups saved for the whole mapset.")
            if open_division:
                self.owner.open_division()


class SectionDensityWindow(SectionOverviewWindow):
    """Draggable intensity targets on the shared section/playback timeline."""

    WINDOW_TITLE = "Set density target"
    DESCRIPTION = "Drag each gray line up or down to set its section’s intended intensity (0–100)."
    HELP_TEXT = ("Group copy: use the same intensity · Group progression: later sections never decrease\n"
                 "Wheel: move cursor · Shift-wheel: pan · Alt-wheel: zoom · Ctrl-wheel: snap\n"
                 "Tab / Shift-Tab: next / previous section · Space: play / pause · ← →: step\n"
                 "Split marks are locked · Set saves targets for the whole mapset")
    TIMELINE_HEIGHT = 220
    TARGET_TOP = 78
    TARGET_BOTTOM = 194
    TARGET_COLOR = "#858995"

    def __init__(self, owner, timing_points, audio_path, duration_ms, splits, groups,
                 targets=None, group_mode="copy"):
        self.targets = logic.normalize_density_targets(
            [50] * (len(splits) + 1) if targets is None else targets, len(splits) + 1)
        self._initial_group_mode = group_mode
        self._density_drag = None
        super().__init__(owner, timing_points, audio_path, duration_ms, splits, groups)
        self.timeline.bind("<Motion>", self._hover_target)
        self.timeline.bind("<Leave>", lambda _e: self.timeline.configure(cursor="crosshair"))

    def _build_extra_controls(self, body):
        self.split_button.pack_forget()
        modes = tk.Frame(body, bg=FRONT_CARD_BG)
        modes.pack(fill="x", pady=(16, 4))
        self.group_mode_var = tk.StringVar(self, value=self._initial_group_mode)
        self.copy_radio = LightRadiobutton(modes, "Group copy", self.group_mode_var, "copy",
                                           command=self._group_mode_changed)
        self.copy_radio.pack(side="left", padx=(0, 24))
        self.progression_radio = LightRadiobutton(
            modes, "Group progression", self.group_mode_var, "progression",
            command=self._group_mode_changed)
        self.progression_radio.pack(side="left")
        self.target_status_var = tk.StringVar(self, value="Intensity: 0–100 · New sections start at 50")
        tk.Label(body, textvariable=self.target_status_var, bg=FRONT_CARD_BG,
                 fg=FRONT_TEXT_MUTED, font=("Segoe UI", 10), anchor="w").pack(
                     fill="x", pady=(6, 0))

    def _group_mode_changed(self):
        self._density_drag = None
        if self.group_mode_var.get() == "progression":
            for group in self.groups:
                self.targets = logic.update_density_target(
                    self.targets, self.groups, group[0], self.targets[group[0] - 1], "progression")
            self.redraw()

    def _target_y(self, value):
        return self.TARGET_BOTTOM - value / 100 * (self.TARGET_BOTTOM - self.TARGET_TOP)

    def _target_at(self, x, y):
        time = self.view_start + x / self.px_per_ms
        if not 0 <= x <= self.timeline.winfo_width() or not 0 <= time <= self.duration_ms:
            return None
        index = self._section_index(time)
        return index if index is not None and abs(y - self._target_y(self.targets[index])) <= 8 else None

    def redraw(self):
        super().redraw()
        bounds = self._section_bounds()
        width = self.timeline.winfo_width()
        first = max(0, bisect.bisect_right(bounds, self.view_start) - 1)
        for index in range(first, len(self.targets)):
            left, right = max(1, self._x(bounds[index])), min(width - 1, self._x(bounds[index + 1]))
            if left >= width:
                break
            if right <= left:
                continue
            value = self.targets[index]
            y = self._target_y(value)
            self.timeline.create_line(left, y, right, y, fill=self.TARGET_COLOR, width=1,
                                      tags=("density-target", f"density-{index + 1}"))
            if right - left > 32:
                self.timeline.create_text(right - 6, y - 4, text=f"{value:g}", anchor="se",
                                          fill="#606570", font=("Segoe UI", 10), tags="density-value")
        self.timeline.tag_raise("cursor")

    def _hover_target(self, event):
        hit = self._density_drag is not None or self._target_at(event.x, event.y) is not None
        self.timeline.configure(cursor="sb_v_double_arrow" if hit else "crosshair")

    def _press(self, event):
        self.timeline.focus_set()
        self._density_drag = None
        index = self._target_at(event.x, event.y)
        if index is not None:
            # Keep the initial grab offset and values so reversing a drag can
            # restore other group members rather than accumulating clamps.
            self._density_drag = (index, event.y - self._target_y(self.targets[index]), list(self.targets))
            self.target_status_var.set(f"Section {index + 1} · Intensity {self.targets[index]:g}")
            self.timeline.configure(cursor="sb_v_double_arrow")
        else:
            self._set_cursor(self._time_at(event.x, bool(event.state & self.ALT_MASK)))

    def _motion(self, event):
        if self._density_drag is None:
            self._set_cursor(self._time_at(event.x, bool(event.state & self.ALT_MASK)))
            return
        index, offset, original = self._density_drag
        value = osu_parser.stable_round(100 * (self.TARGET_BOTTOM - event.y + offset)
                                         / (self.TARGET_BOTTOM - self.TARGET_TOP))
        self.targets = logic.update_density_target(original, self.groups, index + 1,
                                                    max(0, min(100, value)), self.group_mode_var.get())
        self.target_status_var.set(f"Section {index + 1} · Intensity {self.targets[index]:g}")
        self.redraw()

    def _release(self, event):
        self._density_drag = None
        if event is not None:
            self._hover_target(event)

    def commit(self):
        if self.owner.commit_density(self.splits, self.duration_ms, self.groups,
                                     self.targets, self.group_mode_var.get(), start_ms=self.start_ms):
            self.close()
            self.owner.notify_done("Density targets saved for the whole mapset.")
