"""Compile readable movement presets into low-level stager patch JSON.

A preset (``presets/<character>/<name>.preset.json``) holds only human
settings: state and move names, tick counts, distances and speeds. This
script reads the stock FOIT from GAME, finds every state, frame expression
and transition by name and shape, checks the stock values the edits expect,
and writes ``PROFILE/<character>/<name>.json`` in the format
``stage_stun.py`` reads. After a game update, run it again: if a name or
pattern no longer matches exactly once, it stops and says which.

    py -3 SkugPatcher/patcher/compile_preset.py GAME PRESET [PRESET ...] --profile DIR

Each preset ``kind`` has one compiler in ``KINDS``.
"""

import argparse
import hashlib
import json
from pathlib import Path
import struct
import sys
import tempfile

from discover_hits import default_reader, load_reader
import foit_structure
import frame_replaces
import frame_scripts
import hit_prepends
import stage_stun

FORMAT = "skug-preset"
SPEED_VARIABLE = 159      # vertical velocity, up positive
SIDEWAYS_VARIABLE = 158   # horizontal velocity
SAVED_SIDEWAYS = 176      # horizontal velocity saved on double-jump entry
POSITION_VARIABLE = 161   # vertical position, up positive
JUMP_DIRECTION = 168      # double-jump direction latched by the script: -1 back, 1 forward
ASSIGN, ADD, SUBTRACT = 1, 2, 3
LESS, GREATER = 16, 17    # comparison opcodes


class PresetError(ValueError):
    pass


def bits(value):
    return struct.unpack("<I", struct.pack("<f", float(value)))[0]


def number(value):
    return struct.unpack("<f", value.to_bytes(4, "little"))[0]


class Asset:
    """Stock FOIT of one character, with name lookups."""

    def __init__(self, reader, game, character):
        folder = game / "data01"
        path, offset, size = stage_stun.locate_character(reader, folder, character)
        with path.open("rb") as stream:
            stream.seek(offset)
            self.foit = stream.read(size)
        if len(self.foit) != size:
            raise PresetError("Truncated character data")
        self.art_size = len(reader.first_asset(
            folder, ["characters-art.gfs", "characters-art-retail.gfs"], f"characters/{character}.art"))
        self._index(reader, game)

    def with_foit(self, data):
        """Index a reconstructed base using the same art bank as stock."""
        asset = Asset.__new__(Asset)
        asset.foit, asset.art_size = data, self.art_size
        asset._index(self.reader, self.game)
        return asset

    def _index(self, reader, game):
        self.sha256 = hashlib.sha256(self.foit).hexdigest()
        self.reader = reader
        self.game = game
        self.parts = frame_scripts.catalog(reader, self.foit, self.art_size)
        tables, _ = foit_structure.walk(reader, self.foit, self.art_size)
        self.root = next(t for t in tables if t["entityPath"] == ())

    def state(self, name):
        found = [s for s in self.root["states"] if s["name"] == name]
        if len(found) != 1:
            raise PresetError(f"State {name!r} found {len(found)} times (expected once)")
        return found[0]

    def part(self, state, frame, part=0):
        found = [p for p in self.parts if p["entityPath"] == () and p["stateId"] == state["stateId"]
                 and p["frame"] == frame and p["part"] == part]
        if len(found) != 1:
            raise PresetError(f"{state['name']} frame {frame} part {part} is missing")
        return found[0]

    def state_parts(self, state):
        return [p for p in self.parts if p["entityPath"] == () and p["stateId"] == state["stateId"]]


def find_one(items, what):
    if len(items) != 1:
        raise PresetError(f"{what}: found {len(items)} matches (expected exactly one)")
    return items[0]


def expressions_where(part, test):
    return [(index, e) for index, e in enumerate(part["expressions"]) if not e["comparison"] and test(e)]


def selector(state, frame, part=0):
    return {"entityPath": [], "stateId": state["stateId"], "state": state["name"], "frame": frame, "part": part}


def script_edit(state, frame, index, expression, operand, value):
    return {**selector(state, frame), "expression": index, "opcode": expression["opcode"],
            "destination": expression["destination"][1], "operand": operand,
            "expectedBits": expression[operand][1], "valueBits": bits(value)}


def compile_double_jump_dip(asset, preset):
    """Dip before the double-jump rise, momentum handoff and air-normal cancels."""
    dip, rise, cancels = preset["dip"], preset["rise"], preset["cancels"]
    frames, steps, ticks = dip["frames"], dip["steps"], dip["ticksPerFrame"]
    if (not frames or len(frames) != len(steps) or type(ticks) is not int or not 1 <= ticks <= 65535
            or any(type(f) is not int or f < 1 for f in frames) or frames != sorted(set(frames))):
        raise PresetError("dip needs increasing frames >= 1, one step per frame and integer ticksPerFrame")
    state = asset.state(dip["state"])
    handoff = [-float(step) / ticks for step in steps]
    first_speed = dip.get("firstTickSpeed")
    first_speed = handoff[0] if first_speed is None else float(first_speed)

    def is_speed_set(e):
        return (e["opcode"] == ASSIGN and e["destination"] == (1, SPEED_VARIABLE)
                and e["left"][0] == 0 and e["right"] == (0, 0))

    def is_step(e):
        return (e["opcode"] == SUBTRACT and e["destination"] == (1, POSITION_VARIABLE)
                and e["left"] == (1, POSITION_VARIABLE) and e["right"][0] == 0)

    entry_frame = frames[0] - 1
    entry = asset.part(state, entry_frame)
    speed_index, speed_expr = find_one(expressions_where(entry, is_speed_set),
                                       f"{state['name']} frame {entry_frame}: constant vertical speed write")
    find_one(expressions_where(entry, lambda e: e["opcode"] == ASSIGN and e["destination"] == (1, SAVED_SIDEWAYS)
                               and e["left"] == (1, SIDEWAYS_VARIABLE)),
             f"{state['name']} frame {entry_frame}: saved sideways speed")

    script_edits = [script_edit(state, entry_frame, speed_index, speed_expr, "left", first_speed)]
    expression_inserts, duration_edits = [], []
    dip_parts = [asset.part(state, frame) for frame in frames]
    step_source = None
    for frame, part, step in zip(frames, dip_parts, steps):
        matches = expressions_where(part, is_step)
        if matches:
            index, expression = find_one(matches, f"{state['name']} frame {frame}: vertical position step")
            script_edits.append(script_edit(state, frame, index, expression, "right", step))
            step_source = step_source or (frame, index, expression)
        elif part["expressions"]:
            raise PresetError(f"{state['name']} frame {frame}: no position step and the part is not empty")
    if step_source is None:
        raise PresetError(f"{state['name']}: no dip frame has a vertical position step to copy")

    sideways = None
    if dip.get("carrySideways", False):
        found = [(p, i, e) for p in asset.state_parts(state) for i, e in expressions_where(
            p, lambda e: e["opcode"] == ASSIGN and e["destination"] == (1, SIDEWAYS_VARIABLE)
            and e["left"] == (1, SAVED_SIDEWAYS))]
        sideways = find_one(found, f"{state['name']}: restore of the saved sideways speed")

    for frame, part, step in zip(frames, dip_parts, steps):
        if not part["expressions"]:
            source_frame, source_index, source = step_source
            expression_inserts.append({**selector(state, frame), "index": 0, "sourceFrame": source_frame,
                                       "sourcePart": 0, "sourceExpression": source_index,
                                       "opcode": SUBTRACT, "destination": POSITION_VARIABLE,
                                       "operand": "right", "expectedBits": source["right"][1],
                                       "valueBits": bits(step)})
    for frame, part, speed in zip(frames, dip_parts, handoff):
        count = max(len(part["expressions"]), 1)
        expression_inserts.append({**selector(state, frame), "index": count, "sourceFrame": entry_frame,
                                   "sourcePart": 0, "sourceExpression": speed_index, "opcode": ASSIGN,
                                   "destination": SPEED_VARIABLE, "operand": "left",
                                   "expectedBits": speed_expr["left"][1], "valueBits": bits(speed)})
        if sideways:
            source_part, source_index, _ = sideways
            expression_inserts.append({**selector(state, frame), "index": count + 1,
                                       "sourceFrame": source_part["frame"], "sourcePart": source_part["part"],
                                       "sourceExpression": source_index, "opcode": ASSIGN,
                                       "destination": SIDEWAYS_VARIABLE, "operand": None,
                                       "expectedBits": None, "valueBits": None})
        if part["duration"] != ticks:
            duration_edits.append({**selector(state, frame), "expected": part["duration"], "value": ticks})

    rises = [(p, i, e) for p in asset.state_parts(state) if p["part"] == 0 and p["frame"] is not None
             and p["frame"] > frames[-1] for i, e in expressions_where(
                 p, lambda e: e["opcode"] == ADD and e["destination"] == (1, SPEED_VARIABLE)
                 and e["left"][0] == 0 and e["right"][0] == 0)]
    rise_part, rise_index, rise_expr = find_one(rises, f"{state['name']}: rise speed (constant + constant)")
    script_edits.append(script_edit(state, rise_part["frame"], rise_index, rise_expr, "left",
                                    float(rise["speed"]) - number(rise_expr["right"][1])))

    source_state = asset.state(cancels["from"])
    names = [s["name"] for s in asset.root["states"]]
    transition_inserts = []
    base = len(state["transitions"])
    for offset, move in enumerate(cancels["moves"]):
        target = asset.state(move)
        index = find_one([i for i, t in enumerate(source_state["transitions"]) if t["target"] == target["stateId"]],
                         f"{source_state['name']}: transition to {move}")
        if any(t["target"] == target["stateId"] for t in state["transitions"]):
            raise PresetError(f"{state['name']} already has a transition to {move}")
        transition_inserts.append({"entityPath": [], "state": state["name"], "stateId": state["stateId"],
                                   "index": base + offset, "sourceState": source_state["name"],
                                   "sourceStateId": source_state["stateId"], "sourceTransition": index,
                                   "target": names[target["stateId"]], "targetId": target["stateId"]})
    result = {"edits": [], "frameScriptEdits": script_edits, "frameExpressionInserts": expression_inserts,
              "frameDurationEdits": duration_edits, "transitionInserts": transition_inserts}
    if dip.get("reverseCancelsMomentum"):
        result["framePartBuildInserts"] = _reverse_jump_parts(asset, state, rise_part["frame"], entry_frame,
                                                              frames, ticks)
    if preset.get("flashFrom"):
        source = asset.state(preset["flashFrom"])
        result["stateAppends"] = [{"kind": "jumpFlash", "source": source["name"], "target": state["name"],
                                   "frame": preset["flashFrame"], "ownerTag": preset["flashOwnerTag"],
                                   "finishAfterCancel": preset["finishAfterCancel"],
                                   "offset": preset["flashOffset"], "anchor": preset["flashAnchor"],
                                   "sounds": preset["flashSounds"]}]
    return result


