"""Pure, time-weighted section analysis. All times are milliseconds.

Density counts native taiko circles once (including finishers), never roll or
spinner ticks. Targets and repeated-section relationships are read-only inputs.
"""
from __future__ import annotations

from bisect import bisect_left, bisect_right
from dataclasses import dataclass
import math
from typing import Sequence


@dataclass(frozen=True)
class Sample:
    start: float
    end: float
    raw: float
    normalized: float = 0


@dataclass(frozen=True)
class Timeline:
    samples: tuple[Sample, ...]
    reference: float
    active: tuple[tuple[float, float], ...]


@dataclass(frozen=True)
class Statistics:
    active_ms: float = 0
    average: float = 0
    raw_average: float = 0
    median: float = 0
    p10: float = 0
    p90: float = 0
    stddev: float = 0
    peak: float = 0
    raw_peak: float = 0
    raw_median: float = 0
    raw_p10: float = 0
    raw_p90: float = 0
    raw_stddev: float = 0
    deviation: float = 0
    coverage: float = 0
    fluctuation: float = 0


@dataclass(frozen=True)
class Warning:
    kind: str
    severity: str
    section_id: int
    metric: str
    start: float
    end: float
    intended: float
    actual: float
    explanation: str


@dataclass(frozen=True)
class Thresholds:
    minor: float = 10
    major: float = 20
    tolerance: float = 15
    low_coverage: float = 50
    spread: float = 35
    strong_spread: float = 50
    excursion: float = 30
    sustained_ms: float = 1000
    minimum_active_ms: float = 2000

    def __post_init__(self):
        if any(not math.isfinite(v) or v < 0 for v in vars(self).values()):
            raise ValueError("Thresholds must be finite and nonnegative.")
        if self.major < self.minor or self.strong_spread < self.spread:
            raise ValueError("Major thresholds must be at least minor thresholds.")


@dataclass(frozen=True)
class SectionResult:
    section_id: int
    start: float
    end: float
    target: float | None
    metrics: dict[str, Statistics]
    warnings: tuple[Warning, ...]


def weighted_percentile(values: Sequence[tuple[float, float]], fraction: float) -> float:
    """Duration-weighted inverse empirical CDF; zero weights are ignored."""
    ordered = sorted((v, w) for v, w in values if w > 0 and math.isfinite(v))
    total = sum(w for _, w in ordered)
    if not total:
        return 0
    cutoff, cumulative = max(0, min(1, fraction)) * total, 0
    for index, (value, weight) in enumerate(ordered):
        cumulative += weight
        if fraction == .5 and math.isclose(cumulative, cutoff, abs_tol=1e-7) and index+1 < len(ordered):
            return (value + ordered[index+1][0]) / 2
        if cumulative >= cutoff:
            return value
    return ordered[-1][0]


def merge_ranges(ranges):
    merged = []
    for start, end in sorted(ranges):
        if end <= start:
            continue
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(end, merged[-1][1]))
        else:
            merged.append((start, end))
    return tuple(merged)


def subtract_ranges(ranges, breaks):
    result = list(ranges)
    for left, right in merge_ranges(breaks):
        result = [(a, b) for start, end in result
                  for a, b in ((start, min(end, left)), (max(start, right), end)) if b > a]
    return tuple(result)


def measure_at(timing_points, time):
    reds = [p for p in timing_points if p.uninherited == 1 and
            math.isfinite(p.time) and math.isfinite(p.beat_length) and p.beat_length > 0]
    reds.sort(key=lambda p: p.time)
    index = bisect_right([p.time for p in reds], time) - 1
    point = reds[max(0, index)] if reds else None
    return max(250, min(8000, point.beat_length * max(1, min(16, point.meter)))) if point else 2000


