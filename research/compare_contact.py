"""Compare one matched contact between a stock and a patched ReplayLab run.

Each run is a worker probe folder with a complete capture and a
REPLAYLAB_PROBE_DUMP actor dump. The comparison checks that both captures
come from the same replay pair, that the selected hit event exists in both,
and that the defender's tracked fields agree before contact. It then reports
health loss, the stun value written at contact and after the hit scripts ran,
the hitstop hold, the record at which the stun countdown reaches zero, and
the first record at which the defender's hit counter returns to zero. Inside
a combo the next hit arrives before either. Simulation ticks are reported only
when backed by a contiguous capture interval.
"""

import argparse
from contextlib import ExitStack
import hashlib
import json
import mmap
from pathlib import Path
import struct
import sys

import actor_layout as layout


def simulation_timing(capture, contact, reset):
    """Report tick timing only for a complete, one-tick-per-record interval."""
    if reset is None:
        return None
    scripts = Path(__file__).resolve().parents[2] / "ReplayLab" / "scripts"
    if not (scripts / "sample_columns.py").is_file():
        return None
    sys.path.insert(0, str(scripts))
    try:
        from sample_columns import samples
    finally:
        sys.path.pop(0)
    if not any(key in capture for key in ("samples", "sample_columns")):
        return None
    ticks = {}
    for sample in samples(capture):
        record, tick = sample.get("record"), sample.get("simulation_tick")
        if type(record) is int and contact <= record <= reset:
            if record in ticks or type(tick) is not int:
                return None
            ticks[record] = tick
    first = ticks.get(contact)
    if first is None or any(ticks.get(record) != first + record - contact
                            for record in range(contact, reset + 1)):
        return None
    return {"contactTick": first, "hitCounterResetTick": ticks[reset],
            "ticksToReset": ticks[reset] - first}


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_capture(probe):
    captures = sorted((probe / "analysis" / "captures").glob("*.json"))
    if len(captures) != 1:
        raise ValueError(f"{probe.name}: expected exactly one capture")
    capture = json.loads(captures[0].read_text(encoding="utf-8-sig"))
    if capture.get("status") != "complete":
        raise ValueError(f"{probe.name}: capture is not complete")
    return capture


class Dump:
    def __init__(self, mapping):
        if len(mapping) % layout.RECORD_BYTES:
            raise ValueError("ReplayLab dump has a partial record")
        self.mapping = mapping
        self.index = {}
        for offset in range(0, len(mapping), layout.RECORD_BYTES):
            cursor, _ = struct.unpack_from("<iI", mapping, offset)
            if cursor in self.index:
                raise ValueError(f"Repeated record at cursor {cursor}")
            self.index[cursor] = offset

    def field(self, cursor, slot, name):
        if cursor not in self.index:
            raise ValueError(f"Missing replay cursor {cursor}")
        record = self.index[cursor]
        if not struct.unpack_from("<I", self.mapping, record + 4)[0] & (1 << slot):
            raise ValueError(f"Fighter slot {slot} absent at cursor {cursor}")
        offset, kind = layout.FIELDS[name]
        return struct.unpack_from("<" + kind, self.mapping,
                                  record + 8 + slot * layout.ACTOR_BYTES + offset)[0]


def summarize(dump, contact, slot, window):
    trace = [dump.field(cursor, slot, "stunRemaining") for cursor in range(contact, contact + window)]
    hits = [dump.field(cursor, slot, "receivedHits") for cursor in range(contact, contact + window)]
    after = trace[1]
    hold = next((i for i, value in enumerate(trace[1:], 1) if value != after), None)
    recovery = next((contact + i for i, value in enumerate(hits) if i > 1 and value == 0), None)
    zero = next((contact + i for i, value in enumerate(trace) if i > 1 and value <= 0), None)
    return {
        "healthBefore": dump.field(contact, slot, "health"),
        "healthAfter": dump.field(contact + 1, slot, "health"),
        "stunAtContact": trace[0],
        "stunAfterHitScripts": after,
        "holdRecords": None if hold is None else hold - 1,
        "stunZeroRecord": zero,
        "hitCounterResetRecord": recovery,
        "recordsToReset": None if recovery is None else recovery - contact,
    }


