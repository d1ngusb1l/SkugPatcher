"""Super-only round properties for the stitched level 3 super (build_stitch.py).

Dahlia sets a flag variable (``flag``) while the super fires. Each round entity
copies it from its owner (k9) on its first frame, and every hit of that entity
gets a twin: the stock hit runs when the copy is 0, a super version when it
is not. The super version has its damage and chip multiplied, no horizontal
knockback (v158 = 0 last in both slot scripts) and, for the entities listed in
``knockdown``, a launch into a knockdown (v59 = 2, v159 = up, v93 = 3).

Fire's airburst: in its loop state a tick part counts ticks after the hit
rebound (its own flag k32 0x41f00000) while the copy is set; a new transition
goes to the explosion when the count reaches ``airburst.ticks``.
"""

import struct

import state_append as sa


def f32(x):
    return struct.unpack("<I", struct.pack("<f", float(x)))[0]


def C(x):
    return [0, f32(x)]


def V(n):
    return [1, n]


def E(op, left, right, dest, comparison=False):
    return {"opcode": op, "left": left, "right": right, "destination": dest, "comparison": comparison}


def split_hit(data):
    """data starts at a hit: (fixed, flags, aux, {slot: raw}, trailing, size)."""
    fixed = bytes(data[:27])
    flags, aux = data[27], data[28]
    pos = 29
    slots = {}
    for slot in range(4):
        if flags & (1 << slot):
            start = pos
            while True:
                a, b, d, f = data[pos:pos + 4]
                pos += 5 + sum(1 if k & 1 else 4 for k in (a, b, d))
                if not f & 2:
                    break
            slots[slot] = bytes(data[start:pos])
    trailing = None
    if flags & 16:
        trailing = int.from_bytes(data[pos:pos + 2], "little")
        pos += 2
    return fixed, flags, aux, slots, trailing, pos


def super_payload(payload, cfg, knockdown, last=None):
    """A part payload with its hit replaced by the super version.

    ``last`` is the magazine's last shot (flag 2): "stock" keeps the stock hit scripts (the
    normal trajectory) with super damage; a dict gives other knockdown values."""
    if not payload[0] & 1:
        raise ValueError("No hit in payload")
    fixed, flags, aux, slots, trailing, size = split_hit(payload[1:])
    fixed = bytearray(fixed)
    for at in (7, 9):
        value = int.from_bytes(fixed[at:at + 2], "little")
        fixed[at:at + 2] = min(65535, int(round(value * cfg["damage"]))).to_bytes(2, "little")
    if cfg.get("_noSpark"):
        # Effect id 0: the game makes no hit spark, and the spark is what plays the hit sound.
        fixed[18] = 0
    floor = cfg.get("minScaling")
    if floor:
        # Level 3 minimum damage scaling: the victim's scaling v83 (x0.875 per hit) is kept at
        # or above minScaling (op 11 = max, as her normals use it on k17:83).
        fl = sa.expressions([E(11, V(83), C(floor), V(83))])
        for slot in (0, 1):
            if slot in slots:
                slots[slot] = sa.join_expressions(fl, slots[slot])
    # lastLift {"up", "stun"}: the magazine's last shot (any ``last``) also pops the victim up
    # (airborne, v159 = up, v53 = stun), written last, to set up a finisher.
    lift = cfg.get("lastLift") if last is not None else None
    lift_blob = sa.expressions([E(1, C(2), C(0), V(59)), E(1, C(lift["up"]), C(0), V(159)),
                                E(1, C(lift["stun"]), C(0), V(53))]) if lift else b""
    if last == "stock":
        if lift_blob:
            for slot in (0, 1):
                if slot in slots:
                    slots[slot] = sa.join_expressions(slots[slot], lift_blob)
        hit = sa.hit_payload(bytes(fixed), slots, aux, trailing)[1:]
        return bytes([payload[0]]) + hit + bytes(payload[1 + size:])
    if isinstance(last, dict) and last.get("knockdown"):
        knockdown, cfg = True, dict(cfg, knockdownValues=last["knockdown"])
    extra = [E(1, C(0), C(0), V(158))]
    keep = cfg.get("juggle")
    if keep:
        # Every super round keeps them juggled: airborne, a small pop and enough stun to reach
        # the next shot.
        extra += [E(1, C(2), C(0), V(59)), E(1, C(keep["up"]), C(0), V(159)), E(1, C(keep["stun"]), C(0), V(53))]
    if knockdown:
        kd = cfg["knockdownValues"]
        extra += [E(1, C(2), C(0), V(59)), E(1, C(kd["up"]), C(0), V(159)), E(1, C(kd["stun"]), C(0), V(53)),
                  E(1, C(3), C(0), V(93))]
    extra += cfg.get("_hitExtra", [])
    blob = sa.join_expressions(sa.expressions(extra), lift_blob)
    for slot in (0, 1):
        if slot in slots:
            slots[slot] = sa.join_expressions(slots[slot], blob)
    hit = sa.hit_payload(bytes(fixed), slots, aux, trailing)[1:]
    return bytes([payload[0]]) + hit + bytes(payload[1 + size:])


