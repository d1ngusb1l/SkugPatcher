"""Annie: the Star Bar, a meter of her own that pays for star cancels (preset kind ``star-bar``).

The bar is her variable v106, 0 to 1000, which her stock data does not use (nor v104, see REFILLED). It starts empty.

* Gain. A small object of hers (a new child, spawned once like Umbrella's hunger manager) looks at her team meter every
  tick. What the meter went up by goes into the bar at 1000 per ``meter`` units (100 is one meter bar), so attacks,
  throws and blocking fill it at the rate of the normal meter. The game cuts the meter off at five bars after the
  scripts have run, so a full meter still fills the bar. Meter from being hit does not count. Moving forward adds
  ``forward`` meter units per 1000 units of distance. It only fills while she is the point character and the round is on.
* Star Power fills it to 1000 when it starts. The rest of Star Power is stock.
* Star cancels. The stock inputs ask for the bar where they asked for flag 25 (which only Star Power raised): 1000 out
  of Destruction Pillar and Meteor Strike, 500 out of everything else. The cancel takes that much away.

The free star cancels of annie_star.py have their own flag and states and cost nothing.
"""
import struct

import state_append as sa
import transition_edits as te
from build_stitch import C, E, IF_NONZERO, IF_ZERO, V

KEYS = {"meter": (50, 500), "forward": (0, 50)}
BAR, FULL, HALF = 106, 1000, 500
REFILLED = 104              # mod/star_bar.lua takes every meter refill of Training off here, so it is not a gain
STAR_FLAG = 25
SKIP, METER, FACING, STATE, X = 58, 66, 56, 39, 160
POINT, ROUND_OVER, HEALTH, PREVIOUS_STATE, LAYER = 27, 30, 64, 40, 61
ASSIGN, ADD, SUB, MUL, MAX, MIN, HAS_TAG, IS_TAGGED = 1, 2, 3, 4, 11, 12, 38, 32
EQUAL, NOT_EQUAL, AT_LEAST = 18, 21, 19
METER_CAP = 500             # five bars, where the game cuts the meter off
STEP_CAP = 40               # farthest one tick can count, so being put somewhere else does not
HOLD = 9999                 # ticks before the manager starts over, which drops one tick of gain. Longer than a round
CANCELS = ("s.StarCancel", "j.StarCancel")
MANAGER, CHILD, CHILD_STATE = "SUPER_StarPower_Manager", "STAR_BAR_Manager", "StarBar_Manager_Loop"
SPAWNER, NOTHING = "CreatePersistentObjects", 0xFFFF
HIT_TAG = bytes.fromhex("8cc5dc26")                                 # every state of being hit or thrown, no blocking
FULL_TAGS = (bytes.fromhex("f1a8bfb5"), bytes.fromhex("011d0b85"))  # Destruction Pillar, Meteor Strike


def compile_star_bar(asset, preset):
    import compile_preset as cp
    if asset.sha256 != preset["foitSha256"]:
        raise cp.PresetError("Recheck Annie against this FOIT")
    for key, (low, high) in KEYS.items():
        if type(preset[key]) not in (int, float) or not low <= preset[key] <= high:
            raise cp.PresetError(f"{key} must be {low} to {high}")
    return {"edits": [], "stateAppends": [{"kind": "annieStarBar", "config": {k: preset[k] for k in KEYS}}]}


def _flag(number):
    return [32, C(number)[1]]


def _tag(tag):
    return [36, int.from_bytes(tag, "little")]


def _owner(number):
    return [145, number]


def _team(number):
    return [25, number]


def _records(*specs):
    return sa.expressions([E(*s) for s in specs])


# --- the object that fills the bar ---------------------------------------------------------------

def _gain(cfg):
    """What the manager does each tick: v173 = meter seen last, v174 = where she was."""
    gain, moved, tagged = V(172), V(171), V(176)
    return _records(
        (SUB, _team(METER), V(173), gain),
        (ADD, gain, _owner(REFILLED), gain), (ASSIGN, C(0), C(0), _owner(REFILLED)),
        (MAX, gain, C(0), gain),
        (MIN, _team(METER), C(METER_CAP), V(173)),
        (SUB, _owner(X), V(174), moved),
        (ASSIGN, _owner(X), C(0), V(174)),
        (MUL, moved, _owner(FACING), moved),
        (MAX, moved, C(0), moved),
        (MIN, moved, C(STEP_CAP), moved),
        (MUL, moved, C(cfg["forward"] / 1000), moved),
        (ADD, gain, moved, gain),
        (MUL, gain, C(FULL / cfg["meter"]), gain),
        (HAS_TAG, _owner(STATE), _tag(HIT_TAG), tagged),
        (IF_NONZERO, C(0), tagged, gain),
        (IF_ZERO, C(0), _owner(POINT), gain),
        (IF_NONZERO, C(0), _owner(ROUND_OVER), gain),
        (IF_ZERO, C(0), _owner(HEALTH), gain),
        (ADD, _owner(BAR), gain, _owner(BAR)),
        (MIN, _owner(BAR), C(FULL), _owner(BAR)),
    )


