"""Transition deletes and composed transition inserts (size-changing edits).

Both kinds address transitions by their position in the *stock* FOIT
(``stockIndex``), so they can run after other presets' ``transitionInserts``
have shifted the lists. At apply time a stock record is found in the current
list as the same occurrence of identical bytes (the k-th copy before the
stock position stays the k-th copy).

``transitionDeletes``::

    {"entityPath": [], "state": "Stand", "stateId": 21, "stockIndex": 16,
     "target": "s.SuperToss_FriendlyFire", "targetId": 230}

``transitionComposeInserts`` build a new record from parts of existing ones
in the same table and insert it before the current position of stock record
``beforeStockIndex`` (null appends)::

    {"entityPath": [], "state": "Stand", "stateId": 21, "beforeStockIndex": 36,
     "target": "s.SuperToss", "targetId": 229,
     "input": {"stateId": 21, "state": "Stand", "transition": 110, "targetId": 161},
     "tests": {"stateId": 21, "state": "Stand", "transition": 32, "targetId": 229, "step": 0},
     "testsStep": 1,
     "dropTests": [{"index": 1, "opcode": 19, "variable": 66}],
     "buttons": [{"step": 1, "button": 3, "expected": 2, "value": 10}]}

The input record gives window, buffer, flags, the steps' directions, hold
times, flags and buttons. ``tests`` (optional) replaces the test expression
list of step ``testsStep`` with that of another record's step, minus the
``dropTests`` (index in the copied list, checked by opcode and left variable).
``buttons`` rewrites single button bytes (checked against ``expected``).
With ``tests`` null, optional ``rawTests`` writes step ``testsStep``'s tests
out in full instead.
"""

import foit_structure

DELETE_KEYS = {"entityPath", "state", "stateId", "stockIndex", "target", "targetId"}
COMPOSE_KEYS = {"entityPath", "state", "stateId", "beforeStockIndex", "target", "targetId", "input", "tests",
                "testsStep", "dropTests", "buttons"}


def parse_condition(reader, foit, start):
    """Split a condition record at ``start`` into raw fields."""
    c = reader.Cursor(foit, start)
    head = bytes(c.take(6))
    flags = c.num(1)
    count = int.from_bytes(head[4:6], "little")
    steps = []
    for _ in range(count + (1 if flags & 2 else 0)):
        directions = bytes(c.take(3))
        hold = bytes(c.take(2))
        step_flags = c.num(1)
        tests = b""
        if step_flags & 2:
            begin = c.pos
            reader.skip_expression(c)
            tests = bytes(foit[begin:c.pos])
        buttons = bytearray(c.take(15))
        steps.append({"directions": directions, "hold": hold, "flags": step_flags, "tests": tests,
                      "buttons": buttons})
    return {"head": head, "flags": flags, "steps": steps, "end": c.pos}


def serialize_condition(condition):
    out = bytearray(condition["head"])
    out.append(condition["flags"])
    for step in condition["steps"]:
        out += step["directions"] + step["hold"]
        flags = (step["flags"] | 2) if step["tests"] else (step["flags"] & ~2 & 0xFF)
        out.append(flags)
        out += step["tests"]
        out += bytes(step["buttons"])
    return bytes(out)


def split_expressions(raw):
    """Split a raw expression list into records (continuation bits cleared)."""
    records, pos = [], 0
    while pos < len(raw):
        kinds = raw[pos:pos + 3]
        length = 5 + sum(1 if kind & 1 else 4 for kind in kinds)
        record = bytearray(raw[pos:pos + length])
        more = bool(record[3] & 2)
        record[3] &= ~2 & 0xFF
        records.append(bytes(record))
        pos += length
        if not more:
            break
    if pos != len(raw):
        raise ValueError("Malformed expression list")
    return records


def join_expressions(records):
    out = bytearray()
    for index, record in enumerate(records):
        record = bytearray(record)
        if index < len(records) - 1:
            record[3] |= 2
        out += record
    return bytes(out)


def _left(record):
    kind = record[0]
    value = record[5] if kind & 1 else int.from_bytes(record[5:9], "little")
    return kind, value


def _table(tables, entity_path):
    path = tuple(tuple(item) for item in entity_path)
    table = next((t for t in tables if t["entityPath"] == path), None)
    if table is None:
        raise ValueError("Unknown entity for a transition edit")
    return table


def _state(table, state_id, name):
    if not 0 <= state_id < len(table["states"]) or table["states"][state_id]["name"] != name:
        raise ValueError(f"State {state_id} is not {name}")
    return table["states"][state_id]


def _records(foit, state):
    return [bytes(foit[e["start"]:e["end"]]) for e in state["transitions"]]


