"""Offline checks of mod/star_bar.lua against the real executable.

    SKUG_GAME=path/to/game python tests/test_star_bar_display.py

Needs the lupa (Lua 5.4) and unicorn packages. The stock and patched code that looks up the parts of the hunger bar
run side by side; the game's own calls (find, create, ...) are stubs.
"""

from pathlib import Path
import struct
import sys
import unittest

try:
    import unicorn
    from unicorn import x86_const as x86
except ImportError as error:
    raise unittest.SkipTest("needs the unicorn package") from error

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_shadow_rotation as shared

SCRIPT = shared.ROOT / "mod/star_bar.lua"
BASE, WORK = shared.BASE, 0x10000000
HUD, VIEW, DATA, FIGHTERS, TREE, HEAP, GROUP, FILL, CHILDREN, TEXTURES, STACK = (
    WORK + n * 0x1000 for n in (2, 4, 5, 8, 16, 20, 21, 22, 23, 24, 30))
SITE, SIZE, CALL, UPDATE = 0x23BF15, 1003, 0x22E88B, 0x23C4B0
REFILL = 0x18B2B7                       # Training's "set the meter", 8 bytes
ANIMATION, FIND, TEXTURE, PLAY = 0x2B1790, 0x2AE3B0, 0x2A7BE0, 0x2B1D30
ALLOCATE, CREATE, ADD = 0x2AB410, 0x2B0E20, 0x2ADD70
ANNIE, UMBRELLA = 0x0C5219C8, 0xC691FEC9


def patch(image, **options):
    shared.SCRIPT, old = SCRIPT, shared.SCRIPT
    try:
        return shared.patch(image, **options)
    finally:
        shared.SCRIPT = old


