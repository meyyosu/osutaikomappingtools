"""Timing state logic and helpers."""

from __future__ import annotations

from typing import List, Optional
import osu_parser
from osu_parser import TimingPoint



# =============================================================================
# Volume / Kiai Copier
# =============================================================================
def _effective_beat_length_at(time: float, timing_points: List[TimingPoint]) -> float:
    """Returns the beatLength that's actually in effect at `time` on a
    given timeline (the most recent green line at or before `time`, else
    osu!'s default of -100 / 1.0x if none precede it)."""
    candidates = [tp for tp in timing_points if tp.uninherited == 0 and tp.time <= time + 1e-6]
    if not candidates:
        return -100.0
    return max(candidates, key=lambda t: t.time).beat_length


def _effective_state_at(time: float, timing_points: List[TimingPoint]):
    """Returns (sample_set, sample_index, volume, effects) in effect at
    `time` — from the most recent timing point (red or green) at or before
    it, else osu!'s defaults."""
    candidates = [tp for tp in timing_points if tp.time <= time + 1e-6]
    if not candidates:
        return (1, 0, 100, 0)
    latest = max(candidates, key=lambda t: t.time)
    return (latest.sample_set, latest.sample_index, latest.volume, latest.effects)


def _kiai_changing_greens(points: List[TimingPoint]) -> List[TimingPoint]:
    """Returns only the green lines where the kiai bit (effects & 1)
    actually toggles compared to whatever was in effect immediately before
    them — the genuine kiai start/end points, not every green line."""
    ordered = sorted(points, key=lambda t: t.time)
    result = []
    last_kiai = None
    for tp in ordered:
        kiai = tp.effects & 1
        if tp.uninherited == 0 and (last_kiai is None or kiai != last_kiai):
            result.append(tp)
        last_kiai = kiai
    return result


def _closest_timing_point(time: float, points: List[TimingPoint]) -> Optional[TimingPoint]:
    if not points:
        return None
    best = points[0]
    best_dist = abs(points[0].time - time)
    for p in points:
        d = abs(p.time - time)
        if d < best_dist:
            best_dist = d
            best = p
    return best


def _kiai_state_before(points: List[TimingPoint], time: float) -> int:
    """The kiai bit in effect strictly before `time` — naturally skips any
    timing point (including a red line) sitting exactly at `time`, since
    those are excluded by the strict `<`."""
    candidates = [tp for tp in points if tp.time < time - 1e-3]
    if not candidates:
        return 0
    return max(candidates, key=lambda t: t.time).effects & 1


def _governing_beat_length(time: float, timing_points: List[TimingPoint]) -> float:
    """The actual ms-per-beat (from the governing red line) in effect at
    `time` — unlike a green line's beatLength, which encodes SV, not BPM.
    Falls back to a plain 120 BPM (500ms/beat) if the map somehow has no
    red line at all, which shouldn't normally happen."""
    uninherited = sorted([tp for tp in timing_points if tp.uninherited == 1], key=lambda t: t.time)
    gov = osu_parser._governing_timing_point(time, uninherited)
    return gov.beat_length if gov else 500.0
