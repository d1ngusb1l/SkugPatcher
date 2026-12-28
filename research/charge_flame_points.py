"""Measure where Leviathan's head and tail are in Squigly's sprites and write them into the charge flames preset.

    py -3 research/charge_flame_points.py GAME presets/squigly/charge-flames.preset.json

The art marks every part of the body with a colour band: 40 is the head, 42 the tail. A part's place is the middle of its
pixels. Where a part is covered for a moment, the place is taken from the frames around it. ``null`` hides the flame: she
is in her grave, or the whip stance has the tail stretched out of sight.
"""
from concurrent.futures import ProcessPoolExecutor
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "patcher"), str(ROOT / "tools")]
import foit
import foit_reader

BANDS = 40, 42
FEW = 100                       # fewer pixels than this are not enough to tell where the part is
# Covered from the start to the end of these, so the place comes from another state.
FROM = {"s.HitMid1": "s.HitHigh_Loop", "s.HitMid_Loop": "s.HitHigh_Loop",
        **{f"{p}.{name}": f"{p}.PreBlock" for p in "scj" for name in ("BlockIdle", "BlockIdle_AfterBlockstun", "PostBlock",
           "BlockStun", "BlockStun_Loop", "BlockStun_High", "BlockStun_High_Loop", "BlockStun_Mid", "BlockStun_Mid_Loop",
           "BlockStun_Low", "BlockStun_Low_Loop")}}
OUT_OF_SIGHT = "WhipStance_", "Intro_", "LosePose_", "TagOut_Taunt", "NotPoint_ExitScreen_Taunt", "TagIn_"
loaded = {}


def load(folder):
    raw = foit_reader.asset(folder, "characters-foits.gfs", "characters/squigly.foit")
    main = foit_reader.asset(folder, "characters-art.gfs", "characters/squigly.art")
    other = foit_reader.asset(folder, "characters-art-pt.gfs", "characters/squigly.art-pt")
    loaded.update(records=foit_reader.frame_table(raw, len(main))[0], art={4: other, 5: main, 6: other})


def middle(counts):
    half, seen = sum(counts.values()) / 2, 0
    for value in sorted(counts):
        seen += counts[value]
        if seen >= half:
            return value


def measure(sprite):
    """[(forward, up) or None] for each band of a sprite."""
    record, found = loaded["records"][sprite - 1], [({}, {}) for _ in BANDS]
    for slot, info in enumerate(record["layers"][:2]):
        if not info or not info[2]:
            continue
        columns, _, _, tiles, channels = foit_reader.stored_layer(info, loaded["art"][record["bank"]])
        width = len(tiles) * 16
        bands = bytes(foit_reader.unpack(channels[2], width * 16))
        left, top = (a - b for a, b in zip(record["offsets"][slot], record["origin"]))
        for band, (across, down) in zip(BANDS, found):
            at = bands.find(band)
            while at >= 0:
                row, column = divmod(at, width)
                tile = tiles[column // 16]
                x, y = left + tile % columns * 16 + column % 16, -(top + tile // columns * 16 + row)
                across[x], down[y] = across.get(x, 0) + 1, down.get(y, 0) + 1
                at = bands.find(band, at + 1)
    return sprite, [(middle(a), middle(d)) if sum(a.values()) >= FEW else None for a, d in found]


def between(places, at):
    """The place at index ``at`` from the nearest known ones on both sides."""
    before = next((i for i in range(at, -1, -1) if places[i]), None)
    after = next((i for i in range(at, len(places)) if places[i]), None)
    if before is None or after is None:
        known = before if after is None else after
        return places[known] if known is not None else None
    share = (at - before) / (after - before)
    return tuple(round(a + (b - a) * share) for a, b in zip(places[before], places[after]))


def fill(states, seen):
    """``seen`` with the covered parts filled in. The first state that has an answer for a sprite decides."""
    filled = {}
    ordered = sorted(states, key=lambda name: name.startswith(OUT_OF_SIGHT))
    for part in range(len(BANDS)):
        for name in ordered:
            sprites = states[name]
            places = [seen[s][part] for s in sprites]
            if name.startswith(OUT_OF_SIGHT):
                continue
            if not any(places) and name in FROM:
                places = [next(p for p in reversed([seen[s][part] for s in states[FROM[name]]]) if p)] * len(sprites)
            for at, sprite in enumerate(sprites):
                filled.setdefault((sprite, part), places[at] or between(places, at))
    return {s: [seen[s][part] or filled.get((s, part)) for part in range(len(BANDS))] for s in seen}


def main(game, preset):
    folder, states = game / "data01", {}
    for state in foit.load(str(folder / "characters-foits.gfs"), "squigly").root["states"]:
        sprites = [frame["sprites"][1] for frame in state["frames"] if frame["sprites"][1] > 1]
        if sprites:
            states[state["name"]] = sprites
    with ProcessPoolExecutor(4, initializer=load, initargs=(folder,)) as pool:
        seen = dict(pool.map(measure, sorted({s for listed in states.values() for s in listed}), chunksize=20))
    points = fill(states, seen)
    head, _, _ = preset.read_text(encoding="utf-8").partition('  "points": [')
    rows = [json.dumps([s, *points[s]], separators=(",", ":")) for s in sorted(points)]
    lines = ["    " + ", ".join(rows[i:i + 5]) for i in range(0, len(rows), 5)]
    preset.write_text(head + '  "points": [\n' + ",\n".join(lines) + "\n  ]\n}\n", encoding="utf-8", newline="\n")
    print(f"{len(points)} sprites; measured {[sum(bool(p[i]) for p in seen.values()) for i in (0, 1)]}, "
          f"hidden {[[s for s in points if not points[s][i]] for i in (0, 1)]}")


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
