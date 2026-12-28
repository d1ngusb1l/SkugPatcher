"""Offline regression for Marie's double-jump momentum and flash."""
import os
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "patcher"))
import compile_preset as cp
import state_append as sa

GAME = Path(os.environ.get("SKUG_GAME", ROOT.parent / "runtime/runner"))
TESTS = {16: lambda a, b: a < b, 17: lambda a, b: a > b, 18: lambda a, b: a == b, 21: lambda a, b: a != b}
MATH = {1: lambda a, b: a, 2: lambda a, b: a + b, 3: lambda a, b: a - b}
BACK, NEUTRAL, FORWARD = [4, 3, 5], None, [0, 7, 1]


@unittest.skipUnless((GAME / "data01").is_dir(), "Needs stock game data")
class DoubleJump(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        reader = cp.load_reader(cp.default_reader())
        asset = cls.stock = cp.Asset(reader, GAME, "marie")
        cls.preset = cp.load_preset(ROOT / "presets/marie/double-jump-dip.preset.json")
        patch = cp.compile_double_jump_dip(asset, cls.preset)
        patch.update(version=1, foitSha256=asset.sha256)
        cls.foit = cp.stage_stun.stage(reader, asset.foit, asset.art_size, patch)
        cls.frames = {}
        for p in cp.frame_scripts.catalog(reader, cls.foit, asset.art_size):
            if not p["entityPath"] and p["state"] == "DoubleJump_ForReal" and p["frame"] is not None:
                cls.frames.setdefault(p["frame"], []).append(p)

    def play(self, speed, held, v37, latch=1):
        """Run frames 1-6 like the authored script; return each frame's (v158, v176) and length."""
        v = {158: speed, 159: 0, 168: 0, 176: speed, 37: v37}
        read = lambda o: cp.number(o[1]) if o[0] == 0 else v.get(o[1], 0)
        out = {}
        for frame in range(1, 7):
            ticks = 0
            for part in self.frames[frame]:
                step = part["condition"]["steps"][0] if part["condition"] else None
                if step and step["directions"] != [9, 10, 10] and (frame < latch or step["directions"] != held):
                    continue
                if step and not all(TESTS[t["opcode"]](read(t["left"]), read(t["destination"])) for t in step["tests"]):
                    continue
                ticks = part["duration"]
                for e in part["expressions"]:
                    if e["destination"][0] == 1:
                        v[e["destination"][1]] = MATH[e["opcode"]](read(e["left"]), read(e["right"]))
            out[frame] = (v[158], v[176], ticks)
        return out

    def test_opposite_direction_replaces_old_momentum(self):
        for v37 in (0, 1):
            for speed, held, expected in ((10, BACK, -7), (0.5, BACK, -7), (-10, FORWARD, 7), (-7, FORWARD, 7)):
                with self.subTest(v37=v37, speed=speed, held=held):
                    result = self.play(speed, held, v37)
                    self.assertEqual({result[f][0] for f in range(2, 7)}, {expected})

    def test_late_direction_replaces_old_momentum(self):
        result = self.play(10, BACK, 0, latch=4)
        self.assertEqual([result[f][0] for f in range(2, 7)], [10, 10, -7, -7, -7])
        self.assertEqual([result[f][2] for f in range(2, 6)], [3, 3, 3, 3])

    def test_other_directions_keep_momentum(self):
        for v37 in (0, 1):
            for speed, held in ((10, FORWARD), (-10, BACK), (10, NEUTRAL), (-10, NEUTRAL), (0, BACK), (0, FORWARD)):
                with self.subTest(v37=v37, speed=speed, held=held):
                    result = self.play(speed, held, v37)
                    self.assertEqual({result[f][0] for f in range(2, 6)}, {speed})

    def test_flash_plays_only_the_high_cue(self):
        a = self.stock
        span = sa.root_spans(a.reader, self.foit, a.art_size)["states"][a.state("DoubleJump_ForReal")["stateId"]]
        payload = sa.parse_frame(a.reader, self.foit, span["frames"][0])["parts"][0]["payload"]
        self.assertEqual(payload[-5:], bytes.fromhex("016d547324"))
        self.assertEqual(payload[0], 6)
        twirl = a.state("s.Twirl_H")["stateId"]
        span = sa.root_spans(a.reader, self.foit, a.art_size)["states"][twirl]["frames"][0]
        self.assertEqual(sa.parse_frame(a.reader, self.foit, span)["parts"][0]["payload"][-13:],
                         bytes.fromhex("03aae933cd6d54732412a2f1ce"))

    def test_flash_attaches_to_a_point_the_jump_poses_have(self):
        a = self.stock
        key = ((32, "TWIRL_FX"),)
        entry, = [p for p in cp.frame_scripts.catalog_with_entries(a.reader, self.foit, a.art_size)
                  if p["entityPath"] == key and p["state"] == "FX_Cross" and p["frame"] == "entry"]
        for marker, point in ((0, 0xC730879C), (1, 0x202F290D)):   # 214HP keeps the stock point
            v45 = None
            for e in entry["expressions"]:
                if e["destination"] == (1, 45):
                    self.assertIn(e["opcode"], (1, 14))
                    if e["opcode"] == 14:
                        self.assertEqual(e["right"], (32, cp.bits(40)))
                    if e["opcode"] == 1 or marker:
                        self.assertEqual(e["left"][0], 36)
                        v45 = e["left"][1]
            self.assertEqual(v45, point)
        self.assertEqual([e["left"] for e in entry["expressions"] if e["destination"] == (1, 57)],
                         [(0, cp.bits(7))])


if __name__ == "__main__":
    unittest.main()
