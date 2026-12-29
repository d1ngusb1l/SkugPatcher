"""Tests for the patch maker (mod/maker) on the real character files.

    SKUG_GAME=runtime/runner SKUG_MOD=FOLDER python3 tests/test_patch_maker.py

SKUG_GAME holds the stock data01. SKUG_MOD is an unpacked package (the folder with mods in it).
Needs a C compiler (CC), and foit.py from tools/ or FOIT_TOOLS. The tests that run the mod itself need Lua 5.4 (LUA).
maker_cli is the same code as PatchMaker.exe without its window. Everything it writes is checked with other code:
foit.py reads the fighters, patch_edits.py combines the changes, and the real mod script installs the files.
"""

import math
import os
from pathlib import Path
import random
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "patcher"), os.environ.get("FOIT_TOOLS", str(ROOT / "tools"))]

import export_mod  # noqa: E402
import foit  # noqa: E402
import patch_edits  # noqa: E402

GAME = os.environ.get("SKUG_GAME")
MOD = os.environ.get("SKUG_MOD")
LUA = os.environ.get("LUA") or shutil.which("lua5.4") or shutil.which("lua")
SEED = int(os.environ.get("SEED", "1"))
FIGHTERS = ("annie beowulf bigband blackdahlia cerebella double eliza filia fukua marie msfortune painwheel parasoul "
            "peacock robofortune squigly umbrella valentine").split()
SOME = os.environ["ONLY"].split() if os.environ.get("ONLY") else FIGHTERS  # for running the slow tests in parts

# Normalize paths and use a directory listing supplied by the test on both Windows and Linux.
SHIM = r'''
local open, remove = io.open, os.remove
io.open = function(path, mode) return open((path:gsub("\\", "/")), mode) end
os.remove = function(path) return remove((path:gsub("\\", "/"))) end
io.popen = function(command)
    local folder = command:match('"(.-)"'):gsub("\\", "/")
    return assert(open(folder .. "/.list"))
end
package.loadlib = function() end
'''


def text(data, at):
    size, = struct.unpack_from("<I", data, at)
    return data[at + 4:at + 4 + size].decode(), at + 4 + size


def number(data, at):
    return struct.unpack_from("<I", data, at)[0], at + 4


def unpack(data):
    """The reverse of patch_edits.pack."""
    count, at = patch_edits.read_varint(data, 0)
    adds, edits, fixes, place = {}, [], [], 0
    for _ in range(count):
        move, at = patch_edits.read_varint(data, at)
        amount, at = patch_edits.read_varint(data, at)
        place += move
        adds[place] = amount >> 1 if not amount & 1 else -(amount + 1 >> 1)
    count, at = patch_edits.read_varint(data, at)
    place = 0
    for _ in range(count):
        move, at = patch_edits.read_varint(data, at)
        length, at = patch_edits.read_varint(data, at)
        size, at = patch_edits.read_varint(data, at)
        edits.append((place + move, place + move + length, data[at:at + size]))
        place, at = place + move + length, at + size
    count, at = patch_edits.read_varint(data, at)
    for _ in range(count):
        edit, at = patch_edits.read_varint(data, at)
        spot, at = patch_edits.read_varint(data, at)
        fixes.append((edit - 1, spot - 1))
    assert at == len(data)
    return patch_edits.Change(edits, adds, fixes)


