"""App components for the application shell."""

import os
import tkinter as tk
from .config import (
    guess_osu_stable_songs_folder,
    load_confirm_pattern_delete,
    load_coord_config,
    load_early_volume_config,
    load_live_sync_config,
    load_metadata_autofill_config,
    load_metadata_display_mode,
    load_osu_folder_config,
    load_song_index_mode,
    load_bg_upscale_config,
    load_window_geometry_config,
    save_coord_config,
    save_early_volume_config,
    save_metadata_autofill_config,
    save_bg_upscale_config,
    save_window_geometry_config,
)
from .constants import (
    APP_TITLE,
    APP_VERSION,
)
from .updates import UpdateMixin
from .jobs import JobsMixin
from .chrome import ChromeMixin
from .indexing import IndexingMixin
from .settings import SettingsMixin
from .search import SearchMixin
from .maps import MapSelectionMixin
from .navigation import NavigationMixin


class App(
    UpdateMixin, JobsMixin, ChromeMixin, IndexingMixin, SettingsMixin,
    SearchMixin, MapSelectionMixin, NavigationMixin, tk.Tk,
):
    """Compose the shell responsibilities around one shared Tk application."""

    def __init__(self):
        super().__init__()
        self.title(APP_TITLE)
        self.app_version = APP_VERSION
        # Restores wherever the window was sized/positioned last time it
        # closed (see save_window_geometry_config in _on_close_request);
        # DEFAULT_WINDOW_GEOMETRY only applies on first run or if that
        # file's missing/corrupt.
        self.geometry(load_window_geometry_config())
        self.minsize(900, 550)
        self._set_app_icon()
        self._scale_up_fonts()

        self.osu_songs_folder = load_osu_folder_config() or guess_osu_stable_songs_folder()
        self.song_index_mode = load_song_index_mode()
        self.confirm_pattern_delete = load_confirm_pattern_delete()
        self.finisher_coords, self.note_type_coords = load_coord_config()
        self.current_map_folder = tk.StringVar(value="")
        self.now_selecting_var = tk.StringVar(value="Now Selecting: (no map selected)")
        self._current_map_meta = None
        self.current_diff_filename = None
        self.metadata_display_mode = load_metadata_display_mode()
        self.use_romanised_display = (self.metadata_display_mode == "romanised")
        self.song_index = []          # list of dicts, see build_song_index()
        self._indexing = False
        self._indexed_once = False
        self._indexed_full = False
        self._previously_indexed_full = self._check_previously_indexed_full()
        self._index_cancel_event = None
        self._index_was_cancelled = False
        self.live_sync_enabled = load_live_sync_config()
        self._last_live_sync_key = None
        self.metadata_autofill = load_metadata_autofill_config()
        self.early_volume_settings = load_early_volume_config()
        self.bg_upscale_config = load_bg_upscale_config()

        self._busy_depth = 0
        self._busy_win = None
        self._busy_configure_binding = None
        self._busy_click_binding = None
        self._busy_focusin_binding = None
        self.protocol("WM_DELETE_WINDOW", self._on_close_request)
        self.bind_all("<Button-1>", self._on_global_click_unfocus, add="+")
        # Live search dropdown: one permanent, never-removed handler pair
        # (same reasoning as LightDropdown's global handlers — unbind_all
        # would wipe the co-installed unfocus handler above). Both no-op
        # unless a search dropdown is currently open.
        self.bind_all("<Button-1>", self._search_dd_global_click, add="+")
        self.bind("<Configure>", self._reposition_search_dropdown, add="+")

        self._build_titlebar()
        self._build_body()

        self.frames = {}
        self._build_frames()
        self.show_frame("front")

        if self.osu_songs_folder and os.path.isdir(self.osu_songs_folder):
            self._start_indexing_per_mode()
        self._refresh_manual_index_button()
        self.after(1000, self._poll_live_osu_map)
        self.after(200, self._maybe_show_first_time_setup)
        self.after(1500, self._auto_check_for_update)

    def save_metadata_autofill(self, value: bool):
        self.metadata_autofill = value
        save_metadata_autofill_config(value)

    def save_early_volume_settings(self, settings: dict):
        self.early_volume_settings = settings
        save_early_volume_config(settings)

    def save_bg_upscale_settings(self, settings: dict):
        self.bg_upscale_config = settings
        save_bg_upscale_config(settings)

    def _on_close_request(self):
        """The default WM_DELETE_WINDOW handler is overridden so a running
        background job (see set_busy) can veto the close — otherwise the OS
        title-bar X button (and Alt+F4) could tear down the window mid-
        ffmpeg-encode, e.g. while "Add silence" or the taiko video resizer
        is still writing an output file."""
        if self._busy_depth > 0:
            return
        save_window_geometry_config(self.geometry())
        self.destroy()

    def update_finisher_coords(self, coords: dict):
        self.finisher_coords = coords
        save_coord_config(self.finisher_coords, self.note_type_coords)

    def update_note_type_coords(self, coords: dict):
        self.note_type_coords = coords
        save_coord_config(self.finisher_coords, self.note_type_coords)
