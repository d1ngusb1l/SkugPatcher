"""Preset kind ``cancel-inserts``: let a move cancel into another state.

Example used by docs/making-complex-patches.md. Each entry of ``cancels`` adds one
exit to a state::

    {"from": "s.RH", "to": "DashFwd",
     "input": {"state": "Stand", "exit": 93, "stockTarget": "DashBranch"},
     "before": {"exit": 82, "stockTarget": "c.Jab"},
     "tests": [["NUMHITS", ">", 0]]}

* ``input`` names an existing exit whose button and stick input is copied.
* ``before`` names the exit of ``from`` that the new one goes in front of. The first
  exit that is true wins, so this decides what has priority over the new cancel.
* ``tests`` replace the copied exit's own tests. All of them must be true.

Exit numbers are the ones ``tools/foit.py show`` prints. ``stockTarget`` is checked, so a
changed game file stops the build instead of producing a different move.
"""

import compile_preset as cp
import transition_edits

VARIABLES = {"NUMHITS": 1, "NUMBLOCKS": 2, "NUMTOUCHES": 3, "ONGROUND": 5, "SUPERBAR": 66}
COMPARE = {"<": 16, ">": 17, "==": 18, ">=": 19, "<=": 20, "!=": 21}


def _exit(asset, state, number, stock_target):
    exits = state["transitions"]
    if type(number) is not int or not 0 <= number < len(exits):
        raise cp.PresetError(f"{state['name']}: there is no exit {number}")
    target = asset.root["states"][exits[number]["target"]]["name"]
    if target != stock_target:
        raise cp.PresetError(f"{state['name']} exit {number} goes to {target}, expected {stock_target}")
    return exits[number]


def _cancel(asset, entry):
    state, target = asset.state(entry["from"]), asset.state(entry["to"])
    source, before = entry["input"], entry["before"]
    source_state = asset.state(source["state"])
    edge = _exit(asset, source_state, source["exit"], source["stockTarget"])
    _exit(asset, state, before["exit"], before["stockTarget"])
    if not entry["tests"]:
        raise cp.PresetError("tests must not be empty: the cancel would always be open")
    for name, comparison, _ in entry["tests"]:
        if name not in VARIABLES or comparison not in COMPARE:
            raise cp.PresetError(f"Unknown test {name} {comparison}")
    # Every other step of the copied input keeps its own tests, so refuse inputs that have some there.
    steps = transition_edits.parse_condition(asset.reader, asset.foit, edge["start"] + 2)["steps"]
    if any(step["tests"] for step in steps[1:]):
        raise cp.PresetError(f"{source['state']} exit {source['exit']} has tests on more than one step")
    return {"entityPath": [], "state": state["name"], "stateId": state["stateId"],
            "beforeStockIndex": before["exit"], "target": target["name"], "targetId": target["stateId"],
            "input": {"stateId": source_state["stateId"], "state": source_state["name"],
                      "transition": source["exit"], "targetId": edge["target"]},
            "tests": None, "testsStep": 0, "dropTests": [], "buttons": [],
            "rawTests": [cp._test([1, VARIABLES[name]], COMPARE[comparison], value)
                         for name, comparison, value in entry["tests"]]}


def compile_cancel_inserts(asset, preset):
    if not preset["cancels"]:
        raise cp.PresetError("No cancels listed")
    return {"edits": [], "transitionComposeInserts": [_cancel(asset, entry) for entry in preset["cancels"]]}
