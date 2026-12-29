"""Export presets as a SkullLoader mod whose changes are switched one by one.

    py -3 patcher/export_mod.py GAME OUTPUT.zip --loader CoreMessaging.dll --window FOLDER

Every change becomes a patch file of its own. Changes marked ``base`` in the package file
rearrange a character so much that the others look different on top of them. Each allowed
combination of those is built, and stored in the file of its last change as a delta against
the combination without it. Every other change is stored as edits on top of each combination
(patch_edits.py), so the mod can combine any selection itself. ``tags`` group changes across
characters in the window, and ``was`` names the earlier change whose switch a new one takes over.
Single patch files can also be made for an existing installation:

    py -3 patcher/export_mod.py GAME FOLDER --patch-files annie.star-bar

Each combination of base changes is checked by building it with all of its changes at once.
What was built is kept (character_builds.py), so the next export only makes what changed.
``--full`` makes everything again; the files are the same.
"""

import argparse
from concurrent.futures import ProcessPoolExecutor
import json
from pathlib import Path
import re
import struct
import sys
import tempfile
import zipfile
import zlib

from character_builds import apply_delta, below_of, export_character, inputs_of, make_delta
from discover_hits import default_reader, load_reader
import patch_edits
from patch_edits import read_varint, varint, zigzag
import sound_cues

ROOT = Path(__file__).resolve().parent.parent
MATCH = 12  # shortest repeat worth a reference in squeeze()


def text(value):
    value = value.encode("utf-8")
    return struct.pack("<I", len(value)) + value


def tags_of(change):
    """What the window groups a change under. The first tag follows from its default."""
    return ["Default" if change.get("default", True) else "Optional", *change.get("tags", ())]


def describe(change, order=0):
    """The part of a patch file the mod and its window show."""
    clashes, needs = change.get("clashes", ()), change.get("needs", ())
    return (text(change["name"]) + struct.pack("<III", order, change.get("base", False), change.get("default", True)) + text(change.get("label", change["name"]))
            + text(change.get("title", "")) + text(change.get("script", ""))
            + text("|".join(tags_of(change))) + text(" ".join(change.get("was", ()))) + struct.pack("<I", len(needs))
            + b"".join(text(need["with"]) + text(need["reason"]) + struct.pack("<I", need.get("stock", False)) for need in needs)
            + struct.pack("<I", len(clashes))
            + b"".join(text(clash["with"]) + text(clash["reason"]) for clash in clashes))


def pack_delta(delta):
    """A delta from make_delta with short numbers; each source counts from the end of the one before."""
    out, at, end = [], 0, 0
    while at < len(delta):
        source, size, extra = struct.unpack_from("<III", delta, at)
        at += 12
        out += [varint(zigzag(source - end)), varint(size), varint(extra), delta[at:at + extra]]
        at += extra
        end = source + size
    return b"".join(out)


def squeeze(data):
    """Replaces repeats at any distance: length and bytes, then size and distance of what follows again.

    The zip only finds repeats within 32 KB, and the parts for different combinations are further apart.
    """
    out, seen, at, start = [], {}, 0, 0
    while at < len(data):
        block = data[at:at + MATCH]
        found = seen.get(block) if len(block) == MATCH else None
        if len(block) == MATCH:
            seen[block] = at
        if found is None:
            at += 1
            continue
        size = MATCH
        while at + size < len(data) and data[found + size] == data[at + size]:
            size += 1
        out += [varint(at - start), data[start:at], varint(size), varint(at - found)]
        for place in range(at + 1, min(at + size, len(data) - MATCH + 1)):
            seen[data[place:place + MATCH]] = place
        at = start = at + size
    return b"".join(out + [varint(len(data) - start), data[start:]])


def expand(data, *, limit=None):
    """The reverse of squeeze(), as the mod does it."""
    out, at = bytearray(), 0
    while True:
        count, at = read_varint(data, at)
        if at + count > len(data) or (limit is not None and len(out) + count > limit):
            raise ValueError("Invalid patch literal length")
        out += data[at:at + count]
        at += count
        if at >= len(data):
            return bytes(out)
        size, at = read_varint(data, at)
        distance, at = read_varint(data, at)
        if not 0 < distance <= len(out) or (limit is not None and len(out) + size > limit):
            raise ValueError("Invalid patch repeat")
        for _ in range(size):
            out.append(out[-distance])


