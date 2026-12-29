"""Build and check the packages in library/: patches that are added to a released SkugMoves.

    py -3 patcher/library.py build NAME GAME --release SkugMoves-v16.zip
    py -3 patcher/library.py check [--release SkugMoves-v17.zip]

``build`` makes the patch files of one package, tests them and writes the zip for players. Only the
characters in the package are built. The players' copy of SkugMoves is not updated by a package, so
the new files are combined with the patch files of that release, not with fresh ones, and the result
is compared with a real build. ``check`` needs no game files: it reads every package again and, with
``--release``, tells which ones fit another release. See docs/library.md.
"""

import argparse
from collections import namedtuple
from concurrent.futures import ProcessPoolExecutor
import json
from pathlib import Path
import re
import struct
import sys
import zipfile
import zlib

from character_builds import apply_delta, base_parts, below_of, compile_change, excluded, export_character, full_sets, inputs_of
from discover_hits import default_reader, load_reader
import compile_preset
import export_mod
from export_mod import expand, file_name
import patch_edits
from patch_edits import read_varint

ROOT = Path(__file__).resolve().parent.parent
LIBRARY = ROOT / "library"
DOWNLOAD = "https://github.com/d1ngusb1l/SkugPatcher/releases/download/{0}/{0}.zip"
START, END = "<!-- packages: written by library.py -->", "<!-- end of packages -->"
INFO = {"format": str, "version": int, "title": str, "description": str, "author": str, "skugMoves": int, "changes": dict}
INCLUDED = "includedIn"  # optional: the SkugMoves version that has the patches of the package itself
# What a player's installation can only get from a full release.
FULL_RELEASE = {"base": "a base change alters what the released patches are stored on top of",
                "sounds": "new sounds are not patch files", "was": "it takes over a switch of the release"}

Patch = namedtuple("Patch", "shown fighters")  # shown: the change as in a package file; fighters: {character: (bases, parts)}
Release = namedtuple("Release", "version stock patches scripts")
Package = namedtuple("Package", "name info patches")


# --- patch files ---

def unpack(data):
    """The reverse of patch_edits.pack."""
    at = 0

    def number():
        nonlocal at
        value, at = read_varint(data, at)
        return value

    adds, edits, fixes, place = {}, [], [], 0
    for _ in range(number()):
        place += number()
        amount = number()
        adds[place] = -(amount + 1 >> 1) if amount & 1 else amount >> 1
    place = 0
    for _ in range(number()):
        start = place + number()
        place = start + number()
        size = number()
        edits.append((start, place, data[at:at + size]))
        at += size
    for _ in range(number()):
        fixes.append((number() - 1, number() - 1))
    if at != len(data):
        raise ValueError("unexpected data after the edits")
    return patch_edits.Change(edits, adds, fixes)


def unpack_delta(data):
    """The reverse of export_mod.pack_delta."""
    out, at, end = [], 0, 0
    while at < len(data):
        move, at = read_varint(data, at)
        size, at = read_varint(data, at)
        extra, at = read_varint(data, at)
        source = end + (-(move + 1 >> 1) if move & 1 else move >> 1)
        out += [struct.pack("<III", source, size, extra), data[at:at + extra]]
        at, end = at + extra, source + size
    return b"".join(out)


