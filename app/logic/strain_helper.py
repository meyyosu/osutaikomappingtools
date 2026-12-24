"""Locate the self-contained Windows strain helper."""

from pathlib import Path
import sys

from .binaries import _bundled_dir


_HELPER_DIR = "strain_helper"
_HELPER_EXE = "StrainHelper.exe"
_REQUIRED_FILES = (
    _HELPER_EXE, "StrainHelper.dll", "StrainHelper.deps.json",
    "StrainHelper.runtimeconfig.json", "hostfxr.dll", "hostpolicy.dll",
    "coreclr.dll", "osu.Game.Rulesets.Taiko.dll",
)


def find_strain_helper() -> Path | None:
    roots = [Path(_bundled_dir())]
    extraction_dir = getattr(sys, "_MEIPASS", None)
    if extraction_dir:
        # A complete side-by-side runtime lets users replace dependency DLLs.
        roots.append(Path(extraction_dir))
    for root in roots:
        folder = root / _HELPER_DIR
        if all((folder / name).is_file() for name in _REQUIRED_FILES):
            return folder / _HELPER_EXE
    return None
