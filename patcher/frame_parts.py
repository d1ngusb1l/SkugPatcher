"""Copy a conditional frame part onto the end of another frame (size-changing edit).

A frame is a chain of parts. Part 0 is unconditional; each later part starts
with a condition record, and every part ends with a continuation byte (zero
on the frame's last part). ``framePartInserts`` entries copy one existing
conditional part (``sourceFrame``, ``sourcePart`` >= 1) of a state and append
it as the new last part of ``frame`` in the same state:

    {"entityPath": [], "stateId": 190, "state": "s.GunShot_L", "frame": 10,
     "sourceFrame": 14, "sourcePart": 1}

The record copied is the source's condition, header, expressions, duration
and payloads; its own continuation byte becomes the new end of the chain.
The target frame's old last continuation byte takes the value that preceded
the source's condition. Every child data offset at or after the insertion
point moves by the record length. Black Dahlia's shots use this pattern
themselves: an "if empty: v58 = 1" part on a frame makes that frame end at
once when she has no rounds.
"""

import frame_scripts
import foit_structure

PART_INSERT_KEYS = {"entityPath", "stateId", "state", "frame", "sourceFrame", "sourcePart"}


def _continuation(reader, foit, header):
    """Position of a part's continuation byte, parsing from its header."""
    c = reader.Cursor(foit, header)
    first = c.num(1)
    c.num(1)
    third = c.num(1)
    if third & 128:
        reader.skip_expression(c)
    if first & 1:
        c.take(2)
    if third & 64:
        c.take(1)
    payloads = c.num(1)
    if payloads & ~7:
        raise ValueError("Invalid FOIT animation frame payload")
    if payloads & 1:
        reader.skip_hit(c)
    if payloads & 2:
        while True:
            c.take(2 + 8)
            if c.num(1) & 2:
                reader.skip_expression(c)
            if not c.num(1):
                break
    if payloads & 4:
        c.take(4 * c.num(1))
    return c.pos


def _frame(parts, edit, frame):
    path = tuple(tuple(item) for item in edit["entityPath"])
    found = [p for p in parts if p["entityPath"] == path and p["stateId"] == edit["stateId"]
             and p["frame"] == frame]
    if not found or found[0]["state"] != edit["state"]:
        raise ValueError(f"Frame part insert: {edit['state']} frame {frame} is missing")
    return found


def resolve(reader, foit, parts, edit):
    """Return (insertion point, continuation offset, flag, record) for a part insert."""
    if not isinstance(edit, dict) or set(edit) != PART_INSERT_KEYS:
        raise ValueError("Invalid frame part insert")
    if any(type(edit[key]) is not int or edit[key] < 0 for key in ("stateId", "frame", "sourceFrame", "sourcePart")):
        raise ValueError("Invalid frame part insert selector")
    if edit["sourcePart"] < 1:
        raise ValueError("Frame part insert source must be a conditional part (part >= 1)")
    source_frame = _frame(parts, edit, edit["sourceFrame"])
    if edit["sourcePart"] >= len(source_frame):
        raise ValueError("Frame part insert source is missing")
    previous = source_frame[edit["sourcePart"] - 1]
    flag_at = _continuation(reader, foit, previous["headerOffset"])
    source = source_frame[edit["sourcePart"]]
    end = _continuation(reader, foit, source["headerOffset"])
    record = bytearray(foit[flag_at + 1:end + 1])
    record[-1] = 0
    target = _frame(parts, edit, edit["frame"])[-1]
    tail = _continuation(reader, foit, target["headerOffset"])
    if foit[tail] != 0:
        raise ValueError("Frame part insert target chain does not end where expected")
    return tail + 1, tail, foit[flag_at], bytes(record)


def insert(reader, foit, art_size, edit):
    parts = frame_scripts.catalog(reader, foit, art_size)
    point, tail, flag, record = resolve(reader, foit, parts, edit)
    tables, _ = foit_structure.walk(reader, foit, art_size)
    output = bytearray(foit)
    output[tail] = flag
    for table in tables:
        for field in table["childOffsetFields"]:
            data = int.from_bytes(foit[field:field + 4], "little")
            if data >= point:
                output[field:field + 4] = (data + len(record)).to_bytes(4, "little")
    output[point:point] = record
    return output


def _plain(part):
    return (part["entityPath"], part["stateId"], part["state"], part["frame"], part["header"],
            [{k: v for k, v in e.items() if k != "leftOffset"} for e in part["expressions"]],
            part["hasDuration"], part["duration"], part["condition"])


