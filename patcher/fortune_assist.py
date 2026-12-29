"""Ms. Fortune: assists that do all three Cat Scratch swipes, picked with 236 and two punches (preset kind
``fortune-assist``).

Assist select: LP+MP picks the L version, LP+HP the M version and MP+HP the H version. The game takes the first entry of
the list that matches, and a saved choice is a place in that list, so nothing moves: the new entries follow the stock
ones. The stock single punch entries now need the other punches up. The forward dash takes any two punches with any
direction, so its stock entry also asks for two kicks, which leaves it as good as unused, and a copy behind the new
entries gives the dash for everything that is not 236 with exactly two punches.

The move: each new entry leads to a copy of the stock first state that raises flag ``FULL``. With it the first and second
swipe go on by themselves at the moments a player's next punch would be taken: on contact, or late in a whiff. The stock
first states lower the flag, and nothing else leads into the swipes. Without her head the stock first state goes to
her single headless swipe, and so does the copy.
"""
import struct

import painwheel as pw
import state_append as sa
import transition_edits as te
from build_stitch import C

FULL = 40                       # free in her stock data and in every other fighter's hit scripts
ASSIGN = 1
STOCK_CHOICES, DASH = 43, 1
LABEL = b"Fortune_CatScratch"               # "Cat Scratch" without the (L), (M) or (H) of the single swipes
# speed: (its two list entries, their punch, the punches of the full version)
SPEEDS = {"Fast": ((20, 21), pw.LP, (pw.LP, pw.MP)), "Slow": ((22, 23), pw.MP, (pw.LP, pw.HP)),
          "VerySlow": ((24, 25), pw.HP, (pw.MP, pw.HP))}
PUNCH_ENTRIES = {"s.HeadBowlOrRecall": range(14, 20), "s.RekkaBranch_Fast": (20, 21), "s.RekkaBranch_Slow": (22, 23),
                 "s.RekkaBranch_VerySlow": (24, 25), "c.WP": (31,), "s.WP": (32,), "c.MP": (35,), "s.MP": (36,),
                 "c.HP": (39,), "s.HP": (40,)}
PUNCHES = (pw.LP, pw.MP, pw.HP)


def compile_assist(asset, preset):
    import compile_preset as cp
    if asset.sha256 != preset["foitSha256"]:
        raise cp.PresetError("Recheck Ms. Fortune against this FOIT")
    return {"edits": [], "stateAppends": [{"kind": "fortuneAssist", "config": {}}]}


def _header(reader, data):
    """The select screen's list as [name, condition, rest] items, and where it ends."""
    if data[4:13] != b"VRSN\x09\0\0\0\x0b" or pw._word(data, 13) != STOCK_CHOICES:
        raise ValueError("Ms. Fortune's assist list changed")
    items, pos = [], 15
    for _ in range(STOCK_CHOICES):
        start, pos = pos, pos + 1 + data[pos]
        condition = te.parse_condition(reader, data, pos)
        tail = condition["end"]
        pos = tail + 5 + 2 * pw._word(data, tail + 3)
        items.append([bytes(data[start + 1:start + 1 + data[start]]), condition, bytes(data[tail:pos])])
    if b"".join(map(_packed, items)) != data[15:pos]:
        raise ValueError("Ms. Fortune's assist list did not read back")
    return items, pos


def _packed(item):
    name, condition, rest = item
    return bytes([len(name)]) + name + te.serialize_condition(condition) + rest


def _press(condition, codes):
    buttons = condition["steps"][0]["buttons"]
    for button, code in codes.items():
        buttons[button] = code