def _reverse_jump_parts(asset, state, rise_frame, entry_frame, frames, ticks):
    """Replace the saved sideways speed when the double jump goes against it.

    The script latches the held direction in v168 (-1 back, 1 forward). On the
    rise frame it turns that into a sideways speed; the same speed is used here,
    from the frame that saves the old one until the end of the dip, so a cancel
    moves the way the double jump was input. A neutral or matching direction
    leaves the saved speed alone. The dip frames are covered because the
    direction can still latch there.
    """
    saved, sideways, latch = [1, SAVED_SIDEWAYS], [1, SIDEWAYS_VARIABLE], [1, JUMP_DIRECTION]
    builds = []
    for against, along in ((LESS, GREATER), (GREATER, LESS)):
        source = find_one([p for p in asset.state_parts(state) if p["frame"] == rise_frame and p["condition"]
                           and [(t["opcode"], t["left"], t["destination"]) for s in p["condition"]["steps"]
                                for t in s["tests"]] == [(against, tuple(latch), (0, 0))]],
                          f"{state['name']} frame {rise_frame}: directional sideways speed")
        _, speed = find_one(expressions_where(source, lambda e: e["opcode"] == ASSIGN and e["left"][0] == 0
                                              and e["destination"] == tuple(sideways)),
                            f"{state['name']} frame {rise_frame}: sideways speed constant")
        value = _const(number(speed["left"][1]))
        build = _builder(asset, None, selector(state, rise_frame, source["part"]))
        for frame in [entry_frame, *frames]:
            edit = build(state, frame, [_assign(saved, value), _assign(sideways, value)],
                         tests=[_test(latch, against, 0), _test(saved, along, 0)])
            edit["condition"] = {k: v for k, v in edit["condition"].items() if k != "entityPath"}
            if frame != entry_frame:
                edit["duration"] = ticks   # the last holding part sets the frame's length
            builds.append(edit)
    return builds


def _marie_part(asset, state, frame, expressions, tests=()):
    template = _blank_template(asset, None, asset.state("s.HK"), 7)
    return _builder(asset, None, template)(state, frame, expressions, tests)


PHYSICS_VARIABLE = 59     # movement/physics mode written by frame scripts


def compile_grounded_backdash(asset, preset):
    """Keep a hopping backdash on the ground and give it grounded hit and cancel transitions.

    In each listed state: every constant write of the physics mode becomes
    ``physicsMode``, every constant vertical-speed write becomes 0 and every
    ``v161 +/- constant`` height step becomes 0. The ``hits`` moves are copied
    (in that order) from ``hits.from`` and placed just before the state's own
    first transition to ``hits.before``; every transition from
    ``cancels.from`` to each ``cancels.moves`` target is appended at the end.
    """
    states = [asset.state(name) for name in preset["states"]]
    mode, hits, cancels = preset["physicsMode"], preset["hits"], preset["cancels"]
    if type(mode) is not int or not states:
        raise PresetError("grounded-backdash needs states and an integer physicsMode")
    names = [s["name"] for s in asset.root["states"]]

    def is_mode(e):
        return e["opcode"] == ASSIGN and e["destination"] == (1, PHYSICS_VARIABLE) and e["left"][0] == 0

    def is_speed(e):
        return e["opcode"] == ASSIGN and e["destination"] == (1, SPEED_VARIABLE) and e["left"][0] == 0

    def is_step(e):
        return (e["opcode"] in (ADD, SUBTRACT) and e["destination"] == (1, POSITION_VARIABLE)
                and e["left"] == (1, POSITION_VARIABLE) and e["right"][0] == 0)

    script_edits = []
    for state in states:
        found = 0
        for part in asset.state_parts(state):
            if part["part"] != 0 or part["frame"] is None:
                continue
            for index, e in enumerate(part["expressions"]):
                if e["comparison"]:
                    continue
                if is_mode(e) and e["left"][1] != bits(mode):
                    script_edits.append(script_edit(state, part["frame"], index, e, "left", mode))
                elif is_speed(e) and e["left"][1] != bits(0):
                    script_edits.append(script_edit(state, part["frame"], index, e, "left", 0))
                elif is_step(e) and e["right"][1] != bits(0):
                    script_edits.append(script_edit(state, part["frame"], index, e, "right", 0))
                else:
                    continue
                found += 1
        if not found:
            raise PresetError(f"{state['name']}: no physics-mode, vertical-speed or height-step constant to change")

    def copies(source, moves, single):
        result = []
        for move in moves:
            target = asset.state(move)
            indexes = [i for i, t in enumerate(source["transitions"]) if t["target"] == target["stateId"]]
            if single:
                indexes = [find_one(indexes, f"{source['name']}: transition to {move}")]
            elif not indexes:
                raise PresetError(f"{source['name']}: no transition to {move}")
            result += [(i, target) for i in indexes]
        return result

    def insert(state, index, source, item):
        i, target = item
        return {"entityPath": [], "state": state["name"], "stateId": state["stateId"], "index": index,
                "sourceState": source["name"], "sourceStateId": source["stateId"], "sourceTransition": i,
                "target": names[target["stateId"]], "targetId": target["stateId"]}

    hit_source, cancel_source = asset.state(hits["from"]), asset.state(cancels["from"])
    hit_items = copies(hit_source, hits["moves"], True)
    cancel_items = copies(cancel_source, cancels["moves"], False)
    before = asset.state(hits["before"])
    transition_inserts, appended = [], []
    for state in states:
        point = find_one([i for i, t in enumerate(state["transitions"]) if t["target"] == before["stateId"]][:1],
                         f"{state['name']}: transition to {hits['before']}")
        transition_inserts += [insert(state, point + k, hit_source, item) for k, item in enumerate(hit_items)]
        for _, target in cancel_items:
            if any(t["target"] == target["stateId"] for t in state["transitions"]):
                raise PresetError(f"{state['name']} already has a transition to {target['name']}")
        base = len(state["transitions"]) + len(hit_items)
        appended += [insert(state, base + k, cancel_source, item) for k, item in enumerate(cancel_items)]
    return {"edits": [], "frameScriptEdits": script_edits, "transitionInserts": transition_inserts + appended}


SUPER_CANCEL = 133
SCREEN_SHAKE = 63
ADVANCE_VARIABLE = 58     # 1 = the move updater leaves this frame within the tick
STATE_LOCAL = 32          # operand kind of state-local flags (k32:<float index>)
EQUALS, NOT_ZERO, DIGIT_TEST = 18, 21, 65


def compile_empty_shot_speed(asset, preset):
    """Shorten the no-rounds branch of shots that test their ammo in a state-local flag.

    Each shot state sets local flag 0 to 1 at frame 0 when it has rounds.
    Parts gated on ``local0 == 0`` that only write ``v58 = 1`` make a frame end
    at once when empty (the asset's own pattern). This kind copies that part
    onto every later timed frame the empty branch still plays, after the
    first ``emptyTicks`` ticks, so only the empty branch gets shorter. Timing
    model (see EVIDENCE.md): at frame entry every part whose condition holds
    runs; a ``v58 = 1`` write in any of them ends the frame in the same tick,
    otherwise the last holding part's duration is the frame's length. For the
    empty branch, ``local0 == 0`` holds, ``local0 != 0`` and the round-type
    digit test (opcode 65) do not.
    """
    target = preset["emptyTicks"]
    if type(target) is not int or target < 1:
        raise PresetError("emptyTicks must be a positive integer")
    # Optional "emptyFlag" [kind, variable]: the has-rounds flag the shots test
    # (default: state-local flag 0, as the ground shots use; the air shots use v169).
    flag = tuple(preset.get("emptyFlag", [STATE_LOCAL, 0]))

    def is_advance(e):
        return (not e["comparison"] and e["opcode"] == ASSIGN and e["destination"] == (1, ADVANCE_VARIABLE)
                and e["left"] == (0, bits(1)))

    def empty_holds(part):
        condition = part["condition"]
        if condition is None:
            return True
        tests = [t for step in condition["steps"] for t in step["tests"]]
        if any(b != 10 for step in condition["steps"] for b in step["buttons"]) or len(condition["steps"]) != 1:
            return None
        unknown = False
        for t in tests:
            if t["left"] == flag and t["opcode"] == EQUALS and t["destination"] == (0, 0):
                continue
            if t["left"] == flag and t["opcode"] == NOT_ZERO:
                return False
            if t["opcode"] == DIGIT_TEST and t["left"][0] == 1:
                return False
            unknown = True
        return None if unknown else True

    result = []
    for name in preset["states"]:
        state = asset.state(name)
        frames = {}
        for part in asset.state_parts(state):
            if part["frame"] is not None:
                frames.setdefault(part["frame"], []).append(part)
        skip = [(frame, part) for frame, parts in frames.items() for part in parts[1:]
                if empty_holds(part) and part["condition"] is not None
                and [t["left"] for s in part["condition"]["steps"] for t in s["tests"]] == [flag]
                and len(part["expressions"]) == 1 and is_advance(part["expressions"][0])
                and part["duration"] == 1]
        if not skip:
            raise PresetError(f"{name}: no 'if no rounds: v58 = 1' part to copy")
        source_frame, source = skip[0]
        elapsed, inserts = 0, []
        for frame in sorted(frames):
            holding, undecided = [], []
            for part in frames[frame]:
                holds = empty_holds(part)
                if holds is None:
                    undecided.append(part)
                    continue
                if holds:
                    holding.append(part)
            # An undecided part matters only if no holding part already ends the frame at once.
            if not any(is_advance(e) for p in holding for e in p["expressions"]):
                for part in undecided:
                    if is_advance_any(part, is_advance) or part["duration"] != frames[frame][0]["duration"]:
                        raise PresetError(f"{name} frame {frame} part {part['part']}: condition cannot be decided")
            ticks = 0 if any(is_advance(e) for p in holding for e in p["expressions"]) else holding[-1]["duration"]
            if not ticks:
                continue
            if elapsed + ticks <= target:
                elapsed += ticks
            else:
                inserts.append({"entityPath": [], "stateId": state["stateId"], "state": name, "frame": frame,
                                "sourceFrame": source_frame, "sourcePart": source["part"]})
        if elapsed != target:
            raise PresetError(f"{name}: the empty branch's frames add up to {elapsed} ticks before the cut, "
                              f"not {target}")
        result += inserts
    # Optional "air" group: more shot states with their own tick target and flag.
    if "air" in preset:
        result += compile_empty_shot_speed(asset, {**preset["air"]})["framePartInserts"]
    return {"edits": [], "framePartInserts": result}


def is_advance_any(part, is_advance):
    return any(is_advance(e) for e in part["expressions"])


BUTTONS = {"LP": 0, "MP": 1, "HP": 2, "LK": 3, "MK": 4, "HK": 5}
METER = (25, 66)          # shared meter slot written by supers (k25:66)
PRESSED, IGNORED, NOT_HELD = 2, 10, 8   # condition button codes (8: not held, as in intro-pose picks)
HELD = 3   # held (as in the intro-pose picks)
PAIR_BUTTONS = {**BUTTONS, "P": 7, "KK": 8, "PP": 9, "KKK": 10}


def _tests(asset, edge):
    import transition_edits
    condition = transition_edits.parse_condition(asset.reader, asset.foit, edge["start"] + 2)
    steps = [(i, s) for i, s in enumerate(condition["steps"]) if s["tests"]]
    return condition, steps


def _left_of(record):
    import transition_edits
    return transition_edits._left(record)