def input_trace(path, replay_hash, dumps, slot, first, last):
    """Return changes in the shared recorded input and either defender state."""
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != replay_hash:
        raise ValueError("Input trace replay does not match the capture")
    if len(data) < 7 or data[:3] != b"10\x02":
        raise ValueError("Unsupported replay input format")
    count = struct.unpack_from("<I", data, 3)[0]
    if not 0 < count <= 2_000_000 or len(data) != 7 + 18 * count or not 0 <= first <= last < count:
        raise ValueError("Input trace is outside the replay")
    side = slot // 3
    previous = None
    result = []
    for record in range(first, last + 1):
        offset = 7 + 18 * record + 5 * side
        value = (data[offset:offset + 5].hex(), *(d.field(record, slot, "animation") for d in dumps))
        if value != previous:
            result.append({"record": record, "inputPacketHex": value[0],
                           "stockAnimation": value[1], "patchedAnimation": value[2]})
            previous = value
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stock", type=Path, help="Stock worker probe folder")
    parser.add_argument("patched", type=Path, help="Patched worker probe folder")
    parser.add_argument("--contact", type=int, required=True, help="Hit-event cursor")
    parser.add_argument("--slot", type=int, required=True, choices=range(layout.SLOTS),
                        help="Defender slot")
    parser.add_argument("--state", type=int, required=True, help="Attacker state ID of the hit event")
    parser.add_argument("--stock-dump", default="*actors.bin")
    parser.add_argument("--patched-dump", default="*actors.bin")
    parser.add_argument("--window", type=int, default=120, help="Records to follow after contact")
    parser.add_argument("--trace-input", type=Path,
                        help="Matching .rnd file for raw input and defender animation changes")
    parser.add_argument("--executable", type=Path, required=True,
                        help="SkullGirls.exe that produced both dumps")
    args = parser.parse_args()
    if not 4 <= args.window <= 600 or args.contact < 2:
        parser.error("Expected a 4–600 record window and a contact cursor of at least 2")
    try:
        if sha256(args.executable) != layout.EXECUTABLE_SHA256:
            raise ValueError("Executable hash does not match actor_layout.py")
        captures = [load_capture(probe) for probe in (args.stock, args.patched)]
        pairs = {(c.get("metadata_sha256"), c.get("replay_sha256")) for c in captures}
        if len(pairs) != 1:
            raise ValueError("Captures come from different replay pairs")
        for probe, capture in zip((args.stock, args.patched), captures):
            events = [e for e in capture.get("hit_events", [])
                      if e[0] == args.contact and e[1] == args.slot and e[3] == args.state]
            if len(events) != 1:
                raise ValueError(f"{probe.name}: hit event not found exactly once")
        with ExitStack() as stack:
            dumps = []
            for probe, pattern in ((args.stock, args.stock_dump), (args.patched, args.patched_dump)):
                files = sorted(probe.glob(pattern))
                if len(files) != 1:
                    raise ValueError(f"{probe.name}: expected exactly one actor dump")
                stream = stack.enter_context(files[0].open("rb"))
                dumps.append(Dump(stack.enter_context(
                    mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ))))
            for name in layout.FIELDS:
                before = [d.field(args.contact - 1, args.slot, name) for d in dumps]
                if before[0] != before[1]:
                    raise ValueError(f"Defender {name} differs before contact: {before}")
            stock, patched = (summarize(d, args.contact, args.slot, args.window) for d in dumps)
            trace = None
            if args.trace_input is not None:
                trace = input_trace(args.trace_input, captures[0]["replay_sha256"], dumps,
                                    args.slot, args.contact, args.contact + args.window - 1)
        timings = [simulation_timing(capture, args.contact, summary["hitCounterResetRecord"])
                   for capture, summary in zip(captures, (stock, patched))]
    except (OSError, ValueError, KeyError, IndexError, TypeError) as error:
        print(f"Comparison failed: {error}", file=sys.stderr)
        return 1
    delta = None
    if stock["recordsToReset"] is not None and patched["recordsToReset"] is not None:
        delta = patched["recordsToReset"] - stock["recordsToReset"]
    tick_delta = None
    if all(timings):
        tick_delta = timings[1]["ticksToReset"] - timings[0]["ticksToReset"]
    for summary, timing in zip((stock, patched), timings):
        summary["simulationTiming"] = timing
    print(json.dumps({
        "replayPair": list(next(iter(pairs))),
        "contact": args.contact,
        "defenderSlot": args.slot,
        "attackerState": args.state,
        "unit": "replay record",
        "stock": stock,
        "patched": patched,
        "recoveryDeltaRecords": delta,
        "recoveryDeltaSimulationTicks": tick_delta,
        **({"inputAndAnimationChanges": trace} if trace is not None else {}),
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
