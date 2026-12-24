"""Timing UI components."""

import math
import os
import sys
import tempfile
import threading
import time
import wave
from array import array
from bisect import bisect_right
from fractions import Fraction
import tkinter as tk
from tkinter.font import Font
from tkinter import ttk
import osu_parser
import tools_logic as logic
from scrollbars import AutoHideScrollbar
from bass_audio import BassPlayer
from playback_audio import PreparedAudioCache
from .base import (
    BaseToolFrame,
    DiffCheckList,
)
from .dialogs import (
    _ask_choice_dialog,
    _confirm_partial_diff_apply,
    _show_alert,
)
from .inputs import (
    _fmt_ms_timestamp,
    _parse_ms_timestamp,
    _scale_value_at_x,
)
from .theme import (
    FRONT_BG,
    FRONT_BORDER,
    FRONT_TEXT,
    FRONT_TEXT_MUTED,
    LIGHT_ACCENT,
    LIGHT_ACCENT_SOFT,
)
from .timing_controls import (
    TimingOffsetControls,
)
from .widgets import (
    InfoIcon,
    LightCheckbox,
    LightDropdown,
    LightSpinner,
    LightSwitch,
    _TransportButton,
    _add_hover_tooltip,
    _draw_rounded_rect,
    _make_accent_button,
    _make_ghost_button,
    _render_checkbox_icon,
    _style_light_body,
)


