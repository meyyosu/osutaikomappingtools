"""Upscaling logic and helpers."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
import zipfile
from typing import List, Optional
from .background import (
    RC_MAX_BG_H,
    RC_MAX_BG_W,
)
from .binaries import (
    _SUBPROCESS_FLAGS,
    _bundled_dir,
)
from .downloads import (
    _download_to_file,
)
from .progress import (
    check_job_cancelled,
    report_job_status,
)



# =============================================================================
# BG upscale (waifu2x-ncnn-vulkan)
#
# waifu2x-ncnn-vulkan is a standalone command-line upscaler (nihui's port,
# https://github.com/nihui/waifu2x-ncnn-vulkan) — a single .exe plus a set
# of model folders and a vulkan runtime DLL, no installer. There's no
# winget package for it, so `install_waifu2x_bundled` only has the direct-
# download path (the GitHub "latest" release's `*-windows.zip` asset,
# located via the releases API via a
# directory listing). Everything is unpacked into `<bundled>/waifu2x/`;
# `resolve_waifu2x_exe` also accepts a copy sitting directly next to the
# app or on PATH, same bundled-first-then-PATH spirit as ffmpeg.
# =============================================================================
WAIFU2X_DIR_NAME = "waifu2x"
_WAIFU2X_RELEASES_API = "https://api.github.com/repos/nihui/waifu2x-ncnn-vulkan/releases/latest"
WAIFU2X_MANUAL_DOWNLOAD_URL = "https://github.com/nihui/waifu2x-ncnn-vulkan/releases"

# UI label -> model folder name shipped inside the waifu2x zip.
WAIFU2X_MODELS = {
    "CUnet": "models-cunet",
    "UpConv7 Anime": "models-upconv_7_anime_style_art_rgb",
    "UpConv7 Photo": "models-upconv_7_photo",
}
WAIFU2X_MODEL_OPTIONS = list(WAIFU2X_MODELS)
WAIFU2X_SCALE_OPTIONS = ["RC compliance", "2x", "3x", "4x"]
WAIFU2X_FORMAT_OPTIONS = ["jpg", "png"]
WAIFU2X_DENOISE_OPTIONS = ["-1", "0", "1", "2", "3"]

def _waifu2x_search_dirs() -> List[str]:
    d = _bundled_dir()
    return [os.path.join(d, WAIFU2X_DIR_NAME), d]


def resolve_waifu2x_exe() -> Optional[str]:
    """Absolute path to waifu2x-ncnn-vulkan(.exe) — bundled under
    `<app>/waifu2x/`, sitting directly next to the app, or on PATH — or
    None if it can't be found anywhere."""
    exe_name = "waifu2x-ncnn-vulkan.exe" if os.name == "nt" else "waifu2x-ncnn-vulkan"
    for base in _waifu2x_search_dirs():
        p = os.path.join(base, exe_name)
        if os.path.isfile(p):
            return p
    return shutil.which(exe_name)


def waifu2x_available() -> bool:
    return resolve_waifu2x_exe() is not None


