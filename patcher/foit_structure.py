"""Structural FOIT edits that change an asset's size, and GFS rebuilding.

The walk mirrors the palette reader's ``read_move_table`` serialization and
records the byte positions a size-changing edit has to respect:

* per state: the u16 transition count and the [start, end) span of each
  transition (target u16 followed by a condition record);
* per move table: the u32 absolute data offsets in its child headers.

A duration insert (``frameDurationEdits`` on a part that stores no
duration) sets the header flag, adds two bytes after the part's expression
list and moves child data offsets the same way. An expression insert
(``frameExpressionInserts``) adds one copied expression record at a list
position (setting the list flag on an empty part and fixing continuation
bits) and shifts the same offsets.

Inserting a transition increments the state's count, inserts the record and
moves every child data offset at or after the insertion point. No other
absolute offsets are known in a version 9 FOIT; the in-game run is what shows
whether that is complete (see EVIDENCE.md).
"""

import hashlib
import shutil

CHILD_MAGIC = 0x4E535256  # 'VRSN'
CHILD_VERSION = 9


def _table(reader, c, namespace, tables):
    c.take(1)
    count = c.num(2)
    states = []
    for state_id in range(count):
        flags = c.num(1)
        if flags & ~15:
            raise ValueError("Invalid FOIT animation flags")
        if flags & 12:
            c.take(4)
        c.take(1)
        if flags & 2:
            c.take(4 * c.num(1))
        count_offset = c.pos
        transitions = c.num(2)
        c.num(2)
        frames = c.num(2)
        for _ in range(frames):
            c.take(6)
            reader.read_animation_ticks(c)
        if c.num(1):
            reader.skip_condition(c)
            reader.read_animation_ticks(c)
        if c.num(1):
            reader.skip_expression(c)
        edges = []
        for _ in range(transitions):
            start = c.pos
            target = c.num(2)
            if target >= count:
                raise ValueError("Invalid FOIT animation link")
            reader.skip_condition(c)
            edges.append({"start": start, "end": c.pos, "target": target})
        states.append({"stateId": state_id, "countOffset": count_offset, "transitions": edges})
    table = {"entityPath": namespace, "states": states, "childOffsetFields": []}
    tables.append(table)
    c.take(4)
    if c.num(1):
        c.take(2)
    c.take(18)
    children = c.num(4)
    for index in range(children):
        field = c.pos
        data = c.num(4)
        if c.num(4) != CHILD_MAGIC or c.num(4) != CHILD_VERSION or data < c.pos:
            raise ValueError("Invalid FOIT child header")
        table["childOffsetFields"].append(field)
        c.take(data - c.pos)
        name = c.take(c.num(1)).decode("utf-8")
        c.take(4)
        if c.num(1):
            raise ValueError("Unsupported FOIT child entity data")
        c.take(5 * c.num(1))
        c.take(0xB1 * 4)
        expressions = c.num(1)
        for bit in (1, 2, 4):
            if expressions & bit:
                reader.skip_expression(c)
        if c.num(1):
            raise ValueError("FOIT child has its own sprite table")
        _table(reader, c, (*namespace, (index, name)), tables)
    for state in states:
        state["name"] = c.take(c.num(1)).decode("utf-8")
    return table


def walk(reader, foit, art_size):
    """Return (tables, end position) for a whole FOIT."""
    sprites, offset = reader.frame_table(foit, art_size)
    c = reader.Cursor(foit, offset)
    tables = []
    _table(reader, c, (), tables)
    return tables, c.pos


def find_state(tables, entity_path, state_id, name):
    path = tuple(tuple(item) for item in entity_path)
    table = next((t for t in tables if t["entityPath"] == path), None)
    if table is None or not 0 <= state_id < len(table["states"]):
        raise ValueError("Unknown entity or state for a transition insert")
    state = table["states"][state_id]
    if state["name"] != name:
        raise ValueError(f"State {state_id} is {state['name']}, not {name}")
    return table, state


