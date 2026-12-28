"""Offline checks of mod/reverse_directions.lua against the real executable.

    SKUG_GAME=path/to/game python tests/test_reverse_directions.py

Needs the lupa (Lua 5.4) and unicorn packages. The Lua script patches a relocated
image of SkullGirls.exe, then the game's own input and condition routines run from it.
"""

import os
from pathlib import Path
import random
import struct
import tempfile
import unittest

try:
    from lupa import lua54
    import unicorn
    from unicorn import x86_const as x86
except ImportError as error:
    raise unittest.SkipTest("needs the lupa and unicorn packages") from error

from test_undizzy_drain import BASE, EXE, mapped_image

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "mod/reverse_directions.lua"
BRANCH, SPARE, CALL = range(0x98671, 0x98673), range(0x986E7, 0x98726), range(0x98731, 0x98736)
MATCH, STEP_CALL = range(0x6E000, 0x6E0A4), range(0x6DDE3, 0x6DDE8)
MIRROR_TABLE, TRANSITION = 0x3E7C98, 0x988A1
MIRROR = [4, 3, 2, 1, 0, 7, 6, 5, 8]
BACK, FORWARD, ANY = (4, 3, 5), (0, 7, 1), 10
ACTOR, RING, PACKET, STACK, CONDITION = 0x10000000, 0x10001000, 0x10002000, 0x10010000, 0x10003000


def patch(image, fail=0, again=False):
    """Run the script on an image; return (image, log line)."""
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


