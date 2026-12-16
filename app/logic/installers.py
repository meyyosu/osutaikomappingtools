"""Installers logic and helpers."""

from __future__ import annotations

import glob
import json
import os
import re
import shutil
import subprocess
import tempfile
import urllib.error
import urllib.request
import zipfile
from .binaries import (
    _SUBPROCESS_FLAGS,
    _bundled_dir,
)
from .downloads import (
    _download_to_file,
)
from .progress import (
    JobCancelled,
    check_job_cancelled,
    report_job_status,
)



def bass_available() -> bool:
    from bass_audio import available
    return available()


def install_bass_bundled() -> str:
    """Install matching-architecture BASS libraries and their original notices."""
    import struct
    if os.name != "nt":
        raise RuntimeError("BASS playback is currently supported on Windows")
    if bass_available():
        from bass_audio import library_directory
        return str(library_directory())
    dest = os.path.join(_bundled_dir(), "bass")
    os.makedirs(dest, exist_ok=True)
    prefix = "x64/" if struct.calcsize("P") == 8 else ""
    for name, url in (
        ("bass", "https://www.un4seen.com/files/bass24.zip"),
        ("bassmix", "https://www.un4seen.com/files/bassmix24.zip"),
        ("bass_fx", "https://www.un4seen.com/files/z/0/bass_fx24.zip"),
    ):
        check_job_cancelled()
        report_job_status(f"Downloading BASS ({name})...")
        fd, archive_path = tempfile.mkstemp(suffix=".zip")
        os.close(fd)
        try:
            _download_to_file(url, archive_path, timeout=60, label=name)
            check_job_cancelled()
            with zipfile.ZipFile(archive_path) as archive:
                entries = {entry.lower(): entry for entry in archive.namelist()}
                for entry, output in ((prefix + name + ".dll", name + ".dll"),
                                      (name + ".txt", name + ".txt")):
                    if entry not in entries:
                        raise RuntimeError(f"Official BASS package is missing {entry}")
                    # Only these explicit filenames are extracted, never ZIP paths.
                    with open(os.path.join(dest, output), "wb") as target:
                        target.write(archive.read(entries[entry]))
        finally:
            os.unlink(archive_path)
    if not bass_available():
        raise RuntimeError("BASS was downloaded but its audio libraries could not be loaded")
    return dest


def _find_winget_ffmpeg_suite():
    """Best-effort discovery of a just-installed Gyan.FFmpeg's
    ffmpeg.exe/ffprobe.exe under winget's own package directory, for when
    this already-running process's PATH doesn't yet reflect an install
    winget just performed (PATH changes don't propagate to processes
    already running). Returns (ffmpeg_path, ffprobe_path), either half
    None if not found."""
    base = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "WinGet", "Packages")
    if not os.path.isdir(base):
        return None, None
    ffmpeg_hits = glob.glob(os.path.join(base, "Gyan.FFmpeg_*", "**", "ffmpeg.exe"), recursive=True)
    ffprobe_hits = glob.glob(os.path.join(base, "Gyan.FFmpeg_*", "**", "ffprobe.exe"), recursive=True)
    return (ffmpeg_hits[0] if ffmpeg_hits else None,
            ffprobe_hits[0] if ffprobe_hits else None)


# The portable Windows download sources carry both ffmpeg and ffprobe.
# The stable URL winget's own Gyan.FFmpeg package pulls its build
# from — always resolves to a current Windows "essentials" build (which
# includes ffmpeg.exe/ffprobe.exe/ffplay.exe). Used as a direct-download
# fallback when winget itself isn't available at all, since the earlier
# winget-only version of this function would just give up with a "install
# manually" error in that case rather than actually getting the user
# unblocked automatically. Two independent sources, tried in order — a
# single host being temporarily down (confirmed for real during
# development: gyan.dev returned a plain 503 with Retry-After: 600 at one
# point, an ordinary transient overload, nothing wrong with the URL
# itself) shouldn't leave this feature dead in the water.
FFMPEG_DIRECT_DOWNLOAD_URLS = [
    "https://github.com/BtbN/FFmpeg-Builds/releases/latest/download/ffmpeg-master-latest-win64-gpl.zip",
    "https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip",
]


