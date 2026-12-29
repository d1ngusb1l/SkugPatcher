"""Locate and rewrite constants in animation-frame scripts (movement edits).

Frame scripts are the expression lists at the start of each animation frame
part. They hold movement writes such as vertical velocity (variable 159) and
scripted position steps (variable 161). The walk mirrors the palette reader's
``read_move_table`` and ``read_animation_ticks`` serialization and records the
byte offset of every operand, so a patch can replace one existing constant in
place. Nothing is inserted and no opcode or variable changes.

Patch entries (``frameScriptEdits``) select a part by ``entityPath``,
``stateId``, ``state``, ``frame`` (null for the state's conditional tick
handler, "entry" for the state entry script) and ``part``, then the zero-based ``expression``, its ``opcode``,
``destination`` variable, the constant ``operand`` ("left" or "right"),
``expectedBits`` and ``valueBits`` (IEEE-754 single bits).

Duration entries (``frameDurationEdits``) use the same part selector plus
``expected`` and ``value``: the part's u16 tick count. A part whose header
lacks bit 0 of its first byte stores no field and lasts one tick; for that
case ``expected`` must be 1 and the field is inserted by
``foit_structure.insert_frame_duration`` (a size-changing edit). A part that
already stores the field is rewritten in place.

Expression inserts (``frameExpressionInserts``) put a copy of one existing
expression from the same state (``sourceFrame``, ``sourcePart``,
``sourceExpression``) at position ``index`` of a part's list, checked by
``opcode`` and ``destination``. With ``operand`` "left"/"right" that
constant must equal ``expectedBits`` and is replaced by ``valueBits``; with
``operand`` null the record is copied verbatim. ``foit_structure.insert_frame_expression``
applies it (a size-changing edit). An insert may instead carry ``raw``, one
new record as a frame_parts.serialize_raw_expressions spec, in place of the
source fields.
"""

import math
import struct

EXPRESSION_INSERT_KEYS = {"entityPath", "stateId", "state", "frame", "part", "index", "sourceFrame", "sourcePart",
                          "sourceExpression", "opcode", "destination", "operand", "expectedBits",
                          "valueBits"}
RAW_INSERT_KEYS = {"entityPath", "stateId", "state", "frame", "part", "index", "raw"}
DURATION_EDIT_KEYS = {"entityPath", "stateId", "state", "frame", "part", "expected", "value"}
FRAME_EDIT_KEYS = {"entityPath", "stateId", "state", "frame", "part", "expression", "opcode",
                   "destination", "operand", "expectedBits", "valueBits"}
CHILD_MAGIC = 0x4E535256
CHILD_VERSION = 9


def _operand_offsets(expression):
    left = expression["leftOffset"]
    right = left + (1 if expression["left"][0] & 1 else 4)
    return {"left": left, "right": right}


def _ticks(reader, c, frame, sink):
    part = 0
    condition = None
    while True:
        header = c.pos
        first = c.num(1)
        second = c.num(1)
        third = c.num(1)
        expressions = reader.read_expression(c, True) if third & 128 else []
        duration_point = c.pos
        duration = c.num(2) if first & 1 else 1
        if third & 64:
            c.take(1)
        sink.append({"frame": frame, "part": part, "expressions": expressions,
                     "headerOffset": header, "header": (first, second, third),
                     "durationPoint": duration_point, "hasDuration": bool(first & 1),
                     "duration": duration, "condition": condition})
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
        if not c.num(1):
            return
        condition = reader.skip_condition(c, True, True)
        part += 1


def _table(reader, c, namespace, catalog, include_entry):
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
        transitions = c.num(2)
        c.num(2)
        frames = c.num(2)
        parts = []
        for frame in range(frames):
            c.take(6)
            _ticks(reader, c, frame, parts)
        if c.num(1):
            condition, first = reader.skip_condition(c, True, True), len(parts)
            _ticks(reader, c, None, parts)
            parts[first]["tickCondition"] = condition
        if c.num(1):
            if include_entry:
                parts.append({"frame": "entry", "part": 0, "expressions": reader.read_expression(c, True)})
            else:
                reader.skip_expression(c)
        for _ in range(transitions):
            c.num(2)
            reader.skip_condition(c)
        states.append((state_id, parts))
    c.take(4)
    if c.num(1):
        c.take(2)
    c.take(18)
    children = c.num(4)
    for index in range(children):
        data = c.num(4)
        if c.num(4) != CHILD_MAGIC or c.num(4) != CHILD_VERSION or data < c.pos:
            raise ValueError("Invalid FOIT child header")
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
        _table(reader, c, (*namespace, (index, name)), catalog, include_entry)
    for state_id, parts in states:
        name = c.take(c.num(1)).decode("utf-8")
        for item in parts:
            catalog.append({"entityPath": namespace, "stateId": state_id, "state": name, **item})


