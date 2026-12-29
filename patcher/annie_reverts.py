"""Chosen patch reverts for any fighter, with the older values read from a 2021 character file.

Each entry of ``constants``, ``tests``, ``fields``, ``ticks``, ``removeFrames``, ``boxes`` and ``appendRecords``
names a state and the stock value it replaces. Anything that does not match exactly once stops the build.

* ``constants``: one constant of an expression in a hit script (``slot``) or a frame script (no ``slot``).
  ``expression`` is the whole stock record [opcode, left, right, destination], ``operand`` the side to change.
  Operands are a number (constant) or [kind, index]. ["flag", n] is a one-bit flag, ["owner flag", n] the owner's
  and ["name", "bf36596b"] a name by its hash. A name can only be cleared, with the value 0. ``line`` picks one of
  several equal records by its place in the script.
* ``tests``: the comparison of one test on a frame part. ``test`` is the stock record [opcode, left, right, third],
  ``opcode`` the new comparison.
* ``fields``: a hit's damage or hitstop.
* ``ticks``: length of a frame part.
* ``removeFrames``: whole frames of a state, checked by sprite and length.
* ``boxes``: a state's frames show copies of a sprite with other boxes in one group, so states that share
  the sprite keep the stock one. Boxes are (up, down, back, front) from her feet, up is negative.
* ``boxLists``: a whole box group of a sprite, for sprites that only the named state shows.
* ``hitRecords``: new records at the front or the end of a hit script, applied last.
* ``lines``: new ``records`` [opcode, left, right, destination] in a frame script, before the stock line ``index``.

``child`` is the name of an object, or its number if it has no name.
"""

import struct

import frame_scripts
import hit_fields
import hit_prepends
import sprite_boxes
import state_append as sa

LISTS = ("constants", "tests", "fields", "ticks", "removeFrames", "boxes", "boxLists", "hitRecords")
FLAGS, NAME = {"flag": 32, "owner flag": 40}, 36


def compile_reverts(asset, preset):
    import compile_preset as cp
    if asset.sha256 != preset["foitSha256"]:
        raise cp.PresetError(f"Recheck {preset['character']} against this FOIT")
    config = {key: preset[key] for key in LISTS if preset.get(key)}
    lines = [{**_hit_selector(_find(asset.parts, entry)), "index": index, "raw": _record(record)}
             for entry in preset.get("lines", []) for index, record in enumerate(entry["records"], entry["index"])]
    if not config and not lines:
        raise cp.PresetError("No reverts listed")
    patch = {"edits": [], "stateAppends": [{"kind": "annieReverts", "config": config}] if config else []}
    if lines:
        patch["frameExpressionInserts"] = lines
    return patch


def _bits(value):
    return struct.unpack("<I", struct.pack("<f", float(value)))[0]


def _operand(value):
    if isinstance(value, (int, float)):
        return 0, _bits(value)
    if value[0] in FLAGS:
        return FLAGS[value[0]], _bits(value[1])
    if value[0] == "name":
        return NAME, int(value[1], 16)
    return tuple(value)


def _record(record):
    opcode, *operands = record
    return {"opcode": opcode, "comparison": False,
            **{key: list(_operand(value)) for key, value in zip(("left", "right", "destination"), operands)}}


def _one(items, what):
    if len(items) != 1:
        raise ValueError(f"{what}: found {len(items)} matches (expected exactly one)")
    return items[0]


def _name(entry):
    return f"{entry.get('child') or 'fighter'} {entry['state']} f{entry.get('frame')} p{entry.get('part', 0)}"


def _find(items, entry):
    path = entry.get("child")
    return _one([x for x in items if x["state"] == entry["state"] and x["frame"] == entry.get("frame")
                 and x["part"] == entry.get("part", 0)
                 and [p[0 if type(path) is int else 1] for p in x["entityPath"]] == ([] if path is None else [path])],
                _name(entry))


def _hit_selector(hit):
    return {"entityPath": [list(x) for x in hit["entityPath"]],
            **{key: hit[key] for key in ("stateId", "state", "frame", "part")}}


