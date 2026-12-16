"""Timing logic and helpers."""

from __future__ import annotations

import os
from typing import List
from osu_parser import Beatmap, TimingPoint, stable_round
from .audio import (
    SILENCE_LEAD_IN_MS,
    add_silence_to_audio,
)



def apply_offset(folder: str, diff_files: List[str], delta_ms: float, add_silence: bool = False,
                 silence_ms: int = SILENCE_LEAD_IN_MS):
    """Shifts every selected diff's timing points, hit objects, break
    times, video event, and preview point by `delta_ms`. If `add_silence`
    is set, `silence_ms` of silence is first added to the audio
    (once, regardless of how many diffs are selected — they all share the
    same audio file), and that same amount is folded into the shift so
    everything stays in sync with the now-longer audio."""
    if add_silence:
        if not 100 <= silence_ms <= 2000:
            raise ValueError("Silence duration must be between 100 and 2000 ms.")
        add_silence_to_audio(folder, silence_ms)
        delta_ms += silence_ms
    for fname in diff_files:
        path = os.path.join(folder, fname)
        bm = Beatmap(path)
        bm.shift_all_times(delta_ms)
        bm.save()


def _retime_section_index(t: float, old_reds: list) -> int:
    """Index of the red line governing old time `t` — the last red line
    whose time is <= t, or 0 for a time before the first (matches
    osu_parser._governing_timing_point)."""
    i = 0
    for j in range(len(old_reds)):
        if old_reds[j][0] <= t + 1e-6:
            i = j
        else:
            break
    return i


def _build_retime_mapper(old_reds: list, new_reds: list):
    """`old_reds`/`new_reds`: parallel lists of `(time, beat_length)` for
    the existing red lines (equal length, time-ordered). Returns a
    function mapping an old timestamp to a new one, preserving each
    object's beat position within its section."""
    def mapper(t: float) -> float:
        i = _retime_section_index(t, old_reds)
        old_t, old_bl = old_reds[i]
        new_t, new_bl = new_reds[i]
        if not old_bl or new_bl == old_bl:
            return new_t + (t - old_t)
        beat = (t - old_t) / old_bl
        return new_t + beat * new_bl
    return mapper


def retime_beatmap(bm: Beatmap, segments: list, resnap_equalise: bool = False):
    """Retime `bm` in place onto a new set of red lines.

    `segments` is an ordered (by new_time) list of dicts, one per FINAL
    red line the map should end up with:

        {
          "old_time": float | None,          # None for a brand-new line
          "old_beat_length": float | None,
          "new_time": float,
          "new_beat_length": float,
          "omit_barline": bool,
          "is_new": bool,
          "meter": int, "sample_set": int,
          "sample_index": int, "volume": int, "effects": int,
        }

    By default this ONLY rewrites the red lines — hit objects, green lines,
    breaks, the video event and PreviewTime are left exactly where they are.

    When `resnap_equalise` is True (the Timing Editor's "Resnap notes and
    equalise SV" toggle — the old default behaviour), the existing red lines
    (is_new False) define an old->new piecewise time map and every hit
    object, spinner/hold end time, green line, break, the video event and
    PreviewTime are moved through it so they keep the same beat position
    within their section. Green lines additionally get their SV magnitude
    rescaled by new_bl/old_bl so the visible scroll speed is unchanged
    across a BPM edit. Brand-new lines only split the grid going forward —
    they don't remap anything.

    Caller is responsible for `bm.save()` (see CLAUDE.md)."""
    existing = [s for s in segments if not s.get("is_new")]
    if not existing:
        return

    if not resnap_equalise:
        _rewrite_red_lines(bm, segments)
        return

    old_reds = [(s["old_time"], s["old_beat_length"]) for s in existing]
    new_reds = [(s["new_time"], s["new_beat_length"]) for s in existing]
    mapper = _build_retime_mapper(old_reds, new_reds)

    def gov_pair(t: float):
        i = _retime_section_index(t, old_reds)
        return old_reds[i][1], new_reds[i][1]

    # ---- hit objects (+ spinner / hold end times) --------------------
    for ho in bm.hit_objects:
        if ho.obj_type & 8 or ho.obj_type & 0x80:
            parts = ho.remainder.split(",", 1)
            if parts and parts[0]:
                try:
                    end_new = stable_round(mapper(float(parts[0])))
                    rest = "," + parts[1] if len(parts) > 1 else ""
                    ho.remainder = f"{end_new}{rest}"
                except ValueError:
                    pass
        ho.time = mapper(ho.time)

    # ---- green lines: retime + SV compensation -----------------------
    for tp in bm.timing_points:
        if tp.uninherited == 1:
            continue
        old_bl, new_bl = gov_pair(tp.time)
        tp.time = mapper(tp.time)
        if tp.beat_length < 0 and old_bl and new_bl:
            # green line beat_length is -100/SV. Visible taiko scroll speed
            # is proportional to SV * red-line BPM, i.e. SV / red_beat_length.
            # To hold that constant across the BPM edit, SV must scale by
            # new_bl/old_bl, so -100/SV (== beat_length) scales by
            # old_bl/new_bl.
            tp.beat_length *= (old_bl / new_bl)

    # ---- break times ------------------------------------------------
    ev = bm.sections.get("Events", [])
    for i, line in enumerate(ev):
        p = line.strip()
        if p.startswith("2,") or p.startswith("Break,"):
            parts = p.split(",")
            if len(parts) >= 3:
                try:
                    parts[1] = str(stable_round(mapper(float(parts[1]))))
                    parts[2] = str(stable_round(mapper(float(parts[2]))))
                    ev[i] = ",".join(parts)
                except ValueError:
                    pass

    # ---- video event + PreviewTime ---------------------------------
    vt = bm.get_video_time()
    if vt is not None:
        bm.set_video_time(stable_round(mapper(vt)))
    pt = bm.get_kv("General", "PreviewTime")
    if pt is not None:
        try:
            pv = float(pt)
            if pv >= 0:
                bm.set_kv("General", "PreviewTime", str(stable_round(mapper(pv))))
        except ValueError:
            pass

    # ---- rewrite the red lines ------------------------------------
    _rewrite_red_lines(bm, segments)


