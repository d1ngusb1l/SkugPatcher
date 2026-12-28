"""Grounded Checkmate Incision into a private copy of each vial attack."""

import itertools

import state_append as sa
import transition_edits as te


def flag(number, kind=32):
    import compile_preset as cp
    return [kind, cp.bits(number)]


def op(dest, code, left, right):
    return dict(destination=dest, opcode=code, left=left, right=right)


def compile_followup(asset, preset):
    import compile_preset as cp
    import projectile_gate
    if asset.sha256 != preset["foitSha256"]:
        raise ValueError("Recheck ground scalpel child and Countervenom scripts")
    if any(projectile_gate._uses_flag([p["condition"], p["expressions"]], number)
           for number in (80, 81)
           for p in asset.state_parts(asset.state("s.DioScalpels"))):
        raise ValueError("Recovery flag in use")
    # Stab is the grounded scalpel contact state. It already reads the
    # contacted actor through kind 129. Keep a state-local flag on the
    # owner, independent of the later recovery window.
    part, = [p for p in asset.parts if p["entityPath"] == ((39, ""),)
             and p["state"] == "Stab" and p["frame"] == 0 and p["part"] == 0]
    scratch = flag(83)
    if any(projectile_gate._uses_flag([p["condition"], p["expressions"]], 83)
           for p in asset.parts if p["entityPath"] == part["entityPath"]):
        raise ValueError("Scalpel contact flag in use")
    records = [cp._assign(scratch, cp._const(0)), op(scratch, 15, [129, 27], [129, 7]),
               op(flag(81, 40), 14, cp._const(1), scratch)]
    inserts = [{"entityPath": [[39, ""]], "stateId": part["stateId"], "state": "Stab",
                "frame": 0, "part": 0, "index": len(part["expressions"]) + i, "raw": record}
               for i, record in enumerate(records)]
    return {"edits": [], "frameExpressionInserts": inserts,
            "stateAppends": [{"kind": "scalpelRecovery"}]}


def followup(reader, source, state, by_name):
    import compile_preset as cp
    frames = [sa.parse_frame(reader, source, f) for f in state["frames"]]
    # Preserve Scalpels facing through the taunt. Use the
    # one-bar branch, bypass the counter dummy and its attacker reference.
    start = frames[0]["parts"][0]
    frames[0]["parts"] = [start]
    start["expr"] = sa.keep_records(start["expr"], lambda rec: sa.destination_of(rec) != (1, 56))
    start["expr"] = sa.join_expressions(start["expr"], sa.expressions([
        cp._assign([1, 134], cp._const(3)),
        cp._assign([1, 72], cp._const(1)),
        cp._assign([1, 63], cp._const(2)),
        cp._assign([1, 52], cp._const(0)),
        cp._assign([17, 52], cp._const(5)),
        cp._assign([1, 71], cp._const(1)),
        cp._assign([1, 158], cp._const(0)),
        op([25, 66], 3, [25, 66], cp._const(100))]))
    # Resolve facing independently before the engine applies relative velocity.
    frames[1]["parts"][0]["expr"] = sa.expressions([
        cp._assign([1, 58], cp._const(1)),
        op([1, 56], 4, [1, 23], cp._const(-1)),
        cp._assign([1, 158], cp._const(0))])
    frames[2]["parts"] = frames[2]["parts"][:1]
    # Use one visible travel tick, following IzunaDrop_TeleportGrab.
    # Velocity is facing-relative. Stock frame 3 stops it and restores v164.
    travel = frames[2]["parts"][0]
    travel["dur"] = 1
    travel["expr"] = sa.join_expressions(travel["expr"], sa.expressions([
        cp._assign([1, 61], cp._const(23)),
        op([1, 170], 4, [1, 56], cp._const(-250)),
        op([1, 170], 2, [17, 160], [1, 170]),
        op([1, 171], 3, [1, 170], [1, 160]),
        op([1, 158], 4, [1, 171], [1, 56])]))
    frames[12]["parts"] = frames[12]["parts"][:2]  # already paid on entry
    frames[20]["parts"] = frames[20]["parts"][:2]  # only 1000 damage hit
    # Keep DHC strength, but use the successful counter's release hitstop.
    # Its first two predicates protect grabbed / otherwise ineligible opponents.
    stop = frames[19]["parts"][1]
    cond = te.parse_condition(reader, stop["cond"], 0)
    step, = cond["steps"]
    tests = te.split_expressions(step["tests"])
    if len(tests) != 3 or te._left(tests[-1]) != (1, 134):
        raise ValueError("Unexpected Countervenom hitstop gate")
    step["tests"] = te.join_expressions(tests[:2])
    stop["cond"] = te.serialize_condition(cond)
    # Prevent partner entry as well as Valentine's own DHC exit.
    # The background is already active from entry. Keep the end-of-chain
    # value until the flash closes so partners cannot enter during the taunt.
    opening = frames[5]["parts"][0]
    opening["expr"] = sa.keep_records(opening["expr"], lambda rec: sa.destination_of(rec) != (1, 72))
    release = frames[19]["parts"][0]
    release["expr"] = sa.join_expressions(release["expr"], sa.expressions([
        cp._assign([1, 72], cp._const(0)), cp._assign([1, 134], cp._const(2))]))
    dhc = by_name["DHC_Out_ClearLoadedPoisons"]["stateId"]
    routes = [source[a:b] for a, b in state["transitions"]
              if int.from_bytes(source[a:a+2], "little") != dhc]
    if len(routes) != len(state["transitions"]) - 1:
        raise ValueError("Expected one Countervenom DHC exit")
    # Include the shared exit sound and skipped smoke spawn, omitting
    # the opening tag voice and the 50-tick offscreen hold.
    taunt = [sa.parse_frame(reader, source, span)
             for span in by_name["TagOut_Taunt"]["frames"][1:15]]
    visible = [f for f in taunt if f["sprites"][1]]
    if ([f["sprites"][1] for f in visible] != list(range(1121, 1130))
            or [f["parts"][0]["dur"] for f in visible] != [5] * 8 + [4]):
        raise ValueError("Unexpected tag-out taunt timing")
    smoke = taunt[-1]["parts"]
    if (len(smoke) != 2 or smoke[1]["payload"][:3] != bytes([2, 62, 0])
            or smoke[0]["dur"] is not None):
        raise ValueError("Expected the tag-out smoke spawn before the exit hold")
    # Stay at the smoke origin on the stock blank sprite before turning.
    linger = sa.parse_frame(reader, source, by_name["TagOut_Taunt"]["frames"][15])
    blank, = linger["parts"]
    if (linger["sprites"] != [0, 1, 0] or blank["dur"] != 50 or blank["expr"]
            or blank["payload"] != bytes(1)):
        raise ValueError("Unexpected tag-out disappearance frame")
    blank["dur"] = 8
    # Keep a separate stock
    # approach tick with collision disabled before the one-tick cross.
    settle = sa.parse_frame(reader, source, state["frames"][2])
    settle["parts"] = settle["parts"][:1]
    settle["parts"][0]["dur"] = 1
    frames[1:2] = [*taunt, linger, frames[1], settle]
    return sa.rebuild_state(source, state, frames=[sa.serialize_frame(f) for f in frames],
                            transitions=routes)


