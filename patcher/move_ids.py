"""Give moves an id of their own (preset kind ``move-ids``).

The game's infinite prevention remembers the moves of a combo by the id in the header of a move, a hash of a name.
Moves that share an id count as the same one. An id is 4 bytes in both cases, so nothing in the file moves.
"""
import state_append as sa

HAS_ID, HAS_TAGS = 12, 2                                # flags of a move


def hash_name(text):
    value = 5381
    for byte in text.upper().encode("ascii"):
        value = value * 33 & 0xFFFFFFFF ^ byte
    return value


def compile_ids(asset, preset):
    import compile_preset as cp
    if asset.sha256 != preset["foitSha256"]:
        raise cp.PresetError("Recheck the move ids against this FOIT")
    names = [name for ids in preset["ids"].values() for name in (ids["stock"], ids["value"])]
    if not names or any(type(name) is not str or not name.isascii() or not name for name in names):
        raise cp.PresetError("Each move needs the names of its stock id and its new one")
    for state in preset["ids"]:
        asset.state(state)
    patch = {"edits": [], "stateAppends": [{"kind": "moveIds", "config": {"ids": preset["ids"]}}]}
    apply(asset.reader, asset.foit, asset.art_size, patch["stateAppends"][0]["config"])
    return patch


def apply(reader, data, art_size, cfg):
    data = bytearray(data)
    states = sa.table_spans(reader, bytes(data), art_size)[()]["states"]
    used = {int.from_bytes(data[s["start"] + 1:s["start"] + 5], "little") for s in states if data[s["start"]] & HAS_ID}
    for name, ids in cfg["ids"].items():
        found = [s for s in states if s["name"] == name]
        if len(found) != 1:
            raise ValueError(f"{name}: expected one move with this name")
        at = found[0]["start"]
        if not data[at] & HAS_ID or int.from_bytes(data[at + 1:at + 5], "little") != hash_name(ids["stock"]):
            raise ValueError(f"{name}: the move id changed")
        if hash_name(ids["value"]) in used:
            raise ValueError(f"{name}: another move already has the id {ids['value']}")
        data[at + 1:at + 5] = hash_name(ids["value"]).to_bytes(4, "little")
    return bytes(data)