def read_patch(data):
    """A patch file as the mod reads it. ``bases`` maps each combination to (checksum, the one below, its delta)."""
    if data[:8] != b"SKUGPTC4" or len(data) < 17 or zlib.crc32(data[12:]) != struct.unpack_from("<I", data, 8)[0]:
        raise ValueError("it is damaged or not a patch file")
    size, = struct.unpack_from("<I", data, 12)
    head, blob, at = data[16:16 + size], expand(data[16 + size:]), 0

    def number():
        nonlocal at
        at += 4
        return struct.unpack_from("<I", head, at - 4)[0]

    def text():
        nonlocal at
        length = number()
        at += length
        return head[at - length:at].decode("utf-8")

    def part():
        start, length = number(), number()
        return blob[start:start + length]

    shown = {"name": text(), "order": number(), "base": bool(number()), "default": bool(number()), "label": text(),
             "title": text(), "script": text(), "tags": text().split("|"), "was": text().split()}
    shown["needs"] = [{"with": text(), "reason": text(), "stock": bool(number())} for _ in range(number())]
    shown["clashes"] = [{"with": text(), "reason": text()} for _ in range(number())]
    fighters = {}
    for _ in range(number()):
        character, bases = text(), {}
        for _ in range(number()):
            names, checksum, below, _, delta = tuple(text().split()), number(), tuple(text().split()), number(), part()
            bases[names] = checksum, below, unpack_delta(delta)
        fighters[character] = bases, {number(): unpack(part()) for _ in range(number())}
    return Patch(shown, fighters)


def read_release(path):
    """The patch files that belong to a release: its zip, or a folder that has its ``mods`` in it."""
    if path.is_dir():
        read = lambda name: (path / name).read_bytes()
    else:
        with zipfile.ZipFile(path) as archive:
            files = {name: archive.read(name) for name in archive.namelist() if name.endswith((".lua", ".patch"))}
        read = files.__getitem__
    try:
        mod = read("mods/SkugMoves.lua").decode("utf-8")
        listed = lambda name: re.search(rf"^local {name} = {{(.*)}}\r?$", mod, re.MULTILINE)[1]
        version = int(re.search(r"Version = (\d+)", mod)[1])
        stock = {name: int(checksum, 16) for name, checksum in re.findall(r"(\w+) = 0x([0-9A-F]+)", listed("STOCK"))}
        patches = {name: read_patch(read(f"mods/SkugMoves/patches/{name}")) for name in re.findall('"([^"]+)"', listed("PATCHES"))}
        scripts = {name.removesuffix(".lua") for name in re.findall('"([^"]+)"', listed("OWN_FILES"))}
    except (KeyError, OSError, TypeError) as error:
        raise ValueError(f"{path}: this is not a SkugMoves release with one file for each patch ({error})") from None
    return Release(version, stock, patches, scripts)


# --- packages ---

def load_package(folder):
    """Reads and checks package.json, without the patch files."""
    name = folder.name
    if not re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", name):
        raise ValueError(f"{name}: a package folder has a lower case, dashed name")
    info = json.loads((folder / "package.json").read_text(encoding="utf-8"))
    if info.get("format") != "skug-library-package":
        raise ValueError(f"{name}: package.json needs \"format\": \"skug-library-package\"")
    wrong = [key for key, kind in INFO.items() if type(info.get(key)) is not kind or not info[key]]
    unknown = sorted(set(info) - {*INFO, INCLUDED})
    if INCLUDED in info and (type(info[INCLUDED]) is not int or info[INCLUDED] <= info["skugMoves"]):
        wrong.append(INCLUDED)
    if wrong or unknown:
        raise ValueError(f"{name}: missing, wrong or unknown in package.json: {', '.join(wrong + unknown)}")
    if any(set(info[key]) & set("|\r\n\t") for key in ("title", "description", "author")):
        raise ValueError(f"{name}: title, description and author are one line without |")
    for character, changes in info["changes"].items():
        if not re.fullmatch(r"[a-z]+", character) or not isinstance(changes, list) or not changes:
            raise ValueError(f"{name}: changes needs a list for each character")
        for change in changes:
            key = f"{name}: {character}.{change.get('name')}"
            for field, reason in FULL_RELEASE.items():
                if change.get(field):
                    raise ValueError(f"{key}: \"{field}\" needs a full release, because {reason}")
            if not re.fullmatch(r"[a-z0-9-]+", change.get("name", "")):
                raise ValueError(f"{key}: the name must be lower case and dashed")
            if "preset" in change and not (change.get("label") and change.get("title")):
                raise ValueError(f"{key}: label and title are missing")
            if "preset" not in change and set(change) != {"name"}:
                raise ValueError(f"{key}: a finished patch file, without a preset, only gets its name here")
    return info


