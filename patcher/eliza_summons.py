"""Eliza: pressing kick again early in 236K pays health for a stronger summon (preset kind ``summon-ex``).

The kick is read on single ticks 2 to 15 of the move, all before the servant is spawned (tick 17, 19 and 18 for LK, MK and HK), and only on point: an
assist would pick up the partner's buttons. The state keeps the result in v174, and the spawn script hands it to
the servant as flag 12 of the servant itself, so Eliza needs no flag. Objects are pooled, so every other spawn of
the same servant clears that flag.

LK (chaise, child 32) hits with the scripts of Annie's Meteor Strike, minus its damage scaling and meter gain.
MK (Horace, child 34) starts as far beyond the stock landing spot as he normally travels, comes back towards
Eliza and lands on that spot. HK (Albus, child 35) keeps the victim's damage scaling as it is.
"""
import struct

import state_append as sa
import transition_edits as te
from build_stitch import C, E, V

ASSIGN, ADD, SUBTRACT, MULTIPLY, DIVIDE, WHOLE, MOST, LEAST, SET_IF, IS_EQUAL = 1, 2, 3, 4, 5, 7, 11, 12, 14, 35
EQUAL, NOT_EQUAL = 18, 21
OWNER, VICTIM = 9, 65
ON_POINT, FACING, INVINCIBLE, LIFE, SCALE, X_SPEED, Y_SPEED, X, Y, WALLS, METER = 27, 56, 61, 64, 83, 158, 159, 160, 161, 163, 89
PAID, SCRATCH, START = 174, 175, 176
ORB_KIND, ORB_TICKS, TEMP = 168, 99, 176                 # of a blood orb
OURS = -12345                                         # kind of the orbs made here
ANY_KICK, DOWN_NOW, READ_NO_BUTTONS = 6, 0, 4
CHAISE, HORACE, ALBUS, BLOOD = 32, 34, 35, 65
SUMMONS = {"s.ServantSummon_L": CHAISE, "s.ServantSummon_M": HORACE, "s.ServantSummon_H": ALBUS}
FIRST_TICK = 2
LEFT_STOP, RIGHT_STOP = 100, 3650                     # where the walls hold Horace on the 3750 wide stage
EX = [32, C(12)[1]]                                   # the servant's own flag


def one(*spec):
    return sa.expressions([E(*spec)])


def test(left, opcode, value):
    return one(opcode, left, C(0), C(value), True)


def same(record):
    """A record without its "more follow" bit."""
    return bytes([*record[:3], record[3] & ~2, *record[4:]])


def records(blob):
    return [same(r) for r in sa.split_records(blob)] if blob else []


def part(cond, expr=b"", payload=b"\0"):
    return {"cond": cond, "hdr": [2, 0, 128 if expr else 0], "expr": expr, "dur": None, "extra": b"", "payload": payload}


def hit_scripts(reader, payload):
    """Both hit scripts (airborne and grounded victim) of a payload."""
    cursor, out = reader.Cursor(payload, 30), {}
    if payload[28] & 15 != 3:
        raise ValueError("Expected a hit with two scripts")
    for slot in (0, 1):
        start = cursor.pos
        reader.skip_expression(cursor)
        out[slot] = bytes(payload[start:cursor.pos])
    return out


def compile_summons(asset, preset):
    import compile_preset as cp
    if asset.sha256 != preset["foitSha256"]:
        raise cp.PresetError("Recheck Eliza's summons against this FOIT")
    if not 1 <= preset["windowTicks"] <= 14:
        raise cp.PresetError("The summons only have room for a 14 tick window")
    cost, source = preset["health"], preset["costFrom"]
    stab = asset.part(asset.state(source["state"]), source["frame"])
    if not any(e["opcode"] == ASSIGN and e["left"] == (0, cp.bits(cost)) for e in stab["expressions"]):
        raise cp.PresetError("The health cost no longer matches the Sekhmet move")
    hit = preset["chaise"]["hitFrom"]
    donor = cp.Asset(asset.reader, asset.game, hit["character"])
    if donor.sha256 != hit["foitSha256"]:
        raise cp.PresetError("Recheck the copied hit against its FOIT")
    state = donor.state(hit["state"])
    span = sa.table_spans(asset.reader, donor.foit, donor.art_size)[()]["states"][state["stateId"]]
    payload = sa.parse_frame(asset.reader, donor.foit, span["frames"][hit["frame"]])["parts"][0]["payload"]
    scripts = {}
    for slot, blob in hit_scripts(asset.reader, payload).items():
        found = records(blob)
        cut = [i for i, r in enumerate(found) if sa.destination_of(r) == (1, METER)]
        limit = [i for i, r in enumerate(found) if sa.destination_of(r) == (1, SCALE)]
        # Two records work out the scaling in v159 before v83 takes it. The launch overwrites v159 later.
        if cut != [0] or len(limit) != 1 or any(sa.destination_of(r) != (1, Y_SPEED) for r in found[limit[0] - 2:limit[0]]):
            raise cp.PresetError("The copied hit changed")
        drop = {0, limit[0] - 2, limit[0] - 1, limit[0]}
        scripts[str(slot)] = sa.join_expressions(*[r for i, r in enumerate(found) if i not in drop]).hex()
    return {"edits": [], "stateAppends": [{"kind": "elizaSummons", "config": {
        "windowTicks": preset["windowTicks"], "health": cost, "blood": preset["blood"],
        "chaise": {"damage": preset["chaise"]["damage"], "scripts": scripts}, "horace": preset["horace"]}}]}


