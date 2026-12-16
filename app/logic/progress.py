"""Progress logic and helpers."""

from __future__ import annotations

import threading
from contextlib import contextmanager



_job_progress = threading.local()


@contextmanager
def progress_reporting(callback, cancel_event=None, status_callback=None):
    """Route measurable stage progress to this worker's UI-independent sink."""
    previous = _job_progress.__dict__.copy()
    _job_progress.callback = callback
    _job_progress.cancel_event = cancel_event
    _job_progress.status_callback = status_callback
    try:
        yield
    finally:
        _job_progress.__dict__.clear()
        _job_progress.__dict__.update(previous)


def report_job_progress(fraction):
    """Report a stage's fraction, or None while its progress is unknown."""
    callback = getattr(_job_progress, "callback", None)
    if callback is not None:
        callback(None if fraction is None else max(0.0, min(0.99, fraction)))


class JobCancelled(RuntimeError):
    """Cooperative cancellation of a worker's current resource operation."""


def check_job_cancelled():
    event = getattr(_job_progress, "cancel_event", None)
    if event is not None and event.is_set():
        raise JobCancelled("Installation cancelled")


def report_job_status(message):
    callback = getattr(_job_progress, "status_callback", None)
    if callback is not None:
        callback(message)
