"""Read structural fighter variants from installed SKUGPTC4 patches."""
import zlib

import export_mod
import patch_edits

LIMIT = 64 * 1024 * 1024


class Cursor:
    def __init__(self, data):
        self.data = data
        self.at = 0

    def take(self, size):
        end = self.at + size
        if end > len(self.data):
            raise ValueError("Truncated patch")
        data = self.data[self.at:end]
        self.at = end
        return data

    def number(self):
        return int.from_bytes(self.take(4), "little")

    def string(self):
        return self.take(self.number()).decode("utf-8")

    def short(self):
        value = 0
        for shift in range(0, 35, 7):
            byte = self.take(1)[0]
            value |= (byte & 127) << shift
            if byte < 128:
                return value
        raise ValueError("Invalid patch integer")


def unpack_part(data):
    """Decode the edit stream written by patch_edits.pack."""
    part = Cursor(data)
    adds, edits, place = {}, [], 0
    for _ in range(part.short()):
        place += part.short()
        amount = part.short()
        adds[place] = (amount >> 1) ^ -(amount & 1)
    end = 0
    for _ in range(part.short()):
        start = end + part.short()
        end = start + part.short()
        edits.append((start, end, part.take(part.short())))
    fixes = [(part.short() - 1, part.short() - 1) for _ in range(part.short())]
    if part.at != len(data):
        raise ValueError("Unexpected data after patch edits")
    return patch_edits.Change(edits, adds, fixes)


def records(data, character, shared, installed=None, filename=None):
    if data[:8] != b"SKUGPTC4" or int.from_bytes(data[8:12], "little") != zlib.crc32(data[12:]):
        raise ValueError("Invalid SKUGPTC4 header or checksum")
    body = Cursor(data[12:])
    head = Cursor(body.take(body.number()))
    name = head.string()
    head.take(12)  # order, base flag, default
    for _ in range(5):
        head.string()
    for _ in range(head.number()):
        head.string()
        head.string()
        head.number()
    for _ in range(head.number()):
        head.string()
        head.string()
    blob = None
    for _ in range(head.number()):
        fighter = head.string()
        parts = {}
        if fighter == character and installed is not None:
            installed[filename] = (name, parts)
        for _ in range(head.number()):
            key, crc = head.string(), head.number()
            below, parent = head.string(), head.number()
            start, size = head.number(), head.number()
            if fighter != character:
                continue
            if blob is None:
                blob = export_mod.expand(body.data[body.at:], limit=LIMIT)
            if start + size > len(blob) or not size:
                raise ValueError("Invalid base delta range")
            if sorted(key.split()) != sorted([*below.split(), name]):
                raise ValueError("Invalid base hierarchy")
            yield key, crc, below, parent, blob[start:start + size]
        for _ in range(head.number()):
            crc, start, size = head.number(), head.number(), head.number()
            if fighter != character or (shared is None and installed is None):
                continue
            if blob is None:
                blob = export_mod.expand(body.data[body.at:], limit=LIMIT)
            if start + size > len(blob):
                raise ValueError("Invalid edit range")
            part = unpack_part(blob[start:start + size])
            parts[crc] = part
            if shared is not None:
                shared.setdefault(crc, set()).update(part.adds)


def apply(old, delta):
    stream = Cursor(delta)
    out = bytearray()
    source = 0
    while stream.at < len(delta):
        move = stream.short()
        source += (move >> 1) ^ -(move & 1)
        length, extra = stream.short(), stream.short()
        if source < 0 or source + length > len(old) or len(out) + length + extra > LIMIT:
            raise ValueError("Invalid base delta")
        out.extend(old[source:source + length])
        out.extend(stream.take(extra))
        source += length
    return bytes(out)


def variants(folder, character, stock, shared=None, installed=None):
    """Yield each distinct reachable fighter once, in parent-first order."""
    if not folder.is_dir():
        raise ValueError(f"Missing SkugMoves patches folder: {folder}")
    pending = []
    for path in sorted(folder.glob("*.patch")):
        try:
            pending.extend(records(path.read_bytes(), character, shared, installed, path.name))
        except (ValueError, IndexError) as exc:
            raise ValueError(f"{path}: {exc}") from exc
    versions = {"": zlib.crc32(stock)}
    fighters = {versions[""]: stock}
    for key, crc, below, parent, delta in sorted(pending, key=lambda record: len(record[0].split())):
        if versions.get(below) != parent:
            raise ValueError(f"{key}: missing or mismatched parent {below or 'stock'}")
        new = apply(fighters[parent], delta)
        if zlib.crc32(new) != crc or versions.get(key, crc) != crc:
            raise ValueError(f"{key}: invalid or conflicting base checksum")
        versions[key] = crc
        if crc not in fighters:
            fighters[crc] = new
            yield key, new
