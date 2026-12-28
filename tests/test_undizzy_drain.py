"""Offline checks of mod/undizzy_drain.lua against the real executable.

    LUA=path/to/lua.exe py -3 tests/test_undizzy_drain.py

The Lua script patches a relocated copy of SkullGirls.exe in a file, and 32-bit
PowerShell then runs the game's own drain code, stock and patched, from it.
"""

import json
import os
from pathlib import Path
import struct
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent.parent
EXE = Path(os.environ.get("SKUG_GAME", ROOT.parent / "runtime/runner")) / "SkullGirls.exe"
LUA = os.environ.get("LUA")
BASE = 0x2A000000
POWERSHELL = r"C:\Windows\SysWOW64\WindowsPowerShell\v1.0\powershell.exe"

HARNESS = r"""
local root, fail, hidden = arg[1], tonumber(arg[2]), false
local file = assert(io.open(root .. "\\image.bin", "rb")); local image = file:read("a"); file:close()
local writes = 0
CCLib = { work_dir = root, getGameBaseAddress = function() return BASE + 0.0 end }
function CCLib.readAddressString(at, size) at = at - BASE // 1 | 0; return image:sub(at + 1, at + size) end
function CCLib.writeAddressString(at, size, data)
    assert(size == #data); writes = writes + 1
    if writes == fail then return false end
    at = at - BASE // 1 | 0; image = image:sub(1, at) .. data .. image:sub(at + size + 1); return true
end
dofile(SCRIPT); Mod.launch()
if arg[3] then Mod.launch() end
file = assert(io.open(root .. "\\out.bin", "wb")); file:write(image); file:close()
"""

RUN = r"""
$ErrorActionPreference='Stop'
Add-Type @'
using System; using System.IO; using System.Runtime.InteropServices;
public static class Runner {
 [DllImport("kernel32")] static extern IntPtr VirtualAlloc(IntPtr a, UIntPtr n, uint t, uint p);
 [UnmanagedFunctionPointer(CallingConvention.Cdecl)] delegate void Step(IntPtr actor);
 public static string Go(string path, int baseAt, float start, float floor, int count) {
  byte[] image = File.ReadAllBytes(path); IntPtr at = new IntPtr(baseAt);
  IntPtr got = VirtualAlloc(at, (UIntPtr)(uint)(image.Length + 4096), 0x3000, 0x40);
  if (got != at && started == 0) throw new Exception("address taken"); started = 1;
  Marshal.Copy(image, 0, at, image.Length);
  // push esi; push ebx; mov esi,[esp+12]; xorps xmm1,xmm1; movss xmm3,[esi+200h]; jmp 98DF4h
  byte[] stub = {0x56,0x53,0x8B,0x74,0x24,0x0C,0x0F,0x57,0xC9,0xF3,0x0F,0x10,0x9E,0,2,0,0,0xE9,0,0,0,0};
  BitConverter.GetBytes(0x98DF4 - (image.Length + stub.Length)).CopyTo(stub, 18);
  Marshal.Copy(stub, 0, IntPtr.Add(at, image.Length), stub.Length);
  Marshal.Copy(new byte[]{0x5B,0x5E,0xC3}, 0, IntPtr.Add(at, 0x98E82), 3);
  Step step = (Step)Marshal.GetDelegateForFunctionPointer(IntPtr.Add(at, image.Length), typeof(Step));
  IntPtr actor = Marshal.AllocHGlobal(1024); float[] v = new float[1];
  v[0]=start; Marshal.Copy(v,0,IntPtr.Add(actor,0x98),1); v[0]=floor; Marshal.Copy(v,0,IntPtr.Add(actor,0x200),1);
  string text=""; for (int i=0;i<count;i++) { step(actor); Marshal.Copy(IntPtr.Add(actor,0x98),v,0,1);
   text += (i>0?",":"") + v[0].ToString("R", System.Globalization.CultureInfo.InvariantCulture); }
  return "["+text+"]";
 }
 static int started;
}
'@
"""


