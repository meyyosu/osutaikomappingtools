"""Background logic and helpers."""

from __future__ import annotations

import os
import shutil
import tempfile
from typing import List
from osu_parser import Beatmap
from .file_ops import (
    _unique_dest_filename,
)
from .progress import check_job_cancelled



# =============================================================================
# BG Offset Shifter
#
# Approach validated against a real community tool (osutaiko-mapping-helper,
# BGHelper.cs / BGSetterForm.cs): the offset is stored as literal x,y
# numbers in the background event line — "0,0,\"bg.jpg\",x,y" — which is an
# official part of the .osu format the game itself reads to position the
# background. The image file is never modified for the offset itself (only
# optionally re-saved when converting .png -> .jpg). All positioning math
# happens in osu!'s own canonical 854x480 pixel space so the stored value
# means the same thing this tool, the game, and other tools all agree on.
# y=0 means the background sits centered within the visible band beneath
# the playfield bar — evenly offscreen on both sides when the image is
# taller than the band — not anchored to either edge of it.
# =============================================================================
def list_song_folder_images(folder: str) -> List[str]:
    if not folder or not os.path.isdir(folder):
        return []
    return sorted([f for f in os.listdir(folder) if f.lower().endswith((".jpg", ".jpeg", ".png"))])


def import_external_bg_image(folder: str, src_path: str) -> str:
    """Copies a background image picked from outside the map folder (BG
    Settings' Browse button) into the map folder, so the rest of BG
    Settings (offset math, preview, apply) can treat it exactly like any
    other image already sitting there. Returns the final filename inside
    `folder` — same as `src_path`'s own basename unless a different file
    with that name was already present, in which case the copy is
    renamed rather than overwriting it."""
    filename = os.path.basename(src_path)
    dest = os.path.join(folder, filename)
    if os.path.exists(dest) and not os.path.samefile(src_path, dest):
        filename = _unique_dest_filename(folder, filename)
        dest = os.path.join(folder, filename)
    if not os.path.exists(dest):
        shutil.copy2(src_path, dest)
    return filename


OSU_W, OSU_H = 854, 480          # osu!'s canonical widescreen pixel space
BAND_H = 228                      # visible background band height within it
PLAYFIELD_H = OSU_H - BAND_H      # taiko playfield/HUD bar height (the rest) — 252/480, i.e. 315px of the 1024x600 preview
TAIKO_LANE_FRAC = PLAYFIELD_H / OSU_H

PREVIEW_CANVAS_W = 1024
PREVIEW_CANVAS_H = 600

BG_PREVIEW_DIM = 0.7  # cosmetic darken factor for the preview only


def _process_bg_native(img):
    """Reproduces BGHelper.SetBgOnForm: if the image is wider than 16:9,
    crop it to 16:9 (centered) then scale to exactly OSU_H tall; otherwise
    (image is 16:9 or taller) don't crop — scale to OSU_W wide, which may
    leave it taller than OSU_H (that extra height is what you pan through)."""
    iw, ih = img.size
    ratio = ih / iw if iw else 1
    if ratio < (9 / 16) - 1e-6:
        crop_w = ih * (16 / 9)
        diff_w = (iw - crop_w) / 2
        cropped = img.crop((round(diff_w), 0, round(diff_w + crop_w), ih))
        scale = OSU_H / ih if ih else 1
        new_w = max(1, round(cropped.width * scale))
        return cropped.resize((new_w, OSU_H))
    else:
        scale = OSU_W / iw if iw else 1
        new_h = max(1, round(ih * scale))
        return img.resize((OSU_W, new_h))


def get_offset_bounds(image_path: str) -> "tuple[int, int]":
    """The valid range for the y offset — symmetric around 0, since 0 means
    perfectly centered within the visible band (equal amount hidden above,
    under the playfield bar, and below, off the bottom edge)."""
    from PIL import Image

    with Image.open(image_path) as img:
        iw, ih = img.size
    ratio = ih / iw if iw else 1
    if ratio < (9 / 16) - 1e-6:
        processed_h = OSU_H
    else:
        scale = OSU_W / iw if iw else 1
        processed_h = max(1, round(ih * scale))
    band_h = BAND_H
    extra = max(0, processed_h - band_h)
    return -int(round(extra / 2)), int(round(extra / 2))


