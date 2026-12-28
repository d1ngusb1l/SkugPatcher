"""Eliza: a taunt lets Lady of Slaughter's last hit wallbounce (preset kind ``slaughter-wallbounce``).

Her taunt sets her flag 23, which stock only Scarlet Ladies reads and spends. The super's last hit is the instant
frame 11 of Sek_SuperLunge_End, read once as the hit comes out. A second part there replaces the hit while the flag is
set and HP is up; holding HP leaves the stock part and the taunt alone. Reaction and speeds are read from the hit of
Sekhmet's j.HP. The hit script itself clears the flag, so a miss or a block keeps the taunt.
The opponent also stays frozen for ``freeze`` ticks (stock 25), while she has no freeze of her own.
"""
import state_append as sa
import transition_edits as te
from build_stitch import C, E, V

STATE, FRAME = "Sek_SuperLunge_End", 11
SOURCE, SOURCE_FRAME = "j.Sek_Cartouche_ForReal", 9     # Sekhmet's j.HP
TAUNTED = 23
ASSIGN, SET_UNLESS, NOT_EQUAL = 1, 15, 21
BLOCKED, FREEZE, PHYSICS, REACTION, X_SPEED, Y_SPEED = 7, 52, 59, 93, 158, 159
HP, UP = 2, 4                                           # button and its code while it is let go
FLAG, ATTACKER_FLAG = 32, 160                           # her own flag, and hers as seen by a hit script


def compile_slaughter(asset, preset):
    import compile_preset as cp
    if asset.sha256 != preset["foitSha256"]:
        raise cp.PresetError("Recheck Eliza against this FOIT")
    return {"edits": [], "stateAppends": [{"kind": "elizaSlaughter", "config": {"freeze": preset["freeze"]}}]}


def _scripts(reader, payload):
    cursor, out = reader.Cursor(payload, 30), []
    for _ in range(2):
        start = cursor.pos
        reader.skip_expression(cursor)
        out.append(payload[start:cursor.pos])
    return out


def _launch(script):
    """The plain constants a hit script ends up writing to the victim's physics, reaction and speeds."""
    values = {}
    for record in sa.split_records(script):
        kind, number = sa.destination_of(record)
        if kind == 1 and number in (PHYSICS, REACTION, X_SPEED, Y_SPEED):
            values[number] = record[5:9] if record[4] == ASSIGN and record[0] == 0 else None
    if len(values) != 4 or None in values.values():
        raise ValueError("Sekhmet's j.HP launch changed")
    return values


def apply(reader, data, art_size, cfg):
    data = bytes(data)
    states = {s["name"]: s for s in sa.table_spans(reader, data, art_size)[()]["states"]}
    span = states[STATE]["frames"][FRAME]
    frame = sa.parse_frame(reader, data, span)
    source = sa.parse_frame(reader, data, states[SOURCE]["frames"][SOURCE_FRAME])["parts"][0]["payload"]
    stock = frame["parts"][0]["payload"]
    if len(frame["parts"]) != 1 or frame["parts"][0]["dur"] is not None or stock[0] != 7 or stock[28] != 3:
        raise ValueError("Lady of Slaughter's last hit changed")
    scripts = {}
    for slot, (old, theirs) in enumerate(zip(_scripts(reader, stock), _scripts(reader, source))):
        launch = _launch(theirs)
        scripts[slot] = sa.join_expressions(old, sa.expressions(
            [E(SET_UNLESS, [0, int.from_bytes(launch[v], "little")], V(BLOCKED), V(v))
             for v in (PHYSICS, REACTION, X_SPEED, Y_SPEED)]
            + [E(SET_UNLESS, C(cfg["freeze"]), V(BLOCKED), V(FREEZE)),
               E(SET_UNLESS, C(0), V(BLOCKED), [ATTACKER_FLAG, C(TAUNTED)[1]])]))
    # The state's own one-step condition is the template. Its flag 4 ignores the buttons.
    template = next(p["cond"] for s in states[STATE]["frames"] for p in sa.parse_frame(reader, data, s)["parts"] if p["cond"])
    condition = te.parse_condition(reader, sa.condition_with_tests(
        reader, template, sa.expressions([E(NOT_EQUAL, [FLAG, C(TAUNTED)[1]], C(0), C(0), True)])), 0)
    if condition["flags"] != 4 or len(condition["steps"]) != 1 or set(condition["steps"][0]["buttons"]) != {10}:
        raise ValueError("Lady of Slaughter's condition template changed")
    condition["flags"] = 0
    condition["steps"][0]["buttons"][HP] = UP
    frame["parts"].append({"cond": te.serialize_condition(condition), "hdr": [2, 0, 0], "expr": b"", "dur": None,
                           "extra": b"", "payload": sa.hit_payload(stock[1:28], scripts, auxiliary=stock[29])})
    return sa.replace_spans(reader, data, art_size, [(*span, sa.serialize_frame(frame))])
