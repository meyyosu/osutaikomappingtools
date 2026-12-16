"""One selected intensity curve over the section planner's shared timeline."""
from __future__ import annotations

from bisect import bisect_right
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
import os
from pathlib import Path
import threading
import tkinter as tk

import osu_parser
from logic.sections import section_plan_at_start, section_start_ms
from section_intensity import Timeline, density_timeline
from strain_service import StrainUnavailable, extract_strains, strain_timelines
from .base import BaseToolFrame
from .dialogs import _show_alert
from .inputs import _fmt_ms_timestamp
from .section_divider import (SECTION_FILE, SectionOverviewWindow, load_section_plan, section_plan_path,
                              section_source_filename)
from .theme import (FRONT_BG, FRONT_CARD_BG, FRONT_TEXT, FRONT_TEXT_MUTED,
                    LIGHT_ACCENT)
from .widgets import (InfoIcon, LightDropdown, RoundedCard, _make_accent_button,
                      _make_ghost_button, _style_light_body)


AVERAGE = "Average combined"
DENSITY = "Note density"
CURVE_COLOR = "#e33b96"


@dataclass(frozen=True)
class IntensityData:
    plan: dict
    graphs: dict[str, Timeline]
    message: str
    timing_points: list
    audio_path: str


class SectionIntensityWindow(SectionOverviewWindow):
    """The existing locked section/playback shell with one line overlay."""

    WINDOW_TITLE = "Difficulty Strain Analysis"
    DESCRIPTION = "Compare the mapped intensity with your intended section targets."
    HELP_TEXT = ("Wheel: move cursor · Shift-wheel: pan · Alt-wheel: zoom · Ctrl-wheel: snap\n"
                 "Tab / Shift-Tab: next / previous section · Space: play / pause · ← →: step")
    TIMELINE_HEIGHT = 290
    GRAPH_TOP = 78
    GRAPH_BOTTOM = 252
    TARGET_COLOR = "#858995"

    def __init__(self, owner, data):
        self.data = data
        self.SCOPE_LABEL = owner.diff.get()
        self.graph_var = tk.StringVar(owner, value=AVERAGE if AVERAGE in data.graphs else DENSITY)
        self.hover_var = tk.StringVar(owner, value="Gray: intended intensity    Pink: mapped intensity")
        self._starts = {}
        self._index_graphs()
        plan = data.plan
        super().__init__(owner, data.timing_points, data.audio_path, plan["duration_ms"],
                         plan["splits_ms"], plan.get("groups", []), start_ms=plan.get("start_ms"))
        self.set_button.configure(text="Close")
        for child in self.set_button.master.winfo_children():
            if isinstance(child, tk.Button) and child.cget("text") == "Cancel":
                child.pack_forget()
        self.timeline.bind("<Motion>", self._hover)
        self.timeline.bind("<Leave>", self._leave)
        self.graph_var.trace_add("write", self._graph_changed)
        self._leave()

    def _build_extra_controls(self, body):
        self.split_button.pack_forget()
        row = tk.Frame(body, bg=FRONT_CARD_BG)
        row.pack(fill="x", before=self.timeline, pady=(0, 12))
        tk.Label(row, text="Graph", bg=FRONT_CARD_BG, fg=FRONT_TEXT,
                 font=("Segoe UI", 10, "bold")).pack(side="left", padx=(0, 8))
        self.graph_picker = LightDropdown(row, self.graph_var, values=list(self.data.graphs),
                                          width=24, page_bg=FRONT_CARD_BG)
        self.graph_picker.pack(side="left")
        info = InfoIcon(row, "Gray lines are your saved targets; pink is the selected metric, relative "
                        "to this map (map-wide P95 = 100). Average combined averages the ruleset-weighted "
                        "primary skill strains. Individual skills have their own reference. "
                        "Note density counts playable notes over one local measure. This is not star rating.")
        info.configure(bg=FRONT_CARD_BG)
        info.pack(side="left", padx=6)
        _make_ghost_button(row, "Fit song", self.fit_song).pack(side="right")
        self.hover_label = tk.Label(body, textvariable=self.hover_var, bg=FRONT_CARD_BG,
                                    fg=FRONT_TEXT_MUTED, font=("Segoe UI", 10), anchor="w")
        self.hover_label.pack(fill="x", pady=(10, 0))

    def _index_graphs(self):
        self._starts = {name: [s.start for s in line.samples] for name, line in self.data.graphs.items()}

    def update_data(self, data):
        """Refresh the overlay in place, keeping the playback cursor and view."""
        audio_changed = data.audio_path != self.audio_path
        if audio_changed or data.plan["duration_ms"] != self.duration_ms:
            self._stop_player()
            self._rate_cache.clear()
        self.data = data
        self.audio_path = data.audio_path
        self.timing_points = data.timing_points
        self.duration_ms = data.plan["duration_ms"]
        self.start_ms = (data.plan["start_ms"] if "start_ms" in data.plan
                         else section_start_ms(self.timing_points, self.duration_ms))
        self.splits = list(data.plan["splits_ms"])
        self.groups = [list(g) for g in data.plan.get("groups", [])]
        self.cursor_ms = max(0, min(self.duration_ms, self.cursor_ms))
        self.graph_picker.set_values(list(data.graphs))
        self._index_graphs()
        if self.graph_var.get() not in data.graphs:
            self.graph_var.set(DENSITY)
        self._leave()
        self.redraw()

    def fit_song(self):
        self._fit_overview = True
        self.redraw()

    def _graph_changed(self, *_args):
        self._leave()
        self.redraw()

    def _graph_y(self, value):
        return self.GRAPH_BOTTOM - value / 100 * (self.GRAPH_BOTTOM-self.GRAPH_TOP)

    def redraw(self):
        super().redraw()
        canvas = self.timeline
        width = canvas.winfo_width()
        end = min(self.duration_ms, self.view_start+self._visible_ms())
        # Beat marks stay below the graph; section labels/marks remain above it.
        canvas.delete("grid")
        for value in (0, 25, 50, 75, 100):
            y = self._graph_y(value)
            canvas.create_line(1, y, width-1, y, fill="#dfe1ec", tags="intensity-grid")
            canvas.create_text(width-6, y-3, text=f"{value}%", anchor="se",
                               fill=FRONT_TEXT_MUTED, font=("Segoe UI", 8), tags="intensity-axis")
        for i in range(5):
            time = self.view_start+(end-self.view_start)*i/4
            x = max(4, min(width-4, self._x(time)))
            anchor = "sw" if i == 0 else "se" if i == 4 else "s"
            canvas.create_text(x, self.TIMELINE_HEIGHT-4, text=_fmt_ms_timestamp(time),
                               anchor=anchor, fill=FRONT_TEXT_MUTED, font=("Segoe UI", 8), tags="song-time")
        bounds = self._section_bounds()
        targets = self.data.plan.get("density_targets")
        if targets is not None:
            previous = None
            for i, (a, b) in enumerate(zip(bounds, bounds[1:])):
                if b <= self.view_start or a >= end:
                    continue
                left, right = max(1, self._x(a)), min(width-1, self._x(b))
                y = self._graph_y(targets[i])
                canvas.create_line(left, y, right, y, fill=self.TARGET_COLOR, width=2,
                                   tags=("density-target", f"density-{i+1}"))
                if previous is not None:
                    canvas.create_line(left, previous, left, y, fill=self.TARGET_COLOR,
                                       width=1, dash=(3, 3), tags="density-target")
                previous = y
        line = self.data.graphs.get(self.graph_var.get())
        if line is not None:
            # One continuous polyline. Pixel extrema keep brief peaks visible
            # in the fitted overview, without the old repeated vertical combs.
            buckets = {}
            start_index = max(0, bisect_right(self._starts[self.graph_var.get()], self.view_start)-1)
            for s in line.samples[start_index:]:
                if s.start >= end:
                    break
                if s.end <= self.view_start:
                    continue
                time = max(self.view_start, s.start)
                point = (self._x(time), self._graph_y(s.normalized))
                buckets.setdefault(int(point[0]), []).append(point)
            points = []
            for group in buckets.values():
                # Preserve first/last and extrema in chronological order.
                keep = {0, len(group)-1, min(range(len(group)), key=lambda i: group[i][1]),
                        max(range(len(group)), key=lambda i: group[i][1])}
                for index in sorted(keep):
                    points.extend(group[index])
            if points:
                points.extend((min(width-1, self._x(end)), points[-1]))
            if len(points) >= 4:
                canvas.create_line(*points, fill=CURVE_COLOR, width=2,
                                   joinstyle="round", tags="intensity-curve")
        canvas.tag_raise("cursor")

    def _hover(self, event):
        time = max(0, min(self.duration_ms, self.view_start+event.x/self.px_per_ms))
        section = self._section_index(time)
        parts = [_fmt_ms_timestamp(time)]
        targets = self.data.plan.get("density_targets")
        if section is not None:
            parts.append(f"Section {section+1}")
            if targets is not None:
                parts.append(f"Intended {targets[section]:g}")
        name = self.graph_var.get()
        line = self.data.graphs.get(name)
        if line:
            index = bisect_right(self._starts[name], time)-1
            if 0 <= index < len(line.samples):
                s = line.samples[index]
                unit = "NPS" if name == DENSITY else "strain"
                parts.append(f"Actual {s.normalized:.1f} · {s.raw:.3f} {unit}")
        self.hover_var.set("  ·  ".join(parts))

    def _leave(self, _event=None):
        missing = " · Set density targets in Section Division" if "density_targets" not in self.data.plan else ""
        self.hover_var.set("Gray: intended intensity    Pink: mapped intensity"+missing)

    def _press(self, event):
        self.timeline.focus_set()
        self._set_cursor(self._time_at(event.x, bool(event.state & self.ALT_MASK)))

    def _motion(self, event):
        self._press(event)

    def commit(self):
        self.close()


