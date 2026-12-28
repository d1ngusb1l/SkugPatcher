"""Offline checks of mod/shadow_rotation.lua against the real executable.

    SKUG_GAME=path/to/game python tests/test_shadow_rotation.py

Needs the lupa (Lua 5.4) and unicorn packages. The Lua script patches a relocated image of
SkullGirls.exe, then the two pieces of the game's own code run from it, stock and patched.
"""

import os
from pathlib import Path
import struct
import tempfile
import unittest

try:
    from lupa import lua54
    import unicorn
    from unicorn import x86_const as x86
except ImportError as error:
    raise unittest.SkipTest("needs the lupa and unicorn packages") from error

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "mod/shadow_rotation.lua"
EXE = Path(os.environ.get("SKUG_GAME", ROOT.parent / "runtime/runner")) / "SkullGirls.exe"
BASE, WORK, STACK = 0x2A000000, 0x10000000, 0x10010000
KEEP, KEEP_SIZE, DRAW, DRAW_SIZE = 0xA3AFD, 31, 0xA32F0, 58


def mapped_image():
    raw = EXE.read_bytes()
    pe = struct.unpack_from("<I", raw, 0x3C)[0]
    count, optional = struct.unpack_from("<H", raw, pe + 6)[0], struct.unpack_from("<H", raw, pe + 20)[0]
    preferred, size = struct.unpack_from("<I", raw, pe + 52)[0], struct.unpack_from("<I", raw, pe + 80)[0]
    image = bytearray(size)
    image[:0x1000] = raw[:0x1000]
    for i in range(count):
        virtual, address, length, offset = struct.unpack_from("<4I", raw, pe + 24 + optional + 40 * i + 8)
        length = min(length, virtual)
        image[address:address + length] = raw[offset:offset + length]
    at, length = struct.unpack_from("<2I", raw, pe + 24 + 96 + 8 * 5)
    end = at + length
    while at < end:
        page, block = struct.unpack_from("<2I", image, at)
        if not block:
            break
        for item in struct.unpack_from(f"<{(block - 8) // 2}H", image, at + 8):
            if item >> 12 == 3:
                where = page + (item & 0xFFF)
                value = struct.unpack_from("<I", image, where)[0]
                struct.pack_into("<I", image, where, (value - preferred + BASE) & 0xFFFFFFFF)
        at += block
    return bytes(image)


def patch(image, fail=0, again=False):
    memory, writes, lines = bytearray(image), [0], []
    lua = lua54.LuaRuntime(encoding=None)

    def read(at, size):
        at = int(at) - BASE
        return bytes(memory[at:at + int(size)])

    def write(at, size, data):
        writes[0] += 1
        if writes[0] == fail:
            return False
        at = int(at) - BASE
        memory[at:at + len(data)] = data
        return True
    env = lua.globals()
    with tempfile.TemporaryDirectory() as folder:
        env[b"CCLib"] = lua.table_from({b"work_dir": folder.encode(), b"getGameBaseAddress": lambda: float(BASE),
                                        b"readAddressString": read, b"writeAddressString": write})
        env[b"print"] = lambda text: lines.append(text.decode())
        env[b"io"][b"open"] = lambda *_: None
        lua.execute(SCRIPT.read_bytes())
        for _ in range(2 if again else 1):
            env[b"Mod"][b"launch"]()
    return bytes(memory), lines[-1]


def run(image, facing, angle, art, origin):
    """Keep one pose and draw it. Returns (kept 60 bytes, draw values by offset, registers the code must leave)."""
    cpu = unicorn.Uc(unicorn.UC_ARCH_X86, unicorn.UC_MODE_32)
    cpu.mem_map(BASE, (len(image) + 0xFFF) & ~0xFFF)
    cpu.mem_write(BASE, image)
    cpu.mem_map(WORK, 0x20000)
    actor, ring, frame, slot = WORK, WORK + 0x1000, STACK + 0x800, 3 * 15
    cpu.mem_write(actor + 0xE0, struct.pack("<f", facing))
    cpu.mem_write(actor + 0x1E8, struct.pack("<f", angle))
    pose = ring + slot * 4
    cpu.mem_write(pose, b"\xEE" * 60)
    cpu.mem_write(pose + 0x0C, struct.pack("<2i", *art))
    cpu.mem_write(pose + 0x20, struct.pack("<2i", *origin))
    regs = {x86.UC_X86_REG_EBX: actor, x86.UC_X86_REG_EDI: ring, x86.UC_X86_REG_ESI: slot, x86.UC_X86_REG_ECX: 0x1234,
            x86.UC_X86_REG_EDX: 0x5678, x86.UC_X86_REG_EBP: frame, x86.UC_X86_REG_ESP: STACK}
    for reg, value in regs.items():
        cpu.reg_write(reg, value)
    cpu.emu_start(BASE + KEEP, BASE + KEEP + KEEP_SIZE)
    kept = bytes(cpu.mem_read(pose, 60))
    cpu.emu_start(BASE + DRAW, BASE + DRAW + DRAW_SIZE)
    params = bytes(cpu.mem_read(frame - 0x10C, 0x100))
    assert all(cpu.reg_read(reg) == value for reg, value in regs.items())
    return kept, params


@unittest.skipUnless(EXE.is_file(), "game not found")
class ShadowRotation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.stock = mapped_image()
        cls.patched, cls.line = patch(cls.stock)

    def test_only_the_two_places_change(self):
        self.assertTrue(self.line.endswith(": on"), self.line)
        changed = {i for i, (a, b) in enumerate(zip(self.stock, self.patched)) if a != b}
        self.assertLessEqual(changed, {*range(KEEP, KEEP + KEEP_SIZE), *range(DRAW, DRAW + DRAW_SIZE)})

    def test_poses_keep_their_angle_and_the_rest_is_as_stock(self):
        for facing in (1.0, -1.0):
            for angle in (0.0, 45.0, -90.0, 90.0, -6.0):
                for art, origin in (((-512, 300), (40, -7)), ((900, -20), (1300, 610))):
                    old, new = (run(x, facing, angle, art, origin) for x in (self.stock, self.patched))
                    self.assertEqual(old[0][:0x29], new[0][:0x29])
                    self.assertEqual(old[0][0x2C:], new[0][0x2C:])
                    self.assertEqual(old[1][:8], new[1][:8])
                    self.assertEqual(new[1][:16], struct.pack("<4i", *art, *origin))
                    self.assertEqual(struct.unpack_from("<f", new[1], 0xC8)[0], angle)
                    self.assertEqual(new[1][16:0xC8] + new[1][0xCC:], bytes(0x100 - 16 - 4))

    def test_a_failed_write_leaves_the_game_as_it_was(self):
        for step in (1, 2):
            image, line = patch(self.stock, fail=step)
            self.assertEqual(image, self.stock)
            self.assertIn("off", line)

    def test_twice_is_once(self):
        image, line = patch(self.stock, again=True)
        self.assertEqual(image, self.patched)
        self.assertIn("already", line)

    def test_another_change_is_respected(self):
        other = bytearray(self.stock)
        other[DRAW] ^= 1
        image, line = patch(bytes(other))
        self.assertEqual(image, bytes(other))
        self.assertIn("left alone", line)


if __name__ == "__main__":
    unittest.main()
