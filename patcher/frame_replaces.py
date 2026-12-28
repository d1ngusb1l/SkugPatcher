"""Replace one frame expression with several (patch key ``frameScriptReplaces``), and the ground tech preset.

Each edit selects a frame part like the other frame edits, gives the index of
the ``expression`` to replace, what it must currently be (``expected``) and the
``records`` that take its place, both as raw expressions
(frame_parts.serialize_raw_expressions). Applied after every other frame edit.
"""

import foit_structure
import frame_parts
import frame_scripts

SELECTOR = ("entityPath", "stateId", "state", "frame", "part")
KEYS = {*SELECTOR, "expression", "expected", "records"}
CONTINUES = 2
ASSIGN, MULTIPLY, MINIMUM = 1, 4, 12
UNDIZZY, SCRATCH = 38, 158


def _key(part):
    return tuple(tuple(x) for x in part["entityPath"]), *(part[k] for k in SELECTOR[1:])


def _contents(foit, parts):
    """Each part's identity and header, and the bytes of its expressions."""
    out = []
    for part in parts:
        records = []
        for index, expression in enumerate(part["expressions"]):
            start, end = frame_scripts.expression_bytes(foit, expression)
            raw = bytearray(foit[start:end])
            if bool(raw[3] & CONTINUES) != (index < len(part["expressions"]) - 1):
                raise ValueError("Frame script continuation flags are inconsistent")
            raw[3] &= ~CONTINUES & 0xFF
            records.append(bytes(raw))
        out.append((_key(part), part["header"], part["duration"], repr(part["condition"]), records))
    return out


def apply(reader, foit, art_size, edits):
    if not edits:
        return foit
    parts = frame_scripts.catalog(reader, foit, art_size)
    before = _contents(foit, parts)
    spans, wanted = {}, {}
    for edit in edits:
        if (not isinstance(edit, dict) or set(edit) != KEYS or type(edit["expression"]) is not int
                or not isinstance(edit["records"], list) or not edit["records"]):
            raise ValueError("Invalid frame script replacement")
        found = [i for i, part in enumerate(parts) if _key(part) == _key(edit)]
        if len(found) != 1:
            raise ValueError(f"{edit['state']}: frame selector matched {len(found)} parts")
        expressions = parts[found[0]]["expressions"]
        if not 0 <= edit["expression"] < len(expressions):
            raise ValueError(f"{edit['state']}: frame expression is missing")
        place = found[0], edit["expression"]
        if place in wanted:
            raise ValueError(f"{edit['state']}: two replacements target the same expression")
        if before[place[0]][4][place[1]] != frame_parts.serialize_raw_expressions([edit["expected"]]):
            raise ValueError(f"{edit['state']}: the frame expression is not the expected one")
        singles = [frame_parts.serialize_raw_expressions([record]) for record in edit["records"]]
        start, end = frame_scripts.expression_bytes(foit, expressions[edit["expression"]])
        last = foit[start + 3] & CONTINUES
        flags = [CONTINUES] * (len(singles) - 1) + [last]
        spans[start, end] = b"".join(raw[:3] + bytes([raw[3] | flag]) + raw[4:] for raw, flag in zip(singles, flags))
        wanted[place] = singles

    tables, old_end = foit_structure.walk(reader, foit, art_size)
    output = bytearray(foit)
    grown = {end: len(raw) - (end - start) for (start, end), raw in spans.items()}
    for table in tables:
        for field in table["childOffsetFields"]:
            data = int.from_bytes(foit[field:field + 4], "little")
            moved = data + sum(size for end, size in grown.items() if data >= end)
            output[field:field + 4] = moved.to_bytes(4, "little")
    for (start, end), raw in sorted(spans.items(), reverse=True):
        output[start:end] = raw
    output = bytes(output)

    # Verify: the same states, hits and frames apart from exactly these expressions.
    import hit_prepends
    new_tables, new_end = foit_structure.walk(reader, output, art_size)
    if new_end != old_end + sum(grown.values()) or len(output) != len(foit) + sum(grown.values()):
        raise ValueError("Edited FOIT no longer parses to its end")
    foit_structure._same_states(foit, output, tables, new_tables)
    expected = [(*head, [raw for j, old in enumerate(records) for raw in wanted.get((i, j), [old])])
                for i, (*head, records) in enumerate(before)]
    if _contents(output, frame_scripts.catalog(reader, output, art_size)) != expected:
        raise ValueError("A frame other than the selected ones changed")
    if hit_prepends._contents(reader, output, art_size) != hit_prepends._contents(reader, foit, art_size):
        raise ValueError("A hit changed")
    return output


def compile_tech_negative_undizzy(asset, preset):
    """Ground techs halve undizzy only above 0: undizzy = min(undizzy, undizzy / 2)."""
    from compile_preset import PresetError, bits

    halve = {"opcode": MULTIPLY, "left": [1, UNDIZZY], "right": [0, bits(0.5)], "destination": [1, UNDIZZY]}
    records = [{**halve, "destination": [1, SCRATCH]},
               {"opcode": MINIMUM, "left": [1, UNDIZZY], "right": [1, SCRATCH], "destination": [1, UNDIZZY]}]
    edits = []
    for part in asset.parts:
        for index, e in enumerate(part["expressions"]):
            if e["comparison"] or e["opcode"] != MULTIPLY or e["destination"] != (1, UNDIZZY):
                continue
            if (e["left"], e["right"]) != ((1, UNDIZZY), (0, bits(0.5))) or part["entityPath"]:
                raise PresetError(f"{part['state']}: unexpected undizzy scaling")
            # The scratch variable must be one the stock script clears right after.
            after = part["expressions"][index + 1:index + 2]
            if not after or (after[0]["opcode"], after[0]["left"], after[0]["destination"]) != (
                    ASSIGN, (0, 0), (1, SCRATCH)):
                raise PresetError(f"{part['state']}: the scratch variable is not free")
            edits.append({"entityPath": [], **{k: part[k] for k in SELECTOR[1:]}, "expression": index,
                          "expected": halve, "records": records})
    if sorted(e["state"] for e in edits) != sorted(preset["states"]):
        raise PresetError(f"unexpected ground tech states: {[e['state'] for e in edits]}")
    return {"edits": [], "frameScriptReplaces": edits}
