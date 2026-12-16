"""Inputs UI components."""

import re
import tkinter as tk
from tkinter import ttk
import tools_logic as logic
from .widgets import (
    InfoIcon,
)


def _scale_value_at_x(scale, x: int) -> float:
    """The value a horizontal Scale *should* jump to for a click at pixel
    x — ttk.Scale's own default trough-click behavior only steps by a
    tiny increment rather than jumping to the clicked position, so this
    is used to override that and make a click land exactly where you'd
    expect."""
    width = scale.winfo_width()
    from_ = float(scale.cget("from"))
    to_ = float(scale.cget("to"))
    frac = max(0.0, min(1.0, x / max(1, width)))
    return from_ + frac * (to_ - from_)



# A valid osu! timestamp is "mm:ss:mmm" (matching osu! stable's own editor
# — see parse_osu_cursor_timestamp in tools_logic.py) or a plain ms number
# ("x") — this matches any *prefix* of that shape, so it can gate a text
# field's keystrokes as they're typed (rejecting letters/extra separators
# immediately) while still allowing the value to be built up one character
# at a time. Shared by every "restrict to a time range" field.
_PARTIAL_TIME_RE = re.compile(r"^\d*(:\d{0,2}(:\d{0,3})?)?$")



def _validate_partial_time(P: str) -> bool:
    return len(P) <= 15 and bool(_PARTIAL_TIME_RE.match(P))



def _paste_time_field(widget, var: tk.StringVar):
    """Overrides the default paste behaviour for a timestamp field: rather
    than dumping the raw clipboard text in (which the strict key validator
    above would usually reject outright), pulls out just the timestamp/ms
    number it contains — e.g. pasting "01:02.003 (copied from editor)"
    leaves "01:02.003"."""
    try:
        clip = widget.clipboard_get()
    except tk.TclError:
        return "break"
    result = logic.parse_time_input(clip)
    if result is not None:
        _, cleaned = result
        var.set(cleaned[:15])
    return "break"



def add_header(parent, title: str, info_text: str = None):
    """Adds a big bold section header at the top of a tool screen, with an
    optional InfoIcon describing the tool as a whole right next to it."""
    row = ttk.Frame(parent)
    row.pack(fill="x", padx=10, pady=(10, 4))
    ttk.Label(row, text=title, font=("Segoe UI", 20, "bold")).pack(side="left")
    if info_text:
        InfoIcon(row, info_text).pack(side="left", padx=(6, 0))
    return row




def _fmt_ms_timestamp(ms) -> str:
    """A raw millisecond value as osu!'s `mm:ss:mmm` editor timestamp."""
    ms = int(round(ms))
    sign = "-" if ms < 0 else ""
    ms = abs(ms)
    m, rem = divmod(ms, 60000)
    s, mmm = divmod(rem, 1000)
    return f"{sign}{m:02d}:{s:02d}:{mmm:03d}"



def _parse_ms_timestamp(s):
    """Inverse of `_fmt_ms_timestamp` — accepts an `mm:ss:mmm` timestamp (an
    optional leading `-` is honoured, unlike `logic.parse_time_input` which
    ignores sign) or a plain millisecond number. Returns float ms, or None if
    nothing parseable is there."""
    s = str(s).strip()
    neg = s.startswith("-")
    if neg:
        s = s[1:].strip()
    if ":" in s or "." in s:
        p = logic.parse_time_input(s)
        v = float(p[0]) if p else None
    else:
        try:
            v = float(s)
        except ValueError:
            v = None
    if v is None:
        return None
    return -v if neg else v
