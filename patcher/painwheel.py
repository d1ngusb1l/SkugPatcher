"""Painwheel: Buer Thresher reach, charged Nail assists, Nail storage and a one-bar Hatred Install.

Flags 26 to 29 of the fighter's flag bank are free in her stock data and last
across states. 26 marks the one-bar install, 29 a stored Nail, 27 and 28 the
charge stages it had reached.
"""
import re
import struct

import sprite_boxes
import state_append as sa
import transition_edits as te
from build_stitch import C, E, V

HATRED, HALF, KEPT_2, KEPT_3, STORED = 25, 26, 27, 28, 29
ON_POINT, SKIP, SCALE_LIMIT, TECH_TIME = 27, 58, 159, 129
STAGE_2, STAGE_3, CHARGING, RELEASING = 169, 170, 171, 172
STAGE_WINDOW = 172
ASSIGN, SET_IF, SET_UNLESS = 1, 14, 15
EQUAL, NOT_EQUAL, AT_LEAST = 18, 21, 19
# What a condition asks of a button: 0 down this tick, 2 down or let go this tick, 3 held from an
# earlier tick, 4 up, 8 anything but 3 (so also true on the tick it goes down), 9 anything but 4, 10 anything.
PRESSED_NOW, RELEASED_NOW, PRESSED, HELD, UP, NOT_HELD, NOT_UP, IGNORED = 0, 1, 2, 3, 4, 8, 9, 10
LP, MP, HP, LK, MK, HK, KICKS = 0, 1, 2, 3, 4, 5, 8     # button codes in a condition step; 8 is any two kicks
NAILS = {"s.NailPunch_M": MP, "s.NailPunch_H": HP}
ASSISTS = "Assist_Called_DoAction"
TWO_PUNCHES = 9
ANY, NEUTRAL = b"\x09\x0a\x0a", b"\x08\x0a\x0a"


def flag(number):
    return [32, C(number)[1]]


def one(*spec):
    return sa.expressions([E(*spec)])


def test(left, opcode, value):
    return one(opcode, left, C(0), C(value), True)


def compile_painwheel(asset, preset):
    import compile_preset as cp
    if asset.sha256 != preset["foitSha256"]:
        raise cp.PresetError("Recheck Painwheel against this FOIT")
    if preset["feature"] not in FEATURES:
        raise cp.PresetError("Unknown Painwheel change")
    config = {k: preset[k] for k in ("feature", "pixels", "sideBox", "raiseHurt", "ticks", "scaling", "up", "damageScale", "safeTicks", "freeze") if k in preset}
    return {"edits": [], "stateAppends": [{"kind": "painwheel", "config": config}]}


def apply(reader, data, art_size, cfg):
    return FEATURES[cfg["feature"]](reader, bytes(data), art_size, cfg)


def _states(reader, data, art_size):
    return {s["name"]: dict(s, stateId=i)
            for i, s in enumerate(sa.table_spans(reader, data, art_size)[()]["states"])}


def _word(data, pos):
    return int.from_bytes(data[pos:pos + 2], "little")


def _frames(reader, data, state):
    return [sa.parse_frame(reader, data, span) for span in state["frames"]]


def _rebuilt(data, state, frames, transitions=None):
    return sa.rebuild_state(data, state, frames=[sa.serialize_frame(f) for f in frames], transitions=transitions)


def _add(part, *specs):
    part["expr"] = sa.join_expressions(part["expr"], *[one(*spec) for spec in specs])


def _part(cond, *specs):
    return {"cond": cond, "hdr": [2, 0, 128], "expr": sa.expressions([E(*s) for s in specs]), "dur": None,
            "extra": b"", "payload": b"\0"}


def _condition(reader, record):
    return te.parse_condition(reader, record, 0)


def _with(reader, record, tests=None, buttons=None, before=None):
    """A condition record with the first step's tests or button codes replaced, and the button codes of the step before it."""
    condition = _condition(reader, record)
    step = condition["steps"][0]
    for button, code in (before or {}).items():
        condition["steps"][1]["buttons"][button] = code
    if tests is not None:
        step["tests"] = sa.join_expressions(*tests)
    for button, code in (buttons or {}).items():
        step["buttons"][button] = code
    return te.serialize_condition(condition)


# --- Buer Thresher -------------------------------------------------------------------

def _sprites_of(reader, data, art_size, names):
    """{sprite: states using it} for the sprites shown by the named root states."""
    users = {}
    for path, table in sa.table_spans(reader, data, art_size).items():
        for state in table["states"]:
            for a, _ in state["frames"]:
                users.setdefault(struct.unpack_from("<3H", data, a)[1], set()).add((path, state["name"]))
    wanted = {((), name) for name in names}
    return {ref: who for ref, who in users.items() if ref and who & wanted}