def break_ranges(beatmap):
    result = []
    for line in beatmap.sections.get("Events", []):
        parts = line.split(",")
        if len(parts) >= 3 and parts[0].strip() in ("2", "Break"):
            try:
                a, b = float(parts[1]), float(parts[2])
                if math.isfinite(a) and math.isfinite(b) and b > a:
                    result.append((a, b))
            except ValueError:
                pass
    return merge_ranges(result)


def density_timeline(beatmap, duration: float, window_ms: float | None = None,
                     step_ms: float = 100) -> Timeline:
    if not math.isfinite(duration) or duration < 0:
        raise ValueError("Invalid song duration.")
    if step_ms <= 0 or not math.isfinite(step_ms):
        raise ValueError("Invalid sample step.")
    if window_ms is not None and (window_ms <= 0 or not math.isfinite(window_ms)):
        raise ValueError("Invalid density window.")
    notes = sorted(o.time for o in beatmap.hit_objects if o.obj_type & 1 and
                   math.isfinite(o.time) and 0 <= o.time < duration)
    support = lambda t: measure_at(beatmap.timing_points, t)
    measure = lambda t: window_ms or support(t)
    # One local measure of support around each note; long unmapped gaps and
    # explicit breaks are excluded from target averages, but graphed as zero.
    active = subtract_ranges(merge_ranges((max(0, t - support(t) / 2),
                                          min(duration, t + support(t) / 2)) for t in notes),
                             break_ranges(beatmap))
    edges = {0., duration}
    edges.update(min(duration, i * step_ms) for i in range(1, math.ceil(duration / step_ms)))
    edges.update(t for r in active for t in r)
    edges.update(p.time for p in beatmap.timing_points if p.uninherited == 1 and 0 < p.time < duration)
    samples = []
    for start, end in zip(sorted(edges), sorted(edges)[1:]):
        center = (start + end) / 2
        window = measure(center)
        left, right = max(0, center - window / 2), min(duration, center + window / 2)
        count = bisect_left(notes, right) - bisect_left(notes, left)
        samples.append(Sample(start, end, count * 1000 / max(1, right - left)))
    return normalize(samples, active)


def clipped_samples(samples, active, start=0, end=math.inf):
    """Intersect chronological samples with active spans in linear time."""
    index = 0
    for sample in samples:
        if sample.end <= start:
            continue
        if sample.start >= end:
            break
        while index < len(active) and active[index][1] <= sample.start:
            index += 1
        scan = index
        while scan < len(active) and active[scan][0] < sample.end:
            a = max(start, sample.start, active[scan][0])
            b = min(end, sample.end, active[scan][1])
            if b > a:
                yield Sample(a, b, sample.raw, sample.normalized)
            scan += 1


def normalize(samples, active) -> Timeline:
    clean = tuple(Sample(s.start, s.end, max(0, s.raw) if math.isfinite(s.raw) else 0)
                  for s in samples if s.end > s.start)
    reference = weighted_percentile([(s.raw, s.end - s.start)
                                     for s in clipped_samples(clean, active)], .95)
    return Timeline(tuple(Sample(s.start, s.end, s.raw,
                                 min(100, s.raw / reference * 100) if reference > 0 else 0)
                          for s in clean), reference, tuple(active))


def aggregate(timeline, start, end, target, tolerance=15) -> Statistics:
    samples = list(clipped_samples(timeline.samples, timeline.active, start, end))
    total = sum(s.end - s.start for s in samples)
    if not total:
        return Statistics()
    vals = [(s.normalized, s.end - s.start) for s in samples]
    raws = [(s.raw, s.end - s.start) for s in samples]
    avg = sum(v * w for v, w in vals) / total
    raw_avg = math.fsum(v * (w / total) for v, w in raws)
    p10, p90 = (weighted_percentile(vals, f) for f in (.1, .9))
    return Statistics(total, avg, raw_avg, weighted_percentile(vals, .5), p10, p90,
                      math.sqrt(sum((v - avg) ** 2 * w for v, w in vals) / total),
                      max(v for v, _ in vals), max(v for v, _ in raws),
                      weighted_percentile(raws, .5), weighted_percentile(raws, .1),
                      weighted_percentile(raws, .9),
                      math.hypot(*((v - raw_avg) * math.sqrt(w / total) for v, w in raws)),
                      avg - target if target is not None else 0,
                      sum(w for v, w in vals if target is not None and abs(v - target) <= tolerance)
                      / total * 100, p90 - p10)