def compile_parting_gift_623p(asset, preset):
    """Parting Gift as a 623+P special: new input, no meter, no flash, no-stun attach, held-P fake.

    * Every state's contiguous block of 236PP transitions to the super's entry
      states is deleted and replaced, in the same place, by composed
      transitions to ``super.entry``: the input of each ``input.from`` ->
      ``input.target`` record (a 623 + kick motion) with the kick replaced by
      each of ``buttons``, carrying that state's own plant tests (minus the
      meter test) and detonate tests.
    * Meter: constant ``meter -= c`` writes in the listed states become 0.
    * Super flash: constant writes of v71 (super level) and v72 (in-super flag)
      in the plant and detonate start states become 0.
    * Detonation: the hold loop gets a copy of its own button-detonate
      transition with the button requirement removed (detonates once the loop
      arms), and its meter drain becomes 0. The detonation's trigger write
      (v176 = c) becomes 0 and a new part on the same frame writes c only when
      none of ``fake.buttons`` is held.
    * Bomb hit: reaction, hitstun and hitstop constants of the airborne bomb's
      hit scripts are set; the hit still connects, so the bomb still sticks.
    """
    import transition_edits
    names = [s["name"] for s in asset.root["states"]]
    entry = asset.state(preset["super"]["entry"])
    removed = {asset.state(name)["stateId"] for name in preset["super"]["inputTargets"]}
    meter_var = preset["meterVariable"]

    # Input sources: input.from -> input.target records whose test step presses the kick.
    source_state = asset.state(preset["input"]["from"])
    kick = BUTTONS[preset["input"]["kick"]]
    inputs = []
    for index, edge in enumerate(source_state["transitions"]):
        if names[edge["target"]] != preset["input"]["target"]:
            continue
        condition, steps = _tests(asset, edge)
        if len(steps) != 1 or condition["steps"][steps[0][0]]["buttons"][kick] != PRESSED:
            continue
        inputs.append((index, edge, steps[0][0], condition))
    if not inputs:
        raise PresetError(f"No {preset['input']['from']} -> {preset['input']['target']} input with {preset['input']['kick']}")
    for _, _, step, condition in inputs:
        if any(condition["steps"][step]["buttons"][BUTTONS[b]] != IGNORED for b in preset["buttons"]):
            raise PresetError("Input source already uses one of the new buttons")

    deletes, composes = [], []
    superOnly = []
    for state in asset.root["states"]:
        block = [i for i, t in enumerate(state["transitions"]) if t["target"] in removed]
        if not block:
            continue
        if block != list(range(block[0], block[-1] + 1)):
            raise PresetError(f"{state['name']}: the super's input transitions are not one block")
        plant = detonate = None
        for i in block:
            edge = state["transitions"][i]
            if edge["target"] != entry["stateId"]:
                continue
            condition, steps = _tests(asset, edge)
            if len(steps) != 1 or steps[0][0] != 0:
                continue
            records = transition_edits.split_expressions(condition["steps"][0]["tests"])
            meter = [k for k, r in enumerate(records) if r[3] & 1 and _left_of(r) == (1, meter_var)]
            # Specials do not test the super-cancel variable; keeping it would let a lower special win.
            drops = [{"index": k, "opcode": r[4], "variable": v} for v in (meter_var, SUPER_CANCEL)
                     for k, r in enumerate(records) if r[3] & 1 and _left_of(r) == (1, v)]
            if meter and plant is None:
                plant = (i, drops)
            elif not meter and detonate is None:
                detonate = (i, drops)
        if plant is None or detonate is None:
            raise PresetError(f"{state['name']}: no plant (meter-tested) and detonate {entry['name']} record to copy tests from")
        for i in block:
            deletes.append({"entityPath": [], "state": state["name"], "stateId": state["stateId"], "stockIndex": i,
                            "target": names[state["transitions"][i]["target"]],
                            "targetId": state["transitions"][i]["target"]})
        anchor = block[-1] + 1 if block[-1] + 1 < len(state["transitions"]) else None
        # Optional "specialStatesOnly": the new input goes only where her other specials can
        # be done (states with a route to input.target); elsewhere (other specials' super
        # cancel windows) the super's input is just removed.
        if preset["input"].get("specialStatesOnly") and not any(
                names[t["target"]] == preset["input"]["target"] for t in state["transitions"]):
            superOnly.append(state["name"])
            continue
        for tests_index, drop in (plant, detonate):
            for index, edge, step, _ in inputs:
                for button in preset["buttons"]:
                    composes.append({
                        "entityPath": [], "state": state["name"], "stateId": state["stateId"],
                        "beforeStockIndex": anchor, "target": entry["name"], "targetId": entry["stateId"],
                        "input": {"stateId": source_state["stateId"], "state": source_state["name"],
                                  "transition": index, "targetId": edge["target"]},
                        "tests": {"stateId": state["stateId"], "state": state["name"], "transition": tests_index,
                                  "targetId": entry["stateId"], "step": 0},
                        "testsStep": step, "dropTests": drop,
                        "buttons": [{"step": step, "button": kick, "expected": PRESSED, "value": IGNORED},
                                    {"step": step, "button": BUTTONS[button], "expected": IGNORED, "value": PRESSED}]})

    script_edits = []

    def constant_writes(state, test):
        found = []
        for part in asset.state_parts(state):
            for index, e in enumerate(part["expressions"]):
                if not e["comparison"] and test(e):
                    found.append((part, index, e))
        return found

    def edit(state, part, index, e, operand, value, kind=1):
        item = {"entityPath": [], "stateId": state["stateId"], "state": state["name"], "frame": part["frame"],
                "part": part["part"], "expression": index, "opcode": e["opcode"], "destination": e["destination"][1],
                "operand": operand, "expectedBits": e[operand][1], "valueBits": bits(value)}
        if kind != 1:
            item["destinationKind"] = kind
        return item

    for name in preset["meterStates"]:
        state = asset.state(name)
        found = constant_writes(state, lambda e: e["opcode"] == SUBTRACT and e["destination"] == METER
                                and e["left"] == METER and e["right"][0] == 0 and e["right"][1] != 0)
        if not found:
            raise PresetError(f"{name}: no constant meter spend")
        script_edits += [edit(state, p, i, e, "right", 0, METER[0]) for p, i, e in found]
    for name in preset["flashStates"]:
        state = asset.state(name)
        found = constant_writes(state, lambda e: e["destination"] in ((1, 71), (1, 72)) and e["left"][0] == 0
                                and e["left"][1] != 0 and (e["opcode"] == ASSIGN
                                                          or (e["opcode"] == 15 and e["right"] == (1, 71))))
        if not found:
            raise PresetError(f"{name}: no super level / in-super write")
        script_edits += [edit(state, p, i, e, "left", 0) for p, i, e in found]

    loop = asset.state(preset["detonation"]["loop"])
    final = asset.state(preset["detonation"]["state"])
    drains = constant_writes(loop, lambda e: e["opcode"] == SUBTRACT and e["destination"] == METER
                             and e["left"] == METER and e["right"][0] == 0 and e["right"][1] != 0)
    if len(drains) != 1 or drains[0][0]["frame"] is not None:
        raise PresetError(f"{loop['name']}: expected one meter drain in its tick handler")
    script_edits += [edit(loop, p, i, e, "right", 0, METER[0]) for p, i, e in drains]
    armed = []
    for index, t in enumerate(loop["transitions"]):
        if t["target"] != final["stateId"]:
            continue
        condition, steps = _tests(asset, t)
        pressed = [b for b in range(15) for s in condition["steps"] if s["buttons"][b] == PRESSED]
        if len(steps) == 1 and len(pressed) == 1:
            armed.append((index, steps[0][0], pressed[0]))
    if not armed:
        raise PresetError(f"{loop['name']}: no button-press detonation to copy")
    index, step, button = armed[0]
    composes.append({"entityPath": [], "state": loop["name"], "stateId": loop["stateId"], "beforeStockIndex": index,
                     "target": final["name"], "targetId": final["stateId"],
                     "input": {"stateId": loop["stateId"], "state": loop["name"], "transition": index,
                               "targetId": final["stateId"]},
                     "tests": None, "testsStep": None, "dropTests": [],
                     "buttons": [{"step": step, "button": button, "expected": PRESSED, "value": IGNORED}]})
    trigger = constant_writes(final, lambda e: e["opcode"] == ASSIGN and e["destination"] == (1, preset["detonation"]["triggerVariable"])
                              and e["left"][0] in (0, 36) and e["left"][1] != 0)
    if len(trigger) != 1 or trigger[0][0]["part"] != 0:
        raise PresetError(f"{final['name']}: expected one constant detonation trigger write")
    part, tindex, texpr = trigger[0]
    trigger_edit = edit(final, part, tindex, texpr, "left", 0)
    if texpr["left"][0] != 0:
        trigger_edit["operandKind"] = texpr["left"][0]
    script_edits.append(trigger_edit)
    # Condition template: a conditional part with no input and one state-local test (the shots' empty skip).
    template = asset.state(preset["fake"]["conditionFrom"])
    candidates = [p for p in asset.state_parts(template) if p["part"] >= 1 and p["condition"]
                  and len(p["condition"]["steps"]) == 1
                  and all(b == IGNORED for b in p["condition"]["steps"][0]["buttons"])
                  and [t["left"] for t in p["condition"]["steps"][0]["tests"]] == [(STATE_LOCAL, 0)]]
    if not candidates:
        raise PresetError(f"{template['name']}: no conditional part to use as a condition template")
    cond = candidates[0]
    test = cond["condition"]["steps"][0]["tests"][0]
    builds = [{"entityPath": [], "stateId": final["stateId"], "state": final["name"], "frame": part["frame"],
               "condition": {"stateId": template["stateId"], "state": template["name"], "frame": cond["frame"],
                             "part": cond["part"]},
               "dropTests": [{"step": 0, "index": 0, "opcode": test["opcode"], "kind": STATE_LOCAL, "variable": 0}],
               "buttons": [{"step": 0, "button": BUTTONS[b], "expected": IGNORED, "value": NOT_HELD}
                           for b in preset["fake"]["buttons"]],
               "conditionFlags": 0,   # read the buttons (flag 4 would ignore them)
               "expression": {"frame": part["frame"], "part": 0, "expression": tindex, "opcode": ASSIGN,
                              "destination": preset["detonation"]["triggerVariable"], "valueBits": texpr["left"][1]}}]

    # Bomb hit scripts.
    bomb = preset["bomb"]
    hits = []
    sprites, offset = asset.reader.frame_table(asset.foit, asset.art_size)
    asset.reader.read_move_table(asset.reader.Cursor(asset.foit, offset), len(asset.foit), len(sprites), True,
                                 hit_catalog=hits)
    targets = [h for h in hits if h["entityPath"] and h["entityPath"][-1][1] == bomb["entity"]
               and h["state"] == bomb["state"]]
    if not targets:
        raise PresetError(f"No hits in {bomb['entity']} {bomb['state']}")
    values = {52: bomb["hitstop"], 53: bomb["hitstun"], 93: bomb["reaction"]}
    hit_edits = []
    for hit in targets:
        for script in hit["hitScriptData"]["scripts"]:
            for index, e in enumerate(script["expressions"]):
                dest = e["destination"]
                if e["comparison"] or dest[0] != 1 or dest[1] not in values or e["left"][0] != 0:
                    continue
                if e["opcode"] == ASSIGN and e["right"] == (0, 0) or e["opcode"] in (14, 15) and e["right"] == (1, 7):
                    extra = {}
                elif e["opcode"] in (14, 15) and e["right"][0] == 1:
                    extra = {"expectedRight": [1, e["right"][1]]}
                else:
                    continue
                target_value = values[dest[1]]
                if dest[1] == 93 and number(e["left"][1]) != bomb["staggerReaction"]:
                    continue   # only the stagger reaction changes; other reactions stay
                if e["left"][1] == bits(target_value):
                    continue
                hit_edits.append({"entityPath": [list(item) for item in hit["entityPath"]], "stateId": hit["stateId"],
                                  "state": hit["state"], "frame": hit["frame"], "part": hit["part"],
                                  "slot": script["slot"], "expression": index, "destination": dest[1],
                                  "expectedBits": e["left"][1], "valueBits": bits(target_value), **extra})
    # --- Special-like follow-ups (each optional in the preset) ---
    import hit_fields
    duration_edits, contact_edits, field_edits, stun_edits, transition_inserts = [], [], [], [], []

    # Frame durations: shorten the held poses that used to play under the super freeze.
    for item in preset.get("durations", []):
        state = asset.state(item["state"])
        parts = [p for p in asset.state_parts(state) if p["frame"] == item["frame"] and p["part"] == 0]
        if len(parts) != 1:
            raise PresetError(f"{item['state']} frame {item['frame']}: no timed part 0")
        timed = parts[0]
        if timed["duration"] == item["value"]:
            continue
        duration_edits.append({"entityPath": [], "stateId": state["stateId"], "state": state["name"],
                               "frame": item["frame"], "part": 0, "expected": timed["duration"],
                               "value": item["value"]})

    # Invulnerability: constant writes to the invulnerability variable become 0.
    invuln = preset.get("invulnerability")
    if invuln:
        for name in invuln["states"]:
            state = asset.state(name)
            found = constant_writes(state, lambda e: e["destination"] == (1, invuln["variable"]) and e["left"][0] == 0
                                    and e["left"][1] != 0 and e["opcode"] in (ASSIGN, 14, 15))
            if not found:
                raise PresetError(f"{name}: no invulnerability write")
            script_edits += [edit(state, p, i, e, "left", 0) for p, i, e in found]

    # Fake: a held punch at the decision tick skips the hold after the trigger frame,
    # and (still the same tick on the fake path) shortens a later hold.
    fake = preset["fake"]
    if "skipFrame" in fake:
        advance = constant_writes(final, lambda e: e["opcode"] == ASSIGN and e["destination"] == (1, ADVANCE_VARIABLE)
                                  and e["left"] == (0, bits(1)))
        advance = [x for x in advance if x[0]["frame"] == part["frame"] and x[0]["part"] == 0]
        filler = constant_writes(final, lambda e: e["opcode"] == ASSIGN and e["destination"] == (1, fake["filler"])
                                 and e["left"] == (0, 0))
        if len(advance) != 1 or not filler:
            raise PresetError(f"{final['name']}: no frame-advance / filler write to copy")
        held = []
        for frame, expression, duration in ((fake["skipFrame"], advance[0], None),
                                            (fake["shortenFrame"], filler[0], fake["shortenTo"])):
            for b in fake["buttons"]:
                item = {"entityPath": [], "stateId": final["stateId"], "state": final["name"], "frame": frame,
                        "condition": builds[0]["condition"], "dropTests": builds[0]["dropTests"],
                        "buttons": [{"step": 0, "button": BUTTONS[b], "expected": IGNORED, "value": HELD}],
                        "conditionFlags": 0,
                        "expression": {"frame": expression[0]["frame"], "part": expression[0]["part"],
                                       "expression": expression[1], "opcode": ASSIGN,
                                       "destination": expression[2]["destination"][1], "valueBits": None}}
                if duration is not None:
                    item["duration"] = duration
                held.append(item)
        builds += held

    # Super cancels: copy a special's super transitions onto the end of the plant/detonate states.
    cancel = preset.get("superCancel")
    if cancel:
        source = asset.state(cancel["from"])
        wanted = {asset.state(n)["stateId"] for n in cancel["targets"]}
        items = [(i, t) for i, t in enumerate(source["transitions"]) if t["target"] in wanted]
        if not items:
            raise PresetError(f"{source['name']}: no super transitions")
        for name in cancel["states"]:
            state = asset.state(name)
            if any(t["target"] in wanted for t in state["transitions"]):
                raise PresetError(f"{name} already has a super transition")
            base = len(state["transitions"])
            transition_inserts += [{"entityPath": [], "state": state["name"], "stateId": state["stateId"],
                                    "index": base + k, "sourceState": source["name"],
                                    "sourceStateId": source["stateId"], "sourceTransition": i,
                                    "target": names[t["target"]], "targetId": t["target"]}
                                   for k, (i, t) in enumerate(items)]

    # Fuse: hold the bomb while her, her point partner's or the opponent's super flash is up.
    # Parts run every tick, so not advancing is enough on the wait frame (stock holds there
    # until a throw ends). A flash that starts on the tick the bomb leaves it is caught on the
    # second hit frame, which also needs a duration and must not restart its screen shake.
    hold = preset.get("flashHold")
    if hold:
        table = _table_with(asset, hold["state"])
        state = _entity_state(table, hold["state"])
        fuse = _builder(asset, table, _blank_template(asset, table, _entity_state(table, hold["templateState"]), 0))
        for frame in (hold["waitFrame"], hold["hitFrame"]):
            for kind in hold["ownerKinds"]:
                writes = [ADVANCE_VARIABLE] + ([SCREEN_SHAKE] if frame == hold["hitFrame"] else [])
                item = fuse(state, frame, [_assign([1, v], _const(0)) for v in writes],
                            tests=[_test([kind, hold["flashVariable"]], NOT_ZERO, 0)])
                item["duration"] = hold["holdTicks"]
                builds.append(item)

    # Bomb contact: no authored stun or hitstop, block treated as the (stunless) hit, no launch.
    for hit in targets:
        sel = {"entityPath": [list(x) for x in hit["entityPath"]], "stateId": hit["stateId"], "state": hit["state"],
               "frame": hit["frame"], "part": hit["part"]}
        payload = asset.foit[hit["offset"]:hit["offset"] + hit["size"]]
        if "stunWord" in bomb:
            stock = int.from_bytes(payload[0:2], "little")
            if stock != bomb["stunWord"]:
                stun_edits.append({**sel, "expected": stock, "value": bomb["stunWord"]})
        if "hitstopField" in bomb:
            stock = hit_fields.read(payload, "hitstop")
            if stock != bomb["hitstopField"]:
                field_edits.append({**sel, "field": "hitstop", "expected": stock, "value": bomb["hitstopField"]})
        if "blockContact" in bomb:
            for case, offset in (("airborneBlock", 24), ("groundedBlock", 26)):
                if payload[offset] != bomb["blockContact"]:
                    contact_edits.append({**sel, "case": case, "expected": payload[offset],
                                          "value": bomb["blockContact"]})
        for variable in bomb.get("zeroVariables", []):
            for script in hit["hitScriptData"]["scripts"]:
                for index, e in enumerate(script["expressions"]):
                    if (e["comparison"] or e["destination"] != (1, variable) or e["left"][0] != 0
                            or e["left"][1] == 0):
                        continue
                    if e["opcode"] == ASSIGN and e["right"] == (0, 0) or e["opcode"] in (14, 15) and e["right"] == (1, 7):
                        extra = {}
                    elif e["opcode"] in (14, 15) and e["right"][0] == 1:
                        extra = {"expectedRight": [1, e["right"][1]]}
                    else:
                        continue
                    hit_edits.append({**sel, "slot": script["slot"], "expression": index, "destination": variable,
                                      "expectedBits": e["left"][1], "valueBits": 0, **extra})

    # Touch-only bomb contact: every contact case becomes code 4 (the code her trap,
    # Robo-Fortune's mine, Umbrella's eyeball and Marie's bunny use while waiting),
    # and the attach transition tests v3 (their "touched" flag) instead of v1.
    test_edits = []
    if "contactCode" in bomb:
        for hit in targets:
            sel = {"entityPath": [list(x) for x in hit["entityPath"]], "stateId": hit["stateId"],
                   "state": hit["state"], "frame": hit["frame"], "part": hit["part"]}
            payload = asset.foit[hit["offset"]:hit["offset"] + hit["size"]]
            for case, offset in (("airborneHit", 23), ("airborneBlock", 24), ("groundedHit", 25),
                                 ("groundedBlock", 26)):
                contact_edits = [c for c in contact_edits if not (c["case"] == case and c["part"] == hit["part"]
                                                                  and c["stateId"] == hit["stateId"])]
                if payload[offset] != bomb["contactCode"]:
                    contact_edits.append({**sel, "case": case, "expected": payload[offset],
                                          "value": bomb["contactCode"]})
    prepends = []
    if bomb.get("fightersOnly"):
        # Stock slot 2 filters opposing contacts before v3 is set. Keep the
        # point branch and narrow its complement using Diamond_Fly's v26.
        if asset.sha256 != preset["foitSha256"] or len(targets) != 2:
            raise PresetError("Recheck Parting Gift contact filters against stock")
        for hit in targets:
            gate = find_one([s for s in hit["hitScriptData"]["scripts"] if s["slot"] == 2],
                            "Bomb_Airborne contact filter")
            test = find_one(gate["expressions"], "Bomb_Airborne point test")
            if (not test["comparison"] or test["left"] != (1, 27) or test["right"] != (0, 0)
                    or test["opcode"] != {0: 18, 1: 21}.get(hit["part"])):
                raise PresetError("Unexpected Parting Gift point test")
            # Like Retina Reflector, filter projectiles at contact. Use Dahlia's
            # Shot_Wall_Hit parts 3/4 encoding for both point roles.
            records = [{"comparison": True, "opcode": 18, "left": [1, 144],
                        "right": [0, 0], "destination": [0, 0]}]
            if hit["part"] == 0:
                records.append({"comparison": True, "opcode": 21, "left": [1, 26],
                                "right": [0, 0], "destination": [0, 0]})
            prepends.append({"entityPath": [list(x) for x in hit["entityPath"]],
                             "stateId": hit["stateId"], "state": hit["state"],
                             "frame": hit["frame"], "part": hit["part"], "slot": 2,
                             "records": records})
    attach = bomb.get("attachTest")
    if attach:
        tables, _ = foit_structure.walk(asset.reader, asset.foit, asset.art_size)
        table = find_one([t for t in tables if t["entityPath"] and t["entityPath"][-1][1] == bomb["entity"]],
                         f"{bomb['entity']} table")
        bnames = [s["name"] for s in table["states"]]
        source = table["states"][bnames.index(bomb["state"])]
        target_id = bnames.index(attach["target"])
        found = []
        for i, t in enumerate(source["transitions"]):
            if t["target"] != target_id:
                continue
            condition = transition_edits.parse_condition(asset.reader, asset.foit, t["start"] + 2)
            for s, step in enumerate(condition["steps"]):
                for k, r in enumerate(transition_edits.split_expressions(step["tests"]) if step["tests"] else []):
                    if r[3] & 1 and transition_edits._left(r) == (1, attach["variable"]):
                        found.append((i, s, k, r[4]))
        i, s, k, opcode = find_one(found, f"{bomb['state']} -> {attach['target']} test on v{attach['variable']}")
        test_edits.append({"entityPath": [list(x) for x in table["entityPath"]], "state": source["name"],
                           "stateId": source["stateId"], "stockIndex": i, "target": attach["target"],
                           "targetId": target_id, "step": s, "index": k, "opcode": opcode, "kind": 1,
                           "variable": attach["variable"], "value": attach["value"]})

    # Skipped frames: an always-true part (the fake's condition template without its
    # test and buttons) that writes the state's own frame-advance flag, so the frame takes 0 ticks.
    for item in preset.get("skipFrames", []):
        state = asset.state(item["state"])
        advance = constant_writes(state, lambda e: e["opcode"] == ASSIGN and e["destination"] == (1, ADVANCE_VARIABLE)
                                  and e["left"] == (0, bits(1)))
        advance = [x for x in advance if x[0]["frame"] is not None and x[0]["part"] == 0]
        if not advance:
            raise PresetError(f"{state['name']}: no frame-advance write to copy")
        p, index, e = advance[0]
        for frame in item["frames"]:
            builds.append({"entityPath": [], "stateId": state["stateId"], "state": state["name"], "frame": frame,
                           "condition": builds[0]["condition"], "dropTests": builds[0]["dropTests"], "buttons": [],
                           "expression": {"frame": p["frame"], "part": 0, "expression": index, "opcode": ASSIGN,
                                          "destination": ADVANCE_VARIABLE, "valueBits": None}})

    # Optional "stateTags": swap a state tag in the listed states (e.g. the super
    # category tag for the special one, so the engine treats them as specials).
    tag_edits = []
    for item in preset.get("stateTags", []):
        for name in item["states"]:
            state = asset.state(name)
            tag_edits.append({"entityPath": [], "stateId": state["stateId"], "state": name,
                              "expected": item["from"], "value": item["to"]})
    # Optional "clearEachFrame": write 0 to a variable at the start of every frame of the
    # listed states (runtime showed v61 = 7, invulnerable, all through Detonate_Loop
    # with no script write of 7 anywhere, so it is cleared from the script side).
    clear = preset.get("clearEachFrame")
    if clear:
        ref = clear["templateFrom"]
        cbuild = _builder(asset, None, _blank_template(asset, None, asset.state(ref["state"]), ref["frame"]))
        for name in clear["states"]:
            state = asset.state(name)
            frames = sorted({p["frame"] for p in asset.state_parts(state) if p["frame"] is not None})
            for frame in frames:
                builds.append(cbuild(state, frame, [_assign([1, clear["variable"]], _const(0))]))
    if superOnly:
        print("Parting Gift input dropped from: " + ", ".join(superOnly), file=sys.stderr)
    return {"stateTagEdits": tag_edits, "edits": stun_edits, "frameScriptEdits": script_edits, "scriptEdits": hit_edits,
            "framePartBuildInserts": builds, "transitionDeletes": deletes, "transitionComposeInserts": composes,
            "frameDurationEdits": duration_edits, "contactEdits": contact_edits, "fieldEdits": field_edits,
            "transitionInserts": transition_inserts, "transitionTestEdits": test_edits,
            "hitScriptPrepends": prepends}