def thresher_reach(reader, data, art_size, cfg):
    """First two hits: the front edge of the opening boxes moves out, and a new box covers the space beside her body."""
    _, entries, _ = sprite_boxes.sprite_entries(reader, data, art_size)
    frames = _states(reader, data, art_size)["Gaebolga_Second"]["frames"]
    shown = [struct.unpack_from("<3H", data, a)[1] for a, _ in frames]
    users = _sprites_of(reader, data, art_size, ["Gaebolga_Second"])
    opening, sprites = shown[5], sorted({r for r in shown[1:20] if r and entries[r - 1][2][0]})
    if len(entries[opening - 1][2][0]) != 3 or len(sprites) != 5 or any(len(users[r]) != 1 for r in sprites):
        raise ValueError("Buer Thresher's first hit sprites changed")
    edits = []
    for ref in sprites:
        start, end, groups = entries[ref - 1]
        boxes = [list(struct.unpack_from("<4i", data, o)) for o in groups[0]]
        if ref == opening:
            for box in boxes:
                box[3] += cfg["pixels"]
        boxes.append(cfg["sideBox"])
        edits.append((groups[0][0] - 2, groups[0][-1] + 16,
                      len(boxes).to_bytes(2, "little") + b"".join(struct.pack("<4i", *b) for b in boxes)))
    return sa.replace_spans(reader, data, art_size, edits)


def _raise_top(reader, data, art_size, names, pixels):
    """Move the top edge of the highest attack box of every attack sprite of these states up."""
    _, entries, _ = sprite_boxes.sprite_entries(reader, data, art_size)
    out, count = bytearray(data), 0
    for ref, who in _sprites_of(reader, data, art_size, names).items():
        boxes = entries[ref - 1][2][0]
        if not boxes:
            continue
        if any(path or name not in names for path, name in who):
            raise ValueError("Attack sprite shared with another move")
        top = min(boxes, key=lambda o: struct.unpack_from("<i", data, o)[0])
        struct.pack_into("<i", out, top, struct.unpack_from("<i", data, top)[0] - pixels)
        count += 1
    return bytes(out), count


def reaper_l_height(reader, data, art_size, cfg):
    """Ground L Buer Reaper: the reaching blade's box is taller."""
    states = _states(reader, data, art_size)
    ref = struct.unpack_from("<3H", data, states["s.Scythe_L"]["frames"][13][0])[1]
    _, entries, _ = sprite_boxes.sprite_entries(reader, data, art_size)
    names = {name for _, name in _sprites_of(reader, data, art_size, ["s.Scythe_L"])[ref]}
    if names != {"s.Scythe_L", "s.Scythe_L_Hit"} or len(entries[ref - 1][2][0]) != 1:
        raise ValueError("L Buer Reaper's blade sprite changed")
    out, box = bytearray(data), entries[ref - 1][2][0][0]
    struct.pack_into("<i", out, box, struct.unpack_from("<i", data, box)[0] - cfg["up"])
    return bytes(out)


def crawl_height(reader, data, art_size, cfg):
    """Death Crawl: the top edge of the moving hit goes up, and new boxes touch the front and back of that high box.

    sideBox is (pixels above the raised top, height, width). The body box that
    reaches the ground ends raiseHurt pixels higher.
    """
    out, count = _raise_top(reader, data, art_size, ["Crawl_Loop"], cfg["up"])
    if count != 8:
        raise ValueError("Death Crawl sprites changed")
    above, height, width = cfg["sideBox"]
    _, entries, _ = sprite_boxes.sprite_entries(reader, out, art_size)
    edits = []
    for ref in _sprites_of(reader, out, art_size, ["Crawl_Loop"]):
        boxes = [struct.unpack_from("<4i", out, o) for o in entries[ref - 1][2][0]]
        if not boxes:
            continue
        top, _, back, front = min(boxes)
        side = top - above, top - above + height
        boxes += [(*side, front, front + width), (*side, back - width, back)]
        offsets = entries[ref - 1][2][0]
        edits.append((offsets[0] - 2, offsets[-1] + 16,
                      len(boxes).to_bytes(2, "little") + b"".join(struct.pack("<4i", *b) for b in boxes)))
        body = entries[ref - 1][2][1]
        lowest = max(body, key=lambda o: struct.unpack_from("<4i", out, o)[1])
        bottom, = struct.unpack_from("<i", out, lowest + 4)
        if bottom != 9:
            raise ValueError("Death Crawl body boxes changed")
        edits.append((lowest + 4, lowest + 8, struct.pack("<i", bottom - cfg["raiseHurt"])))
    return sa.replace_spans(reader, out, art_size, edits)


