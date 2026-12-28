"""Offline checks of Annie's free star cancel after s.F+HP and j.HK, read back from staged data."""
import os
from pathlib import Path
import struct
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "patcher"))
import annie_star
import compile_preset as cp
import frame_scripts
import stage_stun
import state_append as sa
import transition_edits as te

GAME = Path(os.environ.get("SKUG_GAME", ROOT.parent / "runtime/fresh-install"))
REVERTS = ("chp-damage", "fhp-damage-step", "clp-damage-hurtbox", "destruction-pillar", "meteor-strike-scaling",
           "crescent-cut", "chk-recovery", "jmp-hitstun", "north-knuckle-hitstop")
MOVES = {"s.F+HP": 20, "j.HK_Land": 5}      # stock frame that ends the hit
FLAG, WINDOW, SKIP = 32, 41, 58


def number(ref):
    return struct.unpack("<f", struct.pack("<I", ref[1]))[0]


class AnnieStar(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not (GAME / "data01").is_dir():
            raise unittest.SkipTest("requires stock game data")
        cls.reader = cp.load_reader(cp.default_reader())
        cls.asset = cp.Asset(cls.reader, GAME, "annie")
        cls.stock, cls.size = cls.asset.foit, cls.asset.art_size
        cls.presets = {n: cp.compile_preset(cls.reader, GAME, cp.load_preset(ROOT / f"presets/annie/{n}.preset.json"))[0]
                       for n in ("free-star-cancel", *REVERTS, "meteor-strike-freeze")}
        cls.data = cls.staged("free-star-cancel")
        cls.spans = {tag: sa.table_spans(cls.reader, blob, cls.size) for tag, blob in
                     (("stock", cls.stock), ("new", cls.data))}
        cls.parts = {tag: frame_scripts.catalog(cls.reader, blob, cls.size) for tag, blob in
                     (("stock", cls.stock), ("new", cls.data))}

    @classmethod
    def staged(cls, *names):
        patch = {"version": 1, "foitSha256": cls.asset.sha256, "edits": [],
                 "stateAppends": [a for n in names for a in cls.presets[n]["stateAppends"]]}
        return bytes(stage_stun.stage(cls.reader, cls.stock, cls.size, patch))

    def state(self, name, tag="new"):
        return next(s for s in self.spans[tag][()]["states"] if s["name"] == name)

    def frames(self, name, tag="new"):
        blob = self.data if tag == "new" else self.stock
        return [sa.parse_frame(self.reader, blob, span) for span in self.state(name, tag)["frames"]]

    def first_parts(self, name, tag="new"):
        return [p for p in self.parts[tag] if p["entityPath"] == () and p["state"] == name and p["part"] == 0
                and isinstance(p["frame"], int)]

    def window(self, name):
        """Ticks on which a free cancel can replace the frame, as [tick], and the tick the hit ends on.

        Transitions are tested at the start of a tick, before the frame moves on, and after each instant frame."""
        tick, flag, open_ticks, ended = 0, 0, set(), None
        for part, frame in zip(self.first_parts(name), self.frames(name), strict=True):
            if frame["parts"][0]["hdr"][0] & 8 and part["frame"]:
                ended = tick
            for e in part["expressions"]:
                if e["destination"][0] == FLAG and number(e["destination"]) == WINDOW:
                    flag = number(e["left"])
            length = frame["parts"][0]["dur"]
            if length is None:
                if flag:
                    open_ticks.add(tick)            # tested again right after an instant frame
            else:
                if flag:
                    open_ticks |= {tick + n for n in range(1, length + 1)}
                tick += length
        return sorted(open_ticks), ended

    def test_two_ticks_right_after_the_hit_ends(self):
        for name in MOVES:
            ticks, ended = self.window(name)
            self.assertEqual(ticks, [ended, ended + 1], name)

    def test_moves_keep_their_timing_and_hits(self):
        for name, end in MOVES.items():
            new, stock = self.frames(name), self.frames(name, "stock")
            shown = {}
            for tag, frames in (("new", new), ("stock", stock)):
                shown[tag] = [f["sprites"] for f in frames for _ in range(f["parts"][0]["dur"] or 0)]
            self.assertEqual(shown["new"], shown["stock"], name)
            for tag in (new, stock):
                self.assertEqual(sum(f["parts"][0]["hdr"][0] & 8 != 0 for f in tag[1:]), sum(
                    f["parts"][0]["hdr"][0] & 8 != 0 for f in stock[1:]), name)
            self.assertEqual([p["payload"] for f in new for p in f["parts"] if p["payload"] != b"\0"],
                             [p["payload"] for f in stock for p in f["parts"] if p["payload"] != b"\0"])

    def test_free_inputs_sit_in_front_of_the_stock_ones(self):
        names = [s["name"] for s in self.spans["new"][()]["states"]]
        window = te.split_expressions(sa.expressions([annie_star.E(21, annie_star._flag(41), annie_star.C(0), annie_star.C(0), True)]))[0]
        calm = te.split_expressions(sa.expressions([annie_star.E(18, annie_star.V(52), annie_star.C(0), annie_star.C(0), True)]))[0]
        power = te.split_expressions(sa.expressions([annie_star.E(21, annie_star._flag(25), annie_star.C(0), annie_star.C(0), True)]))[0]
        for name in MOVES:
            records = [self.data[a:b] for a, b in self.state(name)["transitions"]]
            stock = [self.stock[a:b] for a, b in self.state(name, "stock")["transitions"]]
            free = [i for i, r in enumerate(records) if names[int.from_bytes(r[:2], "little")].endswith("_Free")]
            self.assertEqual(len(free), 10)
            self.assertEqual([r for i, r in enumerate(records) if i not in free], stock)
            self.assertTrue(names[int.from_bytes(records[free[-1] + 1][:2], "little")] == "s.StarCancel")
            for i in free:
                ours = te.parse_condition(self.reader, records[i], 2)
                theirs = te.parse_condition(self.reader, records[i + 10], 2)
                self.assertEqual(ours["head"], theirs["head"])
                for a, b in zip(ours["steps"], theirs["steps"], strict=True):
                    self.assertEqual((a["directions"], a["buttons"], a["flags"]), (b["directions"], b["buttons"], b["flags"]))
                tests = [t for s in ours["steps"] if s["tests"] for t in te.split_expressions(s["tests"])]
                other = [t for s in theirs["steps"] if s["tests"] for t in te.split_expressions(s["tests"])]
                self.assertEqual([t for t in tests if t not in (window, calm)], [t for t in other if t != power])
                self.assertTrue(window in tests and calm in tests and power not in tests)

    def test_free_states_leave_star_power_alone(self):
        for name in ("s.StarCancel", "j.StarCancel"):
            writes = {}
            for tag, state in (("stock", name), ("new", name + "_Free")):
                writes[tag] = [(e["opcode"], e["left"], e["right"], e["destination"]) for p in self.parts[tag]
                               if p["entityPath"] == () and p["state"] == state for e in p["expressions"]]
            gone = [w for w in writes["stock"] if w not in writes["new"]]
            self.assertEqual(sorted((d[0], number(d) if d[0] == 32 else d[1]) for *_, d in gone), [(1, 100), (32, 25)])

    def test_window_flag_is_unused_in_stock(self):
        def flags(expressions):
            return {number(e[k]) for e in expressions for k in ("left", "right", "destination") if e[k][0] in (32, 40)}
        for part in self.parts["stock"]:
            self.assertNotIn(WINDOW, flags(part["expressions"]))
            for step in (part["condition"] or {}).get("steps", []):
                self.assertNotIn(WINDOW, flags(step["tests"]))

    def test_every_other_state_is_stock(self):
        self.assertEqual(self.spans["stock"].keys(), self.spans["new"].keys())
        changed = set()
        for path, table in self.spans["stock"].items():
            for a, b in zip(table["states"], self.spans["new"][path]["states"]):
                if self.stock[a["start"]:a["end"]] != self.data[b["start"]:b["end"]]:
                    changed.add(a["name"])
        self.assertEqual(changed, set(MOVES))
        self.assertEqual([s["name"] for s in self.spans["new"][()]["states"][-2:]], ["s.StarCancel_Free", "j.StarCancel_Free"])

    def test_order_with_the_reverts_does_not_matter(self):
        self.assertEqual(self.staged("free-star-cancel", "meteor-strike-freeze", *REVERTS),
                         self.staged(*REVERTS, "meteor-strike-freeze", "free-star-cancel"))


if __name__ == "__main__":
    unittest.main()
