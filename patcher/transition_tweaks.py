"""Preset kind ``transition-tweaks``: swap a cancel's target and conditions for another move's.

``retargets`` entries::

    {"state": "s.Sek_Axe_ForReal", "target": "Sekh_Backflip_Start_Hit_Only",
     "newTarget": "Sekh_Backflip_Start", "testsFrom": "s.Sek_Stab_ForReal"}

Every transition of ``state`` (on the character) that goes to ``target`` is
replaced, in place, by a copy that keeps its own input (directions, buttons,
window) but goes to ``newTarget`` and takes its test list from the transition
to ``newTarget`` in ``testsFrom`` with the same position among those. The two
states must have the same number of such transitions, and each pair must keep
its tests on the same input step, or the compile stops.
"""

import compile_preset as cp
import transition_edits


def _edges(state, target_id):
    return [i for i, edge in enumerate(state["transitions"]) if edge["target"] == target_id]


def _tests_step(asset, edge, where):
    steps = transition_edits.parse_condition(asset.reader, asset.foit, edge["start"] + 2)["steps"]
    found = [i for i, step in enumerate(steps) if step["tests"]]
    return cp.find_one(found, f"{where}: input step with tests")


def compile_transition_tweaks(asset, preset):
    deletes, composes = [], []
    for entry in preset.get("retargets", []):
        state = asset.state(entry["state"])
        source = asset.state(entry["testsFrom"])
        old = asset.state(entry["target"])["stateId"]
        new = asset.state(entry["newTarget"])["stateId"]
        mine, theirs = _edges(state, old), _edges(source, new)
        where = f"{entry['state']} -> {entry['target']}"
        if not mine:
            raise cp.PresetError(f"{where}: no such transition")
        if len(mine) != len(theirs):
            raise cp.PresetError(f"{where}: {len(mine)} transitions, but {entry['testsFrom']} has "
                                 f"{len(theirs)} to {entry['newTarget']}")
        removed = set(mine)
        for i, j in zip(mine, theirs):
            step = _tests_step(asset, state["transitions"][i], where)
            if _tests_step(asset, source["transitions"][j], f"{entry['testsFrom']} -> {entry['newTarget']}") != step:
                raise cp.PresetError(f"{where}: transition {i} keeps its tests on another step than the source")
            after = next((k for k in range(i + 1, len(state["transitions"])) if k not in removed), None)
            composes.append({"entityPath": [], "state": state["name"], "stateId": state["stateId"],
                             "beforeStockIndex": after, "target": entry["newTarget"], "targetId": new,
                             "input": {"stateId": state["stateId"], "state": state["name"], "transition": i,
                                       "targetId": old},
                             "tests": {"stateId": source["stateId"], "state": source["name"], "transition": j,
                                       "targetId": new, "step": step},
                             "testsStep": step, "dropTests": [], "buttons": []})
            deletes.append({"entityPath": [], "state": state["name"], "stateId": state["stateId"], "stockIndex": i,
                            "target": entry["target"], "targetId": old})
    if not composes:
        raise cp.PresetError("transition-tweaks preset has no changes")
    return {"edits": [], "transitionDeletes": deletes, "transitionComposeInserts": composes}
