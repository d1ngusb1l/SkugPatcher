"""Black Dahlia: C4 stuck to a teammate deals unscaled damage (preset kind ``assist-c4-damage``).

Bytes 2 to 5 of a hit are a float the game reads as the lowest damage scale for that hit (0x49DD80: it raises the usual
20% floor to it when it is above the floor and at most 1). Stock uses it on four hits, such as Eliza's Lady of
Slaughter. At 1 the hit does its full damage at any point of a combo, and the combo's own scaling (v83) is neither read
into the hit nor changed by it, so whatever follows is scaled as in stock.

``Bomb_Stuck`` raises the bomb's flag 12 when it sticks to a fighter of Dahlia's own team, and coming off lowers it. The
damaging hit is the instant frame 21 of ``Bomb_Explode``. Stock already has an empty part there that tests flag 12. That
part now carries a copy of the hit with the floor set. A later part's hit replaces the earlier one.
"""
import struct

import state_append as sa
import transition_edits as te
from build_stitch import C, E

BOMB, STATE, FRAME, DAMAGE = "BLACKDAHLIA_SUPER_BOMB", "Bomb_Explode", 21, 1750
ON_TEAMMATE, NOT_EQUAL = 12, 21
LOWEST_SCALE, DAMAGE_AT = 3, 8                          # in the payload, after its first byte


def compile_c4(asset, preset):
    import compile_preset as cp
    if asset.sha256 != preset["foitSha256"]:
        raise cp.PresetError("Recheck Black Dahlia's bomb against this FOIT")
    if not 0 < preset["scale"] <= 1:
        raise cp.PresetError("scale must be above 0 and at most 1")
    return {"edits": [], "stateAppends": [{"kind": "dahliaAssistC4", "config": {"scale": preset["scale"]}}]}


def bomb_states(reader, data, art_size):
    table = next(t for path, t in sa.table_spans(reader, data, art_size).items() if len(path) == 1 and path[0][1] == BOMB)
    return {s["name"]: s for s in table["states"]}


def apply(reader, data, art_size, cfg):
    data = bytes(data)
    span = bomb_states(reader, data, art_size)[STATE]["frames"][FRAME]
    frame = sa.parse_frame(reader, data, span)
    stock, teammate = frame["parts"][0], frame["parts"][1]
    test = sa.expressions([E(NOT_EQUAL, [32, C(ON_TEAMMATE)[1]], C(0), C(0), True)])
    if (stock["dur"] is not None or stock["payload"][0] != 1 or stock["payload"][LOWEST_SCALE:LOWEST_SCALE + 4] != bytes(4)
            or struct.unpack_from("<H", stock["payload"], DAMAGE_AT)[0] != DAMAGE):
        raise ValueError("The bomb's damaging hit changed")
    steps = te.parse_condition(reader, teammate["cond"], 0)["steps"]
    if len(steps) != 1 or steps[0]["tests"] != test or teammate["payload"] != b"\0" or teammate["expr"]:
        raise ValueError("The bomb's part for teammates changed")
    hit = bytearray(stock["payload"])
    struct.pack_into("<f", hit, LOWEST_SCALE, cfg["scale"])
    teammate["payload"] = bytes(hit)
    return sa.replace_spans(reader, data, art_size, [(*span, sa.serialize_frame(frame))])
