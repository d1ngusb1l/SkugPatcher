"""Batched size-changing edits: one pass and one verification per edit kind.

The one-at-a-time paths (frame_parts.insert / build_insert,
foit_structure.insert_transition) re-walk the whole FOIT before and after
every record. These functions resolve every edit of a kind against a single
walk and catalog, apply them all at once from the end of the file backwards,
and verify the whole batch with one re-walk: everything outside the new
records must be unchanged and each new record must read back as expected.

The result is the same bytes the sequential path produces (stage_stun.py
falls back to it when a batch's preconditions do not hold, e.g. a copied
source that an earlier edit of the same batch changes). Same-frame appends
chain in order, as the sequential path does; transition indexes refer to each
list as earlier inserts of the batch leave it, as before.
"""

import foit_structure
import frame_parts
import frame_scripts


class Unbatchable(Exception):
    """The batch's preconditions do not hold; use the sequential path."""


def _splice(foit, tables, writes, inserts):
    """Apply in-place ``writes`` {offset: bytes} and ``inserts`` [(point, bytes)] in one pass.

    Child offset fields shift by the total length inserted at or before their
    value, as each sequential insert shifts the fields at or past its point.
    """
    output = bytearray(foit)
    for offset, value in writes.items():
        output[offset:offset + len(value)] = value
    points = sorted(inserts)
    for table in tables:
        for field in table["childOffsetFields"]:
            data = int.from_bytes(foit[field:field + 4], "little")
            shift = sum(len(record) for point, record in points if point <= data)
            if shift:
                output[field:field + 4] = (data + shift).to_bytes(4, "little")
    for point, record in reversed(points):
        output[point:point] = record
    return bytes(output)


def _part_key(part):
    return (part["entityPath"], part["stateId"], part["frame"])


def _apply_parts(reader, foit, art_size, edits, resolve, sources):
    """Shared pass for appended frame parts. ``resolve`` returns (point, tail, flag, record)."""
    parts = frame_scripts.catalog(reader, foit, art_size)
    tables, end = foit_structure.walk(reader, foit, art_size)
    if end != len(foit):
        raise Unbatchable("FOIT does not parse to its end")
    targets = {}
    resolved = []
    for edit in edits:
        point, tail, flag, record = resolve(reader, foit, parts, edit)
        key = (tuple(tuple(item) for item in edit["entityPath"]), edit["stateId"], edit["frame"])
        if any(source in targets for source in sources(edit)):
            raise Unbatchable("A copied source frame is also a target of the batch")
        targets.setdefault(key, []).append((point, tail, flag, record, edit))
        resolved.append(key)
    for edit in edits:
        if any(source in targets for source in sources(edit)):
            raise Unbatchable("A copied source frame is also a target of the batch")
    writes, inserts = {}, []
    for chain in targets.values():
        point, tail = chain[0][0], chain[0][1]
        if any(item[0] != point or item[1] != tail for item in chain):
            raise Unbatchable("Inconsistent chain")
        writes[tail] = bytes([chain[0][2]])
        joined = bytearray()
        for k, (_, _, flag, record, _) in enumerate(chain):
            if k:
                joined[-1] = flag   # the previous appended part now continues into this one
            joined += record
        inserts.append((point, bytes(joined)))
    if len({point for point, _ in inserts}) != len(inserts):
        raise Unbatchable("Two chains share an insertion point")
    output = _splice(foit, tables, writes, inserts)
    return output, parts, tables, targets