def read_patch(path):
    data = path.read_bytes()
    assert data[:8] == b"SKUGPTC4" and struct.unpack_from("<I", data, 8)[0] == zlib.crc32(data[12:])
    size, _ = number(data, 12)
    head, blob = data[16:16 + size], export_mod.expand(data[16 + size:])
    out = {}
    out["name"], at = text(head, 0)
    out["order"], at = number(head, at)
    out["large"], at = number(head, at)
    out["default"], at = number(head, at)
    for key in ("label", "title", "script", "tags", "was"):
        out[key], at = text(head, at)
    out["needs"], out["clashes"], out["fighters"] = {}, {}, {}
    count, at = number(head, at)
    for _ in range(count):
        with_, at = text(head, at)
        reason, at = text(head, at)
        stock, at = number(head, at)
        out["needs"][with_] = (reason, stock)
    count, at = number(head, at)
    for _ in range(count):
        with_, at = text(head, at)
        out["clashes"][with_], at = text(head, at)
    count, at = number(head, at)
    for _ in range(count):
        character, at = text(head, at)
        bases, parts = {}, {}
        amount, at = number(head, at)
        for _ in range(amount):
            key, at = text(head, at)
            crc, at = number(head, at)
            _, at = text(head, at)
            at += 12
            bases[key] = crc
        amount, at = number(head, at)
        for _ in range(amount):
            crc, offset, length = struct.unpack_from("<III", head, at)
            at += 12
            parts[crc] = unpack(blob[offset:offset + length])
        out["fighters"][character] = (bases, parts)
    return out


def values(fighter):
    if not hasattr(fighter, "listed"):
        fighter.listed = {path: value for path, _, _, value in fighter.values()}
    return fighter.listed


def different(old, new):
    return {path for path in old.keys() | new.keys()
            if path not in old or path not in new or struct.pack("<d", old[path]) != struct.pack("<d", new[path])}


