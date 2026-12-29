"""Exporter diagnostics, including the loader's insertion and addition rules."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import export_patch
import export_mod
import installed_bases
import patch_conflicts
import test_export_mod
from test_patch_maker import read_patch
from patch_edits import Change, combine, pack
import zlib


class ConflictTests(unittest.TestCase):
    old = bytes(32)

    def test_loader_boundaries(self):
        replace = Change([(4, 8, b"")], {}, [])
        for pos in (3, 4, 5, 7, 8, 9):
            insert = Change([(pos, pos, b"new")], {}, [])
            for left, right in [(replace, insert), (insert, replace)]:
                found = list(patch_conflicts.conflicts(self.old, left, [("other", right)]))
                self.assertEqual(bool(found), combine(self.old, [left, right]) is None)
        self.assertIn("[0x4, 0x8)", list(patch_conflicts.conflicts(
            self.old, replace, [("other", replace)]))[0][1])

    def test_adds(self):
        a = Change([], {5: 10}, [])
        b = Change([], {5: -3}, [])
        self.assertFalse(list(patch_conflicts.conflicts(self.old, a, [("other", b)])))
        write = Change([(6, 7, b"x")], {}, [])
        self.assertTrue(list(patch_conflicts.conflicts(self.old, a, [("other", write)])))
        mixed = Change([(10, 11, b"abcdef")], {5: -3}, [(0, 1)])
        self.assertEqual(installed_bases.unpack_part(pack(mixed)), mixed)

    @patch("foit.Foit")
    def test_separate_bytes(self, parse):
        parse.return_value.values.return_value = [("damage", 0, "<H", 0), ("hitstop", 2, "<H", 0)]
        a = Change([(0, 1, b"\x01")], {}, [])
        b = Change([(1, 2, b"\x02")], {}, [])
        c = Change([(2, 3, b"\x01")], {}, [])
        results = list(patch_conflicts.conflicts(self.old, a, [("same", b), ("near", c)]))
        self.assertEqual(len(results), 1)
        self.assertIn("same field, separate bytes", results[0][1])
        self.assertIn("yours 1, installed 512", results[0][1])

    @patch("foit.Foit")
    @patch("export_patch.compile_preset.Asset")
    def test_warning_and_strict(self, asset, parse):
        asset.return_value = Mock(foit=self.old)
        parse.return_value.values.return_value = [("jab/damage", 0, "<H", 0)]
        other = Change([(0, 1, b"\x02")], {}, [])
        data = export_mod.make_patch_file({"name": "existing"}, 0,
                                         {"filia": ([], {zlib.crc32(self.old): other})})
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            (folder / "existing.patch").write_bytes(data)
            report = []
            args = (folder, "filia", "example", folder / "out", lambda _: b"\x01" + self.old[1:])
            with self.assertRaisesRegex(ValueError, "No patch written"):
                export_patch.export_patch(*args, patches=folder, fail_on_conflict=True, report=report)
            self.assertFalse((folder / "out").exists())
            self.assertEqual(report, ["existing.patch | stock | overlap | jab/damage at 0x0 | before 0, yours 1, installed 2"])
            path = export_patch.export_patch(*args, patches=folder)
            self.assertEqual(read_patch(path)["clashes"], {"existing": "Both patches change jab/damage (1 vs 2)."})

    def test_one_rule_per_switch(self):
        reasons = {"other": {"stock": {"region": "Range."}, "jump": {"field": "Damage."}}}
        self.assertEqual(patch_conflicts.window_clashes(reasons, 3),
                         [{"with": "other", "reason": "Damage. Conflict found on jump."}])
        self.assertEqual(patch_conflicts.window_clashes({}, 1), [])


@unittest.skipUnless(test_export_mod.LUA or test_export_mod.lua54, "requires Lua 5.4 or lupa")
class ExportWindowTest(test_export_mod.ModFixture):
    @patch("foit.Foit")
    @patch("export_patch.compile_preset.Asset")
    def test_window_shows_both_sides(self, asset, parse):
        asset.return_value = Mock(foit=self.stock["characters/bob.foit"])
        folder = self.mod / "patches"
        original = (folder / "bob.fast.patch").read_bytes()
        path = export_patch.export_patch(self.root, "bob", "alternate", folder,
                                         lambda _: self.built("bob", 1), patches=folder)
        reason = read_patch(path)["clashes"]["fast"]
        self.assertIn("Both patches", reason)
        self.assertEqual((folder / "bob.fast.patch").read_bytes(), original)
        self.settings(bob_alternate="on")
        log = self.play(None)
        self.assertIn(reason, log)
        self.assertEqual(self.shown()["bob.fast"][8], "bob.alternate=" + reason)
        self.assertEqual(self.shown()["bob.alternate"][8], "bob.fast=" + reason)
        self.check(7, 1)
