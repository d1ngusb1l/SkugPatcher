"""Cerebella: a harmless hit on the whiffed Diamond Reflector, a downward glide, a Scribble Cat that hits and an
Excellabella that wallbounces when it starts the combo.

Boxes are (up, down, back, front) from her feet, up is negative.
"""
import struct

import sprite_boxes
import state_append as sa
import transition_edits as te
from build_stitch import C, E, V
from jet_super import _with_boxes

ASSIGN, ADD, SUBTRACT, MULTIPLY, SET_IF, AT_LEAST, AT_MOST = 1, 2, 3, 4, 14, 11, 12
LESS, GREATER, EQUAL, AT_LEAST_IS, NO_MORE_THAN, NOT_EQUAL = 16, 17, 18, 19, 20, 21
HITS, TOUCHES, HIT_BY, BLOCKED, STOP, STUN, SKIP, PHYSICS, SAFE, SHAKE = 1, 3, 6, 7, 52, 53, 58, 59, 61, 63
COMBO = 12                                # hits of the running combo on a fighter; a grab counts none until its throw hit
STUN_DAMAGE, BASE_STUN, REACTION, PUSH_TIME, PUSH = 87, 88, 93, 95, 96
WEIGHT, FACING, PROJECTILE, X, X_SPEED, Y_SPEED, HEIGHT, SCRATCH = 54, 56, 144, 160, 158, 159, 161, 176
IS_POINT, LIFE, RED_LIFE = 27, 64, 65
SCALE = 164, 165, 166                     # 1 is full size, 0 is unseen
CAT, CAT_OUT = 0, 20                      # child entity; her flag 20 is set while a cat is on screen
TAUNTED = 25                              # her flag, set as her taunt ends; stock Lock 'n' Load spends it too
STARTER = 41                              # her flag, set while an Excellabella that started the combo runs
RELEASE_CHECK = 6                         # SlapSlap_End's timeless frame, 2 ticks before the last hit
LEAVING = -1000                           # the countdown of a cat that is on its way out
CHASE = 170                               # the cat's own countdown to walking, 0 for a Lock 'n' Load cat
STAGE_WIDTH, WALL_GAP = 3750, 140         # an opponent in the corner stands this far from the wall
FLIGHT, WALK = 38, 8                      # ticks a cat is in the air, and its walking speed
HP, UP = 2, 4                             # button and its code while it is let go
ACTIVE = 6                                # ticks Diamond Dynamo's last hit is out
CAT_SPRITES = (1346, 1347)                # no other state shows these
VALUES = 0xB1                             # variables in a child's default list
DOWN = b"\x02\x01\x03"                    # down, down-back, down-forward
LANDING = "JumpLand_NoBlocking"
KEYS = ("feature", "box", "startup", "active", "fallSpeed", "floor", "easing", "hit", "blockstun", "launch", "push",
        "spawn", "chase", "arrive", "drift", "cornerSpawn", "contact", "damage", "settle", "sink", "lift")


def one(*spec):
    return sa.expressions([E(*spec)])


def writes(*specs):
    return sa.expressions([E(ASSIGN, C(value), C(0), V(variable)) for variable, value in specs])


def owner_flag(number):
    return [40, C(number)[1]]


def owner(number):
    return [9, number]


def flag(number):
    return [32, C(number)[1]]


def attacker_flag(number):
    """In a hit script, which runs on the victim."""
    return [160, C(number)[1]]


def test(left, opcode, value):
    return one(opcode, left, C(0), C(value), True)


def compile_cerebella(asset, preset):
    import compile_preset as cp
    if asset.sha256 != preset["foitSha256"]:
        raise cp.PresetError("Recheck Cerebella against this FOIT")
    if preset["feature"] == "starter-wallbounce":
        return starter_wallbounce(asset)
    if preset["feature"] not in FEATURES:
        raise cp.PresetError("Unknown Cerebella change")
    return {"edits": [], "stateAppends": [{"kind": "cerebella", "config": {k: preset[k] for k in KEYS if k in preset}}]}