def make_patch_file(change, order, fighters):
    """One change as a file. ``fighters`` maps a character to what files_of() gives.

    ``order`` is its place in the window among the character's changes.
    """
    head, blob = describe(change, order) + struct.pack("<I", len(fighters)), b""

    def place(data):
        nonlocal blob
        blob += data
        return struct.pack("<II", len(blob) - len(data), len(data))

    for character, (bases, parts) in fighters.items():
        head += text(character) + struct.pack("<I", len(bases))
        for names, checksum, below, below_checksum, delta in bases:
            head += text(" ".join(names)) + struct.pack("<I", checksum) + text(" ".join(below))
            head += struct.pack("<I", below_checksum) + place(pack_delta(delta))
        head += struct.pack("<I", len(parts))
        for checksum, part in sorted(parts.items()):
            head += struct.pack("<I", checksum) + place(patch_edits.pack(part))
    body = struct.pack("<I", len(head)) + head + squeeze(blob)
    return b"SKUGPTC4" + struct.pack("<I", zlib.crc32(body)) + body


def files_of(changes, bases):
    """What the file of each change holds for one character: {name: (base combinations, {checksum: Change})}.

    ``bases`` maps the names of each combination of base changes to (checksum, delta, {name: Change}).
    """
    out = {change["name"]: ([], {}) for change in changes}
    for names, (checksum, delta, parts) in bases.items():
        if names:
            below = below_of(names, bases)
            owner, = set(names) - set(below)
            out[owner][0].append((names, checksum, below, bases[below][0], delta))
        for name, part in parts.items():
            out[name][1][checksum] = part
    return out


def make_sounds(changes, banks):
    """Cue tables a character's changes need. ``banks`` holds (archive, asset, bank size, old table, new table)."""
    out = sounds_head(changes) + struct.pack("<I", len(banks))
    for archive, asset, size, old, new in banks:
        delta = make_delta(old, new)
        if apply_delta(old, delta) != new:
            raise ValueError(f"{asset}: the delta does not rebuild its cue table")
        delta = pack_delta(delta)
        out += text(archive) + text(asset)
        out += struct.pack("<IIII", size, zlib.crc32(old), len(old), zlib.crc32(new))
        out += struct.pack("<I", len(delta)) + delta
    return out


def sounds_head(changes):
    return b"SKUGSND3" + text(" ".join(change["name"] for change in changes if change.get("sounds")))


def earlier_sounds(path, name, character, changes):
    """The cue tables of an earlier package, for an export without the game's sound archives."""
    with zipfile.ZipFile(path) as earlier:
        data = earlier.read(f"mods/{name}/{character}.sounds")
    kind, at = data[:8], 8
    if kind not in (b"SKUGSNDS", b"SKUGSND2", b"SKUGSND3"):
        raise ValueError(f"{path}: unknown sound file")
    # The names of the changes come first; the oldest files have a number there.
    at += 4 if kind == b"SKUGSNDS" else 4 + struct.unpack_from("<I", data, at)[0]
    if kind == b"SKUGSND3":
        return sounds_head(changes) + data[at:]
    out, (count,) = sounds_head(changes) + data[at:at + 4], struct.unpack_from("<I", data, at)
    at += 4
    for _ in range(count):
        start = at
        for _ in range(2):
            at += 4 + struct.unpack_from("<I", data, at)[0]
        at += 16
        size, = struct.unpack_from("<I", data, at)
        delta = pack_delta(data[at + 4:at + 4 + size])
        out += data[start:at] + struct.pack("<I", len(delta)) + delta
        at += 4 + size
    return out


def file_name(character, change):
    return f"{change['name'] if change['name'].startswith('system.') else character + '.' + change['name']}.patch"


def fill(template, package, stock=None):
    """``stock`` holds the checksum of each character file the package was made for."""
    system = package.get("system") or {}
    scripts = [script for script in system.get("luaMods", ()) if script.get("switch")]

    def quoted(value):
        return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'

    values = {"NAME": package["name"], "VERSION": str(package["modVersion"]), "AUTHOR": package["author"],
              "DESCRIPTION": package["description"],
              "SCRIPTS": ", ".join("{ key = %s, name = %s, label = %s, title = %s, tags = %s%s }" % (
                  *(quoted(value) for value in (*(script[key] for key in ("switch", "name", "label", "title")), "|".join(tags_of(script)))),
                  ", shown = true" if script.get("displayOnly") else "") for script in scripts),
              "FILES": ", ".join(quoted(name + ".lua") for name in
                                 [package["name"]] + [name for _, name in system_scripts(system)]),
              "PATCHES": ", ".join(map(quoted, sorted({file_name(character, change) for character, changes in package["characters"].items()
                                                       for change in changes}))),
              "STOCK": ", ".join(f"{name} = 0x{checksum:08X}" for name, checksum in (stock or {}).items()),
              "CHARACTERS": ", ".join(f'"{name}"' for name in package["characters"]),
              "SOUNDS": ", ".join(f'"{name}"' for name, changes in package["characters"].items()
                                  if any(change.get("sounds") for change in changes)),
              "EARLIER": ", ".join(f'{name} = "{checksums}"'
                                   for name, checksums in package.get("earlierBuilds", {}).items())}
    return re.sub("@([A-Z]+)@", lambda match: values[match[1]], template)


