"""Offline checks of Lady of Slaughter's wallbounce after a taunt, read back from staged data."""
import unittest

from test_painwheel_and_jet import GAME, Staged, accepts, flag, holds, run
import state_append as sa
import transition_edits as te

STATE, FRAME, HP = "Sek_SuperLunge_End", 11, 2
TAUNT = flag(23)
SPENT = (160, TAUNT[1])
BLOCKED, FREEZE, PHYSICS, REACTION, X, Y = ((1, n) for n in (7, 52, 59, 93, 158, 159))


@unittest.skipUnless((GAME / "data01/characters-foits.gfs").exists(), "stock game required")
class Slaughter(Staged):
    def setUp(self):
        self.staged = self.stage("eliza", "lady-of-slaughter-taunt")
        reader, asset, data, _ = self.staged
        self.stock = reader, asset, asset.foit, self.table(reader, asset, asset.foit)
        self.old, = self.frame(self.stock, STATE, FRAME)
        self.first, self.new = self.frame(self.staged, STATE, FRAME)

    def scripts(self, payload):
        reader = self.staged[0]
        cursor, out = reader.Cursor(payload, 30), []
        for _ in range(2):
            start = cursor.pos
            reader.skip_expression(cursor)
            out.append(payload[start:cursor.pos])
        return out, payload[cursor.pos:]

    def test_only_the_new_part_differs(self):
        self.assertEqual(self.first, self.old)
        reader, asset, data, _ = self.staged
        before, after = (sa.table_spans(reader, d, asset.art_size) for d in (asset.foit, data))
        self.assertEqual(list(before), list(after))
        for path, table in before.items():
            for a, b in zip(table["states"], after[path]["states"], strict=True):
                if path or a["name"] != STATE:
                    self.assertEqual(asset.foit[a["start"]:a["end"]], data[b["start"]:b["end"]])
                    continue
                self.assertEqual(asset.foit[a["tick"][0]:a["end"]], data[b["tick"][0]:b["end"]])
                for i, (x, y) in enumerate(zip(a["frames"], b["frames"], strict=True)):
                    if i != FRAME:
                        self.assertEqual(asset.foit[slice(*x)], data[slice(*y)])

    def test_condition(self):
        condition = te.parse_condition(self.staged[0], self.new["cond"], 0)
        step, = condition["steps"]
        self.assertEqual((condition["flags"], step["directions"][0]), (0, 9))
        self.assertEqual({i for i, code in enumerate(step["buttons"]) if code != 10}, {HP})
        for hp in (0, 1, 3, 4):                           # down now, let go now, held, up
            for taunted in (0, 1):
                fires = accepts(step["buttons"][HP], hp) and holds(step["tests"], {TAUNT: taunted})
                self.assertEqual(fires, hp == 4 and taunted == 1, (hp, taunted))

    def test_hit(self):
        ours, rest = self.scripts(self.new["payload"])
        stock, _ = self.scripts(self.old["payload"])
        theirs, _ = self.scripts(self.frame(self.stock, "j.Sek_Cartouche_ForReal", 9)[0]["payload"])
        self.assertEqual((self.new["payload"][0], rest), (1, b""))
        self.assertEqual(self.new["payload"][1:28], self.old["payload"][1:28])       # damage, scaling, freeze, guard
        # Compare as the game leaves things, with the operations run() does not model taken from both sides.
        simple = lambda blob: sa.join_expressions(*[r for r in sa.split_records(blob) if r[4] in (1, 14, 15)])
        for slot, (new, old, air) in enumerate(zip(ours, stock, theirs)):
            self.assertTrue(sa.split_records(new)[:len(sa.split_records(old)) - 1] == sa.split_records(old)[:-1])
            start = {SPENT: 1}
            hit, hp = run(simple(new), start), run(simple(air), start)
            self.assertEqual([hit[v] for v in (PHYSICS, REACTION, X, Y)], [hp[v] for v in (PHYSICS, REACTION, X, Y)])
            self.assertEqual([hit[v] for v in (REACTION, X, Y, SPENT)], [8, -38, (32, 34)[slot], 0])
            self.assertEqual((hit[FREEZE], run(simple(old), start)[FREEZE]), (45, 25))
            start = {SPENT: 1, BLOCKED: 1}
            self.assertEqual(run(simple(new), start), run(simple(old), start))

    def test_taunt_flag(self):
        """The flag is the one her taunt sets and Scarlet Ladies needs and spends."""
        taunt = [run(p["expr"], {}).get(TAUNT) for i in range(len(self.stock[3]["s.Taunt"]["frames"]))
                 for p in self.frame(self.stock, "s.Taunt", i) if p["expr"] and TAUNT in run(p["expr"], {})]
        self.assertEqual(taunt, [1])
        spent = run(self.frame(self.stock, "s.SekhVampireSuper_From_Eliza", 3)[0]["expr"], {TAUNT: 1})
        self.assertEqual(spent[TAUNT], 0)


if __name__ == "__main__":
    unittest.main()
