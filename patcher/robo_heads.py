"""Robo-Fortune: c.HK with three heads out hits like Black Dahlia's buckshot 236HP (preset kind ``head-ceiling-bounce``).

Her v106 starts at 4 and every head out takes one off, so it is 1 with three heads. A new head (child 2) subtracts
itself in Head_Spawn f0, before its hit in f1, and the oldest head gives its one back only once it is gone. The
head's owner (kind 9) therefore reads 0 in f1 only when three heads were already out. No flag is needed.

A later part whose condition holds supplies the hit, as in Dahlia's own s.GunShot_H f12 p4 and p5. The sounds and
the spawned effects stay with the first part.
"""
import state_append as sa
from build_stitch import C, E, V

HEAD, STATE, COUNT, HIT = 2, "Head_Spawn", 0, 1       # child, state, frame that counts the head, frame that hits
FREE = 106                                            # her head slots left, 4 with no head out
ASSIGN, SUBTRACT, SET_IF, SET_UNLESS, NO_MORE_THAN = 1, 3, 14, 15, 20
BLOCKED, HINT, REACTION, X_SPEED, Y_SPEED, HEIGHT = 7, 91, 93, 158, 159, 161
HASH = 36                                             # operand kind of a name


def compile_heads(asset, preset):
    import compile_preset as cp
    if asset.sha256 != preset["foitSha256"]:
        raise cp.PresetError("Recheck Robo-Fortune's heads against this FOIT")
    if preset["headsOut"] != 3:
        raise cp.PresetError("A head only expires for a new one at three heads")
    return {"edits": [], "stateAppends": [{"kind": "roboHeads", "config": {
        key: preset[key] for key in ("headsOut", "reaction", "launch", "push", "airHint")}}]}


def launch(cfg):
    """Records after the stock ones: Dahlia's launch, only if the hit was not blocked."""
    return sa.expressions([
        E(SET_UNLESS, C(cfg["launch"]), V(BLOCKED), V(Y_SPEED)),
        E(SET_UNLESS, C(cfg["push"]), V(BLOCKED), V(X_SPEED)),
        # She starts the victim lower by the launch speed. The reaction doubles as scratch until the next line.
        E(ASSIGN, V(Y_SPEED), C(0), V(REACTION)), E(SET_IF, C(0), V(BLOCKED), V(REACTION)),
        E(SUBTRACT, V(HEIGHT), V(REACTION), V(HEIGHT)),
        E(ASSIGN, C(cfg["reaction"]), C(0), V(REACTION)), E(SET_IF, C(0), V(BLOCKED), V(REACTION)),
        E(SET_UNLESS, [HASH, int(cfg["airHint"], 16)], V(BLOCKED), V(HINT))])


def apply(reader, data, art_size, cfg):
    data = bytes(data)
    table = next(t for p, t in sa.table_spans(reader, data, art_size).items() if len(p) == 1 and p[0][0] == HEAD)
    state = next(s for s in table["states"] if s["name"] == STATE)
    frames = [sa.parse_frame(reader, data, span) for span in state["frames"]]
    count = sa.expressions([E(SUBTRACT, [9, FREE], C(1), [9, FREE])])
    same = lambda record: bytes([*record[:3], record[3] & ~2, *record[4:]])
    if [same(r) for r in sa.split_records(frames[COUNT]["parts"][0]["expr"])].count(count) != 1:
        raise ValueError("Head_Spawn no longer counts its head")
    parts = frames[HIT]["parts"]
    if len(parts) != 1 or parts[0]["dur"] is not None or parts[0]["payload"][28] & 31 != 3:
        raise ValueError("Head_Spawn hit changed")
    payload = parts[0]["payload"]
    cursor, scripts = reader.Cursor(payload, 30), {}
    for slot in (0, 1):
        start = cursor.pos
        reader.skip_expression(cursor)
        script = payload[start:cursor.pos]
        if any(sa.destination_of(r) in ((1, REACTION), (1, HINT)) for r in sa.split_records(script)):
            raise ValueError("Head_Spawn already sets a reaction")
        scripts[slot] = sa.join_expressions(script, launch(cfg))
    template = next(p["cond"] for f in frames for p in f["parts"] if p["cond"])
    free = 4 - cfg["headsOut"] - 1                    # the new head has taken its own slot already
    parts.append({"cond": sa.condition_with_tests(reader, template, sa.expressions(
                      [E(NO_MORE_THAN, [9, FREE], C(0), C(free), True)])),
                  "hdr": [2, 0, 0], "expr": b"", "dur": None, "extra": b"",
                  "payload": sa.hit_payload(sa.hit_fixed_of(reader, data, payload), scripts, auxiliary=payload[29])})
    return sa.replace_spans(reader, data, art_size, [(*state["frames"][HIT], sa.serialize_frame(frames[HIT]))])
