"""Stock-specific chair recall and charge assist changes."""


def assist(asset, preset):
    state = asset.state("Assist_Called_DoAction")
    if asset.sha256 != preset["foitSha256"] or len(state["transitions"]) != 76:
        raise ValueError("Recheck Cerebella assist indices")
    return {"edits": [], "stateAppends": [{"kind": "pummelAssist"}]}


def pummel_assist(reader, source, art_size):
    import compile_preset as cp
    import state_append as sa
    import transition_edits as te
    states = {s["name"]: s for s in sa.root_spans(reader, source, art_size)["states"]}
    run = states["s.InstantRunStop"]
    # Leave the selectable move and its input/name lookup intact.
    start, end = run["transitions"][3]
    condition = te.parse_condition(reader, source, start + 2)
    step, = condition["steps"]
    if condition["end"] != end or step["directions"][0] != 9 or any(v != 10 for v in step["buttons"]):
        raise ValueError("Expected an automatic Run Stop transition")
    step["tests"] = sa.expressions([cp._test([1, 27], 18, 0)])
    edge = states["Showtime"]["stateId"].to_bytes(2, "little") + te.serialize_condition(condition)
    routed = sa.append(reader, source, art_size, [], [(run["stateId"], 4, edge)])
    # The leading offset skips the custom assist table. Only replace the
    # two length-prefixed localization keys, keeping their input bytes.
    end = int.from_bytes(routed[:4], "little")
    old, new = b"Cerebella_RunStop", b"Cerebella_PummelHorse"
    header = routed[4:end]
    key = bytes([len(old)]) + old
    if header.count(key) != 2 or routed[end:end+10] != bytes([9]) + b"Cerebella":
        raise ValueError("Unexpected Cerebella assist header")
    header = header.replace(key, bytes([len(new)]) + new)
    updated = (len(header) + 4).to_bytes(4, "little") + header
    return sa.replace_spans(reader, routed, art_size, [(0, end, updated)])


def recall(asset, preset):
    if asset.sha256 != preset["foitSha256"]:
        raise ValueError("Recheck chair return and owner tags")
    state = "Chair_Pulled_To_Beowulf_Loop_Special"
    part, = [p for p in asset.parts if p["entityPath"] == ((1, "SeparateChair"),)
             and p["state"] == state and p["frame"] is None and p["part"] == 1]
    # Keep the tag predicate but compare against a tag absent from this build.
    unused_tag = 0x73AE1B49
    if unused_tag.to_bytes(4, "little") in asset.foit:
        raise ValueError("Unexpected owner tag")
    return {"edits": [], "partTestEdits": [{
        "entityPath": [[1, "SeparateChair"]], "state": state, "stateId": part["stateId"],
        "frame": None, "part": 1, "step": 0, "index": 0, "opcode": 32,
        "kind": 9, "variable": 39, "newKind": 9, "newVariable": 39,
        "expectedBits": 0x26DCC58C, "valueBits": unused_tag}]}


def buffer_preset(asset, preset):
    if asset.sha256 != preset["foitSha256"] or preset["ticks"] != 15:
        raise ValueError("Recheck grab exits and Tongue Twister timing")
    return {"edits": [], "stateAppends": [{"kind": "grabBuffer", "ticks": preset["ticks"]}]}


