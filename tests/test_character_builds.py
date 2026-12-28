"""Tests what an export makes again and what it takes from the earlier one. Needs no game files."""

from contextlib import ExitStack, redirect_stdout
import io
import json
from pathlib import Path
import random
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "patcher"))

import character_builds as builds  # noqa: E402
import export_mod  # noqa: E402

STOCK = random.Random(5).randbytes(4000)


class Pool:
    map = staticmethod(map)


def stage(reader, foit, art_size, combined):
    out = bytearray(foit)
    for edit in combined["edits"]:
        out[edit["at"]] ^= edit["value"]
    return out


class KeptBuildsTest(unittest.TestCase):
    def setUp(self):
        context = ExitStack()
        self.addCleanup(context.close)
        self.root = Path(context.enter_context(tempfile.TemporaryDirectory()))
        (self.root / "presets/filia").mkdir(parents=True)
        for number, name in enumerate("abcd", 1):
            self.preset(name, number)
        self.changes = [{"name": "a", "preset": "a", "base": True, "title": "A"}, {"name": "b", "preset": "b"},
                        {"name": "c", "preset": "c"}, {"name": "d", "preset": "d", "needs": [{"with": "a", "reason": "r"}]}]
        self.compiled, self.staged, self.inputs = [], 0, "first"
        asset = SimpleNamespace(foit=STOCK, sha256="stock", art_size=0)
        for target, name, value in (
                (builds, "ROOT", self.root), (builds, "load_reader", lambda path: None),
                (builds, "load_worker", lambda *_: (None, asset)),
                (builds.compile_preset, "compile_preset", self.compile),
                (builds.compile_preset, "load_preset", lambda path: json.loads(path.read_text())),
                (builds.stage_stun, "stage", self.stage)):
            context.enter_context(patch.object(target, name, value))

    def preset(self, name, value):
        path = self.root / f"presets/filia/{name}.preset.json"
        path.write_text(json.dumps({"character": "filia", "name": name, "at": 500 * (ord(name) - 96), "value": value}))

    def compile(self, reader, game, preset):
        self.compiled.append(preset["name"])
        return {"edits": [{"at": preset["at"], "value": preset["value"]}]}, []

    def stage(self, *job):
        self.staged += 1
        return stage(*job)

    def export(self, folder="kept"):
        """Returns the character, the changes that were compiled and the number of builds."""
        self.compiled, self.staged = [], 0
        with redirect_stdout(io.StringIO()):
            made = builds.export_character(Pool, None, Path("game"), "filia", self.changes, self.root / folder, self.inputs)
        return made, "".join(self.compiled), self.staged

    def check(self, compiled, staged):
        """The export makes only that much, and gives what a full one gives."""
        made, *work = self.export()
        self.assertEqual(work, [compiled, staged])
        with tempfile.TemporaryDirectory(dir=self.root) as folder:
            full, everything, _ = self.export(folder)
        self.assertEqual(everything, "abcd")
        self.assertEqual(export_mod.patch_files({"characters": {"filia": self.changes}}, {"filia": made}),
                         export_mod.patch_files({"characters": {"filia": self.changes}}, {"filia": full}))

    def test_nothing_changed(self):
        self.check("abcd", 9)
        self.check("", 0)

    def test_texts_do_not_count(self):
        self.export()
        self.changes[0].update(title="Other", label="Other", tags=["Rework"], was=["old"], default=False)
        self.check("", 0)

    def test_one_preset(self):
        self.export()
        self.preset("c", 9)
        # On its own and with all the others, on stock and on a.
        self.check("c", 4)
        # What was made a moment ago is still there.
        self.preset("c", 3)
        self.check("", 0)

    def test_rules_between_changes(self):
        self.export()
        self.changes[3]["clashes"] = [{"with": "b", "reason": "r"}]
        self.check("", 4)

    def test_code_or_game_files(self):
        self.export()
        self.inputs = "second"
        self.check("abcd", 9)

    def test_damaged_files_are_made_again(self):
        self.export()
        for path in (self.root / "kept/filia").iterdir():
            path.write_bytes(path.read_bytes()[:-5])
        self.check("abcd", 9)

    def test_cleanup_preserves_unrelated_files(self):
        note = self.root / "notes.txt"
        note.write_text("keep")
        (self.root / "subfolder").mkdir()
        builds.forget(self.root, 4e9)
        self.assertEqual(note.read_text(), "keep")

    def test_binary_cache_round_trip(self):
        change = builds.patch_edits.Change([(12, 16, bytes(range(256)))], {32: -2}, [(0, 4)])
        bases = {("first",): (123, b"\0\xff", {"second": change})}
        self.assertEqual(builds.decode_bases(builds.encode_bases(bases)), bases)

    def test_what_is_no_longer_used_is_deleted(self):
        with patch.object(builds.time, "time", side_effect=[1e9, 1e9, 4e9, 4e9]):
            self.export()
            before = {path.name for path in (self.root / "kept/filia").iterdir()}
            self.preset("c", 9)
            self.export()
        after = {path.name for path in (self.root / "kept/filia").iterdir()}
        self.assertTrue(before and not after & before)


class InputsTest(unittest.TestCase):
    def setUp(self):
        context = ExitStack()
        self.addCleanup(context.close)
        self.root = Path(context.enter_context(tempfile.TemporaryDirectory()))
        context.enter_context(patch.object(builds, "ROOT", self.root))
        context.enter_context(patch.object(builds, "__file__", str(self.root / "one.py")))
        (self.root / "data01").mkdir()
        self.files = {"one.py": b"import two\n", "two.py": b"def f():\n    from three import x\n", "three.py": b"x = 1\n",
                      "other.py": b"", "reader.py": b"", "data01/characters-foits.gfs": b"foits",
                      "data01/characters-art.gfs": b"\0\0\0\x08list" + b"art", "data01/ui.gfs": b"ui"}
        for name, data in self.files.items():
            (self.root / name).write_bytes(data)

    def test_what_counts(self):
        def inputs():
            return builds.inputs_of(self.root / "reader.py", self.root)

        with patch.object(builds.modules_used, "__defaults__", (self.root, None)):
            first = inputs()
            for name, data in self.files.items():
                (self.root / name).write_bytes(data + b"\n#")
                counts = name not in ("other.py", "data01/ui.gfs", "data01/characters-art.gfs")
                self.assertEqual(inputs() != first, counts, name)
                (self.root / name).write_bytes(data)
            self.assertEqual(inputs(), first)
            (self.root / "data01/characters-art.gfs").write_bytes(b"\0\0\0\x08size" + b"art")
            self.assertNotEqual(inputs(), first)


class ModulesTest(unittest.TestCase):
    def test_no_module_is_missed(self):
        used = builds.modules_used("character_builds")
        loaded = {name for name, module in sys.modules.items()
                  if Path(getattr(module, "__file__", None) or "/").parent == ROOT / "patcher"}
        # These two only use what was built; library is loaded when its tests run too.
        self.assertEqual(loaded - set(used) - {"library"}, {"export_mod"})


if __name__ == "__main__":
    unittest.main()
