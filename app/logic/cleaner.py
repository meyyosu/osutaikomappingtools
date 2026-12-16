"""Cleaner logic and helpers."""

from __future__ import annotations

from typing import Optional
import osu_parser
from osu_parser import Beatmap, snap_time, HS_WHISTLE, HS_FINISH, HS_CLAP



# =============================================================================
# Map Cleaner
# =============================================================================
def resnap_all_notes(bm: Beatmap, divisor_key: str, section: Optional[tuple] = None):
    """Resnaps every note to `divisor_key`. `section`, if given, is an
    inclusive (from_ms, to_ms) range restricting which notes get resnapped
    — notes outside it are left untouched."""
    for ho in bm.hit_objects:
        if section is not None:
            lo, hi = section
            if not (lo <= ho.time <= hi):
                continue
        ho.time = snap_time(ho.time, bm.timing_points, divisor_key)


def resnap_important_green_lines(bm: Beatmap, divisor_key: str):
    """Resnaps only 'important' green lines: kiai toggles and those that share
    a timestamp with a red (uninherited) line."""
    red_times = {tp.time for tp in bm.timing_points if tp.uninherited == 1}

    kiai_changing_ids = set()
    last_kiai = None
    for tp in sorted(bm.timing_points, key=lambda t: t.time):
        kiai = tp.effects & 1
        if tp.uninherited == 0 and (last_kiai is None or kiai != last_kiai):
            kiai_changing_ids.add(id(tp))
        last_kiai = kiai

    for tp in bm.timing_points:
        if tp.uninherited == 0:
            is_red_supported = any(abs(rt - tp.time) < 1e-3 for rt in red_times)
            is_kiai_toggle = id(tp) in kiai_changing_ids
            if is_red_supported or is_kiai_toggle:
                tp.time = snap_time(tp.time, bm.timing_points, divisor_key)


def remove_unused_green_lines(bm: Beatmap):
    """A green (inherited) line is removed if either of these holds:

    1. It's a genuine no-op: its volume, scroll velocity, and kiai toggle
       all match whatever is already in effect — volume and kiai from the
       most recent timing point of either color, scroll velocity from the
       most recent green line (or osu!'s implicit 1.0x/-100 default if
       none has occurred yet).

    2. It DOES change something, but that change is inaudible/invisible:
       no note's governing timing point is this line, AND it doesn't
       govern any barline either (taiko always plays a note's
       hitsound/SV/volume, and flashes each barline's SV/kiai, from
       whichever timing point governs that moment — a line neither ever
       reads from can't affect gameplay). This is "governs", not merely
       "coincides with" — a green line at 1500ms with the next state
       change not until 2500ms is still the active line when a barline at
       2000ms fires, even though it doesn't sit exactly on that barline
       itself, so it must be kept. The barline grid comes from each red
       line's own meter: a 3/4 map has a barline every 3 beats, 4/4 every
       4, etc, restarting at each new red line.

       A line that changes the volume relative to whatever was already
       in effect is NEVER treated as a silent change here, even if it
       currently governs no note or barline — a volume-control line is
       kept regardless (a later edit can add notes it would then affect,
       and losing an intentional volume change is more harmful than
       keeping a line that happens to be dormant right now).

    A green line that shares its timestamp with a red (uninherited) line
    is always kept, even if it would otherwise look redundant — matching
    a red line explicitly is treated as intentional.
    """
    points = sorted(bm.timing_points, key=lambda t: t.time)
    if not points:
        return

    red_times = {round(tp.time) for tp in points if tp.uninherited == 1}
    uninherited_sorted = [tp for tp in points if tp.uninherited == 1]

    # Which timing point (red or green, by id) governs at least one note,
    # or at least one barline — used for check #2 above. A barline is
    # "governed" by whichever timing point is active at its timestamp,
    # same rule as a note.
    end_time = max(
        [tp.time for tp in points] + [ho.time for ho in bm.hit_objects],
        default=0,
    )
    barline_times = osu_parser._barline_times(uninherited_sorted, end_time)
    governing_ids_for_notes = set()
    for ho in bm.hit_objects:
        gov = osu_parser._governing_timing_point(ho.time, points)
        if gov is not None:
            governing_ids_for_notes.add(id(gov))
    governing_ids_for_barlines = set()
    for bar_t in barline_times:
        gov = osu_parser._governing_timing_point(bar_t, points)
        if gov is not None:
            governing_ids_for_barlines.add(id(gov))

    keep = []
    current_volume = None   # last volume set by ANY timing point (red or green)
    current_kiai = None     # last kiai state set by ANY timing point (red or green)
    current_sv = -100.0     # last SV set by a GREEN line specifically; osu!'s default otherwise

    for tp in points:
        if tp.uninherited == 1:
            keep.append(tp)
            current_volume = tp.volume
            current_kiai = tp.effects & 1
            continue

        on_red_line = round(tp.time) in red_times

        # beatLength is a float and real maps often carry recurring-decimal
        # SV values (e.g. slider multiplier 1.4 at certain BPMs yields
        # something like -133.33333333333334), which can pick up tiny
        # floating-point noise across saves/reparses — compare with a
        # tolerance rather than exact equality.
        same_volume = current_volume is not None and tp.volume == current_volume
        same_sv = abs(tp.beat_length - current_sv) <= 0.01
        same_kiai = current_kiai is not None and (tp.effects & 1) == current_kiai
        is_noop = same_volume and same_sv and same_kiai

        affects_note = id(tp) in governing_ids_for_notes
        affects_barline = id(tp) in governing_ids_for_barlines
        # A volume change is always meaningful — keep the line even if it
        # governs nothing playable right now.
        is_silent_change = (
            not affects_note and not affects_barline and same_volume
        )

        if on_red_line or not (is_noop or is_silent_change):
            keep.append(tp)

        current_volume = tp.volume
        current_kiai = tp.effects & 1
        current_sv = tp.beat_length

    bm.timing_points = keep


