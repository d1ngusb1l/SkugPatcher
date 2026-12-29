"""Painwheel: her lightning keeps flickering while Hatred Guard damage is stored (preset kind ``stored-hatred``).

The damage she absorbs is variable 67 (EXTRADAMAGE). Her armored hits add it and set it back to 0.

The lightning of a charging Hatred Guard move is child 0, which is with her all match and stays as it is. This adds a
second object next to it, made from it, with an empty state 0 and a state 1 with the same pictures and no sound. They
play once, then nothing shows for the next of ``pauses`` (ticks), over and over. State 0
goes to state 1 while damage is stored, and back while the stock lightning shows. The object writes nothing of hers.

It is an object and not a new state of child 0 because of where that state's name would be stored: right before a number
that other changes move too, and changes that touch the same place cannot be combined.
"""
import struct

import sprite_boxes
import state_append as sa
from annie_star_bar import child_spans
from build_stitch import C, E, V

LIGHTNING, HIDDEN, CHARGING = 0, 0, 1                  # the stock object and its states
STATES = ["Invisible", "Visible"]
SPAWNER, CHILD = "CreatePersistentObjects", "PAINWHEEL_StoredHatred"
NEW_STATES, STORED = ("StoredHatred_Off", "StoredHatred_On"), 1
PICTURES, TICKS, EMPTY = (1145, 1146, 1147, 1148), 2, 1 # as in the stock states
STATENUM, FACING, TETHER, HEALTH, DAMAGE, ARMOR, WIDTH, OPACITY = 39, 56, 57, 64, 67, 123, 164, 166
ASSIGN, ABOVE, UNDER, UP_TO, HAS_TAG, LACKS_TAG = 1, 17, 16, 20, 32, 33


def _hash(text):
    value = 5381
    for byte in text.upper().encode("ascii"):
        value = value * 33 & 0xFFFFFFFF ^ byte
    return value


OFFSCREEN, CHARGE = [36, _hash("OffscreenIdle")], [36, 0xBD77CAF5]     # tags of her states
NEEDED = DAMAGE, HEALTH, WIDTH, OPACITY                 # hers, all above 0 while the lightning shows


def compile_stored(asset, preset):
    import compile_preset as cp
    if asset.sha256 != preset["foitSha256"]:
        raise cp.PresetError("Recheck Painwheel's lightning against this FOIT")
    pauses = preset["pauses"]
    if not isinstance(pauses, list) or not pauses or any(type(n) is not int or not 1 <= n <= 600 for n in pauses):
        raise cp.PresetError("pauses must be a list of whole numbers of ticks, each from 1 to 600")
    return {"edits": [], "stateAppends": [{"kind": "storedHatred", "config": {"pauses": pauses}}]}


def _owner(variable):
    return [9, variable]


def _test(op, variable, value):
    return E(op, _owner(variable), C(0), value, True)


