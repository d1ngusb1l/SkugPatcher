"""Preset kind ``frame-tweaks``: small in-place value changes, each checked against stock.

Lists, all optional:

* ``constants``: one constant in a frame script. ``entity`` names a child entity
  ("" or absent = the character), then ``state``, ``frame`` (null = the state's
  tick handler), ``part``, the expression's ``opcode`` and ``destination``
  variable, which ``operand`` holds the constant ("left" or "right"), ``stock``
  and ``value``. The pattern must match exactly once in that part.
* ``durations``: a frame part's tick count: ``state``, ``frame``, ``part``,
  ``stock``, ``value`` (``entity`` as above).
* ``variableDefaults``: a script variable's starting value (what opcode 8
  resets it to): ``variable``, ``stock``, ``value``.
* ``scaleConstants``: multiply a set of constants by ``factor`` in several
  frames of one state: ``entity``, ``state``, ``frames`` (list), ``part``,
  ``factor`` and ``match``, a list of ``opcode``, ``destination``, ``operand``,
  ``stock`` and ``count`` (how many such expressions each frame must hold).

A ``constants`` entry may give ``destinationKind`` (default 1, the entity's own
variable; 65 = the opponent, for a throw's release writes). ``frame`` "entry" is
the script that runs on every tick of the state.

* ``assigns``: a new line ``variable = value`` at the end of a frame part's
  script: ``state``, ``frame``, ``part``, ``variable``, ``value``. The part must
  not write that variable yet.
* ``exitTests``: the number a transition compares a variable with: ``state``,
  ``target``, ``variable``, ``opcode``, ``stock``, ``value``. Must match once.

* ``hits``: the same as in a ``hit-tweaks`` preset, for a change that needs both.

A child entity without a name is given by its index in ``child`` instead of ``entity``.
Each entry may carry a ``note`` for people; it is ignored.
"""

import struct

import compile_preset as cp
import foit_structure
import frame_scripts
import hit_tweaks
import transition_edits


def _bits(value):
    return struct.unpack("<I", struct.pack("<f", float(value)))[0]


def _path(asset, entry):
    entity = entry.get("entity")
    if "child" in entry:
        found = {p["entityPath"] for p in asset.parts if len(p["entityPath"]) == 1 and p["entityPath"][0][0] == entry["child"]}
        return cp.find_one(sorted(found), f"child {entry['child']}")
    if not entity:
        return ()
    found = {p["entityPath"] for p in asset.parts if p["entityPath"] and p["entityPath"][-1][1] == entity}
    return cp.find_one(sorted(found), f"entity {entity!r}")


def _part(asset, entry):
    path = _path(asset, entry)
    where = f"{entry.get('entity') or entry.get('child', '')} {entry['state']} f{entry['frame']} p{entry.get('part', 0)}".strip()
    parts = (frame_scripts.catalog_with_entries(asset.reader, asset.foit, asset.art_size)
             if entry["frame"] == "entry" else asset.parts)
    part = cp.find_one([p for p in parts if p["entityPath"] == path and p["state"] == entry["state"]
                        and p["frame"] == entry["frame"] and p["part"] == entry.get("part", 0)], where)
    return part, where


def _selector(part):
    return {"entityPath": [list(x) for x in part["entityPath"]], "stateId": part["stateId"], "state": part["state"],
            "frame": part["frame"], "part": part["part"]}


def _assigns(asset, entries):
    inserts = []
    for entry in entries:
        part, where = _part(asset, entry)
        variable = entry["variable"]
        if any(tuple(e["destination"]) == (1, variable) for e in part["expressions"] if not e["comparison"]):
            raise cp.PresetError(f"{where}: v{variable} is already written")
        same = sum(all(i[k] == v for k, v in _selector(part).items()) for i in inserts)
        inserts.append({**_selector(part), "index": len(part["expressions"]) + same,
                        "raw": {"opcode": 1, "left": cp._const(entry["value"]), "right": cp._const(0),
                                "destination": [1, variable]}})
    return inserts


def _exit_tests(asset, entries):
    edits = []
    tables, _ = foit_structure.walk(asset.reader, asset.foit, asset.art_size)
    for entry in entries:
        path = _path(asset, entry)
        states = cp.find_one([t for t in tables if t["entityPath"] == path], f"table {path}")["states"]
        where = f"{entry['state']} -> {entry['target']}"
        state = cp.find_one([s for s in states if s["name"] == entry["state"]], where)
        stock, found = _bits(entry["stock"]), []
        for i, edge in enumerate(state["transitions"]):
            if states[edge["target"]]["name"] != entry["target"]:
                continue
            steps = transition_edits.parse_condition(asset.reader, asset.foit, edge["start"] + 2)["steps"]
            for step, parsed in enumerate(steps):
                records = transition_edits.split_expressions(parsed["tests"]) if parsed["tests"] else []
                found += [(i, edge["target"], step, k) for k, record in enumerate(records)
                          if record[4] == entry["opcode"] and transition_edits.compared(record)
                          == ((1, entry["variable"]), (0, stock))]
        index, target, step, k = cp.find_one(found, f"{where}: v{entry['variable']} against {entry['stock']}")
        edits.append({"entityPath": [list(x) for x in path], "state": state["name"], "stateId": state["stateId"],
                      "stockIndex": index, "target": entry["target"], "targetId": target, "step": step, "index": k,
                      "opcode": entry["opcode"], "kind": 1, "variable": entry["variable"],
                      "value": entry["variable"], "expectedBits": stock, "valueBits": _bits(entry["value"])})
    return edits


