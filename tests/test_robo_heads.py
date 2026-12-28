"""Offline checks of Robo-Fortune's ceiling bounce from the fourth head, read back from staged data."""
import unittest

from test_painwheel_and_jet import GAME, Staged, holds, run
import state_append as sa
import transition_edits as te

FREE = (9, 106)                                  # her head slots left, read by the head
BLOCKED, HINT, REACTION, X, Y, HEIGHT = ((1, n) for n in (7, 91, 93, 158, 159, 161))


@unittest.skipUnless((GAME / "data01/characters-foits.gfs").exists(), "stock game required")
class RoboHeads(Staged):
    def head(self, source, state="Head_Spawn"):
        reader, asset, data = source
        table = next(t for p, t in sa.table_spans(reader, data, asset.art_size).items() if len(p) == 1 and p[0][0] == 2)
        span = next(s for s in table["states"] if s["name"] == state)
        return [sa.parse_frame(reader, data, f) for f in span["frames"]]

    def scripts(self, reader, payload):
        cursor, out = reader.Cursor(payload, 30), []
        for _ in range(2):
            start = cursor.pos
            reader.skip_expression(cursor)
            out.append(payload[start:cursor.pos])
        return out, payload[cursor.pos:]

    def setUp(self):
        self.reader, self.asset, self.data, _ = self.stage("robofortune", "head-ceiling-bounce")
        self.new = self.head((self.reader, self.asset, self.data))
        self.old = self.head((self.reader, self.asset, self.asset.foit))

    def test_only_the_new_part_differs(self):
        self.assertEqual(self.new[1]["parts"][:1], self.old[1]["parts"])
        self.assertEqual(len(self.new[1]["parts"]), 2)
        self.new[1]["parts"].pop()
        self.assertEqual(self.new, self.old)
        # Outside this one frame the file only moves its child offsets.
        before, after = (sa.table_spans(self.reader, d, self.asset.art_size) for d in (self.asset.foit, self.data))
        for path, table in before.items():
            for a, b in zip(table["states"], after[path]["states"]):
                if not (path and path[0][0] == 2 and a["name"] == "Head_Spawn"):
                    self.assertEqual(self.asset.foit[a["start"]:a["end"]], self.data[b["start"]:b["end"]])

    def test_head_count(self):
        condition = te.parse_condition(self.reader, self.new[1]["parts"][1]["cond"], 0)
        self.assertEqual(len(condition["steps"]), 1)
        self.assertEqual(set(condition["steps"][0]["buttons"]), {10})
        self.assertEqual(condition["steps"][0]["directions"][0], 9)
        for out in range(4):
            after = run(self.new[0]["parts"][0]["expr"], {FREE: 4 - out})
            self.assertEqual(holds(condition["steps"][0]["tests"], after), out == 3, out)

    def test_launch_is_dahlias(self):
        reader, dahlia, data, states = self.stage("blackdahlia")
        shot = sa.parse_frame(reader, data, states["s.GunShot_H"]["frames"][12])["parts"][4]["payload"]
        theirs, _ = self.scripts(reader, shot)
        stock, _ = self.scripts(self.reader, self.old[1]["parts"][0]["payload"])
        payload = self.new[1]["parts"][1]["payload"]
        ours, rest = self.scripts(self.reader, payload)
        self.assertEqual(rest, b"")
        self.assertEqual(payload[1:28], self.old[1]["parts"][0]["payload"][1:28])
        name = next(r for r in sa.split_records(theirs[0]) if sa.destination_of(r) == HINT)
        for new, old, shotgun in zip(ours, stock, theirs):
            hint, = [r for r in sa.split_records(new) if sa.destination_of(r) == HINT]
            self.assertEqual((hint[0], hint[5:9]), (name[0], name[5:9]))
            clean, hit = run(new, {HEIGHT: 100}), run(shotgun, {HEIGHT: 100})
            for ref in (REACTION, X, Y, HEIGHT):
                self.assertEqual(clean[ref], hit[ref], ref)
            self.assertEqual(clean[REACTION], 22)
            blocked, was = run(new, {HEIGHT: 100, BLOCKED: 1}), run(old, {HEIGHT: 100, BLOCKED: 1})
            self.assertEqual({k: v for k, v in blocked.items() if v}, {k: v for k, v in was.items() if v})

    def test_every_fighter_reacts(self):
        for _, character in self.reader.PLAYABLE_CHARACTERS:
            staged = self.stage(character)
            for state in ("s.Hit_NoCombometer", "c.Hit_NoCombometer", "j.Hit_NoCombometer"):
                target = next(t for t, steps in self.routes(staged, state) if holds(steps[0]["tests"], {REACTION: 22}))
                self.assertEqual(target, "Hit_CeilingBounce", (character, state))


if __name__ == "__main__":
    unittest.main()
