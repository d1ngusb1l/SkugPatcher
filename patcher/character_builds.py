"""Build a character with its changes, and keep what was built for the next export.

export_mod.py calls export_character. Three things are kept in a folder per character: each
compiled change, each build, and the finished character. All are named after everything that
went into them: the stock archives, this file with every module it uses, the presets and the
rules between the changes. So whatever changes, only what depends on it is made again, and a
character with nothing changed is not worked on at all. Titles, texts and tags are not part of
it. After a character is made, what it no longer uses is deleted.
"""

import ast
import hashlib
import json
import os
from pathlib import Path
import re
import struct
import time
import zlib

import compile_preset
from discover_hits import load_reader
import patch_edits
import stage_stun

CODE = Path(__file__).resolve().parent
ROOT = CODE.parent
BLOCK = 24
# What only the window shows. It is added when the patch files are written.
SHOWN = ("title", "label", "description", "tags", "was", "default", "sounds", "file")


def make_delta(old, new):
    """Copy/insert records: source offset, source size, then inserted bytes."""
    index = {}
    for at in range(0, len(old) - BLOCK + 1, 4):
        index.setdefault(old[at:at + BLOCK], at)
    records = []
    source, size, start, at, shift = 0, 0, 0, 0, 0
    while at < len(new):
        block = new[at:at + BLOCK]
        found = None
        if len(block) == BLOCK:
            found = at + shift if at + shift >= 0 and old[at + shift:at + shift + BLOCK] == block else index.get(block)
        if found is None:
            at += 1
            continue
        begin, origin = at, found
        while begin > start and origin > 0 and old[origin - 1] == new[begin - 1]:
            begin, origin = begin - 1, origin - 1
        end, stop = at + BLOCK, found + BLOCK
        while old[stop:stop + 4096] == new[end:end + 4096] and len(old[stop:stop + 4096]) == 4096:
            end, stop = end + 4096, stop + 4096
        while end < len(new) and stop < len(old) and old[stop] == new[end]:
            end, stop = end + 1, stop + 1
        records.append((source, size, new[start:begin]))
        source, size, start, at, shift = origin, stop - origin, end, end, stop - end
    records.append((source, size, new[start:]))
    return b"".join(struct.pack("<III", s, n, len(extra)) + extra for s, n, extra in records)


def apply_delta(old, delta):
    out, at = [], 0
    while at < len(delta):
        source, size, extra = struct.unpack_from("<III", delta, at)
        at += 12
        out += [old[source:source + size], delta[at:at + extra]]
        at += extra
    return b"".join(out)


def digest(*parts):
    return hashlib.sha256(json.dumps(parts).encode()).hexdigest()


def modules_used(name, folder=CODE, found=None):
    """The modules in ``folder`` that this one imports, directly or through others, and itself: {name: path}."""
    found = {} if found is None else found
    path = folder / f"{name}.py"
    if name not in found and path.is_file():
        found[name] = path
        for node in ast.walk(ast.parse(path.read_bytes())):
            names = [alias.name for alias in node.names] if isinstance(node, ast.Import) else (
                [node.module] if isinstance(node, ast.ImportFrom) and node.module else [])
            for imported in names:
                modules_used(imported.partition(".")[0], folder, found)
    return found


def inputs_of(reader_path, game):
    """A checksum of the code and the game files that every build depends on."""
    code = modules_used(Path(__file__).stem)
    if reader_path is None:
        code["reader"] = Path(load_reader(None).__file__)
    else:
        code["reader"] = Path(reader_path)
    parts = [[name, hashlib.sha256(path.read_bytes()).hexdigest()] for name, path in sorted(code.items())]
    for path in sorted((game / "data01").glob("characters-*.gfs")):
        with path.open("rb") as archive:
            if path.name.startswith("characters-foits"):
                checksum = hashlib.sha256(archive.read()).hexdigest()
            else:
                # Only the sizes of the art matter, and the list at the start has them.
                size = int.from_bytes(archive.read(4), "big")
                archive.seek(0)
                checksum = hashlib.sha256(archive.read(size)).hexdigest()
        parts.append([path.name, checksum])
    return digest(parts)


def kept(path):
    """What is kept under this name, or None."""
    try:
        data = zlib.decompress(path.read_bytes())
        os.utime(path)  # still in use, see forget()
        return data
    except (FileNotFoundError, zlib.error):
        return None


def keep(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f"{path.name}.{os.getpid()}")
    temporary.write_bytes(zlib.compress(data, 1))
    temporary.replace(path)
    return data


