"""Prepend new expressions to hit scripts (patch key ``hitScriptPrepends``), and the snapback preset.

Each edit names a hit by the stager's hit selector plus a script ``slot`` and
carries ``records``: raw expressions as in frame_parts.serialize_raw_expressions.
They are applied after every other edit, so stock expression indexes used by
``scriptEdits`` stay valid. ``"end": true`` puts the records after the script's
last expression instead, for writes the stock script would overwrite.
"""

import foit_structure
import frame_parts

SELECTOR = ("entityPath", "stateId", "state", "frame", "part")
KEYS = {*SELECTOR, "slot", "records"}
CONTINUES = 2
ASSIGN, ADD, SET_IF, SET_UNLESS = 1, 2, 14, 15
BLOCKED, UNDIZZY, HIT_UNDIZZY, REACTION, SCRATCH = 7, 38, 87, 93, 158
SNAP_REACTIONS = (12, 13)


def hit_catalog(reader, foit, art_size):
    hits = []
    sprites, offset = reader.frame_table(foit, art_size)
    reader.read_move_table(reader.Cursor(foit, offset), len(foit), len(sprites), True, hit_catalog=hits)
    return hits


def _key(hit):
    return tuple(tuple(x) for x in hit["entityPath"]), hit["stateId"], hit["state"], hit["frame"], hit["part"]


def _scripts(hit):
    return (hit.get("hitScriptData") or {}).get("scripts", [])


def _record(foit, expression):
    """Bytes of one expression with the continuation bit cleared, and its start."""
    start = expression["leftOffset"] - 5
    end = expression["leftOffset"] + sum(1 if kind & 1 else 4 for kind in foit[start:start + 3])
    raw = bytearray(foit[start:end])
    raw[3] &= ~CONTINUES & 0xFF
    return bytes(raw), start


def _contents(reader, foit, art_size):
    """Every hit in order: its key, its bytes outside the scripts, and each script's records."""
    out = []
    for hit in hit_catalog(reader, foit, art_size):
        shell, position, scripts = [], hit["offset"], []
        for script in _scripts(hit):
            records = []
            for expression in script["expressions"]:
                raw, start = _record(foit, expression)
                shell.append(foit[position:start])
                position = start + len(raw)
                records.append(raw)
            flags = [bool(foit[e["leftOffset"] - 2] & CONTINUES) for e in script["expressions"]]
            if flags and flags != [True] * (len(flags) - 1) + [False]:
                raise ValueError("Hit script continuation flags are inconsistent")
            scripts.append((script["slot"], records))
        shell.append(foit[position:hit["offset"] + hit["size"]])
        out.append((_key(hit), b"".join(shell), scripts))
    return out


def apply(reader, foit, art_size, edits):
    if not edits:
        return foit
    hits = hit_catalog(reader, foit, art_size)
    points, wanted, links = {}, {}, {}
    for edit in edits:
        if not isinstance(edit, dict) or set(edit) - {"end"} != KEYS or type(edit.get("end", False)) is not bool or not isinstance(edit["records"], list) or not edit["records"]:
            raise ValueError("Invalid hit script prepend")
        found = [hit for hit in hits if _key(hit) == _key(edit)]
        if len(found) != 1:
            raise ValueError(f"{edit['state']}: hit selector matched {len(found)} hits")
        scripts = [s for s in _scripts(found[0]) if s["slot"] == edit["slot"]]
        if len(scripts) != 1 or not scripts[0]["expressions"]:
            raise ValueError(f"{edit['state']}: hit has no script in slot {edit['slot']}")
        end = edit.get("end", False)
        place = _key(edit), edit["slot"], end
        if place in wanted:
            raise ValueError(f"{edit['state']}: two prepends target the same script")
        singles = [frame_parts.serialize_raw_expressions([record]) for record in edit["records"]]
        chain = b"".join(raw[:3] + bytes([raw[3] | CONTINUES]) + raw[4:] for raw in singles)
        if end:
            last, start = _record(foit, scripts[0]["expressions"][-1])
            point = start + len(last)
            # The old last expression now continues and the new last one ends the script.
            links[start + 3] = foit[start + 3] | CONTINUES
            tail = len(chain) - len(singles[-1])
            chain = chain[:tail] + singles[-1]
        else:
            _, point = _record(foit, scripts[0]["expressions"][0])
        # One script can end where the next begins: its end records go before the next one's front.
        points.setdefault(point, [b"", b""])[0 if end else 1] = chain
        wanted[place] = singles

    points = {point: b"".join(chains) for point, chains in points.items()}
    tables, old_end = foit_structure.walk(reader, foit, art_size)
    output = bytearray(foit)
    for table in tables:
        for field in table["childOffsetFields"]:
            data = int.from_bytes(foit[field:field + 4], "little")
            moved = data + sum(len(raw) for point, raw in points.items() if data >= point)
            output[field:field + 4] = moved.to_bytes(4, "little")
    for position, flags in links.items():
        output[position] = flags
    for point in sorted(points, reverse=True):
        output[point:point] = points[point]
    output = bytes(output)

    # Verify: the same file apart from exactly these records at the ends of these scripts.
    added = sum(map(len, points.values()))
    new_tables, new_end = foit_structure.walk(reader, output, art_size)
    if new_end != old_end + added or len(output) != len(foit) + added:
        raise ValueError("Edited FOIT no longer parses to its end")
    foit_structure._same_states(foit, output, tables, new_tables)
    expected = [(key, shell, [(slot, wanted.get((key, slot, False), []) + records
                               + wanted.get((key, slot, True), [])) for slot, records in scripts])
                for key, shell, scripts in _contents(reader, foit, art_size)]
    if _contents(reader, output, art_size) != expected:
        raise ValueError("A hit other than the selected ones changed")
    return output


