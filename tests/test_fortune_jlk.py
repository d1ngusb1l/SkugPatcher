"""Offline checks of Ms. Fortune's j.LK change, read back from staged data."""
import os
from pathlib import Path
import struct
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "patcher"))
import compile_preset as cp
import sprite_boxes
import stage_stun
import state_append as sa

GAME = Path(os.environ.get("SKUG_GAME", ROOT.parent / "runtime/fresh-install"))
LATE = [[-125, -89, 160, 209], [-95, -42, 193, 233], [-93, -37, 133, 207], [-62, -16, 216, 272], [-41, -2, 253, 295], [-50, -11, 196, 251]]


class FortuneJlk(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not (GAME / "data01").is_dir():
            raise unittest.SkipTest("requires stock game data")
        cls.reader = cp.load_reader(cp.default_reader())
        cls.asset = cp.Asset(cls.reader, GAME, "msfortune")
        cls.stock, cls.size = cls.asset.foit, cls.asset.art_size
        cls.presets = {n: cp.compile_preset(cls.reader, GAME, cp.load_preset(ROOT / f"presets/msfortune/{n}.preset.json"))[0]
                       for n in ("jlk-rework", "cat-scratch-meter")}
        cls.data = cls.staged("jlk-rework")

    @classmethod
    def staged(cls, *names):
        patch = {"version": 1, "foitSha256": cls.asset.sha256, "edits": []}
        for name in names:
            for key, value in cls.presets[name].items():
                if isinstance(value, list):
                    patch.setdefault(key, []).extend(value)
        return bytes(stage_stun.stage(cls.reader, cls.stock, cls.size, patch))

    def states(self, blob):
        return sa.table_spans(self.reader, blob, self.size)[()]["states"]

    def frames(self, blob):
        state = next(s for s in self.states(blob) if s["name"] == "j.WK")
        return [sa.parse_frame(self.reader, blob, span) for span in state["frames"]]

    def boxes(self, blob, sprite, group):
        entry = sprite_boxes.sprite_entries(self.reader, blob, self.size)[1][sprite - 1]
        return [list(struct.unpack_from("<4i", blob, o)) for o in entry[2][group]]

    def timeline(self, blob):
        """Ticks before the hit, the sprite of each active tick, and ticks after it."""
        before, active, after, seen = 0, [], 0, None
        for frame in self.frames(blob):
            part = frame["parts"][0]
            if part["dur"] is None:
                if part["payload"][0] & 1:
                    seen = "active"
                elif seen == "active" and part["hdr"][0] & 8:
                    seen = "after"
            elif seen is None:
                before += part["dur"]
            elif seen == "active":
                active += [frame["sprites"][1]] * part["dur"]
            else:
                after += part["dur"]
        return before, active, after

    def test_one_tick_slower_with_the_old_recovery(self):
        self.assertEqual(self.timeline(self.stock), (8, [338, 338], 15))
        before, active, after = self.timeline(self.data)
        self.assertEqual((before, len(active), after), (9, 2, 11))

    def test_shin_and_foot_hitboxes_come_out_on_the_second_active_tick(self):
        first, second = self.timeline(self.data)[1]
        old = self.presets["jlk-rework"]["stateAppends"][0]["config"]["boxes"]
        self.assertEqual(self.boxes(self.data, second, 0), old)
        self.assertEqual(len(old), 10)
        self.assertNotIn([-93, -9, 78, 201], old)
        self.assertEqual(self.boxes(self.data, first, 0), [b for b in old if b not in LATE])
        self.assertEqual([max(b[3] for b in self.boxes(self.data, s, 0)) for s in (first, second)], [178, 295])
        for sprite in (first, second):
            for group in (1, 2):
                self.assertEqual(self.boxes(self.data, sprite, group), self.boxes(self.stock, 338, group))
        self.assertEqual(self.boxes(self.data, 338, 0), self.boxes(self.stock, 338, 0))

    def test_overhead_while_rising_and_nothing_else_about_the_hit(self):
        old, new = (next(f for f in self.frames(b) if f["parts"][0]["payload"][0] & 1)["parts"] for b in (self.stock, self.data))
        self.assertEqual((len(old), len(new)), (3, 2))
        for a, b in zip(old, new):
            self.assertEqual({k: v for k, v in a.items() if k != "payload"}, {k: v for k, v in b.items() if k != "payload"})
            self.assertEqual([(i, x, y) for i, (x, y) in enumerate(zip(a["payload"], b["payload"], strict=True)) if x != y],
                             [(29, 4, 0)])
        self.assertEqual([p["payload"][7] for p in new], [1, 3])

    def test_other_states_are_untouched(self):
        for a, b in zip(self.states(self.stock), self.states(self.data), strict=True):
            old, new = self.stock[a["start"]:a["end"]], self.data[b["start"]:b["end"]]
            (self.assertNotEqual if a["name"] == "j.WK" else self.assertEqual)(old, new, a["name"])

    def test_combines_with_the_meter_change(self):
        both = self.staged("cat-scratch-meter", "jlk-rework")
        self.assertEqual(self.timeline(both), self.timeline(self.data))
        meter = self.staged("cat-scratch-meter")
        for a, b in zip(self.states(meter), self.states(both), strict=True):
            if a["name"] != "j.WK":
                self.assertEqual(meter[a["start"]:a["end"]], both[b["start"]:b["end"]], a["name"])


if __name__ == "__main__":
    unittest.main()
