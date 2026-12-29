"""Aimed air Sagan Beam: every aim state is there, turned about her centre, and the ground version is untouched.

Needs the stock archives; set SKUG_GAME to their install (default ../runtime/runner)."""

import math
import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "patcher"))

import annie_beam as ab
import compile_preset as cp
import sprite_boxes as sb
import stage_stun
import state_append as sa

GAME = Path(os.environ.get("SKUG_GAME", ROOT.parent / "runtime" / "runner"))
CONFIG = {"angle": 90, "diagonal": 45, "step": 15, "steering": True, "stepTicks": 4}


class Geometry(unittest.TestCase):
    def test_turn_is_counterclockwise_on_screen(self):
        x, y = ab.turn(100, 0, 45)
        self.assertAlmostEqual(x, 100 / math.sqrt(2))
        self.assertAlmostEqual(y, -100 / math.sqrt(2))

    def test_strips_keep_the_area_of_the_box(self):
        box = (-130, 95, 0, 240)
        area = sum((b - t) * (r - l) for t, b, l, r in ab.strips(box, 45))
        self.assertAlmostEqual(area / (225 * 240), 1, delta=.05)


@unittest.skipUnless((GAME / "data01").is_dir(), "stock archives not found")
class AimedBeam(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.reader = cp.load_reader(cp.default_reader())
        cls.asset = cp.Asset(cls.reader, GAME, "annie")
        cls.before = cls.asset.foit
        cls.after = ab.apply(cls.reader, cls.before, cls.asset.art_size, CONFIG)

    def states(self, data, child=None):
        tables = sa.table_spans(self.reader, data, self.asset.art_size)
        path = () if child is None else next(p for p in tables if len(p) == 1 and p[0][0] == child)
        return {s["name"]: s for s in tables[path]["states"]}

    def test_only_the_air_startup_changes_among_stock_states(self):
        old, new = self.states(self.before), self.states(self.after)
        changed = [n for n, s in old.items()
                   if self.before[s["start"]:s["end"]] != self.after[new[n]["start"]:new[n]["end"]]]
        self.assertEqual(changed, [ab.STARTUP])

    def test_every_aim_state_clears_the_rotation_when_left(self):
        old, new = self.states(self.before), self.states(self.after)
        for name in set(new) - set(old):
            header = self.after[new[name]["start"]:new[name]["headerEnd"]]
            self.assertIn(ab.RESET_TAG, header, name)

    def test_each_held_direction_has_its_own_shot(self):
        states = self.states(self.after)
        names, shots = list(states), {}
        for start, end in states[ab.STARTUP]["transitions"]:
            target = names[int.from_bytes(self.after[start:start + 2], "little")]
            if "Beam_Fire" in target:
                shots[target.split("_")[-1]] = {d for d in self.after[start + 9:start + 12] if d != 10}
        self.assertEqual(shots, {"Up45": {7}, "Down45": {1}, "Up90": {5, 6}, "Down90": {2, 3}})

    def test_hit_objects_fly_along_the_beam(self):
        states = self.states(self.after, ab.HIT)
        self.assertEqual(len(states), 2 + 12)
        _, entries, _ = sb.sprite_entries(self.reader, self.after, self.asset.art_size)
        for name in ("Beam_Hit_Up45", "Beam_Hit_Down45", "Beam_Hit_Up90", "Beam_Hit_Down90"):
            sprite = sa.parse_frame(self.reader, self.after, states[name]["frames"][3])["sprites"][1]
            boxes = sb.struct.iter_unpack("<4i", b"".join(self.after[o:o + 16] for o in entries[sprite - 1][2][0]))
            middle = sum((t + b) / 2 for t, b, _, _ in boxes)
            self.assertEqual(middle < 0, "Up" in name)


    def staged(self, *names):
        """The aimed beam and, if named, steering, each compiled from its preset and staged in this order."""
        patch = {"version": 1, "foitSha256": self.asset.sha256, "edits": []}
        for name in names:
            compiled, _ = cp.compile_preset(self.reader, GAME, cp.load_preset(ROOT / f"presets/annie/{name}.preset.json"))
            patch.setdefault("stateAppends", []).extend(compiled["stateAppends"])
        return bytes(stage_stun.stage(self.reader, self.before, self.asset.art_size, patch))

    def test_steering_is_a_change_of_its_own(self):
        config = {**CONFIG, "step": 5}
        aimed, steered = self.staged("beam-aim"), self.staged("beam-aim", "beam-steering")
        self.assertEqual(steered, ab.apply(self.reader, self.before, self.asset.art_size, config))
        self.assertEqual(steered, self.staged("beam-steering", "beam-aim"))
        self.assertEqual(self.staged("beam-steering"), self.before)
        for data, angles in ((aimed, 5), (steered, 37)):
            states = self.states(data)
            names = list(states)
            loops = [name for name in names if name.startswith("j.SaganBeam_LoopA")]
            self.assertEqual(len(loops), angles)
            # Without steering, a loop state has the same exits as in stock and no other angle to go to.
            exits = len(self.states(self.before)[ab.LOOP]["transitions"])
            more = {len(states[name]["transitions"]) - exits for name in loops}
            self.assertEqual(more == {0}, data is aimed)
            for name in loops if data is aimed else ():
                targets = {names[int.from_bytes(data[a:a + 2], "little")] for a, _ in states[name]["transitions"]}
                self.assertEqual({t for t in targets if "SaganBeam" in t}, {name.replace("LoopA", "AimEnd")})


if __name__ == "__main__":
    unittest.main()
