"""Jobs components for the application shell."""

import sys
import threading
import tkinter as tk
from tkinter import font as tkfont
import tools_logic as logic


class JobsMixin:
    def set_busy(self, busy: bool, message: str = "Processing... Please wait...", on_cancel=None):
        """Shows/hides the fading busy banner while a long-running
        background job (currently: ffmpeg encodes for Add Silence / the
        taiko video resizer, or downloading an update) is in flight. Purely
        informational — it no longer grabs input or forces focus (an
        earlier version did both, plus `-topmost`, which together meant
        the banner would grab keyboard/mouse input app-wide *and* still
        float above whatever other window the user had since switched to;
        neither was intended, so both were removed), so the rest of the
        app stays fully usable while it's showing. Depth-counted so
        nested/overlapping calls can't hide the banner out from under a
        still-running job. Must be called from the main thread — worker
        threads should route through self.after(0, ...). `on_cancel`, if
        given, adds a Cancel button to the banner (only meaningful for the
        call that actually creates it, i.e. when this is the first nested
        call) — most jobs using this banner aren't actually cancellable,
        so it's opt-in per call rather than always shown."""
        if busy:
            self._busy_depth += 1
            if self._busy_depth == 1:
                self._show_busy_overlay(message, on_cancel)
        else:
            self._busy_depth = max(0, self._busy_depth - 1)
            if self._busy_depth == 0:
                self._hide_busy_overlay()

    def run_cancellable_job(self, busy_msg: str, work_fn, on_success=None, on_error=None,
                             on_cancel=None, cancelled_toast: str = "Cancelled!",
                             on_progress=None, on_discard=None):
        """Runs `work_fn(cancel_event)` on a worker thread under the shared
        busy overlay with a Cancel button — the common shape behind every
        "install ffmpeg/mpv" and long-running ffmpeg-encode flow in this
        app (first-time setup, Settings, Add Silence, Audio Re-encode,
        the Taiko Video Resizer, the video preview's mpv install).

        Clicking Cancel gives the user their UI back immediately.
        `work_fn` gets `cancel_event`; cancellable encoders stop their
        subprocess and discard temporary output. The worker
        thread's own eventual result is silently ignored if the job was
        already cancelled — `on_success`/`on_error` never fire for a
        cancelled job, so this can't pop a second, contradictory dialog
        on top of the cancellation toast already shown. `on_discard`,
        if supplied, releases a cancelled worker's returned resources.

        `work_fn(cancel_event)` should return a value (passed to
        `on_success`) on success, or raise (str(exception) passed to
        `on_error`) on failure. Both callbacks run on the main thread.
        `on_cancel`, if given, runs (with no arguments) right after the
        built-in overlay-hide + toast, so a caller can reset its own UI
        state (e.g. re-enabling a button that was disabled/relabeled
        "Installing..." for the duration)."""
        cancel_event = threading.Event()
        state = {"cancelled": False, "finished": False, "progress": None, "message": busy_msg}

        def handle_cancel_click():
            if state["cancelled"]:
                return
            state["cancelled"] = True
            cancel_event.set()
            self.set_busy(False)
            from ui.notifications import show_toast
            show_toast(self, cancelled_toast, bg="#d32f2f", fg="#ffffff")
            if on_cancel is not None:
                on_cancel()

        self.set_busy(True, busy_msg, on_cancel=handle_cancel_click)
        progress_win = self._busy_win
        if self._busy_depth == 1 and progress_win is not None:
            progress_win._busy_progress_state = state

        def report_progress(fraction):
            if not state["cancelled"]:
                state["progress"] = fraction

        def report_status(message):
            if not state["cancelled"]:
                state["message"] = message
                state["progress"] = None

        def poll_progress():
            if state["cancelled"] or state["finished"]:
                return
            if on_progress is not None:
                on_progress(state["message"], state["progress"])
            self.after(200, poll_progress)

        if on_progress is not None:
            self.after(0, poll_progress)

        def worker():
            result = None
            err_msg = None
            try:
                with logic.progress_reporting(report_progress, cancel_event, report_status):
                    result = work_fn(cancel_event)
            except Exception as e:
                err_msg = str(e)

            def finish():
                state["finished"] = True
                if state["cancelled"]:
                    if on_discard is not None:
                        on_discard(result)
                    return
                if (err_msg is None and self._busy_depth == 1 and
                        self._busy_win is progress_win and progress_win is not None):
                    state["progress"] = 1.0
                    progress_win._busy_render_progress()
                self.set_busy(False)
                if err_msg is not None:
                    if on_error is not None:
                        on_error(err_msg)
                elif on_success is not None:
                    on_success(result)

            self.after(0, finish)

        threading.Thread(target=worker, daemon=True).start()

    def _show_busy_overlay(self, message: str, on_cancel=None):
        from ui.theme import FRONT_BG
        from ui.widgets import _draw_rounded_rect
        from ui.notifications import _notification_icon_image
        from PIL import ImageTk

        existing = self._busy_win
        if existing is not None and existing.winfo_exists():
            if not getattr(existing, "_busy_hiding", False):
                return
            existing.destroy()
        win = tk.Toplevel(self)
        win.withdraw()
        win.overrideredirect(True)
        win.attributes("-alpha", 0.0)
        transparent = "#ff00ff" if sys.platform == "win32" else FRONT_BG
        win.configure(bg=transparent)
        if sys.platform == "win32":
            win.attributes("-transparentcolor", transparent)
        bg, border, fg = "#fff8e6", "#ead496", "#44351a"
        self.update_idletasks()
        win._busy_font = font = tkfont.Font(win, family="Segoe UI", size=11)
        action_width = 82 if on_cancel is not None else 0
        width = min(max(280, font.measure(message) + 72 + action_width),
                    max(180, min(760, self.winfo_width() - 32)))
        canvas = tk.Canvas(win, width=width, height=46, bg=transparent,
                           highlightthickness=0, bd=0)
        canvas.pack()
        text = canvas.create_text(54, 23, text=message, anchor="w", fill=fg,
                                  font=font, width=width - 72 - action_width, justify="left")
        bbox = canvas.bbox(text)
        height = max(46, bbox[3] - bbox[1] + 24)
        canvas.configure(height=height)
        canvas.coords(text, 54, height / 2)
        card = _draw_rounded_rect(canvas, 1, 1, width - 1, height - 1, 12,
                                  fill=bg, outline=border, width=1)
        canvas.tag_lower(card)
        cy = height / 2
        spinner = canvas.create_image(30, cy)
        if on_cancel is not None:
            button = _draw_rounded_rect(canvas, width - 80, cy - 14, width - 12, cy + 14, 8,
                                        fill="#f5eaca", outline="", tags="cancel")
            canvas.create_text(width - 46, cy, text="Cancel", fill=fg,
                               font=("Segoe UI", 10), tags="cancel")
            def hover_cancel(hover):
                canvas.itemconfigure(button, fill="#eee0b4" if hover else "#f5eaca")
                canvas.configure(cursor="hand2" if hover else "")
            canvas.tag_bind("cancel", "<Enter>", lambda _e: hover_cancel(True))
            canvas.tag_bind("cancel", "<Leave>", lambda _e: hover_cancel(False))
            canvas.tag_bind("cancel", "<Button-1>", lambda _e: on_cancel())

        win._busy_slide = 8
        win._busy_hiding = False
        win._busy_fade_job = None
        win._busy_spin_job = None
        win._busy_progress_state = {"progress": None}
        win._busy_icon_key = None

        def spin(angle=90):
            status = win._busy_progress_state.get("message", message)
            canvas.itemconfigure(text, text=status)
            progress = win._busy_progress_state["progress"]
            if self._busy_depth > 1:
                progress = None
            key = (progress, angle if progress is None else None)
            if key != win._busy_icon_key:
                win._busy_icon_image = ImageTk.PhotoImage(
                    _notification_icon_image(bg, "#bd8b20", "progress", progress, angle), master=win)
                canvas.itemconfigure(spinner, image=win._busy_icon_image)
                win._busy_icon_key = key
        win._busy_render_progress = spin

        def tick(angle=90):
            spin(angle)
            win._busy_spin_job = win.after(40, lambda: tick((angle - 16) % 360))

        def cleanup(event):
            if event.widget is not win:
                return
            for job in (win._busy_fade_job, win._busy_spin_job):
                if job is not None:
                    win.after_cancel(job)
            if self._busy_win is win:
                for event_name, attr in (("<Configure>", "_busy_configure_binding"),
                                         ("<Button-1>", "_busy_click_binding"),
                                         ("<FocusIn>", "_busy_focusin_binding")):
                    binding = getattr(self, attr)
                    if binding is not None:
                        self.unbind(event_name, binding)
                        setattr(self, attr, None)
                self._busy_win = None

        win.bind("<Destroy>", cleanup)
        self._busy_win = win
        self._position_busy_overlay()
        self._busy_configure_binding = self.bind(
            "<Configure>", lambda e: self._position_busy_overlay(), add="+")
        # `transient` + `lift` keep it stacked above the main window without
        # `-topmost` (which used to float it above every other app on the
        # desktop) and without `grab_set`/`focus_force` (which used to block
        # input to the rest of the app and steal keyboard focus outright) —
        # see set_busy's own docstring for why all three were dropped. But
        # `lift()` only reorders the stacking *once*, at this instant — on
        # Windows, clicking anywhere in the main window brings *it* to the
        # front of its own (non-topmost) Z-band, which can genuinely put it
        # back above this still-unraised banner. Re-lifting on every click/
        # focus-in on the main window (not bind_all — only this window, not
        # every popup) keeps the banner on top through that without ever
        # needing `-topmost` (still scoped to just this app, so it can't
        # float above some other app the user has since switched to).
        win.transient(self)
        win.deiconify()
        win.lift()
        self._busy_click_binding = self.bind("<Button-1>", lambda e: win.lift(), add="+")
        self._busy_focusin_binding = self.bind("<FocusIn>", lambda e: win.lift(), add="+")
        tick()
        self._fade_busy_overlay(0, 15, reverse=False)

    def _position_busy_overlay(self):
        win = self._busy_win
        if win is None or not win.winfo_exists():
            return
        self.update_idletasks()
        px, py, pw = self.winfo_rootx(), self.winfo_rooty(), self.winfo_width()
        win.update_idletasks()
        ww, wh = win.winfo_reqwidth(), win.winfo_reqheight()
        x = px + max(0, (pw - ww) // 2)
        y = py + 40 + win._busy_slide
        win.geometry(f"{ww}x{wh}+{x}+{y}")

    def _fade_busy_overlay(self, step: int, steps: int, reverse: bool):
        win = self._busy_win
        if win is None or not win.winfo_exists():
            return
        if win._busy_fade_job is not None:
            win.after_cancel(win._busy_fade_job)
            win._busy_fade_job = None
        if step == 0:
            win._busy_fade_start = float(win.attributes("-alpha"))
        eased = 1 - (1 - step / steps) ** 3
        alpha = win._busy_fade_start * (1 - eased) if reverse else eased
        win.attributes("-alpha", alpha)
        if not reverse:
            win._busy_slide = int(8 * (1 - eased))
            self._position_busy_overlay()
        if step < steps:
            win._busy_fade_job = win.after(
                max(1, 250 // steps), lambda: self._fade_busy_overlay(step + 1, steps, reverse))
        elif reverse:
            win.destroy()

    def _hide_busy_overlay(self):
        win = self._busy_win
        if win is None or not win.winfo_exists():
            return
        if win._busy_hiding:
            return
        win._busy_hiding = True
        self._fade_busy_overlay(0, 15, reverse=True)
