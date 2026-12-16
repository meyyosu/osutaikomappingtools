"""Sections logic and helpers."""

from __future__ import annotations

import math
import osu_parser
from osu_parser import stable_round



def normalize_section_splits(splits, duration_ms):
    """Validate and order internal section boundaries in source-song ms.

    The plan stores internal splits only, with implicit start and end boundaries.
    An empty list is a valid, explicitly configured single-section song.
    """
    if not isinstance(splits, (list, tuple)):
        raise ValueError("Section splits must be a list of timestamps.")
    if not math.isfinite(duration_ms) or duration_ms <= 0:
        raise ValueError("The song duration must be positive.")
    result = set()
    for value in splits:
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise ValueError("Section splits must contain finite timestamps.")
        value = stable_round(value)
        if not 0 < value < duration_ms:
            raise ValueError("Split marks must be inside the song.")
        result.add(value)
    return sorted(result)


def section_start_ms(timing_points, duration_ms):
    """First red line before the audio ends, or zero when no timing is usable."""
    return min((tp.time for tp in timing_points
                if tp.uninherited == 1 and tp.beat_length > 0
                and math.isfinite(tp.time) and tp.time < duration_ms), default=0)


def section_plan_at_start(plan, start_ms):
    """Keep the sections that intersect the timed part of a saved plan."""
    removed = sum(split <= start_ms for split in plan["splits_ms"])
    result = dict(plan, start_ms=start_ms, splits_ms=plan["splits_ms"][removed:])
    if removed:
        groups = [[number - removed for number in group if number > removed]
                  for group in plan.get("groups", [])]
        result["groups"] = [group for group in groups if len(group) >= 2]
        if "density_targets" in plan:
            result["density_targets"] = plan["density_targets"][removed:]
    return result


def normalize_section_groups(groups, section_count):
    """Validate disjoint groups of two or more one-based section numbers."""
    if not isinstance(groups, list):
        raise ValueError("Section groups must be a list.")
    normalized, used = [], set()
    for group in groups:
        if not isinstance(group, (list, tuple)) or any(
                isinstance(number, bool) or not isinstance(number, int)
                or not 1 <= number <= section_count for number in group):
            raise ValueError("A group contains an invalid section number.")
        members = sorted(set(group))
        if len(members) < 2:
            raise ValueError("Select at least two sections for each group.")
        if used.intersection(members):
            raise ValueError("A section can belong to only one group.")
        used.update(members)
        normalized.append(members)
    return normalized


def remap_section_groups(groups, old_splits, old_duration, new_splits, new_duration):
    """Retain memberships only for unchanged section spans after division edits."""
    old_bounds = [0] + list(old_splits) + [old_duration]
    new_bounds = [0] + list(new_splits) + [new_duration]
    new_sections = {(start, end): i + 1
                    for i, (start, end) in enumerate(zip(new_bounds, new_bounds[1:]))}
    result = []
    for group in groups:
        members = [new_sections[(old_bounds[number - 1], old_bounds[number])]
                   for number in group
                   if (old_bounds[number - 1], old_bounds[number]) in new_sections]
        if len(members) >= 2:
            result.append(sorted(members))
    return result


def normalize_density_targets(targets, section_count):
    """Validate one intensity (0–100) per section without changing saved values."""
    if not isinstance(targets, list) or len(targets) != section_count:
        raise ValueError("Density targets must contain one intensity per section.")
    if any(isinstance(value, bool) or not isinstance(value, (int, float))
           or not math.isfinite(value) or not 0 <= value <= 100 for value in targets):
        raise ValueError("Density intensities must be finite numbers from 0 to 100.")
    return list(targets)


def remap_density_targets(targets, old_splits, old_duration, new_splits, new_duration):
    """Keep configured intensities on unchanged spans; new sections start at 50."""
    old_bounds = [0] + list(old_splits) + [old_duration]
    new_bounds = [0] + list(new_splits) + [new_duration]
    by_span = dict(zip(zip(old_bounds, old_bounds[1:]), targets))
    return [by_span.get(span, 50) for span in zip(new_bounds, new_bounds[1:])]


