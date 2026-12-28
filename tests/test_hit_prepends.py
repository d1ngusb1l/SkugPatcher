"""Offline checks of the snapback preset against the stock data. SKUG_GAME may point at a stock installation.

    py -3 tests/test_hit_prepends.py
"""

import os
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "patcher"))

import compile_preset
import hit_prepends
import stage_stun
from discover_hits import default_reader, load_reader

GAME = Path(os.environ.get("SKUG_GAME", ROOT.parent / "runtime/runner"))
PRESET = compile_preset.load_preset(ROOT / "presets/system/snapback-undizzy.preset.json")
UNDIZZY, HIT_UNDIZZY, BLOCKED = 38, 87, 7


def run(expressions, variables):
    """Evaluate the opcodes the preset uses."""
    def value(operand):
        return compile_preset.number(operand[1]) if operand[0] == 0 else variables.get(operand[1], 0)
    for e in expressions:
        left, right, (kind, target) = value(e["left"]), value(e["right"]), e["destination"]
        assert kind == 1
        if e["opcode"] == 1:
            variables[target] = left
        elif e["opcode"] == 2:
            variables[target] = left + right
        elif e["opcode"] == 4:
            variables[target] = left * right
        elif e["opcode"] == 12:
            variables[target] = min(left, right)
        elif e["opcode"] == 14 and right or e["opcode"] == 15 and not right:
            variables[target] = left
    return variables


@unittest.skipUnless((GAME / "data01").is_dir(), "requires stock game data")
class SnapbackTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.reader = load_reader(default_reader())
        cls.asset = compile_preset.Asset(cls.reader, GAME, "msfortune")
        cls.patch, _ = compile_preset.compile_preset(cls.reader, GAME, {**PRESET, "character": "msfortune"})
        cls.staged = bytes(stage_stun.stage(cls.reader, cls.asset.foit, cls.asset.art_size, cls.patch))

    def scripts(self):
        for hit in hit_prepends.hit_catalog(self.reader, self.staged, self.asset.art_size):
            if hit["state"] in ("SnapOut_ForReal", "Hit_BySnapback_Loop"):
                for script in hit["hitScriptData"]["scripts"]:
                    if any(e["destination"] == (1, UNDIZZY) for e in script["expressions"]):
                        yield script["expressions"][:4]

    def test_all_eight_scripts_hit(self):
        for expressions in (found := list(self.scripts())):
            after = run(expressions, {UNDIZZY: 200, HIT_UNDIZZY: 20, BLOCKED: 0})
            self.assertEqual((after[UNDIZZY], after[HIT_UNDIZZY]), (70, 0))
        self.assertEqual(len(found), 8)

    def test_blocked_changes_nothing(self):
        for expressions in self.scripts():
            after = run(expressions, {UNDIZZY: 200, HIT_UNDIZZY: 20, BLOCKED: 1})
            self.assertEqual((after[UNDIZZY], after[HIT_UNDIZZY]), (200, 20))

    def test_bad_selector_and_duplicate_rejected(self):
        edit = self.patch["hitScriptPrepends"][0]
        for edits in ([{**edit, "stateId": 1}], [{**edit, "slot": 9}], [edit, edit], [{**edit, "records": []}]):
            with self.assertRaises(ValueError):
                hit_prepends.apply(self.reader, self.asset.foit, self.asset.art_size, edits)


@unittest.skipUnless((GAME / "data01").is_dir(), "requires stock game data")
class OtherSystemTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.reader = load_reader(default_reader())

    def stage(self, character, name):
        asset = compile_preset.Asset(self.reader, GAME, character)
        preset = compile_preset.load_preset(ROOT / f"presets/system/{name}.preset.json")
        patch, _ = compile_preset.compile_preset(self.reader, GAME, {**preset, "character": character})
        return asset, bytes(stage_stun.stage(self.reader, asset.foit, asset.art_size, patch)), patch

    def test_two_hit_snapbacks_count_once_on_the_last_hit(self):
        for character, state, frame, parts in (("beowulf", "GrabMode_Snapback_ForReal", 27, {0}),
                                               ("beowulf", "SnapOut_ForReal", 32, {0, 1}),
                                               ("umbrella", "SnapOut_ForReal", 25, {0, 1}),
                                               ("blackdahlia", "SnapOut_ForReal", 23, {0, 1, 2})):
            _, _, patch = self.stage(character, "snapback-undizzy")
            edits = [e for e in patch["hitScriptPrepends"] if e["state"] == state]
            self.assertEqual({(e["frame"], e["part"], e["slot"]) for e in edits},
                             {(frame, part, slot) for part in parts for slot in (0, 1)})

    def test_ground_techs_halve_only_above_zero(self):
        asset, staged, patch = self.stage("painwheel", "tech-negative-undizzy")
        self.assertEqual(len(patch["frameScriptReplaces"]), 4)
        tested = 0
        for part in compile_preset.frame_scripts.catalog(self.reader, staged, asset.art_size):
            at = [i for i, e in enumerate(part["expressions"]) if e["destination"] == (1, UNDIZZY)]
            if part["state"].startswith("Tech_F") and at:
                for before, after in ((-130, -130), (-1, -1), (0, 0), (1, 0.5), (240, 120)):
                    final = run(part["expressions"][at[0] - 1:at[0] + 2], {UNDIZZY: before})
                    self.assertEqual((final[UNDIZZY], final[158]), (after, 0))
                tested += 1
        self.assertEqual(tested, 4)


if __name__ == "__main__":
    unittest.main()