def catalog(reader, foit, art_size):
    return _catalog(reader, foit, art_size, False)


def catalog_with_entries(reader, foit, art_size):
    """Include entry scripts for constant edits only, separate from cached animation parts."""
    return _catalog(reader, foit, art_size, True)


def _catalog(reader, foit, art_size, include_entry):
    """Every frame part of every state, with operand offsets, in file order."""
    _, offset = reader.frame_table(foit, art_size)
    parts = []
    _table(reader, reader.Cursor(foit, offset), (), parts, include_entry)
    return parts


def _float(bits):
    return struct.unpack("<f", bits.to_bytes(4, "little"))[0]


def resolve(parts, edit):
    if not isinstance(edit, dict) or set(edit) - {"destinationKind", "operandKind"} != FRAME_EDIT_KEYS:
        raise ValueError("Invalid frame script edit")
    # Optional operandKind (default 0); 36 (0x24) is the other constant kind the reader treats as a float.
    operand_kind = edit.get("operandKind", 0)
    if operand_kind not in (0, 36):
        raise ValueError("Unsupported frame script operand kind")
    # Optional destinationKind (default 1, a fighter variable); 25 is the shared meter slot (k25:66); 65 is the
    # opponent (a throw writing r65.93 on release); 129 is the character an effect is attached to.
    kind = edit.get("destinationKind", 1)
    if kind not in (1, 25, 65, 129):
        raise ValueError("Unsupported frame script destination kind")
    if edit["operand"] not in ("left", "right") or any(
            type(edit[key]) is not int or not 0 <= edit[key] <= limit for key, limit in (
                ("stateId", 65535), ("part", 65535), ("expression", 65535), ("opcode", 255),
                ("destination", 255), ("expectedBits", 0xFFFFFFFF), ("valueBits", 0xFFFFFFFF))):
        raise ValueError("Invalid frame script selector or bits")
    if edit["frame"] not in (None, "entry") and (type(edit["frame"]) is not int or edit["frame"] < 0):
        raise ValueError("Frame must be a nonnegative integer, null or entry")
    path = tuple(tuple(item) for item in edit["entityPath"])
    matches = [item for item in parts if item["entityPath"] == path and all(
        item[key] == edit[key] for key in ("stateId", "state", "frame", "part"))]
    if len(matches) != 1:
        raise ValueError(f"Frame script selector is missing or ambiguous: {edit['state']}")
    expressions = matches[0]["expressions"]
    if edit["expression"] >= len(expressions):
        raise ValueError("Frame script expression is missing")
    expression = expressions[edit["expression"]]
    if (expression["opcode"] != edit["opcode"] or expression["comparison"]
            or expression["destination"] != (kind, edit["destination"])
            or expression[edit["operand"]] != (operand_kind, edit["expectedBits"])):
        raise ValueError(f"Frame script expression is not the expected constant: {edit['state']}")
    value = edit["valueBits"].to_bytes(4, "little")
    if not math.isfinite(_float(edit["valueBits"])):
        raise ValueError("Frame script value must be finite")
    return _operand_offsets(expression)[edit["operand"]], value


def _select(parts, edit, kind):
    if any(type(edit[key]) is not int or not 0 <= edit[key] <= 65535 for key in ("stateId", "part")):
        raise ValueError(f"Invalid {kind} selector")
    if edit["frame"] is not None and (type(edit["frame"]) is not int or edit["frame"] < 0):
        raise ValueError("Frame must be a nonnegative integer or null")
    if not isinstance(edit["entityPath"], list):
        raise ValueError("Invalid entity path")
    path = tuple(tuple(item) for item in edit["entityPath"])
    matches = [item for item in parts if item["entityPath"] == path and all(
        item[key] == edit[key] for key in ("stateId", "state", "frame", "part"))]
    if len(matches) != 1:
        raise ValueError(f"{kind} selector is missing or ambiguous: {edit['state']}")
    return matches[0]


