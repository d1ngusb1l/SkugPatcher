"""Annie: more blockstun on the divekick (air 236K) and an earlier air dash after it touches (preset kind ``divekick``).

* Blockstun: every hit of the move, in and out of Star Power, by way of hit_tweaks.py.
* Air dash: after touching the opponent she goes through ReEntry_OnHit (13 ticks of hitstop, then 1 + 5 + 3 ticks) into
  ReEntry_OnHit_CancellableRecovery, where her air dash and backdash inputs are. Copies of those four go into
  ReEntry_OnHit behind a gate that opens ``dashAfter`` ticks after the hitstop. Everything else keeps its time.

The gate is v174 (SLOT6), a scratch value of the move that holds the dive's speed and is not read any more after it. It
is 0 from the first tick of the state and goes to 1 on an instant frame, so the dash can start on that same tick.

The stock inputs may be up to 23 ticks old, which reaches back to about the touch. The copies open earlier and take
that much off, so an input from before the touch does not count now when it did not before.

The third divekick of a chain and the Star Power one never get here; they have no air dash in stock either.
"""
import state_append as sa
import transition_edits as te
from build_stitch import C, E, V

TOUCHED, RECOVERY = "ReEntry_OnHit", "ReEntry_OnHit_CancellableRecovery"
DASHES = ("AirBackdash", "AirBackdash", "AirDash", "AirDash")
GATE, SKIP = 174, 58
ASSIGN, NOT_EQUAL = 1, 21
STOCK_TICKS = (1, 5, 3)


def compile_divekick(asset, preset):
    import compile_preset as cp
    import hit_tweaks
    if asset.sha256 != preset["foitSha256"]:
        raise cp.PresetError("Recheck Annie against this FOIT")
    after = preset["dashAfter"]
    if type(after) is not int or not STOCK_TICKS[0] < after < sum(STOCK_TICKS[:2]):
        raise cp.PresetError("dashAfter must be 2 to 5 ticks")
    return {**hit_tweaks.compile_hit_tweaks(asset, preset),
            "stateAppends": [{"kind": "annieDivekick", "config": {"dashAfter": after}}]}


def _record(*spec):
    return sa.expressions([E(*spec)])


def _frames(reader, data, touched, recovery, after):
    frames = [sa.parse_frame(reader, data, span) for span in touched["frames"]]
    instant = sa.parse_frame(reader, data, recovery["frames"][0])
    if (tuple(f["parts"][0]["dur"] for f in frames) != STOCK_TICKS or len(frames[1]["parts"]) != 1
            or frames[1]["parts"][0]["payload"] != b"\0"):
        raise ValueError(f"{TOUCHED} changed")
    skip = _record(ASSIGN, C(1), C(0), V(SKIP))
    if (len(instant["parts"]) != 1 or instant["parts"][0]["dur"] is not None or instant["parts"][0]["payload"] != b"\0"
            or te.split_expressions(instant["parts"][0]["expr"])[0] != skip):
        raise ValueError(f"{RECOVERY} changed")
    start = frames[0]["parts"][0]
    start["expr"] = sa.join_expressions(start["expr"], _record(ASSIGN, C(0), C(0), V(GATE)))
    instant["parts"][0]["expr"] = sa.join_expressions(skip, _record(ASSIGN, C(1), C(0), V(GATE)))
    part, wait = frames[1]["parts"][0], after - STOCK_TICKS[0]
    before, rest = ({"sprites": list(frames[1]["sprites"]), "parts": [dict(part, dur=n, expr=expr)]}
                    for n, expr in ((wait, part["expr"]), (STOCK_TICKS[1] - wait, b"")))
    return [sa.serialize_frame(f) for f in (frames[0], before, instant, rest, *frames[2:])]


def _dashes(reader, data, recovery, names, after):
    gate = _record(NOT_EQUAL, V(GATE), C(0), C(0), True)
    out = []
    for a, b in recovery["transitions"]:
        record = data[a:b]
        if names[int.from_bytes(record[:2], "little")] not in DASHES:
            continue
        condition = te.parse_condition(reader, record, 2)
        tested = [s for s in condition["steps"] if s["tests"]]
        if len(tested) != 1:
            raise ValueError(f"{RECOVERY}: air dash inputs changed")
        tested[0]["tests"] = te.join_expressions([*te.split_expressions(tested[0]["tests"]), gate])
        age = int.from_bytes(condition["head"][2:4], "little") - (sum(STOCK_TICKS) - after)
        if age < 0:
            raise ValueError(f"{RECOVERY}: air dash buffer changed")
        condition["head"] = condition["head"][:2] + age.to_bytes(2, "little") + condition["head"][4:]
        out.append(record[:2] + te.serialize_condition(condition))
    if tuple(names[int.from_bytes(r[:2], "little")] for r in out) != DASHES:
        raise ValueError(f"{RECOVERY}: air dash inputs changed")
    return out


def apply(reader, data, art_size, cfg):
    data = bytes(data)
    states = sa.table_spans(reader, data, art_size)[()]["states"]
    names = [s["name"] for s in states]
    touched, recovery = (next(s for s in states if s["name"] == n) for n in (TOUCHED, RECOVERY))
    records = [data[a:b] for a, b in touched["transitions"]]
    return sa.replace_spans(reader, data, art_size, [(touched["start"], touched["end"], sa.rebuild_state(
        data, touched, frames=_frames(reader, data, touched, recovery, cfg["dashAfter"]),
        transitions=records + _dashes(reader, data, recovery, names, cfg["dashAfter"])))])
