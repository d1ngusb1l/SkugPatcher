"""Offline checks of the counterhit, held release, airborne grab and DHC window changes, read back from staged data."""
import os
from pathlib import Path
import sys
import unittest
import unittest.mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "patcher"))
import compile_preset as cp
import frame_scripts
import hit_prepends
import stage_stun
import state_append
import transition_edits

GAME = Path(os.environ.get("SKUG_GAME", ROOT.parent / "runtime/fresh-install"))
FILIA_AIR = "air-dashes", "jhk-overhead", "airball-cancels"


def run(expressions, values):
    """Evaluate the assignments and conditional writes the scripts use."""
    values = dict(values)
    def read(ref):
        return values.get(tuple(ref), 0) if ref[0] != 0 else cp.number(ref[1])
    for e in expressions:
        x, y = read(e["left"]), read(e["right"])
        if e["opcode"] in (14, 15):
            if bool(y) == (e["opcode"] == 14):
                values[tuple(e["destination"])] = x
        else:
            values[tuple(e["destination"])] = {1: x, 2: x+y, 3: x-y, 4: x*y, 11: max(x, y), 12: min(x, y)}[e["opcode"]]
    return values


def transitions(reader, data, art_size, name):
    """Each route of a root state: target, first step's tests as (opcode, left operand), and its other bytes."""
    state, = [s for s in state_append.root_spans(reader, data, art_size)["states"] if s["name"] == name]
    out = []
    for start, end in state["transitions"]:
        condition = transition_edits.parse_condition(reader, data, start + 2)
        tests = [(r[4], (r[0], r[5] if r[0] & 1 else int.from_bytes(r[5:9], "little")))
                 for r in transition_edits.split_expressions(condition["steps"][0]["tests"])]
        out.append((data[start:start + 2], tests, [s["buttons"] for s in condition["steps"]]))
    return out


