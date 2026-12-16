"""Compatibility imports for tool behavior, now organized in ``logic/``.

Existing ``import tools_logic as logic`` callers keep their original API.
New code should import from its owning module; see logic/README.md.
"""

from __future__ import annotations
import array
import copy
import glob
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import contextmanager
import uuid
import urllib.error
import urllib.request
import zipfile
from bisect import bisect_right
from typing import List, Optional
import osu_parser
from osu_parser import (
    Beatmap, TimingPoint, HitObject, snap_time, stable_round,
    HS_NORMAL, HS_WHISTLE, HS_FINISH, HS_CLAP,
)

from logic.sections import (
    normalize_section_splits,
    normalize_section_groups,
    remap_section_groups,
    normalize_density_targets,
    remap_density_targets,
    update_density_target,
    SECTION_DIVISORS,
    snap_section_time,
    section_grid_ticks,
)
from logic.binaries import (
    _SUBPROCESS_FLAGS,
    _bundled_dir,
    _resolve_binary,
    _binary_available,
    ffmpeg_available,
    ffprobe_available,
    audio_tools_fully_available,
)
from logic.progress import (
    _job_progress,
    progress_reporting,
    report_job_progress,
    JobCancelled,
    check_job_cancelled,
    report_job_status,
)
from logic.processes import (
    _run_ffmpeg,
)
from logic.installers import (
    bass_available,
    install_bass_bundled,
    _find_winget_ffmpeg_suite,
    FFMPEG_DIRECT_DOWNLOAD_URLS,
    _download_and_extract_ffmpeg_zip_from,
    _download_and_extract_ffmpeg_zip,
    install_ffmpeg_suite_bundled,
    MPV_MANUAL_DOWNLOAD_URL,
    _MPV_RELEASES_API,
    mpv_available,
    _find_mpv_archive_url,
    install_mpv_bundled,
)
from logic.downloads import (
    _download_to_file,
)
from logic.metadata import (
    apply_metadata_to_diffs,
    import_metadata_from,
)
from logic.timing_state import (
    _effective_beat_length_at,
    _effective_state_at,
    _kiai_changing_greens,
    _closest_timing_point,
    _kiai_state_before,
    _governing_beat_length,
)
from logic.copying import (
    copy_volumes,
    copy_kiai,
)
from logic.cleaner import (
    resnap_all_notes,
    resnap_important_green_lines,
    remove_unused_green_lines,
    turn_kat_whistle_to_clap,
    set_lines_to_normal_sampleset,
    resolve_line_conflicts,
    DEFAULT_FINISHER_COORDS,
    DEFAULT_NOTE_TYPE_COORDS,
    center_notes_to_playfield,
    run_map_cleaner,
    push_green_lines,
)
from logic.audio import (
    SILENCE_LEAD_IN_MS,
    _concat_file_line,
    OGG_BITRATE_CAP_KBPS,
    OGG_BITRATE_CAP_MARGIN_KBPS,
    _SILENCE_CODEC_EXT,
    add_silence_to_audio,
    AUDIO_REENCODE_BITRATES,
    _reencode_target_ext,
    _reencode_codec_args,
    _reencode_audio_file,
    apply_audio_reencode_to_map,
    apply_audio_reencode_external,
    adjust_audio_volume,
    get_audio_filename,
)
from logic.media_probe import (
    _ffprobe_probe,
    _ffmpeg_probe,
    _probe_audio,
    _probe_audio_stream_info,
    get_audio_bitrate_kbps,
    _ffprobe_probe_video_duration,
    _ffmpeg_probe_video_duration,
    probe_video_duration_seconds,
    probe_media_duration_seconds,
    _ffprobe_probe_video_height,
    _ffmpeg_probe_video_height,
    probe_video_height,
)
from logic.file_ops import (
    _replace_locked_safe,
    _remove_locked_safe,
    _unique_dest_filename,
    safe_rename,
)
from logic.timing import (
    apply_offset,
    _retime_section_index,
    _build_retime_mapper,
    retime_beatmap,
    _rewrite_red_lines,
    apply_advanced_timing,
)
from logic.background import (
    list_song_folder_images,
    import_external_bg_image,
    OSU_W,
    OSU_H,
    BAND_H,
    PLAYFIELD_H,
    TAIKO_LANE_FRAC,
    PREVIEW_CANVAS_W,
    PREVIEW_CANVAS_H,
    BG_PREVIEW_DIM,
    _process_bg_native,
    get_offset_bounds,
    _crop_to_band,
    _compose_native_frame,
    render_bg_preview,
    apply_bg_offset,
    RC_MAX_BG_W,
    RC_MAX_BG_H,
    downscale_bg_image,
)
from logic.upscaling import (
    WAIFU2X_DIR_NAME,
    _WAIFU2X_RELEASES_API,
    WAIFU2X_MANUAL_DOWNLOAD_URL,
    WAIFU2X_MODELS,
    WAIFU2X_MODEL_OPTIONS,
    WAIFU2X_SCALE_OPTIONS,
    WAIFU2X_FORMAT_OPTIONS,
    WAIFU2X_DENOISE_OPTIONS,
    _waifu2x_search_dirs,
    resolve_waifu2x_exe,
    waifu2x_available,
    _find_waifu2x_zip_url,
    _download_and_extract_waifu2x_zip,
    install_waifu2x_bundled,
    _next_pow2_at_least,
    compute_bg_upscale_target,
    _run_waifu2x,
    upscale_bg_image,
)
from logic.video import (
    list_song_folder_videos,
    import_external_video_file,
    TAIKO_VIDEO_TARGET_SIZE_MB,
    TAIKO_VIDEO_CRF,
    TAIKO_VIDEO_PRESET,
    _TWO_PASS_HEADROOM,
    _TWO_PASS_MIN_KBPS,
    _TWO_PASS_MAX_TIGHTEN_PASSES,
    _encode_taiko_video_two_pass,
    remove_video_audio,
    resize_taiko_video,
    apply_video_offset,
    VIDEO_SB_SCALE_DEFAULT,
    VIDEO_SB_Y_POSITION,
    compute_video_sb_scale,
    apply_video_sb_code,
)
from logic.waveform import (
    _audio_peaks_cache,
    decode_audio_peaks,
)
from logic.song_index import (
    build_song_index,
    search_song_index,
)
from logic.filenames import (
    FILENAME_RE,
    WINDOWS_ILLEGAL_CHARS_RE,
    _sanitize_for_filename,
    check_filenames,
    apply_filename_fixes,
)
from logic.volume import (
    VOLUME_THRESHOLD_CHOICES,
    EARLY_THRESHOLD_CHOICES,
    run_early_volume_setting,
    apply_early_volume_setting,
)
from logic.timestamps import (
    _TIMESTAMP_RE,
    _MS_NUMBER_RE,
    parse_time_input,
    _EDITOR_CLIPBOARD_RE,
    parse_editor_clipboard_selection,
    _OSU_CURSOR_CLIPBOARD_RE,
    parse_osu_cursor_timestamp,
)
from logic.patterns import (
    PATTERN_LIBRARY_PATH,
    extract_selected_hit_objects,
    load_pattern_library,
    save_pattern_library,
    _detect_snap_divisor,
    add_pattern_to_gallery,
    MANUAL_PATTERN_REFERENCE_BEAT_LENGTH,
    _build_manual_pattern_entry,
    add_manual_pattern_to_gallery,
    update_manual_pattern_in_gallery,
    delete_pattern_from_gallery,
    rename_pattern_in_gallery,
    _next_available_pattern_name,
    default_pattern_name,
    duplicate_pattern,
    duplicate_pattern_inverted,
    duplicate_pattern_reversed,
    get_pattern,
    insert_pattern_into_map,
    CAPTURED_PATTERN_MAX_BEATS,
    _truncate_hit_objects_to_beats,
    _drop_concurrent_hit_objects,
    capture_pattern_from_osu_selection,
)
from logic.hit_objects import (
    _hit_object_end_time_ms,
    get_map_end_time_ms,
    _split_absolute_end_time,
    _has_absolute_end_time,
)
