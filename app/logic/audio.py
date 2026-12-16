"""Audio logic and helpers."""

from __future__ import annotations

import os
import subprocess
import uuid
from typing import List, Optional
import osu_parser
from osu_parser import Beatmap
from .binaries import (
    _resolve_binary,
    ffmpeg_available,
)
from .file_ops import (
    _remove_locked_safe,
    _replace_locked_safe,
)
from .media_probe import (
    _probe_audio_stream_info,
    get_audio_bitrate_kbps,
)
from .processes import (
    _run_ffmpeg,
)
from .progress import (
    check_job_cancelled,
)



# =============================================================================
# Offset Shifter
# =============================================================================
SILENCE_LEAD_IN_MS = 1000


def _concat_file_line(path: str) -> str:
    """One `file '...'` line for an ffmpeg concat-demuxer list. Forward
    slashes + an explicit `file:` protocol prefix sidestep ffmpeg's URL
    parser mistaking a Windows drive letter ("C:...") for a scheme."""
    p = path.replace("\\", "/").replace("'", "'\\''")
    return f"file 'file:{p}'\n"


# osu!'s Ranking Criteria caps an Ogg/Vorbis map audio track at 208 kbps
# (and floors it at 128). ffprobe reports the *file* bitrate, which sits a
# hair above the audio payload because of Ogg page overhead, so a request
# pinned to exactly 208 measures ~209 and fails the check — pin the encode
# a few kbps under the cap instead.
OGG_BITRATE_CAP_KBPS = 208
OGG_BITRATE_CAP_MARGIN_KBPS = 8


# codec_name (as reported by ffmpeg's own probe) -> extension whose default
# ffmpeg encoder can regenerate that same codec for the silent lead-in clip.
# .mp3 ONLY — confirmed by direct testing (decode the result and diff the
# PCM samples against the original) that ffmpeg's concat demuxer with
# `-c copy` produces a byte-for-byte-identical mp3 elementary stream, since
# raw MP3 frame concatenation is inherently well-defined with no container
# to worry about. The same technique was also tried for .ogg and is NOT
# safe: an Ogg file has its own container framing (serial numbers, page
# sequencing, granule positions), and naively concatenating two
# independently-encoded Ogg files this way produces an invalid *chained*
# bitstream that decodes with continuous "Overread N bits" errors from the
# second segment onward — i.e. it actively corrupts the real song audio,
# not just a hypothetical risk. Ogg falls through to the re-encode
# fallback below instead.
_SILENCE_CODEC_EXT = {"mp3": ".mp3"}


def add_silence_to_audio(folder: str, silence_ms: int = SILENCE_LEAD_IN_MS) -> str:
    """Prepends `silence_ms` of silence to the map's audio file in place
    (same filename, so every diff's existing AudioFilename reference stays
    valid). Returns the audio filename.

    For .mp3 (see `_SILENCE_CODEC_EXT`), generates a separate silent clip
    matching the source's sample rate/channel count and concatenates it in
    front via ffmpeg's concat demuxer with `-c copy` — the actual song
    audio is stream-copied, never decoded or re-encoded, so it's
    bit-for-bit identical to the original. Everything else (.ogg included
    — see `_SILENCE_CODEC_EXT`'s note on why) falls back to the old
    `adelay`-filter re-encode, at least matched to the source's own
    bitrate (via `get_audio_bitrate_kbps`) so the quality hit from that
    unavoidable single re-encode pass is as small as possible."""
    if not ffmpeg_available():
        raise RuntimeError("ffmpeg not found. Install it automatically from Settings, or place "
                            "ffmpeg.exe next to this app — it doesn't need to be on PATH.")
    audio_file = get_audio_filename(folder)
    if not audio_file:
        raise RuntimeError("No audio file found for this map.")
    src = os.path.join(folder, audio_file)
    if not os.path.exists(src):
        raise RuntimeError(f"Audio file not found: {audio_file}")

    base, ext = os.path.splitext(audio_file)
    pid = os.getpid()
    info = _probe_audio_stream_info(src)
    layout = None
    if info and info["channels"] in (1, 2):
        layout = "mono" if info["channels"] == 1 else "stereo"
    codec_ext = _SILENCE_CODEC_EXT.get((info or {}).get("codec_name"))

    if info and layout and codec_ext == ext.lower():
        silence_path = os.path.join(folder, f"{base}.tmp_silencegen_{pid}{ext}")
        list_path = os.path.join(folder, f"{base}.tmp_concatlist_{pid}.txt")
        out_path = os.path.join(folder, f"{base}.tmp_silence_{pid}{ext}")
        ffmpeg_bin = _resolve_binary("ffmpeg")
        try:
            gen_cmd = [
                ffmpeg_bin, "-y", "-f", "lavfi",
                "-i", f"anullsrc=channel_layout={layout}:sample_rate={info['sample_rate']}",
                "-t", str(silence_ms / 1000.0), silence_path,
            ]
            _run_ffmpeg(gen_cmd)
            with open(list_path, "w", encoding="utf-8") as f:
                f.write(_concat_file_line(silence_path))
                f.write(_concat_file_line(src))
            concat_cmd = [ffmpeg_bin, "-y", "-f", "concat", "-safe", "0",
                          "-i", list_path, "-c", "copy", out_path]
            _run_ffmpeg(concat_cmd)
            _replace_locked_safe(out_path, src)
        finally:
            for p in (silence_path, list_path, out_path):
                if os.path.exists(p):
                    os.remove(p)
        return audio_file

    # Fallback: re-encode via adelay, at least matching the source's own
    # bitrate so it's not a bigger quality hit than necessary.
    tmp_path = os.path.join(folder, f"{base}.tmp_silence_{pid}{ext}")
    cmd = [_resolve_binary("ffmpeg"), "-y", "-i", src, "-af", f"adelay={silence_ms}:all=1"]
    src_kbps = get_audio_bitrate_kbps(src)
    if src_kbps:
        cmd += ["-b:a", f"{src_kbps}k"]
    cmd.append(tmp_path)
    _run_ffmpeg(cmd)
    _replace_locked_safe(tmp_path, src)
    return audio_file


