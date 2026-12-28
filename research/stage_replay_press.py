"""Copy a recorded button press to one other record of a local replay fixture."""

import argparse
from pathlib import Path
import struct


def with_press(data, side, donor, target):
    if len(data) < 7 or data[:3] != b"10\x02":
        raise ValueError("Unsupported replay input format")
    count = struct.unpack_from("<I", data, 3)[0]
    if not 0 < count <= 2_000_000 or len(data) != 7 + count * 18:
        raise ValueError("Replay length does not match its record count")
    if side not in (1, 2) or donor == target or not (0 <= donor < count and 0 <= target < count):
        raise ValueError("Expected a valid side and two distinct replay records")
    start = 8 + (side - 1) * 5
    source = start + 18 * donor
    offset = start + 18 * target
    lanes = data[source:source + 4]
    if lanes == data[offset:offset + 4]:
        raise ValueError("Donor and target already have the same button bytes")
    return data[:offset] + lanes + data[offset + 4:]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("replay", type=Path, help="Source .ini with its sibling .rnd")
    parser.add_argument("destination", type=Path, help="New fixture directory")
    parser.add_argument("--side", type=int, required=True, choices=(1, 2))
    parser.add_argument("--donor", type=int, required=True)
    parser.add_argument("--target", type=int, required=True)
    args = parser.parse_args()
    if args.replay.suffix.lower() != ".ini":
        parser.error("Expected the replay metadata .ini")
    try:
        metadata = args.replay.read_bytes()
        replay = with_press(args.replay.with_suffix(".rnd").read_bytes(),
                            args.side, args.donor, args.target)
        args.destination.mkdir()
        output = args.destination / args.replay.name
        output.write_bytes(metadata)
        output.with_suffix(".rnd").write_bytes(replay)
    except (OSError, ValueError) as error:
        parser.exit(1, f"Could not stage replay press: {error}\n")
    print(output)


if __name__ == "__main__":
    main()