# --- c.MP ----------------------------------------------------------------------------

def crouch_mp_pull(reader, data, art_size, cfg):
    """2MP's launching hit gets the push and speeds of its other hits, which send down. Damage is unchanged."""
    state = _states(reader, data, art_size)["c.MP"]
    parts, _ = sa.parse_parts(reader, data, state["tickParts"])
    last, other = parts[0], parts[1]
    # Constants written to push time, push, push change and the two speeds, in both hit scripts.
    constant = re.compile(rb"\x00\x00\x01[\x00\x02]\x01(....)\x00{4}([\x5f-\x61\x9e\x9f])", re.S)
    wanted = constant.findall(other["payload"])
    found = constant.findall(last["payload"])
    if len(found) != 10 or [d for _, d in found] != [d for _, d in wanted] or struct.pack("<f", 14) not in [v for v, _ in found]:
        raise ValueError("2MP hits changed")
    values = iter(v for v, _ in wanted)
    last["payload"] = constant.sub(lambda m: m[0][:5] + next(values) + m[0][9:], last["payload"])
    blob = sa.rebuild_state(data, state, tick_parts=sa.serialize_parts(parts))
    return sa.replace_spans(reader, data, art_size, [(state["start"], state["end"], blob)])


# --- c.LP ----------------------------------------------------------------------------

def crouch_lp(reader, data, art_size, cfg):
    """2LP let go early starts 4 ticks sooner. The held, armored version keeps its timing.

    Three ticks come off the first drawing (shown for 5) and one off the second
    (shown for 3). The hold frames, which a release skips, give the four ticks
    back, and armor still starts on tick 6.
    """
    state = _states(reader, data, art_size)["c.WP"]
    frames = _frames(reader, data, state)
    ticks = lambda i: frames[i]["parts"][0]["dur"]
    if [ticks(i) for i in (1, 3, 5, 6, 8, 9, 10, 11, 12, 13, 14, 16, 18)] != [1, 1, 3, 1, 2, 2, 2, 2, 2, 2, 2, 2, 2]:
        raise ValueError("2LP timing changed")
    armor = one(SET_UNLESS, C(1), flag(HATRED), V(123))
    records = te.split_expressions(frames[7]["parts"][0]["expr"])
    if armor not in records:
        raise ValueError("2LP armor changed")
    frames[7]["parts"][0]["expr"] = sa.join_expressions(*[x for x in records if x != armor])
    _add(frames[3]["parts"][0], (ASSIGN, C(1), C(0), V(SKIP)))
    frames[3]["parts"][0]["dur"], frames[3]["parts"][0]["hdr"] = None, list(frames[2]["parts"][0]["hdr"])
    frames[3]["parts"][0]["extra"] = frames[2]["parts"][0]["extra"]
    frames[5]["parts"][0]["dur"] = 1
    frames[8]["parts"][0]["dur"] = 1
    for i in (10, 11, 12, 13):
        frames[i]["parts"][0]["dur"] = 3
    hold = _with(reader, frames[9]["parts"][1]["cond"], tests=[test(flag(22), NOT_EQUAL, 0)])
    start = {"sprites": [0, 0, 0], "parts": [dict(frames[2]["parts"][0], expr=one(ASSIGN, C(1), C(0), V(SKIP))),
                                             dict(_part(hold), expr=armor)]}
    frames.insert(10, start)
    return sa.replace_spans(reader, data, art_size, [(state["start"], state["end"], _rebuilt(data, state, frames))])


# --- Tag in ---------------------------------------------------------------------------

def tag_in_grab(reader, data, art_size, cfg):
    """The tag in's grab always sets its tech time to -10, which the throw turns into no tech window.

    Stock does this only in Hatred Install, or when the victim is already in a combo.
    """
    state = _states(reader, data, art_size)["TagIn_Normal_Catch"]
    frames = _frames(reader, data, state)
    part = frames[0]["parts"][0]
    records = te.split_expressions(part["expr"])
    hatred_only, always = one(SET_IF, C(-10), flag(HATRED), V(TECH_TIME)), one(ASSIGN, C(-10), C(0), V(TECH_TIME))
    if records.count(hatred_only) != 1:
        raise ValueError("Tag in grab changed")
    part["expr"] = sa.join_expressions(*[always if x == hatred_only else x for x in records])
    return sa.replace_spans(reader, data, art_size, [(state["start"], state["end"], _rebuilt(data, state, frames))])


