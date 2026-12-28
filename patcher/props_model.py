"""Editable hit properties beyond hitstun and reaction (pinned build).

Each property maps to an authored payload field, to hit-script constants, or
to both, the same way hitstun does in stun_model. Evidence is in
EVIDENCE.md; ``status`` is shown in the editor next to the property.

* Hitstop: payload word 16-17 seeds the defender's script variable 52
  countdown and the attacker's hitstop; some hit scripts also assign
  variable 52 (Filia j.RH writes 13 over 11), so both are written.
* Knockback / launch: script variables 158 / 159 are the defender's
  horizontal / vertical velocity, assigned per contact case (slot 0 airborne
  defender, slot 1 grounded). Negative knockback pushes away.
"""

import struct

import hit_fields
import stun_model

HITSTOP_VARIABLE = 52

# key: (label, payload field or None, script variable or None, slots, status)
PROPERTIES = {
    "hitstop": ("Hitstop", "hitstop", HITSTOP_VARIABLE, (0, 1), "verified"),
    "damage": ("Damage", "damage", None, (), "verified"),
    "chip": ("Chip damage (on block)", "chip", None, (), "parsed"),
    "knockbackGrounded": ("Knockback speed vs grounded", None, 158, (1,), "verified"),
    "knockbackAirborne": ("Knockback speed vs airborne", None, 158, (0,), "observed"),
    "launchGrounded": ("Launch speed vs grounded", None, 159, (1,), "verified"),
    "launchAirborne": ("Launch speed vs airborne", None, 159, (0,), "observed"),
}


def label(key):
    text, _, _, _, status = PROPERTIES[key]
    return text if status == "verified" else f"{text} ({status})"


def _payload(hit):
    return bytes.fromhex(hit["payloadHex"])


def _constants(hit, key):
    _, _, variable, slots, _ = PROPERTIES[key]
    if variable is None:
        return [], []
    constants, other = stun_model.writes(hit, variable)
    return ([item for item in constants if item["slot"] in slots],
            [item for item in other if item["slot"] in slots])


def editable(hit, key):
    """True when every source of the property in this hit can be rewritten."""
    _, field, _, _, _ = PROPERTIES[key]
    constants, other = _constants(hit, key)
    if other:
        return False
    if field is not None:
        offset, fmt, _, _ = hit_fields.FIELDS[field]
        return len(_payload(hit)) >= offset + struct.calcsize(fmt)
    return bool(constants)


def stock_value(hit, key):
    """The single stock value, or None when sources disagree or are absent."""
    if not editable(hit, key):
        return None
    _, field, _, _, _ = PROPERTIES[key]
    values = set()
    if field is not None:
        values.add(hit_fields.read(_payload(hit), field))
    values |= {stun_model.bits_float(item["leftBits"]) for item in _constants(hit, key)[0]}
    if len(values) != 1:
        return None
    value = values.pop()
    return int(value) if float(value).is_integer() else value


def describe(hit, key):
    if not editable(hit, key):
        return "not editable"
    _, field, _, _, _ = PROPERTIES[key]
    parts = []
    if field is not None:
        parts.append(str(hit_fields.read(_payload(hit), field)))
    for item in _constants(hit, key)[0]:
        parts.append(f"{stun_model.SLOT_NAMES[item['slot']]} {stun_model.bits_float(item['leftBits']):g}")
    return " / ".join(parts)


def entries(hit, selector, key, value):
    """(fieldEdits, scriptEdits) that make every source equal ``value``."""
    if not editable(hit, key):
        raise ValueError("This hit has no editable value for that property")
    _, field, variable, _, _ = PROPERTIES[key]
    fields, scripts = [], []
    if field is not None:
        _, fmt, _, _ = hit_fields.FIELDS[field]
        if fmt != "<f" and (not float(value).is_integer()):
            raise ValueError(f"{label(key)} must be a whole number")
        stored = int(value) if fmt != "<f" else float(value)
        hit_fields.encode(field, stored)
        current = hit_fields.read(_payload(hit), field)
        if current != stored:
            fields.append({**selector, "field": field, "expected": current, "value": stored})
    for item in _constants(hit, key)[0]:
        if stun_model.bits_float(item["leftBits"]) != float(value):
            scripts.append({**selector, "slot": item["slot"], "expression": item["expression"],
                            "destination": variable, "expectedBits": item["leftBits"],
                            "valueBits": stun_model.float_bits(value)})
    return fields, scripts


VARIABLES = {variable for _, _, variable, _, _ in PROPERTIES.values() if variable is not None}
