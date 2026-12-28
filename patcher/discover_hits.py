"""Locate authored hit payloads in the player's own fighter files."""

import argparse
import hashlib
import importlib
import importlib.util
import inspect
import json
from pathlib import Path
import sys

from stun_model import stun_writes


# Labels for authored child tables on the exact FOIT revisions we inspected.
# These labels do not classify live entities or change patch selectors.
CHILD_LABELS = {
    ("parasoul", "000b9114756f26bba973ef90f72fb585ad39db1175717e0144f496fedfbc9fd2"): {
        32: "Tear Shot",
        34: "Set tear",
    },
    ("peacock", "deed094c9012d612ec9328703b220e43a2ca0ea1b9e7beffe85304ca87c81807"): {
        30: "Plane",
    },
}


def load_reader(path):
    if path is None:
        label = "embedded FOIT reader"
        try:
            reader = importlib.import_module("_skug_bundled_reader")
        except ImportError as error:
            raise ValueError(f"Cannot load FOIT reader: {label}") from error
    else:
        spec = importlib.util.spec_from_file_location("palette_preview", path)
        label = str(path)
        if spec is None or spec.loader is None:
            raise ValueError(f"Cannot load FOIT reader: {label}")
        reader = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(reader)
    required = {
        "asset_location": (),
        "frame_table": ("include_box_offsets",),
        "read_move_table": ("hit_catalog", "spawn_catalog", "behavior_catalog"),
    }
    for name, parameters in required.items():
        function = getattr(reader, name, None)
        if not callable(function) or not set(parameters) <= inspect.signature(function).parameters.keys():
            raise ValueError(f"Incompatible FOIT reader: {label}. Use foit_reader.py from this repository.")
    return reader


def discover(reader, game, character, state, include_root, include_children, include_behavior=False):
    folder = game / "data01"
    name = "characters/" + character
    foit = reader.first_asset(
        folder, ["characters-foits.gfs", "characters-foits-retail.gfs"], name + ".foit"
    )
    art = reader.first_asset(
        folder, ["characters-art.gfs", "characters-art-retail.gfs"], name + ".art"
    )
    sprites, move_offset = reader.frame_table(foit, len(art))
    hits = []
    spawns = []
    behavior = [] if include_behavior else None
    reader.read_move_table(
        reader.Cursor(foit, move_offset), len(foit), len(sprites), True,
        hit_catalog=hits, spawn_catalog=spawns, behavior_catalog=behavior,
    )
    digest = hashlib.sha256(foit).hexdigest()
    labels = CHILD_LABELS.get((character, digest), {})
    results = []
    for hit in hits:
        if not (include_children if hit["entityPath"] else include_root):
            continue
        if state and state.casefold() not in hit["state"].casefold():
            continue
        offset = hit["offset"]
        payload = foit[offset:offset + hit["size"]]
        path = hit["entityPath"]
        label = labels.get(path[0][0]) if len(path) == 1 else None
        results.append({
            **hit,
            **({"childLabel": label} if label else {}),
            "spriteGeometry": [
                {"sprite": ref, "groups": sprites[ref - 1]["boxes"]}
                for ref in dict.fromkeys(hit["spriteRefs"]) if 0 < ref <= len(sprites)
            ],
            "authoredFields": {
                "stunCandidate": int.from_bytes(payload[0:2], "little"),
                "damage": int.from_bytes(payload[7:9], "little"),
                "hitstopCandidate": int.from_bytes(payload[16:18], "little"),
            },
            "scriptStunAssignments": [
                {"slot": assignment["slot"], "expression": assignment["expression"],
                 "opcode": assignment["opcode"], "valueBits": assignment["leftBits"]}
                for assignment in stun_writes(hit)[0]
            ],
            "payloadHex": payload.hex(),
        })
    report = {
        "format": "skug-authored-hit-evidence",
        "version": 1,
        "character": character,
        "foitSha256": digest,
        "hits": results,
        "spawnEvidence": [
            spawn for spawn in spawns
            if (include_children if spawn["entityPath"] else include_root)
            and (not state or state.casefold() in spawn["state"].casefold())
        ],
    }
    if behavior is not None:
        report["behaviorEvidence"] = [
            entry for entry in behavior
            if (include_children if entry["entityPath"] else include_root)
            and (not state or state.casefold() in entry["state"].casefold())
        ]
    return report


def default_reader():
    if importlib.util.find_spec("_skug_bundled_reader") is not None:
        return None
    return Path(__file__).resolve().parent / "foit_reader.py"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("game", type=Path)
    parser.add_argument("character", help="FOIT asset name, e.g. filia")
    parser.add_argument("--state", help="Filter by an authored state name substring")
    parser.add_argument("--entity", choices=("all", "fighter", "child"), default="all")
    parser.add_argument("--behavior", action="store_true",
                        help="Include detailed authored state scripts and transition conditions")
    parser.add_argument("--reader", type=Path, default=default_reader())
    args = parser.parse_args()
    try:
        reader = load_reader(args.reader)
        if args.character not in {name for _, name in reader.PLAYABLE_CHARACTERS}:
            raise ValueError("Expected a playable character FOIT asset name")
        report = discover(
            reader, args.game, args.character, args.state,
            args.entity != "child", args.entity != "fighter",
            args.behavior,
        )
    except (OSError, ValueError, TypeError) as error:
        print(f"Hit discovery failed: {error}", file=sys.stderr)
        return 1
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
