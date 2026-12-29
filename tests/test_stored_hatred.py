"""Offline checks of Painwheel's stored hatred lightning: only her lightning object differs from stock."""
import os
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "patcher"), str(ROOT / "tools")]
import compile_preset as cp
import foit
import stage_stun
import state_append as sa
import stored_hatred as sh

GAME = Path(os.environ.get("SKUG_GAME", ROOT.parent / "runtime/fresh-install"))
CHILD = (0,)


class StoredHatred(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not (GAME / "data01").is_dir():
            raise unittest.SkipTest("requires stock game data")
        reader = cp.load_reader(cp.default_reader())
        asset = cp.Asset(reader, GAME, "painwheel")
        cls.asset, cls.preset = asset, cp.load_preset(ROOT / "presets/painwheel/stored-hatred.preset.json")
        patch = cp.compile_preset(reader, GAME, cls.preset)[0]
        cls.stock, cls.new = bytes(asset.foit), bytes(stage_stun.stage(reader, asset.foit, asset.art_size, patch))
        cls.tables = [sa.table_spans(reader, blob, asset.art_size) for blob in (cls.stock, cls.new)]
        cls.new_path = next(path for path in cls.tables[1] if path not in cls.tables[0])
        cls.old_child = foit.Foit(cls.stock).table(CHILD)["states"]
        cls.child = foit.Foit(cls.new).table((cls.new_path[0][0],))["states"]
        cls.stored = cls.child[sh.STORED]

    def exits(self, state):
        return [(target, foit.condition_text(condition)) for target, condition in state["exits"]]

    def test_everything_else_is_unchanged(self):
        old, new = self.tables
        self.assertEqual([*old, self.new_path], sorted(new, key=lambda path: path == self.new_path))
        self.assertEqual(self.new_path, ((len(old) - 1, sh.CHILD),))
        changed = [(path, s["name"]) for path, table in old.items() for s, t in zip(table["states"], new[path]["states"])
                   if self.stock[s["start"]:s["end"]] != self.new[t["start"]:t["end"]]]
        self.assertEqual(changed, [((), sh.SPAWNER)])
        self.assertEqual([s["name"] for s in self.child], list(sh.NEW_STATES))
        self.assertLess(len(self.new) - len(self.stock), 2000)

    def test_made_once_next_to_the_stock_one(self):
        def spawns(blob):
            (state,) = [s for s in foit.Foit(blob).table(())["states"] if s["name"] == sh.SPAWNER]
            return [{**spawn, "offset": 0, "script": [foit.describe(item) for item in spawn["script"]]}
                    for frame in state["frames"] for part in frame["parts"] for spawn in part["spawns"]]
        old, new = spawns(self.stock), spawns(self.new)
        self.assertEqual(new[:-1], old)
        like = next(spawn for spawn in old if spawn["child"] == sh.LIGHTNING)
        self.assertEqual(new[-1], {**like, "child": self.new_path[0][0]})

    def test_shows_only_with_stored_damage_and_no_charge(self):
        exits = self.exits(self.child[sh.HIDDEN])
        self.assertEqual({target for target, _ in exits}, {sh.STORED})
        ready = ["owner.EXTRADAMAGE > 0", "owner.LIFEBAR > 0", "owner.XSCALE > 0", "owner.ALPHA > 0",
                 "owner lacks tag 'OffscreenIdle'"]
        self.assertEqual([text.split("   [")[0].split(" and ") for _, text in exits],
                         [[*ready, "owner lacks tag 'bd77caf5'"],
                          [*ready, "owner has tag 'bd77caf5'", "owner.ARMORHITS < 0"]])

    def test_goes_out_for_the_stock_lightning_and_when_any_of_them_ends(self):
        ((_, charge),) = self.exits(self.old_child[sh.HIDDEN])
        out = self.exits(self.stored)
        self.assertEqual({target for target, _ in out}, {sh.HIDDEN})
        self.assertEqual(out[0][1], charge)
        self.assertEqual([text.split("   [")[0] for _, text in out[1:]],
                         ["owner.EXTRADAMAGE <= 0", "owner.LIFEBAR <= 0", "owner.XSCALE <= 0", "owner.ALPHA <= 0",
                          "owner has tag 'OffscreenIdle'"])

    def test_stays_after_its_first_state(self):
        self.assertEqual([s["next"] for s in self.child], [sh.HIDDEN, sh.STORED])
        self.assertEqual(self.old_child[sh.HIDDEN]["next"], sh.HIDDEN)
        spans = [next(t["states"][sh.HIDDEN] for path, t in table.items() if len(path) == 1 and path[0][0] == index)["frames"]
                 for table, index in zip(self.tables, (sh.LIGHTNING, self.new_path[0][0]))]
        self.assertEqual(*([blob[a:b] for a, b in frames] for blob, frames in zip((self.stock, self.new), spans)))

    def test_same_flicker_with_pauses_and_no_sound_or_hit(self):
        self.assertEqual(self.stored["next"], sh.STORED)
        stock = [f["sprites"] for f in self.old_child[sh.CHARGING]["frames"][1:9:sh.TICKS]]
        empty = self.old_child[sh.HIDDEN]["frames"][1]["sprites"]
        shown = [(f["sprites"], *(p["duration"][1] for p in f["parts"])) for f in self.stored["frames"]]
        self.assertEqual(shown, [frame for pause in self.preset["pauses"]
                                 for frame in [*((sprites, sh.TICKS) for sprites in stock), (empty, pause)]])
        for frame in self.stored["frames"]:
            (part,) = frame["parts"]
            self.assertFalse(part["hit"] or part["spawns"] or part["sounds"])

    def test_wrong_pauses_are_refused(self):
        for pauses in ([], [0], [601], [1.5], 80):
            with self.assertRaises(cp.PresetError):
                sh.compile_stored(self.asset, {**self.preset, "pauses": pauses})

    def test_writes_only_its_own_facing_and_size(self):
        lines = [[foit.describe(item) for item in script]
                 for script in (self.stored["entry"], *(p["script"] for f in self.stored["frames"] for p in f["parts"]))]
        picture, pause = ["XSCALE = 1", "FACINGDIR = owner.FACINGDIR"], ["XSCALE = 0"]
        self.assertEqual(lines, [["XSCALE = 1"], *([*[picture] * len(sh.PICTURES), pause] * len(self.preset["pauses"]))])
        self.assertFalse(self.stored["tick"])

    def test_other_game_data_is_refused(self):
        with self.assertRaises(cp.PresetError):
            sh.compile_stored(self.asset, {**self.preset, "foitSha256": "0"})


if __name__ == "__main__":
    unittest.main()