def _locate(stock, current, stock_index):
    record = stock[stock_index]
    occurrence = stock[:stock_index].count(record)
    hits = [i for i, item in enumerate(current) if item == record]
    if len(hits) <= occurrence:
        raise ValueError("Stock transition is no longer in the list")
    return hits[occurrence]


def _source_record(foit, table, ref):
    state = _state(table, ref["stateId"], ref["state"])
    if not 0 <= ref["transition"] < len(state["transitions"]):
        raise ValueError(f"{ref['state']}: transition {ref['transition']} is missing")
    edge = state["transitions"][ref["transition"]]
    if edge["target"] != ref["targetId"]:
        raise ValueError(f"{ref['state']} transition {ref['transition']} has another target")
    return edge


def compose_record(reader, stock, stock_tables, edit):
    """Build the composed transition record from the stock FOIT."""
    if not isinstance(edit, dict) or set(edit) - {"testValues", "rawTests"} != COMPOSE_KEYS:
        raise ValueError("Invalid composed transition insert")
    table = _table(stock_tables, edit["entityPath"])
    names = [s["name"] for s in table["states"]]
    if not 0 <= edit["targetId"] < len(names) or names[edit["targetId"]] != edit["target"]:
        raise ValueError("Composed transition target does not match")
    source = _source_record(stock, table, edit["input"])
    condition = parse_condition(reader, stock, source["start"] + 2)
    if edit["tests"] is not None:
        tests_edge = _source_record(stock, table, edit["tests"])
        tests_condition = parse_condition(reader, stock, tests_edge["start"] + 2)
        step = edit["tests"]["step"]
        if not 0 <= step < len(tests_condition["steps"]):
            raise ValueError("Tests source step is missing")
        records = split_expressions(tests_condition["steps"][step]["tests"])
        drop = sorted(edit["dropTests"], key=lambda item: item["index"], reverse=True)
        for item in drop:
            if not 0 <= item["index"] < len(records):
                raise ValueError("Dropped test is missing")
            record = records[item["index"]]
            if record[4] != item["opcode"] or not record[3] & 1 or _left(record) != (1, item["variable"]):
                raise ValueError("Dropped test is not the expected comparison")
            del records[item["index"]]
        # Optional "testValues": change the compared value of a kept test (indexes after the drops).
        for item in edit.get("testValues", []):
            if not 0 <= item["index"] < len(records):
                raise ValueError("Valued test is missing")
            record = bytearray(records[item["index"]])
            at = 5 + (1 if record[0] & 1 else 4) + (1 if record[1] & 1 else 4)
            if (record[4] != item["opcode"] or not record[3] & 1 or _left(bytes(record)) != (1, item["variable"])
                    or record[2] & 1 or int.from_bytes(record[at:at + 4], "little") != item["expectedBits"]):
                raise ValueError("Valued test is not the expected comparison")
            record[at:at + 4] = item["valueBits"].to_bytes(4, "little")
            records[item["index"]] = bytes(record)
        target_step = edit["testsStep"]
        if not 0 <= target_step < len(condition["steps"]):
            raise ValueError("Tests step is missing from the input record")
        condition["steps"][target_step]["tests"] = join_expressions(records)
    elif "rawTests" in edit:
        # Optional "rawTests" (with a null tests source): the step's tests written out in
        # full, as frame_parts.serialize_raw_expressions comparison records.
        import frame_parts
        target_step = edit["testsStep"]
        if (edit["dropTests"] or type(target_step) is not int or not 0 <= target_step < len(condition["steps"])
                or not isinstance(edit["rawTests"], list) or not edit["rawTests"]):
            raise ValueError("rawTests need testsStep, at least one test and no dropTests")
        condition["steps"][target_step]["tests"] = frame_parts.serialize_raw_expressions(edit["rawTests"],
                                                                                          comparison=True)
    elif edit["dropTests"] or edit["testsStep"] is not None:
        raise ValueError("dropTests and testsStep need a tests source")
    for item in edit["buttons"]:
        steps = condition["steps"]
        if not 0 <= item["step"] < len(steps) or not 0 <= item["button"] < 15:
            raise ValueError("Button edit is out of range")
        buttons = steps[item["step"]]["buttons"]
        if buttons[item["button"]] != item["expected"] or not 0 <= item["value"] <= 255:
            raise ValueError("Button edit does not match the stock byte")
        buttons[item["button"]] = item["value"]
    return edit["targetId"].to_bytes(2, "little") + serialize_condition(condition)


