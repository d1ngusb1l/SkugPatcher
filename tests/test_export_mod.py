"""Offline tests for the native mod, using made-up characters.

    py -3 tests/test_export_mod.py

The Lua tests need Windows (or Wine) and a Lua 5.4 interpreter (set LUA to its path) or lupa.
They run the real mod script against a stand-in for the loader's CCLib functions, and
tests that need the window put a stand-in for it in the harness.
"""

import json
import os
from pathlib import Path
import random
import re
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile
import zlib

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "patcher"))

import character_builds  # noqa: E402
import export_mod  # noqa: E402
import patch_edits  # noqa: E402

LUA = os.environ.get("LUA")
READER = export_mod.default_reader()
try:
    from lupa import lua54
except ImportError:
    lua54 = None

# Replaces assets the way the loader does: drop the old entry, append the new.
HARNESS = r'''
local root = arg[1]
local pending = {}
CCLib = { work_dir = root, data01_dir = root .. "\\data01", data02_dir = root .. "\\data02" }
function CCLib.gfsAddFile(archive, name, path)
    pending[archive] = pending[archive] or {}
    table.insert(pending[archive], { name = name, path = path })
    return true
end
local function commit(archive, pending)
    local path = CCLib.data02_dir .. "\\" .. archive .. ".gfs"
    assert(not io.open(path .. ".tmp"), "leftover temporary file")
    local f = assert(io.open(path, "rb")); local all = f:read("a"); f:close()
    local offset, at = string.unpack(">I4", all)
    local a, b, count
    a, b, count, at = string.unpack(">s8s8I8", all, at)
    local keep = {}
    for _ = 1, count do
        local name, size
        name, size, _, at = string.unpack(">s8I8I4", all, at)
        local data = all:sub(offset + 1, offset + size); offset = offset + size
        local replaced = false
        for _, p in ipairs(pending) do replaced = replaced or p.name == name end
        if not replaced then keep[#keep + 1] = { name, data } end
    end
    for _, p in ipairs(pending) do
        local g = assert(io.open(p.path, "rb")); keep[#keep + 1] = { p.name, g:read("a") }; g:close()
    end
    local head, body = string.pack(">s8s8I8", a, b, #keep), {}
    for _, e in ipairs(keep) do head = head .. string.pack(">s8I8I4", e[1], #e[2], 1); body[#body + 1] = e[2] end
    f = assert(io.open(path, "wb")); f:write(string.pack(">I4", #head + 4), head, table.concat(body)); f:close()
end
function CCLib.gfsCommitChanges()
    if arg[2] == "broken" then pending = {} return true end
    for archive, files in pairs(pending) do
        if arg[2] == "broken sounds" and archive ~= "characters-foits" then error("disk is full") end
        commit(archive, files)
    end
    pending = {}
    return true
end
-- answers.txt holds what the player does in each window that opens, separated by blank lines.
local answers, execute = {}, os.execute
local file = io.open(root .. "\\answers.txt")
if file then
    for block in (file:read("a") .. "\n\n"):gmatch("(.-)\n\n") do answers[#answers + 1] = block end
    file:close()
end
local shown = 0
function os.execute(command)
    assert(command:find('^"".-PatchWindow.exe" ".-TestMod""$'), command)
    shown = shown + 1
    local rows = assert(io.open(root .. "\\mods\\TestMod\\window.txt", "rb")):read("a")
    local seen = assert(io.open(root .. "\\shown" .. shown .. ".txt", "wb")); seen:write(rows); seen:close()
    if answers[shown] and answers[shown] ~= "" then
        local out = assert(io.open(root .. "\\mods\\TestMod\\choices.txt", "wb"))
        out:write("answer\n", answers[shown], "\n"); out:close()
    end
end
-- Stands in for GameStart.dll, which ends the whole game.
function package.loadlib(path, name)
    if name == "quit" then return function() assert(io.open(root .. "\\quit.txt", "wb")):close() end end
end
os.exit = function() end
dofile(root .. "\\mods\\TestMod.lua")
Mod.init()
'''


def archive(assets):
    head = b""
    for text in (b"Reverge Package File", b"1.1"):
        head += struct.pack(">Q", len(text)) + text
    head += struct.pack(">Q", len(assets))
    for name, data in assets.items():
        head += struct.pack(">Q", len(name)) + name.encode() + struct.pack(">QI", len(data), 1)
    return struct.pack(">I", len(head) + 4) + head + b"".join(assets.values())


def read_archive(path):
    data = path.read_bytes()
    offset, at = struct.unpack_from(">I", data)[0], 4
    for _ in range(2):
        at += 8 + struct.unpack_from(">Q", data, at)[0]
    count = struct.unpack_from(">Q", data, at)[0]
    at += 8
    assets = {}
    for _ in range(count):
        size = struct.unpack_from(">Q", data, at)[0]
        name = data[at + 8:at + 8 + size].decode()
        at += 8 + size
        length = struct.unpack_from(">Q", data, at)[0]
        at += 12
        assets[name] = data[offset:offset + length]
        offset += length
    return assets


class DeltaTest(unittest.TestCase):
    def test_round_trip(self):
        rng = random.Random(1)
        for _ in range(60):
            old = bytes(rng.randrange(6) for _ in range(rng.randrange(0, 9000)))
            new = bytearray(old)
            for _ in range(rng.randrange(6)):
                at = rng.randrange(len(new) + 1)
                new[at:at + rng.randrange(40)] = bytes(rng.randrange(256) for _ in range(rng.randrange(60)))
            self.assertEqual(character_builds.apply_delta(old, character_builds.make_delta(old, bytes(new))), bytes(new))

    def test_squeeze(self):
        rng = random.Random(6)
        block = rng.randbytes(700)
        for data in (b"", b"x", b"ab" * 900, block * 3, block + rng.randbytes(40000) + block, b"0123456789ab" * 2):
            self.assertEqual(export_mod.expand(export_mod.squeeze(data)), data)
        self.assertLess(len(export_mod.squeeze(block + rng.randbytes(40000) + block)), 40720)

    def test_small_change_is_small(self):
        old = random.Random(2).randbytes(50000)
        self.assertLess(len(character_builds.make_delta(old, old[:777] + b"xy" + old[779:30000] + b"new" + old[30000:])), 100)


