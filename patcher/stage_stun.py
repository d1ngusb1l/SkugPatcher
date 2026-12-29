"""Validate a portable stun edit and stage a modified FOIT in a new file."""

import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import struct
import sys

from discover_hits import load_reader
import foit_structure
import frame_scripts
import frame_parts
import transition_edits
import stage_cache
import batch_edits
import hit_fields
import var_defaults

HIT_SELECTOR = {"entityPath", "stateId", "state", "frame", "part"}
# Payload bytes 23-26: what a contact does per case (0 none, 1 hit, 2 blocked,
# 3 grab, 4 seen on summons). Order inferred from throws (grounded only,
# airborne only) and anti-air hits across 411 authored hits.
CONTACT_CASES = ("airborneHit", "airborneBlock", "groundedHit", "groundedBlock")
CONTACT_OFFSET = 23
INSERT_KEYS = {"entityPath", "state", "stateId", "index", "sourceState", "sourceStateId",
               "sourceTransition", "target", "targetId"}


def valid_rectangle(value):
    return (isinstance(value, list) and len(value) == 4
            and all(type(n) is int and -(2**31) <= n < 2**31 for n in value)
            and value[0] <= value[1] and value[2] <= value[3])


def patch_edits(patch, source_hash):
    required = {"version", "foitSha256", "edits"}
    if not isinstance(patch, dict) or not required <= patch.keys() <= required | {
            "boxEdits", "scriptEdits", "contactEdits", "transitionInserts", "fieldEdits",
            "frameScriptEdits", "frameDurationEdits", "frameExpressionInserts", "framePartInserts",
            "framePartBuildInserts", "transitionDeletes", "transitionComposeInserts", "transitionTestEdits",
            "partTestEdits", "stateTagEdits", "stateAppends", "hitScriptPrepends",
            "frameScriptReplaces", "variableDefaultEdits"}:
        raise ValueError("Expected a versioned stun patch")
    if type(patch["version"]) is not int or patch["version"] != 1:
        raise ValueError("Unsupported patch version")
    if source_hash != patch["foitSha256"]:
        raise ValueError("Patch targets a different FOIT")
    edits = patch["edits"]
    boxes = patch.get("boxEdits", [])
    scripts = patch.get("scriptEdits", [])
    contacts = patch.get("contactEdits", [])
    inserts = patch.get("transitionInserts", [])
    fields = patch.get("fieldEdits", [])
    frames = patch.get("frameScriptEdits", [])
    durations = patch.get("frameDurationEdits", [])
    expressions = patch.get("frameExpressionInserts", [])
    if (not all(isinstance(items, list)
                for items in (edits, boxes, scripts, contacts, inserts, fields, frames, durations, expressions))
            or not (edits or boxes or scripts or contacts or inserts or fields or frames or durations
                    or expressions or patch.get("framePartInserts")
                    or patch.get("framePartBuildInserts") or patch.get("transitionDeletes")
                    or patch.get("transitionComposeInserts") or patch.get("transitionTestEdits")
                    or patch.get("partTestEdits") or patch.get("stateTagEdits")
                    or patch.get("stateAppends") or patch.get("hitScriptPrepends")
                    or patch.get("frameScriptReplaces") or patch.get("variableDefaultEdits"))):
        raise ValueError("Expected at least one edit")
    for insert in inserts:
        if not isinstance(insert, dict) or set(insert) != INSERT_KEYS or any(
                type(insert[key]) is not int or insert[key] < 0
                for key in ("stateId", "index", "sourceStateId", "sourceTransition", "targetId")):
            raise ValueError("Invalid transition insert")
    return edits, boxes, scripts, contacts, inserts, fields, frames, durations, expressions


