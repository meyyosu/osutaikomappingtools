"""Binaries logic and helpers."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys



# ffmpeg.exe is a console-subsystem binary — without CREATE_NO_WINDOW a
# fresh console window pops up and sits there for the whole encode even
# though stdout/stderr are already redirected via capture_output.
_SUBPROCESS_FLAGS = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0


# =============================================================================
# ffmpeg / ffprobe binary resolution
#
# Neither binary is guaranteed to be on PATH — this app has always relied
# on a separate system install (see screens.py's "Install FFmpeg
# automatically" / build_exe.bat's "copy ffmpeg.exe alongside it if
# distributing" note). `_resolve_binary` prefers a copy sitting directly
# next to the running app (a genuinely bundled distribution) over PATH, so
# a build that ships both .exe files works out of the box regardless of
# what's installed system-wide.
# =============================================================================
def _bundled_dir() -> str:
    """Directory the running app itself lives in — a frozen PyInstaller
    exe's own folder, or the parent app folder when running from
    source."""
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _resolve_binary(name: str) -> str:
    """Absolute path to `name` next to the app if it's there, else just
    `name` (left for `subprocess`/`shutil.which` to resolve via PATH)."""
    exe_name = f"{name}.exe" if os.name == "nt" else name
    local = os.path.join(_bundled_dir(), exe_name)
    return local if os.path.isfile(local) else name


def _binary_available(name: str) -> bool:
    b = _resolve_binary(name)
    return os.path.isfile(b) if os.path.isabs(b) else shutil.which(b) is not None


def ffmpeg_available() -> bool:
    return _binary_available("ffmpeg")


def ffprobe_available() -> bool:
    return _binary_available("ffprobe")


def audio_tools_fully_available() -> bool:
    """Both ffmpeg and ffprobe resolvable (bundled next to the app or on
    PATH) — the combination needed to keep audio quality-preserving
    wherever possible (see `add_silence_to_audio`'s own notes on why
    ffprobe's structured output is preferred over parsing ffmpeg's log)."""
    return ffmpeg_available() and ffprobe_available()