def compile_snapback_undizzy(asset, preset):
    """Every snapback that connects adds ``undizzy`` (negative removes) instead of its own hit's undizzy."""
    from compile_preset import PresetError, bits

    records = [
        {"opcode": ASSIGN, "left": [0, bits(preset["undizzy"])], "right": [0, 0], "destination": [1, SCRATCH]},
        {"opcode": SET_IF, "left": [0, 0], "right": [1, BLOCKED], "destination": [1, SCRATCH]},
        {"opcode": ADD, "left": [1, UNDIZZY], "right": [1, SCRATCH], "destination": [1, UNDIZZY]},
        {"opcode": SET_UNLESS, "left": [0, 0], "right": [1, BLOCKED], "destination": [1, HIT_UNDIZZY]},
    ]
    reactions = {bits(value) for value in SNAP_REACTIONS}
    places = {tuple(place) for place in preset["places"]}
    others = {tuple(hit) for hit in preset["otherFinalHits"].get(preset["character"], ())}
    edits, seen, found = [], {}, set()
    for hit in hit_catalog(asset.reader, asset.foit, asset.art_size):
        place = (hit["entityPath"][-1][1] if hit["entityPath"] else "", hit["state"])
        other = (hit["state"], hit["frame"], hit["part"])
        if not hit["entityPath"] and other in others:
            # A snapback's last hit that does not use the usual snap reactions.
            place, snaps = None, _scripts(hit)
            found.add(other)
        elif place not in places:
            continue
        else:
            snaps = [s for s in _scripts(hit) if any(
                not e["comparison"] and e["opcode"] == ASSIGN and e["destination"] == (1, REACTION)
                and e["left"][0] == 0 and e["left"][1] in reactions for e in s["expressions"])]
        if not snaps:
            continue
        if sorted(s["slot"] for s in snaps) != [0, 1]:
            raise PresetError(f"{hit['state']}: expected a snap for airborne and for grounded victims")
        for script in snaps:
            # The scratch variable must be one the stock script sets itself before any use.
            uses = [e for e in script["expressions"]
                    if (1, SCRATCH) in (e["left"], e["right"], e["destination"])]
            if not uses or uses[0]["opcode"] != ASSIGN or (1, SCRATCH) in (uses[0]["left"], uses[0]["right"]):
                raise PresetError(f"{hit['state']}: the scratch variable is not free")
            edits.append({"entityPath": [list(x) for x in hit["entityPath"]], "stateId": hit["stateId"],
                          "state": hit["state"], "frame": hit["frame"], "part": hit["part"],
                          "slot": script["slot"], "records": records})
        if place:
            seen[place] = seen.get(place, 0) + 1
    if seen.get(("", "SnapOut_ForReal")) != 2 or any(count != 2 for count in seen.values()) or found != others:
        raise PresetError(f"unexpected snapback hits: {seen} {found}")
    return {"edits": [], "hitScriptPrepends": edits}
