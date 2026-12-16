"""Downloads logic and helpers."""

from __future__ import annotations

import re
import time
import urllib.error
import urllib.request
from .progress import (
    check_job_cancelled,
    report_job_progress,
    report_job_status,
)



def _download_to_file(url: str, dest_path: str, timeout: int = 60, max_hops: int = 4,
                      max_duration: float = 300, min_speed: int = 0, label: str = "resource"):
    """GETs `url` into `dest_path`, following not just real HTTP redirects
    (which `urlopen` already does on its own) but also "meta refresh" HTML
    redirect pages — confirmed for real during development that
    VideoLAN's mirror selector sometimes answers a direct download URL
    with `200 OK` + an HTML page containing
    `<meta http-equiv="refresh" content="5;URL='...'">` instead of a
    proper `3xx` redirect, which `urlopen` has no way to follow on its
    own. Raises RuntimeError (not caught here) if that happens more than
    `max_hops` times, or `OSError`/`urllib.error.URLError` on a genuine
    network failure — left to the caller, which already wraps its own
    zip-extraction logic in a broader try/except covering both."""
    started = time.monotonic()
    last_status = started

    def check_deadline():
        check_job_cancelled()
        if time.monotonic() - started >= max_duration:
            raise RuntimeError(f"Download from {url} exceeded {max_duration:g} seconds. Please try again.")

    for _ in range(max_hops):
        check_deadline()
        report_job_status(f"Connecting to download {label}...")
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=min(timeout, 15)) as resp:
            # read1 returns available bytes instead of waiting to fill a chunk.
            read = getattr(resp, "read1", resp.read)
            first = read(4096)
            check_deadline()
            looks_html = (first.lstrip()[:15].lower().startswith(b"<!doctype html")
                          or first.lstrip()[:5].lower().startswith(b"<html"))
            if looks_html:
                text = first.decode("utf-8", "ignore")
                m = re.search(r'http-equiv=["\']refresh["\'][^>]*url=[\'"]([^\'"]+)[\'"]',
                               text, re.IGNORECASE)
                if not m:
                    raise RuntimeError(f"Got an HTML page instead of a file from {url}.")
                url = m.group(1)
                continue
            with open(dest_path, "wb") as f:
                f.write(first)
                try:
                    total = int(resp.headers.get("Content-Length", "0"))
                except (TypeError, ValueError):
                    total = 0
                downloaded = len(first)
                report_job_progress(downloaded / total if total > 0 else None)
                while True:
                    check_deadline()
                    chunk = read(1 << 16)
                    check_deadline()
                    if not chunk:
                        break
                    f.write(chunk)
                    downloaded += len(chunk)
                    now = time.monotonic()
                    elapsed = max(0.001, now - started)
                    speed = downloaded / elapsed
                    if min_speed and elapsed >= 15 and speed < min_speed:
                        raise RuntimeError(f"Download source is too slow ({speed / 1024:.0f} KB/s): {url}")
                    if now - last_status >= 0.5:
                        size = f"{downloaded / 1048576:.1f}"
                        if total > 0:
                            size += f" / {total / 1048576:.1f}"
                        report_job_status(f"Downloading {label}: {size} MB ({speed / 1024:.0f} KB/s)")
                        last_status = now
                    if total > 0:
                        report_job_progress(downloaded / total)
            if total > 0 and downloaded != total:
                raise RuntimeError(f"Incomplete download from {url}: received {downloaded} of {total} bytes.")
            report_job_progress(None)
            return
    raise RuntimeError(f"Too many redirect hops downloading {url}.")