def load_package(path):
    package = json.loads(path.read_text(encoding="utf-8"))
    if package.get("format") != "skug-mod-package" or package.get("version") != 1:
        raise ValueError(f"{path.name}: expected a version 1 skug-mod-package file")
    return check_package(package)


def check_package(package):
    """Raises ValueError if the changes in a package do not fit together. Returns the package."""
    if not re.fullmatch(r"\w+", package["name"], re.ASCII):
        raise ValueError("The mod name may only use letters, digits and underscores")
    for text in (package["author"], package["description"]):
        if set(text) & set('"\\\n'):
            raise ValueError("Author and description cannot contain quotes, backslashes or line breaks")
    system, scripts = package.get("system"), []
    if system is not None:
        if not isinstance(system, dict) or not isinstance(system.get("changes"), list):
            raise ValueError("system needs a list of changes")
        scripts = [name for _, name in system_scripts(system)]
        if not all(re.fullmatch(r"\w+", name, re.ASCII) for name in scripts):
            raise ValueError("system.luaMods names may only use letters, digits and underscores")
        if len({name.lower() for name in [package["name"], *scripts]}) != len(scripts) + 1:
            raise ValueError("The mod and its system scripts need different names")
        known = {change["name"] for change in system["changes"]} | {script.get("switch") for script in system.get("luaMods", ())}
        for change in system["changes"]:
            if not {need["with"] for need in change.get("needs", ())} <= known - {change["name"]}:
                raise ValueError(f"system.{change['name']}: unknown name in needs")
    for character, changes in package["characters"].items():
        names = [change["name"] for change in changes]
        if len(set(names)) != len(names) or not all(re.fullmatch(r"[a-z0-9-]+", name) for name in names):
            raise ValueError(f"{character}: change names must be unique, lower case and dashed")
        for change in changes:
            for tag in change.get("tags", ()):
                if not re.fullmatch(r"\w[\w -]{0,19}", tag) or tag in ("Default", "Optional"):
                    raise ValueError(f"{character}.{change['name']}: a tag is up to 20 letters, digits, spaces and "
                                     "dashes; Default and Optional follow from the default setting")
            if set(change.get("was", ())) & set(names):
                raise ValueError(f"{character}.{change['name']}: was names a change that still exists")
            if not set(change.get("sounds", ())) <= set(sound_cues.PACKAGED):
                raise ValueError(f"{character}.{change['name']}: unknown name in sounds")
            if not {need["with"] for need in change.get("needs", ())} <= set(names) - {change["name"]}:
                raise ValueError(f"{character}.{change['name']}: unknown name in needs")
            if not {clash["with"] for clash in change.get("clashes", ())} <= set(names) - {change["name"]}:
                raise ValueError(f"{character}.{change['name']}: unknown name in clashes")
            if change.get("script", scripts[0] if scripts else "") not in scripts + [""]:
                raise ValueError(f"{character}.{change['name']}: unknown name in script")
            if set(json.dumps([change.get(key, "") for key in ("label", "title")], ensure_ascii=False)) & set("\t\n"):
                raise ValueError(f"{character}.{change['name']}: label and title must be plain text")
    return package


def system_scripts(system):
    """(script in mod/, name in mods/) of each Lua script."""
    return [(script["file"], script["name"]) for script in system.get("luaMods", ())]


def with_system(package, roster):
    """Every playable character gets the roster-wide changes, named ``system.NAME`` and switched together."""
    system = [{**change, "name": "system." + change["name"], "preset": "system/" + change["preset"]}
              for change in (package.get("system") or {}).get("changes", ())]
    if not system:
        return package
    return {**package, "characters": {name: list(package["characters"].get(name, [])) + system for name in roster}}


def patch_files(package, built):
    """The patch files of the characters in ``built``, which maps each to what export_character gives: {file name: bytes}."""
    listed = {}
    for character, bases in built.items():
        changes = package["characters"][character]
        for order, change in enumerate(changes):
            # The same system change is in one file for all characters.
            entry = listed.setdefault(file_name(character, change), (change, order, {}))
            entry[2][character] = files_of(changes, bases)[change["name"]]
    # System changes come first in the window whatever their number; it only orders them among themselves.
    return {name: make_patch_file(*entry) for name, entry in listed.items()}


