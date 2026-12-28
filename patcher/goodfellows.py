"""Goodfellows PP drops. Keep the fighter's stock ending and child ownership."""
from itertools import combinations
import struct

import state_append as sa
import transition_edits as te
from build_stitch import C, E, V
from scalpel_followup import flag

LIMITS = {"first": (400, 0, 3750), "second": (150, 0, 3750),
          "inset": (125, 0, 1874), "speed": (-22, -100, -1),
          "bars": (1, 1, 5), "drops": (2, 1, 2)}


def parameters(values):
    if not isinstance(values, dict) or values.keys() - LIMITS.keys():
        raise ValueError("Unknown Goodfellows settings")
    config = {}
    for key, (default, low, high) in LIMITS.items():
        value = values.get(key, default)
        if type(value) is not int or not low <= value <= high:
            raise ValueError(f"{key} must be an integer from {low} to {high}")
        config[key] = value
    return config


def compile_drop(asset, preset):
    from projectile_gate import _uses_flag
    if asset.sha256 != preset["foitSha256"]:
        raise ValueError("Recheck Peacock ending and child selectors")
    if any(_uses_flag([p["condition"], p["expressions"]], n)
           for p in asset.parts for n in (56, 57, 58, 59, 60, 80, 81, 82, 83, 84)):
        raise ValueError("Goodfellows flags occupied")
    end = asset.state("Beatdown_End")
    return {"edits": [], "stateAppends": [{"kind": "goodfellowsDrop",
            "config": parameters(preset.get("config", {}))}],
            "frameExpressionInserts": [dict(entityPath=[], stateId=end["stateId"],
                state=end["name"], frame=3, part=0, index=3+i,
                raw=E(1, C(value), C(0), flag(n)))
                for i, (n, value) in enumerate(((56, 0), (57, 0), (84, 1)))]}