def verify(reader, before, after, art_size, edit):
    """Re-walk both FOITs: only the target frame gained one part equal to the source."""
    old_parts = frame_scripts.catalog(reader, before, art_size)
    _, _, _, record = resolve(reader, before, old_parts, edit)
    old_tables, old_end = foit_structure.walk(reader, before, art_size)
    new_tables, new_end = foit_structure.walk(reader, after, art_size)
    if new_end != len(after) and old_end == len(before):
        raise ValueError("Edited FOIT no longer parses to its end")
    if len(after) != len(before) + len(record):
        raise ValueError("Frame part insert changed the size unexpectedly")
    foit_structure._same_states(before, after, old_tables, new_tables)
    new_parts = frame_scripts.catalog(reader, after, art_size)
    if len(new_parts) != len(old_parts) + 1:
        raise ValueError("Frame part count did not grow by one")
    target = _frame(old_parts, edit, edit["frame"])[-1]
    index = old_parts.index(target) + 1
    source = _frame(old_parts, edit, edit["sourceFrame"])[edit["sourcePart"]]
    if [_plain(p) for p in new_parts[:index] + new_parts[index + 1:]] != [_plain(p) for p in old_parts]:
        raise ValueError("Unexpected frame change outside the inserted part")
    added = new_parts[index]
    expected = _plain(source)
    got = _plain(added)
    if got[:3] != expected[:3] or got[3] != edit["frame"] or got[4:] != expected[4:]:
        raise ValueError("Inserted frame part does not match its source")
    return True


def build_tail(reader, foit, parts, edit):
    """What follows a built part's expressions: duration, payloads, continuation byte (0).

    Optional ``spawnFrom`` ({stateId, state, frame, part}) copies the child spawns of an
    existing part of the same entity, and only those, as the new part's payload.
    """
    duration = edit.get("duration")
    timing = b"" if duration is None else duration.to_bytes(2, "little")
    ref = edit.get("spawnFrom")
    if ref is None:
        return timing + b"\x00\x00"
    if not isinstance(ref, dict) or set(ref) != {"stateId", "state", "frame", "part"}:
        raise ValueError("Invalid spawnFrom selector")
    chain = _frame(parts, {**edit, "stateId": ref["stateId"], "state": ref["state"]}, ref["frame"])
    if not 0 <= ref["part"] < len(chain):
        raise ValueError("spawnFrom part is missing")
    source = chain[ref["part"]]
    c = reader.Cursor(foit, source["durationPoint"])
    c.take((2 if source["hasDuration"] else 0) + (1 if source["header"][2] & 64 else 0))
    payloads = c.num(1)
    if payloads & ~7 or not payloads & 2:
        raise ValueError("spawnFrom part has no spawns")
    if payloads & 1:
        reader.skip_hit(c)
    start = c.pos
    while True:
        c.take(2 + 8)
        if c.num(1) & 2:
            reader.skip_expression(c)
        if not c.num(1):
            break
    return timing + b"\x02" + bytes(foit[start:c.pos]) + b"\x00"


BUILD_KEYS = {"entityPath", "stateId", "state", "frame", "condition", "dropTests", "buttons", "expression"}


