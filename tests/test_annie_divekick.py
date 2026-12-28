"""Offline checks of Annie's divekick change, read back from staged data."""
import os
from pathlib import Path
import struct
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "patcher"))
import annie_divekick as dive
import compile_preset as cp
import hit_tweaks
import stage_stun
import state_append as sa
import transition_edits as te

GAME = Path(os.environ.get("SKUG_GAME", ROOT.parent / "runtime/fresh-install"))
REVERTS = ("chp-damage", "fhp-damage-step", "clp-damage-hurtbox", "destruction-pillar", "meteor-strike-scaling",
           "crescent-cut", "chk-recovery", "jmp-hitstun", "north-knuckle-hitstop")
OTHERS = *REVERTS, "meteor-strike-freeze", "free-star-cancel", "beam-aim", "star-bar"


class Divekick(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not (GAME / "data01").is_dir():
            raise unittest.SkipTest("requires stock game data")
        cls.reader = cp.load_reader(cp.default_reader())
        cls.asset = cp.Asset(cls.reader, GAME, "annie")
        cls.stock, cls.size = cls.asset.foit, cls.asset.art_size
        cls.presets = {n: cp.compile_preset(cls.reader, GAME, cp.load_preset(ROOT / f"presets/annie/{n}.preset.json"))[0]
                       for n in ("divekick", *OTHERS)}
        cls.data = cls.staged("divekick")

    @classmethod
    def staged(cls, *names):
        patch = {"version": 1, "foitSha256": cls.asset.sha256, "edits": []}
        for name in names:
            for key, value in cls.presets[name].items():
                if isinstance(value, list):
                    patch.setdefault(key, []).extend(value)
        return bytes(stage_stun.stage(cls.reader, cls.stock, cls.size, patch))

    def states(self, blob):
        return sa.table_spans(self.reader, blob, self.size)[()]["states"]

    def state(self, blob, name):
        return next(s for s in self.states(blob) if s["name"] == name)

    def blockstun(self, blob):
        class Asset:
            reader, foit, art_size = self.reader, blob, self.size
        out = {}
        for hit in hit_tweaks._hits(Asset):
            values = [struct.unpack("<f", struct.pack("<I", e["left"][1]))[0]
                      for s in hit["hitScriptData"]["scripts"] for e in s["expressions"]
                      if not e["comparison"] and e["opcode"] == 14 and tuple(e["destination"]) == (1, 53)
                      and tuple(e["right"]) == (1, 7)]
            out[tuple(map(tuple, hit["entityPath"])), hit["state"], hit["frame"], hit["part"]] = values
        return out

    def test_every_divekick_hit_and_nothing_else_gets_three_more(self):
        old, new = self.blockstun(self.stock), self.blockstun(self.data)
        changed = {k[1:]: (old[k], new[k]) for k in old if old[k] != new[k]}
        self.assertEqual(changed, {**{("ReEntry", 11, p): ([17, 17], [20, 20]) for p in range(5)},
                                   ("ReEntry_Land", 0, 1): ([14, 14], [17, 17])})
        self.assertEqual(old.keys(), new.keys())

    def test_only_the_touched_state_changes_size(self):
        for a, b in zip(self.states(self.stock), self.states(self.data), strict=True):
            if a["name"] not in ("ReEntry", "ReEntry_Land", dive.TOUCHED):
                self.assertEqual(self.stock[a["start"]:a["end"]], self.data[b["start"]:b["end"]], a["name"])

    def test_dash_opens_after_four_ticks_and_the_move_keeps_its_length(self):
        frames = {}
        for tag, blob in (("old", self.stock), ("new", self.data)):
            frames[tag] = [sa.parse_frame(self.reader, blob, s) for s in self.state(blob, dive.TOUCHED)["frames"]]
        shown = {k: [f["sprites"] for f in v for _ in range(f["parts"][0]["dur"] or 0)] for k, v in frames.items()}
        self.assertEqual(shown["old"], shown["new"])
        writes = [(sum(f["parts"][0]["dur"] or 0 for f in frames["new"][:i]), f["parts"][0]["dur"])
                  for i, f in enumerate(frames["new"])
                  if any(sa.destination_of(r) == (1, dive.GATE) for r in sa.split_records(f["parts"][0]["expr"] or b""))]
        self.assertEqual(writes, [(0, 1), (4, None)])

    def test_dash_inputs_are_the_stock_ones_behind_the_gate(self):
        names = [s["name"] for s in self.states(self.data)]
        old = [self.stock[a:b] for a, b in self.state(self.stock, dive.TOUCHED)["transitions"]]
        new = [self.data[a:b] for a, b in self.state(self.data, dive.TOUCHED)["transitions"]]
        self.assertEqual(new[:len(old)], old)
        later = [self.stock[a:b] for a, b in self.state(self.stock, dive.RECOVERY)["transitions"]]
        later = [r for r in later if names[int.from_bytes(r[:2], "little")] in dive.DASHES]
        self.assertEqual(len(new) - len(old), 4)
        for ours, theirs in zip(new[len(old):], later, strict=True):
            self.assertEqual(ours[:2], theirs[:2])
            a, b = te.parse_condition(self.reader, ours, 2), te.parse_condition(self.reader, theirs, 2)
            self.assertEqual((a["head"][:2], a["head"][4:]), (b["head"][:2], b["head"][4:]))
            self.assertEqual((a["head"][2], b["head"][2]), (18, 23))
            for x, y in zip(a["steps"], b["steps"], strict=True):
                self.assertEqual([x[k] for k in ("directions", "hold", "flags", "buttons")],
                                 [y[k] for k in ("directions", "hold", "flags", "buttons")])
                if y["tests"]:
                    self.assertEqual(te.split_expressions(x["tests"])[:-1], te.split_expressions(y["tests"]))

    def test_combines_with_every_other_annie_change(self):
        for others in (OTHERS[:-1], OTHERS):
            both = self.staged(*others, "divekick")
            self.assertEqual({k: v for k, v in self.blockstun(both).items() if k[1].startswith("ReEntry")},
                             {k: v for k, v in self.blockstun(self.data).items() if k[1].startswith("ReEntry")})


if __name__ == "__main__":
    unittest.main()