# Shared helpers for presets that write new conditional parts in full.
EQUAL, AT_LEAST = 18, 19   # comparison opcodes (==, >=), as in the stock tests
MULTIPLY = 4


def _const(value):
    return [0, bits(value)]


def _assign(destination, value):
    return {"opcode": ASSIGN, "left": value, "right": _const(0), "destination": destination}


def _test(left, opcode, value):
    return {"opcode": opcode, "left": left, "right": _const(0), "destination": _const(value), "comparison": True}


def _table_with(asset, state_name):
    tables, _ = foit_structure.walk(asset.reader, asset.foit, asset.art_size)
    return find_one([t for t in tables if t["entityPath"] and state_name in [s["name"] for s in t["states"]]],
                    f"entity with state {state_name}")


def _entity_state(table, name):
    return find_one([s for s in table["states"] if s["name"] == name], f"{name} state")


def _entity_parts(asset, table, state, frame):
    return [p for p in asset.parts if p["entityPath"] == table["entityPath"] and p["stateId"] == state["stateId"]
            and p["frame"] == frame]


def _blank_template(asset, table, state, frame):
    """An existing conditional part with no tests and no buttons: its condition is the build template."""
    path = table["entityPath"] if table else ()
    for p in [x for x in asset.parts if x["entityPath"] == path and x["stateId"] == state["stateId"]
              and x["frame"] == frame and x["part"] >= 1]:
        c = p["condition"]
        if c and len(c["steps"]) == 1 and not c["steps"][0]["tests"] and all(b == IGNORED for b in c["steps"][0]["buttons"]):
            return {"stateId": state["stateId"], "state": state["name"], "frame": frame, "part": p["part"]}
    raise PresetError(f"{state['name']} frame {frame}: no blank conditional part to use as a template")


