"""Table scrolling stays bounded and yields to direct scrollbar input."""
from pathlib import Path
import sys
import time
import tkinter as tk
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from screens import TimingEditorFrame


class TimingScrollTests(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()
        self.root.attributes("-alpha", 0.0)
        self.root.geometry("600x180")
        self.frame = TimingEditorFrame.__new__(TimingEditorFrame)
        tk.Frame.__init__(self.frame, self.root)
        self.frame.pack(fill="both", expand=True)
        self.frame.rows = []
        self.frame.table_canvas = tk.Canvas(self.frame, height=180, yscrollincrement=1,
                                            highlightthickness=0, borderwidth=0)
        self.frame.table_canvas.pack(fill="both", expand=True)
        self.frame.table_inner = tk.Frame(self.frame.table_canvas, height=2000, width=600)
        self.frame.table_canvas.create_window(0, 0, window=self.frame.table_inner, anchor="nw")
        self.frame.table_canvas.configure(scrollregion=(0, 0, 600, 2000))
        self.root.update_idletasks()
        self.frame.table_canvas.yview_moveto(0)

    def tearDown(self):
        self.frame._cancel_table_animation()
        self.frame._cancel_table_redraw()
        self.root.destroy()

    def run_animation(self):
        deadline = time.monotonic() + 2
        while self.frame._table_anim_job is not None and time.monotonic() < deadline:
            self.root.update()
            time.sleep(0.005)
        self.assertIsNone(self.frame._table_anim_job)

    def test_rapid_and_fractional_wheel_events_accumulate(self):
        for delta in (-120, -120, -60):
            self.assertEqual(self.frame._table_wheel(SimpleNamespace(delta=delta)), "break")
        self.assertEqual(self.frame._table_scroll_target, 120)
        self.run_animation()
        self.assertAlmostEqual(self.frame.table_canvas.yview()[0] * 2000, 120, delta=1)

    def test_edges_and_scrollbar_takeover(self):
        self.frame._table_wheel(SimpleNamespace(delta=12000))
        self.assertEqual(self.frame._table_scroll_target, 0)
        self.frame._table_wheel(SimpleNamespace(delta=-12000))
        self.assertLessEqual(self.frame._table_scroll_target, 2000)
        self.frame._table_yview("moveto", "0.25")
        self.assertIsNone(self.frame._table_anim_job)
        self.assertIsNone(self.frame._table_scroll_target)
        self.assertAlmostEqual(self.frame.table_canvas.yview()[0], 0.25, places=3)

    def test_scroll_repaints_coalesce_without_dispatching_input_or_timers(self):
        callback = Mock()
        self.root.after(0, callback)
        self.frame._flush_table_redraw()
        job = self.frame._table_redraw_job
        for _ in range(5):
            self.frame._flush_table_redraw()
        self.assertEqual(self.frame._table_redraw_job, job)
        callback.assert_not_called()
        self.root.update()
        callback.assert_called_once()
        self.assertIsNone(self.frame._table_redraw_job)

    @unittest.skipUnless(sys.platform == "win32", "Windows native repaint")
    def test_native_repaint_covers_body_and_frozen_header(self):
        header = self.frame.hdr_canvas = tk.Canvas(self.frame, height=26)
        header.pack(side="top", before=self.frame.table_canvas)
        self.root.update_idletasks()
        repaint = self.frame._table_native_redraw = Mock()
        self.frame._flush_table_redraw()
        self.root.update_idletasks()
        self.assertEqual(repaint.call_count, 2)
        repaint.assert_any_call(self.frame.table_canvas.winfo_id(), None, None, 0x0185)
        repaint.assert_any_call(header.winfo_id(), None, None, 0x0185)

    def test_cancel_clears_pending_repaint_and_hover_settle(self):
        self.frame._flush_table_redraw()
        jobs = (self.frame._table_redraw_job, self.frame._table_scroll_settle_job)
        self.frame._cancel_table_redraw()
        self.assertIsNone(self.frame._table_redraw_job)
        self.assertIsNone(self.frame._table_scroll_settle_job)
        self.assertFalse(self.frame._table_scrolling)
        pending = self.root.tk.call("after", "info")
        for job in jobs:
            self.assertNotIn(job, pending)



if __name__ == "__main__":
    unittest.main()
