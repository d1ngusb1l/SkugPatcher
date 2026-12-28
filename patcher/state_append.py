"""Append new states to a FOIT's root move table (state assembly from stock pieces).

A new state is assembled from byte pieces of existing states: a header (flags,
tags) copied from one state, frames copied from any states (each frame parsed
into parts so sprites, durations and expressions can be changed and parts or
hit payloads replaced), an optional state-level script and transitions built
from a template record with new tests and target.

Appending puts the new state records after the last root state, raises the
root state count, appends the names after the last root name and moves every
child data offset at or after the insertion point. Transitions into the new
states from existing states are inserted the same way as transition inserts.
The result is re-walked: every stock state keeps its bytes except the listed
transition inserts, and the new states parse with the expected names.
"""

import struct

import foit_structure
import frame_parts


# --- span walk of the root table -------------------------------------------------

def root_spans(reader, foit, art_size):
    """Byte spans of every root state, the root count field and the names."""
    sprites, offset = reader.frame_table(foit, art_size)
    c = reader.Cursor(foit, offset)
    c.take(1)
    count_field = c.pos
    count = c.num(2)
    states = []
    for state_id in range(count):
        start = c.pos
        flags = c.num(1)
        if flags & 12:
            c.take(4)
        c.take(1)
        if flags & 2:
            c.take(4 * c.num(1))
        header_end = c.pos
        c.num(2)
        successor_field = c.pos
        c.num(2)
        frames = c.num(2)
        frame_spans = []
        for _ in range(frames):
            fs = c.pos
            c.take(6)
            reader.read_animation_ticks(c)
            frame_spans.append((fs, c.pos))
        tick_start = c.pos
        if c.num(1):
            reader.skip_condition(c)
            reader.read_animation_ticks(c)
        script_start = c.pos
        if c.num(1):
            reader.skip_expression(c)
        transitions_start = c.pos
        tspans = []
        for _ in range(int.from_bytes(foit[header_end:header_end + 2], "little")):
            ts = c.pos
            c.num(2)
            reader.skip_condition(c)
            tspans.append((ts, c.pos))
        states.append({"stateId": state_id, "start": start, "headerEnd": header_end,
                       "successorField": successor_field, "frames": frame_spans,
                       "tick": (tick_start, script_start), "script": (script_start, transitions_start),
                       "transitions": tspans, "end": c.pos})
    tables, end = foit_structure.walk(reader, foit, art_size)
    root = tables[0]
    for s, t in zip(states, root["states"]):
        s["name"] = t["name"]
    # Names of the root table are the last strings of the file.
    names_start = end - sum(1 + len(s["name"].encode("utf-8")) for s in states)
    return {"countField": count_field, "states": states, "statesEnd": states[-1]["end"],
            "namesStart": names_start, "end": end, "tables": tables}


# --- frame parts -------------------------------------------------------------------

def _expr_span(reader, foit, pos):
    c = reader.Cursor(foit, pos)
    reader.skip_expression(c)
    return c.pos


def parse_frame(reader, foit, span):
    """A frame as {sprites, parts:[{cond, hdr, expr, dur, extra, payload, payloadBytes}]}."""
    start, end = span
    sprites = list(struct.unpack_from("<3H", foit, start))
    c = reader.Cursor(foit, start + 6)
    parts = []
    cond = None
    while True:
        b1, b2, b3 = c.num(1), c.num(1), c.num(1)
        expr = b""
        if b3 & 128:
            e0 = c.pos
            reader.skip_expression(c)
            expr = bytes(foit[e0:c.pos])
        dur = c.num(2) if b1 & 1 else None
        extra = bytes(foit[c.pos:c.pos + 1]) if b3 & 64 else b""
        if b3 & 64:
            c.take(1)
        p0 = c.pos
        payload = c.num(1)
        if payload & 1:
            reader.skip_hit(c)
        if payload & 2:
            while True:
                c.num(2)
                c.take(8)
                sf = c.num(1)
                if sf & 2:
                    reader.skip_expression(c)
                if not c.num(1):
                    break
        if payload & 4:
            c.take(4 * c.num(1))
        parts.append({"cond": cond, "hdr": [b1, b2, b3], "expr": expr, "dur": dur, "extra": extra,
                      "payload": bytes(foit[p0:c.pos])})
        if not c.num(1):
            break
        c0 = c.pos
        reader.skip_condition(c)
        cond = bytes(foit[c0:c.pos])
    if c.pos != end:
        raise ValueError("Frame parse did not end at the frame end")
    return {"sprites": sprites, "parts": parts}