@unittest.skipUnless((GAME / "data01/characters-foits.gfs").exists(), "stock game required")
class InboxMoves(unittest.TestCase):
    def staged(self, character, *presets):
        reader = cp.load_reader(cp.default_reader())
        asset = cp.Asset(reader, GAME, character)
        patch = {"version": 1, "foitSha256": asset.sha256, "edits": []}
        for preset in presets:
            compiled, _ = cp.compile_preset(reader, GAME, cp.load_preset(ROOT / f"presets/{character}/{preset}.preset.json"))
            for key, value in compiled.items():
                if isinstance(value, list):
                    patch.setdefault(key, []).extend(value)
        return reader, asset, bytes(stage_stun.stage(reader, asset.foit, asset.art_size, patch))

    def test_brass_knuckles_counterhit(self):
        reader, asset, data = self.staged("bigband", "knuckles-counterhit")
        def scripts(source):
            return {(h["part"], s["slot"]): s["expressions"]
                    for h in hit_prepends.hit_catalog(reader, source, asset.art_size)
                    if not h["entityPath"] and h["state"] == "BrassKnuckles_Punch"
                    for s in h["hitScriptData"]["scripts"]}
        stock, new = scripts(asset.foit), scripts(data)
        self.assertEqual(stock.keys(), new.keys())
        for (part, slot), expressions in new.items():
            for blocked in (0, 1):
                for counter, assist in ((0, 0), (1, 0), (0, 1), (1, 1)):
                    start = {(1, 7): blocked, (1, 70): counter, (1, 94): assist}
                    want = run(stock[part, slot], start)
                    if part and counter and not blocked and not assist:
                        want.update({(1, 52): 26, (129, 52): 26, (1, 93): 8})
                        if part == 1:
                            want.update({(1, 52): 39, (129, 52): 29, (1, 158): -85, (1, 159): 25.5})
                    self.assertEqual(run(expressions, start), want, (part, slot, blocked, counter, assist))

    def test_eliza_held_release(self):
        reader, asset, data = self.staged("eliza", "air-super-held-bounce")
        parts = [p for p in frame_scripts.catalog(reader, data, asset.art_size)
                 if not p["entityPath"] and p["state"] == "j.BirdDive_Slam" and p["frame"] == 5]
        stock = asset.part(asset.state("j.BirdDive_Slam"), 5)
        self.assertEqual([p["duration"] for p in parts], [stock["duration"]] * 2)
        normal = run(parts[0]["expressions"], {(1, 56): 1})
        self.assertEqual(normal, run(stock["expressions"], {(1, 56): 1}))
        self.assertEqual((normal[65, 159], normal[65, 176]), (-1, 6))
        bounce = run(parts[1]["expressions"], normal)
        self.assertEqual([bounce[65, v] for v in (56, 93, 158, 159, 174, 175, 176)], [-1, 3, -1, 45, 0, 0, 3])
        step, = parts[1]["condition"]["steps"]
        self.assertEqual({i: b for i, b in enumerate(step["buttons"]) if b != cp.IGNORED}, {cp.BUTTONS["HK"]: cp.HELD})
        self.assertEqual((parts[1]["condition"]["flags"], step["tests"]), (0, []))

    def test_mortuary_drop_contacts(self):
        reader, asset, data = self.staged("valentine", "mortuary-drop")
        codes = {h["state"]: list(data[h["offset"]+23:h["offset"]+27])
                 for h in hit_prepends.hit_catalog(reader, data, asset.art_size) if not h["entityPath"]
                 and h["state"] in ("IzunaDrop_GrabAttempt", "Operation_GrabAttempt")}
        self.assertEqual(codes, dict.fromkeys(("IzunaDrop_GrabAttempt", "Operation_GrabAttempt"), [3, 2, 3, 2]))

    def test_carpal_pummel_window(self):
        reader, asset, data = self.staged("marie", "carpal-pummel-dhc-bounce")
        parts = {p["frame"]: p for p in frame_scripts.catalog(reader, data, asset.art_size)
                 if not p["entityPath"] and p["state"] == "s.GiantFist" and p["part"] == 0}
        writes = {f: cp.number(e["left"][1]) for f, p in parts.items() for e in p["expressions"]
                  if e["destination"] == (1, 176) and f and f >= 18}
        self.assertEqual(writes, {18: 2, 24: 0})
        self.assertEqual(sum(parts[f]["duration"] or 1 for f in range(18, 24)), 24)

    def test_carpal_pummel_bounce_facing(self):
        reader, asset, data = self.staged("marie", "carpal-pummel-dhc-bounce")
        here = lambda e: e["state"] == "Fist_DHCBounce" and e["frame"] == 0
        part, = [p for p in frame_scripts.catalog(reader, data, asset.art_size) if here(p)]
        hit, = [h for h in hit_prepends.hit_catalog(reader, data, asset.art_size) if here(h)]
        for facing in (1, -1):
            child = run(part["expressions"], {(1, 56): facing})
            self.assertEqual((child[1, 56], child[1, 170]), (1, facing))
            for script in hit["hitScriptData"]["scripts"]:
                victim = run(script["expressions"], {(129, 170): facing, (1, 83): 1})
                # Speed is relative to the child's facing (right), so a positive one moves the victim left.
                self.assertEqual((victim[1, 158], victim[1, 159], victim[1, 93]), (-facing, 35, 3))

    def test_a_train_l_stage(self):
        reader, asset, data = self.staged("bigband", "a-train-l-stage")
        self.assertEqual(sum(a != b for a, b in zip(asset.foit, data)), 1)
        part, = [p for p in frame_scripts.catalog(reader, data, asset.art_size) if not p["entityPath"]
                 and p["state"] == "s.TakeTheATrain_GroundGrab_Success" and p["frame"] == 0]
        self.assertEqual([cp.number(e["left"][1]) for e in part["expressions"] if e["destination"] == (1, 136)], [2])

    def test_filia_air_options(self):
        reader, asset, data = self.staged("filia", *FILIA_AIR)
        flag = lambda n: (32, cp.bits(n))
        old = {(p["entityPath"], p["state"], p["frame"], p["part"]): p for p in asset.parts}
        new = {(p["entityPath"], p["state"], p["frame"], p["part"]): p
               for p in frame_scripts.catalog(reader, data, asset.art_size)}
        plain = lambda p: ([{k: v for k, v in e.items() if k != "leftOffset"} for e in p["expressions"]],
                           p["duration"], p["condition"])
        changed = {k[1:] for k in new if k not in old or plain(old[k]) != plain(new[k])}
        config = cp.load_preset(ROOT / "presets/filia/air-dashes.preset.json")
        boxes = [tuple(x) for x in config["hitboxFrames"]]
        self.assertEqual(changed, {(*x, 0) for x in boxes} | {(n, 0, 0) for n in config["resets"]} | {
            ("AirDash_ForReal", 0, 0), ("AirBackdash_ForReal", 0, 0), ("j.Short", 0, 1), ("j.Short", 0, 2),
            ("j.RH", 0, 1), ("j.RH", 8, 1), ("SpineDash_End_AirDash_OnHit", 0, 0), ("SpineDash_End_AirDash_OnBlock", 0, 0)})

        def play(*steps, state=None):
            """Run only the writes to the dash count and its flags, in state order."""
            state = dict(state or {})
            for name, frame in steps:
                for e in new[(), name, frame, 0]["expressions"]:
                    where = tuple(e["destination"])
                    if where == (34, cp.bits(32)):
                        state = {k: v for k, v in state.items() if not (k[0] == 32 and 32 <= cp.number(k[1]) < 64)}
                    elif where == (1, 125) and e["opcode"] == 8:
                        state[1, 125] = 2
                    elif where == (1, 125) or where in map(flag, (33, 34, 64, 66)):
                        state = run([e], state)
            return state
        jump, dash, back = ("Jump_Start", 0), ("AirDash_ForReal", 0), ("AirBackdash_ForReal", 0)
        cancel, blocked = ("SpineDash_End_AirDash_OnHit", 0), ("SpineDash_End_AirDash_OnBlock", 0)
        left = lambda *steps: play(*steps)[1, 125]
        self.assertEqual([left(jump), left(jump, dash), left(jump, dash, dash), left(jump, back, dash)], [2, 1, 0, 0])
        for box in boxes:
            self.assertEqual([left(jump, box), left(jump, box, box, box), left(jump, box, dash), left(jump, dash, box),
                              left(jump, dash, dash, box, box), left(jump, box, jump)], [1, 1, 0, 0, 0, 2], box)
        for reset in config["resets"]:
            self.assertEqual([left(jump, dash, (reset, 0)), left(jump, (reset, 0), ("j.Jab", 6)),
                              left(jump, (reset, 0), dash)], [1, 1, 0], reset)
        ball = ("SpineDash_Loop_Air", 1)
        first = play(jump, ball, cancel, dash)
        self.assertEqual((first.get(flag(64), 0), first[1, 125]), (0, 0))
        second = play(jump, ball, blocked, dash, state=first)
        self.assertEqual((second[flag(64)], second[1, 125]), (1, 0))
        self.assertEqual(left(jump, dash, ball, cancel), 1)     # grounded route: one dash back
        self.assertEqual(left(jump, dash, ball, cancel, dash), 0)

        test = lambda p: [(e["opcode"], tuple(e["left"])) for e in p["condition"]["steps"][0]["tests"]]
        self.assertEqual(test(new[(), "j.RH", 8, 1]), [(18, flag(34))])
        kicks = {h["part"]: h for h in hit_prepends.hit_catalog(reader, data, asset.art_size)
                 if not h["entityPath"] and h["state"] == "j.RH"}
        raw = {part: bytearray(data[h["offset"]:h["offset"] + h["size"]]) for part, h in kicks.items()}
        self.assertEqual((raw[0][6], raw[1][6]), (3, 1))
        raw[1][6] = 3
        self.assertEqual(raw[0], raw[1])

        tables = {name: transitions(reader, source, asset.art_size, "SpineDash_End_Air")
                  for name, source in (("old", asset.foit), ("new", data))}
        added = [r for r in tables["new"] if r not in tables["old"]]
        self.assertEqual((len(tables["new"]) - len(tables["old"]), len(added)), (2, 2))
        index = tables["new"].index(added[0])
        for route, stock in zip(added, tables["new"][index - 2:index]):
            self.assertEqual(route[0], stock[0])
            self.assertEqual([x for x in route[1] if x not in stock[1]], [(21, (1, 5))])
            self.assertEqual([x for x in stock[1] if x not in route[1]], [(17, (1, 125))])

    def test_filia_air_options_in_any_order(self):
        whole = self.staged("filia", *FILIA_AIR)[2]
        self.assertEqual(self.staged("filia", *reversed(FILIA_AIR))[2], whole)

    def test_filia_overhead_alone_reads_its_own_flag(self):
        """The one stock air dash has to set the flag the overhead tests."""
        reader, asset, data = self.staged("filia", "jhk-overhead")
        parts = {(p["state"], p["frame"], p["part"]): p for p in frame_scripts.catalog(reader, data, asset.art_size)
                 if not p["entityPath"]}
        used = lambda p, key: [tuple(e[key]) for e in p if tuple(e[key]) == (32, cp.bits(34))]
        self.assertTrue(used(parts["j.RH", 8, 1]["condition"]["steps"][0]["tests"], "left"))
        for name in ("AirDash_ForReal", "AirBackdash_ForReal"):
            self.assertEqual(len(used(parts[name, 0, 0]["expressions"], "destination")), 1)

    def test_chair_changes_in_any_order(self):
        names = "chair-clears-projectiles", "h-hurl-assist-cooldown"
        self.assertEqual(self.staged("beowulf", *names)[2], self.staged("beowulf", *reversed(names))[2])

    def test_filia_flags_are_free(self):
        """No flag the preset adds may already have a meaning in stock, for her or for her child objects.

        Ringlet Spike's object keeps its once-per-combo limit in her flag 65, which it reaches as its owner's (40)."""
        reader, asset, data = self.staged("filia", *FILIA_AIR)
        def flags(source):
            seen, read = {}, reader.read_expression
            def record(cursor, *args, **kwargs):
                start = cursor.pos
                seen[start] = read(cursor, *args, **kwargs)
                return seen[start]
            sprites, offset = reader.frame_table(source, asset.art_size)
            # Read the file directly: the staging walk is cached and would skip the child objects.
            with unittest.mock.patch.object(reader, "read_expression", record):
                reader.read_move_table(reader.Cursor(source, offset), len(source), len(sprites), True)
            return {(ref[0], cp.number(ref[1])) for records in seen.values() for e in records
                    for ref in (e["left"], e["right"], e.get("destination")) if ref and ref[0] in (32, 40)}
        stock = flags(asset.foit)
        self.assertIn((40, 65), stock)
        added = {n for kind, n in flags(data) - stock if kind == 32}
        self.assertEqual(len(added), 3)
        self.assertFalse(added & {n for _, n in stock})


if __name__ == "__main__":
    unittest.main()