def apply(reader, data, art_size, config=None):
    cfg = parameters({} if config is None else config)
    cost = 100 * cfg["bars"]
    from compile_preset import _test
    tables = sa.table_spans(reader, data, art_size)
    root = {s["name"]: s for s in tables[()]["states"]}
    ending = root["Beatdown_End"]
    child = tables[((52, "Lenny"),)]
    template = te.parse_condition(reader, data, ending["tick"][0] + 1)
    changes = []

    def condition(tests=(), pair=()):
        step, = template["steps"]
        return te.serialize_condition(dict(template, flags=0 if pair else 4, steps=[
            dict(step, tests=sa.expressions(tests) if tests else b"",
                 buttons=bytearray(0 if i in pair else 10 for i in range(15)))]))

    def write(dest, value):
        return E(1, C(value), C(0), dest)

    def part(cond, ops, payload=bytes(1)):
        return dict(cond=cond, hdr=[2, 0, 0], expr=sa.expressions(ops),
                    dur=None, extra=b"", payload=payload)

    def extend_tick(state, extra):
        # Evaluate the original outer predicate once. Its first part may
        # clear the tested variable before the second part executes.
        a, b = state["tick"]
        old, end = sa.parse_parts(reader, data, state["tickParts"])
        if end != b or len(old) != 2:
            raise ValueError("Unexpected tick layout")
        gate = flag(83)
        parts = [part(None, [write(gate, 0)]),
                 part(data[a+1:state["tickParts"]], [write(gate, 1)])]
        for p in old:
            cond = te.parse_condition(reader, p["cond"], 0) if p["cond"] else None
            tests = sa.expressions([_test(gate, 18, 1)])
            if cond:
                step, = cond["steps"]
                step["tests"] = sa.join_expressions(tests, step["tests"])
                p["cond"] = te.serialize_condition(cond)
            else:
                p["cond"] = sa.condition_with_tests(reader, condition(), tests)
            parts.append(p)
        changes.append((a, b, bytes([1]) + condition() + sa.serialize_parts(parts + extra)))

    # Latch the actual hit frames on Peacock. A late purchase can still
    # see the blast after landing. Only the first paid Lenny relays it.
    bomb = tables[((57, "PeacockLv3Bomb"),)]
    for table, name, index, signal in ((bomb, "Explode", 3, 56), (child, "Boom", 5, 57)):
        state, = [s for s in table["states"] if s["name"] == name]
        span = state["frames"][index]
        frame = sa.parse_frame(reader, data, span)
        base, = frame["parts"]
        if not base["payload"][0] & 1:
            raise ValueError("Expected explosion hit")
        relay = write(flag(signal, 40), 1)
        if name == "Boom":
            frame["parts"].append(part(condition([_test(flag(58), 18, 1)]), [relay]))
            for tag in (58, 59):
                frame["parts"].append(part(condition([_test(flag(tag), 18, 1)]),
                                           [write(flag(tag), 0)]))
        else:
            base["expr"] = sa.join_expressions(base["expr"], sa.expressions([relay]))
        changes.append((*span, sa.serialize_frame(frame)))

    # ItemDropShadow f5 uses k17:160. Keep child 33's camera-relative
    # height but slow its -47 descent to make the drop readable.
    falling = flag(60)
    init = sa.expressions([write(V(56), 1),
                           E(2, V(17), C(50), V(161)), write(V(158), 0),
                           write(V(159), cfg["speed"]), write(falling, 1)])
    first, second, lock = map(flag, (80, 81, 82))
    meter = [25, 66]
    extra = [part(condition(), [write(lock, 0)])]
    for used, previous in ((first, 0), (second, 1))[:cfg["drops"]]:
        tagged = sa.join_expressions(init, sa.expressions([write(flag(58 + previous), 1)]))
        payload = struct.pack("<BHiiB", 2, 52, 0, 0, 2) + tagged + bytes(1)
        for pair in combinations(range(3), 2):
            tests = [_test(flag(84), 18, 1), _test(V(72), 18, 0), _test(V(66), 19, cost),
                     _test(first, 18, previous), _test(second, 18, 0),
                     _test(lock, 18, 0)]
            extra.append(part(condition(tests, pair), [
                write(lock, 1), write(used, 1), E(3, meter, C(cost), meter)], payload))
    extend_tick(ending, extra)
    # Resolve owner and opponent in the child's first frame, once per drop.
    # As in ItemDropShadow, positive facing makes X writes world-relative.
    start, = [s for s in child["states"] if s["name"] == "StartState"]
    span = start["frames"][0]
    frame = sa.parse_frame(reader, data, span)
    # Beatdown_End f7 uses Peacock's facing for the bomb offset. The
    # fighters can overlap or cross during the retreat, so avoid X ordering.
    target, direction = [17, 160], [9, 56]
    placed = flag(84)  # child-local, independent of Peacock's input gate
    # Use ItemDropShadow's inset at tagfinish corner.stage bounds only.
    # The camera can still be moving while the opponent slides.
    def placement(offset):
        return [E(2, target, C(offset), V(160)),
                E(12, V(160), C(3750 - cfg["inset"]), V(160)),
                E(11, V(160), C(cfg["inset"]), V(160))]

    for tag, distance in ((58, cfg["first"]), (59, cfg["second"])):
        paid = _test(flag(tag), 18, 1)
        frame["parts"].append(part(condition([paid, _test(direction, 18, 1)]),
            placement(distance) + [write(placed, 1)]))
        frame["parts"].append(part(condition([paid, _test(placed, 18, 0)]),
            placement(-distance)))
    changes.append((*span, sa.serialize_frame(frame)))

    # Finish all world-space X writes before turning the right-side drops
    # inward. The left-side drops already face right from their spawn.
    span = start["frames"][1]
    frame = sa.parse_frame(reader, data, span)
    frame["parts"].append(part(condition([_test(falling, 18, 1), _test(placed, 18, 1)]),
                               [write(V(56), -1)]))
    changes.append((*span, sa.serialize_frame(frame)))

    # Piano_Land f1 stops vertical motion and sets CAMSHAKE to 3.
    for state in child["states"]:
        if state["name"] in ("StartState", "Idle"):
            # Both bombs overlap the opening blast. Reserve the stock hit
            # reactions for untagged Lennys, keeping the normal fuse as backup.
            edges = state["transitions"]
            sizzle = data[edges[0][0]:edges[0][0]+2]
            if child["states"][int.from_bytes(sizzle, "little")]["name"] != "Sizzle":
                raise ValueError("Unexpected Lenny fuse route")
            routes = [sizzle + condition([_test(flag(58+i), 18, 1),
                      _test(falling, 18, 0), _test(flag(56+i, 40), 18, 1)])
                      for i in range(2)]
            routes.append(data[slice(*edges[0])])
            for a, b in edges[1:]:
                cond = te.parse_condition(reader, data, a+2)
                step, = cond["steps"]
                step["tests"] = sa.join_expressions(step["tests"], sa.expressions([
                    _test(flag(58), 18, 0), _test(flag(59), 18, 0)]))
                routes.append(data[a:a+2] + te.serialize_condition(cond))
            count = state["headerEnd"]
            changes.extend([(count, count+2, len(routes).to_bytes(2, "little")),
                            (edges[0][0], state["end"], b"".join(routes))])
            extend_tick(state, [part(condition([_test(falling, 18, 1), _test(V(5), 21, 0)]),
                [write(V(161), 0), write(V(159), 0), write(V(63), 3), write(falling, 0)])])
    return sa.replace_spans(reader, data, art_size, changes)
