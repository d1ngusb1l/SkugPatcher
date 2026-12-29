"""Tests the setup line that players send each other (mod/window/share.h). Needs a C compiler (CC)."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent.parent
CC = shutil.which(os.environ.get("CC", "cc"))
SOURCE = (ROOT / "mod/window/patch_window.c").read_text(encoding="utf-8")
# Everything between the first list and the first drawing function is plain C.
LISTS = SOURCE[SOURCE.index("typedef struct { wchar_t *key, *name, *problem; } Group;"):SOURCE.index("static Group groups")]
RULES = SOURCE[SOURCE.index("static Item *findItem"):SOURCE.index("static BOOL groupRed")]
APPEND = SOURCE[SOURCE.index("static void append("):SOURCE.index("static void showDetails")]
ROWS = SOURCE[SOURCE.index("static BOOL readRows"):SOURCE.index("int WINAPI wWinMain")]
PROGRAM = r"""
#include <stdio.h>
#include <stdlib.h>
#include <wchar.h>
typedef int BOOL;
#define TRUE 1
#define FALSE 0
#define min(a, b) ((a) < (b) ? (a) : (b))
#define ALL (-1)
#define MAX_GROUPS 64
#define MAX_ITEMS 1024
#define MAX_TAGS 64
#define lstrcpyW wcscpy
static void lstrcpynW(wchar_t *to, const wchar_t *from, int size) {
    while (--size > 0 && *from) *to++ = *from++;
    *to = 0;
}
""" + LISTS + r"""
static Group groups[MAX_GROUPS];
static Item items[MAX_ITEMS];
static wchar_t tags[MAX_TAGS][32];
static int groupCount, itemCount, tagCount;
static const wchar_t *tag = L"";
static wchar_t *caption, *message;
static BOOL again;
""" + RULES + APPEND + r"""
#include "share.h"
""" + ROWS + r"""
static wchar_t *load(const char *path) {
    FILE *file = fopen(path, "rb");
    static char bytes[65536];
    bytes[fread(bytes, 1, sizeof bytes - 1, file)] = 0;
    fclose(file);
    wchar_t *text = calloc(65536, sizeof *text);
    for (int i = 0; bytes[i]; i++) text[i] = (unsigned char)bytes[i];
    return text;
}

