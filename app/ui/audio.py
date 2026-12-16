"""Audio UI components."""

import math
import os
import re
import shutil
import tempfile
import threading
import tkinter as tk
from tkinter import ttk, filedialog
import osu_parser
import tools_logic as logic
from scrollbars import AutoHideScrollbar
from bass_audio import BassPlayer
from .base import (
    BaseToolFrame,
    DiffCheckList,
)
from .dialogs import (
    _ask_choice_dialog,
    _ask_ffmpeg_required_choice,
    _ask_silence_quality_choice,
    _confirm_partial_diff_apply,
    _show_alert,
)
from .inputs import (
    _fmt_ms_timestamp,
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
    LightRadiobutton,
    LightSpinner,
    RoundedCard,
    _TransportButton,
    _make_accent_button,
    _make_ghost_button,
    _position_over_window,
    _style_light_body,
)


class OffsetShifterFrame(BaseToolFrame):
    def __init__(self, master, app):
        super().__init__(master, app)
        _style_light_body(self)
        page_font = ("Segoe UI", 11)
        bold_font = ("Segoe UI", 11, "bold")

        def info(parent, text, **kw):
            icon = InfoIcon(parent, text, **kw)
            icon.configure(bg=FRONT_BG, font=bold_font)
            return icon

        # ---- Audio settings (packed after re-encoding below) --------------
        self.card1 = RoundedCard(self.body, flat=True)
        body1 = self.card1.body

        header1 = tk.Frame(body1, bg=FRONT_BG)
        header1.pack(fill="x", pady=(0, 14))
        tk.Label(header1, text="Audio Settings", bg=FRONT_BG, fg=LIGHT_ACCENT,
                 font=bold_font).pack(side="left")
        info(header1, "Add a silent lead-in or change the shared song's volume. "
                       "Timing shifts apply to the checked difficulties; audio changes affect the whole set."
             ).pack(side="left", padx=(6, 0))

        self.add_silence_var = tk.BooleanVar(value=False)
        r_silence = tk.Frame(body1, bg=FRONT_BG)
        r_silence.pack(fill="x", anchor="w", pady=(0, 12))
        LightCheckbox(r_silence, "Add silence", self.add_silence_var, bg=FRONT_BG,
                      command=self._sync_audio_state).pack(side="left")
        info(r_silence, "Add 1000ms of silence to avoid first-note lag, or enable a custom "
                         "duration from 100 to 2000ms. Selected difficulties shift by the same amount."
             ).pack(side="left", padx=(6, 0))

        self.custom_silence_var = tk.BooleanVar(value=False)
        self.silence_duration_var = tk.StringVar(value="1000")
        duration_row = tk.Frame(body1, bg=FRONT_BG)
        duration_row.pack(fill="x", padx=(32, 0), pady=(0, 10))
        self.custom_silence_check = LightCheckbox(
            duration_row, "Custom duration:", self.custom_silence_var, bg=FRONT_BG,
            command=self._sync_audio_state)
        self.custom_silence_check.pack(side="left")
        self.silence_spinner = LightSpinner(duration_row, self.silence_duration_var,
            from_=100, to=2000, increment=100, width=5, fmt="%.0f", bg=FRONT_BG,
            validate=("key", (self.register(lambda p: p == "" or (p.isascii() and p.isdigit())), "%P")))
        self.silence_spinner.pack(side="left", padx=(6, 4))
        self.silence_spinner.entry.bind("<FocusOut>", self._clamp_audio_values)
        tk.Label(duration_row, text="ms", bg=FRONT_BG, fg=FRONT_TEXT,
                 font=page_font).pack(side="left")

        self.volume_enabled_var = tk.BooleanVar(value=False)
        self.gain_db_var = tk.StringVar(value="0")
        volume_row = tk.Frame(body1, bg=FRONT_BG)
        volume_row.pack(fill="x", pady=(0, 18))
        LightCheckbox(volume_row, "Audio Volume Settings", self.volume_enabled_var,
            bg=FRONT_BG, command=self._sync_audio_state).pack(side="left")
        self.gain_spinner = LightSpinner(volume_row, self.gain_db_var,
            from_=-15, to=15, increment=1, width=4, fmt="%.1f", bg=FRONT_BG,
            validate=("key", (self.register(lambda p: bool(re.fullmatch(r"-?\d*(?:\.\d*)?", p))), "%P")))
        self.gain_spinner.pack(side="left", padx=(8, 4))
        self.gain_spinner.entry.bind("<FocusOut>", self._clamp_audio_values)
        tk.Label(volume_row, text="dB", bg=FRONT_BG, fg=FRONT_TEXT,
                 font=page_font).pack(side="left")
        self.volume_preview_btn = _make_ghost_button(volume_row, "Preview", self.open_volume_preview,
                                                      font=bold_font)
        self.volume_preview_btn.pack(side="left", padx=(18, 0))
        self._sync_audio_state()

        self.diff_list = DiffCheckList(body1, app, light=True)
        self.diff_list.pack(fill="both", expand=True, pady=(0, 16))

        btn_row1 = tk.Frame(body1, bg=FRONT_BG)
        btn_row1.pack(fill="x")
        _make_accent_button(btn_row1, "Apply", self.apply).pack(side="right")

        # ---- Section 2: Audio Re-encode ------------------------------------
        card2 = RoundedCard(self.body, flat=True)
        card2.pack(fill="x", padx=24, pady=(20, 0))
        body2 = card2.body

        header2 = tk.Frame(body2, bg=FRONT_BG)
        header2.pack(fill="x", pady=(0, 14))
        tk.Label(header2, text="Audio Re-encode", bg=FRONT_BG, fg=LIGHT_ACCENT,
                 font=bold_font).pack(side="left")
        info(header2, "Re-encode audio down to a lower bitrate to reduce file size."
             ).pack(side="left", padx=(6, 0))

        self.reencode_source_var = tk.StringVar(value="map")
        r_src_map = tk.Frame(body2, bg=FRONT_BG)
        r_src_map.pack(fill="x", anchor="w", pady=(0, 6))
        LightRadiobutton(r_src_map, "Use audio from the currently selected song",
                          self.reencode_source_var, "map",
                          command=self._sync_reencode_source_state, bg=FRONT_BG).pack(side="left")

        r_src_other = tk.Frame(body2, bg=FRONT_BG)
        r_src_other.pack(fill="x", anchor="w", pady=(0, 12))
        LightRadiobutton(r_src_other, "Use other audio file", self.reencode_source_var, "other",
                          command=self._sync_reencode_source_state, bg=FRONT_BG).pack(side="left")
        self.reencode_browse_btn = _make_ghost_button(r_src_other, "Browse...", self._browse_reencode_audio,
                                                       font=bold_font)
        self.reencode_browse_btn.pack(side="left", padx=(10, 8))
        self.reencode_other_path = None
        self.reencode_other_name_var = tk.StringVar(value="")
        tk.Label(r_src_other, textvariable=self.reencode_other_name_var, bg=FRONT_BG,
                 fg=FRONT_TEXT_MUTED, font=page_font).pack(side="left")

        self.reencode_bitrate_var = tk.StringVar(value="192")
        r_bitrate = tk.Frame(body2, bg=FRONT_BG)
        r_bitrate.pack(fill="x", anchor="w", padx=(24, 0), pady=(0, 16))
        for blabel, value in (("208kbps", "208"), ("192kbps", "192"),
                               ("160kbps", "160"), ("128kbps", "128")):
            LightRadiobutton(r_bitrate, blabel, self.reencode_bitrate_var, value
                              , bg=FRONT_BG).pack(side="left", padx=(0, 16))
        self._sync_reencode_source_state()

        btn_row2 = tk.Frame(body2, bg=FRONT_BG)
        btn_row2.pack(fill="x")
        _make_accent_button(btn_row2, "Apply", self.apply_reencode).pack(side="right")
        self.card1.pack(fill="x", padx=24, pady=(0, 20))

    def _clamp_audio_values(self, _event=None):
        for var, lo, hi, default in ((self.silence_duration_var, 100, 2000, 1000),
                                     (self.gain_db_var, -15, 15, 0)):
            try:
                value = float(var.get())
                if not math.isfinite(value):
                    value = default
            except ValueError:
                value = default
            value = max(lo, min(hi, value))
            var.set(f"{value:g}")

    def _sync_audio_state(self):
        self.custom_silence_check.set_enabled(self.add_silence_var.get())
        self.silence_spinner.set_enabled(self.add_silence_var.get() and self.custom_silence_var.get())
        state = "normal" if self.volume_enabled_var.get() else "disabled"
        self.gain_spinner.set_enabled(self.volume_enabled_var.get())
        self.volume_preview_btn.configure(state=state)

    def _close_volume_preview(self):
        win = getattr(self, "_volume_preview_win", None)
        if win is not None and win.winfo_exists():
            win.close()

    def on_hidden(self):
        self._close_volume_preview()

    def open_volume_preview(self):
        existing = getattr(self, "_volume_preview_win", None)
        if existing is not None and existing.winfo_exists():
            existing.lift()
            existing.focus_force()
            return
        if not self.require_map():
            return
        folder, _ = self.app.get_diff_files()
        filename = logic.get_audio_filename(folder)
        if not filename or not os.path.isfile(os.path.join(folder, filename)):
            _show_alert(self, "Audio unavailable", "No audio file found for this map.")
            return
        if not logic.bass_available():
            if _ask_choice_dialog(self, "BASS required", "Audio preview needs the BASS audio libraries.",
                    [("Install automatically", "install"), ("Cancel", "cancel")]) != "install":
                return
            self.app.run_cancellable_job("Installing BASS audio libraries...",
                lambda _cancel: logic.install_bass_bundled(),
                on_success=lambda _result: self.open_volume_preview(),
                on_error=lambda err: _show_alert(self, "Preview unavailable", err))
            return
        if not logic.ffmpeg_available():
            if _ask_ffmpeg_required_choice(self, "Waveform preview") == "cancel":
                return
            self.app.run_cancellable_job("Installing audio tools...",
                lambda _cancel: logic.install_ffmpeg_suite_bundled(),
                on_success=lambda _result: self.open_volume_preview(),
                on_error=lambda err: _show_alert(self, "Preview unavailable", err))
            return
        self._clamp_audio_values()
        try:
            self._volume_preview_win = AudioVolumePreviewWindow(
                self, os.path.join(folder, filename), float(self.gain_db_var.get()),
                lambda db: self.gain_db_var.set(f"{db:g}"))
        except Exception as exc:
            _show_alert(self, "Preview unavailable", str(exc))

    def on_shown(self):
        self.refresh()

    def on_map_changed(self):
        self._close_volume_preview()
        self.refresh()

    def _sync_reencode_source_state(self):
        state = "normal" if self.reencode_source_var.get() == "other" else "disabled"
        self.reencode_browse_btn.configure(state=state)

    def _browse_reencode_audio(self):
        path = filedialog.askopenfilename(
            title="Select audio file",
            filetypes=[
                ("Audio files", "*.mp3 *.ogg *.oga *.wav *.flac *.m4a *.aac "
                                 "*.wma *.opus *.aiff *.aif *.alac *.ac3"),
                ("All files", "*.*"),
            ],
        )
        if not path:
            return
        self.reencode_other_path = path
        self.reencode_other_name_var.set(os.path.basename(path))

    def refresh(self):
        self.diff_list.refresh()
        # The diff checklist just resized its own nested card to fit
        # however many diffs there are — this outer card wrapping it needs
        # to catch up too, or its rounded-rect boundary stays drawn at the
        # stale (pre-refresh) height while the actual content below it
        # grows/shrinks, producing a visible seam (see CopySection.refresh
        # for the same pattern).
        self.card1.redraw()
    def apply(self):
        if not self.require_map():
            return
        folder, _ = self.app.get_diff_files()
        targets = self.diff_list.selected()
        if not targets:
            _show_alert(self, "Nothing selected", "Tick at least one difficulty.")
            return
        self._clamp_audio_values()
        add_silence = self.add_silence_var.get()
        gain = float(self.gain_db_var.get()) if self.volume_enabled_var.get() else 0
        duration = int(float(self.silence_duration_var.get())) if self.custom_silence_var.get() else 1000
        if not add_silence and gain == 0:
            _show_alert(self, "No change", "Select Add silence or set a non-zero audio gain.")
            return
        if add_silence and not _confirm_partial_diff_apply(self, self.diff_list, "audio"):
            return

        install_first = False
        if add_silence and not logic.audio_tools_fully_available():
            choice = _ask_silence_quality_choice(self)
            if choice == "cancel":
                return
            install_first = choice == "install"
        if gain and not install_first and not logic.ffmpeg_available():
            if _ask_ffmpeg_required_choice(self, "Audio Volume Settings") == "cancel":
                return
            install_first = True
        self._close_volume_preview()
        self._start_apply_thread(folder, targets, add_silence, duration, gain, install_first)

    def _start_apply_thread(self, folder, targets, add_silence, duration, gain, install_first):
        def work(cancel_event):
            if install_first:
                logic.install_ffmpeg_suite_bundled()
            logic.check_job_cancelled()
            # Work on private copies throughout both encode phases. Commit
            # only in the main-thread success callback, so a Cancel click
            # cannot race with replacements or leave half of this job applied.
            stage = tempfile.TemporaryDirectory(prefix=".audio_settings_", dir=folder)
            try:
                audio = logic.get_audio_filename(folder)
                if not audio:
                    raise RuntimeError("No audio file found for this map.")
                for name in [audio] + osu_parser.list_difficulty_files(folder):
                    logic.check_job_cancelled()
                    dest = os.path.join(stage.name, name)
                    if os.path.commonpath([os.path.abspath(stage.name), os.path.abspath(dest)]) != os.path.abspath(stage.name):
                        raise ValueError("Audio and difficulty files must be inside the map folder.")
                    os.makedirs(os.path.dirname(dest), exist_ok=True)
                    shutil.copy2(os.path.join(folder, name), dest)
                if gain:
                    logic.adjust_audio_volume(stage.name, gain)
                logic.check_job_cancelled()
                if add_silence:
                    logic.apply_offset(stage.name, targets, 0, True, silence_ms=duration)
                logic.check_job_cancelled()
                return stage, audio
            except BaseException:
                stage.cleanup()
                raise

        def discard(result):
            if result is not None:
                result[0].cleanup()

        def finish(result):
            stage, audio = result
            try:
                logic._replace_locked_safe(os.path.join(stage.name, audio), os.path.join(folder, audio))
                if add_silence:
                    for name in targets:
                        path = os.path.join(folder, name)
                        osu_parser.Beatmap(os.path.join(stage.name, name)).save(path)
            except Exception as exc:
                _show_alert(self, "Error", str(exc))
                return
            finally:
                stage.cleanup()
            messages = []
            if add_silence:
                messages.append(f"Added {duration} ms of silence; shifted {len(targets)} difficulties.")
            if gain:
                messages.append(f"Adjusted shared audio by {gain:+g} dB.")
            self.notify_done(" ".join(messages))
            self.refresh()

        self.app.run_cancellable_job(
            "Installing audio tools..." if install_first else "Processing audio...",
            work, on_success=finish, on_error=lambda err: _show_alert(self, "Error", err),
            on_discard=discard)

    def apply_reencode(self):
        bitrate = int(self.reencode_bitrate_var.get())
        if self.reencode_source_var.get() == "other":
            src_path = self.reencode_other_path
            if not src_path:
                _show_alert(self, "No file selected", "Pick an audio file to re-encode first.")
                return
            folder, external_path = None, src_path
        else:
            if not self.require_map():
                return
            folder, _ = self.app.get_diff_files()
            external_path = None

        install_first = False
        if not logic.ffmpeg_available():
            choice = _ask_ffmpeg_required_choice(self, "Audio Re-encode")
            if choice == "cancel":
                return
            install_first = True  # only "install" remains as a non-cancel choice

        self._start_reencode_thread(bitrate, folder=folder, external_path=external_path,
                                     install_first=install_first)

    def _start_reencode_thread(self, bitrate, folder=None, external_path=None, install_first=False):
        self._close_volume_preview()
        def do_reencode():
            if external_path:
                return logic.apply_audio_reencode_external(external_path, bitrate)
            return logic.apply_audio_reencode_to_map(folder, bitrate)

        def work(cancel_event):
            if install_first:
                logic.install_ffmpeg_suite_bundled()
                if cancel_event.is_set():
                    return None
                self.after(0, lambda: self.notify_done(
                    "ffmpeg + ffprobe installed — continuing."))
            return do_reencode()

        def on_success(result):
            if external_path:
                # Note: previously this opened the destination folder with the
                # exported file pre-selected (_reveal_in_explorer), but that was
                # unreliable in practice, so it's disabled — the re-encode still
                # happens, the result just isn't revealed in Explorer.
                self.notify_done(f"Audio re-encoded to {bitrate}kbps.")
            else:
                self.notify_done(f"Audio re-encoded to {bitrate}kbps ({result}).")

        def on_error(err_msg):
            _show_alert(self, "Error", err_msg)

        busy_msg = ("Installing ffmpeg + ffprobe (may take a few minutes)... Please wait..."
                     if install_first else "Re-encoding audio... Please wait...")
        self.app.run_cancellable_job(busy_msg, work, on_success=on_success, on_error=on_error,
                                      cancelled_toast="Re-encode Cancelled!")



