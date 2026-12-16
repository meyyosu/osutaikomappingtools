"""Helpers components for the application shell."""

import tkinter as tk


def _truncate_to_width(text: str, font_obj: "tkfont.Font", max_width: int) -> str:
    """Shrinks `text` to the longest prefix (plus a trailing "…") that
    still fits within `max_width` pixels under `font_obj`, or returns
    `text` unchanged if it already fits. Binary search over the cut
    point rather than trimming one character at a time — this runs on
    every title-bar resize/map-selection, and a long map title is a lot
    of characters to shrink linearly."""
    if font_obj.measure(text) <= max_width:
        return text
    ellipsis = "…"
    lo, hi = 0, len(text)
    best = ellipsis
    while lo <= hi:
        mid = (lo + hi) // 2
        candidate = text[:mid].rstrip() + ellipsis
        if font_obj.measure(candidate) <= max_width:
            best = candidate
            lo = mid + 1
        else:
            hi = mid - 1
    return best


def _position_over_window(win, reference_widget, width=None, height=None):
    """Positions `win` near wherever the app's main window currently is,
    rather than letting the OS/window manager fall back to whichever
    monitor it considers "primary" — matters if the main window has been
    moved to a different monitor. Centers horizontally over the main
    window and sits a bit below its top edge."""
    top = reference_widget.winfo_toplevel()
    top.update_idletasks()
    px, py = top.winfo_x(), top.winfo_y()
    pw, ph = top.winfo_width(), top.winfo_height()
    win.update_idletasks()
    ww = width if width is not None else win.winfo_reqwidth()
    wh = height if height is not None else win.winfo_reqheight()
    x = px + max(0, (pw - ww) // 2)
    y = py + max(0, (ph - wh) // 3)
    win.geometry(f"{ww}x{wh}+{x}+{y}")


def _add_tooltip(widget, text, align: str = "left"):
    """A small floating tooltip on hover, for title-bar icon buttons whose
    symbol alone isn't self-explanatory. `align="right"` lines the
    tooltip's right edge up with the button's right edge instead of its
    left — useful for buttons sitting near the right edge of the window,
    where a left-aligned tooltip could run off-screen. `text` can be a
    plain string, or a zero-arg callable returning the text to show right
    now (returning None suppresses the tooltip for that hover) — used
    where the same widget needs a different message depending on its
    current state, e.g. search being disabled while indexing."""
    tip = {"window": None}

    def show(_event=None):
        if tip["window"] is not None:
            return
        display_text = text() if callable(text) else text
        if not display_text:
            return
        tw = tk.Toplevel(widget)
        tw.wm_overrideredirect(True)
        tw.attributes("-topmost", True)
        tk.Label(tw, text=display_text, justify="left", background="#ffffe0",
                 relief="solid", borderwidth=1, wraplength=340, font=("Segoe UI", 12),
                 padx=6, pady=3).pack()
        tw.update_idletasks()
        y = widget.winfo_rooty() + widget.winfo_height() + 4
        if align == "right":
            x = widget.winfo_rootx() + widget.winfo_width() - tw.winfo_reqwidth()
        elif align == "center":
            x = widget.winfo_rootx() + (widget.winfo_width() - tw.winfo_reqwidth()) // 2
        else:
            x = widget.winfo_rootx() + 4
        tw.wm_geometry(f"+{x}+{y}")
        tip["window"] = tw

    def hide(_event=None):
        if tip["window"] is not None:
            tip["window"].destroy()
            tip["window"] = None

    widget.bind("<Enter>", show)
    widget.bind("<Leave>", hide)
    widget.bind("<Destroy>", hide)
