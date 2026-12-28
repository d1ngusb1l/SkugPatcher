"""DHC bounce for a strike super (stage step, run after every other edit).

Throw supers pop the victim up when the attacker DHCs, because every
character's ``DHC_Out`` writes a launch to the currently held victim. A strike
super holds nobody, so this step gives ``DHC_Out`` a conditional part that
spawns an invisible, zero-damage child hit on the victim. Its hit scripts
write the same values ``DHC_Out`` gives a held victim.

The child state is appended to the super's own child table and reached from
that table's ``Start`` state with a new ``v168`` value. Its header, contact
codes and attack sprite come from the super's own projectile.
"""

import struct

import frame_parts
import sprite_boxes
import state_append as sa

ASSIGN, MULTIPLY, MINIMUM = 1, 4, 12
EQUALS, LESS, NOT_EQUAL, HASH_EQUAL, HAS_TAG = 18, 16, 21, 22, 32
OPPONENT = 17             # operand kind: the opponent's variables
ATTACKER = 129            # operand kind in hit scripts: the child that hit
FACING, SPAWN_FACING = 56, 170
CONFIG_KEYS = {"kind", "childIndex", "child", "startState", "hitSource", "hitSourceFrame", "attackFrame",
               "endState", "newState", "spawnValue", "dhcState", "marker", "victimReaction", "victimTag",
               "launch", "attackTicks"}


def _bits(value):
    return struct.unpack("<I", struct.pack("<f", float(value)))[0]


def _const(value):
    return [0, _bits(value)]


def _set(variable, value, opcode=ASSIGN, left=None):
    return {"opcode": opcode, "left": left or value, "right": value if left else _const(0),
            "destination": [1, variable]}


def _test(left, opcode, value):
    return {"opcode": opcode, "left": left, "right": _const(0), "destination": value, "comparison": True}


def _tests(*items):
    return frame_parts.serialize_raw_expressions(items, comparison=True)


def _one(names, name):
    if names.count(name) != 1:
        raise ValueError(f"State {name!r} found {names.count(name)} times (expected once)")
    return names.index(name)


