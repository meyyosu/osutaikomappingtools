"""Timestamps logic and helpers."""

from __future__ import annotations

import re
from typing import Optional



_TIMESTAMP_RE = re.compile(r"(\d+):([0-5]\d)[.:](\d{1,3})")
_MS_NUMBER_RE = re.compile(r"(\d+(?:\.\d+)?)")


def parse_time_input(text: str):
    """Parses a time field that accepts either an osu! timestamp
    (mm:ss:mmm — the format osu! stable's own editor puts on the clipboard
    when you press Ctrl+C there, with or without a note selected; a
    mm:ss.mmm with a period is also tolerated for pasting) or a plain
    millisecond number, tolerating surrounding junk characters (matched
    via search, not a full match — so pasting osu!'s full
    "01:25:302 (345,346) - " still extracts just the timestamp). Returns
    (ms, cleaned_text) — cleaned_text is always normalized to the
    mm:ss:mmm form regardless of which separator was matched — or None if
    no valid number/timestamp is found anywhere in the text."""
    m = _TIMESTAMP_RE.search(text)
    if m:
        minutes, seconds = int(m.group(1)), int(m.group(2))
        frac = m.group(3).ljust(3, "0")[:3]
        cleaned = f"{m.group(1)}:{m.group(2)}:{frac}"
        return minutes * 60000 + seconds * 1000 + int(frac), cleaned
    m2 = _MS_NUMBER_RE.search(text)
    if m2:
        return float(m2.group(1)), m2.group(0)
    return None

_EDITOR_CLIPBOARD_RE = re.compile(r"^(\d+):(\d{2}):(\d{3})\s*\(([\d,]+)\)\s*-\s*$")


def parse_editor_clipboard_selection(text: str) -> Optional[tuple]:
    """Parses osu! editor's Ctrl+C clipboard text for a hit object
    selection. Returns (anchor_ms, count), or None if `text` doesn't
    match that format at all (e.g. nothing was selected/copied)."""
    if not text:
        return None
    m = _EDITOR_CLIPBOARD_RE.match(text.strip())
    if not m:
        return None
    minutes, seconds, ms, nums = m.groups()
    anchor_ms = int(minutes) * 60000 + int(seconds) * 1000 + int(ms)
    count = len(nums.split(","))
    return anchor_ms, count


_OSU_CURSOR_CLIPBOARD_RE = re.compile(r"^(\d+):([0-5]\d):(\d{3})\s*(?:\([\d,]+\))?\s*-\s*$")


def parse_osu_cursor_timestamp(text: str) -> Optional[float]:
    """Strictly matches osu! stable's own Ctrl+C clipboard export —
    'mm:ss:mmm - ' (nothing selected, just the cursor) or
    'mm:ss:mmm (n1,n2,...) - ' (a selection). Deliberately narrower than
    parse_time_input: this is used to auto-detect "the user just copied a
    timestamp in osu!" while polling the clipboard, so it needs to reject
    ordinary numbers/text that merely happen to contain digits — not just
    tolerate junk around a valid match the way pasting into a field does.
    Returns ms, or None if `text` isn't exactly that format."""
    if not text:
        return None
    m = _OSU_CURSOR_CLIPBOARD_RE.match(text.strip())
    if not m:
        return None
    minutes, seconds, ms = m.groups()
    return int(minutes) * 60000 + int(seconds) * 1000 + int(ms)
