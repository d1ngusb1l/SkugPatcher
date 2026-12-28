"""Squigly: a flame on Leviathan's head while the punch charge is stored, and one on the tail for the kick charge
(preset kind ``charge-flames``).

Her stance charges are flags 15 (punch, Dragon stance) and 16 (kick, Whip stance). Two copies of a new object are spawned
once with her tombstone and stay for the whole match, as Black Dahlia's empowered effect does. Each copy looks at its own
flag every tick and shows or hides itself. It never writes anything of hers.

The object loops the pictures of the stock Dragon stance flame (child 56), which has no hits and no hitboxes. An object
that goes back to its state 0 is over: that is how the stock one-shot effects end. So state 0 only starts the loop, which
is state 1.

Her sprites have no named point on Leviathan, so every body sprite gets two. TETHEREDTO 7 keeps an object on such a point.
The game takes a point from the sprite's origin, so the flame's own middle is taken off here: it is drawn 55 forward and
356 up at full size. A sprite without a point reads as 0, 0. The flame is hidden then, and ``null`` in ``points`` asks
for that on purpose.
"""
import struct

import sprite_boxes
import state_append as sa
from annie_star_bar import child_spans
from build_stitch import C, E, IF_NONZERO, V

SPAWNER, FLAME, CHILD = "CreatePersistentObjects", 56, "SQUIGLY_ChargeFlame"
STATES = "ChargeFlame_Start", "ChargeFlame_Loop"
IDLE, PICTURES = "Flame_Idle", (0, 1467, 1472, 1468, 1467, 1472, 1468)
MIDDLE = 55, 356                                        # of picture 1467, forward and up
PUNCH, KICK, STANCE_FLAME = 15, 16, 28                  # her flags
STATENUM, POINT_NAME, FACING, TETHER, HEALTH, WIDTH, HEIGHT, OPACITY = 39, 45, 56, 57, 64, 164, 165, 166
IS_TAIL, SIZE, OTHER, SHOWN = 168, 169, 175, 176        # the object's own SLOT0, SLOT1, SLOT7 and SLOT8
ASSIGN, MULTIPLY, DIFFERENT, SAME, BELOW, LACKS_TAG, POINT_UP, ALWAYS = 1, 4, 36, 35, 37, 39, 41, 24
ON_POINT = 7
RUNS_TICK = 4                                           # second byte of a frame: the state's tick script runs on it


def _hash(text):
    value = 5381
    for byte in text.upper().encode("ascii"):
        value = value * 33 & 0xFFFFFFFF ^ byte
    return value


OFFSCREEN = _hash("OffscreenIdle")
POINTS = _hash("ChargeFlameHead"), _hash("ChargeFlameTail")     # names of the new points


def compile_flames(asset, preset):
    import compile_preset as cp
    if asset.sha256 != preset["foitSha256"]:
        raise cp.PresetError("Recheck Squigly's sprites against this FOIT")
    for key in ("headSize", "tailSize", "opacity"):
        if type(preset[key]) not in (int, float) or not 0 < preset[key] <= (1 if key == "opacity" else 2):
            raise cp.PresetError(f"{key} must be above 0 and at most {1 if key == 'opacity' else 2}")
    points = {}
    for sprite, head, tail in preset["points"]:
        if sprite in points or any(p is not None and (len(p) != 2 or any(type(n) is not int for n in p)) for p in (head, tail)):
            raise cp.PresetError(f"points: sprite {sprite} is listed twice or is not [sprite, [forward, up], [forward, up]]")
        points[sprite] = head, tail
    if sorted(points) != body_sprites(asset.reader, asset.foit, asset.art_size):
        raise cp.PresetError("points must list every body sprite once")
    config = {key: preset[key] for key in ("headSize", "tailSize", "opacity")}
    return {"edits": [], "stateAppends": [{"kind": "chargeFlames", "config": {**config, "points": preset["points"]}}]}


def body_sprites(reader, data, art_size):
    """The pictures of her own states. 1 is the empty one."""
    states = sa.table_spans(reader, data, art_size)[()]["states"]
    return sorted({struct.unpack_from("<H", data, start + 2)[0] for state in states for start, _ in state["frames"]} - {0, 1})


def _owner(variable):
    return [9, variable]


def _owner_flag(number):
    return [40, C(number)[1]]


def _name(number):
    return [36, number]


def _records(*specs):
    return sa.expressions([E(*spec) for spec in specs])


def tick_script(opacity):
    """Shown while every line leaves SHOWN at 1. SIZE is what the object was spawned with."""
    shown, other = V(SHOWN), V(OTHER)
    both = (MULTIPLY, shown, other, shown)
    return _records(
        (ASSIGN, _owner(FACING), C(0), V(FACING)),
        # The stock flame is already on the head while she charges, so the head's copy waits for it to end.
        (SAME, _owner_flag(STANCE_FLAME), C(0), other),
        (MULTIPLY, _owner_flag(PUNCH), other, shown),
        (IF_NONZERO, _owner_flag(KICK), V(IS_TAIL), shown),
        (BELOW, C(0), _owner(WIDTH), other), both,
        (BELOW, C(0), _owner(OPACITY), other), both,
        (BELOW, C(0), _owner(HEALTH), other), both,
        (LACKS_TAG, _owner(STATENUM), _name(OFFSCREEN), other), both,
        (POINT_UP, _owner(STATENUM), _name(POINTS[0]), other),
        (POINT_UP, _owner(STATENUM), _name(POINTS[1]), V(HEIGHT)),
        (IF_NONZERO, V(HEIGHT), V(IS_TAIL), other),
        (DIFFERENT, other, C(0), other), both,
        (MULTIPLY, shown, V(SIZE), V(WIDTH)),
        (ASSIGN, V(WIDTH), C(0), V(HEIGHT)),
        (MULTIPLY, shown, C(opacity), V(OPACITY)))