def _verify_parts(reader, before, after, art_size, parts, tables, targets, check_added):
    """One re-walk: same states, old parts unchanged in order, new parts after each target."""
    new_tables, new_end = foit_structure.walk(reader, after, art_size)
    if new_end != len(after):
        raise ValueError("Edited FOIT no longer parses to its end")
    foit_structure._same_states(before, after, tables, new_tables)
    new_parts = frame_scripts.catalog(reader, after, art_size)
    added = sum(len(chain) for chain in targets.values())
    if len(new_parts) != len(parts) + added:
        raise ValueError("Frame part count did not grow by the batch")
    expected, index = [], 0
    last = {}
    for i, part in enumerate(parts):
        last[_part_key(part)] = i
    plan = {}
    for key, chain in targets.items():
        if key not in last:
            raise ValueError("Batch target frame is missing")
        plan[last[key]] = chain
    out = 0
    for i, part in enumerate(parts):
        if frame_parts._plain(new_parts[out]) != frame_parts._plain(part):
            raise ValueError("Unexpected frame change outside the inserted parts")
        out += 1
        for item in plan.get(i, []):
            check_added(new_parts[out], item[4], parts)
            out += 1
    if out != len(new_parts):
        raise ValueError("Unexpected trailing frame parts")
    if len(after) != len(before) + sum(len(r) for c in targets.values() for *_, r, _ in c):
        raise ValueError("Batch changed the size unexpectedly")


def insert_parts(reader, foit, art_size, edits):
    """Batched framePartInserts (copied conditional parts)."""
    def sources(edit):
        # A copied part spans its condition up to its own continuation byte, which the
        # copy forces to 0; appending to its frame changes only that byte, so sources
        # may be batch targets too. A source the batch itself adds is not in the
        # batch-start catalog: resolve then fails and the sequential path takes over.
        return []

    def resolve(reader, foit, parts, edit):
        try:
            return frame_parts.resolve(reader, foit, parts, edit)
        except ValueError as error:
            raise Unbatchable(str(error))

    output, parts, tables, targets = _apply_parts(reader, foit, art_size, edits, resolve, sources)

    def check(added, edit, old_parts):
        source = frame_parts._frame(old_parts, edit, edit["sourceFrame"])[edit["sourcePart"]]
        expected, got = frame_parts._plain(source), frame_parts._plain(added)
        if got[:3] != expected[:3] or got[3] != edit["frame"] or got[4:] != expected[4:]:
            raise ValueError("Inserted frame part does not match its source")

    _verify_parts(reader, foit, output, art_size, parts, tables, targets, check)
    return output


def build_parts(reader, foit, art_size, edits):
    """Batched framePartBuildInserts (parts built from copied pieces)."""
    def sources(edit):
        # A built part copies a condition (from a part >= 1) and an expression; appending
        # parts to a frame changes only its last continuation byte, which neither copy
        # includes, so sources may be batch targets too.
        return []

    def resolve(reader, foit, parts, edit):
        return frame_parts.build_record(reader, foit, parts, edit)

    output, parts, tables, targets = _apply_parts(reader, foit, art_size, edits, resolve, sources)
    records = {id(item[4]): item[3] for chain in targets.values() for item in chain}

    def check(added, edit, old_parts):
        count = len(edit["rawExpressions"]) if edit.get("rawExpressions") else 1
        if added["frame"] != edit["frame"] or added["stateId"] != edit["stateId"] or len(added["expressions"]) != count:
            raise ValueError("Built frame part did not read back")
        if edit.get("duration") is not None and added["duration"] != edit["duration"]:
            raise ValueError("Built frame part duration did not read back")
        record = records[id(edit)]
        a, _ = frame_scripts.expression_bytes(output, added["expressions"][0])
        _, b = frame_scripts.expression_bytes(output, added["expressions"][-1])
        tail = len(frame_parts.build_tail(reader, foit, old_parts, edit))
        if output[a:b] != record[-(b - a) - tail:-tail]:
            raise ValueError("Built frame part bytes differ")

    _verify_parts(reader, foit, output, art_size, parts, tables, targets, check)
    return output