def read_package(folder):
    """A package with its patch files, which have to be the ones that package.json lists."""
    info = load_package(folder)
    keys = {file_name(character, change): (character, change) for character, changes in info["changes"].items() for change in changes}
    found = {path.name for path in folder.glob("*.patch")}
    if found != set(keys):
        raise ValueError(f"{folder.name}: missing or not in package.json: {', '.join(sorted(found ^ set(keys)))}. Build the package again")
    patches = {}
    for file, (character, change) in keys.items():
        patch = patches[file] = read_file(folder / file)
        if patch.shown["name"] != change["name"] or list(patch.fighters) != [character]:
            raise ValueError(f"{folder.name}: {file} holds another patch")
        for field, reason in FULL_RELEASE.items():
            if patch.shown.get(field):
                raise ValueError(f"{folder.name}: {file} needs a full release, because {reason}")
        if "preset" in change and export_mod.describe(change, patch.shown["order"]) != export_mod.describe(
                {**patch.shown, "tags": patch.shown["tags"][1:]}, patch.shown["order"]):
            raise ValueError(f"{folder.name}: {file} and package.json differ. Build the package again")
    return Package(folder.name, info, patches)


def read_file(path):
    try:
        return read_patch(path.read_bytes())
    except (ValueError, IndexError, struct.error) as error:
        raise ValueError(f"{path.name}: {error}") from None


def folders(library):
    return sorted(path.parent for path in library.glob("*/package.json"))


def separate(info, version):
    """Whether a player of this SkugMoves version still needs the package for its patches."""
    return INCLUDED not in info or info[INCLUDED] > version


def label_of(name, info):
    return f"{name}-v{info['version']}"


# --- fitting patches together ---

def meet(first, second):
    """Whether two changes alter the same place, so that the mod cannot combine them."""
    spans = sorted([(start, end) for change in (first, second) for start, end, _ in change.edits]
                   + [(place, place + 4) for place in {*first.adds, *second.adds}])
    return any(after[0] < before[1] for before, after in zip(spans, spans[1:]))


def clashing(first, second):
    return any(clash["with"] == other["name"] for one, other in ((first, second), (second, first)) for clash in one.get("clashes", ()))


def misfits(character, files, own, release):
    """What keeps the patches named in ``own`` from working on a release. ``files`` maps every file name to its Patch.

    Every two patches that can be on together are compared on every combination of the release's base
    changes. Two changes only fail to combine because of a place both alter, so pairs are enough.
    """
    here = {file: patch for file, patch in files.items() if character in patch.fighters}
    changes = [patch.shown for patch in here.values()]
    bases = {(): release.stock.get(character)}
    for patch in here.values():
        bases.update({names: base[0] for names, base in patch.fighters[character][0].items()})
    out = []
    large = {change["name"] for change in changes if change["base"]}
    for file in own:
        patch = here[file]
        needs = {need["with"] for need in patch.shown["needs"]}
        for names, checksum in bases.items():
            if patch.shown["name"] in excluded(changes, names) or not needs & large <= set(names):
                continue
            part = patch.fighters[character][1].get(checksum)
            if part is None:
                out.append(f"{file} was not made for {character} with {' + '.join(names) or 'no large changes'}")
                break
            for other, neighbour in here.items():
                theirs = neighbour.fighters[character][1].get(checksum)
                if other == file or theirs is None or clashing(patch.shown, neighbour.shown) or (other in own and other < file):
                    continue
                text = f"{file} and {other} change the same place"
                if text not in out and meet(part, theirs):
                    out.append(text)
    return out