def spawn_script(part, size):
    return _records((ASSIGN, C(part), C(0), V(IS_TAIL)), (ASSIGN, C(size), C(0), V(SIZE)),
                    (ASSIGN, _name(POINTS[part]), C(0), V(POINT_NAME)), (ASSIGN, C(ON_POINT), C(0), V(TETHER)),
                    *((ASSIGN, C(0), C(0), V(n)) for n in (WIDTH, HEIGHT, OPACITY)))


def _add_child(reader, data, art_size, cfg):
    """Her file with the new object at the end of her children, and its number."""
    spans = child_spans(reader, data, art_size)
    span = spans[FLAME]
    states = sa.table_spans(reader, data, art_size)[((FLAME, span["name"]),)]["states"]
    idle = next((s for s in states if s["name"] == IDLE), None)
    if span["name"] or idle is None or idle["tickParts"] is not None:
        raise ValueError("The stock stance flame changed")
    frames = [sa.parse_frame(reader, data, frame) for frame in idle["frames"]]
    if tuple(f["sprites"][1] for f in frames) != PICTURES or any(len(f["parts"]) != 1 or f["parts"][0]["dur"] is None
                                                                 for f in frames[1:]):
        raise ValueError("The stock stance flame's frames changed")

    root = {s["name"]: s for s in sa.table_spans(reader, data, art_size)[()]["states"]}
    once = sa.parse_frame(reader, data, root[SPAWNER]["frames"][0])["parts"][1]
    always = sa.condition_with_tests(reader, once["cond"], _records((ALWAYS, C(0), C(0), C(0), True)))
    tick = b"\1" + always + sa.serialize_parts([{"cond": None, "hdr": [2, 0, 128], "expr": tick_script(cfg["opacity"]),
                                                 "dur": None, "extra": b"", "payload": b"\0"}])
    # The stock state has no tick script, so its frames don't ask for one.
    for frame in frames:
        frame["parts"][0]["hdr"][1] |= RUNS_TICK
    pictures = [sa.serialize_frame(frame) for frame in frames]
    start, loop = (sa.assemble_state(data[idle["start"]:idle["headerEnd"]], 1, frames, tick) for frames in (pictures[:2], pictures))

    name = CHILD.encode()
    names = sum(1 + len(s["name"]) for s in states)
    header = data[span["start"]:span["nameAt"]] + bytes([len(name)]) + name + data[span["nameAt"] + 1:states[0]["start"] - 2]
    blob = (header + (2).to_bytes(2, "little") + start + loop + data[states[-1]["end"]:span["end"] - names]
            + b"".join(bytes([len(n)]) + n.encode() for n in STATES))
    at, count = spans[-1]["end"], spans[0]["start"] - 4
    blob = (at + span["nameAt"] - span["start"]).to_bytes(4, "little") + blob[4:]
    return data[:count] + (len(spans) + 1).to_bytes(4, "little") + data[count + 4:at] + blob + data[at:], len(spans)


def _spawns(reader, data, art_size, child, cfg):
    state = next(s for s in sa.table_spans(reader, data, art_size)[()]["states"] if s["name"] == SPAWNER)
    frame = sa.parse_frame(reader, data, state["frames"][0])
    if len(state["frames"]) != 1 or len(frame["parts"]) != 2 or frame["parts"][1]["payload"] != b"\2" + bytes(12):
        raise ValueError(f"{SPAWNER} changed")
    payload = frame["parts"][1]["payload"][:-1]
    for part, key in enumerate(("headSize", "tailSize")):
        payload += b"\1" + struct.pack("<HiiB", child, 0, 0, 2) + spawn_script(part, cfg[key])
    frame["parts"][1]["payload"] = payload + b"\0"
    return *state["frames"][0], sa.serialize_frame(frame)


def _point(name, target, size, origin):
    """A point record that puts the flame's middle on ``target``. The sprite's origin itself means hidden."""
    if target is None:
        return struct.pack("<Iii", name, *origin)
    forward, up = (round(t - size * m) for t, m in zip(target, MIDDLE))
    return struct.pack("<Iii", name, origin[0] + forward, origin[1] - (up or 1))


def _add_points(reader, data, art_size, cfg):
    _, sprites, _ = sprite_boxes.sprite_entries(reader, data, art_size)
    edits = []
    for sprite, *targets in cfg["points"]:
        start = sprites[sprite - 1][0]
        count, first = data[start + 9], start + 10
        end = first + 12 * count
        if set(POINTS) & {struct.unpack_from("<I", data, first + 12 * i)[0] for i in range(count)}:
            raise ValueError(f"Sprite {sprite} already has a flame point")
        new = b"".join(_point(name, target, cfg[key], struct.unpack_from("<ii", data, start))
                       for name, target, key in zip(POINTS, targets, ("headSize", "tailSize")))
        edits.append((start + 9, end, bytes([count + 2]) + data[first:end] + new))
    return edits


def apply(reader, data, art_size, cfg):
    data, child = _add_child(reader, bytes(data), art_size, cfg)
    return sa.replace_spans(reader, data, art_size, [_spawns(reader, data, art_size, child, cfg),
                                                     *_add_points(reader, data, art_size, cfg)])
