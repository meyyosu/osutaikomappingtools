"""Video logic and helpers."""

from __future__ import annotations

import glob
import os
import shutil
import tempfile
import uuid
from typing import List, Optional
from osu_parser import Beatmap
from .binaries import (
    _resolve_binary,
    ffmpeg_available,
)
from .file_ops import (
    _replace_locked_safe,
    _unique_dest_filename,
)
from .media_probe import (
    probe_media_duration_seconds,
    probe_video_duration_seconds,
    probe_video_height,
)
from .processes import (
    _run_ffmpeg,
)



# =============================================================================
# Video Offset Shifter
# =============================================================================
def list_song_folder_videos(folder: str) -> List[str]:
    if not folder or not os.path.isdir(folder):
        return []
    return sorted([f for f in os.listdir(folder) if f.lower().endswith((".mp4", ".m4v", ".avi", ".mov", ".flv", ".wmv", ".webm"))])


def import_external_video_file(folder: str, src_path: str) -> str:
    """Same as import_external_bg_image but for Video Settings' Browse
    button — copies an externally picked video into the map folder (with
    the same collision-safe rename via _unique_dest_filename) so it can be
    treated like any other video already sitting there."""
    filename = os.path.basename(src_path)
    dest = os.path.join(folder, filename)
    if os.path.exists(dest) and not os.path.samefile(src_path, dest):
        filename = _unique_dest_filename(folder, filename)
        dest = os.path.join(folder, filename)
    if not os.path.exists(dest):
        shutil.copy2(src_path, dest)
    return filename


TAIKO_VIDEO_TARGET_SIZE_MB = 20.0   # roughly osu!'s per-file upload limit
TAIKO_VIDEO_CRF = 20                # x264 "High" quality tier — visually close to lossless for this kind of source
TAIKO_VIDEO_PRESET = "slow"         # notably smaller than x264's default "medium" preset at the same CRF, for an acceptable extra encode-time cost
_TWO_PASS_HEADROOM = 0.97           # bitrate safety margin (x264 can slightly overshoot its own average-bitrate target)
_TWO_PASS_MIN_KBPS = 100
_TWO_PASS_MAX_TIGHTEN_PASSES = 1    # one corrective re-run if the first two-pass attempt still overshoots


def _encode_taiko_video_two_pass(base_cmd: List[str], encoder_args: List[str], encode_path: str,
                                  duration: float, target_bytes: int) -> None:
    """Re-encodes with a real two-pass average-bitrate x264 encode to land
    at/under target_bytes, used when the quality-first CRF pass came out
    too big. The target bitrate is derived directly from the byte budget
    and the source's own duration (with a small headroom margin —
    _TWO_PASS_HEADROOM — covering both x264's own overshoot tendency and
    AVI's per-frame container overhead, which is small enough not to need
    computing precisely). If the first attempt still overshoots — x264 can
    overshoot its own bitrate target more at very low bitrates — one
    corrective tighter pass is tried before leaving whatever was achieved
    in place.

    Ported from the same approach the reference osu!taiko-video-resizer
    tool (github.com/Ares-2222/osu-taiko-video-resizer) uses: CRF first,
    two-pass bitrate only as a fallback to actually hit a size ceiling."""
    passlog = os.path.join(tempfile.gettempdir(), f"taiko_video_pass_{uuid.uuid4().hex}")
    working_target = target_bytes
    try:
        for attempt in range(1 + _TWO_PASS_MAX_TIGHTEN_PASSES):
            kbps = max(int(working_target * 8 * _TWO_PASS_HEADROOM / duration / 1000), _TWO_PASS_MIN_KBPS)
            rate_args = ["-b:v", f"{kbps}k"]
            _run_ffmpeg(base_cmd + encoder_args + rate_args +
                        ["-pass", "1", "-passlogfile", passlog, "-f", "null", "NUL"])
            _run_ffmpeg(base_cmd + encoder_args + rate_args +
                        ["-pass", "2", "-passlogfile", passlog, encode_path])

            size = os.path.getsize(encode_path)
            if size <= target_bytes or attempt >= _TWO_PASS_MAX_TIGHTEN_PASSES:
                break
            working_target = working_target * (target_bytes / size) * 0.98
    finally:
        for leftover in glob.glob(passlog + "*"):
            try:
                os.remove(leftover)
            except OSError:
                pass


