"""Find damage changes at matching projectile contacts in a replay pair."""

import argparse
from collections import Counter
from contextlib import ExitStack
import json
import mmap
from pathlib import Path

from compare_contact import Dump, load_capture


def compare(stock, patched):
    probes = (stock, patched)
    captures = [load_capture(probe) for probe in probes]
    hashes = [(capture["metadata_sha256"], capture["replay_sha256"]) for capture in captures]
    if hashes[0] != hashes[1]:
        raise ValueError("Captures come from different replay pairs")
    stock_events, patched_events = [Counter(map(tuple, c["hit_events"])) for c in captures]
    contact_counts = [Counter(event[:2] for event in map(tuple, c["hit_events"])) for c in captures]
    results = []
    with ExitStack() as stack:
        dumps = []
        for probe in probes:
            stream = stack.enter_context((probe / "actors.bin").open("rb"))
            mapping = stack.enter_context(mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ))
            dumps.append(Dump(mapping))
        for event in sorted(stock_events.keys() & patched_events.keys()):
            cursor, defender, _, _, _, _, projectile = event
            if not projectile or any(counts[event[:2]] != 1 for counts in contact_counts):
                continue
            loss = [d.field(cursor, defender, "health") - d.field(cursor + 1, defender, "health")
                    for d in dumps]
            if loss[0] != loss[1]:
                results.append({"event": event, "stockHpLoss": loss[0], "patchedHpLoss": loss[1]})
    return {
        "stockEvents": stock_events.total(),
        "patchedEvents": patched_events.total(),
        "matchingEvents": (stock_events & patched_events).total(),
        "changedProjectileDamage": results,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stock", type=Path, help="Completed stock worker probe directory")
    parser.add_argument("patched", type=Path, help="Completed patched worker probe directory")
    args = parser.parse_args()
    try:
        print(json.dumps(compare(args.stock, args.patched), indent=2))
    except (OSError, ValueError, KeyError, IndexError, TypeError) as error:
        parser.exit(1, f"Could not compare projectile damage: {error}\n")


if __name__ == "__main__":
    main()
