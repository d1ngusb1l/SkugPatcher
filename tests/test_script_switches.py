"""The memory scripts follow their switches in SkugMoves' settings.txt.

    SKUG_GAME=path/to/game python tests/test_script_switches.py

Needs the lupa (Lua 5.4) and unicorn packages.
"""

from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_shadow_rotation as shared  # noqa: E402
import test_undizzy_display as display  # noqa: E402

# script: what it does with (everything on, its line on), (on, no line), (on, off), (everything off, on)
SWITCHES = {"undizzy_drain.lua": ("negative-undizzy-drain", (True, True, False, False)),
            "undizzy_display.lua": ("undizzy-display", (True, True, False, False)),
            # The star bar belongs to a patch that is off unless chosen.
            "star_bar.lua": ("annie.star-bar", (True, False, False, False))}


@unittest.skipUnless(shared.EXE.is_file(), "game not found")
class SwitchTest(unittest.TestCase):
    def test_switches(self):
        stock = bytes(shared.mapped_image())
        old = display.SCRIPT
        self.addCleanup(setattr, display, "SCRIPT", old)
        for script, (key, expected) in SWITCHES.items():
            display.SCRIPT = shared.ROOT / "mod" / script
            lines = [f"everything = on\r\n{key} = on\r\n", "everything = on\r\n", f"everything = on\r\n{key} = off\r\n",
                     f"{key} = on\r\neverything = off\r\n"]
            for settings, on in zip(lines, expected):
                image, log = display.patch_with(stock, settings.encode())
                self.assertEqual(image != stock, on, (script, settings, log))
                self.assertTrue(log.endswith(": on" if on else ": off in settings.txt"), log)


if __name__ == "__main__":
    unittest.main()
