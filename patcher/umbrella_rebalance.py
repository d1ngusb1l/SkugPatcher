"""Umbrella rebalance pass: one preset kind, one section compiler per change.

Each section returns a patch fragment in the keys ``stage_stun`` accepts; the
kind compiler merges them. A section whose ``enabled`` is false contributes
nothing (developer toggle; SkugMoves ships the pass as one switch).
"""

import compile_preset as cp
import foit_structure

# Hunger (Umbrella's own variables).
METER = 106          # 0..1000, 0 = full
STATE = 104          # 1 Starving, 2 Ravenous, 3 Satiated, 4 Overstuffed
STARVING, RAVENOUS, SATIATED, OVERSTUFFED = 1, 2, 3, 4

TOP_KEYS = {"format", "version", "character", "kind", "description", "foitSha256"}


def hits_of(reader, foit, art_size):
    found = []
    sprites, offset = reader.frame_table(foit, art_size)
    reader.read_move_table(reader.Cursor(foit, offset), len(foit), len(sprites), True, hit_catalog=found)
    return found


def hits(asset):
    if not hasattr(asset, "_umbrella_hits"):
        asset._umbrella_hits = hits_of(asset.reader, asset.foit, asset.art_size)
    return asset._umbrella_hits


def entity_name(hit_or_part):
    path = hit_or_part["entityPath"]
    return path[-1][1] if path else ""


def hit_selector(hit):
    return {"entityPath": [list(x) for x in hit["entityPath"]], "stateId": hit["stateId"],
            "state": hit["state"], "frame": hit["frame"], "part": hit["part"]}


def child_state(asset, entity, name):
    """(table, state) of a named child entity's state."""
    tables, _ = foit_structure.walk(asset.reader, asset.foit, asset.art_size)
    table = cp.find_one([t for t in tables if len(t["entityPath"]) == 1 and t["entityPath"][0][1] == entity],
                        f"{entity} entity")
    return table, cp._entity_state(table, name)


def _script_key(edit):
    return (tuple(tuple(x) for x in edit["entityPath"]), edit["stateId"], edit["frame"], edit["part"], edit["slot"])


def merge(fragments):
    patch = {"edits": []}
    for fragment in fragments:
        for key, value in fragment.items():
            if not isinstance(value, list):
                raise cp.PresetError(f"fragment key {key} is not a list")
            patch.setdefault(key, []).extend(value)
    # Two sections may add to the same hit script; the stager takes one prepend per script.
    if "hitScriptPrepends" in patch:
        joined = {}
        for edit in patch["hitScriptPrepends"]:
            known = joined.setdefault(_script_key(edit), {**edit, "records": []})
            known["records"] = known["records"] + edit["records"]
        patch["hitScriptPrepends"] = list(joined.values())
    return patch


def _field_value(asset, hit, name):
    import hit_fields
    return hit_fields.read(asset.foit[hit["offset"]:hit["offset"] + hit["size"]], name)


def _targets(asset, cfg, what):
    wanted = {(t["entity"], t["state"]) for t in cfg["hits"]}
    found = [h for h in hits(asset) if (entity_name(h), h["state"]) in wanted]
    missing = wanted - {(entity_name(h), h["state"]) for h in found}
    if missing:
        raise cp.PresetError(f"{what}: no hits in {sorted(missing)}")
    return found


def section_retina_chip(asset, cfg):
    """Scale chip damage (payload field) on every Retina Reflector hit."""
    scale = cfg["scale"]
    if not isinstance(scale, (int, float)) or not 0 <= scale <= 1:
        raise cp.PresetError("retinaChip.scale must be between 0 and 1")
    edits = []
    for hit in _targets(asset, cfg, "retinaChip"):
        chip = _field_value(asset, hit, "chip")
        value = int(chip * scale + 0.5)
        if chip and value != chip:
            edits.append({**hit_selector(hit), "field": "chip", "expected": chip, "value": value})
    return {"fieldEdits": edits}


THROW_DAMAGE = 116    # damage of a scripted (grab-style) hit
MULTIPLY = 4


