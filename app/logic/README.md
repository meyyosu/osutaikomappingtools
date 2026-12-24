# Tool logic module map

`tools_logic.py` preserves the original API through explicit compatibility
imports. Implementations live here; new code should import from the owning
module. These modules have no GUI dependencies.

| Module | Responsibility |
| --- | --- |
| `sections.py` | Section divisions, group remapping, density targets and grid ticks |
| `timing_state.py` | Effective timing/SV/kiai state and governing beat length |
| `timing.py` | Offset shifts, timing retiming and per-diff timing application |
| `copying.py` | Volume and kiai copying between diffs |
| `cleaner.py` | Map Cleaner transformations and coordinate presets |
| `metadata.py` | Metadata copying and application |
| `volume.py` | Early-volume adjustment and threshold choices |
| `timestamps.py` | Timestamp input and osu! editor clipboard parsing |
| `hit_objects.py` | Absolute object end times and map duration from note tails |
| `patterns.py` | Pattern library persistence, editing, capture and insertion |
| `song_index.py` | Standalone song index building and searching |
| `filenames.py` | Beatmap filename checks and fixes |
| `background.py` | Background imports, preview geometry, offsets and downscaling |
| `upscaling.py` | Real-ESRGAN discovery, installation, and background upscaling |
| `audio.py` | Silence, re-encoding, volume processing and audio filename lookup |
| `video.py` | Video imports, resizing, audio removal, offsets and storyboard code |
| `waveform.py` | Audio waveform decoding and its shared cache |
| `media_probe.py` | Audio/video duration, bitrate, stream and size probing |
| `binaries.py` | Bundled binary paths, availability checks and subprocess flags |
| `installers.py` | BASS, FFmpeg and mpv resource installation |
| `strain_helper.py` | Strain Helper discovery for source and packaged builds |
| `downloads.py` | Streaming downloads, redirects, progress and cancellation |
| `processes.py` | FFmpeg execution, progress reporting, cancellation and timeouts |
| `progress.py` | Shared thread-local job context and JobCancelled exception |
| `file_ops.py` | Safe replacement, removal, renaming and destination naming |

Dependencies point from tool operations toward shared helpers. Nothing here
imports `tools_logic`, `main`, `shell`, `screens` or `ui`. Explicit imports keep
PyInstaller discovery working without build-script changes.

Function bodies retain their existing behavior. Beatmap mutations still use
`osu_parser` types, snapping and stable rounding; existing per-diff wrappers
still save through `Beatmap.save()`. Filesystem operations, library formats and
resource download behavior retain their existing contracts. In source runs,
bundled binaries are resolved from `app/`, one directory above this package;
frozen builds resolve them beside the executable as before.

Progress/cancellation state and waveform caches each have one owning module;
the compatibility facade exposes the same objects. Patch dependencies where
they are looked up, for example `logic.audio._run_ffmpeg`,
`logic.installers._download_to_file`, or `logic.patterns.PATTERN_LIBRARY_PATH`.
Patching a facade export only affects callers that look up that export directly.
