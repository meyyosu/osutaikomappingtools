"""Dialogs UI components."""

import os
import subprocess
import sys
import tkinter as tk
from scrollbars import AutoHideScrollbar
from .theme import (
    FRONT_BORDER,
    FRONT_CARD_BG,
    FRONT_TEXT,
    FRONT_TEXT_MUTED,
    LIGHT_ACCENT,
    LIGHT_ACCENT_SOFT,
)
from .widgets import (
    _draw_rounded_rect,
    _make_accent_button,
    _make_ghost_button,
    _position_over_window,
)


def _reveal_in_explorer(path: str):
    """Opens the OS file explorer with `path` pre-selected — used after
    exporting a re-encoded external audio file so the user immediately
    sees the result sitting next to the source file they picked, rather
    than having to go find it themselves. Best-effort: swallows failures
    (e.g. explorer.exe missing on a stripped-down system) rather than
    surfacing a second error on top of an already-successful export."""
    try:
        if sys.platform == "win32":
            subprocess.Popen(["explorer", f"/select,{os.path.normpath(path)}"])
        elif sys.platform == "darwin":
            subprocess.Popen(["open", "-R", path])
        else:
            subprocess.Popen(["xdg-open", os.path.dirname(path)])
    except OSError:
        pass



class _DialogChoiceButton(tk.Canvas):
    """One full-width rounded-rect choice button for `_ask_choice_dialog`
    — text-only (no icon; see CLAUDE.md/this class's own history — an
    earlier version drew a hand-drawn icon per button, removed on request
    since ttk.Button's plain text-button look was preferred here).
    `primary` renders the option as the highlighted/recommended choice
    (soft indigo fill, bold indigo label) the way the mockup this was
    built from always highlights the first/safest option; every other
    option gets the same soft highlight only on hover, as ordinary hover
    feedback rather than a "recommended" marker."""

    HEIGHT = 46
    RADIUS = 12

    def __init__(self, parent, label: str, primary: bool, command):
        super().__init__(parent, height=self.HEIGHT, highlightthickness=0,
                          bg=FRONT_CARD_BG, cursor="hand2")
        self._label = label
        self._primary = primary
        self._command = command
        self._hover = False
        self.bind("<Configure>", lambda _e: self._redraw())
        self.bind("<Enter>", lambda _e: self._set_hover(True))
        self.bind("<Leave>", lambda _e: self._set_hover(False))
        self.bind("<Button-1>", lambda _e: self._command())

    def _set_hover(self, hover: bool):
        self._hover = hover
        self._redraw()

    def _redraw(self):
        self.delete("all")
        w = self.winfo_width()
        h = self.HEIGHT
        if w <= 1:
            return
        highlighted = self._primary or self._hover
        fill = LIGHT_ACCENT_SOFT if highlighted else FRONT_CARD_BG
        outline = LIGHT_ACCENT_SOFT if highlighted else FRONT_BORDER
        text_color = LIGHT_ACCENT if self._primary else FRONT_TEXT
        font = ("Segoe UI", 11, "bold") if self._primary else ("Segoe UI", 11)
        _draw_rounded_rect(self, 1, 1, w - 1, h - 1, self.RADIUS,
                            fill=fill, outline=outline, width=1.4)
        self.create_text(w / 2, h / 2, text=self._label, fill=text_color, font=font)



