"""Find fighter or projectile contacts in existing ReplayLab captures."""

import argparse
from bisect import bisect_left, bisect_right
import hashlib
import json
from pathlib import Path


def replay_index(folder, character):
    index = {}
    for path in folder.rglob("*.ini"):
        try:
            data = path.read_bytes()
            side = None
            counts = [0, 0]
            slots = set()
            for line in data.decode("utf-8-sig", errors="replace").splitlines():
                key, _, value = line.partition(" ")
                if key == "Player":
                    side = int(value) - 1
                    if side not in (0, 1):
                        raise ValueError("Invalid player side")
                if key == "Fighter":
                    if side is None or counts[side] == 3:
                        raise ValueError("Invalid fighter roster")
                    if value.casefold() == character.casefold():
                        slots.add(3 * side + counts[side])
                    counts[side] += 1
            if slots:
                replay_hash = hashlib.sha256(path.with_suffix(".rnd").read_bytes()).hexdigest()
                index[(hashlib.sha256(data).hexdigest(), replay_hash)] = (path.name, slots)
        except (OSError, ValueError):
            continue
    return index


def spawn_state_candidates(changes, record):
    first = bisect_left(changes, (record,))
    end = bisect_right(changes, (record, float("inf")))
    if first != end:
        # Snapshot order within the spawn record does not identify the
        # responsible animation. Keep both sides of a same-record transition.
        return sorted({state for _, before, after in changes[first:end] for state in (before, after)
                       if state >= 0})
    return [changes[first - 1][2]] if first and changes[first - 1][2] >= 0 else []


def find_contacts(folder, index, states, quiet_frames, *, projectile_only=False, spawn_states=()):
    seen = set()
    for path in folder.rglob("*.json"):
        try:
            capture = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            continue
        if not isinstance(capture, dict) or capture.get("schema") != 2 or capture.get("status") != "complete":
            continue
        hashes = (capture.get("metadata_sha256"), capture.get("replay_sha256"))
        if not all(isinstance(value, str) for value in hashes) or hashes not in index:
            continue
        replay, slots = index[hashes]
        hits = capture.get("hit_events", [])
        if not isinstance(hits, list):
            continue
        hits = [hit for hit in hits if isinstance(hit, list) and len(hit) == 7
                and all(type(value) is int for value in hit)]
        changes = [[] for _ in range(6)]
        if projectile_only:
            for event in capture.get("move_events") or []:
                if (isinstance(event, list) and len(event) == 4
                        and all(type(value) is int for value in event) and 0 <= event[1] < 6):
                    record, slot, before, after = event
                    changes[slot].append((record, before, after))
            for events in changes:
                events.sort(key=lambda event: event[0])
        for cursor, defender, attacker, state, spawn, count, projectile in hits:
            if attacker not in slots or count != 1 or not 0 <= attacker < 6:
                continue
            candidates = []
            if projectile_only:
                if not projectile or spawn < 0:
                    continue
                candidates = spawn_state_candidates(changes[attacker], spawn)
                if spawn_states and not any(candidate in spawn_states for candidate in candidates):
                    continue
            elif state not in states or spawn != -1 or projectile:
                continue
            if not 0 <= defender < 6 or attacker // 3 == defender // 3 or cursor < 1:
                continue
            if any(other[1] == defender and abs(other[0] - cursor) <= quiet_frames
                   and other != [cursor, defender, attacker, state, spawn, count, projectile]
                   for other in hits):
                continue
            identity = (hashes, cursor, defender, attacker, state)
            if identity in seen:
                continue
            seen.add(identity)
            yield {"replay": replay, "cursor": cursor, "defenderSlot": defender,
                   "attackerSlot": attacker, "stateId": state, "quietRecords": quiet_frames,
                   **({"spawnRecord": spawn, "spawnOwnerStateCandidates": candidates} if projectile_only else {}),
                   "metadataSha256": hashes[0], "replaySha256": hashes[1]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("replays", type=Path)
    parser.add_argument("captures", type=Path)
    parser.add_argument("character")
    parser.add_argument("states", nargs="*", type=int, help="Authored fighter state IDs")
    parser.add_argument("--projectile", action="store_true", help="Find contacts with an attributed projectile spawn")
    parser.add_argument("--spawn-state", action="append", type=int, default=[],
                        help="Filter projectile contacts by candidate owner state at spawn; repeat for alternatives")
    parser.add_argument("--quiet-records", type=int, default=24)
    args = parser.parse_args()
    if not args.replays.is_dir() or not args.captures.is_dir() or args.quiet_records < 0:
        parser.error("Expected replay and capture folders and a nonnegative quiet window")
    if args.projectile == bool(args.states):
        parser.error("Choose either fighter state IDs or --projectile")
    if args.spawn_state and not args.projectile:
        parser.error("--spawn-state requires --projectile")
    index = replay_index(args.replays, args.character)
    print(json.dumps(list(find_contacts(args.captures, index, set(args.states), args.quiet_records,
                                       projectile_only=args.projectile, spawn_states=set(args.spawn_state))), indent=2))


if __name__ == "__main__":
    main()
