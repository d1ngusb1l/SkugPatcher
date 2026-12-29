"""Offline checks of Painwheel's four changes and Big Band's jet super, read back from staged data."""
import os
from pathlib import Path
import struct
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "patcher"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import compile_preset as cp
import sprite_boxes
import stage_stun
import state_append as sa
import transition_edits as te

GAME = Path(os.environ.get("SKUG_GAME", ROOT.parent / "runtime/fresh-install"))
LP, MP, HP, LK, MK, HK, KK, PP = 0, 1, 2, 3, 4, 5, 8, 9
D, DB, B, N = 2, 3, 4, 8        # directions in a condition step


def flag(n):
    return (32, struct.unpack("<I", struct.pack("<f", n))[0])


def record(r):
    out, pos = [], 5
    for kind in r[:3]:
        size = 1 if kind & 1 else 4
        out.append((kind, int.from_bytes(r[pos:pos + size], "little")))
        pos += size
    return r[4], *out


def number(ref):
    return struct.unpack("<f", struct.pack("<I", ref[1]))[0]


def run(blob, values):
    values = dict(values)
    read = lambda ref: number(ref) if ref[0] == 0 else values.get(ref, 0)
    for op, left, right, dest in map(record, te.split_expressions(blob) if blob else []):
        x, y = read(left), read(right)
        if op in (14, 15):
            if bool(y) == (op == 14):
                values[dest] = x
        elif op in (1, 2, 3, 4, 11, 12):
            values[dest] = {1: x, 2: x + y, 3: x - y, 4: x * y, 11: max(x, y), 12: min(x, y)}[op]
    return values


def holds(blob, values):
    read = lambda ref: number(ref) if ref[0] == 0 else values.get(ref, 0)
    compare = {16: lambda a, b: a < b, 17: lambda a, b: a > b, 18: lambda a, b: a == b, 19: lambda a, b: a >= b,
               20: lambda a, b: a <= b, 21: lambda a, b: a != b}
    return all(compare[op](read(left), number(dest)) for op, left, _, dest in map(record, te.split_expressions(blob)))


def accepts(code, state):
    """The game's own button test. State: 0 goes down now, 1 let go now, 3 held, 4 up."""
    return {2: state in (0, 1), 5: state != 0, 6: state != 1, 7: state not in (0, 1), 8: state != 3, 9: state != 4,
            10: True}.get(code, code == state)


def pressed(codes, down):
    """Button codes against freshly pressed buttons; pairs count two of a kind."""
    state = {i: i in down for i in range(6)}
    state.update({6: any(b in down for b in (LK, MK, HK)), 7: any(b in down for b in (LP, MP, HP)),
                  KK: len(down & {LK, MK, HK}) > 1, PP: len(down & {LP, MP, HP}) > 1})
    return all(code == 10 or state.get(i, False) == (code in (0, 2, 3)) for i, code in enumerate(codes))


def ticks(*inputs):
    """Input records as the game builds them (0x46BEC0) from (direction, buttons down) for each tick.

    A pair also counts a button that changed on the tick before, so two kicks one tick apart
    are a pair on the second tick, while the first kick is already held (code 3).
    """
    out, before = [], [4] * 15
    for direction, down in inputs:
        now = [4] * 15
        for i in range(6):
            held, was = i in down, before[i] in (0, 3)
            now[i] = (3 if was else 0) if held else (1 if was else 4)
        for single, pair, group in ((7, PP, (LP, MP, HP)), (6, KK, (LK, MK, HK))):
            count = {code: sum(now[i] == code or code < 2 and before[i] == code and any(now[j] == code for j in group)
                               for i in group) for code in (0, 1, 3)}
            for index, least in ((single, 1), (pair, 2)):
                now[index] = next((code for code in (0, 1, 3) if count[code] >= least), 4)
        out.append((direction, now))
        before = now
    return out


def entered(steps, window, history):
    """The game's motion test (0x46DD60) on the newest tick, for steps without hold times."""
    fits = lambda step, tick: (step["directions"][0] in (9, tick[0])
                               and all(map(accepts, step["buttons"], tick[1])))
    newest = history[::-1]
    if not fits(steps[0], newest[0]):
        return False
    at, chained = 1, False
    for tick in newest[1:window]:
        if at == len(steps):
            break
        if fits(steps[at], tick):
            at, chained = at + 1, True
        elif chained:
            chained = fits(steps[at - 1], tick)
        elif fits(steps[0], tick):
            return False
    return at == len(steps)