def serialize_frame(frame):
    out = bytearray(struct.pack("<3H", *frame["sprites"]))
    for i, p in enumerate(frame["parts"]):
        if i:
            out += b"\x01" + p["cond"]
        b1, b2, b3 = p["hdr"]
        b1 = (b1 | 1) if p["dur"] is not None else (b1 & ~1)
        b3 = (b3 | 128) if p["expr"] else (b3 & ~128 & 0xFF)
        b3 = (b3 | 64) if p["extra"] else (b3 & ~64 & 0xFF)
        out += bytes([b1, b2, b3]) + p["expr"]
        if p["dur"] is not None:
            out += int(p["dur"]).to_bytes(2, "little")
        out += p["extra"] + p["payload"]
    out += b"\x00"
    return bytes(out)


def expressions(specs):
    return frame_parts.serialize_raw_expressions(specs)


def join_expressions(*blobs):
    """Concatenate serialized expression lists, fixing continuation bits."""
    blobs = [b for b in blobs if b]
    out = bytearray()
    for bi, blob in enumerate(blobs):
        records = split_records(blob)
        for ri, rec in enumerate(records):
            rec = bytearray(rec)
            last = bi == len(blobs) - 1 and ri == len(records) - 1
            rec[3] = (rec[3] | 2) if not last else (rec[3] & ~2 & 0xFF)
            out += rec
    return bytes(out)


def split_records(blob):
    out, pos = [], 0
    while pos < len(blob):
        a, b, d, flags = blob[pos:pos + 4]
        size = 5 + sum(1 if k & 1 else 4 for k in (a, b, d))
        out.append(blob[pos:pos + size])
        pos += size
        if not flags & 2:
            break
    if pos != len(blob):
        raise ValueError("Expression list has trailing bytes")
    return out


def keep_records(blob, predicate):
    """Records of a serialized list for which predicate(record_bytes) holds."""
    return join_expressions(*[r for r in split_records(blob) if predicate(r)]) if blob else b""


def destination_of(record):
    a, b, d = record[0], record[1], record[2]
    pos = 5 + (1 if a & 1 else 4) + (1 if b & 1 else 4)
    return (d, record[pos] if d & 1 else int.from_bytes(record[pos:pos + 4], "little"))


# --- hits ----------------------------------------------------------------------------

HIT_FIXED = 27


def hit_payload(fixed, slot_scripts, auxiliary=0, trailing=None):
    """Payload byte 1 + hit: fixed 27 bytes, flags, auxiliary, slot scripts, optional trailing word."""
    flags = 0
    body = b""
    for slot in range(4):
        if slot in slot_scripts:
            flags |= 1 << slot
            body += slot_scripts[slot]
    if trailing is not None:
        flags |= 16
    out = bytes([1]) + bytes(fixed) + bytes([flags, auxiliary]) + body
    if trailing is not None:
        out += trailing.to_bytes(2, "little")
    return out


def hit_fixed_of(reader, foit, payload_bytes):
    """The 27 fixed bytes of the hit in a part's payload bytes (payload byte 1 set)."""
    if not payload_bytes or not payload_bytes[0] & 1:
        raise ValueError("Part has no hit")
    return bytes(payload_bytes[1:1 + HIT_FIXED])


# --- conditions ---------------------------------------------------------------------

def condition_with_tests(reader, template, tests_blob):
    """Copy a one-step condition record and replace its step tests."""
    c = reader.Cursor(template, 0)
    window, buffer, count, flags = c.num(2), c.num(2), c.num(2), c.num(1)
    if count + (1 if flags & 2 else 0) != 1:
        raise ValueError("Condition template must have one step")
    head = bytes(template[:7])
    dirs = bytes(template[c.pos:c.pos + 3]); c.take(3)
    hold = c.num(2)
    sflags = c.num(1)
    if sflags & 2:
        reader.skip_expression(c)
    buttons = bytes(template[c.pos:c.pos + 15]); c.take(15)
    if c.pos != len(template):
        raise ValueError("Condition template has trailing bytes")
    sflags = (sflags | 2) if tests_blob else (sflags & ~2 & 0xFF)
    return head + dirs + hold.to_bytes(2, "little") + bytes([sflags]) + tests_blob + buttons


