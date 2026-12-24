"""Config components for the application shell."""

import os
import re
import json
import tools_logic as logic
CONFIG_PATH = os.path.join(os.path.expanduser("~"), ".osu_taiko_helper_config.txt")
SONG_INDEX_MODE_CONFIG_PATH = os.path.join(os.path.expanduser("~"), ".osu_taiko_helper_indexmode.txt")
CONFIRM_PATTERN_DELETE_CONFIG_PATH = os.path.join(os.path.expanduser("~"), ".osu_taiko_helper_confirmdelete.txt")
LIVE_SYNC_CONFIG_PATH = os.path.join(os.path.expanduser("~"), ".osu_taiko_helper_livesync.txt")
COORD_CONFIG_PATH = os.path.join(os.path.expanduser("~"), ".osu_taiko_helper_coords.json")
WINDOW_GEOMETRY_CONFIG_PATH = os.path.join(os.path.expanduser("~"), ".osu_taiko_helper_geometry.txt")
FIRST_RUN_CONFIG_PATH = os.path.join(os.path.expanduser("~"), ".osu_taiko_helper_firstrun.txt")
METADATA_AUTOFILL_CONFIG_PATH = os.path.join(os.path.expanduser("~"), ".osu_taiko_helper_metadata_autofill.txt")
METADATA_DISPLAY_CONFIG_PATH = os.path.join(os.path.expanduser("~"), ".osu_taiko_helper_metadata_display.txt")
EARLY_VOLUME_CONFIG_PATH = os.path.join(os.path.expanduser("~"), ".osu_taiko_helper_early_volume.json")
BG_UPSCALE_CONFIG_PATH = os.path.join(os.path.expanduser("~"), ".osu_taiko_helper_upscale_bg.json")
_LEGACY_WAIFU2X_CONFIG_PATH = os.path.join(os.path.expanduser("~"), ".osu_taiko_helper_waifu2x.json")
SONG_INDEX_CACHE_PATH = os.path.join(os.path.expanduser("~"), ".osu_taiko_helper_songindex_cache.json")


# Explicit position (not just size) — leaving this to the window manager's
# default centering risked the bottom of a 950px-tall window running under
# the taskbar on common 1080p-and-smaller displays. Opening near the
# top-left instead keeps the whole window, including its bottom edge,
# clear of the taskbar. Used whenever there's no saved geometry yet (first
# run) or the saved value doesn't parse.
DEFAULT_WINDOW_GEOMETRY = "1500x950+50+20"


# Each coordinate is a +/- delimiter (Tk's own "from this edge" convention)
# optionally followed by a literal minus sign for a genuinely negative
# absolute position — confirmed for real on a multi-monitor setup where a
# window sitting on a monitor to the left of the primary saved as
# "...+-1960+19" (delimiter "+", value "-1960"), which a naive
# single-sign-per-coordinate regex rejected as invalid, silently falling
# back to the default every single launch.
_GEOMETRY_RE = re.compile(r"^\d+x\d+[+-]-?\d+[+-]-?\d+$")
SONG_INDEX_MODE_OPTIONS = [
    ("manual", "Manual Index"),
    ("partial", "Partial Index"),
    ("full", "Full Index"),
]
VALID_SONG_INDEX_MODES = tuple(m for m, _label in SONG_INDEX_MODE_OPTIONS)


def load_osu_folder_config() -> str:
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return ""


def save_osu_folder_config(path: str):
    try:
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            f.write(path)
    except OSError:
        pass


def load_song_index_mode() -> str:
    try:
        with open(SONG_INDEX_MODE_CONFIG_PATH, "r", encoding="utf-8") as f:
            mode = f.read().strip()
            return mode if mode in VALID_SONG_INDEX_MODES else "partial"
    except OSError:
        return "partial"


def save_song_index_mode(mode: str):
    try:
        with open(SONG_INDEX_MODE_CONFIG_PATH, "w", encoding="utf-8") as f:
            f.write(mode)
    except OSError:
        pass