def insert_transitions(reader, foit, art_size, inserts):
    """Batched transitionInserts: each state's list rebuilt once, verified once."""
    tables, end = foit_structure.walk(reader, foit, art_size)
    if end != len(foit):
        raise Unbatchable("FOIT does not parse to its end")
    targets = {}
    for insert in inserts:
        key = (tuple(tuple(item) for item in insert["entityPath"]), insert["stateId"])
        targets.setdefault(key, []).append(insert)
    lists = {}
    for insert in inserts:
        table, state = foit_structure.find_state(tables, insert["entityPath"], insert["stateId"], insert["state"])
        _, source = foit_structure.find_state(tables, insert["entityPath"], insert["sourceStateId"],
                                              insert["sourceState"])
        source_key = (tuple(tuple(item) for item in insert["entityPath"]), insert["sourceStateId"])
        if source_key in targets:
            raise Unbatchable("A copied source state is also a target of the batch")
        if not 0 <= insert["sourceTransition"] < len(source["transitions"]):
            raise ValueError("Source transition is missing")
        edge = source["transitions"][insert["sourceTransition"]]
        names = [item["name"] for item in table["states"]]
        if edge["target"] != insert["targetId"] or names[edge["target"]] != insert["target"]:
            raise ValueError("Source transition does not lead to the expected target")
        key = (tuple(tuple(item) for item in insert["entityPath"]), insert["stateId"])
        if key not in lists:
            if not state["transitions"]:
                raise ValueError("Inserting into a state without transitions is not supported")
            lists[key] = (state, [(True, bytes(foit[e["start"]:e["end"]])) for e in state["transitions"]])
        records = lists[key][1]
        if len(records) >= 0xFFFF or not 0 <= insert["index"] <= len(records):
            raise ValueError("Transition insert index is out of range")
        records.insert(insert["index"], (False, bytes(foit[edge["start"]:edge["end"]])))
    writes, spliced = {}, []
    fields = [f for t in tables for f in t["childOffsetFields"]]
    for state, records in lists.values():
        start, stop = state["transitions"][0]["start"], state["transitions"][-1]["end"]
        if any(e["start"] != prev["end"] for prev, e in zip(state["transitions"], state["transitions"][1:])):
            raise Unbatchable("Transition records are not contiguous")
        for field in fields:
            if start < int.from_bytes(foit[field:field + 4], "little") < stop:
                raise Unbatchable("A child offset points inside a rebuilt transition list")
        writes[state["countOffset"]] = len(records).to_bytes(2, "little")
        # Sequential inserts land at a record's start (or the list's end): a record
        # placed before the first original one is inserted at ``start``, the rest
        # after it; express each as an insert point in the original coordinates.
        originals = [e for e in state["transitions"]]
        o = 0
        pending = bytearray()
        for is_original, record in records:
            if is_original:
                spliced.append((originals[o]["start"], bytes(pending)))
                pending = bytearray()
                o += 1
            else:
                pending += record
        spliced.append((stop, bytes(pending)))
    spliced = [(point, record) for point, record in spliced if record]
    if len({point for point, _ in spliced}) != len(spliced):
        raise Unbatchable("Two rebuilt lists share an insertion point")
    output = _splice(foit, tables, writes, spliced)
    # Verify once: only the target states' lists changed, each to its expected list.
    new_tables, new_end = foit_structure.walk(reader, output, art_size)
    if new_end != len(output) or len(new_tables) != len(tables):
        raise ValueError("Edited FOIT no longer parses to its end")
    expected = {key: [record for _, record in records] for key, (_, records) in lists.items()}
    for a, b in zip(tables, new_tables):
        if a["entityPath"] != b["entityPath"] or len(a["states"]) != len(b["states"]):
            raise ValueError("Entity layout changed")
        for sa, sb in zip(a["states"], b["states"]):
            if sa["name"] != sb["name"]:
                raise ValueError("State names changed")
            before = [foit[e["start"]:e["end"]] for e in sa["transitions"]]
            after = [output[e["start"]:e["end"]] for e in sb["transitions"]]
            want = expected.get((a["entityPath"], sa["stateId"]), before)
            if after != want:
                raise ValueError(f"Unexpected transition change in {sa['name']}")
            if (foit[sa["countOffset"] + 2:sa["countOffset"] + 4]
                    != output[sb["countOffset"] + 2:sb["countOffset"] + 4]):
                raise ValueError(f"Next state changed in {sa['name']}")
    old_parts = frame_scripts.catalog(reader, foit, art_size)
    new_parts = frame_scripts.catalog(reader, output, art_size)
    if [frame_parts._plain(p) for p in old_parts] != [frame_parts._plain(p) for p in new_parts]:
        raise ValueError("Frame scripts changed by transition inserts")
    return output
