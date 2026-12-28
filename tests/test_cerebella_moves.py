"""Offline checks of Cerebella's reflector hit, downward glide and Scribble Cat, read back from staged data."""
import struct
import unittest

from test_painwheel_and_jet import GAME, HP, LK, LP, N, Staged, accepts, flag, holds, record, run, ticks
import sprite_boxes
import state_append as sa
import transition_edits as te

SHIPPED = ("airthrow-bounce", "lockload-l-hitstun", "pummel-horse-assist")
NEW = ("reflector-hit", "glide-down", "cat-projectile", "excellabella-starter", "grab-bag-recovery")
OUT = (40, struct.unpack("<I", struct.pack("<f", 20))[0])      # her flag, written by the cat
SPENT = (40, struct.unpack("<I", struct.pack("<f", 25))[0])    # her taunt flag, written by the cat


@unittest.skipUnless((GAME / "data01/characters-foits.gfs").exists(), "stock game required")
class Cerebella(Staged):
    def stock(self):
        reader, asset, _, _ = self.stage("cerebella", "reflector-hit")
        return reader, asset, asset.foit, self.table(reader, asset, asset.foit)

    def boxes(self, staged, span, group=0):
        reader, asset, data, _ = staged
        ref = struct.unpack_from("<3H", data, span[0])[1]
        if not ref:
            return None
        _, entries, _ = sprite_boxes.sprite_entries(reader, data, asset.art_size)
        return [list(struct.unpack_from("<4i", data, o)) for o in entries[ref - 1][2][group]]

    def child(self, staged, index=0):
        reader, asset, data, _ = staged
        return next({s["name"]: s for s in t["states"]} for p, t in sa.table_spans(reader, data, asset.art_size).items()
                    if len(p) == 1 and p[0][0] == index)

    def scripts(self, reader, payload):
        self.assertEqual((payload[0] & 1, payload[28] & 3), (1, 3))
        cursor = reader.Cursor(payload, 30)
        out = []
        for _ in range(2):
            start = cursor.pos
            reader.skip_expression(cursor)
            out.append(payload[start:cursor.pos])
        return out

    def test_reflector(self):
        def timeline(staged):
            ticks, live = [], False
            for span in staged[3]["s.Reflect"]["frames"]:
                part = sa.parse_frame(staged[0], staged[2], span)["parts"][0]
                live = live or bool(part["payload"][0] & 1)
                ticks += [self.boxes(staged, span) if live else []] * (part["dur"] or 0)
            return ticks
        staged = self.stage("cerebella", "reflector-hit")
        new, old = timeline(staged), timeline(self.stock())
        self.assertEqual(len(new), len(old))
        self.assertEqual([i for i, b in enumerate(new, 1) if b], [12, 13, 14, 15])
        self.assertEqual(new[11:15], [[[-277, -247, 0, 455]]] * 4)
        parts = [p for i in range(len(staged[3]["s.Reflect"]["frames"])) for p in self.frame(staged, "s.Reflect", i)]
        hits = [p["payload"] for p in parts if p["payload"][0] & 1]
        self.assertEqual(len(hits), 1)
        # Umbrella's Retina Reflector eye touches with the same contact codes and the same filter.
        reader, umbrella, data, _ = self.stage("umbrella")
        path, table = next((p, t) for p, t in sa.table_spans(reader, data, umbrella.art_size).items()
                           if len(p) == 1 and p[0][0] == 58)
        armed = next(s for s in table["states"] if s["name"] == "Eyeball_Armed_Loop")
        eye = sa.parse_frame(reader, data, armed["frames"][0])["parts"][1]["payload"]
        self.assertEqual(hits[0], eye)
        # The first touch takes one health, and never the last point.
        hurt = [p for p in parts if p["cond"]]
        self.assertEqual(len(hurt), 4)
        for part in hurt:
            tests = te.parse_condition(staged[0], part["cond"], 0)["steps"][0]["tests"]
            self.assertEqual([holds(tests, {(1, 3): n}) for n in range(5)], [False, True, False, False, False])
            after = run(part["expr"], {(17, 64): 500, (17, 65): 1})
            self.assertEqual((after[17, 64], after[17, 65]), (499, 1))
        # The reflect window, the exits and Reflect_Success's pose are stock.
        for name in ("s.Reflect", "Reflect_Success"):
            a, b = staged[3][name], self.stock()[3][name]
            self.assertEqual(staged[2][a["tick"][0]:a["end"]], self.stock()[2][b["tick"][0]:b["end"]])
        self.assertEqual(self.boxes(staged, staged[3]["Reflect_Success"]["frames"][1]), [])

    def path(self, staged, state, height):
        """Heights and horizontal speeds over the glide, moved after each tick."""
        reader, _, data, states = staged
        span = states[state]
        ticks, _ = sa.parse_parts(reader, data, span["tickParts"])
        values = run(self.frame(staged, state, 0)[0]["expr"], {(1, 158): 8, (1, 161): height})
        total = sum(self.frame(staged, state, i)[0]["dur"] or 0 for i in range(len(span["frames"])))
        out = []
        for _ in range(total):
            values = run(ticks[0]["expr"], values)
            values[1, 161] += values[1, 159]
            out.append((values[1, 161], values[1, 158]))
        return out, values[1, 142]

    def test_glide(self):
        staged = self.stage("cerebella", "glide-down")
        (up, _), (down, extra) = self.path(staged, "j.HP_Glide", 500), self.path(staged, "j.HP_GlideDown", 500)
        self.assertEqual([x for _, x in up], [x for _, x in down])
        heights = [y for y, _ in down]
        low = heights.index(min(heights))
        self.assertTrue(len(heights) - 4 > low > len(heights) / 2)
        drops = [a - b for a, b in zip([500, *heights], heights)]
        sunk = next(i for i, y in enumerate(heights) if y <= 380)      # 120 down, then a slow sink, then a climb
        self.assertTrue(12 <= sunk <= 18)
        self.assertTrue(all(2 < d < 5 for d in drops[sunk:low - 3]) and low - sunk >= 8)
        self.assertTrue(150 <= 500 - heights[low] <= 170)
        self.assertEqual(sorted(drops, reverse=True), drops)
        self.assertGreater(heights[-1], heights[low] + 20)
        for start in range(-40, 400, 10):
            low = min(y for y, _ in self.path(staged, "j.HP_GlideDown", start)[0])
            self.assertGreater(low, -extra + 40, start)       # the ground is met at height -extra
        routes, stock = self.routes(staged, "j.HP_GlideDown"), self.routes(staged, "j.HP_Glide")
        self.assertNotIn("JumpLand_NoBlocking", [t for t, _ in routes])
        self.assertEqual(routes, [r for r in stock if r[0] != "JumpLand_NoBlocking"])
        branch = self.routes(staged, "j.HP_Branch")
        self.assertEqual([t for t, _ in branch], ["j.HP_GlideDown", "j.HP_Glide"])
        down_step, step = branch[0][1][0], branch[1][1][0]
        self.assertEqual(down_step["directions"], bytes([2, 1, 3]))
        self.assertEqual({**down_step, "directions": 0}, {**step, "directions": 0})

    def test_cat(self):
        staged = reader, asset, data, states = self.stage("cerebella", "cat-projectile")
        cat, old = self.child(staged), self.child(self.stock())
        boxes = {}

        def box(span):
            ref = data[span[0] + 2:span[0] + 4]
            if ref not in boxes:
                boxes[ref] = self.boxes(staged, span)
            return boxes[ref]

        for name, state in cat.items():
            self.assertEqual(data[slice(*state["tick"])], asset.foit[slice(*old[name]["tick"])])
            self.assertEqual(data[state["script"][0]:state["script"][1]], b"\0")
            gate = lambda p: te.parse_condition(reader, p["cond"], 0)["steps"][0]["tests"]
            held = lambda spans, blob: [(box(x) if blob is data else 0, p["parts"][0]["dur"] or 0)
                                        for x in spans for p in [sa.parse_frame(reader, blob, x)]]
            first = te.parse_condition(reader, data, state["transitions"][0][0] + 2)["steps"][0]["tests"]
            target = int.from_bytes(data[state["transitions"][0][0]:state["transitions"][0][0] + 2], "little")
            if name == "StartState":                       # on to falling, unless it still waits for Diamond Dynamo to hit
                self.assertEqual((target, [holds(first, {(1, 170): n}) for n in (-1000, -5, 0, 5)]),
                                 (1, [False, False, True, True]))
                continue
            self.assertEqual((target, [holds(first, {(1, 170): n}) for n in (-1000, 0, 5)]), (0, [True, False, False]))
            now, before = held(state["frames"], data), held(old[name]["frames"], asset.foit)
            self.assertTrue(all(b in (None, [[-100, 0, -50, 50]]) for b, _ in now))
            self.assertEqual(sum(n for _, n in now), 1 if name == "Fall" else sum(n for _, n in before))
            for span in state["frames"]:
                parts = sa.parse_frame(reader, data, span)["parts"]
                if not parts[0]["dur"]:
                    continue
                self.assertEqual(parts[0]["dur"], 1)
                if name == "Walk":
                    self.assertEqual(run(parts[0]["expr"], {})[1, 158], 8)
                if name == "Land":
                    count = parts.pop()
                    self.assertEqual([holds(gate(count), {(1, 170): n}) for n in (0, 1, 2)], [False, False, True])
                    self.assertEqual(run(count["expr"], {(1, 170): 4})[1, 170], 3)
                turn, clash = parts[1:]
                self.assertTrue(holds(gate(clash), {(1, 6): 1}) and not holds(gate(clash), {}))
                self.assertEqual((clash["hdr"][1], run(clash["expr"], {})[1, 170]), (0, -1000))
                self.assertTrue(holds(gate(turn), {flag(31): 1}) and not holds(gate(turn), {}))
                self.assertEqual([record(r)[3] for r in te.split_expressions(turn["expr"])][-2:], [(1, 56), (1, 158)])
        # A Lock 'n' Load cat hits from the start and waits; a chasing one hits from its landing and walks at once.
        start = sa.parse_frame(reader, data, cat["StartState"]["frames"][0])["parts"]
        land = sa.parse_frame(reader, data, cat["Land"]["frames"][0])["parts"]
        for parts, chasing in ((start, 0), (land, 1)):
            hit = [p for p in parts if p["payload"][0] & 1]
            self.assertEqual(len(hit), 1)
            self.assertEqual([holds(gate(hit[0]), {(1, 170): n}) for n in (0, 1)], [not chasing, bool(chasing)])
        # A Diamond Dynamo cat waits unseen for the hit, then spends the taunt. Without a hit it leaves.
        entry = [sa.parse_frame(reader, data, x) for x in cat["StartState"]["frames"]]
        leaps = [p for f in entry for p in f["parts"] if len(f["parts"]) == 2 and p["cond"] and p["expr"]]
        self.assertEqual(len(leaps), 7)
        # Held frames need a sprite: the game crashes when it draws one without.
        self.assertTrue(all(any(f["sprites"]) for f in entry if f["parts"][0]["dur"]))
        leap = leaps[0]
        self.assertEqual([holds(gate(leap), {(1, 170): n, (9, 1): hit}) for n, hit in ((-5, 1), (-5, 0), (0, 1), (5, 1), (-1000, 1))],
                         [True, False, False, False, False])
        spent = run(leap["expr"], {(1, 170): -5, (1, 56): 1, (9, 56): 1, SPENT: 1})
        self.assertEqual((spent[1, 170], spent[SPENT]), (5, 0))
        self.assertEqual([spent[1, v] for v in (164, 165, 166)], [1, 1, 1])
        last = entry[-1]["parts"]
        self.assertEqual((len(last), last[0]["cond"], last[0]["dur"], last[0]["hdr"][1]), (1, None, 2, 2))
        self.assertEqual(run(last[0]["expr"], {OUT: 1})[OUT], 0)
        for face, speed in ((1, 8), (-1, 7)):                          # the way she faces, or back past her
            after = run(leap["expr"], {(1, 56): face, (9, 56): 1})
            self.assertEqual((after[1, 158], after[1, 159]), (speed, 14))
        self.assertEqual(run(land[1]["expr"], {(1, 56): -1, (9, 56): 1})[1, 56], 1)
        a, b = cat["Land"]["transitions"][1]
        walk = te.parse_condition(reader, data, a + 2)["steps"][0]["tests"]
        self.assertEqual(int.from_bytes(data[a:a + 2], "little"), 3)
        self.assertTrue(holds(walk, {(1, 170): 1, (1, 59): 3}))
        self.assertFalse(holds(walk, {(1, 59): 3}) or holds(walk, {(1, 170): 2, (1, 59): 3}))
        payload = start[1]["payload"]
        self.assertEqual(payload, land[1]["payload"])
        self.assertEqual((payload[1], payload[7], payload[23 + 1:28]), (55, 3, bytes([1, 2, 1, 2])))
        for script in self.scripts(reader, payload):
            self.assertEqual(run(script, {(1, 7): 1, (1, 53): 55})[1, 53], 22)
            self.assertEqual(run(script, {(1, 7): 0, (1, 53): 55})[1, 53], 55)
        for weight in (1, 1.5):
            self.assertEqual(run(self.scripts(reader, payload)[0], {(1, 54): weight})[1, 159], 22 * weight)

    def test_cat_defaults(self):
        import cerebella_moves as cm
        reader, asset, data, _ = self.stage("cerebella", "cat-projectile")
        values = lambda raw: struct.unpack_from("<177f", raw, cm._defaults(reader, raw, asset.art_size, 0))
        self.assertEqual({i: b for i, (a, b) in enumerate(zip(values(asset.foit), values(data))) if a != b}, {144: 1})
        self.assertEqual(struct.unpack_from("<177f", asset.foit, cm._defaults(reader, asset.foit, asset.art_size, 5))[144], 1)

    def test_diamond_dynamo(self):
        staged = reader, _, data, states = self.stage("cerebella", "cat-projectile")
        self.assertTrue(self.frame(staged, "ArmSkip_End", 5)[0]["payload"][0] & 1)
        aim = self.frame(staged, "ArmSkip_End", 6)[0]["expr"]
        _, ahead, back = self.frame(staged, "ArmSkip_End", 7)
        place = lambda p: struct.unpack_from("<Hii", p["payload"], 1)
        self.assertEqual((place(ahead), place(back)), ((0, -100, -200), (0, 230, -200)))
        tests = lambda p: te.parse_condition(reader, p["cond"], 0)["steps"][0]["tests"]

        for part in (ahead, back):                                 # only with HP let go, whatever else is held
            condition = te.parse_condition(reader, part["cond"], 0)
            self.assertEqual((condition["flags"], list(condition["steps"][0]["buttons"])), (0, [10, 10, 4] + [10] * 12))

        def cat(gap, room, face):
            """(x from her when it reaches the opponent's landing spot, wait) with her ``room`` away from the wall."""
            her = 3750 - room if face > 0 else room
            values = run(aim, {(1, 160): her, (17, 160): her + face * gap, (1, 56): face})
            self.assertFalse(any(holds(tests(p), values) for p in (ahead, back)))       # no cat without a taunt
            values[flag(25)] = 1
            out = [p for p in (ahead, back) if holds(tests(p), values)]
            self.assertEqual(len(out), 1)
            self.assertFalse(any(holds(tests(p), {**values, flag(20): 1}) for p in (ahead, back)))
            child = run(out[0]["payload"][12:-1], {(1, 56): face, **{(9, k[1]): v for k, v in values.items() if k[0] == 1}})
            away = out[0] is back
            self.assertEqual(child[1, 56], -face if away else face)
            self.assertEqual([child[1, v] for v in (164, 165, 166)], [0, 0, 0])            # unseen until the hit lands
            wait = -child[1, 170] - 1
            spot = min(gap + 293, room - 140)
            start = 230 - 7 * 38 if away else -100 + 8 * 38
            return away, wait, 38 + wait + (spot - start) / 8

        for face in (1, -1):
            away, wait, there = cat(306, 1500, face)                   # midscreen: as before, no wait
            self.assertEqual((away, wait), (False, 0))
            self.assertLess(there, 90)
            away, wait, there = cat(172, 316, face)                    # corner: back, a short wait, then in
            self.assertTrue(away and 15 < wait < 40)
            for gap, room in ((172, 316), (120, 270), (250, 450), (300, 560), (306, 700)):
                self.assertAlmostEqual(cat(gap, room, face)[2], 84, delta=4)

    def test_excellabella_starter(self):
        new, old = self.stage("cerebella", "excellabella-starter"), self.stock()

        def last_hits(staged, combo, down=()):
            """The victim after the last hit (airborne, grounded), from a victim ``combo`` hits into a combo.

            ``down`` are the buttons the player holds through the move.
            """
            held = ticks((N, set(down)), (N, set(down)))[-1][1]
            values = {(65, 12): combo, (1, 56): 1, (65, 56): -1, (1, 27): 1}
            hits = []
            for state in ("SlapSlap_Grabbed", "SlapSlap_Loop", "SlapSlap_End"):
                for i in range(len(staged[3][state]["frames"])):
                    part, *more = self.frame(staged, state, i)
                    values = run(part["expr"], values)
                    for extra in more:
                        steps = te.parse_condition(staged[0], extra["cond"], 0)
                        if state == "SlapSlap_End" and i == 6:
                            step, = steps["steps"]
                            if holds(step["tests"], values) and (steps["flags"] & 4 or all(map(accepts, step["buttons"], held))):
                                values = run(extra["expr"], values)
                    if values.get((1, 115)):                # the engine counts the throw hit after the script
                        values[65, 12] += values.pop((1, 115))
                    if part["payload"][0] & 1:
                        victim = {(1, 27): 1, (1, 83): 1, **{(160, k[1]): v for k, v in values.items() if k[0] == 32}}
                        hits.append([run(script, victim) for script in self.scripts(staged[0], part["payload"])])
            self.assertEqual(len(hits), 1)
            return hits[0]

        launch = lambda v: (v[1, 93], v[1, 158], v[1, 159])
        kanchou = next(p["payload"] for i in range(len(old[3]["Kanchou_DoIt"]["frames"]))
                       for p in self.frame(old, "Kanchou_DoIt", i) if p["payload"][0] & 1)
        speeds = [launch(run(s, {(1, 27): 1})) for s in self.scripts(old[0], kanchou)]
        self.assertEqual(speeds, [(8, -40, 46)] * 2)
        self.assertEqual([launch(v) for v in last_hits(new, 0)], speeds)
        self.assertEqual([launch(v) for v in last_hits(old, 0)], [(3, -24, 30), (3, -24, 33)])
        for combo in (1, 2, 15):
            for before, after in zip(last_hits(old, combo), last_hits(new, combo)):
                after.pop(tuple([160, flag(41)[1]]))
                self.assertEqual(after, before)
        # Holding the grab buttons keeps the stock launch; one of them, or another button, does not.
        stock = [launch(v) for v in last_hits(old, 0)]
        self.assertEqual([launch(v) for v in last_hits(new, 0, {LP, LK})], stock)
        self.assertEqual([launch(v) for v in last_hits(new, 0, {LP, LK, HP})], stock)
        for down in ({LP}, {LK}, {HP}):
            self.assertEqual([launch(v) for v in last_hits(new, 0, down)], speeds)
        self.assertEqual([launch(v) for v in last_hits(new, 3, {LP, LK})], stock)
        # Kanchou's own mark is not written.
        self.assertFalse(any((160, flag(64)[1]) in v for v in last_hits(new, 0)))

    def test_grab_bag_recovery(self):
        new, old = self.stage("cerebella", "grab-bag-recovery"), self.stock()

        def frames(staged):
            return [sa.parse_frame(staged[0], staged[2], span) for span in staged[3]["GrabBag_Catch_Land"]["frames"]]
        a, b = frames(old), frames(new)
        length = lambda rows: sum(p["dur"] or 0 for f in rows for p in f["parts"])
        self.assertEqual(length(a) - length(b), 10)
        self.assertEqual(a[:26], b[:26])                    # the slam, up to her landing
        for f, g in zip(a[26:], b[26:]):
            self.assertGreater(g["parts"][0]["dur"], 1)
            f["parts"][0]["dur"] = g["parts"][0]["dur"]
        self.assertEqual(a, b)

    def test_only_these_states_change(self):
        mine = {"s.Reflect", "j.HP_Branch", "ArmSkip_End", "SlapSlap_Grabbed", "SlapSlap_End", "GrabBag_Catch_Land"}
        base = self.stage("cerebella", *SHIPPED)
        full = self.stage("cerebella", *SHIPPED, *NEW)
        a, b = (dict(sa.table_spans(s[0], s[2], s[1].art_size)) for s in (base, full))
        for path, table in a.items():
            for old, new in zip(table["states"], b[path]["states"]):
                same = base[2][old["start"]:old["end"]] == full[2][new["start"]:new["end"]]
                self.assertEqual(same, not (old["name"] in mine and not path or path and path[0][0] == 0), (path, old["name"]))
            extra = [s["name"] for s in b[path]["states"][len(table["states"]):]]
            self.assertEqual(extra, [] if path else ["j.HP_GlideDown"])


if __name__ == "__main__":
    unittest.main()
