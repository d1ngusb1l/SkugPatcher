"""Filia's air options: second air dash, overhead j.HK and a second Airball dash cancel (preset kind ``filia-air``).

v125 is the air dashes left. Jump starts, Trap Jaw and Fenrir Drive reset it
and clear the flag bank 32-63 on the next line, so flags kept there last
exactly as long as the count does. Flags 64-95 last for one combo: the game
clears them in its combo stage update (0x4A40F2). Stock keeps the Airball
dash cancel limit there, in flag 64, and the Ringlet Spike limit in 65
(its object reads it as its owner's flag, kind 40). 66 is free.
"""
import state_append as sa
import transition_edits
from build_stitch import C, E, V

DASHES, GROUNDED, HITS = 125, 5, 1
HITBOX, AIRDASHED, CANCELLED, SPENT = 33, 34, 66, 64
ASSIGN, ADD, SUBTRACT, MAXIMUM, SET_IF = 1, 2, 3, 11, 14
GREATER, EQUAL, NOT_EQUAL = 17, 18, 21
HEIGHT = 7                # in a hit payload: one flag byte, then the hit's height field at 6
MID, HIGH = 3, 1


def flag(i):
    return [32, C(i)[1]]


def compile_filia_air(asset, preset):
    import compile_preset as cp
    if asset.sha256 != preset["foitSha256"]:
        raise cp.PresetError("Recheck Filia's air options against this FOIT")
    if preset.get("airDashes", 2) != 2 or preset.get("airballCancels", 2) != 2:
        raise cp.PresetError("The hitbox latch and the Airball limit support exactly two")
    config = {key: preset[key] for key in ("hitboxFrames", "resets", "overhead", "airballCancels") if key in preset}
    if not config or ("airDashes" in preset) != ("hitboxFrames" in preset and "resets" in preset):
        raise cp.PresetError("Expected airDashes with hitboxFrames and resets, overhead or airballCancels")
    patch = {"edits": [], "stateAppends": [{"kind": "filiaAir", "config": config}]}
    if "airDashes" in preset:
        patch["variableDefaultEdits"] = [{"variable": DASHES, "expectedBits": cp.bits(1),
                                          "valueBits": cp.bits(preset["airDashes"])}]
    return patch


