"""Offline checks of Fukua's optional buffs: each preset changes only its own values, read back from staged data."""
import os
from pathlib import Path
import struct
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "patcher"))
import compile_preset as cp
import patch_edits
import stage_stun

GAME = Path(os.environ.get("SKUG_GAME", ROOT.parent / "runtime/fresh-install"))
# Changed bytes (stock, buffed) of the presets that keep the file's size. Values are little-endian floats.
F8 = ("333333", "cdcc4c")            # 0.7 to 0.8
CHANGED = {
    # 12, 10, 11, 12 and, running, 15 and 17: all times 1.12
    "dash-speed": [("000040", "3d0a57"), ("000020", "333333"), ("000030", "b81e45"), ("000040", "3d0a57"),
                   ("000070", "666686"), ("000088", "ec5198")],
    "l-shadow-knockdown": [("6041", "0040")] * 6,                 # 14 to 2
    # timer 15 to 18, speed 36 to 36.5 and 65 to 67, distance 557 to 650 and 700 to 860
    "m-shadow-range": [("10", "12"), ("82", "86"), ("70", "90"), ("400b", "8022"), ("2f", "57")],
    "h-shadow-startup": [("05", "04"), ("04", "03"), ("03", "02"), ("0a", "07")],  # ticks, 6 fewer in total
    "shadow-first-hit-scaling": [("000040", "cdcc4c")] + [F8] * 8,
    # reaction 9 to 20, across -15 to -1, recovery ticks 5, 5, 4, 3, 3 to 2, 2, 1, 1, 1
    "air-throw-bounce": [("10", "a0"), ("70c1", "80bf"), ("05", "02"), ("05", "02"), ("04", "01"), ("03", "01"), ("03", "01")],
    "l-drill-blockstun": [("98", "c8")] * 4,                      # 19 to 25
    "5hp-blockstun": [("80", "a0")] * 2,                          # 16 to 20
}


@unittest.skipUnless((GAME / "data01/characters-foits.gfs").exists(), "stock game required")
class FukuaBuffs(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.reader = cp.load_reader(cp.default_reader())
        cls.asset = cp.Asset(cls.reader, GAME, "fukua")
        cls.stock = bytes(cls.asset.foit)

    def staged(self, name):
        preset = cp.load_preset(ROOT / f"presets/fukua/{name}.preset.json")
        patch, _ = cp.compile_preset(self.reader, GAME, preset)
        return bytes(stage_stun.stage(self.reader, self.asset.foit, self.asset.art_size, patch))

    def changed(self, name):
        new = self.staged(name)
        self.assertEqual(len(new), len(self.stock))
        return [(self.stock[start:end].hex(), data.hex()) for start, end, data in patch_edits.edits(self.stock, new)]

    def test_only_the_named_values_change(self):
        for name, wanted in CHANGED.items():
            with self.subTest(name):
                self.assertEqual(self.changed(name), wanted)

    def test_drill_super_only_gains_one_assignment(self):
        self.assertEqual(len(self.staged("drill-super-invincible")) - len(self.stock), 14)


if __name__ == "__main__":
    unittest.main()
