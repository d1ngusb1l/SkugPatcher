"""Big Band's 214KK super: Super-Sonic Jazz sent diagonally upward (preset kind ``jet-super``).

Five new states built from Super-Sonic Jazz (cost, flash, invulnerability, hit
timing, contact counter), his jet win pose and his flying intro:

  startup -> climb (3 hits) -> last hit and flight off screen -> descent -> landing

He can be hit from the moment he comes back into view. Sprites that need boxes
are copied to the end of the sprite table, so the poses keep their stock data.
"""
import copy
import struct

import sprite_boxes
import state_append as sa
import transition_edits as te
from build_stitch import C, E, V
from sound_cues import JET_LINES

START, CLIMB, LEAVE, RETURN, LAND = ("s.JetSuper", "JetSuper_Climb", "JetSuper_Leave", "JetSuper_Return", "JetSuper_Land")
ASSIGN, ADD, SUBTRACT, MULTIPLY, DEFAULT = 1, 2, 3, 4, 8
SET_IF, SET_UNLESS, GREATER, LESS, NOT_EQUAL = 14, 15, 17, 16, 21
SKIP, POSTURE, INVULNERABLE, WALLS = 58, 59, 61, 163
INTERACT, HOLD_CAMERA, SET_BITS, CLEAR_BITS = 143, 32768, 28, 29     # WANTCAMCONTROL, as Squigly's CamLock sets it
ON_POINT, EDGE_LEFT, EDGE_RIGHT, X_POSITION, AT_LEAST, AT_MOST, IS_LESS = 27, 15, 16, 160, 11, 12, 37
KEPT_NAME, HITPAUSE = 174, 52
QUOTE, JET = 0xA84D8DA1, 0x7C84B927       # the win pose's two sounds: his line and the engine
X_SPEED, Y_SPEED, HEIGHT, SCREEN_TOP, SCALE_X, SCALE_Y = 158, 159, 161, 17, 164, 165
ON_GROUND, BLOCKED, REACTION, SHAKE, FACING, TOWARD, ARMOR, SUPER = 5, 7, 93, 63, 56, 23, 123, 72
COUNTERHIT = 132
LOOPS = 171
DHC_CHOICE, EQUAL = 169, 18
JET_ON = bytes.fromhex("4a53b17e")       # our own state tag: the engine flame belongs to these states
FLAME, FLAME_LIT = "WinPose_SpaceJazz_Booster", 168
FLAME_CHILD, SUPERFLASH, LIGHT = 14, 71, 102
PRESSED, IGNORED, KICKS, PUNCHES = 2, 10, 8, 9
KNOCKUP, AIRBORNE, STANDING = 3, 2, 3
# Attack boxes (up, down, back, front; up is negative) for the climbing pose and the last hit.
CLIMB_BOXES = [(-560, -400, -40, 240), (-520, -160, -150, 250), (-230, -20, -170, 200)]
LAST_BOXES = [(-600, -20, -190, 280)]


def one(*spec):
    return sa.expressions([E(*spec)])


def OPPONENT(index):
    return [17, index]


def writes(*specs):
    return sa.expressions([E(*s) for s in specs])


def compile_jet_super(asset, preset):
    import compile_preset as cp
    if asset.sha256 != preset["foitSha256"]:
        raise cp.PresetError("Recheck Big Band's jet super against this FOIT")
    if preset.get("airExtension"):
        return {"edits": [], "stateAppends": [{"kind": "jetSuperAir"}]}
    config = {k: preset[k] for k in ("damageScale", "startup", "climb", "loops", "leave", "offscreenTicks", "fall", "pause")}
    return {"edits": [], "stateAppends": [{"kind": "jetSuper", "config": config}]}


def _with_boxes(data, entry, attack, body):
    """A sprite table entry with these attack boxes, and the hurt and push boxes of ``body`` (or none)."""
    start, end, groups = entry
    lists = [[struct.pack("<4i", *b) for b in attack]]
    for group in (1, 2):
        lists.append([bytes(data[o:o + 16]) for o in body[2][group]] if body else [])
    head = bytes(data[start:end - 6 - 16 * sum(map(len, groups))])
    return head + b"".join(len(g).to_bytes(2, "little") + b"".join(g) for g in lists)


