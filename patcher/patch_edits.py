"""Changes to one character as ordered edits, so several can be combined without building every combination.

An edit (start, end, data) replaces old[start:end]. Numbers that several changes move
(file positions, sizes, counts) are kept apart as amounts to add, and a number inside a
change's own new data that depends on the size of the others is listed in ``fixes``.
Combining is byte arithmetic only; export_mod.py checks it against real builds.
"""

from bisect import bisect_left
from collections import namedtuple
import struct

BLOCK = 16
LONG_BLOCK = 64                 # for a change that puts records in front of others like them
NEAR = 1 << 18
Change = namedtuple("Change", "edits adds fixes")  # fixes: (index of the edit, place in its data)


def _common(old, new, i, j):
    limit = min(len(old) - i, len(new) - j)
    done, step = 0, 64
    while done < limit:
        size = min(step, limit - done)
        if old[i + done:i + done + size] != new[j + done:j + done + size]:
            while size > 1:
                half = size // 2
                if old[i + done:i + done + half] == new[j + done:j + done + half]:
                    done += half
                    size -= half
                else:
                    size = half
            return done
        done += size
        step = min(step * 4, 1 << 20)
    return limit


def _aligned(old, new, i, j):
    a, b = old[i:i + 40], new[j:j + 40]
    size = min(len(a), len(b))
    return size > 8 and sum(x == y for x, y in zip(a, b)) >= size * 0.7


def _next_match(old, new, i, j, near, block):
    best = None
    at = j
    while at <= len(new) - block and (best is None or at - j < best[0]):
        found = old.find(new[at:at + block], i, i + min(near, best[0] if best else near) + block)
        if found >= 0:
            cost = max(found - i, at - j)
            if best is None or cost < best[0]:
                best = (cost, found, at)
        at += 1
    return best


def _after_insert(old, new, i, stop, j, end):
    """An edit, or only its new data and the changed bytes if the old data still follows with a number altered."""
    start = end - (stop - i)
    changed = [at for at in range(stop - i) if old[i + at] != new[start + at]] if start > j else []
    if not changed or len(changed) > (stop - i) * 0.3:
        return [(i, stop, new[j:end])]
    out = [(i, i, new[j:start])]
    for at in changed:
        if in_place(out[-1]) and out[-1][1] == i + at:
            out[-1] = (out[-1][0], i + at + 1, out[-1][2] + new[start + at:start + at + 1])
        else:
            out.append((i + at, i + at + 1, new[start + at:start + at + 1]))
    return out


def edits(old, new, block=BLOCK):
    i = j = 0
    out = []
    while True:
        same = _common(old, new, i, j)
        i, j = i + same, j + same
        if i == len(old) and j == len(new):
            return out
        if i < len(old) and j < len(new) and _aligned(old, new, i + 1, j + 1):
            if out and out[-1][1] == i and in_place(out[-1]):
                out[-1] = (out[-1][0], i + 1, out[-1][2] + new[j:j + 1])
            else:
                out.append((i, i + 1, new[j:j + 1]))
            i, j = i + 1, j + 1
            continue
        best = _next_match(old, new, i, j, NEAR, block) or _next_match(old, new, i, j, len(old), block)
        if best is None:
            out.append((i, len(old), new[j:]))
            return out
        _, stop, end = best
        while stop > i and end > j and old[stop - 1] == new[end - 1]:
            stop, end = stop - 1, end - 1
        out += _after_insert(old, new, i, stop, j, end) if block > BLOCK else [(i, stop, new[j:end])]
        i, j = stop, end


def in_place(edit):
    return edit[1] - edit[0] == len(edit[2]) > 0


def shared_numbers(edit_lists):
    """Places of the 32-bit numbers that more than one change alters."""
    small = sorted((edit[0], edit[1], owner) for owner, listed in enumerate(edit_lists)
                   for edit in listed if in_place(edit) and edit[1] - edit[0] <= 4)
    places, group = [], []
    for item in [*small, None]:
        if item and group and item[1] <= group[0][0] + 4:
            group.append(item)
            continue
        if len({owner for _, _, owner in group}) > 1:
            places.append(group[0][0])
        group = [item]
    return places


def split(old, listed, places):
    """Take the given numbers out of an edit list and keep them as amounts to add."""
    kept, words = [], {}
    for edit in listed:
        if not in_place(edit):
            kept.append(edit)
            continue
        start, end, data = edit
        at = start
        for place in places[bisect_left(places, start - 3):bisect_left(places, end)]:
            low, high = max(place, start), min(place + 4, end)
            if low < at:
                continue
            if low > at:
                kept.append((at, low, data[at - start:low - start]))
            word = words.setdefault(place, bytearray(old[place:place + 4]))
            word[low - place:high - place] = data[low - start:high - start]
            at = high
        if at < end:
            kept.append((at, end, data[at - start:]))
    adds = {place: (int.from_bytes(word, "little") - int.from_bytes(old[place:place + 4], "little")) & 0xFFFFFFFF
            for place, word in words.items()}
    return Change(kept, adds, [])


