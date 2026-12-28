"""Double's H Item Crash: bottom-anchored attack and a one-shot flash."""
import struct

import hit_prepends
import sprite_boxes
import state_append as sa
from build_stitch import C, E, V


def flag(i, owner=32):
    return [owner, C(i)[1]]


def put(dst, value):
    return E(1, C(value), C(0), dst)


def contact(high):
    # Scratch v158 is unconditionally overwritten by all four stock scripts.
    # k160 accesses the attacker's flags, as on the fridge's existing key 5.
    scratch = V(158)
    # Use a temporary scratch for the block gate so a blocked contact cannot
    # cancel a qualifying hit on another target in the same tick.
    records = [put(scratch, 0)]
    if high:
        records += [E(3, V(60), C(2), scratch),
                    E(14, C(1), scratch, scratch),
                    E(3, C(1), scratch, scratch)]
    return records + [E(14, C(1), V(70), scratch), E(14, C(0), V(7), scratch),
                      E(14, C(1), scratch, flag(40, 160))]


def compile_fridge(asset, preset):
    if asset.sha256 != preset["foitSha256"]:
        raise ValueError("Double stock FOIT changed")
    if not 1 <= preset["pauseTicks"] <= 65535 or not 0 < preset["scale"] <= 2:
        raise ValueError("Invalid fridge timing or scale")
    hits = hit_prepends.hit_catalog(asset.reader, asset.foit, asset.art_size)
    edits = []
    for key, height, damage in (("fall", 1, 550), ("land", 3, 650)):
        hit, = [h for h in hits if h["state"] == preset[key] and not h["entityPath"]]
        if struct.unpack_from("<BH", asset.foit, hit["offset"]+6) != (height, damage):
            raise ValueError("Fridge hit changed")
        for script in hit_prepends._scripts(hit):
            first = next(e for e in script["expressions"] if e["destination"] == (1, 158))
            if first["opcode"] != 1:
                raise ValueError("Fridge velocity scratch changed")
            edits.append({**{k: hit[k] for k in hit_prepends.SELECTOR},
                          "slot": script["slot"], "records": contact(height == 1)})
    if len(edits) != 4:
        raise ValueError("Expected ground and air scripts on both hits")
    return {"edits": [], "stateAppends": [preset], "hitScriptPrepends": edits}


