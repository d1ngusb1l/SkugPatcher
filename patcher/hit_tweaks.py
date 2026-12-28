"""Preset kind ``hit-tweaks``: per-hit damage scaling, blockstun and hitstun changes.

A hit is named by its state, frame and part, plus ``child`` (the child entity's
index) for projectiles and other spawned entities. Every hit must match exactly
once, and its stock values must match ``stockDamage`` / ``stockBlockstun`` when
given, so a game update that moves things stops the compile instead of editing
the wrong hit.

Blockstun is the hit script's opcode 14 write to v53 (assigned only when v7,
"blocked", is set). The authored stun word is the hitstun and is left alone by
``blockstunDelta``.

``hitstunDelta`` adds to the hitstun: the authored stun word plus every constant
write of v53 that is not the blocked-only one (opcode 1, or opcode 15 gated on
v7), so the change holds whichever victim script runs. ``stockHitstun`` checks
the authored word.

``hitstopScale`` multiplies the hitstop on hit only: every constant assign of
v52 (hitstop) in the hit's victim scripts, each of which must be followed by an
opcode 14 blocked-only write of v52 that keeps the blockstop as it is.
``stockHitstop`` checks the assigned value.

``constants`` replaces numbers in the victim scripts: ``opcode``, ``destination``,
``stock`` and ``value``. Opcode 1 assigns the number; for 4 (multiply), 11 (max)
and 12 (min) it is the right operand. Each must match exactly once in both
victim scripts (airborne and grounded defender).
"""

import struct

import compile_preset as cp
import hit_fields

STUN = 53
HITSTOP = 52
BLOCKED = (1, 7)
IF_BLOCKED = 14
UNLESS_BLOCKED = 15
ASSIGN = 1
ARITHMETIC = (4, 11, 12)  # multiply, max, min


def _number(bits):
    return struct.unpack("<f", struct.pack("<I", bits))[0]


def _hits(asset):
    found = []
    sprites, offset = asset.reader.frame_table(asset.foit, asset.art_size)
    asset.reader.read_move_table(asset.reader.Cursor(asset.foit, offset), len(asset.foit), len(sprites), True,
                                 hit_catalog=found)
    return found


def _select(hits, entry):
    child = entry.get("child")
    found = [h for h in hits if h["state"] == entry["state"]
             and ("frame" not in entry or h["frame"] == entry["frame"])
             and ("part" not in entry or h["part"] == entry["part"])
             and ((not h["entityPath"]) if child is None
                  else (len(h["entityPath"]) == 1 and h["entityPath"][0][0] == child))]
    where = f"{'child ' + str(child) + ' ' if child is not None else ''}{entry['state']}"
    return cp.find_one(found, f"hit {where} f{entry.get('frame')} p{entry.get('part')}"), where


def _selector(hit):
    return {"entityPath": [list(x) for x in hit["entityPath"]], "stateId": hit["stateId"], "state": hit["state"],
            "frame": hit["frame"], "part": hit["part"]}