def _builder(asset, table, template):
    path = [list(x) for x in table["entityPath"]] if table else []

    def build(state, frame, expressions, tests=(), held=(), buttons=(), buffer=None):
        first = [p for p in asset.parts if p["entityPath"] == (table["entityPath"] if table else ())
                 and p["stateId"] == state["stateId"] and p["frame"] == frame and p["part"] == 0]
        if len(first) != 1:
            raise PresetError(f"{state['name']} frame {frame} is missing")
        edit = {"entityPath": path, "stateId": state["stateId"], "state": state["name"], "frame": frame,
                "condition": template, "dropTests": [],
                "buttons": [{"step": 0, "button": BUTTONS[b], "expected": IGNORED, "value": HELD} for b in held]
                + [{"step": 0, "button": index, "expected": IGNORED, "value": code} for index, code in buttons],
                "expression": None, "rawExpressions": list(expressions),
                "setTests": [{"step": 0, "tests": list(tests)}] if tests else []}
        if held or buttons:
            edit["conditionFlags"] = 0   # the template ignores buttons (flag 4); read them
        if buffer is not None:
            edit["conditionBuffer"] = buffer
        if first[0]["hasDuration"]:
            # The frame lasts as long as its last holding part says: keep the stock length.
            edit["duration"] = first[0]["duration"]
        return edit
    return build