def _scaled(payload, scale):
    out = bytearray(payload)
    for offset in (8, 10):        # payload flag byte, then damage at 7 and chip damage at 9
        value, = struct.unpack_from("<H", out, offset)
        struct.pack_into("<H", out, offset, round(value * scale))
    return bytes(out)


def _launching(payload, reader):
    """The climb's hit scripts: carry the victim along his path, and lift a grounded one."""
    hit = sa.hit_fixed_of(reader, None, payload)
    flags, auxiliary = payload[28], payload[29]
    if flags != 3:
        raise ValueError("Super-Sonic Jazz hit slots changed")
    end = 30
    scripts = []
    for _ in range(2):
        cursor = reader.Cursor(payload, end)
        reader.skip_expression(cursor)
        scripts.append(sa.split_records(payload[end:cursor.pos]))
        end = cursor.pos
    follow = one(ADD, V(Y_SPEED), [129, Y_SPEED], V(Y_SPEED))
    lift = [r for r in scripts[0] if sa.destination_of(r) == (1, Y_SPEED)]
    if len(lift) != 2 or end != len(payload):
        raise ValueError("Super-Sonic Jazz lift changed")
    grounded = [one(SET_UNLESS, C(AIRBORNE), V(BLOCKED), V(POSTURE)), one(SET_UNLESS, C(KNOCKUP), V(BLOCKED), V(REACTION))]
    air = sa.join_expressions(*scripts[0], follow)
    ground = sa.join_expressions(*scripts[1], *lift, follow, one(SET_IF, C(0), V(BLOCKED), V(Y_SPEED)), *grounded)
    return sa.hit_payload(hit, {0: air, 1: ground}, auxiliary)