def starter_wallbounce(asset):
    """Excellabella as the first hit of a combo sends its victim away like Kanchou's wallbounce.

    Excellabella is SlapSlap: a hitgrab, a run of slaps and a last hit in SlapSlap_End. SlapSlap_Grabbed notes in her
    flag 41 that the victim's combo counter is still 0, before the grab's own hit is counted. The last hit then ends
    with Kanchou's reaction and speeds, read from Kanchou's hit. Kanchou's once-per-combo flag (her flag 64) is neither
    read nor written.

    Holding the grab buttons (LP and LK) just before the last hit, on SlapSlap_End frame 6, clears flag 41 again, so
    the last hit stays stock.
    """
    import compile_preset as cp
    import hit_prepends as hp
    from projectile_gate import _uses_flag
    hits = hp.hit_catalog(asset.reader, asset.foit, asset.art_size)

    def launch(name):
        """A state's one hit, and its scripts for airborne (0) and grounded (1) victims with their plain writes."""
        hit = cp.find_one([h for h in hits if not h["entityPath"] and h["state"] == name], f"{name} hit")
        scripts = {s["slot"]: {e["destination"][1]: list(e["left"]) for e in s["expressions"]
                               if e["opcode"] == ASSIGN and e["left"][0] == 0 and e["destination"][0] == 1}
                   for s in hp._scripts(hit) if s["slot"] in (0, 1)}
        if set(scripts) != {0, 1} or any(v not in w for w in scripts.values() for v in (REACTION, X_SPEED, Y_SPEED)):
            raise cp.PresetError(f"{name}: launch changed")
        return hit, scripts

    if any(_uses_flag([p["expressions"], p["condition"]], STARTER) for p in asset.parts):
        raise cp.PresetError("Cerebella uses the Excellabella starter flag")
    _, kanchou = launch("Kanchou_DoIt")
    last, _ = launch("SlapSlap_End")
    state = asset.state("SlapSlap_Grabbed")
    first = asset.part(state, 0)
    if not any(tuple(e["destination"]) == (1, 115) for e in first["expressions"]):
        raise cp.PresetError("SlapSlap_Grabbed no longer starts with its throw hit")
    note = [E(ASSIGN, C(1), C(0), flag(STARTER)), E(SET_IF, C(0), [65, COMBO], flag(STARTER))]
    end = asset.state("SlapSlap_End")
    if (last["frame"] != RELEASE_CHECK + 2 or asset.part(end, RELEASE_CHECK)["hasDuration"]
            or any(p["frame"] == RELEASE_CHECK and p["part"] for p in asset.state_parts(end))):
        raise cp.PresetError("SlapSlap_End: the frames before its last hit changed")
    template = {key: cp.selector(end, 0, 1)[key] for key in ("stateId", "state", "frame", "part")}
    held = cp._builder(asset, None, template)(end, RELEASE_CHECK, [E(ASSIGN, C(0), C(0), flag(STARTER))],
                                              tests=[E(NOT_EQUAL, flag(STARTER), C(0), C(0), True)], held=("LP", "LK"))
    place = {**{key: last[key] for key in hp.SELECTOR}, "entityPath": []}
    return {"edits": [],
            "frameExpressionInserts": [{"entityPath": [], "stateId": state["stateId"], "state": state["name"], "frame": 0,
                                        "part": 0, "index": i, "raw": raw} for i, raw in enumerate(note)],
            "framePartBuildInserts": [held],
            "hitScriptPrepends": [{**place, "slot": slot, "end": True, "records": [
                {"opcode": SET_IF, "left": writes[v], "right": attacker_flag(STARTER), "destination": [1, v]}
                for v in (REACTION, X_SPEED, Y_SPEED)]} for slot, writes in kanchou.items()]}


def apply(reader, data, art_size, cfg):
    return FEATURES[cfg["feature"]](reader, bytes(data), art_size, cfg)


def _states(reader, data, art_size, path=()):
    return {s["name"]: dict(s, stateId=i) for i, s in enumerate(sa.table_spans(reader, data, art_size)[path]["states"])}


def _frames(reader, data, state):
    return [sa.parse_frame(reader, data, span) for span in state["frames"]]


def _expect(ok, what):
    if not ok:
        raise ValueError(f"{what} changed")


