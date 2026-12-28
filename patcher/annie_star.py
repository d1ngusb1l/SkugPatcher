"""Annie: a free star cancel right after the last active frame of s.F+HP and j.HK (preset kind ``free-star-cancel``).

j.HK keeps hitting while she falls and has one more hit on landing (j.HK_Land), so its window follows that one. Both
moves end their hit on an instant frame with header bit 8. Attack boxes stay on s.F+HP's next sprite, but the hit is gone.

Stock star cancels need her flag 25, which only Star Power raises, and spend it. Here a flag of her own (41, unused in
her stock data) is up around the end of the hit, and copies of the stock star cancel inputs test it in place of flag 25.
They sit in front of the stock ones and lead to copies of the two star cancel states that leave flag 25 and v100 (the
manager's Star Power bookkeeping) alone, so the free cancel works outside Star Power and does not use up the one Star
Power gives.

The game tests transitions at the start of a tick, before the frame moves on, and again after each instant frame
(runtime-observed). So the flag goes up on the last active tick, on a timed frame, where nothing tests it any more that
tick. The first test that sees it is the one that replaces the first recovery tick. While that last active tick is held
by hitstop the tests run too, so the free cancels also ask for v52 (HITPAUSE) to be 0.

``ticks`` is 2 on purpose. The game runs 72 ticks a second and shows 60, and a player's inputs do not change on one tick
in six (EVIDENCE.md, "Annie free star cancel"). A single tick would now and then have no input frame at all. Any two
ticks in a row have at least one.
"""
import state_append as sa
import transition_edits as te
from build_stitch import C, E, V

STAR_FLAG, WINDOW = 25, 41
SKIP, COST, HITSTOP = 58, 100, 52
ASSIGN, EQUAL, NOT_EQUAL = 1, 18, 21
CANCELS = ("s.StarCancel", "j.StarCancel")
SUFFIX = "_Free"
TAKES_HIT_AWAY = 8          # bit of a part's first header byte
# state: (instant frame that takes the hit away, stock ticks of the frame before it, of the frame after it)
MOVES = {"s.F+HP": (20, 2, 2), "j.HK_Land": (5, 3, 3)}


def compile_star(asset, preset):
    import compile_preset as cp
    if asset.sha256 != preset["foitSha256"]:
        raise cp.PresetError("Recheck Annie against this FOIT")
    if type(preset["ticks"]) is not int or not 1 <= preset["ticks"] <= 2:
        raise cp.PresetError("ticks must be 1 or 2")
    return {"edits": [], "stateAppends": [{"kind": "annieStar", "config": {"ticks": preset["ticks"]}}]}


def _flag(number):
    return [32, C(number)[1]]


def _record(*spec):
    return sa.expressions([E(*spec)])


def _without(blob, records, what):
    """The expression list minus the given records, each of which must be there once."""
    kept = [bytes(r[:3]) + bytes([r[3] & ~2 & 0xFF]) + bytes(r[4:]) for r in sa.split_records(blob)]
    for record in records:
        if kept.count(record) != 1:
            raise ValueError(f"{what}: stock script changed")
        kept.remove(record)
    return sa.join_expressions(*kept)


def _split(frame, ticks):
    """A plain timed frame as two, the first ``ticks`` long."""
    part = frame["parts"][0]
    return [{"sprites": list(frame["sprites"]), "parts": [dict(part, dur=n)]} for n in (ticks, part["dur"] - ticks)]


