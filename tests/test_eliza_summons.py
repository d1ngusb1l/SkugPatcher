"""Offline checks of Eliza's stronger summons, read back from staged data."""
import struct
import unittest

from test_painwheel_and_jet import GAME, HK, HP, LK, MK, Staged, accepts, flag, holds, number, record, run, ticks
from build_stitch import C, E
import compile_preset as cp
import state_append as sa
import transition_edits as te

SUMMONS = {"s.ServantSummon_L": (32, LK), "s.ServantSummon_M": (34, MK), "s.ServantSummon_H": (35, HK)}
EX, BUSY = flag(12), flag(24)
var = lambda n: (1, n)
LIFE, PAID, POINT = (9, 64), var(174), var(27)


def whole(blob, values):
    """run(), one operation at a time, with division and rounding added."""
    for r in sa.split_records(blob):
        op, left, right, dest = record(r)
        read = lambda ref: struct.unpack("<f", struct.pack("<I", ref[1]))[0] if ref[0] == 0 else values.get(ref, 0)
        if op in (5, 7):
            values = {**values, dest: read(left) / read(right) if op == 5 else int(read(left))}
        else:
            values = run(r, values)
    return values


@unittest.skipUnless((GAME / "data01/characters-foits.gfs").exists(), "stock game required")
class Summons(Staged):
    def setUp(self):
        self.staged = self.stage("eliza", "summon-ex")
        reader, asset, data, table = self.staged
        self.stock = reader, asset, asset.foit, self.table(reader, asset, asset.foit)

    def child(self, staged, child, state):
        reader, asset, data, _ = staged
        tables = sa.table_spans(reader, data, asset.art_size)
        spans = next(t for p, t in tables.items() if len(p) == 1 and p[0][0] == child)["states"]
        return [sa.parse_frame(reader, data, f)["parts"] for f in next(s for s in spans if s["name"] == state)["frames"]]

    def condition_of(self, part):
        return te.parse_condition(self.staged[0], part["cond"], 0)["steps"][0]["tests"]

    def scripts(self, payload):
        cursor, out = self.staged[0].Cursor(payload, 30), []
        for _ in range(2):
            start = cursor.pos
            self.staged[0].skip_expression(cursor)
            out.append(payload[start:cursor.pos])
        return out

    def play(self, state, history, point=1):
        """Ticks on which the kick is taken, and the tick and flag of the servant's spawn."""
        child, now, taken, spawned = SUMMONS[state][0], 0, [], []
        values = {POINT: point, LIFE: 5000}
        for i in range(len(self.staged[3][state]["frames"])):
            parts = self.frame(self.staged, state, i)
            if parts[0]["dur"] is not None:
                now += 1
            for p in parts:
                if p["payload"][:3] == bytes([2, 65, 0]):
                    step, = te.parse_condition(self.staged[0], p["cond"], 0)["steps"]
                    if holds(step["tests"], values) and all(map(accepts, step["buttons"], history[now - 1][1])):
                        taken.append(now)
                        values = run(p["expr"], values)
                elif p["payload"][:3] == bytes([2, child, 0]) and holds(self.condition_of(p), values):
                    spawned.append((now, run(p["payload"][12:-1], {})[EX]))
            if i == 0:
                values = {**values, PAID: run(parts[0]["expr"], {PAID: 1})[PAID]}
            if parts[0]["dur"] is not None:
                now += parts[0]["dur"] - 1
        return taken, spawned, values[LIFE]

    def test_window(self):
        for state, (_, own) in SUMMONS.items():
            for kick in (LK, MK, HK):
                for second in range(2, 19):
                    # The move's own kick on tick 1, let go for a tick unless the second kick is another button.
                    downs = [{own} if t == 1 else set() for t in range(1, 60)]
                    downs[second - 1] = {kick}
                    if second == 2 and kick == own:
                        continue                                    # the same button cannot go down twice in a row
                    taken, spawned, life = self.play(state, ticks(*[(5, d) for d in downs]))
                    good = 2 <= second <= 15
                    self.assertEqual((taken, life), ([second], 4500) if good else ([], 5000), (state, kick, second))
                    self.assertEqual([f for _, f in spawned], [int(good)])
                    self.assertEqual(spawned[0][0], {"L": 16, "M": 18, "H": 17}[state[-1]])      # ticks that passed before
            held = ticks(*[(5, {own})] * 60)
            self.assertEqual(self.play(state, held)[0], [])
            punch = ticks((5, {own}), *[(5, {HP} if t % 2 else set()) for t in range(60)])
            self.assertEqual(self.play(state, punch)[0], [])
            mash = ticks(*[(5, {own} if t % 2 else set()) for t in range(1, 60)])
            self.assertEqual((len(self.play(state, mash)[0]), self.play(state, mash)[2]), (1, 4500))
            self.assertEqual(self.play(state, mash, point=0)[0], [])

    def test_cost(self):
        pay = self.frame(self.staged, "s.ServantSummon_L", 3)[1]["expr"]
        for life in (1, 100, 500, 501, 9000):
            axe = run(self.frame(self.stock, "s.Sek_Axe_ForReal", 2)[0]["expr"], {POINT: 1, LIFE: life})
            self.assertEqual(run(pay, {LIFE: life})[LIFE], axe[LIFE])

    def test_blood(self):
        """One of Sekhmet's own orbs on each side, with a short life and out of her reach; hers are unchanged."""
        def states(staged):
            reader, asset, data, _ = staged
            found = next(t for p, t in sa.table_spans(reader, data, asset.art_size).items() if len(p) == 1 and p[0][0] == 65)["states"]
            return data, {s["name"]: s for s in found}, [s["name"] for s in found]
        def play(blob, values):
            for r in sa.split_records(blob):
                op, left, right, dest = record(r)
                read = lambda ref: 0.5 * number(ref) if ref[0] == 4 else number(ref) if not ref[0] & 1 and ref[0] in (0, 36) else values.get(ref, 0)
                if op in (5, 35, 38):
                    x, y = read(left), read(right)
                    values = {**values, dest: (x / y if y else 0) if op == 5 else 0 if op == 38 else int(x == y)}
                else:
                    known = {left: read(left), right: read(right)} if 4 in (left[0], right[0]) else {}
                    values = run(r, {**values, **known})
            return values
        (_, new, names), (_, old, _) = states(self.staged), states(self.stock)
        start = {var(160): 1000, var(161): 214, var(164): 0.8, var(168): 0, EX: 1}
        mine, theirs = (self.child(s, 65, "Blood_Init")[0][2]["expr"] for s in (self.staged, self.stock))
        a, b = play(mine, start), play(theirs, start)
        self.assertEqual(a[EX], 0)                         # a mark left by an earlier orb is taken off
        self.assertEqual({k: v for k, v in a.items() if k != EX}, {k: v for k, v in b.items() if k != EX})
        self.assertEqual(b[var(99)], 720)
        ours = play(mine, {**start, var(168): -12345, EX: 0})
        self.assertEqual([ours[k] for k in (EX, var(160), var(161), var(158), var(159), var(99))], [1, 1000, 214, 10, 6, 66])
        self.assertEqual((ours[(9, 139)], ours[var(173)]), (b[(9, 139)], b[var(173)]))        # counted, then taken off as it expires
        reader = self.staged[0]
        for (p, q), (x, y) in zip(new["Blood_Ground_Loop"]["transitions"], old["Blood_Ground_Loop"]["transitions"], strict=True):
            after, before = self.staged[2][p:q], self.stock[2][x:y]
            target = names[int.from_bytes(after[:2], "little")]
            if target in ("Blood_Ground_Collected", "Blood_To_Eliza_Prep"):
                was, now = (te.parse_condition(reader, r, 2)["steps"][0]["tests"] for r in (before, after))
                extra = sa.split_records(now)[-1:]
                self.assertEqual(len(sa.split_records(now)), len(sa.split_records(was)) + 1)
                self.assertTrue(holds(sa.join_expressions(*extra), {}) and not holds(sa.join_expressions(*extra), {EX: 1}))
            else:
                self.assertEqual(after, before)
        payload = self.frame(self.staged, "s.ServantSummon_L", 3)[1]["payload"]
        size = struct.unpack_from("<2i", payload, 3)
        self.assertEqual(size, (-40, -150))
        self.assertEqual(payload.count(struct.pack("<H2iB", 65, 40, -150, 2)), 1)

    def test_timing_is_stock(self):
        length = lambda staged, s: [(f, sum(p["dur"] or 0 for p in self.frame(staged, s, f)[:1])) for f in range(len(staged[3][s]["frames"]))]
        for state in SUMMONS:
            self.assertEqual(sum(d for _, d in length(self.stock, state)), sum(d for _, d in length(self.staged, state)))

    def test_only_these_states_changed(self):
        reader, asset, data, _ = self.staged
        before, after = (sa.table_spans(reader, d, asset.art_size) for d in (asset.foit, data))
        self.assertEqual(list(before), list(after))
        changed = {(p[0][0] if p else None, a["name"]) for p in before for a, b in
                   zip(before[p]["states"], after[p]["states"], strict=True)
                   if asset.foit[a["start"]:a["end"]] != data[b["start"]:b["end"]]}
        self.assertEqual(changed, {(None, s) for s in (*SUMMONS, "TagIn_Normal")} | {(32, "Summon_Chaise_Spawn"), (35, "AlbusGrab_Hit"), (65, "Blood_Init"), (65, "Blood_Ground_Loop")} | {
            (34, "HoraceDive_" + s) for s in ("Spawn", "Solo_Loop", "Solo_Land", "Leave_Prep", "Leave_Loop")})

    def test_chaise(self):
        stock, new = self.child(self.stock, 32, "Summon_Chaise_Spawn")[3], self.child(self.staged, 32, "Summon_Chaise_Spawn")[3]
        self.assertEqual(new[0], stock[0])
        self.assertTrue(holds(self.condition_of(new[1]), {EX: 1}) and not holds(self.condition_of(new[1]), {}))
        old, hit = bytearray(stock[0]["payload"][1:28]), new[1]["payload"][1:28]
        old[7:9] = (1450).to_bytes(2, "little")
        self.assertEqual(hit, bytes(old))
        reader = self.staged[0]
        annie = cp.Asset(reader, GAME, "annie")
        table = {s["name"]: s for s in sa.table_spans(reader, annie.foit, annie.art_size)[()]["states"]}
        meteor = sa.parse_frame(reader, annie.foit, table["s.MeteorRight"]["frames"][19])["parts"][0]["payload"]
        for mine, theirs in zip(self.scripts(new[1]["payload"]), self.scripts(meteor)):
            for start in ({var(83): 1}, {var(83): 1, var(7): 1}):
                a, b = run(mine, start), run(theirs, start)
                self.assertEqual([a.get(var(n)) for n in (52, 59, 63, 93, 158, 159)], [b.get(var(n)) for n in (52, 59, 63, 93, 158, 159)])
                self.assertEqual((a[var(83)], var(89) in a), (1, False))

    def test_horace(self):
        frames, stock = (self.child(s, 34, "HoraceDive_Spawn") for s in (self.staged, self.stock))
        self.assertEqual([f[0] for i, f in enumerate(frames) if i != 1], [f[0] for i, f in enumerate(stock) if i != 1])
        for x in (300, 1800, 3500):
            for facing in (1, -1):
                for gap in (700, 722, 723, 900):
                    values = {var(17): gap + 64 - 25, var(56): 1, (9, 161): 64, (9, 160): x, (9, 56): facing}
                    old, plain = whole(stock[1][0]["expr"], values), whole(frames[1][0]["expr"], values)
                    self.assertEqual((plain[var(160)], plain[var(161)], var(163) in plain), (old[var(160)], old[var(161)], False))
                    got, travel = whole(frames[1][0]["expr"], {**values, EX: 1}), facing * 19 * -(-gap // 38)
                    self.assertEqual((got[var(160)], got[var(163)]), (min(max(old[var(160)] + travel, 100), 3650) + travel, 0))
                    turned = whole(frames[4][1]["expr"], {var(56): facing, var(158): 19})
                    self.assertEqual([turned[var(n)] for n in (56, 158, 61, 163)], [-facing, -19, 23, 0])
        payload = frames[4][1]["payload"]
        self.assertEqual(int.from_bytes(payload[8:10], "little"), 1050)
        for mine, theirs in zip(self.scripts(payload), self.scripts(stock[4][0]["payload"])):
            self.assertAlmostEqual(run(mine, {var(83): 1})[var(83)], 0.8, 5)
            self.assertAlmostEqual(run(mine, {var(83): .5})[var(83)], 0.5, 5)
            drop = lambda v: {k: x for k, x in v.items() if k != var(83)}
            self.assertEqual(drop(run(mine, {})), drop(run(theirs, {})))
        for state in ("Solo_Loop", "Solo_Land", "Leave_Prep", "Leave_Loop"):
            for parts in self.child(self.staged, 34, "HoraceDive_" + state):
                self.assertEqual(run(parts[0]["expr"], {EX: 1})[var(61)], 23)
                self.assertNotIn(var(61), run(parts[0]["expr"], {}))

    def test_albus(self):
        new, old = (self.child(s, 35, "AlbusGrab_Hit")[8][0]["expr"] for s in (self.staged, self.stock))
        scale = (65, 83)
        for start in (1, .7, .3):
            self.assertAlmostEqual(run(new, {scale: start, EX: 1})[scale], start, 5)
            a, b = run(new, {scale: start}), run(old, {scale: start})
            self.assertAlmostEqual(a[scale], b[scale], 5)
            self.assertEqual({k: v for k, v in a.items() if k != var(175)}, {k: v for k, v in b.items() if k != var(175)})

    def test_tag_in_clears_the_flag(self):
        parts = self.frame(self.staged, "TagIn_Normal", 3)
        clear = sa.expressions([E(1, C(0), C(0), [32, EX[1]])])
        self.assertEqual(sum(p["payload"].count(clear) for p in parts), 1)


if __name__ == "__main__":
    unittest.main()
