"""Filenames logic and helpers."""

from __future__ import annotations

import os
import re
from typing import List
from osu_parser import Beatmap
from .file_ops import (
    safe_rename,
)



# =============================================================================
# File Name Checker
# =============================================================================
FILENAME_RE = re.compile(r"^(?P<artist>.+?) - (?P<title>.+?) \((?P<mapper>.+?)\) \[(?P<diff>.+?)\]\.osu$")

# Characters Windows will not allow in a file name at all. Since the file on
# disk can never contain these regardless of what the metadata says, we
# strip them before comparing so the checker only reports genuine
# capitalisation mismatches, not "missing" characters Windows itself removed.
WINDOWS_ILLEGAL_CHARS_RE = re.compile(r'[\\/:*?"<>|]')


def _sanitize_for_filename(text: str) -> str:
    return WINDOWS_ILLEGAL_CHARS_RE.sub("", text)


def check_filenames(folder: str, diff_files: List[str]) -> List[dict]:
    """Compares each diff's on-disk filename capitalisation against the
    map's own metadata fields. Returns a list of dicts with any mismatches.
    Characters Windows doesn't allow in file names (e.g. '?', '*', ':') are
    excluded from the comparison — only capitalisation is checked."""
    results = []
    for fname in diff_files:
        bm = Beatmap(os.path.join(folder, fname))
        meta = bm.get_metadata()
        artist = _sanitize_for_filename(meta["RomanisedArtist"] or meta["Artist"])
        title = _sanitize_for_filename(meta["RomanisedTitle"] or meta["Title"])
        mapper = _sanitize_for_filename(meta["Mapper"])
        version = _sanitize_for_filename(meta["Version"])
        expected = f"{artist} - {title} ({mapper}) [{version}].osu"

        m = FILENAME_RE.match(fname)
        issues = []
        if fname != expected:
            if not m:
                issues.append("Filename does not match the expected pattern.")
            else:
                if m.group("artist") != artist:
                    issues.append(f'Artist case mismatch: file has "{m.group("artist")}", map has "{artist}"')
                if m.group("title") != title:
                    issues.append(f'Title case mismatch: file has "{m.group("title")}", map has "{title}"')
                if m.group("mapper") != mapper:
                    issues.append(f'Mapper case mismatch: file has "{m.group("mapper")}", map has "{mapper}"')
                if m.group("diff") != version:
                    issues.append(f'Difficulty name case mismatch: file has "{m.group("diff")}", map has "{version}"')

        results.append({
            "file": fname,
            "expected": expected,
            "ok": len(issues) == 0,
            "issues": issues,
        })
    return results


def apply_filename_fixes(folder: str, diff_files: List[str]) -> int:
    """Renames every mismatched file in `diff_files` to match its own
    metadata's capitalisation. Returns how many files were actually
    renamed."""
    results = check_filenames(folder, diff_files)
    renamed = 0
    for r in results:
        if r["ok"]:
            continue
        src = os.path.join(folder, r["file"])
        dst = os.path.join(folder, r["expected"])
        if os.path.exists(dst) and os.path.normcase(os.path.abspath(src)) != os.path.normcase(os.path.abspath(dst)):
            # A different file already occupies the target name — skip to
            # avoid clobbering it.
            continue
        try:
            safe_rename(src, dst)
            renamed += 1
        except OSError:
            continue
    return renamed
