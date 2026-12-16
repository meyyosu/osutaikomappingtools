"""Video UI components."""

import os
import threading
import tkinter as tk
from tkinter import ttk, filedialog
import osu_parser
import tools_logic as logic
from .base import (
    BaseToolFrame,
    DiffCheckList,
)
from .dialogs import (
    _ask_ffmpeg_required_choice,
    _ask_mpv_required_choice,
    _confirm_partial_diff_apply,
    _show_alert,
)
from .inputs import (
    _scale_value_at_x,
)
from .theme import (
    FRONT_BG,
    FRONT_BORDER,
    FRONT_TEXT,
    FRONT_TEXT_MUTED,
    LIGHT_ACCENT,
    LIGHT_ACCENT_SOFT,
)
from .widgets import (
    InfoIcon,
    LightCheckbox,
    LightDropdown,
    RoundedCard,
    _TransportButton,
    _make_accent_button,
    _make_ghost_button,
    _make_light_entry,
    _position_over_window,
    _style_light_body,
)


class VideoPreviewWindow(tk.Toplevel):
    """480x270 live preview: plays the song's audio and the chosen video at
    the same time via mpv, with a seeker and quick offset buttons
    (-1000/-500/-200/-100/-50/-20/-10/-5/-1/+1/+5/+10/+20/+50/+100/+200/
    +500/+1000 ms). Each button nudges a running offset total and restarts
    playback with that offset applied; Apply writes the total back into
    the Offset field."""

    QUICK_OFFSETS = [-1000, -500, -200, -100, -50, -20, -10, -5, -1,
                      1, 5, 10, 20, 50, 100, 200, 500, 1000]

    def __init__(self, parent_frame, folder, video_file, audio_file, initial_offset, on_apply):
        super().__init__(parent_frame)
        from mpv_video import MpvPlayer, PreviewPlayback

        self.title("Video Sync Offset Preview")
        self.configure(bg=FRONT_BG)
        _position_over_window(self, parent_frame, width=1440, height=840)
        self.resizable(False, False)
        self.folder = folder
        self.video_file = video_file
        self.audio_file = audio_file
        self.offset = initial_offset
        self.on_apply = on_apply
        self._poll_job = None
        self._seeking = False

        ttk.Style().configure("Light.Horizontal.TScale", background=FRONT_BG,
                               troughcolor=FRONT_BORDER)

        top = tk.Frame(self, bg=FRONT_BG)
        top.pack(side="top", fill="x")
        self.offset_label = tk.Label(top, text=f"Current Video Offset: {self.offset}",
                                      bg=FRONT_BG, fg=FRONT_TEXT, font=("Segoe UI", 12, "bold"))
        self.offset_label.pack(side="left", padx=14, pady=10)

        _make_accent_button(top, "Apply", self._apply).pack(side="right", padx=14, pady=8)
        top_info = InfoIcon(top, "- Use the offset controls to adjust the video's timing "
                      "until it is properly synchronized with the audio. Do "
                      "note that every time the offset is adjusted, the "
                      "video will restart.\n"
                      "- If the video appears ahead of the music, increase "
                      "the offset by applying a positive value.\n"
                      "- Use ← and → buttons to seek backward or forward "
                      "through the video, and press the Space key to play "
                      "or pause playback.", align="right")
        top_info.configure(bg=FRONT_BG)
        top_info.pack(side="right", padx=(0, 4), pady=8)

        tk.Frame(self, bg=FRONT_BORDER, height=1).pack(fill="x")

        # Bottom-anchored controls packed first (each subsequent side="bottom"
        # widget stacks above the previous), so the volume row ends up right
        # at the bottom edge, the quick-offset buttons just above it, and the
        # seek bar above that — then the video surface fills whatever space
        # remains, using the freed-up room instead of leaving dead space
        # below a small fixed-size video area.
        vol_row = tk.Frame(self, bg=FRONT_BG)
        vol_row.pack(side="bottom", fill="x", padx=14, pady=(4, 10))
        tk.Label(vol_row, text="Vol", bg=FRONT_BG, fg=FRONT_TEXT_MUTED,
                 font=("Segoe UI", 10)).pack(side="right", padx=(6, 0))
        self.volume_var = tk.IntVar(value=50)
        self.volume_scale = ttk.Scale(vol_row, from_=0, to=100, orient="horizontal", length=110,
                                       style="Light.Horizontal.TScale", command=self._on_volume_change)
        self.volume_scale.set(50)
        self.volume_scale.pack(side="right")
        # Same fix as the seek bar: clicking anywhere on the trough should
        # jump the volume exactly there, not just step it by a tiny amount.
        self.volume_scale.bind("<Button-1>", self._on_volume_click)
        self.volume_scale.bind("<B1-Motion>", self._on_volume_click)

        def _offset_button(parent, delta):
            text = f"+{delta}" if delta > 0 else str(delta)
            return tk.Button(parent, text=text, width=5, font=("Segoe UI", 9, "bold"),
                              bg=LIGHT_ACCENT_SOFT, activebackground=LIGHT_ACCENT_SOFT,
                              fg=LIGHT_ACCENT, activeforeground=LIGHT_ACCENT,
                              relief="flat", bd=0, cursor="hand2", padx=2, pady=6,
                              command=lambda: self._nudge(delta))

        btn_row = tk.Frame(self, bg=FRONT_BG)
        btn_row.pack(side="bottom", pady=8)
        prev_delta = None
        for delta in self.QUICK_OFFSETS:
            if prev_delta is not None and prev_delta < 0 < delta:
                tk.Frame(btn_row, bg=FRONT_BORDER, width=1).pack(side="left", fill="y", padx=8, pady=2)
            _offset_button(btn_row, delta).pack(side="left", padx=1)
            prev_delta = delta

        seek_row = tk.Frame(self, bg=FRONT_BG)
        seek_row.pack(side="bottom", fill="x", padx=14, pady=(8, 0))
        self.time_label = tk.Label(seek_row, text="00:00", width=6, bg=FRONT_BG,
                                    fg=FRONT_TEXT, font=("Segoe UI", 10))
        self.time_label.pack(side="left")

        _TransportButton(seek_row, "back", lambda: self._seek_relative(-5000)).pack(
            side="left", padx=(6, 0))
        self.play_pause_button = _TransportButton(seek_row, "pause", self._toggle_play_pause)
        self.play_pause_button.pack(side="left", padx=2)
        _TransportButton(seek_row, "forward", lambda: self._seek_relative(5000)).pack(
            side="left", padx=(0, 6))

        self.seek_scale = ttk.Scale(seek_row, from_=0, to=1000, orient="horizontal",
                                     style="Light.Horizontal.TScale")
        self.seek_scale.pack(side="left", fill="x", expand=True, padx=8)
        # Bound directly to real mouse press/drag/release, not `command=` —
        # that fires on ANY value change including our own programmatic
        # position updates during playback, which made it impossible to
        # tell a real user drag apart from us just refreshing the display.
        self.seek_scale.bind("<Button-1>", self._on_seek_press)
        self.seek_scale.bind("<B1-Motion>", self._on_seek_press)
        self.seek_scale.bind("<ButtonRelease-1>", self._on_seek_release)

        self._paused = False
        self.bind("<space>", lambda e: self._toggle_play_pause())
        self.bind("<Left>", lambda e: self._seek_relative(-5000))
        self.bind("<Right>", lambda e: self._seek_relative(5000))
        self.bind("<Escape>", lambda e: self._on_close())

        self.video_container = tk.Frame(self, width=960, height=540, bg="black")
        self.video_container.pack(side="top", fill="both", expand=True)
        self.video_container.pack_propagate(False)
        self.video_surface = tk.Frame(self.video_container, bg="black")
        self.video_surface.place(x=0, y=0, relwidth=1, relheight=1)
        self.update_idletasks()
        video = audio = None
        try:
            audio_path = os.path.join(folder, audio_file) if audio_file else None
            if audio_path and not os.path.isfile(audio_path):
                audio_path = None
            video = MpvPlayer(os.path.join(folder, video_file), self.video_surface.winfo_id(), muted=bool(audio_path))
            if audio_path:
                audio = MpvPlayer(audio_path)
            self.playback = PreviewPlayback(video, audio, initial_offset)
            self._apply_volume()
        except Exception:
            if video:
                video.close()
            if audio:
                audio.close()
            self.destroy()
            raise
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self._poll_job = self.after(25, self._poll_position)
        self.transient(parent_frame)
        self.lift()
        self.focus_force()
        self.grab_set()

    def _apply_volume(self):
        self.playback.set_volume(int(self.volume_scale.get()))

    def _on_volume_change(self, _value):
        if hasattr(self, "playback"):
            self._apply_volume()

    def _on_volume_click(self, event):
        self.volume_scale.set(_scale_value_at_x(self.volume_scale, event.x))
        return "break"

    def _nudge(self, delta):
        self.offset += delta
        self.offset_label.configure(text=f"Current Video Offset: {self.offset}")
        self.playback.restart(self.offset)
        self.play_pause_button.set_kind("pause")

    def _poll_position(self):
        self._poll_job = None
        try:
            self.playback.tick()
            if self.playback.video_visible:
                self.video_surface.place(x=0, y=0, relwidth=1, relheight=1)
            else:
                self.video_surface.place_forget()
            if self.playback.duration and not self._seeking:
                self.seek_scale.configure(to=self.playback.duration)
                self.seek_scale.set(self.playback.position)
            secs = max(0, int(self.playback.position)) // 1000
            self.time_label.configure(text=f"{secs // 60:02d}:{secs % 60:02d}")
            self.play_pause_button.set_kind("play" if self.playback.paused else "pause")
        except Exception as exc:
            self._on_close()
            _show_alert(self.master, "Video preview error", str(exc))
            return
        self._poll_job = self.after(25, self._poll_position)

    def _on_seek_press(self, event):
        # ttk.Scale's own trough-click behavior only steps by a tiny
        # increment, not a jump to the clicked position — so the value is
        # computed and set explicitly here instead, making a single click
        # skip straight to that exact point, not just where a drag ends.
        # "break" stops the class's own default handler from also nudging
        # it by that tiny increment afterward.
        self._seeking = True
        value = _scale_value_at_x(self.seek_scale, event.x)
        self.seek_scale.set(value)
        self._seek_to(int(value))
        return "break"

    def _on_seek_release(self, _event):
        target_ms = int(self.seek_scale.get())
        self._seek_to(target_ms)
        self._seeking = False

    def _seek_relative(self, delta_ms: int):
        self._seek_to(self.playback.position + delta_ms)

    def _toggle_play_pause(self):
        self.playback.toggle_pause()
        self.play_pause_button.set_kind("play" if self.playback.paused else "pause")

    def _seek_to(self, audio_time_ms: int):
        self.playback.seek(audio_time_ms)

    def _apply(self):
        self.on_apply(self.offset)
        self._on_close()

    def _on_close(self):
        if self._poll_job:
            self.after_cancel(self._poll_job)
            self._poll_job = None
        try:
            self.playback.close()
        finally:
            self.destroy()



