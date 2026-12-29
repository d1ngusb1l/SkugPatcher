"""Offline checks of Ms. Fortune's full Cat Scratch assists, read back from staged data."""
import os
from pathlib import Path
import struct
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "patcher"), str(ROOT / "tools")]
import compile_preset as cp
import foit
import fortune_assist as fa
import patch_edits
import stage_stun

GAME = Path(os.environ.get("SKUG_GAME", ROOT.parent / "runtime/fresh-install"))
LP, MP, HP, LK, KK, PP = 0, 1, 2, 3, 8, 9
STICK = {0: {6}, 1: {3}, 2: {2}, 3: {1}, 4: {4}, 5: {7}, 6: {8}, 7: {9}, 8: {5}, 9: set(range(1, 10))}
FULL = {"L": "s.RekkaBranch_Fast_Full", "M": "s.RekkaBranch_Slow_Full", "H": "s.RekkaBranch_VerySlow_Full"}
PAIRS = {(LP, MP): "L", (LP, HP): "M", (MP, HP): "H"}
CHOICE_COUNT = 50


def matches(condition, down, stick, motion):
    """Whether an input just now fits: buttons going down, the stick, and the directions before it, oldest first."""
    last, *before = condition["steps"]
    wanted = [s["directions"][0] for s in reversed(before)]
    if any(s["buttons"] != [10] * 15 for s in before):
        return False
    if len(before) == 3 and condition["flags"] == 0:        # the motion was done before the press
        if wanted != list(motion):
            return False
    elif len(before) == 2:                                  # the press comes with its last direction
        if wanted != list(motion[:-1]) or stick not in STICK[motion[-1]] if motion else True:
            return False
    elif before:
        return False
    fits = any(stick in STICK[d] for d in last["directions"] if d in STICK)
    if last["flags"] & 1:
        fits = not fits
    pressed = set(down)
    pressed |= {KK} if len(pressed & {3, 4, 5}) > 1 else set()
    pressed |= {PP} if len(pressed & {0, 1, 2}) > 1 else set()
    pressed |= {6} if pressed & {3, 4, 5} else set()
    pressed |= {7} if pressed & {0, 1, 2} else set()
    return fits and all({0: b in pressed, 2: b in pressed, 4: b not in pressed, 10: True}[code]
                        for b, code in enumerate(last["buttons"]))


