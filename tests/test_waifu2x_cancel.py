"""Cancelling an upscale must stop its process and preserve the background."""
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import tools_logic as logic


class Waifu2xCancelTests(unittest.TestCase):
    def test_cancel_kills_running_process_and_discards_partial_image(self):
        real_popen = subprocess.Popen
        processes, errors = [], []
        cancel = threading.Event()
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root) / "map"
            folder.mkdir()
            source = folder / "bg.png"
            Image.new("RGB", (8, 8), "red").save(source)
            original = source.read_bytes()
            ready = Path(root) / "ready"

            def launch(cmd, **kwargs):
                output = cmd[cmd.index("-o") + 1]
                script = (
                    "import pathlib, sys, time; "
                    "pathlib.Path(sys.argv[1]).write_bytes(b'partial image'); "
                    "sys.stderr.write('x' * 200000); sys.stderr.flush(); "
                    "pathlib.Path(sys.argv[2]).touch(); time.sleep(30)"
                )
                kwargs["cwd"] = str(folder)
                proc = real_popen([sys.executable, "-c", script, output, str(ready)], **kwargs)
                processes.append(proc)
                return proc

            def worker():
                try:
                    with logic.progress_reporting(None, cancel):
                        logic.upscale_bg_image(str(folder), "bg.png", None, "2x", "jpg", 0)
                except Exception as error:
                    errors.append(error)

            with patch.object(logic, "resolve_waifu2x_exe", return_value=sys.executable), \
                    patch.object(logic.subprocess, "Popen", side_effect=launch):
                thread = threading.Thread(target=worker)
                thread.start()
                try:
                    deadline = time.monotonic() + 5
                    while not ready.exists() and thread.is_alive() and time.monotonic() < deadline:
                        time.sleep(0.01)
                    self.assertTrue(ready.exists(), errors)
                    self.assertIsNone(processes[0].poll())
                    cancel.set()
                    thread.join(3)
                    self.assertFalse(thread.is_alive(), "Cancel did not stop the upscaler promptly")
                    self.assertIsNotNone(processes[0].poll())
                    self.assertEqual(len(errors), 1)
                    self.assertIsInstance(errors[0], logic.JobCancelled)
                    self.assertEqual(source.read_bytes(), original)
                    self.assertEqual(list(folder.iterdir()), [source])
                finally:
                    cancel.set()
                    for proc in processes:
                        if proc.poll() is None:
                            proc.kill()
                    thread.join(5)

    def test_cancel_before_start_does_not_launch_process(self):
        cancel = threading.Event()
        cancel.set()
        with logic.progress_reporting(None, cancel), patch.object(logic.subprocess, "Popen") as launch:
            with self.assertRaises(logic.JobCancelled):
                logic.upscale_bg_image("unused", "bg.png", None, "2x", "png", 0)
            launch.assert_not_called()

    def test_cancel_before_publish_preserves_original(self):
        for stage in ("process exit", "resize"):
            with self.subTest(stage=stage), tempfile.TemporaryDirectory() as folder:
                source = Path(folder) / "bg.png"
                Image.new("RGB", (8, 8), "red").save(source)
                original = source.read_bytes()
                cancel = threading.Event()
                real_resize = Image.Image.resize

                def upscale(cmd, cwd):
                    Image.new("RGB", (32, 32), "blue").save(cmd[cmd.index("-o") + 1])
                    if stage == "process exit":
                        cancel.set()

                def resize(image, *args, **kwargs):
                    result = real_resize(image, *args, **kwargs)
                    cancel.set()
                    return result

                with logic.progress_reporting(None, cancel), \
                        patch.object(logic, "resolve_waifu2x_exe", return_value=sys.executable), \
                        patch.object(logic, "_run_waifu2x", side_effect=upscale), \
                        patch.object(Image.Image, "resize", resize):
                    with self.assertRaises(logic.JobCancelled):
                        logic.upscale_bg_image(folder, "bg.png", None, "3x", "jpg", 0)
                self.assertEqual(source.read_bytes(), original)
                self.assertEqual(list(Path(folder).iterdir()), [source])

    def test_success_and_error_diagnostics(self):
        logic._run_waifu2x([sys.executable, "-c", "print('done')"], cwd=None)
        with self.assertRaises(subprocess.CalledProcessError) as error:
            logic._run_waifu2x(
                [sys.executable, "-c", "import sys; sys.stderr.write('GPU error'); sys.exit(2)"],
                cwd=None)
        self.assertEqual(error.exception.stderr, b"GPU error")

    def test_timeout_stops_process(self):
        real_popen = subprocess.Popen
        processes = []

        def launch(*args, **kwargs):
            proc = real_popen(*args, **kwargs)
            processes.append(proc)
            return proc

        with patch.object(logic.subprocess, "Popen", side_effect=launch):
            with self.assertRaises(subprocess.TimeoutExpired):
                logic._run_waifu2x([sys.executable, "-c", "import time; time.sleep(30)"],
                                   cwd=None, timeout=0.15)
        self.assertIsNotNone(processes[0].poll())


if __name__ == "__main__":
    unittest.main()