def apply(reader, source, art_size):
    import compile_preset as cp
    states = sa.root_spans(reader, source, art_size)["states"]
    by_name = {s["name"]: s for s in states}
    ground = by_name["s.DioScalpels"]
    a, b = ground["tick"]
    if source[a:b] != bytes(1):
        raise ValueError("Unexpected grounded scalpel tick")
    # Use a stock single-step non-motion condition, with no input for the tick.
    template = te.parse_condition(reader, source, ground["transitions"][0][0] + 2)
    step, = template["steps"]
    step["tests"] = b""
    step["buttons"] = bytearray([10] * 15)
    # The final three visible holds are four ticks each. Split the preceding
    # 30-tick hold into 20 + 10, preserving the skipped movement frames.
    span = ground["frames"][30]
    early = sa.parse_frame(reader, source, span)
    late = sa.parse_frame(reader, source, span)
    hold, = early["parts"]
    if hold["dur"] != 30 or hold["expr"] or hold["payload"] != bytes(1):
        raise ValueError("Unexpected scalpel recovery")
    hold["dur"] = 20
    late["parts"][0]["dur"] = 10
    late["parts"][0]["expr"] = sa.expressions([cp._assign(flag(80), cp._const(1))])
    frames = [source[x:y] for x, y in ground["frames"]]
    frames[30:31] = [sa.serialize_frame(early), sa.serialize_frame(late)]
    updated = sa.rebuild_state(source, ground, frames=frames)
    source2 = sa.replace_spans(reader, source, art_size, [(ground["start"], ground["end"], updated)])
    copies, inserts = [], []
    template["flags"] = 0
    for index, vial in enumerate("ABC"):
        target = len(states) + index
        original = by_name["s.CounterSuper_Poison_" + vial]
        copies.append(("ScalpelFollowup_" + vial, followup(reader, source, original, by_name)))
        for pair in itertools.combinations((3, 4, 5), 2):
            step["buttons"] = bytearray(3 if i in pair else 10 for i in range(15))
            step["tests"] = sa.expressions([cp._test([1, 27], 18, 1),
                cp._test([1, 66], 19, 100), cp._test(flag(23 + index), 18, 1),
                cp._test(flag(80), 18, 1), cp._test(flag(81), 18, 1)])
            record = target.to_bytes(2, "little") + te.serialize_condition(template)
            inserts.append((ground["stateId"], len(ground["transitions"]), record))
    return sa.append(reader, source2, art_size, copies, inserts)