# --- assembly and appending ----------------------------------------------------------

def assemble_state(header, successor, frames, tick=b"\x00", script=b"\x00", transitions=()):
    out = bytearray(header)
    out += len(transitions).to_bytes(2, "little") + int(successor).to_bytes(2, "little")
    out += len(frames).to_bytes(2, "little")
    for f in frames:
        out += f
    out += tick + script
    for t in transitions:
        out += t
    return bytes(out)


def append(reader, foit, art_size, new_states, transition_inserts):
    """new_states: [(name, bytes)]; transition_inserts: [(stateId, index, record_bytes)] (stock ids)."""
    before = foit
    spans = root_spans(reader, foit, art_size)
    out = bytearray(foit)
    child_fields = [f for t in spans["tables"] for f in t["childOffsetFields"]]
    edits = []  # (point, bytes)
    per_state = {}
    for sid, index, record in transition_inserts:
        per_state.setdefault(sid, []).append((index, record))
    for sid, items in per_state.items():
        st = spans["states"][sid]
        count = len(st["transitions"])
        # Several inserts at one index keep their listed order.
        for index, record in items:
            if not 0 <= index <= count:
                raise ValueError("Transition insert index out of range")
            point = st["transitions"][index][0] if index < count else st["end"]
            edits.append((point, record, sid))
        new_count = count + len(items)
        out[st["headerEnd"]:st["headerEnd"] + 2] = new_count.to_bytes(2, "little")
    body = b"".join(b for _, b in new_states)
    names = b"".join(bytes([len(n.encode("utf-8"))]) + n.encode("utf-8") for n, _ in new_states)
    edits.append((spans["statesEnd"], body, None))
    edits.append((spans["end"], names, None))
    total = len(spans["states"]) + len(new_states)
    out[spans["countField"]:spans["countField"] + 2] = total.to_bytes(2, "little")
    # Child data offsets: shift by everything inserted at or before them.
    for field in child_fields:
        value = int.from_bytes(foit[field:field + 4], "little")
        delta = sum(len(b) for p, b, _ in edits if p <= value)
        out[field:field + 4] = (value + delta).to_bytes(4, "little")
    # Apply inserts from the back (stable for equal points: keep listed order).
    order = sorted(range(len(edits)), key=lambda i: (edits[i][0], i), reverse=True)
    for i in order:
        point, data, _ = edits[i]
        out[point:point] = data
    out = bytes(out)
    verify(reader, before, out, art_size, new_states, transition_inserts)
    return out


