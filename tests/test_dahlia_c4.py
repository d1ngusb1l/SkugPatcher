"""Offline checks of unscaled C4 on a teammate, read back from staged data."""
import os
from pathlib import Path
import struct
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "patcher"))
import compile_preset as cp
import dahlia_c4 as c4
import stage_stun
import state_append as sa

GAME = Path(os.environ.get("SKUG_GAME", ROOT.parent / "runtime/fresh-install"))


class DahliaC4(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not (GAME / "data01").is_dir():
            raise unittest.SkipTest("requires stock game data")
        cls.reader = cp.load_reader(cp.default_reader())
        asset = cp.Asset(cls.reader, GAME, "blackdahlia")
        cls.size, cls.stock = asset.art_size, bytes(asset.foit)
        cls.preset = cp.load_preset(ROOT / "presets/blackdahlia/assist-c4-damage.preset.json")
        patch = cp.compile_preset(cls.reader, GAME, cls.preset)[0]
        cls.new = bytes(stage_stun.stage(cls.reader, asset.foit, cls.size, patch))

    def frame(self, data):
        span = c4.bomb_states(self.reader, data, self.size)[c4.STATE]["frames"][c4.FRAME]
        return span, sa.parse_frame(self.reader, data, span)

    def test_only_the_teammate_part_gets_the_hit(self):
        (_, old), (_, new) = self.frame(self.stock), self.frame(self.new)
        hit = old["parts"][0]["payload"]
        self.assertEqual(new["parts"][1]["payload"], hit[:3] + struct.pack("<f", 1) + hit[7:])
        new["parts"][1]["payload"] = b"\0"
        self.assertEqual(new, old)

    def test_nothing_else_changes(self):
        """Taking the added hit out again and moving the child offsets back gives the stock file."""
        (start, end), _ = self.frame(self.new)
        (old_start, old_end), _ = self.frame(self.stock)
        back = sa.replace_spans(self.reader, self.new, self.size, [(start, end, self.stock[old_start:old_end])])
        self.assertEqual(back, self.stock)

    def test_other_c4_hits_keep_the_usual_floor(self):
        states = c4.bomb_states(self.reader, self.new, self.size)
        floors = []
        for name, state in states.items():
            for number, span in enumerate(state["frames"]):
                for index, part in enumerate(sa.parse_frame(self.reader, self.new, span)["parts"]):
                    if part["payload"][0] & 1 and struct.unpack_from("<f", part["payload"], c4.LOWEST_SCALE)[0]:
                        floors.append((name, number, index))
        self.assertEqual(floors, [(c4.STATE, c4.FRAME, 1)])


if __name__ == "__main__":
    unittest.main()
