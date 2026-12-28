import os
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "patcher"))
import compile_preset as cp


@unittest.skipUnless(os.environ.get("SKUG_MOTOR_RUNNER"), "requires Motor Brigade runner")
class MotorBrigade(unittest.TestCase):
    def test_final_bike(self):
        reader = cp.load_reader(cp.default_reader())
        a = cp.Asset(reader, Path(os.environ["SKUG_MOTOR_RUNNER"]), "parasoul")
        hits, spawns = [], []
        sprites, offset = reader.frame_table(a.foit, a.art_size)
        reader.read_move_table(reader.Cursor(a.foit, offset), len(a.foit), len(sprites), True,
                               hit_catalog=hits, spawn_catalog=spawns)
        self.assertEqual([(s["frame"], s["childSelector"]) for s in spawns
                          if s["state"] == "s.Phalanx" and s["childSelector"] in (60, 69)],
                         [(8, 60), (11, 60), (14, 60), (17, 60), (20, 60), (23, 69)])
        self.assertEqual([s["state"] for s in spawns if s["childSelector"] == 69], ["s.Phalanx"])
        self.assertTrue(any(s["state"] == "s.SoldierCall_Point" and s["childSelector"] == 45
                            for s in spawns))
        tables, end = cp.foit_structure.walk(reader, a.foit, a.art_size)
        self.assertEqual(end, len(a.foit))
        self.assertEqual([s["name"] for s in tables[-1]["states"]][-4:],
                         ["Grab", "GrabLoop", "Slam", "SlamLoop"])

        def contact(child):
            h, = [h for h in hits if h["entityPath"] == ((child, ""),)]
            return a.foit[h["offset"]:h["offset"] + h["size"]]

        special, final = contact(45), contact(69)
        self.assertEqual(special[:2], bytes([13, 0]))
        self.assertEqual(final, bytes([28, 0]) + special[2:11] + bytes(5) + special[16:])