def _download_and_extract_ffmpeg_zip_from(url: str, dest_dir: str,
                                           need_ffmpeg: bool = True, need_ffprobe: bool = True):
    """One attempt: downloads `url` and pulls ffmpeg.exe/ffprobe.exe out of
    its bin/ folder (the zip's top-level folder is version-named, e.g.
    ffmpeg-7.1-essentials_build/, so this searches by suffix rather than a
    fixed path). The zip is always checked for *both* binaries (a build
    genuinely missing one of them is a sign its layout changed, worth
    failing loudly on), but only the one(s) requested via
    `need_ffmpeg`/`need_ffprobe` actually get written into `dest_dir` — a
    caller that only needs to replace a single missing binary shouldn't
    have the other, already-fine one silently overwritten too. Raises
    RuntimeError with a user-facing message on any failure (network, bad
    zip, missing binaries in the archive) — see
    `_download_and_extract_ffmpeg_zip` for the multi-source wrapper
    actually meant to be called."""
    tmp_zip = None
    try:
        fd, tmp_zip = tempfile.mkstemp(suffix=".zip")
        os.close(fd)
        _download_to_file(url, tmp_zip, timeout=60, min_speed=128 * 1024, label="FFmpeg")

        check_job_cancelled()
        report_job_status("Extracting downloaded files...")
        with zipfile.ZipFile(tmp_zip) as zf:
            wanted = {"ffmpeg.exe": None, "ffprobe.exe": None}
            for name in zf.namelist():
                base = os.path.basename(name)
                if base in wanted and name.replace("\\", "/").endswith(f"/bin/{base}"):
                    wanted[base] = name
            missing = [k for k, v in wanted.items() if v is None]
            if missing:
                raise RuntimeError(
                    f"Downloaded FFmpeg build from {url} didn't contain {', '.join(missing)} — "
                    "the build layout may have changed.")
            needed = {"ffmpeg.exe": need_ffmpeg, "ffprobe.exe": need_ffprobe}
            for base, member in wanted.items():
                if not needed[base]:
                    continue
                with zf.open(member) as src_f, open(os.path.join(dest_dir, base), "wb") as out_f:
                    shutil.copyfileobj(src_f, out_f)
    except (OSError, urllib.error.URLError, zipfile.BadZipFile) as e:
        raise RuntimeError(f"Couldn't download FFmpeg from {url} ({e}).")
    finally:
        if tmp_zip and os.path.exists(tmp_zip):
            os.remove(tmp_zip)


def _download_and_extract_ffmpeg_zip(dest_dir: str, need_ffmpeg: bool = True, need_ffprobe: bool = True):
    """Tries each URL in `FFMPEG_DIRECT_DOWNLOAD_URLS` in turn, returning
    on the first success. Raises RuntimeError (the last attempt's message,
    plus a pointer to the manual-download page) only if every source
    fails."""
    last_error = None
    for index, url in enumerate(FFMPEG_DIRECT_DOWNLOAD_URLS):
        check_job_cancelled()
        if index:
            report_job_status("Trying another FFmpeg download source...")
        try:
            _download_and_extract_ffmpeg_zip_from(url, dest_dir, need_ffmpeg, need_ffprobe)
            return
        except JobCancelled:
            raise
        except RuntimeError as e:
            last_error = e
    raise RuntimeError(f"{last_error} Install FFmpeg manually from "
                        "https://ffmpeg.org/download.html instead.")


def install_ffmpeg_suite_bundled(need_ffmpeg: bool = True, need_ffprobe: bool = True) -> str:
    """Gets ffmpeg.exe and/or ffprobe.exe sitting directly next to this app
    (see `_bundled_dir`), so audio processing gets the best available
    quality regardless of what (if anything) is installed system-wide.
    `need_ffmpeg`/`need_ffprobe` let a caller that already has one of the
    two (checked via `ffmpeg_available()`/`ffprobe_available()`) ask for
    only the specific binary that's actually missing — the direct
    download source always carries both regardless (there's no way to fetch
    "just ffprobe" from either), but the final copy step only overwrites
    the bundled dir with whichever one(s) were actually requested, so an
    already-good bundled copy of the other isn't needlessly re-copied.
    Meant to run on a worker thread — this blocks during the download.
    If everything needed is already resolvable via PATH (a prior separate install), just copies it
    in, no install needed. Also reuses existing winget package files when
    PATH is stale. Otherwise downloads a portable build directly, avoiding
    a silent package-manager installation. Raises RuntimeError with a
    user-facing message on failure."""
    if os.name != "nt":
        raise RuntimeError("Automatic install is only wired up for Windows. On macOS: "
                            "`brew install ffmpeg`. On Linux: use your package manager "
                            "(e.g. `apt install ffmpeg`), or see https://ffmpeg.org/download.html.")

    dest_dir = _bundled_dir()
    src_ffmpeg = shutil.which("ffmpeg")
    src_ffprobe = shutil.which("ffprobe")

    def have_needed():
        return (not need_ffmpeg or src_ffmpeg) and (not need_ffprobe or src_ffprobe)

    if not have_needed():
        # Reuse a prior winget install even when this process has a stale PATH.
        found_ffmpeg, found_ffprobe = _find_winget_ffmpeg_suite()
        src_ffmpeg = src_ffmpeg or found_ffmpeg
        src_ffprobe = src_ffprobe or found_ffprobe
    if not have_needed():
        # Installing through winget can silently block for ten minutes before
        # any other resource starts. Fetch the portable suite directly instead.
        report_job_status("Downloading FFmpeg + ffprobe...")
        _download_and_extract_ffmpeg_zip(dest_dir, need_ffmpeg, need_ffprobe)
        return dest_dir

    for need, src in ((need_ffmpeg, src_ffmpeg), (need_ffprobe, src_ffprobe)):
        if need and src:
            target = os.path.join(dest_dir, os.path.basename(src))
            if os.path.normcase(os.path.abspath(src)) != os.path.normcase(os.path.abspath(target)):
                shutil.copy2(src, target)
    return dest_dir