def grab_buffer(reader, source, art_size, item):
    import state_append as sa
    spans = sa.root_spans(reader, source, art_size)["states"]
    ids = {s["name"]: i for i, s in enumerate(spans)}
    window = "GrabMode_FrogSplash_ReversalWindow"
    normals = {ids[pose+"."+button] for pose in ("s","c")
               for button in ("WP","WK","MP","MK","HP","HK")}
    # Private copies keep normal landings, knockdowns and floor techs unchanged.
    copies = """JumpLand_Recovery_N OnFloor_Back_LieThere_Loop Wakeup_Faceup
        WakeupFaceup_To_Recovery Reversals_Wakeup_Faceup Reversals_Wakeup_Faceup_ForReal
        Reversals_Wakeup_Faceup_ForReal_NormalsOnly Tech_Faceup_Fwd_Late Tech_Faceup_Back_Late
        Tech_Faceup_Fwd Tech_Faceup_Back Tech_Reversals Tech_Reversals_Setup
        Tech_Reversals_Branch Tech_Reversals_Teardown Tech_Recovery_Crouch_Check
        Tech_Recovery_ForReal Wakeup_To_Stand s.Reversals s.Reversals_ForReal
        s.Reversals_ForReal_NormalsOnly""".split()
    mapping = {ids[name]:len(spans)+i for i,name in enumerate(copies)}
    word = lambda x: x.to_bytes(2, "little")
    read = lambda pos: int.from_bytes(source[pos:pos+2], "little")
    redirects = []
    additions = []
    for name in copies + [window, "GrabMode_ToStand", "GrabMode_End", "GrabMode_GringoKilla_Land",
                          "GrabMode_Cossack_Land", "GrabMode_Bulldog_TechCheck", "GrabMode_Bulldog_NoTech"]:
        state = spans[ids[name]]
        start, end = state["start"], state["end"]
        data = bytearray(source[start:end])
        successor = state["headerEnd"] + 2
        target = read(successor)
        if name in ("GrabMode_ToStand","GrabMode_End","GrabMode_GringoKilla_Land","JumpLand_Recovery_N"):
            if target != ids["Stand"]:
                raise ValueError("Unexpected grab recovery")
            target = ids[window]
        data[successor-start:successor-start+2] = word(mapping.get(target,target))
        changed = 0
        for pos, _ in state["transitions"]:
            dest = read(pos)
            if dest in mapping:
                data[pos-start:pos-start+2] = word(mapping[dest])
            if dest in normals and (name == window or name.endswith("_NormalsOnly")):
                data[pos-start+4:pos-start+6] = word(item["ticks"])
                changed += 1
        if (name == window or name.endswith("_NormalsOnly")) and changed != 12:
            raise ValueError("Unexpected grab normal routes")
        if name in copies:
            additions.append(("GrabExit_"+name, bytes(data)))
        else:
            redirects.append((start, end, data))
    output = bytearray(sa.append(reader, source, art_size, additions, []))
    for start, end, data in redirects:
        output[start:end] = data
    sa.root_spans(reader, bytes(output), art_size)
    return bytes(output)


def flight_preset(asset, preset):
    if asset.sha256 != preset["foitSha256"]:
        raise ValueError("Recheck chair hit scripts and pose timing")
    config = {key: preset[key] for key in ("extraActiveTicks", "assistCooldown", "clearProjectiles") if key in preset}
    if not config or "extraActiveTicks" in config and len(config) > 1:
        raise ValueError("Expected extraActiveTicks alone, or assistCooldown and clearProjectiles")
    return {"edits": [], "stateAppends": [dict(kind="chairFlight", **config)]}


def extend_boxes(reader, source, art_size, state, ticks):
    import sprite_boxes
    import state_append as sa
    import struct
    count, entries, end = sprite_boxes.sprite_entries(reader, source, art_size)
    active = entries[152][2][0]
    start, stop, groups = entries[153]
    if len(active) != 4 or groups[0] or not 0 < ticks < 6:
        raise ValueError("Unexpected 5HP chair geometry or duration")
    attack = stop - sum(2 + 16*len(group) for group in groups)
    clone = source[start:attack] + source[active[0]-2:active[-1]+16] + source[attack+2:stop]
    clear, recovery = state["frames"][16:18]
    step = sa.parse_frame(reader, source, clear)
    early = sa.parse_frame(reader, source, recovery)
    late = sa.parse_frame(reader, source, recovery)
    if (step["parts"][0]["hdr"][0], early["sprites"], early["parts"][0]["dur"]) != (10, [0, 154, 0], 6):
        raise ValueError("Unexpected chair recovery")
    # Delay only the hit clear. Both slices keep the same conditional skip.
    step["parts"][0]["hdr"][0] &= ~8
    early["sprites"][1] = len(entries)+1
    early["parts"][0]["dur"] = ticks
    late["parts"][0]["dur"] -= ticks
    late["parts"][0]["hdr"][0] |= 8
    return sa.replace_spans(reader, source, art_size, [
        (count, count+4, struct.pack("<I", len(entries)+1)), (end, end, clone),
        (state["headerEnd"]+4, state["headerEnd"]+6, struct.pack("<H", len(state["frames"])+1)),
        (*clear, sa.serialize_frame(step)),
        (*recovery, sa.serialize_frame(early)+sa.serialize_frame(late))])