def turn_kat_whistle_to_clap(bm: Beatmap):
    for ho in bm.hit_objects:
        if ho.hit_sound & HS_WHISTLE and not (ho.hit_sound & HS_CLAP):
            ho.hit_sound = (ho.hit_sound & ~HS_WHISTLE) | HS_CLAP


def set_lines_to_normal_sampleset(bm: Beatmap):
    NORMAL = 1
    DEFAULT_CUSTOM = 0
    for tp in bm.timing_points:
        tp.sample_set = NORMAL
        tp.sample_index = DEFAULT_CUSTOM


def resolve_line_conflicts(bm: Beatmap):
    """Where a red (uninherited) line and green (inherited) line share the
    same timestamp, the red line's kiai (effects bit 0) and volume should
    follow the green line's values, since in-game the green line's settings
    take visual/audio precedence at that instant."""
    by_time: dict[float, List[TimingPoint]] = {}
    for tp in bm.timing_points:
        by_time.setdefault(round(tp.time), []).append(tp)

    for t, group in by_time.items():
        reds = [tp for tp in group if tp.uninherited == 1]
        greens = [tp for tp in group if tp.uninherited == 0]
        if reds and greens:
            green = greens[-1]
            for red in reds:
                red.volume = green.volume
                # effects bit 0 = kiai
                kiai = green.effects & 1
                red.effects = (red.effects & ~1) | kiai


DEFAULT_FINISHER_COORDS = {"finisher": (256, 128), "normal": (256, 192)}
DEFAULT_NOTE_TYPE_COORDS = {
    "don": (192, 128), "kat": (192, 256),
    "don_finisher": (320, 128), "kat_finisher": (320, 256),
}