def _crop_to_band(processed_img, offset_y: int, band_w: int, band_h: int):
    """Crops `processed_img` (already scaled to the right width) down to a
    `band_h`-tall slice — the part of the image that's actually visible
    beneath the playfield bar. At offset_y=0 this slice is exactly centered
    on the image, so if the image is taller than the band, equal amounts
    are hidden above (under the bar) and below (off the bottom edge) —
    "offscreen evenly", not anchored to either edge."""
    from PIL import Image

    ph = processed_img.height
    extra = max(0, ph - band_h)

    render_offset = max(-extra / 2, min(extra / 2, offset_y))

    center = ph / 2
    crop_top = round(center - band_h / 2 - render_offset)
    crop_top = max(0, min(crop_top, max(0, ph - band_h)))
    cropped = processed_img.crop((0, crop_top, band_w, crop_top + band_h))

    if cropped.height < band_h:
        padded = Image.new("RGB", (band_w, band_h), (0, 0, 0))
        padded.paste(cropped, (0, (band_h - cropped.height) // 2))
        cropped = padded
    return cropped, render_offset


def _compose_native_frame(image_path: str, offset_y: int):
    """Builds the OSU_W x OSU_H composite: the visible band (beneath the
    playfield bar) shows the background centered on `offset_y`, with the
    opaque playfield bar drawn over the top PLAYFIELD_H rows."""
    from PIL import Image, ImageDraw

    img = Image.open(image_path).convert("RGB")
    processed = _process_bg_native(img)
    dimmed = Image.eval(processed, lambda p: int(p * BG_PREVIEW_DIM))

    band_h = BAND_H
    band, offset_y = _crop_to_band(dimmed, offset_y, OSU_W, band_h)

    canvas = Image.new("RGB", (OSU_W, OSU_H), (0, 0, 0))
    canvas.paste(band, (0, PLAYFIELD_H))
    draw = ImageDraw.Draw(canvas)
    draw.rectangle([0, 0, OSU_W - 1, PLAYFIELD_H - 1], fill=(0, 0, 0))
    return canvas, offset_y


def render_bg_preview(image_path: str, offset_y: int,
                       canvas_w=PREVIEW_CANVAS_W, canvas_h=PREVIEW_CANVAS_H):
    """Renders the live preview at `canvas_w`x`canvas_h` (just a crisper
    upscale of the OSU_W x OSU_H canonical composite — all the actual
    positioning math happens in osu!'s own pixel space, matching exactly
    what the game and other tools will show)."""
    canvas, _ = _compose_native_frame(image_path, offset_y)
    return canvas.resize((canvas_w, canvas_h))


def apply_bg_offset(folder: str, diff_files: List[str], bg_file: str, new_offset: int,
                     convert_to_jpg: bool, jpg_filename=None, overwrite_jpg=False):
    """Writes the y offset directly into each selected diff's background
    event line (x stays 0) — no image pixels are touched for the offset
    itself. Optionally converts .png -> .jpg (a plain re-save, no crop).
    jpg_filename selects a renamed output; replacing an existing JPG
    requires overwrite_jpg=True after the UI obtains consent."""
    folder = os.path.abspath(folder)
    src_path = os.path.join(folder, bg_file)

    final_name = bg_file
    if convert_to_jpg and bg_file.lower().endswith(".png"):
        from PIL import Image
        final_name = jpg_filename or os.path.splitext(bg_file)[0] + ".jpg"
        # Exclusive creation prevents silent overwrites, including a file
        # created after the UI's collision check. Overwrite requires consent.
        with Image.open(src_path) as source:
            img = source.convert("RGB")
        with open(os.path.join(folder, final_name), "wb" if overwrite_jpg else "xb") as output:
            img.save(output, "JPEG", quality=95)
        if os.path.abspath(os.path.join(folder, final_name)) != os.path.abspath(src_path):
            try:
                os.remove(src_path)
            except OSError:
                pass

    for fname in diff_files:
        path = os.path.join(folder, fname)
        bm = Beatmap(path)
        bm.set_background_filename(final_name)
        bm.set_background_offset(0, int(round(new_offset)))
        bm.save()

    return final_name


RC_MAX_BG_W, RC_MAX_BG_H = 2560, 1440


def fit_bg_to_rc(w: int, h: int) -> tuple[int, int]:
    """Fit a background to the RC dimensions while preserving its aspect ratio."""
    width_factor = RC_MAX_BG_W / w
    height_factor = RC_MAX_BG_H / h
    if width_factor <= height_factor:
        return RC_MAX_BG_W, max(1, round(h * width_factor))
    return max(1, round(w * height_factor)), RC_MAX_BG_H


def downscale_bg_image(folder: str, bg_file: str) -> "tuple[str, bool]":
    """Fit an oversized background inside the 2560x1440 RC container.

    If either source dimension exceeds its respective limit, the image is
    scaled to fit inside the container. Images whose width and height are
    both already within the limits are left untouched. The original aspect
    ratio and filename are preserved.
    """
    from PIL import Image

    check_job_cancelled()
    folder = os.path.abspath(folder)
    src_path = os.path.join(folder, bg_file)
    if not os.path.isfile(src_path):
        raise RuntimeError(f"Background image {bg_file} not found.")

    with Image.open(src_path) as im:
        w, h = im.size
        if w <= RC_MAX_BG_W and h <= RC_MAX_BG_H:
            return bg_file, False

        resized = im.resize(fit_bg_to_rc(w, h), Image.LANCZOS)

        ext = os.path.splitext(bg_file)[1].lower()
        fd, tmp_out = tempfile.mkstemp(suffix=ext or ".png", dir=folder)
        os.close(fd)
        try:
            if ext in (".jpg", ".jpeg"):
                resized.convert("RGB").save(tmp_out, "JPEG", quality=95)
            else:
                resized.save(tmp_out, "PNG")
            check_job_cancelled()
            os.replace(tmp_out, src_path)
            tmp_out = None
        finally:
            if tmp_out and os.path.exists(tmp_out):
                try:
                    os.remove(tmp_out)
                except OSError:
                    pass

    return bg_file, True
