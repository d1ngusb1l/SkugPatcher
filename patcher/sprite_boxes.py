"""Super-only enlarged attack boxes for Black Dahlia's super shots.

Attack geometry is sprite box group 0 (EVIDENCE.md 16). A box is four i32 (a, b, c, d):
two intervals, (a, b) vertical (negative is up) and (c, d) horizontal. Frames name sprites
by 1-based index (0 = none) in their three u16 sprite fields.

The sprites a super shot shows are copied to the end of the sprite table with every group 0
box grown about its own centre by ``scale``; the normal moves keep the stock sprites.

* Her own buckshot: the frames of the root states in ``rootStates`` are pointed at the copies.
* Round entities: each listed state is copied into its own table as ``<name>_Super`` with its
  frames pointed at the copies, and the stock state gets a first transition
  [flag != 0] -> the copy (the round's super flag, copied from Dahlia when it spawns).
"""

import struct

import state_append as sa


def sprite_entries(reader, foit, art_size):
    """(countField, [(start, end, groupBoxOffsets)], tableEnd) of the sprite table."""
    frames, end = reader.frame_table(foit, art_size, include_box_offsets=True)
    # Walk back from the reader's result: re-read with the same layout to get each entry's span.
    for start in range(5, min(300011, len(foit) - 41)):
        if foit[start - 5] != 1 or foit[start + 9] != 0 or not (foit[start + 10] & 1):
            continue
        if int.from_bytes(foit[start - 4:start], "little") != len(frames):
            continue
        try:
            spans = _walk(reader, foit, start, len(frames))
        except (ValueError, struct.error):
            continue
        if spans[-1][1] == end:
            return start - 4, spans, end
    raise ValueError("Sprite table not found")


def _walk(reader, foit, pos, count):
    c = reader.Cursor(foit, pos)
    spans = []
    for _ in range(count):
        s = c.pos
        c.take(8)
        c.num(1)
        c.take(c.num(1) * 12)
        flags = c.num(1)
        for i in range(8):
            if flags & (1 << i):
                reader.layer(c)
        c.take(40)
        groups = []
        for _ in range(3):
            n = c.num(2)
            groups.append([c.pos + 16 * i for i in range(n)])
            c.take(16 * n)
        spans.append((s, c.pos, groups))
    return spans


def grown(foit, entry, scale):
    """The entry's bytes with every group 0 box grown about its centre."""
    s, e, groups = entry
    data = bytearray(foit[s:e])
    for off in groups[0]:
        a, b, c, d = struct.unpack_from("<4i", foit, off)
        out = []
        for lo, hi in ((a, b), (c, d)):
            mid, half = (lo + hi) / 2, (hi - lo) / 2 * scale
            out += [int(round(mid - half)), int(round(mid + half))]
        struct.pack_into("<4i", data, off - s, *out)
    return bytes(data)


def _boxed(entries, ref):
    return ref and entries[ref - 1][2][0]


def apply(reader, foit, art_size, cfg, root_ids):
    scale = cfg["scale"]
    flag = cfg["flag"]
    tables = sa.table_spans(reader, foit, art_size)
    root = sa.root_spans(reader, foit, art_size)
    rnames = [s["name"] for s in root["states"]]
    count_field, entries, table_end = sprite_entries(reader, foit, art_size)

    # Which sprites need copies.
    wanted = []

    def note(frames):
        for a, _ in frames:
            for ref in struct.unpack_from("<3H", foit, a):
                if _boxed(entries, ref) and ref not in wanted:
                    wanted.append(ref)

    for name in cfg.get("rootStates", []):
        note(root["states"][rnames.index(name)]["frames"])
    targets = []
    for ent in cfg.get("entities", []):
        path = next(p for p in tables if len(p) == 1 and p[0][0] == ent["index"])
        names = [s["name"] for s in tables[path]["states"]]
        for st in ent["states"]:
            note(tables[path]["states"][names.index(st)]["frames"])
            targets.append((ent["index"], st))
    if not wanted:
        raise ValueError("No boxed sprites in the listed states")
    copies = {ref: len(entries) + 1 + i for i, ref in enumerate(wanted)}
    blob = b"".join(grown(foit, entries[ref - 1], scale) for ref in wanted)

    # 1. Copies at the end of the sprite table.
    out = sa.replace_spans(reader, foit, art_size, [
        (count_field, count_field + 4, (len(entries) + len(wanted)).to_bytes(4, "little")),
        (table_end, table_end, blob)])

    # 2. Root states: point frames at the copies (same size, in place).
    out = bytearray(out)
    root = sa.root_spans(reader, bytes(out), art_size)
    for name in cfg.get("rootStates", []):
        for a, _ in root["states"][rnames.index(name)]["frames"]:
            _repoint(out, a, copies)
    out = bytes(out)

    # 3. Round entities: append the copied state, redirect the stock one.
    for index, st in targets:
        out = _copy_child_state(reader, out, art_size, index, st, copies, flag)
    return out, copies


