"""New red lines preserve the volume/kiai state immediately before them."""
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from osu_parser import Beatmap
from tools_logic import apply_advanced_timing


def segment(old, new, *, volume=90, effects=0, omit=False):
    return dict(old_time=old, old_beat_length=500 if old is not None else None,
                new_time=new, new_beat_length=500, is_new=old is None,
                volume=volume, effects=effects, omit_barline=omit)


class TimingInheritanceTests(unittest.TestCase):
    def apply(self, points, segments, *, resnap=False):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "test.osu"
            path.write_text("osu file format v14\n[TimingPoints]\n" + points,
                            encoding="utf-8")
            apply_advanced_timing(folder, [path.name], segments,
                                  resnap_equalise=resnap)
            return Beatmap(str(path)).timing_points

    def test_inherits_latest_green_and_propagates_to_multiple_additions(self):
        points = self.apply(
            "0,500,4,1,0,90,1,0\n"
            "500,-100,4,1,0,35,0,1\n"
            "1500,-100,4,1,0,60,0,0\n",
            [segment(0, 0), segment(None, 1000, omit=True),
             segment(None, 1250), segment(None, 2000)])
        reds = [tp for tp in points if tp.uninherited]
        self.assertEqual([(tp.time, tp.volume, tp.effects) for tp in reds],
                         [(0, 90, 0), (1000, 35, 9), (1250, 35, 1), (2000, 60, 0)])

    def test_latest_red_wins_over_earlier_green(self):
        points = self.apply(
            "0,500,4,1,0,90,1,1\n"
            "500,-100,4,1,0,35,0,1\n"
            "1000,500,4,1,0,75,1,0\n",
            [segment(0, 0), segment(1000, 1000), segment(None, 1250)])
        self.assertEqual((points[-1].volume, points[-1].effects & 1), (75, 0))

    def test_deleted_and_moved_reds_use_final_order(self):
        points = self.apply(
            "0,500,4,1,0,90,1,0\n"
            "500,-100,4,1,0,35,0,1\n"
            "750,500,4,1,0,75,1,0\n"
            "1000,500,4,1,0,80,1,0\n",
            [segment(0, 0), segment(1000, 2000), segment(None, 1500)])
        added = next(tp for tp in points if tp.time == 1500)
        self.assertEqual((added.volume, added.effects & 1), (35, 1))

    def test_inheritance_uses_retimed_green_position(self):
        points = self.apply(
            "0,500,4,1,0,90,1,0\n500,-100,4,1,0,35,0,1\n",
            [segment(0, 1000), segment(None, 1250), segment(None, 1750)],
            resnap=True)
        reds = [tp for tp in points if tp.uninherited]
        self.assertEqual([(tp.time, tp.volume, tp.effects & 1) for tp in reds],
                         [(1000, 90, 0), (1250, 90, 0), (1750, 35, 1)])

    def test_each_diff_inherits_its_own_green_state(self):
        with tempfile.TemporaryDirectory() as folder:
            for name, volume, kiai in (("a.osu", 35, 1), ("b.osu", 60, 0)):
                (Path(folder) / name).write_text(
                    "osu file format v14\n[TimingPoints]\n"
                    f"0,500,4,1,0,90,1,0\n500,-100,4,1,0,{volume},0,{kiai}\n",
                    encoding="utf-8")
            apply_advanced_timing(folder, ["a.osu", "b.osu"],
                                  [segment(0, 0), segment(None, 1000)])
            for name, expected in (("a.osu", (35, 1)), ("b.osu", (60, 0))):
                added = Beatmap(str(Path(folder) / name)).timing_points[-1]
                self.assertEqual((added.volume, added.effects & 1), expected)


if __name__ == "__main__":
    unittest.main()
