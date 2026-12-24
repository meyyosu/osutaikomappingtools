"""Real-ESRGAN installation and background upscaling."""

from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
import zipfile

from .background import fit_bg_to_rc
from .binaries import _SUBPROCESS_FLAGS, _bundled_dir
from .downloads import _download_to_file
from .progress import check_job_cancelled, report_job_status


REALESRGAN_DIR_NAME = "realesrgan"
REALESRGAN_MANUAL_DOWNLOAD_URL = "https://github.com/xinntao/Real-ESRGAN/releases/tag/v0.2.5.0"
# The main Real-ESRGAN project's archive includes the still-image model weights.
_REALESRGAN_WINDOWS_ZIP = (
    "https://github.com/xinntao/Real-ESRGAN/releases/download/v0.2.5.0/"
    "realesrgan-ncnn-vulkan-20220424-windows.zip"
)

REALESRGAN_MODELS = {
    "Anime / Art": "realesrgan-x4plus-anime",
    "General / Photo": "realesrgan-x4plus",
}
REALESRGAN_MODEL_OPTIONS = list(REALESRGAN_MODELS)
REALESRGAN_DEFAULT_MODEL = REALESRGAN_MODEL_OPTIONS[0]
REALESRGAN_SCALE_OPTIONS = ["RC compliance", "2x", "3x", "4x"]
REALESRGAN_FORMAT_OPTIONS = ["jpg", "png"]


def _has_realesrgan_models(folder: Path) -> bool:
    return all(
        (folder / "models" / f"{model}.{ext}").is_file()
        for model in REALESRGAN_MODELS.values()
        for ext in ("param", "bin")
    )


def resolve_realesrgan_exe() -> str | None:
    """Find a portable executable alongside its model files."""
    name = "realesrgan-ncnn-vulkan.exe" if os.name == "nt" else "realesrgan-ncnn-vulkan"
    app_dir = Path(_bundled_dir())
    candidates = [app_dir / REALESRGAN_DIR_NAME / name, app_dir / name]
    on_path = shutil.which(name)
    if on_path:
        candidates.append(Path(on_path).resolve())
    for exe in candidates:
        if exe.is_file() and _has_realesrgan_models(exe.parent):
            return str(exe)
    return None


def realesrgan_available() -> bool:
    return resolve_realesrgan_exe() is not None


def _publish_realesrgan_exe(source: Path, destination: Path) -> None:
    # A Windows move preserves ACLs, including the private ACL of the
    # extraction directory. Create the staged file next to its destination
    # so it inherits the installation directory's permissions.
    fd, staged_path = tempfile.mkstemp(prefix=".realesrgan-", suffix=".tmp", dir=destination.parent)
    staged = Path(staged_path)
    try:
        with os.fdopen(fd, "wb") as output, source.open("rb") as original:
            shutil.copyfileobj(original, output)
        check_job_cancelled()
        staged.replace(destination)
    finally:
        staged.unlink(missing_ok=True)


def install_realesrgan_bundled() -> str:
    """Install the official portable Windows executable and its models."""
    if realesrgan_available():
        return "already"
    if os.name != "nt":
        raise RuntimeError(f"Download Real-ESRGAN for your platform from {REALESRGAN_MANUAL_DOWNLOAD_URL}.")

    dest = Path(_bundled_dir()) / REALESRGAN_DIR_NAME
    try:
        with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
            stage = Path(tmp) / "extracted"
            archive = Path(tmp) / "realesrgan.zip"
            _download_to_file(_REALESRGAN_WINDOWS_ZIP, archive, timeout=120, label="Real-ESRGAN")

            report_job_status("Extracting Real-ESRGAN...")
            with zipfile.ZipFile(archive) as package:
                for member in package.infolist():
                    check_job_cancelled()
                    package.extract(member, stage)

            exe = next(stage.rglob("realesrgan-ncnn-vulkan.exe"), None)
            if exe is None or not _has_realesrgan_models(exe.parent):
                raise RuntimeError("The archive is missing the executable or model files.")
            check_job_cancelled()
            if realesrgan_available():
                return "already"

            # Copy the support files before publishing the executable.
            shutil.copytree(exe.parent, dest, dirs_exist_ok=True,
                            ignore=shutil.ignore_patterns(exe.name))
            _publish_realesrgan_exe(exe, dest / exe.name)
    except (OSError, zipfile.BadZipFile, RuntimeError) as exc:
        check_job_cancelled()
        raise RuntimeError(
            f"Couldn't install Real-ESRGAN ({exc}). "
            f"Manual download: {REALESRGAN_MANUAL_DOWNLOAD_URL}"
        ) from exc
    return str(dest)