def _test_offset(data, part, entry):
    """Where the comparison byte of one test sits. A part's tests end 15 button bytes before its header."""
    opcode, *operands = entry["test"]
    wanted = opcode, *(_operand(o) for o in operands)
    condition = part["condition"] or part.get("tickCondition") or {}
    steps = condition.get("steps", [])
    if len(steps) != 1 or condition["flags"] & 2:
        raise ValueError(f"{_name(entry)}: expected a single step of tests")
    sizes = [5 + sum(1 if t[key][0] & 1 else 4 for key in ("left", "right", "destination"))
             for t in steps[0]["tests"]]
    position = part["headerOffset"] - 15 - sum(sizes)
    found = []
    for test, size in zip(steps[0]["tests"], sizes):
        kinds = bytes(test[key][0] for key in ("left", "right", "destination"))
        if bytes(data[position:position + 3]) != kinds or data[position + 4] != test["opcode"]:
            raise ValueError(f"{_name(entry)}: tests are not where expected")
        if test["comparison"] and (test["opcode"], *(tuple(test[k]) for k in ("left", "right", "destination"))) == wanted:
            found.append(position + 4)
        position += size
    return _one(found, f"{_name(entry)} test {entry['test']}")


def _in_place(reader, data, art_size, cfg):
    """Every same-size write, as {offset: (stock bytes, new bytes)}."""
    parts = frame_scripts.catalog(reader, data, art_size)
    hits = hit_prepends.hit_catalog(reader, data, art_size)
    writes = {}

    def write(offset, stock, value, what):
        if bytes(data[offset:offset + len(stock)]) != stock or len(stock) != len(value) or offset in writes:
            raise ValueError(f"{what}: unexpected or repeated value")
        writes[offset] = value

    for entry in cfg.get("constants", []):
        opcode, left, right, destination = entry["expression"]
        wanted = opcode, _operand(left), _operand(right), _operand(destination)
        slots = entry.get("slots")
        if slots is None:
            lists = [_find(parts, entry)["expressions"]]
        else:
            scripts = {s["slot"]: s["expressions"] for s in _find(hits, entry)["hitScriptData"]["scripts"]}
            lists = [scripts[slot] for slot in slots]
        for expressions in lists:
            e = _one([e for i, e in enumerate(expressions) if not e["comparison"] and entry.get("line", i) == i
                      and (e["opcode"], tuple(e["left"]), tuple(e["right"]), tuple(e["destination"])) == wanted],
                     f"{_name(entry)} {entry['expression']}")
            kind, stock = e[entry["operand"]]
            if kind != 0 and (kind != NAME or entry["value"] != 0):
                raise ValueError(f"{_name(entry)}: that side is not a constant")
            offset = e["leftOffset"]
            if entry["operand"] == "right":
                offset += 1 if e["left"][0] & 1 else 4
            write(offset, stock.to_bytes(4, "little"), struct.pack("<f", entry["value"]), _name(entry))
    for entry in cfg.get("tests", []):
        offset = _test_offset(data, _find(parts, entry), entry)
        write(offset, bytes([entry["test"][0]]), bytes([entry["opcode"]]), _name(entry))
    for entry in cfg.get("fields", []):
        hit = _find(hits, entry)
        relative, stock = hit_fields.encode(entry["field"], entry["stock"])
        _, value = hit_fields.encode(entry["field"], entry["value"])
        write(hit["offset"] + relative, stock, value, f"{_name(entry)} {entry['field']}")
    for entry in cfg.get("ticks", []):
        part = _find(parts, entry)
        if not part["hasDuration"]:
            raise ValueError(f"{_name(entry)} stores no length")
        write(part["durationPoint"], entry["stock"].to_bytes(2, "little"), entry["value"].to_bytes(2, "little"),
              _name(entry))
    return writes


def _states(reader, data, art_size):
    return {s["name"]: s for s in sa.root_spans(reader, data, art_size)["states"]}


def _remove_frames(reader, data, art_size, entries):
    states = _states(reader, data, art_size)
    spans = []
    for entry in entries:
        state = states[entry["state"]]
        frames = [sa.parse_frame(reader, data, span) for span in state["frames"]]
        gone = set()
        for index, sprite, ticks in entry["frames"]:
            frame = frames[index]
            if (frame["sprites"] != [0, sprite, 0] or len(frame["parts"]) != 1 or frame["parts"][0]["dur"] != ticks
                    or frame["parts"][0]["expr"] or frame["parts"][0]["payload"] != b"\0"):
                raise ValueError(f"{entry['state']} frame {index} is not the plain frame expected")
            gone.add(index)
        kept = [bytes(data[a:b]) for i, (a, b) in enumerate(state["frames"]) if i not in gone]
        spans.append((state["start"], state["end"], sa.rebuild_state(data, state, frames=kept)))
    return sa.replace_spans(reader, data, art_size, spans)