def _window_frames(reader, data, state, name, ticks):
    """The state's frames with the window flag raised on the last active tick and lowered in recovery."""
    end, active_ticks, recovery_ticks = MOVES[name]
    frames = [sa.parse_frame(reader, data, span) for span in state["frames"]]
    skip = _record(ASSIGN, C(1), C(0), V(SKIP))
    raise_flag, lower = (_record(ASSIGN, C(x), C(0), _flag(WINDOW)) for x in (1, 0))
    active, ending, recovery = frames[end - 1], frames[end], frames[end + 1]
    if (len(ending["parts"]) != 1 or ending["parts"][0]["dur"] is not None or ending["parts"][0]["payload"] != b"\0"
            or not ending["parts"][0]["hdr"][0] & TAKES_HIT_AWAY
            or te.split_expressions(ending["parts"][0]["expr"])[0] != skip):
        raise ValueError(f"{name}: frame {end} no longer ends the hit")
    for frame, length in ((active, active_ticks), (recovery, recovery_ticks)):
        if len(frame["parts"]) != 1 or frame["parts"][0]["dur"] != length or frame["parts"][0]["payload"] != b"\0":
            raise ValueError(f"{name}: the frames around frame {end} changed")
    if any(p["hdr"][0] & TAKES_HIT_AWAY or p["payload"][0] & 1 for f in frames[end + 1:] for p in f["parts"]):
        raise ValueError(f"{name} has another hit after frame {end}")
    start = frames[0]["parts"][0]
    start["expr"] = sa.join_expressions(start["expr"], lower)
    held, last = _split(active, active_ticks - 1)
    last["parts"][0]["expr"] = sa.join_expressions(last["parts"][0]["expr"], raise_flag)
    closing = {"sprites": list(ending["sprites"]), "parts": [dict(
        ending["parts"][0], hdr=[ending["parts"][0]["hdr"][0] & ~TAKES_HIT_AWAY, *ending["parts"][0]["hdr"][1:]],
        expr=sa.join_expressions(skip, lower))]}
    if ticks == 1:
        ending["parts"][0]["expr"] = sa.join_expressions(ending["parts"][0]["expr"], lower)
        tail = [recovery]
    else:
        first, rest = _split(recovery, ticks - 1)
        tail = [first, closing, rest]
    frames[end - 1:end + 2] = [held, last, ending, *tail]
    return [sa.serialize_frame(f) for f in frames]


def _free_records(reader, records, ids, names):
    """(index of the first stock star cancel, copies that test the window flag and lead to the free states)."""
    stock, free = _record(NOT_EQUAL, _flag(STAR_FLAG), C(0), C(0), True), _record(NOT_EQUAL, _flag(WINDOW), C(0), C(0), True)
    calm = _record(EQUAL, V(HITSTOP), C(0), C(0), True)
    out, where = [], []
    for index, record in enumerate(records):
        target = names[int.from_bytes(record[:2], "little")]
        if target not in CANCELS:
            continue
        condition = te.parse_condition(reader, record, 2)
        swapped = 0
        for step in condition["steps"]:
            if step["tests"]:
                tests = te.split_expressions(step["tests"])
                swapped += tests.count(stock)
                step["tests"] = te.join_expressions([x for t in tests for x in ((free, calm) if t == stock else (t,))])
        if swapped != 1:
            raise ValueError(f"{target}: star cancel record changed")
        where.append(index)
        out.append(ids[target].to_bytes(2, "little") + te.serialize_condition(condition))
    if len(out) != 10 or where != list(range(where[0], where[0] + 10)):
        raise ValueError("Star cancel records changed")
    return where[0], out


def apply(reader, data, art_size, cfg):
    data = bytes(data)
    states = sa.table_spans(reader, data, art_size)[()]["states"]
    names = [s["name"] for s in states]
    by_name = {s["name"]: s for s in states}
    ids, copies = {}, []
    spend = [_record(ASSIGN, C(0), C(0), _flag(STAR_FLAG)), _record(ASSIGN, C(3), C(0), V(COST))]
    for name in CANCELS:
        state = by_name[name]
        frames = [sa.parse_frame(reader, data, span) for span in state["frames"]]
        part = frames[0]["parts"][0]
        part["expr"] = sa.join_expressions(_without(part["expr"], spend, name),
                                           _record(ASSIGN, C(0), C(0), _flag(WINDOW)))
        ids[name] = len(names) + len(copies)
        copies.append((name + SUFFIX, sa.rebuild_state(data, state, frames=[sa.serialize_frame(f) for f in frames])))
    edits = []
    for name in MOVES:
        state = by_name[name]
        records = [data[a:b] for a, b in state["transitions"]]
        at, free = _free_records(reader, records, ids, names)
        edits.append((state["start"], state["end"], sa.rebuild_state(
            data, state, frames=_window_frames(reader, data, state, name, cfg["ticks"]),
            transitions=records[:at] + free + records[at:])))
    # Append first: the edited states refer to the new ones. Nothing before the end of the last state moves.
    data = sa.append(reader, data, art_size, copies, [])
    return sa.replace_spans(reader, data, art_size, edits)