# --- Buer Overdrive ------------------------------------------------------------------

def overdrive(reader, data, art_size, cfg):
    """Level 3: invulnerable through the first active ticks, a longer freeze for the opponent, more damage."""
    states = _states(reader, data, art_size)
    names = ("SuperSpinDash_Roll_Start", "SuperSpinDash_Roll", "SuperSpinDash_RollImpact")
    changes, hits, stops = [], 0, 0
    old_stop = one(2, [17, 52], C(5), [17, 52])
    for name in names:
        state = states[name]
        frames = _frames(reader, data, state)
        tick, _ = sa.parse_parts(reader, data, state["tickParts"])
        for part in [p for f in frames for p in f["parts"]] + tick:
            raw = part["payload"]
            if part["expr"] and any(r[2] & 1 and r[-1] == STAGE_WINDOW for r in te.split_expressions(part["expr"])):
                raise ValueError("Buer Overdrive scratch variable in use")
            if raw[0] & 1:
                damage, chip = struct.unpack_from("<HH", raw, 8)
                up = lambda x: int(x * cfg["damageScale"] + 0.5)
                part["payload"] = raw[:8] + struct.pack("<HH", up(damage), up(chip)) + raw[12:]
                hits += 1
            if part["expr"] and old_stop in te.split_expressions(part["expr"]):
                part["expr"] = sa.join_expressions(*[one(2, [17, 52], C(cfg["freeze"]), [17, 52]) if r == old_stop else r
                                                     for r in te.split_expressions(part["expr"])])
                stops += 1
        script = bytes(data[state["script"][0]:state["script"][1]])
        if script[0] != 1:
            raise ValueError("Buer Overdrive scripts changed")
        if name == names[0]:
            _add(frames[0]["parts"][0], (ASSIGN, C(cfg["safeTicks"]), C(0), V(STAGE_WINDOW)))
            script = b"\x01" + sa.join_expressions(script[1:], one(ASSIGN, C(23), C(0), V(61)))
        elif name == names[1]:
            script = b"\x01" + sa.join_expressions(
                script[1:], one(SET_IF, C(23), V(STAGE_WINDOW), V(61)), one(3, V(STAGE_WINDOW), C(1), V(STAGE_WINDOW)),
                one(11, V(STAGE_WINDOW), C(0), V(STAGE_WINDOW)))
        blob = sa.rebuild_state(data, state, frames=[sa.serialize_frame(f) for f in frames], tick_parts=sa.serialize_parts(tick))
        routes = b"".join(bytes(data[a:b]) for a, b in state["transitions"])
        tail = bytes(data[state["script"][0]:state["script"][1]]) + routes
        if not blob.endswith(tail):
            raise ValueError("State script position")
        changes.append((state["start"], state["end"], blob[:len(blob) - len(tail)] + script + routes))
    if hits not in (5, 7) or stops != 1:        # half_hatred adds two copies
        raise ValueError("Buer Overdrive hits changed")
    return sa.replace_spans(reader, data, art_size, changes)


# --- Gae Bolga Stinger ---------------------------------------------------------------

def _button_of(reader, part, button):
    if not part["cond"]:
        return IGNORED
    return _condition(reader, part["cond"])["steps"][0]["buttons"][button]