def forget(folder, since):
    """Remove stale cache entries, preserving unrelated files under --cache."""
    for path in folder.iterdir():
        if not re.fullmatch(r"(?:change|build|character)-[0-9a-f]{24}", path.name):
            continue
        if path.is_file() and not path.is_symlink() and path.stat().st_mtime < since:
            path.unlink(missing_ok=True)


def allowed_masks(changes):
    """Nonzero combinations in which every change has what it needs."""
    bits = {change["name"]: 1 << index for index, change in enumerate(changes)}
    needs = [sum(bits[need["with"]] for need in change.get("needs", ())) for change in changes]
    return [mask for mask in range(1, 1 << len(changes))
            if all(not mask >> index & 1 or mask & need == need for index, need in enumerate(needs))]


def below_of(names, bases):
    """The combination that one is stored on top of: the same without its last change that can be left out."""
    return next(rest for at in reversed(range(len(names))) if (rest := names[:at] + names[at + 1:]) in bases)


def excluded(changes, chosen):
    """Names that clash with a chosen change, whichever of the two says so."""
    out = set()
    for change in changes:
        for clash in change.get("clashes", ()):
            if change["name"] in chosen:
                out.add(clash["with"])
            if clash["with"] in chosen:
                out.add(change["name"])
    return out


def full_sets(changes, base):
    """Selections on top of ``base`` that together hold every change and no clash, in the order the mod uses."""
    free = [c["name"] for c in changes if not c.get("base") and c["name"] not in excluded(changes, base)]
    sets, left = [], list(free)
    while left:
        chosen = []
        for name in left + [name for name in free if name not in left]:
            if name not in excluded(changes, chosen):
                chosen.append(name)
        sets.append(sorted(chosen))
        left = [name for name in left if name not in chosen]
    return sets


_worker = {}


def load_worker(reader_path, game, character):
    if _worker.get("key") != (character, str(game)):
        reader = load_reader(reader_path)
        _worker.clear()
        _worker.update(key=(character, str(game)), reader=reader, asset=compile_preset.Asset(reader, game, character))
    return _worker["reader"], _worker["asset"]


def preset_path(character, preset_name):
    folder, _, base = preset_name.rpartition("/")
    return ROOT / "presets" / (folder or character) / f"{base}.preset.json"


def compile_change(job):
    reader_path, game, character, preset_name, folder, inputs = job
    path = preset_path(character, preset_name)
    name = folder / f"change-{digest(inputs, character, path.read_text(encoding='utf-8-sig'))[:24]}"
    done = kept(name)
    if done is not None:
        return json.loads(done)
    preset = compile_preset.load_preset(path)
    if preset["character"] == "*" and "/" in preset_name:
        preset = {**preset, "character": character}
    if preset["character"] != character:
        raise ValueError(f"{preset_name} is not a {character} preset")
    patch = compile_preset.compile_preset(load_reader(reader_path), game, preset)[0]
    # As the next export reads it, so both get the same.
    return json.loads(keep(name, json.dumps(patch).encode()))


def build(job):
    """Build one selection of (preset name, patch) pairs in a worker process."""
    reader_path, game, character, patches, folder, inputs = job
    edits = {"edits": []}
    # Same order as a profile folder: by file name.
    for _, patch in sorted(patches, key=lambda item: item[0]):
        for key, value in patch.items():
            if isinstance(value, list):
                edits.setdefault(key, []).extend(value)
    name = folder / f"build-{digest(inputs, character, edits)[:24]}"
    done = kept(name)
    if done is not None:
        return done
    reader, asset = load_worker(reader_path, game, character)
    combined = {"version": 1, "foitSha256": asset.sha256, **edits}
    return keep(name, bytes(stage_stun.stage(reader, asset.foit, asset.art_size, combined)))


def base_parts(job):
    reader_path, game, character, changes, patches, base, below, folder, inputs = job

    def make(names):
        if not names:
            return bytes(load_worker(reader_path, game, character)[1].foit)
        return build((reader_path, game, character, [patches[name] for name in names], folder, inputs))

    return split_changes(make, changes, base, below, f"{character} on {' + '.join(base) or 'stock'}")


