"""Offline checks of Annie's reverts, read back from staged data."""
import os
from pathlib import Path
import struct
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
STOP, STUN = 52, 53
REVERTS = ("chp-damage", "fhp-damage-step", "clp-damage-hurtbox", "destruction-pillar", "meteor-strike-scaling",
           "crescent-cut", "chk-recovery", "jmp-hitstun", "north-knuckle-hitstop")


def value(ref):
    return struct.unpack("<f", struct.pack("<I", ref[1]))[0]


class AnnieReverts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not (GAME / "data01").is_dir():
            raise unittest.SkipTest("requires stock game data")
        cls.reader = cp.load_reader(cp.default_reader())
        cls.asset = cp.Asset(cls.reader, GAME, "annie")
        patch = {"version": 1, "foitSha256": cls.asset.sha256, "edits": [], "stateAppends": []}
        for name in (*REVERTS, "meteor-strike-freeze"):
            preset = cp.load_preset(ROOT / f"presets/annie/{name}.preset.json")
            patch["stateAppends"] += cp.compile_preset(cls.reader, GAME, preset)[0]["stateAppends"]
        cls.stock = cls.asset.foit
        cls.data = bytes(stage_stun.stage(cls.reader, cls.stock, cls.asset.art_size, patch))
        cls.read = {tag: cls.load(blob) for tag, blob in (("stock", cls.stock), ("new", cls.data))}

    @classmethod
    def load(cls, blob):
        size = cls.asset.art_size
        sprites, offset = cls.reader.frame_table(blob, size)
        states, names = cls.reader.read_move_table(cls.reader.Cursor(blob, offset), len(blob), len(sprites), True)
        return {"blob": blob, "sprites": sprites, "states": dict(zip(names, states)),
                "hits": hit_prepends.hit_catalog(cls.reader, blob, size),
                "parts": frame_scripts.catalog(cls.reader, blob, size)}

    def hit(self, state, frame, part=0, tag="new"):
        found = [h for h in self.read[tag]["hits"] if (h["state"], h["frame"], h["part"]) == (state, frame, part)]
        self.assertEqual(len(found), 1)
        return found[0]

    def field(self, name, *where, tag="new"):
        hit = self.hit(*where, tag=tag)
        return hit_fields.read(self.read[tag]["blob"][hit["offset"]:hit["offset"] + hit["size"]], name)

    def result(self, variable, hit, slot, blocked, start):
        """What the hit script leaves in a variable, from its constant writes gated on "blocked"."""
        for e in next(s["expressions"] for s in hit["hitScriptData"]["scripts"] if s["slot"] == slot):
            if tuple(e["destination"]) != (1, variable) or e["left"][0] != 0:
                continue
            gate = tuple(e["right"])
            if e["opcode"] == 1 or (gate == (1, 7) and e["opcode"] == (14 if blocked else 15)):
                start = value(e["left"])
        return start

    def ticks(self, state):
        return sum(frame["duration"] for frame in self.read["new"]["states"][state]
                   if not frame.get("advance_immediately"))

    def test_damage(self):
        for where, damage in ((("c.HP", 13), 1200), (("s.F+HP", 16), 1300), (("DestructionPillar", 10, 1), 1100),
                              (("c.WP", 7), 300), (("c.WP_2nd", 3), 300), (("s.MeteorRight", 19), 2000)):
            self.assertEqual(self.field("damage", *where), damage, where)

    def test_crescent_cut(self):
        light, medium = self.hit("CrescentCut_Loop", None, 11), self.hit("CrescentCut_Loop", None, 10)
        for slot in (0, 1):
            self.assertEqual(self.result(STUN, light, slot, True, 0), 9)
            self.assertEqual(self.result(STOP, medium, slot, True, 0), 8)
            self.assertEqual(self.result(STOP, medium, slot, False, 0), 10)
        total = {tag: sum(p["duration"] for p in self.read[tag]["parts"] if p["state"] == "CrescentCut"
                          and p["part"] == 1 and p["frame"] in (1, 7, 10)) for tag in ("stock", "new")}
        self.assertEqual(total["stock"] - total["new"], 4)

    def crescent_hit(self, tag, strength, struck):
        """Tick on which the crescent has a hit after all its parts ran, with Annie hit on tick ``struck``, or None.

        A part runs when all its tests hold. Header bit 8 of a part takes the hit away again, also when a part
        before it set one on the same tick (measured in a trade: flag 0 on, no hit)."""
        parts = [p for p in self.read[tag]["parts"] if p["state"] == "CrescentCut_Loop" and p["frame"] is None]
        strikes = {h["part"] for h in self.read[tag]["hits"] if h["state"] == "CrescentCut_Loop" and h["frame"] is None}
        start = {0: 7, 1: 9, 2: 13}[strength]
        own = {168: strength, 171: start, 170: {0: 32, 1: 56, 2: 130}[strength], 174: 15, 67: -1}
        flags = {}
        tests = {16: lambda a, b: a < b, 17: lambda a, b: a > b, 18: lambda a, b: a == b, 19: lambda a, b: a >= b,
                 20: lambda a, b: a <= b, 21: lambda a, b: a != b}

        def get(ref):
            kind = ref[0]
            return (value(ref) if kind == 0 else own.get(ref[1], 0) if kind == 1
                    else flags.get(value(ref), 0) if kind == 32 else 0)

        for tick in range(1, 60):
            own[130] = max(start + 1 - tick, 0)  # the game counts it down, 1 on the first active tick
            hit = False
            for part in parts[1:]:  # part 0 only runs when it is reflected
                def holds(t):
                    if t["opcode"] == 32:  # state tag; the owner's (kind 145) is the hit state
                        return t["left"][0] == 145 and struck is not None and tick >= struck
                    return tests[t["opcode"]](get(t["left"]), get(t["destination"]) + get(t["right"]))
                if not all(holds(t) for t in part["condition"]["steps"][0]["tests"]):
                    continue
                if part["header"][0] & 8:
                    hit = False
                if part["part"] in strikes:
                    hit = True
                for e in part["expressions"]:
                    kind, index = e["destination"]
                    result = {1: get(e["left"]), 2: get(e["left"]) + get(e["right"]),
                              3: get(e["left"]) - get(e["right"])}.get(e["opcode"])
                    if result is None:
                        continue
                    if kind == 32:
                        flags[value(e["destination"])] = result
                    elif kind == 1 and index in (67, 173, 174):
                        own[index] = result
            if hit:
                return tick
            if flags.get(2) and own[174] <= 0:
                return None

    def test_crescent_cut_trade_keeps_its_hit(self):
        for strength, start in ((0, 7), (1, 9), (2, 13)):
            self.assertEqual(self.crescent_hit("stock", strength, None), start)
            for struck in (2, 3, start - 1, start):
                self.assertIsNone(self.crescent_hit("stock", strength, struck))
            for struck in (None, 2, 3, start - 1, start):
                self.assertEqual(self.crescent_hit("new", strength, struck), start, (strength, struck))

    def test_north_knuckle_hitstop_only(self):
        # part: attacker, opponent on hit, opponent on block per script slot
        for part, own, on_hit, on_block in ((0, 8, 13, (13, 13)), (1, 14, 14, (13, 16)), (2, 9, 13, (13, 13))):
            self.assertEqual(self.field("hitstop", "NorthKnuckle", 13, part), own)
            for slot in (0, 1):
                hit, stock = self.hit("NorthKnuckle", 13, part), self.hit("NorthKnuckle", 13, part, "stock")
                self.assertEqual(self.result(STOP, hit, slot, False, own), on_hit)
                self.assertEqual(self.result(STOP, hit, slot, True, own), on_block[slot])
                self.assertEqual(self.result(STUN, hit, slot, True, 0), self.result(STUN, stock, slot, True, 0))
        for state, own in (("NorthKnuckle_Slam_L", 10), ("NorthKnuckle_Slam_M", 12), ("NorthKnuckle_Slam_H", 14)):
            self.assertEqual(self.field("hitstop", state, 6), own)
        self.assertEqual(self.result(STOP, self.hit("NorthKnuckle_Slam_H", 6), 0, True, 14), 9)
        self.assertEqual(self.field("hitstop", "NorthKnuckle_Slam_H", 6, 1), 11)  # Star Power version is stock

    def test_whiffed_slide_is_seven_ticks_shorter(self):
        for state in ("c.HK_Slide", "c.HK_Slide_NoCancels"):
            frames = {tag: self.read[tag]["states"][state] for tag in ("stock", "new")}
            self.assertEqual(sum(f["duration"] for f in frames["stock"])
                             - sum(f["duration"] for f in frames["new"]), 7)

    def test_first_crouching_punch_hurtbox_only(self):
        for state, extra in (("c.WP", 0), ("c.WP_2nd", 2)):
            for tag, count in (("stock", 5), ("new", 3 + extra)):
                read = self.read[tag]
                refs = [f["sprites"][1] for f in read["states"][state]]
                stock = [f["sprites"][1] for f in self.read["stock"]["states"][state]]
                shown = {len(read["sprites"][new - 1]["boxes"][1]) for new, old in zip(refs, stock) if old in (249, 250)}
                self.assertEqual(shown, {count}, (state, tag))

    def test_destruction_pillar(self):
        read = self.read["new"]
        for frame in (3, 4):
            sprite = read["states"]["DestructionPillar_Loop"][frame]["sprites"][1]
            self.assertIn((-216, -126, 20, 118), read["sprites"][sprite - 1]["boxes"][0])
        for part in (0, 1, 2):
            for script in self.hit("DestructionPillar", 10, part)["hitScriptData"]["scripts"][:2]:
                kept = [value(e["right"]) for e in script["expressions"]
                        if e["opcode"] == 4 and tuple(e["left"]) == tuple(e["destination"]) == (1, 159)
                        and e["right"][0] == 0]
                self.assertEqual(kept[0], 1)

    def test_meteor_strike(self):
        for script in self.hit("s.MeteorRight", 19)["hitScriptData"]["scripts"]:
            limits = [round(value(e["left"]), 3) for e in script["expressions"]
                      if tuple(e["destination"]) == (1, 159) and e["opcode"] in (1, 15) and e["left"][0] == 0]
            self.assertEqual(limits, [0.7, 0.7])
        flash = next(p for p in self.read["new"]["parts"] if (p["state"], p["frame"], p["part"])
                     == ("s.MeteorRight", 17, 1))
        self.assertEqual(value(flash["expressions"][0]["right"]), 3)

    def test_nothing_else_moved(self):
        """States the presets do not name are byte for byte stock, apart from the moved child offsets."""
        import state_append as sa
        named = set()
        for name in (*REVERTS, "meteor-strike-freeze"):
            for items in cp.load_preset(ROOT / f"presets/annie/{name}.preset.json").values():
                named |= {i["state"] for i in items if isinstance(i, dict)} if isinstance(items, list) else set()
        tables = [sa.table_spans(self.reader, blob, self.asset.art_size) for blob in (self.stock, self.data)]
        self.assertEqual(tables[0].keys(), tables[1].keys())
        changed = set()
        for path in tables[0]:
            for a, b in zip(tables[0][path]["states"], tables[1][path]["states"], strict=True):
                if self.stock[a["start"]:a["end"]] != self.data[b["start"]:b["end"]]:
                    changed.add(a["name"])
        self.assertEqual(changed, named)


if __name__ == "__main__":
    unittest.main()