def build_record(reader, foit, parts, edit):
    """Return (insertion point, continuation offset, flag, record) for a built part.

    ``framePartBuildInserts`` append a new conditional part to ``frame``:
    its condition is copied from an existing conditional part of the same
    entity (``condition``: stateId, state, frame, part >= 1), with
    ``dropTests`` removed (index, opcode, kind, variable of the left operand)
    and ``buttons`` rewritten (step, button, expected, value); its only
    expression is a verbatim copy of ``expression`` (frame, part, expression,
    opcode, destination) from the target state. No payloads unless ``spawnFrom``
    names a part whose child spawns to copy (see build_tail).
    """
    import transition_edits
    if not isinstance(edit, dict) or set(edit) - {"duration", "setTests", "rawExpressions", "conditionFlags", "conditionBuffer",
                                                "spawnFrom"} != BUILD_KEYS:
        raise ValueError("Invalid frame part build insert")
    # Optional "duration": the part stores a u16 tick count (header bit 0), so the
    # frame lasts that long when this part is the last one whose condition holds.
    duration = edit.get("duration")
    if duration is not None and (type(duration) is not int or not 1 <= duration <= 65535):
        raise ValueError("Frame part build duration must be 1-65535")
    ref = edit["condition"]
    source_frame = _frame(parts, {**edit, "stateId": ref["stateId"], "state": ref["state"]}, ref["frame"])
    if not 1 <= ref["part"] < len(source_frame):
        raise ValueError("Frame part build condition source must be a conditional part")
    source = source_frame[ref["part"]]
    flag_at = _continuation(reader, foit, source_frame[ref["part"] - 1]["headerOffset"])
    condition = transition_edits.parse_condition(reader, foit, flag_at + 1)
    if condition["end"] != source["headerOffset"]:
        raise ValueError("Frame part condition did not parse to its part header")
    step = condition["steps"]
    for item in edit["dropTests"]:
        records = transition_edits.split_expressions(step[item["step"]]["tests"])
        record = records[item["index"]]
        if (record[4] != item["opcode"] or not record[3] & 1
                or transition_edits._left(record) != (item["kind"], item["variable"])):
            raise ValueError("Dropped part test is not the expected comparison")
        del records[item["index"]]
        step[item["step"]]["tests"] = transition_edits.join_expressions(records)
    for item in edit["buttons"]:
        buttons = step[item["step"]]["buttons"]
        if buttons[item["button"]] != item["expected"] or not 0 <= item["value"] <= 255:
            raise ValueError("Part button edit does not match the stock byte")
        buttons[item["button"]] = item["value"]
    # Optional "conditionFlags" / "conditionBuffer" override the copied condition's header.
    # Flag 4 marks a condition whose buttons the game does not read (most authored parts
    # only test variables): a part that checks buttons needs it cleared, as stock
    # button-checking parts have (Robo-Fortune's held-punch cannon, the win-pose picks).
    if "conditionFlags" in edit:
        if type(edit["conditionFlags"]) is not int or edit["conditionFlags"] & ~4 or condition["flags"] & ~4:
            raise ValueError("conditionFlags may only set or clear flag 4")
        condition["flags"] = edit["conditionFlags"]
    if "conditionBuffer" in edit:
        if type(edit["conditionBuffer"]) is not int or not 0 <= edit["conditionBuffer"] <= 255:
            raise ValueError("conditionBuffer must be 0-255")
        head = bytearray(condition["head"])
        head[2:4] = edit["conditionBuffer"].to_bytes(2, "little")
        condition["head"] = bytes(head)
    # Optional "setTests": [{step, tests: [raw expression]}] replaces a step's tests outright.
    for item in edit.get("setTests", []):
        if not 0 <= item["step"] < len(step):
            raise ValueError("Part test step is out of range")
        step[item["step"]]["tests"] = serialize_raw_expressions(item["tests"], comparison=True) if item["tests"] else b""
    # Optional "rawExpressions": the part's expressions written out in full (see
    # serialize_raw_expressions) instead of a copied "expression" (which is then null).
    raw = edit.get("rawExpressions")
    if raw is not None:
        if edit["expression"] is not None or not raw:
            raise ValueError("rawExpressions needs a null expression and at least one record")
        record = (transition_edits.serialize_condition(condition) + bytes([2 if duration is None else 3, 0, 128])
                  + serialize_raw_expressions(raw) + build_tail(reader, foit, parts, edit))
        target = _frame(parts, edit, edit["frame"])[-1]
        tail = _continuation(reader, foit, target["headerOffset"])
        if foit[tail] != 0:
            raise ValueError("Frame part build target chain does not end where expected")
        return tail + 1, tail, foit[flag_at], record
    expr = edit["expression"]
    holder = _frame(parts, edit, expr["frame"])
    if not 0 <= expr["part"] < len(holder) or not 0 <= expr["expression"] < len(holder[expr["part"]]["expressions"]):
        raise ValueError("Frame part build expression source is missing")
    expression = holder[expr["part"]]["expressions"][expr["expression"]]
    if (expression["comparison"] or expression["opcode"] != expr["opcode"]
            or expression["destination"] != (1, expr["destination"])):
        raise ValueError("Frame part build expression is not the expected write")
    start, end = frame_scripts.expression_bytes(foit, expression)
    body = bytearray(foit[start:end])
    body[3] &= ~2 & 0xFF
    if expr.get("valueBits") is not None:
        # The left constant is set explicitly (in-place edits may already have changed the source).
        if expression["left"][0] not in (0, 36) or type(expr["valueBits"]) is not int or not 0 <= expr["valueBits"] <= 0xFFFFFFFF:
            raise ValueError("Frame part build value needs a constant left operand and 32-bit value")
        offset = expression["leftOffset"] - start
        body[offset:offset + 4] = expr["valueBits"].to_bytes(4, "little")
    record = (transition_edits.serialize_condition(condition) + bytes([2 if duration is None else 3, 0, 128])
              + bytes(body) + build_tail(reader, foit, parts, edit))
    target = _frame(parts, edit, edit["frame"])[-1]
    tail = _continuation(reader, foit, target["headerOffset"])
    if foit[tail] != 0:
        raise ValueError("Frame part build target chain does not end where expected")
    return tail + 1, tail, foit[flag_at], record


