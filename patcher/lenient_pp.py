"""One extra tick for overlapping punch presses on the fighter's own PP routes."""
from itertools import permutations

import state_append as sa
import transition_edits as te

DASH = {"ButtonDashBack_Lenient", "ButtonDashFwd_Lenient", "DashBranch",
        "DashFwd", "DashBack", "AirDash", "AirBackdash", "AirDashLenient", "AirBackdashLenient"}
PUSH = {"s.PushBlock_Start", "c.PushBlock_Start", "j.PushBlock_Start"}
DOWN, HELD, UP, ANY = 0, 3, 4, 10
PP = 9


def compile_change(asset, preset):
    return {"edits": [], "stateAppends": [{"kind": "lenient-pp"}]}


def extend_startup(reader, data, state):
    """Postpone closure of the two dash directions by one tick only."""
    from compile_preset import _assign, _const
    closes = [sa.expressions([_assign([32, _const(n)[1]], _const(1))]) for n in (12, 13)]
    spans = state["frames"]
    for i, span in enumerate(spans[:6]):
        frame = sa.parse_frame(reader, data, span)
        part = frame["parts"][0]
        checks = te.split_expressions(part["expr"])
        if not all(c in checks for c in closes):
            continue
        # Some normals have several immediate script frames before the sprite.
        j = i
        while j < len(spans) and not sa.parse_frame(reader, data, spans[j])["parts"][0]["dur"]:
            j += 1
        if j >= len(spans) - 1:
            return []
        timed = frame if i == j else sa.parse_frame(reader, data, spans[j])
        body = timed["parts"][0]
        length = body["dur"]
        if not length:
            return []
        part["expr"] = te.join_expressions([r for r in checks if r not in closes])
        changes = [] if i == j else [(*span, sa.serialize_frame(frame))]
        if length == 1:
            after = sa.parse_frame(reader, data, spans[j + 1])
            first = after["parts"][0]
            first["expr"] = sa.join_expressions(*closes, first["expr"])
            changes.extend([(*spans[j], sa.serialize_frame(timed)),
                            (*spans[j + 1], sa.serialize_frame(after))])
        else:
            # Keep the sprite and elapsed time without repeating events.
            body["dur"] = 1
            rest = dict(timed, parts=[dict(body, dur=length - 1, payload=bytes(1),
                                           expr=sa.join_expressions(*closes))])
            count = spans[0][0] - 2
            changes.extend([(count, count + 2, (len(spans) + 1).to_bytes(2, "little")),
                            (*spans[j], sa.serialize_frame(timed) + sa.serialize_frame(rest))])
        return changes
    return []


def startup(tests, excluded, armor=False):
    from compile_preset import _test
    checks = te.split_expressions(tests)
    gate = sa.expressions([_test([1, 176], 18, 2)])
    if gate not in checks:
        return tests
    # Keep retail SLOT8 timing for all other commands. Only the new
    # three-tick history uses the direction flags alone for startup.
    checks.remove(gate)
    if armor:
        checks.extend(sa.expressions([_test([1, var], op, 0)]) for var, op in ((52, 18), (123, 17)))
    checks.extend(sa.expressions([_test([1, 40], 21, sid)]) for sid in excluded)
    return te.join_expressions(checks)


def alternatives(reader, record, excluded=(), armor=False):
    # Only fresh PP. Keep the buffer, direction, tests and other restrictions.
    if record[2:4] != bytes([1, 0]) or record[6:9] != bytes([1, 0, 0]) or record[-6] != DOWN:
        return
    condition = te.parse_condition(reader, record, 2)
    current, = condition["steps"]
    if current["buttons"][:6] != bytes([ANY] * 6):
        return
    if excluded:
        current["tests"] = startup(current["tests"], excluded, armor)
    head = bytes([3, 0]) + condition["head"][2:4] + bytes([3, 0])
    for first, second in permutations(range(3), 2):
        # A punch + kick assist/alpha counter cannot seed or finish a pair.
        previous = bytearray([UP] * 6 + [ANY] * 9)
        previous[first] = DOWN
        buttons = current["buttons"].copy()
        buttons[PP] = ANY
        buttons[:6] = bytes([UP] * 6)
        buttons[first], buttons[second] = HELD, DOWN
        # Retail PP already covers adjacent ticks. Require exactly one quiet
        # tick between the two presses, newest step first.
        middle = previous.copy()
        middle[first] = HELD
        earlier = dict(directions=bytes([9, 10, 10]), hold=bytes(2), flags=0, tests=b"")
        steps = [dict(current, buttons=buttons), dict(earlier, buttons=middle),
                 dict(earlier, buttons=previous)]
        yield record[:2] + te.serialize_condition(dict(condition, head=head, steps=steps))


def apply(reader, data, art_size):
    states = sa.root_spans(reader, data, art_size)["states"]
    excluded = tuple(i for i, s in enumerate(states) if s["name"].startswith(("AlphaCounter", "Assist_Called")))
    inserts, changes = [], []
    # Only a move that grants armor needs armor remaining. Umbrella's
    # initial write clears ARMORHITS, while Robo's grants one hit.
    from compile_preset import _assign, _const
    grant = sa.expressions([_assign([1, 123], _const(1))])
    armored = {s["stateId"] for s in states if s["name"] == "s.HP"
               and grant in te.split_expressions(sa.parse_frame(
                   reader, data, s["frames"][0])["parts"][0]["expr"])}
    for sid, state in enumerate(states):
        if state["name"].startswith(("AlphaCounter", "Assist_", "DHC")):
            continue
        extended = None
        for index, (start, end) in enumerate(state["transitions"]):
            record = data[start:end]
            target = states[int.from_bytes(record[:2], "little")]["name"]
            normal = target.startswith("ButtonDash")
            if normal and extended is None:
                extended = extend_startup(reader, data, state)
                changes.extend(extended)
            # Dispatch and charge states without a timed closure retain every
            # stock check, including SLOT8, on the added history route.
            if target in DASH or target in PUSH:
                # Keep the original priority relative to all other moves.
                inserts.extend((sid, index + 1, alt) for alt in alternatives(
                    reader, record, excluded if normal and extended else (), sid in armored))
    if not inserts:
        raise ValueError("No button dash or pushblock routes found")
    data = sa.replace_spans(reader, data, art_size, changes)
    return sa.append(reader, data, art_size, [], inserts)