def flight(reader, source, art_size, item):
    import state_append as sa
    from build_stitch import E, C, V
    tables = sa.table_spans(reader, source, art_size)
    if "extraActiveTicks" in item:
        state = next(s for s in tables[()]["states"] if s["name"] == "s.HP_Chair")
        return extend_boxes(reader, source, art_size, state, item["extraActiveTicks"])
    states = {s["name"]: s for s in tables[((1, "SeparateChair"),)]["states"]}
    changes = []
    flag = lambda n: [32, C(n)[1]]
    assign = lambda value, dest: E(1, C(value), C(0), dest)
    test = lambda var, op, value: E(op, var, C(0), C(value), True)
    template = sa.parse_frame(reader, source, states["Chair_Tossed_Up_H"]["frames"][0])["parts"][1]["cond"]

    def rule(tests, actions, payload=b"\0"):
        return dict(cond=sa.condition_with_tests(reader, template, sa.expressions(tests)),
                    hdr=[2, 0, 128], expr=sa.expressions(actions), dur=None, extra=b"", payload=payload)

    # Latch the owner role before the assist can leave. Clear on chair landing.
    if "assistCooldown" in item:
        land = states["Chair_Land"]["frames"][6]
        frame = sa.parse_frame(reader, source, land)
        if [sa.destination_of(x) for x in sa.split_records(frame["parts"][0]["expr"])] != [(1,58),(1,128),(1,128)]:
            raise ValueError("Unexpected cooldown script")
        frame["parts"].append(rule([test(flag(40), 21, 0)],
                                   [assign(item["assistCooldown"], V(128)), assign(0, flag(40))]))
        changes.append((*land, sa.serialize_frame(frame)))

    # Diamond_Fly tick parts 1/2 reset v52/v53. Mark a fighter contact in
    # both hit slots using the equivalent of Diamond's v27/v26 OR guard.
    guard = sa.expressions([E(14, C(1), V(n), [160, C(80)[1]]) for n in (27, 26)])
    for name, index in (("Chair_Tossed_Up_M", 0), ("Chair_Tossed_Up_H", 0),
                        ("Chair_Kicked_Across", 0), ("Chair_Kicked_Down", 3)):
        state = states[name]
        span = state["frames"][index]
        frame = sa.parse_frame(reader, source, span)
        tick, end = sa.parse_parts(reader, source, state["tickParts"])
        if name == "Chair_Tossed_Up_H" and "assistCooldown" in item:
            frame["parts"].append(rule([test([9,27], 18, 0)], [assign(1, flag(40))]))
        if item.get("clearProjectiles"):
            for i, part in enumerate(frame["parts"]):
                old = part["payload"]
                if not old[0] & 1:
                    continue
                if old[28:30] != bytes([3,0]):
                    raise ValueError("Chair hit slots changed")
                cursor = reader.Cursor(old, 30)
                hit = bytes([1]) + old[1:30]
                for _ in range(2):
                    start = cursor.pos
                    reader.skip_expression(cursor)
                    hit += sa.join_expressions(guard, old[start:cursor.pos])
                part["payload"] = old[:1] + hit[1:] + old[cursor.pos:]
                # M has distinct rising and falling hits. Remember which armed.
                part["expr"] = sa.join_expressions(part["expr"], sa.expressions([
                    assign(0, flag(80)), assign(1, flag(81)), assign(i == 2, flag(82))]))
                reset = [assign(-1, V(52)), assign(0, V(53))]
                tick.append(rule([test(V(53), 17, 0), test(flag(80), 18, 0),
                                  test(flag(81), 21, 0), test(flag(82), 18, int(i == 2))], reset, hit))
            tick.append(rule([test(V(53), 17, 0)], reset))
            changes.append((state["tickParts"], end, sa.serialize_parts(tick)))
        changes.append((*span, sa.serialize_frame(frame)))
    return sa.replace_spans(reader, source, art_size, changes)