def _find_waifu2x_zip_url() -> str:
    """The latest release's Windows zip asset URL, from the GitHub releases
    API — the asset name is date-versioned (e.g.
    waifu2x-ncnn-vulkan-20220728-windows.zip) so there's no fixed URL."""
    req = urllib.request.Request(_WAIFU2X_RELEASES_API, headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = json.loads(resp.read().decode("utf-8", "ignore"))
    except (OSError, urllib.error.URLError, ValueError) as e:
        raise RuntimeError(f"Couldn't reach GitHub to find a waifu2x build ({e}).")
    for asset in data.get("assets", []):
        name = asset.get("name", "")
        if name.endswith("-windows.zip") and asset.get("browser_download_url"):
            return asset["browser_download_url"]
    raise RuntimeError("Couldn't find a Windows waifu2x build in the latest release — "
                        "its release layout may have changed.")


def _download_and_extract_waifu2x_zip(dest_dir: str):
    """Downloads the current waifu2x-ncnn-vulkan Windows zip and unpacks its
    contents (the exe, every models-* folder, the vulkan DLL) into
    `dest_dir`. The zip's single top-level folder is version-named, so its
    contents are flattened one level as they're written out. Raises
    RuntimeError with a user-facing message on any failure."""
    url = _find_waifu2x_zip_url()
    tmp_zip = None
    try:
        fd, tmp_zip = tempfile.mkstemp(suffix=".zip")
        os.close(fd)
        _download_to_file(url, tmp_zip, timeout=120, label="waifu2x")

        check_job_cancelled()
        report_job_status("Extracting downloaded files...")
        with zipfile.ZipFile(tmp_zip) as zf:
            names = zf.namelist()
            exe_entries = [n for n in names
                           if n.replace("\\", "/").lower().endswith("waifu2x-ncnn-vulkan.exe")]
            if not exe_entries:
                raise RuntimeError(f"Downloaded waifu2x build from {url} didn't contain the "
                                    "executable — the build layout may have changed.")
            exe_norm = exe_entries[0].replace("\\", "/")
            root = exe_norm.rsplit("/", 1)[0] if "/" in exe_norm else ""
            prefix = root + "/" if root else ""

            os.makedirs(dest_dir, exist_ok=True)
            for n in names:
                check_job_cancelled()
                nn = n.replace("\\", "/")
                if nn.endswith("/"):
                    continue
                if prefix and not nn.startswith(prefix):
                    continue
                rel = nn[len(prefix):] if prefix else nn
                if not rel:
                    continue
                out_path = os.path.join(dest_dir, *rel.split("/"))
                os.makedirs(os.path.dirname(out_path) or dest_dir, exist_ok=True)
                with zf.open(n) as src_f, open(out_path, "wb") as out_f:
                    shutil.copyfileobj(src_f, out_f)
    except (OSError, urllib.error.URLError, zipfile.BadZipFile) as e:
        raise RuntimeError(f"Couldn't download/extract waifu2x ({e}). Install it manually from "
                            f"{WAIFU2X_MANUAL_DOWNLOAD_URL} instead.")
    finally:
        if tmp_zip and os.path.exists(tmp_zip):
            os.remove(tmp_zip)


def install_waifu2x_bundled() -> str:
    """Gets waifu2x-ncnn-vulkan sitting under `<app>/waifu2x/`. Meant to run
    on a worker thread — blocks for as long as the download takes. No-op
    (returns "already") if it's already resolvable. Raises RuntimeError
    with a user-facing message on failure."""
    if waifu2x_available():
        return "already"
    if os.name != "nt":
        raise RuntimeError("Automatic waifu2x install is only wired up for Windows. Get a build "
                            f"for your platform from {WAIFU2X_MANUAL_DOWNLOAD_URL}.")
    dest_dir = os.path.join(_bundled_dir(), WAIFU2X_DIR_NAME)
    _download_and_extract_waifu2x_zip(dest_dir)
    if not waifu2x_available():
        raise RuntimeError("waifu2x was downloaded but still couldn't be located afterward.")
    return dest_dir


def _next_pow2_at_least(x: float) -> int:
    """Smallest of waifu2x's supported scale levels (1, 2, 4, 8, 16, 32)
    that is >= x."""
    s = 1
    while s < x and s < 32:
        s *= 2
    return s


def compute_bg_upscale_target(w: int, h: int, scale_opt: str) -> "tuple[int, int]":
    """Final pixel size the upscaled background should end up at.

    "2x"/"3x"/"4x" are literal multipliers. "RC compliance" preserves the
    source aspect ratio and scales until either width reaches 2560 or
    height reaches 1440, whichever limit is reached first."""
    if w <= 0 or h <= 0:
        return w, h
    if scale_opt == "2x":
        return w * 2, h * 2
    if scale_opt == "3x":
        return w * 3, h * 3
    if scale_opt == "4x":
        return w * 4, h * 4
    width_factor = RC_MAX_BG_W / w
    height_factor = RC_MAX_BG_H / h
    if width_factor <= height_factor:
        return RC_MAX_BG_W, max(1, round(h * width_factor))
    return max(1, round(w * height_factor)), RC_MAX_BG_H


def _run_waifu2x(cmd, cwd, timeout=1800):
    """Stop the upscaler promptly when the busy banner cancels this job."""
    check_job_cancelled()
    deadline = time.monotonic() + timeout
    with subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          creationflags=_SUBPROCESS_FLAGS, cwd=cwd) as proc:
        try:
            while True:
                check_job_cancelled()
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise subprocess.TimeoutExpired(cmd, timeout)
                try:
                    stdout, stderr = proc.communicate(timeout=min(0.1, remaining))
                    break
                except subprocess.TimeoutExpired:
                    continue
            check_job_cancelled()
            if proc.returncode:
                raise subprocess.CalledProcessError(proc.returncode, cmd,
                                                    output=stdout, stderr=stderr)
        finally:
            # Reap the process before the caller removes its partial output.
            if proc.poll() is None:
                proc.kill()
            proc.communicate()