def insert_transition(reader, foit, art_size, insert):
    """Copy one existing transition into another state of the same table.

    ``insert`` holds entityPath, state, stateId, index (position in the
    destination list), sourceState, sourceStateId, sourceTransition and
    target / targetId (the copied record's target, which must match).
    """
    tables, end = walk(reader, foit, art_size)
    table, state = find_state(tables, insert["entityPath"], insert["stateId"], insert["state"])
    _, source = find_state(tables, insert["entityPath"], insert["sourceStateId"], insert["sourceState"])
    if not 0 <= insert["sourceTransition"] < len(source["transitions"]):
        raise ValueError("Source transition is missing")
    edge = source["transitions"][insert["sourceTransition"]]
    names = [item["name"] for item in table["states"]]
    if edge["target"] != insert["targetId"] or names[edge["target"]] != insert["target"]:
        raise ValueError("Source transition does not lead to the expected target")
    count = len(state["transitions"])
    if count >= 0xFFFF or not 0 <= insert["index"] <= count:
        raise ValueError("Transition insert index is out of range")
    record = bytes(foit[edge["start"]:edge["end"]])
    if insert["index"] < count:
        point = state["transitions"][insert["index"]]["start"]
    elif count:
        point = state["transitions"][-1]["end"]
    else:
        raise ValueError("Inserting into a state without transitions is not supported")
    output = bytearray(foit)
    output[state["countOffset"]:state["countOffset"] + 2] = (count + 1).to_bytes(2, "little")
    for other in tables:
        for field in other["childOffsetFields"]:
            value = int.from_bytes(foit[field + 0:field + 4], "little")
            if value >= point:
                output[field:field + 4] = (value + len(record)).to_bytes(4, "little")
    output[point:point] = record
    return output, {"point": point, "length": len(record), "end": end}


def verify_insert(reader, before, after, art_size, insert):
    """Re-walk both FOITs and check that only the inserted transition differs."""
    old, old_end = walk(reader, before, art_size)
    new, new_end = walk(reader, after, art_size)
    if new_end != len(after) and old_end == len(before):
        raise ValueError("Edited FOIT no longer parses to its end")
    if len(old) != len(new):
        raise ValueError("Entity count changed")
    path = tuple(tuple(item) for item in insert["entityPath"])
    changed = 0
    for a, b in zip(old, new):
        if a["entityPath"] != b["entityPath"] or len(a["states"]) != len(b["states"]):
            raise ValueError("Entity layout changed")
        for sa, sb in zip(a["states"], b["states"]):
            ta = [before[e["start"]:e["end"]] for e in sa["transitions"]]
            tb = [after[e["start"]:e["end"]] for e in sb["transitions"]]
            if sa["name"] != sb["name"]:
                raise ValueError("State names changed")
            if ta == tb:
                continue
            expected = list(ta)
            source = next(s for s in a["states"] if s["stateId"] == insert["sourceStateId"])
            edge = source["transitions"][insert["sourceTransition"]]
            expected.insert(insert["index"], before[edge["start"]:edge["end"]])
            if a["entityPath"] != path or sa["stateId"] != insert["stateId"] or tb != expected:
                raise ValueError(f"Unexpected transition change in {sa['name']}")
            changed += 1
    if changed != 1:
        raise ValueError("The inserted transition was not found")
    return True


def insert_frame_duration(reader, foit, art_size, edit):
    """Give one frame part an explicit u16 duration where it stores none.

    Sets bit 0 of the part's first header byte, inserts the little-endian
    duration right after its expression list (where the reader expects it)
    and moves every child data offset at or after that point.
    """
    import frame_scripts
    part, value = frame_scripts.resolve_duration(frame_scripts.catalog(reader, foit, art_size), edit)
    if part["hasDuration"]:
        raise ValueError("Frame part already stores a duration; edit it in place")
    tables, end = walk(reader, foit, art_size)
    point = part["durationPoint"]
    output = bytearray(foit)
    output[part["headerOffset"]] |= 1
    for table in tables:
        for field in table["childOffsetFields"]:
            data = int.from_bytes(foit[field:field + 4], "little")
            if data >= point:
                output[field:field + 4] = (data + 2).to_bytes(4, "little")
    output[point:point] = value.to_bytes(2, "little")
    return output, {"point": point, "header": part["headerOffset"], "end": end}


def _comparable(item):
    expressions = [{k: v for k, v in e.items() if not k.endswith("Offset")} for e in item["expressions"]]
    return (item["entityPath"], item["stateId"], item["state"], item["frame"], item["part"],
            item["header"], item["duration"], expressions)


