"""Offline checks of Peacock's L Teleport as her tag attack, read back from staged data."""
import os
from pathlib import Path
import struct
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "patcher"))
import compile_preset as cp
import peacock_teleport as pt
import sprite_boxes
import stage_stun
import state_append as sa
import transition_edits as te

GAME = Path(os.environ.get("SKUG_GAME", ROOT.parent / "runtime/fresh-install"))
HAS_TAG, LACKS_TAG = 32, 33


class PeacockTeleport(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not (GAME / "data01").is_dir():
            raise unittest.SkipTest("requires stock game data")
        cls.reader = cp.load_reader(cp.default_reader())
        cls.asset = cp.Asset(cls.reader, GAME, "peacock")
        cls.stock, cls.size = cls.asset.foit, cls.asset.art_size
        cls.patches = {n: cp.compile_preset(cls.reader, GAME, {**cp.load_preset(ROOT / f"presets/{d}/{n}.preset.json"),
                                                               "character": "peacock"})[0]
                       for d, n in (("peacock", "teleport-tag-attack"), ("peacock", "goodfellows"),
                                    ("system", "snapback-undizzy"), ("system", "tech-negative-undizzy"))}
        cls.data = cls.staged("teleport-tag-attack")

    @classmethod
    def staged(cls, *names):
        patch = {"version": 1, "foitSha256": cls.asset.sha256, "edits": []}
        for name in names:
            for key, value in cls.patches[name].items():
                if isinstance(value, list):
                    patch[key] = patch.get(key, []) + value
        return bytes(stage_stun.stage(cls.reader, cls.stock, cls.size, patch))

    def table(self, blob):
        return sa.table_spans(self.reader, blob, self.size)[()]["states"]

    def state(self, name, blob=None):
        return next(s for s in self.table(blob or self.data) if s["name"] == name)

    def tags(self, name, blob=None):
        blob = blob or self.data
        s = self.state(name, blob)
        h = blob[s["start"]:s["headerEnd"]]
        self.assertEqual(h[0], 6)
        return h[1:5], [h[7 + 4 * i:11 + 4 * i] for i in range(h[6])]

    def chosen(self, name, blob=None):
        """[(sprite, ticks, part)] with the parts whose TELEPORT test holds for the state's own tags."""
        blob, out = blob or self.data, []
        s = self.state(name, blob)
        has = pt.TELEPORT in blob[s["start"]:s["headerEnd"]]
        for span in s["frames"]:
            frame = sa.parse_frame(self.reader, blob, span)
            pick = frame["parts"][0]
            for part in frame["parts"][1:]:
                test, = te.split_expressions(te.parse_condition(self.reader, part["cond"], 0)["steps"][0]["tests"])
                self.assertIn(pt.TELEPORT, test)
                if has == {HAS_TAG: True, LACKS_TAG: False}[test[4]]:
                    pick = part
            skip = sa.expressions([pt.E(1, pt.C(1), pt.C(0), pt.V(58))]) in te.split_expressions(pick["expr"]) \
                if pick["expr"] else False
            out.append((frame["sprites"][1], 0 if skip or pick["dur"] is None else pick["dur"], pick))
        return out

    def test_the_move_leads_to_the_attack_and_the_bomb_cancel_does_not(self):
        names = [s["name"] for s in self.table(self.data)]
        nxt = lambda n: names[int.from_bytes(self.data[(s := self.state(n))["headerEnd"] + 2:s["headerEnd"] + 4], "little")]
        self.assertEqual(nxt("s.Teleport_L"), pt.ENTRY)
        self.assertEqual(nxt(pt.ENTRY), pt.NEW)
        self.assertEqual(nxt(pt.NEW), "Stand")
        for name in ("s.TeleportCancel_L", "s.Teleport_M", "s.Teleport_H"):
            self.assertEqual(nxt(name), "Teleport_ForReal")

    def test_entry_and_avery(self):
        entry = self.state(pt.ENTRY)["frames"]
        stock = self.state(pt.STOCK_NEXT, self.stock)["frames"]
        self.assertEqual(len(entry), 19)
        for i, span in enumerate(entry):
            actual = sa.parse_frame(self.reader, self.data, span)
            expected = sa.parse_frame(self.reader, self.stock, stock[i])
            self.assertEqual(actual, expected)
        for kick, index in (("c.WK", 3), ("j.WK", 4)):
            frame = sa.parse_frame(self.reader, self.stock, self.state(kick, self.stock)["frames"][index])
            self.assertIn(pt.CLEAR_AVERY, te.split_expressions(frame["parts"][0]["expr"]))
        frames = self.chosen(pt.NEW)
        self.assertEqual(frames[0][1], 0)
        self.assertEqual([i for i, (_, _, part) in enumerate(frames)
                          if pt.CLEAR_AVERY in part["expr"]], [0])

    def test_everything_else_is_stock(self):
        old, new = self.table(self.stock), self.table(self.data)
        self.assertEqual(len(new), len(old) + 2)
        for a, b in zip(old, new):
            x, y = bytearray(self.stock[a["start"]:a["end"]]), self.data[b["start"]:b["end"]]
            if a["name"] == "s.Teleport_L":
                h = a["headerEnd"] - a["start"] + 2
                x[h:h + 2] = y[h:h + 2]
            self.assertEqual(bytes(x), y, a["name"])
        before, after = (sa.table_spans(self.reader, b, self.size) for b in (self.stock, self.data))
        self.assertEqual(list(before), list(after))
        for path in before:
            if path:
                for a, b in zip(before[path]["states"], after[path]["states"], strict=True):
                    self.assertEqual(self.stock[a["start"]:a["end"]], self.data[b["start"]:b["end"]])

    def test_it_is_a_special_for_ips_and_undizzy(self):
        move, tags = self.tags(pt.NEW)
        self.assertEqual((move, tags[:-1]), self.tags("s.Teleport_L"))
        self.assertEqual(move, pt.TELEPORT)
        self.assertNotEqual(move, pt.TAG_IN)
        hit = next(p for _, _, p in self.chosen(pt.NEW) if p["payload"][0] & 1)["payload"][1:28]
        special = next(p for _, _, p in ((0, 0, q) for f in self.state("s.BangSword")["frames"]
                                         for q in sa.parse_frame(self.reader, self.data, f)["parts"])
                       if p["payload"][0] & 1)["payload"][1:28]
        self.assertEqual(hit[11], special[11])          # strength 0: with a move id, a special's undizzy
        self.assertEqual(hit[11], 0)

    def test_damage_timing_and_invulnerability(self):
        frames = self.chosen(pt.NEW)
        hits = [int.from_bytes(p["payload"][8:10], "little") for _, _, p in frames if p["payload"][0] & 1]
        self.assertEqual(hits, [950])
        _, sprites, _ = sprite_boxes.sprite_entries(self.reader, self.data, self.size)
        shown = [s for s, n, _ in frames for _ in range(n)]
        active = [t for t, s in enumerate(shown, 1) if s and sprites[s - 1][2][0]]
        self.assertEqual(active, list(range(17, 23)))
        self.assertEqual(len(shown), 65)
        safe, tick, ends = [], 0, None
        for _, ticks, part in frames:
            for e in te.split_expressions(part["expr"]) if part["expr"] else []:
                if e == sa.expressions([pt.E(1, pt.C(0), pt.C(0), pt.V(168))]) and ends is None:
                    ends = tick
            tick += ticks
        self.assertEqual(ends, active[-1])              # v168 off as the hit ends

    def test_the_real_tag_in_is_unchanged(self):
        hits = [p["payload"][8:10] for _, _, p in self.chosen("TagIn_Normal_Anim") if p["payload"][0] & 1]
        self.assertEqual([int.from_bytes(h, "little") for h in hits], [500])

    def test_joins_the_other_peacock_presets_in_any_order(self):
        rest = ("goodfellows", "snapback-undizzy", "tech-negative-undizzy")
        for order in (("teleport-tag-attack", *rest), (*rest, "teleport-tag-attack")):
            data = self.staged(*order)
            a, b = self.state(pt.NEW, data), self.state(pt.NEW)
            self.assertEqual(data[a["start"]:a["end"]], self.data[b["start"]:b["end"]])
        without = self.staged(*rest)
        for a, b in zip(self.table(without), self.table(data)):
            if a["name"] != "s.Teleport_L":
                self.assertEqual(without[a["start"]:a["end"]], data[b["start"]:b["end"]], a["name"])


if __name__ == "__main__":
    unittest.main()