def apply(reader, data, art_size, cfg):
    start, fall, land = (cfg[k] for k in ("startup", "fall", "land"))
    scale = cfg["scale"]
    # Only the fridge uses these sprites. Its art origin is at ground level.
    # Keep the lowest attack edge fixed and scale all seams about that edge.
    _, entries, _ = sprite_boxes.sprite_entries(reader, data, art_size)
    refs = cfg["sprites"]
    boxes = entries[refs[0]-1][2][0]
    if [list(struct.unpack_from("<4i", data, i)) for i in boxes] != cfg["stockAttack"]:
        raise ValueError("Fridge attack boxes changed")
    bottom = max(b[1] for b in cfg["stockAttack"])
    out = bytearray(data)
    for off, box in zip(boxes, cfg["stockAttack"]):
        coords = [round(anchor + (x-anchor)*scale) for x, anchor in zip(box, (bottom, bottom, 0, 0))]
        struct.pack_into("<4i", out, off, *coords)
    if cfg.get("scaleBody"):
        for ref in refs:
            for offsets in entries[ref-1][2][1:]:
                group = [struct.unpack_from("<4i", data, off) for off in offsets]
                bottom = max(b[1] for b in group)
                for off, box in zip(offsets, group):
                    coords = [round(anchor + (x-anchor)*scale) for x, anchor in zip(box, (bottom, bottom, 0, 0))]
                    struct.pack_into("<4i", out, off, *coords)
    data = bytes(out)
    states = sa.root_spans(reader, data, art_size)["states"]
    by_name = {s["name"]: s for s in states}
    def name_at(i):
        return states[int.from_bytes(data[i:i+2], "little")]["name"]

    def add(fr, exprs):
        part = fr["parts"][0]
        part["expr"] = sa.join_expressions(part["expr"], sa.expressions(exprs))
        return fr

    template, = [data[a+2:b] for a,b in by_name[fall]["transitions"] if name_at(a) == land]
    gates = sa.expressions([E(18, flag(40), C(0), C(1), True), E(18, flag(41), C(0), C(0), True)])
    cond = sa.condition_with_tests(reader, template, gates)
    size = [put(V(i), scale) for i in (164, 165)]
    changes, appended, exits, inserts = [], [], set(), []
    for name in (start, fall, land):
        s = by_name[name]
        frames = [sa.parse_frame(reader, data, span) for span in s["frames"]]
        routes = [data[a:b] for a,b in s["transitions"]]
        exits.update(name_at(a) for a,b in s["transitions"])
        exits.add(name_at(s["successorField"]))
        add(frames[0], size)
        if name == start:
            add(frames[0], [put(flag(40), 0), put(flag(41), 0), put(flag(42), 1)])
        else:
            # Do not touch hitstop or add a DHC_Out route. v71 freezes the
            # other actors. Double holds one non-attacking pose for the configured duration.
            pause_id = len(states) + len(appended)
            pose = frames[1]
            if pose["sprites"] != [0, refs[0], 0]:
                raise ValueError("Expected fridge pose")
            header = data[s["start"]:s["headerEnd"]]
            part = dict(pose["parts"][0], dur=cfg["pauseTicks"], payload=bytes([0]), expr=b"")
            hold = dict(pose, parts=[part])
            # Save velocity across the hold, even under scripted motion.
            save = [E(1, V(i), C(0), V(j)) for i,j in ((158, 174), (159, 175))]
            restore = [E(1, V(j), C(0), V(i)) for i,j in ((158, 174), (159, 175))]
            add(hold, size + save + [put(V(158), 0), put(V(159), 0)] + [put(flag(41), 1), put(flag(40), 0), put(V(60), 0),
                              put(V(59), 0), put(V(72), 0), put(V(71), 1)])
            end = dict(pose, sprites=[0, 0, 0], parts=[dict(part, dur=None, expr=b"")])
            add(end, restore + [put(V(58), 1), put(V(71), 0), put(V(72), 0), put(V(59), 1 if name == fall else 3)])
            successor = s["stateId"] if name == fall else pause_id + 1
            pause = sa.assemble_state(header, successor, [sa.serialize_frame(hold), sa.serialize_frame(end)])
            appended.append((name + "_Flash", pause))
            if name == land:
                # Resume without replaying landing damage, the sound or shake.
                recovery = [sa.serialize_frame(fr) for fr in frames[1:]]
                recovery[0] = sa.serialize_frame(add(sa.parse_frame(reader, data, s["frames"][1]), size))
                appended.append((name + "_Recovery", sa.rebuild_state(data, s, frames=recovery)))
            inserts.append((s["stateId"], 0, pause_id.to_bytes(2, "little") + cond))
        changes.append((s["start"], s["end"], sa.rebuild_state(
            data, s, frames=[sa.serialize_frame(fr) for fr in frames], transitions=routes)))

    # Clear scale before running stock hit, cancellation or neutral entry.
    # The key is set only by the H startup and cleared on the first exit.
    if "DHC_Out" in exits:
        raise ValueError("Unexpected DHC route from fridge")
    reset = sa.expressions([E(14, C(1), flag(42), V(i)) for i in (164, 165)] + [put(flag(42), 0)])
    for name in sorted(exits - {start, fall, land}):
        a, b = by_name[name]["script"]
        changes.append((a, b, bytes([1]) + sa.join_expressions(reset, data[a+1:b])))
    result = sa.replace_spans(reader, data, art_size, changes)
    return sa.append(reader, result, art_size, appended, inserts)
