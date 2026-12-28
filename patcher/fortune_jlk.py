"""Ms. Fortune: j.LK from before May 2024, one frame slower and with the lower leg held back (preset kind ``fortune-jlk``).

The May 2024 nerfs, undone here: 4 ticks more recovery (frame 11), a mid while she rises (part 2 of the hit), the
smaller hitboxes, and bit 4 in the hit's last fixed byte, which came with "no longer hits cross-up" and which only
this hit of hers has. The larger hurtbox came with an earlier patch and stays.

On top of that:

* Start up: ``startupFrame`` lasts ``startupTicks`` instead of ``stockTicks``.
* Active: the timed frame of the hit is split in two. The first tick shows a copy of the sprite without the boxes in
  ``late``, the rest a copy with all of ``boxes``. The hit itself is one and the same, so it still connects once.

Boxes are (up, down, back, front) from her feet, up is negative.
"""
import struct

import sprite_boxes
import state_append as sa

STATE = "j.WK"
HIT, ACTIVE, ENDED, RECOVERY = 8, 9, 10, 11
HIT_PARTS = 3
NO_CROSSUP_BYTE, NO_CROSSUP = 1 + 28, 4      # after the byte that says the part has a hit


def compile_jlk(asset, preset):
    import compile_preset as cp
    if asset.sha256 != preset["foitSha256"]:
        raise cp.PresetError("Recheck Ms. Fortune against this FOIT")
    config = {key: preset[key] for key in ("sprite", "startupFrame", "stockTicks", "startupTicks", "stockBoxes", "boxes", "late")}
    if not config["late"] or any(box not in config["boxes"] for box in config["late"]):
        raise cp.PresetError("late must name some of boxes")
    if len(config["late"]) >= len(config["boxes"]):
        raise cp.PresetError("The first active frame needs a hitbox")
    return {"edits": [], "stateAppends": [{"kind": "fortuneJlk", "config": config}]}


def _sprite(data, entry, stock, boxes):
    """The sprite's bytes with other attack boxes."""
    start, end, groups = entry
    if [list(struct.unpack_from("<4i", data, o)) for o in groups[0]] != stock:
        raise ValueError(f"{STATE}: hitboxes changed")
    head = data[start:end - 6 - 16 * sum(map(len, groups))]
    lists = [[struct.pack("<4i", *box) for box in boxes], *([data[o:o + 16] for o in group] for group in groups[1:])]
    return head + b"".join(len(g).to_bytes(2, "little") + b"".join(g) for g in lists)


def _plain(frame, sprite, ticks):
    part, = frame["parts"]
    if frame["sprites"] != [0, sprite, 0] or part["dur"] != ticks or part["expr"] or part["payload"] != b"\0":
        raise ValueError(f"{STATE} changed")
    return part


def _frames(reader, data, state, cfg, first, full):
    frames = [sa.parse_frame(reader, data, span) for span in state["frames"]]
    start, = frames[cfg["startupFrame"]]["parts"]
    if start["dur"] != cfg["stockTicks"]:
        raise ValueError(f"{STATE}: start up changed")
    start["dur"] = cfg["startupTicks"]
    parts = frames[HIT]["parts"]
    if len(parts) != HIT_PARTS or any(p["payload"][0] != 1 or p["payload"][NO_CROSSUP_BYTE] != NO_CROSSUP for p in parts):
        raise ValueError(f"{STATE}: hit changed")
    parts.pop()      # the mid while rising; the mid after a double jump is older and stays
    for part in parts:
        payload = bytearray(part["payload"])
        payload[NO_CROSSUP_BYTE] = 0
        part["payload"] = bytes(payload)
    active = _plain(frames[ACTIVE], cfg["sprite"], 2)
    _plain(frames[RECOVERY], cfg["sprite"], 4)
    split = [{"sprites": [0, sprite, 0], "parts": [dict(active, dur=1)]} for sprite in (first, full)]
    return [sa.serialize_frame(f) for f in (*frames[:ACTIVE], *split, frames[ENDED], *frames[RECOVERY + 1:])]


def apply(reader, data, art_size, cfg):
    data = bytes(data)
    count_field, sprites, table_end = sprite_boxes.sprite_entries(reader, data, art_size)
    entry = sprites[cfg["sprite"] - 1]
    early = [box for box in cfg["boxes"] if box not in cfg["late"]]
    copies = [_sprite(data, entry, cfg["stockBoxes"], boxes) for boxes in (early, cfg["boxes"])]
    data = bytes(sa.replace_spans(reader, data, art_size, [
        (count_field, count_field + 4, (len(sprites) + 2).to_bytes(4, "little")),
        (table_end, table_end, b"".join(copies))]))
    state = next(s for s in sa.table_spans(reader, data, art_size)[()]["states"] if s["name"] == STATE)
    frames = _frames(reader, data, state, cfg, len(sprites) + 1, len(sprites) + 2)
    return bytes(sa.replace_spans(reader, data, art_size, [
        (state["start"], state["end"], sa.rebuild_state(data, state, frames=frames))]))
