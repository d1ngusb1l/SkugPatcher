"""Offline checks of Eliza's summon ids and the armor of Umbrella's slide: nothing else differs from stock."""
import os
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "patcher"), str(ROOT / "tools")]
import compile_preset as cp
import foit
import move_ids
import slurp_armor as slide
import stage_stun
import state_append as sa

GAME = Path(os.environ.get("SKUG_GAME", ROOT.parent / "runtime/fresh-install"))


class Changed(unittest.TestCase):
    fighter = preset = None

    @classmethod
    def setUpClass(cls):
        if cls.fighter is None or not (GAME / "data01").is_dir():
            raise unittest.SkipTest("requires stock game data")
        reader = cp.load_reader(cp.default_reader())
        cls.asset = asset = cp.Asset(reader, GAME, cls.fighter)
        cls.config = cp.load_preset(ROOT / f"presets/{cls.fighter}/{cls.preset}.preset.json")
        patch = cp.compile_preset(reader, GAME, cls.config)[0]
        cls.stock, cls.new = bytes(asset.foit), bytes(stage_stun.stage(reader, asset.foit, asset.art_size, patch))
        cls.old, cls.now = ({s["name"]: s for s in foit.Foit(blob).root["states"]} for blob in (cls.stock, cls.new))

    def changed(self):
        old, new = (sa.table_spans(self.asset.reader, blob, self.asset.art_size) for blob in (self.stock, self.new))
        self.assertEqual(old.keys(), new.keys())
        return [a["name"] for path in old for a, b in zip(old[path]["states"], new[path]["states"], strict=True)
                if self.stock[a["start"]:a["end"]] != self.new[b["start"]:b["end"]]]


class SummonIds(Changed):
    fighter, preset = "eliza", "summon-ips"

    def test_the_three_strengths_no_longer_share_an_id(self):
        names = [f"s.ServantSummon_{strength}" for strength in "LMH"]
        self.assertEqual(len({self.old[name]["move"][1] for name in names}), 1)
        self.assertEqual(len({self.now[name]["move"][1] for name in names}), 3)

    def test_only_eight_bytes_differ(self):
        self.assertEqual(self.changed(), ["s.ServantSummon_M", "s.ServantSummon_H"])
        self.assertEqual(len(self.stock), len(self.new))
        self.assertLessEqual(sum(a != b for a, b in zip(self.stock, self.new)), 8)

    def test_an_id_that_is_taken_or_changed_is_refused(self):
        for ids in ({"stock": "ServantSummon", "value": "ServantSummon"}, {"stock": "Other", "value": "New"}):
            with self.assertRaises(ValueError):
                move_ids.apply(self.asset.reader, self.stock, self.asset.art_size, {"ids": {"s.ServantSummon_M": ids}})


class SlideArmor(Changed):
    fighter, preset = "umbrella", "slurp-armor"

    def armor(self, part):
        return [foit.describe(item) for item in part["script"] if foit.describe(item).startswith("ARMORHITS")]

    def test_only_the_slide_changes(self):
        self.assertEqual(self.changed(), [slide.SLIDE, slide.LOOP, slide.RECOVERY])

    def test_armor_from_the_fifth_tick_through_the_second_active_one(self):
        frames = self.now[slide.SLIDE]["frames"]
        lines = {n: self.armor(part) for n, frame in enumerate(frames) for part in frame["parts"] if self.armor(part)}
        self.assertEqual(lines, {0: ["ARMORHITS = 0"], 5: ["ARMORHITS = (SLOT3 == 4)"]})
        before = [frame["parts"][0]["duration"] for frame in frames[:5]]
        self.assertEqual(sum(duration[1] for duration in before if duration), 4)
        self.assertEqual([n for n, frame in enumerate(frames) if any(p["hit"] for p in frame["parts"])][0], 13)
        ticks = lambda state: [frame["parts"][0]["duration"] and frame["parts"][0]["duration"][1] for frame in state["frames"]]
        self.assertEqual(ticks(self.now[slide.SLIDE])[13:], [None, 1])
        self.assertEqual(ticks(self.now[slide.LOOP])[:4], [None, 2, None, 2])
        self.assertEqual(sum(filter(None, ticks(self.now[slide.LOOP]))), sum(filter(None, ticks(self.old[slide.LOOP]))))
        self.assertEqual([self.armor(frame["parts"][0]) for frame in self.now[slide.LOOP]["frames"][:4]], [[], [], ["ARMORHITS = 0"], []])

    def test_a_trade_cannot_skip_the_armor(self):
        """The exit after a hit of her own would drop a hit taken on the same tick, which a replay showed."""
        def exits(states):
            names = list(states)
            return [foit.condition_text(condition) for target, condition in states[slide.LOOP]["exits"] if names[target] == slide.RECOVERY]
        old, new = exits(self.old), exits(self.now)
        self.assertEqual([("NUMTOUCHES > 0" in a, "GOTHIT == 0" in b) for a, b in zip(old, new, strict=True)], [(False, False), (True, True)])
        self.assertEqual(self.armor(self.now[slide.RECOVERY]["frames"][0]["parts"][0]), ["ARMORHITS = 0"])

    def test_the_loop_keeps_its_own_script(self):
        lines = lambda parts: [(p["condition"] and foit.condition_text(p["condition"]), [foit.describe(i) for i in p["script"]]) for p in parts]
        self.assertEqual(lines(self.now[slide.LOOP]["tick"][2:]), lines(self.old[slide.LOOP]["tick"]))

    def test_every_frame_runs_the_script(self):
        """Without this flag on a frame the armor takes every hit for free, as a replay showed."""
        state = next(s for s in sa.table_spans(self.asset.reader, self.new, self.asset.art_size)[()]["states"] if s["name"] == slide.SLIDE)
        self.assertEqual({sa.parse_frame(self.asset.reader, self.new, frame)["parts"][0]["hdr"][1] for frame in state["frames"]}, {12})

    def test_it_has_the_tag_of_armored_moves(self):
        tag, = set(self.now[slide.SLIDE]["tags"]) - set(self.old[slide.SLIDE]["tags"])
        self.assertEqual(foit.hash_text(tag), "HasArmor")
        self.assertIn(tag, self.old["s.HP"]["tags"])

    def test_a_hit_uses_the_armor_up_and_costs_life(self):
        absorb, hit = self.now[slide.SLIDE]["tick"]
        for part in (absorb, hit):
            self.assertIn("GOTHIT != 0 and ARMORHITS > 0", foit.condition_text(part["condition"]))
        lines = [foit.describe(item) for item in hit["script"]]
        self.assertIn("ARMORHITS = ARMORHITS - 1", lines)
        self.assertIn("LIFEBAR = LIFEBAR - DAMAGE", lines)

    def test_other_exits_are_kept(self):
        def exits(blob):
            state = next(s for s in sa.table_spans(self.asset.reader, blob, self.asset.art_size)[()]["states"] if s["name"] == slide.SLIDE)
            return [blob[a:b] for a, b in state["transitions"]]
        old, new = exits(self.stock), exits(self.new)
        self.assertEqual(len(new), len(old) + 4)
        self.assertEqual(new[-20:], old[-20:])


if __name__ == "__main__":
    unittest.main()
