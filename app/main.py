"""Application entry point and compatibility imports for ``shell/``.

Run ``python main.py`` from this directory. Application behavior is organized
by responsibility in shell/; see shell/README.md for the module map.
"""

import os
import re
import sys
import glob
import json
import shutil
import subprocess
import tempfile
import threading
import time
import webbrowser
import tkinter as tk
from tkinter import ttk, filedialog
from tkinter import font as tkfont
import osu_parser
import tools_logic as logic
from scrollbars import AutoHideScrollbar as _SidebarScrollbar

from shell.app import App
from shell.updates import (
    _relaunch_process,
    _version_tuple,
    check_for_update,
    UpdateCancelled,
    _download_update_asset,
    download_and_apply_update,
)
from shell.constants import (
    APP_TITLE,
    APP_VERSION,
    UPDATE_REPO,
    UPDATE_API_URL,
    UI_BG,
    UI_SOFT,
    UI_SOFT_HOVER,
    UI_BORDER,
    UI_TEXT,
    UI_TEXT_MUTED,
    UI_ACCENT,
    UI_ACCENT_HOVER,
    UI_ACCENT_SOFT,
    SIDEBAR_CATEGORIES,
    SIDEBAR_ITEMS,
)
from shell.helpers import (
    _truncate_to_width,
    _position_over_window,
    _add_tooltip,
)
from shell.config import (
    CONFIG_PATH,
    SONG_INDEX_MODE_CONFIG_PATH,
    CONFIRM_PATTERN_DELETE_CONFIG_PATH,
    LIVE_SYNC_CONFIG_PATH,
    COORD_CONFIG_PATH,
    WINDOW_GEOMETRY_CONFIG_PATH,
    FIRST_RUN_CONFIG_PATH,
    METADATA_AUTOFILL_CONFIG_PATH,
    METADATA_DISPLAY_CONFIG_PATH,
    EARLY_VOLUME_CONFIG_PATH,
    BG_UPSCALE_CONFIG_PATH,
    SONG_INDEX_CACHE_PATH,
    DEFAULT_WINDOW_GEOMETRY,
    _GEOMETRY_RE,
    SONG_INDEX_MODE_OPTIONS,
    VALID_SONG_INDEX_MODES,
    load_osu_folder_config,
    save_osu_folder_config,
    load_song_index_mode,
    save_song_index_mode,
    load_song_index_cache,
    save_song_index_cache,
    load_confirm_pattern_delete,
    save_confirm_pattern_delete,
    load_live_sync_config,
    save_live_sync_config,
    load_metadata_display_mode,
    save_metadata_display_mode,
    load_metadata_autofill_config,
    save_metadata_autofill_config,
    EARLY_VOLUME_DEFAULTS,
    load_early_volume_config,
    save_early_volume_config,
    BG_UPSCALE_DEFAULTS,
    load_bg_upscale_config,
    save_bg_upscale_config,
    load_window_geometry_config,
    save_window_geometry_config,
    load_first_run_done,
    save_first_run_done,
    _coords_to_lists,
    _coords_to_tuples,
    load_coord_config,
    save_coord_config,
    is_valid_osu_songs_folder,
    guess_osu_stable_songs_folder,
)


def main():
    app = App()
    app.mainloop()


if __name__ == "__main__":
    main()