def build_insert(reader, foit, art_size, edit):
    parts = frame_scripts.catalog(reader, foit, art_size)
    point, tail, flag, record = build_record(reader, foit, parts, edit)
    tables, _ = foit_structure.walk(reader, foit, art_size)
    output = bytearray(foit)
    output[tail] = flag
    for table in tables:
        for field in table["childOffsetFields"]:
            data = int.from_bytes(foit[field:field + 4], "little")
            if data >= point:
                output[field:field + 4] = (data + len(record)).to_bytes(4, "little")
    output[point:point] = record
    output = bytes(output)
    # Verify: everything but the new part is unchanged, and the new part reads back as built.
    old_tables, old_end = foit_structure.walk(reader, foit, art_size)
    new_tables, new_end = foit_structure.walk(reader, output, art_size)
    if new_end != len(output) and old_end == len(foit):
        raise ValueError("Edited FOIT no longer parses to its end")
    foit_structure._same_states(foit, output, old_tables, new_tables)
    new_parts = frame_scripts.catalog(reader, output, art_size)
    index = parts.index(target_part(parts, edit)) + 1
    if [_plain(p) for p in new_parts[:index] + new_parts[index + 1:]] != [_plain(p) for p in parts]:
        raise ValueError("Unexpected frame change outside the built part")
    added = new_parts[index]
    count = len(edit["rawExpressions"]) if edit.get("rawExpressions") else 1
    if added["frame"] != edit["frame"] or added["stateId"] != edit["stateId"] or len(added["expressions"]) != count:
        raise ValueError("Built frame part did not read back")
    a, _ = frame_scripts.expression_bytes(output, added["expressions"][0])
    _, b = frame_scripts.expression_bytes(output, added["expressions"][-1])
    tail_size = len(build_tail(reader, foit, parts, edit))
    if output[point:point + len(record)] != record or output[a:b] != record[-(b - a) - tail_size:-tail_size]:
        raise ValueError("Built frame part bytes differ")
    if edit.get("duration") is not None and added["duration"] != edit["duration"]:
        raise ValueError("Built frame part duration did not read back")
    return output


def serialize_raw_expressions(specs, comparison=False):
    """Encode expression records: {opcode, left, right, destination} with operands [kind, value].

    An odd operand kind stores a one-byte variable index; an even kind stores 32
    bits (a float constant's bits, a hash, ...). ``comparison`` marks condition
    tests (the destination then holds the value compared against).
    """
    out = bytearray()
    for index, spec in enumerate(specs):
        if set(spec) - {"comparison"} != {"opcode", "left", "right", "destination"}:
            raise ValueError("Invalid raw expression")
        operands = [spec["left"], spec["right"], spec["destination"]]
        for kind, value in operands:
            if (type(kind) is not int or not 0 <= kind <= 255 or type(value) is not int
                    or not 0 <= value <= (255 if kind & 1 else 0xFFFFFFFF)):
                raise ValueError("Invalid raw expression operand")
        if type(spec["opcode"]) is not int or not 0 <= spec["opcode"] <= 255:
            raise ValueError("Invalid raw expression opcode")
        flags = (1 if spec.get("comparison", comparison) else 0) | (2 if index < len(specs) - 1 else 0)
        out += bytes([operands[0][0], operands[1][0], operands[2][0], flags, spec["opcode"]])
        for kind, value in operands:
            out += bytes([value]) if kind & 1 else value.to_bytes(4, "little")
    return bytes(out)


PART_TEST_KEYS = {"entityPath", "stateId", "state", "frame", "part", "step", "index", "opcode", "kind", "variable",
                  "newKind", "newVariable"}