def check_names(package, release, others):
    """Whether what a package refers to is in the release."""
    official = {(character, patch.shown["name"]) for patch in release.patches.values() for character in patch.fighters}
    taken = {file: "SkugMoves" for file in release.patches} | {file: other.name for other in others for file in other.patches}
    for character, changes in package["changes"].items():
        if character not in release.stock:
            raise ValueError(f"{character} is not a character in SkugMoves {release.version}")
        own = {change["name"] for change in changes}
        for change in changes:
            file = file_name(character, change)
            if file in taken:
                raise ValueError(f"{file} is already in {taken[file]}")
            if change.get("script") and change["script"] not in release.scripts:
                raise ValueError(f"{file}: script {change['script']} is not in SkugMoves {release.version}, so it needs a full release")
            for need in change.get("needs", ()):
                if need["with"] not in own and (character, need["with"]) not in official:
                    raise ValueError(f"{file}: needs may only name a patch of this package or of SkugMoves, not {need['with']}")


# --- building ---

def merged(info, others, official):
    """The changes of the release, then those of the other packages, then those of this one, for this one's characters."""
    out = {**official, "characters": {}}
    for character, changes in info["changes"].items():
        out["characters"][character] = list(official["characters"].get(character, ()))
        for source in [*(other.info for other in others), info]:
            out["characters"][character] += [change for change in source["changes"].get(character, ()) if "preset" in change]
    return export_mod.check_package(out)


def culprits(pool, reader_path, game, character, changes, own, cache, inputs):
    """Which patches cannot be built together with one of ``own``: ["one and other: reason"]. For a build that failed."""
    by_name, folder = {change["name"]: change for change in changes}, cache / character
    patches = {change["name"]: (change["preset"], compile_change((reader_path, game, character, change["preset"], folder, inputs)))
               for change in changes}
    jobs = {}
    for name in own:
        for other in changes:
            if other["name"] == name or clashing(by_name[name], other) or (other["name"] in own and other["name"] < name):
                continue
            base = {other["name"]} if other.get("base") else set()
            while more := {need["with"] for item in base for need in by_name[item].get("needs", ()) if by_name.get(need["with"], {}).get("base")} - base:
                base |= more
            base = [change["name"] for change in changes if change["name"] in base]
            pair = [change for change in changes if change["name"] in {*base, name, other["name"]}]
            jobs[name, other["name"]] = pool.submit(base_parts, (reader_path, game, character, pair, patches, base, [], folder, inputs))
    out = []
    for (name, other), job in jobs.items():
        try:
            job.result()
        except ValueError as error:
            out.append(f"{name} and {other}: {error}")
    return out


def compare(character, changes, bases, stock, files, release):
    """Combine the files as a player's game does, and compare each result with the real builds behind ``bases``."""
    built = {(): stock}
    shipped = {names: base[0] for patch in release.patches.values() for names, base in patch.fighters.get(character, ({}, {}))[0].items()}
    if {**shipped, (): release.stock[character]} != {names: base[0] for names, base in bases.items()}:
        raise ValueError(f"{character}: this checkout builds other base changes than SkugMoves {release.version} has. "
                         "Build the package from a checkout with the presets and code of that release")
    count = 0
    for names in sorted(bases, key=len):
        checksum, delta, parts = bases[names]
        if names:
            built[names] = apply_delta(built[below_of(names, bases)], delta)
        for chosen in full_sets(changes, names):
            wanted = patch_edits.combine(built[names], [parts[name] for name in chosen])
            made = patch_edits.combine(built[names], [files[name].fighters[character][1][checksum] for name in chosen])
            if made != wanted:
                raise ValueError(f"{character} on {' + '.join(names) or 'stock'}: together with the files of SkugMoves {release.version}, "
                                 f"the patches do not give what a real build does ({', '.join(chosen)})")
            count += 1
    return count


