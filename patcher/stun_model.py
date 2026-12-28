"""Map user-facing hitstun and reaction presets onto a hit's authored sources.

Evidence is in EVIDENCE.md (pinned build only):

* The authored stun word seeds the defender's stun countdown, script
  variable 53. Hit scripts may then assign variable 53 themselves.
* Script slot 0 ran when the defender was airborne and slot 1 when grounded.
* Script variable 93 selects the reaction route. Changing Filia s.RH's
  grounded constant moved the defender from wallbounce (8) to floor bounce
  (7), trip (2) and knockup (3) in a replay A/B test.
* Opcode 1 assigns a constant. Opcodes 14 and 15 assign one depending on
  script variable 7; 15 fired and 14 did not in every observed contact.

Edits only replace constant operands of existing expressions. A hitstun
value is written to the authored word and every constant write of
variable 53, so it holds whichever slot and condition runs.
"""

import struct

STUN_VARIABLE = 53
REACTION_VARIABLE = 93
SLOT_NAMES = {0: "airborne", 1: "grounded"}
CONDITIONAL_RIGHT = (1, 7)
MAX_STUN = 65535

# value: (label, status)
REACTIONS = {
    2: ("Trip (knockdown)", "verified"),
    3: ("Knockup / launch", "verified"),
    4: ("Normal hit, high", "observed"),
    5: ("Normal hit, mid", "observed"),
    6: ("Normal hit, low", "observed"),
    7: ("Floor bounce", "verified"),
    8: ("Wall bounce", "verified"),
    9: ("Sliding knockdown", "observed"),
}


def float_bits(value):
    return struct.unpack("<I", struct.pack("<f", float(value)))[0]


def bits_float(bits):
    return struct.unpack("<f", struct.pack("<I", bits))[0]


def writes(hit, variable):
    """Return (editable constant writes, other writes) to a script variable."""
    constants, other = [], []
    for script in (hit.get("hitScriptData") or {}).get("scripts", []):
        for index, expression in enumerate(script["expressions"]):
            if tuple(expression["destination"]) != (1, variable):
                continue
            entry = {"slot": script["slot"], "expression": index,
                     "opcode": expression["opcode"], "leftBits": tuple(expression["left"])[1]}
            right = tuple(expression["right"])
            if (not expression["comparison"] and tuple(expression["left"])[0] == 0
                    and ((expression["opcode"] == 1 and right == (0, 0))
                         or (expression["opcode"] in (14, 15) and right == CONDITIONAL_RIGHT))):
                constants.append(entry)
            else:
                other.append(entry)
    return constants, other


def stun_writes(hit):
    return writes(hit, STUN_VARIABLE)


def describe(hit):
    """Short label for the stock hitstun sources of a hit."""
    parts = [str(hit["authoredFields"]["stunCandidate"])]
    for item in stun_writes(hit)[0]:
        slot = SLOT_NAMES.get(item["slot"], f"slot {item['slot']}")
        alternate = "*" if item["opcode"] == 14 else ""
        parts.append(f"{slot}{alternate} {bits_float(item['leftBits']):g}")
    if stun_writes(hit)[1]:
        parts.append("computed")
    return " / ".join(parts)


def stock_value(hit):
    """The single stock value when all editable sources agree, otherwise None."""
    values = {hit["authoredFields"]["stunCandidate"]}
    values |= {bits_float(item["leftBits"]) for item in stun_writes(hit)[0]}
    return values.pop() if len(values) == 1 else None


def _script_entry(selector, item, variable, value):
    return {**selector, "slot": item["slot"], "expression": item["expression"],
            "destination": variable, "expectedBits": item["leftBits"], "valueBits": float_bits(value)}


def patch_entries(hit, selector, value):
    """Stun and script edits that make every editable stun source equal ``value``."""
    if type(value) is not int or not 0 <= value <= MAX_STUN:
        raise ValueError("Hitstun must be a whole number between 0 and 65535")
    edits = []
    authored = hit["authoredFields"]["stunCandidate"]
    if authored != value:
        edits.append({**selector, "expected": authored, "value": value})
    scripts = [_script_entry(selector, item, STUN_VARIABLE, value)
               for item in stun_writes(hit)[0] if bits_float(item["leftBits"]) != value]
    return edits, scripts


def _whole(bits):
    value = bits_float(bits)
    if value != int(value):
        raise ValueError("Script values must be whole numbers.")
    return int(value)


def staged_value(hit, edits, scripts):
    """Recover one hitstun value from a hit's imported edits, or raise."""
    constants = {(item["slot"], item["expression"]): item for item in stun_writes(hit)[0]}
    authored = hit["authoredFields"]["stunCandidate"]
    values = set()
    for edit in edits:
        if edit["expected"] != authored or type(edit["value"]) is not int:
            raise ValueError("Patch contains an invalid value or original value mismatch.")
        values.add(edit["value"])
    for edit in scripts:
        item = constants.get((edit.get("slot"), edit.get("expression")))
        if (item is None or edit.get("expectedBits") != item["leftBits"]
                or type(edit.get("valueBits")) is not int):
            raise ValueError("Patch contains a script edit this hit does not support.")
        values.add(_whole(edit["valueBits"]))
    if len(values) != 1:
        raise ValueError(f"Patch sets different hitstun values for {hit['state']}.")
    value = values.pop()
    if not 0 <= value <= MAX_STUN:
        raise ValueError("Hitstun must be a whole number between 0 and 65535")
    return value


def reaction_slots(hit):
    """Stock reaction value per slot, for slots whose writes are all constants."""
    constants, other = writes(hit, REACTION_VARIABLE)
    blocked = {item["slot"] for item in other}
    slots = {}
    for item in constants:
        if item["slot"] in blocked:
            continue
        slots.setdefault(item["slot"], []).append(item)
    return {slot: items for slot, items in slots.items()}


def reaction_label(value):
    label, status = REACTIONS.get(value, (f"Type {value}", "unknown"))
    return label if status == "verified" else f"{label} ({status})"


def describe_reactions(hit):
    parts = []
    for slot, items in sorted(reaction_slots(hit).items()):
        values = sorted({_whole(item["leftBits"]) for item in items})
        name = SLOT_NAMES.get(slot, f"slot {slot}")
        parts.append(f"{name}: " + " / ".join(REACTIONS.get(v, (str(v),))[0] for v in values))
    return "; ".join(parts)


def reaction_entries(hit, selector, slot, value):
    if value not in REACTIONS:
        raise ValueError("Unsupported reaction preset")
    items = reaction_slots(hit).get(slot)
    if not items:
        raise ValueError("This hit has no editable reaction for that case")
    return [_script_entry(selector, item, REACTION_VARIABLE, value)
            for item in items if bits_float(item["leftBits"]) != value]


def staged_reactions(hit, scripts):
    """Recover {slot: value} from a hit's imported reaction edits, or raise."""
    slots = reaction_slots(hit)
    found = {}
    for edit in scripts:
        items = {(i["slot"], i["expression"]): i for i in slots.get(edit.get("slot"), [])}
        item = items.get((edit.get("slot"), edit.get("expression")))
        if (item is None or edit.get("expectedBits") != item["leftBits"]
                or type(edit.get("valueBits")) is not int):
            raise ValueError("Patch contains a reaction edit this hit does not support.")
        value = _whole(edit["valueBits"])
        if value not in REACTIONS or found.setdefault(edit["slot"], value) != value:
            raise ValueError(f"Patch sets an unsupported or mixed reaction for {hit['state']}.")
    return found
