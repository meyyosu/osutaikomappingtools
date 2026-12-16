"""File ops logic and helpers."""

from __future__ import annotations

import os



def _replace_locked_safe(tmp_path: str, dest_path: str):
    """`os.replace(tmp_path, dest_path)`, but turns a `PermissionError`
    (Windows: WinError 5 "Access is denied") into a clear, actionable
    message instead of a raw OS error. This specific failure means
    `dest_path` is currently open in another program — almost always osu!
    itself, since simply having a map open or selected in song select
    keeps its audio file locked for preview playback — rather than any
    real problem with the encode/silence-add that already succeeded into
    `tmp_path`. Cleans up `tmp_path` on failure so a failed replace
    doesn't leave a stray `.tmp_*` file behind in the song folder."""
    try:
        os.replace(tmp_path, dest_path)
    except PermissionError as e:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)
        raise RuntimeError(
            f"Couldn't replace {os.path.basename(dest_path)} — it's open in "
            "another program (most likely osu! itself, if this map is open "
            "or selected in song select, or another media player/editor). "
            "Close whatever has it open and try again."
        ) from e


def _remove_locked_safe(path: str):
    """`os.remove(path)`, with the same PermissionError -> clear-message
    treatment as `_replace_locked_safe` — used where a follow-up delete of
    the *old* file (after a rename to a new filename) can hit the same
    "still open in osu!" lock."""
    try:
        os.remove(path)
    except PermissionError as e:
        raise RuntimeError(
            f"Couldn't remove {os.path.basename(path)} — it's open in "
            "another program (most likely osu! itself, if this map is open "
            "or selected in song select, or another media player/editor). "
            "Close whatever has it open and try again."
        ) from e


def _unique_dest_filename(folder: str, filename: str) -> str:
    """Appends " (2)", " (3)", ... before the extension until `filename`
    doesn't already exist in `folder` — used so importing an externally
    browsed file never silently clobbers an unrelated same-named file
    already sitting in the map folder."""
    base, ext = os.path.splitext(filename)
    candidate = filename
    n = 2
    while os.path.exists(os.path.join(folder, candidate)):
        candidate = f"{base} ({n}){ext}"
        n += 1
    return candidate


def safe_rename(src: str, dst: str):
    """os.rename, but safe for a rename that only changes capitalisation.
    On Windows (and any case-insensitive filesystem), renaming a file to a
    name that differs only by case fails directly — the OS considers src
    and dst the same file already existing — so this renames through a
    temporary intermediate name first when that's the situation."""
    if os.path.abspath(src) == os.path.abspath(dst):
        return  # nothing to do
    if os.path.normcase(os.path.abspath(src)) == os.path.normcase(os.path.abspath(dst)):
        # Case-only difference: two-step rename via a temp name.
        tmp = dst + f".tmp_rename_{os.getpid()}"
        os.rename(src, tmp)
        os.rename(tmp, dst)
    else:
        os.rename(src, dst)