# =============================================================================
class VideoOffsetShifterFrame(BaseToolFrame):
    def __init__(self, master, app):
        super().__init__(master, app)
        _style_light_body(self)

        header_row = tk.Frame(self.body, bg=FRONT_BG)
        header_row.pack(fill="x", padx=24, pady=(20, 4))
        tk.Label(header_row, text="Video Settings", bg=FRONT_BG, fg=FRONT_TEXT,
                 font=("Segoe UI", 20, "bold")).pack(side="left")
        header_info = InfoIcon(header_row,
                                "Preview video offset to sync to the music without "
                                "having to manually repeatedly type and guess the "
                                "desired number.")
        header_info.configure(bg=FRONT_BG)
        header_info.pack(side="left", padx=(6, 0))

        video_row = tk.Frame(self.body, bg=FRONT_BG)
        video_row.pack(fill="x", padx=24, pady=(4, 16))
        tk.Label(video_row, text="Video file:", bg=FRONT_BG, fg=FRONT_TEXT,
                 font=("Segoe UI", 11)).pack(side="left")
        self.video_var = tk.StringVar()
        self.video_combo = LightDropdown(video_row, self.video_var, width=30, page_bg=FRONT_BG)
        self.video_combo.pack(side="left", padx=(10, 0))
        _make_ghost_button(video_row, "Browse...", self.browse_video).pack(side="left", padx=(10, 0))

        self.card = RoundedCard(self.body, flat=True)
        self.card.pack(fill="x", padx=24, pady=(0, 16))
        body = self.card.body

        def info(parent, text, **kw):
            icon = InfoIcon(parent, text, **kw)
            icon.configure(bg=FRONT_BG)
            return icon

        # "Current Offset:"/"New Offset:" are independently packed rows,
        # not a shared grid — same label width on both (fixed to the
        # longer text's own character count, left-anchored) so the two
        # entry boxes' left edges still line up despite that, same fix as
        # MetadataManagerFrame's Preview Point misalignment (see CLAUDE.md).
        LABEL_W = len("Current Offset:")

        row2 = tk.Frame(body, bg=FRONT_BG)
        row2.pack(fill="x", pady=(0, 10))
        tk.Label(row2, text="Current Offset:", bg=FRONT_BG, fg=FRONT_TEXT,
                 font=("Segoe UI", 11), width=LABEL_W, anchor="w").pack(side="left")
        self.current_entry = _make_light_entry(row2, width=10, state="readonly", bg=FRONT_BG)
        self.current_entry.pack(side="left", padx=(10, 0), ipady=4, ipadx=6)

        row3 = tk.Frame(body, bg=FRONT_BG)
        row3.pack(fill="x", pady=(0, 12))
        tk.Label(row3, text="New Offset:", bg=FRONT_BG, fg=FRONT_TEXT,
                 font=("Segoe UI", 11), width=LABEL_W, anchor="w").pack(side="left")
        self.offset_var = tk.StringVar(value="0")
        _make_light_entry(row3, textvariable=self.offset_var, width=10, bg=FRONT_BG).pack(
            side="left", padx=(10, 10), ipady=4, ipadx=6)
        _make_ghost_button(row3, "Preview", self.open_preview).pack(side="left")

        self.resizer_var = tk.BooleanVar(value=False)
        self.blur_var = tk.BooleanVar(value=True)
        resizer_row = tk.Frame(body, bg=FRONT_BG)
        resizer_row.pack(fill="x", anchor="w", pady=(0, 6))
        LightCheckbox(resizer_row, "Taiko Video Resizer", self.resizer_var,
                      command=lambda: self._sync_video_option_state("resizer"), bg=FRONT_BG).pack(side="left")
        info(resizer_row, "Resize the full size video to fit under the "
                           "taiko playfield.").pack(side="left", padx=(6, 0))

        blur_row = tk.Frame(body, bg=FRONT_BG)
        blur_row.pack(fill="x", anchor="w", padx=(24, 0), pady=(0, 10))
        self.blur_check = LightCheckbox(blur_row, "Blur", self.blur_var, bg=FRONT_BG)
        self.blur_check.pack(side="left")
        self.blur_check.set_enabled(False)
        info(blur_row, "Aesthetic blur for video.").pack(side="left", padx=(6, 0))

        # Taiko Video SB Code — a storyboard-based alternative to the
        # resizer above (can't be used together: checking one unchecks the
        # other, see _sync_video_option_state) that fakes the same
        # crop+shrink live via storyboard commands instead of a separately
        # re-encoded video file. No preview UI (it was often useless for
        # calibrating video positioning) — Apply computes and writes the
        # SB code directly, see apply().
        self.sb_var = tk.BooleanVar(value=False)
        sb_row = tk.Frame(body, bg=FRONT_BG)
        sb_row.pack(fill="x", anchor="w", pady=(0, 12))
        LightCheckbox(sb_row, "Taiko Video SB Code", self.sb_var,
                      command=lambda: self._sync_video_option_state("sb"), bg=FRONT_BG).pack(side="left")
        info(sb_row, "Commonly used in hybrid mapsets.").pack(side="left", padx=(6, 0))

        self.remove_audio_var = tk.BooleanVar(value=False)
        remove_audio_row = tk.Frame(body, bg=FRONT_BG)
        remove_audio_row.pack(fill="x", anchor="w", pady=(0, 12))
        LightCheckbox(remove_audio_row, "Remove audio channel", self.remove_audio_var,
                      bg=FRONT_BG).pack(side="left")
        info(remove_audio_row, "Remove audio channel in video, even if it's silent.").pack(
            side="left", padx=(6, 0))

        self.diff_list = DiffCheckList(body, app, light=True)
        self.diff_list.pack(fill="both", expand=True, pady=(0, 16))

        btn_row = tk.Frame(body, bg=FRONT_BG)
        btn_row.pack(fill="x")
        _make_accent_button(btn_row, "Apply", self.apply).pack(side="right")

    def _sync_video_option_state(self, source):
        """Taiko Video Resizer and Taiko Video SB Code are mutually
        exclusive — checking one unchecks the other — then syncs the
        resizer's own Blur sub-control to its checkbox."""
        if source == "resizer" and self.resizer_var.get():
            self.sb_var.set(False)
        elif source == "sb" and self.sb_var.get():
            self.resizer_var.set(False)
        self.blur_check.set_enabled(self.resizer_var.get())

    def on_shown(self):
        self.refresh()

    def on_map_changed(self):
        self.refresh()

    def refresh(self):
        folder, diffs = self.app.get_diff_files()
        videos = logic.list_song_folder_videos(folder) if folder else []
        self.video_combo.set_values(videos)
        current_video = None
        if folder and diffs:
            bm = osu_parser.Beatmap(os.path.join(folder, diffs[0]))
            current_video = bm.get_video_filename()
        if current_video and current_video in videos:
            self.video_var.set(current_video)
        elif videos:
            self.video_var.set(videos[0])
        else:
            self.video_var.set("")
        self.diff_list.refresh()
        # See OffsetShifterFrame.refresh for why this outer card needs an
        # explicit redraw after the nested diff checklist's own height
        # changes — the diff_list's own card only resyncs itself.
        self.card.redraw()
        self._prefill_current_offset(folder, diffs)

    def _prefill_current_offset(self, folder, diffs):
        """Loads whatever video offset is already saved in the map into the
        read-only Current Offset field, and also prefills New Offset with
        it — since Apply replaces the stored value rather than adding to
        it, starting New Offset from a blind "0" could otherwise silently
        zero out an existing offset the first time someone clicks Apply."""
        if not folder or not diffs:
            return
        bm = osu_parser.Beatmap(os.path.join(folder, diffs[0]))
        current = bm.get_video_time()
        current_str = str(int(round(current))) if current is not None else ""
        self.current_entry.configure(state="normal")
        self.current_entry.delete(0, "end")
        self.current_entry.insert(0, current_str)
        self.current_entry.configure(state="readonly")
        if current is not None:
            self.offset_var.set(current_str)

    def browse_video(self):
        folder, _ = self.app.get_diff_files()
        if not folder:
            _show_alert(self, "No map loaded", "Load a map before browsing for a video file.")
            return
        path = filedialog.askopenfilename(
            title="Select video file",
            filetypes=[("Video files", "*.mp4 *.m4v *.avi *.mov *.flv *.wmv *.webm"), ("All files", "*.*")],
        )
        if not path:
            return
        final_name = logic.import_external_video_file(folder, path)
        self.refresh()
        self.video_var.set(final_name)

    def open_preview(self):
        existing = getattr(self, "_preview_win", None)
        if existing is not None and existing.winfo_exists():
            existing.lift()
            existing.focus_force()
            return
        folder, _ = self.app.get_diff_files()
        if not folder or not self.video_var.get():
            _show_alert(self, "No video", "Pick a video file first.")
            return

        if logic.mpv_available():
            self._launch_preview_window(folder)
            return

        choice = _ask_mpv_required_choice(self)
        if choice == "cancel":
            return

        def work(cancel_event):
            logic.install_mpv_bundled()

        def on_success(_result):
            self.notify_done("mpv installed — opening preview.")
            self._launch_preview_window(folder)

        def on_error(err_msg):
            _show_alert(self, "Error", err_msg)

        self.app.run_cancellable_job(
            "Installing mpv (may take a few minutes)... Please wait...",
            work, on_success=on_success, on_error=on_error,
            cancelled_toast="Installation Cancelled!",
        )

    def _launch_preview_window(self, folder):
        audio_file = logic.get_audio_filename(folder)
        try:
            initial_offset = int(float(self.offset_var.get()))
        except ValueError:
            initial_offset = 0

        existing = getattr(self, "_preview_win", None)
        if existing is not None and existing.winfo_exists():
            existing.lift()
            existing.focus_force()
            return
        try:
            self._preview_win = VideoPreviewWindow(self, folder, self.video_var.get(), audio_file,
                                                  initial_offset, self._set_offset)
        except Exception as exc:
            _show_alert(self, "Video preview error", str(exc))

    def _set_offset(self, value):
        self.offset_var.set(str(value))

    def apply(self):
        if not self.require_map():
            return
        folder, _ = self.app.get_diff_files()
        targets = self.diff_list.selected()
        if not targets:
            _show_alert(self, "Nothing selected", "Tick at least one difficulty.")
            return
        try:
            delta = int(float(self.offset_var.get()))
        except ValueError:
            _show_alert(self, "Invalid value", "Offset must be a number.")
            return

        video_file = self.video_var.get() or None
        wants_resize = self.resizer_var.get() and video_file
        wants_sb = self.sb_var.get() and video_file
        wants_remove_audio = self.remove_audio_var.get() and video_file

        if self.remove_audio_var.get() and not video_file:
            _show_alert(self, "No video", "Pick a video file first.")
            return

        if self.resizer_var.get() and not _confirm_partial_diff_apply(self, self.diff_list, "video"):
            return
        install_first = False
        if (wants_resize or wants_remove_audio) and not logic.ffmpeg_available():
            feature = "The Taiko Video Resizer" if wants_resize else "Remove audio channel"
            choice = _ask_ffmpeg_required_choice(self, feature)
            if choice == "cancel":
                return
            install_first = True  # only "install" remains as a non-cancel choice

        def finish_ok(final_video):
            msg = f"Video offset applied to {len(targets)} difficulty file(s)."
            if final_video != video_file:
                msg += f"\nResized video saved as {final_video}"
            if wants_sb:
                msg += "\nTaiko Video SB Code written under the Video event."
            if wants_remove_audio:
                msg += "\nVideo audio channel removed."
            self.notify_done(msg)
            self.refresh()

        def apply_offset_step(final_video):
            if wants_sb:
                logic.apply_video_sb_code(folder, targets, final_video, delta)
            else:
                logic.apply_video_offset(folder, targets, final_video, delta)
            return final_video

        need_busy = install_first or wants_resize or wants_remove_audio
        if not need_busy:
            # No media processing — just an .osu edit, nothing
            # worth a busy banner (let alone a Cancel button) over.
            def work():
                try:
                    final_video = apply_offset_step(video_file)
                except Exception as e:
                    err_msg = str(e)
                    self.after(0, lambda: _show_alert(self, "ffmpeg error", err_msg))
                    return
                self.after(0, lambda: finish_ok(final_video))

            threading.Thread(target=work, daemon=True).start()
            return

        def work(cancel_event):
            if install_first:
                logic.install_ffmpeg_suite_bundled()
                if cancel_event.is_set():
                    return None
                self.after(0, lambda: self.notify_done("ffmpeg + ffprobe installed — continuing."))
            final_video = video_file
            if wants_resize:
                final_video = logic.resize_taiko_video(folder, video_file, self.blur_var.get())
            elif wants_remove_audio:
                logic.remove_video_audio(folder, video_file)
            return apply_offset_step(final_video)

        busy_msg = ("Installing ffmpeg + ffprobe (may take a few minutes)... Please wait..."
                     if install_first else "Processing... Please wait...")

        def on_error(err_msg):
            # See the matching comment in OffsetShifterFrame._start_apply_thread —
            # `e` is gone by the time this deferred callback runs.
            _show_alert(self, "ffmpeg error", err_msg)

        self.app.run_cancellable_job(busy_msg, work, on_success=finish_ok, on_error=on_error)