def load_song_index_cache() -> dict:
    """Returns {"songs_folder": str, "entries": {mapset_folder_name: {"mtime": float,
    "meta": dict|None}}, "indexed_full": bool} — `meta` is whatever
    read_basic_metadata() returned for that mapset's taiko diff, or None if
    the folder has no taiko diff at all (cached too, so a non-taiko mapset
    isn't re-scanned every launch either). `indexed_full` records whether a
    full-library index (as opposed to just the 100 most recent mapsets) was
    successfully completed against `songs_folder` — see build_song_index and
    App._check_previously_indexed_full, which uses it so Partial Index mode
    doesn't keep offering "Index Full Library" every launch once that's
    already been done and cached. Falls back to an empty cache (nothing
    reused, same as before this cache existed) on any missing/corrupt file
    rather than raising."""
    try:
        with open(SONG_INDEX_CACHE_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict) and isinstance(data.get("entries"), dict):
            return {
                "songs_folder": data.get("songs_folder", ""),
                "entries": data["entries"],
                "indexed_full": bool(data.get("indexed_full", False)),
            }
    except (OSError, ValueError, json.JSONDecodeError, TypeError):
        pass
    return {"songs_folder": "", "entries": {}, "indexed_full": False}


def save_song_index_cache(songs_folder: str, entries: dict, indexed_full: bool = False):
    try:
        with open(SONG_INDEX_CACHE_PATH, "w", encoding="utf-8") as f:
            json.dump({"songs_folder": songs_folder, "entries": entries,
                       "indexed_full": indexed_full}, f)
    except OSError:
        pass


def load_confirm_pattern_delete() -> bool:
    try:
        with open(CONFIRM_PATTERN_DELETE_CONFIG_PATH, "r", encoding="utf-8") as f:
            return f.read().strip() != "0"
    except OSError:
        return True


def save_confirm_pattern_delete(value: bool):
    try:
        with open(CONFIRM_PATTERN_DELETE_CONFIG_PATH, "w", encoding="utf-8") as f:
            f.write("1" if value else "0")
    except OSError:
        pass


def load_live_sync_config() -> bool:
    try:
        with open(LIVE_SYNC_CONFIG_PATH, "r", encoding="utf-8") as f:
            return f.read().strip() != "0"
    except OSError:
        return True


def save_live_sync_config(value: bool):
    try:
        with open(LIVE_SYNC_CONFIG_PATH, "w", encoding="utf-8") as f:
            f.write("1" if value else "0")
    except OSError:
        pass


def load_metadata_display_mode() -> str:
    """Returns "unicode" or "romanised" — the default form artist/title
    fields are shown in throughout the app (Now Playing label, search
    results). Defaults to "unicode"."""
    try:
        with open(METADATA_DISPLAY_CONFIG_PATH, "r", encoding="utf-8") as f:
            return "romanised" if f.read().strip() == "romanised" else "unicode"
    except OSError:
        return "unicode"


def save_metadata_display_mode(value: str):
    try:
        with open(METADATA_DISPLAY_CONFIG_PATH, "w", encoding="utf-8") as f:
            f.write("romanised" if value == "romanised" else "unicode")
    except OSError:
        pass


def load_metadata_autofill_config() -> bool:
    try:
        with open(METADATA_AUTOFILL_CONFIG_PATH, "r", encoding="utf-8") as f:
            return f.read().strip() != "0"
    except OSError:
        return True


def save_metadata_autofill_config(value: bool):
    try:
        with open(METADATA_AUTOFILL_CONFIG_PATH, "w", encoding="utf-8") as f:
            f.write("1" if value else "0")
    except OSError:
        pass
EARLY_VOLUME_DEFAULTS = {
    "volume_threshold": "10%", "early_threshold": "15ms",
    "section_only": False, "from": "", "to": "",
}