def section_grinder_twister_damage(asset, cfg):
    """Scale Salt Grinder and Tongue Twister damage: hit payloads and base grab-hit damage writes.

    The per-state multipliers (``v116 *= k``) are left alone.
    """
    scale = cfg["scale"]
    if not isinstance(scale, (int, float)) or not 0 < scale <= 1:
        raise cp.PresetError("grinderTwisterDamage.scale must be above 0 and at most 1")
    fields, scripts = [], []
    for hit in hits(asset):
        if hit["entityPath"] or not (hit["state"] in cfg["hitStates"] or hit["state"].startswith(tuple(cfg["hitStatePrefixes"]))):
            continue
        damage = _field_value(asset, hit, "damage")
        value = int(damage * scale + 0.5)
        if damage and value != damage:
            fields.append({**hit_selector(hit), "field": "damage", "expected": damage, "value": value})
    for name in cfg["scriptStates"]:
        state = asset.state(name)
        count = 0
        for part in asset.state_parts(state):
            for index, e in enumerate(part["expressions"]):
                if (e["comparison"] or tuple(e["destination"]) != (1, THROW_DAMAGE) or e["opcode"] == MULTIPLY
                        or e["left"][0] != 0):
                    continue
                edit = cp.script_edit(state, part["frame"], index, e, "left", cp.number(e["left"][1]) * scale)
                edit["part"] = part["part"]
                scripts.append(edit)
                count += 1
        if not count:
            raise cp.PresetError(f"grinderTwisterDamage: no damage writes in {name}")
    return {"fieldEdits": fields, "frameScriptEdits": scripts}


SCALING_CAP = 83      # defender's combo scaling; starters cap it with min()
MIN = 12


def section_bubble_starter_scaling(asset, cfg):
    """Give the bubble hits the same starter-scaling cap a reference projectile uses: v83 = min(v83, cap)."""
    cap = cfg["reference"]["cap"]
    if not isinstance(cap, (int, float)) or not 0 < cap < 1:
        raise cp.PresetError("bubbleStarterScaling.reference.cap must be between 0 and 1")
    record = {"opcode": MIN, "left": [1, SCALING_CAP], "right": [0, cp.bits(cap)], "destination": [1, SCALING_CAP]}
    edits = []
    for hit in _targets(asset, cfg, "bubbleStarterScaling"):
        if not _field_value(asset, hit, "damage"):
            continue
        # Slot 0 = airborne victim, 1 = grounded victim (the reference writes the cap in both).
        # Higher slots (tests / other cases) are left alone.
        slots = sorted(sc["slot"] for sc in hit["hitScriptData"]["scripts"])
        if slots[:2] != [0, 1]:
            raise cp.PresetError(f"{hit['state']}: expected airborne and grounded hit scripts, found {slots}")
        for slot in (0, 1):
            edits.append({**hit_selector(hit), "slot": slot, "records": [record]})
    return {"hitScriptPrepends": edits}


def find_parts(asset, entity, state, frame=..., part=None):
    """Frame parts of a state by entity name ('' = Umbrella herself)."""
    return [p for p in asset.parts if entity_name(p) == entity and p["state"] == state
            and (frame is ... or p["frame"] == frame) and (part is None or p["part"] == part)]


def _selector(p):
    return {"entityPath": [list(x) for x in p["entityPath"]], "stateId": p["stateId"], "state": p["state"],
            "frame": p["frame"], "part": p["part"]}


def scale_writes(asset, entity, state, frame, part, dest, opcode, operand, factor, expect=None):
    """frameScriptEdits multiplying the constant ``operand`` of every (dest, opcode) write in one part."""
    edits = []
    for p in find_parts(asset, entity, state, frame, part):
        for index, e in enumerate(p["expressions"]):
            if (e["comparison"] or tuple(e["destination"]) != (1, dest) or e["opcode"] != opcode
                    or e[operand][0] != 0):
                continue
            edits.append({**_selector(p), "expression": index, "opcode": opcode, "destination": dest,
                          "operand": operand, "expectedBits": e[operand][1],
                          "valueBits": cp.bits(cp.number(e[operand][1]) * factor)})
    if expect is not None and len(edits) != expect:
        raise cp.PresetError(f"{entity or 'Umbrella'} {state} f{frame} p{part}: {len(edits)} writes to v{dest}, "
                             f"expected {expect}")
    return edits


def build_part(asset, entity, state, frame, raw, tests=(), buttons=(), condition_flags=None, source=None):
    """A framePartBuildInsert appending a conditional part with ``raw`` expressions to ``frame``.

    The condition is copied from a one-step, button-less conditional part of the same
    entity and its tests replaced by ``tests`` (empty = always true).
    """
    target = find_parts(asset, entity, state, frame)
    if not target:
        raise cp.PresetError(f"{entity or 'Umbrella'} {state} frame {frame} is missing")
    path = target[0]["entityPath"]
    sources = [p for p in asset.parts if p["entityPath"] == path and p["part"] >= 1 and p["condition"]
               and len(p["condition"]["steps"]) == 1
               and all(b == 10 for b in p["condition"]["steps"][0]["buttons"])]
    if not sources:
        raise cp.PresetError(f"{entity or 'Umbrella'}: no plain conditional part to copy a condition from")
    src = source or sources[0]
    edit = {**_selector(target[0]), "condition": {"stateId": src["stateId"], "state": src["state"],
                                                  "frame": src["frame"], "part": src["part"]},
            "dropTests": [], "buttons": list(buttons), "expression": None,
            "rawExpressions": list(raw)}
    if source is None:
        edit["setTests"] = [{"step": 0, "tests": list(tests)}]
    del edit["part"]
    if condition_flags is not None:
        edit["conditionFlags"] = condition_flags
    return edit