def charged_assists(reader, data, art_size, cfg):
    """236LP+MP and 236MP+HP custom assists: full M and H charges, added after the 42 stock choices.

    The assist list is matched in order, so the single button entries now need
    the paired button up. Their positions do not move. The select screen locks in
    the first match, so both buttons have to go down on the same tick, as for the
    dash.
    """
    states = _states(reader, data, art_size)
    if len(states) != len(sa.root_spans(reader, data, art_size)["states"]):
        raise ValueError("Duplicate state names")
    new = []
    for name, button in NAILS.items():
        frames = _frames(reader, data, states[name])
        for index, frame in enumerate(frames):
            kept = []
            for part in frame["parts"]:
                code = _button_of(reader, part, button)
                if code == NOT_HELD:
                    continue        # the early release
                if code == HELD:
                    if index != 8:
                        raise ValueError(f"{name}: unexpected held test")
                    part["cond"] = _with(reader, part["cond"], buttons={button: IGNORED})
                kept.append(part)
            frame["parts"] = kept
        new.append((name + "_FullCharge", _rebuilt(data, states[name], frames)))

    # The list and its header hold the same conditions in the same order.
    pairs = {10: ("s.NailPunch_M", LP), 11: ("s.NailPunch_M", LP), 12: ("s.NailPunch_H", MP), 13: ("s.NailPunch_H", MP)}
    exclude = {8: (MP,), 9: (MP,), 10: (LP, HP), 11: (LP, HP), 12: (MP,), 13: (MP,)}
    # The standing and crouching punches sit before the new entries and accept any direction.
    normals = {29: ("c.WP", LP), 30: ("s.WP", LP), 33: ("c.MP", MP), 34: ("s.MP", MP), 37: ("c.HP", HP), 38: ("s.HP", HP)}
    exclude.update({i: tuple({LP, MP, HP} - {own}) for i, (_, own) in normals.items()})
    header_end = int.from_bytes(data[:4], "little")
    count = _word(data, 13)
    if data[4:13] != b"VRSN\x09\0\0\0\x0b" or count != 42:
        raise ValueError("Custom assist header changed")
    items, pos = [], 15
    for _ in range(count):
        start = pos
        pos += 1 + data[pos]
        condition = te.parse_condition(reader, data, pos)
        tail = condition["end"]
        pos = tail + 5 + 2 * _word(data, tail + 3)
        items.append([bytes(data[start:start + 1 + data[start]]), condition, bytes(data[tail:pos])])
    rest = bytes(data[pos:header_end])
    pack = lambda item: item[0] + te.serialize_condition(item[1]) + item[2]
    if b"".join(map(pack, items)) != data[15:pos]:
        raise ValueError("Custom assist header did not read back")

    action = states[ASSISTS]
    routes = [bytes(data[a:b]) for a, b in action["transitions"]]
    if any(_word(routes[i], 0) != states[name]["stateId"] for i, (name, _) in normals.items()):
        raise ValueError("Custom assist punches changed")
    target = {name: len(states) + i for i, name in enumerate(NAILS)}
    added_items, added_routes = [], []
    for index, (name, extra) in pairs.items():
        want = states[name]["stateId"]
        if _word(routes[index], 0) != want or bytes(items[index][1]["steps"][0]["buttons"]) != bytes(
                _condition(reader, routes[index][2:])["steps"][0]["buttons"]):
            raise ValueError("Custom assist list changed")
        extra_item = [items[index][0], te.parse_condition(reader, te.serialize_condition(items[index][1]), 0), items[index][2]]
        extra_item[1]["steps"][0]["buttons"][extra] = PRESSED
        added_items.append(extra_item)
        added_routes.append(target[name].to_bytes(2, "little") + _with(reader, routes[index][2:], buttons={extra: PRESSED}))
    for index, buttons in exclude.items():
        codes = {b: UP for b in buttons}
        routes[index] = routes[index][:2] + _with(reader, routes[index][2:], buttons=codes)
        for button, code in codes.items():
            if items[index][1]["steps"][0]["buttons"][button] != IGNORED:
                raise ValueError("Custom assist buttons changed")
            items[index][1]["steps"][0]["buttons"][button] = code
    # Entry 1 is the dash: any two punches, any direction, so it would take both
    # new inputs. It now asks for a neutral stick. A copy after the new entries
    # still gives the dash for every other direction.
    dash = te.parse_condition(reader, te.serialize_condition(items[1][1]), 0)
    step = dash["steps"][0]
    if _word(routes[1], 0) != states["DashFwd"]["stateId"] or step["directions"] != ANY or step["buttons"][TWO_PUNCHES] != PRESSED_NOW:
        raise ValueError("Custom assist dash changed")
    added_items.append([items[1][0], dash, items[1][2]])
    added_routes.append(routes[1])
    condition = _condition(reader, routes[1][2:])
    condition["steps"][0]["directions"] = items[1][1]["steps"][0]["directions"] = NEUTRAL
    routes[1] = routes[1][:2] + te.serialize_condition(condition)
    routes[count:count] = added_routes
    items += added_items
    header = data[4:13] + len(items).to_bytes(2, "little") + b"".join(map(pack, items)) + rest
    header = (len(header) + 4).to_bytes(4, "little") + header

    data = sa.append(reader, data, art_size, new, [])
    action = _states(reader, data, art_size)[ASSISTS]
    return sa.replace_spans(reader, data, art_size, [
        (0, header_end, header),
        (action["start"], action["end"], sa.rebuild_state(data, action, transitions=routes))])