AUDIO_REENCODE_BITRATES = (208, 192, 160, 128)


def _reencode_target_ext(source_ext: str, bitrate_kbps: int) -> str:
    """The output extension for a re-encode: a `.mp3` source only switches
    to `.ogg` for 208kbps (not a real mp3 bitrate — mp3 tops out well
    below that in practice) and otherwise stays `.mp3`; every other source
    format (ogg included — already the right extension — plus wav/flac/
    m4a/whatever else `get_audio_bitrate_kbps` can read) always becomes
    `.ogg` regardless of bitrate, matching what a normal .osu map audio
    track is expected to be."""
    return ".ogg" if (source_ext.lower() != ".mp3" or bitrate_kbps == 208) else ".mp3"


def _reencode_codec_args(target_ext: str, bitrate_kbps: int) -> List[str]:
    """ffmpeg codec/bitrate args for a re-encode to `target_ext`.

    For `.ogg` we pin libvorbis to a **constant target bitrate** —
    `-b:a`/`-minrate`/`-maxrate` all set to the same value. `-b:a` alone is
    just a loose hint that ffmpeg's libvorbis wrapper then largely ignores
    (it disables the rate-management engine unless a min *or* max is given),
    so an unconstrained encode routinely overshoots badly (a "128k" pick
    landing ~180-190k). Even a wide managed window (tried ±25%) still drifts
    well over target because libvorbis ABR biases high (a "208k" pick came
    out ~223k). Pinning min=max=nominal engages full rate management and
    holds the file's real average to the number the user picked; vorbis
    quality at these bitrates (128k+) is unaffected in practice for a music
    track. A pick at (or above) osu!'s 208 kbps Ogg ceiling is nudged a few
    kbps under first (see `OGG_BITRATE_CAP_*`), since the measured file
    bitrate lands slightly above the audio payload thanks to Ogg container
    overhead and "208" exactly would otherwise read as ~209 and fail the
    Ranking Criteria check.

    `.mp3` (libmp3lame) already treats `-b:a` as constant bitrate, so it
    needs nothing extra."""
    if target_ext.lower() == ".ogg":
        eff = bitrate_kbps
        if eff >= OGG_BITRATE_CAP_KBPS:
            eff = OGG_BITRATE_CAP_KBPS - OGG_BITRATE_CAP_MARGIN_KBPS
        eff = max(128, eff)
        r = f"{eff}k"
        return ["-c:a", "libvorbis",
                "-b:a", r, "-minrate", r, "-maxrate", r]
    return ["-b:a", f"{bitrate_kbps}k"]


def _reencode_audio_file(src: str, bitrate_kbps: int) -> str:
    """Runs the actual ffmpeg re-encode of `src` to `bitrate_kbps`, writing
    the result to a temp file in the same directory and returning that
    temp path — the caller decides where the final file actually lands
    (in place over the source, or alongside it under a different name;
    see `apply_audio_reencode_to_map`/`apply_audio_reencode_external`)."""
    if not ffmpeg_available():
        raise RuntimeError("ffmpeg not found. Install it automatically from Settings, or place "
                            "ffmpeg.exe next to this app — it doesn't need to be on PATH.")
    if not os.path.exists(src):
        raise RuntimeError(f"Audio file not found: {src}")
    folder = os.path.dirname(src)
    base, ext = os.path.splitext(os.path.basename(src))
    target_ext = _reencode_target_ext(ext, bitrate_kbps)
    tmp_path = os.path.join(folder, f"{base}.tmp_reencode_{os.getpid()}{target_ext}")
    cmd = [_resolve_binary("ffmpeg"), "-y", "-i", src]
    cmd += _reencode_codec_args(target_ext, bitrate_kbps)
    cmd.append(tmp_path)
    _run_ffmpeg(cmd)
    return tmp_path