@unittest.skipUnless((GAME / "data01/characters-foits.gfs").exists(), "stock game required")
class Staged(unittest.TestCase):
    cache = {}

    def stage(self, character, *presets):
        key = (character, *presets)
        if key not in self.cache:
            reader = cp.load_reader(cp.default_reader())
            asset = cp.Asset(reader, GAME, character)
            data = asset.foit
            patches = [cp.compile_preset(reader, GAME, cp.load_preset(
                ROOT / f"presets/{character}/{name}.preset.json"))[0] for name in presets]
            for patch in patches:
                data = bytes(stage_stun.stage(reader, asset.foit, asset.art_size, patch)) if len(patches) == 1 else \
                    bytes(stage_stun.stage(reader, data, asset.art_size, {**patch, "foitSha256": _sha(data)}))
            self.cache[key] = reader, asset, data, self.table(reader, asset, data)
        return self.cache[key]

    @staticmethod
    def table(reader, asset, data):
        return {s["name"]: dict(s, id=i) for i, s in enumerate(sa.table_spans(reader, data, asset.art_size)[()]["states"])}

    def frame(self, staged, state, index):
        reader, _, data, states = staged
        return sa.parse_frame(reader, data, states[state]["frames"][index])["parts"]

    def routes(self, staged, state):
        reader, _, data, states = staged
        names = list(states)
        out = []
        for a, _ in states[state]["transitions"]:
            q = te.parse_condition(reader, data, a + 2)
            out.append((names[int.from_bytes(data[a:a + 2], "little")], q["steps"]))
        return out


def _sha(data):
    import hashlib
    return hashlib.sha256(data).hexdigest()


