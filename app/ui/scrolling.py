"""Scrolling UI components."""

import tkinter as tk
from tkinter import ttk
from scrollbars import AutoHideScrollbar


def _wheel_belongs_to_page(event, canvas):
    """Leave wheel events owned by nested controls out of page scrolling."""
    num = getattr(event, "num", None)
    sequence = f"<Button-{num}>" if num in (4, 5) else "<MouseWheel>"
    widget = event.widget
    while widget is not None and widget is not canvas:
        # Native Text/Listbox/Combobox controls handle wheels on their class
        # bindtag, rather than the instance. Also respect custom bindings on
        # nested canvases and their containers, even at their scroll limits.
        if (widget.bind(sequence)
                or widget.bind_class(widget.winfo_class(), sequence)):
            return False
        widget = widget.master
    # A global binding can also receive events from unrelated windows.
    return widget is canvas



def make_scrollable_toplevel_body(win, bg=None):
    """Wraps a Toplevel's content in a vertically-scrolling canvas — for a
    window whose content can end up taller than the screen, so whatever's
    below the fold (often an Apply/Restart row) stays reachable via
    scrollbar/mouse wheel instead of running off-screen with no way back.
    The scrollbar only appears once content actually overflows the window,
    so a window that already fits looks exactly as it did before. Returns a
    `ttk.Frame` to parent content into, as a drop-in replacement for a plain
    `ttk.Frame(win)` — including a `padding` option to reproduce whatever
    padx/pady margin the caller used to apply on the old frame's own
    `.pack()` call, since that now has to live on the frame itself rather
    than on how it's packed into `win`. Mouse wheel is bound only while the
    pointer is over `win` (the same Enter/Leave-toggled bind_all trick as
    SongSearchResultsWindow — needed since the canvas itself ends up almost
    entirely covered by embedded content, so binding wheel scroll on the
    bare canvas alone doesn't work in practice).

    `bg`, if given, paints the scrolling canvas and the returned frame that
    color instead of leaving them at the default ttk frame background — for
    a caller opting into the light-card theme (see Settings)."""
    outer = ttk.Frame(win)
    outer.pack(fill="both", expand=True)

    canvas_bg = bg if bg is not None else (ttk.Style().lookup("TFrame", "background") or None)
    canvas = tk.Canvas(outer, highlightthickness=0, bg=canvas_bg)
    scrollbar = AutoHideScrollbar(outer, command=canvas.yview, target=canvas)
    canvas.configure(yscrollcommand=scrollbar.set)
    scrollbar.pack(side="right", fill="y")
    canvas.pack(side="left", fill="both", expand=True)

    body = ttk.Frame(canvas)
    if bg is not None:
        style_name = f"ScrollBody{id(body)}.TFrame"
        ttk.Style().configure(style_name, background=bg)
        body.configure(style=style_name)
    window_id = canvas.create_window((0, 0), window=body, anchor="nw")

    def _update_scroll_state(_event=None):
        bbox = canvas.bbox("all")
        canvas.configure(scrollregion=bbox if bbox else (0, 0, 0, 0))
        content_h = bbox[3] if bbox else 0
        if content_h <= canvas.winfo_height():
            canvas.yview_moveto(0)
        scrollbar.set(*canvas.yview())

    def _on_canvas_configure(event):
        canvas.itemconfig(window_id, width=event.width)
        _update_scroll_state()

    body.bind("<Configure>", _update_scroll_state)
    canvas.bind("<Configure>", _on_canvas_configure)

    def _on_wheel(event):
        if not _wheel_belongs_to_page(event, canvas):
            return
        # Nothing to scroll if content already fits — recomputed fresh
        # rather than trusting the last Configure-triggered state (see the
        # matching guard in BaseToolFrame for why).
        _update_scroll_state()
        if not scrollbar.can_scroll:
            return
        if getattr(event, "num", None) == 4 or getattr(event, "delta", 0) > 0:
            canvas.yview_scroll(-3, "units")
        elif getattr(event, "num", None) == 5 or getattr(event, "delta", 0) < 0:
            canvas.yview_scroll(3, "units")

    def _bind_wheel(_event=None):
        win.bind_all("<MouseWheel>", _on_wheel)
        win.bind_all("<Button-4>", _on_wheel)
        win.bind_all("<Button-5>", _on_wheel)

    def _unbind_wheel(_event=None):
        win.unbind_all("<MouseWheel>")
        win.unbind_all("<Button-4>")
        win.unbind_all("<Button-5>")

    win.bind("<Enter>", _bind_wheel)
    win.bind("<Leave>", _unbind_wheel, add="+")
    win.bind("<Destroy>", _unbind_wheel)

    return body