def remove_video_audio(folder: str, video_file: str) -> str:
    """Remove every audio stream in place without re-encoding the video.

    Write a temporary file in the same container first so a failed remux
    leaves the selected video intact. Silent audio streams are removed too.
    """
    if not ffmpeg_available():
        raise RuntimeError("ffmpeg is required to remove video audio.")
    src = os.path.join(folder, video_file)
    base, ext = os.path.splitext(src)
    tmp = f"{base}.tmp_no_audio_{uuid.uuid4().hex}{ext}"
    try:
        _run_ffmpeg([_resolve_binary("ffmpeg"), "-y", "-i", src,
                     "-map", "0", "-c", "copy", "-an", tmp])
        _replace_locked_safe(tmp, src)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
    return video_file


def resize_taiko_video(folder: str, video_file: str, blur: bool) -> str:
    """Encode to 1280x720 .avi, no audio. Content resized to height 339px,
    bottom-center, top 1280x381 always pitch black. If blur is enabled, only
    the left/right margins beside the video within that bottom 339px band
    show a blurred, stretched copy of the video — the top 381px stays plain
    black either way.

    The ideal split (339.5px video / 380.5px black bar, out of 720) isn't
    achievable here since ffmpeg's scale filter only accepts integer
    dimensions — rounded down to 339/381.

    Encodes with libx264 (not mjpeg — see below) at a quality-first CRF
    pass (TAIKO_VIDEO_CRF, preset TAIKO_VIDEO_PRESET) and only falls back
    to a size-targeted two-pass re-encode (_encode_taiko_video_two_pass) if
    that pass comes out over TAIKO_VIDEO_TARGET_SIZE_MB (~osu!'s upload
    limit) — aiming straight at the size budget on every video would
    over-compress one that already fits comfortably under it at full
    quality. Falls back to just leaving the (possibly oversized) CRF-pass
    result in place if the source's duration can't be probed at all, since
    the two-pass bitrate can't be computed without it.

    mjpeg (the previous codec here) is intra-frame-only, so it has no
    access to inter-frame prediction the way a real video codec does —
    it produced far larger files for the same visual quality, and its
    encoder also doesn't implement real bitrate-targeted rate control, so
    a video's size scaled unpredictably with length/detail regardless of
    the requested budget. H.264 is what the osu! wiki's own compression
    guide and the reference osu!taiko-video-resizer tool
    (github.com/Ares-2222/osu-taiko-video-resizer) both use — osu!stable's
    video playback supports it fine (unlike H.265/VP9/AV1), including
    inside an AVI container, which this app already commits to for its
    output filename (see below).

    Always writes the result as a fixed `video.avi` — regardless of what the
    source file was named — so every taiko-resized map's video filename is
    predictable. Deletes the original full-size video once the resize
    succeeds — the resized file is the one that actually ends up referenced
    by the beatmap afterward, so leaving the original behind just wastes
    disk space. If the source was already named `video.avi` (a re-resize),
    ffmpeg can't read and write that same path at once, so the encode goes
    to a temp file first and is then moved into place."""
    if not ffmpeg_available():
        raise RuntimeError("ffmpeg not found. Install it automatically from Settings, or place "
                            "ffmpeg.exe next to this app — it doesn't need to be on PATH.")

    src = os.path.join(folder, video_file)
    out_name = "video.avi"
    out_path = os.path.join(folder, out_name)
    same_file = os.path.abspath(out_path) == os.path.abspath(src)
    encode_path = os.path.join(folder, "_video_taiko_tmp.avi") if same_file else out_path

    if blur:
        filter_complex = (
            "color=c=black:s=1280x720[base];"
            "[0:v]scale=1280:339:flags=lanczos,boxblur=20:2[bgband];"
            "[0:v]scale=-1:339:flags=lanczos[fg];"
            "[bgband][fg]overlay=(W-w)/2:0[bottom];"
            "[base][bottom]overlay=0:381:shortest=1"
        )
    else:
        filter_complex = (
            "color=c=black:s=1280x720[bg];"
            "[0:v]scale=-1:339:flags=lanczos[fg];"
            "[bg][fg]overlay=(W-w)/2:H-h:shortest=1"
        )

    base_cmd = [
        _resolve_binary("ffmpeg"), "-y", "-i", src,
        "-filter_complex", filter_complex,
        "-shortest", "-an",
    ]
    encoder_args = [
        "-c:v", "libx264", "-preset", TAIKO_VIDEO_PRESET,
        "-pix_fmt", "yuv420p", "-profile:v", "high", "-level", "4.1", "-aspect", "16:9",
    ]

    _run_ffmpeg(base_cmd + encoder_args + ["-crf", str(TAIKO_VIDEO_CRF), encode_path])

    target_bytes = int(TAIKO_VIDEO_TARGET_SIZE_MB * 1024 * 1024)
    if os.path.getsize(encode_path) > target_bytes:
        duration = probe_video_duration_seconds(src)
        if duration:
            _encode_taiko_video_two_pass(base_cmd, encoder_args, encode_path, duration, target_bytes)

    if same_file:
        os.replace(encode_path, out_path)
    elif os.path.abspath(out_path) != os.path.abspath(src):
        try:
            os.remove(src)
        except OSError:
            pass

    return out_name