def export(game, output, package, loader, window, reader_path, jobs, cache, sounds_from=None):
    if output.exists():
        raise ValueError(f"{output} exists; choose a new name")
    name = package["name"]
    files = {"README.txt": fill((ROOT / "mod/README.txt").read_text(encoding="utf-8"), package)
             .replace("\n", "\r\n").encode()}
    built = {}
    if package["characters"]:
        inputs = inputs_of(reader_path, game)
        with ProcessPoolExecutor(jobs) as pool:
            for character, changes in package["characters"].items():
                built[character] = export_character(pool, reader_path, game, character, changes, cache, inputs)
    files.update({f"mods/{name}/patches/{file}": data for file, data in patch_files(package, built).items()})
    stock = {character: bases[()][0] for character, bases in built.items()}
    files[f"mods/{name}.lua"] = fill((ROOT / "mod/native_mod.lua").read_text(encoding="utf-8"), package, stock).encode()
    for character, changes in package["characters"].items():
        if any(change.get("sounds") for change in changes):
            files[f"mods/{name}/{character}.sounds"] = (
                earlier_sounds(sounds_from, name, character, changes) if sounds_from else
                make_sounds(changes, [bank for change in changes for sound in change.get("sounds", ())
                                      for bank in sound_cues.PACKAGED[sound](game)]))
    for script, script_name in system_scripts(package.get("system") or {}):
        files[f"mods/{script_name}.lua"] = (ROOT / "mod" / script).read_bytes()
    if window:
        for program in ("PatchWindow.exe", "GameStart.dll", "PatchMaker.exe"):
            files[f"mods/{name}/{program}"] = (window / program).read_bytes()
    if loader:
        files["CoreMessaging.dll"] = loader.read_bytes()
    output.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(output, "x", zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for path, data in sorted(files.items()):
            archive.writestr(path, data)
    print(f"{output}: {output.stat().st_size} bytes")


def export_patch_files(game, folder, package, wanted, reader_path, jobs, cache):
    """Write only the named patch files, for an installation of the same package."""
    folder.mkdir(parents=True, exist_ok=True)
    known = {file_name(character, change)[:-6]: character for character, changes in package["characters"].items() for change in changes}
    if not set(wanted) <= set(known):
        raise ValueError("Unknown patch: " + ", ".join(sorted(set(wanted) - set(known))))
    needed = [character for character in package["characters"]
              if any(known[key] == character or key.startswith("system.") for key in wanted)]
    inputs = inputs_of(reader_path, game)
    with ProcessPoolExecutor(jobs) as pool:
        built = {character: export_character(pool, reader_path, game, character, package["characters"][character], cache, inputs)
                 for character in needed}
    files = patch_files(package, built)
    for key in wanted:
        path = folder / f"{key}.patch"
        path.write_bytes(files[path.name])
        print(path)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("game", type=Path, help="Installation holding stock data01")
    parser.add_argument("output", type=Path, help="New zip file, or a folder with --patch-files")
    parser.add_argument("--package", type=Path, default=ROOT / "packages/skugmoves.json")
    parser.add_argument("--loader", type=Path, help="SkullLoader CoreMessaging.dll to include")
    parser.add_argument("--window", type=Path, help="Folder with PatchWindow.exe, GameStart.dll (mod/window) and PatchMaker.exe (mod/maker) to include")
    parser.add_argument("--patch-files", nargs="+", metavar="CHARACTER.NAME", help="Write only these patch files")
    parser.add_argument("--sounds-from", type=Path, help="Take the sound cues from this earlier package")
    parser.add_argument("--cache", type=Path, default=ROOT / "build/characters",
                        help="Where built characters are kept, so the next export only makes what changed (default: build/characters)")
    parser.add_argument("--full", action="store_true", help="Make everything again, and leave what is kept alone")
    parser.add_argument("--reader", type=Path, default=default_reader())
    parser.add_argument("--jobs", type=int, default=4)
    args = parser.parse_args()
    try:
        package = load_package(args.package)
        package = with_system(package, [name for _, name in load_reader(args.reader).PLAYABLE_CHARACTERS])
        with tempfile.TemporaryDirectory() as fresh:
            cache = Path(fresh) if args.full else args.cache
            if args.patch_files:
                export_patch_files(args.game, args.output, package, args.patch_files, args.reader, args.jobs, cache)
            else:
                export(args.game, args.output, package, args.loader, args.window, args.reader, args.jobs, cache,
                       args.sounds_from)
    except (OSError, ValueError, TypeError, KeyError) as error:
        print(f"Export failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
