"""Starting values of a character's script variables (``variableDefaultEdits``).

Every FOIT holds one float per script variable (v0..v176) right before the
sprite table's count field, followed by two bytes 00 01. Opcode 8 ("reset")
writes a variable back to this value; for example v128, the air-dash lockout
after a jump, is 5 for Filia and 8 for Robo-Fortune. Hit points (v64, v65)
are 14300 for every character, which the locator checks.

Patch entries: ``{"variable": 128, "expectedBits": ..., "valueBits": ...}``
(IEEE-754 single bits). The edit is in place.
"""

import math
import struct

import sprite_boxes

COUNT = 177
HIT_POINTS = 14300.0


def table_offset(reader, foit, art_size):
    """Offset of v0's starting value."""
    count_field, _, _ = sprite_boxes.sprite_entries(reader, foit, art_size)
    start = count_field - 2 - 4 * COUNT
    if bytes(foit[count_field - 2:count_field]) != b"\x00\x01" or start < 0:
        raise ValueError("Variable start values not found before the sprite table")
    if struct.unpack_from("<2f", foit, start + 4 * 64) != (HIT_POINTS, HIT_POINTS):
        raise ValueError("Variable start values do not hold the expected hit points")
    return start


def resolve(reader, foit, art_size, edits):
    """{offset: new bytes} for validated edits, checked against ``foit``."""
    if not edits:
        return {}
    start = table_offset(reader, foit, art_size)
    pending = {}
    for edit in edits:
        if not isinstance(edit, dict) or set(edit) != {"variable", "expectedBits", "valueBits"} or any(
                type(edit[key]) is not int for key in edit):
            raise ValueError("Invalid variable start value edit")
        if not 0 <= edit["variable"] < COUNT or not 0 <= edit["expectedBits"] <= 0xFFFFFFFF \
                or not 0 <= edit["valueBits"] <= 0xFFFFFFFF:
            raise ValueError("Variable start value edit is out of range")
        offset = start + 4 * edit["variable"]
        if int.from_bytes(foit[offset:offset + 4], "little") != edit["expectedBits"]:
            raise ValueError(f"v{edit['variable']} does not start at the expected value")
        value = edit["valueBits"].to_bytes(4, "little")
        if not math.isfinite(struct.unpack("<f", value)[0]) or offset in pending:
            raise ValueError("Duplicate or nonfinite variable start value")
        pending[offset] = value
    return pending