class Game:
    def __init__(self, image):
        self.cpu = cpu = unicorn.Uc(unicorn.UC_ARCH_X86, unicorn.UC_MODE_32)
        cpu.mem_map(0, 0x1000)
        cpu.mem_map(BASE, (len(image) + 0xFFF) & ~0xFFF)
        cpu.mem_write(BASE, image)
        cpu.mem_map(WORK, 0x40000)
        self.put(HUD + 0x1C, DATA, VIEW)
        self.put(VIEW + 0x1C, TEXTURES)
        self.calls, self.known = [], {}
        for at in (ANIMATION, FIND, TEXTURE, PLAY, ALLOCATE, CREATE, ADD):
            cpu.hook_add(unicorn.UC_HOOK_CODE, self.stub, begin=BASE + at, end=BASE + at)

    def put(self, at, *values):
        self.cpu.mem_write(at, struct.pack(f"<{len(values)}I", *(v & 0xFFFFFFFF for v in values)))

    def get(self, at, count=1):
        return struct.unpack(f"<{count}I", self.cpu.mem_read(at, 4 * count))

    def number(self, at):
        return struct.unpack("<f", self.cpu.mem_read(at, 4))[0]

    def string(self, at):
        return bytes(self.cpu.mem_read(at, 64)).split(b"\0")[0]

    def stub(self, cpu, at, _size, _data):
        esp, ecx = cpu.reg_read(x86.UC_X86_REG_ESP), cpu.reg_read(x86.UC_X86_REG_ECX)
        back, *args = self.get(esp, 4)
        at -= BASE
        if at in (ANIMATION, FIND, TEXTURE):
            name = self.string(args[0])
            assert ecx == (TEXTURES if at == TEXTURE else VIEW)
            self.calls.append((at, name))
            result, clean = self.known.get(name, 0) if b"Star" in name else hash(name) & 0x7FFFFFFF, 4
        elif at == PLAY:
            self.calls.append((at, args[0]))
            result, clean = 0, 0x5C
        elif at == ALLOCATE:
            assert args[0] == 512
            cpu.mem_write(HEAP, b"\xCD" * 528)
            result, clean = HEAP, 0
            self.put(esp + 4, 0xDEAD0003)
        elif at == CREATE:
            assert ecx == VIEW and args[:2] == [HEAP, self.parent]
            assert cpu.mem_read(HEAP + 512, 16) == b"\xCD" * 16
            self.calls.append((at, bytes(cpu.mem_read(HEAP, 512))))
            self.known[self.string(HEAP + 12)] = GROUP
            self.put(GROUP + 8, HEAP)
            self.put(GROUP + 0x10, CHILDREN)
            self.put(CHILDREN, 1, FILL, 2)
            result, clean = GROUP, 8
        elif at == ADD:
            assert ecx == self.parent and args[0] == GROUP
            self.calls.append((at, cpu.mem_read(GROUP + 0x22, 1)[0]))
            result, clean = 1, 4
        cpu.reg_write(x86.UC_X86_REG_EAX, result)
        cpu.reg_write(x86.UC_X86_REG_ECX, 0xDEAD0001)       # the real calls do not keep these
        cpu.reg_write(x86.UC_X86_REG_EDX, 0xDEAD0002)
        cpu.reg_write(x86.UC_X86_REG_ESP, esp + 4 + clean)
        cpu.reg_write(x86.UC_X86_REG_EIP, back)

    def init(self):
        """The whole stock routine around the patched part."""
        self.put(STACK, WORK)
        for reg, value in ((x86.UC_X86_REG_ECX, HUD), (x86.UC_X86_REG_ESP, STACK), (x86.UC_X86_REG_EBX, 0x1234),
                           (x86.UC_X86_REG_ESI, 0x2345), (x86.UC_X86_REG_EDI, 0x3456), (x86.UC_X86_REG_EBP, 0x4567)):
            self.cpu.reg_write(reg, value)
        self.cpu.emu_start(BASE + 0x23BEC0, WORK, count=20000)
        assert [self.cpu.reg_read(r) for r in (x86.UC_X86_REG_EIP, x86.UC_X86_REG_ESP, x86.UC_X86_REG_EBX,
                x86.UC_X86_REG_ESI, x86.UC_X86_REG_EDI, x86.UC_X86_REG_EBP)] == [WORK, STACK + 4, 0x1234, 0x2345, 0x3456, 0x4567]
        return self.calls, bytes(self.cpu.mem_read(HUD, 0x1000))

    def frame(self, fighters, points=(0, 3), hunger=True):
        """One pass of the HUD's call to the hunger bar update, up to its first instruction."""
        for side in (0, 1):
            self.put(DATA + side * 12 + 0x19C, points[side])
        for i, fighter in enumerate(fighters):
            at = FIGHTERS + 0x1000 * i
            self.put(DATA + 4 * i + 0x1D4, at if fighter else 0)
            if fighter:
                self.put(at + 0xBC, fighter[0])
                self.cpu.mem_write(at + 0x1A8, struct.pack("<f", fighter[1]))
        for side in (0, 1):                                 # the picture the game looked up, five levels down
            for level in range(6):
                self.put(TREE + side * 0x800 + level * 0x100 + 0xC, TREE + side * 0x800 + (level + 1) * 0x100)
            self.put(HUD + 0x830 + 4 * side, TREE + side * 0x800 if hunger else 0)
        before = bytes(self.cpu.mem_read(FIGHTERS, 0x6000))
        regs = (x86.UC_X86_REG_EAX, x86.UC_X86_REG_EBX, x86.UC_X86_REG_ECX, x86.UC_X86_REG_EDX, x86.UC_X86_REG_ESI,
                x86.UC_X86_REG_EDI, x86.UC_X86_REG_EBP)
        values = (1, 2, HUD, 4, HUD, 6, 7)
        for reg, value in zip(regs, values):
            self.cpu.reg_write(reg, value)
        self.cpu.reg_write(x86.UC_X86_REG_ESP, STACK)
        self.calls.clear()
        self.cpu.emu_start(BASE + CALL, BASE + UPDATE, count=5000)
        assert self.cpu.reg_read(x86.UC_X86_REG_EIP) == BASE + UPDATE
        assert tuple(self.cpu.reg_read(r) for r in regs) == values
        assert self.cpu.reg_read(x86.UC_X86_REG_ESP) == STACK - 4 and self.get(STACK - 4)[0] == BASE + CALL + 5
        assert bytes(self.cpu.mem_read(FIGHTERS, 0x6000)) == before
        return list(self.calls)


