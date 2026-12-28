"""Offline checks of Squigly's charge flames: only the new object, its spawns and the sprite points differ from stock."""
import os
from pathlib import Path
import struct
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "patcher"))
import annie_star_bar
import charge_flames as cf
import compile_preset as cp
import foit_structure
import sprite_boxes
import stage_stun
import state_append as sa

GAME = Path(os.environ.get("SKUG_GAME", ROOT.parent / "runtime/fresh-install"))
FLAGS, OWNER_FLAGS, OWNER = 32, 40, 9


def run(script, own, owner, flags, points):
    """The tick script in Python: ``own`` and ``owner`` are {variable: value}. Returns what it left in ``own``."""
    number = lambda raw: struct.unpack("<f", raw.to_bytes(4, "little"))[0]
    for record in sa.split_records(script):
        kinds, op, at, values = record[:3], record[4], 5, []
        for kind in kinds:
            size = 1 if kind & 1 else 4
            values.append((kind, int.from_bytes(record[at:at + size], "little")))
            at += size
        a, b = (own.get(raw, 0) if kind == 1 else owner.get(raw, 0) if kind == OWNER else number(raw) if kind == 0
                else float(number(raw) in flags) if kind == OWNER_FLAGS else raw for kind, raw in values[:2])
        kind, place = values[2]
        assert kind == 1, "the script may only write the flame's own variables"
        if op == cf.IF_NONZERO:
            if b:
                own[place] = a
            continue
        own[place] = {cf.ASSIGN: lambda: a, cf.MULTIPLY: lambda: a * b, cf.DIFFERENT: lambda: float(a != b),
                      cf.SAME: lambda: float(a == b), cf.BELOW: lambda: float(a < b),
                      cf.LACKS_TAG: lambda: float(b not in owner["tags"]), cf.POINT_UP: lambda: points.get(b, 0)}[op]()
    return own


