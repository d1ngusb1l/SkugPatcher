"""Turn a strike into a hitgrab: grab contact code plus a throw follow-up.

Evidence (EVIDENCE.md, pinned build): a strike whose contact code is 3 binds
the victim in ``Throw_Stun`` but releases them when the attacker's state ends.
Native throws leave their grab state through a transition tested only by
``op17(var 1, 0)`` to their success state. Copying ``s.Throw_Fwd``'s success
transition into Filia ``s.RH`` (plus groundedHit 1 -> 3) produced the full
forward throw in a replay (``probe-apddf4n0``).

A follow-up is any existing transition with that exact test; the editor
offers their targets (for example ``s.ThrowSuccess_Fwd`` or ``j.ThrowSuccess``).
"""

import foit_structure

GRAB_CODE = 3
HIT_CODE = 1
CASES = {"grounded": "groundedHit", "airborne": "airborneHit"}
CONTACT_OFFSET = 23
CASE_ORDER = ("airborneHit", "airborneBlock", "groundedHit", "groundedBlock")


def _condition(reader, foit, edge):
    return reader.skip_condition(reader.Cursor(foit, edge["start"] + 2), True, True)


def is_grab_success(condition):
    steps = condition.get("steps") or []
    if condition["declaredSteps"] != 1 or len(steps) != 1 or not condition["flags"] & 4:
        return False
    tests = [(t["opcode"], tuple(t["left"]), tuple(t["right"]), t["comparison"]) for t in steps[0]["tests"]]
    return tests == [(17, (1, 1), (0, 0), True)]


def grab_states(foit, hits):
    """(entityPath, stateId) of states holding a hit with a grab contact code."""
    return {(tuple(map(tuple, hit["entityPath"])), hit["stateId"]) for hit in hits
            if hit["size"] >= CONTACT_OFFSET + 4
            and GRAB_CODE in foit[hit["offset"] + CONTACT_OFFSET:hit["offset"] + CONTACT_OFFSET + 4]}


def follow_ups(reader, foit, art_size, hits):
    """{entityPath: {target name: source}} of grab-success transitions.

    The variable 1 test alone is not specific (SuperJump_Start uses it too),
    so only transitions that leave a state holding a grab hit are offered.
    """
    grabs = grab_states(foit, hits)
    tables, _ = foit_structure.walk(reader, foit, art_size)
    found = {}
    for table in tables:
        names = [state["name"] for state in table["states"]]
        for state in table["states"]:
            if (table["entityPath"], state["stateId"]) not in grabs:
                continue
            for index, edge in enumerate(state["transitions"]):
                if not is_grab_success(_condition(reader, foit, edge)):
                    continue
                found.setdefault(table["entityPath"], {}).setdefault(names[edge["target"]], {
                    "sourceState": state["name"], "sourceStateId": state["stateId"],
                    "sourceTransition": index, "target": names[edge["target"]],
                    "targetId": edge["target"],
                })
    return found, tables


def insert_index(reader, foit, table, state):
    """Place the follow-up where native throws keep it: after the leading
    automatic (flags 4) transitions that leave for a hit reaction."""
    names = [item["name"] for item in table["states"]]
    index = 0
    for position, edge in enumerate(state["transitions"]):
        condition = _condition(reader, foit, edge)
        if not condition["flags"] & 4:
            break
        if is_grab_success(condition):
            return None
        if names[edge["target"]].endswith("Hit"):
            index = position + 1
    return index


def hitgrab_patch(reader, foit, art_size, hits, follow_up, cases):
    """Contact and transition edits that make ``hits`` (one state) a hitgrab."""
    if not hits or not cases:
        raise ValueError("Choose at least one hit and one contact case")
    path = hits[0]["entityPath"]
    state_id = hits[0]["stateId"]
    if any(hit["entityPath"] != path or hit["stateId"] != state_id for hit in hits):
        raise ValueError("A hitgrab applies to the hits of one state")
    contacts = []
    for hit in hits:
        for case in cases:
            offset = hit["offset"] + CONTACT_OFFSET + CASE_ORDER.index(CASES[case])
            if foit[offset] == GRAB_CODE:
                continue
            if foit[offset] != HIT_CODE:
                continue
            contacts.append({"entityPath": [list(item) for item in path], "stateId": state_id,
                             "state": hit["state"], "frame": hit["frame"], "part": hit["part"],
                             "case": CASES[case], "expected": HIT_CODE, "value": GRAB_CODE})
    if not contacts:
        raise ValueError("None of these hits strike in the chosen case")
    tables, _ = foit_structure.walk(reader, foit, art_size)
    table, state = foit_structure.find_state(tables, path, state_id, hits[0]["state"])
    index = insert_index(reader, foit, table, state)
    inserts = []
    if index is not None:
        inserts.append({"entityPath": [list(item) for item in path], "state": hits[0]["state"],
                        "stateId": state_id, "index": index, **follow_up})
    return contacts, inserts