class Game:
    """The input routine at 0x985C0, run on one made-up character."""

    def __init__(self, image):
        self.cpu = cpu = unicorn.Uc(unicorn.UC_ARCH_X86, unicorn.UC_MODE_32)
        cpu.mem_map(0, 0x1000)  # fs:[0], the exception list
        cpu.mem_map(BASE, (len(image) + 0xFFF) & ~0xFFF)
        cpu.mem_write(BASE, bytes(image))
        cpu.mem_write(BASE + 0x85D9AC, b"\1")  # stop after the input is stored, before the state's own checks
        cpu.mem_map(ACTOR, 0x20000)

    def store(self, direction, lag, facing=1.0, mode=0, point=1.0, slot=0, slots=16, packet=True):
        cpu = self.cpu
        cpu.mem_write(ACTOR, bytes(0x1000))
        for variable, value in ((141, lag), (56, facing), (27, point)):
            cpu.mem_write(ACTOR + 4 * variable, struct.pack("<f", value))
        cpu.mem_write(ACTOR + 0x3B4, struct.pack("<IIII", RING, RING + 28 * slots, RING + 28 * slots, slot))
        cpu.mem_write(RING, bytes([8, 10, 10, *[4] * 15, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0]) * slots)
        record = bytes([direction, 10, 10, *[0, 3, 4] * 5, 0, 0, 0]) + bytes(7)
        cpu.mem_write(PACKET, record)
        cpu.mem_write(BASE + 0x85D9AD, bytes([mode]))
        cpu.mem_write(STACK, struct.pack("<III", 0x5000, PACKET if packet else 0, 0))
        registers = {x86.UC_X86_REG_EBX: 0x11, x86.UC_X86_REG_ESI: 0x22, x86.UC_X86_REG_EDI: 0x33, x86.UC_X86_REG_EBP: 0x44}
        for name, value in {**registers, x86.UC_X86_REG_ESP: STACK, x86.UC_X86_REG_ECX: ACTOR}.items():
            cpu.reg_write(name, value)
        cpu.emu_start(BASE + 0x985C0, 0x5000, count=20000)
        assert cpu.reg_read(x86.UC_X86_REG_EIP) == 0x5000
        assert all(cpu.reg_read(name) == value for name, value in registers.items())
        assert bytes(cpu.mem_read(PACKET, 28)) == record  # the shared packet is never changed
        # The character, its input history, and the caller's stack position.
        return (bytes(cpu.mem_read(ACTOR, 0x400)), bytes(cpu.mem_read(RING, 28 * slots)), cpu.reg_read(x86.UC_X86_REG_ESP))

    def newest(self, result):
        actor, ring, _ = result
        at = 28 * struct.unpack_from("<I", actor, 0x3C0)[0]
        return ring[at:at + 28]


    def matches(self, steps, history, lag=-1.0, facing=1.0, enemy=1.0, transition=False, start=0, count=1, extra=None):
        """Run the condition matcher at 0x6DC00. history = input records, newest first.

        A step is (three directions, not held, hold, facing test, buttons).
        """
        cpu, slots, at = self.cpu, 16, CONDITION
        cpu.mem_write(ACTOR, bytes(0x1000))
        for variable, value in ((141, lag), (56, facing), (23, enemy)):
            cpu.mem_write(ACTOR + 4 * variable, struct.pack("<f", value))
        records = [history[min(i, len(history) - 1)] for i in range(slots)]
        cpu.mem_write(RING, b"".join(bytes([d, 10, 10, *b]) + bytes(10) for d, b in reversed(records)))
        cpu.mem_write(ACTOR + 0x3B4, struct.pack("<IIII", RING, RING + 28 * slots, RING + 28 * slots, slots - 1))
        cpu.mem_write(at, bytes(0x800))
        def put(place, test_at, step):
            directions, released, hold, test, buttons = step
            cpu.mem_write(place, bytes([*directions, *buttons]) + struct.pack("<HBxxxI", hold, released, test_at if test else 0))
            if test:  # an earlier test that always passes, then FACINGDIR ==/!= FACINGTOENEMY
                for i, (left, right, opcode) in enumerate(((141, 141, 0x12), (56, 23, {"==": 0x12, "!=": 0x15}[test]))):
                    cpu.mem_write(test_at + 0x40 * i, struct.pack("<6IBxxxII", 1, left, 0, 0, 1, right, 1, 0 if i else test_at + 0x40, opcode))
        for i, step in enumerate(steps):
            put(at + 0x100 + 28 * i, at + 0x200 + 0x80 * i, step)
        if extra:
            put(at + 0x80, at + 0x780, extra)
        cpu.mem_write(at, struct.pack("<HHIIII", len(steps), count, 0, at + 0x100, at + 0x100 + 28 * len(steps), at + 0x80 if extra else 0))
        back = BASE + TRANSITION if transition else 0x5000
        cpu.mem_write(STACK, struct.pack("<7I", back, ACTOR + 0x3B4, start, facing == 1.0, ACTOR, STACK + 0x40, STACK + 0x44))
        registers = {x86.UC_X86_REG_EBX: 0x11, x86.UC_X86_REG_ESI: 0x22, x86.UC_X86_REG_EDI: 0x33, x86.UC_X86_REG_EBP: 0x44}
        for name, value in {**registers, x86.UC_X86_REG_ESP: STACK, x86.UC_X86_REG_ECX: at}.items():
            cpu.reg_write(name, value)
        cpu.mem_write(STACK + 0x40, bytes(8))
        cpu.emu_start(BASE + 0x6DC00, back, count=200000)
        assert cpu.reg_read(x86.UC_X86_REG_EIP) == back and cpu.reg_read(x86.UC_X86_REG_ESP) == STACK + 28
        assert all(cpu.reg_read(name) == value for name, value in registers.items())
        return bool(cpu.reg_read(x86.UC_X86_REG_EAX) & 0xFF), bytes(cpu.mem_read(STACK + 0x40, 8))

    def held(self, step, **options):
        """The directions (0 = towards the side the character faces) that pass a one-step condition."""
        return {d for d in range(9) if self.matches(
            [step], [(d if options.get("facing", 1.0) == 1.0 else MIRROR[d], NO_BUTTONS)], **options)[0]}


NO_BUTTONS = [4] * 15
def step(*directions, released=0, hold=0, test=None, buttons=None):
    return (tuple(directions) + (ANY,) * 2)[:3], released, hold, test, buttons or [ANY] * 15