def load_early_volume_config() -> dict:
    settings = dict(EARLY_VOLUME_DEFAULTS)
    try:
        with open(EARLY_VOLUME_CONFIG_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            settings.update({k: data[k] for k in EARLY_VOLUME_DEFAULTS if k in data})
    except (OSError, ValueError, json.JSONDecodeError, TypeError):
        pass
    return settings


def save_early_volume_config(settings: dict):
    try:
        with open(EARLY_VOLUME_CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump({k: settings[k] for k in EARLY_VOLUME_DEFAULTS if k in settings}, f)
    except OSError:
        pass


BG_UPSCALE_DEFAULTS = {
    "model": logic.REALESRGAN_DEFAULT_MODEL,
    "scale": "RC compliance",
    "format": "jpg",
}


def load_bg_upscale_config() -> dict:
    settings = dict(BG_UPSCALE_DEFAULTS)
    path = BG_UPSCALE_CONFIG_PATH if os.path.isfile(BG_UPSCALE_CONFIG_PATH) else _LEGACY_WAIFU2X_CONFIG_PATH
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return settings
    if not isinstance(data, dict):
        return settings

    model = data.get("model")
    if model == "UpConv7 Photo":
        model = "General / Photo"
    if model in logic.REALESRGAN_MODEL_OPTIONS:
        settings["model"] = model
    if data.get("scale") in logic.REALESRGAN_SCALE_OPTIONS:
        settings["scale"] = data["scale"]
    if data.get("format") in logic.REALESRGAN_FORMAT_OPTIONS:
        settings["format"] = data["format"]
    return settings


def save_bg_upscale_config(settings: dict):
    try:
        with open(BG_UPSCALE_CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump({k: settings[k] for k in BG_UPSCALE_DEFAULTS if k in settings}, f)
    except OSError:
        pass


def load_window_geometry_config() -> str:
    try:
        with open(WINDOW_GEOMETRY_CONFIG_PATH, "r", encoding="utf-8") as f:
            geometry = f.read().strip()
    except OSError:
        return DEFAULT_WINDOW_GEOMETRY
    return geometry if _GEOMETRY_RE.match(geometry) else DEFAULT_WINDOW_GEOMETRY


def save_window_geometry_config(geometry: str):
    try:
        with open(WINDOW_GEOMETRY_CONFIG_PATH, "w", encoding="utf-8") as f:
            f.write(geometry)
    except OSError:
        pass


def load_first_run_done() -> bool:
    try:
        with open(FIRST_RUN_CONFIG_PATH, "r", encoding="utf-8") as f:
            return f.read().strip() == "1"
    except OSError:
        return False


def save_first_run_done():
    try:
        with open(FIRST_RUN_CONFIG_PATH, "w", encoding="utf-8") as f:
            f.write("1")
    except OSError:
        pass


def _coords_to_lists(coords: dict) -> dict:
    return {k: list(v) for k, v in coords.items()}


def _coords_to_tuples(coords: dict) -> dict:
    return {k: tuple(v) for k, v in coords.items()}


def load_coord_config() -> "tuple[dict, dict]":
    """Returns (finisher_coords, note_type_coords), falling back to the
    defaults (matching the reference images) for anything missing or if
    the config file doesn't exist / is corrupt."""
    finisher_coords = dict(logic.DEFAULT_FINISHER_COORDS)
    note_type_coords = dict(logic.DEFAULT_NOTE_TYPE_COORDS)
    try:
        with open(COORD_CONFIG_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data.get("finisher_coords"), dict):
            finisher_coords.update(_coords_to_tuples(data["finisher_coords"]))
        if isinstance(data.get("note_type_coords"), dict):
            note_type_coords.update(_coords_to_tuples(data["note_type_coords"]))
    except (OSError, ValueError, json.JSONDecodeError, TypeError):
        pass
    return finisher_coords, note_type_coords


def save_coord_config(finisher_coords: dict, note_type_coords: dict):
    try:
        with open(COORD_CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump({
                "finisher_coords": _coords_to_lists(finisher_coords),
                "note_type_coords": _coords_to_lists(note_type_coords),
            }, f)
    except OSError:
        pass


def is_valid_osu_songs_folder(path: str) -> bool:
    """The folder must actually be an osu! Songs folder — i.e. the path's
    last two components must be "osu!" then "Songs" (case-insensitive),
    not just any directory the user happens to point at."""
    if not path or not os.path.isdir(path):
        return False
    normalized = os.path.normpath(path)
    parts = normalized.split(os.sep)
    if len(parts) < 2:
        return False
    return parts[-1].lower() == "songs" and parts[-2].lower() == "osu!"


def guess_osu_stable_songs_folder() -> str:
    candidates = []
    localappdata = os.environ.get("LOCALAPPDATA", "")
    if localappdata:
        candidates.append(os.path.join(localappdata, "osu!", "Songs"))
    for drive in ["C:\\", "D:\\"]:
        candidates.append(os.path.join(drive, "osu!", "Songs"))
        candidates.append(os.path.join(drive, "Games", "osu!", "Songs"))
    for c in candidates:
        if os.path.isdir(c):
            return c
    return ""