@unittest.skipUnless(shared.EXE.is_file(), "game not found")
class StarBarDisplay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.stock = shared.mapped_image()
        cls.new, cls.line = patch(cls.stock)

    def test_applies_and_only_touches_its_three_places(self):
        self.assertTrue(self.line.endswith(": on"), self.line)
        changed = [i for i, (a, b) in enumerate(zip(self.stock, self.new)) if a != b]
        self.assertTrue(changed)
        self.assertTrue(all(SITE <= i < SITE + SIZE or CALL <= i < CALL + 5
                            or REFILL <= i < REFILL + 8 for i in changed))

    def test_a_changed_game_is_left_alone(self):
        for at in (SITE + 40, CALL + 1, REFILL + 2):
            other = bytearray(self.stock)
            other[at] ^= 1
            self.assertEqual(patch(bytes(other))[0], bytes(other))

    def test_a_failed_write_is_undone(self):
        for step in (1, 2, 3):
            image, line = patch(self.stock, fail=step)
            self.assertEqual(image, self.stock)
            self.assertIn("could not write", line)

    def test_a_second_launch_changes_nothing(self):
        image, line = patch(self.stock, again=True)
        self.assertEqual(image, self.new)
        self.assertIn("already applied", line)

    def test_training_refill_is_noted_for_annie_only(self):
        def refill(image, who, meter, setting, noted):
            game = Game(image)
            game.put(FIGHTERS + 0xBC, who)
            for at, value in ((0x108, meter), (0x1A0, noted)):
                game.cpu.mem_write(FIGHTERS + at, struct.pack("<f", value))
            game.cpu.reg_write(x86.UC_X86_REG_ESI, FIGHTERS)
            game.cpu.reg_write(x86.UC_X86_REG_ESP, STACK)
            game.cpu.reg_write(x86.UC_X86_REG_XMM1, struct.unpack("<I", struct.pack("<f", setting))[0])
            before = bytearray(game.cpu.mem_read(FIGHTERS, 0x1000))
            game.cpu.emu_start(BASE + REFILL, BASE + REFILL + 8, count=50)
            self.assertEqual(game.cpu.reg_read(x86.UC_X86_REG_EIP), BASE + REFILL + 8)
            self.assertEqual(game.cpu.reg_read(x86.UC_X86_REG_ESP), STACK)
            result = game.number(FIGHTERS + 0x108), game.number(FIGHTERS + 0x1A0)
            after = bytearray(game.cpu.mem_read(FIGHTERS, 0x1000))
            for blob in (before, after):
                blob[0x108:0x10C] = blob[0x1A0:0x1A4] = bytes(4)
            self.assertEqual(before, after)
            return result
        self.assertEqual(refill(self.new, ANNIE, 200, 500, 0), (500, -300))
        self.assertEqual(refill(self.new, ANNIE, 212.5, 200, -10), (200, 2.5))
        self.assertEqual(refill(self.new, UMBRELLA, 200, 500, 7), (500, 7))
        self.assertEqual(refill(self.stock, ANNIE, 200, 500, 7), (500, 7))

    def test_the_hunger_bar_is_looked_up_as_in_stock(self):
        stock, new = Game(self.stock).init(), Game(self.new).init()
        self.assertEqual(len([c for c in stock[0] if c[0] != PLAY]), 60)
        self.assertEqual(stock, new)

    def bar(self, side, value, **options):
        game = Game(self.new)
        game.parent = TREE + side * 0x800 + 0x500
        fighters = [None] * 6
        fighters[side * 3] = (ANNIE, value)
        fighters[3 - side * 3] = (UMBRELLA, 777)
        return game, fighters, game.frame(fighters, **options)

    def test_made_once_and_as_wide_as_the_bar(self):
        for side in (0, 1):
            for value in (0, 250, 500, 1000):
                game, fighters, calls = self.bar(side, value)
                self.assertEqual([c[0] for c in calls if c[0] != FIND], [CREATE, ADD])
                self.assertEqual(next(c[1] for c in calls if c[0] == ADD), 1)       # it frees its description
                self.assertEqual(game.string(HEAP + 12), b"P%d_Star_Bar" % (side + 1))
                for _ in range(2):
                    width, left = game.number(HEAP + 116 + 132 + 0x5C), game.number(HEAP + 116 + 132 + 0x4C)
                    self.assertAlmostEqual(width, value * .12, 3)
                    self.assertAlmostEqual(left, 12.8 if side == 0 else 132.8 - width, 3)
                    self.assertEqual(game.cpu.mem_read(GROUP + 0x20, 1), b"\1")
                    self.assertEqual(game.cpu.mem_read(FILL + 0xA8, 1), b"\1")
                    value = 1000 - value
                    fighters[side * 3] = (ANNIE, value)
                    self.assertEqual({c[0] for c in game.frame(fighters)}, {FIND})

    def test_the_mark_sits_at_the_half(self):
        # In the notch picture the triangles are 39.6 units from its left edge (27.3 % of 145).
        for side in (0, 1):
            game = self.bar(side, 0)[0]
            notch = HEAP + 116 + 2 * 132
            left = game.number(notch + 0x4C) - game.number(notch + 0x54)
            at = left + (39.6 if not game.get(notch + 0x7C)[0] else 145 - 39.6)
            self.assertAlmostEqual(at, 12.8 + 60, delta=1.6)

    def test_hidden_for_others(self):
        game, fighters, _ = self.bar(0, 400)
        fighters[0] = (UMBRELLA, 400)
        game.frame(fighters)
        self.assertEqual(game.cpu.mem_read(GROUP + 0x20, 1), b"\0")
        game.frame([None] * 6)
        self.assertEqual(game.cpu.mem_read(GROUP + 0x20, 1), b"\0")
        fighters[0], fighters[1] = (UMBRELLA, 0), (ANNIE, 100)
        game.frame(fighters, points=(1, 3))
        self.assertEqual(game.cpu.mem_read(GROUP + 0x20, 1), b"\1")

    def test_no_hunger_bar_in_the_layout(self):
        self.assertEqual({c[0] for c in self.bar(0, 400, hunger=False)[2]}, {FIND})


if __name__ == "__main__":
    unittest.main()