def compile_bunny_brigade_236pp(asset, preset):
    """Bunny Brigade on 236 + two punches, one bunny per bar, picked by the punch pair.

    * Every state's block of transitions into ``super`` is deleted and replaced, in
      the same place, by composed 236 + punch-pair inputs (the ``input.from`` ->
      ``input.target`` records that press ``input.pair``, remapped to each of
      ``pairs``), carrying that state's own super tests with the meter test lowered
      to ``meter.cost``. The meter spend in the super becomes ``meter.cost``.
    * On entry the held pair picks the first bunny (``pairs[i]`` -> bunny i+1, in the
      tracker's spawn order) and raises its spawn flag (Dahlia ``flags``). The bunny
      tracker's spawn tests read those flags instead of its own, every spawn frame
      can spawn any bunny, and the frame after each spawn clears the flags.
    * Held kicks select additional bunnies before the base cost is deducted.
    """
    import transition_edits
    names = [s["name"] for s in asset.root["states"]]
    sup = asset.state(preset["super"])
    meter = preset["meter"]
    flags, choice, extras = preset["flags"], preset["choice"], preset["extras"]
    meter_var = meter["variable"]
    meter_slot = list(METER)

    # 1. Inputs.
    source_state = asset.state(preset["input"]["from"])
    family = [BUTTONS[b] for b in preset["input"]["pair"]]
    inputs = []
    for index, edge in enumerate(source_state["transitions"]):
        if names[edge["target"]] != preset["input"]["target"]:
            continue
        condition = transition_edits.parse_condition(asset.reader, asset.foit, edge["start"] + 2)
        pressed = sorted({b for st in condition["steps"] for b in range(6) if st["buttons"][b] == PRESSED})
        if pressed == sorted(family):
            inputs.append((index, edge, condition))
    if not inputs:
        raise PresetError("No input records pressing the source pair")
    deletes, composes = [], []
    blocks = 0

    def block_tests(state, block):
        if block != list(range(block[0], block[-1] + 1)):
            raise PresetError(f"{state['name']}: the super's input transitions are not one block")
        tests = set()
        for i in block:
            condition, steps = _tests(asset, state["transitions"][i])
            if [k for k, _ in steps] != [0]:
                raise PresetError(f"{state['name']}: super input tests are not on the button step")
            tests.add(condition["steps"][0]["tests"])
        if len(tests) != 1:
            raise PresetError(f"{state['name']}: the super's input records carry different tests")
        records = transition_edits.split_expressions(next(iter(tests)))
        found = [k for k, r in enumerate(records) if r[3] & 1 and _left_of(r) == (1, meter_var) and r[4] == AT_LEAST]
        k = find_one(found, f"{state['name']} super meter test")
        at = 5 + 1 + (1 if records[k][1] & 1 else 4)
        return k, int.from_bytes(records[k][at:at + 4], "little")

    def compose(state, anchor, tests_state, tests_index, k, stock_cost):
        for pair in preset["pairs"]:
            new = [BUTTONS[b] for b in pair]
            for index, edge, condition in inputs:
                edits = []
                for s, st in enumerate(condition["steps"]):
                    want = bytearray(st["buttons"])
                    for old, nb in zip(family, new):
                        if st["buttons"][old] == PRESSED:
                            want[old] = IGNORED
                    for old, nb in zip(family, new):
                        if st["buttons"][old] == PRESSED:
                            want[nb] = PRESSED
                    edits += [{"step": s, "button": b, "expected": st["buttons"][b], "value": want[b]}
                              for b in range(15) if want[b] != st["buttons"][b]]
                composes.append({
                    "entityPath": [], "state": state["name"], "stateId": state["stateId"],
                    "beforeStockIndex": anchor, "target": sup["name"], "targetId": sup["stateId"],
                    "input": {"stateId": source_state["stateId"], "state": source_state["name"],
                              "transition": index, "targetId": edge["target"]},
                    "tests": {"stateId": tests_state["stateId"], "state": tests_state["name"], "transition": tests_index,
                              "targetId": sup["stateId"], "step": 0},
                    "testsStep": 0, "dropTests": [], "buttons": edits,
                    "testValues": [{"index": k, "opcode": AT_LEAST, "variable": meter_var,
                                    "expectedBits": stock_cost, "valueBits": bits(meter["cost"])}]})

    dropped = {sup["stateId"]} | {asset.state(n)["stateId"] for n in (preset.get("rebind") or {}).get("targets", [])}

    def kept_after(state, index):
        # First later transition that is not deleted here (None: append at the end).
        for i in range(index + 1, len(state["transitions"])):
            if state["transitions"][i]["target"] not in dropped:
                return i
        return None

    for state in asset.root["states"]:
        block = [i for i, t in enumerate(state["transitions"]) if t["target"] == sup["stateId"]]
        if not block:
            continue
        k, stock_cost = block_tests(state, block)
        blocks += 1
        for i in block:
            deletes.append({"entityPath": [], "state": state["name"], "stateId": state["stateId"], "stockIndex": i,
                            "target": sup["name"], "targetId": sup["stateId"]})
        anchor = kept_after(state, block[-1])
        if state["name"] in preset["priorityCancels"]:
            # The old 236PP route is removed by Parting Gift. Put its replacement
            # ahead of competing super inputs, after the hit/snap transitions.
            anchor = next(i for i, t in enumerate(state["transitions"])
                          if names[t["target"]].startswith("s.SuperBarrelKick"))
        compose(state, anchor, state, block[0], k, stock_cost)
    if not blocks:
        raise PresetError(f"No transitions into {sup['name']}")
    # Optional "cancelFrom": states with no stock route into the super (e.g. ones another
    # preset makes super-cancellable) get the new inputs appended, with the tests of
    # ``tests``'s own super input.
    for extra in preset.get("cancelFrom", []):
        tests_state = asset.state(extra["tests"])
        block = [i for i, t in enumerate(tests_state["transitions"]) if t["target"] == sup["stateId"]]
        if not block:
            raise PresetError(f"{tests_state['name']}: no super input to take tests from")
        k, stock_cost = block_tests(tests_state, block)
        for name in extra["states"]:
            state = asset.state(name)
            if any(t["target"] == sup["stateId"] for t in state["transitions"]):
                raise PresetError(f"{name} already has a route into {sup['name']}")
            compose(state, None, tests_state, block[0], k, stock_cost)

    # Optional "rebind": other moves on the super's old motion (e.g. the post-super
    # taunt s.BellRing, 214PP while the bunnies are out) move to the new motion. Each
    # state's block into a target is replaced in place by records composed from the
    # ``input.from`` -> ``input.target`` records pressing exactly ``rebind.press``, with
    # that state's own tests for the target.
    rebind = preset.get("rebind")
    if rebind:
        press = sorted(PAIR_BUTTONS[b] for b in rebind["press"])
        sources = []
        for index, edge in enumerate(source_state["transitions"]):
            if names[edge["target"]] != preset["input"]["target"]:
                continue
            condition = transition_edits.parse_condition(asset.reader, asset.foit, edge["start"] + 2)
            if sorted({b for st in condition["steps"] for b in range(15) if st["buttons"][b] == PRESSED}) != press:
                continue
            if any(t["tests"] for t in condition["steps"][1:]):
                continue
            sources.append((index, edge))
        rebound = 0
        for target_name in rebind["targets"]:
            target = asset.state(target_name)
            for state in asset.root["states"]:
                block = [i for i, t in enumerate(state["transitions"]) if t["target"] == target["stateId"]]
                if not block:
                    continue
                if block != list(range(block[0], block[-1] + 1)):
                    raise PresetError(f"{state['name']}: {target_name} inputs are not one block")
                tests = {transition_edits.parse_condition(asset.reader, asset.foit, state["transitions"][i]["start"] + 2)
                         ["steps"][0]["tests"] for i in block}
                if len(tests) != 1:
                    raise PresetError(f"{state['name']}: {target_name} records carry different tests")
                for i in block:
                    deletes.append({"entityPath": [], "state": state["name"], "stateId": state["stateId"],
                                    "stockIndex": i, "target": target_name, "targetId": target["stateId"]})
                anchor = kept_after(state, block[-1])
                for index, edge in sources:
                    composes.append({
                        "entityPath": [], "state": state["name"], "stateId": state["stateId"],
                        "beforeStockIndex": anchor, "target": target_name, "targetId": target["stateId"],
                        "input": {"stateId": source_state["stateId"], "state": source_state["name"],
                                  "transition": index, "targetId": edge["target"]},
                        "tests": {"stateId": state["stateId"], "state": state["name"], "transition": block[0],
                                  "targetId": target["stateId"], "step": 0},
                        "testsStep": 0, "dropTests": [], "buttons": []})
                rebound += 1
        if not sources or not rebound:
            raise PresetError("Rebind found no source inputs or no target routes")

    # The original level-three price is deducted on frame 35. Zero both
    # normal and sequel costs there, leaving the spark and sound intact.
    script_edits = []
    spend = [p for p in asset.state_parts(sup) if any(e["destination"] == METER and e["opcode"] == SUBTRACT
                                                     for e in p["expressions"])]
    p = find_one(spend, f"{sup['name']} meter spend part")
    sub = find_one([e for e in p["expressions"] if e["destination"] == METER and e["opcode"] == SUBTRACT], "meter subtraction")
    for index, e in enumerate(p["expressions"]):
        if e["destination"] == sub["right"] and e["left"][0] == 0 and not e["comparison"]:
            edit = script_edit(sup, p["frame"], index, e, "left", 0)
            edit["part"] = p["part"]
            script_edits.append(edit)
    if [e["expectedBits"] for e in script_edits] != [bits(300), bits(200)]:
        raise PresetError("Bunny Brigade price changed")
    flash = meter["flashFrame"]
    index, level = find_one(expressions_where(asset.part(sup, flash),
        lambda e: e["destination"] == (1, 71) and e["opcode"] == 15 and e["left"] == (0, bits(3))),
        "Bunny Brigade flash")
    script_edits.append(script_edit(sup, flash, index, level, "left", 1))

    # 3. Picks and extra bunnies in Dahlia's super. Each bunny type has a Dahlia
    # variable (``flags``) holding the tracker spawn slot it comes in at (1, 2, 3;
    # 0 = not summoned); the tracker's spawn frames compare against those.
    template = _blank_template(asset, None, sup, p["frame"])
    build = _builder(asset, None, template)
    V = lambda n: [1, n]
    builds = [build(sup, 0, [_assign(V(v), _const(0)) for v in flags + [choice, extras]])]
    pick = preset["pick"]
    for n, pair in enumerate(preset["pairs"], 1):
        # Pressed within the last few frames (code 0 with a buffer, as Super Reload picks
        # its bullet), so a pair that lands a frame apart still counts.
        builds.append(build(sup, 0, [_assign(V(choice), _const(n))],
                            buttons=[(BUTTONS[b], pick["code"]) for b in pair], buffer=pick["buffer"]))
    builds.append(build(sup, 0, [_assign(V(choice), _const(1))], tests=[_test(V(choice), EQUAL, 0)]))
    for n in (1, 2, 3):
        builds.append(build(sup, 0, [_assign(V(flags[n - 1]), _const(1))], tests=[_test(V(choice), EQUAL, n)]))
    extra = preset["extra"]
    frame = extra["frame"]
    # Predict color from the buttons at flash. The original frame-12
    # decision stays authoritative if a player changes their hold.
    choices = (("bothButton", 3, 2), ("firstButton", 1, 1), ("lastButton", 2, 1))
    for button, mode, bars in reversed(choices):
        minimum = extra["bothMeterAtLeast" if bars == 2 else "oneMeterAtLeast"]
        builds.append(build(sup, flash, [_assign(V(71), _const(1 + bars))],
                            tests=[_test(meter_slot, AT_LEAST, minimum)], held=[extra[button]]))
    builds.append(build(sup, flash, [{"opcode": SUBTRACT, "left": meter_slot,
                                     "right": _const(meter["cost"]), "destination": meter_slot}]))
    for button, mode, bars in choices:
        remaining = meter["extraCost"] * bars
        builds.append(build(sup, frame, [_assign(V(extras), _const(mode)), _assign(V(71), _const(1 + bars))],
                            tests=[_test(V(extras), EQUAL, 0), _test(meter_slot, AT_LEAST, remaining)],
                            held=[extra[button]]))
    builds.append(build(sup, frame, [_assign(V(71), _const(1))], tests=[_test(V(extras), EQUAL, 0)]))
    for picked in (1, 2, 3):
        first, last = [v for i, v in enumerate(flags, 1) if i != picked]
        for mode, slots in ((1, [first]), (2, [last]), (3, [first, last])):
            builds.append(build(sup, frame, [_assign(V(v), _const(slot)) for slot, v in enumerate(slots, 2)],
                                tests=[_test(V(extras), EQUAL, mode), _test(V(choice), EQUAL, picked)]))

    # 4. The bunny tracker spawns from Dahlia's slot variables: every spawn frame can
    # spawn any bunny, each spawn part testing "that bunny's slot == this frame's slot".
    tracker = preset["tracker"]
    table = _table_with(asset, tracker["state"])
    tstate = _entity_state(table, tracker["state"])
    owner = tracker["ownerKind"]
    path = [list(x) for x in table["entityPath"]]
    part_tests, part_inserts = [], []
    spawn_parts = []
    for n, frame in enumerate(tracker["spawnFrames"]):
        found = []
        for q in _entity_parts(asset, table, tstate, frame):
            for s_index, st in enumerate((q["condition"] or {}).get("steps", [])):
                for t_index, t in enumerate(st["tests"]):
                    if t["opcode"] == EQUAL and t["left"] == (1, tracker["ownFlags"][n]):
                        found.append((q, s_index, t_index, t))
        q, s_index, t_index, t = find_one(found, f"{tracker['state']} frame {frame} spawn test")
        spawn_parts.append((frame, q["part"], s_index, t_index, n))
        part_tests.append({"entityPath": path, "stateId": tstate["stateId"], "state": tstate["name"], "frame": frame,
                           "part": q["part"], "step": s_index, "index": t_index, "opcode": EQUAL, "kind": 1,
                           "variable": tracker["ownFlags"][n], "newKind": owner, "newVariable": flags[n],
                           "expectedBits": t["destination"][1], "valueBits": bits(n + 1)})
    for slot, frame in enumerate(tracker["spawnFrames"], 1):
        added = len(_entity_parts(asset, table, tstate, frame))
        for source_frame, source_part, s_index, t_index, n in spawn_parts:
            if source_frame == frame:
                continue
            part_inserts.append({"entityPath": path, "stateId": tstate["stateId"], "state": tstate["name"],
                                 "frame": frame, "sourceFrame": source_frame, "sourcePart": source_part})
            part_tests.append({"entityPath": path, "stateId": tstate["stateId"], "state": tstate["name"],
                               "frame": frame, "part": added, "step": s_index, "index": t_index, "opcode": EQUAL,
                               "kind": owner, "variable": flags[n], "newKind": owner, "newVariable": flags[n],
                               "expectedBits": bits(n + 1), "valueBits": bits(slot), "afterInserts": True})
            added += 1

    # 5. Bunny health.
    health = preset["health"]
    hstate = _entity_state(table, health["state"])
    hp = [(q, i, e) for q in _entity_parts(asset, table, hstate, health["frame"]) for i, e in enumerate(q["expressions"])
          if e["opcode"] == ASSIGN and e["destination"] == (1, health["variable"]) and e["left"][0] == 0]
    q, i, e = find_one(hp, f"{health['state']} health write")
    script_edits.append({"entityPath": path, "stateId": hstate["stateId"], "state": hstate["name"], "frame": q["frame"],
                         "part": q["part"], "expression": i, "opcode": ASSIGN, "destination": health["variable"],
                         "operand": "left", "expectedBits": e["left"][1], "valueBits": bits(preset["hits"])})

    return {"stateAppends": [{"kind": "bunnyPairs", "super": sup["name"], "flags": flags,
                              "choice": choice, "extras": extras,
                              "chargeSpawns": {"path": path, "state": tracker["state"],
                                               "frames": tracker["spawnFrames"][1:], "cost": meter["extraCost"]},
                              "pairs": [[BUTTONS[b] for b in pair] for pair in preset["pairs"]]}],
            "edits": [], "frameScriptEdits": script_edits, "framePartBuildInserts": builds,
            "framePartInserts": part_inserts, "partTestEdits": part_tests,
            "transitionDeletes": deletes, "transitionComposeInserts": composes}


