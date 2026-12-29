"""Checks the packages in library/ and the tool that builds them. Needs no game files."""

import json
from pathlib import Path
import random
import struct
import sys
import tempfile
import unittest
import zipfile
import zlib

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "patcher"))

import character_builds  # noqa: E402
import export_mod  # noqa: E402
import library  # noqa: E402
import patch_edits  # noqa: E402

STOCK = struct.pack("<I", 4000) + random.Random(7).randbytes(3996)
# What each change does to the stock file: (place, bytes it replaces, new bytes). The first four bytes hold the size.
EDITS = {"large": (100, 4, b"<large>"), "small": (900, 4, b"tiny"), "grows": (1500, 0, b"12345678"), "longer": (2000, 0, b"abc"),
         "fresh": (2500, 2, b"a new part"), "touches": (902, 4, b"over")}
OFFICIAL = [{"name": "large", "label": "Large", "title": "L", "base": True}, {"name": "small", "label": "Small", "title": "S"},
            {"name": "grows", "label": "Grows", "title": "G"}, {"name": "longer", "label": "Longer", "title": "O"}]


def make(names):
    data = bytearray(STOCK)
    for place, size, new in sorted((EDITS[name] for name in names), reverse=True):
        data[place:place + size] = new
    return struct.pack("<I", len(data)) + bytes(data[4:])


def bases_of(changes):
    return {names: character_builds.split_changes(make, changes, list(names), list(below), "filia")
            for names, below in character_builds.combinations(changes).items()}


def files_of(changes):
    """The patch files of a build with these changes, as a player has them."""
    return export_mod.patch_files({"characters": {"filia": changes}}, {"filia": bases_of(changes)})


def new_change(name, **more):
    return {"name": name, "preset": name, "label": name, "title": name, "default": False, "tags": ["Extra buff"], **more}


class LibraryTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        (self.root / "README.md").write_text(f"top\n{library.START}\n{library.END}\nend\n", encoding="utf-8", newline="\n")
        patches = {file: library.read_patch(data) for file, data in files_of(OFFICIAL).items()}
        self.release = library.Release(15, {"filia": zlib.crc32(STOCK)}, patches, {"SkugMoves"})

    def package(self, name, *changes, **more):
        info = {"format": "skug-library-package", "version": 1, "title": name, "description": "d", "author": "a",
                "skugMoves": 15, "changes": {"filia": list(changes)}, **more}
        (self.root / name).mkdir(exist_ok=True)
        (self.root / name / "package.json").write_text(json.dumps(info), encoding="utf-8")
        return self.root / name

    def add(self, name, *changes):
        """A package with its patch files, made without the changes of other packages."""
        folder = self.package(name, *changes)
        made = files_of(OFFICIAL + list(changes))
        for change in changes:
            file = export_mod.file_name("filia", change)
            (folder / file).write_bytes(made[file])
        library.write_table(self.root)
        return folder

    def problems(self, release=None):
        return library.check(self.root, release)[1]

    def test_the_packages_in_this_repository(self):
        self.assertEqual(library.check()[1], [])

    def test_a_patch_file_is_read_as_it_was_written(self):
        change = new_change("fresh", needs=[{"with": "small", "reason": "r"}], clashes=[{"with": "grows", "reason": "c"}])
        bases = bases_of(OFFICIAL + [change])
        for file, data in export_mod.patch_files({"characters": {"filia": OFFICIAL + [change]}}, {"filia": bases}).items():
            patch = library.read_patch(data)
            own, parts = patch.fighters["filia"]
            for checksum, delta, made in bases.values():
                if patch.shown["name"] in made:
                    part = made[patch.shown["name"]]
                    self.assertEqual(parts[checksum], part._replace(adds=parts[checksum].adds))
                    self.assertEqual({at: amount & 0xFFFFFFFF for at, amount in parts[checksum].adds.items()}, part.adds)
            for names, (checksum, below, delta) in own.items():
                self.assertEqual(character_builds.apply_delta(make(below), delta), make(names))
        self.assertEqual((patch.shown["needs"], patch.shown["clashes"]),
                         ([{"with": "small", "reason": "r", "stock": False}], change["clashes"]))
        with self.assertRaisesRegex(ValueError, "damaged"):
            library.read_patch(data[:-1] + b"x")

    def test_a_release_is_read_from_its_zip_or_folder(self):
        files = files_of(OFFICIAL)
        package = {"name": "SkugMoves", "modVersion": 15, "author": "a", "description": "d", "characters": {"filia": OFFICIAL}}
        mod = export_mod.fill((ROOT / "mod/native_mod.lua").read_text(encoding="utf-8"), package, {"filia": zlib.crc32(STOCK)})
        files = {"mods/SkugMoves.lua": mod.encode(), **{f"mods/SkugMoves/patches/{name}": data for name, data in files.items()}}
        path = self.root / "release.zip"
        with zipfile.ZipFile(path, "w") as archive:
            for name, data in files.items():
                archive.writestr(name, data)
        with zipfile.ZipFile(path) as archive:
            archive.extractall(self.root / "installed")
        # A patch the player added is not part of the release.
        (self.root / "installed/mods/SkugMoves/patches/filia.own.patch").write_bytes(b"x")
        for place in (path, self.root / "installed"):
            self.assertEqual(library.read_release(place), self.release)
        with self.assertRaisesRegex(ValueError, "not a SkugMoves release"):
            library.read_release(self.root)

    def test_a_package_that_became_part_of_a_release(self):
        """Players of the version it was made for still get it. Later versions have its patches themselves."""
        change = new_change("fresh")
        folder = self.add("one", change)
        info = json.loads((folder / "package.json").read_text(encoding="utf-8"))
        (folder / "package.json").write_text(json.dumps({**info, "includedIn": 16}), encoding="utf-8")
        library.write_table(self.root)
        self.assertIn("SkugMoves 15<br>Part of 16", (self.root / "README.md").read_text(encoding="utf-8"))
        self.assertEqual(self.problems(self.release), [])
        patches = {file: library.read_patch(data) for file, data in files_of(OFFICIAL + [change]).items()}
        later = self.release._replace(version=16, patches=patches)
        self.assertEqual(self.problems(later), [])
        with self.assertRaisesRegex(ValueError, "part of SkugMoves since version 16"):
            library.build("one", None, later, None, 1, None, None, self.root, {"modVersion": 16})
        (folder / "package.json").write_text(json.dumps(info), encoding="utf-8")
        library.write_table(self.root)
        self.assertIn("already in SkugMoves", self.problems(later)[0][1])
        for wrong in (15, "16"):
            (folder / "package.json").write_text(json.dumps({**info, "includedIn": wrong}), encoding="utf-8")
            self.assertIn("includedIn", self.problems()[0][1])

    def test_a_package_that_fits(self):
        folder = self.add("one", new_change("fresh"))
        self.assertEqual(self.problems(self.release), [])
        path = library.write_zip(library.read_package(folder), folder, self.root / "out")
        again = path.read_bytes()
        library.write_zip(library.read_package(folder), folder, self.root / "out")
        self.assertEqual(path.read_bytes(), again)
        with zipfile.ZipFile(path) as archive:
            self.assertEqual(archive.namelist(), ["filia.fresh.patch"])
        self.assertIn("one-v1.zip", (self.root / "README.md").read_text(encoding="utf-8"))

    def test_two_patches_on_the_same_place_need_a_clash(self):
        # Built apart from the release's patch, as a finished patch file is.
        change = new_change("touches")
        folder = self.package("one", change)
        apart = [change for change in [*OFFICIAL, change] if change["name"] != "small"]
        (folder / "filia.touches.patch").write_bytes(files_of(apart)["filia.touches.patch"])
        library.write_table(self.root)
        self.assertEqual(self.problems(self.release), [("one", "filia.touches.patch and filia.small.patch change the same place")])
        change["clashes"] = [{"with": "small", "reason": "Both change it."}]
        self.package("one", change)
        (folder / "filia.touches.patch").write_bytes(files_of([*OFFICIAL, change])["filia.touches.patch"])
        self.assertEqual(self.problems(self.release), [])

    def test_a_size_only_one_released_patch_changes_is_reported(self):
        """That patch holds the size as a fixed value, and a package cannot replace its file."""
        official = [change for change in OFFICIAL if change["name"] in ("small", "grows")]
        release = self.release._replace(patches={file: library.read_patch(data) for file, data in files_of(official).items()})
        folder = self.package("one", new_change("fresh"))
        (folder / "filia.fresh.patch").write_bytes(files_of([*official, new_change("fresh")])["filia.fresh.patch"])
        library.write_table(self.root)
        self.assertEqual(self.problems(release), [("one", "filia.fresh.patch and filia.grows.patch change the same place")])

    def test_two_packages_are_compared(self):
        self.add("one", new_change("fresh"))
        self.add("two", new_change("fresh"))
        self.assertIn(("two", "filia.fresh.patch is also in one"), self.problems())

    def test_a_release_with_another_large_change_is_reported(self):
        self.add("one", new_change("fresh"))
        old = EDITS["large"]
        self.addCleanup(EDITS.__setitem__, "large", old)
        EDITS["large"] = (100, 4, b"<another large>")
        patches = {file: library.read_patch(data) for file, data in files_of(OFFICIAL).items()}
        problems = self.problems(self.release._replace(version=16, patches=patches))
        self.assertEqual(problems, [("one", "filia.fresh.patch was not made for filia with large")])

    def test_the_files_together_have_to_give_the_real_build(self):
        change = new_change("fresh")
        changes, bases = OFFICIAL + [change], bases_of(OFFICIAL + [change])
        files = {patch.shown["name"]: patch for patch in self.release.patches.values()}
        files["fresh"] = library.read_patch(files_of(changes)["filia.fresh.patch"])
        self.assertEqual(library.compare("filia", changes, bases, STOCK, files, self.release), 2)
        # A released file with another value than the build has.
        own, parts = files["small"].fighters["filia"]
        wrong = {checksum: part._replace(edits=[(start, end, b"diff") for start, end, _ in part.edits]) for checksum, part in parts.items()}
        with self.assertRaisesRegex(ValueError, "do not give what a real build does"):
            library.compare("filia", changes, bases, STOCK, {**files, "small": files["small"]._replace(fighters={"filia": (own, wrong)})},
                            self.release)
        with self.assertRaisesRegex(ValueError, "other base changes"):
            library.compare("filia", changes, bases, STOCK, files, self.release._replace(stock={"filia": 1}))

    def test_what_needs_a_full_release_is_refused(self):
        for field, value in (("base", True), ("sounds", ["jet-lines"]), ("was", ["old"])):
            with self.assertRaisesRegex(ValueError, "full release"):
                library.load_package(self.package("one", new_change("fresh", **{field: value})))
        for change, problem in ((new_change("small"), "already in SkugMoves"), (new_change("fresh", script="Other"), "full release"),
                                (new_change("fresh", needs=[{"with": "nothing", "reason": "r"}]), "needs may only name")):
            info = library.load_package(self.package("one", change))
            with self.assertRaisesRegex(ValueError, problem):
                library.check_names(info, self.release, [])

    def test_mistakes_in_the_info_file_are_named(self):
        for more, problem in (({"version": "1"}, "version"), ({"title": ""}, "title"), ({"extra": 1}, "extra"), ({"title": "a|b"}, "one line")):
            with self.assertRaisesRegex(ValueError, problem):
                library.load_package(self.package("one", new_change("fresh"), **more))
        with self.assertRaisesRegex(ValueError, "dashed"):
            library.load_package(self.package("Not Good", new_change("fresh")))

    def test_an_edit_without_a_build_is_reported(self):
        folder = self.add("one", new_change("fresh"))
        self.assertEqual(self.problems(), [])
        self.package("one", new_change("fresh", title="Another text"))
        self.assertIn("differ", self.problems()[0][1])
        self.package("one", new_change("fresh"), version=2)
        self.assertIn("out of date", self.problems()[0][1])
        self.package("one", new_change("fresh"))
        (folder / "filia.fresh.patch").unlink()
        self.assertIn("missing", self.problems()[0][1])


if __name__ == "__main__":
    unittest.main()