def _gate(reader, data, art_size):
    """Her own diamond's tick condition, and the part in which reflected projectiles turn round and change sides."""
    diamond = next(p for p in sa.table_spans(reader, data, art_size) if len(p) == 1 and p[0][0] == 5)
    fly = _states(reader, data, art_size, diamond)["Diamond_Fly"]
    gate = bytes(data[fly["tick"][0] + 1:fly["tickParts"]])
    turned = sa.parse_parts(reader, data, fly["tickParts"])[0][0]
    _expect(turned["payload"] == b"\0" and te.parse_condition(reader, gate, 0)["steps"][0]["tests"]
            == test(flag(31), NOT_EQUAL, 0), "Reflected projectile handler")
    return gate, turned


def reflector_hit(reader, data, art_size, cfg):
    """From tick ``startup`` of Diamond Reflector, one hit with a little damage and no reaction for ``active`` ticks."""
    state = _states(reader, data, art_size)["s.Reflect"]
    frames = _frames(reader, data, state)
    count_field, entries, table_end = sprite_boxes.sprite_entries(reader, data, art_size)
    now, first, split = 0, cfg["startup"], None
    out, copies, blob = [], {}, b""

    def boxed(ref):
        nonlocal blob
        if ref not in copies:
            copies[ref] = len(entries) + 1 + len(copies)
            blob += _with_boxes(data, entries[ref - 1], [cfg["box"]], entries[ref - 1])
        return copies[ref]

    # Contact code 4 on the point fighter only, as on Umbrella's Retina Reflector eyes: the touch counts, but starts no
    # reaction, deals no damage and runs no hit script. The first touch takes the health instead, never the last point.
    fixed = bytes(6) + b"\x03" + bytes(16) + bytes([cfg["contact"]] * 4)
    blank = {"cond": None, "hdr": [2, 12, 224], "expr": writes((SKIP, 1)), "dur": None, "extra": b"\x06", "payload": b"\0"}
    payload = bytearray(sa.hit_payload(fixed, {2: sa.join_expressions(
        test(V(PROJECTILE), NO_MORE_THAN, 0), test(V(IS_POINT), EQUAL, 1))}, auxiliary=16))
    payload[28] |= 0x80
    hit = {"sprites": [0, 0, 0], "parts": [dict(blank, payload=bytes(payload))]}
    hurt = {"sprites": [0, 0, 0], "parts": [blank, {
        "cond": sa.condition_with_tests(reader, _gate(reader, data, art_size)[0], test(V(TOUCHES), EQUAL, 1)),
        "hdr": [2, 0, 128], "dur": None, "extra": b"", "payload": b"\0", "expr": sa.join_expressions(*(
            one(*step) for health in (LIFE, RED_LIFE) for step in (
                (SUBTRACT, [17, health], C(cfg["damage"]), [17, health]), (AT_LEAST, [17, health], C(1), [17, health]))))}]}
    for frame in frames:
        ticks = frame["parts"][0]["dur"]
        if not ticks:
            _expect(split is None or now >= first - 1 + cfg["active"], "Diamond Reflector timing")
            out.append(frame)
            continue
        _expect(len(frame["parts"]) == 1, "Diamond Reflector frame")
        pieces = [(max(0, min(ticks, first - 1 - now)), False)]
        pieces.append((max(0, min(ticks, first - 1 + cfg["active"] - now) - pieces[0][0]), True))
        pieces.append((ticks - pieces[0][0] - pieces[1][0], False))
        for length, active in pieces:
            if not length:
                continue
            if active and split is None:
                split = now
                out.append(hit)
            ref = frame["sprites"][1]
            for step in [1] * length if active else [length]:
                out.append({"sprites": [frame["sprites"][0], boxed(ref) if active else ref, frame["sprites"][2]],
                            "parts": [dict(frame["parts"][0], dur=step)]})
                if active:
                    out.append(hurt)
        now += ticks
    _expect(split is not None, "Diamond Reflector length")
    rebuilt = sa.rebuild_state(data, state, frames=[sa.serialize_frame(f) for f in out])
    return sa.replace_spans(reader, data, art_size, [
        (count_field, count_field + 4, (len(entries) + len(copies)).to_bytes(4, "little")),
        (table_end, table_end, blob), (state["start"], state["end"], rebuilt)])