def _child(reader, data, art_size, cfg):
    """(bytes of the new child without its place in the file, offset field to fill in) from the Star Power manager."""
    spans = child_spans(reader, data, art_size)
    index = next(i for i, s in enumerate(spans) if s["name"] == MANAGER)
    span = spans[index]
    state = sa.table_spans(reader, data, art_size)[((index, MANAGER),)]["states"]
    if len(state) != 1 or state[0]["transitions"]:
        raise ValueError("Star Power manager changed")
    state = state[0]
    first, held = (sa.parse_frame(reader, data, s) for s in state["frames"])
    if len(first["parts"]) != 2 or first["parts"][0]["dur"] is not None or held["parts"][0]["dur"] is None:
        raise ValueError("Star Power manager frames changed")
    template = first["parts"][1]["cond"]
    first["parts"] = first["parts"][:1]
    first["parts"][0]["expr"] = _records(
        (ASSIGN, C(1), C(0), V(SKIP)),
        (ASSIGN, _team(METER), C(0), V(173)), (ASSIGN, _owner(X), C(0), V(174)),
        (ASSIGN, C(0), C(0), _owner(REFILLED)),
        *((ASSIGN, C(0), C(0), V(n)) for n in (164, 165, 166)))
    held["parts"][0]["dur"] = HOLD
    ticks = _tick_parts(reader, data, state)
    plain = next(p for p in ticks if p["expr"] and p["payload"] == b"\0" and p["dur"] is None)
    tick = (b"\x01" + sa.condition_with_tests(reader, template, _records((EQUAL, V(SKIP), C(0), C(0), True)))
            + sa.serialize_parts([dict(plain, cond=None, expr=_gain(cfg))]))
    script = b"\x01" + _records((ASSIGN, C(23), C(0), V(LAYER)))
    body = sa.assemble_state(data[state["start"]:state["headerEnd"]], 0,
                             [sa.serialize_frame(first), sa.serialize_frame(held)], tick, script)
    name = CHILD.encode()
    state_name = CHILD_STATE.encode()
    if data[span["nameAt"]:span["nameAt"] + 1 + len(MANAGER)] != bytes([len(MANAGER)]) + MANAGER.encode():
        raise ValueError("Star Power manager name moved")
    after_name = span["nameAt"] + 1 + len(MANAGER)
    old_names = bytes([len(state["name"])]) + state["name"].encode()
    if data[span["end"] - len(old_names):span["end"]] != old_names:
        raise ValueError("Star Power manager names moved")
    return (data[span["start"]:span["nameAt"]] + bytes([len(name)]) + name + data[after_name:state["start"]] + body
            + data[state["end"]:span["end"] - len(old_names)] + bytes([len(state_name)]) + state_name,
            span["nameAt"] - span["start"])


def _tick_parts(reader, data, state):
    if state["tickParts"] is None:
        raise ValueError("Star Power manager has no tick script")
    return sa.parse_parts(reader, data, state["tickParts"])[0]


def child_spans(reader, data, art_size):
    """The root's children as {name, start, nameAt, end}. The number of them is the word before the first."""
    root = sa.table_spans(reader, data, art_size)[()]
    fields = root["childOffsetFields"]
    names = [int.from_bytes(data[f:f + 4], "little") for f in fields]
    root_names = b"".join(bytes([len(s["name"])]) + s["name"].encode() for s in root["states"])
    ends = [*fields[1:], len(data) - len(root_names)]
    if not data.endswith(root_names) or int.from_bytes(data[fields[0] - 4:fields[0]], "little") != len(fields):
        raise ValueError("Root children moved")
    return [{"name": data[n + 1:n + 1 + data[n]].decode(), "start": f, "nameAt": n, "end": e}
            for f, n, e in zip(fields, names, ends)]


def _add_child(reader, data, art_size, blob, name_offset):
    """The FOIT with one more child of the root, last in the list, and its number."""
    spans = child_spans(reader, data, art_size)
    at, count = spans[-1]["end"], spans[0]["start"] - 4
    blob = (at + name_offset).to_bytes(4, "little") + blob[4:]
    out = data[:count] + (len(spans) + 1).to_bytes(4, "little") + data[count + 4:at] + blob + data[at:]
    old, new = (sa.table_spans(reader, x, art_size) for x in (data, out))
    added = [p for p in new if p not in old]
    if added != [((len(spans), CHILD),)] or any([s["name"] for s in new[p]["states"]] != [s["name"] for s in t["states"]]
                                                for p, t in old.items()):
        raise ValueError("Adding the child changed other parts")
    return out, len(spans)


