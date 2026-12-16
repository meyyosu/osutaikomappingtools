"""Volume logic and helpers."""

from __future__ import annotations

import os
from typing import List, Optional
from osu_parser import Beatmap, TimingPoint
from .timing_state import (
    _kiai_state_before,
)



# =============================================================================
# Early Volume Setting
# =============================================================================
VOLUME_THRESHOLD_CHOICES = ["10%", "15%", "20%", "25%", "30%", "35%", "40%"]
EARLY_THRESHOLD_CHOICES = ["10ms", "15ms", "20ms", "25ms", "30ms", "35ms", "40ms"]


def run_early_volume_setting(bm: Beatmap, volume_threshold_pct: float, early_threshold_ms: float,
                              section: Optional[tuple] = None):
    """For every green line whose volume changes by at least
    `volume_threshold_pct` (percentage points) from whatever volume was in
    effect immediately before it, checks whether any note sits in the
    window (line_time - early_threshold_ms, line_time + 5] — i.e. the line
    is within `early_threshold_ms` behind a note, up to 5ms ahead of it.
    If so:
      - normally, the line is moved back to note_time - early_threshold_ms.
      - if the line shares a timestamp with a red line, or is itself a
        kiai toggle, its own timestamp is load-bearing and can't move.
        If one or more other, freely-movable green lines already sit
        within early_threshold_ms just before it, one of those existing
        lines is reused instead of inserting a new one: it takes on the
        pinned line's volume and is pulled back to
        note_time - early_threshold_ms, and any other such lines in that
        same window are deleted outright (they'd otherwise sit
        redundantly between the pushed-early volume and the pinned line's
        own timestamp). Otherwise, a new green line is inserted at
        line_time - early_threshold_ms, inheriting SV/volume from the
        original (pinned) line and kiai from whatever was in effect just
        before it.
    Lines with no note in range, or a change under the threshold, are left
    untouched. `section`, if given, is an inclusive (from_ms, to_ms) range
    restricting which notes count as trigger points. A computed target
    time is never allowed before the map's very first red line — no green
    line may precede it — so it's clamped to that red line's own time
    instead in that case.

    Finally, every new/moved early-volume line acts as an anchor for a
    cleanup sweep: any other green line sitting anywhere from that anchor's
    own timestamp (inclusive) up to early_threshold_ms after it, whose
    volume/kiai/SV/sampleset are all identical to the anchor's, is deleted
    as unused — it no longer changes anything the anchor hasn't already
    established. A real kiai-toggle line is never deleted by this sweep.

    Before any of the above, a red line and green line that share the same
    timestamp but disagree on volume are unified (red follows green) —
    otherwise which one actually governs playback volume at that instant is
    ambiguous, which would skew the "volume change vs. previous" detection
    below."""
    ordered = sorted(bm.timing_points, key=lambda t: t.time)

    for green in ordered:
        if green.uninherited != 0:
            continue
        for red in ordered:
            if red.uninherited == 1 and abs(red.time - green.time) < 1e-3 and red.volume != green.volume:
                red.volume = green.volume

    red_times = {tp.time for tp in ordered if tp.uninherited == 1}
    first_red_time = min(red_times) if red_times else None

    kiai_changing_ids = set()
    last_kiai = None
    for tp in ordered:
        kiai = tp.effects & 1
        if tp.uninherited == 0 and (last_kiai is None or kiai != last_kiai):
            kiai_changing_ids.add(id(tp))
        last_kiai = kiai

    def _is_pinned(t: TimingPoint) -> bool:
        return any(abs(rt - t.time) < 1e-3 for rt in red_times) or id(t) in kiai_changing_ids

    # Volume "change vs. previous" is evaluated per same-timestamp group,
    # not per individual timing point -- a red line and green line sharing
    # a timestamp (see the unify step above) represent a single moment of
    # change together, so a green line there must be compared against
    # whatever governed strictly *before* that shared timestamp, not
    # against its own red-line sibling at the same instant (which would
    # mask a real jump, e.g. 78 -> 48 read as 48 -> 48).
    candidates = []
    prev_volume = 100
    i = 0
    while i < len(ordered):
        t = ordered[i].time
        j = i
        group = []
        while j < len(ordered) and abs(ordered[j].time - t) < 1e-3:
            group.append(ordered[j])
            j += 1
        for tp in group:
            if tp.uninherited == 0 and abs(tp.volume - prev_volume) >= volume_threshold_pct:
                candidates.append(tp)
        prev_volume = group[-1].volume
        i = j

    note_times = sorted(ho.time for ho in bm.hit_objects)
    if section is not None:
        lo, hi = section
        note_times = [t for t in note_times if lo <= t <= hi]
    if not note_times:
        return

    new_lines = []
    consumed_ids = set()
    delete_ids = set()
    anchors = []
    for tp in candidates:
        matches = [nt for nt in note_times if nt - early_threshold_ms < tp.time <= nt + 5]
        if not matches:
            continue
        note_time = min(matches, key=lambda nt: abs(nt - tp.time))
        target_time = note_time - early_threshold_ms
        if first_red_time is not None:
            # No green line may sit before the very first red line.
            target_time = max(target_time, first_red_time)

        if _is_pinned(tp):
            # Prefer folding into an existing, freely-movable green line
            # already sitting within the early threshold just before this
            # one, rather than stacking a brand new line right next to it.
            # If two or more such lines sit in that window, they're all
            # about to be superseded by the same pushed-early volume
            # anyway -- keep just one (moved back, carrying the volume)
            # and delete the rest instead of leaving redundant lines
            # behind.
            in_window = [
                other for other in ordered
                if other is not tp and other.uninherited == 0
                and id(other) not in consumed_ids and not _is_pinned(other)
                and tp.time - early_threshold_ms - 1e-3 <= other.time < tp.time - 1e-3
            ]

            if in_window:
                keep, extras = in_window[0], in_window[1:]
                keep.volume = tp.volume
                keep.time = target_time
                consumed_ids.add(id(keep))
                anchors.append(keep)
                for extra in extras:
                    consumed_ids.add(id(extra))
                    delete_ids.add(id(extra))
            else:
                kiai = _kiai_state_before(ordered, tp.time)
                new_tp = TimingPoint(
                    time=target_time,
                    beat_length=tp.beat_length,
                    meter=4,
                    sample_set=tp.sample_set,
                    sample_index=tp.sample_index,
                    volume=tp.volume,
                    uninherited=0,
                    effects=(tp.effects & ~1) | kiai,
                )
                new_lines.append(new_tp)
                anchors.append(new_tp)
        else:
            tp.time = target_time
            anchors.append(tp)

    bm.timing_points.extend(new_lines)

    # Sweep away now-unused green lines left sitting at or shortly after
    # each new/moved early-volume line: a duplicate that changes nothing
    # beyond what the anchor already established (same volume, kiai,
    # SV and sampleset) contributes nothing and would otherwise remain
    # concurrent with -- or redundantly trailing -- the anchor. The window
    # is inclusive of the anchor's own timestamp (offset 0), not just
    # strictly after it, since duplicates commonly land exactly there
    # (e.g. several identical pinned candidates all clamped to the same
    # timestamp).
    kept_anchor_ids = set()
    for anchor in anchors:
        if id(anchor) in delete_ids:
            continue
        kept_anchor_ids.add(id(anchor))
        for other in bm.timing_points:
            if other is anchor or other.uninherited != 0:
                continue
            oid = id(other)
            if oid in delete_ids or oid in kept_anchor_ids or oid in kiai_changing_ids:
                continue
            if not (anchor.time - 1e-3 <= other.time <= anchor.time + early_threshold_ms + 1e-3):
                continue
            if (other.volume == anchor.volume and other.effects == anchor.effects
                    and other.beat_length == anchor.beat_length
                    and other.sample_set == anchor.sample_set
                    and other.sample_index == anchor.sample_index):
                delete_ids.add(oid)

    if delete_ids:
        bm.timing_points = [t for t in bm.timing_points if id(t) not in delete_ids]


def apply_early_volume_setting(folder: str, diff_files: List[str], volume_threshold_pct: float,
                                early_threshold_ms: float, section: Optional[tuple] = None):
    for fname in diff_files:
        path = os.path.join(folder, fname)
        bm = Beatmap(path)
        run_early_volume_setting(bm, volume_threshold_pct, early_threshold_ms, section)
        bm.save()