def center_notes_to_playfield(bm: Beatmap, mode: str = "default",
                               finisher_coords: dict = None, note_type_coords: dict = None):
    """Positions every hit object according to `mode`:
      - "default": everything at the playfield center (256, 192) — the
        standard practice for taiko maps, since x/y position is purely
        cosmetic for taiko gameplay.
      - "separate_finishers": two positions (from `finisher_coords`, keys
        "finisher"/"normal") based on whether the Finish hitsound bit is set.
      - "separate_note_types": four positions (from `note_type_coords`,
        keys "don"/"kat"/"don_finisher"/"kat_finisher") based on both the
        Finish bit and whether the note is a "kat" (Whistle or Clap set) or
        a "don" (neither).
    If both separate-finishers and separate-note-types were somehow
    requested together, note-types wins — it's the more specific/granular
    of the two and already accounts for finishers on its own."""
    finisher_coords = finisher_coords or DEFAULT_FINISHER_COORDS
    note_type_coords = note_type_coords or DEFAULT_NOTE_TYPE_COORDS

    for ho in bm.hit_objects:
        is_finisher = bool(ho.hit_sound & HS_FINISH)
        is_kat = bool(ho.hit_sound & (HS_WHISTLE | HS_CLAP))

        if mode == "separate_note_types":
            if is_kat and is_finisher:
                ho.x, ho.y = note_type_coords["kat_finisher"]
            elif is_kat:
                ho.x, ho.y = note_type_coords["kat"]
            elif is_finisher:
                ho.x, ho.y = note_type_coords["don_finisher"]
            else:
                ho.x, ho.y = note_type_coords["don"]
        elif mode == "separate_finishers":
            ho.x, ho.y = finisher_coords["finisher"] if is_finisher else finisher_coords["normal"]
        else:
            ho.x, ho.y = 256, 192


def run_map_cleaner(bm: Beatmap, options: dict):
    """options keys: resnap_notes(bool), snap_divisor(str), resnap_notes_section
    ((from_ms, to_ms) or None), remove_unused_green(bool),
    resnap_important_green(bool), kat_whistle_to_clap(bool), normal_sampleset(bool),
    resolve_conflicts(bool), center_notes(bool), note_position_mode(str,
    one of "default"/"separate_finishers"/"separate_note_types"),
    finisher_coords(dict), note_type_coords(dict), set_base_sv_val(float or None),
    push_green_ms(int or None)"""
    if options.get("remove_unused_green"):
        remove_unused_green_lines(bm)
    if options.get("resnap_important_green"):
        resnap_important_green_lines(bm, options.get("snap_divisor", "1/4"))
    if options.get("resnap_notes"):
        resnap_all_notes(bm, options.get("snap_divisor", "1/4"), options.get("resnap_notes_section"))
    if options.get("kat_whistle_to_clap"):
        turn_kat_whistle_to_clap(bm)
    if options.get("normal_sampleset"):
        set_lines_to_normal_sampleset(bm)
    if options.get("resolve_conflicts"):
        resolve_line_conflicts(bm)
    if options.get("set_base_sv_val") is not None:
        sv_val = options["set_base_sv_val"]
        bm.set_kv("Difficulty", "SliderMultiplier", f"{sv_val:.1f}")
    if options.get("push_green_ms") is not None:
        push_green_lines(bm, options["push_green_ms"])
    if options.get("center_notes"):
        center_notes_to_playfield(
            bm,
            options.get("note_position_mode", "default"),
            options.get("finisher_coords"),
            options.get("note_type_coords"),
        )


def push_green_lines(bm: Beatmap, push_ms: int):
    """Pushes all green lines by `push_ms` milliseconds, excluding kiai toggles
    and red-line-supported green lines."""
    # Red line times (for red-line-supported green lines)
    red_times = {tp.time for tp in bm.timing_points if tp.uninherited == 1}
    
    # Kiai toggle green lines
    kiai_changing_greens = set()
    last_kiai = None
    for tp in sorted(bm.timing_points, key=lambda t: t.time):
        kiai = tp.effects & 1
        if tp.uninherited == 0 and (last_kiai is None or kiai != last_kiai):
            kiai_changing_greens.add(id(tp))
        last_kiai = kiai

    for tp in bm.timing_points:
        if tp.uninherited == 0:
            is_red_supported = any(abs(rt - tp.time) < 1e-3 for rt in red_times)
            is_kiai_toggle = id(tp) in kiai_changing_greens
            if not is_red_supported and not is_kiai_toggle:
                tp.time -= push_ms