def apply(reader, data, art_size, cfg):
    states = {s["name"]: s for s in sa.root_spans(reader, data, art_size)["states"]}
    frames = {}

    def frame(name, index):
        if (name, index) not in frames:
            frames[name, index] = sa.parse_frame(reader, data, states[name]["frames"][index])
        return frames[name, index]

    def records(part):
        return transition_edits.split_expressions(part["expr"])

    def one(*spec):
        return sa.expressions([E(*spec)])

    def same(left, right):
        return left[:3] + bytes([left[3] & ~2]) + left[4:] == right

    def swap(name, index, old, new):
        """Replace the one ``old`` record of part 0 with the ``new`` ones."""
        part = frame(name, index)["parts"][0]
        found = [i for i, r in enumerate(records(part)) if same(r, one(*old))]
        if len(found) != 1:
            raise ValueError(f"{name} f{index}: expected one stock write")
        items = records(part)
        items[found[0]:found[0] + 1] = [one(*spec) for spec in new]
        part["expr"] = sa.join_expressions(*items)

    def add(name, index, *new):
        part = frame(name, index)["parts"][0]
        part["expr"] = sa.join_expressions(part["expr"], *[one(*spec) for spec in new])

    def retest(name, index, part, old, new):
        """Swap one test of a conditional part for a flag test."""
        item = frame(name, index)["parts"][part]
        blob = b"\0\0" + item["cond"]
        condition = transition_edits.parse_condition(reader, blob, 2)
        step, = condition["steps"]
        tests = transition_edits.split_expressions(step["tests"])
        found = [i for i, r in enumerate(tests) if same(r, one(*old, True))]
        if len(found) != 1:
            raise ValueError(f"{name} f{index} p{part}: expected one stock test")
        tests[found[0]] = one(*new, True)
        step["tests"] = sa.join_expressions(*tests)
        item["cond"] = transition_edits.serialize_condition(condition)

    end = states["SpineDash_End_Air"]
    routes = [data[a:b] for a, b in end["transitions"]]
    if "hitboxFrames" in cfg:
        # A hitbox costs one dash, once per jump. No scratch variable: add the latch
        # back, subtract one, keep the count at or above zero.
        for name, index in cfg["hitboxFrames"]:
            add(name, index, (ADD, V(DASHES), flag(HITBOX), V(DASHES)), (SUBTRACT, V(DASHES), C(1), V(DASHES)),
                (MAXIMUM, V(DASHES), C(0), V(DASHES)), (ASSIGN, C(1), C(0), flag(HITBOX)))
        # These attacks give the dash back in stock. They have a hitbox, so they give one, not two.
        for name in cfg["resets"]:
            clear = (ASSIGN, C(0), C(0), [34, C(32)[1]])
            swap(name, 0, clear, [clear, (ASSIGN, C(1), C(0), V(DASHES)), (ASSIGN, C(1), C(0), flag(HITBOX))])
    # Both the dashes and the overhead read this flag, so whichever comes first adds it.
    if "hitboxFrames" in cfg or "overhead" in cfg:
        latch = one(ASSIGN, C(1), C(0), flag(AIRDASHED))
        for name in ("AirDash_ForReal", "AirBackdash_ForReal"):
            if latch not in [r[:3] + bytes([r[3] & ~2]) + r[4:] for r in records(frame(name, 0)["parts"][0])]:
                add(name, 0, (ASSIGN, C(1), C(0), flag(AIRDASHED)))
    if "hitboxFrames" in cfg:
        # Stock reads "no dashes left" as "has air dashed" here, which two dashes would break.
        for part in (1, 2):
            retest("j.Short", 0, part, (EQUAL, V(DASHES), C(0), C(0)), (NOT_EQUAL, flag(AIRDASHED), C(0), C(0)))
        retest("j.RH", 0, 1, (GREATER, V(DASHES), C(0), C(0)), (EQUAL, flag(AIRDASHED), C(0), C(0)))

    if "overhead" in cfg:
        # j.HK: a later part whose condition holds supplies the hit, as in Big Band's BrassKnuckles_Punch f2.
        kick = frame("j.RH", 8)
        if len(kick["parts"]) != 1 or kick["parts"][0]["payload"][0] != 1 or kick["parts"][0]["payload"][HEIGHT] != MID:
            raise ValueError("Filia j.RH hit changed")
        payload = bytearray(kick["parts"][0]["payload"])
        payload[HEIGHT] = HIGH
        template = frame("j.RH", 0)["parts"][1]["cond"]
        kick["parts"].append({"cond": sa.condition_with_tests(reader, template, one(EQUAL, flag(AIRDASHED), C(0), C(0), True)),
                              "hdr": [2, 0, 0], "expr": b"", "dur": None, "extra": b"", "payload": bytes(payload)})

    if "airballCancels" in cfg:
        # The Airball cancel closes on its second use in a combo instead of its first.
        for name in ("SpineDash_End_AirDash_OnHit", "SpineDash_End_AirDash_OnBlock"):
            swap(name, 0, (ASSIGN, C(1), C(0), flag(SPENT)),
                 [(SET_IF, C(1), flag(CANCELLED), flag(SPENT)), (ASSIGN, C(1), C(0), flag(CANCELLED))])
        # After an air dash it also works when the Airball hit and she is on the ground.
        add("SpineDash_End_AirDash_OnHit", 0, (MAXIMUM, V(DASHES), C(1), V(DASHES)))
        target = states["SpineDash_End_AirDash_OnHit"]["stateId"].to_bytes(2, "little")
        stock = [i for i, r in enumerate(routes) if r[:2] == target]
        if len(stock) != 2 or stock[1] != stock[0] + 1:
            raise ValueError("Airball cancel routes changed")
        grounded = []
        for i in stock:
            condition = transition_edits.parse_condition(reader, routes[i], 2)
            tests = transition_edits.split_expressions(condition["steps"][0]["tests"])
            found = [k for k, r in enumerate(tests) if same(r, one(GREATER, V(DASHES), C(0), C(0), True))]
            if len(found) != 1:
                raise ValueError("Airball cancel tests changed")
            tests[found[0]] = one(NOT_EQUAL, V(GROUNDED), C(0), C(0), True)
            condition["steps"][0]["tests"] = sa.join_expressions(*tests)
            grounded.append(target + transition_edits.serialize_condition(condition))
        routes[stock[1] + 1:stock[1] + 1] = grounded

    changes = [(*states[name]["frames"][index], sa.serialize_frame(item)) for (name, index), item in frames.items()
               if name != end["name"]]
    blobs = [data[a:b] for a, b in end["frames"]]
    for (name, index), item in frames.items():
        if name == end["name"]:
            blobs[index] = sa.serialize_frame(item)
    changes.append((end["start"], end["end"], sa.rebuild_state(data, end, frames=blobs, transitions=routes)))
    return sa.replace_spans(reader, data, art_size, changes)
