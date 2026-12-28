"""Preset kind ``assist-projectile-gate``: an assist call throws no second projectile while one is out.

::

    "flag": 40,                            # owner flag: 1 while a projectile is alive
    "latch": 41,                           # projectile's own flag: clears the owner's only once
    "projectile": "FukuaFireball",
    "reset": {"state": "StartState", "frame": 0},
    "alive": [{"state": "Fireball", "frames": [0, 1]}, ...],
    "end": {"state": "EndState", "frame": 0},
    "gated": ["s.Fireball_L", "s.Fireball_M", "s.Fireball_H"],
    "fallback": "Stand",
    "input": {"state": "Assist_Called_Landing", "target": "NotPoint_ExitScreen"}

* Every ``alive`` frame (part 0) of the projectile writes owner flag ``flag`` = 1
  (operand kind 40 is the owner's flags, kind 32 the actor's own; stock Peacock
  marks George the same way from her item's shadow).
* ``end`` clears it once (``latch`` guards against a looping end state);
  ``reset`` clears the latch when a projectile starts.
* Each ``gated`` state (the move's first state) gets a first transition to
  ``fallback`` that needs no input (copied from the ``input`` transition) and
  tests ISPOINT (v27) == 0 and ``flag`` != 0. From Stand an assist leaves with
  the exit taunt. Point play never passes the v27 test.

Do not gate in Assist_Called_DoAction: a player's saved assist choice
(TransitionNum) is an index into that state's transition list. The game goes
straight to that entry's target without checking its tests, and inserting an
entry there changes which move every later choice performs. Both measured
in scripted matches.
"""

import compile_preset as cp

VARIABLE, FLAG, OWNER_FLAG = 1, 32, 40
IS_POINT = 27
ASSIGN, UNLESS, ZERO, NONZERO = 1, 15, 18, 21


def _raw(opcode, destination, left, right):
    return {"opcode": opcode, "left": left, "right": right, "destination": destination}


def _uses_flag(value, flag):
    if isinstance(value, dict):
        return any(_uses_flag(v, flag) for v in value.values())
    if isinstance(value, (list, tuple)):
        if len(value) == 2 and value[0] in (FLAG, OWNER_FLAG) and value[1] == cp.bits(flag):
            return True
        return any(_uses_flag(v, flag) for v in value)
    return False


def compile_assist_projectile_gate(asset, preset):
    import transition_edits

    flag, latch = preset["flag"], preset["latch"]
    for number in (flag, latch):
        if type(number) is not int or not 0 <= number <= 63 or flag == latch:
            raise cp.PresetError("flag and latch must be different flags from 0 to 63")
        if any(_uses_flag([p["expressions"], p["condition"]], number) for p in asset.parts):
            raise cp.PresetError(f"flag {number} is used by the stock character data")
    path = sorted({p["entityPath"] for p in asset.parts
                   if p["entityPath"] and p["entityPath"][-1][1] == preset["projectile"]})
    path = cp.find_one(path, f"entity {preset['projectile']}")
    owner, own = [OWNER_FLAG, cp.bits(flag)], [FLAG, cp.bits(latch)]
    inserts = []

    def add(state, frame, records):
        p = cp.find_one([p for p in asset.parts if p["entityPath"] == path and p["state"] == state
                         and p["frame"] == frame and p["part"] == 0], f"{preset['projectile']} {state} f{frame}")
        for offset, record in enumerate(records):
            inserts.append({"entityPath": [list(x) for x in path], "stateId": p["stateId"], "state": state,
                            "frame": frame, "part": 0, "index": len(p["expressions"]) + offset, "raw": record})

    zero, one = cp._const(0), cp._const(1)
    add(preset["reset"]["state"], preset["reset"]["frame"], [_raw(ASSIGN, own, zero, zero)])
    for item in preset["alive"]:
        for frame in item["frames"]:
            add(item["state"], frame, [_raw(ASSIGN, owner, one, zero)])
    add(preset["end"]["state"], preset["end"]["frame"],
        [_raw(UNLESS, owner, zero, own), _raw(ASSIGN, own, one, zero)])

    source = asset.state(preset["input"]["state"])
    goal = asset.state(preset["input"]["target"])["stateId"]
    index = cp.find_one([i for i, edge in enumerate(source["transitions"]) if edge["target"] == goal],
                        f"{source['name']} -> {preset['input']['target']}")
    steps = transition_edits.parse_condition(asset.reader, asset.foit, source["transitions"][index]["start"] + 2)["steps"]
    if len(steps) != 1 or any(button != 10 for button in steps[0]["buttons"]) or steps[0]["directions"][0] != 9:
        raise cp.PresetError(f"{source['name']} -> {preset['input']['target']} needs an input")
    fallback = asset.state(preset["fallback"])
    composes = []
    for name in preset["gated"]:
        state = asset.state(name)
        composes.append({"entityPath": [], "state": name, "stateId": state["stateId"], "beforeStockIndex": 0,
                         "target": fallback["name"], "targetId": fallback["stateId"],
                         "input": {"stateId": source["stateId"], "state": source["name"], "transition": index,
                                   "targetId": goal},
                         "tests": None, "testsStep": 0, "dropTests": [], "buttons": [],
                         "rawTests": [cp._test([VARIABLE, IS_POINT], ZERO, 0),
                                      cp._test([FLAG, cp.bits(flag)], NONZERO, 0)]})
    return {"edits": [], "frameExpressionInserts": inserts, "transitionComposeInserts": composes}