def detect_warnings(section_id, start, end, target, metric, timeline, stats, thresholds):
    t = thresholds
    if target is None or not stats.active_ms or stats.active_ms < t.minimum_active_ms:
        return ()
    result = []
    def add(kind, severity, a, b, actual, text):
        result.append(Warning(kind, severity, section_id, metric, a, b, target, actual, text))
    if abs(stats.deviation) >= t.minor:
        direction = "Under target" if stats.deviation < 0 else "Over target"
        add("target", "major" if abs(stats.deviation) >= t.major else "minor", start, end,
            stats.average, f"{direction} by {abs(stats.deviation):.1f} points (active-time average).")
    if stats.coverage < t.low_coverage:
        add("coverage", "advisory", start, end, stats.coverage,
            f"Only {stats.coverage:.1f}% of active time is within ±{t.tolerance:g} of target.")
    # Median filtering suppresses short accents and alternating patterns. A
    # broader local median provides context; neither window crosses a section.
    samples = list(clipped_samples(timeline.samples, timeline.active, start, end))
    starts, ends = [s.start for s in samples], [s.end for s in samples]
    def median_window(center, width, left, right):
        left, right = max(left, center-width/2), min(right, center+width/2)
        subset = samples[bisect_right(ends, left):bisect_left(starts, right)]
        return weighted_percentile([(s.normalized, min(s.end, right) - max(s.start, left))
                                    for s in subset], .5)
    runs = []
    smoothed = []
    active_index = 0
    for s in samples:
        center = (s.start + s.end) / 2
        while active_index < len(timeline.active) and timeline.active[active_index][1] <= center:
            active_index += 1
        if active_index >= len(timeline.active):
            break
        left, right = timeline.active[active_index]
        left, right = max(start, left), min(end, right)
        value = median_window(center, 1000, left, right)
        smoothed.append((value, s.end-s.start))
        if center - left < 500 or right - center < 500:
            continue
        baseline = median_window(center, 8000, left, right)
        if abs(value - baseline) > t.excursion:
            direction = 1 if value > baseline else -1
            if runs and runs[-1][2] == direction and abs(runs[-1][1] - s.start) < 1e-6:
                runs[-1] = (runs[-1][0], s.end, direction, value)
            else:
                runs.append((s.start, s.end, direction, value))
    spread = weighted_percentile(smoothed, .9) - weighted_percentile(smoothed, .1)
    if spread > t.spread:
        add("balance", "major" if spread > t.strong_spread else "minor", start, end,
            spread, f"Median-filtered P90−P10 spread is {spread:.1f} points; review musical intent.")
    for a, b, _, value in runs:
        if b - a >= t.sustained_ms:
            add("local", "advisory", a, b, value,
                f"Sustained excursion from the local median for {(b-a)/1000:.1f}s; review this passage.")
    return tuple(result)


def analyze_sections(plan, timelines: dict[str, Timeline], thresholds=Thresholds()):
    boundaries = [plan.get("start_ms", 0), *plan["splits_ms"], plan["duration_ms"]]
    targets = plan.get("density_targets")
    results = []
    for i, (start, end) in enumerate(zip(boundaries, boundaries[1:])):
        target = targets[i] if targets is not None else None
        stats = {name: aggregate(line, start, end, target, thresholds.tolerance)
                 for name, line in timelines.items()}
        warnings = tuple(w for name, line in timelines.items() for w in detect_warnings(
            i + 1, start, end, target, name, line, stats[name], thresholds))
        results.append(SectionResult(i + 1, start, end, target, stats, warnings))
    return tuple(results)
