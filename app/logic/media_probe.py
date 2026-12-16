"""Media probe logic and helpers."""

from __future__ import annotations

import json
import os
import re
import subprocess
from typing import Optional
from .binaries import (
    _SUBPROCESS_FLAGS,
    _resolve_binary,
    ffmpeg_available,
    ffprobe_available,
)



def _ffprobe_probe(path: str) -> dict:
    """Reads codec_name/sample_rate/channels/bitrate_kbps for the first
    audio stream via ffprobe's structured JSON output — preferred over
    `_ffmpeg_probe` whenever ffprobe is resolvable (see
    `audio_tools_fully_available`), since it's a real structured read
    rather than regexing ffmpeg's human-readable log text. Returns {} if
    ffprobe isn't available or the probe fails."""
    if not ffprobe_available():
        return {}
    cmd = [
        _resolve_binary("ffprobe"), "-v", "error", "-select_streams", "a:0",
        "-show_entries", "stream=codec_name,sample_rate,channels,bit_rate:format=bit_rate",
        "-of", "json", path,
    ]
    try:
        result = subprocess.run(cmd, check=True, capture_output=True, timeout=30,
                                 creationflags=_SUBPROCESS_FLAGS)
        data = json.loads(result.stdout.decode("utf-8", "ignore"))
    except (subprocess.SubprocessError, OSError, ValueError):
        return {}
    info: dict = {}
    streams = data.get("streams") or []
    if streams:
        s = streams[0]
        if s.get("codec_name"):
            info["codec_name"] = s["codec_name"]
        try:
            info["sample_rate"] = int(s["sample_rate"])
        except (KeyError, TypeError, ValueError):
            pass
        try:
            info["channels"] = int(s["channels"])
        except (KeyError, TypeError, ValueError):
            pass
        try:
            info["bitrate_kbps"] = round(int(s["bit_rate"]) / 1000)
        except (KeyError, TypeError, ValueError):
            pass
    if "bitrate_kbps" not in info:
        try:
            info["bitrate_kbps"] = round(int(data["format"]["bit_rate"]) / 1000)
        except (KeyError, TypeError, ValueError):
            pass
    return info


def _ffmpeg_probe(path: str) -> dict:
    """Reads codec_name/sample_rate/channels/bitrate_kbps for the first
    audio stream by parsing ffmpeg's own `-i` banner (its stderr output) —
    the fallback for when ffprobe isn't resolvable, since ffmpeg.exe alone
    is the one binary this app can always assume is present. Returns {}
    (not raising) if ffmpeg can't be run or nothing could be parsed —
    every caller treats a missing field as "unknown" and reacts
    accordingly rather than failing outright."""
    if not ffmpeg_available():
        return {}
    try:
        result = subprocess.run([_resolve_binary("ffmpeg"), "-hide_banner", "-i", path],
                                 capture_output=True, timeout=30,
                                 creationflags=_SUBPROCESS_FLAGS)
    except (subprocess.SubprocessError, OSError):
        return {}
    text = result.stderr.decode("utf-8", "ignore")
    info: dict = {}
    stream_match = re.search(r"Stream #\d+:\d+(?:\([^)]*\))?(?:\[[^\]]*\])?:\s*Audio:\s*(.*)", text)
    if stream_match:
        rest = stream_match.group(1)
        first_field = rest.split(",", 1)[0].split()
        if first_field:
            info["codec_name"] = first_field[0]
        hz = re.search(r"(\d+)\s*Hz", rest)
        if hz:
            info["sample_rate"] = int(hz.group(1))
        if re.search(r"\bmono\b", rest):
            info["channels"] = 1
        elif re.search(r"\bstereo\b", rest):
            info["channels"] = 2
        kbps = re.search(r"(\d+)\s*kb/s", rest)
        if kbps:
            info["bitrate_kbps"] = int(kbps.group(1))
    if "bitrate_kbps" not in info:
        fmt_match = re.search(r"\bbitrate:\s*(\d+)\s*kb/s", text)
        if fmt_match:
            info["bitrate_kbps"] = int(fmt_match.group(1))
    return info


def _probe_audio(path: str) -> dict:
    """Best available probe of the source's codec/sample_rate/channels/
    bitrate — ffprobe first (structured, more reliable — see
    `_ffprobe_probe`), falling back to parsing ffmpeg's own `-i` banner
    when ffprobe isn't resolvable."""
    info = _ffprobe_probe(path)
    return info if info else _ffmpeg_probe(path)


def _probe_audio_stream_info(path: str) -> Optional[dict]:
    """codec_name/sample_rate/channels for the first audio stream, or None
    if any of those three couldn't be determined."""
    info = _probe_audio(path)
    if "codec_name" in info and "sample_rate" in info and "channels" in info:
        return info
    return None


def get_audio_bitrate_kbps(path: str) -> Optional[int]:
    """The audio bitrate in kbps (see `_probe_audio`), or None if it
    couldn't be determined."""
    return _probe_audio(path).get("bitrate_kbps")


