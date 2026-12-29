"""Umbrella: armor on the startup and first two active frames of Slurp 'n' Slide while she is Overstuffed (preset kind ``slurp-armor``).

Armor is written out in each move that has it: a script on every tick takes the hit, and the exits to the hit states
wait until the armor is used up. Both are copied from her own s.HP, which has one hit of armor while Overstuffed.
The script on every tick only runs on frames whose first part asks for it (RUN_TICK), and the slide had none that did.
The slide also gets the tag HasArmor, as nearly every move with armor has it. Two things differ from s.HP. The
scratch variable is v174, because the slide uses v173. The part that ends the move without armor asks for armor
first, so a slide without armor takes a hit exactly as in stock.

A hit reaches the script one tick after it lands. The second active frame is the first tick of the slide's next state,
so that state has the armor script too, and the armor ends there after two ticks. If both fighters hit each other, the
slide would leave for its recovery before the script ran, so that exit waits for it. The recovery clears what is left.
"""
import state_append as sa
import transition_edits as te
from build_stitch import C, E, V

SLIDE, LOOP, RECOVERY = "s.SlurpNSlide", "SlurpNSlide_Loop", "SlurpNSlide_Recovery_First"
DONOR, AIR_HIT, GROUND_HIT = "s.HP", "j.Hit", "s.Hit"
OVERSTUFFED = 4
TOUCHES, GOT_HIT, SKIPPED, HUNGER, ARMOR = 3, 6, 58, 171, 123  # v171: her hunger as the slide began
ASSIGN, IS_EQUAL, ABOVE, IS_ZERO, NOT_EQUAL = 1, 35, 17, 18, 21
DONOR_SCRATCH, SCRATCH = 173, 174
START, ACTIVE = 5, 13                                   # instant frames: after the 4th tick, and the first hit
TAG = bytes.fromhex("5cb40f72")                         # HasArmor
RUN_TICK = 4                                            # in the second header byte of a frame's first part
SPRITES = [0, 0, 590, 0, 590, 0, 591, 0, 592, 0, 593, 0, 594, 0]
TICKS = {2: 2, 4: 2}                                    # all that comes before START


def one(*spec):
    return sa.expressions([E(*spec)])


def test(op, variable):
    """A comparison of a variable with 0."""
    return one(op, V(variable), C(0), C(0), True)


def with_scratch(blob):
    """The records with DONOR_SCRATCH replaced by SCRATCH."""
    out = []
    for record in sa.split_records(blob):
        record, at = bytearray(record), 5
        for kind in record[:3]:
            if kind & 1:
                if kind == 1 and record[at] == SCRATCH:
                    raise ValueError("Her armor script uses the new scratch variable")
                if kind == 1 and record[at] == DONOR_SCRATCH:
                    record[at] = SCRATCH
            at += 1 if kind & 1 else 4
        out.append(bytes(record))
    return sa.join_expressions(*out)


def tests_of(reader, condition):
    steps = te.parse_condition(reader, condition, 0)["steps"]
    if len(steps) != 1:
        raise ValueError("Her armor conditions changed")
    return steps[0]["tests"]


def compile_armor(asset, preset):
    import compile_preset as cp
    if asset.sha256 != preset["foitSha256"]:
        raise cp.PresetError("Recheck Umbrella's slide against this FOIT")
    apply(asset.reader, asset.foit, asset.art_size)
    return {"edits": [], "stateAppends": [{"kind": "slurpArmor", "config": {}}]}