def upscale_bg_image(folder: str, bg_file: str, model: str, scale_opt: str,
                      out_format: str, denoise, output_filename=None, overwrite_output=False) -> str:
    """Upscales the map folder's background image in place with
    waifu2x-ncnn-vulkan and returns the resulting filename (the base name
    with a `.jpg`/`.png` extension per `out_format`; the original file is
    removed if the extension changed). waifu2x only upscales by powers of
    2, so for "3x" or an "RC compliance" target that isn't an exact power
    of 2, the power-of-2 result is Lanczos-downscaled to the exact target
    afterwards. output_filename selects a renamed output; replacing a
    different existing file requires overwrite_output=True after consent.
    Raises RuntimeError with a user-facing message on failure."""
    from PIL import Image

    check_job_cancelled()
    exe = resolve_waifu2x_exe()
    if not exe:
        raise RuntimeError("waifu2x-ncnn-vulkan was not found.")
    src_path = os.path.join(folder, bg_file)
    if not os.path.isfile(src_path):
        raise RuntimeError(f"Background image {bg_file} not found.")
    try:
        noise = int(denoise)
    except (TypeError, ValueError):
        noise = 0
    out_format = "png" if str(out_format).lower() == "png" else "jpg"

    with Image.open(src_path) as im:
        w, h = im.size

    tw, th = compute_bg_upscale_target(w, h, scale_opt)
    needed = max(tw / w, th / h) if w and h else 1.0
    w2x_scale = _next_pow2_at_least(needed) if needed > 1.0 else 1
    ext = ".png" if out_format == "png" else ".jpg"

    if (w2x_scale == 1 and noise < 0 and (tw, th) == (w, h)
            and os.path.splitext(bg_file)[1].lower() == ext):
        # Nothing to do — no enlargement, and denoising is off.
        return bg_file

    exe_dir = os.path.dirname(exe)
    model_path = os.path.join(exe_dir, WAIFU2X_MODELS.get(model, "models-cunet"))

    base = os.path.splitext(bg_file)[0]
    fd, tmp_out = tempfile.mkstemp(suffix=ext, dir=folder)
    os.close(fd)
    try:
        # waifu2x-ncnn-vulkan does not overwrite an existing output path. It
        # may still exit with code 0 while leaving mkstemp's placeholder empty,
        # which is especially visible with JPG output. Keep the collision-safe
        # unique name, but let waifu2x create the actual file itself.
        os.remove(tmp_out)
        if w2x_scale == 1 and noise < 0:
            # RC may only need a resize/downscale. Avoid asking waifu2x to do
            # a no-op scale-1 pass (which some builds reject).
            with Image.open(src_path) as im:
                fitted = im.resize((tw, th), Image.LANCZOS)
                if ext == ".jpg":
                    fitted.convert("RGB").save(tmp_out, "JPEG", quality=95)
                else:
                    fitted.save(tmp_out, "PNG")
        else:
            cmd = [exe, "-i", src_path, "-o", tmp_out,
                   "-n", str(noise), "-s", str(w2x_scale), "-f", out_format]
            if os.path.isdir(model_path):
                cmd += ["-m", model_path]
            try:
                _run_waifu2x(cmd, cwd=exe_dir)
            except subprocess.CalledProcessError as e:
                detail = ""
                for stream in (e.stderr, e.stdout):
                    if stream:
                        detail = stream.decode("utf-8", "ignore").strip()
                        if detail:
                            break
                raise RuntimeError(f"waifu2x failed: {detail or e}")
            except subprocess.SubprocessError as e:
                raise RuntimeError(f"waifu2x failed: {e}")

            if not os.path.isfile(tmp_out) or os.path.getsize(tmp_out) == 0:
                raise RuntimeError("waifu2x finished without creating a valid output image.")

        check_job_cancelled()
        # waifu2x only scales by powers of 2. Resize its result to the exact
        # aspect-preserving target afterward.
        if tw >= 1 and th >= 1:
            with Image.open(tmp_out) as im:
                im.load()
                needs_resize = im.size != (tw, th)
                resized = im.resize((tw, th), Image.LANCZOS) if needs_resize else None
            if resized is not None:
                if ext == ".jpg":
                    resized.convert("RGB").save(tmp_out, "JPEG", quality=95)
                else:
                    resized.save(tmp_out)

        check_job_cancelled()
        final_name = output_filename or base + ext
        final_path = os.path.join(folder, final_name)
        if (os.path.normcase(os.path.abspath(final_path)) != os.path.normcase(os.path.abspath(src_path))
                and os.path.exists(final_path) and not overwrite_output):
            raise FileExistsError(f"Background image {final_name} already exists.")
        os.replace(tmp_out, final_path)
        tmp_out = None
        if (os.path.normcase(os.path.abspath(final_path)) != os.path.normcase(os.path.abspath(src_path))
                and os.path.exists(src_path)):
            try:
                os.remove(src_path)
            except OSError:
                pass
        return final_name
    finally:
        if tmp_out and os.path.exists(tmp_out):
            try:
                os.remove(tmp_out)
            except OSError:
                pass
