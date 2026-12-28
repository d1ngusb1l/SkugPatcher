"""Offline integration checks against an isolated staged profile."""

import os
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "patcher"))
import compile_preset as cp
import transition_edits as te


@unittest.skipUnless(os.getenv("SKUG_FOLLOWUP_RUNNER"), "requires staged followup profile")
class Followups(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.game = Path(os.environ["SKUG_FOLLOWUP_RUNNER"])
        cls.reader = cp.load_reader(cp.default_reader())

    def test_chair(self):
        asset = cp.Asset(self.reader, self.game, "beowulf")
        self.assertEqual(asset.sha256[:12], "a6f704e250d2")  # the confirmed build
        window = asset.state("GrabMode_FrogSplash_ReversalWindow")
        self.assertEqual(len(window["transitions"]), 104)
        offset = asset.state("GrabMode_ToStand")["countOffset"] + 2
        self.assertEqual(int.from_bytes(asset.foit[offset:offset+2], "little"), window["stateId"])
        normals = {asset.state(pose + "." + button)["stateId"] for pose in ("s", "c")
                   for button in ("WP", "WK", "MP", "MK", "HP", "HK")}
        for edge in window["transitions"]:
            if edge["target"] not in normals:
                continue
            offset = edge["start"] + 4
            self.assertEqual(asset.foit[offset:offset+2], bytes([15, 0]))
        part, = [p for p in asset.parts if p["state"] == "Chair_Pulled_To_Beowulf_Loop_Special"
                 and p["frame"] is None and p["part"] == 1]
        self.assertNotEqual(part["condition"]["steps"][0]["tests"][0]["destination"], (36, 0x26DCC58C))

    def test_assists_and_airthrow(self):
        asset = cp.Asset(self.reader, self.game, "cerebella")
        stock = cp.Asset(self.reader, self.game.parent / "fresh-install", "cerebella")
        def header(a):
            return a.foit[4:int.from_bytes(a.foit[:4], "little")]
        self.assertEqual(header(asset).count(b"Cerebella_PummelHorse"), 2)
        self.assertEqual(header(asset).replace(bytes([21]) + b"Cerebella_PummelHorse",
                                               bytes([17]) + b"Cerebella_RunStop"), header(stock))
        name = "Assist_Called_DoAction"
        edges = asset.state(name)["transitions"]
        self.assertEqual(len(edges), 76)
        for i, (old, new) in enumerate(zip(stock.state(name)["transitions"], edges)):
            if i in (24, 25):
                self.assertEqual(stock.foit[old["start"]+2:old["end"]], asset.foit[new["start"]+2:new["end"]])
                continue
            self.assertEqual(stock.foit[old["start"]:old["end"]], asset.foit[new["start"]:new["end"]])
        for edge in edges[24:26]:
            self.assertEqual(edge["target"], asset.state("s.InstantRunStop")["stateId"])
            step = te.parse_condition(self.reader, asset.foit, edge["start"] + 2)["steps"][0]
            self.assertEqual([i for i, b in enumerate(step["buttons"]) if b == 0], [0, 3])
        self.assertEqual(asset.state("s.InstantRunStop")["transitions"][4]["target"],
                         asset.state("Showtime")["stateId"])
        for frame in (32, 33):
            part = asset.part(asset.state("j.ThrowSuccess"), frame)
            self.assertIn((0, cp.bits(21)), [e["left"] for e in part["expressions"]
                                             if e["destination"] == (65, 93)])

    def test_scalpels(self):
        asset = cp.Asset(self.reader, self.game, "valentine")
        hits = cp.hit_prepends.hit_catalog(self.reader, asset.foit, asset.art_size)
        ground = asset.state("s.DioScalpels")
        self.assertEqual([asset.part(ground, f)["duration"] for f in (30, 31, 33, 35, 37)],
                         [20, 10, 4, 4, 4])
        for letter in "ABC":
            name = "ScalpelFollowup_" + letter
            hit, = [h for h in hits if h["state"] == name]
            start = hit["offset"] + 7
            self.assertEqual(int.from_bytes(asset.foit[start:start+2], "little"), 1000)
            target = asset.state(name)["stateId"]
            edges = [e for e in asset.state("s.DioScalpels")["transitions"] if e["target"] == target]
            self.assertEqual(len(edges), 3)
            attack = asset.state(name)
            self.assertEqual(sum(asset.part(attack, i)["duration"] for i in (1, 3, 5, 7, 8, 9, 10, 12, 13)), 44)
            self.assertFalse(any(e["destination"] == (1, 56) for p in asset.state_parts(attack)
                                 if p["frame"] < 16 for e in p["expressions"]))
            self.assertFalse(any(asset.root["states"][e["target"]]["name"].startswith("DHC_Out")
                                 for e in attack["transitions"]))
            writes = [(p["frame"], e["destination"], e["left"]) for p in asset.state_parts(attack)
                      for e in p["expressions"] if e["opcode"] == 1]
            self.assertEqual([(f, v) for f, d, v in writes if d == (1, 71)],
                             [(0, (0, cp.bits(1))), (35, (0, 0))])
            self.assertIn((0, (1, 72), (0, cp.bits(1))), writes)
            self.assertIn((0, (1, 134), (0, cp.bits(3))), writes)
            self.assertIn((35, (1, 72), (0, 0)), writes)
            self.assertIn((35, (1, 134), (0, cp.bits(2))), writes)
            self.assertIn((0, (17, 52), (0, cp.bits(5))), writes)
            release = asset.part(attack, 35, 1)
            self.assertEqual(len(release["condition"]["steps"][0]["tests"]), 2)
            self.assertTrue(any(e["destination"] == (17, 52) and e["right"] == (0, cp.bits(8))
                                for e in release["expressions"]))
            import state_append as sa
            spans = sa.root_spans(self.reader, asset.foit, asset.art_size)["states"]
            stock = spans[asset.state("TagOut_Taunt")["stateId"]]["frames"]
            copied = spans[attack["stateId"]]["frames"]
            for index in (11, 14):
                a, b = stock[index]
                x, y = copied[index]
                self.assertEqual(asset.foit[x:y], asset.foit[a:b])
            blank = sa.parse_frame(self.reader, asset.foit, stock[15])
            blank["parts"][0]["dur"] = 8
            self.assertEqual(sa.parse_frame(self.reader, asset.foit, copied[15]), blank)
            turn = asset.part(attack, 16)
            self.assertEqual(asset.part(attack, 17)["duration"], 1)
            travel = asset.part(attack, 18)
            self.assertEqual(travel["duration"], 1)
            for side in (-1, 1):
                values = {(1, 23): side, (1, 56): side, (1, 160): 300, (17, 160): 300 + side * 700}
                def read(operand):
                    return cp.number(operand[1]) if operand[0] == 0 else values[operand]
                for e in turn["expressions"] + travel["expressions"]:
                    left, right = read(e["left"]), read(e["right"])
                    values[e["destination"]] = {1: left, 2: left + right, 3: left - right,
                                                  4: left * right}[e["opcode"]]
                self.assertEqual(300 + values[1, 158] * values[1, 56], 300 + side * 950)
            for edge in edges:
                cursor = self.reader.Cursor(asset.foit, edge["start"] + 2)
                tests = self.reader.skip_condition(cursor, True, True)["steps"][0]["tests"]
                self.assertTrue(all(any(t["left"] == (32, cp.bits(k)) and t["opcode"] == 18
                                        and t["destination"] == (0, cp.bits(1)) for t in tests)
                                    for k in (80, 81)))
            self.assertFalse(any(e["target"] == target for e in asset.state("j.DioScalpels")["transitions"]))
            inputs = [te.parse_condition(self.reader, asset.foit, e["start"] + 2)["steps"][0]
                      for e in edges]
            for pair in ((3, 4), (3, 5), (4, 5)):
                self.assertEqual(sum(tuple(i for i, v in enumerate(s["buttons"]) if v == 3) == pair
                                     for s in inputs), 1)
