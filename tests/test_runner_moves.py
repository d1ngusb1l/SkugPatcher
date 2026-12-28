"""Check staged FOITs offline. Set SKUG_TEST_RUNNER to the skug-all directory."""
import os
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "patcher"))
from compile_preset import Asset, bits, default_reader, load_reader
import state_append as sa
import hit_prepends
from compile_preset import number
import transition_edits as te


@unittest.skipUnless(os.environ.get("SKUG_TEST_RUNNER"), "requires a staged SkugMoves runner")
class RunnerMoves(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        reader = load_reader(default_reader())
        game = Path(os.environ["SKUG_TEST_RUNNER"])
        cls.bd = Asset(reader, game, "blackdahlia")
        cls.marie = Asset(reader, game, "marie")
        cls.beowulf = Asset(reader, game, "beowulf")
        cls.double = Asset(reader, game, "double")

    def test_chair_timing_and_boxes(self):
        import sprite_boxes
        a = self.beowulf
        states = sa.table_spans(a.reader, a.foit, a.art_size)[()]["states"]
        frames = states[a.state("s.HP_Chair")["stateId"]]["frames"]
        poses = [sa.parse_frame(a.reader, a.foit, frames[i]) for i in (15,17,18,19,20)]
        self.assertEqual([p["parts"][0]["dur"] for p in poses], [1,2,4,4,4])
        self.assertEqual(poses[-1]["parts"][1]["dur"], 5)
        _, entries, _ = sprite_boxes.sprite_entries(a.reader, a.foit, a.art_size)
        def boxes(p):
            return [[a.foit[o:o+16] for o in g] for g in entries[p["sprites"][1]-1][2]]
        self.assertEqual(len(boxes(poses[0])[0]), 4)
        self.assertEqual(boxes(poses[0])[0], boxes(poses[1])[0])
        self.assertEqual(boxes(poses[1])[1:], boxes(poses[2])[1:])
        self.assertFalse(boxes(poses[2])[0])

    def test_grab_normals_and_chair(self):
        a = self.beowulf
        for name in ("GrabMode_FrogSplash_ReversalWindow", "GrabExit_s.Reversals_ForReal_NormalsOnly",
                     "GrabExit_Reversals_Wakeup_Faceup_ForReal_NormalsOnly"):
            edges = a.state(name)["transitions"]
            self.assertEqual(sum(a.foit[e["start"]+4:e["start"]+6] == bytes([15,0]) for e in edges), 12)
        states = a.root["states"]
        for name, target in (("GrabMode_ToStand","GrabMode_FrogSplash_ReversalWindow"),
                             ("GrabMode_Cossack_Land","GrabExit_JumpLand_Recovery_N"),
                             ("JumpLand_Recovery_N","Stand")):
            off = a.state(name)["countOffset"]+2
            self.assertEqual(states[int.from_bytes(a.foit[off:off+2],"little")]["name"], target)
        hits = hit_prepends.hit_catalog(a.reader, a.foit, a.art_size)
        for name in ("Chair_Tossed_Up_M","Chair_Tossed_Up_H","Chair_Kicked_Across","Chair_Kicked_Down"):
            group = [h for h in hits if h["state"] == name]
            self.assertEqual(len(group), 4 if name.endswith("_M") else 2)
            for hit in group:
                for slot in hit_prepends._scripts(hit):
                    self.assertEqual([e["destination"] for e in slot["expressions"][:2]], [(160,bits(80))]*2)
        cooldown = next(p for p in a.parts if p["state"] == "Chair_Land" and p["frame"] == 6 and p["part"] == 1)
        self.assertEqual(cooldown["expressions"][0]["destination"], (1,128))
        self.assertEqual(cooldown["expressions"][0]["left"], (0,0))

    def routes(self, name):
        names = [s["name"] for s in self.bd.root["states"]]
        for edge in self.bd.state(name)["transitions"]:
            yield names[edge["target"]], te.parse_condition(self.bd.reader, self.bd.foit, edge["start"] + 2)

    def test_punch_order(self):
        for name in ("Stand", "s.Empower", "Empower_Success", "Empower_ReversalWindow",
                     "Offscreen_Idle_Loop", "Offscreen_Idle_SingleFrame"):
            prefix = "DHC4_Pair" if name.startswith("Offscreen") else "s.SuperBunnyBrigade_Pair"
            for i, (a, b) in enumerate(((0, 1), (0, 2), (1, 2)), 1):
                orders = []
                for target, cond in self.routes(name):
                    if target == prefix + str(i):
                        steps = [tuple(k for k in range(3) if step["buttons"][k] == 2)
                                 for step in cond["steps"]]
                        orders.append(tuple(step for step in steps if step))
                self.assertCountEqual(orders, [((a, b),), ((a,), (b,)), ((b,), (a,))] * 2, name)
                self.assertEqual(self.bd.part(self.bd.state(prefix + str(i)), 0)["expressions"][-1]["opcode"], 1)
        self.assertEqual([t for t, _ in self.routes("DHC4_ToSuper")],
                         [f"s.SuperBunnyBrigade_Pair{i}" for i in range(1, 4)])

    def test_bunny_slots(self):
        for i in range(1, 4):
            state = self.bd.state(f"s.SuperBunnyBrigade_Pair{i}")
            writes = {e["destination"]: e["left"] for e in self.bd.part(state, 0)["expressions"]}
            self.assertEqual(writes[1, 156], (0, bits(i)))
            self.assertEqual(writes[1, 152+i], (0, bits(1)))
            for j, button in enumerate((5, 3, 4), 1):
                part = self.bd.part(state, 12, j)
                self.assertEqual(part["condition"]["steps"][0]["buttons"][button], 3)
                level = part["expressions"][-1]
                self.assertEqual((level["destination"], level["left"]), ((1, 71), (0, bits(3 if j == 1 else 2))))
                threshold = part["condition"]["steps"][0]["tests"][-1]
                self.assertEqual(threshold["destination"], (0, bits(200 if j == 1 else 100)))
            spends = [(p["frame"], e["right"]) for p in self.bd.state_parts(state)
                      for e in p["expressions"] if e["destination"] == (25, 66) and e["opcode"] == 3]
            self.assertEqual(spends, [(5, (0, bits(100))), (35, (1, 170))])
            costs = [e["left"] for e in self.bd.part(state, 35, 1)["expressions"] if e["destination"] == (1, 170)]
            self.assertEqual(costs, [(0, 0), (0, 0)])

    def test_extra_costs_follow_spawns(self):
        for frame in (1, 3, 5):
            parts = [p for p in self.bd.parts if p["state"] == "Tracker" and p["frame"] == frame and p["part"]]
            self.assertEqual(len(parts), 3)
            for p in parts:
                gate = p["condition"]["steps"][0]["tests"][-1]
                self.assertEqual(gate["destination"], (0, bits((frame + 1) // 2)))
                self.assertEqual(gate["left"][0], 145)
                spends = [(e["opcode"], e["destination"], e["left"], e["right"]) for e in p["expressions"]]
                self.assertEqual(spends, [] if frame == 1 else [(3, (25, 66), (25, 66), (0, bits(100)))])

    def test_doily(self):
        name = "SuperStitch_Doily"
        routes = [c for t, c in self.routes("SuperStitch_TagFinish") if t == name]
        self.assertEqual(len(routes), 9)
        self.assertCountEqual([c["steps"][0]["buttons"].index(3) for c in routes], [3, 4, 5] * 3)
        self.assertFalse(any(c["flags"] & 4 for c in routes))
        self.assertNotIn("DHC_Out", [t for t, _ in self.routes(name)])
        state = self.bd.state(name)
        parts = self.bd.state_parts(state)
        # The catalog supplies duration=1 even for v58 script-only records.
        main = [p for p in parts if p["frame"] is not None and not p["part"]]
        for p in main:
            if not p["hasDuration"]:
                self.assertTrue(any(e["destination"] == (1, 58) and e["left"] == (0, bits(1))
                                    for e in p["expressions"]))
        self.assertEqual(sum(p["duration"] for p in main if p["hasDuration"]), 11)
        last = main[-1]["expressions"]
        self.assertTrue(any(e["left"] == (1, 173) and e["right"] == (0, bits(14)) for e in last))
        self.assertTrue(any(e["destination"] == (1, 160) for e in last))
        self.assertTrue(any(e["destination"] == (1, 161) and e["left"] == (0, 0) for e in last))
        spans = sa.root_spans(self.bd.reader, self.bd.foit, self.bd.art_size)
        field = spans["states"][state["stateId"]]["successorField"]
        self.assertEqual(int.from_bytes(self.bd.foit[field:field+2], "little"), self.bd.state("Teleport_End")["stateId"])

    def test_super_exits(self):
        for state in self.bd.root["states"]:
            n = state["name"]
            if not n.startswith("SuperStitch_") or n in ("SuperStitch_Flash", "SuperStitch_Doily"):
                continue
            for p in self.bd.state_parts(state):
                if p["frame"] is None or p["part"]:
                    continue
                values = [e["left"] for e in p["expressions"] if e["destination"] == (1, 61)]
                expected = 7 if n == "SuperStitch_Trigger" and p["frame"] < 2 else 0
                self.assertEqual(values[-1:], [(0, bits(expected))], (n, p["frame"]))

    def test_trigger_whiff_and_block_return(self):
        bd = self.bd
        spans = sa.root_spans(bd.reader, bd.foit, bd.art_size)
        for name, dest in (("SuperStitch_Trigger", "SuperStitch_Return"), ("SuperStitch_Return", "Stand")):
            field = spans["states"][bd.state(name)["stateId"]]["successorField"]
            self.assertEqual(int.from_bytes(bd.foit[field:field+2], "little"), bd.state(dest)["stateId"])
        trigger = bd.state("SuperStitch_Trigger")
        gate = bd.part(trigger, 14, 1)["condition"]["steps"][0]["tests"][0]
        self.assertEqual((gate["left"], gate["opcode"], gate["destination"]), ((1, 145), 21, (0, 0)))
        for frame in (13, 14, 15):
            writes = {e["destination"]: e["left"] for e in bd.part(trigger, frame)["expressions"]}
            self.assertEqual(writes[1, 61], (0, 0))
            if frame == 13:
                self.assertEqual(writes[1, 72], (0, 0))
        cleanup = bd.part(bd.state("SuperStitch_Return"), 0)
        resets = {e["destination"][1] for e in cleanup["expressions"]
                  if e["opcode"] == 1 and e["left"] == (0, 0)}
        self.assertTrue({61, 71, 72, 143, 145}.issubset(resets))

    def test_go_round_and_jump(self):
        m = self.marie
        twirl = m.state("s.Twirl_H")
        for part, hits in enumerate((1, 2)):
            p = m.part(twirl, 0, part)
            writes = [e["left"] for e in p["expressions"] if e["destination"] == (1, 123)]
            self.assertEqual(writes, [(0, bits(hits))])
        cond = m.part(twirl, 0, 1)["condition"]["steps"][0]["tests"][0]
        self.assertEqual((cond["opcode"], cond["left"], cond["destination"]), (21, (1, 27), (0, 0)))
        spans = sa.root_spans(m.reader, m.foit, m.art_size)
        def payload(state, frame):
            span = spans["states"][state["stateId"]]["frames"][frame]
            return sa.parse_frame(m.reader, m.foit, span)["parts"][0]["payload"]
        flash = payload(m.state("DoubleJump_ForReal"), 0)
        self.assertEqual(flash[:3], bytes([6, 32, 0]))
        self.assertEqual([int.from_bytes(flash[i:i + 4], "little", signed=True) for i in (3, 7)], [-25, -233])
        self.assertEqual(te.split_expressions(flash[12:-6])[:-1], te.split_expressions(payload(twirl, 0)[12:-14])[:-1])
        self.assertEqual(sa.destination_of(te.split_expressions(flash[12:-6])[-1]), (32, bits(40)))
        self.assertEqual(flash[-5:], bytes.fromhex("016d547324"))
        fx = sa.table_spans(m.reader, m.foit, m.art_size)[((32, "TWIRL_FX"),)]["states"]
        cross = next(s for s in fx if s["name"] == "FX_Cross")
        exits = [te.parse_condition(m.reader, m.foit, a+2)["steps"][0]["tests"]
                 for a, _ in cross["transitions"]]
        guarded = [tests for tests in exits if bytes.fromhex("51977c0d") in tests]
        self.assertEqual(len(guarded), 2)
        for tests in guarded:
            self.assertEqual(te.split_expressions(tests)[-1], bytes.fromhex("2000000112000020420000000000000000"))

    def test_fridge_geometry_and_pause(self):
        d = self.double
        sprites, _ = d.reader.frame_table(d.foit, d.art_size)
        self.assertEqual(sprites[497]["boxes"][0], [
            (-309, -196, -159, 134), (-200, -89, -151, 134), (-97, 7, -140, 134)])
        for sprite in sprites[497:500]:
            self.assertEqual(sprite["boxes"][2], [(-400, 2, -98, 62)])
            self.assertEqual(min(b[0] for b in sprite["boxes"][1]), -405)
        states = d.root["states"]
        for name in ("j.AirDrop_H", "AirDrop_H_Fall", "AirDrop_H_Land",
                     "AirDrop_H_Fall_Flash", "AirDrop_H_Land_Flash", "AirDrop_H_Land_Recovery"):
            state = d.state(name)
            targets = [states[t["target"]]["name"] for t in state["transitions"]]
            self.assertNotIn("DHC_Out", targets)
            part = d.part(state, 0)
            writes = {e["destination"]: e["left"] for e in part["expressions"]}
            for v in (164, 165):
                self.assertEqual(writes[1, v], (0, bits(1.25)))
            if name.endswith("_Flash"):
                self.assertEqual(part["duration"], 120)
                self.assertEqual(writes[1, 71], (0, bits(1)))
                self.assertEqual(writes[1, 72], (0, 0))
                self.assertFalse(targets)
                self.assertFalse(any(e["destination"][1] in (52, 66, 134)
                                     for p in d.state_parts(state) for e in p["expressions"]))
                self.assertTrue(any(e["destination"] == (1, 71) and e["left"] == (0, 0)
                                    for e in d.part(state, 1)["expressions"]))
            elif name.endswith(("_Fall", "_Land")):
                self.assertEqual(targets[0], name + "_Flash")
                edge = state["transitions"][0]
                tests = te.parse_condition(d.reader, d.foit, edge["start"]+2)["steps"][0]["tests"]
                self.assertEqual(len(te.split_expressions(tests)), 2)

    def test_fridge_hit_gates(self):
        d = self.double
        hits = hit_prepends.hit_catalog(d.reader, d.foit, d.art_size)
        scripts = 0
        for hit in hits:
            if hit["state"] not in ("AirDrop_H_Fall", "AirDrop_H_Land") or hit["entityPath"]:
                continue
            high = hit["state"] == "AirDrop_H_Fall"
            for script in hit_prepends._scripts(hit):
                scripts += 1
                for guard in range(4):
                    for counter in (0, 1):
                        for block in (0, 1):
                            values = {(1, 60): guard, (1, 70): counter, (1, 7): block}
                            def get(k):
                                return number(k[1]) if k[0] == 0 else values[k]
                            for e in script["expressions"]:
                                op, left, right = e["opcode"], get(e["left"]), get(e["right"])
                                if op == 1 or (op == 14 and right):
                                    values[e["destination"]] = left
                                elif op == 3:
                                    values[e["destination"]] = left - right
                                if e["destination"] == (160, bits(40)):
                                    break
                            self.assertEqual(bool(values.get((160, bits(40)))),
                                             not block and bool(counter or (high and guard == 2)))
        self.assertEqual(scripts, 4)
