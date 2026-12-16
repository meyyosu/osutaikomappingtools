"""Metadata logic and helpers."""

from __future__ import annotations

import os
from typing import List
from osu_parser import Beatmap



# =============================================================================
# Metadata Manager
# =============================================================================
def apply_metadata_to_diffs(folder: str, diff_files: List[str], meta: dict):
    for fname in diff_files:
        bm = Beatmap(os.path.join(folder, fname))
        bm.apply_metadata(meta)
        bm.save()


def import_metadata_from(folder: str, diff_file: str) -> dict:
    bm = Beatmap(os.path.join(folder, diff_file))
    return bm.get_metadata()
