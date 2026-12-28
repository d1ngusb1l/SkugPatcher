"""Offline checks of Ms. Fortune's Cat Scratch meter revert, read back from staged data."""
import os
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "patcher"))
import compile_preset as cp
import frame_scripts
import hit_fields
import hit_prepends
import stage_stun

GAME = Path(os.environ.get("SKUG_GAME", ROOT.parent / "runtime/fresh-install"))
BAR, ADD = (25, 66), 2       # team meter
SWIPES = [f"{prefix}{n}{speed}" for prefix, n in (("s.Rekka", 1), ("Rekka", 2), ("Rekka", 3)) for speed in ("Fast", "Slow", "VerySlow")]
KICKS = ["RekkaSlide", "RekkaAxeKick"]


@unittest.skipUnless((GAME / "data01/characters-foits.gfs").exists(), "stock game required")
class CatScratchMeter(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.reader = cp.load_reader(cp.default_reader())
        cls.asset = cp.Asset(cls.reader, GAME, "msfortune")
        preset = cp.load_preset(ROOT / "presets/msfortune/cat-scratch-meter.preset.json")
        patch, moved = cp.compile_preset(cls.reader, GAME, preset)
        assert not moved
        cls.stock = cls.asset.foit
        cls.data = bytes(stage_stun.stage(cls.reader, cls.stock, cls.asset.art_size, patch))

    def gains(self, blob):
        """Every constant meter gain, as {place: amount}, for use and for contact."""
        size, out = self.asset.art_size, {}
        for p in frame_scripts.catalog(self.reader, blob, size):
            for e in p["expressions"]:
                if e["opcode"] == ADD and e["destination"] == BAR == e["left"] and e["right"][0] == 0:
                    out["use", str(p["entityPath"]), p["state"], p["frame"], p["part"]] = cp.number(e["right"][1])
        for h in hit_prepends.hit_catalog(self.reader, blob, size):
            out["contact", str(h["entityPath"]), h["state"], h["frame"], h["part"]] = hit_fields.read(
                blob[h["offset"]:h["offset"] + h["size"]], "float12")
        return out

    def test_only_cat_scratch_changes(self):
        old, new = self.gains(self.stock), self.gains(self.data)
        self.assertEqual(old.keys(), new.keys())
        changed = {k: (old[k], new[k]) for k in old if old[k] != new[k]}
        self.assertEqual(len(changed), 22)
        for (what, _, state, _, _), (before, after) in changed.items():
            self.assertIn(state, SWIPES + KICKS)
            self.assertEqual(after, 2.5 if what == "use" else 5)
            if what == "use":
                self.assertEqual(before, 1)
            else:
                self.assertEqual(before, 2.5 if state in KICKS else {"1": 3.5, "2": 2.5, "3": 1.5}[state.split("Rekka")[1][0]])
        self.assertEqual({(k[0], k[2]) for k in changed}, {(w, s) for w in ("use", "contact") for s in SWIPES + KICKS})

    def test_every_version_now_matches_the_standalone_kicks(self):
        for (what, _, state, _, _), amount in self.gains(self.data).items():
            if state in SWIPES + KICKS:
                self.assertEqual(amount, 2.5 if what == "use" else 5, (what, state))

    def test_no_other_byte_changes(self):
        self.assertEqual(len(self.stock), len(self.data))
        places = set()
        for p in frame_scripts.catalog(self.reader, self.stock, self.asset.art_size):
            if p["entityPath"] == () and p["state"] in SWIPES + KICKS:
                places.update(e["leftOffset"] + 1 for e in p["expressions"] if e["destination"] == BAR)
        for h in hit_prepends.hit_catalog(self.reader, self.stock, self.asset.art_size):
            if h["state"] in SWIPES + KICKS:
                places.add(h["offset"] + 12)
        allowed = {i + n for i in places for n in range(4)}
        self.assertLessEqual({i for i, (a, b) in enumerate(zip(self.stock, self.data)) if a != b}, allowed)


if __name__ == "__main__":
    unittest.main()