def combining_parts(make, old, base, sets, names, block):
    """The edits of every change, or None if a combination of them differs from its real build."""
    listed = {name: patch_edits.edits(old, make([*base, name]), block) for name in names}
    places = patch_edits.shared_numbers(listed.values())
    parts = {name: patch_edits.split(old, edits, places) for name, edits in listed.items()}
    for chosen in sets:
        wanted = make([*base, *chosen])
        if patch_edits.combine(old, [parts[name] for name in chosen]) == wanted:
            continue
        # Numbers inside new data that depend on the size of other changes.
        for name in [chosen[at] for at in sorted(patch_edits.owners(old, [parts[name] for name in chosen], wanted))]:
            for other in chosen:
                pair = [parts[name], parts[other]]
                if other == name or not patch_edits.growth(parts[other]) or parts[name].fixes:
                    continue
                real = make([*base, name, other])
                if patch_edits.combine(old, pair) != real:
                    fixed = patch_edits.find_fixes(old, *pair, real)
                    if fixed:
                        parts[name] = fixed
        if patch_edits.combine(old, [parts[name] for name in chosen]) != wanted:
            return None
    return parts


def split_changes(make, changes, base, below, where):
    """Edits of every change on top of one combination of base changes, checked against real builds.

    ``make`` builds the character with the named changes. Returns (checksum, delta, {name: Change}),
    where the delta makes this combination out of the one named ``below``.
    """
    old = make(base)
    sets = full_sets(changes, base)
    names = list(dict.fromkeys(name for chosen in sets for name in chosen))
    for block in (patch_edits.BLOCK, patch_edits.LONG_BLOCK):
        parts = combining_parts(make, old, base, sets, names, block)
        if parts:
            break
    else:
        raise ValueError(f"{where}: the changes do not combine; one of them has to be marked as base")
    under = make(below)
    delta = make_delta(under, old) if base else b""
    if base and apply_delta(under, delta) != old:
        raise ValueError(f"{where}: the delta does not rebuild it")
    return zlib.crc32(old), delta, parts


def combinations(changes):
    """Every allowed combination of base changes, as names, with the one it is stored on top of."""
    large = [change for change in changes if change.get("base")]
    names = [tuple(change["name"] for bit, change in enumerate(large) if mask >> bit & 1) for mask in [0, *allowed_masks(large)]]
    return {combination: below_of(combination, names) if combination else () for combination in names}


def encode_bases(bases):
    """Keep only data in the cache. Bytes use hex and numeric keys use pairs."""
    rows = []
    for names, (crc, delta, parts) in bases.items():
        changes = {name: ([(a, b, data.hex()) for a, b, data in part.edits],
                          list(part.adds.items()), part.fixes) for name, part in parts.items()}
        rows.append((names, crc, delta.hex(), changes))
    return json.dumps(rows, separators=(",", ":")).encode()


def decode_bases(data):
    bases = {}
    for names, crc, delta, changes in json.loads(data):
        parts = {name: patch_edits.Change([(a, b, bytes.fromhex(blob)) for a, b, blob in edits],
                                         dict(adds), [tuple(pair) for pair in fixes])
                 for name, (edits, adds, fixes) in changes.items()}
        bases[tuple(names)] = crc, bytes.fromhex(delta), parts
    return bases


def export_character(pool, reader_path, game, character, changes, cache, inputs):
    """Returns {names of a combination of base changes: (checksum, delta, {name: Change})}, the stock character first.

    ``cache`` is the folder where builds are kept, and ``inputs`` comes from inputs_of().
    """
    if not re.fullmatch("[a-z0-9-]+", character):
        raise ValueError("Invalid character directory")
    started, folder = time.time(), cache / character
    rules = [{key: value for key, value in change.items() if key not in SHOWN} for change in changes]
    presets = [preset_path(character, change["preset"]).read_text(encoding="utf-8-sig") for change in changes]
    name = folder / f"character-{digest(inputs, character, rules, presets)[:24]}"
    done = kept(name)
    if done is not None:
        try:
            bases = decode_bases(done)
        except (ValueError, TypeError, AttributeError):
            pass  # Rebuild damaged or older cache entries.
        else:
            print(f"{character}: nothing changed", flush=True)
            return bases
    folder.mkdir(parents=True, exist_ok=True)
    compiled = pool.map(compile_change, [(reader_path, game, character, change["preset"], folder, inputs) for change in changes])
    patches = {change["name"]: (change["preset"], patch)
               for change, patch in zip(changes, compiled)}
    below = combinations(changes)
    # Largest first, so the slow ones do not finish last.
    order = sorted(below, key=len, reverse=True)
    parts = dict(zip(order, pool.map(base_parts, [
        (reader_path, game, character, changes, patches, list(names), list(below[names]), folder, inputs) for names in order])))
    bases = {names: parts[names] for names in below}
    keep(name, encode_bases(bases))
    forget(folder, started - 60)  # the file system's clock can differ a little
    print(f"{character}: {len(changes)} changes on {len(bases)} base versions, {time.time() - started:.0f} s", flush=True)
    return bases