def verify(reader, before, after, art_size, new_states, transition_inserts):
    old, old_end = foit_structure.walk(reader, before, art_size)
    new, new_end = foit_structure.walk(reader, after, art_size)
    if new_end != len(after):
        raise ValueError("Appended FOIT does not parse to its end")
    if len(old) != len(new):
        raise ValueError("Entity count changed")
    n0 = len(old[0]["states"])
    if len(new[0]["states"]) != n0 + len(new_states):
        raise ValueError("Root state count is wrong")
    if [s["name"] for s in new[0]["states"][n0:]] != [n for n, _ in new_states]:
        raise ValueError("New state names do not match")
    inserted = {}
    for sid, index, record in transition_inserts:
        inserted.setdefault(sid, []).append((index, record))
    for ti, (a, b) in enumerate(zip(old, new)):
        if ti and [s["name"] for s in a["states"]] != [s["name"] for s in b["states"]]:
            raise ValueError("Child state names changed")
        for sa, sb in zip(a["states"], b["states"]):
            ta = [before[e["start"]:e["end"]] for e in sa["transitions"]]
            tb = [after[e["start"]:e["end"]] for e in sb["transitions"]]
            if sa["name"] != sb["name"]:
                raise ValueError("State names changed")
            if ti == 0 and sa["stateId"] in inserted:
                expected = list(ta)
                for index, record in sorted(inserted[sa["stateId"]], key=lambda x: x[0], reverse=True):
                    pass
                # Rebuild expected in listed order at each index.
                expected = []
                items = inserted[sa["stateId"]]
                for i in range(len(ta) + 1):
                    expected += [r for idx, r in items if idx == i]
                    if i < len(ta):
                        expected.append(ta[i])
                if tb != expected:
                    raise ValueError(f"Unexpected transition list in {sa['name']}")
            elif ta != tb:
                raise ValueError(f"Transitions changed in {sa['name']}")
    # Stock state bodies outside transitions are unchanged.
    so, sn = root_spans(reader, before, art_size), root_spans(reader, after, art_size)
    for a, b in zip(so["states"], sn["states"]):
        if before[a["start"]:a["transitions"][0][0] if a["transitions"] else a["end"]] != \
                after[b["start"]:b["transitions"][0][0] if b["transitions"] else b["end"]]:
            # Only the transition count may differ.
            ra = bytearray(before[a["start"]:a["script"][1]])
            rb = bytearray(after[b["start"]:b["script"][1]])
            h = a["headerEnd"] - a["start"]
            ra[h:h + 2] = rb[h:h + 2]
            if ra != rb:
                raise ValueError(f"State body changed: {a['name']}")
    return True


# --- state rebuilds anywhere in the FOIT (root or child tables) --------------------

def _state_spans(reader, foit, c):
    """Spans of one state at the cursor (cursor ends after it)."""
    start = c.pos
    flags = c.num(1)
    if flags & 12:
        c.take(4)
    c.take(1)
    if flags & 2:
        c.take(4 * c.num(1))
    header_end = c.pos
    transitions = c.num(2)
    c.num(2)
    frames = []
    for _ in range(c.num(2)):
        fs = c.pos
        c.take(6)
        reader.read_animation_ticks(c)
        frames.append((fs, c.pos))
    tick_start = c.pos
    tick_parts = None
    if c.num(1):
        reader.skip_condition(c)
        tick_parts = c.pos
        reader.read_animation_ticks(c)
    script_start = c.pos
    if c.num(1):
        reader.skip_expression(c)
    tstart = c.pos
    tspans = []
    for _ in range(transitions):
        ts = c.pos
        c.num(2)
        reader.skip_condition(c)
        tspans.append((ts, c.pos))
    return {"start": start, "headerEnd": header_end, "frames": frames, "tick": (tick_start, script_start),
            "tickParts": tick_parts, "script": (script_start, tstart), "transitions": tspans, "end": c.pos}


def table_spans(reader, foit, art_size):
    """{entityPath: {"states": [spans with names], "childOffsetFields": [...]}} for every table."""
    sprites, offset = reader.frame_table(foit, art_size)
    c = reader.Cursor(foit, offset)
    out = {}

    def table(path):
        c.take(1)
        count = c.num(2)
        states = [_state_spans(reader, foit, c) for _ in range(count)]
        entry = {"states": states, "childOffsetFields": []}
        out[path] = entry
        c.take(4)
        if c.num(1):
            c.take(2)
        c.take(18)
        for index in range(c.num(4)):
            field = c.pos
            data = c.num(4)
            c.take(8)
            entry["childOffsetFields"].append(field)
            c.take(data - c.pos)
            name = c.take(c.num(1)).decode("utf-8")
            c.take(4)
            c.num(1)
            c.take(5 * c.num(1))
            c.take(0xB1 * 4)
            e = c.num(1)
            for bit in (1, 2, 4):
                if e & bit:
                    reader.skip_expression(c)
            c.num(1)
            table((*path, (index, name)))
        for s in states:
            s["name"] = c.take(c.num(1)).decode("utf-8")

    table(())
    return out


def parse_parts(reader, foit, pos):
    """A parts chain without sprites (a state's tick parts): (parts, end)."""
    fake = bytes(6) + bytes(foit[pos:])
    c = reader.Cursor(fake, 6)
    reader.read_animation_ticks(c)
    frame = parse_frame(reader, fake, (0, c.pos))
    return frame["parts"], pos + c.pos - 6