def update_density_target(targets, groups, section_number, value, mode="copy"):
    """Edit a section and minimally propagate changes through its group.

    In progression mode the edited member anchors the sequence: earlier
    members are capped working backwards, later members floored forwards.
    Unrelated sections and already compatible values remain unchanged.
    """
    result = normalize_density_targets(targets, len(targets))
    groups = normalize_section_groups(groups, len(targets))
    if mode not in ("copy", "progression"):
        raise ValueError("Unknown density group mode.")
    if isinstance(section_number, bool) or not isinstance(section_number, int) or not 1 <= section_number <= len(targets):
        raise ValueError("Invalid density section number.")
    value = normalize_density_targets([value], 1)[0]
    result[section_number - 1] = value
    group = next((members for members in groups if section_number in members), None)
    if group is None:
        return result
    if mode == "copy":
        for number in group:
            result[number - 1] = value
    else:
        anchor = group.index(section_number)
        ceiling = value
        for number in reversed(group[:anchor]):
            ceiling = result[number - 1] = min(result[number - 1], ceiling)
        floor = value
        for number in group[anchor + 1:]:
            floor = result[number - 1] = max(result[number - 1], floor)
    return result


SECTION_DIVISORS = ("None", "1/1", "1/2", "1/3", "1/4", "1/6", "1/8", "1/12")


def snap_section_time(time_ms, timing_points, divisor):
    """Use Timing Editor's uniform subdivisions; None snaps by whole bars."""
    reds = sorted((tp for tp in timing_points if tp.uninherited == 1 and tp.beat_length > 0),
                  key=lambda tp: tp.time)
    red = osu_parser._governing_timing_point(time_ms, reds)
    if red is None:
        return stable_round(time_ms)
    unit = (red.beat_length * max(1, red.meter) if divisor == "None"
            else red.beat_length / int(divisor.split("/")[1]))
    index = stable_round((time_ms - red.time) / unit)
    return math.trunc(math.trunc(red.time) + index * unit)


def section_grid_ticks(timing_points, divisor, start_ms, end_ms, min_spacing_ms=0):
    """Visible (time, kind) ticks: bar, beat or subdivision.

    Time signatures and BPM anchors determine barlines. None only draws
    barlines; the other choices are uniform subdivisions, like Timing Editor.
    Drawing may omit dense subdivisions without changing the snap grid.
    """
    reds = sorted((tp for tp in timing_points
                   if tp.uninherited == 1 and tp.beat_length > 0), key=lambda tp: tp.time)
    ticks = {}
    for i, red in enumerate(reds):
        lo = max(start_ms, math.trunc(red.time) if i else start_ms)
        next_anchor = math.trunc(reds[i + 1].time) if i + 1 < len(reds) else float("inf")
        hi = min(end_ms, next_anchor)
        if lo > hi:
            continue
        anchor = math.trunc(red.time)
        meter = max(1, red.meter)
        denom = None if divisor == "None" else int(divisor.split("/")[1])
        grids = [(red.beat_length * meter, None)]
        if denom is not None:
            if red.beat_length / denom < min_spacing_ms:
                denom = 1
            grids.append((red.beat_length / denom, denom))
        for unit, base in grids:
            if unit < min_spacing_ms:
                continue
            first = math.floor((lo - anchor) / unit) - 1
            last = math.ceil((hi - anchor) / unit) + 1
            for index in range(first, last + 1):
                tick = math.trunc(anchor + index * unit)
                if not (lo <= tick <= hi and tick < next_anchor):
                    continue
                if base is None:
                    if not (index == 0 and red.effects & 8):
                        ticks[tick] = "bar"
                elif ticks.get(tick) != "bar":
                    ticks[tick] = "beat" if index % base == 0 else "subdivision"
    return sorted(ticks.items())