def compute_bg_upscale_target(w: int, h: int, scale_opt: str) -> tuple[int, int]:
    """Return the aspect-preserving RC fit or an explicit pixel multiplier."""
    if w <= 0 or h <= 0:
        return w, h
    if scale_opt in ("2x", "3x", "4x"):
        factor = int(scale_opt[0])
        return w * factor, h * factor
    return fit_bg_to_rc(w, h)


def bg_needs_realesrgan(folder: str, bg_file: str, scale_opt: str) -> bool:
    """An RC fit that only shrinks or converts the source can run locally."""
    from PIL import Image

    with Image.open(os.path.join(folder, bg_file)) as image:
        w, h = image.size
    tw, th = compute_bg_upscale_target(w, h, scale_opt)
    return tw > w or th > h


def _run_realesrgan(cmd, cwd, timeout=1800):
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
                     out_format: str, output_filename=None, overwrite_output=False) -> str:
    """Resize a background in place, using Real-ESRGAN for enlargement.

    The still-image models are native 4x. Pillow fits their PNG output to
    the exact target before saving in the requested format. A renamed
    output replaces an existing file only with consent.
    """
    from PIL import Image

    check_job_cancelled()
    folder = os.path.abspath(folder)
    src_path = os.path.join(folder, bg_file)
    if not os.path.isfile(src_path):
        raise RuntimeError(f"Background image {bg_file} not found.")
    with Image.open(src_path) as image:
        w, h = image.size

    target = compute_bg_upscale_target(w, h, scale_opt)
    use_png = str(out_format).lower() == "png"
    ext = ".png" if use_png else ".jpg"
    base, source_ext = os.path.splitext(bg_file)
    final_name = output_filename or base + ext
    final_path = os.path.join(folder, final_name)
    same_file = os.path.normcase(final_path) == os.path.normcase(src_path)
    if same_file and target == (w, h) and source_ext.lower() == ext:
        return bg_file
    if not same_file and not overwrite_output and os.path.exists(final_path):
        raise FileExistsError(f"Background image {final_name} already exists.")

    with tempfile.TemporaryDirectory(dir=folder) as stage:
        image_path = src_path
        if target[0] > w or target[1] > h:
            exe = resolve_realesrgan_exe()
            if not exe:
                raise RuntimeError("Real-ESRGAN and its models were not found.")
            image_path = os.path.join(stage, "upscaled.png")
            model_name = REALESRGAN_MODELS.get(model, REALESRGAN_MODELS[REALESRGAN_DEFAULT_MODEL])
            cmd = [exe, "-i", src_path, "-o", image_path,
                   "-n", model_name, "-s", "4", "-f", "png"]
            try:
                _run_realesrgan(cmd, cwd=os.path.dirname(exe))
            except subprocess.CalledProcessError as exc:
                detail = (exc.stderr or exc.stdout or b"").decode("utf-8", "replace").strip()
                raise RuntimeError(f"Real-ESRGAN failed: {detail or exc}") from exc
            except (OSError, subprocess.SubprocessError) as exc:
                raise RuntimeError(f"Real-ESRGAN failed: {exc}") from exc
            if not os.path.isfile(image_path) or not os.path.getsize(image_path):
                raise RuntimeError("Real-ESRGAN finished without creating a valid output image.")

        check_job_cancelled()
        tmp_out = os.path.join(stage, "background" + ext)
        with Image.open(image_path) as source:
            image = source.resize(target, Image.Resampling.LANCZOS) if source.size != target else source
            if use_png:
                image.save(tmp_out, "PNG")
            else:
                image.convert("RGB").save(tmp_out, "JPEG", quality=95)

        check_job_cancelled()
        if same_file or overwrite_output:
            os.replace(tmp_out, final_path)
        elif os.name == "nt":
            os.rename(tmp_out, final_path)
        else:
            os.link(tmp_out, final_path)
        if not same_file:
            try:
                os.remove(src_path)
            except OSError:
                pass
    return final_name