def build(name, game, release, reader_path, jobs, cache, output, library=LIBRARY, official=None):
    folder = library / name
    info = load_package(folder)
    official = official or export_mod.load_package(ROOT / "packages/skugmoves.json")
    if not separate(info, release.version):
        raise ValueError(f"{name} is part of SkugMoves since version {info[INCLUDED]}")
    if not info["skugMoves"] == release.version == official["modVersion"]:
        raise ValueError(f"The package is for SkugMoves {info['skugMoves']}, the release is {release.version} and "
                         f"packages/skugmoves.json is {official['modVersion']}. They have to be the same")
    others = [read_package(path) for path in folders(library) if path != folder]
    others = [other for other in others if separate(other.info, release.version) and set(other.info["changes"]) & set(info["changes"])]
    check_names(info, release, others)
    package = merged(info, others, official)
    package = export_mod.with_system(package, list(package["characters"]))
    inputs, reader = inputs_of(reader_path, game), load_reader(reader_path)
    built = {}
    with ProcessPoolExecutor(jobs) as pool:
        for character, changes in package["characters"].items():
            try:
                built[character] = export_character(pool, reader_path, game, character, changes, cache, inputs)
            except ValueError as error:
                own = [change["name"] for change in info["changes"][character] if "preset" in change]
                pairs = culprits(pool, reader_path, game, character, changes, own, cache, inputs)
                raise ValueError("\n  ".join([f"{character}: the patches do not build together. {error}", *pairs])) from None
    fresh = export_mod.patch_files(package, built)

    files, data = dict(release.patches), {}
    for other in others:
        files.update(other.patches)
    for character, changes in info["changes"].items():
        for change in changes:
            file = file_name(character, change)
            data[file] = fresh[file] if "preset" in change else (folder / file).read_bytes()
            files[file] = read_patch(data[file])
    for character, changes in package["characters"].items():
        problems = misfits(character, files, [file_name(character, change) for change in info["changes"][character]], release)
        if problems:
            raise ValueError("\n  ".join([f"{character}: these cannot be on together, add clashes or change them:", *problems]))
        mine = {change["name"]: files[file_name(character, change)] for change in changes if file_name(character, change) in files}
        missing = sorted({change["name"] for change in changes} - set(mine))
        extra = sorted(patch.shown["name"] for patch in release.patches.values()
                       if character in patch.fighters and patch.shown["name"] not in mine)
        if missing or extra:
            raise ValueError(f"{character}: packages/skugmoves.json and SkugMoves {release.version} list other changes: {', '.join(missing + extra)}")
        stock = bytes(compile_preset.Asset(reader, game, character).foit)
        count = compare(character, changes, built[character], stock, mine, release)
        print(f"{character}: {count} combinations with the files of SkugMoves {release.version} match a real build")
        for file in (file_name(character, change) for change in info["changes"][character] if "preset" not in change):
            print(f"{file}: a finished file, only checked for places that other patches change too")

    for path in folder.glob("*.patch"):
        if path.name not in data:
            path.unlink()
    for file, content in data.items():
        (folder / file).write_bytes(content)
    package = read_package(folder)
    write_table(library)
    path = write_zip(package, folder, output)
    print(f"{path}: {path.stat().st_size} bytes, {len(data)} patches")
    return path


def write_zip(package, folder, output):
    """The download: only the patch files, to unpack into mods/SkugMoves/patches. The same package always gives the same zip."""
    files = {file: (folder / file).read_bytes() for file in package.patches}
    output.mkdir(parents=True, exist_ok=True)
    path = output / f"{label_of(package.name, package.info)}.zip"
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for name, content in sorted(files.items()):
            entry = zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0))
            entry.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(entry, content)
    return path


# --- the list of packages ---