def serialize_parts(parts):
    return serialize_frame({"sprites": [0, 0, 0], "parts": parts})[6:]


def rebuild_state(foit, span, frames=None, tick_parts=None, transitions=None):
    """State bytes with replaced frames (serialized bytes list), tick parts (bytes) and
    transitions (list of records); None keeps the stock bytes."""
    out = bytearray(foit[span["start"]:span["headerEnd"]])
    trans = transitions if transitions is not None else [bytes(foit[a:b]) for a, b in span["transitions"]]
    fr = frames if frames is not None else [bytes(foit[a:b]) for a, b in span["frames"]]
    succ = foit[span["headerEnd"] + 2:span["headerEnd"] + 4]
    out += len(trans).to_bytes(2, "little") + bytes(succ) + len(fr).to_bytes(2, "little")
    for f in fr:
        out += f
    a, b = span["tick"]
    if tick_parts is not None:
        if span["tickParts"] is None:
            raise ValueError("State has no tick parts to replace")
        out += bytes(foit[a:span["tickParts"]]) + tick_parts
    else:
        out += bytes(foit[a:b])
    a, b = span["script"]
    out += bytes(foit[a:b])
    for t in trans:
        out += t
    return bytes(out)


def replace_spans(reader, foit, art_size, replacements, allow_new_states=False):
    """Apply [(start, end, bytes)] (non-overlapping) and move child data offsets.

    With allow_new_states, states may be appended to tables (the old names must stay a
    prefix of the new ones)."""
    tables = table_spans(reader, foit, art_size)
    reps = sorted(replacements)
    for (a1, b1, _), (a2, _, _) in zip(reps, reps[1:]):
        if a2 < b1:
            raise ValueError("Overlapping replacements")
    out = bytearray(foit)
    for t in tables.values():
        for field in t["childOffsetFields"]:
            value = int.from_bytes(foit[field:field + 4], "little")
            if any(a < value < b for a, b, _ in reps):
                raise ValueError("Replacement covers a child header")
            delta = sum(len(d) - (b - a) for a, b, d in reps if b <= value)
            out[field:field + 4] = (value + delta).to_bytes(4, "little")
    for a, b, d in reversed(reps):
        out[a:b] = d
    out = bytes(out)
    after = table_spans(reader, out, art_size)
    _, end = foit_structure.walk(reader, out, art_size)
    if end != len(out):
        raise ValueError("Edited FOIT does not parse to its end")
    old_names = [(p, [s["name"] for s in t["states"]]) for p, t in tables.items()]
    new_names = [(p, [s["name"] for s in t["states"]]) for p, t in after.items()]
    if allow_new_states:
        if [p for p, _ in old_names] != [p for p, _ in new_names] or \
                any(n[:len(o)] != o for (_, o), (_, n) in zip(old_names, new_names)):
            raise ValueError("Tables or state names changed")
    elif old_names != new_names:
        raise ValueError("Tables or state names changed")
    return out


