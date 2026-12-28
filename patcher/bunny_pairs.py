"""Bind the first bunny to the accepted motion, before hitstop can eat its buttons."""
import state_append as sa
import transition_edits as te
from build_stitch import C, E, V


def charge_spawns(reader, data, art_size, cfg):
    """The tracker already reads and writes shared meter at k25:66.
    Debit in the matching conditional part, outside the spawned child script.
    """
    table = sa.table_spans(reader, data, art_size)[tuple(map(tuple, cfg["path"]))]
    tracker = next(s for s in table["states"] if s["name"] == cfg["state"])
    debit = sa.expressions([E(3, [25, 66], C(cfg["cost"]), [25, 66])])
    changes = []
    for i in cfg["frames"]:
        span = tracker["frames"][i]
        fr = sa.parse_frame(reader, data, span)
        parts = fr["parts"][1:]
        if len(parts) != 3 or any(not p["cond"] or p["expr"] or not p["payload"][0] & 2 for p in parts):
            raise ValueError("Expected three conditional tracker spawns")
        for p in parts:
            p["expr"] = debit
        changes.append((*span, sa.serialize_frame(fr)))
    return sa.replace_spans(reader, data, art_size, changes)


def apply(reader, data, art_size, cfg):
    if cfg.get("chargeSpawns"):
        data = charge_spawns(reader, data, art_size, cfg["chargeSpawns"])
    states = sa.root_spans(reader, data, art_size)["states"]
    sup = next(s for s in states if s["name"] == cfg["super"])
    pairs = [tuple(sorted(pair)) for pair in cfg["pairs"]]
    if set(pairs) != {(0, 1), (0, 2), (1, 2)} or len(pairs) != 3:
        raise ValueError("Expected the three distinct punch pairs")
    # Direct cancels enter copies
    # with the same header, timing, tracker, meter scripts and DHC transitions.
    clones = []
    first = sa.parse_frame(reader, data, sup["frames"][0])
    if len(first["parts"]) != 9:
        raise ValueError("Unexpected Bunny Brigade picker")
    base = first["parts"][0]
    tail = [data[a:b] for a, b in sup["frames"][1:]]
    for i, pair in enumerate(pairs):
        values = [(v, int(j == i)) for j, v in enumerate(cfg["flags"])]
        values += [(cfg["choice"], i + 1), (cfg["extras"], 0)]
        init = sa.expressions([E(1, C(value), C(0), V(v)) for v, value in values])
        part = dict(base, expr=sa.join_expressions(base["expr"], init))
        entry = sa.serialize_frame(dict(first, parts=[part]))
        clones.append((cfg["super"] + "_Pair" + str(i + 1), sa.rebuild_state(data, sup, frames=[entry] + tail)))

    replacements = []
    for state in states:
        routes, changed = [], False
        for a, b in state["transitions"]:
            if int.from_bytes(data[a:a+2], "little") != sup["stateId"]:
                routes.append(data[a:b])
                continue
            cond = te.parse_condition(reader, data, a + 2)
            buttons = cond["steps"][0]["buttons"]
            pair = tuple(i for i in range(3) if any(step["buttons"][i] == 2 for step in cond["steps"]))
            if pair not in pairs or buttons[9] != 2:
                raise ValueError("Unexpected 236PP input")
            target = (len(states) + pairs.index(pair)).to_bytes(2, "little")
            routes.append(target + data[a+2:b])
            changed = True
        if changed:
            replacements.append((state["stateId"], sa.rebuild_state(data, state, transitions=routes)))
    if not replacements:
        raise ValueError("No 236PP routes")
    return _append_and_replace(reader, data, art_size, clones, replacements)


def _append_and_replace(reader, data, art_size, clones, replacements):
    appended = sa.append(reader, data, art_size, clones, [])
    # Appending shifts the state table. Resolve the changed states again by id.
    shifted = sa.root_spans(reader, appended, art_size)["states"]
    return sa.replace_spans(reader, appended, art_size, [
        (shifted[i]["start"], shifted[i]["end"], blob) for i, blob in replacements])


def dhc(reader, data, art_size, cfg):
    """The offscreen input precedes Dahlia's leap. Save the accepted pair there."""
    states = sa.root_spans(reader, data, art_size)["states"]
    by_name = {s["name"]: s for s in states}
    source = by_name["DHC4"]
    dest = by_name["DHC4_ToSuper"]
    field = dest["successorField"]
    if int.from_bytes(data[field:field+2], "little") != by_name[cfg["super"]]["stateId"]:
        return data  # Bunny Brigade is not on 236PP in this profile.
    if len(source["frames"]) != 1 or dest["transitions"]:
        raise ValueError("DHC4 sequence changed")
    clones, dispatch, inputs = [], [], []
    for index in range(3):
        name = cfg["super"] + "_Pair" + str(index + 1)
        target = by_name[name]["stateId"]
        fr = sa.parse_frame(reader, data, source["frames"][0])
        part = fr["parts"][0]
        slot = V(cfg["choice"])
        part["expr"] = sa.join_expressions(part["expr"], sa.expressions([E(1, C(index+1), C(0), slot)]))
        clones.append(("DHC4_Pair" + str(index+1), sa.rebuild_state(data, source, frames=[sa.serialize_frame(fr)])))
        for a, b in by_name["Stand"]["transitions"]:
            to = states[int.from_bytes(data[a:a+2], "little")]["name"]
            if to == name:
                inputs.append(((len(states)+index).to_bytes(2, "little"), a+2))
            if to == "JumpFall":
                tests = sa.expressions([E(18, slot, C(0), C(index+1), True)])
                dispatch.append(target.to_bytes(2, "little") + sa.condition_with_tests(reader, data[a+2:b], tests))
    if len(dispatch) != 3 or len(inputs) != 18:
        raise ValueError("Expected three bunny choices and six stock motion variants each")
    changes = [(dest["stateId"], sa.rebuild_state(data, dest, transitions=dispatch))]
    for name in ("Offscreen_Idle_Loop", "Offscreen_Idle_SingleFrame"):
        state = by_name[name]
        routes, tests = [], None
        for a, b in state["transitions"]:
            if int.from_bytes(data[a:a+2], "little") != source["stateId"]:
                routes.append(data[a:b])
                continue
            current = te.parse_condition(reader, data, a+2)["steps"][0]["tests"]
            if tests is not None:
                if tests != current:
                    raise ValueError("DHC4 gates differ")
                continue
            tests = current
            for target, offset in inputs:
                cond = te.parse_condition(reader, data, offset)
                cond["steps"][0]["tests"] = tests
                routes.append(target + te.serialize_condition(cond))
        if not tests:
            raise ValueError("Missing DHC4 input")
        changes.append((state["stateId"], sa.rebuild_state(data, state, transitions=routes)))
    return _append_and_replace(reader, data, art_size, clones, changes)
