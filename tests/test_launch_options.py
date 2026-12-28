"""Offline checks of mod/window/game_start.c and its part in mod/native_mod.lua against the real executable.

    SKUG_GAME=path/to/game SKUG_START=path/to/GameStart.dll python tests/test_launch_options.py

Needs the lupa (Lua 5.4), pefile and unicorn packages. The built GameStart.dll runs on a copy of the
game in memory; then the game's own option parser runs on it. Windows functions, memory allocation,
log lines and the list of options looked up by name are stubs.
"""

import json
import os
from pathlib import Path
import struct
import sys
import unittest

try:
    import pefile
    import unicorn
    from unicorn import x86_const as x86
except ImportError as error:
    raise unittest.SkipTest("needs the pefile and unicorn packages") from error

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_shadow_rotation as shared

START = Path(os.environ.get("SKUG_START", shared.ROOT / "build/GameStart.dll"))
SOURCE = (shared.ROOT / "mod/native_mod.lua").read_text(encoding="utf-8")
SCRIPT = SOURCE[SOURCE.index("-- The game's own start options"):SOURCE.index("local function guarded")]
BASE, STACK, HEAP, EMPTY = shared.BASE, 0x18200000, 0x20000100, 0x20300000
WINDOWS, LINE, WINDOW = 0x30000000, 0x20310000, 0x1234
AT = BASE - 0x400000  # addresses below are written as in a disassembly, where the game starts at 0x400000
FLAGS = {"debugkeys": AT + 0xC5EA49, "replays": AT + 0xC5EA3F, "wifi": AT + 0xC5F188, "wrap": AT + 0xC5EA2D, "ping": AT + 0x84187A,
         "mode": AT + 0xC5F9BC, "vsync": AT + 0x84187E, "confirm": AT + 0xC5EA37}
ARGUMENTS = {"CloseHandle": 1, "CreateFileA": 7, "FlushInstructionCache": 3, "GetCurrentProcess": 0, "GetModuleFileNameA": 3,
             "GetModuleHandleA": 1, "GetModuleHandleExA": 3, "ReadFile": 5, "VirtualProtect": 4, "WriteFile": 5, "lstrcatA": 2,
             "lstrcpyA": 2, "lstrlenA": 1, "GetForegroundWindow": 0, "SetForegroundWindow": 1}