def apply_audio_reencode_to_map(folder: str, bitrate_kbps: int) -> str:
    """Re-encodes the current map's own audio file in place — same
    filename unless the extension changes (see `_reencode_target_ext`), in
    which case the old file is removed and AudioFilename is updated across
    every diff in the set (they all share the one audio file). Returns the
    resulting filename."""
    audio_file = get_audio_filename(folder)
    if not audio_file:
        raise RuntimeError("No audio file found for this map.")
    src = os.path.join(folder, audio_file)

    base, ext = os.path.splitext(audio_file)
    target_ext = _reencode_target_ext(ext, bitrate_kbps)
    tmp_path = _reencode_audio_file(src, bitrate_kbps)

    if target_ext != ext:
        new_filename = base + target_ext
        _replace_locked_safe(tmp_path, os.path.join(folder, new_filename))
        _remove_locked_safe(src)
        for fname in osu_parser.list_difficulty_files(folder):
            path = os.path.join(folder, fname)
            bm = Beatmap(path)
            bm.set_kv("General", "AudioFilename", new_filename)
            bm.save()
        return new_filename
    _replace_locked_safe(tmp_path, src)
    return audio_file


def apply_audio_reencode_external(src: str, bitrate_kbps: int) -> str:
    """Re-encodes an arbitrary external audio file `src` (not part of any
    map) and writes the result *alongside* it — same folder, named
    "<original base>_<bitrate>kbps<ext>" so the original file is never
    touched or overwritten. Returns the full path to the exported file."""
    base, ext = os.path.splitext(os.path.basename(src))
    target_ext = _reencode_target_ext(ext, bitrate_kbps)
    tmp_path = _reencode_audio_file(src, bitrate_kbps)
    out_path = os.path.join(os.path.dirname(src), f"{base}_{bitrate_kbps}kbps{target_ext}")
    _replace_locked_safe(tmp_path, out_path)
    return out_path


def adjust_audio_volume(folder: str, gain_db: float) -> str:
    """Apply a relative gain once to the shared song, preserving its format."""
    if not -15 <= gain_db <= 15:
        raise ValueError("Audio gain must be between -15 and +15 dB.")
    if not ffmpeg_available():
        raise RuntimeError("ffmpeg is required to change audio volume.")
    filename = get_audio_filename(folder)
    if not filename:
        raise RuntimeError("No audio file found for this map.")
    src = os.path.join(folder, filename)
    base, ext = os.path.splitext(src)
    # splitext(".mp3") returns (".mp3", ""). Extension-only audio names
    # occur in real mapsets; keep a recognizable suffix on the encoded temp.
    if not ext and os.path.basename(src).startswith("."):
        ext = os.path.basename(src)
    tmp = f"{base}.tmp_volume_{uuid.uuid4().hex}{ext}"
    try:
        cmd = [_resolve_binary("ffmpeg"), "-y", "-i", src, "-vn",
               "-af", f"volume={gain_db}dB"]
        bitrate = get_audio_bitrate_kbps(src)
        if bitrate and ext.lower() in (".mp3", ".ogg", ".oga", ".m4a", ".aac", ".opus", ".wma"):
            cmd += ["-b:a", f"{bitrate}k"]
        _run_ffmpeg(cmd + [tmp])
        check_job_cancelled()
        _replace_locked_safe(tmp, src)
    except subprocess.CalledProcessError as exc:
        detail = exc.stderr or "FFmpeg could not process this audio file."
        if isinstance(detail, bytes):
            detail = detail.decode("utf-8", errors="replace")
        detail = "\n".join(detail.strip().splitlines()[-6:])
        raise RuntimeError(f"Could not adjust audio volume.\n\n{detail}") from exc
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
    return filename


def get_audio_filename(folder: str) -> Optional[str]:
    """Reads AudioFilename from whichever .osu is in the folder (all diffs
    in a set normally share the same audio track)."""
    diffs = osu_parser.list_difficulty_files(folder)
    if not diffs:
        return None
    bm = Beatmap(os.path.join(folder, diffs[0]))
    return bm.get_kv("General", "AudioFilename")