def nail_storage(reader, data, art_size, cfg):
    """Another punch during the M or H charge stores it. The next held charge then releases at once at the stored stage."""
    states = _states(reader, data, art_size)
    new, changes = [], []
    for name, button in NAILS.items():
        state = states[name]
        frames = _frames(reader, data, state)
        released = next(p["cond"] for p in frames[9]["parts"] if _button_of(reader, p, button) == NOT_HELD)
        held = next(p["cond"] for p in frames[8]["parts"] if _button_of(reader, p, button) == HELD)
        idle = _with(reader, released, buttons={button: IGNORED})
        if any(r[0] & 1 and r[-1] in (CHARGING, RELEASING) for f in frames for p in f["parts"] if p["expr"]
               for r in te.split_expressions(p["expr"])):
            raise ValueError(f"{name}: scratch variable in use")

        # The way back: the wind-up sprites in reverse, 11 ticks.
        back = [(20, 2), (19, 2), (6, 2), (5, 2), (4, 1), (3, 1), (1, 1)]
        if sum(t for _, t in back) != cfg["ticks"]:
            raise ValueError("Nail storage recovery length")
        cancel = [{"sprites": [0, 0, 0], "parts": [dict(frames[2]["parts"][0], expr=sa.expressions([
            E(ASSIGN, C(1), C(0), V(SKIP)), E(ASSIGN, C(0), C(0), flag(5)), E(ASSIGN, C(1), C(0), flag(STORED)),
            E(ASSIGN, V(STAGE_2), C(0), flag(KEPT_2)), E(ASSIGN, V(STAGE_3), C(0), flag(KEPT_3))]))]}]
        for index, ticks in back:
            cancel.append({"sprites": list(frames[index]["sprites"]),
                           "parts": [dict(frames[index]["parts"][0], expr=b"", dur=ticks)]})
        routes = [bytes(data[a:b]) for a, b in state["transitions"]]
        hurt = [i for i, r in enumerate(routes) if _word(r, 0) in (states["j.Hit"]["stateId"], states["s.Hit"]["stateId"])]
        if hurt != [2, 3]:
            raise ValueError(f"{name}: hit routes changed")
        store = len(states) + len(new)
        new.append((name + "_Store", _rebuilt(data, state, cancel, transitions=routes[:4])))

        _add(frames[0]["parts"][0], (ASSIGN, C(0), C(0), V(CHARGING)), (ASSIGN, C(0), C(0), V(RELEASING)),
             (ASSIGN, C(0), C(0), V(STAGE_2)), (ASSIGN, C(0), C(0), V(STAGE_3)))
        _add(frames[9]["parts"][0], (ASSIGN, C(1), C(0), V(CHARGING)))
        # Full charge is reached 3 ticks before the throw, so storing stays open for 7 more.
        _add(frames[23]["parts"][0], (ASSIGN, C(0), C(0), V(CHARGING)))
        frames[9]["parts"].append(_part(_with(reader, held, tests=[test(flag(STORED), NOT_EQUAL, 0), test(V(ON_POINT), NOT_EQUAL, 0)]),
                                        (ASSIGN, C(1), C(0), V(RELEASING)), (ASSIGN, C(0), C(0), flag(STORED))))
        fast = _with(reader, idle, tests=[test(V(RELEASING), NOT_EQUAL, 0)])
        for index in range(9, 21):
            power = {13: [(ASSIGN, flag(KEPT_2), C(0), V(STAGE_2))],
                     20: [(ASSIGN, flag(KEPT_2), C(0), V(STAGE_2)), (ASSIGN, flag(KEPT_3), C(0), V(STAGE_3))]}.get(index, [])
            frames[index]["parts"].append(_part(fast, (ASSIGN, C(1), C(0), V(SKIP)), *power))
        gate = [test(V(CHARGING), EQUAL, 1), test(V(RELEASING), EQUAL, 0), test(V(ON_POINT), NOT_EQUAL, 0)]
        condition = _with(reader, held, tests=gate)
        for other in {LP, MP, HP} - {button}:
            routes.insert(4, store.to_bytes(2, "little") + _with(reader, condition, buttons={other: PRESSED_NOW}))
        changes.append((name, _rebuilt(data, state, frames, transitions=routes)))
    # Append first: the changed routes name the new states.
    output = sa.append(reader, data, art_size, new, [])
    spans = _states(reader, output, art_size)
    return sa.replace_spans(reader, output, art_size, [
        (spans[name]["start"], spans[name]["end"], blob) for name, blob in changes])


# --- Hatred Install ------------------------------------------------------------------

INSTALL = ("s.HatredInstall_FromGrdFly", "s.HatredInstall", "s.HatredInstall_Reversals")
EMPOWERED = ("s.Crawl", "Crawl_Loop", "Gaebolga_Grab", "Gaebolga_Grab_Loop", "s.SuperSpinDash",
             "SuperSpinDash_Roll_Start", "SuperSpinDash_Roll", "SuperSpinDash_RollImpact")