def apply(reader, data, art_size, cfg):
    data = bytes(data)
    count_field, entries, table_end = sprite_boxes.sprite_entries(reader, data, art_size)
    states = {s["name"]: dict(s, stateId=i)
              for i, s in enumerate(sa.table_spans(reader, data, art_size)[()]["states"])}
    if START in states:
        raise ValueError("Jet super already present")

    def frames(name):
        return [sa.parse_frame(reader, data, span) for span in states[name]["frames"]]

    def sprite(name, index):
        return struct.unpack_from("<3H", data, states[name]["frames"][index][0])[1]

    # Sprites: climb pose with attack boxes, the turning pose with one big box, the descent with hurt boxes.
    imposter = next(t for p, t in sa.table_spans(reader, data, art_size).items() if len(p) == 1 and p[0][0] == 61)
    flight = [struct.unpack_from("<3H", data, a)[1] for a, _ in imposter["states"][0]["frames"]]
    turn, away, far, hover, engine_off = flight[1], flight[5], flight[7], flight[11:14], flight[32]
    climb = [sprite("WinPose_SpaceJazz_Loop", i) for i in (1, 2, 3)]
    if [turn, away, far, *hover, engine_off, *climb] != [973, 1318, 1319, 1320, 1321, 1322, 1323, 929, 930, 931]:
        raise ValueError("Big Band flight sprites changed")
    body = entries[sprite("WinPose_SpaceJazz", 15) - 1]
    copies, blob = {}, b""
    for ref, attack, hurt in ([(r, CLIMB_BOXES, entries[r - 1]) for r in climb] + [(turn, LAST_BOXES, None)]
                              + [(r, [], body) for r in (*hover, engine_off)]):
        copies[ref] = len(entries) + 1 + len(copies)
        blob += _with_boxes(data, entries[ref - 1], attack, hurt)

    jazz, loop, last = frames("s.Horncrush"), frames("Horncrush_Loop"), frames("Horncrush_End")
    takeoff, halo = frames("WinPose_SpaceJazz")[14], frames("WinPose_SpaceJazz")[20]
    script_part = lambda *specs: {"sprites": [0, 0, 0], "parts": [
        {"cond": None, "hdr": [2, 12, 240], "expr": writes((ASSIGN, C(1), C(0), V(SKIP)), *specs), "dur": None,
         "extra": loop[0]["parts"][0]["extra"], "payload": b"\0"}]}

    def shown(ref, ticks, like, *specs):
        part = dict(like["parts"][0], dur=ticks, payload=b"\0", expr=writes(*specs) if specs else b"")
        return {"sprites": [0, ref, 0], "parts": [part]}

    def drop(part, predicate):
        kept = [r for r in te.split_expressions(part["expr"]) if not predicate(r)]
        part["expr"] = sa.join_expressions(*kept)

    safe = (ASSIGN, C(23), C(0), V(INVULNERABLE))
    pose = lambda i: sprite("WinPose_SpaceJazz", i)

    # Startup: Super-Sonic Jazz's timing with the win pose. No parry-charged follow-up.
    charged = [32, C(27)[1]]
    start = [f for f in jazz]
    drop(start[0]["parts"][0], lambda r: sa.destination_of(r) == tuple(charged) or (
        r[1] == 32 and sa.destination_of(r) == (1, ARMOR)))
    start[0]["parts"][0]["expr"] = sa.join_expressions(start[0]["parts"][0]["expr"], one(ASSIGN, C(0), C(0), charged))
    # The win pose opens with his back to the opponent and turns around (drawings 31 to 35).
    # Here he stands in his idle pose, already facing forward, until the crouch before the jump.
    idle = [sprite("Stand", i) for i in (1, 3, 4, 5, 6)]
    if idle != [2, 3, 4, 5, 6] or [pose(i) for i in (6, 7)] != [93, 94]:
        raise ValueError("Big Band startup sprites changed")
    for index, ref in zip((1, 3, 5, 6, 7, 8, 9, 10, 12, 14), [idle[0]] * 3 + idle[1:] + [pose(6), pose(7), pose(7)]):
        start[index]["sprites"] = [0, ref, 0]
    lift_off = start[16]["parts"][0]
    lift_off["payload"] = takeoff["parts"][0]["payload"]
    win_sounds = frames("WinPose_SpaceJazz")[9]["parts"][0]["payload"]
    if win_sounds != _cues(QUOTE, JET):
        raise ValueError("Big Band's win pose sounds changed")
    climb_speed = [(ASSIGN, C(cfg["climb"][0]), C(0), V(X_SPEED)), (ASSIGN, C(cfg["climb"][1]), C(0), V(Y_SPEED))]
    for index in (16, 18):
        drop(start[index]["parts"][0], lambda r: sa.destination_of(r) in ((1, X_SPEED), (32, charged[1])) or (
            r[1] == 32 and sa.destination_of(r) == (1, 168)))
        start[index]["parts"][0]["expr"] = sa.join_expressions(
            start[index]["parts"][0]["expr"], writes(*climb_speed, (ASSIGN, C(0), C(0), V(LOOPS))))
    start[16]["parts"] = [lift_off]
    # After the flash he holds his last two poses, invulnerable, then moves on the last of these ticks.
    # The opponent stays frozen just as long, as in Super-Sonic Jazz (6 of each there).
    freeze = start[15]["parts"][1]
    stock_freeze = one(ADD, OPPONENT(HITPAUSE), C(6), OPPONENT(HITPAUSE))
    if freeze["expr"] != stock_freeze or start[17]["parts"][0]["dur"] != 6:
        raise ValueError("Super-Sonic Jazz freeze changed")
    freeze["expr"] = one(ADD, OPPONENT(HITPAUSE), C(cfg["pause"]), OPPONENT(HITPAUSE))
    start[17] = shown(pose(16), 1, jazz[17], safe)
    start[18]["parts"][0]["payload"] = b"\0"
    start[16:16] = [shown(pose(15), 4, jazz[14], safe), shown(pose(16), cfg["pause"] - 5, jazz[14], safe)]
    start[1]["parts"][0]["dur"] = cfg["startup"]
    # His line is a cue of its own (sound_cues.py): three of his general win lines, for any opponent.
    drop_voice = dict(start[2]["parts"][0], payload=b"\0")
    start[2]["parts"] = [drop_voice]
    # The flash lasts until the engine lights: the win pose up to its take-off.
    start[14]["parts"][0]["dur"] = 8
    lights = [script_part()] + [shown(pose(i), ticks, jazz[12], safe) for i, ticks in ((10, 4), (11, 4), (12, 5), (13, 3))]
    lights[0]["parts"][0]["payload"] = _cues(JET)
    start[15:15] = lights
    start[3:3] = [script_part()]
    start[3]["parts"][0]["payload"] = _cues(JET_LINES)
    start.append(dict(script_part(), parts=[dict(script_part()["parts"][0], payload=halo["parts"][0]["payload"])]))

    # Climb: the same contact counter and hit interval.
    rise = [loop[0]] + [dict(f, sprites=[0, copies[ref], 0]) for f, ref in zip(loop[1:4], climb)]
    rise.append(script_part((ADD, V(LOOPS), C(1), V(LOOPS))))
    tick, _ = sa.parse_parts(reader, data, states["Horncrush_Loop"]["tickParts"])
    if [p["payload"][0] & 1 for p in tick] != [0, 1, 1, 0, 0, 0]:
        raise ValueError("Super-Sonic Jazz hits changed")
    tick[2]["payload"] = _launching(_scaled(tick[2]["payload"], cfg["damageScale"]), reader)
    del tick[1]

    # Last hit, then away from the camera, shrinking like the intro.
    hit = last[0]["parts"][0]
    hit["payload"] = b"\x05" + _scaled(b"\x01" + _hit_only(reader, hit["payload"]), cfg["damageScale"])[1:] + _sounds(
        reader, hit["payload"])
    drop(hit, lambda r: sa.destination_of(r) == (1, X_SPEED))
    shrink = [(SUBTRACT, V(SCALE_X), C(0.02), V(SCALE_X)), (SUBTRACT, V(SCALE_Y), C(0.02), V(SCALE_Y))]
    leave = [last[0], shown(copies[turn], 4, last[1]),
             script_part((ASSIGN, C(0), C(0), V(SUPER)), (ASSIGN, C(cfg["leave"][0]), C(0), V(X_SPEED)),
                         (ASSIGN, C(cfg["leave"][1]), C(0), V(Y_SPEED))),
             shown(turn, 1, last[3], safe),
             # One tick after the DHC window, and not after a DHC: the camera then belongs to his partner.
             script_part((MULTIPLY, V(ON_POINT), C(HOLD_CAMERA), V(KEPT_NAME)),
                         (SET_BITS, OPPONENT(INTERACT), V(KEPT_NAME), OPPONENT(INTERACT))),
             shown(turn, 5, last[3], safe, *shrink), shown(away, 6, last[3], safe, *shrink),
             shown(far, 16, last[3], safe, *shrink),
             script_part((ASSIGN, C(0), C(0), V(SCALE_X)), (ASSIGN, C(0), C(0), V(X_SPEED)), (ASSIGN, C(0), C(0), V(Y_SPEED))),
             shown(far, cfg["offscreenTicks"], last[3], safe)]

    # Down again from just above the top of the screen, open to attack.
    normal = [(DEFAULT, V(SCALE_X), C(0), V(SCALE_X)), (DEFAULT, V(SCALE_Y), C(0), V(SCALE_Y))]
    back = [script_part((ASSIGN, C(0), C(0), V(ARMOR)), (ASSIGN, C(AIRBORNE), C(0), V(POSTURE)),
                        (ADD, V(SCREEN_TOP), C(150), V(HEIGHT)), (ASSIGN, V(TOWARD), C(0), V(FACING)),
                        # Back inside the screen, whichever way the camera went.
                        (DEFAULT, V(WALLS), C(0), V(WALLS)), (ADD, V(EDGE_LEFT), C(250), V(KEPT_NAME)),
                        (AT_LEAST, V(X_POSITION), V(KEPT_NAME), V(X_POSITION)), (SUBTRACT, V(EDGE_RIGHT), C(250), V(KEPT_NAME)),
                        (AT_MOST, V(X_POSITION), V(KEPT_NAME), V(X_POSITION)), *normal)]
    back += [shown(copies[hover[i % 3]], 4, last[5]) for i in range(8)]
    back.append(shown(copies[engine_off], 200, last[5]))
    # As in JumpLand_NoBlocking_N, mark the whole state on entry.
    landing = [script_part((ASSIGN, C(1), C(0), V(COUNTERHIT)),
                           (ASSIGN, C(STANDING), C(0), V(POSTURE)), (ASSIGN, C(0), C(0), V(X_SPEED)),
                           (ASSIGN, C(0), C(0), V(Y_SPEED)), (ASSIGN, C(1), C(0), V(SHAKE)))]
    landing[0]["parts"][0]["payload"] = frames("Intro_Landing_ForReal")[3]["parts"][0]["payload"]
    recover = [struct.unpack_from("<3H", data, a)[1] for a, _ in states["Intro_Landing_ForReal"]["frames"]][4:9]
    landing += [shown(ref, ticks, last[5]) for ref, ticks in zip(recover, (6, 6, 6, 7, 7))]

    # Assemble.
    base = len(states)
    ids = {name: base + i for i, name in enumerate((START, CLIMB, LEAVE, RETURN, LAND))}
    condition = te.parse_condition(reader, data, states["Horncrush_Loop"]["transitions"][7][0] + 2)

    def route(target, *tests):
        condition["steps"][0]["tests"] = sa.join_expressions(*[one(op, left, C(0), C(value), True) for left, op, value in tests])
        return ids[target].to_bytes(2, "little") + te.serialize_condition(condition)

    def state(source, name, follow, new_frames, tick_parts=None, routes=None, script=None):
        span = states[source]
        old = [bytes(data[a:b]) for a, b in span["transitions"]]
        out = bytearray(sa.rebuild_state(data, span, frames=[sa.serialize_frame(f) for f in new_frames],
                                         tick_parts=tick_parts, transitions=old[:7] + (routes or [])))
        at = span["headerEnd"] - span["start"] + 2
        out[at:at + 2] = follow.to_bytes(2, "little")
        if script is not None:
            tail = bytes(data[span["script"][0]:span["script"][1]]) + b"".join(old[:7] + (routes or []))
            if not out.endswith(tail):
                raise ValueError("State script position")
            out[len(out) - len(tail):] = script + b"".join(old[:7] + (routes or []))
        return name, bytes(out)

    first_hits = [int.from_bytes(data[a:a + 2], "little") for a, _ in states["Horncrush_End"]["transitions"][1:7]]
    if first_hits != [states[n]["stateId"] for n in ("j.Hit", "s.Hit") * 3]:
        raise ValueError("Super-Sonic Jazz hit reactions changed")
    stock_loop = [bytes(data[a:b]) for a, b in states["Horncrush_Loop"]["transitions"]]
    done = [ids[LEAVE].to_bytes(2, "little") + r[2:] for r in stock_loop[8:10]]
    # Out through the top and side like the win pose. The opponent holds the camera
    # (set once the DHC window is over) until he is back on screen, and he cannot
    # be hit before that, so nothing can leave the camera held.
    out_of_bounds = b"\x01" + writes((ASSIGN, C(0), C(0), V(60)), (ASSIGN, C(0), C(0), V(WALLS)))
    # He drops in fast and slows down as he nears the ground: a share of his height each tick, within limits.
    fast, slow, share = cfg["fall"]
    falling = b"\x01" + writes(
        (ASSIGN, C(0), C(0), V(60)), (MULTIPLY, V(HEIGHT), C(-share), V(Y_SPEED)),
        (AT_LEAST, V(Y_SPEED), C(-fast), V(Y_SPEED)), (AT_MOST, V(Y_SPEED), C(-slow), V(Y_SPEED)),
        (SUBTRACT, V(HEIGHT), V(SCREEN_TOP), V(KEPT_NAME)), (IS_LESS, V(KEPT_NAME), C(0), V(KEPT_NAME)),
        (SET_UNLESS, C(23), V(KEPT_NAME), V(INVULNERABLE)),
        (MULTIPLY, V(KEPT_NAME), C(HOLD_CAMERA), V(KEPT_NAME)),
        (CLEAR_BITS, OPPONENT(INTERACT), V(KEPT_NAME), OPPONENT(INTERACT)))

    def lit(named):
        name, blob = named
        if blob[0] != 2:
            raise ValueError("State tags expected")
        return name, blob[:2] + bytes([blob[2] + 1]) + blob[3:3 + 4 * blob[2]] + JET_ON + blob[3 + 4 * blob[2]:]

    new = [
        lit(state("s.Horncrush", START, ids[CLIMB], start)),
        lit(state("Horncrush_Loop", CLIMB, ids[CLIMB], rise, tick_parts=sa.serialize_parts(tick),
              routes=done + [route(LEAVE, (V(LOOPS), GREATER, cfg["loops"] - 1))])),
        lit(state("Horncrush_End", LEAVE, ids[RETURN], leave, script=out_of_bounds)),
        state("Horncrush_End", RETURN, ids[LAND], back,
              routes=[route(LAND, (V(ON_GROUND), NOT_EQUAL, 0), (V(Y_SPEED), LESS, 0))],
              script=falling),
        state("Horncrush_End", LAND, states["Stand"]["stateId"], landing),
    ]

    # 214KK wherever 236PP starts Super-Sonic Jazz, with the directions of his 214PP super.
    inserts = []
    jazz_id, reverse_id = states["s.Horncrush"]["stateId"], states["s.JazzCombo"]["stateId"]
    for name, span in states.items():
        if name.startswith(("DHC", "AlphaCounter", "Assist_Called")):
            continue
        routes = [(i, bytes(data[a:b])) for i, (a, b) in enumerate(span["transitions"])]
        reverse = {}
        for _, r in routes:
            if int.from_bytes(r[:2], "little") == reverse_id:
                steps = te.parse_condition(reader, r, 2)["steps"]
                reverse.setdefault(len(steps), [s["directions"] for s in steps])
        found = [(i, r) for i, r in routes if int.from_bytes(r[:2], "little") == jazz_id]
        for _, r in found:
            item = te.parse_condition(reader, r, 2)
            steps = item["steps"]
            if steps[0]["buttons"][PUNCHES] != PRESSED or len(steps) not in reverse:
                raise ValueError(f"{name}: Super-Sonic Jazz route changed")
            steps[0]["buttons"][PUNCHES], steps[0]["buttons"][KICKS] = IGNORED, PRESSED
            for step, directions in zip(steps, reverse[len(steps)]):
                step["directions"] = directions
            inserts.append((span["stateId"], found[0][0], ids[START].to_bytes(2, "little") + te.serialize_condition(item)))
    if not inserts:
        raise ValueError("No Super-Sonic Jazz routes")

    more, routes = _dhc(reader, data, states, len(states) + len(new), ids[START])
    data = sa.append(reader, data, art_size, new + more, inserts + routes)
    data = sa.replace_spans(reader, data, art_size, [
        (count_field, count_field + 4, (len(entries) + len(copies)).to_bytes(4, "little")), (table_end, table_end, blob)])
    return _end_flame(reader, data, art_size)