def apply_video_offset(folder: str, diff_files: List[str], video_file: Optional[str], new_offset_ms: float):
    """Sets the video's start time directly to `new_offset_ms`, replacing
    whatever offset was already there — entering a new value and applying
    it again should land exactly on that value, not add on top of the
    previous one. Also strips any 'Taiko Video SB Code' block a previous
    apply_video_sb_code call left behind, since this is the plain path
    (SB Code checkbox off) and a stale block shouldn't linger."""
    for fname in diff_files:
        path = os.path.join(folder, fname)
        bm = Beatmap(path)
        if video_file:
            bm.set_video_filename(video_file)
        bm.set_video_time(new_offset_ms)
        bm.clear_video_sb_commands()
        bm.save()


# =============================================================================
# Taiko Video SB Code — a storyboard-based alternative to the Taiko Video
# Resizer, commonly used in hybrid mapsets: instead of re-encoding the video,
# writes S(cale)/F(ade)/MY (move-Y) storyboard commands directly under the
# Video event so the video shrinks and shifts into the visible band beneath
# the taiko playfield bar live. No preview UI — Apply computes and writes the
# block directly; the vertical position is a fixed constant, and the scale is
# derived straight from the video's own real pixel height.
# =============================================================================
VIDEO_SB_SCALE_DEFAULT = 0.305     # fallback when the video's real height can't be probed at all
VIDEO_SB_Y_POSITION = 125          # fixed MY command value


def compute_video_sb_scale(video_height: Optional[int]) -> float:
    """The Taiko Video SB Code's Scale value for a video of this native
    pixel height: (440 / height) / 2. Falls back to
    VIDEO_SB_SCALE_DEFAULT if the height is unknown (probe failed)."""
    if not video_height:
        return VIDEO_SB_SCALE_DEFAULT
    return round((440.0 / video_height) / 2, 3)


def apply_video_sb_code(folder: str, diff_files: List[str], video_file: Optional[str],
                         start_time: float):
    """Writes the 'Taiko Video SB Code' block (see
    Beatmap.set_video_sb_commands) into each selected diff — filename and
    offset are set the same way apply_video_offset does, plus the S/F/F/MY
    block right under the Video line. endTime (the second F command's
    timestamp) is the duration of that diff's AudioFilename, measured from
    audio time zero without adding the video's offset. All audio durations
    are checked before saving any diff. videoScale is computed once from the actual selected
    video file's real pixel height (compute_video_sb_scale); the vertical
    position is always VIDEO_SB_Y_POSITION."""
    pending = []
    audio_end_times = {}
    for fname in diff_files:
        path = os.path.join(folder, fname)
        bm = Beatmap(path)
        audio_file = bm.get_kv("General", "AudioFilename")
        if not audio_file:
            raise ValueError(f"Cannot determine song ending: {fname} has no AudioFilename.")
        audio_path = os.path.normpath(os.path.join(folder, audio_file))
        if audio_path not in audio_end_times:
            duration = probe_media_duration_seconds(audio_path)
            if duration is None or not (0 < duration < float("inf")):
                raise ValueError(
                    f"Cannot read song duration for {audio_file}. "
                    "Check that the audio file exists and ffprobe or ffmpeg is installed."
                )
            audio_end_times[audio_path] = duration * 1000.0
        pending.append((bm, audio_end_times[audio_path]))

    scale = compute_video_sb_scale(probe_video_height(os.path.join(folder, video_file)) if video_file else None)
    for bm, end_time in pending:
        if video_file:
            bm.set_video_filename(video_file)
        bm.set_video_time(start_time)
        bm.set_video_sb_commands(start_time, end_time, scale, VIDEO_SB_Y_POSITION)
        bm.save()