def resolve_duration(parts, edit):
    """Return (part record, value) for a validated duration edit."""
    if not isinstance(edit, dict) or set(edit) != DURATION_EDIT_KEYS:
        raise ValueError("Invalid frame duration edit")
    if any(type(edit[key]) is not int or not 1 <= edit[key] <= 65535 for key in ("expected", "value")):
        raise ValueError("Frame durations must be integers 1-65535")
    part = _select(parts, edit, "Frame duration")
    if part["duration"] != edit["expected"]:
        raise ValueError(f"Unexpected original frame duration: {edit['state']} frame {edit['frame']}")
    return part, edit["value"]


def expression_bytes(foit, expression):
    """Raw bytes of one parsed expression (4 kind/flag bytes, opcode, operands)."""
    start = expression["leftOffset"] - 5
    kinds = foit[start:start + 3]
    end = expression["leftOffset"] + sum(1 if kind & 1 else 4 for kind in kinds)
    return start, end


def resolve_expression_insert(parts, foit, edit, check_constant=True, check_index=True):
    """Return (target part, record bytes) for a validated expression insert.

    ``index`` is the position in the target's list at the time the insert is
    applied (inserts run in patch order). ``operand`` "left" or "right"
    replaces that constant with ``valueBits``; ``operand`` null copies the
    record unchanged (``expectedBits`` and ``valueBits`` must then be null).
    The stager checks ``expectedBits`` against the unedited source; the
    size-changing pass runs after in-place edits and checks only the shape.
    The returned record has its continuation bit cleared.
    """
    if isinstance(edit, dict) and set(edit) == RAW_INSERT_KEYS:
        # A new record written out in full (frame_parts.serialize_raw_expressions spec).
        import frame_parts
        if type(edit["index"]) is not int or not 0 <= edit["index"] <= 65535:
            raise ValueError("Invalid frame expression insert index")
        target = _select(parts, edit, "Frame expression insert")
        if check_index and edit["index"] > len(target["expressions"]):
            raise ValueError("Frame expression insert index is out of range")
        record = bytearray(frame_parts.serialize_raw_expressions([edit["raw"]]))
        record[3] &= ~2 & 0xFF
        return target, bytes(record)
    if not isinstance(edit, dict) or set(edit) != EXPRESSION_INSERT_KEYS:
        raise ValueError("Invalid frame expression insert")
    copy = edit["operand"] is None
    if copy and (edit["expectedBits"] is not None or edit["valueBits"] is not None):
        raise ValueError("A verbatim expression copy takes no bits")
    if (not copy and edit["operand"] not in ("left", "right")) or any(
            type(edit[key]) is not int or not 0 <= edit[key] <= limit for key, limit in (
                ("index", 65535), ("sourcePart", 65535), ("sourceExpression", 65535), ("opcode", 255),
                ("destination", 255)) + (() if copy else (
                ("expectedBits", 0xFFFFFFFF), ("valueBits", 0xFFFFFFFF)))):
        raise ValueError("Invalid frame expression insert selector or bits")
    if not copy and not math.isfinite(_float(edit["valueBits"])):
        raise ValueError("Frame expression value must be finite")
    target = _select(parts, edit, "Frame expression insert")
    if check_index and edit["index"] > len(target["expressions"]):
        raise ValueError("Frame expression insert index is out of range")
    source = _select(parts, {**edit, "frame": edit["sourceFrame"], "part": edit["sourcePart"]},
                     "Frame expression source")
    if edit["sourceExpression"] >= len(source["expressions"]):
        raise ValueError("Frame expression source is missing")
    expression = source["expressions"][edit["sourceExpression"]]
    if (expression["opcode"] != edit["opcode"] or expression["comparison"]
            or expression["destination"] != (1, edit["destination"])
            or (not copy and (expression[edit["operand"]][0] != 0
                              or (check_constant and expression[edit["operand"]][1] != edit["expectedBits"])))):
        raise ValueError(f"Frame expression source is not the expected expression: {edit['state']}")
    start, end = expression_bytes(foit, expression)
    record = bytearray(foit[start:end])
    record[3] &= ~2 & 0xFF
    if not copy:
        operand = _operand_offsets(expression)[edit["operand"]] - start
        record[operand:operand + 4] = edit["valueBits"].to_bytes(4, "little")
    return target, bytes(record)