def mapped_image():
    raw = EXE.read_bytes()
    pe = struct.unpack_from("<I", raw, 0x3C)[0]
    count, optional = struct.unpack_from("<H", raw, pe + 6)[0], struct.unpack_from("<H", raw, pe + 20)[0]
    preferred, size = struct.unpack_from("<I", raw, pe + 52)[0], struct.unpack_from("<I", raw, pe + 80)[0]
    image = bytearray(size)
    image[:0x400] = raw[:0x400]
    for i in range(count):
        _, at, length, start = struct.unpack_from("<IIII", raw, pe + 24 + optional + 40 * i + 8)
        image[at:at + length] = raw[start:start + length]
    at, length = struct.unpack_from("<II", raw, pe + 24 + 96 + 5 * 8)
    end = at + length
    while at < end:
        page, block = struct.unpack_from("<II", image, at)
        for (entry,) in struct.iter_unpack("<H", bytes(image[at + 8:at + block])):
            if entry >> 12 == 3:
                where = page + (entry & 0xFFF)
                value = struct.unpack_from("<I", image, where)[0] - preferred + BASE
                struct.pack_into("<I", image, where, value & 0xFFFFFFFF)
        at += block
    return image[:size]


@unittest.skipUnless(LUA, "set LUA to a Lua 5.4 interpreter")
@unittest.skipUnless(EXE.is_file(), "requires SkullGirls.exe")
class DrainTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.image = bytes(mapped_image())

    def patch(self, image=None, *extra):
        """Run the script on an image; return (result, log)."""
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "mods").mkdir()
            (root / "image.bin").write_bytes(image or self.image)
            script = str(ROOT / "mod/undizzy_drain.lua").replace("\\", "/")
            (root / "harness.lua").write_text(f'BASE = {BASE}; SCRIPT = "{script}"\n' + HARNESS)
            subprocess.run([LUA, str(root / "harness.lua"), folder, *map(str, extra)], check=True, capture_output=True)
            return (root / "out.bin").read_bytes(), (root / "mods/SkugMovesSystem.log").read_text()

    def run_code(self, image, cases):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "image.bin"
            path.write_bytes(image)
            calls = "\n".join(f"[Runner]::Go('{path}', {BASE}, {start}, {floor}, {count})"
                              for start, floor, count in cases)
            (Path(folder) / "run.ps1").write_text(RUN + calls)
            done = subprocess.run([POWERSHELL, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                                   str(Path(folder) / "run.ps1")], capture_output=True, text=True)
            self.assertEqual(done.returncode, 0, done.stderr)
            return [json.loads(line) for line in done.stdout.split()]

    @unittest.skipUnless(Path(POWERSHELL).is_file(), "needs 32-bit Windows PowerShell")
    def test_drain(self):
        patched, log = self.patch()
        self.assertIn("undizzy: on\n", log)
        cases = [(-130, 0, 25), (-50, 0, 10), (-30, 100, 7), (0, 0, 2), (50, 100, 1), (300, 0, 120), (12, 0, 4),
                 (353.075, 0, 150), (240.3, 20, 90), (100.7, 0, 30), (1, 0, 2), (0.4, 0, 2)]
        stock, new = self.run_code(self.image, cases), self.run_code(patched, cases)
        self.assertEqual(stock[0], [0] * 25)
        self.assertEqual(new[0], [min(0, -130 + 5.5 * (i + 1)) for i in range(25)])
        self.assertEqual(new[1], [min(0, -50 + 5.5 * (i + 1)) for i in range(10)])
        self.assertEqual(new[2], [-24.5, -19, -13.5, -8, -2.5, 3, 100])
        self.assertEqual(new[3:], stock[3:])  # at or above 0 nothing differs
        self.assertEqual(stock[6], [6.5, 1, 0, 0])

    def test_only_the_routine_changes(self):
        patched, _ = self.patch()
        changed = {i for i, (a, b) in enumerate(zip(self.image, patched)) if a != b}
        self.assertEqual(len(patched), len(self.image))
        self.assertTrue(changed <= {*range(0x98DFC, 0x98E62)})

    def test_second_launch_is_harmless(self):
        twice, log = self.patch(None, 0, "again")
        self.assertIn("already applied", log)
        self.assertEqual(twice, self.patch()[0])

    def test_other_versions_and_other_mods_are_left_alone(self):
        pe = struct.unpack_from("<I", self.image, 0x3C)[0]
        for at in (0, pe + 8, pe + 80, 0x98DFC, 0x98E61, 0x407B78, 0x4080A8, 0x408160, 0x40816C):
            image = bytearray(self.image)
            image[at] ^= 1
            result, log = self.patch(bytes(image))
            self.assertEqual(result, bytes(image))
            self.assertIn("left alone", log)

    def test_refused_writes_leave_the_game_code_stock(self):
        result, log = self.patch(None, 1)
        self.assertIn("could not write", log)
        self.assertEqual(result, self.image)


if __name__ == "__main__":
    unittest.main()