@unittest.skipUnless(EXE.is_file(), "game not found")
class ReverseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.image = bytes(mapped_image())
        cls.patched, cls.log = patch(cls.image)
        cls.stock, cls.new = Game(cls.image), Game(cls.patched)

    CASES = [dict(facing=f, mode=m, point=p, slot=s) for f in (1.0, -1.0) for m in (0, 1) for p in (0.0, 1.0) for s in (0, 15)]

    def test_applied(self):
        self.assertTrue(self.log.endswith("Reversed directions: on"), self.log)
        changed = {i for i, (a, b) in enumerate(zip(self.image, self.patched)) if a != b}
        self.assertTrue(changed <= {*MATCH, *STEP_CALL, *BRANCH, *SPARE, *CALL})

    def test_no_or_positive_lag_is_stock(self):
        for case in self.CASES:
            for lag in (0.0, 3.0, 10.0):
                for direction in range(9):
                    self.assertEqual(self.new.store(direction, lag, **case), self.stock.store(direction, lag, **case))

    def test_negative_lag_reverses_every_direction(self):
        for case in self.CASES:
            for direction in range(9):
                got = self.new.store(direction, -1.0, **case)
                # Same as the stock game receiving the reversed stick, spin counters included.
                self.assertEqual(got, self.stock.store(MIRROR[direction], -1.0, **case))
                self.assertEqual(self.new.newest(got)[0], MIRROR[direction])

    # Every guard condition shape in the stock data of all 18 characters. "==" is facing the enemy.
    GUARDS = [(d, "==") for d in (BACK, (3,), (5,))] + [(d, "!=") for d in (FORWARD, (1,), (7,))]

    def sides(self):
        for facing in (1.0, -1.0):
            yield "==", dict(facing=facing, enemy=facing)
            yield "!=", dict(facing=facing, enemy=-facing)

    def test_guard_conditions_swap_forward_and_back(self):
        for directions, test in self.GUARDS:
            for side, where in self.sides():
                for transition in (False, True):
                    for released in (0, 1):
                        one = step(*directions, released=released, test=test)
                        accepted = {MIRROR[d] for d in directions}
                        accepted = set(range(9)) - accepted if released else accepted
                        self.assertEqual(self.new.held(one, transition=transition, **where), accepted if side == test else set())

    def test_straight_direction_guards_in_jump_startup_but_walks_stay(self):
        for direction, test in ((4, "=="), (0, "!=")):
            for side, where in self.sides():
                if side != test:
                    continue
                one = step(direction, test=test)
                self.assertEqual(self.new.held(one, transition=False, **where), {MIRROR[direction]})
                self.assertEqual(self.new.held(one, transition=True, **where), {direction})

    def test_other_conditions_are_stock(self):
        others = [step(*BACK), step(4), step(0), step(2, 1, 3), step(9), step(2, 1, 3, test="!="), step(9, test="!="),
                  step(*BACK, test="==", buttons=[4] * 15), step(*FORWARD, test="==", buttons=[4] * 15)]
        for one in others:
            for _, where in self.sides():
                for transition in (False, True):
                    self.assertEqual(self.new.held(one, transition=transition, **where), self.stock.held(one, transition=transition, **where))

    def test_guards_without_the_vial_are_stock(self):
        for directions, test in self.GUARDS + [((4,), "=="), ((0,), "!=")]:
            for lag in (0.0, 5.0):
                for _, where in self.sides():
                    one = step(*directions, test=test)
                    self.assertEqual(self.new.held(one, lag=lag, **where), self.stock.held(one, lag=lag, **where))

    def test_input_sequences_match_the_stock_routine(self):
        rng, hits = random.Random(1), 0
        def some_step():
            return step(*rng.choice([(2,), (1,), (0,), (3, 4), (9,), (2, 1, 3)]), released=rng.random() < 0.2,
                        hold=rng.choice([0, 0, 0, 1, 2]), test=rng.choice([None, None, "=="]))
        for _ in range(6000):
            steps = [some_step() for _ in range(rng.randint(1, 4))]
            history = [(rng.choice([0, 1, 2, 2, 3, 8]), NO_BUTTONS) for _ in range(12)]
            options = dict(facing=rng.choice([1.0, -1.0]), start=rng.randint(0, 3), count=rng.randint(0, 4),
                           lag=0.0 if len(steps) == 1 else rng.choice([0.0, -1.0]), extra=some_step() if rng.random() < 0.2 else None)
            got = self.new.matches(steps, history, **options)
            self.assertEqual(got, self.stock.matches(steps, history, **options))
            hits += got[0] and len(steps) > 1
        self.assertGreater(hits, 200)

    def test_frame_without_input(self):
        self.assertEqual(self.new.store(0, -1.0, packet=False), self.stock.store(0, -1.0, packet=False))

    def test_second_launch_is_harmless(self):
        twice, log = patch(self.image, again=True)
        self.assertIn("already applied", log)
        self.assertEqual(twice, self.patched)

    def test_other_versions_and_other_mods_are_left_alone(self):
        pe = struct.unpack_from("<I", self.image, 0x3C)[0]
        for at in (0, pe + 8, pe + 80, MATCH[0], MATCH[-1], STEP_CALL[1], MIRROR_TABLE, BRANCH[0], SPARE[0], SPARE[-1], CALL[0], CALL[-1]):
            image = bytearray(self.image)
            image[at] ^= 1
            result, log = patch(bytes(image))
            self.assertEqual(result, bytes(image))
            self.assertIn("left alone", log)

    def test_refused_writes_leave_the_game_code_stock(self):
        for step in range(1, 6):
            result, log = patch(self.image, step)
            self.assertIn("could not write", log)
            self.assertEqual(result, self.image)


if __name__ == "__main__":
    unittest.main()