def apply_all(reader, stock, foit, art_size, deletes, composes):
    """Apply every delete and composed insert in one pass, then verify once.

    Positions are resolved against the list each state has before this pass:
    deleted stock records are removed, and composed records go before the
    current copy of their ``beforeStockIndex`` record (in patch order), or
    at the end.
    """
    if not deletes and not composes:
        return foit
    stock_tables, _ = foit_structure.walk(reader, stock, art_size)
    tables, _ = foit_structure.walk(reader, foit, art_size)
    plans = {}

    def plan(edit):
        key = (tuple(tuple(item) for item in edit["entityPath"]), edit["stateId"])
        if key not in plans:
            stock_state = _state(_table(stock_tables, edit["entityPath"]), edit["stateId"], edit["state"])
            state = _state(_table(tables, edit["entityPath"]), edit["stateId"], edit["state"])
            plans[key] = {"stock": _records(stock, stock_state), "stockState": stock_state, "state": state,
                          "current": _records(foit, state), "delete": set(), "insert": {}}
        return plans[key]

    for edit in deletes:
        if not isinstance(edit, dict) or set(edit) != DELETE_KEYS:
            raise ValueError("Invalid transition delete")
        item = plan(edit)
        index = edit["stockIndex"]
        names = [s["name"] for s in _table(stock_tables, edit["entityPath"])["states"]]
        if (type(index) is not int or not 0 <= index < len(item["stock"])
                or item["stockState"]["transitions"][index]["target"] != edit["targetId"]
                or names[edit["targetId"]] != edit["target"]):
            raise ValueError(f"{edit['state']}: deleted transition {index} is missing or has another target")
        position = _locate(item["stock"], item["current"], index)
        if position in item["delete"]:
            raise ValueError("Duplicate transition delete")
        item["delete"].add(position)
    for edit in composes:
        if not isinstance(edit, dict) or set(edit) - {"testValues", "rawTests"} != COMPOSE_KEYS:
            raise ValueError("Invalid composed transition insert")
        item = plan(edit)
        record = compose_record(reader, stock, stock_tables, edit)
        before = edit["beforeStockIndex"]
        anchor = None if before is None else _locate(item["stock"], item["current"], before)
        if anchor is not None and anchor in item["delete"]:
            raise ValueError("A composed insert is anchored on a deleted transition")
        item["insert"].setdefault(anchor, []).append(record)
    regions = []
    expected = {}
    for key, item in plans.items():
        new = []
        for index, record in enumerate(item["current"]):
            new += item["insert"].get(index, [])
            if index not in item["delete"]:
                new.append(record)
        new += item["insert"].get(None, [])
        edges = item["state"]["transitions"]
        if not edges:
            raise ValueError("Editing a state without transitions is not supported")
        regions.append((edges[0]["start"], edges[-1]["end"], b"".join(new), item["state"]["countOffset"], len(new)))
        expected[key] = new
    regions.sort()
    output = bytearray()
    cursor = 0
    shifts = []
    for begin, end, blob, count_offset, count in regions:
        if begin < cursor or not cursor <= count_offset < begin:
            raise ValueError("Overlapping transition edits")
        chunk = bytearray(foit[cursor:begin])
        chunk[count_offset - cursor:count_offset - cursor + 2] = count.to_bytes(2, "little")
        output += chunk + blob
        shifts.append((begin, end, len(blob) - (end - begin)))
        cursor = end
    output += foit[cursor:]

    def moved(position):
        delta = 0
        for begin, end, change in shifts:
            if position >= end:
                delta += change
            elif position > begin:
                raise ValueError("A child offset points inside a transition list")
        return position + delta

    for table in tables:
        for field in table["childOffsetFields"]:
            value = int.from_bytes(foit[field:field + 4], "little")
            where = moved(field)
            output[where:where + 4] = moved(value).to_bytes(4, "little")
    output = bytes(output)
    verify(reader, foit, output, art_size, expected)
    return output


def verify(reader, before, after, art_size, expected):
    """Re-walk both FOITs: listed states have exactly the expected lists, nothing else changed."""
    old, old_end = foit_structure.walk(reader, before, art_size)
    new, new_end = foit_structure.walk(reader, after, art_size)
    if new_end != len(after) and old_end == len(before):
        raise ValueError("Edited FOIT no longer parses to its end")
    if len(old) != len(new):
        raise ValueError("Entity count changed")
    for a, b in zip(old, new):
        if a["entityPath"] != b["entityPath"] or [s["name"] for s in a["states"]] != [s["name"] for s in b["states"]]:
            raise ValueError("Entity layout changed")
        for sa, sb in zip(a["states"], b["states"]):
            ra, rb = _records(before, sa), _records(after, sb)
            if before[sa["countOffset"] + 2:sa["countOffset"] + 4] != after[sb["countOffset"] + 2:sb["countOffset"] + 4]:
                raise ValueError(f"Next state changed in {sa['name']}")
            want = expected.get((a["entityPath"], sa["stateId"]), ra)
            if rb != want:
                raise ValueError(f"Unexpected transition list in {sa['name']}")
    import frame_scripts

    def strip(p):
        return (p["entityPath"], p["stateId"], p["frame"], p["part"], p["header"], p["duration"], p["condition"],
                [{k: v for k, v in e.items() if k != "leftOffset"} for e in p["expressions"]])

    if ([strip(p) for p in frame_scripts.catalog(reader, before, art_size)]
            != [strip(p) for p in frame_scripts.catalog(reader, after, art_size)]):
        raise ValueError("Frame data changed during a transition edit")
    return True