def _plain_values(expr):
    """After each ``value if Hatred`` write, put the ordinary value back during the one-bar install."""
    records, out, last = te.split_expressions(expr), [], {}
    for r in records:
        out.append(r)
        kinds, opcode = r[:3], r[4]
        body = r[5:]
        if kinds == bytes([0, 0, 1]) and opcode == ASSIGN:
            last[body[8]] = body[:4]
        elif kinds == bytes([0, 32, 1]) and opcode == SET_IF and body[4:8] == struct.pack("<f", HATRED):
            if body[8] not in last:
                raise ValueError("No ordinary value before a Hatred value")
            out.append(one(SET_IF, [0, int.from_bytes(last[body[8]], "little")], flag(HALF), V(body[8])))
    return sa.join_expressions(*out), len(out) - len(records)


def _plain_parts(reader, parts):
    """The same for a part list, with Hatred-only parts replaced by their ordinary twins."""
    changed, extra = 0, []
    hatred = lambda opcode: test(flag(HATRED), opcode, 0)
    for part in parts:
        if part["expr"]:
            part["expr"], n = _plain_values(part["expr"])
            changed += n
        if not part["cond"]:
            continue
        condition = _condition(reader, part["cond"])
        tests = te.split_expressions(condition["steps"][0]["tests"]) if condition["steps"][0]["tests"] else []
        if hatred(NOT_EQUAL) in tests:
            part["cond"] = _with(reader, part["cond"], tests=tests + [test(flag(HALF), EQUAL, 0)])
            changed += 1
        elif hatred(EQUAL) in tests:
            i = tests.index(hatred(EQUAL))
            twin = tests[:i] + [hatred(NOT_EQUAL), test(flag(HALF), NOT_EQUAL, 0)] + tests[i + 1:]
            extra.append(dict(part, cond=_with(reader, part["cond"], tests=twin)))
            changed += 1
    parts += extra
    return changed


# The game counts two kicks as a pair when they go down, or are let go, on the same tick or one tick
# apart (0x46BEC0). On the second tick the first kick reads as held, or as up. These are the ways LK can
# be one of the pair: (codes on the tick of the pair, codes on the motion's last direction before it).
WITH_LK = (
    ({KICKS: PRESSED_NOW, LK: PRESSED_NOW}, None),
    ({KICKS: PRESSED_NOW, MK: PRESSED_NOW, HK: UP}, None),      # HK is up, so the other kick was LK
    ({KICKS: PRESSED_NOW, HK: PRESSED_NOW, MK: UP}, None),
    ({KICKS: PRESSED_NOW, LK: NOT_UP}, {LK: PRESSED_NOW}),      # the third kick is held or pressed too
    ({KICKS: RELEASED_NOW, LK: RELEASED_NOW}, None),
    ({KICKS: RELEASED_NOW, LK: UP}, {LK: RELEASED_NOW}),
)