def load_patch_selection(path, source):
    if not path.is_dir():
        return json.loads(path.read_text(encoding="utf-8-sig"))
    source_hash = hashlib.sha256(source).hexdigest()
    combined = {"version": 1, "foitSha256": source_hash, "edits": [], "boxEdits": [], "scriptEdits": [],
                "contactEdits": [], "transitionInserts": [], "fieldEdits": [],
                "frameScriptEdits": [], "frameDurationEdits": [],
                "frameExpressionInserts": [], "framePartInserts": [],
                "framePartBuildInserts": [], "transitionDeletes": [], "transitionComposeInserts": [],
                "transitionTestEdits": [], "partTestEdits": [], "stateTagEdits": [], "stateAppends": [],
                "hitScriptPrepends": [], "frameScriptReplaces": [], "variableDefaultEdits": []}
    files = sorted(
        (item for item in path.iterdir() if item.is_file() and item.suffix.casefold() == ".json"),
        key=lambda item: (item.name.casefold(), item.name),
    )
    if not files:
        raise ValueError("No enabled JSON patch files in the autoload folder")
    for file in files:
        try:
            edits, boxes, scripts, contacts, inserts, fields, frames, durations, expressions = patch_edits(
                json.loads(file.read_text(encoding="utf-8-sig")), source_hash)
        except (OSError, ValueError, TypeError) as error:
            raise ValueError(f"{file.name}: {error}") from error
        combined["edits"].extend(edits)
        combined["boxEdits"].extend(boxes)
        combined["scriptEdits"].extend(scripts)
        combined["contactEdits"].extend(contacts)
        combined["transitionInserts"].extend(inserts)
        combined["fieldEdits"].extend(fields)
        combined["frameScriptEdits"].extend(frames)
        combined["frameDurationEdits"].extend(durations)
        combined["frameExpressionInserts"].extend(expressions)
        extra = json.loads(file.read_text(encoding="utf-8-sig"))
        for key in ("framePartInserts", "framePartBuildInserts", "transitionDeletes", "transitionComposeInserts", "transitionTestEdits",
                    "partTestEdits", "stateTagEdits", "stateAppends", "hitScriptPrepends", "frameScriptReplaces",
                    "variableDefaultEdits"):
            items = extra.get(key, [])
            if not isinstance(items, list):
                raise ValueError(f"{file.name}: {key} must be a list")
            combined[key].extend(items)
    return combined


def resolve_hit(hits, edit):
    if any(type(edit[key]) is not int or not 0 <= edit[key] <= 65535
           for key in ("stateId", "part")):
        raise ValueError("Expected unsigned 16-bit hit selector")
    if edit["frame"] is not None and (type(edit["frame"]) is not int or edit["frame"] < 0):
        raise ValueError("Frame must be a nonnegative integer or null")
    path = edit["entityPath"]
    if not isinstance(path, list) or any(
        not isinstance(item, list) or len(item) != 2 or type(item[0]) is not int
        or item[0] < 0 or not isinstance(item[1], str) for item in path
    ):
        raise ValueError("Invalid entity path")
    matches = [
        hit for hit in hits
        if hit["entityPath"] == tuple(map(tuple, path))
        and all(hit[key] == edit[key] for key in ("stateId", "state", "frame", "part"))
    ]
    if len(matches) != 1:
        raise ValueError(f"Hit selector is missing or ambiguous: {edit['state']}")
    return matches[0]


