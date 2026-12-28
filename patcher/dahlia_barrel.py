"""Black Dahlia's Barrel (236KK): low friction on her oil (preset kind ``barrel-oil-slide``) and repeat hits that do
more damage (``barrel-repeat-damage``).

Oil: every oil tile checks each tick whether Dahlia stands within ``halfWidth`` of it. If she does and her FRICTION is
higher than ``friction``, the tile notes her value and lowers it. She gets the value back when she steps off, leaves the
ground or the tile goes away. The game also resets FRICTION whenever she changes state, so the tile only gives back what
it still finds lowered. Tiles lie 175 apart and are 190 wide, so there are no gaps between them.

Damage: DAMAGE already holds the scaled damage when a hit's script runs, and a script may change it. Dahlia's shotgun
super uses that for its weaker repeat hits. Here each hit of the rolling barrel multiplies it by ``factor`` to the power
of the barrel hits before it. The explosion and the burning oil stay as they are and don't count. The count is a binary
number in Dahlia's flags 80 to 84, which the game clears when her combo ends, so it also carries over from one barrel to
the next. A hit script can reach the barrel but not Dahlia. It only marks the barrel, and the barrel counts the hit at
its next frame 0.
"""
import struct

import hit_prepends
import state_append as sa
from build_stitch import C, E, IF_NONZERO, IF_ZERO, V

BARREL = "BLACKDAHLIA_SUPER_BARREL"
ASSIGN, ADD, SUBTRACT, MULTIPLY, ABSOLUTE, MAXIMUM, POWER, SAME, DIFFERENT, BELOW = 1, 2, 3, 4, 6, 11, 34, 35, 36, 37
ABOVE, EQUAL, NOT_EQUAL, ALWAYS = 17, 18, 21, 24        # tests
ON_GROUND, BLOCKED, IS_POINT, FRICTION, DAMAGE, REACTION, IS_PROJECTILE, SCRATCH, X = 5, 7, 27, 55, 84, 93, 144, 146, 160
OWNER, ATTACKER, FLAG = 8, 128, 32

# The oil tile's own storage: free in all four oil states.
ON_OIL, STOCK_FRICTION, LOWERED = 169, 174, 12
# The barrel's own storage, and the count on Dahlia, lowest bit first.
POWER_NOW, HIT_LANDED = 174, 20
COUNT = (80, 81, 82, 83, 84)
DAMAGE_AT = 7                                           # in a hit
HITS = {("Barrel_Rolling", 200), ("Barrel_Rolling", 100), ("Barrel_Rolling", 175), ("Barrel_Rolling", 250)}


def _compile(asset, preset, kind, config):
    import compile_preset as cp
    if asset.sha256 != preset["foitSha256"]:
        raise cp.PresetError("Recheck Black Dahlia's barrel against this FOIT")
    return {"edits": [], "stateAppends": [{"kind": kind, "config": config}]}


def compile_slide(asset, preset):
    import compile_preset as cp
    if not 0 < preset["friction"] < 1.5 or not 0 < preset["halfWidth"] <= 500:
        raise cp.PresetError("friction must be above 0 and below her usual 1.5, halfWidth from 1 to 500")
    return _compile(asset, preset, "dahliaOilSlide", {key: preset[key] for key in ("friction", "halfWidth")})


def compile_damage(asset, preset):
    import compile_preset as cp
    if not 1 < preset["factor"] <= 2:
        raise cp.PresetError("factor must be above 1 and at most 2")
    return _compile(asset, preset, "dahliaBarrelDamage", {"factor": preset["factor"]})


def _flag(number, whose=0):
    return [FLAG | whose, C(number)[1]]


def _owner(variable):
    return [1 | OWNER, variable]


def barrel_states(reader, data, art_size):
    table = next(t for path, t in sa.table_spans(reader, data, art_size).items() if len(path) == 1 and path[0][1] == BARREL)
    return {s["name"]: s for s in table["states"]}


def _part(reader, template, tests, script):
    """A part that only runs a script, under a condition with these tests."""
    condition = sa.condition_with_tests(reader, template["cond"], sa.expressions(tests))
    return {"cond": condition, "hdr": [2, 0, 128], "expr": sa.expressions(script), "dur": None, "extra": b"", "payload": b"\0"}


def _template(reader, data, states):
    """Stock's own "if FLAG19 == 0" part of the rolling barrel: one step, no input."""
    part = sa.parse_frame(reader, data, states["Barrel_Rolling"]["frames"][0])["parts"][1]
    wanted = sa.condition_with_tests(reader, part["cond"], sa.expressions([E(EQUAL, _flag(19), C(0), C(0), True)]))
    if part["cond"] != wanted or part["hdr"] != [2, 0, 128]:
        raise ValueError("The rolling barrel's first frame changed")
    return part


def _add_to_frames(reader, data, states, additions):
    """[(state, frame, position or None for the end, parts)] as replacements."""
    out = []
    for state, number, position, parts in additions:
        span = states[state]["frames"][number]
        frame = sa.parse_frame(reader, data, span)
        at = len(frame["parts"]) if position is None else position
        frame["parts"][at:at] = parts
        out.append((*span, sa.serialize_frame(frame)))
    return out