def verify_frame_duration(reader, before, after, art_size, edit):
    """Re-walk both FOITs: only the selected part's header bit and duration differ."""
    import frame_scripts
    old_tables, old_end = walk(reader, before, art_size)
    new_tables, new_end = walk(reader, after, art_size)
    if new_end != len(after) and old_end == len(before):
        raise ValueError("Edited FOIT no longer parses to its end")
    if len(after) != len(before) + 2:
        raise ValueError("Duration insert did not add exactly two bytes")
    _same_states(before, after, old_tables, new_tables)
    old = frame_scripts.catalog(reader, before, art_size)
    new = frame_scripts.catalog(reader, after, art_size)
    if len(old) != len(new):
        raise ValueError("Frame part count changed")
    path = tuple(tuple(item) for item in edit["entityPath"])
    changed = 0
    for a, b in zip(old, new):
        ca, cb = _comparable(a), _comparable(b)
        if ca == cb:
            continue
        selected = (a["entityPath"] == path and all(a[k] == edit[k] for k in ("stateId", "state", "frame", "part")))
        expected = ca[:5] + ((a["header"][0] | 1, *a["header"][1:]), edit["value"]) + ca[7:]
        if not selected or cb != expected:
            raise ValueError(f"Unexpected frame change in {a['state']} frame {a['frame']}")
        changed += 1
    if changed != 1:
        raise ValueError("The duration edit was not found")
    return True


def insert_frame_expression(reader, foit, art_size, edit):
    """Insert one copied expression at ``index`` of a frame part's list.

    An empty part gets bit 7 of its third header byte and the record right
    after the three header bytes. Otherwise the record goes before the
    expression at ``index`` (with its continuation bit set) or after the last
    one (whose continuation bit is set instead). Every child data offset at or
    after the insertion point moves by the record length.
    """
    import frame_scripts
    parts = frame_scripts.catalog(reader, foit, art_size)
    part, record = frame_scripts.resolve_expression_insert(parts, foit, edit, False)
    tables, end = walk(reader, foit, art_size)
    expressions = part["expressions"]
    output = bytearray(foit)
    record = bytearray(record)
    if not expressions:
        point = part["headerOffset"] + 3
        output[part["headerOffset"] + 2] |= 128
    elif edit["index"] < len(expressions):
        point, _ = frame_scripts.expression_bytes(foit, expressions[edit["index"]])
        record[3] |= 2
    else:
        last, point = frame_scripts.expression_bytes(foit, expressions[-1])
        output[last + 3] |= 2
    for table in tables:
        for field in table["childOffsetFields"]:
            data = int.from_bytes(foit[field:field + 4], "little")
            if data >= point:
                output[field:field + 4] = (data + len(record)).to_bytes(4, "little")
    output[point:point] = record
    return output, {"point": point, "length": len(record), "end": end}


def verify_frame_expression(reader, before, after, art_size, edit):
    """Re-walk both FOITs: only the selected part gained the one expression."""
    import frame_scripts
    _, record = frame_scripts.resolve_expression_insert(
        frame_scripts.catalog(reader, before, art_size), before, edit, False)
    old_tables, old_end = walk(reader, before, art_size)
    new_tables, new_end = walk(reader, after, art_size)
    if new_end != len(after) and old_end == len(before):
        raise ValueError("Edited FOIT no longer parses to its end")
    if len(after) != len(before) + len(record):
        raise ValueError("Expression insert changed the size unexpectedly")
    _same_states(before, after, old_tables, new_tables)
    old = frame_scripts.catalog(reader, before, art_size)
    new = frame_scripts.catalog(reader, after, art_size)
    if len(old) != len(new):
        raise ValueError("Frame part count changed")
    path = tuple(tuple(item) for item in edit["entityPath"])
    changed = 0
    for a, b in zip(old, new):
        ca, cb = _comparable(a), _comparable(b)
        if ca == cb:
            continue
        selected = (a["entityPath"] == path and all(a[k] == edit[k] for k in ("stateId", "state", "frame", "part")))
        index = edit["index"]
        header = (a["header"][0], a["header"][1], a["header"][2] | 128)
        ok = (selected and ca[:5] == cb[:5] and cb[5] == header and ca[6] == cb[6]
              and len(cb[7]) == len(ca[7]) + 1 and cb[7][:index] + cb[7][index + 1:] == ca[7])
        if ok:
            start, end = frame_scripts.expression_bytes(after, b["expressions"][index])
            copied = bytearray(after[start:end])
            copied[3] &= ~2 & 0xFF
            ok = bytes(copied) == record and bool(after[start + 3] & 2) == (index < len(cb[7]) - 1)
        if not ok:
            raise ValueError(f"Unexpected frame change in {a['state']} frame {a['frame']}")
        changed += 1
    if changed != 1:
        raise ValueError("The expression insert was not found")
    return True


