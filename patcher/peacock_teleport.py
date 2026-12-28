"""Peacock: L Teleport (214LK) is her tag attack on the spot (preset kind ``teleport-tag-attack``).

Stock ``TagIn_Normal_Anim`` still holds a teleport version of the attack: parts that test for the TELEPORT tag, which
that state itself does not have. With the tag it does 950 damage instead of 500, spends 6 ticks out of sight, skips the
12 tick pause before the swing and the tag-in voice, and stops being invulnerable when the hit ends. The bomb cancel
also has a teleport of its own, ``s.TeleportCancel_L``, identical to ``s.Teleport_L``. It stays the backwards teleport.

L plays the shared entry through sprite 587, then uses the TELEPORT-tagged swing in place.
"""
import state_append as sa
import transition_edits as te
from build_stitch import C, E, V

MOVE, ATTACK, STOCK_NEXT, NEW = "s.Teleport_L", "TagIn_Normal_Anim", "Teleport_ForReal", "s.Teleport_L_TagAttack"
TELEPORT, TAG_IN, PBGC_FLASH = (bytes.fromhex(x) for x in ("c4547a3d", "4f927abd", "4710348f"))
ENTRY = "s.Teleport_L_Entry"
CLEAR_AVERY = bytes.fromhex("00002000010000803f000000000000a841")  # shared flag 21, c.WK and j.WK


def compile_teleport(asset, preset):
    import compile_preset as cp
    if asset.sha256 != preset["foitSha256"]:
        raise cp.PresetError("Recheck Peacock's teleport and tag attack against this FOIT")
    return {"edits": [], "stateAppends": [{"kind": "peacockTeleport"}]}


def _header(data, state):
    """The header of the move plus the pushblock cancel flash tag."""
    header = bytearray(data[state["start"]:state["headerEnd"]])
    if (header[0] != 6 or header[1:5] != TELEPORT or len(header) != 7 + 4 * header[6]
            or TELEPORT not in [bytes(header[i:i + 4]) for i in range(7, len(header), 4)]):
        raise ValueError(f"{MOVE} header changed")
    header[6] += 1
    return bytes(header) + PBGC_FLASH


def apply(reader, data, art_size):
    data = bytes(data)
    states = sa.table_spans(reader, data, art_size)[()]["states"]
    names = [s["name"] for s in states]
    by_name = {s["name"]: s for s in states}
    move, attack, teleport = (by_name[n] for n in (MOVE, ATTACK, STOCK_NEXT))
    at = move["headerEnd"] + 2                  # u16 transition count, then the u16 next state
    if ENTRY in names or NEW in names or data[at:at + 2] != names.index(STOCK_NEXT).to_bytes(2, "little"):
        raise ValueError(f"{MOVE} no longer leads to {STOCK_NEXT}")
    if data[attack["start"]:attack["headerEnd"]] != b"\x04" + TAG_IN + b"\0" or len(attack["frames"]) != 25:
        raise ValueError(f"{ATTACK} changed")
    cut = lambda pair: data[pair[0]:pair[1]]
    # Frame 19 creates the destination hole and starts displacement. The
    # attack already supplies its own hidden interval and exit effect.
    frames = teleport["frames"]
    entry = sa.assemble_state(
        data[teleport["start"]:teleport["headerEnd"]], len(names) + 1,
        list(map(cut, frames[:19])), tick=cut(teleport["tick"]),
        script=cut(teleport["script"]), transitions=[*map(cut, teleport["transitions"])])
    # Clear Avery on the instantaneous attack setup, after all entry frames.
    first = sa.parse_frame(reader, data, attack["frames"][0])
    for part in first["parts"]:
        part["expr"] = sa.join_expressions(part["expr"], CLEAR_AVERY)
    state = sa.assemble_state(
        _header(data, move), int.from_bytes(data[attack["headerEnd"] + 2:attack["headerEnd"] + 4], "little"),
        [sa.serialize_frame(first), *map(cut, attack["frames"][1:])], tick=cut(attack["tick"]),
        script=cut(attack["script"]), transitions=[*map(cut, attack["transitions"])])
    data = bytearray(sa.append(reader, data, art_size, [(ENTRY, entry), (NEW, state)], []))
    data[at:at + 2] = len(names).to_bytes(2, "little")
    return bytes(data)
