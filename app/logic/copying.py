"""Copying logic and helpers."""

from __future__ import annotations

import os
from bisect import bisect_right
from typing import List
from osu_parser import Beatmap, TimingPoint, stable_round
from .timing_state import (
    _effective_beat_length_at,
    _effective_state_at,
    _kiai_changing_greens,
)



def copy_volumes(folder: str, source_diff: str, target_diffs: List[str]):
    """Copy the source volume timeline, inserting missing transitions only."""
    src = Beatmap(os.path.join(folder, source_diff))
    if not src.timing_points:
        return

    # Match the timestamps written by Beatmap.save(). At a shared timestamp,
    # the last point in file order supplies the effective volume (including
    # a green line overriding a red line). Both line types can change volume.
    source_volumes = {}
    for tp in sorted(src.timing_points, key=lambda t: t.time):
        source_volumes[stable_round(tp.time)] = tp.volume
    source_times = sorted(source_volumes)
    volumes = [source_volumes[t] for t in source_times]
    changes = []
    previous_volume = 100  # osu!'s volume before any timing point
    for t, volume in zip(source_times, volumes):
        if volume != previous_volume:
            changes.append((t, volume))
        previous_volume = volume

    for fname in target_diffs:
        path = os.path.join(folder, fname)
        bm = Beatmap(path)
        target_points = sorted(bm.timing_points, key=lambda t: t.time)
        target_times = [stable_round(tp.time) for tp in target_points]

        # A target point must never pick up a future source volume.
        for tp in target_points:
            index = bisect_right(source_times, stable_round(tp.time)) - 1
            tp.volume = volumes[index] if index >= 0 else 100

        # Reproduce every missing transition at its actual time, preserving
        # all other target state. A red line resets inherited SV to 1x.
        existing_times = set(target_times)
        for t, volume in changes:
            if t in existing_times:
                continue
            index = bisect_right(target_times, t) - 1
            prior = target_points[index] if index >= 0 else None
            new_tp = TimingPoint(
                time=float(t),
                beat_length=prior.beat_length if prior is not None and prior.uninherited == 0 else -100.0,
                meter=prior.meter if prior is not None else 4,
                sample_set=prior.sample_set if prior is not None else 1,
                sample_index=prior.sample_index if prior is not None else 0,
                volume=volume,
                uninherited=0,
                effects=prior.effects if prior is not None else 0,
            )
            bm.timing_points.append(new_tp)
            existing_times.add(t)

        bm.save()


def copy_kiai(folder: str, source_diff: str, target_diffs: List[str]):
    """Copies kiai time (the effects bit 0 toggle) from a source diff onto
    the target diffs — separate from volume copying, and only touches the
    kiai bit: sample set, volume, and scroll velocity in the target are
    left exactly as they already were, both on matched existing timing
    points and on any newly-inserted ones."""
    src = Beatmap(os.path.join(folder, source_diff))
    src_points = sorted(src.timing_points, key=lambda t: t.time)
    src_kiai_greens = _kiai_changing_greens(src_points)

    for fname in target_diffs:
        path = os.path.join(folder, fname)
        bm = Beatmap(path)

        # Set the kiai bit on every target timing point to whatever the
        # source's kiai state actually was AT that point's own time — the
        # most recent source point at-or-before it (the "governing" state),
        # not merely whichever source point happens to be nearest in raw
        # time distance. Matching by nearest-distance let a target point
        # "see into the future": a point sitting inside an active kiai
        # section but closer in time to the upcoming off-toggle than to the
        # on-toggle that started it would get switched off early, while a
        # point just past the off-toggle could stay matched to an earlier
        # on-toggle if it happened to be numerically closer to it than to
        # the off-toggle — silently dropping the off transition depending
        # on how densely the target's own timing points happened to be
        # spaced. Every other bit of `effects` (and every other field) is
        # left untouched.
        for tp in bm.timing_points:
            _, _, _, src_effects = _effective_state_at(tp.time, src_points)
            src_kiai = src_effects & 1
            tp.effects = (tp.effects & ~1) | src_kiai

        # Add a new green line for any source kiai toggle point that has
        # no counterpart at all in the target, so a kiai section that only
        # exists as a standalone green line in the source still gets
        # reproduced. The new line preserves whatever sample
        # set/volume/scroll velocity is already in effect in the target at
        # that point — only the kiai bit is actually new.
        existing_times = {round(tp.time) for tp in bm.timing_points}
        for src_tp in src_kiai_greens:
            t = round(src_tp.time)
            if t in existing_times:
                continue
            sample_set, sample_index, volume, effects = _effective_state_at(t, bm.timing_points)
            src_kiai = src_tp.effects & 1
            new_tp = TimingPoint(
                time=float(t),
                beat_length=_effective_beat_length_at(t, bm.timing_points),
                meter=4,
                sample_set=sample_set,
                sample_index=sample_index,
                volume=volume,
                uninherited=0,
                effects=(effects & ~1) | src_kiai,
            )
            bm.timing_points.append(new_tp)
            existing_times.add(t)

        bm.save()
