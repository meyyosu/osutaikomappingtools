"""Maps components for the application shell."""

import os
import sys
import subprocess
import webbrowser
from tkinter import filedialog
import osu_parser
from .config import (
    save_live_sync_config,
    save_metadata_display_mode,
    save_osu_folder_config,
)
from .constants import (
    APP_TITLE,
)


class MapSelectionMixin:
    def set_osu_folder(self):
        from ui.dialogs import _show_alert
        folder = filedialog.askdirectory(title="Select your osu! Songs folder")
        if folder:
            self.osu_songs_folder = folder
            save_osu_folder_config(folder)
            _show_alert(self, APP_TITLE, f"osu! Songs folder set to:\n{folder}")
            # A new folder needs its own fresh index — don't carry over
            # "already fully indexed" from whatever folder was set before.
            self.song_index = []
            self._indexed_once = False
            self._indexed_full = False
            self._previously_indexed_full = self._check_previously_indexed_full()
            self._start_indexing_per_mode()
            self._refresh_manual_index_button()

    def browse_for_map_folder(self):
        """Manually browse for any beatmap folder with the file explorer —
        handy when auto-detection (lightning button) isn't available or
        you want to work on a map that isn't currently open in osu!."""
        from ui.dialogs import _show_alert
        if not self.osu_songs_folder or not os.path.isdir(self.osu_songs_folder):
            _show_alert(self, APP_TITLE, "Set your osu! folder first (the hexagon button).")
            return
        folder = filedialog.askdirectory(
            title="Select a beatmap folder",
            initialdir=self.osu_songs_folder,
        )
        if folder:
            self._select_map_folder(folder)
            if self.live_sync_enabled:
                # Manually picking a map and live-sync fighting back over it
                # a second later (whenever osu!'s own selection next moves)
                # would be surprising — turn it off and tell the user why
                # their choice didn't stick if they don't see this toast.
                self._set_live_sync_enabled(False)
                from ui.notifications import show_toast
                show_toast(self, "Live-sync song select is disable! Visit settings to enable it again",
                           bg="#ff9800", fg="#000000", display_ms=3000)

    def pickup_current_map(self):
        """Tries to auto-detect the beatmap currently open in a running
        osu! stable client by reading its process memory (Windows only,
        best-effort — see osu_memory.py). Falls back to asking the user to
        pick the folder manually if that isn't possible for any reason."""
        from ui.dialogs import _show_alert
        if not self.osu_songs_folder or not os.path.isdir(self.osu_songs_folder):
            _show_alert(self, APP_TITLE, "Set your osu! folder first (the hexagon button).")
            return

        detected = None
        detected_filename = None
        try:
            import osu_memory
            result = osu_memory.get_current_beatmap_folder_and_diff(self.osu_songs_folder)
            if result:
                detected, detected_filename = result
        except Exception:
            detected = None
            detected_filename = None

        if detected:
            self._select_map_folder(detected, diff_filename=detected_filename)
            return

        folder = filedialog.askdirectory(
            title="Select the beatmap folder currently open in osu!"
            " (auto-detect unavailable — see README)",
            initialdir=self.osu_songs_folder,
        )
        if folder:
            self._select_map_folder(folder)

    def _set_live_sync_enabled(self, enabled: bool):
        self.live_sync_enabled = enabled
        save_live_sync_config(self.live_sync_enabled)
        if self.live_sync_enabled:
            # Forces the next poll to treat whatever osu! currently reports
            # as "new" even if it's unchanged since sync was last on, so
            # re-enabling snaps back to osu! immediately instead of waiting
            # for the next actual song-select change.
            self._last_live_sync_key = None

    def _poll_live_osu_map(self):
        """Runs for the app's whole lifetime (not tied to any one tab) so
        the "Now Selecting" label mirrors whichever map/diff is open in a
        running osu! stable client — including scrolling through song
        select — without needing the pickup (↑) button. Only acts when the
        detected map actually changed since the last poll, so it never
        fights a manual browse/search selection unless osu!'s own selection
        moves on."""
        if not self.winfo_exists():
            return
        try:
            if self.live_sync_enabled and self.osu_songs_folder and os.path.isdir(self.osu_songs_folder):
                try:
                    import osu_memory
                    result = osu_memory.get_current_beatmap_folder_and_diff(self.osu_songs_folder)
                except Exception:
                    result = None
                if result and result != self._last_live_sync_key:
                    self._select_map_folder(result[0], diff_filename=result[1])
                    # Commit only after loading succeeds, so a file temporarily
                    # locked/replaced during an osu! save is retried next poll.
                    self._last_live_sync_key = result
        finally:
            # A failed map read or frame refresh must not kill polling forever.
            self.after(1000, self._poll_live_osu_map)

    def _select_map_folder(self, folder, diff_filename=None):
        """diff_filename, if given, is the specific difficulty to show in
        the "Now Selecting" label (e.g. whichever one is actually open in a
        live osu! editor, from pickup_current_map's auto-detect). Falls back
        to the highest-priority difficulty by taiko_diff_sort_key — matching
        the default DiffCheckList/DiffRadioList selection — for callers that
        only know the folder (manual browse, search)."""
        self.current_map_folder.set(folder)
        diffs = osu_parser.list_difficulty_files(folder)
        if diffs:
            chosen = diff_filename if diff_filename in diffs else None
            if chosen is None:
                display_map = osu_parser.get_diff_display_map(folder, diffs)
                ordered_labels = sorted(display_map.keys(), key=osu_parser.taiko_diff_sort_key)
                chosen = display_map[ordered_labels[0]] if ordered_labels else diffs[0]
            bm = osu_parser.Beatmap(os.path.join(folder, chosen))
            self._current_map_meta = bm.get_metadata()
            self.current_diff_filename = chosen
        else:
            self._current_map_meta = None
            self.current_diff_filename = None
        self._refresh_now_selecting_label(folder, diffs)
        for frame in self.frames.values():
            if hasattr(frame, "on_map_changed"):
                frame.on_map_changed()

    def _refresh_now_selecting_label(self, folder, diffs):
        if self._current_map_meta:
            meta = self._current_map_meta
            if self.use_romanised_display:
                artist = meta["RomanisedArtist"] or meta["Artist"]
                title = meta["RomanisedTitle"] or meta["Title"]
            else:
                artist, title = meta["Artist"], meta["Title"]
            label = f"Now Selecting: {artist} - {title}"
            if meta["Version"]:
                label += f" [{meta['Version']}]"
            if meta["Mapper"]:
                label += f" ({meta['Mapper']})"
        else:
            label = f"Now Selecting: {os.path.basename(folder)} (no .osu files found)"
        self.now_selecting_var.set(label)

    def toggle_metadata_display(self):
        """Switches the "Now Selecting" label between original (unicode)
        and romanised metadata for the current map."""
        self.use_romanised_display = not self.use_romanised_display
        self._refresh_metadata_display()

    def set_metadata_display_mode(self, mode: str):
        """Applies (and persists) the default artist/title display form —
        "unicode" or "romanised" — used by the Now Selecting label and the
        search results. Called from Settings and first-time setup."""
        mode = "romanised" if mode == "romanised" else "unicode"
        self.metadata_display_mode = mode
        save_metadata_display_mode(mode)
        self.use_romanised_display = (mode == "romanised")
        self._refresh_metadata_display()

    def _refresh_metadata_display(self):
        """Re-renders anything that shows artist/title text after the
        unicode/romanised preference changes."""
        folder = self.current_map_folder.get()
        if folder:
            diffs = osu_parser.list_difficulty_files(folder)
            self._refresh_now_selecting_label(folder, diffs)
        dd = getattr(self, "_search_dropdown", None)
        if dd is not None and dd.winfo_exists():
            self._update_search_dropdown()

    def open_current_map_folder(self):
        """Opens the currently selected map's folder in the OS file
        explorer — the same "no map selected" message used everywhere
        else in the app if nothing's selected yet."""
        from ui.dialogs import _show_alert
        folder = self.current_map_folder.get()
        if not folder or not os.path.isdir(folder):
            _show_alert(self, "No map selected", "Please select a map first!")
            return
        try:
            if sys.platform == "win32":
                os.startfile(folder)
            elif sys.platform == "darwin":
                subprocess.Popen(["open", folder])
            else:
                subprocess.Popen(["xdg-open", folder])
        except OSError as e:
            _show_alert(self, APP_TITLE, f"Couldn't open the folder:\n{e}")

    def open_beatmap_page(self):
        """Opens the currently selected map's page on the osu! website, if
        it's a submitted map (BeatmapSetID present in the .osu file)."""
        from ui.dialogs import _show_alert
        folder, diffs = self.get_diff_files()
        if not folder or not diffs:
            _show_alert(self, "No map selected", "Please select a map first!")
            return
        bm = osu_parser.Beatmap(os.path.join(folder, diffs[0]))
        set_id = bm.get_beatmapset_id()
        if set_id is None:
            _show_alert(self, APP_TITLE, "This map has no beatmap page — it looks unsubmitted.")
            return
        webbrowser.open(f"https://osu.ppy.sh/beatmapsets/{set_id}")

    # ------------------------------------------------------------------
    def get_diff_files(self):
        folder = self.current_map_folder.get()
        return folder, osu_parser.list_difficulty_files(folder)