# =============================================================================
# mpv (video offset live preview)
# =============================================================================
MPV_MANUAL_DOWNLOAD_URL = "https://mpv.io/installation/"
_MPV_RELEASES_API = "https://api.github.com/repos/shinchiro/mpv-winbuild-cmake/releases/latest"


def mpv_available() -> bool:
    try:
        from mpv_video import load_library
        lib = load_library()
        handle = lib.mpv_create()
        if not handle:
            return False
        lib.mpv_terminate_destroy(handle)
        return True
    except (OSError, RuntimeError):
        return False


def _find_mpv_archive_url() -> str:
    import platform
    import struct
    arch = "i686" if struct.calcsize("P") == 4 else ("aarch64" if platform.machine().lower() in ("arm64", "aarch64") else "x86_64")
    req = urllib.request.Request(_MPV_RELEASES_API, headers={"User-Agent": "osu-taiko-helper"})
    with urllib.request.urlopen(req, timeout=30) as response:
        release = json.load(response)
    for asset in release.get("assets", []):
        # Baseline CPUs, never the optional x86_64-v3 build.
        if re.match(r"mpv-dev-" + arch + r"-\d.*\.7z$", asset.get("name", "")):
            return asset["browser_download_url"]
    raise RuntimeError(f"No matching libmpv build found. See {MPV_MANUAL_DOWNLOAD_URL}")


def install_mpv_bundled(force_bundle=False) -> str:
    """Install the matching portable libmpv DLL and its original notices."""
    if not force_bundle and mpv_available():
        return "available"
    if os.name != "nt":
        raise RuntimeError(f"Install libmpv using your package manager: {MPV_MANUAL_DOWNLOAD_URL}")
    try:
        with tempfile.TemporaryDirectory() as tmp:
            archive = os.path.join(tmp, "mpv.7z")
            _download_to_file(_find_mpv_archive_url(), archive, timeout=120, label="mpv")
            # Official reduced 7-Zip extractor supports the BCJ2 filter used by
            # libmpv builds; Python's py7zr and Windows tar do not.
            extractor = os.path.join(tmp, "7zr.exe")
            _download_to_file("https://www.7-zip.org/a/7zr.exe", extractor, timeout=60)
            stage = os.path.join(tmp, "extracted")
            os.makedirs(stage)
            check_job_cancelled()
            report_job_status("Extracting mpv video playback...")
            subprocess.run([extractor, "e", archive, "-o" + stage, "-y", "*.dll"],
                           check=True, capture_output=True, timeout=120,
                           creationflags=_SUBPROCESS_FLAGS)
            if not os.path.isfile(os.path.join(stage, "libmpv-2.dll")):
                raise RuntimeError("The downloaded archive has no libmpv DLL.")
            # Retain upstream licensing and source information with the runtime.
            _download_to_file("https://raw.githubusercontent.com/mpv-player/mpv/master/LICENSE.GPL",
                              os.path.join(stage, "LICENSE.GPL"), timeout=30)
            with open(os.path.join(stage, "SOURCE.txt"), "w", encoding="utf-8") as out:
                out.write("mpv: https://mpv.io/\nSource: https://github.com/mpv-player/mpv\n"
                          "Windows builds and build scripts: https://github.com/shinchiro/mpv-winbuild-cmake\n")
            dest = os.path.join(_bundled_dir(), "mpv")
            os.makedirs(dest, exist_ok=True)
            for name in os.listdir(stage):
                shutil.copy2(os.path.join(stage, name), os.path.join(dest, name))
    except Exception as exc:
        raise RuntimeError(f"Couldn't install mpv ({exc}). Manual download: {MPV_MANUAL_DOWNLOAD_URL}") from exc
    if not mpv_available():
        raise RuntimeError("mpv was downloaded but could not be loaded. Check that its architecture matches Python.")
    return dest
