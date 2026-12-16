"""Pattern card UI components."""

import tkinter as tk
from tkinter import simpledialog
import osu_parser
import tools_logic as logic
from .dialogs import (
    _show_alert,
)
from .theme import (
    FRONT_CARD_BG,
    LIGHT_ACCENT,
)
from .widgets import (
    _add_hover_tooltip,
    _show_light_context_menu,
)


class PatternCard(tk.Frame):
    """One pattern's thumbnail in the Pattern Gallery's filmstrip: its
    notes drawn as a row of don/kat circles (red/blue, matching taiko's
    own colours — bigger for a finisher), the pattern's name, and its
    snap divisor in smaller text below (millisecond duration is
    deliberately not shown here — it's on a hover tooltip over the snap
    text instead, to keep the card itself uncluttered). A small red badge
    in the top-right corner deletes just this pattern. A plain click
    selects just this card, ctrl+click toggles it into/out of a
    multi-selection, and *dragging* the card reorders it — dragging from
    empty gallery space instead is what range-selects several cards (see
    PatternGalleryFrame.begin_card_drag/begin_bg_drag)."""

    DON_COLOR = "#e2434f"
    KAT_COLOR = "#2e9fd0"
    BORDER_IDLE = "#cccccc"
    BORDER_HOVER = LIGHT_ACCENT
    BORDER_SELECTED = LIGHT_ACCENT
    # Reserved ring widths — see __init__'s nested-Frame border comment.
    # Fixed forever once the card is built; only the colors toggle.
    BASE_THICKNESS = 1
    HALO_THICKNESS = 2
    NORMAL_RADIUS = 10
    FINISHER_RADIUS = 14
    PX_PER_BEAT = 60  # primary layout scale (_layout_positions_by_beats):
                       # a fixed px-per-beat conversion, not normalized to
                       # this card's own closest gap — chosen so an
                       # adjacent-1/4-tick gap (0.25 beat) renders at the
                       # same ~15px MIN_GAP below already looked right at,
                       # while a coarser divisor (e.g. 1/2, 0.5 beat)
                       # renders visibly wider and a finer one narrower —
                       # different snap divisors read as different card
                       # layouts instead of all collapsing to the same look.
    MIN_GAP = 15      # closest two adjacent notes are ever drawn, in px, in
                       # the legacy ms-offset fallback (_layout_positions,
                       # used only for patterns predating offset_beats —
                       # see PatternCard.__init__) — deliberately less than
                       # 2*NORMAL_RADIUS so a dense cluster overlaps
                       # slightly rather than just sitting edge-to-edge
    MAX_WIDTH = 400   # caps how wide one card can get regardless of gaps

    # Slider (drumroll) is yellow, spinner (balloon) is a mid-gray — not
    # pure white, which all but disappears against the card's own white
    # background. A pale tint of each fills the body bar between head and
    # tail; the tail itself is drawn smaller than the head (TAIL_RADIUS_SCALE)
    # so it reads as a secondary marker rather than competing with it. The
    # canonical source for these — ManualPatternWindow reuses them the same
    # way it already reuses DON_COLOR/KAT_COLOR above, instead of
    # duplicating its own copies.
    SLIDER_HEAD_COLOR = "#ffd400"
    SLIDER_BODY_COLOR = "#fff0b3"
    SPINNER_HEAD_COLOR = "#9e9e9e"
    SPINNER_BODY_COLOR = "#dcdcdc"
    TAIL_RADIUS_SCALE = 0.6

    def __init__(self, master, entry, gallery):
        # The border is nested plain-color Frames (a "colored padding as
        # border" trick), not highlightthickness/highlightbackground on
        # this Frame directly — highlightthickness briefly WAS used here,
        # but it's unreliable for a widget embedded in a scrollable Canvas
        # via create_window: confirmed for real, toggling it on selection
        # could render a stretched ring reaching toward the gallery's far
        # edge even though winfo_width() reported the correct size the
        # whole time (a native rendering bug, not a geometry one — Tk's
        # highlight-ring renderer, not this app's own layout math, drew
        # the wrong thing). Nested Frames sidestep it entirely: every
        # layer's padding below is reserved once, here, at construction,
        # and never changes again — only .configure(bg=...) toggles
        # afterward (see _refresh_border_color), which never triggers a
        # geometry renegotiation. `halo` is the extra ring that only
        # becomes visible (colored) once selected, layered just outside
        # the always-present `border` ring — both render the same color
        # when selected, so they read as one continuous thicker ring
        # rather than two nested boxes.
        super().__init__(master, bg=FRONT_CARD_BG, highlightthickness=0, cursor="hand2")
        self.halo = tk.Frame(self, bg=FRONT_CARD_BG, cursor="hand2")
        self.halo.pack(fill="both", expand=True)
        self.border = tk.Frame(self.halo, bg=self.BORDER_IDLE, cursor="hand2")
        self.border.pack(fill="both", expand=True,
                          padx=self.HALO_THICKNESS, pady=self.HALO_THICKNESS)
        self.content = tk.Frame(self.border, bg="white", cursor="hand2", padx=8, pady=6)
        self.content.pack(fill="both", expand=True,
                           padx=self.BASE_THICKNESS, pady=self.BASE_THICKNESS)
        self.entry = entry
        self.name = entry["name"]
        self.gallery = gallery
        self._is_selected = False
        self._is_hovering = False
        self._border_hover_job = None

        notes = entry["objects"]
        # Circle x-positions are proportional to each note's actual
        # *beat*-relative offset at a fixed px-per-beat scale
        # (_layout_positions_by_beats) rather than evenly spaced by index
        # — so a dense cluster (e.g. "kkk") visibly bunches together while
        # a bigger rhythmic gap actually looks bigger. Using a FIXED scale
        # (not normalized to whatever the closest pair happens to be in
        # THIS card) is deliberate: the same "ddd"-shaped pattern captured
        # at 1/2 vs 1/4 snap has a real, different beat gap between notes,
        # and previously both collapsed to an identical-looking card once
        # normalized — now the 1/2 version reads visibly wider. Only
        # patterns predating offset_beats (see add_pattern_to_gallery)
        # fall back to the old ms-offset/closest-gap-normalized method
        # (_layout_positions), since they have no beat data to scale by.
        # A slider/spinner's tail (end_offset_ms/end_offset_beats) is
        # folded into the same layout pass as its own point in time, so
        # its body renders at full length instead of collapsing to the
        # head's position.
        offsets_of_interest = set()
        beats_by_offset = {}
        has_all_beats = True
        for n in notes:
            offsets_of_interest.add(n["offset_ms"])
            if "offset_beats" in n:
                beats_by_offset[n["offset_ms"]] = n["offset_beats"]
            else:
                has_all_beats = False
            if n.get("end_offset_ms") is not None:
                offsets_of_interest.add(n["end_offset_ms"])
                if n.get("end_offset_beats") is not None:
                    beats_by_offset[n["end_offset_ms"]] = n["end_offset_beats"]
                else:
                    has_all_beats = False
        sorted_offsets = sorted(offsets_of_interest)
        if has_all_beats and sorted_offsets:
            sorted_positions = self._layout_positions_by_beats([beats_by_offset[o] for o in sorted_offsets])
        else:
            sorted_positions = self._layout_positions(sorted_offsets)
        offset_to_x = dict(zip(sorted_offsets, sorted_positions))

        pad = self.FINISHER_RADIUS + 5
        canvas_h = 2 * self.FINISHER_RADIUS + 6
        canvas_w = (sorted_positions[-1] if sorted_positions else 0) + 2 * pad
        canvas = tk.Canvas(self.content, width=canvas_w, height=canvas_h, bg="white", highlightthickness=0)
        canvas.pack()
        cy = canvas_h // 2
        for note in notes:
            cx = offset_to_x[note["offset_ms"]] + pad
            obj_type = note.get("obj_type", 1)
            if obj_type & 2:
                self._draw_span(canvas, cx, cy, note, offset_to_x, pad, "slider")
            elif obj_type & 8:
                self._draw_span(canvas, cx, cy, note, offset_to_x, pad, "spinner")
            else:
                hit_sound = note.get("hit_sound", 0)
                is_kat = bool(hit_sound & (osu_parser.HS_WHISTLE | osu_parser.HS_CLAP))
                is_finisher = bool(hit_sound & osu_parser.HS_FINISH)
                radius = self.FINISHER_RADIUS if is_finisher else self.NORMAL_RADIUS
                color = self.KAT_COLOR if is_kat else self.DON_COLOR
                canvas.create_oval(cx - radius, cy - radius, cx + radius, cy + radius,
                                    fill=color, outline="black")

        name_label = tk.Label(self.content, text=entry["name"], bg="white", font=("Segoe UI", 12, "bold"))
        name_label.pack()
        snap_label = tk.Label(self.content, text=entry.get("snap_divisor", "Unknown"),
                               bg="white", fg="#777777", font=("Segoe UI", 9))
        snap_label.pack()
        _add_hover_tooltip(snap_label, f'Duration: {entry["duration_ms"]} ms')

        # A square fills the canvas edge-to-edge exactly, unlike the old
        # circle — no leftover flat-colored corners to worry about.
        self.badge = tk.Canvas(self.content, width=16, height=16, bg="white", highlightthickness=0, cursor="hand2")
        self.badge.create_rectangle(0, 0, 16, 16, fill="#d32f2f", outline="")
        self.badge.create_line(4, 4, 12, 12, fill="white", width=2)
        self.badge.create_line(12, 4, 4, 12, fill="white", width=2)
        self.badge.bind("<Button-1>", lambda _e: self.gallery.request_delete_single(self.name))
        self.badge.bind("<MouseWheel>", self.gallery._on_gallery_scroll)
        self._hover_hide_job = None
        # Starts hidden — only revealed on hover (see _on_enter/_on_leave
        # below), and never at all while multiple cards are selected
        # (that's what the floating bulk-delete button is for instead).

        # A plain press here starts a potential *reorder* drag (see
        # PatternGalleryFrame.begin_card_drag) — motion/release for it are
        # bound globally for the drag's duration rather than per-widget,
        # so reordering (which re-packs cards, including this one) can't
        # break the event stream partway through.
        #
        # Enter/Leave are bound on every one of these widgets (badge
        # included) rather than just the card frame, because X11/Tk fires
        # Leave-then-Enter pairs as the pointer crosses from the frame's
        # own background onto each child widget sitting on top of it —
        # binding everywhere and debouncing the hide (see _on_leave) keeps
        # the badge from flickering while the mouse moves around inside
        # the same card.
        for widget in (self, self.halo, self.border, self.content, canvas, name_label, snap_label):
            widget.bind("<Button-1>", lambda e: self.gallery.begin_card_drag(self.name, e))
            widget.bind("<Control-Button-1>", lambda _e: self.gallery.toggle_select(self.name))
            widget.bind("<Shift-Button-1>", lambda _e: self.gallery.shift_select(self.name))
            widget.bind("<Double-Button-1>", self._on_double_click)
            widget.bind("<Button-3>", self._show_context_menu)
            widget.bind("<MouseWheel>", self.gallery._on_gallery_scroll)
            widget.bind("<Enter>", self._on_enter)
            widget.bind("<Leave>", self._on_leave)

        # The badge owns its own <Button-1> (delete, bound above) — folding
        # it into the loop above would silently replace that handler with
        # the drag-start one (tk.bind() overwrites, it doesn't stack),
        # which is exactly why the delete click stopped working. Only the
        # hover behavior is shared with the rest of the card.
        self.badge.bind("<Enter>", self._on_enter)
        self.badge.bind("<Leave>", self._on_leave)

    def _on_enter(self, _e=None):
        if self._hover_hide_job is not None:
            self.after_cancel(self._hover_hide_job)
            self._hover_hide_job = None
        if len(self.gallery.selected_pattern_names) < 2:
            self.badge.place(relx=1.0, rely=0.0, x=0, y=0, anchor="ne")
        if self._border_hover_job is not None:
            self.after_cancel(self._border_hover_job)
            self._border_hover_job = None
        self._set_hover_border(True)

    def _on_leave(self, _e=None):
        self._hover_hide_job = self.after(50, self.hide_badge)
        # Same debounce reasoning as the badge above — Enter/Leave fire in
        # rapid pairs as the pointer crosses from the card's own background
        # onto each child widget sitting on top of it, so an undebounced
        # reset here would flicker the border color the same way an
        # undebounced badge would flicker its visibility.
        self._border_hover_job = self.after(50, self._clear_hover_border)

    def hide_badge(self):
        self._hover_hide_job = None
        self.badge.place_forget()

    def _clear_hover_border(self):
        self._border_hover_job = None
        self._set_hover_border(False)

    def _set_hover_border(self, hovering: bool):
        self._is_hovering = hovering
        self._refresh_border_color()

    def _refresh_border_color(self):
        # Selection takes priority over hover, which takes priority over
        # the plain idle color — a single source of truth so set_selected
        # and the hover handlers never fight over which one last touched
        # either ring's color. Only .configure(bg=...) happens here, on
        # already-fixed-size Frames (see __init__) — no geometry change,
        # ever, so this can't trigger the highlightthickness rendering bug
        # __init__'s comment describes. `halo` only becomes visible
        # (colored) when selected; it stays blended into the surrounding
        # gallery background otherwise, so idle/hover show just the thin
        # `border` ring while selected shows both rings as one thicker one.
        if self._is_selected:
            halo_color = self.BORDER_SELECTED
            border_color = self.BORDER_SELECTED
        elif self._is_hovering:
            halo_color = FRONT_CARD_BG
            border_color = self.BORDER_HOVER
        else:
            halo_color = FRONT_CARD_BG
            border_color = self.BORDER_IDLE
        self.halo.configure(bg=halo_color)
        self.border.configure(bg=border_color)

    # ------------------------------------------------------------------
    # Right-click context menu — always targets this specific card,
    # independent of whatever else is currently selected (unlike e.g.
    # ManualPatternWindow's Select-mode right-click, this menu doesn't
    # have any "act on the whole selection" bulk behavior; every action
    # here is inherently single-pattern).
    # ------------------------------------------------------------------
    def _show_context_menu(self, event):
        # Every action here (rename/edit/duplicate/delete) is inherently
        # single-pattern — with 2+ cards selected there's no sensible
        # target, so suppress the menu entirely rather than have it act on
        # just this one card and silently ignore the rest of the selection.
        if len(self.gallery.selected_pattern_names) >= 2:
            return
        _show_light_context_menu(self, event.x_root, event.y_root, [
            ("Rename", self._on_rename),
            "separator",
            ("Edit", self._on_edit),
            ("Duplicate", self._on_duplicate),
            ("Duplicate Inverted", self._on_duplicate_inverted),
            ("Duplicate Reversed", self._on_duplicate_reversed),
            "separator",
            ("Delete", self._on_delete_via_menu, "#d32f2f"),
        ])

    def _on_rename(self):
        new_name = simpledialog.askstring("Rename Pattern", "New name:",
                                           initialvalue=self.name, parent=self.winfo_toplevel())
        if new_name is None:
            return
        new_name = new_name.strip()
        if not new_name or new_name == self.name:
            return
        if any(p["name"] == new_name for p in logic.load_pattern_library()):
            _show_alert(self, "Name taken", f'A pattern named "{new_name}" already exists.')
            return
        logic.rename_pattern_in_gallery(self.name, new_name)
        self.gallery.refresh()

    def _on_edit(self):
        self.gallery.open_manual_pattern_editor(existing_name=self.name)

    def _on_double_click(self, _event=None):
        # Same reasoning as _show_context_menu — jumping straight to Edit
        # only makes sense for a single card. With 2+ selected, the 2nd
        # press's plain <Button-1> (toggle/range-select, already handled by
        # the ordinary binding) is left to stand on its own instead.
        if len(self.gallery.selected_pattern_names) >= 2:
            return
        # A double-click's 2nd press ALSO fires the ordinary <Button-1>
        # binding just above (begin_card_drag) — cancel that pending drag
        # tracking before opening the modal editor, see
        # PatternGalleryFrame._cancel_card_drag's own docstring for why.
        self.gallery._cancel_card_drag()
        self._on_edit()

    def _on_duplicate(self):
        logic.duplicate_pattern(self.name)
        self.gallery.refresh()

    def _on_duplicate_inverted(self):
        logic.duplicate_pattern_inverted(self.name)
        self.gallery.refresh()

    def _on_duplicate_reversed(self):
        logic.duplicate_pattern_reversed(self.name)
        self.gallery.refresh()

    def _on_delete_via_menu(self):
        self.gallery.request_delete_single(self.name)

    def set_selected(self, selected: bool):
        self._is_selected = selected
        self._refresh_border_color()

    def _draw_span(self, canvas, head_x, cy, note, offset_to_x, pad, kind):
        """Renders a slider/spinner: head + body + tail if a duration is
        known (end_offset_ms), else just a head circle in the matching
        color. A *manually*-built slider/spinner always has end_offset_ms
        (see tools_logic.add_manual_pattern_to_gallery); a slider *captured*
        from a real map never does — its duration lives in its remainder's
        osu!-pixel `length` field instead, which needs the source map's own
        SliderMultiplier/SV to convert to a time span, neither of which is
        available here. Better to show "this is a slider" honestly via
        color than fabricate a length this card doesn't actually know."""
        is_finisher = kind == "slider" and bool(note.get("hit_sound", 0) & osu_parser.HS_FINISH)
        radius = self.FINISHER_RADIUS if is_finisher else self.NORMAL_RADIUS
        head_color = self.SLIDER_HEAD_COLOR if kind == "slider" else self.SPINNER_HEAD_COLOR
        end_offset_ms = note.get("end_offset_ms")
        if end_offset_ms is None:
            canvas.create_oval(head_x - radius, cy - radius, head_x + radius, cy + radius,
                                fill=head_color, outline="black")
            return
        body_color = self.SLIDER_BODY_COLOR if kind == "slider" else self.SPINNER_BODY_COLOR
        tail_x = offset_to_x[end_offset_ms] + pad
        tail_radius = radius * self.TAIL_RADIUS_SCALE
        body_h = radius * 1.2
        canvas.create_rectangle(head_x, cy - body_h / 2, tail_x, cy + body_h / 2,
                                 fill=body_color, outline="")
        canvas.create_oval(head_x - radius, cy - radius, head_x + radius, cy + radius,
                            fill=head_color, outline="black")
        canvas.create_oval(tail_x - tail_radius, cy - tail_radius, tail_x + tail_radius, cy + tail_radius,
                            fill=head_color, outline="black")

    @classmethod
    def _layout_positions_by_beats(cls, beats):
        """Primary layout: maps each note's beat-relative offset to an
        x-position at the FIXED PX_PER_BEAT scale — deliberately NOT
        normalized to whatever the closest pair happens to be in this
        particular card (that's what _layout_positions, the legacy
        fallback below, does, and why it made every divisor look the
        same). Only compressed afterward, uniformly, if the whole card
        would still exceed MAX_WIDTH — never stretched, so a short/dense
        pattern isn't artificially blown up to fill the width."""
        if not beats:
            return []
        if len(beats) == 1:
            return [0.0]
        base = beats[0]
        positions = [(b - base) * cls.PX_PER_BEAT for b in beats]
        span = positions[-1]
        if span > cls.MAX_WIDTH:
            scale = cls.MAX_WIDTH / span
            positions = [p * scale for p in positions]
        return positions

    @classmethod
    def _layout_positions(cls, offsets):
        """Legacy fallback for patterns captured before offset_beats
        existed (see PatternCard.__init__) — no beat data to scale by, so
        this instead maps each note's raw ms offset to an x-position
        scaled so the smallest gap between consecutive notes becomes
        exactly MIN_GAP, then compresses further if that would make the
        whole card wider than MAX_WIDTH. Note this normalizes to
        whatever's closest *in this card specifically*, so unlike
        _layout_positions_by_beats it can't distinguish "the same shape at
        a different snap divisor" — acceptable only because these old
        patterns have no divisor info to draw that distinction from
        anyway."""
        if not offsets:
            return []
        if len(offsets) == 1:
            return [0.0]
        gaps = [b - a for a, b in zip(offsets, offsets[1:]) if b > a]
        min_gap = min(gaps) if gaps else 1
        scale = cls.MIN_GAP / min_gap
        span = (offsets[-1] - offsets[0]) * scale
        if span > cls.MAX_WIDTH:
            scale *= cls.MAX_WIDTH / span
        return [(o - offsets[0]) * scale for o in offsets]