def stage(reader, source, art_size, patch):
    # Re-walks of unchanged bytes are served from a content-keyed cache (stage_cache.py);
    # set SKUG_NO_STAGE_CACHE=1 to stage without it.
    if not os.environ.get("SKUG_NO_STAGE_CACHE"):
        stage_cache.enable()
    edits, boxes, scripts, contacts, inserts, fields, frames, durations, expressions = patch_edits(
        patch, hashlib.sha256(source).hexdigest())
    sprites, offset = reader.frame_table(source, art_size, include_box_offsets=bool(boxes))
    hits = []
    if edits or scripts or contacts or fields:
        reader.read_move_table(reader.Cursor(source, offset), len(source), len(sprites),
                               True, hit_catalog=hits)
    pending = {}
    for edit in edits:
        if not isinstance(edit, dict) or set(edit) != HIT_SELECTOR | {"expected", "value"}:
            raise ValueError("Invalid stun edit")
        if any(type(edit[key]) is not int or not 0 <= edit[key] <= 65535
               for key in ("expected", "value")):
            raise ValueError("Expected unsigned 16-bit integers")
        offset = resolve_hit(hits, edit)["offset"]
        if offset in pending:
            raise ValueError("Duplicate hit edit")
        if int.from_bytes(source[offset:offset + 2], "little") != edit["expected"]:
            raise ValueError(f"Unexpected original stun word: {edit['state']}")
        pending[offset] = edit["value"].to_bytes(2, "little")
    for edit in scripts:
        if not isinstance(edit, dict) or set(edit) - {"expectedRight", "arithmetic"} != HIT_SELECTOR | {
            "slot", "expression", "destination", "expectedBits", "valueBits",
        }:
            raise ValueError("Invalid scripted reaction edit")
        if any(type(edit[key]) is not int or not 0 <= edit[key] <= limit for key, limit in (
            ("slot", 3), ("expression", 65535), ("destination", 255),
            ("expectedBits", 0xffffffff), ("valueBits", 0xffffffff),
        )):
            raise ValueError("Invalid reaction operand selector or bits")
        hit = resolve_hit(hits, edit)
        slot_expressions = next((item["expressions"] for item in hit["hitScriptData"]["scripts"]
                                 if item["slot"] == edit["slot"]), [])
        if edit["expression"] >= len(slot_expressions):
            raise ValueError("Reaction expression is missing")
        expression = slot_expressions[edit["expression"]]
        if "arithmetic" in edit:
            # Opt-in: the constant right operand of a multiply (4), max (11) or min (12), as in combo scaling writes.
            if (edit["arithmetic"] not in (4, 11, 12) or "expectedRight" in edit or expression["comparison"]
                    or expression["opcode"] != edit["arithmetic"]
                    or expression["destination"] != (1, edit["destination"])
                    or expression["right"] != (0, edit["expectedBits"])):
                raise ValueError("Reaction expression is not the expected arithmetic")
            offset = expression["leftOffset"] + (1 if expression["left"][0] & 1 else 4)
            value = edit["valueBits"].to_bytes(4, "little")
            if not math.isfinite(struct.unpack("<f", value)[0]) or offset in pending:
                raise ValueError("Duplicate or nonfinite reaction operand edit")
            pending[offset] = value
            continue
        # Opcode 1 assigns its constant. Opcodes 14 and 15 assign it depending
        # on script variable 7 (15 fired and 14 did not in every observed
        # contact); only their constant operand is replaced.
        expected_right = {1: (0, 0), 14: (1, 7), 15: (1, 7)}.get(expression["opcode"])
        if "expectedRight" in edit:
            # Opt-in: a conditional assignment gated on another script variable (e.g. v158).
            right = edit["expectedRight"]
            if (expression["opcode"] not in (14, 15) or not isinstance(right, list) or len(right) != 2
                    or right[0] != 1 or type(right[1]) is not int or not 0 <= right[1] <= 255):
                raise ValueError("expectedRight must name a script variable [1, n] on opcode 14 or 15")
            expected_right = (1, right[1])
        if (expected_right is None or expression["comparison"]
                or expression["destination"] != (1, edit["destination"])
                or expression["left"] != (0, edit["expectedBits"])
                or expression["right"] != expected_right):
            raise ValueError("Reaction expression is not the expected constant assignment")
        offset = expression["leftOffset"]
        value = edit["valueBits"].to_bytes(4, "little")
        if not math.isfinite(struct.unpack("<f", value)[0]) or offset in pending:
            raise ValueError("Duplicate or nonfinite reaction operand edit")
        pending[offset] = value
    for edit in contacts:
        if not isinstance(edit, dict) or set(edit) != HIT_SELECTOR | {"case", "expected", "value"}:
            raise ValueError("Invalid contact edit")
        if edit["case"] not in CONTACT_CASES or any(
                type(edit[key]) is not int or not 0 <= edit[key] <= 4 for key in ("expected", "value")):
            raise ValueError("Contact edits need a known case and values 0-4")
        hit = resolve_hit(hits, edit)
        if hit["size"] < CONTACT_OFFSET + len(CONTACT_CASES):
            raise ValueError("Hit payload is too short for contact codes")
        offset = hit["offset"] + CONTACT_OFFSET + CONTACT_CASES.index(edit["case"])
        if source[offset] != edit["expected"] or offset in pending:
            raise ValueError(f"Unexpected or duplicate contact code: {edit['state']}")
        pending[offset] = bytes([edit["value"]])
    for edit in fields:
        if (not isinstance(edit, dict) or set(edit) != HIT_SELECTOR | {"field", "expected", "value"}
                or edit["field"] not in hit_fields.FIELDS):
            raise ValueError("Invalid hit field edit")
        hit = resolve_hit(hits, edit)
        relative, expected = hit_fields.encode(edit["field"], edit["expected"])
        _, value = hit_fields.encode(edit["field"], edit["value"])
        offset = hit["offset"] + relative
        if offset + len(value) > hit["offset"] + hit["size"]:
            raise ValueError("Hit payload is too short for this field")
        if bytes(source[offset:offset + len(value)]) != expected or offset in pending:
            raise ValueError(f"Unexpected or duplicate {edit['field']} value: {edit['state']}")
        pending[offset] = value
    for edit in boxes:
        if not isinstance(edit, dict) or set(edit) != {
            "sprite", "group", "box", "scope", "expected", "value",
        } or edit["scope"] != "shared-sprite":
            raise ValueError("Geometry edits require explicit shared-sprite scope")
        sprite, group, box = (edit[key] for key in ("sprite", "group", "box"))
        if (any(type(index) is not int for index in (sprite, group, box))
                or not 1 <= sprite <= len(sprites) or not 0 <= group < 3):
            raise ValueError("Invalid sprite or geometry group")
        record = sprites[sprite - 1]
        if not 0 <= box < len(record["boxes"][group]):
            raise ValueError("Geometry box index is out of range")
        if edit["expected"] != list(record["boxes"][group][box]):
            raise ValueError("Unexpected original geometry")
        value = edit["value"]
        if not valid_rectangle(value):
            raise ValueError("Geometry requires ordered top, bottom, left and right coordinates")
        offset = record["boxOffsets"][group][box]
        if offset in pending:
            raise ValueError("Duplicate geometry edit")
        pending[offset] = struct.pack("<4i", *value)
    duration_inserts = []
    if frames or durations or expressions:
        entries = any(isinstance(edit, dict) and edit.get("frame") == "entry" for edit in frames)
        catalog = frame_scripts.catalog_with_entries if entries else frame_scripts.catalog
        parts = catalog(reader, source, art_size)
        # Indexes refer to each list as earlier inserts leave it, so they are
        # checked when applied; here the source constants are checked.
        seen = []
        for edit in expressions:
            frame_scripts.resolve_expression_insert(parts, source, edit, check_index=False)
            if edit in seen:
                raise ValueError("Duplicate frame expression insert")
            seen.append(edit)
        for edit in frames:
            offset, value = frame_scripts.resolve(parts, edit)
            if offset in pending:
                raise ValueError("Duplicate frame script edit")
            pending[offset] = value
        selected = set()
        for edit in durations:
            part, value = frame_scripts.resolve_duration(parts, edit)
            if part["headerOffset"] in selected:
                raise ValueError("Duplicate frame duration edit")
            selected.add(part["headerOffset"])
            if part["hasDuration"]:
                if part["durationPoint"] in pending:
                    raise ValueError("Duplicate frame duration edit")
                pending[part["durationPoint"]] = value.to_bytes(2, "little")
            else:
                duration_inserts.append(edit)
    defaults = patch.get("variableDefaultEdits", [])
    if not isinstance(defaults, list):
        raise ValueError("variableDefaultEdits must be a list")
    for offset, value in var_defaults.resolve(reader, source, art_size, defaults).items():
        if offset in pending:
            raise ValueError("Variable start value edit overlaps another edit")
        pending[offset] = value
    output = bytearray(source)
    for offset, value in pending.items():
        output[offset:offset + len(value)] = value
    part_tests = patch.get("partTestEdits", [])
    if not isinstance(part_tests, list):
        raise ValueError("partTestEdits must be a list")
    late_tests = [edit for edit in part_tests if isinstance(edit, dict) and edit.get("afterInserts")]
    part_tests = [edit for edit in part_tests if not (isinstance(edit, dict) and edit.get("afterInserts"))]
    state_tags = patch.get("stateTagEdits", [])
    if state_tags:
        # In-place state tag swaps (frame_parts.apply_state_tag_edits verifies).
        output = bytearray(frame_parts.apply_state_tag_edits(reader, bytes(output), art_size, state_tags))
    if part_tests:
        # In-place retargeting of conditional parts' tests (frame_parts.apply_test_edits verifies).
        output = bytearray(frame_parts.apply_test_edits(reader, bytes(output), art_size, part_tests))
    # Size-changing edits run last, on the already edited bytes, so every
    # in-place offset above was resolved against the unshifted source.
    for edit in expressions:
        before = bytes(output)
        output, _ = foit_structure.insert_frame_expression(reader, before, art_size, edit)
        foit_structure.verify_frame_expression(reader, before, output, art_size, edit)
    for edit in duration_inserts:
        before = bytes(output)
        output, _ = foit_structure.insert_frame_duration(reader, before, art_size, edit)
        foit_structure.verify_frame_duration(reader, before, output, art_size, edit)
    part_inserts = patch.get("framePartInserts", [])
    if not isinstance(part_inserts, list):
        raise ValueError("framePartInserts must be a list")
    batched = not os.environ.get("SKUG_NO_BATCH")
    try:
        # One pass and one verification for the whole kind (batch_edits.py).
        if not (batched and part_inserts):
            raise batch_edits.Unbatchable("sequential")
        output = batch_edits.insert_parts(reader, bytes(output), art_size, part_inserts)
    except batch_edits.Unbatchable:
        for edit in part_inserts:
            # Appends a copied conditional part to a frame (see frame_parts.py).
            before = bytes(output)
            output = frame_parts.insert(reader, before, art_size, edit)
            frame_parts.verify(reader, before, output, art_size, edit)
    builds = patch.get("framePartBuildInserts", [])
    if not isinstance(builds, list):
        raise ValueError("framePartBuildInserts must be a list")
    try:
        if not (batched and builds):
            raise batch_edits.Unbatchable("sequential")
        output = batch_edits.build_parts(reader, bytes(output), art_size, builds)
    except batch_edits.Unbatchable:
        for edit in builds:
            # Appends a new conditional part built from copied pieces (frame_parts.build_insert verifies it).
            output = frame_parts.build_insert(reader, bytes(output), art_size, edit)
    try:
        if not (batched and inserts):
            raise batch_edits.Unbatchable("sequential")
        output = batch_edits.insert_transitions(reader, bytes(output), art_size, inserts)
    except batch_edits.Unbatchable:
        for insert in inserts:
            before = bytes(output)
            output, _ = foit_structure.insert_transition(reader, before, art_size, insert)
            foit_structure.verify_insert(reader, before, output, art_size, insert)
    deletes = patch.get("transitionDeletes", [])
    composes = patch.get("transitionComposeInserts", [])
    if not isinstance(deletes, list) or not isinstance(composes, list):
        raise ValueError("transitionDeletes and transitionComposeInserts must be lists")
    # Addressed by stock position, resolved against the lists as edited so far (transition_edits.py).
    output = transition_edits.apply_all(reader, source, bytes(output), art_size, deletes, composes)
    tests = patch.get("transitionTestEdits", [])
    if not isinstance(tests, list):
        raise ValueError("transitionTestEdits must be a list")
    output = transition_edits.apply_test_edits(reader, source, output, art_size, tests)
    if late_tests:
        # Test edits flagged afterInserts address parts the inserts above added.
        output = frame_parts.apply_test_edits(reader, bytes(output), art_size, late_tests)
    appends = patch.get("stateAppends", [])
    if not isinstance(appends, list):
        raise ValueError("stateAppends must be a list")
    # Compiled profile filenames can sort the air extension before its base.
    # Insert extra PP routes after changes that rely on fixed transition indexes.
    priority = {"jetSuperAir": 1, "lenient-pp": 2}
    appends = sorted(appends, key=lambda item: priority.get(item.get("kind"), 0) if isinstance(item, dict) else 0)
    for item in appends:
        # New states assembled from the staged FOIT, appended last (state_append.py verifies).
        if isinstance(item, dict) and item.get("kind") == "scalpelRecovery":
            import scalpel_followup
            output = scalpel_followup.apply(reader, bytes(output), art_size)
            continue
        if isinstance(item, dict) and item.get("kind") == "pummelAssist":
            import chair_and_assist
            output = chair_and_assist.pummel_assist(reader, bytes(output), art_size)
            continue
        if isinstance(item, dict) and item.get("kind") == "chairFlight":
            import chair_and_assist
            output = chair_and_assist.flight(reader, bytes(output), art_size, item)
            continue
        if isinstance(item, dict) and item.get("kind") == "grabBuffer":
            import chair_and_assist
            output = chair_and_assist.grab_buffer(reader, bytes(output), art_size, item)
            continue
        if isinstance(item, dict) and item.get("kind") == "fridge":
            import fridge
            output = fridge.apply(reader, bytes(output), art_size, item)
            continue
        if isinstance(item, dict) and item.get("kind") == "jumpFlash":
            import state_append
            output = state_append.jump_flash(reader, bytes(output), art_size, item)
            continue
        if isinstance(item, dict) and item.get("kind") == "goodfellowsDrop":
            import goodfellows
            output = goodfellows.apply(reader, bytes(output), art_size, item.get("config", {}))
            continue
        if isinstance(item, dict) and item.get("kind") == "peacockTeleport":
            import peacock_teleport
            output = peacock_teleport.apply(reader, bytes(output), art_size)
            continue
        if isinstance(item, dict) and item.get("kind") == "bunnyPairs":
            import bunny_pairs
            output = bunny_pairs.apply(reader, bytes(output), art_size, item)
            continue
        if isinstance(item, dict) and item.get("kind") == "jetSuperAir":
            import jet_super
            output = jet_super.apply_air(reader, bytes(output), art_size)
            continue
        if isinstance(item, dict) and item.get("kind") == "jetSuper":
            import jet_super
            output = jet_super.apply(reader, bytes(output), art_size, item["config"])
            continue
        if isinstance(item, dict) and item.get("kind") == "lenient-pp":
            import lenient_pp
            output = lenient_pp.apply(reader, bytes(output), art_size)
            continue
        if isinstance(item, dict) and item.get("kind") == "painwheel":
            import painwheel
            output = painwheel.apply(reader, bytes(output), art_size, item["config"])
            continue
        if isinstance(item, dict) and item.get("kind") == "cerebella":
            import cerebella_moves
            output = cerebella_moves.apply(reader, bytes(output), art_size, item["config"])
            continue
        if isinstance(item, dict) and item.get("kind") == "annieReverts":
            import annie_reverts
            output = annie_reverts.apply(reader, bytes(output), art_size, item["config"])
            continue
        if isinstance(item, dict) and item.get("kind") == "annieStar":
            import annie_star
            output = annie_star.apply(reader, bytes(output), art_size, item["config"])
            continue
        if isinstance(item, dict) and item.get("kind") == "annieBeam":
            import annie_beam
            output = annie_beam.apply(reader, bytes(output), art_size,
                                      annie_beam.with_steering(item["config"], appends))
            continue
        if isinstance(item, dict) and item.get("kind") == "annieBeamSteering":
            continue  # read by annieBeam above; nothing on its own
        if isinstance(item, dict) and item.get("kind") == "annieStarBar":
            import annie_star_bar
            output = annie_star_bar.apply(reader, bytes(output), art_size, item["config"])
            continue
        if isinstance(item, dict) and item.get("kind") == "annieDivekick":
            import annie_divekick
            output = annie_divekick.apply(reader, bytes(output), art_size, item["config"])
            continue
        if isinstance(item, dict) and item.get("kind") == "fortuneJlk":
            import fortune_jlk
            output = fortune_jlk.apply(reader, bytes(output), art_size, item["config"])
            continue
        if isinstance(item, dict) and item.get("kind") == "fortuneAssist":
            import fortune_assist
            output = fortune_assist.apply(reader, bytes(output), art_size, item["config"])
            continue
        if isinstance(item, dict) and item.get("kind") == "roboHeads":
            import robo_heads
            output = robo_heads.apply(reader, bytes(output), art_size, item["config"])
            continue
        if isinstance(item, dict) and item.get("kind") == "dahliaAssistC4":
            import dahlia_c4
            output = dahlia_c4.apply(reader, bytes(output), art_size, item["config"])
            continue
        if isinstance(item, dict) and item.get("kind") == "dahliaOilSlide":
            import dahlia_barrel
            output = dahlia_barrel.apply_slide(reader, bytes(output), art_size, item["config"])
            continue
        if isinstance(item, dict) and item.get("kind") == "dahliaBarrelDamage":
            import dahlia_barrel
            output = dahlia_barrel.apply_damage(reader, bytes(output), art_size, item["config"])
            continue
        if isinstance(item, dict) and item.get("kind") == "chargeFlames":
            import charge_flames
            output = charge_flames.apply(reader, bytes(output), art_size, item["config"])
            continue
        if isinstance(item, dict) and item.get("kind") == "storedHatred":
            import stored_hatred
            output = stored_hatred.apply(reader, bytes(output), art_size, item["config"])
            continue
        if isinstance(item, dict) and item.get("kind") == "moveIds":
            import move_ids
            output = move_ids.apply(reader, bytes(output), art_size, item["config"])
            continue
        if isinstance(item, dict) and item.get("kind") == "slurpArmor":
            import slurp_armor
            output = slurp_armor.apply(reader, bytes(output), art_size)
            continue
        if isinstance(item, dict) and item.get("kind") == "elizaSlaughter":
            import eliza_slaughter
            output = eliza_slaughter.apply(reader, bytes(output), art_size, item["config"])
            continue
        if isinstance(item, dict) and item.get("kind") == "elizaSummons":
            import eliza_summons
            output = eliza_summons.apply(reader, bytes(output), art_size, item["config"])
            continue
        if isinstance(item, dict) and item.get("kind") == "filiaAir":
            import filia_air
            output = filia_air.apply(reader, bytes(output), art_size, item["config"])
            continue
        if isinstance(item, dict) and item.get("kind") == "motorBrigadeGrab":
            import motor_brigade
            output = motor_brigade.apply(reader, bytes(output), art_size)
            continue
        if isinstance(item, dict) and item.get("kind") == "dhcBounce":
            import dhc_bounce
            output = dhc_bounce.apply(reader, bytes(output), art_size, item)
            continue
        if not isinstance(item, dict) or item.get("kind") != "blackdahliaStitchedSuper":
            raise ValueError("Unknown state append kind")
        import build_stitch
        import state_append
        cfg = item["config"]
        new_states, ids = build_stitch.build(reader, bytes(output), art_size, cfg)
        entry = build_stitch.entry_inserts(reader, bytes(output), art_size, source, art_size, cfg,
                                           ids[cfg.get("entryState", "s.SuperStitch")])
        output = state_append.append(reader, bytes(output), art_size, new_states, entry)
        if cfg.get("rounds"):
            import stitch_bullets
            output = stitch_bullets.apply(reader, bytes(output), art_size, cfg["rounds"])
        if cfg.get("dhc"):
            output = state_append.replace_spans(reader, bytes(output), art_size,
                                                build_stitch.dhc_replacements(reader, bytes(output), art_size, cfg))
        if cfg.get("hitboxes"):
            import sprite_boxes
            output, _ = sprite_boxes.apply(reader, bytes(output), art_size, cfg["hitboxes"], ids)
    for item in appends:
        if item["kind"] == "bunnyPairs":
            # After the stitched super remaps DHC4 and installs its stock gates.
            import bunny_pairs
            output = bunny_pairs.dhc(reader, bytes(output), art_size, item)
    prepends = patch.get("hitScriptPrepends", [])
    if not isinstance(prepends, list):
        raise ValueError("hitScriptPrepends must be a list")
    if prepends:
        import hit_prepends
        output = hit_prepends.apply(reader, bytes(output), art_size, prepends)
    replaces = patch.get("frameScriptReplaces", [])
    if not isinstance(replaces, list):
        raise ValueError("frameScriptReplaces must be a list")
    if replaces:
        import frame_replaces
        output = frame_replaces.apply(reader, bytes(output), art_size, replaces)
    return output


