"""Sample observed simulation ticks from a pinned, local Skullgirls process."""

import argparse
import json
import math
from pathlib import Path
import struct
import time

from actor_layout import EXECUTABLE_SHA256, FIELDS, SLOTS
from read_jab_probe import verified_reader

ENTITY_STRIDE = 0x3EC
ENTITY_POOL_SLOTS = 40


def pool_index(address, pool_base):
    if pool_base is None or address < pool_base:
        return None
    slot, remainder = divmod(address - pool_base, ENTITY_STRIDE)
    return slot if not remainder and slot < ENTITY_POOL_SLOTS else None


def sample(read, word, base):
    # Read-only layout verified in ReplayLab CombatCapture.h and CombatLayout.h.
    root = word(base + 0x85EA4C)
    if not root:
        return {"gameStatus": None, "actors": []}
    state, mode = word(root + 0x168), word(root + 0x174)
    if state != 4:
        return {"gameStatus": state, "modeValue": mode, "actors": []}
    tick = word(root + 0x3BC)
    roster = read(root + 0x1D4, SLOTS * 4)
    addresses = struct.unpack("<6I", roster)
    fighter_slots = {address: slot for slot, address in enumerate(addresses) if address}
    pool_base = min(fighter_slots, default=None)
    if not all(pool_index(address, pool_base) in range(SLOTS) for address in fighter_slots):
        pool_base = None
    actors = []
    for slot, address in enumerate(addresses):
        if not address:
            continue
        raw = read(address, 0x370)
        definition = struct.unpack_from("<I", raw, 0x2E8)[0]
        label = (read(definition + 0x310, 31).split(b"\0", 1)[0].decode("ascii", errors="replace")
                 if definition else None)
        fields = {}
        for name, (offset, kind) in FIELDS.items():
            decoder = struct.Struct("<" + kind)
            value = decoder.unpack_from(raw, offset)[0]
            fields[name] = value if math.isfinite(value) else None
        row = {"slot": slot, "character": label, **fields}
        source = struct.unpack_from("<I", raw, 0x2E0)[0]
        source_index = pool_index(source, pool_base) if source else None
        if source_index is not None and fields["receivedHits"]:
            row["sourceIsChild"] = source not in fighter_slots
            row["sourcePoolSlot"] = source_index
            cursor = source
            try:
                animation = struct.unpack("<f", read(source + 0x9C, 4))[0]
                if math.isfinite(animation) and 0 <= animation <= 65535 and animation.is_integer():
                    row["sourceAnimation"] = int(animation)
                for _ in range(4):
                    if cursor in fighter_slots:
                        row["sourceOwnerSlot"] = fighter_slots[cursor]
                        break
                    parent = word(cursor + 0x2D4)
                    if not parent or parent == cursor or pool_index(parent, pool_base) is None:
                        break
                    cursor = parent
            except OSError:
                # Attribution is optional; a disappearing child should not
                # cost the defender's entire recovery sample.
                for field in ("sourceIsChild", "sourcePoolSlot", "sourceAnimation", "sourceOwnerSlot"):
                    row.pop(field, None)
        actors.append(row)
    if (word(base + 0x85EA4C) != root or word(root + 0x168) != state
            or word(root + 0x174) != mode
            or word(root + 0x3BC) != tick or read(root + 0x1D4, SLOTS * 4) != roster):
        return None  # The match advanced during the read. Sample again.
    return {"gameStatus": state, "modeValue": mode, "simulationTick": tick,
            "fighterPoolLayoutMatched": pool_base is not None, "actors": actors}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pid", type=int)
    parser.add_argument("exe", type=Path)
    parser.add_argument("--seconds", type=float, default=0)
    parser.add_argument("--out", type=Path, help="New JSON Lines file")
    parser.add_argument("--period-ms", type=float, default=1.0, help="Delay between samples (default: 1 ms)")
    args = parser.parse_args()
    if not 0 <= args.seconds <= 120 or (args.seconds and args.out is None):
        parser.error("Use 0–120 seconds and supply --out for a trace")
    if not 0.5 <= args.period_ms <= 20:
        parser.error("Sampling delay must be 0.5–20 ms")
    try:
        with verified_reader(args.pid, args.exe) as reader:
            if args.seconds == 0 and args.out is None:
                print(json.dumps(sample(*reader), indent=2, allow_nan=False))
                return
            end = time.monotonic() + args.seconds
            last = None
            with args.out.open("x", encoding="utf-8") as output:
                output.write(json.dumps({"format": "skug-live-match", "version": 1,
                                         "exeSha256": EXECUTABLE_SHA256}) + "\n")
                while True:
                    row = sample(*reader)
                    if row is not None and row != last:
                        output.write(json.dumps(row, allow_nan=False) + "\n")
                        last = row
                    if time.monotonic() >= end:
                        break
                    time.sleep(args.period_ms / 1000)
    except (OSError, ValueError) as error:
        parser.exit(1, f"Live trace failed: {error}\n")


if __name__ == "__main__":
    main()
