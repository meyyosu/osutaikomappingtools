"""Song index logic and helpers."""

from __future__ import annotations

import os
from typing import List
import osu_parser



# =============================================================================
# Song Search (searches the whole Songs folder for quick-select)
# =============================================================================
def build_song_index(songs_folder: str) -> List[dict]:
    """Scans every beatmapset folder under `songs_folder`, reading just
    enough of one .osu file per set to support searching (artist, title,
    mapper, tags, background). Can take a few seconds on a large library —
    callers should run this off the main thread."""
    index = []
    if not songs_folder or not os.path.isdir(songs_folder):
        return index

    try:
        entries = sorted(os.listdir(songs_folder))
    except OSError:
        return index

    for name in entries:
        folder_path = os.path.join(songs_folder, name)
        if not os.path.isdir(folder_path):
            continue
        diffs = osu_parser.list_difficulty_files(folder_path)
        if not diffs:
            continue
        meta = osu_parser.read_basic_metadata(os.path.join(folder_path, diffs[0]))
        if not meta:
            continue
        bg_path = None
        if meta.get("BackgroundFile"):
            candidate = os.path.join(folder_path, meta["BackgroundFile"])
            if os.path.exists(candidate):
                bg_path = candidate
        index.append({
            "folder": folder_path,
            "folder_name": name,
            "artist": meta["Artist"],
            "title": meta["Title"],
            "mapper": meta["Mapper"],
            "tags": meta["Tags"],
            "bg_path": bg_path,
        })
    return index


def search_song_index(index: List[dict], query: str, limit: int = 30) -> List[dict]:
    """Case-insensitive substring search across artist/title/mapper/tags/
    folder name. Matches where the query starts the artist or title are
    ranked first, then any other substring match, both alphabetically."""
    q = query.strip().lower()
    if not q:
        return []

    starts, contains = [], []
    for entry in index:
        haystack_start = f"{entry['artist']} {entry['title']}".lower()
        haystack_all = " ".join([
            entry["artist"], entry["title"], entry["mapper"],
            entry["tags"], entry["folder_name"],
        ]).lower()
        if haystack_start.startswith(q) or entry["artist"].lower().startswith(q) \
                or entry["title"].lower().startswith(q):
            starts.append(entry)
        elif q in haystack_all:
            contains.append(entry)

    results = starts + contains
    return results[:limit]