def apply_test_edits(reader, foit, art_size, edits):
    """In-place edits of conditional parts' tests: retarget a test's left variable
    (both kinds odd, so the size is unchanged) and optionally its compared value
    (``expectedBits`` -> ``valueBits``). Verified by a re-catalog: only those tests change."""
    import transition_edits
    if not edits:
        return foit
    parts = frame_scripts.catalog(reader, foit, art_size)
    output = bytearray(foit)
    touched = set()
    for edit in edits:
        if not isinstance(edit, dict) or set(edit) - {"expectedBits", "valueBits", "afterInserts"} != PART_TEST_KEYS:
            raise ValueError("Invalid part test edit")
        if not (edit["kind"] & 1 and edit["newKind"] & 1 and 0 <= edit["newVariable"] <= 255):
            raise ValueError("Part test edits retarget one-byte variable operands only")
        frame = _frame(parts, edit, edit["frame"])
        if not 1 <= edit["part"] < len(frame):
            raise ValueError("Part test edit needs a conditional part")
        start = _continuation(reader, foit, frame[edit["part"] - 1]["headerOffset"]) + 1
        condition = transition_edits.parse_condition(reader, foit, start)
        if condition["end"] != frame[edit["part"]]["headerOffset"]:
            raise ValueError("Part condition did not parse to its header")
        offset = start + 7
        for k, step in enumerate(condition["steps"]):
            if k == edit["step"]:
                break
            offset += 6 + len(step["tests"]) + 15
        else:
            raise ValueError("Part test step is out of range")
        offset += 6
        records = transition_edits.split_expressions(condition["steps"][edit["step"]]["tests"])
        if not 0 <= edit["index"] < len(records):
            raise ValueError("Part test is missing")
        offset += sum(len(r) for r in records[:edit["index"]])
        record = records[edit["index"]]
        if record[4] != edit["opcode"] or not record[3] & 1 or transition_edits._left(record) != (edit["kind"], edit["variable"]):
            raise ValueError("Part test is not the expected comparison")
        output[offset] = edit["newKind"]
        output[offset + 5] = edit["newVariable"]
        if "valueBits" in edit:
            at = 5 + 1 + (1 if record[1] & 1 else 4)
            if record[2] & 1 or int.from_bytes(record[at:at + 4], "little") != edit["expectedBits"]:
                raise ValueError("Part test compared value does not match")
            output[offset + at:offset + at + 4] = edit["valueBits"].to_bytes(4, "little")
        touched.add(frame[edit["part"]]["headerOffset"])
    output = bytes(output)
    new_parts = frame_scripts.catalog(reader, output, art_size)
    if len(new_parts) != len(parts):
        raise ValueError("Part test edits changed the frame layout")
    for old, new in zip(parts, new_parts):
        if old["headerOffset"] != new["headerOffset"]:
            raise ValueError("Part test edits moved a part")
        same = _plain(old) == _plain(new)
        if same == (old["headerOffset"] in touched):
            raise ValueError("Part test edits changed an unexpected part")
    return output


STATE_TAG_KEYS = {"entityPath", "stateId", "state", "expected", "value"}


def apply_state_tag_edits(reader, foit, art_size, edits):
    """In-place swaps of a state's tag (u32 hash in its header list just before the
    transition count). Verified by a re-walk and re-catalog: nothing else changes."""
    if not edits:
        return foit
    tables, _ = foit_structure.walk(reader, foit, art_size)
    output = bytearray(foit)
    for edit in edits:
        if not isinstance(edit, dict) or set(edit) != STATE_TAG_KEYS:
            raise ValueError("Invalid state tag edit")
        path = tuple(tuple(item) for item in edit["entityPath"])
        table = next((t for t in tables if t["entityPath"] == path), None)
        if table is None or not 0 <= edit["stateId"] < len(table["states"]):
            raise ValueError("State tag edit: state is missing")
        state = table["states"][edit["stateId"]]
        if state["name"] != edit["state"]:
            raise ValueError("State tag edit: state name does not match")
        end = state["countOffset"]
        found = None
        for count in range(1, 64):
            start = end - 4 * count
            if start < 1 or foit[start - 1] != count:
                continue
            tags = [int.from_bytes(foit[start + 4 * k:start + 4 * k + 4], "little") for k in range(count)]
            if tags.count(edit["expected"]) == 1:
                found = start + 4 * tags.index(edit["expected"])
                break
        if found is None:
            raise ValueError(f"State tag edit: {edit['state']} has no tag {edit['expected']}")
        output[found:found + 4] = edit["value"].to_bytes(4, "little")
    output = bytes(output)
    new_tables, end = foit_structure.walk(reader, output, art_size)
    if end != len(output):
        raise ValueError("State tag edits broke the FOIT")
    foit_structure._same_states(foit, output, tables, new_tables)
    if [_plain(p) for p in frame_scripts.catalog(reader, foit, art_size)] != [
            _plain(p) for p in frame_scripts.catalog(reader, output, art_size)]:
        raise ValueError("State tag edits changed frame scripts")
    return output


def target_part(parts, edit):
    return _frame(parts, edit, edit["frame"])[-1]