def compile_reload_kick_select(asset, preset):
    """Held kicks during the start of 214MP/HP fix the special bullet type.

    In each of ``states`` the first frames (``frames``) store a code from the held
    kicks (later, wider combinations win) in Dahlia's script flags, and after the
    last of them the bullet-type variables the reload animation shows (``display``)
    take that code. Late in the catch (``rewrite``), after the ammo handler's random
    write, Dahlia rewrites her own magazine (one digit per bullet) with the code in
    every special slot. 214LP is not touched; with no kick held the stock random
    type stays.

    The code must live in script flags (one bit each; 0-63 survive state changes,
    64-95 do not), not in numbered variables: those belong to the engine. An earlier
    version used 140 (HOLDTIMER, cleared on every state change) and 141 (INPUTLAG:
    her inputs arrived up to 10 frames late until the next unpicked reload).
    """
    V = lambda n: [1, n]
    flag = lambda n: [STATE_LOCAL, bits(n)]
    code_flags, three = preset["flags"]["code"], preset["flags"]["threeSlots"]
    store = lambda code: [_assign(flag(f), _const(code >> i & 1)) for i, f in enumerate(code_flags)]
    stored = lambda code: [_test(flag(f), NOT_ZERO if code >> i & 1 else EQUALS, 0) for i, f in enumerate(code_flags)]
    codes = sorted({c["code"] for c in preset["codes"]})
    if not all(0 < code < 1 << len(code_flags) for code in codes):
        raise PresetError("A bullet code does not fit the code flags")
    ref = preset["templateFrom"]
    build = _builder(asset, None, _blank_template(asset, None, asset.state(ref["state"]), ref["frame"]))
    frames = preset["frames"]
    builds = []
    for name in preset["states"]:
        state = asset.state(name)
        builds.append(build(state, frames[0], store(0) + [_assign(flag(three), _const(preset["slots"][name] == 3))]))
        for frame in frames:
            for combo in preset["codes"]:
                builds.append(build(state, frame, store(combo["code"]), held=combo["kicks"]))
        for code in codes:
            builds.append(build(state, frames[-1], [_assign(V(v), _const(code)) for v in preset["display"][name]],
                                tests=stored(code)))
    # The pick stays until the next reload of any kind; the other reloads clear it on entry.
    for name in preset["clearIn"]:
        builds.append(build(asset.state(name), 0, store(0)))
    # One part per layout and code, writing the whole magazine.
    magazine, rewrite = preset["magazine"], preset["rewrite"]
    state = asset.state(rewrite["state"])
    for frame in rewrite["frames"]:
        for layout in magazine["layouts"]:
            for code in codes:
                builds.append(build(state, frame, [
                    _assign(V(magazine["variable"]), _const(layout["base"] + code * layout["multiplier"]))],
                    tests=stored(code) + [_test(flag(three), NOT_ZERO if layout["slots"] == 3 else EQUALS, 0)]))
    return {"edits": [], "framePartBuildInserts": builds}


def compile_float_down(asset, preset):
    accel, brake, cap = preset["acceleration"], preset["braking"], preset["maxFallSpeed"]
    if (asset.sha256 != preset["foitSha256"] or not 12 < cap <= 40
            or not 0 < accel <= cap or not 0 < brake <= cap):
        raise PresetError("Recheck Parasoul float data and descent settings")
    # Same one-tick down family as j.D+MK, without a button or action test.
    template = _blank_template(asset, None, asset.state("s.BlockStun_High"), None)
    source = asset.part(asset.state(template["state"]), None, template["part"])
    cond = source["condition"]
    if (cond["steps"][0]["directions"] != [2, 1, 3] or cond["flags"] != 4
            or cond["window"] != 1 or cond["buffer"] or cond["steps"][0]["hold"]):
        raise PresetError("Expected current Down input")
    down = _builder(asset, None, template)
    vy = [1, SPEED_VARIABLE]

    def velocity(op, value):
        return {"opcode": op, "left": vy, "right": _const(value), "destination": vy}

    # Stock entry caps descent at 12. Keep that on activation, but allow
    # the accelerated fall to carry through every loop boundary.
    loop = asset.state("j.MK_Float_Loop")
    limit = {**selector(loop, "entry"), "expression": 1, "opcode": 11,
             "destination": SPEED_VARIABLE, "operand": "right",
             "expectedBits": bits(-12), "valueBits": bits(-cap)}
    builds = []
    for name in ("j.MK_Float", "j.MK_Float_Loop"):
        state = asset.state(name)
        # Part 2 accepts any direction. Replace its test with -12 >= vy.
        any_input = _builder(asset, None, selector(state, None, 2))
        fast = {**_test(_const(-12), AT_LEAST, 0), "destination": vy}
        builds.append(any_input(state, None, [velocity(ADD, brake), velocity(12, -12)], tests=[fast]))
        # Down overcomes braking and adds acceleration. Op 11 is max, 12 min.
        builds.append(down(state, None, [velocity(SUBTRACT, accel + brake), velocity(11, -cap)]))
    return {"edits": [], "frameScriptEdits": [limit], "framePartBuildInserts": builds}


KINDS = {"double-jump-dip": compile_double_jump_dip, "float-down": compile_float_down}
KINDS["grounded-backdash"] = compile_grounded_backdash
KINDS["empty-shot-speed"] = compile_empty_shot_speed
KINDS["parting-gift-623p"] = compile_parting_gift_623p
KINDS["bunny-brigade-236pp"] = compile_bunny_brigade_236pp
KINDS["reload-kick-select"] = compile_reload_kick_select


def compile_motor_brigade(asset, preset):
    if asset.sha256 != preset["foitSha256"] or asset.state("s.Phalanx")["stateId"] != 224:
        raise PresetError("Motor Brigade requires the pinned Parasoul FOIT")
    return {"edits": [], "stateAppends": [{"kind": "motorBrigadeGrab"}]}


KINDS["motor-brigade-grab"] = compile_motor_brigade


def compile_stitched_super(asset, preset):
    """A new level 3 super assembled from Black Dahlia's own states (build_stitch.py).

    The states are assembled while staging, from the FOIT as the other patches left
    it, and appended to her move table (state_append.py). The preset only carries
    the settings: input source records, meter, timings and hit values.
    """
    config = preset["config"]
    if not isinstance(config, dict):
        raise ValueError("config must be an object")
    return {"edits": [], "stateAppends": [{"kind": "blackdahliaStitchedSuper", "config": config}]}


KINDS["lvl3-stitched-super"] = compile_stitched_super


def _is_constant(operand):
    return operand[0] == 0


def compile_ground_dash_speed(asset, preset):
    """Scale a ground dash: start-up speed and position steps, then the run speed."""
    scale = preset["speedScale"]
    if not isinstance(scale, (int, float)) or not 0 < scale <= 4:
        raise PresetError("speedScale must be a number above 0 and at most 4")
    edits = []
    start = asset.state(preset["startState"])
    steps = 0
    for part in asset.state_parts(start):
        if part["part"] != 0 or part["frame"] is None:
            continue
        for index, e in expressions_where(part, lambda e: e["opcode"] == ASSIGN and e["left"][1] != 0
                                          and e["destination"] == (1, SIDEWAYS_VARIABLE) and _is_constant(e["left"])):
            edits.append(script_edit(start, part["frame"], index, e, "left", number(e["left"][1]) * scale))
        for index, e in expressions_where(part, lambda e: e["opcode"] == ADD and e["destination"] == (1, 160)
                                          and e["left"] == (1, 160) and _is_constant(e["right"])):
            edits.append(script_edit(start, part["frame"], index, e, "right", number(e["right"][1]) * scale))
            steps += 1
    if not steps:
        raise PresetError(f"{start['name']}: no position steps")
    loop = asset.state(preset["loopState"])
    variable = preset["speedVariable"]
    found = [(p, i, e) for p in asset.state_parts(loop) if p["part"] == 0 and p["frame"] is not None
             for i, e in expressions_where(p, lambda e: e["opcode"] == ASSIGN and e["destination"] == (1, variable)
                                           and _is_constant(e["left"]))]
    part, index, e = find_one(found, f"{loop['name']}: run speed")
    edits.append(script_edit(loop, part["frame"], index, e, "left", number(e["left"][1]) * scale))
    return {"edits": [], "frameScriptEdits": edits}


ARMOR_VARIABLE = 123      # hits of armor left


def compile_armor_hits(asset, preset):
    """Set how many hits a move's stock armor absorbs."""
    edits, builds = [], []
    for move in preset["moves"]:
        state, hits = asset.state(move["state"]), move["hits"]
        if type(hits) is not int or hits < 1:
            raise PresetError("hits must be a positive integer")
        found = [(p, i, e) for p in asset.state_parts(state) if p["part"] == 0 and p["frame"] is not None
                 for i, e in expressions_where(p, lambda e: e["opcode"] == ASSIGN and _is_constant(e["left"])
                                               and e["destination"] == (1, ARMOR_VARIABLE) and number(e["left"][1]) > 0)]
        part, index, e = find_one(found, f"{state['name']}: armor count")
        if preset.get("pointOnly"):
            if number(e["left"][1]) != 1:
                raise PresetError("Expected single-hit stock armor")
            builds.append(_marie_part(asset, state, part["frame"], [_assign([1, ARMOR_VARIABLE], _const(hits))],
                                      [_test([1, 27], 21, 0)]))
        else:
            edits.append(script_edit(state, part["frame"], index, e, "left", hits))
    return {"edits": [], "frameScriptEdits": edits, "framePartBuildInserts": builds}


def compile_recovery_scale(asset, preset):
    """Shorten the timed frames after each state's ``afterFrame``, keeping their proportions.

    The total is scaled and rounded once; the running total decides how the
    ticks are shared between the frames.
    """
    scale = preset["recoveryScale"]
    if not isinstance(scale, (int, float)) or not 0 < scale <= 2:
        raise PresetError("recoveryScale must be a number above 0 and at most 2")
    edits = []
    for move in preset["moves"]:
        state = asset.state(move["state"])
        timed = sorted((p for p in asset.state_parts(state) if p["part"] == 0 and p["frame"] is not None
                        and p["frame"] > move["afterFrame"] and p["hasDuration"]), key=lambda p: p["frame"])
        stock = sum(p["duration"] for p in timed)
        if stock != move["stockTicks"]:
            raise PresetError(f"{state['name']}: recovery is {stock} ticks, expected {move['stockTicks']}")
        total = done = 0
        for part in timed:
            total += part["duration"]
            ticks = max(1, int(total * scale + 0.5) - done)
            done += ticks
            if ticks != part["duration"]:
                edits.append({**selector(state, part["frame"]), "expected": part["duration"], "value": ticks})
    return {"edits": [], "frameDurationEdits": edits}


REACTION_VARIABLE = 93