def apply(reader, data, art_size):
    data = bytes(data)
    listed = sa.table_spans(reader, data, art_size)[()]["states"]
    states, ids = {s["name"]: s for s in listed}, {s["name"]: i for i, s in enumerate(listed)}
    slide, loop, recovery, donor = states[SLIDE], states[LOOP], states[RECOVERY], states[DONOR]

    frames = [sa.parse_frame(reader, data, span) for span in slide["frames"]]
    if [f["sprites"][1] for f in frames[:ACTIVE + 1]] != SPRITES or any(frames[f]["parts"][0]["dur"] != t for f, t in TICKS.items()) \
            or any(frames[f]["parts"][0]["dur"] is not None for f in (0, 1, 3, START, ACTIVE)):
        raise ValueError("The slide's startup changed")
    if any(p["payload"][0] & 1 for f in frames[:ACTIVE] for p in f["parts"]) or not frames[ACTIVE]["parts"][0]["payload"][0] & 1:
        raise ValueError("The slide's first active frame changed")
    for frame, line in ((0, one(ASSIGN, C(0), C(0), V(ARMOR))), (START, one(IS_EQUAL, V(HUNGER), C(OVERSTUFFED), V(ARMOR)))):
        part = frames[frame]["parts"][0]
        part["expr"] = sa.join_expressions(part["expr"], line)
        part["hdr"][2] |= 128

    for frame in frames:
        if frame["parts"][0]["hdr"][1] != 8:
            raise ValueError("The slide's frames changed")
        frame["parts"][0]["hdr"][1] |= RUN_TICK

    # The first drawing of the loop is split after two ticks, where the armor ends.
    after = [sa.parse_frame(reader, data, span) for span in loop["frames"]]
    if after[0]["parts"][0]["dur"] is not None or [p["dur"] for p in after[1]["parts"]] != [4] or after[1]["parts"][0]["payload"] != b"\0" \
            or after[1]["parts"][0]["expr"] or any(f["parts"][0]["hdr"][1] != 8 | RUN_TICK for f in after):
        raise ValueError("The slide's loop changed")
    first, rest = (dict(after[1], parts=[dict(after[1]["parts"][0], dur=2)]) for _ in range(2))
    end = dict(after[0], parts=[dict(after[0]["parts"][0], payload=b"\0", expr=sa.join_expressions(
        one(ASSIGN, C(1), C(0), V(SKIPPED)), one(ASSIGN, C(0), C(0), V(ARMOR))))])
    after[1:2] = [first, end, rest]

    # The script on every tick: her two armor parts, both only while there is armor.
    if donor["tickParts"] is None or slide["tickParts"] is not None or loop["tickParts"] is None:
        raise ValueError("The scripts on every tick changed")
    parts = sa.parse_parts(reader, data, donor["tickParts"])[0][:2]
    condition = data[donor["tick"][0] + 1:donor["tickParts"]]
    got_hit, armored = test(NOT_EQUAL, GOT_HIT), test(ABOVE, ARMOR)
    if tests_of(reader, condition) != got_hit or tests_of(reader, parts[1]["cond"]) != sa.join_expressions(got_hit, armored):
        raise ValueError("Her armor conditions changed")
    for part in parts:
        part["expr"] = with_scratch(part["expr"])
    # The condition of the first part stands before the parts.
    old = sa.parse_parts(reader, data, loop["tickParts"])[0]
    old[0]["cond"] = data[loop["tick"][0] + 1:loop["tickParts"]]
    lead = b"\1" + sa.condition_with_tests(reader, condition, sa.join_expressions(got_hit, armored))
    exits = [data[a:b] for a, b in donor["transitions"][:6]]
    hits = [ids[AIR_HIT], ids[GROUND_HIT]]
    if [int.from_bytes(e[:2], "little") for e in exits] != hits * 3 or TAG not in data[donor["start"]:donor["headerEnd"]]:
        raise ValueError("Her armored move changed")

    def armored_state(state, frames, script, changed=()):
        """The state with these frames and this script, the tag, and her six exits in place of its two to the hit states."""
        old_exits = [changed[1] if changed and changed[0] == a else data[a:b] for a, b in state["transitions"]]
        targets = [int.from_bytes(e[:2], "little") for e in old_exits]
        at = targets.index(hits[0])
        if targets[at:at + 2] != hits or any(t in hits for t in targets[:at] + targets[at + 2:]):
            raise ValueError("The exits to the hit states changed")
        # Flags, move id, one more byte, then the number of tags and the tags.
        head = data[state["start"]:state["headerEnd"]]
        if head[0] != 6 or len(head) != 7 + 4 * head[6] or TAG in head[7:]:
            raise ValueError("The slide's tags changed")
        body = sa.rebuild_state(data, state, frames=[sa.serialize_frame(f) for f in frames],
                                transitions=old_exits[:at] + exits + old_exits[at + 2:])
        body = head[:6] + bytes([head[6] + 1]) + head[7:] + TAG + body[len(head):]
        stock = data[state["tick"][0]:state["tick"][1]]
        place = len(head) + 4 + 6 + sum(len(sa.serialize_frame(f)) for f in frames)
        if body[place:place + len(stock)] != stock:
            raise ValueError("The slide's layout changed")
        return state["start"], state["end"], body[:place] + script + body[place + len(stock):]

    # The slide's exit after a hit of its own.
    a, b = next((a, b) for a, b in loop["transitions"] if int.from_bytes(data[a:a + 2], "little") == ids[RECOVERY]
                and test(ABOVE, TOUCHES)[4:] in data[a:b])  # byte 3 says if more tests follow
    wait = data[a:a + 2] + sa.condition_with_tests(reader, data[a + 2:b], sa.join_expressions(
        tests_of(reader, data[a + 2:b]), test(IS_ZERO, GOT_HIT)))
    begin = sa.parse_frame(reader, data, recovery["frames"][0])
    if begin["parts"][0]["dur"] is not None or not begin["parts"][0]["expr"]:
        raise ValueError("The slide's recovery changed")
    begin["parts"][0]["expr"] = sa.join_expressions(begin["parts"][0]["expr"], one(ASSIGN, C(0), C(0), V(ARMOR)))

    return sa.replace_spans(reader, data, art_size, [
        (*recovery["frames"][0], sa.serialize_frame(begin)),
        armored_state(slide, frames, lead + sa.serialize_parts(parts)),
        armored_state(loop, after, lead + sa.serialize_parts(parts + old), (a, wait))])
