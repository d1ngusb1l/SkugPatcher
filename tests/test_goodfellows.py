"""Compare a staged Goodfellows candidate with its installed baseline."""
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "patcher"))
import compile_preset as cp
import state_append as sa
import transition_edits as te
from scalpel_followup import flag


@unittest.skipUnless(os.getenv("SKUG_GOODFELLOWS"), "requires a staged runner")
class Goodfellows(unittest.TestCase):
    def test_candidate(self):
        game = Path(os.environ["SKUG_GOODFELLOWS"])
        reader = cp.load_reader(cp.default_reader())
        before = cp.Asset(reader, game.parent / "skug-inbox-chair", "peacock")
        after = cp.Asset(reader, game, "peacock")

        import goodfellows
        self.verify(reader, before, after, goodfellows.parameters({}))

    def verify(self, reader, before, after, config):
        offsets = (config["first"], -config["first"], config["second"], -config["second"])
        inset = config["inset"]
        cost_units = 100 * config["bars"]
        def bodies(asset):
            tables = sa.table_spans(reader, asset.foit, asset.art_size)
            return {(path, s["name"]): asset.foit[s["start"]:s["end"]]
                    for path, table in tables.items() for s in table["states"]}

        a, b = bodies(before), bodies(after)
        self.assertEqual(a.keys(), b.keys())
        lenny = ((52, "Lenny"),)
        self.assertEqual({k for k in a if a[k] != b[k]},
                         {((), "Beatdown_End"), (lenny, "StartState"), (lenny, "Idle"),
                          (lenny, "Boom"), (((57, "PeacockLv3Bomb"),), "Explode")})
        placements = [p for p in after.parts if p["entityPath"] == lenny
                      and any(e["destination"] == (1, 160) for e in p["expressions"])]
        self.assertEqual(len(placements), 4)
        for i, p in enumerate(placements):
            self.assertEqual((p["state"], p["frame"]), ("StartState", 0))
            tag, side = p["condition"]["steps"][0]["tests"]
            self.assertEqual(tag["left"], tuple(flag(58+i//2)))
            if i % 2 == 0:
                self.assertEqual((side["opcode"], side["left"], side["destination"]),
                                 (18, (9, 56), (0, cp.bits(1))))
                self.assertEqual(p["expressions"][-1]["destination"], tuple(flag(84)))
            else:
                self.assertEqual((side["opcode"], side["left"], side["destination"]),
                                 (18, tuple(flag(84)), (0, 0)))
            move = p["expressions"][0]
            self.assertEqual((move["opcode"], move["left"], move["right"]),
                             (2, (17, 160), (0, cp.bits(offsets[i]))))
            for target in (50, 300, 1750, 3400, 3700):
                values = {(17, 160): target}
                for e in p["expressions"][:3]:
                    self.assertEqual(e["destination"], (1, 160))
                    kind, value = e["right"]
                    rhs = values[e["right"]] if kind else cp.frame_scripts._float(value)
                    op = {2: float.__add__, 3: float.__sub__, 11: max, 12: min}[e["opcode"]]
                    values[1, 160] = op(float(values[e["left"]]), rhs)
                x = target + offsets[i]
                self.assertEqual(values[1, 160], max(inset, min(3750-inset, x)))
        turn, = [p for p in after.parts if p["entityPath"] == lenny and p["state"] == "StartState"
                 and p["frame"] == 1 and p["part"]]
        self.assertEqual([e["left"] for e in turn["condition"]["steps"][0]["tests"]],
                         [tuple(flag(60)), tuple(flag(84))])
        self.assertEqual(turn["expressions"][0]["destination"], (1, 56))
        self.assertEqual(turn["expressions"][0]["left"], (0, cp.bits(-1)))
        tables = sa.table_spans(reader, after.foit, after.art_size)
        for state in tables[lenny]["states"][:2]:
            edges = state["transitions"]
            self.assertEqual(len(edges), 5)
            for i, (start, stop) in enumerate(edges[:2]):
                self.assertEqual(after.foit[start:start+2], bytes([4, 0]))
                cond = te.parse_condition(reader, after.foit, start+2)
                self.assertEqual(cond["end"], stop)
                self.assertEqual(cond["steps"][0]["tests"], sa.expressions([
                    cp._test(flag(58+i), 18, 1), cp._test(flag(60), 18, 0),
                    cp._test(flag(56+i, 40), 18, 1)]))
        for name, frame, signal in (("Explode", 3, 56), ("Boom", 5, 57)):
            relay, = [p for p in after.parts if p["state"] == name and p["frame"] == frame
                      and any(e["destination"] == tuple(flag(signal, 40)) for e in p["expressions"])]
            if name == "Boom":
                self.assertEqual(relay["condition"]["steps"][0]["tests"][0]["left"], tuple(flag(58)))
        end = after.state("Beatdown_End")
        self.assertEqual(after.part(end, 3)["expressions"][-1]["destination"], tuple(flag(84)))
        spawns = []
        sprites, offset = reader.frame_table(after.foit, after.art_size)
        reader.read_move_table(reader.Cursor(after.foit, offset), len(after.foit), len(sprites),
                               True, hit_catalog=[], spawn_catalog=spawns)
        drops = [s for s in spawns if not s["entityPath"] and s["state"] == "Beatdown_End"
                 and s["childSelector"] == 52]
        self.assertEqual(len(drops), 3 * config["drops"])
        for i, drop in enumerate(drops):
            self.assertIsNone(drop["frame"])
            p = after.part(end, None, drop["part"])
            step, = p["condition"]["steps"]
            pair = tuple(j for j, value in enumerate(step["buttons"]) if value == 0)
            self.assertEqual(pair, ((0, 1), (0, 2), (1, 2))[i % 3])
            self.assertEqual([(e["left"], e["opcode"], e["destination"]) for e in step["tests"]],
                [(tuple(flag(84)), 18, (0, cp.bits(1))), ((1, 72), 18, (0, 0)),
                 ((1, 66), 19, (0, cp.bits(cost_units))), (tuple(flag(80)), 18, (0, cp.bits(i // 3))),
                 (tuple(flag(81)), 18, (0, 0)), (tuple(flag(82)), 18, (0, 0))])
            lock, used, cost = p["expressions"]
            self.assertEqual(lock["destination"], tuple(flag(82)))
            self.assertEqual(used["destination"], tuple(flag(80 + i // 3)))
            self.assertEqual((cost["opcode"], cost["right"], cost["destination"]),
                             (3, (0, cp.bits(cost_units)), (25, 66)))
            self.assertEqual(drop["script"][0]["destination"], (1, 56))
            self.assertEqual(drop["script"][3]["left"], (0, cp.bits(config["speed"])))
            self.assertEqual(drop["script"][-1]["destination"], tuple(flag(58+i//3)))


if __name__ == "__main__":
    unittest.main()