def _rewrite_red_lines(bm: Beatmap, segments: list):
    """Replace every uninherited (red) timing point in `bm` with a fresh one
    per `segments` entry, keeping all existing green lines untouched.

    New red lines inherit volume and kiai from their immediate predecessor
    in the final timing list, including green lines and other new red lines.
    Resolve this here so moved/deleted lines and each diff's own green lines
    are taken into account (after any green-line retiming).
    """
    greens = [tp for tp in bm.timing_points if tp.uninherited == 0]
    new_tps = list(greens)
    added_ids = set()
    for s in segments:
        new_tps.append(TimingPoint(
            time=float(stable_round(s["new_time"])),
            beat_length=s["new_beat_length"],
            meter=int(s.get("meter", 4)),
            sample_set=int(s.get("sample_set", 0)),
            sample_index=int(s.get("sample_index", 0)),
            volume=int(s.get("volume", 100)),
            uninherited=1,
            effects=(int(s.get("effects", 0)) & ~8) | (8 if s.get("omit_barline") else 0),
        ))
        if s.get("is_new"):
            added_ids.add(id(new_tps[-1]))
    previous = None
    # Match the stable time ordering used by Beatmap.save(), including ties.
    for tp in sorted(new_tps, key=lambda t: t.time):
        if id(tp) in added_ids and previous is not None:
            tp.volume = previous.volume
            tp.effects = (tp.effects & ~1) | (previous.effects & 1)
        previous = tp
    bm.timing_points = new_tps


def apply_advanced_timing(folder: str, diff_files: List[str], segments: list,
                          resnap_equalise: bool = False):
    """Runs `retime_beatmap` + save for every selected diff. `segments` is
    built from one diff's red lines but applied to all of them (a mapset
    normally shares timing across diffs). Each *existing* segment is matched
    to a diff's own red line by nearest `old_time` (tolerance ~2ms), so a
    diff is retimed correctly even when the editor **deleted** some red
    lines (the matched-then-missing lines simply aren't written, and their
    section folds into the previous one) or **added** new ones. A red line
    a segment can't be matched to is left untouched.

    `resnap_equalise` is forwarded to `retime_beatmap` — see its docstring
    (default False: only the red lines are rewritten)."""
    existing = [s for s in segments if not s.get("is_new")]
    new_lines = [s for s in segments if s.get("is_new")]
    for fname in diff_files:
        path = os.path.join(folder, fname)
        bm = Beatmap(path)
        reds = sorted([tp for tp in bm.timing_points if tp.uninherited == 1],
                      key=lambda t: t.time)
        local = []
        used = set()
        for s in existing:
            best_i, best_d = None, 1e18
            for i, tp in enumerate(reds):
                if i in used:
                    continue
                d = abs(tp.time - s["old_time"])
                if d < best_d:
                    best_i, best_d = i, d
            if best_i is None or best_d > 2.0:
                # this diff doesn't have that red line — apply the segment's
                # own old/new as-is (correct for the diff the editor read).
                local.append(dict(s))
                continue
            used.add(best_i)
            tp = reds[best_i]
            local.append({
                "old_time": tp.time, "old_beat_length": tp.beat_length,
                "new_time": tp.time + (s["new_time"] - s["old_time"]),
                "new_beat_length": s["new_beat_length"],
                "omit_barline": s.get("omit_barline", False), "is_new": False,
                "meter": s.get("meter", tp.meter), "sample_set": tp.sample_set,
                "sample_index": tp.sample_index, "volume": tp.volume,
                "effects": tp.effects,
            })
        local.extend(dict(s) for s in new_lines)
        local.sort(key=lambda s: s["new_time"])
        if not any(not s.get("is_new") for s in local):
            continue
        retime_beatmap(bm, local, resnap_equalise=resnap_equalise)
        bm.save()