def raw(opcode, left, right, dest):
    return {"opcode": opcode, "left": list(left), "right": list(right), "destination": list(dest)}


def const(value):
    return [0, cp.bits(value)]


def var(n):
    return [1, n]


ADD = 2
VERTICAL = 159
TERMINAL = 173


def section_utw_fast_fall(asset, cfg):
    """Under the Weather bubbles fall the same path in 1/k of the time.

    Exact time scaling: every vertical velocity x k, every vertical acceleration x k^2.
    Per-bubble gravity factor (s.FallingBomb v113 -> bubble v134 -> v54) and terminal
    speed (v170 -> bubble v173), the bubble's per-tick upward push (v159 += 5), the
    Starving terminal speed (-16) and the spawn's rise speed (8, scaled on frame 0).
    ``launchScale`` multiplies that rise speed once more, so the bubbles start higher.
    Horizontal drift is unchanged.
    """
    k = cfg["timeScale"]
    if not isinstance(k, (int, float)) or not 1 <= k <= 8:
        raise cp.PresetError("utwFastFall.timeScale must be between 1 and 8")
    launch = cfg["launchScale"]
    if not isinstance(launch, (int, float)) or not 1 <= launch <= 3:
        raise cp.PresetError("utwFastFall.launchScale must be between 1 and 3")
    edits = []
    for part in cfg["bubbleParts"]:
        edits += scale_writes(asset, "", "s.FallingBomb", None, part, 113, cp.ASSIGN, "left", k * k, expect=1)
        edits += scale_writes(asset, "", "s.FallingBomb", None, part, 170, cp.ASSIGN, "left", k, expect=1)
    edits += scale_writes(asset, "", "s.FallingBomb", None, cfg["terminalAdjustPart"], 170, ADD, "right", k, expect=1)
    for state in ("Super_Setup", "Super_Loop"):
        edits += scale_writes(asset, "Bubble_Super", state, None, 0, VERTICAL, ADD, "right", k * k, expect=1)
    edits += scale_writes(asset, "Bubble_Super", "Super_Setup", 1, 3, TERMINAL, cp.ASSIGN, "left", k, expect=1)
    build = build_part(asset, "Bubble_Super", "Super_Setup", 0,
                       [raw(MULTIPLY, var(VERTICAL), const(k * launch), var(VERTICAL))])
    return {"frameScriptEdits": edits, "framePartBuildInserts": [build]}


def section_hop3mp_safe(asset, cfg):
    """3MP (b.MP): add landing recovery until it ends at blockAdvantage.

    The landing pose can neither block nor cancel and only this move uses it, so every added
    tick is one tick of advantage lost. (Cutting the hover instead lands sooner: more advantage.)
    """
    extra = cfg["stockBlockAdvantage"] - cfg["blockAdvantage"]
    if type(extra) is not int or extra < 1:
        raise cp.PresetError("hop3mpSafe.blockAdvantage must be a whole number below stock")
    state = asset.state(cfg["recoveryState"])
    part = asset.part(state, cfg["recoveryFrame"])
    return {"frameDurationEdits": [{**cp.selector(state, cfg["recoveryFrame"]), "expected": part["duration"],
                                    "value": part["duration"] + extra}]}


EQUAL, NONZERO = 18, 21   # condition tests: left == destination constant / left != 0


def test(opcode, left, value=0):
    return {"opcode": opcode, "left": list(left), "right": [0, 0], "destination": const(value) if value else [0, 0],
            "comparison": True}


SET_UNLESS = 15
BLOCKED = 7       # hit scripts: the victim blocked
ATTACKER = 129    # hit scripts: operand kind of the attacking entity's variables


