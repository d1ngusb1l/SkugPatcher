"""Offline checks for the pinned Valentine release and chase."""
import os
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "patcher"))
import compile_preset as cp

GAME = Path(os.environ.get("SKUG_GAME", ROOT.parent / "runtime/fresh-install"))


@unittest.skipUnless((GAME / "data01/characters-foits.gfs").exists(), "stock game required")
class MortuaryDrop(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        reader = cp.load_reader(cp.default_reader())
        asset = cp.Asset(reader, GAME, "valentine")
        preset = cp.load_preset(ROOT / "presets/valentine/mortuary-drop.preset.json")
        cls.patch = cp.KINDS[preset["kind"]](asset, preset)

    def test_mirrored_release(self):
        travel = [e["raw"] for e in self.patch["frameExpressionInserts"]
                  if e["state"] == "IzunaDrop_Slam" and e["frame"] == 5]
        for facing in (-1, 1):
            for separation in (-150, 0, 150):
                pos = 310
                victim = pos + separation
                values = {(1, 160): pos, (65, 160): victim, (1, 56): facing}
                def read(ref):
                    return values[tuple(ref)] if ref[0] else cp.number(ref[1])
                for e in travel:
                    x, y = read(e["left"]), read(e["right"])
                    values[tuple(e["destination"])] = {1: x, 2: x+y, 3: x-y, 4: x*y}[e["opcode"]]
                victim_after = victim + facing * 12
                victim_facing = -facing
                gap = pos + facing * values[1, 158] - victim_after
                self.assertEqual(gap * victim_facing, -80)
                self.assertEqual(values[1, 126], 0)
                self.assertEqual(values[32, cp.bits(35)], 1)

    def test_flight_stays_behind_after_turn(self):
        # The engine negates v158 when a script list changes v56, then
        # integrates it relative to facing. Her world direction must hold.
        writes = {f: {tuple(e["raw"]["destination"]): e["raw"]["left"]
                      for e in self.patch["frameExpressionInserts"]
                      if e["state"] == "IzunaDrop_Slam" and e["frame"] == f}
                  for f in (6, 7)}
        speed = cp.number(writes[6][1, 158][1])
        self.assertEqual(writes[7], {(1, 56): [1, 23]})
        for facing in (-1, 1):
            victim, valentine = 0, facing * 80
            turned = -facing  # v23 points at the victim she passed
            relative = -speed if turned != facing else speed
            for _ in range(20):
                victim += facing * 12
                valentine += turned * relative
                self.assertEqual((valentine - victim) * facing, 80)

    def test_entry_and_cancels(self):
        self.assertEqual(self.patch["edits"][0]["value"], 20)
        self.assertEqual(self.patch["contactEdits"][0]["value"], 2)
        for state in ("IzunaDrop_Slam", "IzunaDrop_BounceLoop"):
            targets = [e["target"] for e in self.patch["transitionComposeInserts"] if e["state"] == state]
            self.assertCountEqual(targets, "j.WP j.WK j.MP j.MK j.HP j.HK".split())