class FortuneAssist(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not (GAME / "data01").is_dir():
            raise unittest.SkipTest("requires stock game data")
        cls.reader = cp.load_reader(cp.default_reader())
        cls.asset = cp.Asset(cls.reader, GAME, "msfortune")
        cls.presets = {n: cp.compile_preset(cls.reader, GAME, cp.load_preset(ROOT / f"presets/msfortune/{n}.preset.json"))[0]
                       for n in ("full-cat-scratch-assists", "cat-scratch-meter", "jlk-rework")}
        cls.stock, cls.new = foit.Foit(cls.asset.foit), foit.Foit(cls.staged("full-cat-scratch-assists"))

    @classmethod
    def staged(cls, *names):
        patch = {"version": 1, "foitSha256": cls.asset.sha256, "edits": []}
        for name in names:
            for key, value in cls.presets[name].items():
                if isinstance(value, list):
                    patch.setdefault(key, []).extend(value)
        return bytes(stage_stun.stage(cls.reader, cls.asset.foit, cls.asset.art_size, patch))

    def state(self, data, name):
        return foit.find_state(data, name)[1]

    def exits(self, data, name):
        names = [s["name"] for s in data.root["states"]]
        return [(names[target], condition) for target, condition in self.state(data, name)["exits"]]

    def chosen(self, data, *held, stick=6, motion=()):
        entries = self.exits(data, "Assist_Called_DoAction")
        return next((t for t, c in entries if matches(c, held, stick, motion)), None)

    def test_stock_places_stay(self):
        old, new = (self.exits(d, "Assist_Called_DoAction") for d in (self.stock, self.new))
        self.assertEqual((len(old), len(new)), (43, CHOICE_COUNT))
        self.assertEqual([t for t, _ in new[:43]], [t for t, _ in old])
        self.assertEqual([t for t, _ in new[43:]], [FULL[k] for k in "LLMMHH"] + ["DashFwd"])

    def test_two_punches_after_236(self):
        for pair, speed in PAIRS.items():
            for stick in (6, 5):        # still forward, or already let go
                self.assertEqual(self.chosen(self.new, *pair, stick=stick, motion=(2, 1, 0)), FULL[speed])
            self.assertEqual(self.chosen(self.stock, *pair, motion=(2, 1, 0)), "DashFwd")

    def test_everything_else_picks_what_it_did(self):
        motions = (), (2, 1, 0), (2, 3, 4), (0, 2, 1)
        for held in ((LP,), (MP,), (HP,), (LP, MP), (LP, HP), (MP, HP), (LP, MP, HP), (LK,), (LK, 4), (LP, LK)):
            for motion in motions:
                for stick in range(1, 10):
                    old = self.chosen(self.stock, *held, stick=stick, motion=motion)
                    new = self.chosen(self.new, *held, stick=stick, motion=motion)
                    if held in PAIRS and motion == (2, 1, 0) and old == "DashFwd":
                        old = FULL[PAIRS[held]]
                    self.assertEqual(new, old, (held, motion, stick))

    def test_select_screen_holds_the_same_list(self):
        data, r = self.new.data, foit.Reader(self.new.data, 13)
        listed = [(r.text(), foit.read_condition(r), r.skip(3), r.skip(2 * r.u(2)))[:2] for _ in range(r.u(2))]
        self.assertLess(r.pos, struct.unpack_from("<I", data)[0])
        keys = lambda c: [(s["directions"], s["buttons"]) for s in c["steps"]]
        self.assertEqual([keys(c) for _, c in listed], [keys(c) for _, c in self.exits(self.new, "Assist_Called_DoAction")])
        self.assertEqual({name for name, _ in listed[43:49]}, {"Fortune_CatScratch"})

    def flag_after(self, state):
        writes = [foit.describe(x) for f in self.state(self.new, state)["frames"] for p in f["parts"] for x in p["script"]]
        return [w for w in writes if "FLAG40" in w]

    def test_flag(self):
        for speed in ("Fast", "Slow", "VerySlow"):
            self.assertEqual(self.flag_after(f"s.RekkaBranch_{speed}"), ["FLAG40 = 0"])
            self.assertEqual(self.flag_after(f"s.RekkaBranch_{speed}_Full"), ["FLAG40 = 1"])
            self.assertEqual(self.exits(self.new, f"s.RekkaBranch_{speed}_Full")[-1][0],
                             "Rekka3Fast" if speed == "Fast" else "Rekka3Slow")     # without her head
        users = {s["name"] for s in self.stock.root["states"] for f in s["frames"] for p in f["parts"] for x in p["script"]
                 if any("FLAG40" in foit.operand(o) for o in x[2:])}
        self.assertFalse(users)
        # Nothing but the first states, which set or clear the flag, leads into the swipes.
        for speed in ("Fast", "Slow", "VerySlow"):
            first = f"s.Rekka1{speed}"
            names = [s["name"] for s in self.new.root["states"]]
            into = {s["name"] for s in self.new.root["states"] if names[s["next"]] == first or first in [names[t] for t, _ in s["exits"]]}
            self.assertEqual(into, {f"s.RekkaBranch_{speed}", f"s.RekkaBranch_{speed}_Full"})

    def test_swipes_go_on_by_themselves(self):
        for speed in ("Fast", "Slow", "VerySlow"):
            for name, following in ((f"s.Rekka1{speed}", f"Rekka2{speed}"), (f"Rekka2{speed}", f"Rekka3{speed}")):
                old, new = self.exits(self.stock, name), self.exits(self.new, name)
                at = next(i for i, (t, _) in enumerate(old) if t == following)
                same = lambda rows: [(t, foit.condition_text(c)) for t, c in rows]
                self.assertEqual(same(new[:at] + new[at + 2:]), same(old))
                self.assertEqual([t for t, _ in new[at:at + 2]], [following] * 2)
                self.assertEqual([foit.condition_text(c) for _, c in new[at:at + 2]], [
                    "ONGROUND != 0 and FLAG0 != 0 and FLAG40 != 0   [window 1, buffer 0]",
                    "ONGROUND != 0 and NUMTOUCHES > 0 and CANCELOK != 0 and FLAG40 != 0   [window 1, buffer 0]"])

    def test_hits_are_stock(self):
        """The full versions do the damage of the same swipes done by hand."""
        def hits(data):
            return [(state["name"], label, {k: foit.hit_value(data.data, part["hit"], k) for k in foit.HIT},
                     {slot: [foit.describe(x) for x in script] for slot, script in part["hit"]["scripts"].items()})
                    for _, state, label, _, part in foit.all_hits(data)]
        self.assertEqual(hits(self.new), hits(self.stock))

    def test_with_the_other_changes(self):
        joined = foit.Foit(self.staged("cat-scratch-meter", "jlk-rework", "full-cat-scratch-assists"))
        self.assertEqual(len(self.exits(joined, "Assist_Called_DoAction")), CHOICE_COUNT)
        hit = self.state(joined, "Rekka3VerySlow")["frames"][10]["parts"][0]["hit"]
        self.assertEqual(foit.hit_value(joined.data, hit, "meter"), 5)

    def test_stays_a_small_change(self):
        """The new choices look like their neighbours; short matches would lose the place and store most of the file."""
        listed = patch_edits.edits(self.stock.data, self.new.data, patch_edits.LONG_BLOCK)
        self.assertEqual(patch_edits.combine(self.stock.data, [patch_edits.Change(listed, {}, [])]), self.new.data)
        self.assertLess(sum(len(data) for *_, data in listed), 12000)


if __name__ == "__main__":
    unittest.main()