def jump_flash(reader, data, art_size, cfg):
    """Spawn the Twirl cross unconditionally on the double jump's entry frame."""
    states = {s["name"]: s for s in root_spans(reader, data, art_size)["states"]}
    src = parse_frame(reader, data, states[cfg["source"]]["frames"][0])["parts"][0]
    span = states[cfg["target"]]["frames"][cfg["frame"]]
    fr = parse_frame(reader, data, span)
    target = fr["parts"][0]
    payload = src["payload"]
    if payload[:3] != bytes([6, 32, 0]) or payload[-13] != 3 or target["payload"] != bytes([0]):
        raise ValueError("Expected the stock TWIRL_FX spawn and three sounds, and an empty jump payload")
    # Strip the sound list. Keep the entire child initializer including its
    # FX_Cross selector, without copying any parent motion or armor writes.
    target["payload"] = bytes([2]) + payload[1:-13]
    if cfg.get("sounds"):
        # Only the first two cues are unique to startup. The third repeats at frame 14.
        # Of those two, aae933cd is a bass hit and 6d547324 the high flash.
        cues = b"".join(bytes.fromhex(cue) for cue in cfg["sounds"])
        startup = [payload[-12:-8], payload[-8:-4]]
        if (payload[-12:].hex() != "aae933cd6d54732412a2f1ce"
                or cues not in (startup[0], startup[1], b"".join(startup))):
            raise ValueError("Twirl flash cues changed")
        spawn = bytearray(target["payload"])
        if struct.unpack_from("<ii", spawn, 3) != (100, -100):
            raise ValueError("Twirl cross offset changed")
        # Only the first tick uses this offset. After that the effect follows its attachment point.
        struct.pack_into("<ii", spawn, 3, *cfg["offset"])
        if cfg.get("finishAfterCancel"):
            # Mark only this child, preserving the stock Twirl lifetime.
            from build_stitch import E, C, V
            if spawn[11] != 2 or spawn[-1] != 0:
                raise ValueError("Expected one scripted cross spawn")
            spawn[12:-1] = join_expressions(spawn[12:-1], expressions([E(1, C(1), C(0), [32, C(40)[1]])]))
        spawn[0] |= 4
        target["payload"] = bytes(spawn) + bytes([len(cues) // 4]) + cues
    changes = [(*span, serialize_frame(fr))]
    if cfg.get("finishAfterCancel"):
        # Clear the persistent child marker when the same FX object is reused by Twirl.
        origin = states[cfg["source"]]["frames"][0]
        original = parse_frame(reader, data, origin)
        original["parts"][0]["payload"] = payload[:12] + join_expressions(
            payload[12:-14], expressions([E(1, C(0), C(0), [32, C(40)[1]])])) + payload[-14:]
        changes.append((*origin, serialize_frame(original)))
    if "ownerTag" in cfg:
        # FX_Cross exits when its owner is outside Twirl (op 33). Retain both
        # original checks, but only take those exits outside double jump too.
        # This leaves Marie's gameplay tags and the other FX states alone.
        import transition_edits as te
        owner = states[cfg["target"]]
        tag = bytes.fromhex(cfg["ownerTag"])
        if len(tag) != 4 or tag not in data[owner["start"]:owner["headerEnd"]]:
            raise ValueError("Expected double-jump owner tag")
        fx = table_spans(reader, data, art_size)[((32, "TWIRL_FX"),)]["states"]
        cross = next(s for s in fx if s["name"] == "FX_Cross")
        for a, b in cross["transitions"]:
            cond = te.parse_condition(reader, data, a + 2)
            step = cond["steps"][0]
            records = te.split_expressions(step["tests"])
            if not records or records[0] != bytes.fromhex("0900240121270000000051977c0d"):
                continue
            if fx[int.from_bytes(data[a:a+2], "little")]["name"] != "End" or len(records) != 2:
                raise ValueError("Unexpected Twirl effect exit")
            gate = records[0][:-4] + tag
            if cfg.get("finishAfterCancel"):
                gate = expressions([E(18, [32, C(40)[1]], C(0), C(0), True)])
            step["tests"] = te.join_expressions([*records, gate])
            changes.append((a + 2, b, te.serialize_condition(cond)))
        if len(changes) != 3 + int(bool(cfg.get("finishAfterCancel"))):
            raise ValueError("Expected two Twirl-dependent FX_Cross exits")
        if "anchor" in cfg:
            # FX_Cross sets v57 = 7 on entry, which re-places it every tick on the owner's
            # sprite point named by v45. The jump poses lack Twirl's point, and a missing point
            # reads as 0,0 (the owner's base). Name another point for the marked jump child only.
            from build_stitch import E, C, V, IF_NONZERO
            if not cfg.get("finishAfterCancel"):
                raise ValueError("The flash anchor needs the child marker")
            a, b = cross["script"]
            records = split_records(data[a + 1:b])
            at = [i for i, rec in enumerate(records) if destination_of(rec) == (1, 45)]
            if data[a] != 1 or len(at) != 1 or records[at[0]][0] != 36:
                raise ValueError("Expected one attachment point write on FX_Cross entry")
            point = [36, int.from_bytes(bytes.fromhex(cfg["anchor"]), "big")]
            records.insert(at[0] + 1, expressions([E(IF_NONZERO, point, [32, C(40)[1]], V(45))]))
            changes.append((a, b, b"\x01" + join_expressions(*records)))
    return replace_spans(reader, data, art_size, changes)