def _repoint(buf, frame_start, copies):
    refs = list(struct.unpack_from("<3H", buf, frame_start))
    refs = [copies.get(r, r) for r in refs]
    struct.pack_into("<3H", buf, frame_start, *refs)


def child_layout(reader, foit, art_size, index):
    """countField, statesEnd and namesEnd of the child table of root entity ``index``."""
    sprites, offset = reader.frame_table(foit, art_size)
    c = reader.Cursor(foit, offset)
    found = {}

    def table(path):
        c.take(1)
        count_field = c.pos
        count = c.num(2)
        states = [sa._state_spans(reader, foit, c) for _ in range(count)]
        states_end = c.pos
        c.take(4)
        if c.num(1):
            c.take(2)
        c.take(18)
        for i in range(c.num(4)):
            c.num(4)
            data = int.from_bytes(foit[c.pos - 4:c.pos], "little")
            c.take(8)
            c.take(data - c.pos)
            name = c.take(c.num(1)).decode("utf-8")
            c.take(4)
            c.num(1)
            c.take(5 * c.num(1))
            c.take(0xB1 * 4)
            e = c.num(1)
            for bit in (1, 2, 4):
                if e & bit:
                    reader.skip_expression(c)
            c.num(1)
            table((*path, (i, name)))
        names = [c.take(c.num(1)).decode("utf-8") for _ in states]
        if len(path) == 1 and path[0][0] == index:
            found.update(countField=count_field, states=states, statesEnd=states_end, namesEnd=c.pos,
                         names=names)

    table(())
    if not found:
        raise ValueError("Child table not found")
    return found


def _copy_child_state(reader, foit, art_size, index, state, copies, flag):
    import stitch_bullets
    from stitch_bullets import E, V, C
    lay = child_layout(reader, foit, art_size, index)
    names = lay["names"]
    si = names.index(state)
    span = lay["states"][si]
    data = bytearray(foit[span["start"]:span["end"]])
    for a, _ in span["frames"]:
        _repoint(data, a - span["start"], copies)
    new_name = state + "_Super"
    new_id = len(names)
    # Redirect: first transition of the stock state, [flag != 0] -> the copy.
    tests = sa.expressions([E(21, V(flag), C(0), C(0), True)])
    cond = None
    # Condition template: a one-step transition of this state, else of another in the table.
    for other in [span] + lay["states"]:
        for ta, tb in other["transitions"]:
            try:
                cond = stitch_bullets._auto_condition(reader, bytes(foit[ta + 2:tb]), tests)
                break
            except ValueError:
                continue
        if cond:
            break
    if cond is None:
        raise ValueError(f"{state}: no transition to take a condition template from")
    point = span["transitions"][0][0] if span["transitions"] else span["end"]
    record = int(new_id).to_bytes(2, "little") + cond
    count_bytes = (len(span["transitions"]) + 1).to_bytes(2, "little")
    name_bytes = bytes([len(new_name)]) + new_name.encode("utf-8")
    reps = [(span["headerEnd"], span["headerEnd"] + 2, count_bytes),
            (point, point, record),
            (lay["countField"], lay["countField"] + 2, (len(names) + 1).to_bytes(2, "little")),
            (lay["statesEnd"], lay["statesEnd"], bytes(data)),
            (lay["namesEnd"], lay["namesEnd"], name_bytes)]
    return sa.replace_spans(reader, foit, art_size, reps, allow_new_states=True)