# --- her own states -----------------------------------------------------------------------------

def _spawner(reader, data, state, child):
    frame = sa.parse_frame(reader, data, state["frames"][0])
    spawns = [p for p in frame["parts"] if p["payload"][:3] == bytes([2]) + NOTHING.to_bytes(2, "little")]
    if len(state["frames"]) != 1 or len(spawns) != 1:
        raise ValueError(f"{SPAWNER} changed")
    spawns[0]["payload"] = spawns[0]["payload"][:1] + child.to_bytes(2, "little") + spawns[0]["payload"][3:]
    return sa.rebuild_state(data, state, frames=[sa.serialize_frame(frame)])


def _spend(reader, data, state):
    """The star cancel takes 500 on its first frame, and 500 more when it comes out of a move that needs a full bar."""
    frames = [sa.parse_frame(reader, data, s) for s in state["frames"]]
    first = frames[0]["parts"]
    if len(first) != 2 or first[0]["dur"] is not None or first[1]["dur"] is not None or first[1]["payload"] != b"\0":
        raise ValueError(f"{state['name']} changed")
    pay = _records((SUB, V(BAR), C(HALF), V(BAR)), (MAX, V(BAR), C(0), V(BAR)))
    first[0]["expr"] = sa.join_expressions(first[0]["expr"], pay)
    for tag in FULL_TAGS:
        test = _records((IS_TAGGED, V(PREVIOUS_STATE), C(0), _tag(tag), True))
        first.append(dict(first[1], cond=sa.condition_with_tests(reader, first[1]["cond"], test), expr=pay))
    return sa.rebuild_state(data, state, frames=[sa.serialize_frame(f) for f in frames])


def _cancel_records(reader, data, state, names):
    """The state's transitions with the bar asked for in its star cancels, and how many those are."""
    stock = _records((NOT_EQUAL, _flag(STAR_FLAG), C(0), C(0), True))
    header = data[state["start"]:state["headerEnd"]]
    need = FULL if any(tag in header for tag in FULL_TAGS) else HALF
    bar = _records((AT_LEAST, V(BAR), C(0), C(need), True))
    records, changed = [], 0
    for a, b in state["transitions"]:
        record = bytes(data[a:b])
        if names[int.from_bytes(record[:2], "little")] in CANCELS:
            condition, swapped = te.parse_condition(reader, record, 2), 0
            for step in condition["steps"]:
                if step["tests"]:
                    tests = te.split_expressions(step["tests"])
                    swapped += tests.count(stock)
                    step["tests"] = te.join_expressions([bar if t == stock else t for t in tests])
            if swapped != 1:
                raise ValueError(f"{state['name']}: star cancel record changed")
            record = record[:2] + te.serialize_condition(condition)
            changed += 1
        records.append(record)
    return records, changed


def apply(reader, data, art_size, cfg):
    data = bytes(data)
    blob, name_offset = _child(reader, data, art_size, cfg)
    data, child = _add_child(reader, data, art_size, blob, name_offset)
    tables = sa.table_spans(reader, data, art_size)
    states = tables[()]["states"]
    names = [s["name"] for s in states]
    edits, cancels = [], 0
    for state in states:
        new = None
        if state["name"] == SPAWNER:
            new = _spawner(reader, data, state, child)
        elif state["name"] in CANCELS:
            new = _spend(reader, data, state)
        else:
            records, changed = _cancel_records(reader, data, state, names)
            if changed:
                new, cancels = sa.rebuild_state(data, state, transitions=records), cancels + changed
        if new is not None:
            edits.append((state["start"], state["end"], new))
    if not cancels:
        raise ValueError("No star cancels found")
    manager = next(t for p, t in tables.items() if len(p) == 1 and p[0][1] == MANAGER)["states"][0]
    start = sa.parse_frame(reader, data, manager["frames"][0])
    raised = _records((ASSIGN, C(1), C(0), [40, C(STAR_FLAG)[1]]))
    if len(start["parts"]) != 2 or raised[4:] not in start["parts"][1]["expr"]:
        raise ValueError("Star Power start changed")
    start["parts"][1]["expr"] = sa.join_expressions(
        start["parts"][1]["expr"], _records((ASSIGN, C(FULL), C(0), _owner(BAR))))
    edits.append((*manager["frames"][0], sa.serialize_frame(start)))
    return sa.replace_spans(reader, data, art_size, edits)
