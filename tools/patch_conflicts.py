"""Explain pairwise SkugMoves edit collisions in the coordinate space of one base."""
from bisect import bisect_left
import struct

import foit
import patch_edits


def spans(change):
    # The loader combines contributions to one additive word before sorting edits.
    return sorted([*change.edits, *((pos, pos + 4, None) for pos in change.adds)],
                  key=lambda item: item[:2])


def candidates(left, right):
    """Include nearby writes because FOIT numbers occupy up to four bytes."""
    first = 0
    for a in left:
        while first < len(right) and right[first][1] <= a[0] - 3:
            first += 1
        for i in range(first, len(right)):
            b = right[i]
            if b[0] >= a[1] + 3:
                break
            if a[2] is None and b[2] is None and a[0] == b[0]:
                continue
            start, stop = max(a[0], b[0]), min(a[1], b[1])
            # Insertions at either boundary sort outside a replacement.
            inside = (a[0] < b[0] < a[1] or b[0] < a[0] < b[1])
            overlap = start < stop or inside
            if overlap or (a[2] is not None and b[2] is not None
                           and patch_edits.in_place(a) and patch_edits.in_place(b)):
                yield a, b, overlap


def describe(span):
    start, end, data = span
    if data is None:
        action = "additive word"
    elif not data:
        action = "delete"
    else:
        action = f"{len(data)} bytes {data[:16].hex()}" + ("..." if len(data) > 16 else "")
    return f"[{start:#x}, {end:#x}) {action}"


def value_after(old, change, offset, fmt):
    """Read a complete field even when the diff stored only its changed bytes."""
    end = offset + struct.calcsize(fmt)
    field = bytearray(old[offset:end])
    for start, stop, data in change.edits:
        low, high = max(offset, start), min(end, stop)
        if low >= high:
            continue
        if stop - start != len(data):
            return None
        field[low-offset:high-offset] = data[low-start:high-start]
    return struct.unpack(fmt, field)[0]


def location(fighter, pos):
    for table in fighter.tables:
        for state in table["states"]:
            start, end = state["span"]
            if start <= pos < end:
                prefix = "".join(f"#{i}/" for i in table["path"])
                name = prefix + (state["name"] or f"@{state['id']}")
                for index, frame in enumerate(state["frames"]):
                    low, high = frame["span"]
                    if low <= pos < high:
                        return f"{name}/f{index} | "
                return f"{name} | "
    return ""


def conflicts(old, proposed, others, reasons=None):
    """Yield (filename, explanation) for each distinct collision in one layout."""
    left = spans(proposed)
    fields = None
    fighter = None
    for filename, other in others:
        seen = set()
        for a, b, overlap in candidates(left, spans(other)):
            if fighter is None and old[4:8] == b"VRSN":
                fighter = foit.Foit(old)
            named = False
            if a[2] is not None and b[2] is not None and patch_edits.in_place(a) and patch_edits.in_place(b):
                if fields is None:
                    fields = sorted((at, path, fmt, value)
                                    for path, at, fmt, value in (fighter or foit.Foit(old)).values())
                at = bisect_left(fields, (max(a[0], b[0]) - 3,))
                while at < len(fields) and fields[at][0] < min(a[1], b[1]):
                    pos, path, fmt, before = fields[at]
                    at += 1
                    if pos + struct.calcsize(fmt) <= max(a[0], b[0]):
                        continue
                    new = value_after(old, proposed, pos, fmt)
                    existing = value_after(old, other, pos, fmt)
                    if new is None or existing is None or before in (new, existing):
                        continue
                    named = True
                    if pos in seen:
                        continue
                    seen.add(pos)
                    if reasons is not None:
                        values = f" ({new!r} vs {existing!r})" if new != existing else ""
                        reasons.setdefault(filename, {}).setdefault("field", f"Both patches change {path}{values}.")
                    kind = "overlap" if overlap else "same field, separate bytes"
                    yield filename, (f"{kind} | {path} at {pos:#x} | before {before!r}, "
                                     f"yours {new!r}, installed {existing!r}")
            if overlap and not named:
                where = location(fighter, max(a[0], b[0])) if fighter else ""
                if reasons is not None:
                    target = where.removesuffix(" | ") or f"fighter data at {max(a[0], b[0]):#x}"
                    kind = "state" if where else "region"
                    reasons.setdefault(filename, {}).setdefault(kind, f"Both patches edit the same part of {target}.")
                yield filename, f"overlap | {where}yours {describe(a)} | installed {describe(b)}"


def window_clashes(collisions, layout_count):
    """The window accepts one symmetric, unconditional reason per switch ID."""
    rules = []
    for patch_id, layouts in sorted(collisions.items()):
        key, reason = next((k, reasons[kind]) for kind in ("field", "state", "region")
                           for k, reasons in layouts.items() if kind in reasons)
        if len(layouts) < layout_count:
            reason += f" Conflict found on {key or 'stock'}."
        rules.append({"with": patch_id, "reason": reason})
    return rules