def glide_down(reader, data, art_size, cfg):
    """A copy of the j.HP glide that sinks first and lifts at the end, chosen by holding down as it starts."""
    states = _states(reader, data, art_size)
    names = list(states)
    glide, branch = states["j.HP_Glide"], states["j.HP_Branch"]
    frames = _frames(reader, data, glide)
    entry = frames[0]["parts"][0]
    records = te.split_expressions(entry["expr"])
    at = [i for i, r in enumerate(records) if r == one(ASSIGN, C(-7), C(0), V(Y_SPEED))]
    _expect(len(at) == 1, "Glide entry")
    records[at[0]] = one(ASSIGN, C(cfg["fallSpeed"]), C(0), V(Y_SPEED))
    entry["expr"] = sa.join_expressions(*records)
    ticks, _ = sa.parse_parts(reader, data, glide["tickParts"])
    _expect(len(ticks) == 1, "Glide tick")
    # The speed settles from the first drop to a slow sink, which slowly turns into a climb.
    rate, sink = cfg["settle"]
    records = te.split_expressions(ticks[0]["expr"])
    _expect(records[0] == one(ADD, V(Y_SPEED), C(8 / 15), V(Y_SPEED)), "Glide lift")
    ticks[0]["expr"] = sa.join_expressions(
        one(SUBTRACT, C(sink), V(Y_SPEED), V(SCRATCH)), one(MULTIPLY, V(SCRATCH), C(rate), V(SCRATCH)),
        one(AT_LEAST, V(SCRATCH), C(cfg["sink"]), V(SCRATCH)),
        one(SUBTRACT, V(Y_SPEED), C(cfg["lift"][0]), V(SCRATCH - 1)),
        one(AT_MOST, V(SCRATCH - 1), C(cfg["lift"][1]), V(SCRATCH - 1)),
        one(AT_LEAST, V(SCRATCH), V(SCRATCH - 1), V(SCRATCH)), one(ADD, V(Y_SPEED), V(SCRATCH), V(Y_SPEED)), *records[1:])
    # Never closer to the ground than ``floor``: below it the speed becomes an easing climb back up.
    ticks[0]["expr"] = sa.join_expressions(ticks[0]["expr"], one(SUBTRACT, C(cfg["floor"]), V(HEIGHT), V(SCRATCH)),
                                           one(MULTIPLY, V(SCRATCH), C(cfg["easing"]), V(SCRATCH)),
                                           one(AT_LEAST, V(Y_SPEED), V(SCRATCH), V(Y_SPEED)))
    records = [bytes(data[a:b]) for a, b in glide["transitions"]]
    kept = [r for r in records if names[int.from_bytes(r[:2], "little")] != LANDING]
    _expect(len(records) - len(kept) == 1, "Glide landing")
    body = sa.rebuild_state(data, glide, frames=[sa.serialize_frame(f) for f in frames],
                            tick_parts=sa.serialize_parts(ticks), transitions=kept)
    a, b = branch["transitions"][0]
    _expect(int.from_bytes(data[a:a + 2], "little") == glide["stateId"], "Glide branch")
    condition = te.parse_condition(reader, data, a + 2)
    _expect(len(condition["steps"]) == 1, "Glide branch input")
    condition["steps"][0]["directions"] = DOWN
    record = len(names).to_bytes(2, "little") + te.serialize_condition(condition)
    return sa.append(reader, data, art_size, [("j.HP_GlideDown", body)], [(branch["stateId"], 0, record)])


def _defaults(reader, data, art_size, index):
    """Offset of a root child's default variables."""
    field = sa.table_spans(reader, data, art_size)[()]["childOffsetFields"][index]
    pos = int.from_bytes(data[field:field + 4], "little")
    pos += 1 + data[pos] + 5
    return pos + 1 + 5 * data[pos]