def compile_hit_reaction(asset, preset):
    """Swap one reaction constant for another in a child entity's hit scripts."""
    hits = []
    sprites, offset = asset.reader.frame_table(asset.foit, asset.art_size)
    asset.reader.read_move_table(asset.reader.Cursor(asset.foit, offset), len(asset.foit), len(sprites), True,
                                 hit_catalog=hits)
    hit = find_one([h for h in hits if h["entityPath"] and h["entityPath"][-1][1] == preset["entity"]
                    and h["state"] == preset["state"]], f"{preset['entity']} {preset['state']} hit")
    edits = []
    for script in hit["hitScriptData"]["scripts"]:
        for index, e in enumerate(script["expressions"]):
            if (not e["comparison"] and e["opcode"] == ASSIGN and e["destination"] == (1, REACTION_VARIABLE)
                    and e["left"] == (0, bits(preset["from"])) and e["right"] == (0, 0)):
                edits.append({"entityPath": [list(x) for x in hit["entityPath"]], "stateId": hit["stateId"],
                              "state": hit["state"], "frame": hit["frame"], "part": hit["part"],
                              "slot": script["slot"], "expression": index, "destination": REACTION_VARIABLE,
                              "expectedBits": e["left"][1], "valueBits": bits(preset["to"])})
    if sorted(e["slot"] for e in edits) != [0, 1]:
        raise PresetError(f"{preset['state']}: expected one reaction write for airborne and one for grounded victims")
    return {"edits": [], "scriptEdits": edits}


def compile_dhc_bounce(asset, preset):
    """Pop the victim up on an early DHC out of a strike super; a late one keeps the knockdown.

    ``marker`` is a variable the super already clears at ``markerFrame``: it
    stays set from there until ``bounceUntilFrame``. dhc_bounce.py adds the
    spawn in DHC_Out and the invisible launching hit while staging.
    """
    state = asset.state(preset["super"])
    frame, until, marker = preset["markerFrame"], preset["bounceUntilFrame"], preset["marker"]
    if not frame < until:
        raise PresetError("bounceUntilFrame must come after markerFrame")
    index, e = find_one(expressions_where(asset.part(state, frame), lambda e: e["opcode"] == ASSIGN
                                          and e["destination"] == (1, marker) and e["left"] == (0, 0)),
                        f"{state['name']} frame {frame}: marker clear")
    target = asset.part(state, until)
    edit = script_edit(state, frame, index, e, "left", preset["markerValue"])
    insert = {**selector(state, until), "index": len(target["expressions"]), "sourceFrame": frame, "sourcePart": 0,
              "sourceExpression": index, "opcode": ASSIGN, "destination": marker, "operand": "left",
              "expectedBits": e["left"][1], "valueBits": bits(0)}
    entity = find_one([t for t in foit_structure.walk(asset.reader, asset.foit, asset.art_size)[0]
                       if len(t["entityPath"]) == 1 and t["entityPath"][0][1] == preset["hit"]["child"]],
                      f"{preset['hit']['child']} entity")
    hit = preset["hit"]
    return {"edits": [], "frameScriptEdits": [edit], "frameExpressionInserts": [insert], "stateAppends": [{
        "kind": "dhcBounce", "childIndex": entity["entityPath"][0][0], "child": hit["child"],
        "startState": hit["startState"], "hitSource": hit["copyFrom"], "hitSourceFrame": hit["copyFrame"],
        "attackFrame": [hit["attackState"], hit["attackFrame"]], "endState": hit["endState"],
        "newState": hit["newState"], "spawnValue": hit["spawnValue"], "attackTicks": hit["ticks"],
        "dhcState": preset["dhcState"], "marker": marker, "victimReaction": preset["victim"]["reaction"],
        "victimTag": int(preset["victim"]["tag"], 16), "launch": preset["launch"]}]}


KINDS["ground-dash-speed"] = compile_ground_dash_speed
KINDS["armor-hits"] = compile_armor_hits
KINDS["recovery-scale"] = compile_recovery_scale
KINDS["hit-reaction"] = compile_hit_reaction
KINDS["dhc-bounce"] = compile_dhc_bounce

sys.modules.setdefault("compile_preset", sys.modules[__name__])  # run as a script: one module object
import umbrella_rebalance  # noqa: E402  (imports this module; registered after the helpers exist)
KINDS["umbrella-rebalance-pass"] = umbrella_rebalance.compile_rebalance_pass
KINDS["snapback-undizzy"] = hit_prepends.compile_snapback_undizzy
KINDS["tech-negative-undizzy"] = frame_replaces.compile_tech_negative_undizzy
import hit_tweaks  # noqa: E402
KINDS["hit-tweaks"] = hit_tweaks.compile_hit_tweaks
import frame_tweaks  # noqa: E402
KINDS["frame-tweaks"] = frame_tweaks.compile_frame_tweaks
import projectile_gate  # noqa: E402
KINDS["assist-projectile-gate"] = projectile_gate.compile_assist_projectile_gate
import flag_sets  # noqa: E402
KINDS["flag-sets"] = flag_sets.compile_flag_sets
import transition_tweaks  # noqa: E402
KINDS["transition-tweaks"] = transition_tweaks.compile_transition_tweaks
import move_buff  # noqa: E402
KINDS["move-buff"] = move_buff.compile_move_buff
import fridge
KINDS["fridge"] = fridge.compile_fridge
import chair_and_assist
KINDS["pummel-horse-assist"] = chair_and_assist.assist
KINDS["recall-persistence"] = chair_and_assist.recall
KINDS["chair-flight"] = chair_and_assist.flight_preset
KINDS["grab-buffer"] = chair_and_assist.buffer_preset
import scalpel_followup
KINDS["scalpel-countervenom"] = scalpel_followup.compile_followup
import mortuary_drop
KINDS["mortuary-drop"] = mortuary_drop.compile_drop
import goodfellows
KINDS["goodfellows-lenny"] = goodfellows.compile_drop
import peacock_teleport
KINDS["teleport-tag-attack"] = peacock_teleport.compile_teleport
import counterhit
KINDS["counterhit-wallbounce"] = counterhit.compile_counterhit
import held_release
KINDS["held-release"] = held_release.compile_held_release
import filia_air
KINDS["filia-air"] = filia_air.compile_filia_air
import painwheel
KINDS["painwheel"] = painwheel.compile_painwheel
import jet_super
KINDS["jet-super"] = jet_super.compile_jet_super
import cerebella_moves
KINDS["cerebella"] = cerebella_moves.compile_cerebella
import annie_reverts
KINDS["annie-reverts"] = KINDS["patch-reverts"] = annie_reverts.compile_reverts
import annie_star
KINDS["free-star-cancel"] = annie_star.compile_star
import annie_beam
KINDS["beam-aim"] = annie_beam.compile_beam
KINDS["beam-steering"] = annie_beam.compile_steering
import annie_star_bar
KINDS["star-bar"] = annie_star_bar.compile_star_bar
import annie_divekick
KINDS["divekick"] = annie_divekick.compile_divekick
import fortune_jlk
KINDS["fortune-jlk"] = fortune_jlk.compile_jlk
import fortune_assist
KINDS["fortune-assist"] = fortune_assist.compile_assist
import robo_heads
KINDS["head-ceiling-bounce"] = robo_heads.compile_heads
import eliza_slaughter
KINDS["slaughter-wallbounce"] = eliza_slaughter.compile_slaughter
import eliza_summons
KINDS["summon-ex"] = eliza_summons.compile_summons
import lenient_pp
KINDS["lenient-pp"] = lenient_pp.compile_change
import dahlia_c4
KINDS["assist-c4-damage"] = dahlia_c4.compile_c4
import dahlia_barrel
KINDS["barrel-oil-slide"] = dahlia_barrel.compile_slide
KINDS["barrel-repeat-damage"] = dahlia_barrel.compile_damage
import charge_flames
KINDS["charge-flames"] = charge_flames.compile_flames
import stored_hatred
KINDS["stored-hatred"] = stored_hatred.compile_stored
import move_ids
KINDS["move-ids"] = move_ids.compile_ids
import slurp_armor
KINDS["slurp-armor"] = slurp_armor.compile_armor



def load_preset(path):
    preset = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(preset, dict) or preset.get("format") != FORMAT or preset.get("version") != 1:
        raise PresetError(f"{path.name}: expected a version 1 {FORMAT} file")
    if preset.get("kind") not in KINDS:
        raise PresetError(f"{path.name}: unknown preset kind {preset.get('kind')!r}")
    if not isinstance(preset.get("character"), str):
        raise PresetError(f"{path.name}: missing character")
    return preset


def preset_name(path):
    name = path.name
    for suffix in (".preset.json", ".json"):
        if name.casefold().endswith(suffix):
            return name[:-len(suffix)]
    return path.stem


def compile_preset(reader, game, preset):
    asset = Asset(reader, game, preset["character"])
    note = preset.get("foitSha256")
    if (preset.get("pointOnly") or preset.get("flashFrom") or preset.get("priorityCancels")
            or preset.get("config", {}).get("doilyFollowup")) and note != asset.sha256:
        raise PresetError("Stock FOIT changed, recheck preset before staging")
    body = KINDS[preset["kind"]](asset, preset)
    patch = {"version": 1, "foitSha256": asset.sha256}
    patch.update({key: value for key, value in body.items() if value or key == "edits"})
    # Self-check: the stager must accept the patch against this exact FOIT.
    check = patch
    if preset["kind"] == "jet-super" and preset.get("airExtension"):
        # This option targets states created by the required ground preset.
        base = load_preset(Path(__file__).resolve().parents[1] / "presets/bigband/jet-super.preset.json")
        ground = jet_super.compile_jet_super(asset, base)
        check = {**patch, "stateAppends": ground["stateAppends"] + patch["stateAppends"]}
    stage_stun.stage(reader, asset.foit, asset.art_size, check)
    return patch, (note is not None and note != asset.sha256)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("game", type=Path, help="SkullLoader installation holding stock data01")
    parser.add_argument("presets", type=Path, nargs="+")
    parser.add_argument("--profile", type=Path, required=True, help="Roster profile directory to write into")
    parser.add_argument("--reader", type=Path, default=default_reader())
    parser.add_argument("--force", action="store_true", help="Overwrite existing compiled patches")
    args = parser.parse_args()
    try:
        reader = load_reader(args.reader)
        outputs = []
        for path in args.presets:
            roster = load_preset(path)
            # "*" compiles the preset for every playable character.
            characters = ([name for _, name in reader.PLAYABLE_CHARACTERS] if roster["character"] == "*"
                          else [roster["character"]])
            for character in characters:
                preset = {**roster, "character": character}
                try:
                    patch, retargeted = compile_preset(reader, args.game, preset)
                except (ValueError, TypeError, KeyError) as error:
                    raise PresetError(f"{path.name} ({character}): {error}") from error
                output = args.profile / character / f"{preset_name(path)}.json"
                if output.exists() and not args.force:
                    raise PresetError(f"{output} exists; pass --force to overwrite")
                outputs.append((output, patch, retargeted))
        for output, patch, retargeted in outputs:
            output.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=output.parent, suffix=".tmp",
                                             delete=False) as stream:
                stream.write(json.dumps(patch, indent=2) + "\n")
            Path(stream.name).replace(output)
            print(f"{output}{'  (FOIT differs from the preset note: re-targeted)' if retargeted else ''}")
    except (OSError, ValueError, TypeError) as error:
        print(f"Preset compile failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