def apply_air(reader, data, art_size):
    """Use Tympani's air gates and KK, reversing only the quarter circle."""
    spans = sa.table_spans(reader, data, art_size)[()]["states"]
    ids = {s["name"]: i for i, s in enumerate(spans)}
    if START not in ids or "j.JetSuper" in ids:
        raise ValueError("Air 214KK requires Rising Super-Sonic Jazz exactly once")
    source = spans[ids[START]]
    frames = [sa.parse_frame(reader, data, f) for f in source["frames"]]
    # Match j.Timpani's posture and stop drift until the shared launch.
    entry = frames[0]["parts"][0]
    entry["expr"] = sa.join_expressions(entry["expr"], writes(
        (ASSIGN, C(0), C(0), V(POSTURE)), (ASSIGN, C(0), C(0), V(X_SPEED)),
        (ASSIGN, C(0), C(0), V(Y_SPEED))))
    startup = sa.rebuild_state(data, source, frames=[sa.serialize_frame(f) for f in frames])
    inserts = []
    for sid, span in enumerate(spans):
        if span["name"].startswith(("DHC", "AlphaCounter", "Assist_Called")):
            continue
        for index, (a, b) in enumerate(span["transitions"]):
            if int.from_bytes(data[a:a + 2], "little") != ids["j.Timpani"]:
                continue
            condition = te.parse_condition(reader, data, a + 2)
            steps = condition["steps"]
            if not steps or steps[0]["buttons"][KICKS] != PRESSED:
                continue
            # Newest first. Preserve neutral and jump shortcuts as in j.Cymbals.
            motion = [step for step in steps if step["directions"][0] in (0, 1, 2)]
            if [step["directions"][0] for step in motion] != [0, 1, 2]:
                raise ValueError(f"Unexpected Tympani input in {span['name']}")
            for step, direction in zip(motion, (4, 3, 2)):
                step["directions"] = bytes([direction]) + step["directions"][1:]
            inserts.append((sid, index, len(spans).to_bytes(2, "little") + te.serialize_condition(condition)))
    if not inserts:
        raise ValueError("No Tympani air inputs")
    return sa.append(reader, data, art_size, [("j.JetSuper", startup)], inserts)