class ChargeFlames(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not (GAME / "data01").is_dir():
            raise unittest.SkipTest("requires stock game data")
        cls.reader = cp.load_reader(cp.default_reader())
        cls.asset = cp.Asset(cls.reader, GAME, "squigly")
        cls.size = cls.asset.art_size
        cls.preset = cp.load_preset(ROOT / "presets/squigly/charge-flames.preset.json")
        cls.patch = cp.compile_preset(cls.reader, GAME, cls.preset)[0]
        cls.stock = bytes(cls.asset.foit)
        cls.new = bytes(stage_stun.stage(cls.reader, cls.asset.foit, cls.size, cls.patch))
        cls.tables = [sa.table_spans(cls.reader, blob, cls.size) for blob in (cls.stock, cls.new)]
        cls.sprites = [sprite_boxes.sprite_entries(cls.reader, blob, cls.size)[1] for blob in (cls.stock, cls.new)]
        cls.flames = list(cls.tables[1].values())[-1]["states"]
        cls.flame = cls.flames[1]

    def test_file_reads_to_its_last_byte(self):
        self.assertEqual(foit_structure.walk(self.reader, self.new, self.size)[1], len(self.new))

    def test_every_stock_state_is_unchanged_except_the_spawner(self):
        old, new = self.tables
        self.assertEqual(list(new)[:-1], list(old))
        self.assertEqual(list(new)[-1], ((94, cf.CHILD),))
        changed = [(path, s["name"]) for path, table in old.items() for s, t in zip(table["states"], new[path]["states"], strict=True)
                   if self.stock[s["start"]:s["end"]] != self.new[t["start"]:t["end"]]]
        self.assertEqual(changed, [((), cf.SPAWNER)])

    def test_everything_between_states_and_sprites_is_unchanged(self):
        spans = [annie_star_bar.child_spans(self.reader, blob, self.size) for blob in (self.stock, self.new)]
        for before, after in zip(*spans):
            self.assertEqual(self.stock[before["start"] + 4:before["end"]], self.new[after["start"] + 4:after["end"]])

    def test_sprites_only_gain_the_two_points(self):
        body = set(cf.body_sprites(self.reader, self.stock, self.size))
        self.assertEqual(len(body), 1178)
        for number, (old, new) in enumerate(zip(*self.sprites, strict=True), 1):
            before, after = self.stock[old[0]:old[1]], self.new[new[0]:new[1]]
            if number not in body:
                self.assertEqual(before, after)
                continue
            count = before[9]
            end = 10 + 12 * count
            self.assertEqual(after[9], count + 2)
            self.assertEqual(before[:9] + before[10:], after[:9] + after[10:end] + after[end + 24:])
            self.assertEqual([struct.unpack_from("<I", after, end + 12 * i)[0] for i in (0, 1)], list(cf.POINTS))

    def test_points_put_the_middle_of_the_flame_on_the_part(self):
        for sprite, *targets in self.preset["points"]:
            start = self.sprites[1][sprite - 1][0]
            left, top = struct.unpack_from("<ii", self.new, start)
            at = start + 10 + 12 * (self.new[start + 9] - 2)
            for i, (target, size) in enumerate(zip(targets, (self.preset["headSize"], self.preset["tailSize"]))):
                _, x, y = struct.unpack_from("<Iii", self.new, at + 12 * i)
                if target is None:
                    self.assertEqual((x, y), (left, top))
                    continue
                self.assertNotEqual(y, top)
                self.assertLessEqual(abs(x - left + size * 55 - target[0]), 1)
                self.assertLessEqual(abs(top - y + size * 356 - target[1]), 1.5)

    def test_spawned_once_beside_the_tombstone_and_hidden_at_first(self):
        state = next(s for s in self.tables[1][()]["states"] if s["name"] == cf.SPAWNER)
        frame = sa.parse_frame(self.reader, self.new, state["frames"][0])
        payload = frame["parts"][1]["payload"]
        self.assertEqual(payload[:12], b"\2" + bytes(11))
        self.assertEqual(payload.count(struct.pack("<HiiB", 94, 0, 0, 2)), 2)
        for part, key in enumerate(("headSize", "tailSize")):
            self.assertIn(cf.spawn_script(part, self.preset[key]), payload)

    def test_every_frame_with_a_length_has_a_picture_and_no_hit(self):
        for span in (span for state in self.flames for span in state["frames"]):
            frame = sa.parse_frame(self.reader, self.new, span)
            for part in frame["parts"]:
                self.assertEqual(part["payload"], b"\0")
                self.assertTrue(part["hdr"][1] & cf.RUNS_TICK)
                self.assertTrue(part["dur"] is None or frame["sprites"][1])
        for picture in set(cf.PICTURES) - {0}:
            self.assertEqual(self.sprites[0][picture - 1][2], [[], [], []])

    def test_never_goes_back_to_state_0(self):
        """An object ends there."""
        self.assertEqual([s["name"] for s in self.flames], list(cf.STATES))
        for state in self.flames:
            self.assertEqual(self.new[state["headerEnd"]:state["headerEnd"] + 4], struct.pack("<HH", 0, 1))
            self.assertEqual(self.new[slice(*state["tick"])], self.new[slice(*self.flame["tick"])])

    def test_shown_only_for_its_own_charge(self):
        script = sa.parse_parts(self.reader, self.new, self.flame["tickParts"])[0]
        self.assertEqual(len(script), 1)
        script = script[0]["expr"]
        fine = {cf.WIDTH: 1, cf.OPACITY: 1, cf.HEALTH: 100, cf.FACING: -1, "tags": ()}
        seen = {name: 200 for name in cf.POINTS}

        def shown(part, flags, points=seen, **changes):
            owner = {**fine, **{getattr(cf, k) if k != "tags" else k: v for k, v in changes.items()}}
            own = run(script, {cf.IS_TAIL: part, cf.SIZE: 0.5}, owner, flags, points)
            self.assertEqual(own[cf.FACING], owner[cf.FACING])
            self.assertEqual(own[cf.WIDTH], own[cf.HEIGHT])
            self.assertEqual(own[cf.WIDTH] > 0, own[cf.OPACITY] > 0)
            self.assertIn(own[cf.WIDTH], (0, 0.5))
            return own[cf.WIDTH] > 0

        for flags in ((), (15,), (16,), (15, 16)):
            self.assertEqual([shown(0, flags), shown(1, flags)], [15 in flags, 16 in flags])
        self.assertEqual([shown(0, (15, 16, 28)), shown(1, (15, 16, 28))], [False, True])
        for part in (0, 1):
            for change in ({"WIDTH": 0}, {"OPACITY": 0}, {"HEALTH": 0}, {"tags": (cf.OFFSCREEN,)}):
                self.assertFalse(shown(part, (15, 16), **change), change)
            self.assertFalse(shown(part, (15, 16), points={cf.POINTS[1 - part]: 200}))

    def test_stock_offscreen_states_carry_the_tag(self):
        states = {s["name"]: s for s in self.tables[0][()]["states"]}
        for name in ("Offscreen_Idle", "Offscreen_Idle_Loop"):
            header = self.stock[states[name]["start"]:states[name]["headerEnd"]]
            self.assertIn(cf.OFFSCREEN.to_bytes(4, "little"), header)

    def test_wrong_settings_are_refused(self):
        for change in ({"headSize": 0}, {"tailSize": 3}, {"opacity": 1.5}, {"points": self.preset["points"][1:]},
                       {"points": self.preset["points"] + self.preset["points"][:1]}, {"foitSha256": "0"}):
            with self.assertRaises(cp.PresetError):
                cf.compile_flames(self.asset, {**self.preset, **change})


if __name__ == "__main__":
    unittest.main()