def apply(reader, foit, art_size, cfg):
    if set(cfg) != CONFIG_KEYS:
        raise ValueError("Invalid DHC bounce settings")
    foit = bytes(foit)
    tables = sa.table_spans(reader, foit, art_size)
    path = ((cfg["childIndex"], cfg["child"]),)
    if path not in tables:
        raise ValueError(f"Child table {cfg['child']} is missing")
    layout = sprite_boxes.child_layout(reader, foit, art_size, cfg["childIndex"])
    names, states = layout["names"], layout["states"]
    if cfg["newState"] in names:
        raise ValueError(f"{cfg['newState']} already exists")
    start = states[_one(names, cfg["startState"])]
    source = states[_one(names, cfg["hitSource"])]
    attack = states[_one(names, cfg["attackFrame"][0])]
    end_id = _one(names, cfg["endState"])

    # Start's own one-step, variable-only transition is the condition template.
    first = start["transitions"][0]
    template = bytes(foit[first[0] + 2:first[1]])
    spawn_value = [0, cfg["spawnValue"]]
    route = len(names).to_bytes(2, "little") + sa.condition_with_tests(
        reader, template, _tests(_test([1, 168], HASH_EQUAL, spawn_value)))
    wanted = cfg["spawnValue"].to_bytes(4, "little")
    if any(wanted in foit[a:b] for a, b in start["transitions"]):
        raise ValueError("The spawn value is already used by the child table")

    # The hit: the projectile's fixed bytes without damage, chip, strength, hitstop, spark or sound.
    frame = sa.parse_frame(reader, foit, source["frames"][cfg["hitSourceFrame"]])
    fixed = bytearray(sa.hit_fixed_of(reader, foit, frame["parts"][0]["payload"]))
    fixed[7:23] = bytes(16)
    fixed[18] = 5         # the value stock zero-damage grab hits carry here
    launch = cfg["launch"]
    # v94 (WASHITBYASSIST): the engine sets it just before the hit script because the attacker
    # is no longer on point. Left set, the landing is the techable assist knockdown (green).
    script = frame_parts.serialize_raw_expressions([
        _set(94, _const(0)),
        _set(59, _const(2)), _set(93, _const(launch["reaction"])), _set(52, _const(0)),
        # The hit turns the victim by its launch direction, so the sign keeps it facing and leaving the super.
        _set(158, _const(launch["sideways"]), MULTIPLY, [ATTACKER, SPAWN_FACING]), _set(159, _const(launch["up"])),
        _set(83, _const(launch["maximumScaling"]), MINIMUM, [1, 83])])
    auxiliary = frame["parts"][0]["payload"][1 + sa.HIT_FIXED + 1]
    # A child facing left misses a victim sliding on the ground (seen in replays), so it always
    # hits facing right and keeps its spawn facing for the hit script.
    setup = frame_parts.serialize_raw_expressions([
        _set(SPAWN_FACING, [1, FACING]), _set(FACING, _const(1)),
        _set(58, _const(1)), _set(57, _const(0)), _set(166, _const(0)), _set(158, _const(0)), _set(159, _const(0)),
        _set(160, [OPPONENT, 160]), _set(161, [OPPONENT, 161])])
    hit_part = {**frame["parts"][0], "expr": setup, "dur": None,
                "payload": sa.hit_payload(fixed, {0: script, 1: script}, auxiliary)}
    sprites = sa.parse_frame(reader, foit, attack["frames"][cfg["attackFrame"][1]])
    hold_part = {**sprites["parts"][0], "dur": cfg["attackTicks"], "payload": b"\x00",
                 "expr": frame_parts.serialize_raw_expressions([_set(166, _const(0))])}
    frames = [sa.serialize_frame({"sprites": frame["sprites"], "parts": [hit_part]}),
              sa.serialize_frame({"sprites": sprites["sprites"], "parts": [hold_part]})]
    a, b = source["script"]
    body = sa.assemble_state(foit[source["start"]:source["headerEnd"]], end_id, frames, script=bytes(foit[a:b]))

    # DHC_Out: spawn it while the victim is still in the super's slide and the marker is set.
    root = tables[()]["states"]
    out_state = root[_one([s["name"] for s in root], cfg["dhcState"])]
    out_span = out_state["frames"][0]
    out_frame = sa.parse_frame(reader, foit, out_span)
    spawn = (b"\x02" + cfg["childIndex"].to_bytes(2, "little") + bytes(8) + b"\x02"
             + frame_parts.serialize_raw_expressions([_set(168, spawn_value)]) + b"\x00")
    gate = _tests(_test([1, cfg["marker"]], NOT_EQUAL, _const(0)),
                  _test([OPPONENT, 93], EQUALS, _const(cfg["victimReaction"])),
                  _test([OPPONENT, 39], HAS_TAG, [0, cfg["victimTag"]]),
                  _test([OPPONENT, 158], LESS, _const(0)))
    out_frame["parts"].append({"cond": sa.condition_with_tests(reader, template, gate), "hdr": [2, 0, 0],
                               "expr": b"", "dur": None, "extra": b"", "payload": spawn})

    name = cfg["newState"].encode("utf-8")
    point = start["transitions"][0][0]
    replacements = [
        (start["headerEnd"], start["headerEnd"] + 2, (len(start["transitions"]) + 1).to_bytes(2, "little")),
        (point, point, route),
        (layout["countField"], layout["countField"] + 2, (len(names) + 1).to_bytes(2, "little")),
        (layout["statesEnd"], layout["statesEnd"], body),
        (layout["namesEnd"], layout["namesEnd"], bytes([len(name)]) + name),
        (out_span[0], out_span[1], sa.serialize_frame(out_frame))]
    output = sa.replace_spans(reader, foit, art_size, replacements, allow_new_states=True)

    # Read back: only Start, DHC_Out and the new state differ.
    after = sa.table_spans(reader, output, art_size)
    for key, table in tables.items():
        for index, (old, new) in enumerate(zip(table["states"], after[key]["states"])):
            changed = foit[old["start"]:old["end"]] != output[new["start"]:new["end"]]
            expected = (key, old["name"]) in ((path, cfg["startState"]), ((), cfg["dhcState"]))
            if changed != expected:
                raise ValueError(f"Unexpected change in {old['name']}")
    added = after[path]["states"]
    if len(added) != len(names) + 1 or output[added[-1]["start"]:added[-1]["end"]] != body:
        raise ValueError("The new child state did not read back")
    return output
