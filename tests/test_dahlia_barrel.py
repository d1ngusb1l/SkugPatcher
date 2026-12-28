"""Offline checks of Black Dahlia's barrel patches, read back from staged data."""
import os
from pathlib import Path
import struct
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "patcher"))
import compile_preset as cp
import dahlia_barrel as barrel
import hit_prepends
import stage_stun
import state_append as sa

GAME = Path(os.environ.get("SKUG_GAME", ROOT.parent / "runtime/fresh-install"))
FACTOR = 1.2


def run(script, actors):
    """Run script lines the way the game does, on {operand kind without the flag bit: {(is flag, number): value}}."""
    number = lambda raw: struct.unpack("<f", struct.pack("<I", raw))[0]

    def place(operand):
        kind, value = operand
        if kind & 32:
            return actors[kind & ~32], (True, round(number(value)))
        return actors[kind & ~1], (False, value)

    def get(operand):
        if not operand[0]:
            return number(operand[1])
        actor, key = place(operand)
        return actor.get(key, 0.0)
    for line in script:
        a, b = get(line["left"]), get(line["right"])
        code = line["opcode"]
        if code in (barrel.IF_NONZERO, barrel.IF_ZERO) and bool(b) != (code == barrel.IF_NONZERO):
            continue
        value = {barrel.ASSIGN: lambda: a, barrel.ADD: lambda: a + b, barrel.MULTIPLY: lambda: a * b,
                 barrel.MAXIMUM: lambda: max(a, b), barrel.POWER: lambda: a ** b, barrel.DIFFERENT: lambda: float(a != b),
                 barrel.BELOW: lambda: float(a < b), barrel.IF_NONZERO: lambda: a, barrel.IF_ZERO: lambda: a}[code]()
        actor, key = place(line["destination"])
        actor[key] = float(bool(value)) if key[0] else value


class Count(unittest.TestCase):
    """The hit count itself. Needs no game files."""

    def test_each_hit_raises_the_next_and_the_count_stops_at_its_limit(self):
        own, dahlia = {}, {}
        for hits in range(40):
            run(barrel._read_count(FACTOR), {0: own, barrel.OWNER: dahlia})
            self.assertAlmostEqual(own[False, barrel.POWER_NOW], FACTOR ** min(hits, 31), delta=1e-3 * FACTOR ** min(hits, 31))
            own[True, barrel.HIT_LANDED] = 1.0
            run(barrel._count_hit(FACTOR), {0: own, barrel.OWNER: dahlia})
            self.assertEqual(own[True, barrel.HIT_LANDED], 0)

    def test_cleared_flags_start_over(self):
        own, dahlia = {}, {(True, n): 1.0 for n in barrel.COUNT[:2]}
        run(barrel._read_count(FACTOR), {0: own, barrel.OWNER: dahlia})
        self.assertAlmostEqual(own[False, barrel.POWER_NOW], FACTOR ** 3, places=4)
        run(barrel._read_count(FACTOR), {0: own, barrel.OWNER: {}})
        self.assertEqual(own[False, barrel.POWER_NOW], 1)


class Staged(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not (GAME / "data01").is_dir():
            raise unittest.SkipTest("requires stock game data")
        cls.reader = cp.load_reader(cp.default_reader())
        asset = cp.Asset(cls.reader, GAME, "blackdahlia")
        cls.size, cls.stock = asset.art_size, bytes(asset.foit)
        cls.new = {}
        for name in ("barrel-oil-slide", "barrel-repeat-damage"):
            preset = cp.load_preset(ROOT / f"presets/blackdahlia/{name}.preset.json")
            patch = cp.compile_preset(cls.reader, GAME, preset)[0]
            cls.new[name] = bytes(stage_stun.stage(cls.reader, asset.foit, cls.size, patch))
        damage = patch["stateAppends"][0]["config"]
        cls.both = barrel.apply_damage(cls.reader, cls.new["barrel-oil-slide"], cls.size, damage)

    def changed(self, data):
        """Names of the states whose bytes differ, over every table."""
        old, new = (sa.table_spans(self.reader, d, self.size) for d in (self.stock, data))
        return {(path[-1][1] if path else "", a["name"]) for path in old
                for a, b in zip(old[path]["states"], new[path]["states"])
                if self.stock[a["start"]:a["end"]] != data[b["start"]:b["end"]]}

    def test_only_the_named_states_change(self):
        slide = {(barrel.BARREL, name) for name in ("Oil_Loop", "Oil_Expired", "Oil_Explode")}
        damage = {(barrel.BARREL, name) for name in ("Barrel_Rolling", "Barrel_Crushed", "Barrel_Explode")}
        self.assertEqual(self.changed(self.new["barrel-oil-slide"]), slide)
        self.assertEqual(self.changed(self.new["barrel-repeat-damage"]), damage)
        self.assertEqual(self.changed(self.both), slide | damage)

    def test_stock_parts_stay_in_order(self):
        for name, data in self.new.items():
            old, new = (barrel.barrel_states(self.reader, d, self.size) for d in (self.stock, data))
            for state in old:
                for number, (a, b) in enumerate(zip(old[state]["frames"], new[state]["frames"])):
                    before = sa.parse_frame(self.reader, self.stock, a)["parts"]
                    after = iter(sa.parse_frame(self.reader, data, b)["parts"])
                    if state == "Barrel_Rolling":
                        before = [p for p in before if not p["payload"][0] & 1]     # hits: see the next test
                    self.assertTrue(all(part in after for part in before), (name, state, number))

    def test_only_rolling_hits_get_the_lines(self):
        old, new = (hit_prepends._contents(self.reader, d, self.size) for d in (self.stock, self.new["barrel-repeat-damage"]))
        self.assertEqual(len(old), len(new))
        changed = []
        for (key, shell, scripts), (new_key, new_shell, new_scripts) in zip(old, new):
            self.assertEqual(shell, new_shell)
            if scripts != new_scripts:
                changed.append(key[2])
                for (slot, records), (_, new_records) in zip(scripts, new_scripts):
                    self.assertEqual(new_records[len(new_records) - len(records):], records)
                    self.assertEqual(len(new_records) - len(records), 7 if slot in (0, 1) else 0)
        self.assertEqual(sorted(changed), ["Barrel_Rolling"] * 4)


if __name__ == "__main__":
    unittest.main()
