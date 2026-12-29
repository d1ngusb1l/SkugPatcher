"""Offline round trips through the independent Patch Maker decoder."""
import os
from pathlib import Path
import sys
import tempfile
import unittest
import zlib

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tests")]
import export_patch
import export_mod
import installed_bases
from character_builds import make_delta
import foit
import patch_edits
from test_patch_maker import read_patch


class DirectExport(unittest.TestCase):
    def test_chained_bases(self):
        old = b"0123456789" * 20
        one = b"added" + old
        two = one[30:] + one[:30]
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            for name, key, below, before, after in [
                    ("z", "z", "", old, one), ("a", "a z", "z", one, two)]:
                base = (key.split(), zlib.crc32(after), below.split(), zlib.crc32(before),
                        make_delta(before, after))
                data = export_mod.make_patch_file(dict(name=name, base=True), 0, {"filia": ([base], {})})
                (folder / f"{name}.patch").write_bytes(data)
            self.assertEqual(list(installed_bases.variants(folder, "filia", old)),
                             [("z", one), ("a z", two)])
            self.assertEqual(list(installed_bases.variants(folder, "marie", old)), [])
            with self.assertRaisesRegex(ValueError, "mismatched parent"):
                list(installed_bases.variants(folder, "filia", b"wrong"))
            (folder / "a.patch").write_bytes(data[:-1])
            with self.assertRaisesRegex(ValueError, "checksum"):
                list(installed_bases.variants(folder, "filia", old))

    @unittest.skipUnless(os.getenv("SKUG_PATCHES") and os.getenv("SKUG_GAME"), "needs installed SkugMoves")
    def test_installed_layouts(self):
        game = Path(os.environ["SKUG_GAME"])
        folder = Path(os.environ["SKUG_PATCHES"])
        stock = foit.load(game / "data01/characters-foits.gfs", "filia")
        edit = ("s.Jab/f7/p0/hit/damage", "300", "350")
        with tempfile.TemporaryDirectory() as temp:
            archive = str(Path(temp) / "edited.gfs")
            foit.write_archive(game / "data01/characters-foits.gfs", archive,
                               {"filia": foit.edited(stock, [edit])})
            path = export_patch.export_patch(game, "filia", "jab", temp,
                                             export_patch.archive_builder(archive, "filia"), patches=folder)
            info = read_patch(path)
            layouts = [stock.data, *(data for _, data in installed_bases.variants(folder, "filia", stock.data))]
            self.assertGreater(len(layouts), 1)
            for data in layouts:
                self.assertEqual(self.apply(info, data), foit.edited(foit.Foit(data), [edit]))

    @unittest.skipUnless(os.getenv("SKUG_PATCHES") and os.getenv("SKUG_GAME"), "needs installed SkugMoves")
    def test_installed_preset_parity(self):
        folder = Path(os.environ["SKUG_PATCHES"])
        with tempfile.TemporaryDirectory() as temp:
            for fighter, name, preset in [("filia", "jhk-overhead", "jhk-overhead"),
                                          ("marie", "ground-dash", "ground-dash-speed")]:
                with self.subTest(fighter=fighter):
                    source = ROOT / "presets" / fighter / f"{preset}.preset.json"
                    path = export_patch.export_patch(os.environ["SKUG_GAME"], fighter, "example", temp,
                                                     export_patch.presets([source], fighter), patches=folder)
                    shipped = read_patch(folder / f"{fighter}.{name}.patch")
                    self.assertEqual(read_patch(path)["fighters"], shipped["fighters"])

    def test_invalid_id(self):
        with self.assertRaises(ValueError):
            export_patch.export_patch(".", "filia", "../bad", ".", None)

    @unittest.skipUnless(os.getenv("SKUG_GAME"), "needs stock game")
    def test_values_and_archive(self):
        game = Path(os.environ["SKUG_GAME"])
        archive = game / "data01/characters-foits.gfs"
        stock = foit.load(archive, "filia")
        edit = ("s.Jab/f7/p0/hit/damage", "300", "350")
        expected = foit.edited(stock, [edit])
        with tempfile.TemporaryDirectory() as folder:
            edited = str(Path(folder) / "edited.gfs")
            foit.write_archive(archive, edited, {"filia": expected})
            for name, args in [("jab", ["--set", *edit]), ("archive", ["--from-gfs", edited])]:
                export_patch.main([str(game), "filia", name, "-o", folder, "--stock-only", *args])
                path = Path(folder) / f"filia.{name}.patch"
                info = read_patch(path)
                self.assertEqual(info["name"], name)
                self.assertFalse(info["default"])
                self.assertEqual(self.apply(info, stock.data), expected)
            with self.assertRaises(FileExistsError):
                export_patch.export_patch(game, "filia", "jab", folder, lambda asset: expected, patches=False)
            self.assertEqual(self.apply(read_patch(Path(folder) / "filia.jab.patch"), stock.data), expected)
            with self.assertRaisesRegex(ValueError, "No changes"):
                export_patch.export_patch(game, "filia", "empty", folder, lambda asset: asset.foit)
            self.assertFalse((Path(folder) / "filia.empty.patch").exists())

    @staticmethod
    def apply(info, old):
        bases, parts = info["fighters"]["filia"]
        assert not bases
        return patch_edits.combine(old, [parts[zlib.crc32(old)]])

    @unittest.skipUnless(os.getenv("SKUG_GAME"), "needs stock game")
    def test_bundle(self):
        game = Path(os.environ["SKUG_GAME"])
        files = [ROOT / "presets/filia" / (name + ".preset.json") for name in ("air-dashes", "jhk-overhead")]
        with tempfile.TemporaryDirectory() as folder:
            path = export_patch.export_patch(game, "filia", "air", folder,
                                             export_patch.presets(files, "filia"), label="Air options", patches=False)
            info = read_patch(path)
            self.assertEqual(info["label"], "Air options")
            old = foit.load(game / "data01/characters-foits.gfs", "filia").data
            new = self.apply(info, old)
            self.assertNotEqual(old, new)
            foit.Foit(new)
