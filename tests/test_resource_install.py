"""Resource installation must avoid silent winget waits and stop cancelled downloads."""
from io import BytesIO
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import tools_logic as logic


class ResourceInstallTests(unittest.TestCase):
    def test_missing_ffmpeg_downloads_directly_without_running_winget(self):
        with tempfile.TemporaryDirectory() as folder, \
                patch.object(logic, "_bundled_dir", return_value=folder), \
                patch.object(logic.shutil, "which", side_effect=lambda name: "winget.exe" if name == "winget" else None), \
                patch.object(logic, "_find_winget_ffmpeg_suite", return_value=(None, None)), \
                patch.object(logic, "_download_and_extract_ffmpeg_zip") as download, \
                patch.object(logic.subprocess, "run") as run:
            self.assertEqual(logic.install_ffmpeg_suite_bundled(), folder)
            download.assert_called_once_with(folder, True, True)
            run.assert_not_called()

    def test_reuses_winget_files_when_process_path_is_stale(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "winget"
            source.mkdir()
            for name in ("ffmpeg.exe", "ffprobe.exe"):
                (source / name).write_bytes(b"existing binary")
            with patch.object(logic, "_bundled_dir", return_value=folder), \
                    patch.object(logic.shutil, "which", return_value=None), \
                    patch.object(logic, "_find_winget_ffmpeg_suite", return_value=(str(source / "ffmpeg.exe"), str(source / "ffprobe.exe"))), \
                    patch.object(logic, "_download_and_extract_ffmpeg_zip") as download:
                logic.install_ffmpeg_suite_bundled()
                self.assertEqual((Path(folder) / "ffprobe.exe").read_bytes(), b"existing binary")
                download.assert_not_called()

    def test_cancel_interrupts_current_download(self):
        event = threading.Event()
        response = BytesIO(b"x" * 150000)
        response.headers = {"Content-Length": "150000"}
        def progress(value):
            event.set()
        with tempfile.TemporaryDirectory() as folder, \
                patch.object(logic.urllib.request, "urlopen", return_value=response), \
                logic.progress_reporting(progress, event):
            target = Path(folder) / "partial.zip"
            with self.assertRaises(logic.JobCancelled):
                logic._download_to_file("https://example.com/file", str(target))
            self.assertLess(target.stat().st_size, 150000)

    def test_cancel_does_not_retry_another_ffmpeg_mirror(self):
        with patch.object(logic, "_download_and_extract_ffmpeg_zip_from", side_effect=logic.JobCancelled()) as download:
            with self.assertRaises(logic.JobCancelled):
                logic._download_and_extract_ffmpeg_zip("unused")
            self.assertEqual(download.call_count, 1)

    def test_truncated_download_is_reported(self):
        response = BytesIO(b"partial")
        response.headers = {"Content-Length": "1000"}
        with tempfile.TemporaryDirectory() as folder, \
                patch.object(logic.urllib.request, "urlopen", return_value=response):
            with self.assertRaisesRegex(RuntimeError, "Incomplete download"):
                logic._download_to_file("https://example.com/file", str(Path(folder) / "file"))

    def test_trickling_response_cannot_run_forever(self):
        clock = [0.0]
        class Trickle(BytesIO):
            def read1(self, size):
                clock[0] += 6
                return super().read(size)
        for kwargs, error in (({"min_speed": 128 * 1024}, "too slow"),
                              ({"max_duration": 20}, "exceeded")):
            response = Trickle(b"x" * 150000)
            response.headers = {"Content-Length": "150000"}
            with self.subTest(kwargs=kwargs), tempfile.TemporaryDirectory() as folder, \
                    patch.object(logic.urllib.request, "urlopen", return_value=response), \
                    patch.object(logic.time, "monotonic", side_effect=lambda: clock[0]):
                with self.assertRaisesRegex(RuntimeError, error):
                    logic._download_to_file("https://example.com/file", str(Path(folder) / "file"), **kwargs)

    def test_slow_mirror_triggers_fallback(self):
        with patch.object(logic, "_download_and_extract_ffmpeg_zip_from", side_effect=[RuntimeError("source is too slow"), None]) as download:
            logic._download_and_extract_ffmpeg_zip("unused")
            self.assertEqual(download.call_count, 2)
            self.assertEqual(download.call_args.args[0], logic.FFMPEG_DIRECT_DOWNLOAD_URLS[1])

    def test_download_status_includes_received_bytes_and_speed(self):
        clock = [0.0]
        class Timed(BytesIO):
            def read1(self, size):
                clock[0] += 1
                return super().read(size)
        response = Timed(b"x" * 150000)
        response.headers = {"Content-Length": "150000"}
        statuses = []
        with tempfile.TemporaryDirectory() as folder, \
                patch.object(logic.urllib.request, "urlopen", return_value=response), \
                patch.object(logic.time, "monotonic", side_effect=lambda: clock[0]), \
                logic.progress_reporting(lambda v: None, status_callback=statuses.append):
            logic._download_to_file("https://example.com/file", str(Path(folder) / "file"), label="FFmpeg")
        self.assertTrue(any("Downloading FFmpeg:" in text and "MB" in text and "KB/s" in text for text in statuses))

    def test_status_and_cancel_context_restored_after_nested_reporter(self):
        event = threading.Event()
        statuses = []
        with logic.progress_reporting(lambda value: None, event, statuses.append):
            with logic.progress_reporting(lambda value: None):
                logic.report_job_status("inner")
            logic.report_job_status("Downloading mpv")
            event.set()
            with self.assertRaises(logic.JobCancelled):
                logic.check_job_cancelled()
        logic.check_job_cancelled()
        self.assertEqual(statuses, ["Downloading mpv"])


if __name__ == "__main__":
    unittest.main()