def compile_frame_tweaks(asset, preset):
    scripts, durations, defaults = [], [], []
    for entry in preset.get("constants", []):
        part, where = _part(asset, entry)
        operand = entry["operand"]
        if operand not in ("left", "right"):
            raise cp.PresetError(f"{where}: operand must be left or right")
        stock = _bits(entry["stock"])
        found = cp.find_one([(i, e) for i, e in enumerate(part["expressions"])
                             if not e["comparison"] and e["opcode"] == entry["opcode"]
                             and tuple(e["destination"]) == (entry.get("destinationKind", 1), entry["destination"])
                             and tuple(e[operand]) == (0, stock)],
                            f"{where}: opcode {entry['opcode']} v{entry['destination']} {operand} {entry['stock']}")
        index, e = found
        edit = {**_selector(part), "expression": index, "opcode": e["opcode"],
                "destination": entry["destination"], "operand": operand,
                "expectedBits": stock, "valueBits": _bits(entry["value"])}
        if entry.get("destinationKind", 1) != 1:
            edit["destinationKind"] = entry["destinationKind"]
        scripts.append(edit)
    for group in preset.get("scaleConstants", []):
        factor = group["factor"]
        if not isinstance(factor, (int, float)) or not 0 < factor <= 4:
            raise cp.PresetError(f"{group['state']}: factor must be above 0 and at most 4")
        for frame in group["frames"]:
            part, where = _part(asset, {**group, "frame": frame})
            for m in group["match"]:
                operand = m["operand"]
                if operand not in ("left", "right"):
                    raise cp.PresetError(f"{where}: operand must be left or right")
                stock = _bits(m["stock"])
                found = [(i, e) for i, e in enumerate(part["expressions"])
                         if not e["comparison"] and e["opcode"] == m["opcode"]
                         and tuple(e["destination"]) == (1, m["destination"]) and tuple(e[operand]) == (0, stock)]
                if len(found) != m["count"]:
                    raise cp.PresetError(f"{where}: opcode {m['opcode']} v{m['destination']} {operand} {m['stock']}"
                                         f" found {len(found)} times, expected {m['count']}")
                for index, e in found:
                    scripts.append({**_selector(part), "expression": index, "opcode": e["opcode"],
                                    "destination": m["destination"], "operand": operand, "expectedBits": stock,
                                    "valueBits": _bits(round(m["stock"] * factor, 4))})
    for entry in preset.get("durations", []):
        part, where = _part(asset, entry)
        if part["duration"] != entry["stock"]:
            raise cp.PresetError(f"{where}: lasts {part['duration']} ticks, expected {entry['stock']}")
        if type(entry["value"]) is not int or not 1 <= entry["value"] <= 65535:
            raise cp.PresetError(f"{where}: value must be 1-65535 ticks")
        if not part["hasDuration"] and entry["value"] != 1:
            raise cp.PresetError(f"{where}: this part stores no duration; not supported here")
        durations.append({**_selector(part), "expected": entry["stock"], "value": entry["value"]})
    if preset.get("variableDefaults"):
        import var_defaults
        start = var_defaults.table_offset(asset.reader, asset.foit, asset.art_size)
        for entry in preset["variableDefaults"]:
            variable = entry["variable"]
            stock = struct.unpack_from("<f", asset.foit, start + 4 * variable)[0]
            if stock != float(entry["stock"]):
                raise cp.PresetError(f"v{variable} starts at {stock:g}, expected {entry['stock']}")
            defaults.append({"variable": variable, "expectedBits": _bits(stock), "valueBits": _bits(entry["value"])})
    inserts = _assigns(asset, preset.get("assigns", []))
    tests = _exit_tests(asset, preset.get("exitTests", []))
    hits = hit_tweaks.compile_hit_tweaks(asset, preset) if preset.get("hits") else {"edits": []}
    if not (scripts or durations or defaults or inserts or tests or preset.get("hits")):
        raise cp.PresetError("frame-tweaks preset has no changes")
    patch = {**hits}
    if scripts:
        patch["frameScriptEdits"] = scripts
    if durations:
        patch["frameDurationEdits"] = durations
    if defaults:
        patch["variableDefaultEdits"] = defaults
    if inserts:
        patch["frameExpressionInserts"] = inserts
    if tests:
        patch["transitionTestEdits"] = tests
    return patch