class PackageTest(unittest.TestCase):
    def test_needs_limit_the_combinations(self):
        changes = [{"name": "a"}, {"name": "b", "needs": [{"with": "a", "reason": "r"}]},
                   {"name": "c", "needs": [{"with": "b", "reason": "r"}]}]
        self.assertEqual(character_builds.allowed_masks(changes), [1, 3, 7])
        large = [{**change, "base": True} for change in changes] + [{"name": "d", "base": True}, {"name": "e"}]
        below = character_builds.combinations(large)
        self.assertEqual(below[("a", "b")], ("a",))
        self.assertEqual(below[("a", "b", "d")], ("a", "b"))
        self.assertEqual((below[("d",)], len(below)), ((), 8))

    def test_system_scripts(self):
        system = export_mod.load_package(ROOT / "packages/skugmoves.json")["system"]
        self.assertEqual(export_mod.system_scripts(system), [("undizzy_drain.lua", "SkugMovesSystem"),
                                                             ("undizzy_display.lua", "SkugUndizzyDisplay"),
                                                             ("reverse_directions.lua", "SkugReverseDirections"),
                                                             ("shadow_rotation.lua", "SkugShadowRotation"),
                                                             ("star_bar.lua", "SkugStarBar")])
        readme = (ROOT / "mod/README.txt").read_text(encoding="utf-8")
        for script, name in export_mod.system_scripts(system):
            self.assertIn(f'ModName = "{name}"', (ROOT / "mod" / script).read_text(encoding="utf-8"))
            self.assertIn(f"mods\\{name}.lua", readme[readme.index("REMOVE"):])
        self.assertEqual(export_mod.system_scripts({}), [])

    def test_a_scripts_switch_is_the_one_it_reads(self):
        package = export_mod.load_package(ROOT / "packages/skugmoves.json")
        for script in package["system"]["luaMods"]:
            text = (ROOT / "mod" / script["file"]).read_text(encoding="utf-8")
            if script.get("switch"):
                self.assertIn(script["switch"], text)
                self.assertIn(f'mods\\\\{package["name"]}\\\\settings.txt', text)
        self.assertIn("annie.star-bar", (ROOT / "mod/star_bar.lua").read_text(encoding="utf-8"))

    def test_clashing_changes_are_checked_in_separate_sets(self):
        changes = [{"name": "big", "base": True}, {"name": "a"}, {"name": "b"},
                   {"name": "c", "clashes": [{"with": "a", "reason": "r"}]},
                   {"name": "d", "clashes": [{"with": "big", "reason": "r"}]}]
        self.assertEqual(character_builds.full_sets(changes, []), [["a", "b", "d"], ["b", "c", "d"]])
        self.assertEqual(character_builds.full_sets(changes, ["big"]), [["a", "b"], ["b", "c"]])

    def test_tags_and_former_names_are_checked(self):
        package = json.loads((ROOT / "packages/skugmoves.json").read_text(encoding="utf-8"))
        change = package["characters"]["annie"][0]
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "package.json"
            for key, value in (("tags", ["Default"]), ("tags", ["a|b"]), ("tags", ["x" * 21]), ("was", ["star-bar"])):
                path.write_text(json.dumps({**package, "characters": {"annie": [
                    {**change, key: value}, *package["characters"]["annie"][1:]]}}))
                with self.assertRaises(ValueError):
                    export_mod.load_package(path)

    def test_system_script_names_are_checked(self):
        package = json.loads((ROOT / "packages/skugmoves.json").read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "package.json"
            for name in ("../x", "", "SkugMovesSystem", "skugmoves"):
                package["system"]["luaMods"] = [{"file": "undizzy_drain.lua", "name": "SkugMovesSystem"},
                                                {"file": "reverse_directions.lua", "name": name}]
                path.write_text(json.dumps(package), encoding="utf-8")
                with self.assertRaises(ValueError):
                    export_mod.load_package(path)

    def test_shipped_package(self):
        package = export_mod.load_package(ROOT / "packages/skugmoves.json")
        presets = {(character, change["preset"]) for character, changes in package["characters"].items()
                   for change in changes}
        found = {(path.parent.name, path.name.removesuffix(".preset.json"))
                 for path in (ROOT / "presets").glob("*/*.preset.json")}
        presets.update(("system", change["preset"]) for change in package["system"]["changes"])
        for path in (ROOT / "library").glob("*/package.json"):
            presets.update((character, change["preset"]) for character, changes in json.loads(path.read_text(encoding="utf-8"))["changes"].items()
                           for change in changes if "preset" in change)
        # Keep the inventory exact, including changes pending a separate release.
        self.assertEqual(found - presets, {
            ("blackdahlia", "lvl3-stitched-super"),
        })
        self.assertEqual(presets - found, set())
        jet, = [change for change in package["characters"]["bigband"] if change["preset"] == "jet-super"]
        self.assertEqual(jet["sounds"], ["jet-lines"])
        air, = [c for c in package["characters"]["bigband"] if c["name"] == "jet-super-air"]
        self.assertEqual([need["with"] for need in air["needs"]], ["jet-super"])
        # Off unless chosen: patches that were separate, and the other version of a change.
        self.assertEqual({(character, change["name"]) for character, changes in package["characters"].items()
                          for change in changes if not change.get("default", True)},
                         {("annie", "beam-aim"), ("annie", "beam-steering"), ("annie", "divekick"), ("annie", "star-bar"),
                          ("bigband", "jet-super-air"), ("blackdahlia", "assist-c4"),
                          ("cerebella", "lockload-l-reflector-buff"),
                          ("blackdahlia", "barrel-oil-slide"), ("blackdahlia", "barrel-repeat-damage"), ("eliza", "summon-ips"),
                          ("msfortune", "full-cat-scratch-assists"), ("painwheel", "stored-hatred"),
                          ("umbrella", "slurp-armor"),
                          *(("peacock", name) for name in (
                              "argus-damage", "bang-m-blockstun", "bang-m-hitbox", "bang-m-hurtbox", "bang-m-pull", "bang-m-recovery",
                              "chk-blockstun", "george-fuse", "george-l-blockstun", "lenny-chip", "lenny-counter-hit", "lenny-damage",
                              "lenny-meter", "lenny-push", "lenny-startup", "projectile-meter", "shadow-trade")),
                          ("msfortune", "jlk-rework"),
                          *(("fukua", name) for name in (
                              "dash-speed", "l-shadow-knockdown", "m-shadow-range", "h-shadow-startup", "shadow-first-hit-scaling",
                              "air-throw-bounce", "l-drill-blockstun", "drill-super-invincible", "5hp-blockstun"))})
        tagged = lambda tag: {f"{character}.{change['name']}" for character, changes in package["characters"].items()
                              for change in changes if tag in export_mod.tags_of(change)}
        self.assertEqual(tagged("Rework"), {"annie.star-bar"} | {
            f"umbrella.{change['name']}" for change in package["characters"]["umbrella"] if change["name"] != "slurp-armor"})
        self.assertEqual({key for key in tagged("Default") if key.startswith("annie.")} - tagged("Reversion"),
                         {"annie.meteor-strike-freeze", "annie.free-star-cancel"})
        # Every switch of the first version 14 is still there or passed on.
        now = {f"{character}.{name}" for character, changes in package["characters"].items()
               for change in changes for name in (change["name"], *change.get("was", ()))}
        self.assertLessEqual({"umbrella.rebalance-pass", "annie.patch-reverts", "robofortune.patch-reverts",
                              "fukua.drill-kiss-hits", "beowulf.chair-flight", "filia.air-options"}, now)
        for character, changes in package["characters"].items():
            on = {change["name"] for change in changes if change.get("default", True)}
            self.assertFalse(on & character_builds.excluded(changes, on), character)
            for change in changes:
                self.assertTrue(change["label"] and change["title"])
                for other in [*change.get("clashes", ()), *change.get("needs", ())]:
                    self.assertTrue(other["reason"])
            # Nothing that is on out of the box lacks what it needs.
            for change in changes:
                if change["name"] in on:
                    self.assertLessEqual({need["with"] for need in change.get("needs", ())}, on)


class EditsTest(unittest.TestCase):
    """Changes that only meet in shared numbers combine into what a real build gives."""

    def make(self, old, names):
        """A file with its size at 0 and the length of its middle part at 8."""
        middle, blocks = bytearray(old[16:]), {"a": (900, b"new block of a"), "b": (300, b"b" * 40), "c": (2000, b"cc")}
        for name in sorted(names, key=lambda name: -blocks[name][0]):
            at, data = blocks[name]
            middle[at:at] = data
        size = len(middle) + 16
        return struct.pack("<IIII", size, 7, size - 16, 7) + middle

    def test_all_selections(self):
        old = struct.pack("<IIII", 5016, 7, 5000, 7) + random.Random(5).randbytes(5000)
        listed = {name: patch_edits.edits(old, self.make(old, name)) for name in "abc"}
        places = patch_edits.shared_numbers(listed.values())
        self.assertEqual(places, [0, 8])
        parts = {name: patch_edits.split(old, edits, places) for name, edits in listed.items()}
        for names in ("", "a", "b", "c", "ab", "ac", "bc", "abc"):
            self.assertEqual(patch_edits.combine(old, [parts[name] for name in names]), self.make(old, names), names)

    def test_the_change_with_a_wrong_number_is_found(self):
        old = bytes(range(200))
        changes = [patch_edits.split(old, [edit], []) for edit in ((20, 20, b"longer"), (60, 64, b"1234"), (90, 91, b"zz"))]
        made = patch_edits.combine(old, changes)
        self.assertEqual(patch_edits.owners(old, changes, made), set())
        wrong = made.replace(b"1234", b"1239")
        self.assertEqual(patch_edits.owners(old, changes, wrong), {1})
        self.assertEqual(patch_edits.owners(old, changes, made + b"x"), {0, 1, 2})

    def test_the_same_place_twice_does_not_combine(self):
        old = bytes(range(200))
        first, second = (patch_edits.split(old, [(50, 60, data)], []) for data in (b"x" * 10, b"y" * 12))
        self.assertIsNone(patch_edits.combine(old, [first, second]))


class ModFixture(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.mod = self.root / "mods/TestMod"
        self.mod.mkdir(parents=True)
        rng = random.Random(3)
        self.places = [100, 4100, 8100, 12100]
        self.stock = {f"characters/{name}.foit": rng.randbytes(20000) for name in ("ann", "bob", "other")}
        self.stock = {name: struct.pack("<I", len(data)) + data[4:] for name, data in self.stock.items()}
        for name in ("data01", "data02"):
            (self.root / name).mkdir()
            (self.root / name / "characters-foits.gfs").write_bytes(archive(self.stock))
        (self.root / "harness.lua").write_text(HARNESS)
        self.package = {"name": "TestMod", "modVersion": 1, "author": "a", "description": "d", "characters": {
            "ann": [{"name": "one", "title": "1", "base": True}, 
                     {"name": "two", "title": "2", "needs": [{"with": "one", "reason": "The stock move is in the way.", "stock": True}]},
                    {"name": "three", "title": "3"},
                    {"name": "extra", "title": "x", "default": False,
                     "clashes": [{"with": "three", "reason": "Both are the same move."}]}],
            "bob": [{"name": "fast", "title": "f"}]}}
        self.install()
        self.settings()

    def built(self, character, mask, release=""):
        """The bits stand for the character's changes. The first four bytes hold the size, which most of them move."""
        data = bytearray(self.stock[f"characters/{character}.foit"])
        for bit in reversed(range(4)):
            if mask >> bit & 1:
                data[self.places[bit]:self.places[bit] + 4] = f"<{bit}{release}added>".encode()
        return struct.pack("<I", len(data)) + bytes(data[4:])

    def bases(self, character, changes, release=""):
        bits = {change["name"]: 1 << index for index, change in enumerate(changes)}
        return {names: character_builds.split_changes(
            lambda names: self.built(character, sum(bits[name] for name in names), release), changes, list(names), list(below), character)
            for names, below in character_builds.combinations(changes).items()}

    def files(self, release=""):
        return export_mod.patch_files(self.package, {character: self.bases(character, changes, release)
                                                     for character, changes in self.package["characters"].items()})

    def install(self, release="", without=("ann.extra",)):
        """The mod without the patch files that a test adds later."""
        source = (ROOT / "mod/native_mod.lua").read_text(encoding="utf-8")
        files = self.files(release)
        package = {**self.package, "characters": {character: [change for change in changes if f"{character}.{change['name']}" not in without]
                                                  for character, changes in self.package["characters"].items()}}
        stock = {character: zlib.crc32(self.stock[f"characters/{character}.foit"]) for character in package["characters"]}
        (self.root / "mods/TestMod.lua").write_text(export_mod.fill(source, package, stock), encoding="utf-8")
        (self.mod / "patches").mkdir(exist_ok=True)
        for name, data in files.items():
            if name.removesuffix(".patch") not in without:
                (self.mod / "patches" / name).write_bytes(data)

    def add_patch(self, release=""):
        """Drop the patch file for ann.extra into the installed mod."""
        (self.mod / "patches/ann.extra.patch").write_bytes(self.files(release)["ann.extra.patch"])

    def settings(self, window="off", **changes):
        """Every switch on except the ones given; the window stays closed unless asked for."""
        values = {f"{character}.{change['name']}": "on" for character, listed in self.package["characters"].items()
                  for change in listed if change["name"] != "extra"}
        values.update({key.replace("_", "."): value for key, value in changes.items()})
        (self.mod / "settings.txt").write_text(
            "".join(f"{key} = {value}\n" for key, value in {"window": window, "everything": "on", **values}.items()))

    def saved(self):
        lines = (self.mod / "settings.txt").read_text().splitlines()
        return dict(line.split(" = ") for line in lines if " = " in line and not line.startswith("#"))

    def play(self, *answers, extra=()):
        """Launch with the window. Each answer is what one window leaves behind; None shows nothing at all.
        Closing a window has to end the game and leave its files alone."""
        before = (self.root / "data02/characters-foits.gfs").read_bytes()
        for old in self.root.glob("shown*.txt"):
            old.unlink()
        (self.mod / "PatchWindow.exe").write_bytes(b"")
        (self.root / "answers.txt").write_text("\n\n".join(
            "" if answer is None else "closed" if answer == "closed" else
            "\n".join(f"{key.replace('_', '.')}={value}" for key, value in answer.items()) + "\ndone" for answer in answers))
        log = self.launch(*extra)
        (self.root / "answers.txt").unlink()
        self.assertEqual(len(list(self.root.glob("shown*.txt"))), len(answers))
        self.assertFalse((self.mod / "choices.txt").exists())
        closed = "closed" in answers
        self.assertEqual((self.root / "quit.txt").exists(), closed)
        self.assertEqual("the game was not started" in log, closed)
        if closed:
            (self.root / "quit.txt").unlink()
            self.assertEqual((self.root / "data02/characters-foits.gfs").read_bytes(), before)
        return log

    def shown(self, number=1):
        """The rows of one window: {key: cells}."""
        rows = [line.split("\t") for line in (self.root / f"shown{number}.txt").read_text(encoding="utf-8").splitlines()]
        return {row[1] if row[0] in ("group", "item") else row[0]: row for row in rows}

    def launch(self, *extra):
        before = (self.root / "data01/characters-foits.gfs").read_bytes()
        if LUA:
            subprocess.run([LUA, str(self.root / "harness.lua"), str(self.root), *extra], check=True, capture_output=True)
        else:
            lua = lua54.LuaRuntime()
            lua.globals().arg = lua.table_from([str(self.root), *extra])
            lua.execute("print = function() end")
            lua.execute(HARNESS)
        self.assertEqual((self.root / "data01/characters-foits.gfs").read_bytes(), before)
        self.assertEqual(list(self.mod.glob("*.tmp")), [])
        return (self.mod / "log.txt").read_text()

    def live(self):
        return read_archive(self.root / "data02/characters-foits.gfs")

    def check(self, ann, bob, release=""):
        """Expected combination per character; None means not checked."""
        live = self.live()
        self.assertEqual(live["characters/other.foit"], self.stock["characters/other.foit"])
        for name, mask in (("ann", ann), ("bob", bob)):
            if mask is not None:
                self.assertEqual(live[f"characters/{name}.foit"], self.built(name, mask, release), name)

    def edit_live(self, name, data):
        assets = self.live()
        assets[f"characters/{name}.foit"] = data
        (self.root / "data02/characters-foits.gfs").write_bytes(archive(assets))


@unittest.skipUnless(LUA or lua54, "requires Lua 5.4 or lupa")
class ModTest(ModFixture):
    def test_switching(self):
        for changes, ann, bob in (({}, 7, 1), ({}, 7, 1), ({"ann_three": "off"}, 3, 1),
                                  ({"ann_two": "off", "bob_fast": "off"}, 5, 0),
                                  ({"everything": "off"}, 0, 0), ({}, 7, 1)):
            self.settings(**changes)
            self.launch()
            self.check(ann, bob)

    def test_missing_requirement_turns_the_change_off(self):
        self.settings(ann_one="off")
        self.assertIn("Conflict: ann.two stays off because it needs ann.one. The stock move is in the way.", self.launch())
        self.check(4, 1)

    def test_unclear_settings_leave_that_character(self):
        self.launch()
        self.settings(ann_one="maybe", bob_fast="off")
        self.assertIn("unclear", self.launch())
        self.check(7, 0)
        path = self.mod / "settings.txt"
        self.settings(ann_three="off")
        path.write_text(path.read_text().replace("ann.one = on", "ann.one on"))
        self.assertIn("unclear", self.launch())
        self.check(7, 1)

    def test_a_missing_line_uses_the_default_and_is_added(self):
        path = self.mod / "settings.txt"
        self.settings(bob_fast="off")
        path.write_text(path.read_text().replace("ann.one = on\n", ""))
        self.launch()
        self.check(7, 0)
        self.assertEqual((self.saved()["ann.one"], self.saved()["bob.fast"]), ("on", "off"))
        path.unlink()
        (self.mod / "PatchWindow.exe").unlink(missing_ok=True)
        self.launch()
        self.check(7, 1)
        self.assertEqual((self.saved()["ann.one"], self.saved()["window"]), ("on", "on"))

    def test_settings_of_the_one_switch_versions(self):
        self.settings()
        (self.mod / "settings.txt").write_text("everything = on\nann.all-changes = off\nbob.all-changes = on\nwindow = off\n")
        self.launch()
        self.check(0, 1)
        self.assertEqual((self.saved()["ann.one"], self.saved()["bob.fast"]), ("off", "on"))

    def test_a_split_switch_passes_its_setting_on(self):
        self.launch()
        changes = self.package["characters"]["ann"]
        changes[1]["was"], changes[2]["was"] = ["pair"], ["pair"]
        self.install()
        for lines, mask in (("ann.pair = off\n", 1), ("ann.pair = on\n", 7), ("ann.pair = off\nann.three = on\n", 5)):
            (self.mod / "settings.txt").write_text("window = off\n" + lines)
            self.assertNotIn("Ignored", self.launch())
            self.check(mask, 1)
            self.assertNotIn("ann.pair", self.saved())
        # Its parts are not new to someone who had it.
        state = self.root / "mods/TestMod-state.txt"
        state.write_text(state.read_text().replace("seen ann.two", "seen ann.pair").replace("seen ann.three\n", "")
                         .replace("seen bob.fast\n", ""))
        self.settings(window="on")
        self.play("closed")
        self.assertEqual([self.shown()[key][10] for key in ("ann.two", "ann.three", "bob.fast")], ["", "", "new"])

    def test_tags_reach_the_window(self):
        self.package["characters"]["ann"][0]["tags"] = ["Rework", "New move"]
        self.install()
        self.add_patch()
        self.settings(window="on")
        self.play("closed")
        self.assertEqual([self.shown()[key][11] for key in ("ann.one", "ann.two", "ann.extra")],
                         ["Default|Rework|New move", "Default", "Optional"])

    def test_files_of_the_previous_layout_are_removed(self):
        (self.mod / "ann.pack").write_bytes(b"SKUGPAK4")
        self.launch()
        self.assertFalse((self.mod / "ann.pack").exists())

    def test_deleting_a_file_takes_its_patch_out(self):
        self.launch()
        (self.mod / "patches/ann.three.patch").unlink()
        self.assertIn("ann.three.patch: not used, it is missing", self.launch())
        self.check(3, 1)
        (self.mod / "patches/ann.one.patch").unlink()
        self.settings(window="on")
        self.play(None)
        self.assertNotIn("ann.one", self.shown())
        self.check(0, 1)

    def test_larger_changes_together(self):
        self.package["characters"]["ann"][2]["base"] = True
        self.install()
        for changes, mask in (({}, 7), ({"ann_three": "off"}, 3), ({"ann_one": "off"}, 4), ({"ann_two": "off"}, 5)):
            self.settings(**changes)
            self.launch()
            self.check(mask, 1)
        # A combination is in the file of its last change and stands on the others.
        (self.mod / "patches/ann.one.patch").unlink()
        self.settings()
        self.launch()
        self.check(4, 1)

    def test_a_system_change_is_one_file_for_all_characters(self):
        shared = {"name": "system.all", "title": "s", "label": "All"}
        for character, bit in (("ann", 3), ("bob", 1)):
            listed = self.package["characters"][character]
            listed[bit:] = [shared]
        self.install()
        self.assertEqual({path.name for path in (self.mod / "patches").iterdir()},
                         {"ann.one.patch", "ann.two.patch", "ann.three.patch", "bob.fast.patch", "system.all.patch"})
        (self.mod / "settings.txt").write_text("window = off\nsystem.all = on\nann.three = off\n")
        self.launch()
        self.check(11, 3)
        (self.mod / "settings.txt").write_text("window = off\nsystem.all = off\n")
        self.launch()
        self.check(7, 1)

    def test_everything_off_wins_over_unclear_lines(self):
        self.launch()
        (self.mod / "settings.txt").write_bytes(b"\xef\xbb\xbfEverything=OFF\r\nann.one = maybe\r\nnonsense\r\n")
        self.launch()
        self.check(0, 0)

    def test_other_mods_change_is_kept(self):
        self.edit_live("ann", b"someone else's character")
        self.assertIn("another mod", self.launch())
        self.assertEqual(self.live()["characters/ann.foit"], b"someone else's character")
        self.check(None, 1)

    def test_new_release_replaces_the_old_one(self):
        self.launch()
        self.install(release="v2")
        self.launch()
        self.check(7, 1, "v2")

    def test_new_release_recognises_the_old_one_without_its_history(self):
        self.launch()
        (self.root / "mods/TestMod-state.txt").unlink()
        self.package["earlierBuilds"] = {"ann": f"00000000 {zlib.crc32(self.built('ann', 7)):08x}"}
        self.install(release="v2")
        self.assertIn("bob: left alone, another mod", self.launch())
        self.check(7, None, "v2")
        self.check(None, 1)

    def test_checksums_of_version_12_are_recognised(self):
        self.launch()
        (self.root / "mods/TestMod-state.txt").unlink()
        (self.mod / "applied.txt").write_text("".join(
            f"{name} {zlib.crc32(self.built(name, mask)):08x}\n" for name, mask in (("ann", 7), ("bob", 1))))
        self.install(release="v2")
        self.launch()
        self.check(7, 1, "v2")

    def test_window_choices(self):
        self.settings(window="on")
        self.play({"ann_one": 1, "ann_two": 0, "ann_three": 1, "bob_fast": 0, "window": 1})
        self.check(5, 0)
        rows = self.shown()
        self.assertEqual(rows["ann.two"][2:8], ["ann", "1", "1", "two", "2", "ann.one=*The stock move is in the way."])
        self.assertEqual(rows["ann"][2:], ["ann", ""])
        # Closing the window ends the game (see play) and changes nothing. One that never opened only changes nothing.
        saved = (self.mod / "settings.txt").read_text()
        self.play("closed")
        self.assertEqual((self.mod / "settings.txt").read_text(), saved)
        self.check(5, 0)
        self.assertEqual(self.shown()["bob.fast"][3], "0")
        self.assertIn("could not be shown", self.play(None))
        self.check(5, 0)
        self.play({"ann_one": 1, "ann_two": 1, "ann_three": 1, "bob_fast": 1, "window": 0})
        self.check(7, 1)
        self.play()
        self.check(7, 1)

    def test_choices_made_without_the_game_count_at_the_next_launch(self):
        self.launch()
        self.assertIn("ann.one", (self.mod / "window.txt").read_text())
        (self.mod / "choices.txt").write_text("answer\nann.one=1\nann.two=0\nann.three=0\nbob.fast=1\nwindow=0\ndone\n")
        self.play()
        self.check(1, 1)

    def test_a_new_patch_file_is_found_and_marked_new(self):
        self.launch()
        self.add_patch()
        self.settings(window="on")
        self.play({"ann_one": 1, "ann_two": 1, "ann_three": 0, "ann_extra": 1, "bob_fast": 1, "window": 1})
        self.assertEqual(self.shown()["ann.extra"][3:5] + self.shown()["ann.extra"][10:12], ["0", "0", "new", "Optional"])
        self.assertEqual(self.shown()["ann.one"][10], "")
        self.check(11, 1)
        self.play(None)
        self.assertEqual(self.shown()["ann.extra"][10], "")
        # Without its file it goes away again.
        (self.mod / "patches/ann.extra.patch").unlink()
        self.play(None)
        self.check(3, 1)

    def test_a_patch_file_for_another_version_is_a_problem_not_a_guess(self):
        with patch.dict(self.stock, {"characters/ann.foit": self.stock["characters/bob.foit"]}):
            self.add_patch()
        path = self.mod / "patches/ann.extra.patch"
        self.settings(ann_three="off", ann_extra="on")
        self.assertIn("ann.extra stays off", self.launch())
        self.check(3, 1)
        path.write_bytes(b"not a patch")
        self.assertIn("ann.extra.patch: not used", self.launch())
        self.check(3, 1)

    def test_what_players_compare(self):
        """The window gets a checksum of what each patch does, which its texts and tags do not change."""
        self.package["system"] = {"changes": [], "luaMods": [
            {"file": "x.lua", "name": "Always"},
            {"file": "y.lua", "name": "Rule", "switch": "rule", "label": "Rule", "title": "Rule"},
            {"file": "z.lua", "name": "Shown", "switch": "shown", "label": "Shown", "title": "Shown", "displayOnly": True}]}
        for name in ("Always", "Rule", "Shown"):
            (self.root / f"mods/{name}.lua").write_text(name)

        def rows():
            self.settings("on")
            self.play({"window": "0"})
            return {key: row[12:] if row[0] == "item" else row[1:] for key, row in self.shown().items() if row[0] in ("item", "scripts")}

        self.install()
        self.add_patch()
        first = rows()
        self.assertEqual({key: row[1] for key, row in first.items() if key != "scripts"},
                         {"rule": "1", "shown": "1", "ann.one": "1", "ann.two": "1", "ann.three": "1", "bob.fast": "1", "ann.extra": "0"})
        self.assertEqual({len(row[0]) for key, row in first.items() if key != "shown"}, {8})
        self.assertEqual(first["shown"][0], "")
        for change in self.package["characters"]["ann"]:
            change.update(label="Other", title="Other", tags=["Other"])
        (self.root / "mods/Shown.lua").write_text("changed")
        self.install()
        # The patch maker adds its own notes at the end of the head.
        path = self.mod / "patches/ann.extra.patch"
        body = path.read_bytes()[12:]
        size, = struct.unpack_from("<I", body)
        body = struct.pack("<I", size + 10) + body[4:4 + size] + b"MAKER1note" + body[4 + size:]
        path.write_bytes(b"SKUGPTC4" + struct.pack("<I", zlib.crc32(body)) + body)
        self.assertEqual(rows(), first)
        for name in ("Always", "Rule"):
            (self.root / f"mods/{name}.lua").write_text("changed")
        self.install("other")
        self.add_patch("other")
        self.assertFalse([key for key, row in rows().items() if key != "shown" and row[0] == first[key][0]])

    def test_clash_opens_the_window_and_never_reaches_the_game(self):
        self.add_patch()
        self.settings(ann_extra="on")
        self.play("closed")
        self.check(0, 0)
        log = self.play(None)
        self.assertEqual(self.shown()["ann.extra"][8], "ann.three=Both are the same move.")
        self.assertEqual(self.shown()["ann.three"][8], "ann.extra=Both are the same move.")
        self.assertIn("Conflict: ann.extra stays off because ann.three is on. Both are the same move.", log)
        self.check(7, 1)

    def test_missing_requirement_opens_the_window(self):
        self.settings(ann_one="off")
        self.play("closed")
        self.check(0, 0)
        self.play(None)
        self.check(4, 1)
        self.play({"ann_one": 1, "ann_two": 1, "ann_three": 1, "bob_fast": 1, "window": 0})
        self.check(7, 1)

    def test_a_change_without_its_script_stays_off(self):
        self.package["system"] = {"changes": [], "luaMods": [{"file": "x.lua", "name": "Helper"}]}
        self.package["characters"]["bob"][0]["script"] = "Helper"
        self.install()
        self.assertIn("bob.fast stays off: Needs mods\\Helper.lua, which is missing", self.launch())
        self.check(7, 0)
        (self.root / "mods/Helper.lua").write_text("")
        self.launch()
        self.check(7, 1)

    def test_undeclared_clash_is_named_in_a_second_window(self):
        del self.package["characters"]["ann"][3]["clashes"]
        self.places[3] = 4102  # inside what the second change replaces
        with patch.object(character_builds, "full_sets", lambda changes, base: [[c["name"]] for c in changes if not c.get("base")]):
            self.install()
            self.add_patch()
        self.settings(window="on")
        first = {"ann_one": 1, "ann_two": 1, "ann_three": 1, "ann_extra": 1, "bob_fast": 1, "window": 1}
        self.play(first, {**first, "ann_extra": 0})
        self.assertIn("conflict", self.shown(2)["message"][1])
        self.assertIn("ann.two=Both change the same part", self.shown(2)["ann.extra"][8])
        self.check(7, 1)
        self.play(first, "closed")
        self.check(7, 1)
        # Without an answer the earlier of the two stays.
        self.play(first, None)
        self.check(7, 1)

    def test_other_mods_character_can_be_replaced_without_touching_the_rest(self):
        self.edit_live("ann", b"someone else's character")
        (self.root / "mods/Fancy.lua").write_text(
            'ModInfo = { ModName = "Fancy Ann" }\nCCLib.gfsAddFile("characters-foits", "characters/ann.foit", "x")')
        everything = {"ann_one": 1, "ann_two": 1, "ann_three": 1, "bob_fast": 1, "window": 1}
        self.settings(window="on")
        self.play(everything, "closed")
        self.assertIn("Fancy Ann (mods\\Fancy.lua)", self.shown()["ann"][3])
        self.assertIn("Another mod changed ann", self.shown(2)["message"][1])
        self.assertIn("takeover.ann", self.shown(2))
        self.assertEqual(self.live()["characters/ann.foit"], b"someone else's character")
        # Known by now, so one window is enough.
        self.play({**everything, "takeover_ann": 1})
        self.check(7, 1)
        self.play(everything)
        self.assertNotIn("takeover.ann", self.shown())
        self.check(7, 1)

    def test_separate_patch_that_is_now_part_of_the_mod_is_named(self):
        self.package["characters"]["annie"] = [{"name": "star-bar", "title": "s"}]
        self.stock["characters/annie.foit"] = self.stock["characters/bob.foit"]
        for name in ("data01", "data02"):
            (self.root / name / "characters-foits.gfs").write_bytes(archive(self.stock))
        self.install()
        (self.root / "mods/StarBar.lua").write_text('ModInfo = { ModName = "Star Bar" } -- SKUGPACK')
        self.assertIn("mods\\StarBar.lua is now part of TestMod (annie.star-bar)", self.launch())

    def test_unsupported_game_version(self):
        self.launch()
        updated = dict(self.stock, **{"characters/ann.foit": b"new game version" * 900})
        (self.root / "data01/characters-foits.gfs").write_bytes(archive(updated))
        self.assertIn("not supported", self.launch())
        self.assertEqual(self.live()["characters/ann.foit"], updated["characters/ann.foit"])
        self.check(None, 1)

    def test_a_damaged_file_is_shown_and_stays_off(self):
        path = self.mod / "patches/ann.three.patch"
        whole = path.read_bytes()
        for data in (whole[:-3], whole[:-1] + bytes([whole[-1] ^ 1]), b"", b"SKUGPTC3" + whole[8:]):
            path.write_bytes(data)
            self.settings(window="on")
            self.assertIn("ann.three stays off: This file cannot be used: it is damaged", self.play(None))
            self.assertIn("it is damaged", self.shown()["ann.three"][9])
            self.check(3, 1)
            self.assertEqual(self.saved()["ann.three"], "on")
        path.write_bytes(whole)
        self.launch()
        self.check(7, 1)

    def test_failed_update_is_reported_and_retried(self):
        self.assertIn("could not be changed", self.launch("broken"))
        self.check(0, 0)
        (self.root / "data02/characters-foits.gfs.tmp").write_bytes(b"interrupted")
        self.launch()
        self.check(7, 1)


@unittest.skipUnless(LUA or lua54, "requires Lua 5.4 or lupa")
class UndizzyDisplayTest(ModFixture):
    """The display is a script of its own; the mod only carries its line in settings.txt."""

    def test_its_setting_is_kept(self):
        self.package["system"] = export_mod.load_package(ROOT / "packages/skugmoves.json")["system"]
        self.install()
        for value in ("on", "off"):
            self.settings(**{"undizzy-display": value})
            self.assertNotIn("Ignored", self.launch())
            self.assertEqual(self.saved()["undizzy-display"], value)
            self.check(7, 1)

    def test_export(self):
        package = export_mod.load_package(ROOT / "packages/skugmoves.json")
        output, window = self.root / "display-test.zip", self.root / "window"
        window.mkdir()
        for program in ("PatchWindow.exe", "GameStart.dll", "PatchMaker.exe"):
            (window / program).write_bytes(b"window")
        export_mod.export(self.root, output, {**package, "characters": {}}, None, window, READER, 1, self.root / "kept")
        with zipfile.ZipFile(output) as bundle:
            folder = "mods/" + package["name"]
            # An update must not overwrite the player's choices.
            self.assertEqual(sorted(bundle.namelist()), sorted(
                ["README.txt", folder + ".lua", folder + "/PatchWindow.exe", folder + "/GameStart.dll", folder + "/PatchMaker.exe"]
                + [f"mods/{name}.lua" for _, name in export_mod.system_scripts(package["system"])]))
            self.assertEqual(bundle.read("mods/SkugUndizzyDisplay.lua"), (ROOT / "mod/undizzy_display.lua").read_bytes())
            self.assertIsNone(re.search(rb"@[A-Z]+@", bundle.read(folder + ".lua") + bundle.read("README.txt")))


@unittest.skipUnless(LUA or lua54, "requires Lua 5.4 or lupa")
class SoundTest(ModTest):
    """The same launches with a character whose change also needs a new sound cue."""

    ARCHIVES = {"voice-en": ["ann.snd", "ann_alt.snd"], "voice-jp": ["ann.snd_jp"]}

    def setUp(self):
        rng = random.Random(4)
        self.tables = {name: rng.randbytes(3000) for names in self.ARCHIVES.values() for name in names}
        self.waves = {name: b"RIFF" + rng.randbytes(9000) for name in self.tables}
        super().setUp()
        for name in ("data01", "data02"):
            for file, names in self.ARCHIVES.items():
                (self.root / name / f"{file}.gfs").write_bytes(archive(
                    {"other.snd": b"other", **{n: self.tables[n] + self.waves[n] for n in names}, "last.snd": b"last"}))

    def new_table(self, name):
        table = self.tables[name]
        return b"plus" + table[4:1200] + b"[new cue]" + table[1200:]

    def install(self, release=""):
        self.package["characters"]["ann"][1]["sounds"] = ["test"]
        super().install(release)
        banks = [(file, name, len(self.tables[name]) + len(self.waves[name]), self.tables[name], self.new_table(name))
                 for file, names in self.ARCHIVES.items() for name in names]
        (self.mod / "ann.sounds").write_bytes(export_mod.make_sounds(self.package["characters"]["ann"], banks))

    def check_sounds(self, added, waves=None):
        for file, names in self.ARCHIVES.items():
            live = read_archive(self.root / f"data02/{file}.gfs")
            self.assertEqual((live["other.snd"], live["last.snd"]), (b"other", b"last"))
            for name in names:
                table = self.new_table(name) if added else self.tables[name]
                self.assertEqual(live[name], table + (waves or self.waves)[name], name)

    def test_cues_follow_their_change(self):
        for changes, added in (({}, True), ({}, True), ({"ann_three": "off"}, True), ({"ann_two": "off"}, False),
                               ({}, True), ({"everything": "off"}, False), ({"everything": "off"}, False)):
            self.settings(**changes)
            self.assertNotIn("left alone", self.launch())
            self.check_sounds(added)

    def test_nothing_is_written_when_the_cues_are_there(self):
        self.launch()
        before = {file: (self.root / f"data02/{file}.gfs").stat().st_mtime_ns for file in self.ARCHIVES}
        self.launch()
        self.assertEqual(before, {file: (self.root / f"data02/{file}.gfs").stat().st_mtime_ns for file in self.ARCHIVES})

    def test_other_recordings_are_kept(self):
        waves = {name: b"RIFF" + bytes(len(data) - 4) for name, data in self.waves.items()}
        for file, names in self.ARCHIVES.items():
            path = self.root / f"data02/{file}.gfs"
            path.write_bytes(archive({**read_archive(path), **{n: self.tables[n] + waves[n] for n in names}}))
        self.launch()
        self.check_sounds(True, waves)
        self.settings(everything="off")
        self.launch()
        self.check_sounds(False, waves)

    def test_another_mods_sound_bank_is_kept(self):
        path = self.root / "data02/voice-jp.gfs"
        path.write_bytes(archive({**read_archive(path), "ann.snd_jp": b"someone else's voice"}))
        self.assertIn("ann sounds (ann.snd_jp): left alone, another mod", self.launch())
        self.assertEqual(read_archive(path)["ann.snd_jp"], b"someone else's voice")
        self.assertIn(b"[new cue]", read_archive(self.root / "data02/voice-en.gfs")["ann.snd"])
        self.check(7, 1)

    def test_missing_sound_archive_only_affects_the_sounds(self):
        for folder in ("data01", "data02"):
            (self.root / folder / "voice-jp.gfs").unlink()
        self.assertIn("ann sounds (ann.snd_jp): left alone", self.launch())
        self.assertIn(b"[new cue]", read_archive(self.root / "data02/voice-en.gfs")["ann.snd"])
        self.check(7, 1)

    def test_failed_sound_update_keeps_the_characters_and_is_retried(self):
        self.assertIn("could not be changed, ", self.launch("broken sounds"))
        self.check(7, 1)
        self.check_sounds(False)
        self.launch()
        self.check_sounds(True)

    def test_unclear_settings_leave_the_sounds(self):
        self.launch()
        self.settings(ann_two="maybe")
        self.launch()
        self.check_sounds(True)


if __name__ == "__main__":
    unittest.main()