def compile_hit_tweaks(asset, preset):
    hits = _hits(asset)
    fields, scripts, stuns = [], [], []
    for entry in preset["hits"]:
        hit, where = _select(hits, entry)
        if "damageScale" in entry:
            scale = entry["damageScale"]
            if not isinstance(scale, (int, float)) or not 0 < scale <= 2:
                raise cp.PresetError(f"{where}: damageScale must be above 0 and at most 2")
            stock = hit_fields.read(asset.foit[hit["offset"]:hit["offset"] + hit["size"]], "damage")
            if "stockDamage" in entry and stock != entry["stockDamage"]:
                raise cp.PresetError(f"{where}: damage is {stock}, expected {entry['stockDamage']}")
            value = int(stock * scale + 0.5)
            if value != stock:
                fields.append({**_selector(hit), "field": "damage", "expected": stock, "value": value})
        if "blockstunDelta" in entry:
            delta = entry["blockstunDelta"]
            if type(delta) is not int:
                raise cp.PresetError(f"{where}: blockstunDelta must be a whole number")
            writes = [(script["slot"], index, e) for script in hit["hitScriptData"]["scripts"]
                      for index, e in enumerate(script["expressions"])
                      if not e["comparison"] and e["opcode"] == IF_BLOCKED and tuple(e["destination"]) == (1, STUN)
                      and tuple(e["right"]) == BLOCKED and e["left"][0] == 0]
            if sorted(slot for slot, _, _ in writes) != [0, 1]:
                raise cp.PresetError(f"{where}: expected one blockstun write per victim script, found {len(writes)}")
            for slot, index, e in writes:
                stock = _number(e["left"][1])
                if "stockBlockstun" in entry and stock != entry["stockBlockstun"]:
                    raise cp.PresetError(f"{where}: blockstun is {stock:g}, expected {entry['stockBlockstun']}")
                if stock + delta < 1:
                    raise cp.PresetError(f"{where}: blockstun would drop below 1")
                scripts.append({**_selector(hit), "slot": slot, "expression": index, "destination": STUN,
                                "expectedBits": e["left"][1], "valueBits": cp.bits(stock + delta)})
        if "hitstunDelta" in entry:
            delta = entry["hitstunDelta"]
            if type(delta) is not int or delta == 0:
                raise cp.PresetError(f"{where}: hitstunDelta must be a non-zero whole number")
            authored = int.from_bytes(asset.foit[hit["offset"]:hit["offset"] + 2], "little")
            if "stockHitstun" in entry and authored != entry["stockHitstun"]:
                raise cp.PresetError(f"{where}: hitstun is {authored}, expected {entry['stockHitstun']}")
            if not 1 <= authored + delta <= 65535:
                raise cp.PresetError(f"{where}: hitstun would leave 1-65535")
            stuns.append({**_selector(hit), "expected": authored, "value": authored + delta})
            for script in hit["hitScriptData"]["scripts"]:
                for index, e in enumerate(script["expressions"]):
                    if (e["comparison"] or tuple(e["destination"]) != (1, STUN) or e["left"][0] != 0
                            or not ((e["opcode"] == ASSIGN and tuple(e["right"]) == (0, 0))
                                    or (e["opcode"] == UNLESS_BLOCKED and tuple(e["right"]) == BLOCKED))):
                        continue
                    stock = _number(e["left"][1])
                    if stock + delta < 0:
                        raise cp.PresetError(f"{where}: scripted hitstun would drop below 0")
                    scripts.append({**_selector(hit), "slot": script["slot"], "expression": index,
                                    "destination": STUN, "expectedBits": e["left"][1],
                                    "valueBits": cp.bits(stock + delta)})
        if "hitstopScale" in entry:
            scale = entry["hitstopScale"]
            if not isinstance(scale, (int, float)) or not 0 < scale <= 4:
                raise cp.PresetError(f"{where}: hitstopScale must be above 0 and at most 4")
            slots = []
            for script in hit["hitScriptData"]["scripts"]:
                exprs = script["expressions"]
                for index, e in enumerate(exprs):
                    if (e["comparison"] or e["opcode"] != ASSIGN or tuple(e["destination"]) != (1, HITSTOP)
                            or e["left"][0] != 0 or tuple(e["right"]) != (0, 0)):
                        continue
                    if not any(not x["comparison"] and x["opcode"] == IF_BLOCKED
                               and tuple(x["destination"]) == (1, HITSTOP) and tuple(x["right"]) == BLOCKED
                               for x in exprs[index + 1:]):
                        raise cp.PresetError(f"{where}: hitstop write has no later blocked-only override; "
                                             "scaling it would change blockstop too")
                    stock = _number(e["left"][1])
                    if "stockHitstop" in entry and stock != entry["stockHitstop"]:
                        raise cp.PresetError(f"{where}: hitstop is {stock:g}, expected {entry['stockHitstop']}")
                    slots.append(script["slot"])
                    scripts.append({**_selector(hit), "slot": script["slot"], "expression": index,
                                    "destination": HITSTOP, "expectedBits": e["left"][1],
                                    "valueBits": cp.bits(round(stock * scale, 4))})
            if sorted(slots) != [0, 1]:
                raise cp.PresetError(f"{where}: expected one hitstop assign per victim script, found {len(slots)}")
        for constant in entry.get("constants", []):
            opcode, stock = constant["opcode"], cp.bits(constant["stock"])
            if opcode not in (ASSIGN, *ARITHMETIC):
                raise cp.PresetError(f"{where}: constants need opcode 1, 4, 11 or 12")
            left, right = ((0, stock), (0, 0)) if opcode == ASSIGN else (None, (0, stock))
            for slot in (0, 1):
                found = [(index, e) for script in hit["hitScriptData"]["scripts"] if script["slot"] == slot
                         for index, e in enumerate(script["expressions"])
                         if not e["comparison"] and e["opcode"] == opcode
                         and tuple(e["destination"]) == (1, constant["destination"])
                         and tuple(e["right"]) == right and left in (None, tuple(e["left"]))]
                index, _ = cp.find_one(found, f"{where} script {slot}: opcode {opcode} v{constant['destination']} "
                                              f"{constant['stock']}")
                scripts.append({**_selector(hit), "slot": slot, "expression": index,
                                "destination": constant["destination"], "expectedBits": stock,
                                "valueBits": cp.bits(constant["value"]),
                                **({} if opcode == ASSIGN else {"arithmetic": opcode})})
    return {"edits": stuns, "fieldEdits": fields, "scriptEdits": scripts}