def table(packages):
    if not packages:
        return "There are no packages yet."
    out = ["| Package | Patches | Made for | Download |", "| --- | --- | --- | --- |"]
    for package in packages:
        labels = "<br>".join(f"[{character}: {patch.shown['label'].replace('|', '/')}]({package.name}/{file})"
                             for file, patch in package.patches.items() for character in patch.fighters)
        label = label_of(package.name, package.info)
        made_for = f"SkugMoves {package.info['skugMoves']}" + (f"<br>Part of {package.info[INCLUDED]}" if INCLUDED in package.info else "")
        out.append(f"| [**{package.info['title']}**]({package.name}/package.json)<br>{package.info['description']} | {labels} "
                   f"| {made_for} | [{label}]({DOWNLOAD.format(label)}) |")
    return "\n".join(out)


def with_table(text, packages):
    before, start, rest = text.partition(START)
    _, end, after = rest.partition(END)
    if not end:
        raise ValueError("library/README.md has lost the lines around its list of packages")
    return f"{before}{start}\n{table(packages)}\n{end}{after}"


def write_table(library):
    page = library / "README.md"
    packages = []
    for folder in folders(library):
        try:
            packages.append(read_package(folder))
        except ValueError as error:
            print(f"Not in the list yet: {error}")
    page.write_text(with_table(page.read_text(encoding="utf-8"), packages), encoding="utf-8", newline="\n")


def check(library=LIBRARY, release=None):
    """Problems of all packages: [(package, text)]. Needs no game files."""
    packages, out = [], []
    for folder in folders(library):
        try:
            packages.append(read_package(folder))
        except (ValueError, OSError) as error:
            out.append((folder.name, str(error)))
    page = (library / "README.md").read_text(encoding="utf-8")
    if not out and with_table(page, packages) != page:
        out.append(("README.md", "the list of packages is out of date. Build the package again"))
    owner = {}
    for package in packages:
        for file in package.patches:
            if owner.setdefault(file, package.name) != package.name:
                out.append((package.name, f"{file} is also in {owner[file]}"))
    here = [package for package in packages if separate(package.info, release.version)] if release else []
    for package in here:
        others = [other for other in here if other is not package]
        try:
            check_names(package.info, release, others)
        except ValueError as error:
            out.append((package.name, str(error)))
            continue
        files = {**release.patches, **{file: patch for other in others for file, patch in other.patches.items()}, **package.patches}
        for character, changes in package.info["changes"].items():
            out += [(package.name, text) for text in
                    misfits(character, files, [file_name(character, change) for change in changes], release)]
    return packages, out


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    one = commands.add_parser("build", help="Make, test and zip one package")
    one.add_argument("name", help="Its folder in library/")
    one.add_argument("game", type=Path, help="Installation holding stock data01")
    one.add_argument("--release", type=Path, help="The SkugMoves zip it is for (default: the copy installed in GAME)")
    one.add_argument("--output", type=Path, default=ROOT / "build/library", help="Folder for the zip (default: build/library)")
    one.add_argument("--cache", type=Path, default=ROOT / "build/characters", help="As for export_mod.py")
    one.add_argument("--reader", type=Path, default=default_reader())
    one.add_argument("--jobs", type=int, default=4)
    every = commands.add_parser("check", help="Read all packages again, without the game")
    every.add_argument("--release", type=Path, help="Also tell which packages fit this SkugMoves zip or folder")
    args = parser.parse_args()
    try:
        release = args.release or (args.game if args.command == "build" else None)
        release = release and read_release(release)
        if args.command == "build":
            build(args.name, args.game, release, args.reader, args.jobs, args.cache, args.output)
            return 0
        packages, problems = check(release=release)
        for name, problem in problems:
            print(f"{name}: {problem}", file=sys.stderr)
        fine = [package.name for package in packages if package.name not in dict(problems)]
        print(f"{len(fine)} of {len(folders(LIBRARY))} packages are fine" + (f" on SkugMoves {release.version}" if release else ""))
        inside = [package.name for package in packages if release and not separate(package.info, release.version)]
        if inside:
            print(f"Part of SkugMoves {release.version} itself: {', '.join(inside)}")
        return 1 if problems else 0
    except (OSError, ValueError, TypeError, KeyError, AttributeError, struct.error) as error:
        print(f"Failed: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