def _cond_template(reader, frames_parts):
    for parts in frames_parts:
        for p in parts:
            if p["cond"] is not None:
                c = reader.Cursor(p["cond"], 0)
                reader.skip_condition(c)
                cnt = int.from_bytes(p["cond"][4:6], "little")
                if cnt + (1 if p["cond"][6] & 2 else 0) == 1:
                    return p["cond"], p["hdr"]
    raise ValueError("No one-step part condition to copy")


def _tests_of(reader, cond):
    """Raw test list of a one-step condition."""
    c = reader.Cursor(cond, 7)
    c.take(5)
    sflags = c.num(1)
    if not sflags & 2:
        return b""
    a = c.pos
    reader.skip_expression(c)
    return bytes(cond[a:c.pos])


def twin_parts(reader, parts, template, flag, cfg, knockdown, last=None):
    """Parts with every hit split into stock (flag == 0) and super (flag != 0) parts.

    With ``last``, the super part is flag == 1 and a third part (flag == 2, the magazine's
    last shot) gets super_payload(..., last)."""
    cond_t, hdr_t = template
    is0 = sa.expressions([E(18, V(flag), C(0), C(0), True)])
    not0 = sa.expressions([E(21, V(flag), C(0), C(0), True)] if last is None else
                          [E(18, V(flag), C(0), C(1), True)])
    is2 = sa.expressions([E(18, V(flag), C(0), C(2), True)])
    out = []
    for i, p in enumerate(parts):
        if not p["payload"] or not p["payload"][0] & 1:
            out.append(p)
            continue
        if p["cond"] is None:
            # Part 0: keep it without its hit, then the two hit-only parts.
            fixed, flags, aux, slots, trailing, size = split_hit(p["payload"][1:])
            hit_bytes = p["payload"][1:1 + size]
            rest = p["payload"][1 + size:]
            q = dict(p, payload=bytes([p["payload"][0] & ~1]) + rest)
            out.append(q)
            only_hit = bytes([1]) + hit_bytes
            base = {"hdr": list(hdr_t), "expr": b"", "dur": None, "extra": b""}
            out.append(dict(base, cond=sa.condition_with_tests(reader, cond_t, is0), payload=only_hit))
            out.append(dict(base, cond=sa.condition_with_tests(reader, cond_t, not0),
                            payload=super_payload(only_hit, cfg, knockdown)))
            if last is not None:
                out.append(dict(base, cond=sa.condition_with_tests(reader, cond_t, is2),
                                payload=super_payload(only_hit, cfg, knockdown, last)))
        else:
            tests = _tests_of(reader, p["cond"])
            stock = dict(p, cond=sa.condition_with_tests(reader, p["cond"], sa.join_expressions(tests, is0)))
            sup = dict(p, cond=sa.condition_with_tests(reader, p["cond"], sa.join_expressions(tests, not0)),
                       payload=super_payload(p["payload"], cfg, knockdown))
            out += [stock, sup]
            if last is not None:
                out.append(dict(p, cond=sa.condition_with_tests(reader, p["cond"], sa.join_expressions(tests, is2)),
                                payload=super_payload(p["payload"], cfg, knockdown, last)))
    return out