def section_ravenous_mbubble_puddle(asset, cfg):
    """M bubble hits in Ravenous leave a real puddle.

    Stock spawns the puddle at Bobblin_Explode_ForReal f6 in every mode, flagged as a fake that
    never settles when the bubble is Ravenous (v124 == 2). The explosion's attack boxes only
    start on f7, so whether it hit is not known yet at f6. The hit script latches ``latch`` on
    the bubble unless the victim blocked, and an every-tick part then drops a puddle with the
    unflagged spawn stock uses when she jumps off the bubble (``puddleSource``). Setting
    v124 = 3 keeps it to one; nothing reads v124 after f6. (The bubble's own v9 can't be the
    hit test: it means "holding a grabbed victim", and the explosion is a strike.)
    """
    latch, mode = cfg["latch"], cfg["modeVariable"]
    found = [h for h in hits(asset) if entity_name(h) == "Bubble_Bobblin" and h["state"] == cfg["hitState"]]
    if not found:
        raise cp.PresetError(f"ravenousMBubblePuddle: no hits in {cfg['hitState']}")
    record = {"opcode": SET_UNLESS, "left": const(1), "right": var(BLOCKED), "destination": [ATTACKER, latch]}
    prepends = [{**hit_selector(h), "slot": slot, "records": [record]} for h in found for slot in (0, 1)]
    spawn = cfg["puddleSource"]
    source = find_parts(asset, "Bubble_Bobblin", spawn["state"], spawn["frame"], 0)
    if len(source) != 1:
        raise cp.PresetError(f"ravenousMBubblePuddle: {spawn['state']} f{spawn['frame']} is missing")
    drop = build_part(asset, "Bubble_Bobblin", "Bobblin_Explode_ForReal", None,
                      [raw(cp.ASSIGN, const(SATIATED), const(0), var(mode))],
                      tests=[test(NONZERO, var(latch)), test(EQUAL, var(mode), RAVENOUS)])
    drop["spawnFrom"] = {key: source[0][key] for key in ("stateId", "state", "frame", "part")}
    return {"hitScriptPrepends": prepends, "framePartBuildInserts": [drop]}


def section_no_chomp_topoff(asset, cfg):
    """Salt Grinder with zero chomps tops off the current zone instead of moving up one.

    Appended to BiteHitgrab_Recovery f6 after the stock bump parts, so they override it only
    when every chomp was left unused (v171 still at its per-mode start: 10 Ravenous, 9 Satiated)
    and the stock bump condition (v27) holds. Ravenous goes to its full edge, 777 - 111 * v100
    (777/666/555/444, as in the hunger manager); Satiated to 223. Starving still bumps to
    Satiated and Overstuffed is unchanged. Tongue Twister chews are automatic, so it never
    ends with zero chews and is left alone.
    """
    state, frame = cfg["recoveryState"], cfg["recoveryFrame"]
    chomps, gate = cfg["chompsLeftVariable"], cfg["gateVariable"]
    ravenous = build_part(asset, "", state, frame,
                          [raw(MULTIPLY, var(cfg["edgeVariable"]), const(-cfg["edgeStep"]), var(METER)),
                           raw(ADD, var(METER), const(cfg["ravenousFull"]), var(METER))],
                          tests=[test(EQUAL, var(STATE), RAVENOUS), test(EQUAL, var(chomps), cfg["chompsRavenous"]),
                                 test(NONZERO, var(gate))])
    satiated = build_part(asset, "", state, frame, [raw(cp.ASSIGN, const(cfg["satiatedFull"]), const(0), var(METER))],
                          tests=[test(EQUAL, var(STATE), SATIATED), test(EQUAL, var(chomps), cfg["chompsSatiated"]),
                                 test(NONZERO, var(gate))])
    return {"framePartBuildInserts": [ravenous, satiated]}


def section_butterfly_eat(asset, cfg):
    """L bubble eats the butterfly for meter (tops off Satiated 223 / Overstuffed 0) unless LK is held.

    Stock s.CutiePtooie still has the old LK parts (f2, f5-f9: v169 = 1 on button code 4, LK
    released). Their write becomes v169 = 0 (a no-op after f0's reset) and a copy with
    condition flag 4 cleared sets the flag. So holding LK through startup skips the top-off,
    which is how the old version worked; confirmed and kept on 2026-12-19.
    At the spawn frame, a set flag tops off the meter in Satiated/Overstuffed only.
    A clear flag (LK held) picks the let-go ending in every mode: ``endingVariable`` = 0, the
    write stock uses for Starving (the butterfly dodges and the tongue comes out empty).
    """
    flag = cfg["heldFlag"]
    state = asset.state("s.CutiePtooie")
    edits, builds = [], []
    for frame in cfg["heldFrames"]:
        part = asset.part(state, frame, 1)
        (index, e), = cp.expressions_where(part, lambda e: e["opcode"] == cp.ASSIGN
                                           and tuple(e["destination"]) == (1, flag) and e["left"][0] == 0)
        if part["condition"]["steps"][0]["buttons"][cfg["button"]] != cfg["releasedValue"]:
            raise cp.PresetError(f"s.CutiePtooie f{frame}: the released-button part moved")
        edit = cp.script_edit(state, frame, index, e, "left", 0)
        edit["part"] = 1
        edits.append(edit)
        builds.append(build_part(asset, "", "s.CutiePtooie", frame, [raw(cp.ASSIGN, const(1), const(0), var(flag))],
                                 source=part, condition_flags=0))
    for mode, full in ((SATIATED, cfg["satiatedFull"]), (OVERSTUFFED, cfg["overstuffedFull"])):
        builds.append(build_part(asset, "", "s.CutiePtooie", cfg["eatFrame"],
                                 [raw(cp.ASSIGN, const(full), const(0), var(METER))],
                                 tests=[test(NONZERO, var(flag)), test(EQUAL, var(STATE), mode)]))
    builds.append(build_part(asset, "", "s.CutiePtooie", cfg["eatFrame"],
                             [raw(cp.ASSIGN, const(0), const(0), var(cfg["endingVariable"]))],
                             tests=[test(EQUAL, var(flag), 0)]))
    return {"frameScriptEdits": edits, "framePartBuildInserts": builds}


