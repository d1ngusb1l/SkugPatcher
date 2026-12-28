"""Regression check for both custom C4 contact filters."""
import os
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "patcher"))

import compile_preset as cp
import hit_prepends
import stage_stun

GAME = Path(os.environ.get("SKUG_GAME", ROOT.parent / "runtime/runner"))


@unittest.skipUnless((GAME / "data01").is_dir(), "requires stock game data")
class PartingGift(unittest.TestCase):
    def test_airborne_filters(self):
        reader = cp.load_reader(cp.default_reader())
        preset = cp.load_preset(ROOT / "presets/blackdahlia/parting-gift-623p.preset.json")
        asset = cp.Asset(reader, GAME, preset["character"])
        patch = cp.compile_parting_gift_623p(asset, preset)
        staged = bytes(stage_stun.stage(reader, asset.foit, asset.art_size,
                                       {"version": 1, "foitSha256": asset.sha256, **patch}))
        filters = {}
        for hit in hit_prepends.hit_catalog(reader, staged, asset.art_size):
            if hit["state"] != "Bomb_Airborne" or hit["entityPath"][-1][1] != preset["bomb"]["entity"]:
                continue
            self.assertEqual(staged[hit["offset"]+23:hit["offset"]+27], bytes([4]*4))
            gate = next(s for s in hit["hitScriptData"]["scripts"] if s["slot"] == 2)
            filters[hit["part"]] = [(e["left"], e["opcode"]) for e in gate["expressions"]
                                    if e["comparison"] and e["right"] == (0, 0)]
        self.assertEqual(filters, {
            0: [((1, 144), 18), ((1, 26), 21), ((1, 27), 18)],
            1: [((1, 144), 18), ((1, 27), 21)],
        })


if __name__ == "__main__":
    unittest.main()