def _ask_choice_dialog(parent, title: str, message: str, options: list) -> str:
    """Modal prompt styled as a light card: a bold title + close control,
    a divider, the message, then one full-width rounded button per
    (label, value) in `options` — plain `messagebox` dialogs don't
    support custom button labels, so this is a small dedicated Toplevel
    instead. Blocks until closed (via `wait_window`) and returns
    whichever value was clicked; closing via the close control or Escape
    returns `options[-1][1]` (every caller puts "cancel" last, matching
    how a dismissed dialog should always read as "cancel")."""
    cancel_value = options[-1][1]
    existing = getattr(parent, "_choice_dialog_win", None)
    if existing is not None and existing.winfo_exists():
        existing.lift()
        existing.focus_force()
        return cancel_value
    result = {"choice": cancel_value}
    WRAP = 360
    top = parent.winfo_toplevel()
    # Whichever widget had keyboard focus before this dialog opened (e.g.
    # the search box that triggered it) — restored explicitly once the
    # dialog closes, below. Needed because of a real Tk/Windows gotcha:
    # destroying an `overrideredirect` Toplevel that held `grab_set()` and
    # OS keyboard focus does not reliably hand focus back to the owner
    # window on its own — confirmed for real (search box became untypeable
    # after dismissing the "No songs matched" alert, staying that way even
    # after clicking back into it, until the window was refocused some
    # other way). `focus_get()` can itself raise if the current focus
    # owner is a widget on a different, already-destroyed Toplevel.
    try:
        previously_focused = top.focus_get()
    except tk.TclError:
        previously_focused = None

    win = tk.Toplevel(parent)
    parent._choice_dialog_win = win
    win.withdraw()
    win.overrideredirect(True)
    win.configure(bg=FRONT_CARD_BG, highlightthickness=1, highlightbackground=FRONT_BORDER)

    def choose(value):
        result["choice"] = value
        win.destroy()

    header = tk.Frame(win, bg=FRONT_CARD_BG)
    header.pack(fill="x", padx=20, pady=(18, 0))
    tk.Label(header, text=title, font=("Segoe UI", 14, "bold"), bg=FRONT_CARD_BG,
             fg=FRONT_TEXT).pack(side="left")

    close_btn = tk.Label(header, text="✕", font=("Segoe UI", 11), bg=FRONT_CARD_BG,
                          fg=FRONT_TEXT_MUTED, cursor="hand2")
    close_btn.pack(side="right", anchor="n")
    close_btn.bind("<Button-1>", lambda _e: choose(cancel_value))
    close_btn.bind("<Enter>", lambda _e: close_btn.configure(fg=FRONT_TEXT))
    close_btn.bind("<Leave>", lambda _e: close_btn.configure(fg=FRONT_TEXT_MUTED))

    tk.Frame(win, bg=FRONT_BORDER, height=1).pack(fill="x", padx=20, pady=(16, 16))

    tk.Label(win, text=message, font=("Segoe UI", 11), bg=FRONT_CARD_BG, fg=FRONT_TEXT,
             wraplength=WRAP, justify="left", anchor="w").pack(fill="x", padx=20)

    btn_col = tk.Frame(win, bg=FRONT_CARD_BG)
    btn_col.pack(fill="x", padx=20, pady=(20, 20))
    for i, (label, value) in enumerate(options):
        btn = _DialogChoiceButton(btn_col, label, i == 0, lambda v=value: choose(v))
        btn.pack(fill="x", pady=(0, 8) if i < len(options) - 1 else 0)

    win.protocol("WM_DELETE_WINDOW", lambda: choose(cancel_value))
    win.bind("<Escape>", lambda e: choose(cancel_value))
    win.transient(parent.winfo_toplevel())
    _position_over_window(win, parent)
    win.deiconify()
    win.lift()
    win.focus_force()
    win.grab_set()
    parent.wait_window(win)
    parent._choice_dialog_win = None
    top.focus_force()
    if previously_focused is not None:
        try:
            previously_focused.focus_set()
        except tk.TclError:
            pass  # the previously-focused widget no longer exists
    return result["choice"]



def _confirm_partial_diff_apply(parent, diff_list, change, unchecked=None):
    """Confirm an operation that leaves unchecked difficulties out of sync."""
    if unchecked is None:
        unchecked = [label for label, var in diff_list.vars.items() if not var.get()]
    if not unchecked:
        return True
    existing = getattr(parent, "_partial_diff_warning_win", None)
    if existing is not None and existing.winfo_exists():
        existing.lift()
        existing.focus_force()
        return False

    messages = {
        "metadata": " will not be applied metadata change and may cause the mapset's metadata to be out of sync.",
        "timing": " will not be applied timing change and may cause the mapset's timing to be out of sync.",
        "kiai": " will not be applied and may cause kiai inconsistency between difficulties.",
        "volume": " will not be applied and may cause volume inconsistency between difficulties.",
        "video": " will not be applied video change and may cause video not to appear in those difficulties.",
        "audio": " will not be applied audio's silence change and may cause desync in those difficulties.",
        "background": "'s background might not appear correctly if left unchecked.",
    }
    top = parent.winfo_toplevel()
    previous_focus = top.focus_get()
    result = False
    win = tk.Toplevel(parent)
    parent._partial_diff_warning_win = win
    win.withdraw()
    win.title("Unchecked difficulties")
    win.configure(bg=FRONT_CARD_BG)
    win.resizable(False, False)

    def choose(proceed=False):
        nonlocal result
        result = proceed
        win.destroy()

    tk.Label(win, text="Unchecked difficulties", bg=FRONT_CARD_BG, fg=FRONT_TEXT,
             font=("Segoe UI", 14, "bold")).pack(anchor="w", padx=24, pady=(20, 16))
    body = tk.Frame(win, bg=FRONT_CARD_BG)
    body.pack(fill="x", padx=24)
    message = tk.Text(body, width=64, height=3, wrap="word", font=("Segoe UI", 11),
                      bg=FRONT_CARD_BG, fg=FRONT_TEXT, relief="flat", bd=0,
                      highlightthickness=0, takefocus=0, cursor="arrow")
    message.pack(side="left", fill="both", expand=True)
    message.tag_configure("diffs", font=("Segoe UI", 11, "bold"))
    message.insert("end", ", ".join(unchecked), "diffs")
    message.insert("end", messages[change] + " Are you sure you want to proceed?")
    message.configure(state="disabled")
    win.update_idletasks()
    lines = message.count("1.0", "end", "displaylines")[0]
    message.configure(height=min(12, max(3, lines)))
    if lines > 12:
        scrollbar = AutoHideScrollbar(body, orient="vertical", command=message.yview)
        scrollbar.pack(side="right", fill="y")
        message.configure(yscrollcommand=scrollbar.set)

    buttons = tk.Frame(win, bg=FRONT_CARD_BG)
    buttons.pack(fill="x", padx=24, pady=(20, 20))
    _make_accent_button(buttons, "Go back", choose).pack(side="right")
    _make_ghost_button(buttons, "Proceed anyway", lambda: choose(True),
                       bg=FRONT_CARD_BG, fg=FRONT_TEXT).pack(side="right", padx=(0, 10))
    win.protocol("WM_DELETE_WINDOW", choose)
    win.bind("<Escape>", lambda _e: choose())
    win.bind("<Return>", lambda _e: choose())
    win.transient(top)
    _position_over_window(win, parent)
    win.deiconify()
    win.lift()
    win.focus_force()
    win.grab_set()
    parent.wait_window(win)
    parent._partial_diff_warning_win = None
    top.focus_force()
    if previous_focus is not None:
        try:
            previous_focus.focus_set()
        except tk.TclError:
            pass
    return result



