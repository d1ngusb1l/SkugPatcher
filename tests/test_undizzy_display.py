"""Offline checks of mod/undizzy_display.lua against the real executable.

    SKUG_GAME=path/to/game python tests/test_undizzy_display.py

Needs the lupa (Lua 5.4) and unicorn packages. The stock and patched routine that updates the
combo counter run side by side; the game's own calls (find, format, set and create a text) are stubs.
"""

import itertools
import os
from pathlib import Path
import random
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

SCRIPT = shared.ROOT / "mod/undizzy_display.lua"
SITE, END, SIZE = 0x2351A3, 0x2353F4, 593
BASE, WORK = shared.BASE, 0x10000000
FRAME, EBX, HUD, COUNTS, SEEN, LIST, FIGHTERS, VIEW, LABEL, TEXT, STACK = (
    WORK + n * 0x1000 for n in (1, 2, 3, 4, 5, 6, 8, 16, 17, 18, 30))
FIND, FORMAT, SET, SETTING = 0x2AE3B0, 0x4E910, 0x2AA7B0, 0x85EBE8
ALLOCATE, CREATE, ADD = 0x2AB410, 0x2B0E20, 0x2ADD70
GROUP, HEAP = WORK + 0x13000, WORK + 0x14000


def patch(image, **options):
    shared.SCRIPT, old = SCRIPT, shared.SCRIPT
    try:
        return shared.patch(image, **options)
    finally:
        shared.SCRIPT = old


def patch_with(image, settings):
    """patch() with a SkugMoves settings file in place."""
    memory, lines = bytearray(image), []
    lua = shared.lua54.LuaRuntime(encoding=None)

    def write(at, size, data):
        memory[int(at) - BASE:int(at) - BASE + int(size)] = data
        return True
    env = lua.globals()
    env[b"CCLib"] = lua.table_from({
        b"work_dir": b"game", b"getGameBaseAddress": lambda: float(BASE), b"writeAddressString": write,
        b"readAddressString": lambda at, size: bytes(memory[int(at) - BASE:int(at) - BASE + int(size)])})
    env[b"print"] = lambda text: lines.append(text.decode())
    env[b"settings"] = settings
    lua.execute(b"""local open = io.open
        io.open = function(path, mode)
            if path ~= "game\\\\mods\\\\SkugMoves\\\\settings.txt" then return nil end
            local file = assert(io.tmpfile()); file:write(settings); file:seek("set"); return file
        end""")
    lua.execute(SCRIPT.read_bytes())
    env[b"Mod"][b"launch"]()
    return bytes(memory), lines[-1]


