"""Settings components for the application shell."""

import os
import tkinter as tk
from tkinter import filedialog
import tools_logic as logic
from .config import (
    SONG_INDEX_MODE_OPTIONS,
    is_valid_osu_songs_folder,
    load_first_run_done,
    save_confirm_pattern_delete,
    save_first_run_done,
    save_osu_folder_config,
    save_song_index_mode,
)
from .constants import (
    APP_VERSION,
)
from .helpers import (
    _position_over_window,
)
from .updates import (
    _relaunch_process,
)


class SettingsMixin:
    def open_settings(self):
        if getattr(self, "_settings_win", None) is not None and self._settings_win.winfo_exists():
            self._settings_win.lift()
            self._settings_win.focus_force()
            return
        from ui.scrolling import make_scrollable_toplevel_body
        from ui.widgets import (
            InfoIcon,
            RoundedCard,
            LightCheckbox,
            LightRadiobutton,
            _make_light_entry,
            _make_accent_button,
            _make_ghost_button,
        )
        from ui.notifications import show_toast
        from ui.dialogs import _show_alert, _ask_yesno, _ask_yesnocancel
        from ui.theme import FRONT_BG, FRONT_TEXT, FRONT_TEXT_MUTED

        win = tk.Toplevel(self)
        # Stay hidden until every section is built and the window is
        # positioned — otherwise the WM maps it at a default spot/size
        # first, so it visibly flashes there and reflows as the cards are
        # added ("ghost window"). Shown via deiconify() at the very end.
        win.withdraw()
        win.title("Settings")
        win.configure(bg=FRONT_BG)
        win.resizable(False, False)

        def settings_height():
            return max(1, min(self.winfo_height() - 40, win.winfo_screenheight() - 80))

        # Staged values — nothing here actually takes effect (or gets
        # written to disk) until Apply/Restart is clicked.
        pending = {
            "folder": self.osu_songs_folder or "",
            "index_mode": self.song_index_mode,
            "confirm_pattern_delete": self.confirm_pattern_delete,
            "live_sync": self.live_sync_enabled,
            "metadata_display": self.metadata_display_mode,
        }

        # Reserve the footer before the expanding scroll area so its actions
        # stay visible even when the settings content overflows.
        btn_row = tk.Frame(win, bg=FRONT_BG)
        btn_row.pack(side="bottom", fill="x", padx=20, pady=(12, 20))

        body = make_scrollable_toplevel_body(win, bg=FRONT_BG)
        body.configure(padding=20)

        tk.Label(body, text="Settings", bg=FRONT_BG, fg=FRONT_TEXT,
                 font=("Segoe UI", 20, "bold")).pack(anchor="w", pady=(0, 16))

        def section_card():
            card = RoundedCard(body, flat=True)
            card.pack(fill="x", pady=(0, 16))
            return card

        def section_heading(parent, text, info_text=None):
            row = tk.Frame(parent, bg=FRONT_BG)
            row.pack(fill="x", anchor="w", pady=(0, 10))
            tk.Label(row, text=text, bg=FRONT_BG, fg=FRONT_TEXT,
                     font=("Segoe UI", 14, "bold")).pack(side="left")
            if info_text:
                icon = InfoIcon(row, info_text)
                icon.configure(bg=FRONT_BG)
                icon.pack(side="left", padx=(6, 0))

        # ------------------------------------------------------------------
        # 1. osu! Song Folder
        # ------------------------------------------------------------------
        folder_card = section_card()
        section_heading(folder_card.body, "1. osu! Song Folder")

        status_var = tk.StringVar()
        status_label = tk.Label(folder_card.body, textvariable=status_var, bg=FRONT_BG,
                                 wraplength=490, justify="left", font=("Segoe UI", 10))
        status_label.pack(anchor="w", pady=(0, 10))

        def refresh_status():
            if pending["folder"] and os.path.isdir(pending["folder"]):
                status_var.set(f"osu! Songs folder is set to {pending['folder']}")
                status_label.configure(fg=FRONT_TEXT_MUTED)
            else:
                status_var.set("osu! Songs folder is not set yet.")
                status_label.configure(fg="#d9455f")
            folder_card.redraw()

        folder_row = tk.Frame(folder_card.body, bg=FRONT_BG)
        folder_row.pack(fill="x")
        folder_var = tk.StringVar(value=pending["folder"])
        folder_entry = _make_light_entry(folder_row, textvariable=folder_var, bg=FRONT_BG)
        folder_entry.pack(side="left", fill="x", expand=True, padx=(0, 8), ipady=4)

        set_btn = _make_accent_button(folder_row, "Set", lambda: None)
        set_btn.configure(state="disabled")

        def do_set():
            path = folder_var.get().strip()
            if not is_valid_osu_songs_folder(path):
                _show_alert(win,
                    "Invalid folder",
                    "That doesn't look like an osu! Songs folder — the path must "
                    "end in \"osu!\\Songs\" (e.g. C:\\osu!\\Songs). Pick the actual "
                    "Songs folder inside your osu! install.",
                )
                return
            pending["folder"] = path
            refresh_status()
            set_btn.configure(state="disabled")

        set_btn.configure(command=do_set)

        def browse():
            chosen = filedialog.askdirectory(title="Select your osu! Songs folder",
                                              initialdir=folder_var.get() or None)
            if chosen:
                folder_var.set(chosen)
                set_btn.configure(state="normal")

        _make_ghost_button(folder_row, "Browse", browse).pack(side="left", padx=(0, 8))
        set_btn.pack(side="left")

        # Typing directly in the field should also re-enable Set, in case
        # someone pastes/edits a path instead of using Browse.
        folder_var.trace_add("write", lambda *a: set_btn.configure(state="normal"))

        refresh_status()

        # ------------------------------------------------------------------
        # 2. Metadata Display Preferences
        # ------------------------------------------------------------------
        meta_display_card = section_card()
        section_heading(meta_display_card.body, "2. Metadata Display Preferences",
                         "Sets the default form artist and title are shown in\n"
                         "for Now Playing and search results. The \"あ\" title-bar\n"
                         "button still toggles it live per-session.")

        meta_display_var = tk.StringVar(value=pending["metadata_display"])

        def on_meta_display_change():
            pending["metadata_display"] = meta_display_var.get()

        LightRadiobutton(meta_display_card.body, "Unicode", meta_display_var, "unicode",
                          command=on_meta_display_change, bg=FRONT_BG).pack(anchor="w", pady=3)
        LightRadiobutton(meta_display_card.body, "Romanised", meta_display_var, "romanised",
                          command=on_meta_display_change, bg=FRONT_BG).pack(anchor="w", pady=3)

        # ------------------------------------------------------------------
        # 3. Live-sync song select
        # ------------------------------------------------------------------
        sync_card = section_card()
        section_heading(sync_card.body, "3. Live-sync Song Select")

        live_sync_var = tk.StringVar(value="auto" if pending["live_sync"] else "manual")

        def on_live_sync_change():
            pending["live_sync"] = (live_sync_var.get() == "auto")

        LightRadiobutton(sync_card.body, "Automatically detect selected song in osu!",
                          live_sync_var, "auto", command=on_live_sync_change, bg=FRONT_BG).pack(anchor="w", pady=3)
        LightRadiobutton(sync_card.body, "Load song manually",
                          live_sync_var, "manual", command=on_live_sync_change, bg=FRONT_BG).pack(anchor="w", pady=3)

        # ------------------------------------------------------------------
        # 4. Song Index on Startup
        # ------------------------------------------------------------------
        index_card = section_card()
        section_heading(index_card.body, "4. Song Index on Startup",
                         "- Manual: Disable auto-indexing\n"
                         "- Partial: Auto-index 100 most recent taiko maps\n"
                         "- Full: Auto-index your entire songs folder")

        index_mode_var = tk.StringVar(value=pending["index_mode"])

        def on_index_mode_change():
            pending["index_mode"] = index_mode_var.get()

        for value, label in SONG_INDEX_MODE_OPTIONS:
            LightRadiobutton(index_card.body, label, index_mode_var, value,
                              command=on_index_mode_change, bg=FRONT_BG).pack(anchor="w", pady=3)

        # ------------------------------------------------------------------
        # 5. Confirm Gallery Pattern Deletion
        # ------------------------------------------------------------------
        confirm_card = section_card()
        section_heading(confirm_card.body, "5. Confirm Gallery Pattern Deletion")

        disable_warning_var = tk.BooleanVar(value=not pending["confirm_pattern_delete"])

        def on_disable_warning_change():
            pending["confirm_pattern_delete"] = not disable_warning_var.get()

        LightCheckbox(confirm_card.body, "Disable warning when deleting patterns in gallery.",
                      disable_warning_var, command=on_disable_warning_change, bg=FRONT_BG).pack(anchor="w")

        # ------------------------------------------------------------------
        # 6. Download resources
        # ------------------------------------------------------------------
        download_card = section_card()
        section_heading(download_card.body, "6. Download Resources",
                         "Including\n\n"
                         "- ffmpeg + ffprobe\n"
                         "- BASS audio engine\n"
                         "- mpv video playback\n"
                         "- waifu2x")

        tk.Label(download_card.body, text="They are required to use certain tools.",
                 bg=FRONT_BG, fg=FRONT_TEXT_MUTED, font=("Segoe UI", 10)).pack(anchor="w", pady=(0, 10))

        download_btn = _make_ghost_button(download_card.body, "Install Automatically",
                                           lambda: do_install_resources())
        download_btn.pack(anchor="w")
        resource_status = tk.StringVar(value="")
        resource_status_label = tk.Label(download_card.body, textvariable=resource_status,
                                        bg=FRONT_BG, fg=FRONT_TEXT_MUTED,
                                        font=("Segoe UI", 10), wraplength=490, justify="left")

        def update_resource_status(message, fraction):
            if not resource_status_label.winfo_exists():
                return
            resource_status.set(message)
            if not resource_status_label.winfo_manager():
                resource_status_label.pack(anchor="w", pady=(8, 0))
                download_card.redraw()

        def do_install_resources():
            original_text = "Install Automatically"

            # Checked independently — audio_tools_fully_available() only
            # says "is anything missing", not *which* binary, so a system
            # with ffmpeg but no ffprobe (or vice versa) needs to still
            # trigger an install that fetches just the missing one, not
            # get short-circuited by treating the pair as one unit.
            need_ffmpeg_bin = not logic.ffmpeg_available()
            need_ffprobe_bin = not logic.ffprobe_available()
            need_mpv = not logic.mpv_available()
            need_bass = not logic.bass_available()
            need_waifu2x = not logic.waifu2x_available()
            if not need_ffmpeg_bin and not need_ffprobe_bin and not need_mpv and not need_bass and not need_waifu2x:
                _show_alert(win, "Download resources",
                            "ffmpeg, ffprobe, BASS, mpv and waifu2x are already installed.")
                return

            download_btn.configure(state="disabled", text="Installing...")
            update_resource_status("Starting resource installation...", None)
            download_card.redraw()

            def work(cancel_event):
                errors = []
                installed = []
                if (need_ffmpeg_bin or need_ffprobe_bin) and not cancel_event.is_set():
                    logic.report_job_status("Installing FFmpeg + ffprobe...")
                    try:
                        logic.install_ffmpeg_suite_bundled(need_ffmpeg_bin, need_ffprobe_bin)
                        names = [n for need, n in ((need_ffmpeg_bin, "ffmpeg"), (need_ffprobe_bin, "ffprobe")) if need]
                        installed.append(" + ".join(names))
                    except Exception as e:
                        errors.append(f"FFmpeg: {e}")
                if need_bass and not cancel_event.is_set():
                    logic.report_job_status("Installing BASS audio engine...")
                    try:
                        logic.install_bass_bundled()
                        installed.append("BASS")
                    except Exception as e:
                        errors.append(f"BASS: {e}")
                if need_mpv and not cancel_event.is_set():
                    logic.report_job_status("Installing mpv video playback...")
                    try:
                        logic.install_mpv_bundled()
                        installed.append("mpv")
                    except Exception as e:
                        errors.append(f"mpv: {e}")
                if need_waifu2x and not cancel_event.is_set():
                    logic.report_job_status("Installing waifu2x...")
                    try:
                        logic.install_waifu2x_bundled()
                        installed.append("waifu2x")
                    except Exception as e:
                        errors.append(f"waifu2x: {e}")
                return installed, errors

            def reset_button():
                if download_btn.winfo_exists():
                    download_btn.configure(state="normal", text=original_text)
                    resource_status.set("")
                    resource_status_label.pack_forget()
                    download_card.redraw()

            def on_success(result):
                installed, errors = result
                reset_button()
                if win.winfo_exists():
                    if errors:
                        _show_alert(win, "Download resources", "\n\n".join(errors))
                    else:
                        _show_alert(win, "Download resources", f"{' and '.join(installed)} installed successfully.")

            def on_error(err_msg):
                reset_button()
                if win.winfo_exists():
                    _show_alert(win, "Download resources", err_msg)

            self.run_cancellable_job(
                "Installing ffmpeg + ffprobe, BASS, mpv and waifu2x (may take a few minutes)... Please wait...",
                work, on_success=on_success, on_error=on_error, on_cancel=reset_button,
                cancelled_toast="Installation Cancelled!",
                on_progress=update_resource_status,
            )

        # ------------------------------------------------------------------
        # Apply / Restart
        # ------------------------------------------------------------------
        def has_unsaved_changes():
            return (pending["folder"] != (self.osu_songs_folder or "")
                    or pending["index_mode"] != self.song_index_mode
                    or pending["confirm_pattern_delete"] != self.confirm_pattern_delete
                    or pending["live_sync"] != self.live_sync_enabled
                    or pending["metadata_display"] != self.metadata_display_mode)

        def do_apply():
            changed_folder = pending["folder"] != (self.osu_songs_folder or "")
            mode_changed = pending["index_mode"] != self.song_index_mode
            if mode_changed:
                self.song_index_mode = pending["index_mode"]
                save_song_index_mode(pending["index_mode"])
            if changed_folder and pending["folder"]:
                self.osu_songs_folder = pending["folder"]
                save_osu_folder_config(pending["folder"])
                self.song_index = []
                self._indexed_once = False
                self._indexed_full = False
                self._previously_indexed_full = self._check_previously_indexed_full()
                self._start_indexing_per_mode()
            elif mode_changed and not self._indexed_once and not self._indexing:
                # Folder didn't change, but the mode did — if there's no
                # index built yet, kick one off now to match the newly
                # selected mode instead of waiting for some other trigger.
                self._start_indexing_per_mode()
            self._refresh_manual_index_button()
            if pending["confirm_pattern_delete"] != self.confirm_pattern_delete:
                self.confirm_pattern_delete = pending["confirm_pattern_delete"]
                save_confirm_pattern_delete(pending["confirm_pattern_delete"])
            if pending["live_sync"] != self.live_sync_enabled:
                self._set_live_sync_enabled(pending["live_sync"])
            if pending["metadata_display"] != self.metadata_display_mode:
                self.set_metadata_display_mode(pending["metadata_display"])

        def apply_and_notify():
            do_apply()
            show_toast(win, "Settings Applied")

        def do_restart():
            if not _ask_yesno(win,
                "Restart to apply",
                "This will save your settings and restart the app. Continue?",
            ):
                return
            do_apply()
            self.destroy()
            _relaunch_process()

        def on_close():
            # Guards against duplicate confirmation dialogs if the close
            # button gets clicked again while the first one is still up —
            # without this, repeated clicks could queue up multiple
            # WM_DELETE_WINDOW events before the first dialog's own grab
            # fully engages, spawning several stacked prompts.
            if getattr(win, "_closing", False):
                return
            win._closing = True
            try:
                if has_unsaved_changes():
                    resp = _ask_yesnocancel(win,
                        "Unsaved changes",
                        "You have unsaved settings changes. Save before closing?",
                    )
                    if resp is None:
                        return  # Cancel — stay open
                    if resp:
                        do_apply()
                win.destroy()
            finally:
                win._closing = False

        def do_check_for_update():
            check_update_btn.configure(state="disabled", text="Checking...")

            def done(result):
                if not check_update_btn.winfo_exists():
                    return
                check_update_btn.configure(state="normal", text="Check for Update")
                if result is None:
                    _show_alert(win,
                        "Check for Update",
                        "Could not check for updates. Check your internet connection and try again.",
                    )
                elif result["is_newer"]:
                    self._offer_update_install(result)
                else:
                    _show_alert(win, "Check for Update", f"You're up to date (v{APP_VERSION}).")

            self._check_for_update_async(done)

        check_update_btn = _make_ghost_button(btn_row, "Check for Update", do_check_for_update)
        check_update_btn.pack(side="left")
        _make_accent_button(btn_row, "Apply", apply_and_notify).pack(side="right")
        _make_ghost_button(btn_row, "Restart", do_restart).pack(side="right", padx=(0, 8))

        # Match the main window's current height with a small margin;
        # overflowing cards scroll independently of the fixed footer.
        win.update_idletasks()
        _position_over_window(win, self, width=580, height=settings_height())

        def sync_settings_height(event):
            if event.widget is self and win.winfo_exists():
                target_h = settings_height()
                if win.winfo_height() != target_h:
                    win.geometry(f"580x{target_h}")

        resize_binding = self.bind("<Configure>", sync_settings_height, add="+")

        def cleanup_resize_binding(event):
            if event.widget is win:
                self.unbind("<Configure>", resize_binding)

        win.bind("<Destroy>", cleanup_resize_binding, add="+")

        win.protocol("WM_DELETE_WINDOW", on_close)
        win.bind("<Escape>", lambda e: on_close())
        win.transient(self)
        win.deiconify()
        win.lift()
        win.focus_force()
        win.grab_set()
        self._settings_win = win

    # ------------------------------------------------------------------
    # First-time setup
    # ------------------------------------------------------------------
    def _maybe_show_first_time_setup(self):
        if not load_first_run_done():
            self.open_first_time_setup()

    def open_first_time_setup(self):
        existing = getattr(self, "_first_time_win", None)
        if existing is not None and existing.winfo_exists():
            existing.lift()
            existing.focus_force()
            return
        from ui.scrolling import make_scrollable_toplevel_body
        from ui.widgets import (
            InfoIcon,
            RoundedCard,
            LightRadiobutton,
            _make_light_entry,
            _make_accent_button,
            _make_ghost_button,
        )
        from ui.notifications import show_toast
        from ui.dialogs import _show_alert
        from ui.theme import FRONT_BG, FRONT_TEXT, FRONT_TEXT_MUTED

        win = tk.Toplevel(self)
        # Stay hidden until every section is built and the window is
        # positioned — otherwise the WM maps it at a default spot/size
        # first, so it visibly flashes there and reflows as the cards are
        # added ("ghost window"). Shown via deiconify() at the very end.
        win.withdraw()
        win.title("First time setup")
        win.configure(bg=FRONT_BG)
        win.resizable(False, False)

        pending = {"folder": self.osu_songs_folder or "",
                   "metadata_display": self.metadata_display_mode}

        body = make_scrollable_toplevel_body(win, bg=FRONT_BG)
        body.configure(padding=20)

        tk.Label(body, text="First time setup", bg=FRONT_BG, fg=FRONT_TEXT,
                 font=("Segoe UI", 20, "bold")).pack(anchor="w", pady=(0, 16))

        def section_card():
            card = RoundedCard(body, flat=True)
            card.pack(fill="x", pady=(0, 16))
            return card

        def section_heading(parent, text, info_text=None):
            row = tk.Frame(parent, bg=FRONT_BG)
            row.pack(fill="x", anchor="w", pady=(0, 10))
            tk.Label(row, text=text, bg=FRONT_BG, fg=FRONT_TEXT,
                     font=("Segoe UI", 14, "bold")).pack(side="left")
            if info_text:
                icon = InfoIcon(row, info_text)
                icon.configure(bg=FRONT_BG)
                icon.pack(side="left", padx=(6, 0))

        # ------------------------------------------------------------------
        # 1. Choose your osu! Songs folder
        # ------------------------------------------------------------------
        folder_card = section_card()
        section_heading(folder_card.body, "1. Choose your osu! Songs folder")

        folder_row = tk.Frame(folder_card.body, bg=FRONT_BG)
        folder_row.pack(fill="x")
        folder_var = tk.StringVar(value=pending["folder"])
        folder_entry = _make_light_entry(folder_row, textvariable=folder_var, bg=FRONT_BG)
        folder_entry.pack(side="left", fill="x", expand=True, padx=(0, 8), ipady=4)

        set_btn = _make_accent_button(folder_row, "Set", lambda: None)
        set_btn.configure(state="disabled")

        status_var = tk.StringVar()
        status_label = tk.Label(folder_card.body, textvariable=status_var, bg=FRONT_BG,
                                 fg=FRONT_TEXT_MUTED, wraplength=490, justify="left",
                                 font=("Segoe UI", 10))

        def refresh_status():
            if pending["folder"] and os.path.isdir(pending["folder"]):
                status_var.set(f"osu! Songs folder has been set to {pending['folder']}")
                status_label.pack(anchor="w", pady=(10, 0))
            else:
                status_var.set("")
                status_label.pack_forget()
            folder_card.redraw()

        def do_set():
            path = folder_var.get().strip()
            if not is_valid_osu_songs_folder(path):
                _show_alert(win,
                    "Invalid folder",
                    "That doesn't look like an osu! Songs folder — the path must "
                    "end in \"osu!\\Songs\" (e.g. C:\\osu!\\Songs). Pick the actual "
                    "Songs folder inside your osu! install.",
                )
                return
            pending["folder"] = path
            refresh_status()
            set_btn.configure(state="disabled")

        set_btn.configure(command=do_set)

        def browse():
            chosen = filedialog.askdirectory(title="Select your osu! Songs folder",
                                              initialdir=folder_var.get() or None)
            if chosen:
                folder_var.set(chosen)
                set_btn.configure(state="normal")

        _make_ghost_button(folder_row, "Browse", browse).pack(side="left", padx=(0, 8))
        set_btn.pack(side="left")

        # Typing directly in the field should also re-enable Set, in case
        # someone pastes/edits a path instead of using Browse.
        folder_var.trace_add("write", lambda *a: set_btn.configure(state="normal"))

        refresh_status()

        # ------------------------------------------------------------------
        # 2. Metadata Display Preferences
        # ------------------------------------------------------------------
        meta_display_card = section_card()
        section_heading(meta_display_card.body, "2. Metadata Display Preferences",
                         "Sets the default form artist and title are shown in\n"
                         "for Now Playing and search results. The \"あ\" title-bar\n"
                         "button still toggles it live per-session.")

        meta_display_var = tk.StringVar(value=pending["metadata_display"])

        def on_meta_display_change():
            pending["metadata_display"] = meta_display_var.get()

        LightRadiobutton(meta_display_card.body, "Unicode", meta_display_var, "unicode",
                          command=on_meta_display_change, bg=FRONT_BG).pack(anchor="w", pady=3)
        LightRadiobutton(meta_display_card.body, "Romanised", meta_display_var, "romanised",
                          command=on_meta_display_change, bg=FRONT_BG).pack(anchor="w", pady=3)

        # ------------------------------------------------------------------
        # 3. Download extra resources
        # ------------------------------------------------------------------
        download_card = section_card()
        section_heading(download_card.body, "3. Download Extra Resources",
                         "Including:\n\n"
                         "- ffmpeg + ffprobe\n"
                         "- BASS audio engine\n"
                         "- mpv video playback\n"
                         "- waifu2x")

        tk.Label(download_card.body, text="These are required to run certain features in this tool. "
                                           "You can install them now or later in Settings.",
                 bg=FRONT_BG, fg=FRONT_TEXT_MUTED, wraplength=490, justify="left",
                 font=("Segoe UI", 10)).pack(anchor="w", pady=(0, 10))

        download_btn = _make_ghost_button(download_card.body, "Install Automatically",
                                           lambda: do_install_resources())
        download_btn.pack(anchor="w")
        resource_status = tk.StringVar(value="")
        resource_status_label = tk.Label(download_card.body, textvariable=resource_status,
                                        bg=FRONT_BG, fg=FRONT_TEXT_MUTED,
                                        font=("Segoe UI", 10), wraplength=490, justify="left")

        def update_resource_status(message, fraction):
            if not resource_status_label.winfo_exists():
                return
            resource_status.set(message)
            if not resource_status_label.winfo_manager():
                resource_status_label.pack(anchor="w", pady=(8, 0))
                download_card.redraw()

        def do_install_resources():
            original_text = "Install Automatically"

            # Checked independently — audio_tools_fully_available() only
            # says "is anything missing", not *which* binary, so a system
            # with ffmpeg but no ffprobe (or vice versa) needs to still
            # trigger an install that fetches just the missing one, not
            # get short-circuited by treating the pair as one unit.
            need_ffmpeg_bin = not logic.ffmpeg_available()
            need_ffprobe_bin = not logic.ffprobe_available()
            need_mpv = not logic.mpv_available()
            need_bass = not logic.bass_available()
            need_waifu2x = not logic.waifu2x_available()
            if not need_ffmpeg_bin and not need_ffprobe_bin and not need_mpv and not need_bass and not need_waifu2x:
                _show_alert(win, "Download resources",
                            "ffmpeg, ffprobe, BASS, mpv and waifu2x are already installed.")
                return

            download_btn.configure(state="disabled", text="Installing...")
            update_resource_status("Starting resource installation...", None)
            download_card.redraw()

            def work(cancel_event):
                errors = []
                installed = []
                if (need_ffmpeg_bin or need_ffprobe_bin) and not cancel_event.is_set():
                    logic.report_job_status("Installing FFmpeg + ffprobe...")
                    try:
                        logic.install_ffmpeg_suite_bundled(need_ffmpeg_bin, need_ffprobe_bin)
                        names = [n for need, n in ((need_ffmpeg_bin, "ffmpeg"), (need_ffprobe_bin, "ffprobe")) if need]
                        installed.append(" + ".join(names))
                    except Exception as e:
                        errors.append(f"FFmpeg: {e}")
                if need_bass and not cancel_event.is_set():
                    logic.report_job_status("Installing BASS audio engine...")
                    try:
                        logic.install_bass_bundled()
                        installed.append("BASS")
                    except Exception as e:
                        errors.append(f"BASS: {e}")
                if need_mpv and not cancel_event.is_set():
                    logic.report_job_status("Installing mpv video playback...")
                    try:
                        logic.install_mpv_bundled()
                        installed.append("mpv")
                    except Exception as e:
                        errors.append(f"mpv: {e}")
                if need_waifu2x and not cancel_event.is_set():
                    logic.report_job_status("Installing waifu2x...")
                    try:
                        logic.install_waifu2x_bundled()
                        installed.append("waifu2x")
                    except Exception as e:
                        errors.append(f"waifu2x: {e}")
                return installed, errors

            def reset_button():
                if download_btn.winfo_exists():
                    download_btn.configure(state="normal", text=original_text)
                    resource_status.set("")
                    resource_status_label.pack_forget()
                    download_card.redraw()

            def on_success(result):
                installed, errors = result
                reset_button()
                if win.winfo_exists():
                    if errors:
                        _show_alert(win, "Download resources", "\n\n".join(errors))
                    else:
                        _show_alert(win, "Download resources", f"{' and '.join(installed)} installed successfully.")

            def on_error(err_msg):
                reset_button()
                if win.winfo_exists():
                    _show_alert(win, "Download resources", err_msg)

            self.run_cancellable_job(
                "Installing ffmpeg + ffprobe, BASS, mpv and waifu2x (may take a few minutes)... Please wait...",
                work, on_success=on_success, on_error=on_error, on_cancel=reset_button,
                cancelled_toast="Installation Cancelled!",
                on_progress=update_resource_status,
            )

        # ------------------------------------------------------------------
        # All set!
        # ------------------------------------------------------------------
        def do_all_set():
            if not is_valid_osu_songs_folder(pending["folder"]):
                _show_alert(win,
                    "osu! Songs folder not set",
                    "You must set osu! Songs folder before proceeding.",
                )
                return
            if pending["folder"] != (self.osu_songs_folder or ""):
                self.osu_songs_folder = pending["folder"]
                save_osu_folder_config(pending["folder"])
                self.song_index = []
                self._indexed_once = False
                self._indexed_full = False
                self._previously_indexed_full = self._check_previously_indexed_full()
                self._start_indexing_per_mode()
                self._refresh_manual_index_button()
            if pending["metadata_display"] != self.metadata_display_mode:
                self.set_metadata_display_mode(pending["metadata_display"])
            save_first_run_done()
            win.destroy()
            self._first_time_win = None
            show_toast(self, "Settings saved!")

        _make_accent_button(body, "All set!", do_all_set,
                             font=("Segoe UI", 12, "bold"), padx=28, pady=11).pack(anchor="center", pady=(4, 0))

        win.update_idletasks()
        target_h = min(body.winfo_reqheight() + 16, win.winfo_screenheight() - 80)
        _position_over_window(win, self, width=600, height=target_h)

        win.transient(self)
        win.deiconify()
        win.lift()
        win.focus_force()
        win.grab_set()
        self._first_time_win = win