def apply_slide(reader, data, art_size, cfg):
    data = bytes(data)
    states = barrel_states(reader, data, art_size)
    template = _template(reader, data, states)
    low, friction = C(cfg["friction"]), _owner(FRICTION)
    give_back = [E(ASSIGN, C(0), C(0), _flag(LOWERED)),
                 E(SAME, friction, low, V(ON_OIL)),
                 E(IF_NONZERO, V(STOCK_FRICTION), V(ON_OIL), friction)]
    lowered = E(NOT_EQUAL, _flag(LOWERED), C(0), C(0), True)
    oil = states["Oil_Loop"]
    parts, end = sa.parse_parts(reader, data, oil["tickParts"])
    if len(parts) != 1 or end != oil["tick"][1]:
        raise ValueError("The oil's tick script changed")
    parts += [
        _part(reader, template, [E(ALWAYS, C(0), C(0), C(0), True)], [
            E(SUBTRACT, _owner(X), V(X), V(ON_OIL)),
            E(ABSOLUTE, V(ON_OIL), C(0), V(ON_OIL)),
            E(BELOW, V(ON_OIL), C(cfg["halfWidth"]), V(ON_OIL)),
            E(MULTIPLY, V(ON_OIL), _owner(ON_GROUND), V(ON_OIL))]),
        _part(reader, template, [E(NOT_EQUAL, V(ON_OIL), C(0), C(0), True), E(ABOVE, friction, C(0), low, True)], [
            E(ASSIGN, friction, C(0), V(STOCK_FRICTION)),
            E(ASSIGN, low, C(0), friction),
            E(ASSIGN, C(1), C(0), _flag(LOWERED))]),
        _part(reader, template, [E(EQUAL, V(ON_OIL), C(0), C(0), True), lowered], give_back)]
    changes = [(oil["tickParts"], end, sa.serialize_parts(parts))]
    changes += _add_to_frames(reader, data, states, [
        (name, 0, None, [_part(reader, template, [lowered], give_back)]) for name in ("Oil_Expired", "Oil_Explode")])
    return sa.replace_spans(reader, data, art_size, changes)


def _count_hit(factor):
    """Adds one to the count. SCRATCH is the carry, and starts at 0 when the count is full."""
    script = [E(ASSIGN, C(0), C(0), _flag(HIT_LANDED)),
              E(BELOW, V(POWER_NOW), C(factor ** (2 ** len(COUNT) - 1.5)), V(SCRATCH))]
    for number in COUNT:
        bit = _flag(number, OWNER)
        script += [E(MULTIPLY, bit, V(SCRATCH), V(POWER_NOW)),
                   E(DIFFERENT, bit, V(SCRATCH), bit),
                   E(ASSIGN, V(POWER_NOW), C(0), V(SCRATCH))]
    return script


def _read_count(factor):
    script = [E(ASSIGN, _flag(COUNT[-1], OWNER), C(0), V(POWER_NOW))]
    for number in reversed(COUNT[:-1]):
        script += [E(MULTIPLY, V(POWER_NOW), C(2), V(POWER_NOW)),
                   E(ADD, V(POWER_NOW), _flag(number, OWNER), V(POWER_NOW))]
    return script + [E(POWER, C(factor), V(POWER_NOW), V(POWER_NOW))]


def apply_damage(reader, data, art_size, cfg):
    data = bytes(data)
    states = barrel_states(reader, data, art_size)
    template = _template(reader, data, states)
    count = _part(reader, template, [E(NOT_EQUAL, _flag(HIT_LANDED), C(0), C(0), True)], _count_hit(cfg["factor"]))
    # ``count`` clears the mark, so this one runs every time.
    read = _part(reader, template, [E(EQUAL, _flag(HIT_LANDED), C(0), C(0), True)], _read_count(cfg["factor"]))
    data = sa.replace_spans(reader, data, art_size, _add_to_frames(reader, data, states, [
        ("Barrel_Rolling", 0, 1, [count, read]),
        ("Barrel_Crushed", 0, None, [count]),
        ("Barrel_Explode", 0, None, [count])]))         # the rolling hit just before it

    # REACTION is scratch here, as in the shotgun super: every one of these scripts sets it afterwards.
    scratch, damage = V(REACTION), V(DAMAGE)
    records = [E(MAXIMUM, [1 | ATTACKER, POWER_NOW], C(1), scratch),
               E(MULTIPLY, damage, scratch, scratch),
               E(IF_ZERO, scratch, V(BLOCKED), damage),
               E(ASSIGN, V(IS_POINT), C(0), scratch),
               E(IF_NONZERO, C(0), V(IS_PROJECTILE), scratch),
               E(IF_NONZERO, C(0), V(BLOCKED), scratch),
               E(IF_NONZERO, C(1), scratch, _flag(HIT_LANDED, ATTACKER))]
    edits, found = [], []
    for hit in hit_prepends.hit_catalog(reader, data, art_size):
        if [name for _, name in hit["entityPath"]] != [BARREL]:
            continue
        name = hit["state"], struct.unpack_from("<H", data, hit["offset"] + DAMAGE_AT)[0]
        if name not in HITS:
            continue
        found.append(name)
        for script in hit["hitScriptData"]["scripts"]:
            if script["slot"] not in (0, 1):
                continue
            writes = [e for e in script["expressions"] if e["destination"] == (1, REACTION) and not e["comparison"]]
            if not writes or writes[0]["opcode"] != ASSIGN:
                raise ValueError(f"{hit['state']}: the reaction is not set by the hit")
            edits.append({"entityPath": [list(x) for x in hit["entityPath"]], "stateId": hit["stateId"], "state": hit["state"],
                          "frame": hit["frame"], "part": hit["part"], "slot": script["slot"], "records": records})
    if sorted(found) != sorted(HITS) or len(edits) != 2 * len(HITS):
        raise ValueError("The barrel's hits changed")
    return hit_prepends.apply(reader, data, art_size, edits)
