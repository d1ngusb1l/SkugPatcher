"""Summarize observed hits and uninterrupted recovery in a local match trace."""

import argparse
import json
from pathlib import Path

from actor_layout import EXECUTABLE_SHA256, SLOTS


def contacts(rows, defender, attacker=None, child_animation=None, *, mode_value=None):
    previous = None
    pending = None
    results = []
    for row in rows:
        tick, mode = row.get("simulationTick"), row.get("modeValue")
        actor = next((a for a in row.get("actors", []) if a["slot"] == defender), None)
        if (row.get("gameStatus") != 4 or type(tick) is not int or actor is None
                or (mode_value is not None and mode != mode_value)):
            previous = pending = None
            continue
        if (previous is None or tick != previous[0] + 1 or mode != previous[1]
                or actor.get("character") != previous[2].get("character")):
            previous = (tick, mode, actor)
            pending = None
            continue
        before = previous[2]
        previous = (tick, mode, actor)
        count, old_count = actor.get("receivedHits"), before.get("receivedHits")
        if type(count) is not int or type(old_count) is not int:
            pending = None
            continue
        if count > old_count:
            pending = None
            if ((attacker is not None and actor.get("sourceOwnerSlot") != attacker)
                    or (child_animation is not None and (actor.get("sourceIsChild") is not True
                                                        or actor.get("sourceAnimation") != child_animation))):
                continue
            hp, old_hp = actor.get("health"), before.get("health")
            pending = {
                "modeValue": mode, "contactTick": tick, "defenderSlot": defender,
                "sourceOwnerSlot": actor.get("sourceOwnerSlot"),
                "sourcePoolSlot": actor.get("sourcePoolSlot"),
                "sourceIsChild": actor.get("sourceIsChild"),
                "sourceAnimation": actor.get("sourceAnimation"),
                "hpLoss": old_hp - hp if hp is not None and old_hp is not None else None,
                "hitstopAtContact": actor.get("hitstopRemaining"),
                "stunAtContact": actor.get("stunRemaining"),
                "stunNextTick": None, "stunZeroTick": None, "hitCounterResetTick": None,
            }
            results.append(pending)
        elif pending is not None:
            if tick == pending["contactTick"] + 1:
                pending["stunNextTick"] = actor.get("stunRemaining")
            stun = actor.get("stunRemaining")
            if pending["stunZeroTick"] is None and stun is not None and stun <= 0:
                pending["stunZeroTick"] = tick
            if count == 0:
                pending["hitCounterResetTick"] = tick
                pending["ticksToReset"] = tick - pending["contactTick"]
                pending = None
            elif count != old_count:
                pending = None
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trace", type=Path)
    parser.add_argument("--defender", type=int, choices=range(SLOTS), required=True)
    parser.add_argument("--attacker", type=int, choices=range(SLOTS))
    parser.add_argument("--child-animation", type=int)
    parser.add_argument("--mode-value", type=int, help="Only report contacts in this raw match mode")
    args = parser.parse_args()
    try:
        with args.trace.open(encoding="utf-8") as source:
            header = json.loads(source.readline())
            if header != {"format": "skug-live-match", "version": 1,
                          "exeSha256": EXECUTABLE_SHA256}:
                raise ValueError("Unsupported trace format or executable hash")
            rows = (json.loads(line) for line in source)
            result = contacts(rows, args.defender, args.attacker, args.child_animation,
                              mode_value=args.mode_value)
        print(json.dumps(result, indent=2))
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.exit(1, f"Could not summarize trace: {error}\n")


if __name__ == "__main__":
    main()
