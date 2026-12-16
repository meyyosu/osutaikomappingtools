"""Patterns logic and helpers."""

from __future__ import annotations

import copy
import json
import os
from typing import List, Optional
import osu_parser
from osu_parser import Beatmap, TimingPoint, HitObject, stable_round
from .hit_objects import (
    _has_absolute_end_time,
    _split_absolute_end_time,
)
from .timestamps import (
    parse_editor_clipboard_selection,
)
from .timing_state import (
    _effective_beat_length_at,
    _governing_beat_length,
)



# =============================================================================
# Pattern Gallery
#
# Captures a rhythm pattern from whatever hit objects are currently
# selected in a running osu! stable editor. Rather than reading the
# selection out of process memory (fragile — osu!'s internal object layout
# drifts between builds), this uses a much sturdier signal: osu!'s editor
# already puts a text summary of the current selection on the system
# clipboard when you press Ctrl+C there — "mm:ss:mmm (n1,n2,...) - ",
# where the leading timestamp is the first (earliest) selected object's
# time and the parenthesized numbers are per-object display indices. Those
# indices reset periodically (they're not a stable global id — the same
# number can recur later in the map) so the only things actually trusted
# from that string are the anchor timestamp and how many numbers are
# listed. Combined with the beatmap osu_memory.py already knows is open in
# the editor, that's enough to look up the exact selected objects directly
# from the parsed .osu file: find the object at the anchor time, then take
# the next `count` objects in chronological order. This assumes a
# contiguous selection, which is the normal case for capturing a reusable
# pattern (a scattered, non-contiguous selection isn't really "a pattern").
#
# Since taiko gameplay never depends on x/y — see center_notes_to_playfield
# above — a pattern only stores each object's time offset from the first
# note, its type (circle/slider/spinner — i.e. note/drumroll/balloon), and
# its hitsound bits (don vs kat, finisher). Position is intentionally
# dropped.
# =============================================================================
PATTERN_LIBRARY_PATH = os.path.join(os.path.expanduser("~"), ".osu_taiko_helper_patterns.json")


def extract_selected_hit_objects(bm: Beatmap, clipboard_text: str) -> Optional[List[HitObject]]:
    """Returns the exact HitObjects referenced by an editor-selection
    clipboard string (see parse_editor_clipboard_selection), or None if
    the clipboard text doesn't match or no object exists at the anchor
    time."""
    parsed = parse_editor_clipboard_selection(clipboard_text)
    if parsed is None:
        return None
    anchor_ms, count = parsed
    ordered = sorted(bm.hit_objects, key=lambda h: h.time)
    start_idx = None
    for i, ho in enumerate(ordered):
        if abs(ho.time - anchor_ms) < 1e-3:
            start_idx = i
            break
    if start_idx is None:
        return None
    selection = ordered[start_idx:start_idx + count]
    return selection if len(selection) == count else None


