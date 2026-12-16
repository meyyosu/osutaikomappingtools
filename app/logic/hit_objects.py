"""Hit objects logic and helpers."""

from __future__ import annotations

from typing import Optional
from osu_parser import Beatmap, HitObject
from .timing_state import (
    _effective_beat_length_at,
    _governing_beat_length,
)



def _hit_object_end_time_ms(ho: HitObject, bm: Beatmap) -> float:
    """A hit object's own end point — its tail for a slider/spinner/hold,
    or just its start time for a plain note. Mirrors the slider-length
    math insert_pattern_into_map uses, solved forward here instead of
    backward: duration = slides * length / (SliderMultiplier * 100 * SV)
    * beatLength."""
    if _has_absolute_end_time(ho.obj_type):
        try:
            end_time, _ = _split_absolute_end_time(ho.remainder)
            return end_time
        except ValueError:
            return ho.time
    if ho.obj_type & 2:  # slider
        parts = ho.remainder.split(",")
        try:
            slides = int(float(parts[1])) if len(parts) > 1 else 1
            length = float(parts[2]) if len(parts) > 2 else 0.0
        except (ValueError, IndexError):
            return ho.time
        sv_beat_length = _effective_beat_length_at(ho.time, bm.timing_points)
        sv = -100.0 / sv_beat_length if sv_beat_length else 1.0
        try:
            slider_multiplier = float(bm.get_kv("Difficulty", "SliderMultiplier") or "1.4")
        except ValueError:
            slider_multiplier = 1.4
        pixels_per_beat = slider_multiplier * 100 * sv
        beat_length_here = _governing_beat_length(ho.time, bm.timing_points)
        duration_ms = (slides * length * beat_length_here / pixels_per_beat) if pixels_per_beat else 0.0
        return ho.time + duration_ms
    return ho.time


def get_map_end_time_ms(bm: Beatmap) -> Optional[float]:
    """The map's final note timestamp — a slider/spinner/hold's tail, not
    just its head. None if the map has no hit objects at all."""
    if not bm.hit_objects:
        return None
    return max(_hit_object_end_time_ms(ho, bm) for ho in bm.hit_objects)


def _split_absolute_end_time(remainder: str) -> tuple:
    """A spinner/hold-note's `remainder` starts with its EndTime as a raw
    absolute millisecond value ('endTime,hitSample...') — unlike a
    slider's length, which is spatial and doesn't need adjusting when the
    object moves in time, this does. Returns (end_time, rest_of_remainder)."""
    parts = remainder.split(",", 1)
    return float(parts[0]), (parts[1] if len(parts) > 1 else "")


def _has_absolute_end_time(obj_type: int) -> bool:
    return bool(obj_type & 8) or bool(obj_type & 0x80)  # spinner or hold note