def _dhc(reader, data, states, first, target):
    """A fourth super to DHC into: 214KK with one bar while he is offscreen.

    Stock has a pair of states for each super. DHC1 to DHC3 write the super's
    number to v169 when the input is read, and DHC_EndBranch sends him to the
    matching DHCn_ToSuper when he lands, which leads into the super.
    """
    raw = lambda name: bytes(data[states[name]["start"]:states[name]["end"]])
    third, chosen = raw("DHC3"), one(ASSIGN, C(3), C(0), V(DHC_CHOICE))
    to_super = bytearray(raw("DHC3_ToSuper"))
    at = states["DHC3_ToSuper"]["headerEnd"] - states["DHC3_ToSuper"]["start"] + 2
    if "DHC4" in states or third.count(chosen) != 1 or int.from_bytes(
            to_super[at:at + 2], "little") != states["s.JazzCombo"]["stateId"]:
        raise ValueError("Big Band DHC states changed")
    to_super[at:at + 2] = target.to_bytes(2, "little")
    new = [("DHC4", third.replace(chosen, one(ASSIGN, C(4), C(0), V(DHC_CHOICE)))), ("DHC4_ToSuper", bytes(to_super))]

    def leading(name, to):
        return [(i, bytes(data[a:b])) for i, (a, b) in enumerate(states[name]["transitions"])
                if int.from_bytes(data[a:a + 2], "little") == states[to]["stateId"]]

    routes = []
    for name in ("Offscreen_Idle_Loop", "Offscreen_Idle_SingleFrame"):
        one_bar, motions = leading(name, "DHC1"), leading(name, "DHC3")
        if len(one_bar) != 2 or len(motions) != 2:
            raise ValueError("Big Band DHC inputs changed")
        for (_, cost), (_, motion) in zip(one_bar, motions):
            gate = te.parse_condition(reader, cost, 2)["steps"][0]["tests"]
            item = te.parse_condition(reader, motion, 2)
            step = item["steps"][0]
            if step["buttons"][PUNCHES] != PRESSED:
                raise ValueError("Big Band DHC inputs changed")
            step["tests"], step["buttons"][PUNCHES], step["buttons"][KICKS] = gate, IGNORED, PRESSED
            routes.append((states[name]["stateId"], one_bar[0][0], first.to_bytes(2, "little") + te.serialize_condition(item)))
    (last, branch), = leading("DHC_EndBranch", "DHC3_ToSuper")
    item = te.parse_condition(reader, branch, 2)
    if item["steps"][0]["tests"] != one(EQUAL, V(DHC_CHOICE), C(0), C(3), True):
        raise ValueError("Big Band DHC branch changed")
    item["steps"][0]["tests"] = one(EQUAL, V(DHC_CHOICE), C(0), C(4), True)
    routes.append((states["DHC_EndBranch"]["stateId"], last, (first + 1).to_bytes(2, "little") + te.serialize_condition(item)))
    return new, routes