@unittest.skipUnless(GAME and MOD, "set SKUG_GAME and SKUG_MOD")
class MakerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = Path(tempfile.mkdtemp())
        cls.cli = cls.folder / ("maker_cli.exe" if os.name == "nt" else "maker_cli")
        # MinGW does not ship the GCC sanitizer runtimes.
        checks = [] if os.name == "nt" else ["-fsanitize=address,undefined", "-fno-sanitize-recover"]
        subprocess.run([os.environ.get("CC", "gcc"), "-std=gnu11", "-O1", "-g", *checks,
                        "-Wall", "-Wextra", "-Wno-unused-function", "-Wno-format-truncation",
                        str(ROOT / "mod/maker/maker_cli.c"), "-o", str(cls.cli), "-lm"], check=True)
        cls.data01 = Path(GAME) / "data01"
        cls.archive = str(cls.data01 / "characters-foits.gfs")
        cls.mod = Path(MOD) / "mods"
        name = next(cls.mod.glob("*/patches")).parent.name
        cls.name, cls.patches = name, cls.mod / name / "patches"
        cls.stock = {}

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.folder)

    def fighter(self, character):
        if character not in self.stock:
            self.stock[character] = foit.load(self.archive, character)
        return self.stock[character]

    def run_cli(self, *words):
        done = subprocess.run([str(self.cli), *map(str, words)], capture_output=True, text=True,
                              env={**os.environ, "ASAN_OPTIONS": "detect_leaks=0"})
        self.assertNotIn("Sanitizer", done.stderr)
        self.assertEqual(done.stderr, "")
        return done.stdout

    def make(self, character, edits, start="-", name="test", patches=None):
        out = self.folder / f"{character}.{name}.patch"
        lines = [line.split("\t") for line in self.run_cli("make", self.data01, patches or self.patches, character, start, out, name,
                                                           *(f"{key}={value}" for key, value in edits.items())).splitlines()]
        found = {"clash": {}, "needs": {}, "note": [], "problem": None}
        for kind, *rest in lines:
            if kind in ("clash", "needs"):
                found[kind][rest[0]] = rest[1]
            elif kind == "note":
                found[kind].append(rest[0])
            elif kind == "problem":
                found[kind] = rest[0]
        return out, found

    def present(self, character, *keys, start="-"):
        rows = self.run_cli("values", self.data01, self.patches, character, start, *keys).splitlines()
        return {key: None if value == "-" else float("nan") if value == "none" else float(value)
                for key, value in (row.split("\t") for row in rows)}

    def built(self, path, character):
        """The stock fighter with a patch, put together by patch_edits.py."""
        stock = self.fighter(character).data
        return foit.Foit(patch_edits.combine(stock, [read_patch(path)["fighters"][character][1][zlib.crc32(stock)]]))

    def hits(self, character):
        for table in self.fighter(character).tables:
            for state in table["states"]:
                for index, frame in enumerate(state["frames"]):
                    for part, item in enumerate(frame["parts"]):
                        if item["hit"]:
                            yield "%s%s/f%d/p%d/hit" % ("".join("#%d/" % i for i in table["path"]), state["name"], index, part), item

    def test_plain_values(self):
        """Any number on foit.py's list can be changed, with the same result as foit.py."""
        rng = random.Random(SEED)
        for character in SOME:
            fighter = self.fighter(character)
            listed = [item for item in fighter.values() if not item[0].startswith("sprites/") and "/impact" not in item[0]
                      and "(" not in item[0]]
            mine = {}
            for path, _, fmt, value in rng.sample(listed, 12):
                mine[path] = (value, rng.randrange(1, 200) if fmt != "<f" else rng.randrange(-90, 90) / 4)
            out, found = self.make(character, {path: new for path, (_, new) in mine.items()})
            known = self.present(character, *mine)
            missing = [path for path in mine if known[path] is None]
            # The second input of a plain "d = a" is stored but never used, so the maker does not offer it.
            self.assertTrue(all(path.endswith("/b") for path in missing), missing)
            if missing:
                mine = {path: item for path, item in mine.items() if path not in missing}
                out, found = self.make(character, {path: new for path, (_, new) in mine.items()})
            self.assertIsNone(found["problem"], character)
            wanted = foit.edited(fighter, [(path, repr(old), repr(new)) for path, (old, new) in mine.items()])
            self.assertEqual(self.built(out, character).data, wanted, character)

    def test_hit_fields(self):
        """Every named field of a hit does what it says and leaves the others as they were."""
        rng = random.Random(SEED)
        fields = ("damage chip hitstop meter height hitstun.gnd hitstun.air blockstun reaction.gnd reaction.air launch.gnd launch.air "
                  "push.gnd push.air box.front box.back box.up box.down").split()
        tried = dict.fromkeys(fields, 0)
        for character in SOME:
            hits = list(self.hits(character))
            for path, _ in rng.sample(hits, 3):
                keys = [f"{path}:{field}" for field in fields]
                before = self.present(character, *keys)
                for field in rng.sample(fields, 6):
                    key = f"{path}:{field}"
                    if before[key] is None:
                        continue
                    old = before[key]
                    new = {"height": 2 if old == 1 else 1, "reaction.gnd": 7, "reaction.air": 9}.get(field)
                    if new is None or new == old:
                        new = 3 if field.startswith("reaction") else 11 if math.isnan(old) else old + 5
                    with self.subTest(key=key, character=character):
                        out, found = self.make(character, {key: new})
                        self.assertIsNone(found["problem"])
                        fighter = self.built(out, character)
                        folder = self.folder / "one"
                        shutil.rmtree(folder, ignore_errors=True)
                        (folder / "none").mkdir(parents=True)
                        self.write_archive(folder / "characters-foits.gfs", character, fighter.data)
                        rows = self.run_cli("values", folder, folder / "none", character, "-", *keys).splitlines()
                        after = {row.split("\t")[0]: row.split("\t")[1] for row in rows}
                        self.assertAlmostEqual(float(after[key]), new, 3)
                        for other, value in before.items():
                            # One pose edge can be the edge of a box whose other side then has to give way.
                            if other != key and not (".box" in other or ":box" in key):
                                same = "-" if value is None else "none" if math.isnan(value) else "%g" % value
                                self.assertEqual("%g" % float(after[other]) if after[other] not in ("-", "none") else after[other], same, other)
                        tried[field] += 1
        if SOME == FIGHTERS:
            self.assertTrue(all(tried.values()), tried)

    def boxes(self, character):
        """The boxes of poses that are drawn in a state: key without a side, and foit.py's path."""
        fighter = self.fighter(character)
        for table in fighter.tables:
            for state in table["states"]:
                for index, frame in enumerate(state["frames"]):
                    pose = frame["sprites"][1]
                    if not pose or not frame["parts"]:
                        continue
                    for group, name in enumerate(("attack", "hurt", "push")):
                        for box in range(len(fighter.sprites[pose - 1]["boxes"][group])):
                            yield ("%s%s/f%d/p0:%s%d" % ("".join("#%d/" % i for i in table["path"]), state["name"], index, name, box + 1),
                                   f"sprites/{pose}/g{group}/b{box}")

    def test_boxes(self):
        """Every side of a box can be moved on its own, and nothing else changes."""
        rng = random.Random(SEED)
        for character in SOME:
            old = values(self.fighter(character))
            seen, edits, wanted = set(), {}, {}
            for key, path in rng.sample(list(self.boxes(character)), 40):
                if path in seen or len(seen) == 8:
                    continue
                seen.add(path)
                known = self.present(character, *(f"{key}.{side}" for side in ("top", "bottom", "left", "right")))
                for side in ("top", "bottom", "left", "right"):
                    now, sign = old[f"{path}/{side}"], -1 if side in ("top", "bottom") else 1
                    self.assertEqual(known[f"{key}.{side}"], now * sign, key)  # up is positive
                    out_by = rng.randrange(1, 60) * (-1 if side in ("top", "left") else 1)
                    edits[f"{key}.{side}"], wanted[f"{path}/{side}"] = (now + out_by) * sign, now + out_by
            out, found = self.make(character, edits)
            self.assertIsNone(found["problem"], character)
            new = values(self.built(out, character))
            self.assertEqual({path: new[path] for path in different(old, new)}, wanted, character)

    def test_box_rules(self):
        key, path = next(item for item in self.boxes("filia") if "attack" in item[0])
        box = self.present("filia", f"{key}.left", f"{key}.right", key + ".middle", key[:-1] + "99.left", key[:-1] + "0.left")
        left, right = box[f"{key}.left"], box[f"{key}.right"]
        self.assertEqual(list(box.values())[2:], [None] * 3)
        # A box without a size never touches anything.
        self.assertIsNotNone(self.make("filia", {f"{key}.left": right})[1]["problem"])
        self.assertIsNotNone(self.make("filia", {f"{key}.left": right + 10})[1]["problem"])
        # Moving it as a whole is fine, also past where its other side was.
        far = right - left + 5
        self.assertIsNone(self.make("filia", {f"{key}.left": left + far, f"{key}.right": right + far})[1]["problem"])
        # The same side clashes, another side of it does not.
        folder = self.folder / "boxes"
        shutil.copytree(self.patches, folder)
        shutil.copy(self.make("filia", {f"{key}.right": right + 20}, name="longer")[0], folder)
        self.assertIn("longer", self.make("filia", {f"{key}.right": right + 30}, name="longest", patches=folder)[1]["clash"])
        self.assertNotIn("longer", self.make("filia", {f"{key}.left": left - 3}, name="back", patches=folder)[1]["clash"])

    def write_archive(self, path, character, data):
        head = b""
        for part in (b"Reverge Package File", b"1.1"):
            head += struct.pack(">Q", len(part)) + part
        name = f"characters/{character}.foit".encode()
        head += struct.pack(">QQ", 1, len(name)) + name + struct.pack(">QI", len(data), 1)
        path.write_bytes(struct.pack(">I", len(head) + 4) + head + data)

    def test_timing(self):
        """Startup, active and recovery change only lengths, and add up to what was asked."""
        rng = random.Random(SEED)
        done = 0
        for character in SOME:
            fighter = self.fighter(character)
            rows = [line.split("\t") for line in self.run_cli("moves", self.data01, self.patches, character, "-").splitlines()]
            rows = [(name, dict(startup=int(a), active=int(b), recovery=int(c))) for name, hit, a, b, c, _ in rows
                    if hit == "1" and int(a) > 4 and int(c) > 4]
            for name, phases in rng.sample(rows, 4):
                for phase, change in (("startup", 7), ("recovery", -2)):
                    key = f"{name}:{phase}"
                    out, found = self.make(character, {key: phases[phase] + change})
                    if found["problem"]:
                        continue  # every pose of it is already at one tick, or has several versions
                    old, new = values(fighter), values(self.built(out, character))
                    changed = different(old, new)
                    self.assertTrue(changed and all(path.startswith(name + "/f") and path.endswith("/ticks") for path in changed), changed)
                    self.assertEqual(sum(new[path] - old.get(path, 1) for path in changed), change, key)
                    done += 1
        self.assertGreater(done, 3 * len(SOME))

    def test_every_version(self):
        """The patch works on every combination of the larger patches that it does not conflict with."""
        out, found = self.make("blackdahlia", {"s.HP:recovery": 40, "vars/64": 15000})
        parts = read_patch(out)["fighters"]["blackdahlia"][1]
        self.assertEqual((found["problem"], found["clash"]), (None, {}))
        crcs = {zlib.crc32(self.fighter("blackdahlia").data)}
        for path in self.patches.glob("blackdahlia.*.patch"):
            crcs |= set(read_patch(path)["fighters"]["blackdahlia"][0].values())
        self.assertEqual(set(parts), crcs)
        self.assertGreater(len(crcs), 4)

    def test_conflicts(self):
        paths = {path.split("/hit")[0]: path for path, _ in self.hits("annie") if path.startswith(("c.HP/", "c.LP/", "c.WP/"))}
        hp = next(path for path in paths.values() if path.startswith("c.HP/"))
        lp = next(path for path in paths.values() if path.startswith(("c.LP/", "c.WP/")))
        _, found = self.make("annie", {f"{hp}:damage": 1300})
        self.assertEqual(found["clash"], {"chp-damage": f"Both change {hp}:damage."})
        out, found = self.make("annie", {f"{lp}:damage": 333})
        self.assertIn("clp-damage-hurtbox", found["clash"])
        self.assertIn("clp-damage-hurtbox", read_patch(out)["clashes"])
        # Another value of the same hit goes together with it.
        _, found = self.make("annie", {f"{hp}:hitstop": 30})
        self.assertNotIn("chp-damage", found["clash"])
        self.assertTrue(found["note"])
        # A patch that adds a second copy of the hit, whose own numbers would win.
        jhk = next(path for path, _ in self.hits("filia") if path.startswith("j.RH/"))
        _, found = self.make("filia", {f"{jhk}:height": 2})
        self.assertEqual(found["clash"], {"jhk-overhead": f"Both change {jhk}:height."})
        # Two patches from the maker, and the one being edited does not conflict with itself.
        folder = self.folder / "two"
        shutil.copytree(self.patches, folder)
        first, _ = self.make("filia", {"s.Fierce:startup": 30}, name="slow")
        shutil.copy(first, folder)
        _, found = self.make("filia", {"s.Fierce:startup": 25}, name="fast", patches=folder)
        self.assertEqual(list(found["clash"]), ["slow"])
        _, found = self.make("filia", {"s.Fierce:startup": 25}, name="slow", patches=folder)
        self.assertEqual(found["clash"], {})

    def test_copies_stay_small(self):
        """A copy of a patch with many versions repeats itself, and the file must not."""
        for start in ("star-bar", "-"):
            out, found = self.make("annie", {"vars/64": 9999}, start=start, name="small")
            self.assertIsNone(found["problem"])
            data = out.read_bytes()
            packed = data[16 + struct.unpack_from("<I", data, 12)[0]:]
            self.assertLess(len(packed), len(export_mod.squeeze(export_mod.expand(packed))) * 1.05 + 20)

    def test_tags(self):
        """Typed tags end up in the file, and known ones keep their spelling."""
        accent = "o" if os.name == "nt" else "ö"  # Windows does not hand a program its words as UTF-8
        for typed, tags in ((" , ", "Default"), ("rework,  My tag ,EXTRA BUFF, my TAG", "Default|Rework|My tag|Extra buff"),
                            (f"Gr{accent}{accent}t 1,a_b-c," + accent * 20, f"Default|Gr{accent}{accent}t 1|a_b-c|" + accent * 20)):
            path, found = self.make("filia", {"vars/64": 15000, "tags": typed}, name="tagged")
            self.assertIsNone(found["problem"], typed)
            self.assertEqual(read_patch(path)["tags"], tags)
            self.assertEqual(self.run_cli("tags", path), ", ".join(tags.split("|")[1:]))
        for typed in ("x" * 21, "a|b", "-a", "50%", "Custom,OPTIONAL"):
            path, found = self.make("filia", {"vars/64": 15000, "tags": typed}, name="refused")
            self.assertTrue(found["problem"], typed)
            self.assertFalse(path.exists())

    @unittest.skipUnless(LUA, "needs Lua 5.4")
    def test_star_bar_shows_for_copies(self):
        """The meter is drawn for Star Bar and for a copy of it, and for nothing else."""
        script = (ROOT / "mod/star_bar.lua").read_text()
        start = script.index("-- A patch made from annie.star-bar")
        rules = script[start:script.index("local function apply()")]
        game = self.folder / "bar"
        patches = game / "mods/SkugMoves/patches"
        patches.mkdir(parents=True)
        shutil.copy(self.make("annie", {"vars/64": 9999}, start="star-bar", name="my-bar")[0], patches)
        shutil.copy(self.make("annie", {"vars/64": 9999}, name="health")[0], patches)
        (game / "rules.lua").write_text(SHIM + "CCLib = { work_dir = arg[1] }\n" + rules + "print(not turnedOff())\n")
        for on, shown in (("annie.star-bar", True), ("annie.my-bar", True), ("annie.health", False), ("annie.gone", False)):
            (game / "mods/SkugMoves/settings.txt").write_text("everything = on\r\n" + "".join(
                f"{key} = {'on' if key == on else 'off'}\r\n" for key in ("annie.star-bar", "annie.my-bar", "annie.health", "annie.gone")))
            done = subprocess.run([LUA, str(game / "rules.lua"), str(game)], capture_output=True, text=True)
            self.assertEqual((done.stdout.strip(), done.stderr), (str(shown).lower(), ""), on)

    def test_every_patch_can_be_a_start(self):
        """Numbers inside every installed patch can be changed, on top of it or in a copy of it."""
        rng = random.Random(SEED)
        for path in sorted(self.patches.glob("*.patch")):
            patch = read_patch(path)
            if path.name.startswith("system.") or path.name.split(".")[0] not in SOME:
                continue
            character, = patch["fighters"]
            rows = [line.split("\t") for line in self.run_cli("moves", self.data01, self.patches, character, patch["name"]).splitlines()]
            timed = [name for name, _, a, _, _, _ in rows if int(a) > 3]
            edits = {"vars/64": 15555}
            name = rng.choice(timed)
            now = self.present(character, f"{name}:startup", start=patch["name"])[f"{name}:startup"]
            edits[f"{name}:startup"] = int(now) + 3
            with self.subTest(patch=path.name, edits=edits):
                out, found = self.make(character, edits, start=patch["name"])
                if found["problem"]:
                    out, found = self.make(character, {"vars/64": 15555}, start=patch["name"])
                self.assertIsNone(found["problem"])
                made = read_patch(out)
                if patch["large"]:
                    self.assertIn(patch["name"], made["needs"])
                else:
                    self.assertIn(patch["name"], made["clashes"])
                    self.assertEqual({k: v for k, v in made["needs"].items()}, patch["needs"])
                    self.assertEqual(made["script"], patch["script"])
                    self.assertLessEqual(set(patch["clashes"]), set(made["clashes"]))
                    # It still combines with every patch the original one goes with, and gives the same fighter plus the edits.
                    stock = self.fighter(character).data
                    crc = zlib.crc32(stock)
                    if crc not in patch["fighters"][character][1]:
                        continue
                    others = []
                    for other in self.patches.glob("*.patch"):
                        it = read_patch(other)
                        part = it["fighters"].get(character, ({}, {}))[1].get(crc)
                        if part and it["name"] not in made["clashes"] and patch["name"] not in it["clashes"] \
                                and not any(it["name"] in o[1] or o[0] in it["clashes"] for o in others):
                            others.append((it["name"], it["clashes"], part))
                    parts = [part for _, _, part in others]
                    before = patch_edits.combine(stock, [patch["fighters"][character][1][crc], *parts])
                    after = patch_edits.combine(stock, [made["fighters"][character][1][crc], *parts])
                    self.assertIsNotNone(before)
                    self.assertIsNotNone(after)
                    changed = different(values(foit.Foit(before)), values(foit.Foit(after)))
                    self.assertTrue(all(p == "vars/64" or p.startswith(name + "/f") and p.endswith("/ticks") for p in changed), changed)

    @unittest.skipUnless(LUA, "set LUA")
    def test_through_the_mod(self):
        """The mod installs the files like its own, beside its default patches, and refuses a conflict."""
        from test_export_mod import HARNESS, archive, read_archive
        root = self.folder / "game"
        for folder in ("data01", "data02"):
            (root / folder).mkdir(parents=True)
        shutil.copytree(self.mod, root / "mods")
        installed = root / "mods" / self.name
        (installed / "PatchWindow.exe").unlink()
        stock = {f"characters/{c}.foit": self.fighter(c).data for c in ("annie", "blackdahlia", "filia", "umbrella")}
        for folder in ("data01", "data02"):
            (root / folder / "characters-foits.gfs").write_bytes(archive(stock))
        (root / "harness.lua").write_text(SHIM + HARNESS.replace("TestMod", self.name).replace("\\\\", "/"))

        def launch():
            folder = installed / "patches"
            listing = sorted(p.name for p in folder.iterdir() if p.is_file() and p.name != ".list")
            (folder / ".list").write_text("".join(name + "\n" for name in listing), encoding="utf-8")
            done = subprocess.run([LUA, str(root / "harness.lua"), str(root)], capture_output=True, text=True)
            self.assertEqual(done.returncode, 0, done.stderr)
            return (installed / "log.txt").read_text(), read_archive(root / "data02/characters-foits.gfs")

        _, plain = launch()
        jab = next(path for path, _ in self.hits("filia") if path.startswith("s.Jab/"))
        level = {"vars/64": 16000}
        dahlia, _ = self.make("blackdahlia", level, start="level-3", name="tougher-level-3")
        filia, _ = self.make("filia", {f"{jab}:damage": 777, f"{jab}:hitstun.gnd": 40, "s.Jab:startup": 9}, name="big-jab")
        for path in (dahlia, filia):
            shutil.copy(path, installed / "patches")
        log, after = launch()
        self.assertIn("big-jab", log)
        self.assertIn("tougher-level-3", log)
        for name in stock:
            if "filia" not in name and "blackdahlia" not in name:
                self.assertEqual(plain[name], after[name], name)
        old, new = (values(foit.Foit(files["characters/filia.foit"])) for files in (plain, after))
        changed = different(old, new)
        self.assertEqual(new[f"{jab}/damage"], 777)
        self.assertTrue(changed and all(path.startswith("s.Jab/") for path in changed), changed)
        old, new = (values(foit.Foit(files["characters/blackdahlia.foit"])) for files in (plain, after))
        self.assertEqual((different(old, new), new["vars/64"]), ({"vars/64"}, 16000))
        # Without its prerequisite the change of level 3 stays out.
        settings = (installed / "settings.txt").read_text()
        (installed / "settings.txt").write_text(settings.replace("blackdahlia.level-3 = on", "blackdahlia.level-3 = off"))
        log, after = launch()
        self.assertIn("tougher-level-3 stays off because it needs blackdahlia.level-3", log)
        # A second patch for the same jab, made without knowing the first, is caught at launch.
        other, found = self.make("filia", {f"{jab}:damage": 500}, name="other-jab")
        self.assertEqual(found["clash"], {})
        shutil.copy(other, installed / "patches")
        log, _ = launch()
        self.assertRegex(log, "big-jab and other-jab change the same place|other-jab and big-jab change the same place|stays off because")


if __name__ == "__main__":
    unittest.main()