int main(int count, char **arguments) {
    static wchar_t out[SETUP_SIZE];
    wchar_t code[10];
    int result = 0;
    readRows(load(arguments[1]));
    if (count > 2) {
        result = readSetup(load(arguments[2]), out, 12000);
        printf("%d\n%ls\n====\n", result, out);
    }
    writeSetup(out);
    matchCode(code);
    printf("%ls\n%ls\n", out, code);
    for (int i = 0; i < itemCount; i++) if (items[i].on) printf("%ls\n", items[i].key);
    return 0;
}
"""


@unittest.skipUnless(CC, "requires a C compiler")
class ShareTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.root = Path(folder.name)
        (cls.root / "share.c").write_text(PROGRAM, encoding="utf-8")
        subprocess.run([CC, "-std=c11", "-Wall", "-Wno-unused", "-I", str(ROOT / "mod/window"), str(cls.root / "share.c"),
                        "-o", str(cls.root / "share")], check=True)

    def player(self, version=16, scripts="aa", problem="", **patches):
        """A player's window rows. Each patch is (on, default, mark, part of the release, clashes)."""
        rows = [["title", f"SkugMoves {version}"], ["scripts", scripts], ["group", "ann", "Ann", problem]]
        for name, (on, default, mark, own, *clashes) in patches.items():
            rows.append(["item", name if name == "rule" or "." in name else f"ann.{name}", "ann", on, default, name.upper(), "", "", "".join(clashes), "", "", "Default", mark, own])
        return "\n".join("\t".join(map(str, row)) for row in rows) + "\n"

    def run_with(self, player, text=None):
        (self.root / "rows").write_text(player, newline="\n")
        arguments = [str(self.root / "share"), str(self.root / "rows")]
        if text is not None:
            (self.root / "text").write_text(text, encoding="latin-1")
            arguments.append(str(self.root / "text"))
        out = subprocess.run(arguments, check=True, capture_output=True, text=True).stdout
        report, _, rest = out.rpartition("====\n")
        line, code, *on = rest.splitlines()
        return line, code, on, report[:2].strip(), report

    def test_same_files(self):
        everything = dict(a=(1, 1, "a1", 1), b=(0, 1, "b1", 1), c=(1, 0, "c1", 1), d=(0, 0, "d1", 1), more=(1, 1, "e1", 0), hud=(1, 1, "", 1))
        line, code, on, *_ = self.run_with(self.player(**everything))
        self.assertRegex(line, r"^SkugMoves 16 setup [0-9A-Z]{4}-[0-9A-Z]{4}: ann: -b \+c \+more=e1 end$")
        other = dict(a=(0, 1, "a1", 1), b=(1, 1, "b1", 1), c=(0, 0, "c1", 1), d=(1, 0, "d1", 1), more=(0, 1, "e1", 0), hud=(0, 1, "", 1),
                     own=(1, 1, "f1", 0))
        # Pasted out of a chat, with the patches in another order.
        for text in (line, f"[12:01] Friend: {line}\r\n[12:02] ok?", f"old: {line.replace(' -b', '')}\n{line}", line.replace(" +", "\r\n+")):
            again, mine, now, result, report = self.run_with(self.player(**dict(reversed(other.items()))), text)
            self.assertEqual((result, mine, sorted(now)), ("1", code, ["ann.a", "ann.c", "ann.more"]), report)
            self.assertIn(code, report)
        # The choice that only this player sees is left alone.
        self.assertIn("ann.hud", self.run_with(self.player(**{**other, "hud": (1, 1, "", 1)}), line)[2])

    def test_keys_of_other_kinds(self):
        patches = {"system.x": (0, 1, "a1", 1), "rule": (0, 1, "b1", 1), "bob.x": (1, 0, "c1", 1), "a": (1, 0, "d1", 1), "bob.y": (1, 0, "e1", 0)}
        line, _, on, *_ = self.run_with(self.player(**patches))
        self.assertTrue(line.endswith(": -rule system: -x bob: +x ann: +a bob: +y=e1 end"), line)
        other = {name: (int(not on), default, *rest) for name, (on, default, *rest) in patches.items()}
        self.assertEqual(self.run_with(self.player(**other), line)[2:4], (on, "1"))

    def test_code(self):
        base = dict(a=(1, 1, "a1", 1), b=(0, 1, "b1", 1))
        code = self.run_with(self.player(**base))[1]
        same = (self.player(version=17, **base), self.player(**base, more=(0, 1, "e1", 0)), self.player(**base, hud=(1, 1, "", 1)))
        different = (self.player(scripts="ab", **base), self.player(a=(1, 1, "a2", 1), b=base["b"]), self.player(a=base["a"], b=(1, 1, "b1", 1)),
                     self.player(a=(0, 1, "a1", 1), b=(1, 1, "a1", 1)))
        self.assertEqual({self.run_with(player)[1] for player in same}, {code})
        self.assertEqual(len({code, *(self.run_with(player)[1] for player in different)}), 5)

    def test_what_is_missing_or_different(self):
        line = self.run_with(self.player(a=(1, 1, "a1", 1), more=(1, 1, "e1", 0), last=(1, 1, "f1", 0)))[0]
        _, _, on, result, report = self.run_with(self.player(a=(1, 1, "a1", 1), last=(0, 1, "f2", 0)), line)
        self.assertEqual((result, on), ("0", ["ann.a", "ann.last"]))
        self.assertRegex(report, r"do not have these patches[^\n]*\n    ann\.more\.patch\n")
        self.assertRegex(report, r"not the same as your friend's[^\n]*\n    Ann: LAST\n")
        # A patch of the release whose file differs has no name in the line, but the code shows it.
        line = self.run_with(self.player(a=(1, 1, "a1", 1)))[0]
        result, report = self.run_with(self.player(a=(1, 1, "a2", 1)), line)[3:]
        self.assertEqual(result, "0")
        self.assertIn("some files differ", report)
        result, report = self.run_with(self.player(version=15, a=(1, 1, "a2", 1)), line)[3:]
        self.assertIn("Your friend has version 16 and you have 15", report)
        self.assertNotIn("some files differ", report)

    def test_no_code_with_an_older_script(self):
        rows = self.player(a=(1, 1, "", 0)).replace("scripts\taa\n", "")
        self.assertEqual(self.run_with(rows)[1], "xxxx-xxxx")

    def test_conflicts_and_other_mods(self):
        clash = dict(a=(1, 1, "a1", 1, "ann.b=Same input."), b=(1, 0, "b1", 1))
        line, code, *_ = self.run_with(self.player(**clash))
        self.assertEqual(code, "xxxx-xxxx")
        fine = dict(a=(1, 1, "a1", 1), b=(1, 0, "b1", 1))
        self.assertIn("window showed red names", self.run_with(self.player(**fine), line)[4])
        # Both see the same problem, but that proves nothing.
        self.assertEqual(self.run_with(self.player(**clash), line)[3], "0")
        line = self.run_with(self.player(**fine))[0]
        *_, result, report = self.run_with(self.player(problem="X.lua changed Ann.", **fine), line)
        self.assertEqual(result, "0")
        self.assertIn("red names on the left", report)

    def test_text_without_a_whole_setup_changes_nothing(self):
        mine = self.player(a=(0, 1, "a1", 1), b=(1, 0, "b1", 1))
        line = self.run_with(self.player(a=(1, 1, "a1", 1), b=(1, 0, "b1", 1), long=(1, 1, "e1", 0)))[0]
        texts = ["", "hello", " setup ", "OtherMod 16 setup AAAA-AAAA: end", "SkugMoves 16 setup AAAA", "+ann.a end"]
        for text in texts + [line[:size] for size in range(len(line))]:
            _, _, on, result, report = self.run_with(mine, text)
            self.assertEqual((result, on), ("-1", ["ann.b"]), text)
        self.assertIn("cut off", report)

    def test_shipped_package_fits_a_chat(self):
        package = json.loads((ROOT / "packages/skugmoves.json").read_text(encoding="utf-8"))
        defaults = {f"{character}.{change['name']}": int(change.get("default", True))
                    for character, changes in package["characters"].items() for change in changes}
        for on in (0, 1):
            line = self.run_with(self.player(**{name: (on, default, "12345678", 1) for name, default in defaults.items()}))[0]
            self.assertLess(len(line), 2000)  # the longest message Discord takes


if __name__ == "__main__":
    unittest.main()