class Game:
    """The game in memory with GameStart.dll loaded, its window open and its options not read yet."""

    def __init__(self, memory, options, line=b"", front=WINDOW, allowed=True):
        self.files, self.front, self.allowed = {"launch-options.txt": options, "log.txt": b""}, front, allowed
        self.heap, self.listed, self.open = HEAP, [], []
        self.cpu = cpu = unicorn.Uc(unicorn.UC_ARCH_X86, unicorn.UC_MODE_32)
        cpu.mem_map(0, 0x1000)
        cpu.mem_map(BASE, (len(memory) + 0xFFF) & ~0xFFF)
        cpu.mem_write(BASE, bytes(memory))
        for at in (STACK - 0x200000, 0x20000000, WINDOWS):
            cpu.mem_map(at, 0x400000)
        dll = pefile.PE(str(START))
        image, at = dll.get_memory_mapped_image(), dll.OPTIONAL_HEADER.ImageBase
        cpu.mem_map(at, (len(image) + 0xFFFF) & ~0xFFF)
        cpu.mem_write(at, image)
        self.names = [entry.name.decode() for module in dll.DIRECTORY_ENTRY_IMPORT for entry in module.imports]
        for n, entry in enumerate(entry for module in dll.DIRECTORY_ENTRY_IMPORT for entry in module.imports):
            cpu.mem_write(entry.address, struct.pack("<I", WINDOWS + 16 * n))
        self.start = at + next(e.address for e in dll.DIRECTORY_ENTRY_EXPORT.symbols if e.name == b"start")
        cpu.hook_add(unicorn.UC_HOOK_CODE, self.stub)
        cpu.mem_write(AT + 0xC5EA1C, struct.pack("<I", WINDOW))
        cpu.mem_write(LINE + 0x100, line + b"\0")
        cpu.mem_write(LINE, struct.pack("<I12x2I", LINE + 0x100, len(line), max(len(line), 16)))
        # The MSVC entry point initializes the CRT, which needs a real Windows process.
        # start() performs the launcher initialization itself.

    def word(self, at):
        return struct.unpack("<I", self.cpu.mem_read(at, 4))[0]

    def text(self, at):
        return bytes(self.cpu.mem_read(at, 1100)).split(b"\0")[0]

    def stub(self, cpu, at, size, data):
        stack = cpu.reg_read(x86.UC_X86_REG_ESP)
        word = lambda n: self.word(stack + 4 + 4 * n)
        result, drop = 1, 0
        if WINDOWS <= at < WINDOWS + 0x400000:
            name = self.names[(at - WINDOWS) // 16]
            drop = ARGUMENTS[name]
            if name == "GetModuleFileNameA":
                cpu.mem_write(word(1), b"C:\\mods\\Skug\\GameStart.dll\0")
                result = getattr(self, "module_length", 26)
            elif name == "GetModuleHandleA":
                result = BASE
            elif name in ("lstrcpyA", "lstrcatA"):
                cpu.mem_write(word(0) + (len(self.text(word(0))) if name == "lstrcatA" else 0), self.text(word(1)) + b"\0")
            elif name == "lstrlenA":
                result = len(self.text(word(0)))
            elif name == "CreateFileA":
                file = self.text(word(0)).decode()
                assert file.startswith("C:\\mods\\Skug\\")
                self.open.append(file[13:])
                result = len(self.open) if self.files[file[13:]] is not None else 0xFFFFFFFF
            elif name == "ReadFile":
                content = self.files[self.open[word(0) - 1]][:word(2)]
                cpu.mem_write(word(1), content)
                cpu.mem_write(word(3), struct.pack("<I", len(content)))
            elif name == "WriteFile":
                self.files[self.open[word(0) - 1]] += bytes(cpu.mem_read(word(1), word(2)))
            elif name == "GetForegroundWindow":
                result = self.front
            elif name == "SetForegroundWindow" and self.allowed:
                self.front = word(0)
        elif at == AT + 0x6CD15C:  # allocate
            result = self.heap
            self.heap += word(0) + 31 & ~15
        elif at == AT + 0x5D39A0:  # the list of options looked up by name
            text = cpu.reg_read(x86.UC_X86_REG_ECX)
            self.listed.append(self.text(self.word(text)))
        elif at not in (AT + 0x6CD2A4, AT + 0x531690):  # free, log line
            return
        cpu.reg_write(x86.UC_X86_REG_EAX, result)
        cpu.reg_write(x86.UC_X86_REG_EIP, self.word(stack))
        cpu.reg_write(x86.UC_X86_REG_ESP, stack + 4 + 4 * drop)

    def call(self, at, *arguments):
        self.cpu.mem_write(STACK, struct.pack(f"<{len(arguments) + 1}I", 0x100, *arguments))
        self.cpu.reg_write(x86.UC_X86_REG_ESP, STACK)
        self.cpu.emu_start(at, 0x100, count=3000000)
        return self.cpu.reg_read(x86.UC_X86_REG_EAX)

    def memory(self):
        return bytes(self.cpu.mem_read(BASE, len(LaunchOptionsTest.stock)))

    def read_options(self):
        """The game reads its options, from the changed call on. Returns (flags, size, scale)."""
        cpu = self.cpu
        cpu.mem_write(EMPTY, struct.pack("<2I", EMPTY, EMPTY))
        cpu.mem_write(AT + 0xC6D6C4, struct.pack("<I", EMPTY))
        cpu.mem_write(AT + 0xC6D6CC, struct.pack("<I", EMPTY))
        names, stack = STACK - 0x4000, STACK - 0x8000
        for at in (names, names + 0x40):
            cpu.mem_write(at, bytes(20) + struct.pack("<I", 15))
        cpu.mem_write(stack, struct.pack("<I", names))
        cpu.reg_write(x86.UC_X86_REG_ESP, stack)
        cpu.reg_write(x86.UC_X86_REG_ECX, LINE)
        cpu.reg_write(x86.UC_X86_REG_EDX, names + 0x40)
        cpu.emu_start(AT + 0x517C4A, AT + 0x517C4F, count=9000000)
        assert (cpu.reg_read(x86.UC_X86_REG_EIP), cpu.reg_read(x86.UC_X86_REG_ESP)) == (AT + 0x517C4F, stack)
        flags = {name: cpu.mem_read(at, 1)[0] for name, at in FLAGS.items()}
        return flags, struct.unpack("<2f", cpu.mem_read(AT + 0xC5F9C0, 8)), struct.unpack("<f", cpu.mem_read(AT + 0xC5F9E0, 4))[0]


def script(options, start):
    """Runs the script's part. Returns the lines for log.txt."""
    lua, lines = shared.lua54.LuaRuntime(encoding=None), []
    env = lua.globals()
    env[b"options"], env[b"print"], env[b"load"] = options, lambda text: lines.append(text.decode()), start
    lua.execute(b"""local dir, say, start = "mods/Skug/", print, load
        local function readFile() return options end
        package = { loadlib = function(path, name)
            assert(path == dir .. "GameStart.dll" and name == "start")
            if not start then return nil, "Module not found.\\r\\n", "open" end
            return function(...) return select(select("#", ...) - start() + 1, ...) end
        end }
        """ + SCRIPT.encode() + b"startGame()")
    return lines


class NativeBuild(unittest.TestCase):
    @unittest.skipUnless(START.is_file(), "build the native tools first")
    def test_launcher_binary(self):
        with pefile.PE(str(START)) as dll:
            self.assertEqual(dll.FILE_HEADER.Machine, pefile.MACHINE_TYPE["IMAGE_FILE_MACHINE_I386"])
            self.assertEqual({e.name for e in dll.DIRECTORY_ENTRY_EXPORT.symbols}, {b"start", b"quit"})

    @unittest.skipUnless((shared.ROOT / "build/GameStart.dll").is_file(), "run mod/build.cmd build")
    def test_package_version_and_architecture(self):
        package = json.loads((shared.ROOT / "packages/skugmoves.json").read_text(encoding="utf-8"))
        for name in ("PatchMaker.exe", "PatchWindow.exe", "GameStart.dll"):
            with self.subTest(name=name), pefile.PE(str(shared.ROOT / "build" / name)) as binary:
                self.assertEqual(binary.FILE_HEADER.Machine, pefile.MACHINE_TYPE["IMAGE_FILE_MACHINE_I386"])
                info = binary.VS_FIXEDFILEINFO[0]
                self.assertEqual(info.FileVersionMS, package["modVersion"] << 16)
                self.assertEqual(info.ProductVersionMS, info.FileVersionMS)


@unittest.skipUnless(shared.EXE.is_file() and START.is_file(), "SKUG_GAME or SKUG_START is not set")
class LaunchOptionsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.stock = shared.mapped_image()

    def test_the_game_reads_them(self):
        game = Game(self.stock, b"-debugkeys\r\n")
        self.assertEqual(game.call(game.start, 0), 0)
        flags, _, _ = game.read_options()
        self.assertEqual((game.listed, flags["debugkeys"], flags["replays"]), ([b" -debugkeys"], 1, 0))
        self.assertEqual(game.files["log.txt"], b"Launch options: -debugkeys\nGame window: in front\n")

    def test_options_from_steam_stay(self):
        game = Game(self.stock, b"  -debugkeys -enablereplays -nomenuwrap -noshowping -novsync -res 1280x720 -sc 90 \n-fs", b"-fw -noonlineconfirm")
        self.assertEqual(game.call(game.start, 0), 0)
        flags, size, scale = game.read_options()
        self.assertEqual(game.listed, [b"-fw -noonlineconfirm -debugkeys -enablereplays -nomenuwrap -noshowping -novsync -res 1280x720 -sc 90"])
        self.assertEqual(flags, {"debugkeys": 1, "replays": 1, "wifi": 0, "wrap": 1, "ping": 0, "mode": 2, "vsync": 0, "confirm": 1})
        self.assertEqual((size, round(scale, 3)), ((1280, 720), 0.9))

    def test_longest_text(self):
        game = Game(self.stock, b"-x " * 328 + b"-disablewifidot")
        self.assertEqual(game.call(game.start, 0), 0)
        self.assertEqual((game.read_options()[0]["wifi"], len(game.listed[0])), (1, 1000))
        game = Game(self.stock, b"-" * 1001)
        self.assertEqual((game.call(game.start, 0), game.memory()), (4, Game(self.stock, None).memory()))

    def test_nothing_chosen_only_brings_the_window_forward(self):
        for text in (None, b"", b"  \r\n-debugkeys"):
            for allowed in (True, False):
                game = Game(self.stock, text, front=0x99, allowed=allowed)
                self.assertEqual(game.call(game.start, 0), 0)
                self.assertEqual((game.read_options()[0]["debugkeys"], game.listed, game.front), (0, [], WINDOW if allowed else 0x99))
                self.assertEqual(game.files["log.txt"].startswith(b"Game window: in front"), allowed)

    def test_missing_or_truncated_module_path(self):
        for length in (0, 260):
            game = Game(self.stock, b"-debugkeys")
            game.module_length = length
            before = game.memory()
            self.assertEqual((game.call(game.start, 0), game.memory()), (5, before))

    def test_left_alone(self):
        for at, answer in ((0x88, 1), (0x117C4B, 2), (0x052520, 2), (0x1D39A0, 2), (0x85EA50, 3)):
            memory = bytearray(self.stock)
            if at == 0x88:
                at = struct.unpack_from("<I", memory, 0x3C)[0] + 8
            memory[at] ^= 1
            game = Game(memory, b"-debugkeys")
            before = game.memory()
            self.assertEqual((game.call(game.start, 0), game.memory()), (answer, before))

    def test_script(self):
        self.assertEqual(script(b"-debugkeys", lambda: 0), [])
        self.assertEqual(script(b"-debugkeys", lambda: 3), ["Launch options: not used, the game had already read its options"])
        self.assertEqual(script(b"-debugkeys", None), ["Launch options: not used, Module not found."])
        for text in (None, b"", b" \r\n-x"):
            self.assertEqual(script(text, None), [])


if __name__ == "__main__":
    unittest.main()
