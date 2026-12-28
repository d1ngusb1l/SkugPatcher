"""Preset kind ``move-buff``: finishing one move arms a buff that changes the next use of another.

::

    "sourceVariable": 153,   # 1 while the move in progress started from a "source" state
    "buffVariable": 154,     # 1 while the buff is armed
    "sources": [{"state": "s.RushPunch_L", "value": 1}, {"state": "s.RushPunch_M", "value": 0}],
    "arm": {"state": "RushPunch_End", "frame": 4},
    "trigger": {"state": "s.Reflect", "target": "Reflect_Success", "before": "Reflect_Success"},
    "consume": {"state": "Reflect_Success", "frame": 0}

* Frame 0 of each ``sources`` state writes its ``value`` to ``sourceVariable``.
* ``arm`` (a late frame of the move's last state, so a cancel before it arms
  nothing) copies ``sourceVariable`` into ``buffVariable``.
* ``trigger`` gets a new transition to ``target`` that only tests
  ``buffVariable != 0``: the input (none) is copied from the state's existing
  transition to ``before`` and the new one goes right before it.
* ``consume`` clears ``buffVariable``.

Both variables must be unused by the character's stock data (checked). New
frame parts are always-true conditional parts built from a blank template.
"""

import compile_preset as cp
import transition_edits

NOT_EQUAL = 17


def _used_variables(asset):
    used = set()

    def walk(o):
        if isinstance(o, (list, tuple)) and len(o) == 2 and o[0] == 1 and isinstance(o[1], int):
            used.add(o[1])
        elif isinstance(o, dict):
            for v in o.values():
                walk(v)
        elif isinstance(o, (list, tuple)):
            for v in o:
                walk(v)

    for p in asset.parts:
        walk(p["expressions"])
        walk(p["condition"])
    return used




def _template(asset):
    for state in asset.root["states"]:
        for frame in sorted({p["frame"] for p in asset.state_parts(state) if p["frame"] is not None}):
            try:
                return cp._blank_template(asset, None, state, frame)
            except cp.PresetError:
                pass
    raise cp.PresetError("no blank conditional part to use as a template")


def compile_move_buff(asset, preset):
    source_var, buff_var = preset["sourceVariable"], preset["buffVariable"]
    used = _used_variables(asset)
    for variable in (source_var, buff_var):
        if type(variable) is not int or not 0 <= variable <= 176:
            raise cp.PresetError(f"v{variable}: variables are 0-176")
        if variable in used:
            raise cp.PresetError(f"v{variable} is used by the stock character data")
    build = cp._builder(asset, None, _template(asset))
    builds = []
    for item in preset["sources"]:
        builds.append(build(asset.state(item["state"]), 0, [cp._assign([1, source_var], cp._const(item["value"]))]))
    arm = preset["arm"]
    builds.append(build(asset.state(arm["state"]), arm["frame"],
                        [{"opcode": cp.ASSIGN, "left": [1, source_var], "right": cp._const(0),
                          "destination": [1, buff_var]}]))
    consume = preset["consume"]
    builds.append(build(asset.state(consume["state"]), consume["frame"], [cp._assign([1, buff_var], cp._const(0))]))

    trigger = preset["trigger"]
    state = asset.state(trigger["state"])
    target = asset.state(trigger["target"])
    before = asset.state(trigger["before"])["stateId"]
    index = cp.find_one([i for i, e in enumerate(state["transitions"]) if e["target"] == before],
                        f"{trigger['state']} -> {trigger['before']}")
    condition = transition_edits.parse_condition(asset.reader, asset.foit, state["transitions"][index]["start"] + 2)
    if len(condition["steps"]) != 1:
        raise cp.PresetError(f"{trigger['state']} -> {trigger['before']}: expected a one-step condition")
    compose = {"entityPath": [], "state": state["name"], "stateId": state["stateId"], "beforeStockIndex": index,
               "target": target["name"], "targetId": target["stateId"],
               "input": {"stateId": state["stateId"], "state": state["name"], "transition": index,
                         "targetId": before},
               "tests": None, "testsStep": 0, "dropTests": [], "buttons": [],
               "rawTests": [cp._test([1, buff_var], NOT_EQUAL, 0)]}
    return {"edits": [], "framePartBuildInserts": builds, "transitionComposeInserts": [compose]}
