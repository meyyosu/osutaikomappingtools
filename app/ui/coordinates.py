"""Coordinates UI components."""

import tkinter as tk
from .theme import (
    FRONT_BG,
    FRONT_BORDER,
    FRONT_CARD_BG,
    FRONT_TEXT,
    LIGHT_ACCENT,
)
from .widgets import (
    _make_accent_button,
    _position_over_window,
)


class CoordinateEditorWindow(tk.Toplevel):
    """A 17x13-line grid (16x12 cells, each worth 32 osu! coordinate units —
    the full 0-512 x 0-384 playfield space) with 2 or 4 draggable circles
    representing note types, used by Map Cleaner's "Change Coordinate"
    buttons. Circles snap to grid intersections continuously while being
    dragged. Apply saves the resulting coordinates and closes; the window
    is modal so it can't lose focus to the main window while open."""

    CELL_PX = 45
    GRID_COLS = 16   # -> 17 vertical lines
    GRID_ROWS = 12   # -> 13 horizontal lines
    UNIT_PER_CELL = 32
    MARGIN = 24

    def __init__(self, master, title: str, points_spec: list, initial_coords: dict, on_apply):
        """points_spec: list of {"key", "label", "color", "big"} dicts.
        initial_coords: dict key -> (x, y) in osu! units.
        on_apply(dict key -> (x, y)) is called when Apply is clicked."""
        super().__init__(master)
        self.title(title)
        self.configure(bg=FRONT_BG)
        self.resizable(False, False)
        self.on_apply = on_apply
        self.points_spec = points_spec
        self.coords = {p["key"]: tuple(initial_coords.get(p["key"], (256, 192))) for p in points_spec}
        self._point_items = {}
        self._dragging_key = None

        grid_w = self.GRID_COLS * self.CELL_PX
        grid_h = self.GRID_ROWS * self.CELL_PX

        top = tk.Frame(self, bg=FRONT_BG)
        top.pack(fill="x", padx=16, pady=(14, 4))
        tk.Label(top, text=title, bg=FRONT_BG, fg=FRONT_TEXT,
                 font=("Segoe UI", 13, "bold")).pack(side="left")
        _make_accent_button(top, "Apply", self._apply).pack(side="right")

        labels_row = tk.Frame(self, bg=FRONT_BG)
        labels_row.pack(fill="x", padx=16, pady=(6, 10))
        per_col = 2 if len(points_spec) > 2 else len(points_spec)
        num_cols = -(-len(points_spec) // per_col)  # ceil division
        col_frames = []
        for _c in range(num_cols):
            cf = tk.Frame(labels_row, bg=FRONT_BG)
            cf.pack(side="left", padx=(0, 30))
            col_frames.append(cf)

        # Label text is colored to match its point's own dot color, tying
        # the numeric readout directly to the corresponding circle on the
        # grid below instead of leaving every label the same neutral color.
        self.label_vars = {}
        for i, p in enumerate(points_spec):
            var = tk.StringVar()
            self.label_vars[p["key"]] = var
            tk.Label(col_frames[i // per_col], textvariable=var, bg=FRONT_BG, fg=p["color"],
                     font=("Segoe UI", 12, "bold")).pack(anchor="w")

        self.canvas = tk.Canvas(self, width=grid_w + 2 * self.MARGIN, height=grid_h + 2 * self.MARGIN,
                                 bg=FRONT_CARD_BG, highlightthickness=1, highlightbackground=FRONT_BORDER)
        self.canvas.pack(padx=16, pady=(0, 16))

        self._draw_grid()
        self._create_points()
        self._update_labels()

        self.canvas.bind("<Button-1>", self._on_canvas_press)
        self.canvas.bind("<B1-Motion>", self._on_canvas_drag)
        self.bind("<Escape>", lambda e: self.destroy())

        _position_over_window(self, master)
        self.transient(master)
        self.lift()
        self.focus_force()
        self.grab_set()

    def _unit_to_canvas(self, x, y):
        return (self.MARGIN + (x / self.UNIT_PER_CELL) * self.CELL_PX,
                self.MARGIN + (y / self.UNIT_PER_CELL) * self.CELL_PX)

    def _canvas_to_unit_snapped(self, cx, cy):
        gx = round((cx - self.MARGIN) / self.CELL_PX)
        gy = round((cy - self.MARGIN) / self.CELL_PX)
        gx = max(0, min(self.GRID_COLS, gx))
        gy = max(0, min(self.GRID_ROWS, gy))
        return gx * self.UNIT_PER_CELL, gy * self.UNIT_PER_CELL

    def _draw_grid(self):
        grid_w = self.GRID_COLS * self.CELL_PX
        grid_h = self.GRID_ROWS * self.CELL_PX
        for i in range(self.GRID_COLS + 1):
            x = self.MARGIN + i * self.CELL_PX
            self.canvas.create_line(x, self.MARGIN, x, self.MARGIN + grid_h, fill="#cccccc")
        for j in range(self.GRID_ROWS + 1):
            y = self.MARGIN + j * self.CELL_PX
            self.canvas.create_line(self.MARGIN, y, self.MARGIN + grid_w, y, fill="#cccccc")
        # Bold center crosshair, matching the reference wireframes.
        cx, _ = self._unit_to_canvas(256, 0)
        _, cy = self._unit_to_canvas(0, 192)
        self.canvas.create_line(cx, self.MARGIN, cx, self.MARGIN + grid_h, fill=LIGHT_ACCENT, width=2)
        self.canvas.create_line(self.MARGIN, cy, self.MARGIN + grid_w, cy, fill=LIGHT_ACCENT, width=2)

    def _create_points(self):
        # Drawn in a fixed stacking order (small over big, red over blue)
        # rather than points_spec's own order — that order only matters
        # for label layout, not for which circle ends up on top when they
        # overlap. Canvas items drawn later appear on top, so this sorts
        # ascending by "should end up underneath" -> "should end up on top".
        def z_key(p):
            size_rank = 0 if p["big"] else 1       # small (1) drawn after big (0) -> on top
            color_rank = 1 if p["color"] == "red" else 0  # red (1) drawn after blue (0) -> on top
            return (size_rank, color_rank)

        for p in sorted(self.points_spec, key=z_key):
            x, y = self.coords[p["key"]]
            cx, cy = self._unit_to_canvas(x, y)
            # Diameter = 2 grid squares for the big circle, 1 grid square
            # for the small one — radius is half of that.
            r = self.CELL_PX if p["big"] else self.CELL_PX / 2
            item = self.canvas.create_oval(cx - r, cy - r, cx + r, cy + r,
                                            fill=p["color"], outline="black", width=1)
            self._point_items[p["key"]] = (item, r)

    def _update_labels(self):
        for p in self.points_spec:
            x, y = self.coords[p["key"]]
            self.label_vars[p["key"]].set(f"{p['label']}: {int(x)},{int(y)}")

    def _on_canvas_press(self, event):
        closest_key, closest_dist = None, None
        for p in self.points_spec:
            item, r = self._point_items[p["key"]]
            box = self.canvas.coords(item)
            ccx, ccy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
            dist = ((event.x - ccx) ** 2 + (event.y - ccy) ** 2) ** 0.5
            if dist <= r * 1.5 and (closest_dist is None or dist < closest_dist):
                closest_dist, closest_key = dist, p["key"]
        self._dragging_key = closest_key
        if closest_key:
            self._move_point(closest_key, event.x, event.y)

    def _on_canvas_drag(self, event):
        if self._dragging_key:
            self._move_point(self._dragging_key, event.x, event.y)

    def _move_point(self, key, event_x, event_y):
        ux, uy = self._canvas_to_unit_snapped(event_x, event_y)
        self.coords[key] = (ux, uy)
        cx, cy = self._unit_to_canvas(ux, uy)
        item, r = self._point_items[key]
        self.canvas.coords(item, cx - r, cy - r, cx + r, cy + r)
        self._update_labels()

    def _apply(self):
        self.on_apply(dict(self.coords))
        self.destroy()