def _end_flame(reader, data, art_size):
    """Remove the engine flame once he is no longer in a state tagged JET_ON.

    The win pose's flame loops for good. Super-Sonic Jazz's charge effect scales
    itself to zero when its owner loses a state tag, from a tick handler. The
    flame's own tick handler never runs in the game (measured), its frames do, so
    its loop checks the tag before each tick it shows. The check only applies to a
    flame first seen on one of our states: the win pose has no tags and keeps its
    flame.
    """
    if JET_ON[::-1] in data or data.count(JET_ON) != 3:
        raise ValueError("Jet state tag is taken")
    children = {t["states"][0]["name"]: t["states"] for p, t in sa.table_spans(reader, data, art_size).items() if p}
    model, flame = children["Horncrush_Charge_Effect"][0], children[FLAME]
    first, parts = model["tick"][0], model["tickParts"]
    test = te.parse_condition(reader, bytes(data[first + 1:parts]), 0)["steps"][0]["tests"]
    if data[first] != 1 or len(flame) != 2 or test[:1] != b"\x91" or test[4:6] != b"\x21\x27" or test[-4:].hex() != "12ce15e9":
        raise ValueError("Super-Sonic Jazz effect changed")
    lacks = test[:-4] + JET_ON
    has = lacks[:4] + b"\x20" + lacks[5:]                                     # 32: has the tag

    def when(tests, *specs):
        condition = te.parse_condition(reader, bytes(data[first + 1:parts]), 0)
        condition["steps"][0]["tests"] = tests
        return {"cond": te.serialize_condition(condition), "hdr": [2, 0, 128], "dur": None, "extra": b"",
                "expr": writes(*specs), "payload": b"\0"}

    latch = when(has, (ASSIGN, C(1), C(0), V(FLAME_LIT)))
    gone = when(sa.join_expressions(one(NOT_EQUAL, V(FLAME_LIT), C(0), C(0), True), lacks),
                (ASSIGN, C(0), C(0), V(164)), (ASSIGN, C(0), C(0), V(165)), (ASSIGN, C(0), C(0), V(166)),
                (ASSIGN, C(0), C(0), V(LIGHT)))
    edits = []
    for state in flame:
        if bytes(data[state["tick"][0]:state["tick"][1]]) != b"\0":
            raise ValueError("Jet flame changed")
        frames = [sa.parse_frame(reader, data, span) for span in state["frames"]]
        frames[0]["parts"].append(latch)
        out = [frames[0]]
        for shown_frame in frames[1:]:
            ticks = shown_frame["parts"][0]["dur"]
            if len(shown_frame["parts"]) != 1 or not ticks:
                raise ValueError("Jet flame changed")
            # The flame also lights the scene, and sets that light in its drawings. It has to come before the check.
            glow, shown_frame["parts"][0]["expr"] = shown_frame["parts"][0]["expr"], b""
            for tick in range(ticks):
                check = {"sprites": [0, 0, 0], "parts": [{"cond": None, "hdr": [2, 0, 0], "dur": None, "extra": b"",
                                                          "expr": glow, "payload": b"\0"}, gone]}
                step = copy.deepcopy(shown_frame)
                step["parts"][0]["dur"] = 1
                out += [check, step]
        edits.append((state["start"], state["end"], sa.rebuild_state(data, state, frames=[sa.serialize_frame(f) for f in out])))
    data = bytearray(sa.replace_spans(reader, data, art_size, edits))
    # In a child of header kind 0 every conditional part runs. Stock effects that test
    # anything have kind 1.
    field = sa.table_spans(reader, data, art_size)[()]["childOffsetFields"][FLAME_CHILD]
    name = int.from_bytes(data[field:field + 4], "little")
    kind = name + 1 + data[name]
    if data[kind:kind + 4] != b"\0\0\0\0":
        raise ValueError("Jet flame header changed")
    data[kind] = 1
    return bytes(data)


def _cues(*cues):
    """A payload that only plays sounds."""
    return bytes([4, len(cues)]) + b"".join(c.to_bytes(4, "little") for c in cues)


def _hit_only(reader, payload):
    cursor = reader.Cursor(payload, 1)
    reader.skip_hit(cursor)
    return bytes(payload[1:cursor.pos])


def _sounds(reader, payload):
    """The sound list of a payload that has a hit, spawns and sounds."""
    if payload[0] != 7:
        raise ValueError("Super-Sonic Jazz ending changed")
    cursor = reader.Cursor(payload, 1)
    reader.skip_hit(cursor)
    while True:
        cursor.num(2)
        cursor.take(8)
        if cursor.num(1) & 2:
            reader.skip_expression(cursor)
        if not cursor.num(1):
            break
    return bytes(payload[cursor.pos:])