def cat_projectile(reader, data, art_size, cfg):
    """Scribble Cat hits once as a projectile. After a taunt, Diamond Dynamo's last hit sends one after
    the opponent if it lands unblocked. Holding HP as that hit comes out sends none and keeps the taunt."""
    root = _states(reader, data, art_size)
    path = next(p for p in sa.table_spans(reader, data, art_size) if len(p) == 1 and p[0][0] == CAT)
    cat = _states(reader, data, art_size, path)
    _expect(list(cat) == ["StartState", "Fall", "Land", "Walk"], "Scribble Cat")
    fixed = bytes.fromhex(cfg["hit"])
    edits = []

    gate, turned = _gate(reader, data, art_size)
    when = lambda tests: sa.condition_with_tests(reader, gate, tests)
    # Like stock objects, the cat leaves on a last frame of its own, which ends its first state. A destroyed cat goes back there to do so.
    gone = {"cond": when(test(V(HIT_BY), NOT_EQUAL, 0)), "hdr": [2, 0, 128], "dur": None, "extra": b"", "payload": b"\0",
            "expr": one(ASSIGN, C(LEAVING), C(0), V(CHASE))}

    def strike():
        air = sa.join_expressions(
            writes((PHYSICS, 2), (X_SPEED, cfg["launch"][0]), (SHAKE, 2), (REACTION, 4)),
            one(MULTIPLY, C(cfg["launch"][1]), V(WEIGHT), V(Y_SPEED)),      # the same time in the air for everyone
            one(SET_IF, C(cfg["push"]), V(BLOCKED), V(X_SPEED)), one(SET_IF, C(0), V(BLOCKED), V(Y_SPEED)),
            one(SET_IF, C(cfg["blockstun"]), V(BLOCKED), V(STUN)))
        ground = sa.join_expressions(writes((X_SPEED, -4), (SHAKE, 2), (REACTION, 4)),
                                     one(SET_IF, C(cfg["push"]), V(BLOCKED), V(X_SPEED)),
                                     one(SET_IF, C(cfg["blockstun"]), V(BLOCKED), V(STUN)))
        return sa.hit_payload(fixed, {0: air, 1: ground})

    armed = lambda opcode: {"cond": when(test(V(CHASE), opcode, 0)), "hdr": [2, 0, 0], "expr": b"", "dur": None,
                            "extra": b"", "payload": strike()}
    for name, state in cat.items():
        frames = _frames(reader, data, state)
        if name == "StartState":
            _expect(frames[0]["parts"][0]["payload"] == b"\0", "Scribble Cat entry")
            frames[0]["parts"].append(armed(EQUAL))
            # A Diamond Dynamo cat arrives unseen with that hit. Once the hit has landed it uses up the taunt and leaps
            # forward, or back past her if the opponent is in the corner. Otherwise it leaves with the hit.
            unsure = test(V(CHASE), LESS, 0)
            meow = frames[1]["parts"][0]
            _expect(len(frames) == 2 and not meow["dur"] and meow["cond"] is None, "Scribble Cat entry")
            leap = {"cond": when(sa.join_expressions(unsure, test(V(CHASE), GREATER, LEAVING),
                                                         test(owner(HITS), GREATER, 0))), "hdr": [2, 0, 128],
                    "dur": None, "extra": b"", "payload": meow["payload"],
                    "expr": sa.join_expressions(
                        one(MULTIPLY, V(CHASE), C(-1), V(CHASE)), one(ASSIGN, C(0), C(0), owner_flag(TAUNTED)),
                        one(MULTIPLY, V(FACING), owner(FACING), V(SCRATCH)),
                        one(MULTIPLY, V(SCRATCH), C((cfg["chase"][0] - 7) / 2), V(SCRATCH)),
                        one(ADD, V(SCRATCH), C((cfg["chase"][0] + 7) / 2), V(X_SPEED)),
                        writes((Y_SPEED, cfg["chase"][1]), *((v, 1) for v in SCALE)))}
            nothing = dict(meow, payload=b"\0")
            frames[1]["parts"] = [nothing, dict(meow, cond=when(test(V(CHASE), EQUAL, 0)), hdr=[2, 0, 0], expr=b"",
                                                extra=b"")]
            # Runtime-observed: the game crashes when it draws the cat on a held frame without a sprite. So it keeps its
            # sprite and is scaled to nothing instead.
            unseen = _frames(reader, data, cat["Fall"])[0]
            hold = unseen["parts"][0]
            _expect(any(unseen["sprites"]), "Scribble Cat sprite")
            for _ in range(ACTIVE + 1):
                frames += [{"sprites": unseen["sprites"], "parts": [dict(hold, dur=1)]},
                           {"sprites": [0, 0, 0], "parts": [nothing, leap]}]
            frames += [{"sprites": unseen["sprites"], "parts": [dict(hold, dur=1)]},
                       {"sprites": unseen["sprites"], "parts": [dict(hold, dur=2, hdr=[3, 2, 192], expr=one(
                           ASSIGN, C(0), C(0), owner_flag(CAT_OUT)))]}]
        if name == "Land":
            # The chasing cat only hits from its landing on, when the opponent is up in the air: hitting them on the
            # floor bounce would be too early for a follow-up.
            # It faces the way she does while it waits.
            frames[0]["parts"].append(dict(armed(NOT_EQUAL), expr=sa.join_expressions(
                writes((X_SPEED, 0)), one(ASSIGN, owner(FACING), C(0), V(FACING)))))
        a, b = state["script"]
        _expect(data[a:b] == b"\x01" + writes((SAFE, 23)), "Scribble Cat script")
        # Runtime-observed: tick parts added to these states never run. Their holds become one-tick frames that check.
        checks = [dict(turned, cond=when(test(flag(31), NOT_EQUAL, 0))), gone]
        if name == "Land":
            checks.append({"cond": when(test(V(CHASE), GREATER, 1)), "hdr": [2, 0, 128], "dur": None, "extra": b"",
                           "payload": b"\0", "expr": one(SUBTRACT, V(CHASE), C(1), V(CHASE))})
        ticked = []
        onward = writes((X_SPEED, WALK)) if name == "Walk" else b""       # the ground would slow it down
        for frame in frames:
            hold = frame["parts"][0]
            if not hold["dur"] or name == "StartState":
                ticked.append(frame)
                continue
            _expect(len(frame["parts"]) == 1, "Scribble Cat frame")
            for n in range(1 if name == "Fall" else hold["dur"]):       # Fall repeats itself
                ticked.append(dict(frame, parts=[dict(hold, dur=1, expr=onward if n else hold["expr"]), *checks]))
        tick = bytes(data[state["tick"][0]:state["tick"][1]])
        routes = [bytes(data[x:y]) for x, y in state["transitions"]]
        if name == "Land":
            ready = sa.join_expressions(test(V(CHASE), NO_MORE_THAN, 1), test(V(CHASE), NOT_EQUAL, 0), test(V(PHYSICS), EQUAL, 3))
            routes.insert(0, list(cat).index("Walk").to_bytes(2, "little") + when(ready))
        if name != "StartState":
            routes.insert(0, bytes(2) + when(test(V(CHASE), EQUAL, LEAVING)))
        else:
            routes.insert(0, list(cat).index("Fall").to_bytes(2, "little") + when(test(V(CHASE), AT_LEAST_IS, 0)))
        header = bytes(data[state["start"]:state["headerEnd"]])
        successor = int.from_bytes(data[state["headerEnd"] + 2:state["headerEnd"] + 4], "little")
        edits.append((state["start"], state["end"], sa.assemble_state(
            header, successor, [sa.serialize_frame(f) for f in ticked], tick, b"\0", routes)))

    _, entries, _ = sprite_boxes.sprite_entries(reader, data, art_size)
    for ref in CAT_SPRITES:
        entry = entries[ref - 1]
        _expect(not entry[2][0] and not entry[2][1], "Scribble Cat sprite")
        edits.append((entry[0], entry[1], _with_boxes(data, entry, [cfg["box"]], entry)))
    value = _defaults(reader, data, art_size, CAT) + 4 * PROJECTILE
    _expect(data[value:value + 4] == bytes(4), "Scribble Cat defaults")
    edits.append((value, value + 4, struct.pack("<f", 1)))

    # Lock 'n' Load's cat, without the dice roll, on the tick of the last hit.
    loop, _ = sa.parse_parts(reader, data, root["RushPunch_Loop"]["tickParts"])
    spawns = {p["payload"] for p in loop if p["payload"][0] == 2}
    _expect(len(spawns) == 1 and next(iter(spawns))[:12] == struct.pack("<BHiiB", 2, 0, 230, -200, 2), "Lock 'n' Load cat")
    end = root["ArmSkip_End"]
    frames = _frames(reader, data, end)
    hits = [i for i, f in enumerate(frames) if f["parts"][0]["payload"][0] & 1]
    _expect(hits == [5] and frames[17]["parts"][0]["dur"] is None, "Diamond Dynamo ending")
    # Where the opponent comes down, from her: as far as the hit carries them, or in the corner. Then how long each cat
    # stands before it walks, so that it gets there in time. It leaps the
    # tick after the hit, and the wait it is given is one more than it stands.
    back, wait, room, land = SCRATCH - 2, SCRATCH - 1, SCRATCH, SCRATCH - 3
    x, front = cfg["cornerSpawn"][0], cfg["spawn"][0]
    due = lambda start, speed: cfg["arrive"] - FLIGHT + (start + speed * FLIGHT) / WALK
    longest = WALK * (due(x, -7) - 1)
    aim = sa.join_expressions(
        one(SUBTRACT, V(X), C(STAGE_WIDTH / 2), V(room)), one(MULTIPLY, V(room), V(FACING), V(room)),
        one(SUBTRACT, C(STAGE_WIDTH / 2 - WALL_GAP), V(room), V(room)),
        one(SUBTRACT, [17, X], V(X), V(land)), one(MULTIPLY, V(land), V(FACING), V(land)),
        one(ADD, V(land), C(cfg["drift"]), V(land)),
        one(AT_MOST, V(land), C(longest), V(back)), one(SUBTRACT, V(back), V(room), V(back)),   # above 0: corner
        one(AT_MOST, V(land), V(room), V(land)), one(MULTIPLY, V(land), C(-1 / WALK), V(land)),
        one(ADD, V(land), C(due(x, -7)), V(room)), one(AT_LEAST, V(room), C(1), V(room)),
        one(ADD, V(land), C(due(front, cfg["chase"][0])), V(wait)), one(AT_LEAST, V(wait), C(1), V(wait)))

    def cat_out(place, opcode, ticks, *script):
        condition = te.parse_condition(reader, when(sa.join_expressions(
            test(flag(TAUNTED), NOT_EQUAL, 0), test(flag(CAT_OUT), EQUAL, 0), test(V(back), opcode, 0))), 0)
        _expect(condition["flags"] == 4, "Reflected projectile handler")
        condition["flags"] = 0                      # 4 would ignore the buttons
        condition["steps"][0]["buttons"][HP] = UP
        return {"cond": te.serialize_condition(condition),
                "hdr": [2, 0, 0], "expr": b"", "dur": None, "extra": b"",
                "payload": struct.pack("<BHiiB", 2, 0, *place, 2) + sa.join_expressions(
                    *script, one(MULTIPLY, owner(ticks), C(-1), V(CHASE)), writes(*((v, 0) for v in SCALE))) + b"\0"}

    blank = dict(frames[17]["parts"][0], cond=None)
    frames[hits[0] + 1:hits[0] + 1] = [
        {"sprites": [0, 0, 0], "parts": [dict(blank, expr=sa.join_expressions(blank["expr"], aim))]},
        {"sprites": [0, 0, 0], "parts": [
            blank, cat_out(cfg["spawn"], NO_MORE_THAN, wait),
            cat_out(cfg["cornerSpawn"], GREATER, room, one(MULTIPLY, V(FACING), C(-1), V(FACING)))]}]
    edits.append((end["start"], end["end"], sa.rebuild_state(data, end, frames=[sa.serialize_frame(f) for f in frames])))
    return sa.replace_spans(reader, data, art_size, edits)


FEATURES = {"reflector-hit": reflector_hit, "glide-down": glide_down, "cat-projectile": cat_projectile}