class SectionIntensityFrame(BaseToolFrame):
    """Small entry point, sharing the planner's timeline dialog workflow."""

    def __init__(self, master, app):
        super().__init__(master, app)
        _style_light_body(self)
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="section-intensity")
        self._future = None
        self._generation = 0
        self._poll_job = None
        self._completion_jobs = set()
        self._cancel = threading.Event()
        self._active = False
        self._signature = None
        self._base = None
        self._timeline_win = None
        self._diffs = {}
        self.diff = tk.StringVar(self)
        self.status = tk.StringVar(self, value="Choose a map with saved song sections.")

        tk.Label(self.body, text=SectionIntensityWindow.WINDOW_TITLE, bg=FRONT_BG, fg=FRONT_TEXT,
                 font=("Segoe UI", 20, "bold")).pack(anchor="w", padx=24, pady=(20, 8))
        tk.Label(self.body, text="View mapped intensity over your intended section targets.",
                 bg=FRONT_BG, fg=FRONT_TEXT_MUTED, font=("Segoe UI", 11)).pack(
                     anchor="w", padx=24, pady=(0, 20))
        card = RoundedCard(self.body)
        card.pack(fill="x", padx=24, pady=(0, 20))
        row = tk.Frame(card.body, bg=FRONT_CARD_BG)
        row.pack(fill="x", pady=(4, 10))
        tk.Label(row, text="Difficulty", bg=FRONT_CARD_BG, fg=FRONT_TEXT,
                 font=("Segoe UI", 11)).pack(side="left", padx=(0, 12))
        self.diff_picker = LightDropdown(row, self.diff, width=22, page_bg=FRONT_CARD_BG)
        self.diff_picker.pack(side="left")
        self.open_button = _make_accent_button(card.body, "Open timeline", self.open_timeline)
        self.open_button.pack(anchor="w", pady=(4, 10))
        tk.Label(card.body, textvariable=self.status, bg=FRONT_CARD_BG, fg=FRONT_TEXT_MUTED,
                 font=("Segoe UI", 10), wraplength=620, justify="left", anchor="w").pack(fill="x", pady=(0, 4))
        self.diff.trace_add("write", lambda *_a: self.refresh())
        self.bind("<Destroy>", self._destroy, add="+")

    def on_shown(self):
        self._active = True
        self.on_map_changed()
        self._poll()

    def on_hidden(self):
        self._active = False
        self._cancel.set()
        self._generation += 1
        if self._poll_job:
            self.after_cancel(self._poll_job)
            self._poll_job = None
        for job in self._completion_jobs:
            self.after_cancel(job)
        self._completion_jobs.clear()
        if self._timeline_win is not None and self._timeline_win.winfo_exists():
            self._timeline_win.close()

    def on_map_changed(self):
        folder, files = self.app.get_diff_files()
        self._diffs = osu_parser.get_diff_display_map(folder, files) if folder and files else {}
        labels = sorted(self._diffs, key=osu_parser.taiko_diff_sort_key)
        self.diff_picker.set_values(labels)
        current = getattr(self.app, "current_diff_filename", None)
        selected = next((label for label, file in self._diffs.items() if file == current), None)
        value = selected or (self.diff.get() if self.diff.get() in labels else labels[0] if labels else "")
        if self.diff.get() != value:
            self.diff.set(value)
        else:
            self.refresh()

    def _file_signature(self):
        folder, _ = self.app.get_diff_files()
        filename = self._diffs.get(self.diff.get())
        if not folder or not filename:
            return None
        source = section_source_filename(self._diffs)
        result = [folder, filename, source]
        paths = (Path(folder, filename), Path(folder, source), Path(section_plan_path(folder)),
                 Path(folder, SECTION_FILE))
        for path in dict.fromkeys(paths):
            try:
                stat = path.stat()
                result.extend((stat.st_mtime_ns, stat.st_size))
            except OSError:
                result.extend((None, None))
        return tuple(result)

    def _poll(self):
        if self._poll_job:
            self.after_cancel(self._poll_job)
        self._poll_job = None
        if not self._active:
            return
        if self._file_signature() != self._signature:
            self.refresh()
        self._poll_job = self.after(1200, self._poll)

    def refresh(self):
        self._generation += 1
        self._cancel.set()
        self._cancel = threading.Event()
        if not self._active:
            return
        signature = self._file_signature()
        if self._signature and signature and signature[:2] != self._signature[:2]:
            if self._timeline_win is not None and self._timeline_win.winfo_exists():
                self._timeline_win.close()
        self._signature = signature
        self._base = None
        self.open_button.configure(state="disabled")
        if signature is None:
            self.status.set("Choose a map with saved song sections.")
            if self._timeline_win is not None and self._timeline_win.winfo_exists():
                self._timeline_win.close()
            return
        folder, filename, source = signature[:3]
        generation, cancel = self._generation, self._cancel
        self.status.set("Reading saved beatmap…")
        def calculate():
            plan = load_section_plan(folder)
            if plan is None:
                raise ValueError("Set song sections in Section Division first.")
            bm = osu_parser.Beatmap(os.path.join(folder, filename))
            if bm.get_kv("General", "Mode") != "1":
                raise ValueError("Choose a native osu!taiko difficulty (Mode:1).")
            duration = plan["duration_ms"]
            reference = bm if source == filename else osu_parser.Beatmap(os.path.join(folder, source))
            plan = section_plan_at_start(plan, section_start_ms(reference.timing_points, duration))
            density = density_timeline(bm, duration)
            graphs, message = {}, ""
            try:
                data = extract_strains(bm.path, cancel=cancel)
                combined, skills = strain_timelines(data, duration, density.active)
                graphs[AVERAGE] = combined
                for name, line in skills.items():
                    graphs["Single-colour stamina" if name == "SingleColourStamina" else name] = line
            except StrainUnavailable as error:
                message = str(error)
            graphs[DENSITY] = density
            audio = bm.get_kv("General", "AudioFilename")
            return IntensityData(plan, graphs, message, bm.timing_points,
                                 os.path.join(folder, audio) if audio else "")
        self._submit(calculate, generation)

    def _submit(self, work, generation):
        if self._future is not None:
            self._future.cancel()
        future = self.pool.submit(work)
        self._future = future
        job = None
        def check():
            nonlocal job
            self._completion_jobs.discard(job)
            if generation != self._generation or not self._active:
                return
            if not future.done():
                job = self.after(60, check)
                self._completion_jobs.add(job)
                return
            try:
                data = future.result()
            except Exception as error:
                self.status.set(str(error))
                if self._timeline_win is not None and self._timeline_win.winfo_exists():
                    self._timeline_win.close()
                return
            if self._file_signature() != self._signature:
                self.refresh()
                return
            self._base = data
            self.open_button.configure(state="normal")
            self.status.set(data.message or "Ready · Save changes in osu! to refresh the graph.")
            if self._timeline_win is not None and self._timeline_win.winfo_exists():
                self._timeline_win.update_data(data)
        job = self.after(60, check)
        self._completion_jobs.add(job)

    def open_timeline(self):
        existing = self._timeline_win
        if existing is not None and existing.winfo_exists():
            existing.lift()
            existing.focus_force()
            return
        if not self.require_map():
            return
        if self._base is None:
            _show_alert(self, SectionIntensityWindow.WINDOW_TITLE, self.status.get())
            return
        win = SectionIntensityWindow(self, self._base)
        self._timeline_win = win
        win.deiconify()
        win.lift()
        win.focus_force()
        win.grab_set()

    def _destroy(self, event):
        if event.widget is self:
            self.on_hidden()
            self.pool.shutdown(wait=False, cancel_futures=True)