def locate_character(reader, folder, character):
    member = f"characters/{character}.foit"
    for archive in ("characters-foits.gfs", "characters-foits-retail.gfs"):
        path = folder / archive
        if not path.is_file():
            continue
        try:
            offset, size = reader.asset_location(folder, archive, member)
        except ValueError as error:
            if str(error) == "Missing " + member:
                continue
            raise
        return path, offset, size
    raise ValueError(f"No archive contains {member}")


def stage_selection(reader, folder, selections, output_path, full_archive):
    archive = None
    staged = {}
    for character, selection in selections:
        try:
            source_path, offset, size = locate_character(reader, folder, character)
            if archive is not None and source_path != archive:
                raise ValueError("Roster patches must target members of the same source archive")
            archive = source_path
            with archive.open("rb") as source:
                source.seek(offset)
                original = source.read(size)
            if len(original) != size:
                raise ValueError("Truncated character data")
            art = reader.first_asset(
                folder, ["characters-art.gfs", "characters-art-retail.gfs"],
                f"characters/{character}.art",
            )
            patch = load_patch_selection(selection, original) if isinstance(selection, Path) else selection
            modified = stage(reader, original, len(art), patch)
            if offset in staged:
                raise ValueError("Archive entry identity changed")
            staged[offset] = (modified, hashlib.sha256(original).digest(), f"characters/{character}.foit")
        except (OSError, ValueError, TypeError) as error:
            raise ValueError(f"{character}: {error}") from error
    if full_archive and any(len(modified) != size for modified, _, _ in staged.values()):
        # A size change moves every later asset: rebuild the archive table.
        replacements = {name: (digest, bytes(modified)) for modified, digest, name in staged.values()}
        try:
            foit_structure.rebuild_gfs(archive, output_path, replacements)
            foit_structure.verify_gfs(archive, output_path, replacements)
        except (OSError, ValueError):
            if output_path.exists():
                output_path.unlink()
            raise
        return
    created = False
    try:
        with output_path.open("x+b") as output:
            created = True
            if full_archive:
                with archive.open("rb") as source:
                    shutil.copyfileobj(source, output)
            for offset, (modified, original_hash, _) in staged.items():
                if full_archive:
                    output.seek(offset)
                    if hashlib.sha256(output.read(len(modified))).digest() != original_hash:
                        raise ValueError("Source archive changed during staging")
                    output.seek(offset)
                output.write(modified)
    except (OSError, ValueError):
        if created:
            output_path.unlink()
        raise