def _choices(reader, data, states, targets):
    """The select screen's list and the assist state's exits, which hold the same conditions."""
    items, items_end = _header(reader, data)
    action = states[pw.ASSISTS]
    exits = [[pw._word(data, a), te.parse_condition(reader, bytes(data[a + 2:b]), 0)] for a, b in action["transitions"]]
    leads = lambda i, name: exits[i][0] == states[name]["stateId"]
    for i, (item, (_, condition)) in enumerate(zip(items, exits)):
        if [s["buttons"] for s in item[1]["steps"]] != [s["buttons"] for s in condition["steps"]]:
            raise ValueError(f"Assist choice {i} changed")
    copy = lambda condition: te.parse_condition(reader, te.serialize_condition(condition), 0)

    new_items, new_exits = [], []
    for speed, (places, own, pair) in SPEEDS.items():
        codes = {b: pw.PRESSED_NOW if b in pair else pw.UP for b in PUNCHES}
        for i in places:
            name, condition, rest = items[i]
            item, leaving = [LABEL, copy(condition), rest], [targets[speed], copy(exits[i][1])]
            _press(item[1], codes)
            _press(leaving[1], codes)
            new_items.append(item)
            new_exits.append(leaving)
    dash = items[DASH]
    if not leads(DASH, "DashFwd") or dash[1]["steps"][0]["buttons"][pw.TWO_PUNCHES] != pw.PRESSED_NOW:
        raise ValueError("The dash assist changed")
    new_items.append([dash[0], copy(dash[1]), dash[2]])
    new_exits.append([exits[DASH][0], copy(exits[DASH][1])])
    for condition in (dash[1], exits[DASH][1]):
        _press(condition, {pw.KICKS: pw.PRESSED_NOW})

    for name, places in PUNCH_ENTRIES.items():
        for i in places:
            buttons = exits[i][1]["steps"][0]["buttons"]
            own = [b for b in PUNCHES if buttons[b] != pw.IGNORED]
            if not leads(i, name) or len(own) != 1:
                raise ValueError(f"Assist choice {i} changed")
            for condition in (items[i][1], exits[i][1]):
                _press(condition, {b: pw.UP for b in PUNCHES if b not in own})

    exits[STOCK_CHOICES:STOCK_CHOICES] = new_exits
    items += new_items
    header_end = struct.unpack_from("<I", data)[0]
    header = data[4:13] + struct.pack("<H", len(items)) + b"".join(map(_packed, items)) + data[items_end:header_end]
    routes = [struct.pack("<H", target) + te.serialize_condition(condition) for target, condition in exits]
    return [(0, header_end, struct.pack("<I", len(header) + 4) + header),
            (action["start"], action["end"], sa.rebuild_state(data, action, transitions=routes))]


def _go_on(reader, data, state, target):
    """The state with its two exits for the next LP copied in front of them, for the flag instead of the button."""
    routes = [bytes(data[a:b]) for a, b in state["transitions"]]
    first = next((i for i, route in enumerate(routes) if pw._word(route, 0) == target), None)
    if first is None:
        raise ValueError(f"{state['name']}: no exit to the next swipe")
    added = []
    for route in routes[first:first + 2]:
        condition = te.parse_condition(reader, route, 2)
        step, = condition["steps"]
        if pw._word(route, 0) != target or step["buttons"][pw.LP] != pw.PRESSED_NOW:
            raise ValueError(f"{state['name']}: exits to the next swipe changed")
        condition["steps"][0]["buttons"][pw.LP] = pw.IGNORED
        step["tests"] = sa.join_expressions(step["tests"], pw.test(pw.flag(FULL), pw.NOT_EQUAL, 0))
        record = bytearray(te.serialize_condition(condition))
        record[2:4] = bytes(2)              # no input to buffer
        added.append(route[:2] + bytes(record))
    routes[first:first] = added
    return state["start"], state["end"], sa.rebuild_state(data, state, transitions=routes)


def _branch(reader, data, branch, value):
    """A first state that also sets the flag."""
    frames = pw._frames(reader, data, branch)
    (frame,) = frames
    (part,) = frame["parts"]
    pw._add(part, (ASSIGN, C(value), C(0), pw.flag(FULL)))
    return pw._rebuilt(data, branch, frames)


def apply(reader, data, art_size, cfg):
    data = bytes(data)
    states = pw._states(reader, data, art_size)
    targets = {speed: len(states) + i for i, speed in enumerate(SPEEDS)}
    data = sa.append(reader, data, art_size, [
        (f"s.RekkaBranch_{speed}_Full", _branch(reader, data, states["s.RekkaBranch_" + speed], 1)) for speed in SPEEDS], [])
    states = pw._states(reader, data, art_size)
    changes = _choices(reader, data, states, targets)
    for speed in SPEEDS:
        branch = states["s.RekkaBranch_" + speed]
        changes.append((branch["start"], branch["end"], _branch(reader, data, branch, 0)))
        chain = ["s.Rekka1" + speed, "Rekka2" + speed, "Rekka3" + speed]
        changes += [_go_on(reader, data, states[name], states[following]["stateId"]) for name, following in zip(chain, chain[1:])]
    return sa.replace_spans(reader, data, art_size, changes)