def load_pattern_library() -> List[dict]:
    if not os.path.exists(PATTERN_LIBRARY_PATH):
        return []
    try:
        with open(PATTERN_LIBRARY_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return []


def save_pattern_library(patterns: List[dict]):
    with open(PATTERN_LIBRARY_PATH, "w", encoding="utf-8") as f:
        json.dump(patterns, f, indent=2)


def _detect_snap_divisor(offset_beats: List[float], tolerance: float = 0.03) -> str:
    """Given each note's position in beats relative to the pattern's first
    note, finds the coarsest osu! snap divisor (the same set Map Cleaner's
    resnap uses) that every one of them lands on cleanly — checked from
    1/1 down to the finest compound (1/48), same coarse-to-fine order the
    editor colours ticks in. Returns 'Other' if nothing fits even at the
    finest level (e.g. the notes weren't actually snapped to a grid)."""
    for divisor_key in ["1/1", "1/2", "1/4", "1/6", "1/12", "1/24", "1/36", "1/48"]:
        bases = osu_parser.DIVISOR_BASES[divisor_key]
        if all(
            any(abs(beats * base - round(beats * base)) < tolerance for base in bases)
            for beats in offset_beats
        ):
            return divisor_key
    return "Other"


def add_pattern_to_gallery(name: str, hit_objects: List[HitObject], timing_points: List[TimingPoint]) -> dict:
    """Stores `hit_objects` as a new named pattern — position-independent
    (see module note above): each object keeps only its time offset from
    the first note, type, hitsound, and raw `remainder` (which is where a
    slider's length data lives). A spinner/hold note's EndTime is pulled
    out of `remainder` and stored as its own offset so it can be
    re-anchored correctly on insert, same as the note's own start time.

    Each object's offset is also converted to beats (offset_ms divided by
    the beatLength actually governing that note's original timestamp) —
    a BPM-independent position that insert_pattern_into_map can use to
    rescale the pattern onto a different BPM later, and that lets the
    gallery report which snap divisor the pattern was originally on."""
    ordered = sorted(hit_objects, key=lambda h: h.time)
    base_time = ordered[0].time
    objects = []
    offset_beats_list = []
    for ho in ordered:
        beat_length = _governing_beat_length(ho.time, timing_points)
        offset_ms = ho.time - base_time
        offset_beats = offset_ms / beat_length if beat_length else 0.0
        offset_beats_list.append(offset_beats)
        entry_obj = {
            "offset_ms": stable_round(offset_ms),
            "offset_beats": offset_beats,
            "obj_type": ho.obj_type,
            "hit_sound": ho.hit_sound,
        }
        if _has_absolute_end_time(ho.obj_type):
            end_time, rest = _split_absolute_end_time(ho.remainder)
            entry_obj["end_offset_ms"] = stable_round(end_time - base_time)
            entry_obj["end_offset_beats"] = (end_time - base_time) / beat_length if beat_length else 0.0
            entry_obj["remainder"] = rest
        else:
            entry_obj["remainder"] = ho.remainder
        objects.append(entry_obj)

    entry = {
        "name": name,
        "note_count": len(ordered),
        "duration_ms": stable_round(ordered[-1].time - base_time),
        "snap_divisor": _detect_snap_divisor(offset_beats_list),
        "objects": objects,
    }
    library = load_pattern_library()
    library.append(entry)
    save_pattern_library(library)
    return entry


# A note placed directly onto the "Manually Add Pattern" beat grid has no
# real timestamp or timing point to derive a beatLength from — there's no
# beatmap involved at all — so building its entry uses this fixed reference
# tempo (120 BPM) purely to give offset_ms a plausible-looking fallback
# value for insert_pattern_into_map's match_bpm=False path. offset_beats
# (which the UI computes directly from grid position, not from this
# constant) is what actually matters wherever match_bpm=True.
MANUAL_PATTERN_REFERENCE_BEAT_LENGTH = 500.0


def _build_manual_pattern_entry(name: str, notes: List[dict]) -> dict:
    """Shared entry-construction logic behind add_manual_pattern_to_gallery
    and update_manual_pattern_in_gallery. Each entry in `notes` is
    {"offset_beats": float, "kind": "note"|"slider"|"spinner", "is_kat":
    bool, "is_finisher": bool, "end_offset_beats": float|None} —
    offset_beats/end_offset_beats relative to an arbitrary shared origin
    (the caller doesn't need to normalize to the first note; that happens
    here, same as add_pattern_to_gallery does for real captures). "kind"
    defaults to "note" if omitted, for callers/data predating slider and
    spinner support. A slider/spinner's duration is recorded the same
    BPM-independent way a captured spinner's already is (end_offset_beats/
    end_offset_ms) so insert_pattern_into_map can rebuild a correctly
    timed slider length or spinner endTime for whatever map it lands on —
    see insert_pattern_into_map's own docstring for why a slider needs
    special handling there that a spinner doesn't. Does not touch the
    library on disk — callers decide whether to append or replace."""
    ordered = sorted(notes, key=lambda n: n["offset_beats"])
    base_beats = ordered[0]["offset_beats"]
    objects = []
    offset_beats_list = []
    span_ends = []
    for note in ordered:
        kind = note.get("kind", "note")
        offset_beats = note["offset_beats"] - base_beats
        offset_beats_list.append(offset_beats)
        obj = {
            "offset_ms": stable_round(offset_beats * MANUAL_PATTERN_REFERENCE_BEAT_LENGTH),
            "offset_beats": offset_beats,
            "remainder": "",
        }
        if kind == "note":
            hit_sound = osu_parser.HS_NORMAL
            if note.get("is_kat"):
                hit_sound |= osu_parser.HS_WHISTLE
            if note.get("is_finisher"):
                hit_sound |= osu_parser.HS_FINISH
            obj["obj_type"] = 1
            obj["hit_sound"] = hit_sound
        else:
            # Slider (drumroll) or spinner (balloon) — spinners have no
            # finisher variant, so is_finisher is only honored for sliders.
            end_offset_beats = note["end_offset_beats"] - base_beats
            hit_sound = osu_parser.HS_FINISH if (kind == "slider" and note.get("is_finisher")) else osu_parser.HS_NORMAL
            obj["obj_type"] = 2 if kind == "slider" else 8
            obj["hit_sound"] = hit_sound
            obj["end_offset_beats"] = end_offset_beats
            obj["end_offset_ms"] = stable_round(end_offset_beats * MANUAL_PATTERN_REFERENCE_BEAT_LENGTH)
            span_ends.append(end_offset_beats)
        objects.append(obj)

    return {
        "name": name,
        "note_count": len(ordered),
        "duration_ms": stable_round(max(offset_beats_list + span_ends) * MANUAL_PATTERN_REFERENCE_BEAT_LENGTH),
        "snap_divisor": _detect_snap_divisor(offset_beats_list),
        "objects": objects,
    }


def add_manual_pattern_to_gallery(name: str, notes: List[dict]) -> dict:
    """Builds and appends a new named pattern from notes placed directly on
    the Pattern Gallery's manual beat-grid editor — see
    _build_manual_pattern_entry for the notes schema."""
    entry = _build_manual_pattern_entry(name, notes)
    library = load_pattern_library()
    library.append(entry)
    save_pattern_library(library)
    return entry


def update_manual_pattern_in_gallery(old_name: str, new_name: str, notes: List[dict]) -> dict:
    """Rebuilds the pattern named `old_name` from `notes` (same schema as
    add_manual_pattern_to_gallery) and replaces it in place — same list
    position, so editing a pattern doesn't reshuffle its spot in the
    gallery filmstrip. Used by the Pattern Gallery's Edit context-menu
    action (ManualPatternWindow opened with an existing pattern loaded).
    Raises ValueError if old_name isn't found."""
    entry = _build_manual_pattern_entry(new_name, notes)
    library = load_pattern_library()
    for i, p in enumerate(library):
        if p["name"] == old_name:
            library[i] = entry
            save_pattern_library(library)
            return entry
    raise ValueError(f'No pattern named "{old_name}" to update.')


def delete_pattern_from_gallery(name: str):
    library = [p for p in load_pattern_library() if p["name"] != name]
    save_pattern_library(library)


def rename_pattern_in_gallery(old_name: str, new_name: str):
    library = load_pattern_library()
    for p in library:
        if p["name"] == old_name:
            p["name"] = new_name
            break
    else:
        raise ValueError(f'No pattern named "{old_name}" to rename.')
    save_pattern_library(library)


def _next_available_pattern_name(base: str) -> str:
    """Appends an incrementing numeric suffix to `base` until it's not
    already taken in the library — e.g. duplicating "Foo" twice gives
    "Foo 2" then "Foo 3", and duplicating-inverted "Foo" twice gives
    "Foo inverted" then "Foo inverted 2"."""
    existing = {p["name"] for p in load_pattern_library()}
    if base not in existing:
        return base
    n = 2
    while f"{base} {n}" in existing:
        n += 1
    return f"{base} {n}"


def default_pattern_name() -> str:
    """The auto-generated name used whenever the pattern name field is
    left blank — both Capture-from-osu! and the manual editor (add *and*
    edit) — "Untitled Pattern", or "Untitled Pattern 2", "Untitled
    Pattern 3", etc. if that's already taken."""
    return _next_available_pattern_name("Untitled Pattern")


def duplicate_pattern(name: str) -> dict:
    """Exact copy of `name`, named "<name> 2" (or the next free number)."""
    entry = get_pattern(name)
    if entry is None:
        raise ValueError(f'No pattern named "{name}".')
    new_entry = copy.deepcopy(entry)
    n = 2
    existing = {p["name"] for p in load_pattern_library()}
    while f"{name} {n}" in existing:
        n += 1
    new_entry["name"] = f"{name} {n}"
    library = load_pattern_library()
    library.append(new_entry)
    save_pattern_library(library)
    return new_entry


def duplicate_pattern_inverted(name: str) -> dict:
    """Copy of `name` named "<name> inverted" with every plain note's
    Don/Kat swapped. Sliders and spinners have no Don/Kat concept in
    taiko (any drum face hits them) — their hitsound/finisher status is
    left untouched."""
    entry = get_pattern(name)
    if entry is None:
        raise ValueError(f'No pattern named "{name}".')
    new_entry = copy.deepcopy(entry)
    for obj in new_entry["objects"]:
        if obj["obj_type"] == 1:
            is_kat = bool(obj["hit_sound"] & (osu_parser.HS_WHISTLE | osu_parser.HS_CLAP))
            is_finisher = bool(obj["hit_sound"] & osu_parser.HS_FINISH)
            hit_sound = osu_parser.HS_NORMAL
            if not is_kat:
                hit_sound |= osu_parser.HS_WHISTLE
            if is_finisher:
                hit_sound |= osu_parser.HS_FINISH
            obj["hit_sound"] = hit_sound
    new_entry["name"] = _next_available_pattern_name(f"{name} inverted")
    library = load_pattern_library()
    library.append(new_entry)
    save_pattern_library(library)
    return new_entry


def duplicate_pattern_reversed(name: str) -> dict:
    """Copy of `name` named "<name> reversed", played backward in time —
    e.g. a don-kat-Don-Kat stream becomes Kat-Don-kat-don. Every object's
    offset_ms (and offset_beats, if recorded) is mirrored around the
    pattern's own total span, independently in each unit — a *captured*
    pattern's offset_beats reflects whatever BPM the source map happened
    to have at capture time, not any fixed reference the way a manually-
    built one's does, so mirroring both fields separately (rather than
    re-deriving one from the other) keeps whatever relationship already
    existed between them intact either way. A slider/spinner's head and
    tail swap roles under reversal (both endpoints mirror, so the object
    keeps its own duration but moves to the mirrored position)."""
    entry = get_pattern(name)
    if entry is None:
        raise ValueError(f'No pattern named "{name}".')
    new_entry = copy.deepcopy(entry)
    objects = new_entry["objects"]
    max_ms = max(o["end_offset_ms"] if o.get("end_offset_ms") is not None else o["offset_ms"] for o in objects)
    has_beats = all("offset_beats" in o for o in objects)
    max_beats = None
    if has_beats:
        max_beats = max(
            o["end_offset_beats"] if o.get("end_offset_beats") is not None else o["offset_beats"]
            for o in objects
        )
    for o in objects:
        if o.get("end_offset_ms") is not None:
            head_ms, tail_ms = max_ms - o["end_offset_ms"], max_ms - o["offset_ms"]
            o["offset_ms"], o["end_offset_ms"] = head_ms, tail_ms
            if max_beats is not None:
                head_b, tail_b = max_beats - o["end_offset_beats"], max_beats - o["offset_beats"]
                o["offset_beats"], o["end_offset_beats"] = head_b, tail_b
        else:
            o["offset_ms"] = max_ms - o["offset_ms"]
            if max_beats is not None:
                o["offset_beats"] = max_beats - o["offset_beats"]
    objects.sort(key=lambda o: o["offset_ms"])
    new_entry["name"] = _next_available_pattern_name(f"{name} reversed")
    library = load_pattern_library()
    library.append(new_entry)
    save_pattern_library(library)
    return new_entry


def get_pattern(name: str) -> Optional[dict]:
    for p in load_pattern_library():
        if p["name"] == name:
            return p
    return None


def insert_pattern_into_map(folder: str, diff_files: List[str], pattern: dict, target_time_ms: float,
                             match_bpm: bool = True):
    """Inserts a saved pattern's hit objects into each selected diff,
    anchored so the pattern's first note lands at `target_time_ms`.
    Position is fixed to playfield center (256, 192) — taiko gameplay
    never depended on x/y, matching how patterns were captured without it
    in the first place.

    If `match_bpm` is set (the default) and the pattern has beat-relative
    offsets recorded (see add_pattern_to_gallery — older patterns captured
    before that existed won't), each note is placed using the *target*
    map's own BPM at the insertion point rather than the pattern's
    original millisecond gaps — so a rhythm captured at one BPM keeps its
    rhythmic feel (e.g. a 1/6 triplet stays a 1/6 triplet) instead of
    landing off-grid when reused somewhere with a different BPM. Falls
    back to the literal offset_ms for any object missing beat data.

    A slider (obj_type & 2) with end_offset_ms recorded is one built in the
    manual beat-grid editor, not captured from a real map — a captured
    slider's `remainder` already carries a real, meaningful pixel `length`
    from its source map and is used as-is; a manually-built one only has a
    *duration* (end_offset_beats/ms), so its `length` has to be computed
    fresh here from the *target* map's own SliderMultiplier and whatever
    SV is active at the insertion point (duration = length / (SliderMultiplier
    * 100 * SV) * beatLength, solved for length) — otherwise it would carry
    over some meaningless placeholder length instead of the intended
    duration. Spinners don't need this: their remainder is just an
    absolute endTime, independent of SliderMultiplier/SV."""
    for fname in diff_files:
        path = os.path.join(folder, fname)
        bm = Beatmap(path)
        target_beat_length = _governing_beat_length(target_time_ms, bm.timing_points) if match_bpm else None
        try:
            slider_multiplier = float(bm.get_kv("Difficulty", "SliderMultiplier") or "1.4")
        except ValueError:
            slider_multiplier = 1.4
        for obj in pattern["objects"]:
            if match_bpm and target_beat_length and "offset_beats" in obj:
                new_time = target_time_ms + obj["offset_beats"] * target_beat_length
            else:
                new_time = target_time_ms + obj["offset_ms"]
            remainder = obj["remainder"]
            if "end_offset_ms" in obj:
                if match_bpm and target_beat_length and "end_offset_beats" in obj:
                    end_time = target_time_ms + obj["end_offset_beats"] * target_beat_length
                else:
                    end_time = new_time + (obj["end_offset_ms"] - obj["offset_ms"])
                if obj["obj_type"] & 2:
                    duration_ms = end_time - new_time
                    sv_beat_length = _effective_beat_length_at(new_time, bm.timing_points)
                    sv = -100.0 / sv_beat_length if sv_beat_length else 1.0
                    pixels_per_beat = slider_multiplier * 100 * sv
                    beat_length_here = _governing_beat_length(new_time, bm.timing_points)
                    length = (duration_ms / beat_length_here * pixels_per_beat) if beat_length_here else 0.0
                    remainder = f"L|266:192,1,{length:.2f},0|0,0:0|0:0,0:0:0:0:"
                else:
                    end_time = stable_round(end_time)
                    remainder = f"{end_time},{remainder}" if remainder else str(end_time)
            bm.hit_objects.append(HitObject(
                x=256, y=192,
                time=new_time,
                obj_type=obj["obj_type"],
                hit_sound=obj["hit_sound"],
                remainder=remainder,
            ))
        bm.save()


# A captured pattern is meant to be a small, reusable rhythm snippet, not
# an entire section of a map — capped at this many beats (matching
# ManualPatternWindow's own default timeline length) so an over-eager
# selection in the osu! editor doesn't produce an unwieldy pattern.
CAPTURED_PATTERN_MAX_BEATS = 4.0


def _truncate_hit_objects_to_beats(hit_objects: List[HitObject], timing_points: List[TimingPoint],
                                    max_beats: float) -> tuple:
    """Drops any object whose offset from the first (earliest) selected
    object exceeds max_beats — measured the same beat-relative way
    add_pattern_to_gallery itself does (via _governing_beat_length, the
    actual red-line BPM at each object's own time). The first object is
    always kept (its own offset is 0). Only trims by an object's *start*;
    a slider/spinner that starts within the limit but whose own duration
    runs slightly past it is left as captured rather than also clipping
    its length — that would need the source map's SliderMultiplier/SV to
    do correctly (see insert_pattern_into_map's own note on this) and
    slightly overhanging is a minor imprecision next to that complexity.
    Returns (kept_objects, truncated: bool)."""
    ordered = sorted(hit_objects, key=lambda h: h.time)
    base_time = ordered[0].time
    kept = []
    truncated = False
    for ho in ordered:
        beat_length = _governing_beat_length(ho.time, timing_points)
        offset_beats = (ho.time - base_time) / beat_length if beat_length else 0.0
        if offset_beats > max_beats:
            truncated = True
            continue
        kept.append(ho)
    return kept, truncated


def _drop_concurrent_hit_objects(hit_objects: List[HitObject]) -> tuple:
    """Taiko is a single-lane rhythm — two or more objects sharing the same
    timestamp (within ~1ms, matching the tolerance used elsewhere for
    "same time" comparisons — see the red-line-supported green line check
    in CLAUDE.md) aren't a real playable pattern, just stacked/duplicate
    notes. Keeps only the first object encountered at each distinct time
    (chronological order) and drops the rest. Returns (kept_objects,
    had_concurrent: bool)."""
    ordered = sorted(hit_objects, key=lambda h: h.time)
    kept = []
    had_concurrent = False
    last_time = None
    for ho in ordered:
        if last_time is not None and abs(ho.time - last_time) < 1e-3:
            had_concurrent = True
            continue
        kept.append(ho)
        last_time = ho.time
    return kept, had_concurrent


def capture_pattern_from_osu_selection(name: str, clipboard_text: str, songs_folder: str) -> tuple:
    """Full pipeline for the Pattern Gallery's "Capture from osu!" button:
    resolves whichever beatmap is currently open in a running osu! stable
    editor, matches the clipboard's selection against it, and saves the
    result as a new named pattern — truncated to CAPTURED_PATTERN_MAX_BEATS
    if the selection was longer than that (see _truncate_hit_objects_to_beats),
    and with any concurrent (same-timestamp) notes reduced to just one (see
    _drop_concurrent_hit_objects). Raises ValueError with a message suitable
    for showing directly to the user if any step fails. Returns
    (entry, truncated: bool, had_concurrent: bool)."""
    import osu_memory

    reader = osu_memory._get_pymem_reader()
    if reader is None:
        raise ValueError(
            "Couldn't connect to a running osu! stable client. Make sure osu! "
            "stable is open and accessible (Windows only)."
        )
    try:
        result = osu_memory.resolve_folder_and_filename(reader)
    except Exception:
        result = None
    finally:
        reader.close()
    if result is None:
        raise ValueError("Couldn't determine which beatmap is currently open in osu!.")
    folder_name, osu_filename = result
    path = os.path.join(songs_folder, folder_name, osu_filename)
    if not os.path.exists(path):
        raise ValueError("The beatmap open in osu! wasn't found in your configured Songs folder.")

    bm = Beatmap(path)
    hit_objects = extract_selected_hit_objects(bm, clipboard_text)
    if not hit_objects:
        raise ValueError(
            "Couldn't match the clipboard to a selection. In the osu! editor, "
            "select the note(s) you want and press Ctrl+C, then click Capture "
            "again without doing anything else in between."
        )
    hit_objects, had_concurrent = _drop_concurrent_hit_objects(hit_objects)
    hit_objects, truncated = _truncate_hit_objects_to_beats(hit_objects, bm.timing_points,
                                                              CAPTURED_PATTERN_MAX_BEATS)
    entry = add_pattern_to_gallery(name, hit_objects, bm.timing_points)
    return entry, truncated, had_concurrent
