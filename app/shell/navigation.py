"""Navigation components for the application shell."""

import time
import tkinter as tk
from tkinter import ttk
from tkinter import font as tkfont
from scrollbars import AutoHideScrollbar as _SidebarScrollbar
from .constants import (
    SIDEBAR_CATEGORIES,
    SIDEBAR_ITEMS,
    UI_ACCENT,
    UI_ACCENT_SOFT,
    UI_BG,
    UI_BORDER,
    UI_SOFT,
    UI_TEXT,
    UI_TEXT_MUTED,
)
from .helpers import (
    _truncate_to_width,
)


class NavigationMixin:
    # ------------------------------------------------------------------
    def _build_body(self):
        body = tk.Frame(self, bg=UI_BG)
        body.pack(side="top", fill="both", expand=True)

        self.sidebar = tk.Frame(body, width=280, bg=UI_BG)
        self.sidebar.pack(side="left", fill="y")
        self.sidebar.pack_propagate(False)

        tk.Frame(body, width=1, bg=UI_BORDER).pack(side="left", fill="y")

        self.sidebar_buttons = {}
        self.sidebar_categories = {}
        self._sidebar_canvas = tk.Canvas(self.sidebar, bg=UI_BG, bd=0,
                                         highlightthickness=0, yscrollincrement=16)
        # A permanent slim hit area avoids resizing the content on reveal.
        self._sidebar_scrollbar = _SidebarScrollbar(
            self.sidebar, command=self._sidebar_canvas.yview)
        self._sidebar_scrollbar.pack(side="right", fill="y")
        self._sidebar_canvas.configure(yscrollcommand=self._sidebar_scrollbar.set)
        self._sidebar_canvas.pack(side="left", fill="both", expand=True)
        self.sidebar_categories = {
            name: {"expanded": True, "openness": 1.0, "animation_job": None,
                   "items": items}
            for name, items in SIDEBAR_CATEGORIES
        }
        self.sidebar_buttons = dict.fromkeys(SIDEBAR_ITEMS)
        self._sidebar_hover = None
        self._sidebar_pressed = None
        self._sidebar_hit_regions = []
        self._sidebar_header_font = tkfont.Font(family="Segoe UI", size=14, weight="bold")
        self._sidebar_item_font = tkfont.Font(family="Segoe UI", size=12)
        self._sidebar_active_font = tkfont.Font(family="Segoe UI", size=12, weight="bold")
        self._sidebar_canvas.bind("<Configure>", lambda _e: self._draw_sidebar())
        self._sidebar_canvas.bind("<Motion>", self._sidebar_motion)
        self._sidebar_canvas.bind("<Leave>", lambda _e: self._sidebar_motion(None))
        self._sidebar_canvas.bind("<ButtonPress-1>", self._sidebar_press)
        self._sidebar_canvas.bind("<ButtonRelease-1>", self._sidebar_release)
        for sequence in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            self._sidebar_canvas.bind(sequence, self._on_sidebar_wheel)
            self._sidebar_scrollbar.bind(sequence, self._on_sidebar_wheel)
        self._draw_sidebar()

        self.container = ttk.Frame(body)
        self.container.pack(side="left", fill="both", expand=True)

    def _draw_sidebar(self):
        # All navigation lives on ONE canvas. Moving native child windows in a
        # canvas leaves clipped strips on Windows when an earlier group shrinks.
        canvas = self._sidebar_canvas
        canvas.delete("all")
        self._sidebar_hit_regions = []
        width = canvas.winfo_width()
        header_height = self._sidebar_header_font.metrics("linespace") + 16
        row_height = self._sidebar_item_font.metrics("linespace") + 20
        y = 8
        for category, state in self.sidebar_categories.items():
            key = ("category", category)
            hovered = self._sidebar_hover == key
            canvas.create_rectangle(10, y, width - 10, y + header_height,
                                    fill=UI_SOFT if hovered else UI_BG, outline="")
            color = UI_ACCENT if hovered else UI_TEXT_MUTED
            canvas.create_text(26, y + header_height / 2, anchor="w",
                               text="▾" if state["expanded"] else "▸",
                               font=("Segoe UI", 10), fill=color)
            canvas.create_text(44, y + header_height / 2, anchor="w",
                               text=_truncate_to_width(category.upper(), self._sidebar_header_font,
                                                       max(1, width - 56)), font=self._sidebar_header_font,
                               fill=color, tags=("category-label", category))
            self._sidebar_hit_regions.append((10, y, width - 10, y + header_height, key))
            y += header_height
            full_height = row_height * len(state["items"])
            openness = state["openness"]
            height = round(full_height * min(1.0, openness / 0.55))
            reveal = max(0.0, min(1.0, (openness - 0.55) / 0.45))
            if reveal > 0:
                background = canvas.winfo_rgb(UI_BG)

                def faded(color):
                    rgb = canvas.winfo_rgb(color)
                    return "#" + "".join(
                        f"{round((bg + (ch - bg) * reveal) / 257):02x}"
                        for bg, ch in zip(background, rgb))

                offset = round(10 * (1 - reveal))
                for index, item in enumerate(state["items"]):
                    top = y + index * row_height + 2
                    active = item == getattr(self, "_current_frame_name", None)
                    hovered = self._sidebar_hover == ("tool", item)
                    bg = UI_ACCENT_SOFT if active else UI_SOFT if hovered else UI_BG
                    fg = UI_ACCENT if active or hovered else UI_TEXT
                    canvas.create_rectangle(10 + offset, top, width - 10 + offset,
                                            top + row_height - 4,
                                            fill=faded(bg), outline="")
                    item_font = self._sidebar_active_font if active else self._sidebar_item_font
                    label = _truncate_to_width(item, item_font, max(1, width - 46 - offset))
                    canvas.create_text(34 + offset, top + (row_height - 4) / 2,
                                       anchor="w", text=label, fill=faded(fg), font=item_font,
                                       tags=("tool-label", category, item))
                    if state["animation_job"] is None and state["expanded"]:
                        self._sidebar_hit_regions.append(
                            (10, top, width - 10, top + row_height - 4, ("tool", item)))
            y += height + 8
        canvas.configure(scrollregion=(0, 0, width, y))
        self._update_sidebar_scroll()

    def _sidebar_target(self, event):
        if event is None:
            return None
        x = self._sidebar_canvas.canvasx(event.x)
        y = self._sidebar_canvas.canvasy(event.y)
        for left, top, right, bottom, key in self._sidebar_hit_regions:
            if left <= x <= right and top <= y <= bottom:
                return key
        return None

    def _sidebar_motion(self, event):
        self._sidebar_scrollbar.set_edge_hover(
            event is not None and event.x >= self._sidebar_canvas.winfo_width() - 18)
        target = self._sidebar_target(event)
        if target != self._sidebar_hover:
            self._sidebar_hover = target
            self._sidebar_canvas.configure(cursor="hand2" if target else "")
            self._draw_sidebar()

    def _sidebar_press(self, event):
        self._sidebar_pressed = self._sidebar_target(event)

    def _sidebar_release(self, event):
        target = self._sidebar_target(event)
        pressed = self._sidebar_pressed
        self._sidebar_pressed = None
        if target is None or target != pressed:
            return
        kind, name = target
        if kind == "category":
            self._toggle_sidebar_category(name)
        else:
            self.show_frame(name)

    def _toggle_sidebar_category(self, category, expanded=None):
        state = self.sidebar_categories[category]
        expanded = not state["expanded"] if expanded is None else expanded
        if expanded == state["expanded"]:
            return
        state["expanded"] = expanded
        if state["animation_job"] is not None:
            self._sidebar_canvas.after_cancel(state["animation_job"])
        start = state["openness"]
        target = 1.0 if expanded else 0.0
        started = time.monotonic()
        duration = max(0.08, 0.28 * abs(target - start))

        def step():
            progress = min(1.0, (time.monotonic() - started) / duration)
            eased = progress * progress * (3 - 2 * progress)
            state["openness"] = start + (target - start) * eased
            state["animation_job"] = (self._sidebar_canvas.after(16, step)
                                      if progress < 1 else None)
            self._draw_sidebar()

        step()

    def _update_sidebar_scroll(self):
        canvas = self._sidebar_canvas
        region = canvas.cget("scrollregion")
        bounds = tuple(map(float, canvas.tk.splitlist(region))) if region else ()
        if not bounds or bounds[3] <= canvas.winfo_height():
            canvas.yview_moveto(0)

    def _on_sidebar_wheel(self, event):
        self._update_sidebar_scroll()
        if self._sidebar_scrollbar.can_scroll:
            direction = -1 if (getattr(event, "num", None) == 4
                               or getattr(event, "delta", 0) > 0) else 1
            self._sidebar_canvas.yview_scroll(direction * 3, "units")
            self._sidebar_scrollbar.reveal()
        return "break"

    def _build_frames(self):
        from ui.section_divider import SectionDividerFrame
        from ui.section_intensity import SectionIntensityFrame
        from ui.front_page import FrontPage
        from ui.metadata import MetadataManagerFrame
        from ui.copy_tools import KiaiEditorFrame
        from ui.volume import VolumeEditorFrame
        from ui.map_cleaner import MapCleanerFrame
        from ui.audio import OffsetShifterFrame
        from ui.timing import TimingEditorFrame
        from ui.background import BgOffsetShifterFrame
        from ui.video import VideoOffsetShifterFrame
        from ui.pattern_gallery import PatternGalleryFrame
        from ui.filename import FileNameCheckerFrame
        tool_classes = [
            ("front", FrontPage),
            ("Metadata Manager", MetadataManagerFrame),
            ("Kiai Editor", KiaiEditorFrame),
            ("Volume Editor", VolumeEditorFrame),
            ("Map Cleaner", MapCleanerFrame),
            ("Audio Settings", OffsetShifterFrame),
            ("Offset/Timing Editor", TimingEditorFrame),
            ("Background Settings", BgOffsetShifterFrame),
            ("Video Settings", VideoOffsetShifterFrame),
            ("Pattern Gallery", PatternGalleryFrame),
            ("Filename Checker", FileNameCheckerFrame),
            ("Section Division", SectionDividerFrame),
            ("Difficulty Strain Analysis", SectionIntensityFrame),
        ]

        for name, cls in tool_classes:
            tool = cls(self.container, self)
            self.frames[name] = tool

            # Only the selected tool participates in window layout. Keeping
            # all tools placed makes every resize reflow every hidden screen.

    def show_frame(self, name):
        frame = self.frames.get(name)
        if frame is None:
            return
        prev_name = getattr(self, "_current_frame_name", None)
        if prev_name and prev_name != name:
            prev_frame = self.frames.get(prev_name)
            if prev_frame is not None:
                if hasattr(prev_frame, "on_hidden"):
                    prev_frame.on_hidden()
                prev_frame.place_forget()
        self._current_frame_name = name
        frame.place(x=0, y=0, relwidth=1, relheight=1)
        frame.lift()
        for category, items in SIDEBAR_CATEGORIES:
            if name in items:
                self._toggle_sidebar_category(category, expanded=True)
                break
        if self.sidebar_buttons:
            self._draw_sidebar()
        if hasattr(frame, "on_shown"):
            frame.on_shown()
