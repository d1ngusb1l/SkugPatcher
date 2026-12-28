"""Offline regression for held j.MK steering."""
import os
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "patcher"))
import compile_preset as cp
import frame_parts

GAME = Path(os.environ.get("SKUG_GAME", ROOT.parent / "runtime/runner"))


@unittest.skipUnless((GAME / "data01").is_dir(), "Needs stock game data")
class FloatDown(unittest.TestCase):
    def test_velocity_steering(self):
        reader = cp.load_reader(cp.default_reader())
        asset = cp.Asset(reader, GAME, "parasoul")
        preset = cp.load_preset(ROOT / "presets/parasoul/float-down.preset.json")
        patch = cp.compile_float_down(asset, preset)
        patch.update(version=1, foitSha256=asset.sha256)
        result = cp.stage_stun.stage(reader, asset.foit, asset.art_size, patch)
        parts = cp.frame_scripts.catalog_with_entries(reader, result, asset.art_size)
        for name, limit in (("j.MK_Float", -12), ("j.MK_Float_Loop", -32)):
            selected = [p for p in parts if not p["entityPath"] and p["state"] == name]
            entry, = [p for p in selected if p["frame"] == "entry"]
            self.assertEqual(entry["expressions"][1]["right"], (0, cp.bits(limit)))
            brake, down = [p for p in selected if p["frame"] is None and p["part"] >= 5]
            for part, dirs, ops in ((brake, [9, 10, 10], [(2, 1.5), (12, -12)]),
                                    (down, [2, 1, 3], [(3, 3), (11, -32)])):
                parts.remove(part)
                step, = part["condition"]["steps"]
                self.assertEqual(step["directions"], dirs)
                self.assertEqual(step["buttons"], [10] * 15)
                self.assertEqual([(e["opcode"], e["left"], e["right"], e["destination"])
                                  for e in part["expressions"]],
                                 [(op, (1, 159), (0, cp.bits(k)), (1, 159)) for op, k in ops])
            test, = brake["condition"]["steps"][0]["tests"]
            self.assertEqual((test["opcode"], test["left"], test["destination"]),
                             (19, (0, cp.bits(-12)), (1, 159)))
            self.assertFalse(down["condition"]["steps"][0]["tests"])
        parts = [p for p in parts if p["frame"] != "entry"]
        self.assertEqual(list(map(frame_parts._plain, parts)), list(map(frame_parts._plain, asset.parts)))


if __name__ == "__main__":
    unittest.main()