def half_hatred(reader, data, art_size, cfg):
    """214LK+MK or 214LK+HK: Hatred Install for one bar, without the stronger supers and with a lower Reaper limit."""
    # Buer Reaper caps the combo's damage scaling: 0.5, or 0.7 in Hatred, or 0.5 after a DHC.
    old = one(SET_IF, C(0.7), [160, C(HATRED)[1]], V(SCALE_LIMIT))
    half = one(SET_IF, C(cfg["scaling"]), [160, C(HALF)[1]], V(SCALE_LIMIT))
    ordinary = one(SET_UNLESS, C(0.5), [160, C(HATRED)[1]], V(SCALE_LIMIT))
    states = _states(reader, data, art_size)
    changes, hits = [], 0
    for name in [p + ".Scythe_" + b + "_Hit" for p in "sj" for b in "LMH"]:
        state = states[name]
        for index, frame in enumerate(_frames(reader, data, state)):
            touched = False
            for part in frame["parts"]:
                raw = part["payload"]
                chained = bytes([*old[:3], old[3] | 2, *old[4:]])
                if raw[:1] and raw[0] & 1 and chained in raw:
                    if raw.count(chained) != 2:
                        raise ValueError(f"{name}: expected two scaling limits")
                    link = lambda r: bytes([*r[:3], r[3] | 2, *r[4:]])
                    part["payload"] = raw.replace(chained, chained + link(half) + link(ordinary))
                    touched, hits = True, hits + 1
            if touched:
                changes.append((*state["frames"][index], sa.serialize_frame(frame)))
    if hits != 6:
        raise ValueError("Buer Reaper hits changed")

    count = {}
    for name in EMPOWERED:
        state = states[name]
        frames = _frames(reader, data, state)
        count[name] = 0
        blobs = []
        for frame, span in zip(frames, state["frames"]):
            n = _plain_parts(reader, frame["parts"])
            count[name] += n
            blobs.append(sa.serialize_frame(frame) if n else bytes(data[span[0]:span[1]]))
        tick = None
        if state["tickParts"] is not None:
            parts = sa.parse_parts(reader, data, state["tickParts"])
            parts = parts[0] if isinstance(parts, tuple) else parts
            n = _plain_parts(reader, parts)
            count[name] += n
            tick = sa.serialize_parts(parts) if n else None
        changes.append((state["start"], state["end"], sa.rebuild_state(data, state, frames=blobs, tick_parts=tick)))
    if not all(count.values()):
        raise ValueError(f"Hatred values missing: {count}")

    # The normal install, including every DHC into it, clears the marker.
    install = states["s.HatredInstall"]
    first = sa.parse_frame(reader, data, install["frames"][0])
    _add(first["parts"][0], (ASSIGN, C(0), C(0), flag(HALF)))
    changes.append((*install["frames"][0], sa.serialize_frame(first)))
    data = sa.replace_spans(reader, data, art_size, changes)

    # The one-bar copy.
    states = _states(reader, data, art_size)
    install = states["s.HatredInstall"]
    frames = _frames(reader, data, install)
    swap = {one(ASSIGN, C(0), C(0), flag(HALF)): one(ASSIGN, C(1), C(0), flag(HALF)),
            one(ASSIGN, C(200), C(0), V(170)): one(ASSIGN, C(100), C(0), V(170)),
            one(SET_UNLESS, C(2), V(71), V(71)): one(SET_UNLESS, C(1), V(71), V(71))}
    used = []
    for frame in (frames[0], frames[2]):
        records = te.split_expressions(frame["parts"][0]["expr"])
        used += [r for r in records if r in swap]
        frame["parts"][0]["expr"] = sa.join_expressions(*[swap.get(r, r) for r in records])
    if sorted(used) != sorted(swap):
        raise ValueError("Hatred Install cost or flash changed")
    base = len(states)
    landing = states["s.HatredInstall_FromGrdFly"]
    copy = bytearray(sa.rebuild_state(data, landing))
    follow = landing["headerEnd"] + 2 - landing["start"]
    if _word(copy, follow) != install["stateId"]:
        raise ValueError("Hatred Install landing changed")
    copy[follow:follow + 2] = (base + 1).to_bytes(2, "little")
    new = [("s.HatredInstall_Half_FromGrdFly", bytes(copy)), ("s.HatredInstall_Half", _rebuilt(data, install, frames))]

    # Every player route to the install gets the pairs with LK in front, at one bar.
    targets = {landing["stateId"]: base, install["stateId"]: base + 1}
    old_cost, cost = test(V(66), AT_LEAST, 200), test(V(66), AT_LEAST, 100)
    inserts = []
    for state in sa.root_spans(reader, data, art_size)["states"]:
        if state["name"].startswith(("DHC", "AlphaCounter", "Assist_Called")):
            continue
        routes = [(i, bytes(data[a:b])) for i, (a, b) in enumerate(state["transitions"]) if _word(data, a) in targets]
        if not routes:
            continue
        for i, route in routes:
            step = _condition(reader, route[2:])["steps"][0]
            tests = te.split_expressions(step["tests"])
            if tests.count(old_cost) != 1 or test(flag(HATRED), EQUAL, 0) not in tests or step["buttons"][KICKS] != PRESSED:
                raise ValueError(f"{state['name']}: Hatred Install route changed")
            tests[tests.index(old_cost)] = cost
            for buttons, before in WITH_LK:
                inserts.append((state["stateId"], routes[0][0], targets[_word(route, 0)].to_bytes(2, "little") + _with(
                    reader, route[2:], tests=tests, buttons=buttons, before=before)))
    return sa.append(reader, data, art_size, new, inserts)


FEATURES = {"thresher-reach": thresher_reach, "charged-nail-assists": charged_assists,
            "nail-storage": nail_storage, "half-hatred": half_hatred,
            "reaper-l-height": reaper_l_height, "crawl-height": crawl_height, "crouch-lp": crouch_lp, "tag-in-grab": tag_in_grab,
            "crouch-mp-pull": crouch_mp_pull,
            "overdrive": overdrive}
