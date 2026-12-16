"""Pattern gallery UI components."""

import tkinter as tk
import tools_logic as logic
from scrollbars import AutoHideScrollbar
from .base import (
    BaseToolFrame,
    DiffRadioList,
)
from .dialogs import (
    _ask_okcancel,
    _ask_yesno,
    _show_alert,
)
from .inputs import (
    _paste_time_field,
    _validate_partial_time,
)
from .pattern_card import (
    PatternCard,
)
from .pattern_editor import (
    ManualPatternWindow,
)
from .theme import (
    FRONT_BG,
    FRONT_BORDER,
    FRONT_TEXT,
    LIGHT_ACCENT,
)
from .widgets import (
    InfoIcon,
    RoundedCard,
    _make_accent_button,
    _make_ghost_button,
    _make_light_entry,
    _style_light_body,
)


# =============================================================================
class PatternGalleryFrame(BaseToolFrame):
    def __init__(self, master, app):
        super().__init__(master, app)
        _style_light_body(self)

        header_row = tk.Frame(self.body, bg=FRONT_BG)
        header_row.pack(fill="x", padx=24, pady=(20, 4))
        tk.Label(header_row, text="Pattern Gallery", bg=FRONT_BG, fg=FRONT_TEXT,
                 font=("Segoe UI", 20, "bold")).pack(side="left")
        header_info = InfoIcon(header_row, "Build up your own reusable pattern library")
        header_info.configure(bg=FRONT_BG)
        header_info.pack(side="left", padx=(6, 0))

        # ---- Library card: name/capture controls + the card gallery -------
        self.card1 = RoundedCard(self.body, flat=True)
        self.card1.pack(fill="x", padx=24, pady=(0, 12))
        body1 = self.card1.body

        # Split across two rows — at a narrow enough window, cramming the
        # name field, both buttons, and the info icon onto one line pushed
        # "Manually Add Pattern" (and sometimes "Capture from osu!" too)
        # out past the tool body's actual visible width with no way to
        # reach it. `width=20` (down from the original 30) is still safely
        # under the available width even at the app's minimum window size
        # — no need for fill/expand to guarantee that here, so the field
        # can stay a normal, un-stretched size instead of ballooning to
        # fill whatever room a wide window leaves over.
        name_row = tk.Frame(body1, bg=FRONT_BG)
        name_row.pack(fill="x", pady=(0, 12))
        tk.Label(name_row, text="Pattern name:", bg=FRONT_BG, fg=FRONT_TEXT,
                 font=("Segoe UI", 11)).pack(side="left")
        self.name_var = tk.StringVar()
        self.name_entry = _make_light_entry(name_row, textvariable=self.name_var, width=20, bg=FRONT_BG)
        self.name_entry.pack(side="left", padx=(10, 0), ipady=4, ipadx=6)

        capture_row = tk.Frame(body1, bg=FRONT_BG)
        capture_row.pack(fill="x", pady=(0, 16))
        _make_ghost_button(capture_row, "Capture from osu!", self.capture).pack(side="left")
        capture_info = InfoIcon(capture_row, "To capture pattern from osu!, copy it and "
                                              "save the map. Then click the button to "
                                              "import pattern to your gallery")
        capture_info.configure(bg=FRONT_BG)
        capture_info.pack(side="left", padx=(8, 0))
        _make_ghost_button(capture_row, "Manually Add Pattern",
                            self.open_manual_pattern_editor).pack(side="left", padx=(15, 0))

        gallery_frame = tk.Frame(body1, bg=FRONT_BG)
        gallery_frame.pack(fill="x")
        # takefocus=0 + explicit highlightcolor: a plain click anywhere in
        # this canvas (even on an embedded PatternCard) gives it keyboard
        # focus by Tk's own default click behavior, and a focused widget's
        # highlightthickness ring switches from highlightbackground to
        # highlightcolor — which was never set here, so it fell back to
        # Tk's stock black focus color. Confirmed for real: selecting a
        # card drew a bold black rectangle around the *entire* gallery
        # strip, unrelated to the card's own border entirely. Matching
        # highlightcolor to highlightbackground makes focused/unfocused
        # render identically; takefocus=0 additionally stops this canvas
        # from taking focus at all, since it has no keyboard interaction.
        self.gallery_canvas = tk.Canvas(gallery_frame, height=140, bg=FRONT_BG,
                                         highlightthickness=1, highlightbackground=FRONT_BORDER,
                                         highlightcolor=FRONT_BORDER, takefocus=0)
        self.gallery_canvas.pack(side="top", fill="x")
        gallery_scroll = AutoHideScrollbar(gallery_frame, orient="horizontal", command=self.gallery_canvas.xview, target=self.gallery_canvas)
        gallery_scroll.pack(side="top", fill="x")
        self.gallery_canvas.configure(xscrollcommand=gallery_scroll.set)
        self.gallery_canvas.bind("<MouseWheel>", self._on_gallery_scroll)
        # Pressing on the gallery's empty background (not a card) starts a
        # range-select drag — see begin_bg_drag — or, if released without
        # ever moving over a card, just deselects (same as Ctrl+D). Bound
        # on both the canvas and the inner frame since either one's own
        # bare background can be under the press.
        self.gallery_canvas.bind("<Button-1>", self.begin_bg_drag)

        self.gallery_inner = tk.Frame(self.gallery_canvas, bg=FRONT_BG)
        self.gallery_canvas.create_window((0, 0), window=self.gallery_inner, anchor="nw")
        self.gallery_inner.bind(
            "<Configure>",
            lambda _e: self.gallery_canvas.configure(scrollregion=self.gallery_canvas.bbox("all")))
        self.gallery_inner.bind("<Button-1>", self.begin_bg_drag)

        self.pattern_cards = {}        # pattern name -> PatternCard
        self.selected_pattern_names = set()
        self._ordered_names = []       # current display/library order
        self._card_drag_name = None    # name of the card currently being reorder-dragged
        self._card_drag_moved = False
        self._card_drag_start_x_root = None  # press position, to distinguish a plain click from a real drag
        self._card_drag_start_y_root = None
        self._card_drag_last_x_root = None   # most recent cursor position, reused by autoscroll ticks
        self._card_drag_last_y_root = None
        self._card_drag_offset = (0, 0)      # cursor position relative to the card's own top-left at press
        self._card_drag_target_idx = None    # insertion index (within the *other* cards) if dropped now
        self._card_drag_scroll_job = None    # after() job id for the autoscroll-while-dragging repeat
        self._card_drag_scroll_dir = None
        self._card_drag_ghost_photo = None   # keeps the ghost's PhotoImage alive (Tk drops GC'd images)
        self._bg_drag_anchor = None    # first card touched during a background-started drag
        self._bg_drag_start_x_root = None   # screen x where the background drag began, for the overlay
        # All three overlay Toplevels below are created once, up front,
        # rather than per-drag — showing a brand new always-on-top window
        # mid-drag (while the mouse button is physically held down) risks
        # interrupting the mouse capture Tk/Windows relies on to keep
        # delivering <B1-Motion> smoothly. See _create_bg_drag_overlay's
        # own docstring for the rest of it.
        self._bg_drag_overlay = self._create_bg_drag_overlay()
        self._card_drag_ghost = self._create_card_drag_ghost()
        self._card_drag_indicator = self._create_card_drag_indicator()
        self._range_anchor = None      # last plain/ctrl-clicked card — shift-click ranges from here

        # A red multi-delete button that only appears once 2+ cards are
        # selected (see _update_bulk_delete_button) — deleting a single
        # card instead uses the little badge in its own top-right corner.
        self.bulk_delete_row = tk.Frame(body1, bg=FRONT_BG)
        self.bulk_delete_row.pack(fill="x", pady=(8, 0))
        self.bulk_delete_btn = tk.Button(
            self.bulk_delete_row, bg="#d32f2f", fg="white", relief="flat",
            padx=10, pady=6, font=("Segoe UI", 10, "bold"),
            activebackground="#b71c1c", activeforeground="white",
            command=self.request_delete_selected)

        # Clicking anywhere else in the tool that isn't some other
        # interactive control also deselects (Tk doesn't bubble clicks to
        # parents, so this only fires when the click lands on body's own
        # bare background, never on a button/entry/card sitting on it).
        self.body.bind("<Button-1>", lambda _e: self.deselect_all())

        # ---- Insert-into-map card ------------------------------------------
        self.card2 = RoundedCard(self.body, flat=True)
        self.card2.pack(fill="x", padx=24, pady=(0, 20))
        body2 = self.card2.body

        insert_header = tk.Frame(body2, bg=FRONT_BG)
        insert_header.pack(fill="x", pady=(0, 14))
        tk.Label(insert_header, text="Insert into map", bg=FRONT_BG, fg=LIGHT_ACCENT,
                 font=("Segoe UI", 13, "bold")).pack(side="left")
        insert_info = InfoIcon(insert_header, "Append your pattern in your gallery to a map.")
        insert_info.configure(bg=FRONT_BG)
        insert_info.pack(side="left", padx=(6, 0))

        target_row = tk.Frame(body2, bg=FRONT_BG)
        target_row.pack(fill="x", anchor="w", pady=(0, 10))
        tk.Label(target_row, text="Target time:", bg=FRONT_BG, fg=FRONT_TEXT,
                 font=("Segoe UI", 11)).pack(side="left")
        vcmd_time = (self.register(_validate_partial_time), "%P")
        self.target_time_var = tk.StringVar()
        self.target_time_entry = _make_light_entry(
            target_row, textvariable=self.target_time_var, width=15,
            validate="key", validatecommand=vcmd_time, bg=FRONT_BG)
        self.target_time_entry.pack(side="left", padx=(10, 0), ipady=4, ipadx=6)
        self.target_time_entry.bind("<<Paste>>", lambda e: _paste_time_field(self, self.target_time_var))
        target_info = InfoIcon(target_row, "This field is auto-filled after copying a timestamp.")
        target_info.configure(bg=FRONT_BG)
        target_info.pack(side="left", padx=(6, 0))

        self.diff_list = DiffRadioList(body2, app, light=True)
        self.diff_list.pack(fill="both", expand=False, pady=(0, 16))

        btn_row = tk.Frame(body2, bg=FRONT_BG)
        btn_row.pack(fill="x")
        _make_accent_button(btn_row, "Insert Selected Pattern", self.insert_selected).pack(side="right")

        self._clipboard_poll_job = None
        self._last_clipboard_seen = None

    def on_shown(self):
        self.refresh()
        self.diff_list.refresh(preselect_file=self._live_diff_filename())
        self.card2.redraw()
        self._last_clipboard_seen = None
        self._poll_clipboard()
        self.bind_all("<Control-d>", self._on_ctrl_d)
        self.bind_all("<Control-D>", self._on_ctrl_d)
        self.bind_all("<Delete>", self._on_delete_key)

    def on_hidden(self):
        if self._clipboard_poll_job is not None:
            self.after_cancel(self._clipboard_poll_job)
            self._clipboard_poll_job = None
        self.unbind_all("<Control-d>")
        self.unbind_all("<Control-D>")
        self.unbind_all("<Delete>")

    def _on_ctrl_d(self, _event=None):
        self.deselect_all()

    def _on_delete_key(self, _event=None):
        # bind_all fires this even while focus is in a text field (e.g. the
        # capture-name entry or a timestamp field) — skip it there so
        # Delete still just deletes a character like normal, instead of
        # also nuking whatever gallery cards happen to be selected.
        focused = self.focus_get()
        if isinstance(focused, (tk.Entry, tk.Spinbox, tk.Text)):
            return
        # Also skip it whenever a *different* window currently holds the
        # grab — e.g. double-clicking a card to Edit it opens
        # ManualPatternWindow (grab_set()) without deselecting the card
        # behind it, so without this check, pressing Delete while that
        # editor window is focused (even on a non-text widget inside it,
        # like the divisor dropdown) would delete the very pattern being
        # edited, out from under the open editor. Checked via
        # grab_current() rather than focus_get()'s toplevel, because
        # focus_get() queried from a widget *outside* an active grab
        # reliably comes back None instead of naming the real focused
        # widget — confirmed for real, a focus_get()-based version of this
        # guard silently never fired while the grabbing editor was open.
        grabbed = self.grab_current()
        if grabbed is not None and grabbed.winfo_toplevel() is not self.winfo_toplevel():
            return
        if not self.selected_pattern_names:
            return
        if len(self.selected_pattern_names) == 1:
            self.request_delete_single(next(iter(self.selected_pattern_names)))
        else:
            self.request_delete_selected()

    def on_map_changed(self):
        self.diff_list.refresh(preselect_file=self._live_diff_filename())
        self.card2.redraw()

    def _live_diff_filename(self):
        """Best-effort: the filename of whichever difficulty is currently
        open in a running osu! stable editor, or None if that can't be
        determined (osu! not running, pymem missing, etc.) — used to
        preselect the right radio button instead of always defaulting to
        the first difficulty."""
        try:
            import osu_memory
            reader = osu_memory._get_pymem_reader()
            if reader is None:
                return None
            try:
                result = osu_memory.resolve_folder_and_filename(reader)
            finally:
                reader.close()
            return result[1] if result else None
        except Exception:
            return None

    def _poll_clipboard(self):
        try:
            clip = self.clipboard_get()
        except tk.TclError:
            clip = None
        if clip != self._last_clipboard_seen:
            self._last_clipboard_seen = clip
            if clip and logic.parse_osu_cursor_timestamp(clip) is not None:
                result = logic.parse_time_input(clip)
                if result is not None:
                    _, cleaned = result
                    self.target_time_var.set(cleaned)
        self._clipboard_poll_job = self.after(500, self._poll_clipboard)

    def refresh(self):
        for w in self.gallery_inner.winfo_children():
            w.destroy()
        self.pattern_cards.clear()

        library = logic.load_pattern_library()
        self._ordered_names = [entry["name"] for entry in library]
        self.selected_pattern_names &= set(self._ordered_names)

        for entry in library:
            card = PatternCard(self.gallery_inner, entry, self)
            card.pack(side="left", padx=6, pady=6)
            card.set_selected(entry["name"] in self.selected_pattern_names)
            self.pattern_cards[entry["name"]] = card

        self._update_bulk_delete_button()

    def _on_gallery_scroll(self, event):
        self.gallery_canvas.xview_scroll(-1 if event.delta > 0 else 1, "units")

    # ------------------------------------------------------------------
    # Two different drags, depending on where the press started:
    #
    # - On a card: reorders it. The card itself is unpacked and replaced
    #   by a translucent screen-grabbed "ghost" (a small overlay Toplevel,
    #   see _create_card_drag_ghost) that follows the cursor, plus a
    #   giant "I"-beam overlay (_create_card_drag_indicator) marking the
    #   gap it would land in if dropped right now; the cursor nearing
    #   either edge of the gallery's visible area auto-scrolls it
    #   (_autoscroll_check). Nothing is actually reordered until release —
    #   see _on_card_drag_release. Motion/Release are bound globally
    #   (bind_all) for the drag's duration rather than on the card itself,
    #   since the card is unpacked (and thus unmapped) for most of it, and
    #   relying on an unmapped widget's own implicit button-grab to keep
    #   delivering events isn't safe.
    # - On empty gallery space: range-selects whichever cards the drag
    #   sweeps over, anchored at the first one touched. Released without
    #   ever touching a card, it's a plain deselecting click instead.
    # ------------------------------------------------------------------
    AUTOSCROLL_MARGIN = 40  # px from the canvas's visible left/right edge that triggers autoscroll

    def begin_card_drag(self, name, event):
        self._card_drag_name = name
        self._card_drag_moved = False
        self._card_drag_target_idx = None
        self._card_drag_start_x_root = event.x_root
        self._card_drag_start_y_root = event.y_root
        self._card_drag_last_x_root = event.x_root
        self._card_drag_last_y_root = event.y_root
        card = self.pattern_cards.get(name)
        if card is not None:
            self._card_drag_offset = (event.x_root - card.winfo_rootx(), event.y_root - card.winfo_rooty())
        else:
            self._card_drag_offset = (0, 0)
        self.bind_all("<B1-Motion>", self._on_card_drag_motion)
        self.bind_all("<ButtonRelease-1>", self._on_card_drag_release)

    def _cancel_card_drag(self):
        """Clears any in-progress card-reorder-drag tracking begun by
        begin_card_drag, without waiting for the matching ButtonRelease-1.
        Needed before opening a modal window from within the same click
        cycle (double-click-to-edit's 2nd press ALSO fires the ordinary
        <Button-1> binding that starts a drag) — the impending release may
        get redirected to the new window's grab instead of reaching us,
        which would otherwise leave the bind_all bindings (and
        _card_drag_name) dangling indefinitely. Also tears down whatever
        drag visuals were already showing and, since nothing is applied to
        _ordered_names until a real release, just re-packs the card that
        got unpacked at drag start straight back where it already is."""
        self.unbind_all("<B1-Motion>")
        self.unbind_all("<ButtonRelease-1>")
        self._stop_autoscroll()
        self._hide_card_drag_ghost()
        self._hide_card_drag_indicator()
        if self._card_drag_moved:
            self._repack_cards()
        self._card_drag_name = None
        self._card_drag_moved = False
        self._card_drag_target_idx = None
        self._card_drag_last_x_root = None
        self._card_drag_last_y_root = None

    def _on_card_drag_motion(self, event):
        self._card_drag_last_x_root = event.x_root
        self._card_drag_last_y_root = event.y_root
        if not self._card_drag_moved:
            # Small dead zone so a plain click (press+release without real
            # movement) doesn't flash the ghost/indicator for a frame.
            if abs(event.x_root - self._card_drag_start_x_root) < 4 and \
               abs(event.y_root - self._card_drag_start_y_root) < 4:
                return
            self._card_drag_moved = True
            self._start_card_drag_visuals()
        self._autoscroll_check(event.x_root)
        idx = self._compute_drop_index(event.x_root)
        self._card_drag_target_idx = idx
        # Indicator first, ghost last — _move_card_drag_ghost lifts the
        # ghost above it, so the translucent card reads as sitting on top
        # of the "I" beam rather than the beam cutting through it.
        self._update_card_drag_indicator(idx)
        self._move_card_drag_ghost(event.x_root, event.y_root)

    def _on_card_drag_release(self, _event):
        self.unbind_all("<B1-Motion>")
        self.unbind_all("<ButtonRelease-1>")
        self._stop_autoscroll()
        self._hide_card_drag_ghost()
        self._hide_card_drag_indicator()
        if self._card_drag_moved:
            others = [n for n in self._ordered_names if n != self._card_drag_name]
            idx = self._card_drag_target_idx if self._card_drag_target_idx is not None else len(others)
            idx = max(0, min(idx, len(others)))
            others.insert(idx, self._card_drag_name)
            self._ordered_names = others
            self._repack_cards()
            library = logic.load_pattern_library()
            by_name = {p["name"]: p for p in library}
            reordered = [by_name[n] for n in self._ordered_names if n in by_name]
            logic.save_pattern_library(reordered)
        else:
            self._set_selection({self._card_drag_name})
            self._range_anchor = self._card_drag_name
        self._card_drag_name = None
        self._card_drag_moved = False
        self._card_drag_target_idx = None
        self._card_drag_last_x_root = None
        self._card_drag_last_y_root = None

    def _start_card_drag_visuals(self):
        """Fires once a card-press turns into a real drag (past the dead
        zone in _on_card_drag_motion): snapshots the card's current pixels
        into the ghost overlay, then unpacks the real card — leaving a gap
        in the filmstrip — for the rest of the drag. _ordered_names is
        deliberately left untouched here; the actual reorder only happens
        in _on_card_drag_release, based on wherever the indicator last
        pointed."""
        card = self.pattern_cards.get(self._card_drag_name)
        if card is None:
            return
        self._show_card_drag_ghost(card)
        card.pack_forget()

    def _compute_drop_index(self, x_root):
        """Where the dragged card would land (as an index into the *other*
        cards, i.e. self._ordered_names minus the one being dragged) if
        dropped at this screen x — the first other card whose horizontal
        center the cursor is still left of, or the very end if it's past
        all of them. Pure geometry off each card's own winfo_rootx/width,
        same reasoning as _card_at: the ghost/indicator overlays sitting
        on top would confuse a hit-test-based lookup, but they don't
        affect stored widget geometry at all."""
        others = [n for n in self._ordered_names if n != self._card_drag_name]
        for i, name in enumerate(others):
            card = self.pattern_cards.get(name)
            if card is None:
                continue
            center = card.winfo_rootx() + card.winfo_width() / 2
            if x_root < center:
                return i
        return len(others)

    # -- Autoscroll while dragging near the gallery's visible edge -------
    def _autoscroll_check(self, x_root):
        canvas_x1 = self.gallery_canvas.winfo_rootx()
        canvas_x2 = canvas_x1 + self.gallery_canvas.winfo_width()
        if x_root < canvas_x1 + self.AUTOSCROLL_MARGIN:
            self._start_autoscroll(-1)
        elif x_root > canvas_x2 - self.AUTOSCROLL_MARGIN:
            self._start_autoscroll(1)
        else:
            self._stop_autoscroll()

    def _start_autoscroll(self, direction):
        if self._card_drag_scroll_job is not None and self._card_drag_scroll_dir == direction:
            return  # already autoscrolling this way
        self._stop_autoscroll()
        self._card_drag_scroll_dir = direction
        self._autoscroll_step()

    def _autoscroll_step(self):
        self.gallery_canvas.xview_scroll(self._card_drag_scroll_dir, "units")
        # Cards' own screen positions just shifted with the scroll even
        # though the cursor didn't move, so the indicator/ghost need a
        # refresh here too rather than waiting for the next real
        # <B1-Motion> (which may not come until the cursor leaves the
        # margin, autoscroll's whole reason for existing).
        if self._card_drag_last_x_root is not None:
            idx = self._compute_drop_index(self._card_drag_last_x_root)
            self._card_drag_target_idx = idx
            self._update_card_drag_indicator(idx)
            self._move_card_drag_ghost(self._card_drag_last_x_root, self._card_drag_last_y_root)
        self._card_drag_scroll_job = self.after(30, self._autoscroll_step)

    def _stop_autoscroll(self):
        if self._card_drag_scroll_job is not None:
            self.after_cancel(self._card_drag_scroll_job)
            self._card_drag_scroll_job = None
        self._card_drag_scroll_dir = None

    # -- The floating "ghost" card that follows the cursor ---------------
    def _create_card_drag_ghost(self):
        """Built once up front and toggled with deiconify/withdraw per-
        drag, same reasoning as _create_bg_drag_overlay. Alpha'd to ~60%
        opacity so it visibly reads as "being dragged" rather than a
        second solid copy of the card."""
        win = tk.Toplevel(self)
        win.overrideredirect(True)
        win.attributes("-alpha", 0.6)
        win.attributes("-topmost", True)
        label = tk.Label(win, bg="white", bd=0)
        label.pack(fill="both", expand=True)
        self._card_drag_ghost_label = label
        win.withdraw()
        self._make_overlay_noactivate(win)
        return win

    def _show_card_drag_ghost(self, card):
        """Grabs the real card's current on-screen pixels (PIL ImageGrab —
        Pillow's already a hard dependency, see requirements.txt) into the
        ghost overlay so it's a faithful stand-in — notes, name, snap
        divisor and all — rather than a generic placeholder. Falls back to
        a plain text label if the grab ever fails (e.g. some display-
        scaling edge case); the drag still works either way, just less
        pretty."""
        from PIL import ImageGrab, ImageTk
        x1, y1 = card.winfo_rootx(), card.winfo_rooty()
        w, h = card.winfo_width(), card.winfo_height()
        photo = None
        try:
            snap = ImageGrab.grab(bbox=(x1, y1, x1 + w, y1 + h))
            photo = ImageTk.PhotoImage(snap)
        except Exception:
            photo = None
        self._card_drag_ghost_photo = photo  # keep alive — Tk drops a GC'd PhotoImage from the label
        if photo is not None:
            self._card_drag_ghost_label.configure(image=photo, text="", bg="white")
        else:
            self._card_drag_ghost_label.configure(image="", text=self._card_drag_name, bg="white", fg="black")
        self._card_drag_ghost.geometry(f"{w}x{h}+{x1}+{y1}")
        self._card_drag_ghost.deiconify()

    def _move_card_drag_ghost(self, x_root, y_root):
        dx, dy = self._card_drag_offset
        self._card_drag_ghost.geometry(f"+{x_root - dx}+{y_root - dy}")
        # deiconify() (not lift() — see _update_card_drag_indicator's own
        # note on why) re-asserts this on top of the indicator each frame,
        # since it's always called after the indicator's own deiconify
        # within the same motion/autoscroll tick.
        self._card_drag_ghost.deiconify()

    def _hide_card_drag_ghost(self):
        self._card_drag_ghost.withdraw()
        self._card_drag_ghost_label.configure(image="", text="")
        self._card_drag_ghost_photo = None

    # -- The "I"-beam drop-position indicator -----------------------------
    def _create_card_drag_indicator(self):
        """A slim always-on-top 'I'-beam overlay (a vertical bar with caps
        top and bottom, like a text-insertion cursor) marking the gap the
        dragged card would land in if dropped right now. A separate
        overlay Toplevel rather than a canvas line for the same reason as
        _bg_drag_overlay: create_window-embedded PatternCard widgets
        always draw on top of plain canvas items regardless of stacking
        order, so a line drawn on gallery_canvas itself could end up
        hidden behind a card instead of visibly marking the gap next to
        it. Drawn once at a fixed height matching gallery_canvas's own
        fixed height — only its x position changes per drag."""
        h = 140
        w = 14
        win = tk.Toplevel(self)
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        win.configure(bg="white")
        canvas = tk.Canvas(win, width=w, height=h, bg="white", highlightthickness=0)
        canvas.pack(fill="both", expand=True)
        color = "#2e9fd0"
        canvas.create_line(w // 2, 4, w // 2, h - 4, fill=color, width=3)
        canvas.create_line(2, 4, w - 2, 4, fill=color, width=3)
        canvas.create_line(2, h - 4, w - 2, h - 4, fill=color, width=3)
        win.withdraw()
        self._make_overlay_noactivate(win)
        return win

    def _update_card_drag_indicator(self, idx):
        others = [n for n in self._ordered_names if n != self._card_drag_name]
        canvas_x1 = self.gallery_canvas.winfo_rootx()
        canvas_x2 = canvas_x1 + self.gallery_canvas.winfo_width()
        canvas_y1 = self.gallery_canvas.winfo_rooty()
        if not others:
            x = canvas_x1 + 10
        elif idx <= 0:
            card = self.pattern_cards.get(others[0])
            x = card.winfo_rootx() - 4 if card is not None else canvas_x1 + 10
        elif idx >= len(others):
            card = self.pattern_cards.get(others[-1])
            x = card.winfo_rootx() + card.winfo_width() + 4 if card is not None else canvas_x2 - 10
        else:
            left = self.pattern_cards.get(others[idx - 1])
            right = self.pattern_cards.get(others[idx])
            if left is not None and right is not None:
                x = (left.winfo_rootx() + left.winfo_width() + right.winfo_rootx()) // 2
            else:
                x = canvas_x1 + 10
        x = max(canvas_x1, min(x, canvas_x2))
        w = 14
        self._card_drag_indicator.geometry(f"+{x - w // 2}+{canvas_y1}")
        # deiconify(), not lift() — repeatedly calling .lift() during a
        # live drag was interrupting Windows' mouse-button capture and
        # freezing the ghost mid-drag (see _move_card_drag_ghost's own
        # note). _bg_drag_overlay's own per-motion refresh already proved
        # deiconify() alone is safe to call every tick; stacking order
        # between this and the ghost instead comes from which of the two
        # was deiconified more recently — this one always runs first, see
        # _on_card_drag_motion / _autoscroll_step.
        self._card_drag_indicator.deiconify()

    def _hide_card_drag_indicator(self):
        self._card_drag_indicator.withdraw()

    def _repack_cards(self):
        for name in self._ordered_names:
            card = self.pattern_cards.get(name)
            if card is not None:
                card.pack_forget()
        for name in self._ordered_names:
            card = self.pattern_cards.get(name)
            if card is not None:
                card.pack(side="left", padx=6, pady=6)

    def _create_bg_drag_overlay(self):
        """Builds the box-select overlay Toplevel once, up front, kept
        withdrawn until a drag actually needs it — see the state comment
        where this is called from __init__. A light-gray translucent band
        matching ManualPatternWindow's own box-select overlay, drawn as a
        borderless, alpha-transparent Toplevel rather than a canvas
        rectangle: PatternCard is a real embedded Tk widget
        (create_window), and Tk always stacks "window" canvas items on top
        of ordinary drawn items regardless of creation order or
        tag_raise/tag_lower — a plain rectangle here would end up hidden
        behind every card instead of tinting them. -alpha/-topmost are
        fine to rely on since this app only ever targets Windows."""
        win = tk.Toplevel(self)
        win.overrideredirect(True)
        win.attributes("-alpha", 0.35)
        win.attributes("-topmost", True)
        win.configure(bg="#808080")
        win.withdraw()
        self._make_overlay_noactivate(win)
        return win

    @staticmethod
    def _make_overlay_noactivate(win):
        """WS_EX_NOACTIVATE keeps showing/moving this overlay from ever
        stealing focus or activation — without it, an always-on-top
        window appearing mid-drag risks interrupting the mouse-button
        capture Tk/Windows relies on to keep delivering <B1-Motion>
        smoothly, which is exactly what made the box-select drag feel
        unreliable before this. WS_EX_TOOLWINDOW just keeps it out of the
        taskbar/Alt-Tab. Best-effort: swallows any failure (e.g. if
        winfo_id() ever doesn't map to a real top-level HWND) since this
        is a cosmetic robustness improvement, not required for correctness."""
        try:
            import ctypes
            GWL_EXSTYLE = -20
            WS_EX_NOACTIVATE = 0x08000000
            WS_EX_TOOLWINDOW = 0x00000080
            win.update_idletasks()
            hwnd = win.winfo_id()
            style = ctypes.windll.user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
            ctypes.windll.user32.SetWindowLongW(hwnd, GWL_EXSTYLE, style | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW)
        except Exception:
            pass

    def begin_bg_drag(self, event=None):
        self._bg_drag_anchor = None
        self._bg_drag_start_x_root = event.x_root if event is not None else None
        self.bind_all("<B1-Motion>", self._on_bg_drag_motion)
        self.bind_all("<ButtonRelease-1>", self._on_bg_drag_release)

    def _on_bg_drag_motion(self, event):
        self._update_bg_drag_overlay(event.x_root)
        target = self._card_at(event.x_root, event.y_root)
        if target is None:
            return
        if self._bg_drag_anchor is None:
            self._bg_drag_anchor = target
            self._range_anchor = target
            self._set_selection({target})
        else:
            self._apply_range_selection(self._bg_drag_anchor, target)

    def _on_bg_drag_release(self, _event):
        self.unbind_all("<B1-Motion>")
        self.unbind_all("<ButtonRelease-1>")
        self._bg_drag_overlay.withdraw()
        if self._bg_drag_anchor is None:
            self.deselect_all()
        self._bg_drag_anchor = None
        self._bg_drag_start_x_root = None

    def _update_bg_drag_overlay(self, current_x_root):
        if self._bg_drag_start_x_root is None:
            return
        canvas_x1 = self.gallery_canvas.winfo_rootx()
        canvas_x2 = canvas_x1 + self.gallery_canvas.winfo_width()
        x1 = max(canvas_x1, min(self._bg_drag_start_x_root, current_x_root))
        x2 = min(canvas_x2, max(self._bg_drag_start_x_root, current_x_root))
        if x2 <= x1:
            self._bg_drag_overlay.withdraw()
            return
        y1 = self.gallery_canvas.winfo_rooty()
        height = self.gallery_canvas.winfo_height()
        self._bg_drag_overlay.geometry(f"{x2 - x1}x{height}+{x1}+{y1}")
        self._bg_drag_overlay.deiconify()

    def toggle_select(self, name):
        if name in self.selected_pattern_names:
            self.selected_pattern_names.discard(name)
        else:
            self.selected_pattern_names.add(name)
        self._range_anchor = name
        self._refresh_selection_visuals()

    def shift_select(self, name):
        """Range-selects from the last plain/ctrl-clicked card up through
        `name` — matching file-explorer shift-click. Repeated shift-clicks
        stay anchored to that same starting card, not the previous
        shift-click's target, so the range can grow or shrink freely."""
        if self._range_anchor is None or self._range_anchor not in self._ordered_names:
            self._set_selection({name})
            self._range_anchor = name
            return
        self._apply_range_selection(self._range_anchor, name)

    def deselect_all(self):
        self._range_anchor = None
        if self.selected_pattern_names:
            self.selected_pattern_names.clear()
            self._refresh_selection_visuals()

    def _apply_range_selection(self, anchor_name, target_name):
        try:
            i1 = self._ordered_names.index(anchor_name)
            i2 = self._ordered_names.index(target_name)
        except ValueError:
            return
        lo, hi = min(i1, i2), max(i1, i2)
        self._set_selection(set(self._ordered_names[lo:hi + 1]))

    def _set_selection(self, names):
        self.selected_pattern_names = set(names)
        self._refresh_selection_visuals()

    def _refresh_selection_visuals(self):
        multi = len(self.selected_pattern_names) >= 2
        for name, card in self.pattern_cards.items():
            card.set_selected(name in self.selected_pattern_names)
            if multi:
                card.hide_badge()
        self._update_bulk_delete_button()

    def _update_bulk_delete_button(self):
        n = len(self.selected_pattern_names)
        if n >= 2:
            self.bulk_delete_btn.configure(text=f"Delete {n} patterns")
            self.bulk_delete_btn.pack(anchor="e")
        else:
            self.bulk_delete_btn.pack_forget()
        # This row's own visibility just changed card1's total content
        # height (see OffsetShifterFrame.refresh for why the outer card
        # needs an explicit redraw whenever something inside it resizes).
        self.card1.redraw()

    def _card_at(self, x_root, y_root):
        """Pure geometry lookup rather than winfo_containing() — the
        box-select overlay (_update_bg_drag_overlay) is a real Toplevel
        sitting exactly over the region being dragged across, and -alpha
        transparency only affects rendering, not OS-level hit-testing, so
        winfo_containing() would find *that* window instead of the card
        underneath it (this was a real bug: selection went erratic mid-drag
        because _card_at kept returning None/the overlay while the cursor
        was over its own translucent overlay). Checking each card's own
        stored geometry directly sidesteps window stacking entirely."""
        for name in self._ordered_names:
            card = self.pattern_cards.get(name)
            if card is None or not card.winfo_ismapped():
                continue
            cx1 = card.winfo_rootx()
            cy1 = card.winfo_rooty()
            cx2 = cx1 + card.winfo_width()
            cy2 = cy1 + card.winfo_height()
            if cx1 <= x_root <= cx2 and cy1 <= y_root <= cy2:
                return name
        return None

    def _confirm_delete(self, message):
        return (not self.app.confirm_pattern_delete) or _ask_yesno(self, "Delete pattern", message)

    def request_delete_single(self, name):
        if not self._confirm_delete(f'Delete pattern "{name}"?'):
            return
        logic.delete_pattern_from_gallery(name)
        self.selected_pattern_names.discard(name)
        self.refresh()

    def request_delete_selected(self):
        names = sorted(self.selected_pattern_names)
        if not names:
            return
        listing = "\n".join(f"- {n}" for n in names)
        if not self._confirm_delete(f"Delete {len(names)} patterns?\n\n{listing}"):
            return
        for name in names:
            logic.delete_pattern_from_gallery(name)
        self.selected_pattern_names.clear()
        self.refresh()

    def open_manual_pattern_editor(self, existing_name=None):
        existing = getattr(self, "_manual_pattern_win", None)
        if existing is not None and existing.winfo_exists():
            existing.lift()
            existing.focus_force()
            return
        self._manual_pattern_win = ManualPatternWindow(self, self, existing_name=existing_name)

    def capture(self):
        name = self.name_var.get().strip()
        if not name:
            name = logic.default_pattern_name()
        if any(p["name"] == name for p in logic.load_pattern_library()):
            _show_alert(self, "Name taken", f'A pattern named "{name}" already exists.')
            return
        try:
            clip = self.clipboard_get()
        except tk.TclError:
            _show_alert(self, "Clipboard empty", "Nothing to read from the clipboard.")
            return
        songs_folder = getattr(self.app, "osu_songs_folder", None)
        if not songs_folder:
            _show_alert(self, "No Songs folder", "Set your osu! Songs folder first (Settings).")
            return
        if not _ask_okcancel(self,
                "Save your map first",
                "Save your map (Ctrl+S) before proceeding!"):
            return
        try:
            _entry, truncated, had_concurrent = logic.capture_pattern_from_osu_selection(name, clip, songs_folder)
        except ValueError as e:
            _show_alert(self, "Couldn't capture pattern", str(e))
            return
        self.name_var.set("")
        self.refresh()
        if had_concurrent:
            _show_alert(self,
                "Concurrent notes dropped",
                f'"{name}" had two or more notes sharing the same timestamp — '
                f"only one was kept at each of those times, the rest were discarded.")
        if truncated:
            max_beats = int(logic.CAPTURED_PATTERN_MAX_BEATS)
            _show_alert(self,
                "Pattern truncated",
                f'"{name}" was longer than {max_beats} beats — notes past that '
                f"point were discarded so the pattern stays a short, reusable snippet.")
        self.notify_done(f'Captured pattern "{name}".')

    def delete_selected(self):
        name = self.selected_pattern_name
        if not name:
            _show_alert(self, "Nothing selected", "Select a pattern to delete first.")
            return
        if not _ask_yesno(self, "Delete pattern", f'Delete pattern "{name}"?'):
            return
        logic.delete_pattern_from_gallery(name)
        self.refresh()

    def insert_selected(self):
        if not self.require_map():
            return
        if not self.selected_pattern_names:
            _show_alert(self, "Nothing selected", "Select a pattern to insert first.")
            return
        if len(self.selected_pattern_names) > 1:
            _show_alert(self, "Multiple patterns selected", "Select exactly one pattern to insert.")
            return
        name = next(iter(self.selected_pattern_names))
        pattern = logic.get_pattern(name)
        if pattern is None:
            _show_alert(self, "Not found", "That pattern no longer exists.")
            self.refresh()
            return

        target_file = self.diff_list.selected()
        if not target_file:
            _show_alert(self, "Nothing selected", "Choose a difficulty to insert into.")
            return

        target_result = logic.parse_time_input(self.target_time_var.get())
        if target_result is None:
            _show_alert(self, "Warning", "Invalid timestamp input")
            return
        target_ms, cleaned = target_result
        self.target_time_var.set(cleaned)

        if not _ask_okcancel(self,
                "Save your map first",
                "Save your map (Ctrl+S) before proceeding!"):
            return

        folder, _ = self.app.get_diff_files()
        logic.insert_pattern_into_map(folder, [target_file], pattern, target_ms)
        self.notify_done("Success! Press Ctrl + L in the editor to load the pattern")