def growth(change):
    return sum(len(data) - (end - start) for start, end, data in change.edits)


def combine(old, changes):
    """Returns the combined file, or None when two changes alter the same place."""
    total, items = {}, []
    sizes = [growth(change) for change in changes]
    for owner, change in enumerate(changes):
        for place, amount in change.adds.items():
            total[place] = total.get(place, 0) + amount
        moved = {}
        for index, at in change.fixes:
            moved.setdefault(index, []).append(at)
        for index, (start, end, data) in enumerate(change.edits):
            for at in moved.get(index, ()):
                number = int.from_bytes(data[at:at + 4], "little") + sum(sizes) - sizes[owner]
                data = data[:at] + struct.pack("<I", number & 0xFFFFFFFF) + data[at + 4:]
            items.append((start, end, owner, data))
    for place, amount in total.items():
        number = int.from_bytes(old[place:place + 4], "little") + amount
        items.append((place, place + 4, -1, struct.pack("<I", number & 0xFFFFFFFF)))
    items.sort(key=lambda item: item[:3])
    out, at = [], 0
    for start, end, _, data in items:
        if start < at:
            return None
        out += [old[at:start], data]
        at = end
    return b"".join(out + [old[at:]])


def owners(old, changes, wanted):
    """The changes whose own data differs from the real build ``wanted``, or all if the sizes differ."""
    made = combine(old, changes)
    if made is None or len(made) != len(wanted):
        return set(range(len(changes)))
    found, shift = set(), 0
    for start, end, owner, size in sorted((e[0], e[1], owner, len(e[2])) for owner, change in enumerate(changes)
                                          for e in change.edits):
        if made[start + shift:start + shift + size] != wanted[start + shift:start + shift + size]:
            found.add(owner)
        shift += size - (end - start)
    return found


def find_fixes(old, change, other, wanted):
    """Compare ``change`` with one other change against the real build and list the numbers that still differ.

    Returns the change with its fixes, or None if the difference is anything else.
    """
    made = combine(old, [change, other])
    if made is None or len(made) != len(wanted):
        return None
    grown = growth(other)
    # Where each edit of ``change`` ends up in the combined file.
    items = sorted([(e[0], e[1], 0, i, len(e[2])) for i, e in enumerate(change.edits)]
                   + [(e[0], e[1], 1, i, len(e[2])) for i, e in enumerate(other.edits)])
    placed, shift = [], 0
    for start, end, owner, index, size in items:
        if owner == 0:
            placed.append((start + shift, start + shift + size, index))
        shift += size - (end - start)
    fixes, at = [], 0
    while at < len(made):
        at += _common(made, wanted, at, at)
        if at == len(made):
            break
        spot = next(((begin, stop, index) for begin, stop, index in placed if begin <= at < stop), None)
        if spot is None or at + 4 > spot[1] or not grown:
            return None
        if (int.from_bytes(wanted[at:at + 4], "little") - int.from_bytes(made[at:at + 4], "little")) & 0xFFFFFFFF \
                != grown & 0xFFFFFFFF:
            return None
        fixes.append((spot[2], at - spot[0]))
        at += 4
    return change._replace(fixes=change.fixes + fixes)


def varint(number):
    """Seven bits a byte, the lowest first; the top bit says that more follow."""
    out = bytearray()
    while number > 127:
        out.append(number & 127 | 128)
        number >>= 7
    out.append(number)
    return bytes(out)


def read_varint(data, at):
    number = shift = 0
    while True:
        byte = data[at]
        number, shift, at = number | (byte & 127) << shift, shift + 7, at + 1
        if byte < 128:
            return number, at


def zigzag(number):
    return number * 2 if number >= 0 else -number * 2 - 1


def pack(change):
    """Places count from the end of the one before, so the same edit looks alike on every base version."""
    out, end = [varint(len(change.adds))], 0
    for place, amount in sorted(change.adds.items()):
        out += [varint(place - end), varint(zigzag((amount + 2 ** 31) % 2 ** 32 - 2 ** 31))]
        end = place
    out.append(varint(len(change.edits)))
    end = 0
    for start, stop, data in change.edits:
        out += [varint(start - end), varint(stop - start), varint(len(data)), data]
        end = stop
    out.append(varint(len(change.fixes)))
    return b"".join(out + [varint(index + 1) + varint(at + 1) for index, at in change.fixes])
