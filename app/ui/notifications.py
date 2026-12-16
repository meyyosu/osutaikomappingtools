"""Notifications UI components."""

import math
import sys
import tkinter as tk
from tkinter import font as tkfont
from .theme import (
    FRONT_BG,
)
from .widgets import (
    _draw_rounded_rect,
)


def _notification_icon_image(bg, accent, kind="success", progress=None, angle=90):
    """Render small notification symbols at 6x size for smooth downsampling.

    Composite against the card's actual fill, so antialiased edges never
    pick up the Toplevel's transparent color key.
    """
    from PIL import Image, ImageDraw

    scale, size = 6, 28
    image = Image.new("RGB", (size * scale, size * scale), bg)
    draw = ImageDraw.Draw(image)

    def box(coords):
        return tuple(int(value * scale) for value in coords)

    def dot(x, y, radius, color):
        draw.ellipse(box((x - radius, y - radius, x + radius, y + radius)), fill=color)

    if kind == "progress":
        bounds = box((4, 4, 24, 24))
        stroke = int(2.5 * scale)
        draw.ellipse(bounds, outline="#f2e4bc", width=stroke)
        extent = 100 if progress is None else 360 * max(0.0, min(1.0, progress))
        start = -angle if progress is None else -90
        if extent >= 360:
            draw.ellipse(bounds, outline=accent, width=stroke)
        elif extent > 0:
            draw.arc(bounds, start=start, end=start + extent, fill=accent, width=stroke)
            # Pillow strokes sit inside their bounding box. Put round caps
            # on the stroke's centerline, at both ends of the arc.
            for degrees in (start, start + extent):
                radians = math.radians(degrees)
                dot(14 + 8.75 * math.cos(radians),
                    14 + 8.75 * math.sin(radians), 1.25, accent)
    else:
        draw.ellipse(box((2, 2, 26, 26)), fill=accent)
        if kind == "success":
            points = [(9, 14), (13, 18), (20, 10)]
            draw.line([box(point) for point in points], fill="white",
                      width=int(2.5 * scale), joint="curve")
            for x, y in points:
                dot(x, y, 1.25, "white")
        else:
            draw.line(box((14, 8, 14, 15)), fill=bg, width=int(2.5 * scale))
            dot(14, 8, 1.25, bg)
            dot(14, 15, 1.25, bg)
            dot(14, 20, 1.3, bg)
    return image.resize((size, size), Image.Resampling.LANCZOS)



def show_toast(widget, message: str, bg="#effbeb", fg="#20332a",
               display_ms=3250, fade_ms=250, steps=20):
    """Rounded, auto-dismissing feedback with a fade and 8px upward entrance.

    Transient ownership keeps it above its owner without floating over
    other apps. No grab or focus change: feedback remains non-modal.
    A fresh message replaces the owner's previous toast.
    """
    top = widget.winfo_toplevel()
    previous = getattr(top, "_active_toast", None)
    if previous is not None and previous.winfo_exists():
        previous.destroy()
    toast = tk.Toplevel(top)
    toast.withdraw()
    top._active_toast = toast
    toast.overrideredirect(True)
    toast.transient(top)
    toast.attributes("-alpha", 0.0)
    # Windows' color key cuts out the canvas corners rather than leaving
    # a rectangular window behind the rounded card.
    transparent = "#ff00ff"
    toast.configure(bg=transparent)
    if sys.platform == "win32":
        toast.attributes("-transparentcolor", transparent)
    else:
        transparent = FRONT_BG

    success = bg == "#effbeb"
    accent = "#4ecb50" if success else fg
    border = "#a5df91" if success else bg
    top.update_idletasks()
    font = tkfont.Font(toast, family="Segoe UI", size=11)
    width = min(max(280, font.measure(message) + 72),
                max(180, min(760, top.winfo_width() - 32)))
    canvas = tk.Canvas(toast, width=width, height=46, bg=transparent,
                       highlightthickness=0, bd=0)
    canvas.pack()
    text = canvas.create_text(54, 23, text=message, anchor="w", fill=fg,
                              font=font, width=width - 72, justify="left")
    text_box = canvas.bbox(text)
    height = max(46, text_box[3] - text_box[1] + 24)
    canvas.configure(height=height)
    canvas.coords(text, 54, height / 2)
    card = _draw_rounded_rect(canvas, 1, 1, width - 1, height - 1, 12,
                              fill=bg, outline=border, width=1)
    canvas.tag_lower(card)
    from PIL import ImageTk
    toast._icon_image = ImageTk.PhotoImage(
        _notification_icon_image(bg, accent, "success" if success else "notice"), master=toast)
    canvas.create_image(30, height / 2, image=toast._icon_image)

    toast.update_idletasks()
    x = top.winfo_rootx() + max(0, (top.winfo_width() - width) // 2)
    y = top.winfo_rooty() + 40
    steps = max(1, steps)
    interval = max(1, fade_ms // steps)
    pending = None
    dismissing = False

    def schedule(delay, callback):
        nonlocal pending
        pending = toast.after(delay, callback)

    def cleanup(_event):
        nonlocal pending
        if _event.widget is not toast:
            return
        if pending is not None:
            toast.after_cancel(pending)
            pending = None
        if getattr(top, "_active_toast", None) is toast:
            top._active_toast = None

    toast.bind("<Destroy>", cleanup)

    def animate(step, reverse=False, start_alpha=1.0):
        progress = step / steps
        eased = 1 - (1 - progress) ** 3
        toast.attributes("-alpha", start_alpha * (1 - eased) if reverse else eased)
        if not reverse:
            toast.geometry(f"{width}x{height}+{x}+{y + int(8 * (1 - eased))}")
        if step < steps:
            schedule(interval, lambda: animate(step + 1, reverse, start_alpha))
        elif reverse:
            toast.destroy()
        else:
            schedule(display_ms, dismiss)

    def dismiss(_event=None):
        nonlocal dismissing
        if dismissing:
            return
        dismissing = True
        if pending is not None:
            toast.after_cancel(pending)
        animate(0, True, float(toast.attributes("-alpha")))

    toast.bind("<Escape>", dismiss)
    animate(0)
    toast.deiconify()
    # Explicitly raise borderless windows; transient alone does not do it.
    toast.lift()
    return toast
