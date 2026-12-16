"""Pattern editor UI components."""

from fractions import Fraction
import tkinter as tk
from tkinter import ttk
import osu_parser
import tools_logic as logic
from .dialogs import (
    _show_alert,
)
from .pattern_card import (
    PatternCard,
)
from .theme import (
    FRONT_BG,
    FRONT_BORDER,
    FRONT_TEXT,
    FRONT_TEXT_MUTED,
    LIGHT_ACCENT,
    LIGHT_ACCENT_HOVER,
    LIGHT_ACCENT_SOFT,
)
from .widgets import (
    InfoIcon,
    LightDropdown,
    _make_accent_button,
    _make_ghost_button,
    _make_light_entry,
    _position_over_window,
)


class ManualPatternWindow(tk.Toplevel):
    """Modal editor behind Pattern Gallery's "Manually Add Pattern" button
    — builds a pattern by clicking directly on an abstract beat-grid
    timeline instead of capturing a selection from a running osu! editor.
    Grid positions are tracked as exact `Fraction`s (not floats) so a note
    placed under one snap divisor still lines up correctly if the divisor
    is changed afterward — only float when handing offsets off to
    tools_logic at Save time.

    Three mutually exclusive modes (self.mode / self.mode_var, hotkeys 1/2,
    3-and-4 for Special, guarded against hijacking text fields — see
    _guard_focus):

    - **Note** (default, hotkey 2): the phantom cursor preview is shown.
      Clicking an empty tick places a note with the current "brush"
      (Don/Kat × Finisher/normal); clicking an existing note REPLACES it
      with the brush instead of selecting it. Right-click deletes
      whichever note is under the cursor. R/W (Don/Kat) and E (Finisher)
      toggle the brush for notes placed from now on.
    - **Select** (hotkey 1): no phantom preview. Clicking a note selects
      it (yellow border) — Ctrl+click toggles a multi-selection,
      Shift+click range-selects, same model as PatternGalleryFrame's card
      selection. Pressing and dragging a note's head/body moves it (both
      endpoints, preserving length, for a slider/spinner); dragging a
      slider/spinner's tail instead resizes it. Delete or right-click
      removes the current selection; Ctrl+D or clicking an empty tick
      deselects. R/W (Don/Kat) and E (Finisher) retype whichever notes are
      currently selected, in place (skipping fields that don't apply to a
      given kind).
    - **Special** (hotkeys 3 and 4): places a slider (drumroll) or spinner
      (balloon) via a click/move/click gesture instead of one click — the
      first click sets the head and the object stretches live to follow
      the cursor (see _begin_span_placement/_update_placing_tail) until a
      second click (anywhere) sets the tail; right-click cancels a
      placement in progress instead. Pressing 3 or 4 again while already
      in Special toggles which kind it places.

    The snap divisor (dropdown/‹›/Ctrl+scroll over the timeline)
    live-applies to the grid immediately — no separate Apply step."""

    BEATS_SHOWN = 4
    PX_PER_BEAT = 160
    MARGIN = 30
    CANVAS_H = 140
    TICK_BASE_Y = 120     # ticks rise upward from this baseline

    # Taller/bolder = coarser subdivision, matching the editor's own
    # snap-color convention (see osu_parser.DIVISOR_BASES) as closely as a
    # 6-color simplification can: 1/1 is always shown (black); 1/3 and 1/6
    # share orange since neither aligns with the 1/2 grid; 1/12-exclusive
    # positions (not shared with 1/2/1/3/1/4/1/6) get their own gray tier.
    TICK_HEIGHTS = {"black": 70, "red": 55, "orange": 45, "blue": 40, "yellow": 25, "gray": 20}
    TICK_COLORS = {"black": "black", "red": PatternCard.DON_COLOR, "orange": "#f5a623",
                   "blue": PatternCard.KAT_COLOR, "yellow": "#d4b106", "gray": "#999999"}
    SELECTED_OUTLINE = "#f2c200"

    # 1.5x PatternCard's own note radii — this editor's sprites are
    # deliberately bigger than the gallery card thumbnails for easier
    # clicking on a spread-out beat grid.
    NORMAL_RADIUS = PatternCard.NORMAL_RADIUS * 1.5
    FINISHER_RADIUS = PatternCard.FINISHER_RADIUS * 1.5
    # A slider/spinner's tail is drawn smaller than its head so it reads
    # as a secondary marker instead of visually competing with the head —
    # its click/drag target stays full-size underneath (see _draw_span_sprite).
    # Colors and this scale are canonically defined on PatternCard (see its
    # own class docstring/constants) — reused here the same way DON_COLOR/
    # KAT_COLOR already are, so the gallery thumbnail and this editor never
    # drift out of sync with each other.
    TAIL_RADIUS_SCALE = PatternCard.TAIL_RADIUS_SCALE
    SLIDER_HEAD_COLOR = PatternCard.SLIDER_HEAD_COLOR
    SLIDER_BODY_COLOR = PatternCard.SLIDER_BODY_COLOR
    SPINNER_HEAD_COLOR = PatternCard.SPINNER_HEAD_COLOR
    SPINNER_BODY_COLOR = PatternCard.SPINNER_BODY_COLOR

    # Fraction of the real color kept when blending the phantom preview
    # toward the canvas background (see _blend_toward_bg) — lower = more
    # see-through.
    PHANTOM_ALPHA = 0.45

    DIVISOR_OPTIONS = ["1/2", "1/3", "1/4", "1/6", "1/8", "1/12"]
    DIVISOR_DENOMS = {"1/2": 2, "1/3": 3, "1/4": 4, "1/6": 6, "1/8": 8, "1/12": 12}

    def __init__(self, master, gallery, existing_name=None):
        super().__init__(master)
        # Hide the default-sized Toplevel until its contents and final
        # position are ready, so layout updates cannot flash a ghost window.
        self.withdraw()
        self.gallery = gallery
        # Set when opened via a PatternCard's "Edit" context-menu action —
        # _save() then overwrites this pattern in place (same list position
        # in the library) instead of adding a new one. None for the
        # ordinary "Manually Add Pattern" button flow.
        self._editing_original_name = existing_name
        existing_entry = logic.get_pattern(existing_name) if existing_name else None
        if existing_entry is not None:
            header_text = f"Edit Pattern — {existing_entry['name']}"
        else:
            header_text = "Manually Add Pattern"
        self.title(header_text)
        self.configure(bg=FRONT_BG)
        self.resizable(False, False)

        # Each note is {"kind": "note"|"slider"|"spinner", "pos": Fraction,
        # "is_kat": bool, "is_finisher": bool, "end_pos": Fraction|None}.
        # "end_pos" (the tail) is only set for slider/spinner; "is_kat"
        # only means anything for a plain "note"; "is_finisher" only means
        # anything for "note"/"slider" — spinners have no finisher variant.
        load_truncated = False
        if existing_entry is not None:
            self.notes, load_truncated = self._notes_from_entry(existing_entry)
        else:
            self.notes = []
        self.selected_note_ids = set()   # id(note) — notes are unhashable dicts, see CLAUDE.md
        self._range_anchor_id = None     # id of the last plain/ctrl-clicked note, for Shift-click
        self._phantom_item = None
        self._hover_pos = None           # last hovered tick position, for restoring the phantom after a redraw
        self._drag_note = None           # note currently being dragged/resized in Select mode, if any
        self._drag_group = []            # every note moving with it (the whole selection, when the pressed note is part of a multi-selection)
        self._drag_moved = False
        self._bg_drag_start = None       # Fraction: where a Select-mode background (box-select) drag began
        self._bg_drag_current = None     # Fraction: its current cursor position, for the overlay/range
        self._bg_drag_moved = False
        self.brush_kat = False
        self.brush_finisher = False
        self.current_divisor = self._initial_divisor(existing_entry)
        self.divisor_var = tk.StringVar(value=self.current_divisor)
        # Editing an existing pattern defaults to Select mode (you're most
        # likely reviewing/adjusting what's already there, not immediately
        # placing new notes that could replace one by accident); a fresh
        # "Manually Add Pattern" still defaults to Note mode.
        self.mode = "select" if existing_entry is not None else "note"
        self.mode_var = tk.StringVar(value=self.mode)
        self.special_kind = "slider"     # which kind Special mode currently places: "slider" or "spinner"
        self._placing_note = None        # the slider/spinner currently being stretched to its tail, if any
        # BEATS_SHOWN is always the class default (4) here — every editor,
        # whether adding fresh or editing an existing pattern, shows
        # exactly the same fixed-length timeline. A pattern loaded for
        # editing that ran longer than this gets truncated to fit (see
        # _notes_from_entry) rather than the window growing to match it.

        header_row = tk.Frame(self, bg=FRONT_BG)
        header_row.pack(fill="x", padx=16, pady=(14, 6))
        tk.Label(header_row, text=header_text, bg=FRONT_BG, fg=FRONT_TEXT,
                 font=("Segoe UI", 14, "bold")).pack(side="left")

        top = tk.Frame(self, bg=FRONT_BG)
        top.pack(fill="x", padx=16, pady=(0, 6))
        tk.Label(top, text="Pattern name:", bg=FRONT_BG, fg=FRONT_TEXT,
                 font=("Segoe UI", 11)).pack(side="left")
        self.name_var = tk.StringVar(value=existing_entry["name"] if existing_entry is not None else "")
        _make_light_entry(top, textvariable=self.name_var, width=26).pack(
            side="left", padx=(6, 16), ipady=3)

        divisor_row = tk.Frame(top, bg=FRONT_BG)
        divisor_row.pack(side="right")
        _make_ghost_button(divisor_row, "‹", lambda: self._step_divisor(-1),
                            width=2, padx=8, pady=4).pack(side="left")
        self.divisor_combo = LightDropdown(divisor_row, self.divisor_var,
                                            values=self.DIVISOR_OPTIONS, width=5)
        self.divisor_combo.pack(side="left", padx=4)
        _make_ghost_button(divisor_row, "›", lambda: self._step_divisor(1),
                            width=2, padx=8, pady=4).pack(side="left")
        # Live-applies as soon as the divisor changes — via the dropdown,
        # the ‹›  steppers (which just call divisor_var.set()), or
        # Ctrl+scroll on the canvas — no separate Apply button anymore.
        self.divisor_var.trace_add("write", self._on_divisor_changed)

        # Mode selector — a small segmented-button row built from plain
        # tk.Button rather than ttk.Radiobutton + the "Toolbutton" style
        # the row used before: Windows' native theme renders Toolbutton
        # chrome (sunken/raised) the same way it renders a Checkbutton's
        # tick — ignoring color style overrides (see CLAUDE.md "Why custom
        # widgets instead of ttk styles"). Clicking one still just sets
        # mode_var directly, same as before; the existing trace below still
        # drives the actual mode switch, this one only repaints colors.
        mode_row = tk.Frame(self, bg=FRONT_BG)
        mode_row.pack(fill="x", padx=16, pady=(0, 6))
        self._mode_buttons = {}
        for value, label in (("select", "Select (1)"), ("note", "Note (2)"), ("special", "Special (3/4)")):
            btn = tk.Button(mode_row, text=label, font=("Segoe UI", 10, "bold"),
                             relief="flat", bd=0, cursor="hand2", padx=14, pady=6,
                             command=lambda v=value: self.mode_var.set(v))
            btn.pack(side="left", padx=(0, 6))
            self._mode_buttons[value] = btn
        self.mode_var.trace_add("write", self._on_mode_changed)
        self.mode_var.trace_add("write", self._sync_mode_buttons)
        self._sync_mode_buttons()

        status_row = tk.Frame(self, bg=FRONT_BG)
        status_row.pack(fill="x", padx=16, pady=(0, 8))
        self.status_var = tk.StringVar()
        tk.Label(status_row, textvariable=self.status_var, bg=FRONT_BG, fg=FRONT_TEXT,
                 font=("Segoe UI", 11, "bold")).pack(side="left")
        status_info = InfoIcon(status_row, "The control is the same as on osu!stable's "
                                            "default.")
        status_info.configure(bg=FRONT_BG)
        status_info.pack(side="left", padx=(6, 0))

        canvas_w = self.MARGIN * 2 + self.BEATS_SHOWN * self.PX_PER_BEAT
        # bg stays literal "white" (== FRONT_CARD_BG) — deliberately not
        # themed any further: _blend_toward_bg's phantom-preview blending
        # and the invisible tick/tail hit-test rectangles drawn in _redraw/
        # _draw_span_sprite both assume this canvas's background is
        # exactly #ffffff (see their own docstrings) and would silently
        # break — the hit rectangles would become visible, and the phantom
        # would blend toward the wrong color — if this became any other
        # shade. Only the outer highlight ring is safe to recolor.
        self.canvas = tk.Canvas(self, width=canvas_w, height=self.CANVAS_H, bg="white",
                                 highlightthickness=1, highlightbackground=FRONT_BORDER, cursor="hand2")
        self.canvas.pack(padx=16, pady=(0, 10))
        self.canvas.bind("<Motion>", self._on_canvas_motion)
        self.canvas.bind("<Leave>", self._on_canvas_leave)
        self.canvas.bind("<Control-MouseWheel>", self._on_ctrl_scroll)
        self.canvas.bind("<Control-Button-4>", self._on_ctrl_scroll)
        self.canvas.bind("<Control-Button-5>", self._on_ctrl_scroll)

        btn_row = tk.Frame(self, bg=FRONT_BG)
        btn_row.pack(fill="x", padx=16, pady=(0, 16))
        tk.Label(btn_row, text="E: finisher toggle - R or W: don/kat toggle", bg=FRONT_BG,
                 fg=FRONT_TEXT_MUTED, font=("Segoe UI", 9)).pack(side="left")
        _make_accent_button(btn_row, "Save Pattern", self._save).pack(side="right")

        self.bind("<r>", self._on_r_key)
        self.bind("<R>", self._on_r_key)
        self.bind("<w>", self._on_r_key)
        self.bind("<W>", self._on_r_key)
        self.bind("<e>", self._on_e_key)
        self.bind("<E>", self._on_e_key)
        self.bind("<Delete>", self._on_delete_key)
        self.bind("<Control-d>", self._on_ctrl_d)
        self.bind("<Control-D>", self._on_ctrl_d)
        self.bind("<Key-1>", lambda e: self._set_mode_hotkey("select"))
        self.bind("<Key-2>", lambda e: self._set_mode_hotkey("note"))
        # 3 and 4 both enter Special mode; pressing either one again while
        # already there toggles what it places (slider <-> spinner) instead
        # of just re-selecting the same mode.
        self.bind("<Key-3>", self._on_special_hotkey)
        self.bind("<Key-4>", self._on_special_hotkey)
        self.bind("<Escape>", lambda e: self.destroy())

        self._update_status()
        self._redraw()

        _position_over_window(self, master)
        self.transient(master)
        self.deiconify()
        self.lift()
        self.focus_force()
        self.grab_set()

        if load_truncated:
            _show_alert(self,
                "Pattern truncated",
                f'"{existing_entry["name"]}" had notes beyond this editor\'s '
                f"{self.BEATS_SHOWN}-beat timeline — they've been removed so "
                f"everything loaded fits on the grid.")

    # ------------------------------------------------------------------
    # Loading an existing pattern for editing (PatternCard's "Edit" action)
    # ------------------------------------------------------------------
    def _notes_from_entry(self, entry: dict) -> tuple:
        """Converts a stored pattern entry's objects back into this
        editor's internal note-dict format (see the class docstring).
        Every editor instance shows the same fixed BEATS_SHOWN-beat
        timeline (see __init__) — an object starting beyond that is
        dropped entirely, and a span object (slider/spinner) that starts
        within range but would otherwise *end* beyond it gets its tail
        clamped to fit instead, so nothing loaded ever sits off the
        visible (and clickable) grid. Returns (notes, truncated: bool)."""
        notes = []
        truncated = False
        limit = Fraction(self.BEATS_SHOWN)
        for obj in entry["objects"]:
            if obj["obj_type"] & 2:
                kind = "slider"
            elif obj["obj_type"] & 8:
                kind = "spinner"
            else:
                kind = "note"
            pos = self._offset_to_fraction(obj, use_end=False)
            if pos > limit:
                truncated = True
                continue
            is_kat = kind == "note" and bool(obj["hit_sound"] & (osu_parser.HS_WHISTLE | osu_parser.HS_CLAP))
            is_finisher = kind != "spinner" and bool(obj["hit_sound"] & osu_parser.HS_FINISH)
            end_pos = None
            if kind != "note":
                if obj.get("end_offset_ms") is not None:
                    end_pos = self._offset_to_fraction(obj, use_end=True)
                else:
                    # A slider captured from a real map with no recorded
                    # duration (see PatternCard._draw_span's own note on
                    # this) — give it some visible, editable length rather
                    # than a zero-length object with nothing to grab.
                    denom = self.DIVISOR_DENOMS[self.current_divisor] if hasattr(self, "current_divisor") else 4
                    end_pos = pos + Fraction(1, denom)
                if end_pos > limit:
                    end_pos = limit
                    truncated = True
                    if end_pos <= pos:
                        continue  # no room left for even a minimal tail — drop it
            notes.append({"kind": kind, "pos": pos, "is_kat": is_kat,
                          "is_finisher": is_finisher, "end_pos": end_pos})
        return notes, truncated

    @staticmethod
    def _offset_to_fraction(obj: dict, use_end: bool) -> Fraction:
        """offset_beats (when recorded) is authoritative — it's exactly
        what this editor itself works in. Falls back to offset_ms divided
        by the manual-pattern reference tempo for older patterns that
        predate offset_beats, or to the source map's own (unrelated) BPM
        for a real capture; either way, limit_denominator snaps the
        result onto the nearest grid position this editor actually
        supports, since a real capture's timing won't generally land on a
        clean fraction the way something built in this editor already does."""
        beats_key = "end_offset_beats" if use_end else "offset_beats"
        ms_key = "end_offset_ms" if use_end else "offset_ms"
        if obj.get(beats_key) is not None:
            val = obj[beats_key]
        else:
            val = obj[ms_key] / logic.MANUAL_PATTERN_REFERENCE_BEAT_LENGTH
        return Fraction(val).limit_denominator(48)

    def _initial_divisor(self, entry) -> str:
        if entry is not None:
            divisor = entry.get("snap_divisor")
            if divisor in self.DIVISOR_OPTIONS:
                return divisor
        return "1/4"

    def _beats_to_x(self, beats) -> float:
        return self.MARGIN + float(beats) * self.PX_PER_BEAT

    def _pos_from_x(self, canvas_x: float) -> Fraction:
        """Snaps a canvas-local x coordinate to the nearest tick at the
        current divisor, clamped to the visible range — shared by the
        hover-preview (_on_canvas_motion) and note-dragging (Select mode)
        so both snap identically."""
        denom = self.DIVISOR_DENOMS[self.current_divisor]
        beats = (canvas_x - self.MARGIN) / self.PX_PER_BEAT
        total_ticks = max(0, min(self.BEATS_SHOWN * denom, round(beats * denom)))
        return Fraction(total_ticks, denom)

    def _level_for_pos(self, pos: Fraction) -> str:
        """Snap-color tier for an arbitrary beat position, independent of
        which divisor is currently on display — a note keeps the color it
        was placed at even if you later switch to a coarser/finer divisor
        view (see the class docstring re: exact Fraction positions)."""
        frac = pos - int(pos)
        if frac == 0:
            return "black"
        d = frac.denominator
        if d == 2:
            return "red"
        if d == 4:
            return "blue"
        if d == 8:
            return "yellow"
        if d == 12:
            return "gray"
        return "orange"  # d in (3, 6) — the only other denominators offered

    def _note_y(self) -> float:
        """A single fixed row — the vertical midpoint of the 1/1 (black,
        tallest) tick — for every note regardless of which tick it's on.
        Positioning each note at its own tick's (varying) height instead
        made placed notes zigzag up and down depending on their snap tier,
        which read as messy rather than as a clean row of notes."""
        return self.TICK_BASE_Y - self.TICK_HEIGHTS["black"] / 2

    def _step_divisor(self, delta):
        i = self.DIVISOR_OPTIONS.index(self.divisor_var.get())
        i = max(0, min(len(self.DIVISOR_OPTIONS) - 1, i + delta))
        self.divisor_var.set(self.DIVISOR_OPTIONS[i])  # triggers _on_divisor_changed via the trace

    def _on_divisor_changed(self, *_args):
        self.current_divisor = self.divisor_var.get()
        self._redraw()

    def _on_ctrl_scroll(self, event):
        if getattr(event, "num", None) == 4 or getattr(event, "delta", 0) > 0:
            self._step_divisor(1)
        elif getattr(event, "num", None) == 5 or getattr(event, "delta", 0) < 0:
            self._step_divisor(-1)

    def _guard_focus(self) -> bool:
        """True while a text-entry-ish widget has keyboard focus — used to
        keep R/W/E/Delete/the 1-2-3 mode hotkeys from hijacking normal
        typing (e.g. in the name field)."""
        return isinstance(self.focus_get(), (tk.Entry, tk.Spinbox, tk.Text, ttk.Combobox))

    def _set_mode_hotkey(self, mode: str):
        if self._guard_focus():
            return
        self.mode_var.set(mode)  # triggers _on_mode_changed via the trace

    def _on_special_hotkey(self, _event=None):
        """3 and 4 both share this: entering Special mode is the first
        press's job; a second press, once already there, instead toggles
        which kind it places — same spirit as _set_mode_hotkey but with an
        extra action layered on for a mode that has two sub-kinds."""
        if self._guard_focus():
            return
        if self.mode == "special":
            self._cancel_placing()  # switching kind mid-placement abandons it, same as switching modes
            self.special_kind = "spinner" if self.special_kind == "slider" else "slider"
            self._redraw()
            self._refresh_phantom()
        else:
            self.mode_var.set("special")

    def _on_mode_changed(self, *_args):
        self._cancel_placing()
        self.mode = self.mode_var.get()
        # Selection only means anything in Select mode — leaving it means
        # dropping it, so switching away doesn't leave a stale yellow
        # border showing (or a stale selection Delete/right-click could
        # act on) in a mode that no longer has a selection concept.
        if self.mode != "select":
            self.selected_note_ids = set()
            self._range_anchor_id = None
        self._redraw()

    def _sync_mode_buttons(self, *_args):
        """Repaints the mode_row segmented buttons so the active mode
        reads as a solid indigo-filled button and the other two as soft
        ghost buttons — the color half of the "Toolbutton" look this row
        used to get for free from ttk, now done by hand (see __init__)."""
        active = self.mode_var.get()
        for value, btn in self._mode_buttons.items():
            if value == active:
                btn.configure(bg=LIGHT_ACCENT, fg="#ffffff",
                               activebackground=LIGHT_ACCENT_HOVER, activeforeground="#ffffff")
            else:
                btn.configure(bg=LIGHT_ACCENT_SOFT, fg=LIGHT_ACCENT,
                               activebackground=LIGHT_ACCENT_SOFT, activeforeground=LIGHT_ACCENT)

    def _on_r_key(self, _event=None):
        if self._guard_focus():
            return
        if self.mode == "note":
            self.brush_kat = not self.brush_kat
            self._refresh_phantom()
        elif self.mode == "select":
            # Don/Kat only means anything for a plain note — a slider or
            # spinner in the current selection is left untouched.
            for note in self.notes:
                if id(note) in self.selected_note_ids and note["kind"] == "note":
                    note["is_kat"] = not note["is_kat"]
        self._redraw()

    def _on_e_key(self, _event=None):
        if self._guard_focus():
            return
        if self.mode in ("note", "special"):
            # Shared brush toggle: sets the finisher for whatever gets
            # placed next — a plain note or a slider in Note/Special mode
            # respectively. Meaningless for spinners (no finisher variant)
            # but harmless to track regardless of which kind is current.
            self.brush_finisher = not self.brush_finisher
            self._refresh_phantom()
        elif self.mode == "select":
            # Spinners have no finisher variant, so they're skipped here
            # even if selected alongside notes/sliders that do.
            for note in self.notes:
                if id(note) in self.selected_note_ids and note["kind"] != "spinner":
                    note["is_finisher"] = not note["is_finisher"]
        self._redraw()

    def _on_ctrl_d(self, _event=None):
        self._deselect_all()

    def _on_delete_key(self, _event=None):
        if self._guard_focus():
            return
        self._delete_selected()

    def _delete_selected(self):
        if not self.selected_note_ids:
            return
        self.notes = [n for n in self.notes if id(n) not in self.selected_note_ids]
        self.selected_note_ids = set()
        self._range_anchor_id = None
        self._redraw()

    def _delete_object(self, note: dict):
        """Removes exactly this one object, independent of selection — it
        doesn't need to be selected first, and deleting it doesn't select
        (or need to touch) anything else. Only cleans up self.selected_note_ids/
        _range_anchor_id if this object happened to already be part of them,
        so nothing stale is left pointing at a note that no longer exists."""
        if note in self.notes:
            self.notes.remove(note)
        self.selected_note_ids.discard(id(note))
        if self._range_anchor_id == id(note):
            self._range_anchor_id = None
        self._redraw()

    def _update_status(self):
        if self.mode == "note":
            kind = "Kat" if self.brush_kat else "Don"
            suffix = " + Finisher" if self.brush_finisher else ""
            self.status_var.set(f"Note mode — placing: {kind}{suffix}")
        elif self.mode == "select":
            n = len(self.selected_note_ids)
            self.status_var.set(f"Select mode — {n} selected" if n else "Select mode — nothing selected")
        else:
            kind = "Slider" if self.special_kind == "slider" else "Spinner"
            suffix = " + Finisher" if (self.special_kind == "slider" and self.brush_finisher) else ""
            self.status_var.set(f"Special mode — placing: {kind}{suffix}")

    def _find_note_at(self, pos: Fraction):
        for note in self.notes:
            if note["pos"] == pos:
                return note
        return None

    def _deselect_all(self):
        if self.selected_note_ids:
            self.selected_note_ids = set()
            self._redraw()
        self._range_anchor_id = None

    def _ordered_note_ids(self):
        return [id(n) for n in sorted(self.notes, key=lambda n: n["pos"])]

    # ------------------------------------------------------------------
    # Click handling — behavior forks entirely on the current mode:
    #
    # Note mode: a plain press always places-or-replaces a plain note (see
    # _place_or_replace). Ctrl/Shift+click and dragging don't apply, since
    # this mode has no selection concept. Right-click deletes whatever
    # single note is under the cursor.
    #
    # Special mode places a slider/spinner via a *click, move, click*
    # gesture instead of one click — see _begin_span_placement/
    # _update_placing_tail/_finalize_placing below. While self._placing_note
    # is set, ANY press anywhere (regardless of mode or which item it
    # landed on — that's why this is checked first, before the mode
    # dispatch) just finalizes it; right-click instead cancels it.
    #
    # Select mode: a plain press on an existing note/slider/spinner
    # selects it (and starts a potential drag — see _begin_note_drag); on
    # an empty tick it deselects everything instead of placing anything.
    # Ctrl/Shift+click adjust a multi-selection, mirroring
    # PatternGalleryFrame's card selection model. Right-click deletes the
    # current selection outright (not just whatever's under the cursor).
    #
    # For a slider/spinner, _find_note_at(pos) matches on its HEAD
    # position, so clicking the head or the body (both bound to the same
    # pos — see _redraw) is indistinguishable from clicking a plain note
    # here; only the TAIL needs its own path (_on_tail_press) since
    # dragging/resizing it means "resize", not "move".
    # ------------------------------------------------------------------
    def _on_press(self, pos: Fraction):
        if self._placing_note is not None:
            self._finalize_placing()
            return
        if self.mode == "note":
            self._place_or_replace(pos)
            return
        if self.mode == "special":
            self._begin_span_placement(pos)
            return
        if self.mode != "select":
            return
        existing = self._find_note_at(pos)
        if existing is None:
            self._begin_bg_drag(pos)
            return
        if id(existing) in self.selected_note_ids and len(self.selected_note_ids) > 1:
            # Pressed one of several already-selected notes — keep the whole
            # selection intact and drag every selected note together.
            self._range_anchor_id = id(existing)
            self._begin_note_drag(existing)
            return
        self.selected_note_ids = {id(existing)}
        self._range_anchor_id = id(existing)
        self._redraw()
        self._begin_note_drag(existing)

    def _on_tail_press(self, note: dict):
        """The tail (end point) of a slider/spinner — same as clicking
        anywhere else on it in Note/Special mode (replaces/restarts the
        whole object), but in Select mode it resizes instead of moving."""
        if self._placing_note is not None:
            self._finalize_placing()
            return
        if self.mode == "note":
            self._place_or_replace(note["pos"])
            return
        if self.mode == "special":
            self._begin_span_placement(note["pos"])
            return
        if self.mode != "select":
            return
        self.selected_note_ids = {id(note)}
        self._range_anchor_id = id(note)
        self._redraw()
        self._begin_tail_drag(note)

    def _place_or_replace(self, pos: Fraction):
        """Note mode only — Special mode's placement is the click/move/
        click gesture below (_begin_span_placement etc.) instead."""
        data = {"kind": "note", "pos": pos, "is_kat": self.brush_kat,
                "is_finisher": self.brush_finisher, "end_pos": None}
        existing = self._find_note_at(pos)
        if existing is None:
            self.notes.append(data)
        else:
            self.notes[self.notes.index(existing)] = data
        self._redraw()

    # ------------------------------------------------------------------
    # Special-mode slider/spinner placement: click sets the head, the
    # object then stretches live to follow the cursor (_update_placing_tail,
    # driven by _on_canvas_motion) until a second click finalizes the tail
    # wherever it currently is. If the cursor is at or to the left of the
    # head, the tail clamps to the closest snap to the *right* of the head
    # instead of following — a slider/spinner can't have zero or negative
    # length, and there's no "reverse" direction to place one in.
    # ------------------------------------------------------------------
    def _begin_span_placement(self, pos: Fraction):
        denom = self.DIVISOR_DENOMS[self.current_divisor]
        end_pos = pos + Fraction(1, denom)
        if end_pos > Fraction(self.BEATS_SHOWN):
            return  # no room to start a span object here
        kind = self.special_kind
        is_finisher = self.brush_finisher if kind == "slider" else False
        note = {"kind": kind, "pos": pos, "is_kat": False, "is_finisher": is_finisher, "end_pos": end_pos}
        existing = self._find_note_at(pos)
        if existing is None:
            self.notes.append(note)
        else:
            self.notes[self.notes.index(existing)] = note
        self._placing_note = note
        self._redraw()

    def _update_placing_tail(self, canvas_x: float):
        note = self._placing_note
        if note is None:
            return
        denom = self.DIVISOR_DENOMS[self.current_divisor]
        cursor_pos = self._pos_from_x(canvas_x)
        min_end = note["pos"] + Fraction(1, denom)
        new_end = cursor_pos if cursor_pos > note["pos"] else min_end
        new_end = min(new_end, Fraction(self.BEATS_SHOWN))
        if new_end < min_end:
            new_end = min_end
        if new_end == note["end_pos"]:
            return
        occupant = self._find_note_at(new_end)
        if occupant is not None and occupant is not note:
            return  # keep the last valid length rather than overlapping another object's head
        note["end_pos"] = new_end
        self._redraw()

    def _finalize_placing(self):
        self._placing_note = None
        self._redraw()

    def _cancel_placing(self):
        if self._placing_note is None:
            return
        if self._placing_note in self.notes:
            self.notes.remove(self._placing_note)
        self._placing_note = None

    def _on_ctrl_click(self, pos: Fraction):
        if self.mode != "select":
            return
        existing = self._find_note_at(pos)
        if existing is None:
            return
        nid = id(existing)
        if nid in self.selected_note_ids:
            self.selected_note_ids.discard(nid)
        else:
            self.selected_note_ids.add(nid)
        self._range_anchor_id = nid
        self._redraw()

    def _on_shift_click(self, pos: Fraction):
        if self.mode != "select":
            return
        existing = self._find_note_at(pos)
        if existing is None:
            return
        target_id = id(existing)
        ordered_ids = self._ordered_note_ids()
        if self._range_anchor_id is None or self._range_anchor_id not in ordered_ids:
            self.selected_note_ids = {target_id}
            self._range_anchor_id = target_id
        else:
            i1 = ordered_ids.index(self._range_anchor_id)
            i2 = ordered_ids.index(target_id)
            lo, hi = min(i1, i2), max(i1, i2)
            self.selected_note_ids = set(ordered_ids[lo:hi + 1])
        self._redraw()

    def _on_right_click(self, pos: Fraction):
        if self._placing_note is not None:
            self._cancel_placing()
            self._redraw()
            return
        if self.mode == "select":
            # Right-clicking one of several currently-selected objects deletes
            # the whole selection — so bulk delete via Ctrl/Shift-select (or a
            # box-select drag) + right-click works. Right-clicking any other
            # object deletes just that one (no need to select it first).
            # Right-clicking empty space deselects everything instead.
            existing = self._find_note_at(pos)
            if existing is None:
                self._deselect_all()
            elif id(existing) in self.selected_note_ids and len(self.selected_note_ids) > 1:
                self._delete_selected()
            else:
                self._delete_object(existing)
            return
        if self.mode not in ("note", "special"):
            return
        existing = self._find_note_at(pos)
        if existing is None:
            return
        self.notes.remove(existing)
        self._redraw()

    # ------------------------------------------------------------------
    # Dragging a selected note (Select mode only) to a new snap position.
    # Bound via bind_all rather than on the canvas directly, matching
    # PatternGalleryFrame's card-drag — _redraw() rebuilds every canvas
    # item on each motion tick, and relying on the pressed item's own
    # implicit button-grab to survive that isn't something to bank on.
    # ------------------------------------------------------------------
    def _begin_note_drag(self, note: dict):
        """Head/body press: moves the whole object (both endpoints, for a
        slider/spinner) together, preserving its length. When the pressed
        note is part of a multi-selection, every selected note moves with
        it by the same amount — see _on_note_drag_motion."""
        self._drag_note = note
        self._drag_moved = False
        if id(note) in self.selected_note_ids and len(self.selected_note_ids) > 1:
            self._drag_group = [n for n in self.notes if id(n) in self.selected_note_ids]
        else:
            self._drag_group = [note]
        self.bind_all("<B1-Motion>", self._on_note_drag_motion)
        self.bind_all("<ButtonRelease-1>", self._on_note_drag_release)

    def _on_note_drag_motion(self, event):
        note = self._drag_note
        if note is None:
            return
        canvas_x = event.x_root - self.canvas.winfo_rootx()
        new_pos = self._pos_from_x(canvas_x)
        delta = new_pos - note["pos"]
        if delta == 0:
            return
        group = self._drag_group or [note]
        group_ids = {id(n) for n in group}
        planned = []
        for n in group:
            new_head = n["pos"] + delta
            if new_head < 0 or new_head > Fraction(self.BEATS_SHOWN):
                return  # don't let any head leave the visible timeline
            new_end = None
            if n["end_pos"] is not None:
                new_end = n["end_pos"] + delta
                if new_end > Fraction(self.BEATS_SHOWN):
                    return  # don't let any tail run off the visible timeline
            occupant = self._find_note_at(new_head)
            if occupant is not None and id(occupant) not in group_ids:
                return  # don't drop a moving note onto one that isn't moving
            planned.append((n, new_head, new_end))
        for n, new_head, new_end in planned:
            n["pos"] = new_head
            if new_end is not None:
                n["end_pos"] = new_end
        self._drag_moved = True
        self._redraw()

    def _begin_tail_drag(self, note: dict):
        """Tail press (slider/spinner only): resizes by moving only
        end_pos, leaving the head (pos) fixed."""
        self._drag_note = note
        self._drag_group = [note]  # tail resize is always single-object
        self._drag_moved = False
        self.bind_all("<B1-Motion>", self._on_tail_drag_motion)
        self.bind_all("<ButtonRelease-1>", self._on_note_drag_release)

    def _on_tail_drag_motion(self, event):
        note = self._drag_note
        if note is None:
            return
        canvas_x = event.x_root - self.canvas.winfo_rootx()
        new_end = self._pos_from_x(canvas_x)
        denom = self.DIVISOR_DENOMS[self.current_divisor]
        min_end = note["pos"] + Fraction(1, denom)
        if new_end < min_end:
            new_end = min_end  # can't shrink to zero/negative length
        if new_end == note["end_pos"]:
            return
        occupant = self._find_note_at(new_end)
        if occupant is not None and occupant is not note:
            return  # don't let the tail land exactly on another object's head
        note["end_pos"] = new_end
        self._drag_moved = True
        self.selected_note_ids = {id(note)}
        self._redraw()

    def _on_note_drag_release(self, _event):
        """Shared release handler for both the move drag (_on_note_drag_motion)
        and the resize drag (_on_tail_drag_motion). A press that never turned
        into a drag counts as a plain click: it collapses a multi-selection
        down to just the pressed note (the drag itself is what keeps the
        whole selection and moves it together)."""
        self.unbind_all("<B1-Motion>")
        self.unbind_all("<ButtonRelease-1>")
        if (not self._drag_moved and self._drag_note is not None
                and self.selected_note_ids != {id(self._drag_note)}):
            self.selected_note_ids = {id(self._drag_note)}
            self._range_anchor_id = id(self._drag_note)
            self._redraw()
        self._drag_note = None
        self._drag_group = []
        self._drag_moved = False

    # ------------------------------------------------------------------
    # Select mode: press-and-drag from an EMPTY tick box-selects every
    # object between where the drag started and wherever the cursor
    # currently is, mirroring PatternGalleryFrame's own bg-drag range
    # select. Released without ever moving counts as a plain empty-tick
    # click instead (deselect). Bound via bind_all for the same reason
    # every other drag here is — _redraw() rebuilds the canvas each tick.
    # ------------------------------------------------------------------
    def _begin_bg_drag(self, pos: Fraction):
        self._bg_drag_start = pos
        self._bg_drag_current = pos
        self._bg_drag_moved = False
        self.bind_all("<B1-Motion>", self._on_bg_drag_motion)
        self.bind_all("<ButtonRelease-1>", self._on_bg_drag_release)

    def _on_bg_drag_motion(self, event):
        if self._bg_drag_start is None:
            return
        canvas_x = event.x_root - self.canvas.winfo_rootx()
        current = self._pos_from_x(canvas_x)
        if self._bg_drag_moved and current == self._bg_drag_current:
            return
        self._bg_drag_moved = True
        self._bg_drag_current = current
        lo, hi = sorted((self._bg_drag_start, current))
        self.selected_note_ids = {id(n) for n in self.notes if lo <= n["pos"] <= hi}
        self._redraw()

    def _on_bg_drag_release(self, _event):
        self.unbind_all("<B1-Motion>")
        self.unbind_all("<ButtonRelease-1>")
        if not self._bg_drag_moved:
            self._bg_drag_start = None
            self._bg_drag_current = None
            self._deselect_all()
            return
        # Whatever was at the drag's start tick (if anything) becomes the
        # anchor for a subsequent Shift-click, same as a plain/ctrl click
        # would set — falls back to None (stale-anchor behavior) if the
        # drag started on genuinely empty space.
        anchor = self._find_note_at(self._bg_drag_start)
        self._range_anchor_id = id(anchor) if anchor is not None else None
        self._bg_drag_start = None
        self._bg_drag_current = None
        self._bg_drag_moved = False
        self._redraw()  # clears the overlay — _redraw only draws it while a drag is in progress

    def _bind_click_handlers(self, item, pos: Fraction):
        self.canvas.tag_bind(item, "<Button-1>", lambda _e, p=pos: self._on_press(p))
        self.canvas.tag_bind(item, "<Control-Button-1>", lambda _e, p=pos: self._on_ctrl_click(p))
        self.canvas.tag_bind(item, "<Shift-Button-1>", lambda _e, p=pos: self._on_shift_click(p))
        self.canvas.tag_bind(item, "<Button-3>", lambda _e, p=pos: self._on_right_click(p))

    def _bind_tail_handlers(self, item, note: dict):
        self.canvas.tag_bind(item, "<Button-1>", lambda _e, n=note: self._on_tail_press(n))
        self.canvas.tag_bind(item, "<Control-Button-1>", lambda _e, n=note: self._on_ctrl_click(n["pos"]))
        self.canvas.tag_bind(item, "<Shift-Button-1>", lambda _e, n=note: self._on_shift_click(n["pos"]))
        self.canvas.tag_bind(item, "<Button-3>", lambda _e, n=note: self._on_right_click(n["pos"]))

    # ------------------------------------------------------------------
    # Cursor-follow phantom preview — a translucent (color-blended toward
    # the canvas background; plain tk.Canvas has no real alpha, and Tk's
    # stipple bitmaps rendered near-opaque on this platform — see
    # _blend_toward_bg) note showing exactly where a click
    # would place one. Note mode only — Select mode has no placement
    # click to preview, and a phantom implying "clicking here places a
    # note" would be actively misleading there. Only shown over EMPTY
    # ticks in Note mode too, for the same reason (clicking an occupied
    # one replaces, not places). Uses state="disabled" so it never becomes
    # the "current" item under the cursor — otherwise, being drawn on top,
    # it would silently swallow clicks meant for the tick/note beneath it.
    # ------------------------------------------------------------------
    def _on_canvas_motion(self, event):
        if self._placing_note is not None:
            self._update_placing_tail(event.x)
            return
        pos = self._pos_from_x(event.x)
        if pos == self._hover_pos:
            return
        self._hover_pos = pos
        self._refresh_phantom()

    def _on_canvas_leave(self, _event=None):
        self._hover_pos = None
        self._hide_phantom()

    def _hide_phantom(self):
        if self._phantom_item is not None:
            # A slider/spinner phantom is 3 items (body/head/tail); a plain
            # note phantom is just 1 — _phantom_item holds a tuple for the
            # former, a bare item id for the latter.
            items = self._phantom_item if isinstance(self._phantom_item, tuple) else (self._phantom_item,)
            for item in items:
                self.canvas.delete(item)
            self._phantom_item = None

    @staticmethod
    def _blend_toward_bg(hex_color: str, alpha: float, bg: str = "#ffffff") -> str:
        """Blends hex_color toward bg by alpha (1=hex_color, 0=bg) and
        returns a solid hex color. Used for the phantom preview instead of
        canvas stipple — Tk's built-in stipple bitmaps (gray12/25/50/75)
        are the usual way to fake alpha on a plain tk.Canvas, but on this
        app's target platform (Windows) they were observed rendering the
        phantom essentially opaque rather than translucent. A literal
        blended solid color has no such platform dependency."""
        h1, h2 = hex_color.lstrip("#"), bg.lstrip("#")
        r1, g1, b1 = int(h1[0:2], 16), int(h1[2:4], 16), int(h1[4:6], 16)
        r2, g2, b2 = int(h2[0:2], 16), int(h2[2:4], 16), int(h2[4:6], 16)
        r = round(r1 * alpha + r2 * (1 - alpha))
        g = round(g1 * alpha + g2 * (1 - alpha))
        b = round(b1 * alpha + b2 * (1 - alpha))
        return f"#{r:02x}{g:02x}{b:02x}"

    def _refresh_phantom(self):
        self._hide_phantom()
        if self.mode not in ("note", "special"):
            return
        if self._placing_note is not None:
            return  # the in-progress object IS the live preview now — see _update_placing_tail
        if self._hover_pos is None or self._find_note_at(self._hover_pos) is not None:
            return
        if self.mode == "note":
            x = self._beats_to_x(self._hover_pos)
            y = self._note_y()
            radius = self.FINISHER_RADIUS if self.brush_finisher else self.NORMAL_RADIUS
            color = PatternCard.KAT_COLOR if self.brush_kat else PatternCard.DON_COLOR
            faded = self._blend_toward_bg(color, self.PHANTOM_ALPHA)
            self._phantom_item = self.canvas.create_oval(
                x - radius, y - radius, x + radius, y + radius,
                fill=faded, outline="", state="disabled")
        else:
            denom = self.DIVISOR_DENOMS[self.current_divisor]
            end_pos = self._hover_pos + Fraction(1, denom)
            if end_pos > Fraction(self.BEATS_SHOWN):
                return  # no room for a span object here — matches _place_or_replace's own check
            is_finisher = self.brush_finisher if self.special_kind == "slider" else False
            self._phantom_item = self._draw_span_sprite(
                self.special_kind, self._hover_pos, end_pos, is_finisher,
                outline="", width=0, alpha=self.PHANTOM_ALPHA, state="disabled")

    def _draw_span_sprite(self, kind, pos, end_pos, is_finisher, outline="black", width=1,
                           alpha=None, state="normal"):
        """Draws a slider/spinner sprite: a body bar between `pos` and
        `end_pos`, a full-size circle at the head, and a smaller circle
        (TAIL_RADIUS_SCALE) at the tail so it reads as a secondary marker
        rather than competing visually with the head — an invisible
        full-size circle sits under that smaller one purely as a click/drag
        target, same trick the tick grid uses for its own (much thinner)
        click targets. Colors match `kind` (see SLIDER_*/SPINNER_*
        colors). Shared by both the real (self.notes) rendering in
        _redraw and the Special-mode phantom preview — the phantom just
        passes alpha (blending the colors toward the canvas background,
        see _blend_toward_bg) and state="disabled" (see _refresh_phantom /
        the phantom docs above _on_canvas_motion).
        Returns (body_item, head_item, tail_hit_item, tail_item)."""
        head_x = self._beats_to_x(pos)
        tail_x = self._beats_to_x(end_pos)
        y = self._note_y()
        radius = self.FINISHER_RADIUS if (kind == "slider" and is_finisher) else self.NORMAL_RADIUS
        tail_radius = radius * self.TAIL_RADIUS_SCALE
        head_color = self.SLIDER_HEAD_COLOR if kind == "slider" else self.SPINNER_HEAD_COLOR
        body_color = self.SLIDER_BODY_COLOR if kind == "slider" else self.SPINNER_BODY_COLOR
        if alpha is not None:
            head_color = self._blend_toward_bg(head_color, alpha)
            body_color = self._blend_toward_bg(body_color, alpha)
        body_h = radius * 1.2
        body = self.canvas.create_rectangle(head_x, y - body_h / 2, tail_x, y + body_h / 2,
                                             fill=body_color, outline="", state=state)
        head = self.canvas.create_oval(head_x - radius, y - radius, head_x + radius, y + radius,
                                        fill=head_color, outline=outline, width=width, state=state)
        # state=state (not always "normal") matters here even though this
        # is invisible — an enabled item with no bindings still silently
        # swallows clicks if it's topmost, the same gotcha the phantom
        # preview itself has to avoid (see _refresh_phantom).
        tail_hit = self.canvas.create_oval(tail_x - radius, y - radius, tail_x + radius, y + radius,
                                            fill="white", outline="", state=state)
        tail = self.canvas.create_oval(tail_x - tail_radius, y - tail_radius, tail_x + tail_radius, y + tail_radius,
                                        fill=head_color, outline=outline, width=width, state=state)
        return body, head, tail_hit, tail

    def _redraw(self):
        self.canvas.delete("all")
        self._phantom_item = None
        denom = self.DIVISOR_DENOMS[self.current_divisor]
        self.canvas.create_line(self.MARGIN, self.TICK_BASE_Y, self._beats_to_x(self.BEATS_SHOWN),
                                 self.TICK_BASE_Y, fill="#cccccc")

        # Half the pixel gap between adjacent ticks at the current divisor,
        # used as an invisible click target around each one — wide enough
        # to comfortably click without needing pixel-perfect precision on
        # the (sometimes 2px-wide) tick line itself.
        half_slot = (self.PX_PER_BEAT / denom) / 2 - 1
        for beat in range(self.BEATS_SHOWN + 1):
            ks = range(denom) if beat < self.BEATS_SHOWN else [0]
            for k in ks:
                pos = Fraction(beat) + Fraction(k, denom)
                level = self._level_for_pos(pos)
                x = self._beats_to_x(pos)
                # Drawn UNDER the tick line (white fill blends with the
                # canvas background) so it doesn't visually cover the grid,
                # but still catches clicks across its full width — a plain
                # unfilled rectangle wouldn't register clicks in its
                # interior at all, only right on its outline.
                hit = self.canvas.create_rectangle(x - half_slot, 0, x + half_slot, self.CANVAS_H,
                                                    outline="", fill="white")
                line = self.canvas.create_line(x, self.TICK_BASE_Y, x, self.TICK_BASE_Y - self.TICK_HEIGHTS[level],
                                                fill=self.TICK_COLORS[level], width=3 if level == "black" else 2)
                self._bind_click_handlers(hit, pos)
                self._bind_click_handlers(line, pos)

        # Drawn left-to-right by position (not placement order) so a note
        # further right always ends up layered on top of one further left,
        # regardless of which was placed/moved first.
        for note in sorted(self.notes, key=lambda n: n["pos"]):
            selected = id(note) in self.selected_note_ids
            outline = self.SELECTED_OUTLINE if selected else "black"
            if note["kind"] == "note":
                x = self._beats_to_x(note["pos"])
                y = self._note_y()
                radius = self.FINISHER_RADIUS if note["is_finisher"] else self.NORMAL_RADIUS
                color = PatternCard.KAT_COLOR if note["is_kat"] else PatternCard.DON_COLOR
                item = self.canvas.create_oval(
                    x - radius, y - radius, x + radius, y + radius,
                    fill=color, outline=outline, width=3 if selected else 1)
                # Bound directly on the note circle too — it's drawn on top
                # of the tick's own hit rectangle/line, so without this a
                # click squarely on an existing note (the most common case:
                # selecting it) would hit the unbound oval and do nothing.
                self._bind_click_handlers(item, note["pos"])
            else:
                body, head, tail_hit, tail = self._draw_span_sprite(
                    note["kind"], note["pos"], note["end_pos"], note["is_finisher"],
                    outline=outline, width=3 if selected else 2)
                # Head and body both move the whole object (same pos-based
                # dispatch a plain note uses); the tail (both its visible
                # circle and the invisible full-size hit target under it)
                # gets its own path since dragging it resizes instead of
                # moving — see _on_press vs _on_tail_press.
                self._bind_click_handlers(body, note["pos"])
                self._bind_click_handlers(head, note["pos"])
                self._bind_tail_handlers(tail_hit, note)
                self._bind_tail_handlers(tail, note)

        # Box-select overlay — drawn last (on top of everything) so it
        # visually tints the ticks/notes underneath it, light gray and
        # translucent like the reference mockup. state="disabled" so it
        # can't become the canvas's "current" item mid-drag (same
        # click-swallowing gotcha the phantom preview has to avoid).
        if self._bg_drag_start is not None and self._bg_drag_moved:
            lo, hi = sorted((self._bg_drag_start, self._bg_drag_current))
            x1, x2 = self._beats_to_x(lo), self._beats_to_x(hi)
            self.canvas.create_rectangle(x1, 0, x2, self.CANVAS_H, fill="#bfbfbf",
                                          outline="", stipple="gray25", state="disabled")

        # Restore the hover preview after a full rebuild (e.g. right after
        # a click) instead of leaving it missing until the next mouse move.
        self._refresh_phantom()
        self._update_status()

    def _save(self):
        name = self.name_var.get().strip()
        if not name:
            name = logic.default_pattern_name()
        # When editing, keeping the same name (or renaming to a name no
        # other pattern has) is fine — only a collision with some *other*
        # pattern is an actual conflict.
        if any(p["name"] == name and p["name"] != self._editing_original_name
               for p in logic.load_pattern_library()):
            _show_alert(self, "Name taken", f'A pattern named "{name}" already exists.')
            return
        if not self.notes:
            _show_alert(self, "No notes", "Place at least one note first.")
            return
        notes = [{"offset_beats": float(n["pos"]), "kind": n["kind"], "is_kat": n["is_kat"],
                  "is_finisher": n["is_finisher"],
                  "end_offset_beats": float(n["end_pos"]) if n["end_pos"] is not None else None}
                 for n in self.notes]
        if self._editing_original_name is not None:
            logic.update_manual_pattern_in_gallery(self._editing_original_name, name, notes)
        else:
            logic.add_manual_pattern_to_gallery(name, notes)
        self.gallery.refresh()
        self.destroy()