def section_taunt_hold_hp_spit(asset, cfg):
    """Taunts (and the taunt win poses) only spit a Feeding Time swallow if HP was held in startup.

    The swallow child leaves SwallowLoop when its owner is in a taunt-tagged state with
    ``signal`` (v176) == 1. Stock taunts write that 1 on a fixed frame, and the Starving taunt
    rolls 0-4; both become 0. ``latch`` is cleared on the first held frame, set on any
    ``heldFrames`` frame where HP is held (button code 3), and raises the signal on the stock frame.
    """
    latch, signal = cfg["latch"], cfg["signal"]
    hold = [{"step": 0, "button": cfg["button"], "expected": 10, "value": cfg["heldValue"]}]
    edits, builds = [], []
    for entry in cfg["states"]:
        state, frames = entry["state"], entry["heldFrames"]
        if "randomFrame" in entry:
            edits += scale_writes(asset, "", state, entry["randomFrame"], 0, signal, MIN, "right", 0, expect=1)
        else:
            edits += scale_writes(asset, "", state, entry["signalFrame"], 0, signal, cp.ASSIGN, "left", 0, expect=1)
        builds.append(build_part(asset, "", state, frames[0], [raw(cp.ASSIGN, const(0), const(0), var(latch))]))
        for frame in frames:
            builds.append(build_part(asset, "", state, frame, [raw(cp.ASSIGN, const(1), const(0), var(latch))],
                                     buttons=hold, condition_flags=0))
        builds.append(build_part(asset, "", state, entry["signalFrame"],
                                 [raw(cp.ASSIGN, const(1), const(0), var(signal))],
                                 tests=[test(NONZERO, var(latch))]))
    return {"frameScriptEdits": edits, "framePartBuildInserts": builds}


def _not_done(name):
    def section(asset, cfg):
        raise NotImplementedError(f"{name} is not implemented yet")
    return section


SECTIONS = {name: _not_done(name) for name in (
    "retinaChip", "grinderTwisterDamage", "bubbleStarterScaling", "utwFastFall", "hop3mpSafe",
    "lensUndizzyBlockable", "ravenousMBubblePuddle", "noChompTopOff", "butterflyEat", "tauntHoldHpSpit")}
SECTIONS["retinaChip"] = section_retina_chip
SECTIONS["grinderTwisterDamage"] = section_grinder_twister_damage
SECTIONS["bubbleStarterScaling"] = section_bubble_starter_scaling
SECTIONS["utwFastFall"] = section_utw_fast_fall
SECTIONS["hop3mpSafe"] = section_hop3mp_safe
SECTIONS["ravenousMBubblePuddle"] = section_ravenous_mbubble_puddle
SECTIONS["noChompTopOff"] = section_no_chomp_topoff
SECTIONS["butterflyEat"] = section_butterfly_eat
SECTIONS["tauntHoldHpSpit"] = section_taunt_hold_hp_spit


def compile_rebalance_pass(asset, preset):
    unknown = set(preset) - TOP_KEYS - set(SECTIONS)
    if unknown:
        raise cp.PresetError(f"unknown preset section(s): {', '.join(sorted(unknown))}")
    fragments = []
    for name, compiler in SECTIONS.items():
        cfg = preset.get(name, {})
        if not isinstance(cfg, dict):
            raise cp.PresetError(f"section {name} is not an object")
        if cfg.get("enabled"):
            fragments.append(compiler(asset, cfg))
    return merge(fragments)