def run(image, side, fighters, counts=(0, 0), seen=(0,) * 6, text=b"0", label=True, group=True, setting=0):
    """fighters: 6 of None or (side, hits, hit id, undizzy). Returns (state the game sees next, display)."""
    cpu = unicorn.Uc(unicorn.UC_ARCH_X86, unicorn.UC_MODE_32)
    cpu.mem_map(BASE, (len(image) + 0xFFF) & ~0xFFF)
    cpu.mem_write(BASE, image)
    cpu.mem_map(WORK, 0x40000)
    put = lambda at, *values: cpu.mem_write(at, struct.pack(f"<{len(values)}I", *(v & 0xFFFFFFFF for v in values)))
    get = lambda at, n=1: struct.unpack(f"<{n}I", cpu.mem_read(at, 4 * n))
    put(EBX + 8, side, COUNTS, SEEN, LIST)
    put(COUNTS, *counts)
    put(SEEN, *seen)
    put(FRAME - 0x1CC, side)
    put(FRAME - 0x1C8, HUD)
    put(FRAME - 0x1DC, COUNTS)
    put(HUD + 0x594, VIEW)
    put(BASE + SETTING, setting)
    put(LABEL + 0xC0, TEXT if text is not None else 0)
    cpu.mem_write(TEXT, (text or b"") + b"\0")
    cpu.mem_write(LABEL + 0x20, b"\x07")
    before = {}
    for i, fighter in enumerate(fighters):
        put(LIST + 4 * i, FIGHTERS + 0x1000 * i if fighter else 0)
        if fighter:
            at = FIGHTERS + 0x1000 * i
            cpu.mem_write(at + 0x64, struct.pack("<f", fighter[0]))
            put(at + 0x36C, fighter[1])
            cpu.mem_write(at + 0x33D, bytes([fighter[2]]))
            cpu.mem_write(at + 0x98, struct.pack("<f", fighter[3]))
    before = bytes(cpu.mem_read(FIGHTERS, 0x6000))
    calls = []

    def string(at):
        return bytes(cpu.mem_read(at, 16)).split(b"\0")[0]

    def stub(_cpu, at, _size, _data):
        esp = cpu.reg_read(x86.UC_X86_REG_ESP)
        back, *args = get(esp, 4)
        ecx = cpu.reg_read(x86.UC_X86_REG_ECX)
        clean = 0
        if at == BASE + FIND:
            assert ecx == VIEW
            wanted = string(args[0])
            calls.append(("find", wanted))
            result, clean = (LABEL if label else 0) if b"Undizzy" in wanted else GROUP if group else 0, 4
        elif at == BASE + ALLOCATE:
            assert args[0] == 160
            cpu.mem_write(HEAP, b"\xCD" * 176)
            result = HEAP
        elif at == BASE + CREATE:
            assert ecx == VIEW and args[:2] == [HEAP, GROUP]
            assert cpu.mem_read(HEAP + 160, 16) == b"\xCD" * 16
            calls.append(("create", bytes(cpu.mem_read(HEAP, 160))))
            put(LABEL + 0xC0, 0)
            result, clean = LABEL, 8
        elif at == BASE + ADD:
            assert ecx == GROUP and args[0] == LABEL
            calls.append(("add", cpu.mem_read(LABEL + 0x22, 1)[0]))
            result, clean = 1, 4
        elif at == BASE + FORMAT:
            assert string(args[1]) == b"%d"
            value = b"%d" % struct.unpack("<i", struct.pack("<I", args[2]))
            assert len(value) < 12
            cpu.mem_write(args[0], value + b"\0")
            result = len(value)
        elif at == BASE + SET:
            assert ecx == LABEL and args[1] == 0
            calls.append(("set", string(args[0])))
            result, clean = 1, 8
        else:
            return
        cpu.reg_write(x86.UC_X86_REG_EAX, result)
        cpu.reg_write(x86.UC_X86_REG_ECX, 0xDEAD0001)  # the real calls do not keep these
        cpu.reg_write(x86.UC_X86_REG_EDX, 0xDEAD0002)
        cpu.reg_write(x86.UC_X86_REG_ESP, esp + 4 + clean)
        cpu.reg_write(x86.UC_X86_REG_EIP, back)

    for at in (FIND, FORMAT, SET, ALLOCATE, CREATE, ADD):
        cpu.hook_add(unicorn.UC_HOOK_CODE, stub, begin=BASE + at, end=BASE + at)
    for reg, value in ((x86.UC_X86_REG_EAX, LIST), (x86.UC_X86_REG_EBX, EBX), (x86.UC_X86_REG_ECX, 3 - side),
                       (x86.UC_X86_REG_EDX, 0), (x86.UC_X86_REG_ESI, SEEN), (x86.UC_X86_REG_EDI, HUD),
                       (x86.UC_X86_REG_EBP, FRAME), (x86.UC_X86_REG_ESP, STACK)):
        cpu.reg_write(reg, value)
    # On through the game's own code after the loop, up to where the hit count is known.
    cpu.emu_start(BASE + SITE, BASE + 0x235459, count=5000)
    assert cpu.reg_read(x86.UC_X86_REG_EIP) == BASE + 0x235459
    assert bytes(cpu.mem_read(FIGHTERS, 0x6000)) == before
    state = (get(COUNTS, 2), get(SEEN, 6), get(FRAME - 0x1D8),
             *(cpu.reg_read(r) for r in (x86.UC_X86_REG_EAX, x86.UC_X86_REG_EBX, x86.UC_X86_REG_ESI,
                                         x86.UC_X86_REG_EDI, x86.UC_X86_REG_EBP, x86.UC_X86_REG_ESP)))
    return state, (cpu.mem_read(LABEL + 0x20, 1)[0], calls)


