"""Named fields of an authored hit payload (pinned build, see EVIDENCE.md).

Byte layout from the game's hit reader (FUN_00484500). Status is what the
evidence supports today; the editor shows it next to each value.
"""

import struct

# name: (offset, struct format, label, status)
FIELDS = {
    "damage": (7, "<H", "Damage", "verified"),
    "chip": (9, "<H", "Chip damage (on block)", "parsed"),
    "hitstop": (16, "<H", "Hitstop", "observed"),
    "height": (6, "B", "Height (1 high, 2 low, 3 mid, 4 throw)", "parsed"),
    "strength": (11, "B", "Strength (1 light, 2 medium, 3 heavy)", "parsed"),
    "float12": (12, "<f", "Meter gain on contact (100 is one bar)", "parsed"),
    "effect": (18, "B", "Effect / spark id", "parsed"),
}


def read(payload, name):
    offset, fmt, _, _ = FIELDS[name]
    return struct.unpack_from(fmt, payload, offset)[0]


def encode(name, value):
    offset, fmt, _, _ = FIELDS[name]
    if fmt == "<f":
        value = float(value)
    elif type(value) is not int:
        raise ValueError(f"{name} must be a whole number")
    try:
        return offset, struct.pack(fmt, value)
    except struct.error as error:
        raise ValueError(f"{name} is out of range") from error
