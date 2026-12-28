"""Preset kind ``flag-sets``: a frame writes one of the character's own flags (r32 keys).

::

    "sets": [{"state": "s.Fireball_ForReal", "frame": 10, "flag": 29, "value": 1,
              "when": [{"variable": 27, "opcode": 18}]}]

Each entry adds an always-true conditional part (built from a blank template,
like ``move-buff``) at the end of that frame, writing ``r32.<flag> = value``.
``when`` (optional) gives the part tests on the character's variables:
``opcode`` 16 equal, 17 not equal, 18 zero, 21 non-zero, compared against
``value`` (default 0). The flag key is the float the game uses (29 -> 29.0).
"""

import compile_preset as cp
import move_buff

FLAGS = 32
TEST_OPCODES = {16, 17, 18, 19, 20, 21}


def compile_flag_sets(asset, preset):
    build = cp._builder(asset, None, move_buff._template(asset))
    builds = []
    for entry in preset["sets"]:
        state = asset.state(entry["state"])
        tests = []
        for test in entry.get("when", []):
            if test["opcode"] not in TEST_OPCODES or type(test["variable"]) is not int or not 0 <= test["variable"] <= 176:
                raise cp.PresetError(f"{entry['state']}: bad test {test}")
            tests.append(cp._test([1, test["variable"]], test["opcode"], test.get("value", 0)))
        builds.append(build(state, entry["frame"], [cp._assign([FLAGS, cp.bits(entry["flag"])], cp._const(entry["value"]))],
                            tests=tests))
    if not builds:
        raise cp.PresetError("flag-sets preset has no sets")
    return {"edits": [], "framePartBuildInserts": builds}
