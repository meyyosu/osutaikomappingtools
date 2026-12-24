"""Local official-ruleset bridge, validation and bounded content-based cache."""
from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass
import hashlib
import json
import math
from pathlib import Path
import subprocess
import sys
import threading

from logic.strain_helper import find_strain_helper
from section_intensity import Sample, Timeline, normalize


@dataclass(frozen=True)
class StrainData:
    engine: str
    combination: str
    skills: dict[str, tuple[Sample, ...]]
    scales: dict[str, float]
    combined_names: tuple[str, ...]


class StrainUnavailable(RuntimeError):
    pass


def helper_command():
    path = find_strain_helper()
    if path is None:
        if getattr(sys, "frozen", False):
            raise StrainUnavailable("The bundled Strain Helper is missing. Use a complete Windows build to view "
                                    "difficulty strain. Note density is available now.")
        raise StrainUnavailable("Build Strain Helper with tools/strain_helper/build.ps1 to view difficulty strain. "
                                "Note density is available now.")
    return [str(path)]


def decode_strains(payload) -> StrainData:
    if not isinstance(payload, dict) or payload.get("version") != 1 or not isinstance(payload.get("skills"), list):
        raise StrainUnavailable("Unsupported difficulty helper output.")
    skills, scales, included = {}, {}, []
    for item in payload["skills"]:
        if not isinstance(item, dict):
            raise StrainUnavailable("Invalid difficulty skill data.")
        name = item["name"]
        if not isinstance(name, str) or name in skills:
            raise StrainUnavailable("Invalid difficulty skill name.")
        scale = float(item["scale"])
        if not math.isfinite(scale) or scale < 0:
            raise StrainUnavailable("Invalid difficulty skill scale.")
        samples, previous = [], -math.inf
        for a, b, value in item["intervals"]:
            if any(not math.isfinite(v) for v in (a, b, value)) or b < a or a < previous or value < 0:
                raise StrainUnavailable("Non-chronological or invalid difficulty intervals.")
            if b > a:
                samples.append(Sample(a, b, value))
            previous = b
        skills[name], scales[name] = tuple(samples), scale
        if item.get("combine", True):
            included.append(name)
    return StrainData(str(payload.get("engine", "osu!taiko")), str(payload.get("combination", "")),
                      skills, scales, tuple(included))


_cache = OrderedDict()
_lock = threading.Lock()


def extract_strains(path, cancel=None) -> StrainData:
    command = helper_command()
    # Include helper identity to invalidate after a ruleset upgrade.
    identities = []
    for file in (Path(command[0]), Path(command[0]).with_suffix(".dll"),
                 Path(command[0]).parent / "osu.Game.Rulesets.Taiko.dll"):
        if file.is_file():
            stat = file.stat()
            identities.extend((stat.st_mtime_ns, stat.st_size))
    key = (hashlib.sha256(Path(path).read_bytes()).digest(), *identities)
    with _lock:
        if key in _cache:
            _cache.move_to_end(key)
            return _cache[key]
    try:
        import time
        deadline = time.monotonic() + 90
        with subprocess.Popen([*command, str(Path(path).resolve())], stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, text=True, encoding="utf-8",
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as process:
            while True:
                if (cancel is not None and cancel.is_set()) or time.monotonic() >= deadline:
                    process.kill()
                    process.communicate()
                    raise StrainUnavailable("Difficulty calculation cancelled or timed out.")
                try:
                    stdout, stderr = process.communicate(timeout=.2)
                    break
                except subprocess.TimeoutExpired:
                    continue
            if process.returncode:
                raise StrainUnavailable("Difficulty helper: " + stderr.strip()[:1200])
        result = decode_strains(json.loads(stdout))
    except (OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired) as error:
        raise StrainUnavailable(f"Difficulty strain unavailable: {error}") from error
    with _lock:
        _cache[key] = result
        while len(_cache) > 8:
            _cache.popitem(last=False)
    return result


def strain_timelines(data: StrainData, duration, active):
    """Align skill intervals and average ruleset-weighted primary strains.

    Normalize only after averaging raw values, so negligible skills do not
    get equal weight merely because their own tiny values normalize to 100.
    """
    edges = {0, duration}
    for samples in data.skills.values():
        edges.update(t for s in samples for t in (s.start, s.end) if 0 < t < duration)
    ordered = sorted(edges)
    combined, aligned = [], {name: [] for name in data.skills}
    indices = {name: 0 for name in data.skills}
    for a, b in zip(ordered, ordered[1:]):
        combined_value = 0
        for name, samples in data.skills.items():
            index = indices[name]
            while index < len(samples) and samples[index].end <= a:
                index += 1
            indices[name] = index
            value = samples[index].raw if index < len(samples) and samples[index].start <= a else 0
            aligned[name].append(Sample(a, b, value))
            if name in data.combined_names:
                combined_value += value * data.scales[name] / max(1, len(data.combined_names))
        if not math.isfinite(combined_value):
            raise StrainUnavailable("The difficulty helper returned out-of-range strain values.")
        combined.append(Sample(a, b, combined_value))
    return normalize(combined, active), {name: normalize(samples, active) for name, samples in aligned.items()}