def apply(reader, data, art_size, cfg):
    data = bytes(data)
    tables = sa.table_spans(reader, data, art_size)
    states = {(path[0][0] if path else None, s["name"]): s for path, t in tables.items() if len(path) < 2 for s in t["states"]}
    parse = lambda child, name: [sa.parse_frame(reader, data, f) for f in states[child, name]["frames"]]
    template = next(p["cond"] for p in parse(None, "s.ServantSummon_L")[5]["parts"] if p["cond"])
    when = lambda *tests: sa.condition_with_tests(reader, template, sa.join_expressions(*tests))
    changes = []

    def write(child, name, frames):
        state = states[child, name]
        changes.append((state["start"], state["end"],
                        sa.rebuild_state(data, state, frames=[sa.serialize_frame(f) for f in frames])))

    # --- the kick, its price and the blood
    kick = te.parse_condition(reader, when(test(V(PAID), EQUAL, 0), test(V(ON_POINT), NOT_EQUAL, 0)), 0)
    kick["flags"] &= ~READ_NO_BUTTONS
    kick["steps"][0]["buttons"][ANY_KICK] = DOWN_NOW
    # The orbs are those Sekhmet's hits knock out of the opponent, through all of their own states: they fly, splash,
    # lie on the ground and expire. Flag 12 of the orb marks ours. It is written for every orb, as objects are reused.
    drop = {s["name"]: s for s in tables[next(p for p in tables if len(p) == 1 and p[0][0] == BLOOD)]["states"]}
    blood = cfg["blood"]
    frames = [sa.parse_frame(reader, data, f) for f in drop["Blood_Init"]["frames"]]
    normal = frames[0]["parts"][2]
    made = records(normal["expr"])
    try:
        shifts = [made.index(one(ADD, V(n), V(TEMP), V(n))) for n in (Y, X)]
    except ValueError:
        raise ValueError("Blood start changed") from None
    if sa.destination_of(made[-3]) != (1, ORB_TICKS):
        raise ValueError("Blood lifetime changed")
    for at in sorted(shifts, reverse=True):               # no random start for ours
        made.insert(at, one(SET_IF, C(0), EX, V(TEMP)))
    normal["expr"] = sa.join_expressions(
        one(IS_EQUAL, V(ORB_KIND), C(OURS), EX), *made, one(SET_IF, C(blood["out"]), EX, V(X_SPEED)),
        one(SET_IF, C(blood["up"]), EX, V(Y_SPEED)), one(SET_IF, C(blood["ticks"]), EX, V(ORB_TICKS)))
    changes.append((drop["Blood_Init"]["start"], drop["Blood_Init"]["end"],
                    sa.rebuild_state(data, drop["Blood_Init"], frames=[sa.serialize_frame(f) for f in frames])))
    # She can neither pick ours up nor call them back.
    ground, routes = drop["Blood_Ground_Loop"], []
    names = [s["name"] for s in next(t for p, t in tables.items() if len(p) == 1 and p[0][0] == BLOOD)["states"]]
    for a, b in ground["transitions"]:
        route = bytes(data[a:b])
        if names[int.from_bytes(route[:2], "little")] in ("Blood_Ground_Collected", "Blood_To_Eliza_Prep"):
            tests = te.parse_condition(reader, route, 2)["steps"][0]["tests"]
            route = route[:2] + sa.condition_with_tests(reader, route[2:], sa.join_expressions(tests, test(EX, EQUAL, 0)))
        routes.append(route)
    if sum(r != bytes(data[a:b]) for r, (a, b) in zip(routes, ground["transitions"])) != 2:
        raise ValueError("Blood pick-up changed")
    changes.append((ground["start"], ground["end"], sa.rebuild_state(data, ground, transitions=routes)))
    orbs = []
    for side in (-1, 1):
        script = one(ASSIGN, C(OURS), C(0), V(ORB_KIND))
        if side < 0:
            script = sa.join_expressions(script, one(MULTIPLY, V(FACING), C(-1), V(FACING)))
        orbs.append(struct.pack("<H2iB", BLOOD, side * blood["x"], -blood["height"], 2) + script)
    pay = part(te.serialize_condition(kick), sa.join_expressions(
        one(ASSIGN, C(1), C(0), V(PAID)), one(SUBTRACT, [OWNER, LIFE], C(cfg["health"]), [OWNER, LIFE]),
        one(MOST, [OWNER, LIFE], C(1), [OWNER, LIFE])), b"\2" + b"\1".join(orbs) + b"\0")
    last = FIRST_TICK + cfg["windowTicks"] - 1
    clear, mark = one(ASSIGN, C(0), C(0), EX), one(ASSIGN, C(1), C(0), EX)

    def spawn_script(payload, child, extra):
        if payload[0] != 2 or payload[1:3] != bytes([child, 0]) or payload[11] != 2 or payload[-1] != 0:
            raise ValueError("Servant spawn changed")
        return payload[:12] + sa.join_expressions(payload[12:-1], extra) + b"\0"

    for name, child in SUMMONS.items():
        frames, out, now, spawned = parse(None, name), [], 0, None
        frames[0]["parts"][0]["expr"] = sa.join_expressions(frames[0]["parts"][0]["expr"], one(ASSIGN, C(0), C(0), V(PAID)))
        for frame in frames:
            parts = frame["parts"]
            if parts[0]["dur"] is None:
                summon = [p for p in parts if p["payload"][:3] == bytes([2, child, 0])]
                if summon:
                    if spawned is not None or now < last or len(summon) != 1:
                        raise ValueError(f"{name} timing changed")
                    spawned, stock = now, summon[0]
                    tests = te.parse_condition(reader, stock["cond"], 0)["steps"][0]["tests"]
                    paid = dict(stock, cond=when(tests, test(V(PAID), NOT_EQUAL, 0)), payload=spawn_script(stock["payload"], child, mark))
                    stock["cond"] = when(tests, test(V(PAID), EQUAL, 0))
                    stock["payload"] = spawn_script(stock["payload"], child, clear)
                    parts.insert(parts.index(stock) + 1, paid)
                out.append(frame)
                continue
            left = parts[0]["dur"]
            if len(parts) != 1 and now < last:
                raise ValueError(f"{name} startup changed")
            while left and now < last:                # one frame per tick, so the kick is looked for on each
                now, left = now + 1, left - 1
                out.append({"sprites": list(frame["sprites"]),
                            "parts": [dict(parts[0], dur=1)] + ([pay] if now >= FIRST_TICK else [])})
            if left:
                now += left
                parts[0]["dur"] = left
                out.append(frame)
        if spawned is None:
            raise ValueError(f"{name} spawns no servant")
        write(None, name, out)

    # Horace also comes along with her tag in.
    frames = parse(None, "TagIn_Normal")
    tag = frames[3]["parts"][0]
    old = one(ASSIGN, C(1), C(0), [32, C(0)[1]])
    if tag["payload"][0] != 7 or tag["payload"].count(bytes([HORACE, 0]) + bytes(8) + b"\2") != 1 or tag["payload"].count(old) != 1:
        raise ValueError("Tag in spawn changed")
    tag["payload"] = tag["payload"].replace(old, sa.join_expressions(old, clear))
    write(None, "TagIn_Normal", frames)

    ex = when(test(EX, NOT_EQUAL, 0))

    # --- LK: the chaise
    frames = parse(CHAISE, "Summon_Chaise_Spawn")
    hit = frames[3]["parts"][0]["payload"]
    fixed = bytearray(sa.hit_fixed_of(reader, data, hit))
    struct.pack_into("<H", fixed, 7, cfg["chaise"]["damage"])
    frames[3]["parts"].append(part(ex, payload=sa.hit_payload(
        fixed, {int(k): bytes.fromhex(v) for k, v in cfg["chaise"]["scripts"].items()}, auxiliary=hit[29])))
    write(CHAISE, "Summon_Chaise_Spawn", frames)

    # --- MK: Horace
    horace = cfg["horace"]
    frames = parse(HORACE, "HoraceDive_Spawn")
    dive = frames[4]["parts"][0]
    for want in (one(ASSIGN, C(19), C(0), V(X_SPEED)), one(ASSIGN, C(-38), C(0), V(Y_SPEED)), one(ASSIGN, C(0), C(0), V(59))):
        if want not in records(dive["expr"]):
            raise ValueError("Horace's dive changed")
    fixed = bytearray(sa.hit_fixed_of(reader, data, dive["payload"]))
    struct.pack_into("<H", fixed, 7, horace["damage"])
    scripts, cap = {}, one(LEAST, V(SCALE), C(0.66), V(SCALE))
    for slot, blob in hit_scripts(reader, dive["payload"]).items():
        found = records(blob)
        if found.count(cap) != 1:
            raise ValueError("Horace's damage scaling changed")
        scripts[slot] = sa.join_expressions(*[one(LEAST, V(SCALE), C(horace["scaling"]), V(SCALE)) if r == cap else r for r in found])
    # The game turns a change of position by the facing its script list leaves behind, so the start is worked out in
    # the stock list that places him, where his facing is 1. That list has just set v160 and v161.
    spot = frames[1]["parts"][0]
    spot["expr"] = sa.join_expressions(spot["expr"], sa.expressions([
        # Ticks to the floor Eliza stands on at 38 a tick, rounded up, then the 19 a tick he covers sideways.
        E(SUBTRACT, V(Y), [OWNER, Y], V(SCRATCH)), E(DIVIDE, V(SCRATCH), C(38), V(SCRATCH)),
        E(ADD, V(SCRATCH), C(0.999), V(SCRATCH)), E(WHOLE, V(SCRATCH), C(0), V(SCRATCH)),
        E(MULTIPLY, V(SCRATCH), C(19), V(SCRATCH)), E(MULTIPLY, V(SCRATCH), [OWNER, FACING], V(SCRATCH)),
        # The stock spot, which the walls limit, then the same distance again beyond it.
        E(ADD, V(X), V(SCRATCH), V(START)), E(MOST, V(START), C(LEFT_STOP), V(START)), E(LEAST, V(START), C(RIGHT_STOP), V(START)),
        E(ADD, V(START), V(SCRATCH), V(START)), E(SET_IF, V(START), EX, V(X)), E(SET_IF, C(0), EX, V(WALLS))]))
    path = [
        # The game keeps the world direction when a script turns an object, so the speed is turned too.
        E(MULTIPLY, V(FACING), C(-1), V(FACING)), E(MULTIPLY, V(X_SPEED), C(-1), V(X_SPEED)),
        E(ASSIGN, C(0), C(0), V(WALLS)), E(ASSIGN, C(23), C(0), V(INVINCIBLE))]
    frames[4]["parts"].append(part(ex, sa.expressions(path), sa.hit_payload(fixed, scripts, auxiliary=dive["payload"][29])))
    write(HORACE, "HoraceDive_Spawn", frames)
    safe = one(SET_IF, C(23), EX, V(INVINCIBLE))
    for name in ("HoraceDive_Solo_Loop", "HoraceDive_Solo_Land", "HoraceDive_Leave_Prep", "HoraceDive_Leave_Loop"):
        frames = parse(HORACE, name)
        for frame in frames:
            first = frame["parts"][0]
            first["expr"] = sa.join_expressions(first["expr"], safe)
        write(HORACE, name, frames)

    # --- HK: Albus
    frames = parse(ALBUS, "AlbusGrab_Hit")
    throw = frames[8]["parts"][0]
    found, cap = records(throw["expr"]), one(LEAST, [VICTIM, SCALE], C(0.55), [VICTIM, SCALE])
    if found.count(cap) != 1:
        raise ValueError("Albus's damage scaling changed")
    at = found.index(cap)
    if any(sa.destination_of(r) == (1, SCRATCH) or (r[0] == 1 and r[5] == SCRATCH) for r in found[at:]):
        raise ValueError("Albus's throw uses the scratch variable")
    found[at:at + 1] = [one(ASSIGN, C(0.55), C(0), V(SCRATCH)), one(SET_IF, [VICTIM, SCALE], EX, V(SCRATCH)),
                        one(LEAST, [VICTIM, SCALE], V(SCRATCH), [VICTIM, SCALE])]
    throw["expr"] = sa.join_expressions(*found)
    write(ALBUS, "AlbusGrab_Hit", frames)
    return sa.replace_spans(reader, data, art_size, changes)