@unittest.skipUnless(shared.EXE.is_file(), "game not found")
class UndizzyDisplay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.stock = shared.mapped_image()
        cls.patched, cls.line = patch(cls.stock)

    def show(self, *args, **options):
        return run(self.patched, *args, **options)[1]

    def test_only_the_loop_changes(self):
        self.assertTrue(self.line.endswith(": on"), self.line)
        changed = {i for i, (a, b) in enumerate(zip(self.stock, self.patched)) if a != b}
        self.assertLessEqual(changed, set(range(SITE, END)))

    def test_the_counter_counts_as_stock(self):
        rng = random.Random(1)
        for _ in range(400):
            fighters = [rng.choice([None, (rng.choice([1, 2]), rng.choice([0, 0, 1, 2, 14]), rng.randrange(3), 50.0)])
                        for _ in range(6)]
            case = (rng.choice([1, 2]), fighters, (rng.randrange(20), rng.randrange(20)),
                    [rng.randrange(3) for _ in range(6)])
            stock = run(self.stock, *case)[0]
            for made in ({}, {"label": False}, {"label": False, "group": False}):
                self.assertEqual(stock, run(self.patched, *case, **made)[0], case)

    def test_value(self):
        other = (1, 0, 0, 99.0)
        for value, text in ((135.0, b"135"), (240.0, b"240"), (12.9, b"12"), (0.0, b"0"), (-130.0, b"-130")):
            fighters = [other, None, None, (2, 5, 9, value), None, None]
            seen, calls = self.show(1, fighters, text=b"7")
            self.assertEqual((seen, calls), (1, [("find", b"P1_Undizzy"), ("set", text)]))
        fighters = [(1, 5, 9, 60.0), None, None, (2, 0, 0, 1.0), None, None]
        self.assertEqual(self.show(2, fighters)[1], [("find", b"P2_Undizzy"), ("set", b"60")])

    def test_same_text_is_not_set_again(self):
        fighters = [None] * 3 + [(2, 5, 9, 60.0), None, None]
        self.assertEqual(self.show(1, fighters, text=b"60"), (1, [("find", b"P1_Undizzy")]))
        self.assertEqual(self.show(1, fighters, text=b"6")[1][-1], ("set", b"60"))
        self.assertEqual(self.show(1, fighters, text=None)[1][-1], ("set", b"60"))

    def test_point_character_first_then_the_assist(self):
        assist = (2, 3, 1, 20.0)
        self.assertEqual(self.show(1, [None] * 3 + [(2, 5, 9, 60.0), assist, None])[1][-1], ("set", b"60"))
        self.assertEqual(self.show(1, [None] * 3 + [(2, 0, 9, 60.0), assist, None])[1][-1], ("set", b"20"))

    def test_shown_only_with_the_counter(self):
        for hits, seen_id, count, shown in ((0, 0, 9, 0), (1, 0, 0, 0), (2, 0, 0, 1), (2, 9, 2, 1), (1, 9, 1, 0)):
            fighters = [None] * 3 + [(2, hits, 9, 60.0), None, None]
            options = dict(counts=(0, count), seen=(0, 0, 0, seen_id, 0, 0))
            self.assertEqual(self.show(1, fighters, **options)[0], shown, (hits, seen_id, count))
            self.assertEqual(self.show(1, fighters, setting=2, **options)[0], 0)

    def test_a_new_hud_gets_the_text_once(self):
        for side, middle in ((1, 200.5), (2, 129.5)):
            fighters = [(3 - side, 5, 9, 60.0)] + [None] * 5
            seen, calls = self.show(side, fighters, label=False)
            self.assertEqual(seen, 1)
            self.assertEqual([call[0] for call in calls], ["find", "find", "create", "add", "set"])
            self.assertEqual(calls[1][1], b"P%d_Combo" % side)
            text = calls[2][1]
            self.assertEqual((text[:4], text[12:76]), (b"LBLG", (b"P%d_Undizzy" % side).ljust(64, b"\0")))
            self.assertEqual(struct.unpack("<I", text[4:8])[0], len(text))
            self.assertEqual(struct.unpack("<6f", text[76:100]), (middle, 188, 80, 14, 160, 28))
            self.assertEqual(struct.unpack("<2I", text[112:120]), (18, 0xFFFFFFFF))
            self.assertEqual(calls[3][1], 1)  # the text frees its own description
            self.assertEqual(calls[4], ("set", b"60"))
        self.assertEqual(self.show(1, [None] * 6, label=False)[0], 0)

    def test_without_the_counters_group_nothing_happens(self):
        fighters = [None] * 3 + [(2, 5, 9, 60.0), None, None]
        self.assertEqual(self.show(1, fighters, label=False, group=False),
                         (7, [("find", b"P1_Undizzy"), ("find", b"P1_Combo")]))

    def test_settings_turn_it_off(self):
        settings = b"\xEF\xBB\xBFeverything = %s\r\n\r\n# undizzy-display = off\r\nUndizzy-Display=%s\r\nann.one = off\r\n"
        for values, on in (((b"on", b"on"), True), ((b"on", b"OFF"), False), ((b"off", b"on"), False)):
            image, line = patch_with(self.stock, settings % values)
            self.assertEqual((image == self.patched, image == self.stock), (on, not on))
            self.assertTrue(line.endswith(": on" if on else ": off in settings.txt"), line)

    def test_a_failed_write_leaves_the_game_as_it_was(self):
        image, line = patch(self.stock, fail=1)
        self.assertEqual(image, self.stock)
        self.assertIn("off", line)

    def test_twice_is_once(self):
        image, line = patch(self.stock, again=True)
        self.assertEqual(image, self.patched)
        self.assertIn("already", line)

    def test_another_change_is_respected(self):
        other = bytearray(self.stock)
        other[SITE + 100] ^= 1
        image, line = patch(bytes(other))
        self.assertEqual(image, bytes(other))
        self.assertIn("left alone", line)


if __name__ == "__main__":
    unittest.main()