def _boxes(reader, data, art_size, entries):
    states = _states(reader, data, art_size)
    count_field, sprites, table_end = sprite_boxes.sprite_entries(reader, data, art_size)
    blob, writes = b"", {}
    for number, entry in enumerate(entries, len(sprites) + 1):
        start, end, groups = sprites[entry["sprite"] - 1]
        lists = [[bytes(data[o:o + 16]) for o in group] for group in groups]
        stock = [list(struct.unpack("<4i", b)) for b in lists[entry["group"]]]
        if stock != entry["stock"]:
            raise ValueError(f"Sprite {entry['sprite']} boxes changed")
        lists[entry["group"]] = [struct.pack("<4i", *box) for box in entry["value"]]
        head = bytes(data[start:end - 6 - 16 * sum(map(len, groups))])
        blob += head + b"".join(len(g).to_bytes(2, "little") + b"".join(g) for g in lists)
        shown = [a + 2 for a, _ in states[entry["state"]]["frames"]
                 if struct.unpack_from("<H", data, a + 2)[0] == entry["sprite"]]
        if len(shown) != entry["frames"]:
            raise ValueError(f"{entry['state']} shows sprite {entry['sprite']} in {len(shown)} frames")
        for offset in shown:
            writes[offset] = number.to_bytes(2, "little")
    data = bytearray(data)
    for offset, value in writes.items():
        data[offset:offset + 2] = value
    return sa.replace_spans(reader, bytes(data), art_size, [
        (count_field, count_field + 4, (len(sprites) + len(entries)).to_bytes(4, "little")),
        (table_end, table_end, blob)])


def _box_lists(reader, data, art_size, entries):
    tables = sa.table_spans(reader, data, art_size)
    shown = {}
    for path, table in tables.items():
        for state in table["states"]:
            for a, _ in state["frames"]:
                for sprite in struct.unpack_from("<3H", data, a):
                    shown.setdefault(sprite, set()).add((path, state["name"]))
    sprites = sprite_boxes.sprite_entries(reader, data, art_size)[1]
    spans = []
    for entry in entries:
        number, group = entry["sprite"], entry["group"]
        if shown.get(number) != {((), entry["state"])}:
            raise ValueError(f"Sprite {number} is not only shown by {entry['state']}")
        _, end, groups = sprites[number - 1]
        start = end - sum(2 + 16 * len(g) for g in groups[group:])
        stop = start + 2 + 16 * len(groups[group])
        pack = lambda boxes: len(boxes).to_bytes(2, "little") + b"".join(struct.pack("<4i", *box) for box in boxes)
        if data[start:stop] != pack(entry["stock"]):
            raise ValueError(f"Sprite {number} boxes changed")
        spans.append((start, stop, pack(entry["value"])))
    return sa.replace_spans(reader, data, art_size, spans)


def _records(reader, data, art_size, entries):
    hits = hit_prepends.hit_catalog(reader, data, art_size)
    edits = []
    for entry in entries:
        hit = _find(hits, entry)
        for slot in entry["slots"]:
            edits.append({**_hit_selector(hit), "slot": slot, "end": entry["end"], "records": [
                _record(record) for record in entry["records"]]})
    return hit_prepends.apply(reader, data, art_size, edits)


def apply(reader, data, art_size, cfg):
    data = bytearray(data)
    for offset, value in _in_place(reader, bytes(data), art_size, cfg).items():
        data[offset:offset + len(value)] = value
    data = bytes(data)
    if cfg.get("removeFrames"):
        data = bytes(_remove_frames(reader, data, art_size, cfg["removeFrames"]))
    if cfg.get("boxes"):
        data = bytes(_boxes(reader, data, art_size, cfg["boxes"]))
    if cfg.get("boxLists"):
        data = bytes(_box_lists(reader, data, art_size, cfg["boxLists"]))
    if cfg.get("hitRecords"):
        data = bytes(_records(reader, data, art_size, cfg["hitRecords"]))
    return data