def roster_selections(reader, profile, *, allow_empty=False):
    if not profile.is_dir():
        raise ValueError("Expected a roster profile directory")
    playable = {name for _, name in reader.PLAYABLE_CHARACTERS}
    selections = [(path.name, path) for path in sorted(profile.iterdir())
                  if path.is_dir() and any(
                      item.is_file() and item.suffix.casefold() == ".json"
                      for item in path.iterdir())]
    if not selections and not allow_empty:
        raise ValueError("No enabled per-character patch folders in the roster profile")
    unknown = [name for name, _ in selections if name not in playable]
    if unknown:
        raise ValueError("Unknown character folders: " + ", ".join(unknown))
    return selections


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reader", type=Path)
    parser.add_argument("game", type=Path)
    parser.add_argument("character", help="FOIT asset name, or 'roster' with --archive")
    parser.add_argument("patch", type=Path, help="JSON file or a per-character autoload directory")
    parser.add_argument("output", type=Path)
    parser.add_argument("--archive", action="store_true",
                        help="Stage a full GFS archive copy instead of an isolated FOIT")
    args = parser.parse_args()
    try:
        reader = load_reader(args.reader)
        playable = {name for _, name in reader.PLAYABLE_CHARACTERS}
        if args.character == "roster":
            if not args.archive:
                raise ValueError("Roster staging requires --archive and a profile directory")
            selections = roster_selections(reader, args.patch)
        elif args.character in playable:
            selections = [(args.character, args.patch)]
        else:
            raise ValueError("Expected a playable character FOIT asset name")
        stage_selection(reader, args.game / "data01", selections, args.output, args.archive)
    except (OSError, ValueError, TypeError) as error:
        print(f"Stun staging failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
