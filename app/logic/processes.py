"""Processes logic and helpers."""

from __future__ import annotations

import os
import subprocess
import tempfile
import threading
from typing import List
from .binaries import (
    _SUBPROCESS_FLAGS,
)
from .media_probe import (
    probe_media_duration_seconds,
)
from .progress import (
    _job_progress,
    check_job_cancelled,
    report_job_progress,
)



def _run_ffmpeg(cmd: List[str], timeout: int = 600):
    check_job_cancelled()
    cancel_event = getattr(_job_progress, "cancel_event", None)
    if getattr(_job_progress, "callback", None) is None and cancel_event is None:
        subprocess.run(cmd, check=True, capture_output=True, timeout=timeout,
                       creationflags=_SUBPROCESS_FLAGS)
        return
    duration = None
    if "-t" in cmd:
        try:
            duration = float(cmd[cmd.index("-t") + 1])
        except ValueError:
            pass
    elif "-i" in cmd:
        source = cmd[cmd.index("-i") + 1]
        if os.path.isfile(source) and "concat" not in cmd:
            duration = probe_media_duration_seconds(source)
    report_job_progress(0.0 if duration else None)
    progress_cmd = cmd[:1] + ["-progress", "pipe:1", "-nostats"] + cmd[1:]
    # Keep diagnostics off the progress pipe, without risking a full stderr
    # pipe blocking the encoder. The timer preserves the existing timeout.
    with tempfile.TemporaryFile() as errors:
        with subprocess.Popen(progress_cmd, stdout=subprocess.PIPE, stderr=errors,
                              creationflags=_SUBPROCESS_FLAGS) as proc:
            expired = threading.Event()
            def kill_on_timeout():
                expired.set()
                proc.kill()
            timer = threading.Timer(timeout, kill_on_timeout)
            timer.daemon = True
            timer.start()
            # Read-loop cancellation alone cannot stop an encoder that has
            # stalled without writing progress. Watch the event independently.
            stopped = threading.Event()
            def watch_cancel():
                while not stopped.wait(0.05):
                    if cancel_event is not None and cancel_event.is_set():
                        if proc.poll() is None:
                            proc.kill()
                        return
            watcher = threading.Thread(target=watch_cancel, daemon=True)
            watcher.start()
            try:
                for line in proc.stdout:
                    if duration and line.startswith(b"out_time_us="):
                        try:
                            report_job_progress(int(line.split(b"=", 1)[1]) / (duration * 1_000_000))
                        except ValueError:
                            pass
                proc.wait()
            finally:
                stopped.set()
                watcher.join()
                timer.cancel()
                report_job_progress(None)
            check_job_cancelled()
            errors.seek(0)
            detail = errors.read()
            if expired.is_set():
                raise subprocess.TimeoutExpired(cmd, timeout, stderr=detail)
            if proc.returncode:
                raise subprocess.CalledProcessError(proc.returncode, cmd, stderr=detail)