class Painwheel(Staged):
    def boxes(self, staged, state, index, group=0):
        reader, asset, data, states = staged
        _, entries, _ = sprite_boxes.sprite_entries(reader, data, asset.art_size)
        ref = struct.unpack_from("<3H", data, states[state]["frames"][index][0])[1]
        return [list(struct.unpack_from("<4i", data, o)) for o in entries[ref - 1][2][group]]

    def stock(self, staged):
        reader, asset, _, _ = staged
        return reader, asset, asset.foit, self.table(reader, asset, asset.foit)

    def test_boxes(self):
        staged = self.stage("painwheel", "thresher-reach")
        stock, side = self.stock(staged), [-230, 60, 90, 230]
        for index in (1, 3, 5):
            self.assertEqual(self.boxes(staged, "Gaebolga_Second", index),
                             [[*b[:3], b[3] + 10] for b in self.boxes(stock, "Gaebolga_Second", index)] + [side])
        for index in (6, 8, 10, 11, 14, 16, 18, 19):
            self.assertEqual(self.boxes(staged, "Gaebolga_Second", index),
                             self.boxes(stock, "Gaebolga_Second", index) + [side])
        for index in (12, 21, 23, 25, 27, 35):
            self.assertEqual(self.boxes(staged, "Gaebolga_Second", index), self.boxes(stock, "Gaebolga_Second", index))
        staged = self.stage("painwheel", "reaper-l-height")
        for state, index in (("s.Scythe_L", 13), ("s.Scythe_L", 16), ("s.Scythe_L_Hit", 1)):
            self.assertEqual(self.boxes(staged, state, index), [[-62, 9, 46, 343]])
        staged = self.stage("painwheel", "crawl-height")
        for index in (1, 2, 3, 5, 6, 7, 8, 10):
            self.assertEqual(self.boxes(staged, "Crawl_Loop", index), [[-44, 11, -132, 146], [-126, -29, -94, 95], [-156, -44, 95, 180], [-156, -44, -179, -94]])
            body, old = (self.boxes(s, "Crawl_Loop", index, 1) for s in (staged, self.stock(staged)))
            self.assertEqual([a for a, b in zip(body, old) if a != b], [[-150, -46, -182, 173]])

    def test_crouch_mp_pull(self):
        staged = reader, asset, data, states = self.stage("painwheel", "crouch-mp-pull")
        def payloads(source):
            parts, _ = sa.parse_parts(reader, source[2], source[3]["c.MP"]["tickParts"])
            return [p["payload"] for p in parts]
        new, old = payloads(staged), payloads(self.stock(staged))
        self.assertEqual(new[1:], old[1:])
        # The last hit is now the others' hit with its own damage.
        self.assertEqual([i for i, (a, b) in enumerate(zip(new[0], new[1])) if a != b], [8, 9])
        self.assertEqual(new[0][8:10], old[0][8:10])

    def test_crouch_lp(self):
        staged = self.stage("painwheel", "crouch-lp")
        def timing(source, held):
            """Tick of the first active frame and the tick armor starts, button held or already let go."""
            now, armor, values = 0, None, {flag(22): 1 if held else 0}
            for i in range(len(source[3]["c.WP"]["frames"])):
                parts = self.frame(source, "c.WP", i)
                if parts[0]["payload"][0] & 1:
                    return now + 1, armor
                values[1, 58] = 0
                for part in parts:
                    if part["cond"] and not holds(te.parse_condition(source[0], part["cond"], 0)["steps"][0]["tests"], values):
                        continue
                    values = run(part["expr"], values)
                    values[flag(22)] = 1 if held else 0
                    if armor is None and held and values.get((1, 123)) == 1:
                        armor = now
                now += 0 if values[1, 58] else parts[0]["dur"]
        stock = self.stock(staged)
        self.assertEqual(timing(stock, False)[0] - timing(staged, False)[0], 4)
        self.assertEqual(timing(stock, True), timing(staged, True))

    def test_overdrive(self):
        staged = reader, asset, data, states = self.stage("painwheel", "overdrive")
        stock = self.stock(staged)
        def damage(source):
            out = []
            for name in ("SuperSpinDash_Roll_Start", "SuperSpinDash_RollImpact"):
                span = source[3][name]
                parts = [p for i in range(len(span["frames"])) for p in self.frame(source, name, i)]
                parts += sa.parse_parts(reader, source[2], span["tickParts"])[0]
                out += [int.from_bytes(p["payload"][8:10], "little") for p in parts if p["payload"][0] & 1]
            return out
        self.assertEqual(damage(stock), [2000, 1500, 1000, 225, 175])
        self.assertEqual(damage(staged), [2200, 1650, 1100, 248, 193])
        script = lambda name: data[states[name]["script"][0] + 1:states[name]["script"][1]]
        values = run(self.frame(staged, "SuperSpinDash_Roll_Start", 0)[0]["expr"], {})
        self.assertEqual(run(script("SuperSpinDash_Roll_Start"), values)[1, 61], 23)
        safe = []
        for _ in range(4):
            values = run(script("SuperSpinDash_Roll"), {**values, (1, 61): 0})
            safe.append(values[1, 61])
        self.assertEqual(safe, [23, 23, 0, 0])

    def test_charged_assists(self):
        staged = reader, asset, data, states = self.stage("painwheel", "charged-nail-assists")
        stock = reader, asset, asset.foit, self.table(reader, asset, asset.foit)
        new, old = self.routes(staged, "Assist_Called_DoAction"), self.routes(stock, "Assist_Called_DoAction")
        self.assertEqual([t for t, _ in new[:42]], [t for t, _ in old[:42]])
        self.assertEqual([t for t, _ in new[42:46]], ["s.NailPunch_M_FullCharge"] * 2 + ["s.NailPunch_H_FullCharge"] * 2)
        self.assertEqual(new[46][0], "DashFwd")
        self.assertEqual([t for t, _ in new[47:]], [t for t, _ in old[42:]])
        # Full list in order, as the select screen reads it: stick at the press, and whether 236 was done.
        directions = {8: {5}, 9: set(range(1, 10)), 0: {6}, 1: {3}, 2: {2}, 3: {1}, 4: {4}, 5: {7}, 6: {8}, 7: {9}}
        def chosen(source, down, stick=6, motion=True):
            for t, steps in source:
                stick_ok = any(stick in directions[d] for d in steps[0]["directions"] if d in directions)
                quarter = [s["directions"][0] for s in steps][-3:] == [0, 1, 2]
                if len(steps) > 1 and not (quarter and motion):
                    continue
                if stick_ok and all(accepts(c, 0 if pressed([10] * b + [0], down) else 4)
                                    for b, c in enumerate(steps[0]["buttons"])):
                    return t
        listing = new[:47]
        self.assertEqual([chosen(listing, x) for x in ({LP}, {MP}, {HP}, {LP, MP}, {MP, HP})], [
            "s.NailPunch_W", "s.NailPunch_M", "s.NailPunch_H", "s.NailPunch_M_FullCharge", "s.NailPunch_H_FullCharge"])
        for pair in ({LP, MP}, {MP, HP}, {LP, HP}):
            for stick in range(1, 10):
                self.assertEqual(chosen(listing, pair, stick, False), chosen(old[:42], pair, stick, False), (pair, stick))
        # The select screen's list holds the same conditions at the same positions.
        end, pos, listed = int.from_bytes(data[:4], "little"), 15, []
        self.assertEqual(int.from_bytes(data[13:15], "little"), 47)
        for _ in range(47):
            pos += 1 + data[pos]
            q = te.parse_condition(reader, data, pos)
            pos = q["end"] + 5 + 2 * int.from_bytes(data[q["end"] + 3:q["end"] + 5], "little")
            listed.append([bytes(s["buttons"]) for s in q["steps"]])
        self.assertLessEqual(pos, end)
        self.assertEqual(listed, [[bytes(s["buttons"]) for s in steps] for _, steps in new[:47]])
        for name, button in (("s.NailPunch_M_FullCharge", MP), ("s.NailPunch_H_FullCharge", HP)):
            for i in range(9, 21):
                for part in self.frame(staged, name, i):
                    if part["cond"]:
                        self.assertEqual(te.parse_condition(reader, part["cond"], 0)["steps"][0]["buttons"][button], 10)

    def test_tag_in_grab(self):
        for presets in (("tag-in-grab",), ("half-hatred", "tag-in-grab")):
            staged = self.stage("painwheel", *presets)
            for hatred in (0, 1):
                caught = run(self.frame(staged, "TagIn_Normal_Catch", 0)[0]["expr"], {flag(25): hatred})
                # The throw keeps a tech window only while the tech time is above 0.
                thrown = [r for r in te.split_expressions(self.frame(staged, "j.TagInThrowSuccess", 0)[0]["expr"])
                          if sa.destination_of(r) in ((1, 129), (1, 176)) and record(r)[0] != 8]
                self.assertEqual((caught[1, 129], run(sa.join_expressions(*thrown), caught)[1, 129]), (-10, 0))

    def test_nail_storage(self):
        staged = reader, asset, data, states = self.stage("painwheel", "nail-storage")
        stored, latch, window = flag(29), (1, 172), (1, 171)
        for name in ("s.NailPunch_M", "s.NailPunch_H"):
            routes = self.routes(staged, name)[4:6]
            self.assertEqual([t for t, _ in routes], [name + "_Store"] * 2)
            own = {"s.NailPunch_M": MP, "s.NailPunch_H": HP}[name]
            self.assertEqual({s[0]["buttons"].index(0) for _, s in routes}, {LP, MP, HP} - {own})
            self.assertTrue(all(s[0]["buttons"][own] == 3 for _, s in routes))
            tests = routes[0][1][0]["tests"]
            self.assertTrue(holds(tests, {window: 1, latch: 0, (1, 27): 1}))
            for no in ({window: 0, (1, 27): 1}, {window: 1, latch: 1, (1, 27): 1}, {window: 1, (1, 27): 0}):
                self.assertFalse(holds(tests, no))
            ticks = [p["dur"] or 0 for i in range(len(states[name + "_Store"]["frames"]))
                     for p in self.frame(staged, name + "_Store", i)]
            self.assertEqual(sum(ticks), 11)
            self.assertEqual(run(self.frame(staged, name + "_Store", 0)[0]["expr"], {})[stored], 1)
            # Storing stays open until the throw begins, and closes there.
            self.assertEqual(run(self.frame(staged, name, 23)[0]["expr"], {})[window], 0)
            # Each stage is stored as it was, and the held start then skips every charge frame at that stage.
            for stages in ((0, 0), (1, 0), (1, 1)):
              values = run(self.frame(staged, name + "_Store", 0)[0]["expr"], {(1, 169): stages[0], (1, 170): stages[1]})
              values[1, 27] = 1
              for i in [0, *range(9, 21)]:
                for part in self.frame(staged, name, i):
                    step = te.parse_condition(reader, part["cond"], 0)["steps"][0] if part["cond"] else None
                    if step is None or (step["buttons"][own] in (3, 10) and holds(step["tests"], values)):
                        values = run(part["expr"], values)
                if i:
                    self.assertEqual(values[1, 58], 1, (name, i))
                values[1, 58] = 0
              self.assertEqual((values[1, 169], values[1, 170], values[stored]), (*stages, 0))

    def test_half_hatred(self):
        staged = reader, asset, data, states = self.stage("painwheel", "half-hatred")
        installs = {"s.HatredInstall", "s.HatredInstall_FromGrdFly", "s.HatredInstall_Half", "s.HatredInstall_Half_FromGrdFly"}
        checked = 0
        for name in states:
            routes = [(t, s, w) for (t, s), w in zip(self.routes(staged, name), self.windows(staged, name)) if t in installs]
            if not any("Half" in t for t, *_ in routes):
                continue
            checked += 1
            def used(down, meter, active=0):
                return self.install(routes, [(D, ()), (DB, ()), (B, down)], meter, active)
            self.assertEqual([used(d, 300) for d in ({LK, MK}, {LK, HK}, {MK, HK}, {LK, MK, HK}, {LK}, {LP, MP})],
                             ["one", "one", "two", "one", None, None], name)
            self.assertEqual([used({LK, MK}, 100), used({LK, MK}, 99), used({MK, HK}, 199)], ["one", None, None], name)
            self.assertEqual([used({LK, MK}, 300, 1), used({MK, HK}, 300, 1)], [None, None], name)
        self.assertGreater(checked, 100)
        for name, cost, mark in (("s.HatredInstall", 200, 0), ("s.HatredInstall_Half", 100, 1)):
            values = run(self.frame(staged, name, 0)[0]["expr"], {})
            self.assertEqual(values[flag(26)], mark)
            self.assertEqual(run(self.frame(staged, name, 2)[0]["expr"], {})[1, 170], cost)
        # Attacker flags as the hit scripts read them: Reaper limit, and the ordinary super numbers.
        for on, half, limit in ((0, 0, 0.5), (1, 0, 0.7), (1, 1, 0.6), (0, 1, 0.5)):
            for name in ("s.Scythe_L_Hit", "s.Scythe_M_Hit", "s.Scythe_H_Hit", "j.Scythe_L_Hit", "j.Scythe_M_Hit", "j.Scythe_H_Hit"):
                hits = [p["payload"] for i in range(len(states[name]["frames"])) for p in self.frame(staged, name, i)
                        if p["payload"][0] & 1 and p["payload"][8:10] == (1400).to_bytes(2, "little")]
                self.assertTrue(hits)
                for payload in hits:
                    pos = 30
                    for _ in range(2):
                        c = reader.Cursor(payload, pos)
                        reader.skip_expression(c)
                        lines = te.split_expressions(payload[pos:c.pos])
                        stop = 1 + max(i for i, r in enumerate(lines) if record(r)[1] == (0, flag(0.5)[1])
                                       and record(r)[3] == (1, 159))
                        got = run(sa.join_expressions(*lines[:stop]), {(160, flag(25)[1]): on, (160, flag(26)[1]): half})
                        self.assertAlmostEqual(got[1, 159], limit, 5)
                        pos = c.pos
            plain = not on or half
            loop = run(self.frame(staged, "Gaebolga_Grab_Loop", 0)[0]["expr"], {flag(25): on, flag(26): half})
            self.assertEqual((loop[1, 175], loop[1, 174]), (1, 2) if plain else (2, 3))
            spin = run(self.frame(staged, "s.SuperSpinDash", 0)[0]["expr"], {flag(25): on, flag(26): half})
            self.assertEqual(spin[1, 123], 3 if plain else 4)
            crawl = run(self.frame(staged, "s.Crawl", 29)[0]["expr"], {flag(25): on, flag(26): half})
            self.assertEqual((crawl[1, 169], crawl[1, 158]), (6, 25) if plain else (12, 33))

    def install(self, routes, inputs, meter=300, active=0):
        """The first Hatred Install the inputs start: "one" bar, "two" bars or None."""
        history = ticks(*[(N, ())] * 3, *inputs)
        values = {(1, 66): meter, flag(25): active}
        for now in range(1, len(history) + 1):
            for target, steps, window in routes:
                kept = [r for r in te.split_expressions(steps[0]["tests"]) if record(r)[1] in values]
                if entered(steps, window, history[:now]) and holds(sa.join_expressions(*kept), values):
                    return "one" if "Half" in target else "two"
        return None

    def test_half_hatred_button_order(self):
        staged = reader, asset, data, states = self.stage("painwheel", "half-hatred")
        for name in ("Stand", "s.Fly", "s.Reversals_ForReal"):
            routes = [(t, s, w) for (t, s), w in zip(self.routes(staged, name), self.windows(staged, name)) if "HatredInstall" in t]
            motion = lambda held=(): [(D, held), (D, held), (DB, held), (B, held)]
            press = lambda *downs, held=(): self.install(routes, motion(held) + [(B, {*d, *held}) for d in downs])
            for other, third in ((MK, HK), (HK, MK)):
                # Same tick, either kick first by a tick, and a first kick that is only tapped.
                for downs in ([{LK, other}], [{LK}, {LK, other}], [{other}, {LK, other}], [{LK}, {other}], [{other}, {LK}]):
                    self.assertEqual(press(*downs), "one", (name, downs))
                    # The same with the third kick held from an earlier move.
                    self.assertEqual(press(*downs, held=(third,)), "one", (name, downs, third))
                # The kick on the last tick of down-back, or on the first tick of back.
                for early in ({LK}, {other}):
                    self.assertEqual(self.install(routes, [(D, ()), (DB, ()), (DB, early), (B, {LK, other})]), "one", name)
                    self.assertEqual(self.install(routes, [(D, ()), (DB, ()), (B, early), (B, {LK, other})]), "one", name)
                # Letting go counts too, in either order.
                for downs in ([()], [{other}, ()], [{LK}, ()]):
                    held = motion({LK, other})
                    self.assertEqual(self.install(routes, [(N, {LK, other})] * 9 + held + [(B, d) for d in downs]), "one", (name, downs))
                # The two strong kicks stay two bars, plinked, and with LK held or let go around them.
                for downs in ([{MK, HK}], [{other}, {MK, HK}]):
                    self.assertEqual(press(*downs), "two", (name, downs))
                    self.assertEqual(press(*downs, held=(LK,)), "two", (name, downs))
                    self.assertEqual(self.install(routes, [(N, {LK})] * 9 + motion({LK}) + [(B, d) for d in downs]), "two", name)
                # One kick pressed while the other is let go is not a pair.
                self.assertIsNone(self.install(routes, [(N, {other})] * 9 + motion({other}) + [(B, {LK})]), name)
                # Two ticks apart is no pair in the stock game either.
                self.assertIsNone(press({LK}, {LK}, {LK, other}), name)
            for downs in ([{LK}, {LK, MK, HK}], [{MK}, {LK, MK, HK}], [{MK, HK, LK}]):
                self.assertEqual(press(*downs), "one", (name, downs))

    def test_half_hatred_not_from_dhc(self):
        staged = reader, asset, data, states = self.stage("painwheel", "half-hatred")
        names = list(states)
        stock = self.table(reader, asset, bytes(asset.foit))
        follows = lambda name: names[int.from_bytes(data[states[name]["headerEnd"] + 2:states[name]["headerEnd"] + 4], "little")]
        path = [n for n in names if n.startswith(("DHC", "Offscreen_Idle"))]
        self.assertIn("DHC_EndBranch", path)
        for name in path:
            self.assertEqual(data[states[name]["start"]:states[name]["end"]],
                             asset.foit[stock[name]["start"]:stock[name]["end"]], name)   # as in the game
            self.assertFalse([t for t, _ in self.routes(staged, name) if "Install_Half" in t], name)
            self.assertNotIn("Install_Half", follows(name))
        self.assertEqual(follows("DHC2_ToSuper"), "s.HatredInstall")
        # The game charges one bar for a DHC into the install (the flash is already on); it is still the full version.
        self.assertEqual(run(self.frame(staged, "s.HatredInstall", 0)[0]["expr"], {(1, 71): 1})[flag(26)], 0)
        for flash, cost in ((0, 200), (1, 100)):
            self.assertEqual(run(self.frame(staged, "s.HatredInstall", 2)[0]["expr"], {(1, 71): flash})[1, 170], cost)

    def windows(self, staged, state):
        reader, _, data, states = staged
        return [int.from_bytes(te.parse_condition(reader, data, a + 2)["head"][:2], "little")
                for a, _ in states[state]["transitions"]]

    def test_all_together(self):
        reader, asset, data, states = self.stage(
            "painwheel", "charged-nail-assists", "crawl-height", "crouch-lp", "crouch-mp-pull", "half-hatred", "nail-storage", "overdrive", "tag-in-grab",
            "reaper-l-height", "thresher-reach")
        for name in ("s.NailPunch_M_FullCharge", "s.HatredInstall_Half", "s.NailPunch_H_Store"):
            self.assertIn(name, states)


