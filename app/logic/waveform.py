"""Waveform logic and helpers."""

from __future__ import annotations

import array
import os
import subprocess
from .binaries import (
    _SUBPROCESS_FLAGS,
    _resolve_binary,
    ffmpeg_available,
)



# =============================================================================
# Advanced Timing editor (screens.AdvancedTimingWindow)
#
# Three pieces:
#   - decode_audio_peaks: a lightweight waveform for the editor's timeline
#     strip (ffmpeg -> mono 8kHz s16le on stdout -> per-bucket peak).
#   - retime_beatmap: the actual "move the map onto new timing" mutation —
#     every red line is rewritten to a new offset/BPM, and every hit
#     object / green line is repositioned to the SAME beat position within
#     its (now differently-timed) section so nothing drifts off the grid.
#   - apply_advanced_timing: the per-diff file wrapper (mirrors apply_offset).
# =============================================================================
_audio_peaks_cache: dict = {}


def decode_audio_peaks(audio_path: str, buckets_per_second: int = 200):
    """Decode `audio_path` to mono low-rate PCM via ffmpeg and return
    `(peaks, duration_ms)` where `peaks` is a list of floats in [0, 1] —
    one per `1/buckets_per_second` second, each the max absolute amplitude
    in that slice. Returns `([], 0.0)` when ffmpeg isn't available or the
    decode fails (the editor still opens, just without a waveform).

    Result is memoised in-process keyed by (abspath, mtime) — the song
    rarely changes during a session and a full decode of a 3-4 min track
    is a noticeable fraction of a second.

    NB: this deliberately does NOT go through `_run_ffmpeg` — that helper
    discards stdout, and the raw PCM stream *is* stdout here."""
    try:
        key = (os.path.abspath(audio_path), os.path.getmtime(audio_path))
    except OSError:
        return [], 0.0
    cached = _audio_peaks_cache.get(key)
    if cached is not None:
        return cached
    if not ffmpeg_available():
        return [], 0.0

    sr = 8000
    cmd = [_resolve_binary("ffmpeg"), "-v", "quiet", "-i", audio_path,
           "-ac", "1", "-ar", str(sr), "-f", "s16le", "-"]
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=600,
                              creationflags=_SUBPROCESS_FLAGS)
    except (subprocess.SubprocessError, OSError):
        return [], 0.0
    raw = proc.stdout or b""
    if len(raw) < 2:
        return [], 0.0

    samples = array.array("h")
    samples.frombytes(raw[: len(raw) - (len(raw) % 2)])
    total = len(samples)
    duration_ms = total / sr * 1000.0
    per_bucket = max(1, sr // max(1, buckets_per_second))
    peaks = []
    for i in range(0, total, per_bucket):
        chunk = samples[i:i + per_bucket]
        if not chunk:
            break
        peaks.append(min(1.0, max(abs(s) for s in chunk) / 32768.0))
    result = (peaks, duration_ms)
    _audio_peaks_cache[key] = result
    return result