def _ask_silence_quality_choice(parent) -> str:
    """Shown when Add Silence is checked but ffmpeg and/or ffprobe aren't
    resolvable (see `logic.audio_tools_fully_available`). Returns
    "install", "proceed", or "cancel"."""
    return _ask_choice_dialog(
        parent, "Audio quality",
        "You need to install ffmpeg and ffprobe to preserve quality. "
        "Otherwise, audio will receive quality loss.",
        [("Install automatically", "install"),
         ("Proceed with quality loss", "proceed"),
         ("Cancel", "cancel")])



def _ask_ffmpeg_required_choice(parent, feature_name: str = "This feature") -> str:
    """Shown when a feature needing ffmpeg (the Taiko Video Resizer, Audio
    Re-encode) is used but ffmpeg isn't resolvable (see
    `logic.ffmpeg_available`) — unlike Add Silence there's no degraded-
    quality fallback to proceed with, so this only offers "install" or
    "cancel". Returns "install" or "cancel". `feature_name` names whichever
    feature triggered this, e.g. "The Taiko Video Resizer"/"Audio
    Re-encode" — read as the start of a sentence."""
    return _ask_choice_dialog(
        parent, "FFmpeg required",
        f"{feature_name} needs ffmpeg, which wasn't found on this system.",
        [("Install automatically", "install"), ("Cancel", "cancel")])



def _ask_mpv_required_choice(parent) -> str:
    """Shown when the video offset live preview is opened but mpv isn't
    resolvable (see `logic.mpv_available`). Returns "install" or
    "cancel"."""
    return _ask_choice_dialog(
        parent, "mpv required",
        "The live video preview needs mpv, which wasn't found on this system.",
        [("Install automatically", "install"), ("Cancel", "cancel")])



def _ask_waifu2x_required_choice(parent) -> str:
    """Shown when BG Settings' "Upscale BG" is used but
    waifu2x-ncnn-vulkan isn't resolvable (see `logic.waifu2x_available`).
    Returns "install" or "cancel"."""
    return _ask_choice_dialog(
        parent, "waifu2x required",
        "Upscaling the background needs waifu2x-ncnn-vulkan, which wasn't found on this "
        "system.",
        [("Install automatically", "install"), ("Cancel", "cancel")])



def _show_alert(parent, title: str, message: str, ok_label: str = "OK"):
    """The light-theme replacement for `messagebox.showinfo`/
    `showwarning`/`showerror` — all three collapsed into one plain
    single-button card, since dropping the per-severity icon (see
    `_ask_choice_dialog`'s own history) removed the only visual reason to
    tell them apart; the title/message text alone already carries
    whichever of "it worked"/"needs attention"/"failed" applies (e.g.
    "Invalid value", "No map selected", "Error"). Built directly on
    `_ask_choice_dialog` with a single option, so it shares its exact
    look. Blocks until dismissed; the return value is never meaningful
    (mirrors messagebox's own show* functions, whose return value every
    caller here already ignored)."""
    _ask_choice_dialog(parent, title, message, [(ok_label, "ok")])



def _ask_yesno(parent, title: str, message: str, yes_label: str = "Yes", no_label: str = "No") -> bool:
    """The light-theme replacement for `messagebox.askyesno`. Returns
    True/False; closing via the close control or Escape returns False,
    matching `askyesno`'s own falsy-on-dismiss behavior."""
    return _ask_choice_dialog(parent, title, message, [(yes_label, True), (no_label, False)])



def _ask_okcancel(parent, title: str, message: str, ok_label: str = "OK") -> bool:
    """The light-theme replacement for `messagebox.askokcancel`. Returns
    True/False; closing via the close control or Escape returns False."""
    return _ask_choice_dialog(parent, title, message, [(ok_label, True), ("Cancel", False)])



def _ask_yesnocancel(parent, title: str, message: str):
    """The light-theme replacement for `messagebox.askyesnocancel`.
    Returns True/False/None (Cancel); closing via the close control or
    Escape returns None, matching `askyesnocancel`'s own dismiss-is-
    Cancel behavior."""
    return _ask_choice_dialog(parent, title, message, [("Yes", True), ("No", False), ("Cancel", None)])