class JetSuper(Staged):
    def test_counterhit_landing_and_air_option(self):
        ground = self.stage("bigband", "jet-super")
        self.assertNotIn("j.JetSuper", ground[3])
        reader, asset, data, _ = ground
        import jet_super
        combined = jet_super.apply_air(reader, data, asset.art_size)
        air = reader, asset, combined, self.table(reader, asset, combined)
        for staged in (ground, air):
            parts = [p for i in range(len(staged[3]["JetSuper_Land"]["frames"]))
                     for p in self.frame(staged, "JetSuper_Land", i)]
            self.assertEqual(sum(p["dur"] or 0 for p in parts), 32)
            self.assertEqual(run(parts[0]["expr"], {})[1, 132], 1)
            for part in parts[1:]:
                self.assertNotIn((1, 132), run(part["expr"], {}))
        for name in ("JumpFall_Loop", "j.WP"):
            routes = self.routes(air, name)
            ours = [steps for target, steps in routes if target == "j.JetSuper"]
            self.assertTrue(ours)
            self.assertEqual(len(ours), sum(target == "j.Timpani" for target, _ in routes))
            self.assertEqual([s["directions"][0] for s in ours[0]], [B, DB, D])
            self.assertEqual(ours[0][0]["buttons"][KK], 2)
        entry = self.frame(air, "j.JetSuper", 0)[0]
        self.assertEqual([run(entry["expr"], {})[1, v] for v in (59, 158, 159)], [0, 0, 0])
        for name in ("j.JetSuper", "s.JetSuper"):
            offset = air[3][name]["headerEnd"] + 2
            self.assertEqual(struct.unpack_from("<H", air[2], offset)[0], air[3]["JetSuper_Climb"]["id"])

    def test_routes(self):
        staged = reader, asset, data, states = self.stage("bigband", "jet-super")
        stock = self.table(reader, asset, asset.foit)
        started = 0
        for name in stock:
            routes = self.routes(staged, name)
            ours = [i for i, (t, _) in enumerate(routes) if t == "s.JetSuper"]
            jazz = [i for i, (t, _) in enumerate(routes) if t == "s.Horncrush"]
            if name.startswith(("DHC", "Alpha", "Assist_Called")):
                self.assertFalse(ours)
                continue
            self.assertEqual(len(ours), len(jazz), name)
            if not ours:
                continue
            started += 1
            other = [s for t, s in routes if t == "s.JazzCombo"]
            for i, steps in zip(ours, other):
                self.assertEqual(routes[i][1][0]["buttons"][KK], 2)
                self.assertEqual([s["directions"] for s in routes[i][1]], [s["directions"] for s in steps])
            # No 214 special with a single kick is read before it.
            for t, s in routes[:ours[0]]:
                self.assertFalse("FootPedal" in t, (name, t))
        self.assertGreater(started, 100)

    def test_hits_and_recovery(self):
        staged = reader, asset, data, states = self.stage("bigband", "jet-super")
        parts, _ = sa.parse_parts(reader, data, states["JetSuper_Climb"]["tickParts"])
        climb, = [p["payload"] for p in parts if p["payload"][0] & 1]
        last = self.frame(staged, "JetSuper_Leave", 0)[0]["payload"]
        self.assertEqual([int.from_bytes(p[8:10], "little") for p in (climb, last)], [540, 2070])
        # A grounded victim is lifted at his speed; a blocker is not.
        c = reader.Cursor(climb, 30)
        reader.skip_expression(c)
        ground = climb[c.pos:]
        speed = {(129, 158): 12, (129, 159): 20}
        hit = run(ground, speed)
        self.assertEqual((hit[1, 59], hit[1, 93]), (2, 3))
        self.assertGreaterEqual(hit[1, 159], 20)
        blocked = run(ground, {**speed, (1, 7): 1})
        self.assertEqual((blocked.get((1, 59)), blocked[1, 159]), (None, 0))
        # Invulnerable only until he is back: no v61 write in the fall or the landing.
        for name in ("JetSuper_Return", "JetSuper_Land"):
            for i in range(len(states[name]["frames"])):
                for part in self.frame(staged, name, i):
                    self.assertNotIn((1, 61), run(part["expr"], {}))
        self.assertEqual(self.routes(staged, "JetSuper_Return")[-1][0], "JetSuper_Land")
        # He drops in fast and slows down all the way to the ground.
        script, height, falls = states["JetSuper_Return"]["script"], 900, []
        records = [x for x in te.split_expressions(data[script[0] + 1:script[1]]) if sa.destination_of(x) == (1, 159)]
        while height > 0:
            falls.append(-run(sa.join_expressions(*records), {(1, 161): height, **({(1, 159): -falls[-1]} if falls else {})})[1, 159])
            height -= falls[-1]
        self.assertEqual((max(falls), falls[-1], sorted(falls, reverse=True)), (70, 12, falls))
        self.assertLess(len(falls), 32)
        _, entries, _ = sprite_boxes.sprite_entries(reader, data, asset.art_size)
        boxes = lambda name, i: [len(g) for g in entries[struct.unpack_from(
            "<3H", data, states[name]["frames"][i][0])[1] - 1][2]]
        self.assertEqual([boxes("JetSuper_Climb", i)[0] for i in (1, 2, 3)], [3, 3, 3])
        self.assertEqual(boxes("JetSuper_Leave", 1), [1, 0, 0])
        for name in ("JetSuper_Return", "JetSuper_Land"):
            for i in range(1, len(states[name]["frames"])):
                attack, hurt, push = boxes(name, i)
                self.assertEqual((attack, push), (0, 1))
                self.assertGreater(hurt, 0)

    def test_startup_and_exit(self):
        staged = reader, asset, data, states = self.stage("bigband", "jet-super")
        ticks, frozen, quote = 0, 0, None
        values = {}
        for i in range(len(states["s.JetSuper"]["frames"])):
            part = self.frame(staged, "s.JetSuper", i)[0]
            values = run(part["expr"], values)
            if values.get((1, 71)):
                frozen += part["dur"] or 0
            else:
                ticks += part["dur"] or 0
            if part["payload"] == bytes.fromhex("0401a08d4da8"):
                quote = i
                self.assertTrue(values.get((1, 71)))
        # Four ticks before the flash, eight after it, and the flash covers the win pose up to its take-off.
        self.assertEqual((ticks, frozen), (12, 50))
        # The jet shows on the frame that ends the flash or later.
        ends = next(i for i in range(quote, len(states["s.JetSuper"]["frames"]))
                    if run(self.frame(staged, "s.JetSuper", i)[0]["expr"], {}).get((1, 71)) == 0)
        spawns = [i for i in range(len(states["s.JetSuper"]["frames"])) if self.frame(staged, "s.JetSuper", i)[0]["payload"][0] & 2]
        self.assertTrue(spawns and min(spawns) >= ends, (spawns, ends))
        # He faces forward throughout: none of the win pose's turning drawings.
        drawn = [struct.unpack_from("<3H", data, a)[1] for a, _ in states["s.JetSuper"]["frames"]]
        self.assertEqual([r for r in drawn if r], [2, 2, 2, 3, 4, 5, 6, 93, 94, 94, 107, 108, 922, 923, 924, 925, 925])
        # The opponent is frozen for all eight, he is invulnerable in every drawing, and he only moves on the last tick.
        freeze = self.frame(staged, "s.JetSuper", ends)[1]
        self.assertEqual(run(freeze["expr"], {(17, 52): 0})[17, 52], 8)
        after, moved = [], None
        for i in range(ends + 1, len(states["s.JetSuper"]["frames"])):
            part = self.frame(staged, "s.JetSuper", i)[0]
            wrote = run(part["expr"], {})
            if wrote.get((1, 159)) and moved is None:
                moved = sum(after)
            if part["dur"]:
                self.assertEqual(wrote[1, 61], 23)
                after.append(part["dur"])
        self.assertEqual((after, moved), ([4, 3, 1], 7))
        # Off screen: no walls for him, the camera is held one tick after the DHC window, only on point.
        frames = [self.frame(staged, "JetSuper_Leave", i)[0] for i in range(len(states["JetSuper_Leave"]["frames"]))]
        script = states["JetSuper_Leave"]["script"]
        self.assertEqual(run(data[script[0] + 1:script[1]], {(1, 163): 1})[1, 163], 0)
        closes = next(i for i, p in enumerate(frames) if run(p["expr"], {}).get((1, 72)) == 0)
        holds_camera = next(i for i, p in enumerate(frames) if any(
            sa.destination_of(x) == (17, 143) for x in te.split_expressions(p["expr"])))
        self.assertEqual(sum(p["dur"] or 0 for p in frames[closes:holds_camera]), 1)
        speed = run(frames[closes]["expr"], {})
        self.assertGreater(speed[1, 159] * sum(p["dur"] or 0 for p in frames[closes:closes + 6]), 1440)
        self.assertEqual(speed[1, 158], 30)
        for point in (0, 1):
            self.assertEqual(run(sa.join_expressions(
                *[x for x in te.split_expressions(frames[holds_camera]["expr"]) if sa.destination_of(x) != (17, 143)]),
                {(1, 27): point})[1, 174], 32768 * point)

    def test_dhc(self):
        staged = reader, asset, data, states = self.stage("bigband", "jet-super")
        names = list(states)
        follows = lambda n: names[int.from_bytes(data[states[n]["headerEnd"] + 2:][:2], "little")]
        self.assertEqual((follows("DHC4"), follows("DHC4_ToSuper")), ("DHC_OffscreenIdleEnd", "s.JetSuper"))
        self.assertEqual(run(self.frame(staged, "DHC4", 0)[0]["expr"], {})[1, 169], 4)
        for number in (1, 2, 3, 4):
            met = [t for t, steps in self.routes(staged, "DHC_EndBranch") if holds(steps[0]["tests"], {(1, 169): number})]
            self.assertEqual(met, [f"DHC{number}_ToSuper"])
        for name in ("Offscreen_Idle_Loop", "Offscreen_Idle_SingleFrame"):
            found = {}
            for target, steps in self.routes(staged, name):
                found.setdefault(target, []).append(steps)
            self.assertEqual(len(found["DHC4"]), 2)
            for ours, cost, motion in zip(found["DHC4"], found["DHC1"], found["DHC3"]):
                self.assertEqual(ours[0]["tests"], cost[0]["tests"])          # one bar, same DHC rules
                self.assertEqual([s["directions"] for s in ours], [s["directions"] for s in motion])
                self.assertEqual((ours[0]["buttons"][8], ours[0]["buttons"][9]), (2, 10))

    def test_win_lines(self):
        import sound_cues as sc
        for archive, banks in sc.BANKS.items():
            for name, waves in banks.items():
                old = sc.read_bank(GAME / "data01" / archive, name)
                new = sc.add_cue(old, sc.JET_LINES, sc.WIN_LINES, waves)
                added = sc.general_entries(new, sc.JET_LINES, sc.WIN_LINES)
                numbers = [sc.wave_of(e) for e in added]
                self.assertEqual(numbers, [0x156, 0x157, 0x159] if waves else [sc.wave_of(e) for e in sc.general_entries(
                    old, sc.WIN_LINES, sc.WIN_LINES + 1)])
                # Only the count and the new cue differ: the win pose keeps its own lines.
                at, size = new.index(struct.pack("<II", sc.JET_LINES, sc.JET_LINES)), len(new) - len(old)
                self.assertEqual(size, 14 + 56 * len(added))
                self.assertEqual(new[4:at] + new[at + size:], old[4:])
                self.assertEqual(int.from_bytes(new[:4], "little"), int.from_bytes(old[:4], "little") + 1)

    def test_flame_ends(self):
        reader, asset, data, states = self.stage("bigband", "jet-super")
        tag = bytes.fromhex("4a53b17e")
        tags = lambda name: [data[states[name]["start"] + 3 + 4 * i:][:4] for i in range(data[states[name]["start"] + 2])]
        for name in ("s.JetSuper", "JetSuper_Climb", "JetSuper_Leave"):
            self.assertIn(tag, tags(name))
        for name in ("JetSuper_Return", "JetSuper_Land", "s.Hit", "j.Hit", "Stand"):
            self.assertNotIn(tag, tags(name))
        flame = next(t["states"] for t in sa.table_spans(reader, data, asset.art_size).values()
                     if t["states"] and t["states"][0]["name"] == "WinPose_SpaceJazz_Booster")
        def met(cond, values, tagged):
            for test in te.split_expressions(te.parse_condition(reader, cond, 0)["steps"][0]["tests"]):
                if test[0] == 145:
                    self.assertEqual((test[5], test[-4:]), (39, tag))
                    if (test[4] == 32) != tagged:
                        return False
                elif not holds(test, values):
                    return False
            return True
        # Conditions in a child only count when its header kind is 1.
        field = sa.table_spans(reader, data, asset.art_size)[()]["childOffsetFields"][14]
        name = int.from_bytes(data[field:field + 4], "little")
        self.assertEqual(data[name + 1 + data[name]], 1)
        for state in flame:
            frames = [sa.parse_frame(reader, data, f)["parts"] for f in state["frames"]]
            latch, shown = frames[0][1], [p[0]["dur"] for p in frames if p[0]["dur"]]
            self.assertEqual((set(shown), sum(shown)), ({1}, 6 if state is flame[0] else 12))
            checks = [p[1] for p in frames[1:] if len(p) == 2]
            self.assertEqual(len(checks), len(shown))
            for check in checks:
                self.assertEqual(run(check["expr"], {}), {(1, 164): 0, (1, 165): 0, (1, 166): 0, (1, 102): 0})
            # The light is only set before a check in the same tick, so it cannot come back on after one.
            for parts in frames[1:]:
                if len(parts) == 1:
                    self.assertNotIn(b"\x66", [r[-1:] for r in te.split_expressions(parts[0]["expr"] or b"")])
            if state is flame[1]:
                self.assertEqual(sum(b"\x66" in [r[-1:] for r in te.split_expressions(p[0]["expr"] or b"")] for p in frames[1:]), 8)
            for ours in (True, False):        # the super, then the win pose
                values = {(1, 168): 0}
                if met(latch["cond"], values, ours):
                    values = run(latch["expr"], values)
                self.assertEqual(values[1, 168], int(ours))
                self.assertFalse(met(checks[0]["cond"], values, True))
                self.assertEqual(met(checks[0]["cond"], values, False), ours)

    def test_stock_supers_unchanged(self):
        reader, asset, data, states = self.stage("bigband", "jet-super")
        stock = self.table(reader, asset, asset.foit)
        for name in ("s.Horncrush", "Horncrush_Loop", "Horncrush_End", "WinPose_SpaceJazz_Loop", "Intro_Landing_ForReal"):
            self.assertEqual(data[states[name]["start"]:states[name]["end"]],
                             asset.foit[stock[name]["start"]:stock[name]["end"]])


if __name__ == "__main__":
    unittest.main()