TEST_EDIT_KEYS = {"entityPath", "state", "stateId", "stockIndex", "target", "targetId", "step", "index", "opcode",
                  "kind", "variable", "value"}


def compared(record):
    """(left operand, compared operand) of one test record."""
    pos, operands = 5, []
    for kind in record[:3]:
        size = 1 if kind & 1 else 4
        operands.append((kind, int.from_bytes(record[pos:pos + size], "little")))
        pos += size
    return operands[0], operands[2]


def apply_test_edits(reader, stock, foit, art_size, edits):
    """Retarget one-byte variable operands of transition tests in place.

    ``transitionTestEdits`` name a stock transition (stockIndex, target), a
    condition step, the test's index in that step's expression list and its
    opcode and left operand (kind, variable). The kind must be odd (a one-byte
    operand), so the record keeps its size; ``value`` replaces the variable.
    With ``expectedBits`` and ``valueBits`` the constant it is compared with
    changes too. Only those bytes may differ afterwards.
    """
    if not edits:
        return foit
    stock_tables, _ = foit_structure.walk(reader, stock, art_size)
    tables, _ = foit_structure.walk(reader, foit, art_size)
    output = bytearray(foit)
    touched = set()
    for edit in edits:
        constant = {"expectedBits", "valueBits"} & set(edit) if isinstance(edit, dict) else set()
        if not isinstance(edit, dict) or len(constant) == 1 or set(edit) - constant != TEST_EDIT_KEYS or any(
                type(edit[key]) is not int or not 0 <= edit[key] <= 0xFFFFFFFF for key in constant) or any(
                type(edit[key]) is not int or edit[key] < 0
                for key in ("stateId", "stockIndex", "targetId", "step", "index", "opcode", "kind", "variable",
                            "value")):
            raise ValueError("Invalid transition test edit")
        if not edit["kind"] & 1 or not 0 <= edit["value"] <= 255:
            raise ValueError("Transition test edits need a one-byte operand")
        stock_state = _state(_table(stock_tables, edit["entityPath"]), edit["stateId"], edit["state"])
        state = _state(_table(tables, edit["entityPath"]), edit["stateId"], edit["state"])
        index = _locate(_records(stock, stock_state), _records(foit, state), edit["stockIndex"])
        transition = state["transitions"][index]
        if transition["target"] != edit["targetId"]:
            raise ValueError("Transition test edit target differs")
        c = reader.Cursor(foit, transition["start"] + 2)
        head = bytes(c.take(6))
        flags = c.num(1)
        count = int.from_bytes(head[4:6], "little") + (1 if flags & 2 else 0)
        found = None
        for step in range(count):
            c.take(5)
            step_flags = c.num(1)
            if step_flags & 2:
                begin = c.pos
                reader.skip_expression(c)
                if step == edit["step"]:
                    records = split_expressions(bytes(foit[begin:c.pos]))
                    if edit["index"] >= len(records):
                        raise ValueError("Transition test edit index is out of range")
                    record = records[edit["index"]]
                    if (record[4] != edit["opcode"] or not record[3] & 1
                            or _left(record) != (edit["kind"], edit["variable"])):
                        raise ValueError("Transition test is not the expected comparison")
                    found = begin + sum(len(r) for r in records[:edit["index"]]) + 5
                    if constant:
                        if compared(record)[1] != (0, edit["expectedBits"]):
                            raise ValueError("Transition test does not compare with the expected constant")
                        number = found - 5 + len(record) - 4
            c.take(15)
        if found is None or found in touched:
            raise ValueError("Transition test edit did not resolve")
        touched.add(found)
        output[found] = edit["value"]
        if constant:
            output[number:number + 4] = edit["valueBits"].to_bytes(4, "little")
            touched.update(range(number, number + 4))
    output = bytes(output)
    # Verify: same structure, and only the retargeted bytes changed.
    new_tables, end = foit_structure.walk(reader, output, art_size)
    if end != len(output) or len(new_tables) != len(tables):
        raise ValueError("Test-edited FOIT no longer parses")
    if [i for i in range(len(foit)) if foit[i] != output[i]] != sorted(
            i for i in touched if foit[i] != output[i]):
        raise ValueError("Unexpected bytes changed by transition test edits")
    return output