def _same_states(before, after, old_tables, new_tables):
    if len(old_tables) != len(new_tables):
        raise ValueError("Entity count changed")
    for a, b in zip(old_tables, new_tables):
        if (a["entityPath"] != b["entityPath"] or [s["name"] for s in a["states"]] != [s["name"] for s in b["states"]]
                or [[before[e["start"]:e["end"]] for e in s["transitions"]] for s in a["states"]]
                != [[after[e["start"]:e["end"]] for e in s["transitions"]] for s in b["states"]]):
            raise ValueError("States or transitions changed")


def read_gfs_table(path):
    with path.open("rb") as stream:
        header = stream.read(51)
        data_offset = int.from_bytes(header[:4], "big")
        count = int.from_bytes(header[43:51], "big")
        entries = []
        position = data_offset
        for _ in range(count):
            field = stream.tell()
            length = int.from_bytes(stream.read(8), "big")
            name = stream.read(length).decode("ascii")
            size_field = stream.tell()
            size = int.from_bytes(stream.read(8), "big")
            stream.read(4)
            entries.append({"name": name, "offset": position, "size": size, "sizeField": size_field,
                            "entryField": field})
            position += size
        if stream.tell() != data_offset:
            raise ValueError("GFS entry table does not match its asset offset")
    return data_offset, entries


def rebuild_gfs(source_path, output_path, replacements):
    """Write ``source_path`` with whole assets replaced, resizing as needed.

    ``replacements`` maps asset name to (expected original sha256 bytes, new
    bytes). Every other asset is copied unchanged and in the same order.
    """
    data_offset, entries = read_gfs_table(source_path)
    names = {entry["name"] for entry in entries}
    if not set(replacements) <= names:
        raise ValueError("Replacement asset is not in the source archive")
    with source_path.open("rb") as source, output_path.open("xb") as output:
        header = bytearray(source.read(data_offset))
        for entry in entries:
            if entry["name"] in replacements:
                size = len(replacements[entry["name"]][1])
                header[entry["sizeField"]:entry["sizeField"] + 8] = size.to_bytes(8, "big")
        output.write(header)
        for entry in entries:
            source.seek(entry["offset"])
            if entry["name"] in replacements:
                original_hash, data = replacements[entry["name"]]
                if hashlib.sha256(source.read(entry["size"])).digest() != original_hash:
                    raise ValueError("Source archive changed during staging")
                output.write(data)
            else:
                remaining = entry["size"]
                while remaining:
                    block = source.read(min(remaining, 1 << 20))
                    if not block:
                        raise ValueError("Truncated GFS asset")
                    output.write(block)
                    remaining -= len(block)
    return output_path


def verify_gfs(source_path, output_path, replacements):
    """Check that every unreplaced asset is byte-identical after a rebuild."""
    _, old = read_gfs_table(source_path)
    _, new = read_gfs_table(output_path)
    if [e["name"] for e in old] != [e["name"] for e in new]:
        raise ValueError("GFS entry order changed")
    with source_path.open("rb") as a, output_path.open("rb") as b:
        for x, y in zip(old, new):
            b.seek(y["offset"])
            if x["name"] in replacements:
                if b.read(y["size"]) != bytes(replacements[x["name"]][1]):
                    raise ValueError(f"Replacement {x['name']} was not written")
                continue
            a.seek(x["offset"])
            if x["size"] != y["size"] or a.read(x["size"]) != b.read(y["size"]):
                raise ValueError(f"Asset {x['name']} changed")
    return True