def _ffprobe_probe_video_duration(path: str) -> Optional[float]:
    """Total duration in seconds via ffprobe's structured JSON output —
    used to convert the Taiko Video Resizer's size budget into a two-pass
    target bitrate (see _encode_taiko_video_two_pass). None if ffprobe
    isn't available or the probe fails."""
    if not ffprobe_available():
        return None
    cmd = [
        _resolve_binary("ffprobe"), "-v", "error",
        "-show_entries", "format=duration", "-of", "json", path,
    ]
    try:
        result = subprocess.run(cmd, check=True, capture_output=True, timeout=30,
                                 creationflags=_SUBPROCESS_FLAGS)
        data = json.loads(result.stdout.decode("utf-8", "ignore"))
    except (subprocess.SubprocessError, OSError, ValueError):
        return None
    try:
        return float(data["format"]["duration"])
    except (KeyError, TypeError, ValueError):
        return None


def _ffmpeg_probe_video_duration(path: str) -> Optional[float]:
    """Fallback for when ffprobe isn't resolvable — parses ffmpeg's own
    `-i` banner (stderr) for the overall `Duration: HH:MM:SS.ss` line,
    same spirit as _ffmpeg_probe_video_height."""
    if not ffmpeg_available():
        return None
    try:
        result = subprocess.run([_resolve_binary("ffmpeg"), "-hide_banner", "-i", path],
                                 capture_output=True, timeout=30,
                                 creationflags=_SUBPROCESS_FLAGS)
    except (subprocess.SubprocessError, OSError):
        return None
    text = result.stderr.decode("utf-8", "ignore")
    match = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", text)
    if not match:
        return None
    h, m, s = match.groups()
    return int(h) * 3600 + int(m) * 60 + float(s)


def probe_video_duration_seconds(path: str) -> Optional[float]:
    """Best available probe of a video file's total duration — ffprobe
    first, falling back to parsing ffmpeg's own `-i` banner when ffprobe
    isn't resolvable. None if neither is resolvable, the file doesn't
    exist, or the probe otherwise fails — resize_taiko_video just leaves
    the quality-first CRF pass in place (even if oversized) in that case,
    since there's no duration to convert a size budget into a bitrate."""
    return probe_media_duration_seconds(path)


def probe_media_duration_seconds(path: str) -> Optional[float]:
    """Audio or video container duration via ffprobe, then ffmpeg; None on failure."""
    if not path or not os.path.isfile(path):
        return None
    return _ffprobe_probe_video_duration(path) or _ffmpeg_probe_video_duration(path)


def _ffprobe_probe_video_height(path: str) -> Optional[int]:
    """The first video stream's pixel height via ffprobe's structured JSON
    output — used to compute the Taiko Video SB Code's Scale value (see
    compute_video_sb_scale). None if ffprobe isn't available or the probe
    fails."""
    if not ffprobe_available():
        return None
    cmd = [
        _resolve_binary("ffprobe"), "-v", "error", "-select_streams", "v:0",
        "-show_entries", "stream=height", "-of", "json", path,
    ]
    try:
        result = subprocess.run(cmd, check=True, capture_output=True, timeout=30,
                                 creationflags=_SUBPROCESS_FLAGS)
        data = json.loads(result.stdout.decode("utf-8", "ignore"))
    except (subprocess.SubprocessError, OSError, ValueError):
        return None
    streams = data.get("streams") or []
    if streams:
        try:
            return int(streams[0]["height"])
        except (KeyError, TypeError, ValueError):
            return None
    return None


def _ffmpeg_probe_video_height(path: str) -> Optional[int]:
    """Fallback for when ffprobe isn't resolvable — parses ffmpeg's own
    `-i` banner (stderr) for the first Video stream's WxH, same spirit as
    _ffmpeg_probe's audio-banner parsing."""
    if not ffmpeg_available():
        return None
    try:
        result = subprocess.run([_resolve_binary("ffmpeg"), "-hide_banner", "-i", path],
                                 capture_output=True, timeout=30,
                                 creationflags=_SUBPROCESS_FLAGS)
    except (subprocess.SubprocessError, OSError):
        return None
    text = result.stderr.decode("utf-8", "ignore")
    stream_match = re.search(r"Stream #\d+:\d+(?:\([^)]*\))?(?:\[[^\]]*\])?:\s*Video:\s*(.*)", text)
    if not stream_match:
        return None
    dims = re.search(r"(\d+)x(\d+)", stream_match.group(1))
    if not dims:
        return None
    return int(dims.group(2))


def probe_video_height(path: str) -> Optional[int]:
    """Best available probe of a video file's native pixel height —
    ffprobe first, falling back to parsing ffmpeg's own `-i` banner when
    ffprobe isn't resolvable. None if neither is resolvable, the file
    doesn't exist, or the probe otherwise fails — callers fall back to
    VIDEO_SB_SCALE_DEFAULT in that case (see compute_video_sb_scale)."""
    if not path or not os.path.isfile(path):
        return None
    return _ffprobe_probe_video_height(path) or _ffmpeg_probe_video_height(path)
