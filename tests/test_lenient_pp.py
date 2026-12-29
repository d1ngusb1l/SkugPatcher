"""Read back the actual three-frame conditions for every stock fighter."""
import os
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "patcher"))
import compile_preset as cp
import lenient_pp as pp
import stage_stun
import transition_edits as te
import state_append as sa

GAME = Path(os.environ.get("SKUG_GAME", ROOT.parent / "runtime/fresh-install"))


class LenientPP(unittest.TestCase):
    def test_input_history(self):
        from test_painwheel_and_jet import entered, ticks
        reader = cp.load_reader(cp.default_reader())
        raw = bytes([1, 0, 1, 0, 0, 0, 1, 0, 0, 9, 10, 10, 0, 0, 0] + [10] * 9 + [0] + [10] * 5)
        options = [te.parse_condition(reader, b, 2) for b in pp.alternatives(reader, raw)]

        def matches(*inputs):
            history = ticks(*[(8, down) for down in inputs])
            return any(entered(c["steps"], int.from_bytes(c["head"][:2], "little"), history)
                       for c in options)

        for a in range(3):
            for b in range(3):
                if a == b:
                    continue
                self.assertTrue(matches({a}, {a}, {a, b}))
                self.assertFalse(matches({a}, {a}, {a}, {a, b}))
                self.assertFalse(matches({a}, set(), {b}))
                self.assertFalse(matches({a}, {a}, {a}))
                self.assertFalse(matches({a, b}, {a, b}, {a, b}))
                for kick in range(3, 6):
                    for frame in range(3):
                        inputs = [{a}, {a}, {a, b}]
                        inputs[frame].add(kick)
                        self.assertFalse(matches(*inputs))

    @unittest.skipUnless((GAME / "data01/characters-foits.gfs").exists(), "stock game required")
    def test_roster(self):
        reader = cp.load_reader(cp.default_reader())
        preset = cp.load_preset(ROOT / "presets/system/lenient-pp.preset.json")
        for _, character in reader.PLAYABLE_CHARACTERS:
            with self.subTest(character=character):
                asset = cp.Asset(reader, GAME, character)
                patch = dict(cp.KINDS[preset["kind"]](asset, preset), version=1, foitSha256=asset.sha256)
                data = bytes(stage_stun.stage(reader, asset.foit, asset.art_size, patch))
                states = sa.root_spans(reader, data, asset.art_size)["states"]
                seen = set()
                stock = sa.root_spans(reader, asset.foit, asset.art_size)["states"]
                extended = {s["name"] for s in stock if any(
                    stock[int.from_bytes(asset.foit[x:x+2], "little")]["name"].startswith("ButtonDash")
                    for x, y in s["transitions"]) and pp.extend_startup(reader, asset.foit, s)}
                for old, state in zip(asset.root["states"], states):
                    records = iter(data[a:b] for a, b in state["transitions"])
                    for original in te._records(asset.foit, old):
                        self.assertEqual(next(records), original)
                        name = states[int.from_bytes(original[:2], "little")]["name"]
                        if name not in pp.DASH | pp.PUSH or old["name"].startswith(("AlphaCounter", "Assist_", "DHC")):
                            continue
                        if original[2:4] != bytes([1, 0]) or original[6:9] != bytes([1, 0, 0]) or original[-6] != 0:
                            continue
                        src = te.parse_condition(reader, original, 2)["steps"][0]
                        if src["buttons"][:6] != bytes([10] * 6):
                            continue
                        seen.add((old["name"], name))
                        pairs = set()
                        for _ in range(6):
                            alt = next(records)
                            self.assertEqual(alt[:2], original[:2])
                            self.assertEqual(alt[2:9], bytes([3, 0]) + original[4:6] + bytes([3, 0, 0]))
                            now, middle, prev = te.parse_condition(reader, alt, 2)["steps"]
                            self.assertEqual(dict(now, buttons=src["buttons"], tests=src["tests"]), src)
                            if name.startswith("ButtonDash") and old["name"] in extended:
                                excluded = [i for i, st in enumerate(states)
                                            if st["name"].startswith(("AlphaCounter", "Assist_Called"))]
                                self.assertEqual(now["tests"], pp.startup(src["tests"], excluded, character == "robofortune" and old["name"] == "s.HP"))
                            else:
                                self.assertEqual(now["tests"], src["tests"])
                            if character == "robofortune" and old["name"] == "s.HP" and name == "ButtonDashFwd_Lenient":
                                # The extra tick must still reject armor contact and counter entries.
                                checks = te.split_expressions(now["tests"])
                                self.assertIn(sa.expressions([cp._test([1, 123], 17, 0)]), checks)
                                self.assertIn(sa.expressions([cp._test([1, 52], 18, 0)]), checks)
                                assist = next(i for i, st in enumerate(states) if st["name"] == "Assist_Called_DoAction")
                                self.assertIn(sa.expressions([cp._test([1, 40], 21, assist)]), checks)
                                self.assertIn(bytes.fromhex("0100000112 06 00000000 00000000"), checks)
                            self.assertEqual(now["buttons"][6:9], src["buttons"][6:9])
                            a, b = prev["buttons"].index(0), now["buttons"].index(0)
                            self.assertEqual(now["buttons"][a], 3)
                            self.assertEqual(middle["buttons"][a], 3)
                            for step in (now, middle, prev):
                                self.assertEqual(step["buttons"][3:6], bytes([4] * 3))
                                self.assertEqual(step["buttons"][9], 10)
                            pairs.add((a, b))
                        self.assertEqual(pairs, {(a, b) for a in range(3) for b in range(3) if a != b})
                    self.assertEqual(list(records), [])
                targets = {target for _, target in seen}
                self.assertTrue(pp.PUSH <= targets, targets)
                self.assertTrue("ButtonDashFwd_Lenient" in targets, targets)
                if character == "robofortune":
                    self.assertIn(("s.HP", "ButtonDashFwd_Lenient"), seen)
