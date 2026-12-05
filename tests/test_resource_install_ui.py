"""Installer progress remains visible to modal-window callers."""
from pathlib import Path
import sys
import threading
import tkinter as tk
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from main import App
import tools_logic as logic


class JobHarness(App):
    def __init__(self):
        tk.Tk.__init__(self)
        self.attributes("-alpha", 0)
        self.geometry("800x500")
        self._busy_depth = 0
        self._busy_win = None
        self._busy_configure_binding = None
        self._busy_click_binding = None
        self._busy_focusin_binding = None


class InstallerProgressUITests(unittest.TestCase):
    def test_modal_install_receives_live_progress_and_finishes(self):
        root = JobHarness()
        popup = tk.Toplevel(root)
        popup.transient(root)
        popup.grab_set()
        messages, results, errors, threads = [], [], [], []
        root.report_callback_exception = lambda *args: errors.append(args)
        observed = threading.Event()
        main_thread = threading.get_ident()
        def work(event):
            logic.report_job_status("Downloading FFmpeg: 2.0 / 195.9 MB (2048 KB/s)")
            logic.report_job_progress(0.2)
            if not observed.wait(3):
                raise RuntimeError("Modal window never received download status")
            return "installed"
        def progress(message, fraction):
            threads.append(threading.get_ident())
            messages.append((message, fraction))
            if "Downloading FFmpeg:" in message and fraction == 0.2:
                observed.set()
        def success(result):
            results.append(result)
            root.quit()
        def failure(error):
            errors.append(error)
            root.quit()
        def begin():
            root.run_cancellable_job("Installing resources...", work,
                                     on_success=success, on_error=failure,
                                     on_progress=progress)
        root.after(0, begin)
        root.after(5000, root.quit)
        try:
            root.mainloop()
            self.assertEqual(errors, [])
            self.assertTrue(observed.is_set())
            self.assertEqual(results, ["installed"])
            self.assertTrue(all(thread == main_thread for thread in threads))
        finally:
            observed.set()
            root.destroy()


if __name__ == "__main__":
    unittest.main()
