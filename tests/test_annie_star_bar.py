"""Offline checks of Annie's Star Bar: what fills it and what each star cancel asks for, read back from staged data."""
import os
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "patcher"))
import annie_star_bar as sb
import compile_preset as cp
import stage_stun
import state_append as sa
import transition_edits as te
from build_stitch import C, V

GAME = Path(os.environ.get("SKUG_GAME", ROOT.parent / "runtime/fresh-install"))
PILLAR, METEOR = sb.FULL_TAGS


class AnnieStarBar(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not (GAME / "data01").is_dir():
            raise unittest.SkipTest("requires stock game data")
        cls.reader = cp.load_reader(cp.default_reader())
        cls.asset = cp.Asset(cls.reader, GAME, "annie")
        cls.size = cls.asset.art_size
        cls.preset = cp.load_preset(ROOT / "presets/annie/star-bar.preset.json")
        patch = cp.compile_preset(cls.reader, GAME, cls.preset)[0]
        cls.blobs = {"stock": bytes(cls.asset.foit),
                     "new": bytes(stage_stun.stage(cls.reader, cls.asset.foit, cls.size, patch))}
        cls.tables = {tag: sa.table_spans(cls.reader, blob, cls.size) for tag, blob in cls.blobs.items()}
        cls.states = {tag: {s["name"]: s for s in t[()]["states"]} for tag, t in cls.tables.items()}
        cls.stock_test = sb._records((sb.NOT_EQUAL, sb._flag(sb.STAR_FLAG), C(0), C(0), True))

    def child(self, name):
        return next(t for p, t in self.tables["new"].items() if len(p) == 1 and p[0][1] == name)["states"][0]

    def frames(self, state):
        return [sa.parse_frame(self.reader, self.blobs["new"], s) for s in state["frames"]]

    def cancels(self, tag):
        """{state: [test lists of its star cancel records]}"""
        names, blob, out = list(self.states[tag]), self.blobs[tag], {}
        for state in self.states[tag].values():
            for a, b in state["transitions"]:
                if names[int.from_bytes(blob[a:a + 2], "little")] in sb.CANCELS:
                    condition = te.parse_condition(self.reader, blob[a:b], 2)
                    out.setdefault(state["name"], []).append(
                        [t for step in condition["steps"] if step["tests"] for t in te.split_expressions(step["tests"])])
        return out

    def test_star_cancels_ask_for_the_bar_and_nothing_else_changes(self):
        stock, new = self.cancels("stock"), self.cancels("new")
        self.assertTrue(stock)
        self.assertEqual(list(stock), list(new))
        full = set()
        for name, records in stock.items():
            state = self.states["stock"][name]
            header = self.blobs["stock"][state["start"]:state["headerEnd"]]
            need = 1000 if PILLAR in header or METEOR in header else 500
            if need == 1000:
                full.add(name)
            bar = sb._records((sb.AT_LEAST, V(106), C(0), C(need), True))
            self.assertEqual([[bar if t == self.stock_test else t for t in r] for r in records], new[name], name)
        self.assertTrue(any("DestructionPillar" in n for n in full) and any("Meteor" in n for n in full), full)
        self.assertTrue(all("DestructionPillar" in n or "Meteor" in n for n in full), full)

    def test_every_pillar_and_meteor_state_with_a_cancel_needs_a_full_bar(self):
        bar = sb._records((sb.AT_LEAST, V(106), C(0), C(1000), True))
        for name, records in self.cancels("new").items():
            if "DestructionPillar" in name or "Meteor" in name:
                self.assertTrue(all(bar in r for r in records), name)

    def test_cancel_costs_half_and_another_half_out_of_the_two_big_moves(self):
        pay = sb._records((sb.SUB, V(106), C(500), V(106)), (sb.MAX, V(106), C(0), V(106)))
        for name in sb.CANCELS:
            parts = self.frames(self.states["new"][name])[0]["parts"]
            self.assertTrue(parts[0]["expr"].endswith(pay[4:]), name)
            self.assertEqual([p["expr"] for p in parts[-2:]], [pay, pay], name)
            for part, tag in zip(parts[-2:], (PILLAR, METEOR)):
                self.assertIn(tag, part["cond"], name)

    def test_star_power_fills_the_bar(self):
        fill = sb._records((sb.ASSIGN, C(1000), C(0), sb._owner(106)))
        self.assertTrue(self.frames(self.child(sb.MANAGER))[0]["parts"][1]["expr"].endswith(fill[4:]))

    def test_manager_is_spawned_once_and_fills_at_the_set_rate(self):
        spans = sb.child_spans(self.reader, self.blobs["new"], self.size)
        self.assertEqual(spans[-1]["name"], sb.CHILD)
        number = (len(spans) - 1).to_bytes(2, "little")
        payloads = [p["payload"] for p in self.frames(self.states["new"][sb.SPAWNER])[0]["parts"]]
        self.assertEqual(sum(p[:3] == b"\2" + number for p in payloads), 1)
        self.assertFalse(any(p[:3] == b"\2\xff\xff" for p in payloads))
        tick = sb._tick_parts(self.reader, self.blobs["new"], self.child(sb.CHILD))
        self.assertEqual([p["expr"] for p in tick], [sb._gain({"meter": 250, "forward": 4})])
        self.assertEqual(self.frames(self.child(sb.CHILD))[1]["parts"][0]["dur"], 9999)

    def test_only_the_expected_states_change(self):
        changed = {n for n, s in self.states["new"].items()
                   if self.blobs["new"][s["start"]:s["end"]]
                   != self.blobs["stock"][self.states["stock"][n]["start"]:self.states["stock"][n]["end"]]}
        self.assertEqual(changed, set(self.cancels("stock")) | {*sb.CANCELS, sb.SPAWNER})

    def fighter_variables(self):
        """Variables of the fighter herself that stock Annie reads or writes, found in the raw bytes, so a few too many.

        An expression is three kinds, a flag, an operation and three operands: one byte for a variable, four otherwise."""
        blob, used = self.blobs["stock"], set()
        own = {1, 9, 17, 25, 33, 41, 49, 57, 65, 73, 81, 89, 129, 145, 161}
        kinds = own | {0, 8, 16, 24, 32, 36, 40, 48, 176}
        hers = [(s["start"], s["end"]) for s in self.states["stock"].values()]
        for at in range(len(blob) - 20):
            if blob[at] in kinds and blob[at + 1] in kinds and blob[at + 2] in kinds and blob[at + 3] < 2 \
                    and 0 < blob[at + 4] < 50:
                operand = at + 5
                for kind in blob[at:at + 3]:
                    if kind in own:
                        if kind == 145 or any(a <= at < b for a, b in hers) and kind in (1, 25):
                            used.add(blob[operand])
                        operand += 1
                    else:
                        operand += 4
        return used

    def test_its_variables_are_unused_in_stock(self):
        used = self.fighter_variables()
        self.assertIn(107, used)            # the hit spark of throws, which the bar once counted as meter
        self.assertIn(99, used)             # Star Power
        self.assertNotIn(sb.BAR, used)
        self.assertNotIn(sb.REFILLED, used)

    def test_settings_out_of_range_are_refused(self):
        for key, value in (("meter", 49), ("forward", 51), ("meter", "250")):
            with self.assertRaises(cp.PresetError):
                sb.compile_star_bar(self.asset, dict(self.preset, **{key: value}))


if __name__ == "__main__":
    unittest.main()