class AudioVolumePreviewWindow(tk.Toplevel):
    """Audition relative gain without editing the song until the page's Apply."""

    PLAYHEAD_FRACTION = .2

    def __init__(self, master, audio_path, gain_db, on_apply):
        super().__init__(master)
        self.withdraw()
        self.configure(bg=FRONT_BG)
        self.title("Audio Volume Preview")
        self.minsize(680, 360)
        self._player = None
        self._job = None
        self._closed = False
        self._playing = False
        self._position = 0.0
        self._view_start = 0.0
        self._span = 10000.0
        self._wave_drag = None
        self._peaks = []
        self._decoded = []
        self._on_apply = on_apply
        try:
            self._player = BassPlayer(audio_path)
            self._duration = self._player.duration_ms
            self.gain_var = tk.DoubleVar(value=gain_db)
            self.monitor_var = tk.DoubleVar(value=70)
            self.gain_label = tk.StringVar()
            self.time_var = tk.StringVar(value=_fmt_ms_timestamp(0))
            outer = tk.Frame(self, bg=FRONT_BG)
            outer.pack(fill="both", expand=True, padx=20, pady=18)
            header = tk.Frame(outer, bg=FRONT_BG)
            header.pack(fill="x")
            tk.Label(header, text="Audio Volume Preview", bg=FRONT_BG, fg=FRONT_TEXT,
                     font=("Segoe UI", 14, "bold")).pack(side="left")
            preview_info = InfoIcon(header,
                "Adjust the volume/loudness of the audio itself.\n"
                "Use the volume visualisation to manage the volume\n"
                "Alt+scroll to zoom and Space to play/pause")
            preview_info.configure(bg=FRONT_BG)
            preview_info.pack(side="left", padx=(6, 0))
            _make_accent_button(header, "Apply", self._apply).pack(side="right")
            tk.Label(outer, text=os.path.basename(audio_path), bg=FRONT_BG,
                     fg=FRONT_TEXT_MUTED, font=("Segoe UI", 10)).pack(anchor="w", pady=(2, 12))

            controls = tk.Frame(outer, bg=FRONT_BG)
            controls.pack(fill="x", pady=(0, 12))
            gain_box = tk.Frame(controls, bg=FRONT_BG)
            gain_box.pack(side="left")
            ttk.Style().configure("Light.Horizontal.TScale", background=FRONT_BG,
                                  troughcolor=FRONT_BORDER)
            tk.Label(gain_box, textvariable=self.gain_label, bg=FRONT_BG,
                     fg=LIGHT_ACCENT, font=("Segoe UI", 10, "bold")).pack(anchor="w")
            self.gain_scale = ttk.Scale(gain_box, from_=-15, to=15, orient="horizontal",
                     variable=self.gain_var, command=self._gain_changed, length=180,
                     style="Light.Horizontal.TScale")
            self.gain_scale.pack()
            self._bind_jump_slider(self.gain_scale)
            self.meter = tk.Canvas(controls, width=280, height=54, bg=FRONT_BG, highlightthickness=0)
            self.meter.pack(side="left", fill="x", expand=True, padx=20)
            self.meter.bind("<Configure>", lambda _e: self._draw_meters((0, 0)))

            self.wave = tk.Canvas(outer, height=170, bg=LIGHT_ACCENT_SOFT,
                                  highlightthickness=0, cursor="hand2")
            self.wave.pack(fill="both", expand=True)
            self.wave.bind("<Configure>", lambda _e: self._draw_wave())
            self.wave.bind("<Button-1>", self._wave_press)
            self.wave.bind("<B1-Motion>", self._wave_motion)
            self.wave.bind("<ButtonRelease-1>", self._wave_release)
            self.wave.bind("<MouseWheel>", self._wheel)
            self.wave.bind("<Alt-MouseWheel>", self._zoom_wave)
            self.seek_bar = AutoHideScrollbar(outer, orient="horizontal", command=self._scroll,
                bg=FRONT_BG, target=self.wave, reveal_on_change=False)
            self.seek_bar.pack(fill="x", pady=(4, 10))
            bottom = tk.Frame(outer, bg=FRONT_BG)
            bottom.pack(fill="x")
            self.play_btn = _TransportButton(bottom, "play", self._toggle, size=32)
            self.play_btn.pack(side="left")
            tk.Label(bottom, textvariable=self.time_var, bg=FRONT_BG, fg=FRONT_TEXT,
                     font=("Segoe UI", 10)).pack(side="left", padx=12)
            tk.Label(bottom, text="Listening volume", bg=FRONT_BG,
                     fg=FRONT_TEXT_MUTED, font=("Segoe UI", 9)).pack(side="left", padx=(20, 4))
            self.monitor_scale = ttk.Scale(bottom, from_=0, to=100, variable=self.monitor_var,
                     command=self._gain_changed, orient="horizontal", length=120,
                     style="Light.Horizontal.TScale")
            self.monitor_scale.pack(side="left")
            self._bind_jump_slider(self.monitor_scale)
            self._gain_changed()
            self.protocol("WM_DELETE_WINDOW", self.close)
            self.bind("<Escape>", lambda _e: self.close())
            self.bind("<space>", self._space)
            self.bind("<Destroy>", self._destroyed, add="+")
            self.transient(master.winfo_toplevel())
            _position_over_window(self, master, 800, 440)
            self.deiconify()
            self.lift()
            self.focus_force()
            self.grab_set()
            # Workers never touch Tk; the UI timer picks up the decoded result.
            result_slot = self._decoded
            threading.Thread(target=lambda: result_slot.append(logic.decode_audio_peaks(audio_path)),
                             daemon=True).start()
            self._tick()
        except Exception:
            self.close()
            raise

    def _gain_changed(self, _value=None):
        self.gain_label.set(f"Gain  {self.gain_var.get():+.1f} dB")
        if self._player:
            self._player.set_preview_gain(self.gain_var.get(), self.monitor_var.get())
        if hasattr(self, "wave"):
            self._draw_wave()

    def _apply(self):
        self._on_apply(self.gain_var.get())
        self.close()

    def _space(self, _event):
        self._toggle()
        return "break"

    def _toggle(self):
        try:
            if self._playing:
                self._player.pause()
            else:
                if self._position >= self._duration:
                    self._player.seek(0)
                self._player.play()
            self._playing = not self._playing
            self.play_btn.set_kind("pause" if self._playing else "play")
        except Exception as exc:
            self._fail(exc)

    def _seek(self, event):
        time_ms = self._view_start + event.x / max(1, self.wave.winfo_width()) * self._span
        self._seek_time(time_ms)

    def _seek_time(self, time_ms):
        try:
            target = max(0, min(self._duration, time_ms))
            at_end = target >= self._duration
            if at_end and self._playing:
                self._player.pause()
                self._playing = False
                self.play_btn.set_kind("play")
            # BASS rejects a seek exactly to EOF. Park just inside the
            # stream while displaying the precise end; Play restarts at 0.
            self._player.seek(min(target, max(0, self._duration - 1)))
            self._position = target if at_end else self._player.get_time()
            self.time_var.set(_fmt_ms_timestamp(self._position))
            self._draw_wave()
        except Exception as exc:
            self._fail(exc)

    def _wave_press(self, event):
        resume = self._playing
        if resume:
            self._position = self._player.get_time()
            self._toggle()
        self._wave_drag = (event.x, self._view_start, self._position, resume)
        return "break"

    def _wave_motion(self, event):
        if self._wave_drag is None:
            return "break"
        x, _start, position, _resume = self._wave_drag
        delta = (x - event.x) / max(1, self.wave.winfo_width()) * self._span
        target = max(0, min(self._duration, position + delta))
        self._seek_time(target)
        return "break"

    def _wave_release(self, event):
        if self._wave_drag is not None:
            resume = self._wave_drag[3]
            self._wave_motion(event)
            self._wave_drag = None
            if resume and not self._closed and self._position < self._duration:
                self._toggle()
        return "break"

    def _zoom_wave(self, event):
        if self._wave_drag is not None or not event.delta:
            return "break"
        steps = max(-8, min(8, event.delta / 120))
        self._span = max(min(250, self._duration),
                         min(max(250, self._duration), self._span * 1.25 ** -steps))
        self._draw_wave()
        return "break"

    def _bind_jump_slider(self, scale):
        def jump(event):
            scale.set(_scale_value_at_x(scale, event.x))
            self._gain_changed()
            return "break"
        scale.bind("<Button-1>", jump)
        scale.bind("<B1-Motion>", jump)

    def _scroll(self, *args):
        if args[0] == "moveto":
            target = float(args[1]) * (self._duration + self._span)
        else:
            target = self._position + int(args[1]) * self._span * (.8 if args[2] == "pages" else .1)
        self._seek_time(target)

    def _wheel(self, event):
        self._scroll("scroll", -1 if event.delta > 0 else 1, "units")
        return "break"

    def _draw_wave(self):
        canvas = self.wave
        canvas.delete("all")
        w, h = canvas.winfo_width(), canvas.winfo_height()
        if w < 2:
            return
        # Allow empty space before/after the song instead of pinning the
        # viewport at its ends and making the playhead drift across it.
        self._view_start = self._position - self._span * self.PLAYHEAD_FRACTION
        middle = (h - 22) / 2
        canvas.create_line(0, middle, w, middle, fill=FRONT_BORDER)
        if self._peaks:
            gain = 10 ** (self.gain_var.get() / 20)
            for x in range(0, w, 2):
                start = int((self._view_start + x / w * self._span) / 5)
                end = max(start + 1, int((self._view_start + (x + 2) / w * self._span) / 5))
                peak = max(self._peaks[max(0, start):max(0, end)], default=0) * gain
                amp = min(1, peak) * max(1, middle - 12)
                canvas.create_line(x, middle - amp, x, middle + amp,
                                   fill="#ef4444" if peak > 1 else "#7266dd")
        else:
            canvas.create_text(w / 2, middle, text=self._wave_message if hasattr(self, "_wave_message")
                               else "Loading waveform…", fill=FRONT_TEXT_MUTED)
        for i in range(6):
            x = i * w / 5
            canvas.create_text(max(28, min(w - 28, x)), h - 10,
                text=_fmt_ms_timestamp(self._view_start + i * self._span / 5),
                fill=FRONT_TEXT_MUTED, font=("Segoe UI", 8))
        cursor = self.PLAYHEAD_FRACTION * w
        canvas.create_line(cursor, 0, cursor, h - 22, fill=FRONT_TEXT, width=2, tags="playhead")
        extent = max(1, self._duration + self._span)
        self.seek_bar.set(self._position / extent, (self._position + self._span) / extent)

    def _draw_meters(self, levels):
        self.meter.delete("all")
        w = max(100, self.meter.winfo_width()) - 26
        for row, (label, level) in enumerate(zip(("L", "R"), levels)):
            y = 7 + row * 15
            self.meter.create_text(5, y + 5, text=label, font=("Segoe UI", 8), fill=FRONT_TEXT_MUTED)
            db = 20 * math.log10(max(1e-6, level))
            for segment in range(30):
                x = 16 + segment * w / 30
                color = "#62ce76" if segment < 25 else ("#f5c84b" if segment < 29 else "#ef4444")
                self.meter.create_rectangle(x, y, x + w / 30 - 1, y + 10,
                    fill=color if -60 + segment * 2 <= db else FRONT_BORDER, outline="")
        for db in (-60, -48, -36, -24, -12, 0):
            self.meter.create_text(16 + (db + 60) / 60 * w, 47, text=str(db),
                                   font=("Segoe UI", 8), fill=FRONT_TEXT_MUTED)

    def _tick(self):
        if self._closed:
            return
        self._job = None
        if self._decoded:
            self._peaks, _duration = self._decoded.pop()
            self._wave_message = "Waveform unavailable — install ffmpeg or check the audio file."
            self._draw_wave()
        try:
            levels = (0, 0)
            if self._playing:
                self._position = self._player.get_time()
                levels = self._player.get_levels()
                if self._player.ended():
                    self._playing = False
                    self.play_btn.set_kind("play")
                self.time_var.set(_fmt_ms_timestamp(self._position))
                self._draw_wave()
            self._draw_meters(levels)
        except Exception as exc:
            self._fail(exc)
            return
        self._job = self.after(40, self._tick)

    def _fail(self, error):
        owner = self.master
        self.close()
        _show_alert(owner, "Preview error", str(error))

    def _destroyed(self, event):
        if event.widget is self:
            self._release()

    def _release(self):
        self._closed = True
        if self._job is not None:
            self.after_cancel(self._job)
            self._job = None
        if self._player is not None:
            self._player.close()
            self._player = None

    def close(self):
        self._release()
        self.destroy()