def apply(reader, data, art_size, cfg):
    data = bytes(data)
    layout = sprite_boxes.child_layout(reader, data, art_size, LIGHTNING)
    if layout["names"] != STATES:
        raise ValueError("Painwheel's lightning changed")
    hidden, charging = layout["states"]
    frames = [sa.parse_frame(reader, data, span) for span in charging["frames"]]
    if [f["sprites"][1] for f in frames] != [0] + [p for p in PICTURES * 3 for _ in range(TICKS)]:
        raise ValueError("The pictures of Painwheel's lightning changed")
    charge = [data[a:b] for a, b in hidden["transitions"]]
    if [c[:2] for c in charge] != [struct.pack("<H", CHARGING)]:
        raise ValueError("The start of Painwheel's lightning changed")

    # The object turns with her. The stock one does not need to: she cannot turn around during a move.
    turn = sa.expressions([E(ASSIGN, C(1), C(0), V(WIDTH)), E(ASSIGN, _owner(FACING), C(0), V(FACING))])
    pictures = []
    for frame in frames[1:1 + TICKS * len(PICTURES):TICKS]:
        frame["parts"][0].update(dur=TICKS, expr=turn, payload=b"\0")
        pictures.append(sa.serialize_frame(frame))
    empty = sa.parse_frame(reader, data, hidden["frames"][1])
    if empty["sprites"][1] != EMPTY or len(empty["parts"]) != 1:
        raise ValueError("The empty picture of Painwheel's lightning changed")
    # That picture is a small red square. The stock object is 0 wide while it has it.
    empty["parts"][0]["expr"] = sa.expressions([E(ASSIGN, C(0), C(0), V(WIDTH))])
    shown = []
    for pause in cfg["pauses"]:
        empty["parts"][0]["dur"] = pause
        shown += [*pictures, sa.serialize_frame(empty)]
    size = b"\1" + sa.expressions([E(ASSIGN, C(1), C(0), V(WIDTH))])

    def leave(target, *tests):
        return struct.pack("<H", target) + sa.condition_with_tests(reader, charge[0][2:], sa.expressions(list(tests)))

    ready = [*(_test(ABOVE, v, C(0)) for v in NEEDED), _test(LACKS_TAG, STATENUM, OFFSCREEN)]
    show = [leave(STORED, *ready, _test(LACKS_TAG, STATENUM, CHARGE)),
            leave(STORED, *ready, _test(HAS_TAG, STATENUM, CHARGE), _test(UNDER, ARMOR, C(0)))]
    hide = [leave(HIDDEN, _test(HAS_TAG, STATENUM, CHARGE), _test(ABOVE, ARMOR, C(0))),
            *(leave(HIDDEN, _test(UP_TO, v, C(0))) for v in NEEDED), leave(HIDDEN, _test(HAS_TAG, STATENUM, OFFSCREEN))]
    header = data[hidden["start"]:hidden["headerEnd"]]
    off = sa.assemble_state(header, HIDDEN, [data[a:b] for a, b in hidden["frames"]], transitions=show)
    on = sa.assemble_state(header, STORED, shown, script=size, transitions=hide)
    data, child = _add_child(reader, data, art_size, layout, off + on)
    return sa.replace_spans(reader, data, art_size, [_spawn(reader, data, art_size, child)])


def _add_child(reader, data, art_size, layout, states):
    """Her file with the new object at the end of her children, and its number. All but its states is the stock one's."""
    spans = child_spans(reader, data, art_size)
    span, name = spans[LIGHTNING], CHILD.encode()
    if span["name"]:
        raise ValueError("Painwheel's lightning changed")
    names = sum(1 + len(n) for n in STATES)
    blob = (data[span["start"]:span["nameAt"]] + bytes([len(name)]) + name + data[span["nameAt"] + 1:layout["countField"]]
            + struct.pack("<H", len(NEW_STATES)) + states + data[layout["statesEnd"]:span["end"] - names]
            + b"".join(bytes([len(n)]) + n.encode() for n in NEW_STATES))
    at, count = spans[-1]["end"], spans[0]["start"] - 4
    blob = (at + span["nameAt"] - span["start"]).to_bytes(4, "little") + blob[4:]
    return data[:count] + (len(spans) + 1).to_bytes(4, "little") + data[count + 4:at] + blob + data[at:], len(spans)


def _spawn(reader, data, art_size, child):
    """She makes the object once, together with the stock ones, and it stays attached to her."""
    state = next(s for s in sa.table_spans(reader, data, art_size)[()]["states"] if s["name"] == SPAWNER)
    frame = sa.parse_frame(reader, data, state["frames"][0])
    stock = struct.pack("<HiiB", LIGHTNING, 0, 0, 2)
    payload = frame["parts"][-1]["payload"]
    if len(state["frames"]) != 1 or payload.count(stock) != 1 or payload[-1:] != b"\0":
        raise ValueError(f"{SPAWNER} changed")
    attach = sa.expressions([E(ASSIGN, C(1), C(0), V(TETHER))])
    frame["parts"][-1]["payload"] = payload[:-1] + b"\1" + struct.pack("<HiiB", child, 0, 0, 2) + attach + b"\0"
    return *state["frames"][0], sa.serialize_frame(frame)
