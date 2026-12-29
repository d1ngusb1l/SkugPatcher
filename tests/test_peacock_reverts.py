"""Offline checks of Peacock's May 2024 reverts, read back from staged data."""
import json
import os
from pathlib import Path
import struct
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "patcher"))
import annie_reverts
import compile_preset as cp
import frame_scripts
import hit_fields
import hit_prepends
import sprite_boxes
import stage_stun

GAME = Path(os.environ.get("SKUG_GAME", ROOT.parent / "runtime/fresh-install"))
NAMES = [c["name"] for c in json.loads(
    (ROOT / "library/peacock-2024-reverts/package.json").read_text(encoding="utf-8"))["changes"]["peacock"]]
BLOCKED, STOP, STUN, FLASH, HINT, PUSH = 7, 52, 53, 71, 91, 158
SLOT1, SLOT4 = 169, 172
LENNY, METER, GEORGES, SHADOW, ARGUS = "Lenny", 53, (28, 29, 30), 33, 51


def number(ref):
    return struct.unpack("<f", struct.pack("<I", ref[1]))[0]


@unittest.skipUnless((GAME / "data01/characters-foits.gfs").exists(), "stock game required")
class PeacockReverts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.reader = cp.load_reader(cp.default_reader())
        cls.asset = cp.Asset(cls.reader, GAME, "peacock")
        patch = {"version": 1, "foitSha256": cls.asset.sha256, "edits": [], "stateAppends": [],
                 "frameExpressionInserts": []}
        for name in NAMES:
            made = annie_reverts.compile_reverts(cls.asset, cp.load_preset(ROOT / f"presets/peacock/{name}.preset.json"))
            for key in ("stateAppends", "frameExpressionInserts"):
                patch[key] += made.get(key, [])
        cls.blobs = {"stock": cls.asset.foit, "new": bytes(
            stage_stun.stage(cls.reader, cls.asset.foit, cls.asset.art_size, patch))}
        size = cls.asset.art_size
        cls.parts = {tag: frame_scripts.catalog(cls.reader, b, size) for tag, b in cls.blobs.items()}
        cls.hits = {tag: hit_prepends.hit_catalog(cls.reader, b, size) for tag, b in cls.blobs.items()}

    def pick(self, items, child, state, frame, part):
        path = [] if child is None else [child]
        found = [x for x in items if [p[type(child) is str] for p in x["entityPath"]] == path
                 and (x["state"], x["frame"], x["part"]) == (state, frame, part)]
        self.assertEqual(len(found), 1, (child, state, frame, part))
        return found[0]

    def both(self, items, *where):
        return [self.pick(items[tag], *where) for tag in ("stock", "new")]

    def writes(self, variable, *where):
        """Per version, the constants that a hit writes to a variable, for the air and ground script."""
        out = []
        for hit in self.both(self.hits, *where):
            scripts = {s["slot"]: s["expressions"] for s in hit["hitScriptData"]["scripts"]}
            out.append([[number(e["left"]) for e in scripts[slot]
                         if tuple(e["destination"]) == (1, variable) and e["left"][0] == 0] for slot in (0, 1)])
        return out

    def fields(self, name, *where):
        return [hit_fields.read(self.blobs[tag][h["offset"]:h["offset"] + h["size"]], name)
                for tag, h in zip(("stock", "new"), self.both(self.hits, *where))]

    @staticmethod
    def pushed(expressions, enemy, facing, attacker, speed):
        """Lenny's speed after a hit script has run, with the few operations it uses."""
        values = {(1, PUSH): speed, (1, 56): facing, (129, 56): attacker, (17, 160): enemy, (1, 160): 0}
        read = lambda ref: number(ref) if ref[0] == 0 else values.get(tuple(ref), 0)
        for e in expressions:
            a, b, to = read(e["left"]), read(e["right"]), tuple(e["destination"])
            values[to] = {1: a, 3: a - b, 4: a * b, 11: max(a, b), 12: min(a, b), 14: a if b else values.get(to, 0),
                          15: values.get(to, 0) if b else a, 37: float(a < b)}[e["opcode"]]
        return values[1, PUSH]

    def test_every_preset_is_in_the_package(self):
        self.assertEqual(len(NAMES), 17)

    def test_numbers(self):
        self.assertEqual(self.fields("damage", LENNY, "Boom", 5, 0), [2750, 3800])
        self.assertEqual(self.fields("damage", ARGUS, "StartState", 2, 0), [165, 180])

    def test_lenny(self):
        for hit, wanted in zip(self.both(self.hits, LENNY, "Boom", 5, 0), (0xBF36596B, 0)):
            names = [e["left"][1] for s in hit["hitScriptData"]["scripts"] for e in s["expressions"]
                     if tuple(e["destination"]) == (1, HINT)]
            self.assertEqual(names, [wanted] * 2)
        for state in ("Hit_Front", "Hit_Back"):
            for enemy in (-300, 300):
                for facing in (1, -1):
                    for attacker in (1, -1):
                        for speed in (-6, 6):
                            stock, new = [self.pushed(p["expressions"], enemy, facing, attacker, speed)
                                          for p in self.both(self.parts, LENNY, state, 0, 0)]
                            ahead = enemy * facing * stock > 0
                            self.assertAlmostEqual(abs(stock), 6 * (1.7 if ahead else 0.75), 4)
                            self.assertAlmostEqual(new, stock * (2 / 1.7 if ahead else 1), 4)
        gains = [[round(number(e["right"]), 4) for e in p["expressions"] if tuple(e["destination"]) == (1, SLOT4)
                  and e["opcode"] == 4 and e["right"][0] == 0] for p in self.both(self.parts, METER, "StartState", None, 1)]
        self.assertEqual(gains, [[0], [0.3333]])
        stock, new = [p["expressions"] for p in self.both(self.parts, None, "s.FatMan", 0, 0)]
        self.assertEqual(len(new), len(stock) + 1)
        line = new[5]
        self.assertEqual((line["opcode"], number(line["left"]), tuple(line["right"]), tuple(line["destination"])),
                         (15, 1, (1, FLASH), (1, SLOT1)))

    def test_blockstun_and_push(self):
        self.assertEqual(self.writes(STUN, None, "c.HK", 11, 0)[1][0][-1:], [15])
        self.assertEqual([w[-1] for w in self.writes(STOP, None, "s.BangSword", 8, 0)[1]], [11, 11])
        self.assertEqual([w[-1] for w in self.writes(STOP, 28, "AirFlail", 0, 1)[1]], [9, 9])
        stock, new = self.writes(PUSH, None, "s.BangSword", 8, 0)
        self.assertEqual([len(w) for w in stock], [len(w) for w in new])
        for old, now, was in zip(stock, new, (0, 20)):
            changed = [(a, b) for a, b in zip(old, now) if a != b]
            self.assertEqual(changed, [(was, -10)])

    def test_no_opponent_meter(self):
        places = [(22, "StartState", 0, 1), (28, "AirFlail", 0, 1), (29, "KartSpawn", 4, 0), (30, "PlaneSpawn", 4, 0),
                  *((SHADOW, f"Choose_{size}_Item", 0, 0) for size in ("Small", "Med", "Large"))]
        for where in places:
            stock, new = self.writes(PUSH, *where)
            for old, now in zip(stock, new):
                self.assertTrue(set(old) & {2, 3}, where)
                self.assertFalse(set(now) & {2, 3}, where)

    def test_tests_that_never_hold(self):
        """George's fuse and the falling item's cancel are kept in place, with a condition a flag cannot meet."""
        switched = []
        for stock, new in zip(self.parts["stock"], self.parts["new"]):
            conditions = [p["condition"] or p.get("tickCondition") for p in (stock, new)]
            if conditions[0] == conditions[1]:
                continue
            changed = [(a, b) for x, y in zip(conditions[0]["steps"], conditions[1]["steps"])
                       for a, b in zip(x["tests"], y["tests"]) if a != b]
            self.assertEqual(len(changed), 1)
            child = [p[0] for p in stock["entityPath"]]
            switched.append((child[0] if child else None, changed[0][0]["opcode"], changed[0][1]["opcode"]))
        self.assertEqual(sorted({c for c, *_ in switched if c is not None}), [28, 29, 30, 33])
        self.assertEqual(sum(c == SHADOW for c, *_ in switched), 20)
        self.assertEqual(sum(c in GEORGES for c, *_ in switched), 14)
        self.assertEqual({(old, new) for c, old, new in switched if c is not None}, {(21, 16), (18, 16)})
        self.assertEqual([(old, new) for c, old, new in switched if c is None], [(21, 19)])

    def test_bang_recovery(self):
        total = {tag: sum(p["duration"] for p in self.parts[tag] if p["state"] == "s.BangSword" and p["part"] == 1
                          and p["frame"] in (16, 17, 18)) for tag in self.parts}
        self.assertEqual(total, {"stock": 12, "new": 8})

    def test_bang_boxes(self):
        boxes = {tag: sprite_boxes.sprite_entries(self.reader, blob, self.asset.art_size)[1]
                 for tag, blob in self.blobs.items()}
        reach = {tag: max(struct.unpack_from("<4i", self.blobs[tag], o)[3] for o in boxes[tag][534][2][0])
                 for tag in boxes}
        self.assertEqual(reach, {"stock": 432, "new": 480})
        for number_ in range(1, len(boxes["stock"]) + 1):
            a, b = boxes["stock"][number_ - 1], boxes["new"][number_ - 1]
            if not 535 <= number_ <= 541:
                self.assertEqual(self.blobs["stock"][a[0]:a[1]], self.blobs["new"][b[0]:b[1]])


class ShortForms(unittest.TestCase):
    def test_operands(self):
        self.assertEqual(annie_reverts._operand(["owner flag", 14])[0], 40)
        self.assertEqual(annie_reverts._operand(["name", "bf36596b"]), (36, 0xBF36596B))
        self.assertEqual(annie_reverts._operand([1, 7]), (1, 7))


if __name__ == "__main__":
    unittest.main()
