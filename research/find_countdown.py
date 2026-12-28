"""Compare ReplayLab actor dumps for countdowns affected by a staged hit edit."""

import argparse
from contextlib import ExitStack
import math
import mmap
from pathlib import Path
import struct


ACTOR_BYTES = 0x1000
RECORD_BYTES = 8 + 6 * ACTOR_BYTES
DECODERS = (("u16", struct.Struct("<H")), ("u32", struct.Struct("<I")),
            ("float", struct.Struct("<f")))


def read_window(mapping, contact, length, slot):
    if len(mapping) % RECORD_BYTES:
        raise ValueError("ReplayLab dump has a partial record")
    frames = {}
    for offset in range(0, len(mapping), RECORD_BYTES):
        cursor, mask = struct.unpack_from("<iI", mapping, offset)
        if not contact - 1 <= cursor < contact + length:
            continue
        if cursor in frames or not mask & (1 << slot):
            raise ValueError(f"Repeated record or missing fighter at cursor {cursor}")
        actor = offset + 8 + slot * ACTOR_BYTES
        frames[cursor] = mapping[actor:actor + ACTOR_BYTES]
    try:
        return [frames[cursor] for cursor in range(contact - 1, contact + length)]
    except KeyError as error:
        raise ValueError(f"Missing replay cursor {error.args[0]}; use a contiguous capture") from error


def countdown(values):
    if values[0] != 0 or not 2 <= values[1] <= 240:
        return None
    previous = values[1]
    count = 0
    for value in values[2:]:
        if not math.isfinite(value) or value not in (previous, previous - 1):
            return None
        count += value != previous
        if value == 0:
            return count
        previous = value
    return None


def compare(stock, patched):
    for kind, decoder in DECODERS:
        for offset in range(0, ACTOR_BYTES, decoder.size):
            a = [decoder.unpack_from(frame, offset)[0] for frame in stock]
            b = [decoder.unpack_from(frame, offset)[0] for frame in patched]
            if a[1] == b[1]:
                continue
            first, second = countdown(a), countdown(b)
            if first is not None and second is not None:
                yield f"+0x{offset:03x} {kind}: {a[1]:g} → {b[1]:g} ({first} → {second} decrements)"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stock", type=Path)
    parser.add_argument("patched", type=Path)
    parser.add_argument("--contact", type=int, required=True, help="First matched contact cursor")
    parser.add_argument("--slot", type=int, required=True, choices=range(6), help="Defender slot")
    parser.add_argument("--records", type=int, default=90, help="Contiguous records after contact")
    args = parser.parse_args()
    if not 4 <= args.records <= 240 or args.contact < 1:
        parser.error("Expected 4–240 records and a contact cursor of at least 1")
    try:
        with ExitStack() as stack:
            windows = []
            for path in (args.stock, args.patched):
                stream = stack.enter_context(path.open("rb"))
                mapping = stack.enter_context(mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ))
                windows.append(read_window(mapping, args.contact, args.records, args.slot))
        candidates = list(compare(*windows))
    except (OSError, ValueError) as error:
        parser.exit(1, f"Comparison failed: {error}\n")
    print("\n".join(candidates) if candidates else "No matching countdown candidates.")


if __name__ == "__main__":
    main()