def build_replacements(reader, foit, art_size, cfg):
    tables = sa.table_spans(reader, foit, art_size)
    flag = cfg["flag"]            # Dahlia's flag and the round's copy (same index)
    reps = []
    base_cfg = cfg
    for ent in base_cfg["entities"]:
        cfg = base_cfg
        path = next(p for p in tables if len(p) == 1 and p[0][0] == ent["index"])
        states = tables[path]["states"]
        names = [s["name"] for s in states]
        all_parts = []
        parsed = {}
        for si, s in enumerate(states):
            frames = [sa.parse_frame(reader, foit, f) for f in s["frames"]]
            tick = sa.parse_parts(reader, foit, s["tickParts"])[0] if s["tickParts"] is not None else None
            parsed[si] = (frames, tick)
            all_parts += [f["parts"] for f in frames] + ([tick] if tick else [])
        template = _cond_template(reader, all_parts)
        knock = ent.get("knockdown", False)
        air = ent.get("airburst")
        if air and air.get("hitKey") is not None:
            # In a round's hit scripts k160 is the round's own keyed flags (the k32 map it reads as
            # k32 itself; stock writes k160:0 there). The super hit sets key hitKey and stores the
            # victim's x / y (+ centerUp at the burst) under the trackKeys.
            kf = lambda k: [160, f32(k)]
            hx = []
            if air.get("trackKeys"):
                kx, ky = air["trackKeys"]
                hx += [E(1, V(160), C(0), kf(kx)), E(1, V(161), C(0), kf(ky))]
            hx += [E(1, C(1), C(0), kf(air["hitKey"]))]
            cfg = dict(cfg, _hitExtra=hx)
        elif air and air.get("hitFlag"):
            # Burst trigger set by the super hit itself (k129 is the round in its hit scripts): the
            # first hit stores the victim's position (x, and y + centerUp) in the round and sets
            # hitFlag; the stock rebound flag is not needed.
            hf = air["hitFlag"]
            hx = []
            if air.get("track"):
                tx, ty = air["track"]
                hx += [E(1, V(160), C(0), [129, tx]), E(1, V(161), C(0), [129, ty])]
            hx += [E(1, C(1), C(0), [129, hf])]
            cfg = dict(cfg, _hitExtra=hx)
        ent_cfg = cfg
        for si, s in enumerate(states):
            frames, tick = parsed[si]
            cfg = ent_cfg
            if air and air.get("checkDamage") is not None and s["name"] != air["to"]:
                # The round's own (trigger) hit: checkDamage x stock; the burst keeps rounds.damage.
                cfg = dict(ent_cfg, damage=air["checkDamage"])
                if base_cfg.get("silentTrigger"):
                    cfg["_noSpark"] = True   # the burst keeps its own spark and sounds
            # With lastLift every entity gets a last-shot (flag 2) variant ({} = the super hit).
            ent_last = ent.get("last", {} if cfg.get("lastLift") else None)
            changed = False
            new_frames = []
            for fi, fr in enumerate(frames):
                parts = twin_parts(reader, fr["parts"], template, flag, cfg, knock, ent_last)
                if si == names.index(ent["copyIn"]) and fi == 0:
                    p0 = dict(parts[0])
                    p0["expr"] = sa.join_expressions(sa.expressions([E(1, [9, flag], C(0), V(flag))]), p0["expr"])
                    parts[0] = p0
                if parts != fr["parts"]:
                    changed = True
                new_frames.append(sa.serialize_frame(dict(fr, parts=parts)))
            add_hit = ent.get("addHit")
            if add_hit and s["name"] == add_hit["state"]:
                # A super-only copy of the round's own hit on this state (the burst of a round
                # whose explosion has no hit in stock).
                src_frames = parsed[names.index(add_hit["fromState"])][0]
                src = src_frames[add_hit.get("fromFrame", 0)]["parts"][add_hit.get("fromPart", 0)]
                fixed_, flags_, aux_, slots_, trailing_, size_ = split_hit(src["payload"][1:])
                only_hit = bytes([1]) + src["payload"][1:1 + size_]
                fi = add_hit.get("frame", 0)
                frx = sa.parse_frame(reader, new_frames[fi], (0, len(new_frames[fi])))
                frx["parts"].append({"cond": sa.condition_with_tests(reader, template[0], sa.expressions(
                                         [E(21, V(flag), C(0), C(0), True)] if ent_last is None else
                                         [E(18, V(flag), C(0), C(1), True)])),
                                     "hdr": list(template[1]), "dur": None, "extra": b"", "expr": b"",
                                     "payload": super_payload(only_hit, cfg, knock)})
                if ent_last is not None:
                    frx["parts"].append({"cond": sa.condition_with_tests(reader, template[0], sa.expressions(
                                             [E(18, V(flag), C(0), C(2), True)])),
                                         "hdr": list(template[1]), "dur": None, "extra": b"", "expr": b"",
                                         "payload": super_payload(only_hit, cfg, knock, ent_last)})
                new_frames[fi] = sa.serialize_frame(frx)
                changed = True
            big = ent.get("explodeScale")
            if big and s["name"] == big["state"]:
                # Bigger explosion: actor scale v54 (it sizes her knife pieces and saw shards too).
                fr0 = sa.parse_frame(reader, new_frames[0], (0, len(new_frames[0])))
                fr0["parts"].append({"cond": sa.condition_with_tests(reader, template[0], sa.expressions(
                                         [E(21, V(flag), C(0), C(0), True)])),
                                     "hdr": list(template[1]), "dur": None, "extra": b"", "payload": b"\x00",
                                     "expr": sa.expressions([E(1, C(big["scale"]), C(0), V(54))])})
                new_frames[0] = sa.serialize_frame(fr0)
                changed = True
            new_tick = None
            if tick is not None:
                tp = twin_parts(reader, tick, template, flag, cfg, knock, ent_last)
                if tp != tick:
                    changed = True
                new_tick = tp
            speed = ent.get("speed")
            if speed and s["name"] == speed["state"]:
                # Faster super rounds: after the stock speed is set, [flag != 0] each speed var *= factor
                # (v158/v159 for Lightning's straight flight, v175 = step along the curved path
                # for Fire and Ice).
                fast = {"cond": sa.condition_with_tests(reader, template[0], sa.expressions(
                            [E(21, V(flag), C(0), C(0), True)])),
                        "hdr": list(template[1]), "dur": None, "extra": b"", "payload": b"\x00",
                        "expr": sa.expressions([E(4, V(v), C(speed["factor"]), V(v))
                                                for v in speed.get("vars", [158, 159])])}
                if speed.get("in") == "tick":
                    new_tick = (new_tick if new_tick is not None else list(tick or [])) + [fast]
                else:
                    fr0 = sa.parse_frame(reader, new_frames[0], (0, len(new_frames[0])))
                    fr0["parts"].append(fast)
                    new_frames[0] = sa.serialize_frame(fr0)
                changed = True
            transitions = None
            if air and s["name"] == air["state"]:
                counter = air["counter"]
                # hitTest: a variable of the round itself that the engine sets when its hit connects
                # (v1, as on the characters); else hitFlag (written by the hit script); else the
                # stock rebound flag.
                rebound = ([32, f32(air["hitKey"])] if air.get("hitKey") is not None else
                           V(air["hitTest"]) if air.get("hitTest") else
                           V(air["hitFlag"]) if air.get("hitFlag") else [32, air["reboundFlag"]])
                tests = sa.expressions([E(21, V(flag), C(0), C(0), True), E(21, rebound, C(0), C(0), True)])
                count_expr = [E(2, V(counter), C(1), V(counter))]
                if air.get("trackKeys"):
                    kx, ky = [[32, f32(k)] for k in air["trackKeys"]]
                    count_expr += [E(3, kx, V(160), V(146)), E(4, V(146), V(56), V(146)), E(2, V(160), V(146), V(160)),
                                   E(2, ky, C(air.get("centerUp", 0)), V(161))]
                elif air.get("track"):
                    # Sit at the victim's position from the hit (body centre: y + centerUp).
                    tx, ty = air["track"]
                    # x writes are applied in the round's facing: x += (target - x) * facing.
                    # (v146: the stock path's own temporary, recomputed before each use.)
                    count_expr += [E(3, V(tx), V(160), V(146)), E(4, V(146), V(56), V(146)), E(2, V(160), V(146), V(160)),
                                   E(2, V(ty), C(air.get("centerUp", 0)), V(161))]
                if air.get("stop"):
                    # The round stays where it hit (no rebound flight) until the burst.
                    count_expr += [E(1, C(0), C(0), V(v)) for v in air.get("stopVars", (158, 159))]
                count = {"cond": sa.condition_with_tests(reader, template[0], tests), "hdr": list(template[1]),
                         "expr": sa.expressions(count_expr), "dur": None, "extra": b"",
                         "payload": b"\x00"}
                new_tick = (new_tick or []) + [count]
                trans = [bytes(foit[a:b]) for a, b in s["transitions"]]
                target = names.index(air["to"])
                cond_tpl = bytes(foit[s["transitions"][0][0] + 2:s["transitions"][0][1]])
                tcond = _auto_condition(reader, cond_tpl, sa.expressions([
                    E(21, V(flag), C(0), C(0), True), E(19, V(counter), C(0), C(air["ticks"]), True)]))
                transitions = [int(target).to_bytes(2, "little") + tcond] + trans
                changed = True
            if si == names.index(ent["copyIn"]) and air:
                # counter = 0 on the round's first frame
                fr0 = sa.parse_frame(reader, new_frames[0], (0, len(new_frames[0])))
                fr0["parts"][0]["expr"] = sa.join_expressions(fr0["parts"][0]["expr"], sa.expressions(
                    [E(1, C(0), C(0), V(air["counter"]))] + ([E(1, C(0), C(0), V(air["hitFlag"]))] if air.get("hitFlag") else [])
                    + ([E(1, C(0), C(0), [32, f32(air["hitKey"])])] if air.get("hitKey") is not None else [])))
                new_frames[0] = sa.serialize_frame(fr0)
            if changed or si == names.index(ent["copyIn"]):
                data = sa.rebuild_state(foit, s, new_frames,
                                        sa.serialize_parts(new_tick) if new_tick is not None else None, transitions)
                reps.append((s["start"], s["end"], data))
    return reps


def _auto_condition(reader, template, tests):
    """A one-step condition from a transition record's condition, with new tests."""
    c = reader.Cursor(template, 0)
    reader.skip_condition(c)
    head = bytes(template[:7])
    cnt = int.from_bytes(template[4:6], "little")
    if cnt + (1 if template[6] & 2 else 0) != 1:
        raise ValueError("Transition template must have one step")
    return sa.condition_with_tests(reader, template, tests)


def apply(reader, foit, art_size, cfg):
    return sa.replace_spans(reader, foit, art_size, build_replacements(reader, foit, art_size, cfg))