# =============================================================================
class TimingEditorFrame(BaseToolFrame):
    """"Offset/Timing Editor" sidebar tool — a per-red-line timing editor with a
    scrollable/zoomable timeline and a song waveform strip underneath.

    Table: one row per red line — a selection checkbox (bulk edit / Delete),
    editable BPM / Offset, Change (Δoffset ±1ms, ΔBPM ±0.1) columns kept
    in sync two ways (edit either side), plus BL (omit first barline)
    and Time sig. Tick some Sel boxes
    and a red "Delete selected" button (also the Del key) removes those
    red lines.

    Timeline: red lines drawn from the current edited values with a live
    beat grid at the chosen divisor; barlines shown as thick black bars;
    drag a red line to snap it, left-drag empty space to scroll, wheel =
    scroll by one tick, Alt+wheel = zoom, Ctrl+wheel = change divisor.
    "+ Add new redline" drops an editable red line at the cursor.

    Apply retimes every ticked difficulty (this tool's own "Apply to"
    list). By default it only rewrites the red lines and leaves notes and
    green lines untouched. Ticking "Resnap notes and equalise SV"
    (experimental, off by default) restores the old behaviour: hit objects
    / green lines moved to the same beat position in their new section and
    green line SV compensated for the BPM change — see
    tools_logic.retime_beatmap. Reads the red lines from the first
    difficulty in the folder; rebuilds on every map change (on_map_changed)
    and whenever the tab is shown (on_shown)."""

    # "None" = barlines only (no beat grid); its "tick" for scrolling/
    # snapping is a whole bar. Otherwise the value is the beat subdivision.
    DIVISOR_OPTIONS = ["None", "1/1", "1/2", "1/3", "1/4", "1/6", "1/8", "1/12"]
    DIVISOR_DENOMS = {"1/1": 1, "1/2": 2, "1/3": 3, "1/4": 4, "1/6": 6, "1/8": 8, "1/12": 12}
    PLAYBACK_RATE_OPTIONS = ("25%", "50%", "75%", "100%")

    TIMELINE_H = 120
    WAVE_H = 66
    LEFT_PAD = 8
    BUCKETS_PER_SEC = 200
    TABLE_COLS = 7
    CURSOR_FRAC = 0.30           # the fixed "current time" line sits this far from the left
    # Tk/canvas work at 240fps saturated the event loop and made the apparent
    # scroll rate uneven. BASS schedules song and clicks together, so visual
    # rendering can use a stable 60fps cadence without affecting click timing.
    PLAY_TICK_MS = 16
    # Framerate-independent smoothing toward the native output position.
    PLAYHEAD_SMOOTH_TAU = 0.75

    # osu!lazer shifts its editor waveform visual by +20ms
    # (Editor.WAVEFORM_VISUAL_OFFSET, Editor.cs) — "osu! beatmaps have an
    # assumption of full system latency baked in" (stable platform offset +
    # hardware playback latency + historically tweaked universal offsets).
    # lazer's Timeline.cs applies it as `waveform.X = -(20 / trackLength)`,
    # i.e. the grid position for time t lines up with audio content at file
    # time t+20ms. We match that: the peak drawn under grid time t is
    # sampled 20ms later in the file.
    WAVEFORM_VISUAL_OFFSET_MS = 20.0

    TICK_STYLES = {2: ("#e8462e", 34), 4: ("#4a90d9", 27),
                   8: ("#d4b106", 19), 12: ("#999999", 15)}

    ROW_COLS = ("sel_chk", "nbpm_spin", "noff_spin", "doff_spin", "dbpm_spin",
                 "bl_chk", "ts_spin")   # grid column order within a row frame
    EDIT_COLS = (1, 2, 3, 4, 6)

    def __init__(self, master, app):
        super().__init__(master, app)
        _style_light_body(self)

        self.rows = []
        self._updating = False
        # undo/redo of the table state (offsets/BPM/BL/Time-sig/added &
        # deleted rows). A "state" is the tuple from _capture_state; edits
        # are coalesced (debounced ~450ms) into one undo step via
        # _schedule_commit. Selection (the Sel checkboxes) is transient UI
        # state, not tracked in undo history.
        self._undo_stack = []
        self._redo_stack = []
        self._committed_state = None
        self._initial_state = None    # the map's state at load — target of "Revert all"
        self._commit_job = None
        self._restoring = False
        self._drag_red = None
        self._drag_x0 = 0
        self._drag_cursor0 = 0.0
        self._drag_moved = False
        self._suppress_release = False
        self._loaded_src = None      # (folder, filename) the table was last built from
        self._wave_token = 0         # bumps per map change, so a stale decode result is ignored
        self._peaks = None
        self._audio_duration_ms = 0.0
        self._bucket_ms = 1000.0 / self.BUCKETS_PER_SEC
        self._wave_msg = "Loading waveform..."
        self._wave_mode = "amplitude"   # or "onset" — toggled by double-clicking the waveform
        self._onsets = None             # cached onset bucket indices (lazy)

        # BASS audio playback — the timeline follows the shared output clock.
        self._player = None
        self._playing = False
        self._play_after = None
        # Interpolate between output-clock samples at the selected media rate.
        self._play_anchor_ms = 0.0
        self._play_anchor_wall = 0.0
        self._play_last_frame_wall = 0.0
        self._play_aux_ui_wall = 0.0
        self._play_floor_ms = 0.0     # last explicit seek target — est never dips below it
        self._seek_job = None         # debounce: pending after() id for a coalesced seek
        self._pending_seek_ms = None
        self._play_volume = 40        # song gain only, before the shared mixer
        self._playback_rate = 1.0
        self._rate_audio_cache = PreparedAudioCache()
        self._rate_prepare_token = None
        self._alt_menu_bindings = {}
        self.bind("<Destroy>", self._on_playback_destroy, add="+")
        self.playback_rate_var = tk.StringVar(value="100%")
        self.playback_rate_var.trace_add("write", self._on_playback_rate_changed)
        # Stretch only the song, then mix rate-spaced, original-sounding clicks.
        self.metronome_var = tk.BooleanVar(value=True)
        self._metro_track_path = None
        self._metro_track_signature = None
        self._tick1_path, self._tick2_path = self._resolve_metro_sounds()
        # smooth-scroll state: a full render covers the visible range plus a
        # margin and tags its items "scroll"; during playback we just
        # canvas.move() those by the frame's delta and only re-render fully
        # once the view has panned past the rendered margin.
        self._rendered_lo = 0.0
        self._rendered_hi = 0.0
        self._panned_cursor = 0.0
        self._cursor_text_id = None

        # The "current time" line is pinned at CURSOR_FRAC across the
        # timeline; cursor_ms is the primary state and every scroll moves
        # it — the visible window (_view_start) is always derived from it.
        self.px_per_ms = 0.15
        self.cursor_ms = 0.0
        self.divisor_var = tk.StringVar(value="1/1")
        self.divisor_var.trace_add("write", lambda *_a: self._redraw_timeline())
        # extend the timeline's barlines down into the waveform / onset strip
        self.wave_barlines_var = tk.BooleanVar(value=True)
        # when set, the mouse can only seek on the timeline/waveform — red-line
        # drag-to-move is disabled (see _tl_press)
        self.timeline_locked_var = tk.BooleanVar(value=False)
        # Uniform offset edits move the notes too by default. Timing edits
        # refresh this default; the checkbox can still be overridden manually.
        self.resnap_equalise_var = tk.BooleanVar(value=True)

        body = self.body

        # ---- header ----
        head = tk.Frame(body, bg=FRONT_BG)
        head.pack(fill="x", padx=24, pady=(20, 4))
        tk.Label(head, text="Offset/Timing Editor", bg=FRONT_BG, fg=FRONT_TEXT,
                 font=("Segoe UI", 20, "bold")).pack(side="left")
        _hinfo = InfoIcon(head, "Time and refine the timing of the map with waveform. "
                        "THIS FEATURE IS EXPERIMENTAL!")
        _hinfo.configure(bg=FRONT_BG)
        _hinfo.pack(side="left", padx=(6, 0))

        self.advanced_timing_var = tk.BooleanVar(value=False)
        self._timing_mode_advanced = False
        self._advanced_offset_delta = 0
        mode_row = tk.Frame(body, bg=FRONT_BG)
        mode_row.pack(fill="x", padx=24, pady=(6, 8))
        mode_toggle = tk.Frame(mode_row, bg=FRONT_BG)
        mode_toggle.pack(side="right")
        tk.Label(mode_toggle, text="Advanced Timing Mode", bg=FRONT_BG,
                 fg=FRONT_TEXT_MUTED, font=("Segoe UI", 9)).pack(side="left", padx=(0, 8))
        self.advanced_timing_switch = LightSwitch(
            mode_toggle, self.advanced_timing_var, command=self._sync_timing_mode)
        self.advanced_timing_switch.pack(side="left")
        self.timing_controls = tk.Frame(body, bg=FRONT_BG)
        self.timing_controls.pack(fill="x")
        self.offset_controls = TimingOffsetControls(
            self.timing_controls, app, on_change=self._on_offset_preview_changed)
        self.advanced_controls = tk.Frame(self.timing_controls, bg=FRONT_BG)

        # ---- input validators (reject anything that isn't a number;
        #      offset fields additionally allow ':' for mm:ss:mmm) ----
        self._vc_uint = (self.register(lambda P: P == "" or P.isdigit()), "%P")
        self._vc_sint = (self.register(self._valid_sint), "%P")
        self._vc_snum = (self.register(self._valid_snum), "%P")
        self._vc_offset = (self.register(self._valid_offset), "%P")

        # ---- table (scrollable both ways, frozen header) ----
        # tbl_wrap is a 2x5 grid: the header canvas and body canvas share
        # column 0 (so they are EXACTLY the same width — that's what keeps
        # their columns aligned while scrolled sideways), the vertical
        # scrollbar spans column 1, followed by horizontal scroll and resize rows.
        tbl_wrap = tk.Frame(self.advanced_controls, bg=FRONT_BG, highlightthickness=1,
                             highlightbackground=FRONT_BORDER, highlightcolor=FRONT_BORDER)
        tbl_wrap.pack(fill="x", padx=24, pady=(8, 6))
        tbl_wrap.grid_columnconfigure(0, weight=1)
        tbl_wrap.grid_rowconfigure(2, weight=1)

        self.hdr_canvas = tk.Canvas(tbl_wrap, bg=FRONT_BG, highlightthickness=0, height=26)
        self.hdr_canvas.grid(row=0, column=0, sticky="ew")
        self.hdr_frame = tk.Frame(self.hdr_canvas, bg=FRONT_BG)
        self.hdr_canvas.create_window((0, 0), window=self.hdr_frame, anchor="nw")
        headers = ["Sel", "BPM", "Offset", "Δ Offset", "Δ BPM", "Omit BL", "Time sig"]
        for col, txt in enumerate(headers):
            if col == 0:
                self.select_all_var = tk.BooleanVar(value=False)
                self.select_all_chk = LightCheckbox(
                    self.hdr_frame, "", self.select_all_var, bg=FRONT_BG,
                    command=self._toggle_select_all)
                self.select_all_chk.grid(row=0, column=0, padx=6, pady=(6, 4))
                _add_hover_tooltip(self.select_all_chk.icon, "Select / deselect all timing points")
                continue
            tk.Label(self.hdr_frame, text=txt, bg=FRONT_BG, fg=FRONT_TEXT_MUTED,
                     font=("Segoe UI", 9, "bold")).grid(row=0, column=col, padx=6, pady=(6, 4))
        tk.Frame(tbl_wrap, bg=FRONT_BORDER, height=1).grid(row=1, column=0, sticky="ew")

        self.table_canvas = tk.Canvas(tbl_wrap, bg=FRONT_BG, highlightthickness=0, height=180,
                                      yscrollincrement=1, takefocus=1)
        self.table_canvas.grid(row=2, column=0, sticky="nsew")
        tbl_scroll = AutoHideScrollbar(tbl_wrap, command=self._table_yview, target=self.table_canvas)
        tbl_scroll.grid(row=0, column=1, rowspan=3, sticky="ns")
        x_scroll = AutoHideScrollbar(tbl_wrap, orient="horizontal", command=self._table_xview, target=self.table_canvas)
        x_scroll.grid(row=3, column=0, sticky="ew")
        self.table_canvas.configure(yscrollcommand=tbl_scroll.set, xscrollcommand=x_scroll.set)
        self._table_display_rows = []
        self._table_edit_row = None
        self._table_mouse_entry = None
        self._table_hover_row = None
        self._table_font = Font(self, font=("Segoe UI", 11))
        self.table_resize_handle = tk.Canvas(
            tbl_wrap, height=10, bg=FRONT_BG, highlightthickness=0,
            cursor="sb_v_double_arrow")
        self.table_resize_handle.grid(row=4, column=0, columnspan=2, sticky="ew")
        self.table_resize_handle.bind("<Configure>", self._draw_table_resize_handle)
        self.table_resize_handle.bind("<Button-1>", self._start_table_resize)
        self.table_resize_handle.bind("<B1-Motion>", self._resize_table)
        self.table_resize_handle.bind("<ButtonRelease-1>", self._finish_table_resize)
        self._table_resize_start = None
        self._table_resize_guide = tk.Frame(self.advanced_controls, bg=LIGHT_ACCENT, height=2)
        self.empty_lbl = tk.Label(self.table_canvas, text="No map loaded.",
                                   bg=FRONT_BG, fg=FRONT_TEXT_MUTED, font=("Segoe UI", 10))
        self._empty_table_item = self.table_canvas.create_window(
            10, 10, window=self.empty_lbl, anchor="nw")
        self._bind_table_wheel(tbl_wrap)
        self.table_canvas.bind("<Configure>", lambda _e: self._draw_table_rows())
        self.table_canvas.bind("<Button-1>", self._table_click)
        self.table_canvas.bind("<B1-Motion>", lambda e: self._forward_table_pointer(e, "<B1-Motion>"))
        self.table_canvas.bind("<ButtonRelease-1>", self._release_table_pointer)
        self.table_canvas.bind("<Motion>", self._table_motion)
        self.table_canvas.bind("<Leave>", lambda _e: self._set_table_hover(None))
        self.table_canvas.bind("<<TraverseIn>>", self._focus_first_table_field)

        self.add_row = add_row = tk.Frame(self.advanced_controls, bg=FRONT_BG)
        add_row.pack(fill="x", padx=24, pady=(0, 6))
        _make_ghost_button(add_row, "+ Add new redline", self._add_redline).pack(side="left")
        self.revert_btn = _make_ghost_button(add_row, "⟲ Revert all", self._revert)
        self.revert_btn.configure(fg="#d32f2f", activeforeground="#b71c1c",
                                   bg="#fdecec", activebackground="#fbdcdc")
        self.revert_btn.pack(side="left", padx=(10, 0))
        self.redo_btn = _make_ghost_button(add_row, "↷ Redo", self._redo)
        self.redo_btn.pack(side="right")
        self.undo_btn = _make_ghost_button(add_row, "↶ Undo", self._undo)
        self.undo_btn.pack(side="right", padx=(0, 6))
        # shown (pack) only while >=1 timing point is selected — sits next to Undo
        self.del_sel_btn = _make_ghost_button(add_row, "Delete selected", self._delete_selected)
        self.del_sel_btn.configure(fg="#d32f2f", activeforeground="#b71c1c",
                                    bg="#fdecec", activebackground="#fbdcdc")

        self._sync_delete_button()

        resnap_row = tk.Frame(self.advanced_controls, bg=FRONT_BG)
        resnap_row.pack(fill="x", padx=24, pady=(0, 12))
        LightCheckbox(resnap_row, "Resnap notes and compensate SV",
                       self.resnap_equalise_var, bg=FRONT_BG).pack(side="left")
        InfoIcon(resnap_row,
                 "EXPERIMENTAL! Works best on single BPM, and/or double/half BPM "
                 "change. May not work well with multiple timing points. "
                 "Automatically checked when all redlines have the same offset change "
                 "and no BPM change. Offset-only edits move notes by that same amount.").pack(side="left", padx=(6, 0))

        # ---- timeline nav + divisor selector ----
        div_row = tk.Frame(body, bg=FRONT_BG)
        div_row.pack(fill="x", padx=24, pady=(2, 2))
        transport_row = tk.Frame(div_row, bg=FRONT_BG)
        transport_row.grid(row=0, column=0, sticky="w")
        self.play_btn = _TransportButton(transport_row, "play", self._toggle_play,
                                         fg=LIGHT_ACCENT)
        self.play_btn.pack(side="left", padx=4)
        _TransportButton(transport_row, "back", lambda: self._step_cursor(-1),
                         fg=LIGHT_ACCENT).pack(side="left", padx=4)
        _TransportButton(transport_row, "forward", lambda: self._step_cursor(1),
                         fg=LIGHT_ACCENT).pack(side="left", padx=4)
        copy_timestamp = _make_ghost_button(transport_row, "Copy timestamp", self._copy_current_timestamp,
                                            font=("Segoe UI", 9, "bold"), padx=8, pady=3)
        copy_timestamp.pack(side="left", padx=(4, 8))
        _add_hover_tooltip(copy_timestamp, "Copy current timestamp")

        snap_row = tk.Frame(div_row, bg=FRONT_BG)
        snap_row.grid(row=0, column=2, sticky="e")
        _make_ghost_button(snap_row, "›", lambda: self._step_divisor(1), width=2,
                            padx=8, pady=3).pack(side="right")
        LightDropdown(snap_row, self.divisor_var, values=self.DIVISOR_OPTIONS, width=5,
                       page_bg=FRONT_BG).pack(side="right", padx=4)
        _make_ghost_button(snap_row, "‹", lambda: self._step_divisor(-1), width=2,
                            padx=8, pady=3).pack(side="right")
        tk.Label(snap_row, text="Snap:", bg=FRONT_BG, fg=FRONT_TEXT_MUTED,
                 font=("Segoe UI", 9)).pack(side="right", padx=(0, 4))

        playback_row = tk.Frame(div_row, bg=FRONT_BG)
        playback_row.grid(row=0, column=1, sticky="e")
        div_row.columnconfigure(1, weight=1)
        rate_row = tk.Frame(playback_row, bg=FRONT_BG)
        rate_row.pack(side="right", padx=(0, 12))
        tk.Label(rate_row, text="Rate:", bg=FRONT_BG, fg=FRONT_TEXT_MUTED,
                 font=("Segoe UI", 9)).pack(side="left", padx=(0, 4))
        _make_ghost_button(rate_row, "‹", lambda: self._step_playback_rate(-1),
                           width=2, padx=8, pady=3).pack(side="left")
        LightDropdown(rate_row, self.playback_rate_var, values=self.PLAYBACK_RATE_OPTIONS,
                      width=5, page_bg=FRONT_BG).pack(side="left", padx=4)
        _make_ghost_button(rate_row, "›", lambda: self._step_playback_rate(1),
                           width=2, padx=8, pady=3).pack(side="left")
        # audio playback volume — sits just left of the rate controls
        ttk.Style().configure("Light.Horizontal.TScale", background=FRONT_BG,
                               troughcolor=FRONT_BORDER)
        self.play_volume_scale = ttk.Scale(playback_row, from_=0, to=100, orient="horizontal",
                                            length=90, style="Light.Horizontal.TScale",
                                            command=self._on_play_volume_change)
        self.play_volume_scale.set(self._play_volume)
        self.play_volume_scale.pack(side="right", padx=(0, 12))
        self.play_volume_scale.bind("<Button-1>", self._on_play_volume_click)
        self.play_volume_scale.bind("<B1-Motion>", self._on_play_volume_click)
        _add_hover_tooltip(self.play_volume_scale, "Song volume")
        tk.Label(playback_row, text="🔊", bg=FRONT_BG, fg=FRONT_TEXT_MUTED,
                 font=("Segoe UI", 10)).pack(side="right", padx=(0, 3))

        def layout_controls(event):
            transport_and_snap = transport_row.winfo_reqwidth() + snap_row.winfo_reqwidth()
            snap_on_top = event.width >= transport_and_snap
            if snap_on_top:
                snap_row.grid(row=0, column=2, columnspan=1)
            else:
                snap_row.grid(row=1, column=0, columnspan=3)
            if event.width >= transport_and_snap + playback_row.winfo_reqwidth():
                playback_row.grid(row=0, column=1, columnspan=1)
            else:
                playback_row.grid(row=1 if snap_on_top else 2, column=0, columnspan=3)

        div_row.bind("<Configure>", layout_controls)

        # ---- timeline + waveform ----
        # highlightcolor pinned to highlightbackground so the 1px border
        # doesn't switch to a black/blue focus ring when the panel is clicked
        # (the timeline still needs takefocus=1 for its arrow-key handling).
        # One drawing surface gives the grid and waveform a single repaint.
        # Separate native canvas windows can present different playback frames.
        self.timeline = tk.Canvas(body, height=self.TIMELINE_H + self.WAVE_H, bg="white",
                                   highlightthickness=1, highlightbackground=FRONT_BORDER,
                                   highlightcolor=FRONT_BORDER)
        self.timeline.pack(fill="x", padx=24, pady=(2, 2))
        self.wave = self.timeline
        self._drag_in_wave = False
        self.seek_scroll = AutoHideScrollbar(body, orient="horizontal", command=self._seek_scroll, target=self.timeline, bg=FRONT_BG)
        self.seek_scroll.pack(fill="x", padx=24, pady=(0, 4))
        self.seek_scroll.set(0.0, 1.0)
        wf_opts = tk.Frame(body, bg=FRONT_BG)
        wf_opts.pack(fill="x", padx=24, pady=(0, 8))
        LightCheckbox(wf_opts, "Display barlines in waveform view", self.wave_barlines_var,
                       bg=FRONT_BG, font=("Segoe UI", 9),
                       command=self._redraw_timeline).pack(side="left")
        LightCheckbox(wf_opts, "Lock timeline", self.timeline_locked_var,
                       bg=FRONT_BG, font=("Segoe UI", 9),
                       command=self._redraw_timeline).pack(side="right")
        LightCheckbox(wf_opts, "Metronome", self.metronome_var, bg=FRONT_BG,
                       font=("Segoe UI", 9),
                       command=self._on_metronome_toggle).pack(side="left", expand=True)

        # Both bands share one canvas and time transform. Wheel + press + drag
        # work in either band (waveform drags also scroll the current-time
        # line). Route release by the band where the press began: a
        # plain click on the *timeline* seeks to that point, a plain click on
        # the *waveform* does nothing (only a drag seeks there) — double-click
        # the waveform to toggle amplitude/onset view instead.
        for c in (self.timeline,):
            c.bind("<Configure>", lambda _e: self._redraw_timeline())
            c.bind("<MouseWheel>", self._tl_wheel)
            c.bind("<Alt-MouseWheel>", self._tl_wheel_alt)
            c.bind("<Control-MouseWheel>", self._tl_wheel_ctrl)
            c.bind("<Button-4>", lambda e: self._tl_wheel_like(e, 1))
            c.bind("<Button-5>", lambda e: self._tl_wheel_like(e, -1))
            c.bind("<Button-1>", self._tl_press)
            c.bind("<B1-Motion>", self._tl_motion)
        self.timeline.bind("<ButtonRelease-1>",
                           lambda e: self._wave_release(e) if self._drag_in_wave else self._tl_release(e))
        self.timeline.configure(takefocus=1)
        self.timeline.bind("<Double-Button-1>",
                           lambda e: self._toggle_wave_mode(e) if e.y >= self.TIMELINE_H else self._tl_double(e))
        self.timeline.bind("<Left>", lambda _e: self._step_cursor(-1))
        self.timeline.bind("<Right>", lambda _e: self._step_cursor(1))

        # ---- Apply to + footer ----
        self.diff_list = DiffCheckList(body, app, light=True)
        self.diff_list.pack(fill="x", padx=24, pady=(0, 12))

        foot = tk.Frame(body, bg=FRONT_BG)
        foot.pack(fill="x", padx=24, pady=(0, 20))
        self.status_var = tk.StringVar(value="")
        tk.Label(foot, textvariable=self.status_var, bg=FRONT_BG, fg=FRONT_TEXT_MUTED,
                 font=("Segoe UI", 9)).pack(side="left")
        self.apply_btn = _make_accent_button(foot, "Apply", self._apply)
        self.apply_btn.pack(side="right")

        self._align_columns()
        self._sync_timing_mode()

    def _on_offset_preview_changed(self):
        if not self.advanced_timing_var.get():
            self._redraw_timeline()

    def _sync_timing_mode(self):
        advanced = self.advanced_timing_var.get()
        if advanced != self._timing_mode_advanced:
            self._transfer_mode_offset(advanced)
            self._timing_mode_advanced = advanced
        if advanced:
            self.offset_controls.pack_forget()
            self.advanced_controls.pack(fill="x")
        else:
            self._cancel_table_animation()
            self._close_table_editor()
            self._set_table_hover(None)
            self.advanced_controls.pack_forget()
            self.offset_controls.pack(fill="x", padx=24, pady=(0, 12))
        self._drag_red = None
        self._redraw_timeline()

    def _transfer_mode_offset(self, advanced):
        """Carry the overall shift across modes without flattening timing edits."""
        self._flush_commit()
        controls = self.offset_controls
        if advanced:
            try:
                delta = int(float(controls.change_var.get()))
            except (ValueError, OverflowError):
                return
            shift = delta - self._advanced_offset_delta
            if shift:
                self._updating = True
                try:
                    for row in self.rows:
                        time = self._f_off(row["noff_var"])
                        if time is not None:
                            row["noff_var"].set(_fmt_ms_timestamp(time + shift))
                            self._sync_delta_from_new(row)
                finally:
                    self._updating = False
                self._sync_resnap_default()
                self._commit_state()
            self._advanced_offset_delta = delta
        else:
            originals = sorted(
                (row for row in self._visible_rows() if not row["is_new"]),
                key=lambda row: row["old_time"])
            if not originals:
                return
            first = originals[0]
            time = self._f_off(first["noff_var"])
            if time is None:
                return
            delta = osu_parser.stable_round(time - first["old_time"])
            self._advanced_offset_delta = delta
            controls._updating = True
            try:
                controls.change_var.set(str(delta))
                controls.new_var.set(str(controls.base_offset + delta))
            finally:
                controls._updating = False

    # ------------------------------------------------------------------
    # Lifecycle — (re)load the map's red lines
    # ------------------------------------------------------------------
    def on_shown(self):
        self._load_map()
        if sys.platform == "win32" and not self._alt_menu_bindings:
            # Tk forwards bare Alt to the native menu loop, which blocks
            # playback redraws. Consume it before Tk's global menu binding.
            top = self.winfo_toplevel()
            for key in ("Alt_L", "Alt_R"):
                for phase in ("KeyPress", "KeyRelease"):
                    sequence = f"<{phase}-{key}>"
                    self._alt_menu_bindings[sequence] = top.bind(sequence, lambda _e: "break", add="+")
        # Tab-scoped hotkeys (bind_all, removed in on_hidden — nothing else
        # in the app bind_all's these).
        self.bind_all("<space>", self._on_space)
        for seq in ("<Control-z>", "<Control-Z>"):
            self.bind_all(seq, self._on_undo_key)
        for seq in ("<Control-y>", "<Control-Y>"):
            self.bind_all(seq, self._on_redo_key)
        self.bind_all("<Delete>", self._on_delete_key)
        # ← → step the current-time line from anywhere on the tab, not just
        # when the timeline canvas holds focus (same field-aware guard as
        # <space>). The timeline's own <Left>/<Right> still fire first + return
        # "break" when it *is* focused, so this never double-steps.
        self.bind_all("<Left>", lambda e: self._on_arrow_key(e, -1))
        self.bind_all("<Right>", lambda e: self._on_arrow_key(e, 1))

    def on_map_changed(self):
        self._load_map()

    def on_hidden(self):
        self._unbind_alt_menu_keys()
        self._cancel_table_animation()
        self._close_table_editor()
        self._set_table_hover(None)
        self._stop_audio()
        for seq in ("<space>", "<Control-z>", "<Control-Z>", "<Control-y>",
                     "<Control-Y>", "<Delete>", "<Left>", "<Right>"):
            self.unbind_all(seq)

    def _is_current(self):
        return self.app.frames.get(getattr(self.app, "_current_frame_name", None)) is self

    def _unbind_alt_menu_keys(self):
        if self._alt_menu_bindings:
            top = self.winfo_toplevel()
            for sequence, binding in self._alt_menu_bindings.items():
                top.unbind(sequence, binding)
            self._alt_menu_bindings.clear()

    def _on_undo_key(self, _event=None):
        if self._is_current() and self.advanced_timing_var.get():
            self._undo()
            return "break"

    def _on_redo_key(self, _event=None):
        if self._is_current() and self.advanced_timing_var.get():
            self._redo()
            return "break"

    def _on_delete_key(self, _event=None):
        if not self._is_current() or not self.advanced_timing_var.get():
            return
        w = self.focus_get()
        if isinstance(w, (tk.Entry, tk.Spinbox, tk.Text)):
            try:
                if str(w.cget("state")) not in ("disabled", "readonly"):
                    return   # let Del edit text in a value field
            except tk.TclError:
                return
        self._delete_selected()
        return "break"

    def _on_arrow_key(self, event, direction):
        if not self._is_current():
            return
        w = self.focus_get()
        if isinstance(w, (tk.Entry, tk.Spinbox, tk.Text)):
            try:
                if str(w.cget("state")) not in ("disabled", "readonly"):
                    return   # let ← → move the caret in an editable field
            except tk.TclError:
                return
        self._step_cursor(direction)
        return "break"

    def _on_space(self, _event=None):
        if not self._is_current():
            return
        w = self.focus_get()
        if isinstance(w, (tk.Entry, tk.Spinbox, tk.Text)):
            try:
                if str(w.cget("state")) not in ("disabled", "readonly"):
                    return   # let Space type into an editable field
            except tk.TclError:
                return
        self._toggle_play()
        return "break"

    def _load_map(self):
        self._cancel_table_animation()
        self._close_table_editor()
        self._set_table_hover(None)
        folder, diffs = self.app.get_diff_files()
        src = diffs[0] if diffs else None
        key = (folder, src)
        # Rebuild the table + waveform only when the source diff actually
        # changed — re-showing the same map keeps whatever edits are pending.
        if key == self._loaded_src and self.rows:
            self.diff_list.refresh()
            return
        self._stop_audio()
        self._rate_audio_cache.clear()
        self._loaded_src = key
        self._advanced_offset_delta = 0
        self.offset_controls.refresh()
        # fresh undo history per map load (can't undo past the map's own state)
        self._committed_state = None
        self._undo_stack.clear()
        self._redo_stack.clear()
        if self._commit_job is not None:
            try:
                self.after_cancel(self._commit_job)
            except Exception:
                pass
            self._commit_job = None

        self.table_canvas.delete("timing-row")
        self._table_display_rows.clear()
        for r in self.rows:
            r["canvas_items"].clear()
            self.table_canvas.delete(r["item"])
            r["frame"].destroy()
        self.rows = []
        self._sync_resnap_default()
        self._sync_delete_button()
        self.divisor_var.set("1/1")

        reds = []
        if src:
            try:
                bm = osu_parser.Beatmap(os.path.join(folder, src))
                reds = sorted([tp for tp in bm.timing_points if tp.uninherited == 1],
                               key=lambda t: t.time)
            except OSError:
                reds = []

        if not reds:
            self.empty_lbl.configure(
                text="No red (timing) lines found in this map." if src else "No map loaded.")
            self._align_columns()
            self.apply_btn.configure(state="disabled")
            self._peaks = None
            self._onsets = None
            self._initial_state = None
            self.diff_list.refresh()
            self._update_undo_buttons()
            self._redraw_timeline()
            return

        self.apply_btn.configure(state="normal")
        for tp in reds:
            self._make_row(old_time=float(tp.time), old_bl=float(tp.beat_length),
                            is_new=False, meter=tp.meter, sample_set=tp.sample_set,
                            sample_index=tp.sample_index, volume=tp.volume, effects=tp.effects)

        self.px_per_ms = 0.15
        self.cursor_ms = float(reds[0].time)
        self._committed_state = self._capture_state()
        self._initial_state = self._committed_state
        self._sync_resnap_default()
        self._update_undo_buttons()
        self._sync_delete_button()

        self.diff_list.refresh()
        self._align_columns()
        self.after(60, self._redraw_timeline)

        # ---- kick the waveform decode ----
        self._wave_token += 1
        token = self._wave_token
        self._peaks = None
        self._audio_duration_ms = 0.0
        self._onsets = None
        self._wave_msg = "Loading waveform..."
        audio = logic.get_audio_filename(folder)
        audio_path = os.path.join(folder, audio) if audio else None
        if not logic.ffmpeg_available():
            self._wave_msg = "ffmpeg not found — waveform unavailable"
        elif not audio_path or not os.path.exists(audio_path):
            self._wave_msg = "Audio file not found — no waveform"
        else:
            threading.Thread(target=self._decode_wave, args=(audio_path, token),
                              daemon=True).start()

    # ------------------------------------------------------------------
    # Table rows
    # ------------------------------------------------------------------
    def _make_row(self, old_time, old_bl, is_new, meter, sample_set,
                   sample_index, volume, effects):
        old_bpm = 60000.0 / old_bl if old_bl else 0.0
        row = {
            "old_time": old_time, "old_bl": old_bl,
            "base_time": old_time, "base_bpm": old_bpm,
            "is_new": is_new, "meter": meter, "sample_set": sample_set,
            "sample_index": sample_index, "volume": volume, "effects": effects,
            "_deleted": False,
        }
        row["doff_var"] = tk.StringVar(value="0")
        row["dbpm_var"] = tk.StringVar(value="0")
        row["bl_var"] = tk.BooleanVar(value=bool(effects & 8))
        row["sel_var"] = tk.BooleanVar(value=False)   # bulk edit / Delete
        row["noff_var"] = tk.StringVar(value=_fmt_ms_timestamp(old_time))
        row["nbpm_var"] = tk.StringVar(value=self._fmt_bpm(old_bpm))
        row["ts_var"] = tk.StringVar(value=str(int(meter) if meter else 4))

        cbg = FRONT_BG
        # The canvas shows the row until the user opens one of its inputs.
        rf = row["frame"] = tk.Frame(self.table_canvas, bg=cbg)

        row["sel_chk"] = LightCheckbox(rf, "", row["sel_var"], bg=cbg,
                                        command=self._on_selection_changed)
        row["sel_chk"].grid(row=0, column=0, padx=6, pady=3)

        row["doff_spin"] = LightSpinner(rf, row["doff_var"], from_=-10_000_000,
                                         to=10_000_000, increment=1, width=6, fmt="%d",
                                         validate=("key", self._vc_sint), bg=FRONT_BG)
        row["doff_spin"].grid(row=0, column=3, padx=6, pady=3)
        row["dbpm_spin"] = LightSpinner(rf, row["dbpm_var"], from_=-100000, to=100000,
                                         increment=0.1, width=6, fmt="%.1f",
                                         validate=("key", self._vc_snum), bg=FRONT_BG)
        row["dbpm_spin"].grid(row=0, column=4, padx=6, pady=3)
        row["bl_chk"] = LightCheckbox(rf, "", row["bl_var"], bg=cbg)
        row["bl_chk"].grid(row=0, column=5, padx=6, pady=3)
        row["noff_spin"] = LightSpinner(rf, row["noff_var"], from_=-10_000_000,
                                         to=10_000_000, increment=1, width=10,
                                         fmt=_fmt_ms_timestamp, parse=_parse_ms_timestamp,
                                         validate=("key", self._vc_offset), bg=FRONT_BG)
        row["noff_spin"].grid(row=0, column=2, padx=6, pady=3)
        row["nbpm_spin"] = LightSpinner(rf, row["nbpm_var"], from_=1, to=100000,
                                         increment=0.1, width=7,
                                         validate=("key", self._vc_snum), bg=FRONT_BG)
        row["nbpm_spin"].grid(row=0, column=1, padx=6, pady=3)
        row["ts_spin"] = LightSpinner(rf, row["ts_var"], from_=2, to=10, increment=1,
                                       width=4, fmt="%d", validate=("key", self._vc_uint), bg=FRONT_BG)
        row["ts_spin"].grid(row=0, column=6, padx=6, pady=3)

        row["noff_spin"].entry.bind("<FocusOut>", lambda _e, rr=row: self._normalize_offset(rr), add="+")
        row["noff_spin"].entry.bind("<Return>", lambda _e, rr=row: self._normalize_offset(rr), add="+")
        row["ts_spin"].entry.bind("<FocusOut>", lambda _e, rr=row: self._clamp_ts(rr), add="+")

        for column in self.EDIT_COLS:
            ent = row[self.ROW_COLS[column]].entry
            ent.bind("<Double-Button-1>", lambda _e, rr=row: self._jump_to_row(rr), add="+")
            ent.bind("<Tab>", lambda _e, rr=row, c=column: self._tab_table_field(rr, c, 1))
            ent.bind("<Shift-Tab>", lambda _e, rr=row, c=column: self._tab_table_field(rr, c, -1))
            ent.bind("<ISO_Left_Tab>", lambda _e, rr=row, c=column: self._tab_table_field(rr, c, -1))

        row["doff_var"].trace_add("write", lambda *_a, rr=row: self._on_delta_changed(rr, "doff_var"))
        row["dbpm_var"].trace_add("write", lambda *_a, rr=row: self._on_delta_changed(rr, "dbpm_var"))
        row["noff_var"].trace_add("write", lambda *_a, rr=row: self._on_new_changed(rr, "noff_var"))
        row["nbpm_var"].trace_add("write", lambda *_a, rr=row: self._on_new_changed(rr, "nbpm_var"))
        row["bl_var"].trace_add("write", lambda *_a: self._on_toggle_var())
        row["ts_var"].trace_add("write", lambda *_a, rr=row: self._on_time_sig_changed(rr))

        self._bind_table_wheel(rf)   # recurses into every child widget
        row["_hover"] = False
        row["canvas_items"] = {}
        self._bind_row_hover(rf, row)
        for column, name in enumerate(self.ROW_COLS):
            widget = row[name]
            var = widget.variable if isinstance(widget, LightCheckbox) else widget.textvariable
            var.trace_add("write", lambda *_a, rr=row, c=column: self._update_table_cell(rr, c))

        row["item"] = self.table_canvas.create_window(
            0, 0, window=rf, anchor="nw", state="hidden")
        self.rows.append(row)
        return row

    # ---- validators / normalisers ----
    @staticmethod
    def _valid_sint(P):
        if P in ("", "-"):
            return True
        if P.startswith("-"):
            P = P[1:]
        return P.isdigit()

    @staticmethod
    def _valid_snum(P):
        if P in ("", "-", ".", "-."):
            return True
        body = P[1:] if P.startswith("-") else P
        return body.count(".") <= 1 and body.replace(".", "", 1).isdigit()

    @staticmethod
    def _valid_offset(P):
        return set(P) <= set("0123456789-:") and P.count("-") <= 1

    def _bind_table_wheel(self, widget):
        widget.bind("<MouseWheel>", self._table_wheel)
        widget.bind("<Button-4>", lambda e: self._table_wheel(e, 1))
        widget.bind("<Button-5>", lambda e: self._table_wheel(e, -1))
        for child in widget.winfo_children():
            self._bind_table_wheel(child)

    def _cancel_table_animation(self):
        job = getattr(self, "_table_anim_job", None)
        if job is not None:
            self.after_cancel(job)
        self._table_anim_job = None
        self._table_scroll_target = None

    def _table_wheel(self, event, direction=None):
        delta = direction if direction is not None else getattr(event, "delta", 0) / 120.0
        first, last = self.table_canvas.yview()
        if not delta or (first <= 0.0 and last >= 1.0):
            return "break"
        total = self._table_content_height
        current = first * total
        target = getattr(self, "_table_scroll_target", None)
        if target is None:
            target = current
        # Preserve high-resolution wheel deltas and accumulate rapid notches
        # against the destination, rather than losing them between frames.
        limit = max(0.0, total * (1.0 - (last - first)))
        target = max(0.0, min(limit, target - delta * 48.0))
        self._table_scroll_target = target
        if getattr(self, "_table_anim_job", None) is None:
            if target == current:
                return "break"
            self._table_anim_wall = time.monotonic()
            self._table_anim_job = self.after(16, self._animate_table_scroll)
        return "break"

    def _animate_table_scroll(self):
        self._table_anim_job = None
        target = self._table_scroll_target
        if target is None:
            return
        total = self._table_content_height
        first, last = self.table_canvas.yview()
        current = first * total
        # The table may have shrunk since the wheel event queued this target.
        target = min(target, total * (1.0 - (last - first)))
        now = time.monotonic()
        dt = max(0.0, now - self._table_anim_wall)
        self._table_anim_wall = now
        remaining = target - current
        done = abs(remaining) <= 1.0
        # Canvas positions are whole pixels. Give every frame a visible step
        # until the remaining fractional distance is small enough to settle.
        step = max(1.0, abs(remaining) * (1.0 - math.exp(-dt / 0.045)))
        position = target if done else current + math.copysign(step, remaining)
        self._move_table_view(self.table_canvas.yview_moveto, position / total)
        if done:
            self._table_scroll_target = None
        else:
            self._table_anim_job = self.after(16, self._animate_table_scroll)

    def _table_yview(self, *args):
        """Scrollbar drags take over immediately from a wheel animation."""
        self._cancel_table_animation()
        if args[0] == "scroll" and args[2] == "units":
            # Canvas units are now single pixels; keep scrollbar arrows useful.
            args = ("scroll", int(args[1]) * 24, "units")
        self._move_table_view(self.table_canvas.yview, *args)

    def _move_table_view(self, move, *args):
        self._close_table_editor()
        self._set_table_hover(None)
        move(*args)
        self._draw_table_rows()

    def _close_table_editor(self):
        row = self._table_edit_row
        if row is None:
            return
        self._table_edit_row = None
        self._table_mouse_entry = None
        if self.focus_get() in (row[self.ROW_COLS[c]].entry for c in self.EDIT_COLS):
            self.table_canvas.focus_set()
        self.table_canvas.itemconfigure(row["item"], state="hidden")

    def _table_row_at(self, y):
        rows = self._table_display_rows
        i = bisect_right(rows, y, key=lambda item: item[0]) - 1
        return rows[i][1] if i >= 0 and y < self._table_content_height else None

    def _table_cell_geometry(self, row, column):
        widget = row[self.ROW_COLS[column]]
        x, _, width, _ = self.hdr_frame.grid_bbox(column, 0)
        w = widget.winfo_reqwidth()
        y = self._table_display_rows[row["table_index"]][0]
        return x + (width - w) // 2, y + row["frame"].winfo_reqheight() // 2, w

    def _table_click(self, event):
        self._table_mouse_entry = None
        self._cancel_table_animation()
        x, y = self.table_canvas.canvasx(event.x), self.table_canvas.canvasy(event.y)
        row = self._table_row_at(y)
        if row is None:
            return
        for column, name in enumerate(self.ROW_COLS):
            widget = row[name]
            left, cy, width = self._table_cell_geometry(row, column)
            if not (left <= x < left + width and abs(y - cy) < widget.winfo_reqheight() / 2):
                continue
            if isinstance(widget, LightCheckbox):
                widget._toggle()
            elif left + width - 22 <= x < left + width - 10 and abs(y - cy) < 8:
                widget._step(1 if y < cy else -1)
            else:
                self._table_mouse_entry = self._open_table_field(row, column)
                self._forward_table_pointer(event, "<Button-1>")
            return "break"

    def _forward_table_pointer(self, event, sequence):
        entry = self._table_mouse_entry
        if entry is not None:
            root_x = self.table_canvas.winfo_rootx() + event.x
            root_y = self.table_canvas.winfo_rooty() + event.y
            entry.event_generate(sequence, x=root_x - entry.winfo_rootx(),
                                 y=root_y - entry.winfo_rooty(), rootx=root_x, rooty=root_y,
                                 state=event.state, time=event.time)
            return "break"

    def _release_table_pointer(self, event):
        result = self._forward_table_pointer(event, "<ButtonRelease-1>")
        self._table_mouse_entry = None
        return result

    def _open_table_field(self, row, column, *, traverse=False):
        canvas = self.table_canvas
        self._cancel_table_animation()
        if traverse:
            self._reveal_table_field(row, column)
        if self._table_edit_row is not row:
            self._close_table_editor()
            self._table_edit_row = row
            self._paint_row(row)
            canvas.itemconfigure(row["item"], state="normal")
            # Place the input before forwarding the click or transferring focus.
            canvas.update_idletasks()
        entry = row[self.ROW_COLS[column]].entry
        entry.focus_set()
        if traverse:
            entry.selection_range(0, "end")
        return entry

    def _reveal_table_field(self, row, column):
        canvas = self.table_canvas
        left, cy, width = self._table_cell_geometry(row, column)
        for start, size, origin, viewport, content, move in (
            (left, width, canvas.canvasx(0), canvas.winfo_width(),
             self._table_content_width, canvas.xview_moveto),
            (cy - LightSpinner.BOX_H // 2, LightSpinner.BOX_H, canvas.canvasy(0),
             canvas.winfo_height(), self._table_content_height, canvas.yview_moveto),
        ):
            target = min(start, max(origin, start + size - viewport))
            if target != origin:
                self._close_table_editor()
                move(target / content)
        self.hdr_canvas.xview_moveto(canvas.xview()[0])
        self._draw_table_rows()

    def _focus_first_table_field(self, _event):
        row = self._table_row_at(self.table_canvas.canvasy(0))
        if row is not None:
            self._open_table_field(row, self.EDIT_COLS[0], traverse=True)

    def _tab_table_field(self, row, column, direction):
        columns = self.EDIT_COLS
        i, c = divmod(row["table_index"] * len(columns) + columns.index(column) + direction,
                      len(columns))
        if 0 <= i < len(self._table_display_rows):
            self._open_table_field(self._table_display_rows[i][1], columns[c], traverse=True)
        else:
            self._close_table_editor()
            canvas = self.table_canvas
            target = canvas.tk_focusNext() if direction > 0 else canvas.tk_focusPrev()
            if target is not None:
                target.event_generate("<<TraverseIn>>")
                target.focus_set()
        return "break"

    def _draw_table_rows(self):
        """Keep the canvas rows in place when wheel or scrollbar motion ends."""
        rows = self._table_display_rows
        canvas = self.table_canvas
        top = canvas.canvasy(0)
        bottom = top + canvas.winfo_height()
        first = max(0, bisect_right(rows, top, key=lambda item: item[0]) - 1)
        for i in range(first, len(rows)):
            y, row = rows[i]
            if y >= bottom:
                break
            if not row["canvas_items"]:
                self._draw_table_row(y, row)

    def _draw_table_row(self, y, row):
        canvas = self.table_canvas
        tag = "timing-row"
        frame = row["frame"]
        items = row["canvas_items"]
        items["bg"] = canvas.create_rectangle(0, y, frame.winfo_reqwidth(),
                                              y + frame.winfo_reqheight(), fill=self._row_bg(row),
                                              outline="", tags=tag)
        for column, key in enumerate(self.ROW_COLS):
            widget = row[key]
            left, cy, width = self._table_cell_geometry(row, column)
            if isinstance(widget, LightCheckbox):
                items[column] = canvas.create_image(left, cy, anchor="w", tags=tag)
            else:
                items[column] = self._draw_table_spinner(widget, left, cy, width, tag)
            self._update_table_cell(row, column)

    def _draw_table_spinner(self, spinner, left, cy, width, tag):
        canvas = self.table_canvas
        top = cy - spinner.BOX_H // 2
        right = left + width
        _draw_rounded_rect(canvas, left + 1, top + 1, right - 1,
                           top + spinner.BOX_H - 1, spinner.RADIUS, fill=spinner.bg,
                           outline=FRONT_BORDER, width=1.5, tags=tag)
        cx = right - 16
        canvas.create_polygon(cx - 5, cy - 1, cx, cy - 7, cx + 5, cy - 1,
                              fill=FRONT_TEXT_MUTED, outline="", tags=tag)
        canvas.create_polygon(cx - 4.5, cy + 2, cx + 4.5, cy + 2, cx, cy + 7,
                              fill=FRONT_TEXT_MUTED, outline="", tags=tag)
        return canvas.create_text(left + 12, cy, anchor="w", font=self._table_font,
                                  fill=FRONT_TEXT, tags=tag)

    def _update_table_cell(self, row, column):
        item = row["canvas_items"].get(column)
        if item is None:
            return
        widget = row[self.ROW_COLS[column]]
        if isinstance(widget, LightCheckbox):
            image = _render_checkbox_icon(widget.variable.get(), widget.enabled,
                                          widget.SIZE, widget.accent)
            self.table_canvas.itemconfigure(item, image=image)
        else:
            width = widget.winfo_reqwidth()
            text = widget.textvariable.get()[:width]
            while text and self._table_font.measure(text) > width - 34:
                text = text[:-1]
            self.table_canvas.itemconfigure(item, text=text)

    def _align_columns(self):
        """Each row is its own Frame with its own 7-column grid; keep those
        columns lined up with each other and with the frozen header by
        pushing the widest measured width per column onto every row frame +
        the header frame as a `minsize`."""
        self.update_idletasks()
        if not self.rows:
            self._layout_table_rows()
            return
        ref = next((r["frame"] for r in self.rows if not r["_deleted"]), self.rows[0]["frame"])
        for cidx in range(self.TABLE_COLS):
            w = 0
            for fr in (self.hdr_frame, ref):
                bb = fr.grid_bbox(cidx, 0)
                if bb:
                    w = max(w, bb[2])
            if w:
                self.hdr_frame.grid_columnconfigure(cidx, minsize=w)
                for r in self.rows:
                    r["frame"].grid_columnconfigure(cidx, minsize=w)
        self.update_idletasks()
        self._layout_table_rows()

    def _draw_table_resize_handle(self, event):
        handle = self.table_resize_handle
        handle.delete("all")
        center = event.width / 2
        for y in (3, 6):
            handle.create_line(center - 18, y, center + 18, y,
                               fill=FRONT_TEXT_MUTED)

    def _start_table_resize(self, event):
        self._table_resize_start = (
            event.y_root, self.table_canvas.winfo_height(),
            self.table_resize_handle.winfo_rooty() - self.advanced_controls.winfo_rooty())
        self._table_resize_height = self.table_canvas.winfo_height()

    def _resize_table(self, event):
        if self._table_resize_start is None:
            return
        start_y, start_height, guide_y = self._table_resize_start
        height = max(72, min(self.winfo_screenheight(),
                             start_height + event.y_root - start_y))
        self._table_resize_height = height
        # Moving embedded native windows on every mouse event can leave stale
        # clipped child widgets on Windows. Preview with a placed guide; only
        # resize the scrolling page once the mouse is released.
        self._table_resize_guide.place(
            x=24, y=guide_y + height - start_height,
            relwidth=1, width=-48, height=2)
        self._table_resize_guide.lift()

    def _finish_table_resize(self, event):
        if self._table_resize_start is None:
            return
        self._resize_table(event)
        height = self._table_resize_height
        self._table_resize_start = None
        self._table_resize_guide.place_forget()
        self.table_canvas.configure(height=height)

    def _layout_table_rows(self):
        """Lay out canvas windows after adding, hiding, or measuring rows."""
        self._cancel_table_animation()
        self._close_table_editor()
        self._set_table_hover(None)
        canvas = self.table_canvas
        tot_w = self.hdr_frame.winfo_reqwidth()
        table_h = 0
        canvas.delete("timing-row")
        self._table_display_rows.clear()
        # The canvas follows timeline order. Undo snapshots use creation order.
        for row in sorted(self.rows, key=lambda r: r["old_time"]):
            row["canvas_items"].clear()
            if row["_deleted"]:
                continue
            frame = row["frame"]
            canvas.coords(row["item"], 0, table_h)
            row["table_index"] = len(self._table_display_rows)
            self._table_display_rows.append((table_h, row))
            table_h += frame.winfo_reqheight()
            tot_w = max(tot_w, frame.winfo_reqwidth())

        canvas.itemconfigure(self._empty_table_item, state="hidden" if table_h else "normal")
        if not table_h:
            tot_w = max(tot_w, self.empty_lbl.winfo_reqwidth() + 20)
            table_h = self.empty_lbl.winfo_reqheight() + 20

        # Equal scroll widths keep the header aligned during horizontal moves.
        hh = self.hdr_frame.winfo_reqheight()
        self._table_content_width = tot_w
        self._table_content_height = table_h
        canvas.configure(scrollregion=(0, 0, tot_w, table_h))
        self.hdr_canvas.configure(scrollregion=(0, 0, tot_w, hh), height=hh)
        self.hdr_canvas.xview_moveto(canvas.xview()[0])
        self._draw_table_rows()

    def _normalize_offset(self, row):
        """On focus-out / Return, redisplay the Offset field in canonical
        `mm:ss:mmm` form (accepting either a raw ms number or a timestamp as
        input). If it's unparseable, fall back to whatever the Δ implies."""
        v = _parse_ms_timestamp(row["noff_var"].get())
        if v is not None:
            canon = _fmt_ms_timestamp(v)
            if row["noff_var"].get() != canon:
                row["noff_var"].set(canon)
        else:
            self._updating = True
            try:
                self._sync_new_from_delta(row)
            finally:
                self._updating = False

    def _clamp_ts(self, row):
        try:
            v = int(float(row["ts_var"].get()))
        except (ValueError, tk.TclError):
            v = int(row["meter"]) if row["meter"] else 4
        v = max(1, min(100, v))
        row["ts_var"].set(str(v))

    def _row_meter(self, row):
        try:
            return max(1, min(100, int(float(row["ts_var"].get()))))
        except (ValueError, tk.TclError):
            return int(row["meter"]) if row["meter"] else 4

    @staticmethod
    def _fmt_bpm(v):
        return f"{v:.3f}".rstrip("0").rstrip(".") if v else "0"

    @staticmethod
    def _f(var):
        try:
            return float(var.get())
        except (ValueError, tk.TclError):
            return None

    @staticmethod
    def _f_off(var):
        """Parse an offset field — an mm:ss:mmm timestamp (the canonical
        display form now, leading '-' honoured) or a plain ms number."""
        return _parse_ms_timestamp(var.get())

    def _row_beat_length(self, row):
        bpm = self._f(row["nbpm_var"])
        if bpm is None or not math.isfinite(bpm) or bpm <= 0:
            return None
        # The displayed BPM is rounded. Keep the source timing until it is edited.
        old_bl = row["old_bl"]
        if old_bl and bpm == float(self._fmt_bpm(60000.0 / old_bl)):
            return old_bl
        return 60000.0 / bpm

    def _sync_new_from_delta(self, row):
        doff = self._f(row["doff_var"])
        dbpm = self._f(row["dbpm_var"])
        if doff is not None:
            row["noff_var"].set(_fmt_ms_timestamp(row["base_time"] + doff))
        if dbpm is not None:
            row["nbpm_var"].set(self._fmt_bpm(row["base_bpm"] + dbpm))

    def _sync_delta_from_new(self, row):
        nt = self._f_off(row["noff_var"])
        nb = self._f(row["nbpm_var"])
        if nt is not None:
            row["doff_var"].set(str(int(round(nt - row["base_time"]))))
        if nb is not None:
            d = nb - row["base_bpm"]
            row["dbpm_var"].set(f"{d:.1f}" if abs(d - round(d, 1)) < 1e-9 else self._fmt_bpm(d))

    def _propagate_selected_field(self, row, field):
        """Mirror the edited column only; each row keeps its own delta base.

        Called under _updating so peer traces cannot recurse. Incomplete
        typing stays in the source field until it becomes a valid value.
        """
        if not row["sel_var"].get() or row["_deleted"]:
            return
        value = self._f_off(row[field]) if field == "noff_var" else self._f(row[field])
        if value is None or not math.isfinite(value):
            return
        if field == "ts_var" and (not value.is_integer() or not 1 <= value <= 100):
            return
        if field == "nbpm_var" and not 1 <= value <= 100000:
            return
        for other in self._selected_rows():
            if other is row:
                continue
            other[field].set(row[field].get())
            if field == "doff_var":
                other["noff_var"].set(_fmt_ms_timestamp(other["base_time"] + value))
            elif field == "dbpm_var":
                other["nbpm_var"].set(self._fmt_bpm(other["base_bpm"] + value))
            elif field == "noff_var":
                other["doff_var"].set(str(osu_parser.stable_round(value - other["base_time"])))
            elif field == "nbpm_var":
                other["dbpm_var"].set(self._fmt_bpm(value - other["base_bpm"]))

    def _on_delta_changed(self, row, field):
        if self._updating:
            return
        self._updating = True
        try:
            self._sync_new_from_delta(row)
            self._propagate_selected_field(row, field)
        finally:
            self._updating = False
        self._after_row_edit(row)

    def _on_new_changed(self, row, field):
        if self._updating:
            return
        self._updating = True
        try:
            self._sync_delta_from_new(row)
            self._propagate_selected_field(row, field)
        finally:
            self._updating = False
        self._after_row_edit(row)

    def _after_row_edit(self, row):
        if self._restoring:
            return
        self._sync_resnap_default()
        self._redraw_timeline()
        self._schedule_commit()

    def _sync_resnap_default(self):
        """Default to moving notes only for a uniform offset-only edit.

        Compare the preview values against the loaded timing.
        """
        rows = self._visible_rows()
        uniform = bool(rows)
        offset = None
        for row in rows:
            nt = self._f_off(row["noff_var"])
            if (nt is None or not math.isfinite(nt)
                    or self._row_beat_length(row) != row["old_bl"]):
                uniform = False
                break
            delta = nt - row["old_time"]
            if offset is None:
                offset = delta
            elif not math.isclose(delta, offset, rel_tol=0.0, abs_tol=1e-6):
                uniform = False
                break
        self.resnap_equalise_var.set(uniform)

    def _on_toggle_var(self):
        """bl_var / ts_var trace — redraw the timeline and record an undo step."""
        if self._restoring:
            return
        self._redraw_timeline()
        self._schedule_commit()

    def _on_time_sig_changed(self, row):
        if self._updating:
            return
        self._updating = True
        try:
            self._propagate_selected_field(row, "ts_var")
        finally:
            self._updating = False
        self._after_row_edit(row)

    # ---- selection / bulk editing ------------------------------------
    def _toggle_select_all(self):
        selected = self.select_all_var.get()
        for row in self._visible_rows():
            row["sel_var"].set(selected)
        self._on_selection_changed()

    def _selected_rows(self):
        return [r for r in self.rows if not r["_deleted"] and r["sel_var"].get()]

    def _visible_rows(self):
        return [r for r in self.rows if not r["_deleted"]]

    def _on_selection_changed(self):
        self._sync_delete_button()
        for r in self.rows:
            self._paint_row(r)

    # ---- per-row hover / selection tint ------------------------------
    ROW_BG_NORMAL = FRONT_BG
    ROW_BG_HOVER = "#f4f6fe"
    ROW_BG_SEL = LIGHT_ACCENT_SOFT          # lavender
    ROW_BG_SEL_HOVER = "#e3e7fb"

    def _row_bg(self, row):
        sel = row["sel_var"].get()
        hov = row.get("_hover")
        if sel:
            return self.ROW_BG_SEL_HOVER if hov else self.ROW_BG_SEL
        return self.ROW_BG_HOVER if hov else self.ROW_BG_NORMAL

    def _paint_row(self, row):
        c = self._row_bg(row)
        item = row.get("canvas_items", {}).get("bg")
        if item is not None:
            self.table_canvas.itemconfigure(item, fill=c)
        if self._table_edit_row is not row:
            return
        f = row["frame"]
        if str(f.cget("bg")) == c:
            return
        # Tint the row frame + the widgets' own frames / canvases (cheap
        # `configure` only — never their `_redraw`, since a mouse gliding
        # over rows fires this a lot). The spinner/entry rounded-rect fill
        # and the checkbox glyph stay white, but everything around them
        # tints, so the row reads as highlighted without any widget churn.
        f.configure(bg=c)
        for w in f.winfo_children():
            self._tint_bg(w, c)
            for attr in ("icon", "label", "canvas", "up_canvas", "down_canvas"):
                self._tint_bg(getattr(w, attr, None), c)
            for sub in w.winfo_children():
                self._tint_bg(sub, c)

    @staticmethod
    def _tint_bg(w, c):
        if w is None:
            return
        try:
            w.configure(bg=c)
        except tk.TclError:
            pass

    def _bind_row_hover(self, widget, row):
        widget.bind("<Enter>", lambda _e, rr=row: self._set_table_hover(rr), add="+")
        widget.bind("<Leave>", lambda _e, rr=row: self.after(15, self._maybe_unhover, rr), add="+")
        for child in widget.winfo_children():
            self._bind_row_hover(child, row)

    def _table_motion(self, event):
        if self._table_anim_job is None:
            self._set_table_hover(self._table_row_at(self.table_canvas.canvasy(event.y)))

    def _set_table_hover(self, row):
        previous = self._table_hover_row
        if previous is row:
            return
        self._table_hover_row = row
        if previous is not None:
            previous["_hover"] = False
            self._paint_row(previous)
        if row is not None:
            row["_hover"] = True
            self._paint_row(row)

    def _maybe_unhover(self, row):
        if self._table_hover_row is not row or row["_deleted"]:
            return
        f = row.get("frame")
        try:
            w = self.winfo_containing(*self.winfo_pointerxy())
        except tk.TclError:
            w = None
        while w is not None:
            if w is f:
                return
            w = getattr(w, "master", None)
        self._set_table_hover(None)

    def _sync_delete_button(self):
        btn = getattr(self, "del_sel_btn", None)
        if btn is None:
            return
        n = len(self._selected_rows())
        visible = self._visible_rows()
        self.select_all_var.set(bool(visible) and n == len(visible))
        self.select_all_chk.set_enabled(bool(visible))
        if n:
            btn.configure(text=f"Delete selected ({n})")
            if not btn.winfo_ismapped():
                btn.pack(side="right", padx=(0, 10))
        elif btn.winfo_ismapped():
            btn.pack_forget()

    def _delete_selected(self):
        sel = self._selected_rows()
        if not sel:
            return
        if len(sel) >= len(self._visible_rows()):
            _show_alert(self, "Can't delete all",
                        "A map needs at least one timing point — leave one unselected.")
            return
        self._flush_commit()
        for r in sel:
            r["sel_var"].set(False)
            r["_deleted"] = True
        self._sync_resnap_default()
        self._sync_delete_button()
        self._layout_table_rows()
        self._commit_state()
        self._redraw_timeline()

    def _add_redline(self):
        if not self.rows:
            _show_alert(self, "No map", "Load a map with existing timing first.")
            return
        self._flush_commit()   # settle any pending edits as their own undo step
        reds = self._new_redlines()
        t = self.cursor_ms
        gov = None
        for d in reds:
            if d["t"] <= t + 1e-6:
                gov = d
        src_row = gov["row"] if gov else (self.rows[0] if self.rows else None)
        src_bl = gov["bl"] if gov else (reds[0]["bl"] if reds else 500.0)
        meter = src_row["meter"] if src_row else 4
        s_set = src_row["sample_set"] if src_row else 0
        s_idx = src_row["sample_index"] if src_row else 0
        vol = src_row["volume"] if src_row else 100
        new_row = self._make_row(old_time=t, old_bl=src_bl, is_new=True, meter=meter,
                                  sample_set=s_set, sample_index=s_idx, volume=vol, effects=0)
        self._sync_resnap_default()
        # Select just the new row so it's easy to spot in the panel (Sel isn't
        # part of undo history, so this doesn't affect the commit below).
        for r in self.rows:
            want = r is new_row
            if r["sel_var"].get() != want:
                r["sel_var"].set(want)
        self._on_selection_changed()
        self._align_columns()
        self._scroll_row_to_top(new_row)
        self._redraw_timeline()
        self._commit_state()   # the add is its own undo step

    # ------------------------------------------------------------------
    # Undo / redo (table state)
    # ------------------------------------------------------------------
    def _capture_state(self):
        rows = []
        for r in self.rows:
            rows.append((
                bool(r["_deleted"]),
                bool(r["is_new"]), r["old_time"], r["old_bl"], int(r["meter"]),
                int(r["sample_set"]), int(r["sample_index"]), int(r["volume"]),
                int(r["effects"]),
                r["doff_var"].get(), r["dbpm_var"].get(), bool(r["bl_var"].get()),
                r["noff_var"].get(), r["nbpm_var"].get(), r["ts_var"].get(),
            ))
        return tuple(rows)

    @staticmethod
    def _states_equal(a, b):
        """Two states are equal even if one has fewer records — the missing
        trailing rows just have to be 'deleted' in the longer one (a row
        added then undone leaves a hidden record that isn't in an older
        snapshot)."""
        for i in range(max(len(a), len(b))):
            ra = a[i] if i < len(a) else None
            rb = b[i] if i < len(b) else None
            if ra is None:
                if not (rb and rb[0]):
                    return False
            elif rb is None:
                if not ra[0]:
                    return False
            elif ra != rb:
                return False
        return True

    def _schedule_commit(self):
        if self._restoring or self._committed_state is None:
            return
        if self._commit_job is not None:
            try:
                self.after_cancel(self._commit_job)
            except Exception:
                pass
        self._commit_job = self.after(450, self._commit_state)

    def _flush_commit(self):
        if self._commit_job is not None:
            try:
                self.after_cancel(self._commit_job)
            except Exception:
                pass
            self._commit_job = None
        self._commit_state()

    def _commit_state(self):
        self._commit_job = None
        if self._restoring or self._committed_state is None:
            return
        snap = self._capture_state()
        if self._states_equal(snap, self._committed_state):
            return
        self._undo_stack.append(self._committed_state)
        if len(self._undo_stack) > 200:
            self._undo_stack.pop(0)
        self._committed_state = snap
        self._redo_stack.clear()
        self._update_undo_buttons()

    def _cancel_commit_job(self):
        if self._commit_job is not None:
            try:
                self.after_cancel(self._commit_job)
            except Exception:
                pass
            self._commit_job = None

    def _undo(self):
        self._flush_commit()
        if not self._undo_stack:
            return
        self._redo_stack.append(self._capture_state())
        self._restore_state(self._undo_stack.pop())
        # re-capture: after restoring a (possibly shorter) snapshot,
        # self.rows may still hold hidden rows the snapshot didn't have.
        self._committed_state = self._capture_state()
        self._update_undo_buttons()

    def _redo(self):
        self._cancel_commit_job()
        if not self._redo_stack:
            return
        self._undo_stack.append(self._capture_state())
        self._restore_state(self._redo_stack.pop())
        self._committed_state = self._capture_state()
        self._update_undo_buttons()

    def _update_undo_buttons(self):
        for btn, stack in ((getattr(self, "undo_btn", None), self._undo_stack),
                            (getattr(self, "redo_btn", None), self._redo_stack)):
            if btn is not None:
                btn.configure(state="normal" if stack else "disabled")
        rb = getattr(self, "revert_btn", None)
        if rb is not None:
            dirty = (self._initial_state is not None and self.rows
                     and not self._states_equal(self._capture_state(), self._initial_state))
            rb.configure(state="normal" if dirty else "disabled")

    def _revert(self):
        """Restore the map's timing to how it was at load — as a single
        undoable step (Undo / Ctrl+Z brings all the changes back)."""
        if self._initial_state is None:
            return
        self._flush_commit()
        if self._states_equal(self._capture_state(), self._initial_state):
            return
        self._redo_stack.clear()
        self._undo_stack.append(self._capture_state())
        if len(self._undo_stack) > 200:
            self._undo_stack.pop(0)
        self._restore_state(self._initial_state)
        self._committed_state = self._capture_state()
        self._update_undo_buttons()

    def _restore_state(self, snap):
        """Reapply a captured state. Rows are never destroyed (only hidden),
        and `self.rows` only ever grows — so this is always a pure in-place
        update: set each row's vars + visibility from its snapshot record.
        Rows added *after* this snapshot was taken (index past its length)
        are just hidden. No widget churn → every undo/redo is instant,
        deletions included."""
        self._restoring = True
        try:
            self._updating = True
            try:
                for i, row in enumerate(self.rows):
                    if i < len(snap):
                        rec = snap[i]
                        (deleted, _isn, _ot, _ob, _m, _ss, _si, _v, _e,
                         doff, dbpm, blv, noff, nbpm, ts) = rec
                        for var, val in ((row["doff_var"], doff), (row["dbpm_var"], dbpm),
                                          (row["noff_var"], noff), (row["nbpm_var"], nbpm),
                                          (row["ts_var"], ts)):
                            if var.get() != val:
                                var.set(val)
                        if bool(row["bl_var"].get()) != blv:
                            row["bl_var"].set(blv)
                    else:
                        deleted = True   # this row was added after the snapshot
                    row["_deleted"] = deleted
            finally:
                self._updating = False
        finally:
            self._restoring = False

        self._sync_resnap_default()
        self._layout_table_rows()
        self._sync_delete_button()
        for r in self.rows:
            r["_hover"] = False
            self._paint_row(r)
        self._redraw_timeline()

    # ------------------------------------------------------------------
    # Timeline
    # ------------------------------------------------------------------
    def _divisor_denom(self):
        """Beat subdivision for the current snap setting — None for the
        "None" option (barlines only; a whole bar is the step/snap unit)."""
        return self.DIVISOR_DENOMS.get(self.divisor_var.get())

    def _gov_at(self, t):
        reds = self._new_redlines()
        if not reds:
            return None
        gov = reds[0]
        for r in reds:
            if r["t"] <= t + 1e-6:
                gov = r
            else:
                break
        return gov

    def _snap_unit_at(self, t):
        """ms between snap points around `t` — a bar for "None", else a
        beat subdivision — plus the governing red line's own time."""
        gov = self._gov_at(t)
        if gov is None:
            return None, 0.0
        denom = self._divisor_denom()
        if denom is None:
            unit = gov["bl"] * max(1, self._row_meter(gov["row"]))
        else:
            unit = gov["bl"] / denom
        return gov["t"], unit

    def _step_divisor(self, delta):
        i = self.DIVISOR_OPTIONS.index(self.divisor_var.get())
        i = max(0, min(len(self.DIVISOR_OPTIONS) - 1, i + delta))
        self.divisor_var.set(self.DIVISOR_OPTIONS[i])

    def _timeline_w(self):
        return (self.timeline.winfo_width() or 1000)

    def _cursor_x(self):
        return self.LEFT_PAD + self.CURSOR_FRAC * max(1, self._timeline_w() - 2 * self.LEFT_PAD)

    def _view_start(self):
        """Left-edge timestamp — derived so cursor_ms always lands at _cursor_x()."""
        return self.cursor_ms - (self._cursor_x() - self.LEFT_PAD) / self.px_per_ms

    def _visible_ms(self):
        return (self._timeline_w() - 2 * self.LEFT_PAD) / self.px_per_ms

    def _total_ms(self):
        last = max((r["t"] for r in self._new_redlines()), default=0.0)
        wav = len(self._peaks) * self._bucket_ms if self._peaks else 0.0
        return max(last + 4000.0, wav, 10000.0)

    def _clamp_cursor(self):
        self.cursor_ms = max(-2000.0, min(self._total_ms(), self.cursor_ms))

    def _t_to_x(self, t):
        return self.LEFT_PAD + (t - self._view_start()) * self.px_per_ms

    def _x_to_t(self, x):
        return self._view_start() + (x - self.LEFT_PAD) / self.px_per_ms

    def _new_redlines(self, exclude=None):
        res = []
        advanced = self.advanced_timing_var.get()
        delta = 0
        if not advanced:
            try:
                delta = int(float(self.offset_controls.change_var.get()))
            except (ValueError, OverflowError):
                pass
        for r in self.rows:
            if r is exclude or (r["_deleted"] if advanced else r["is_new"]):
                continue
            t = self._f_off(r["noff_var"]) if advanced else r["old_time"] + delta
            bl = self._row_beat_length(r) if advanced else r["old_bl"]
            if t is None or bl is None or not math.isfinite(bl) or bl <= 0:
                continue
            res.append({"t": t, "bl": bl, "row": r})
        res.sort(key=lambda d: d["t"])
        return res

    def _snap_t(self, t, exclude=None):
        reds = self._new_redlines(exclude=exclude)
        if not reds:
            return t
        gov = reds[0]
        for r in reds:
            if r["t"] <= t + 1e-6:
                gov = r
            else:
                break
        denom = self._divisor_denom()
        if denom is None:
            unit = gov["bl"] * max(1, self._row_meter(gov["row"]))
        else:
            unit = gov["bl"] / denom
        if unit <= 0:
            return t
        k = osu_parser.stable_round((t - gov["t"]) / unit)
        return math.trunc(math.trunc(gov["t"]) + k * unit)

    def _tick_style(self, k, denom):
        if denom <= 1 or k % denom == 0:
            return ("#000000", 44)
        fr = Fraction(k % denom, denom)
        return self.TICK_STYLES.get(fr.denominator, ("#f5a623", 22))

    def _redraw_timeline(self, *_a):
        c = getattr(self, "timeline", None)
        if c is None:
            return
        c.delete("all")
        W = c.winfo_width() or 1000
        H = self.TIMELINE_H
        reds = self._new_redlines()
        denom = self._divisor_denom()

        # Render the visible window plus a generous margin on each side and
        # tag every grid/red-line item "scroll" — playback then just
        # canvas.move()s them (see _pan_timeline) instead of re-rendering.
        vis_ms = self._visible_ms()
        margin = vis_ms * 0.85
        draw0 = self._view_start() - margin
        draw1 = self._view_start() + vis_ms + margin
        self._rendered_lo, self._rendered_hi = draw0, draw1
        self._panned_cursor = self.cursor_ms

        for i, r in enumerate(reds):
            seg_start = math.trunc(r["t"]) if i > 0 else -1e18
            seg_end = math.trunc(reds[i + 1]["t"]) if i + 1 < len(reds) else 1e18
            bl = r["bl"]
            if bl <= 0:
                continue
            meter = max(1, self._row_meter(r["row"]))
            omit_bar = bool(r["row"]["bl_var"].get())
            lo = max(seg_start, draw0)
            hi = min(seg_end, draw1)
            if hi < lo:
                continue

            # --- barlines (always drawn, at every `meter` beats) ---
            bar_len = bl * meter
            if bar_len * self.px_per_ms >= 3:
                b0 = math.floor((lo - r["t"]) / bar_len) - 1
                b1 = math.ceil((hi - r["t"]) / bar_len) + 1
                if b1 - b0 <= 8000:
                    for b in range(b0, b1 + 1):
                        t = math.trunc(math.trunc(r["t"]) + b * bar_len)
                        if t < seg_start - 1e-6 or t > seg_end + 1e-6 or t < draw0 or t > draw1:
                            continue
                        x = self._t_to_x(t)
                        if omit_bar and b == 0:   # BL omits only the FIRST barline
                            c.create_line(x, H, x, H - 44, fill="#000000", width=1, tags="scroll")
                        else:
                            c.create_line(x, 4, x, H, fill="#000000", width=3, tags="scroll")
                        # running barline number, at the bottom — restarts from
                        # 0 at every red line; dropped when barlines get too
                        # tightly packed to read
                        if b >= 0 and bar_len * self.px_per_ms >= 26:
                            c.create_text(x + 2, H - 1, anchor="sw", fill="#8a8a8a",
                                           font=("Segoe UI", 7), text=str(b), tags="scroll")

            # --- beat + sub ticks (skipped entirely when snap is "None") ---
            if denom is None:
                continue
            sub = bl / denom
            if sub * self.px_per_ms >= 4:
                step, d = sub, denom
            elif bl * self.px_per_ms >= 4:
                step, d = bl, 1
            else:
                continue
            k0 = math.floor((lo - r["t"]) / step) - 1
            k1 = math.ceil((hi - r["t"]) / step) + 1
            if k1 - k0 > 10000:
                continue
            for k in range(k0, k1 + 1):
                t = math.trunc(math.trunc(r["t"]) + k * step)
                if t < seg_start - 1e-6 or t > seg_end + 1e-6 or t < draw0 or t > draw1:
                    continue
                beat_no = k // d
                if k % d == 0 and beat_no % meter == 0:
                    continue   # already drawn as a barline above
                x = self._t_to_x(t)
                if k % d == 0:
                    c.create_line(x, H, x, H - 44, fill="#000000", width=1, tags="scroll")
                else:
                    color, ht = self._tick_style(k, d)
                    c.create_line(x, H, x, H - ht, fill=color, tags="scroll")

        for r in reds:
            if r["t"] < draw0 or r["t"] > draw1:
                continue
            x = self._t_to_x(r["t"])
            dash = () if not r["row"]["bl_var"].get() else (5, 3)
            c.create_line(x, 0, x, H, fill="#e8462e", width=2, dash=dash, tags="scroll")
            c.create_text(x + 3, 3, anchor="nw", fill="#e8462e", font=("Segoe UI", 8, "bold"),
                           text=(f"{_fmt_ms_timestamp(r['t'])}\n{self._fmt_bpm(60000.0 / r['bl'])} BPM"
                                 f"\n{max(1, self._row_meter(r['row']))}/4"),
                           tags="scroll")

        # the fixed "current time" line (never tagged "scroll")
        cx = self._cursor_x()
        c.create_line(cx, 0, cx, H, fill="#5b5b5b", width=1, tags="cursor")
        self._cursor_text_id = c.create_text(
            cx + 3, H * 0.5, anchor="nw", fill="#4a4a4a", font=("Segoe UI", 8, "bold"),
            text=_fmt_ms_timestamp(self.cursor_ms), tags="cursor")

        if self.timeline_locked_var.get():
            c.create_text((c.winfo_width() or 1000) - 4, 3, anchor="ne",
                           fill="#8a8a8a", font=("Segoe UI", 8, "bold"),
                           text="LOCK")

        self._redraw_waveform(draw0, draw1)
        self._sync_seek_scrollbar()

    def _toggle_wave_mode(self, _e=None):
        """Double-click the waveform → flip between the raw amplitude
        envelope and "onset" view (detected note attacks)."""
        self._wave_mode = "onset" if self._wave_mode == "amplitude" else "amplitude"
        self._redraw_timeline()
        return "break"

    def _compute_onsets(self):
        """Energy-based onset detection over the (5ms/bucket) peak envelope:
        half-wave-rectified first difference of a lightly smoothed curve,
        then adaptive-threshold local-max peak-picking. Returns a list of
        `(bucket_index, strength)` pairs — `strength` is the onset flux
        normalised to 0..1 (drives each marker's size in the onset view);
        file-time = idx * bucket_ms."""
        peaks = self._peaks
        if not peaks:
            return []
        n = len(peaks)
        bm = self._bucket_ms
        # 3-tap smooth
        s = [peaks[0]] * n
        for i in range(1, n - 1):
            s[i] = (peaks[i - 1] + 2.0 * peaks[i] + peaks[i + 1]) * 0.25
        # half-wave-rectified difference = onset strength
        flux = [0.0] * n
        for i in range(1, n):
            d = s[i] - s[i - 1]
            if d > 0:
                flux[i] = d
        pref = [0.0] * (n + 1)
        for i in range(n):
            pref[i + 1] = pref[i] + flux[i]
        mx = max(flux) or 1.0
        win = max(1, int(160.0 / bm))       # ~160ms local-mean window
        min_gap = max(1, int(45.0 / bm))    # ~45ms minimum onset spacing
        onsets = []   # (bucket_idx, strength 0..1)
        last = -10 ** 9
        for i in range(1, n - 1):
            f = flux[i]
            if f <= flux[i - 1] or f < flux[i + 1]:
                continue
            lo, hi = max(0, i - win), min(n, i + win + 1)
            local_mean = (pref[hi] - pref[lo]) / (hi - lo)
            if f < local_mean * 2.2 + mx * 0.05:
                continue
            strength = min(1.0, f / mx)
            if i - last < min_gap:
                if onsets and strength > onsets[-1][1]:
                    onsets[-1] = (i, strength)
                    last = i
                continue
            onsets.append((i, strength))
            last = i
        return onsets

    def _iter_barline_x(self, reds, draw0, draw1):
        """Canvas x of every barline in [draw0, draw1] — the same grid the
        timeline draws (see the barline block in `_redraw_timeline`; the math
        is intentionally duplicated rather than shared, to keep that hot path
        untouched). An omitted first barline is skipped. Used by the optional
        "Display barlines in waveform view" overlay."""
        for i, r in enumerate(reds):
            seg_start = math.trunc(r["t"]) if i > 0 else -1e18
            seg_end = math.trunc(reds[i + 1]["t"]) if i + 1 < len(reds) else 1e18
            bl = r["bl"]
            if bl <= 0:
                continue
            meter = max(1, self._row_meter(r["row"]))
            omit_bar = bool(r["row"]["bl_var"].get())
            lo = max(seg_start, draw0)
            hi = min(seg_end, draw1)
            if hi < lo:
                continue
            bar_len = bl * meter
            if bar_len * self.px_per_ms < 3:
                continue
            b0 = math.floor((lo - r["t"]) / bar_len) - 1
            b1 = math.ceil((hi - r["t"]) / bar_len) + 1
            if b1 - b0 > 8000:
                continue
            for b in range(b0, b1 + 1):
                if omit_bar and b == 0:
                    continue
                t = math.trunc(math.trunc(r["t"]) + b * bar_len)
                if t < seg_start - 1e-6 or t > seg_end + 1e-6 or t < draw0 or t > draw1:
                    continue
                yield self._t_to_x(t)

    def _redraw_waveform(self, draw0=None, draw1=None):
        c = getattr(self, "wave", None)
        if c is None:
            return
        c.delete("wave")
        W = c.winfo_width() or 1000
        H = self.WAVE_H
        y0 = self.TIMELINE_H
        mid = y0 + H / 2
        c.create_rectangle(-100000, y0, 100000, y0 + H,
                           fill="#faf9fe", outline="", tags="wave")
        scroll_tags = ("scroll", "wave")
        if draw0 is None:
            vis_ms = self._visible_ms()
            draw0 = self._view_start() - vis_ms * 0.85
            draw1 = self._view_start() + vis_ms + vis_ms * 0.85
        onset_mode = self._wave_mode == "onset"

        if not self._peaks:
            c.create_text(W / 2, mid, text=self._wave_msg, fill=FRONT_TEXT_MUTED,
                           font=("Segoe UI", 9), tags="wave")
        else:
            peaks = self._peaks
            n = len(peaks)
            bm = self._bucket_ms
            off = self.WAVEFORM_VISUAL_OFFSET_MS
            xa = max(-3000, int(self._t_to_x(draw0)))
            xb = min(int(W) + 3000, int(self._t_to_x(draw1)) + 1)
            top, bot = [], []
            if not onset_mode:
                for x in range(xa, xb):
                    # sample 20ms later in the file than the grid time at this x
                    # (matches osu!lazer's WAVEFORM_VISUAL_OFFSET, see class const)
                    t = self._x_to_t(x) + off
                    bi = int(t / bm) if t >= 0 else -1
                    a = peaks[bi] * (H / 2 - 1) if 0 <= bi < n else 0.0
                    top.append(x); top.append(mid - a)
                    bot.append(x); bot.append(mid + a)
            if onset_mode:
                # Onset view: instead of the full envelope dimmed under
                # full-height marker lines (cluttered, hard to read against),
                # draw one small diamond per detected attack — height/width
                # scaled by the onset strength, a thin stem at the exact
                # onset time — on an otherwise empty strip, so each note-hit
                # reads as its own discrete mark.
                if self._onsets is None:
                    self._onsets = self._compute_onsets()
                c.create_line(xa, mid, xb, mid, fill="#e4e0ef", tags=scroll_tags)
                amp = H / 2 - 3
                for idx, st in self._onsets:
                    x = self._t_to_x(idx * bm - off)   # onset file->grid time
                    if x < xa - 20 or x > xb + 20:
                        continue
                    h = max(0.25, st) * amp
                    w = 3 + 2 * st
                    c.create_polygon(x - w, mid, x, mid - h, x + w, mid, x, mid + h,
                                      fill="#8fd0c4", outline="", tags=scroll_tags)
                    c.create_line(x, mid - h, x, mid + h, fill="#2f9d8c", tags=scroll_tags)
            elif len(top) >= 4:
                # one filled polygon (top envelope + reversed bottom) instead
                # of ~W separate create_line calls — the per-item overhead was
                # what made playback scroll stutter.
                poly = top + [v for i in range(len(bot) - 2, -1, -2) for v in (bot[i], bot[i + 1])]
                c.create_polygon(poly, fill="#c9b8ea", outline="", tags=scroll_tags)

        reds = self._new_redlines()
        if self.wave_barlines_var.get():
            for x in self._iter_barline_x(reds, draw0, draw1):
                c.create_line(x, y0, x, y0 + H, fill="#000000", width=1, tags=scroll_tags)

        for r in reds:
            if r["t"] < draw0 or r["t"] > draw1:
                continue
            x = self._t_to_x(r["t"])
            dash = () if not r["row"]["bl_var"].get() else (4, 3)
            c.create_line(x, y0, x, y0 + H, fill="#e8462e", width=1, dash=dash, tags=scroll_tags)
        c.create_line(self._cursor_x(), y0, self._cursor_x(), y0 + H, fill="#5b5b5b", width=1,
                       tags=("cursor", "wave"))
        c.create_line(0, y0, W, y0, fill=FRONT_BORDER, tags="wave")
        c.create_text(W - 4, y0 + 2, anchor="ne", fill=FRONT_TEXT_MUTED, font=("Segoe UI", 8),
                       tags="wave",
                       text=("onsets — dbl-click for wave" if onset_mode
                              else "wave — dbl-click for onsets"))

    def _pan_timeline(self, new_cursor):
        """Cheap playback frame — translate the pre-rendered grid/waveform
        by the elapsed delta instead of re-rendering; only fall back to a
        full _redraw_timeline once the view has scrolled past the margin."""
        c1 = getattr(self, "timeline", None)
        c2 = getattr(self, "wave", None)
        if c1 is None or c2 is None:
            return
        new_cursor = max(-2000.0, min(self._total_ms(), new_cursor))
        d = new_cursor - self._panned_cursor
        if d:
            dx = -d * self.px_per_ms
            c1.move("scroll", dx, 0)
            if c2 is not c1:
                c2.move("scroll", dx, 0)
            self._panned_cursor = new_cursor
        self.cursor_ms = new_cursor
        # Text layout and ttk scrollbar updates are comparatively expensive.
        # Keep the canvases at 60fps, but update these auxiliary controls at
        # 30fps so they cannot congest Tk's event queue.
        now = time.monotonic()
        if now - self._play_aux_ui_wall >= 1.0 / 30.0:
            self._play_aux_ui_wall = now
            if self._cursor_text_id is not None:
                try:
                    c1.itemconfigure(self._cursor_text_id, text=_fmt_ms_timestamp(new_cursor))
                except tk.TclError:
                    pass
            self._sync_seek_scrollbar()
        vs = self._view_start()
        if vs < self._rendered_lo or vs + self._visible_ms() > self._rendered_hi:
            self._redraw_timeline()

    def _decode_wave(self, path, token):
        peaks, duration_ms = logic.decode_audio_peaks(path, self.BUCKETS_PER_SEC)
        self.after(0, lambda: self._on_peaks(peaks, duration_ms, token))

    def _on_peaks(self, peaks, duration_ms, token):
        if token != self._wave_token or not self.winfo_exists():
            return  # a newer map was loaded while this decode was running
        if peaks:
            self._peaks = peaks
            self._audio_duration_ms = float(duration_ms)
            self._onsets = None
        else:
            self._wave_msg = "Waveform decode failed"
        # full redraw so the seek scrollbar's range picks up the song length
        self._redraw_timeline()

    # ------------------------------------------------------------------
    # Metronome — tick sounds played along with the song during playback
    # ------------------------------------------------------------------
    def _resolve_metro_sounds(self):
        """Absolute paths to tick1.wav (barline) / tick2.wav (beat), or None
        each if missing. Same _MEIPASS / source-folder resolution as icon.png
        (see _load_logo_image) — under a frozen build `--add-data` extracts
        both into _MEIPASS as real files, so a path works in both modes."""
        base_dir = getattr(sys, "_MEIPASS", os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        out = []
        for fn in ("tick1.wav", "tick2.wav"):
            p = os.path.join(base_dir, fn)
            out.append(p if os.path.isfile(p) else None)
        return out[0], out[1]

    @staticmethod
    def _read_metro_wav(path):
        """Return (PCM samples, channels, rate) for one bundled 16-bit WAV."""
        if not path:
            return None
        try:
            with wave.open(path, "rb") as src:
                if src.getsampwidth() != 2 or src.getcomptype() != "NONE":
                    return None
                channels, rate = src.getnchannels(), src.getframerate()
                samples = array("h")
                samples.frombytes(src.readframes(src.getnframes()))
                if channels > 1:
                    mono = array("h")
                    for i in range(0, len(samples), channels):
                        mono.append(sum(samples[i:i + channels]) // channels)
                    samples, channels = mono, 1
                # The supplied click assets peak around 17-21% of full-scale,
                # so an unmodified stream still sounds quiet. Normalize each
                # click here; its mixer gain is independent of song volume.
                peak = max((abs(sample) for sample in samples), default=0)
                if peak:
                    gain = 30000.0 / peak
                    for i, sample in enumerate(samples):
                        samples[i] = max(-32768, min(32767, int(round(sample * gain))))
                return samples, channels, rate
        except (OSError, wave.Error):
            return None

    def _metro_signature_for(self, duration_ms):
        reds = self._new_redlines()
        grid = tuple((round(r["t"], 6), round(r["bl"], 6),
                      max(1, self._row_meter(r["row"]))) for r in reds)
        return round(duration_ms), grid, self._playback_rate

    def _build_metro_track(self, duration_ms):
        """Render the current 1/1 grid to one continuous PCM audio stream.

        tick1 is overlaid at every barline and tick2 at every other beat.
        Because BASS mixes this stream with the song, canvas stalls cannot
        change when a click reaches the audio device.
        """
        bar_tick = self._read_metro_wav(self._tick1_path)
        beat_tick = self._read_metro_wav(self._tick2_path)
        if not bar_tick or not beat_tick:
            return None
        bar_samples, channels, rate = bar_tick
        beat_samples, beat_channels, beat_rate = beat_tick
        if beat_channels != channels or beat_rate != rate:
            return None

        duration_ms = max(1000.0, float(duration_ms) + 500.0)
        # Change beat spacing, never the samples making up an individual click.
        frame_count = int(math.ceil(duration_ms * rate / (1000.0 * self._playback_rate)))
        mixed = array("h", [0]) * (frame_count * channels)
        for beat_ms, is_barline in self._iter_grid_beats(duration_ms):
            tick = bar_samples if is_barline else beat_samples
            dst = int(round(beat_ms * rate / (1000.0 * self._playback_rate))) * channels
            if dst < 0:
                continue
            limit = min(len(tick), len(mixed) - dst)
            for j in range(limit):
                value = mixed[dst + j] + tick[j]
                mixed[dst + j] = max(-32768, min(32767, value))

        tmp = tempfile.NamedTemporaryFile(prefix="osu_taiko_metronome_",
                                           suffix=".wav", delete=False)
        path = tmp.name
        tmp.close()
        try:
            with wave.open(path, "wb") as dst:
                dst.setnchannels(channels)
                dst.setsampwidth(2)
                dst.setframerate(rate)
                dst.writeframes(mixed.tobytes())
            return path
        except (OSError, wave.Error):
            try:
                os.unlink(path)
            except OSError:
                pass
            return None

    def _remove_metro_track(self):
        path = self._metro_track_path
        self._metro_track_path = None
        self._metro_track_signature = None
        if path:
            try:
                os.unlink(path)
            except OSError:
                pass

    def _prepare_metro_track(self, duration_ms, rate=None):
        signature = self._metro_signature_for(duration_ms)
        if signature != self._metro_track_signature or not self._metro_track_path:
            self._remove_metro_track()
            self._metro_track_path = self._build_metro_track(duration_ms)
            self._metro_track_signature = signature if self._metro_track_path else None
        if not self._metro_track_path:
            raise RuntimeError("Could not prepare metronome audio. Check that tick1.wav and tick2.wav are installed.")
        return self._metro_track_path

    def _on_metronome_toggle(self):
        if self._player is not None:
            try:
                self._player.set_metronome(self.metronome_var.get())
            except Exception as error:
                _show_alert(self, "Playback error", str(error))

    def _iter_grid_beats(self, duration_ms):
        """Yield (time_ms, is_barline) over the current New-value grid."""
        reds = self._new_redlines()
        for i, r in enumerate(reds):
            bl = r["bl"]
            if bl <= 0:
                continue
            meter = max(1, self._row_meter(r["row"]))
            seg_start = math.trunc(r["t"]) if i > 0 else -1e18
            seg_end = math.trunc(reds[i + 1]["t"]) if i + 1 < len(reds) else duration_ms
            lo, hi = max(0.0, seg_start), min(duration_ms, seg_end)
            k = math.ceil((lo - math.trunc(r["t"])) / bl - 1e-9)
            while True:
                t = math.trunc(math.trunc(r["t"]) + k * bl)
                if t >= hi - 1e-6:
                    break
                if t >= lo:
                    yield t, k % meter == 0
                k += 1

    # Song and clicks share one BASS output mixer; only the song is stretched.
    def _toggle_play(self):
        if self._playing:
            self._pause_audio()
            return
        if self._player is not None:
            self._resume_audio()
            return
        if not self.rows:
            _show_alert(self, "No map", "Load a map with timing first.")
            return
        if logic.bass_available():
            self._start_audio()
            return
        if _ask_choice_dialog(self, "BASS required",
                "Offset/Timing Editor playback needs the BASS audio libraries.",
                [("Install automatically", "install"), ("Cancel", "cancel")]) != "install":
            return
        self.app.run_cancellable_job(
            "Installing BASS audio libraries...",
            lambda _cancel: logic.install_bass_bundled(),
            on_success=lambda _result: (self.notify_done("BASS installed."), self._start_audio()),
            on_error=lambda message: _show_alert(self, "Playback error", message),
            cancelled_toast="Installation cancelled.")

    def _audio_path(self):
        folder, _ = self.app.get_diff_files()
        audio = logic.get_audio_filename(folder)
        path = os.path.join(folder, audio) if audio else None
        return path if path and os.path.isfile(path) else None

    def _start_audio(self):
        path = self._audio_path()
        if not path:
            _show_alert(self, "No audio", "Couldn't find this map's audio file.")
            return
        prepared = self._rate_audio_cache.get(path, self._playback_rate)
        if prepared is None:
            self._prepare_rate_audio(path)
            return
        try:
            self._player = BassPlayer(prepared, self._prepare_metro_track, self._playback_rate,
                                      prepared_song=self._playback_rate != 1)
            self._audio_duration_ms = self._player.duration_ms
            self._player.set_volume(self._play_volume)
            self._player.set_metronome(self.metronome_var.get())
            start = max(0.0, self.cursor_ms)
            self._player.seek(start)
            self._player.play()
        except Exception as error:
            self._stop_audio()
            _show_alert(self, "Playback error", str(error))
            return
        self._playing = True
        self.play_btn.set_kind("pause")
        self._reset_play_anchor(start)
        self._redraw_timeline()
        self._tick_play()

    def _resume_audio(self):
        if self._player is None:
            self._start_audio()
            return
        signature = self._metro_signature_for(self._player.duration_ms)
        if signature != self._metro_track_signature:
            self._stop_audio()
            self._start_audio()
            return
        try:
            self._player.set_rate(self._playback_rate)
            self._player.set_volume(self._play_volume)
            self._player.set_metronome(self.metronome_var.get())
            self._player.seek(max(0.0, self.cursor_ms))
            self._player.play()
        except Exception as error:
            self._stop_audio()
            _show_alert(self, "Playback error", str(error))
            return
        self._playing = True
        self.play_btn.set_kind("pause")
        self._reset_play_anchor(max(0.0, self.cursor_ms))
        self._tick_play()

    def _on_playback_destroy(self, event):
        if event.widget is self:
            self._unbind_alt_menu_keys()
            self._cancel_table_animation()
            self._stop_audio()
            self._rate_audio_cache.clear()

    def _prepare_rate_audio(self, path):
        if self._rate_prepare_token is not None:
            return
        if not logic.ffmpeg_available():
            _show_alert(self, "Playback rate", "Install FFmpeg through Settings for high-quality pitch-preserving slow playback.")
            return
        token = object()
        self._rate_prepare_token = token
        rate, loaded_src = self._playback_rate, self._loaded_src
        ffmpeg = logic._resolve_binary("ffmpeg")

        def reset():
            if self._rate_prepare_token is token:
                self._rate_prepare_token = None

        def ready(_path):
            reset()
            if (self.winfo_exists() and self._is_current() and self._loaded_src == loaded_src
                    and self._playback_rate == rate):
                self._start_audio()

        def failed(message):
            reset()
            _show_alert(self, "Playback rate", message)

        self.app.run_cancellable_job(
            f"Preparing high-quality {int(rate * 100)}% playback...",
            lambda cancel: self._rate_audio_cache.prepare(path, rate, ffmpeg, cancel),
            on_success=ready, on_error=failed, on_cancel=reset,
            cancelled_toast="Playback preparation cancelled.")

    def _apply_play_volume(self):
        if self._player is not None:
            try:
                self._player.set_volume(self._play_volume)
            except Exception as error:
                _show_alert(self, "Playback error", str(error))

    def _on_play_volume_change(self, _value):
        self._play_volume = int(float(self.play_volume_scale.get()))
        self._apply_play_volume()

    def _on_play_volume_click(self, event):
        self.play_volume_scale.set(_scale_value_at_x(self.play_volume_scale, event.x))
        return "break"

    def _step_playback_rate(self, direction):
        i = self.PLAYBACK_RATE_OPTIONS.index(self.playback_rate_var.get())
        i = max(0, min(len(self.PLAYBACK_RATE_OPTIONS) - 1, i + direction))
        self.playback_rate_var.set(self.PLAYBACK_RATE_OPTIONS[i])

    def _on_playback_rate_changed(self, *_args):
        label = self.playback_rate_var.get()
        if label not in self.PLAYBACK_RATE_OPTIONS:
            return
        rate = float(label.rstrip("%")) / 100.0
        if rate == self._playback_rate:
            return
        was_playing = self._playing
        if was_playing:
            self._pause_audio()
        self._playback_rate = rate
        # Resume with matching song audio and clean, rate-spaced clicks.
        # Paused/stopped changes are applied lazily by the next Play action.
        if was_playing:
            self._resume_audio()

    def _reset_play_anchor(self, ms):
        now = time.monotonic()
        self._play_anchor_ms = float(ms)
        self._play_anchor_wall = now
        self._play_last_frame_wall = now
        self._play_aux_ui_wall = 0.0
        self._play_floor_ms = float(ms)

    def _pause_audio(self):
        self._playing = False
        try:
            self.play_btn.set_kind("play")
        except tk.TclError:
            pass
        for attr in ("_play_after", "_seek_job"):
            job = getattr(self, attr, None)
            if job is not None:
                try:
                    self.after_cancel(job)
                except Exception:
                    pass
                setattr(self, attr, None)
        self._pending_seek_ms = None
        if self._player is not None:
            self._player.pause()

    def _stop_audio(self):
        try:
            self._pause_audio()
        finally:
            if self._player is not None:
                self._player.close()
            self._player = None
            self._remove_metro_track()

    def _safe_set_time(self, ms):
        if self._player is None:
            return
        try:
            ms = max(0.0, min(float(ms), self._player.duration_ms))
            self._player.seek(ms)
            self._reset_play_anchor(ms)
            self._pan_timeline(ms)
        except Exception as error:
            self._stop_audio()
            _show_alert(self, "Playback error", str(error))

    def _tick_play(self):
        if not self._playing or self._player is None:
            return
        try:
            if self._player.ended():
                self._pan_timeline(self._player.duration_ms)
                self._stop_audio()
                return
            position = self._player.get_time()
        except Exception as error:
            self._stop_audio()
            _show_alert(self, "Playback error", str(error))
            return
        # Input owns the cursor while a coalesced manual seek is pending.
        if self._pending_seek_ms is not None:
            self._play_after = self.after(self.PLAY_TICK_MS, self._tick_play)
            return
        now = time.monotonic()
        frame_dt = max(0.001, now - self._play_last_frame_wall)
        self._play_last_frame_wall = now
        est = self._play_anchor_ms + (now - self._play_anchor_wall) * 1000 * self._playback_rate
        # The native output clock already accounts for buffering. Keep visual
        # motion smooth with a bounded correction; no device-latency guesses.
        alpha = 1.0 - math.exp(-frame_dt / self.PLAYHEAD_SMOOTH_TAU)
        limit = frame_dt * 40 * self._playback_rate
        correction = max(-limit, min(limit, (position - est) * alpha))
        self._play_anchor_ms += correction
        est = max(est + correction, self._play_floor_ms, self._panned_cursor)
        self._pan_timeline(est)
        work_ms = (time.monotonic() - now) * 1000
        self._play_after = self.after(max(1, round(self.PLAY_TICK_MS - work_ms)), self._tick_play)

    def _audio_seek_to_cursor(self):
        """Coalesce drag/wheel events without fighting the playback cursor."""
        if not self._playing:
            return
        self._pending_seek_ms = max(0.0, self.cursor_ms)
        if self._seek_job is not None:
            self.after_cancel(self._seek_job)
        self._seek_job = self.after(110, self._flush_pending_seek)

    def _flush_pending_seek(self):
        self._seek_job = None
        target = self._pending_seek_ms
        self._pending_seek_ms = None
        if self._playing and target is not None:
            self._safe_set_time(target)

    # ---- timeline input ----
    #
    # The "current time" line is pinned at _cursor_x(); every scroll moves
    # cursor_ms and the visible window follows. Dragging a red line still
    # edits its Offset; dragging empty space scrolls; a plain click
    # brings the clicked instant onto the current-time line.
    def _tl_press(self, e):
        self.timeline.focus_set()   # so ← → arrow keys step the timeline
        self._drag_x0 = e.x
        self._drag_cursor0 = self.cursor_ms
        self._drag_moved = False
        self._drag_red = None
        self._drag_in_wave = e.y >= self.TIMELINE_H
        if self._drag_in_wave:
            return  # waveform drags seek; they never grab timing markers
        if self.timeline_locked_var.get() or not self.advanced_timing_var.get():
            return   # locked: mouse can only seek, never grab a red line
        for r in self._new_redlines():
            if abs(self._t_to_x(r["t"]) - e.x) <= 5:
                self._drag_red = r["row"]
                break

    def _tl_motion(self, e):
        if abs(e.x - self._drag_x0) > 2:
            self._drag_moved = True
        if self._drag_red is not None:
            t = self._snap_t(self._x_to_t(e.x), exclude=self._drag_red)
            self._drag_red["noff_var"].set(_fmt_ms_timestamp(t))
        else:
            self.cursor_ms = self._drag_cursor0 - (e.x - self._drag_x0) / self.px_per_ms
            self._clamp_cursor()
            self._redraw_timeline()
            self._audio_seek_to_cursor()

    def _tl_release(self, e):
        if self._suppress_release:
            self._suppress_release = False
            self._drag_red = None
            return
        if self._drag_red is None and not self._drag_moved:
            self.cursor_ms = self._x_to_t(e.x)
            self._clamp_cursor()
            self._redraw_timeline()
            self._audio_seek_to_cursor()
        self._drag_red = None

    def _wave_release(self, _e):
        """Release on the waveform. Unlike the timeline, a plain click here
        must NOT seek — only a drag does (applied live in `_tl_motion`), and a
        double-click toggles amplitude/onset view. So just clear drag state."""
        self._suppress_release = False
        self._drag_red = None

    def _tl_double(self, e):
        """Double-click a barline/section → scroll that timing point's row
        to the top of the table."""
        if not self.advanced_timing_var.get():
            return
        self._suppress_release = True
        reds = self._new_redlines()
        if not reds:
            return
        t = self._x_to_t(e.x)
        gov = reds[0]
        for r in reds:
            if r["t"] <= t + 1e-6:
                gov = r
            else:
                break
        self._scroll_row_to_top(gov["row"])

    def _scroll_row_to_top(self, row):
        if row["_deleted"]:
            return
        self._cancel_table_animation()
        _, y = self.table_canvas.coords(row["item"])
        self._move_table_view(self.table_canvas.yview_moveto, y / self._table_content_height)

    def _jump_to_row(self, row):
        """Double-click a row's Old offset → bring that red line onto the
        current-time line."""
        t = self._f_off(row["noff_var"])
        if t is None:
            return
        self.cursor_ms = t
        self._clamp_cursor()
        self._redraw_timeline()
        self._audio_seek_to_cursor()

    def _tick_ms(self):
        _base, unit = self._snap_unit_at(self.cursor_ms)
        return unit if unit and unit > 0 else 500.0

    def _step_cursor(self, direction):
        """Move the current-time line one tick (one bar in "None" mode) and
        keep it snapped to the grid. The back/forward buttons, arrow keys and
        mouse wheel all funnel through here."""
        base, unit = self._snap_unit_at(self.cursor_ms)
        if base is None or unit <= 0:
            self.cursor_ms += direction * 500.0
        else:
            k = osu_parser.stable_round((self.cursor_ms - base) / unit)
            self.cursor_ms = math.trunc(math.trunc(base) + (k + direction) * unit)
        self._clamp_cursor()
        self._redraw_timeline()
        self._audio_seek_to_cursor()
        return "break"

    def _tl_wheel(self, e):
        # reversed: wheel up scrolls back in time
        self._step_cursor(-1 if e.delta > 0 else 1)

    def _tl_wheel_like(self, e, direction):
        self._step_cursor(-1 if direction > 0 else 1)

    def _copy_current_timestamp(self):
        timestamp = _fmt_ms_timestamp(self.cursor_ms)
        self.clipboard_clear()
        self.clipboard_append(timestamp)
        self.notify_done(f"Copied {timestamp}")

    def _tl_wheel_alt(self, e):
        # Zoom about the current-time line (cursor_ms stays put).
        factor = 1.25 if e.delta > 0 else 1 / 1.25
        self.px_per_ms = max(0.004, min(4.0, self.px_per_ms * factor))
        self._redraw_timeline()
        return "break"

    def _tl_wheel_ctrl(self, e):
        self._step_divisor(1 if e.delta > 0 else -1)

    # ---- horizontal scrollbars ----
    def _table_xview(self, *args):
        self._move_table_view(self.table_canvas.xview, *args)
        # match by pixel (same scrollregion width) rather than by forwarding
        # the same fraction to a canvas of a slightly different content width
        self.hdr_canvas.xview_moveto(self.table_canvas.xview()[0])

    def _seek_scroll(self, *args):
        total = max(1.0, self._total_ms())
        vis = self._visible_ms()
        if args[0] == "moveto":
            left = float(args[1]) * total
        else:  # ("scroll", n, "units"|"pages")
            n = int(args[1])
            unit = vis * (0.08 if args[2] == "units" else 0.9)
            left = self._view_start() + n * unit
        self.cursor_ms = left + self.CURSOR_FRAC * vis
        self._clamp_cursor()
        self._redraw_timeline()
        self._audio_seek_to_cursor()

    def _sync_seek_scrollbar(self):
        sb = getattr(self, "seek_scroll", None)
        if sb is None:
            return
        total = max(1.0, self._total_ms())
        vs = self._view_start()
        vis = self._visible_ms()
        lo = max(0.0, min(1.0, vs / total))
        hi = max(lo, min(1.0, (vs + vis) / total))
        sb.set(lo, hi)

    # ------------------------------------------------------------------
    # Apply
    # ------------------------------------------------------------------
    def _apply(self):
        if not self.advanced_timing_var.get():
            self._apply_offset()
            return
        if not self.require_map():
            return
        folder, _diffs = self.app.get_diff_files()
        targets = self.diff_list.selected()
        if not targets:
            _show_alert(self, "Nothing selected",
                        "Tick at least one difficulty in the \"Apply to\" list first.")
            return
        if not self._visible_rows():
            _show_alert(self, "No timing", "This map has no red (timing) lines to edit.")
            return

        if self._states_equal(self._capture_state(), self._initial_state):
            _show_alert(self, "No change", "Nothing has been changed yet.")
            return

        segments = []
        for r in sorted(self._visible_rows(), key=lambda rr: self._f_off(rr["noff_var"]) or 0.0):
            nt = self._f_off(r["noff_var"])
            bl = self._row_beat_length(r)
            if nt is None or bl is None:
                _show_alert(self, "Invalid value",
                            "Every row needs a valid Offset and a positive BPM.")
                return
            segments.append({
                "old_time": None if r["is_new"] else r["old_time"],
                "old_beat_length": None if r["is_new"] else r["old_bl"],
                "new_time": nt, "new_beat_length": bl,
                "omit_barline": bool(r["bl_var"].get()), "is_new": r["is_new"],
                "meter": self._row_meter(r), "sample_set": r["sample_set"],
                "sample_index": r["sample_index"], "volume": r["volume"],
                "effects": r["effects"],
            })
        if not any(not s["is_new"] for s in segments):
            _show_alert(self, "No timing",
                        "Leave at least one existing red line to retime against.")
            return

        resnap_equalise = bool(self.resnap_equalise_var.get())

        if not _confirm_partial_diff_apply(self, self.diff_list, "timing"):
            return
        self.apply_btn.configure(state="disabled")
        self.status_var.set("Retiming...")

        def work():
            try:
                logic.apply_advanced_timing(folder, targets, segments,
                                            resnap_equalise=resnap_equalise)
            except Exception as exc:
                err = str(exc)
                self.after(0, lambda: self._apply_failed(err))
                return
            self.after(0, self._apply_done)

        threading.Thread(target=work, daemon=True).start()

    def _apply_offset(self):
        if not self.require_map():
            return
        folder, _ = self.app.get_diff_files()
        targets = self.diff_list.selected()
        if not targets:
            _show_alert(self, "Nothing selected", "Tick at least one difficulty.")
            return
        try:
            delta = int(float(self.offset_controls.change_var.get()))
        except (ValueError, OverflowError):
            _show_alert(self, "Invalid value", "Change must be a number.")
            return
        if delta == 0:
            _show_alert(self, "No change", "Change is 0 — nothing to apply.")
            return
        if not _confirm_partial_diff_apply(self, self.diff_list, "timing"):
            return
        self.apply_btn.configure(state="disabled")
        self.status_var.set("Shifting offset...")

        def work():
            try:
                logic.apply_offset(folder, targets, delta)
            except Exception as exc:
                err = str(exc)
                self.after(0, lambda: self._apply_failed(err))
                return
            self.after(0, lambda: self._offset_apply_done(len(targets), delta))

        threading.Thread(target=work, daemon=True).start()

    def _offset_apply_done(self, count, delta):
        self.status_var.set("")
        self.apply_btn.configure(state="normal")
        self.notify_done(f"Shifted {count} difficulty file(s) by {delta} ms.")
        self._loaded_src = None
        self._load_map()

    def _apply_failed(self, err):
        self.apply_btn.configure(state="normal")
        self.status_var.set("")
        _show_alert(self, "Error", err)

    def _apply_done(self):
        n = len(self.diff_list.selected())
        self.status_var.set("")
        self.apply_btn.configure(state="normal")
        self.notify_done(f"Retimed {n} difficulty file(s).")
        # Reload from disk so the table + timeline reflect the new timing.
        self._loaded_src = None
        self._load_map()
