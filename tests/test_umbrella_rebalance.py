"""Offline tests for the Umbrella rebalance pass, against the stock game files.

    py -3 tests/test_umbrella_rebalance.py

Set SKUG_GAME to a game folder holding stock data01 (default: the
workspace's runtime/runner). The module is skipped when it is missing.
"""

import copy
import json
import os
from pathlib import Path
import struct
import sys
import unittest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "patcher"))

GAME = Path(os.environ.get("SKUG_GAME", ROOT.parent / "runtime" / "runner"))
PRESETS = sorted((ROOT / "presets" / "umbrella").glob("*.preset.json"))
STOCK_SHA = "00eaf6d0da8205a5babdbc400062ff7192c0c6ac6f87d31a926704dd0618686b"

_cache = {}


def env():
    """(reader, asset, compile_preset, umbrella_rebalance, stage_stun), loaded once."""
    if not _cache:
        import compile_preset
        import umbrella_rebalance
        import stage_stun
        from discover_hits import default_reader, load_reader
        reader = load_reader(default_reader())
        asset = compile_preset.Asset(reader, GAME, "umbrella")
        _cache.update(reader=reader, asset=asset, cp=compile_preset, ur=umbrella_rebalance, ss=stage_stun)
    return _cache


def preset(only=None):
    """All shipped presets as one, with only the named sections enabled (None = as shipped)."""
    data = {}
    for path in PRESETS:
        for key, value in json.loads(path.read_text(encoding="utf-8")).items():
            if key not in data or not isinstance(value, dict):
                data[key] = value
                continue
            # Two moves share a section: join their targets, everything else has to agree.
            for name, item in value.items():
                if isinstance(item, list) and item != data[key][name]:
                    data[key][name] = data[key][name] + item
                elif item != data[key][name]:
                    raise ValueError(f"{path.name}: {key}.{name} differs from the other preset")
    if only is not None:
        for key, value in data.items():
            if isinstance(value, dict) and "enabled" in value:
                value["enabled"] = key in only
    return data


class Staged:
    """Compile and stage the preset; expose stock and staged hits and frame parts."""

    def __init__(self, data):
        e = env()
        self.asset = e["asset"]
        self.patch = e["ur"].compile_rebalance_pass(self.asset, data)
        self.patch = {"version": 1, "foitSha256": self.asset.sha256,
                      **{k: v for k, v in self.patch.items() if v or k == "edits"}}
        empty = not any(v for k, v in self.patch.items() if isinstance(v, list))
        # The stager refuses an empty patch; an all-disabled pass simply leaves the FOIT stock.
        self.foit = self.asset.foit if empty else e["ss"].stage(e["reader"], self.asset.foit,
                                                                self.asset.art_size, self.patch)
        self.stock_hits = e["ur"].hits(self.asset)
        self.hits = e["ur"].hits_of(e["reader"], self.foit, self.asset.art_size)
        self.stock_parts = self.asset.parts
        import frame_scripts
        self.parts = frame_scripts.catalog(e["reader"], self.foit, self.asset.art_size)


def hit_key(hit):
    return (tuple(tuple(x) for x in hit["entityPath"]), hit["state"], hit["frame"], hit["part"])


def field(foit, hit, offset, fmt="<H"):
    return struct.unpack_from(fmt, foit, hit["offset"] + offset)[0]


@unittest.skipUnless((GAME / "data01").is_dir(), f"stock game not found at {GAME}")
class FrameworkTest(unittest.TestCase):
    def test_kind_registered(self):
        self.assertIn("umbrella-rebalance-pass", env()["cp"].KINDS)

    def test_unknown_section_rejected(self):
        data = preset(only=[])
        data["notASection"] = {"enabled": True}
        with self.assertRaises(env()["cp"].PresetError):
            env()["ur"].compile_rebalance_pass(env()["asset"], data)

    def test_all_disabled_is_stock(self):
        staged = Staged(preset(only=[]))
        self.assertEqual(staged.foit, staged.asset.foit)


RETINA = {("RETINA_REFLECTOR", "Shield_Loop"): 75, ("RETINA_REFLECTOR", "Shield_Collision_Explosion"): 250,
          ("UMBRELLA_SUPER_RETINA_REFLECTOR_EYEBALL", "Eyeball_Stuck_Explode"): 50,
          ("", "s.Retina_Reflector_Physical"): 250, ("", "s.Retina_Reflector_Lens_LM"): 250,
          ("", "s.Retina_Reflector_Lens_MH"): 250, ("", "s.Retina_Reflector_Lens_LH"): 250}


def entity(hit):
    return hit["entityPath"][-1][1] if hit["entityPath"] else ""


@unittest.skipUnless((GAME / "data01").is_dir(), f"stock game not found at {GAME}")
class RetinaChipTest(unittest.TestCase):
    def test_retina_chip_halved(self):
        staged = Staged(preset(only=["retinaChip"]))
        stock = {hit_key(h): field(staged.asset.foit, h, 9) for h in staged.stock_hits}
        seen = set()
        for h in staged.hits:
            chip = field(staged.foit, h, 9)
            want = RETINA.get((entity(h), h["state"]))
            if want is not None and stock[hit_key(h)]:
                self.assertEqual(chip, want, hit_key(h))
                seen.add((entity(h), h["state"]))
            else:
                self.assertEqual(chip, stock[hit_key(h)], hit_key(h))
        self.assertEqual(seen, set(RETINA))


def f32(bits):
    return struct.unpack("<f", struct.pack("<I", bits))[0]


def v116_constants(parts, state):
    """[(frame, part, index, opcode, constant)] for constant writes to v116 in a root state."""
    out = []
    for p in parts:
        if p["entityPath"] != () or p["state"] != state:
            continue
        for i, e in enumerate(p["expressions"]):
            if not e["comparison"] and tuple(e["destination"]) == (1, 116) and e["left"][0] == 0:
                out.append((p["frame"], p["part"], i, e["opcode"], round(f32(e["left"][1]), 3)))
            elif not e["comparison"] and tuple(e["destination"]) == (1, 116) and e["right"][0] == 0 and e["opcode"] == 4:
                out.append((p["frame"], p["part"], i, e["opcode"], round(f32(e["right"][1]), 3)))
    return out


DAMAGE_STATES = ("BiteGrab_Success_Chew_Loop", "BiteHitgrab_Chomp_Branch", "BiteHitgrab_Success")
DAMAGE_HIT_STATES = ("s.BiteHitgrab", "s.BiteGrab")


@unittest.skipUnless((GAME / "data01").is_dir(), f"stock game not found at {GAME}")
class DamageTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.staged = Staged(preset(only=["grinderTwisterDamage"]))

    def test_grinder_twister_damage_scaled(self):
        s = self.staged
        stock = {hit_key(h): field(s.asset.foit, h, 7) for h in s.stock_hits}
        changed = 0
        for h in s.hits:
            dmg = field(s.foit, h, 7)
            if entity(h) == "" and (h["state"] in DAMAGE_HIT_STATES or h["state"].startswith(("BiteHitgrab_", "BiteGrab_"))):
                self.assertEqual(dmg, int(stock[hit_key(h)] * 0.45 + 0.5), hit_key(h))
                changed += dmg != stock[hit_key(h)]
            else:
                self.assertEqual(dmg, stock[hit_key(h)], hit_key(h))
        self.assertEqual(changed, 3)  # 750 / 750 / 1000 on s.BiteHitgrab
        for state in DAMAGE_STATES:
            before = [c for c in v116_constants(s.stock_parts, state) if c[3] != 4]
            after = [c for c in v116_constants(s.parts, state) if c[3] != 4]
            self.assertEqual([c[:4] for c in after], [c[:4] for c in before])
            self.assertEqual([c[4] for c in after], [round(c[4] * 0.45, 3) for c in before], state)

    def test_damage_multipliers_untouched(self):
        s = self.staged
        for state in DAMAGE_STATES:
            self.assertEqual([c for c in v116_constants(s.parts, state) if c[3] == 4],
                             [c for c in v116_constants(s.stock_parts, state) if c[3] == 4])


SCALING, MIN = 83, 12
BUBBLE_TARGETS = {("Bubble_Cutie", "Cutie_Setup"), ("Bubble_Bobblin", "Bobblin_Explode")}


def scaling_caps(hit):
    return sorted((sc["slot"], round(f32(e["right"][1]), 3)) for sc in hit["hitScriptData"]["scripts"]
                  for e in sc["expressions"] if not e["comparison"] and e["opcode"] == MIN
                  and tuple(e["destination"]) == (1, SCALING) and tuple(e["left"]) == (1, SCALING) and e["right"][0] == 0)


@unittest.skipUnless((GAME / "data01").is_dir(), f"stock game not found at {GAME}")
class BubbleScalingTest(unittest.TestCase):
    def test_reference_is_fukua_fireball(self):
        import discover_hits
        rep = discover_hits.discover(env()["reader"], GAME, "fukua", "Fireball", False, True)
        ref = preset()["bubbleStarterScaling"]["reference"]
        hit = [h for h in rep["hits"] if h["entityPath"][-1][1] == ref["entity"] and h["part"] == ref["part"]]
        self.assertEqual(len(hit), 1)
        self.assertEqual(scaling_caps(hit[0]), [(0, ref["cap"]), (1, ref["cap"])])

    def test_bubble_starter_scaling_copied(self):
        s = Staged(preset(only=["bubbleStarterScaling"]))
        cap = preset()["bubbleStarterScaling"]["reference"]["cap"]
        stock = {hit_key(h): h for h in s.stock_hits}
        found = 0
        for h in s.hits:
            if (entity(h), h["state"]) in BUBBLE_TARGETS and field(s.foit, h, 7):
                self.assertEqual(scaling_caps(h), [(0, cap), (1, cap)], hit_key(h))
                self.assertEqual(scaling_caps(stock[hit_key(h)]), [])
                found += 1
            else:
                self.assertEqual(scaling_caps(h), scaling_caps(stock[hit_key(h)]))
        self.assertEqual(found, 4)


def consts(parts, ent, state, frame, part, dest, opcode, operand):
    """Constant operand values of writes (dest, opcode) in one frame part."""
    out = []
    for p in parts:
        if (p["entityPath"][-1][1] if p["entityPath"] else "") == ent and p["state"] == state \
                and p["frame"] == frame and p["part"] == part:
            for e in p["expressions"]:
                if not e["comparison"] and tuple(e["destination"]) == (1, dest) and e["opcode"] == opcode \
                        and e[operand][0] == 0:
                    out.append(round(f32(e[operand][1]), 4))
    return out


@unittest.skipUnless((GAME / "data01").is_dir(), f"stock game not found at {GAME}")
class UtwFallTest(unittest.TestCase):
    def test_utw_fall_time(self):
        s = Staged(preset(only=["utwFastFall"]))
        k = preset()["utwFastFall"]["timeScale"]
        launch = preset()["utwFastFall"]["launchScale"]
        self.assertEqual((k, launch), (2.5, 1.15))
        # Per-bubble gravity factor (accel, x k^2) and terminal speed (velocity, x k) in s.FallingBomb.
        for part in range(4, 16):
            for dest, power in ((113, 2), (170, 1)):
                before = consts(s.stock_parts, "", "s.FallingBomb", None, part, dest, 1, "left")
                after = consts(s.parts, "", "s.FallingBomb", None, part, dest, 1, "left")
                self.assertTrue(before, (part, dest))
                self.assertEqual(after, [round(round(b, 4) * k ** power, 4) for b in before], (part, dest))
        self.assertEqual(consts(s.parts, "", "s.FallingBomb", None, 16, 170, 2, "right"), [round(-0.25 * k, 4)])
        # Upward push each tick (accel) in the bubble's own loop, and the Starving terminal speed.
        for state in ("Super_Setup", "Super_Loop"):
            self.assertEqual(consts(s.parts, "Bubble_Super", state, None, 0, 159, 2, "right"), [round(5 * k * k, 4)])
        self.assertEqual(consts(s.parts, "Bubble_Super", "Super_Setup", 1, 3, 173, 1, "left"), [round(-16 * k, 4)])
        # The spawn's initial rise speed (8) is scaled once on the bubble's first frame, plus the launch knob.
        def frame0(parts):
            return [p for p in parts if p["entityPath"] and p["entityPath"][-1][1] == "Bubble_Super"
                    and p["state"] == "Super_Setup" and p["frame"] == 0]
        self.assertEqual(len(frame0(s.parts)), len(frame0(s.stock_parts)) + 1)
        e = frame0(s.parts)[-1]["expressions"]
        self.assertEqual([(x["opcode"], tuple(x["left"]), tuple(x["destination"]), round(f32(x["right"][1]), 4))
                          for x in e], [(4, (1, 159), (1, 159), round(k * launch, 4))])


@unittest.skipUnless((GAME / "data01").is_dir(), f"stock game not found at {GAME}")
class Hop3mpTest(unittest.TestCase):
    def test_3mp_recovers_four_ticks_later(self):
        s = Staged(preset(only=["hop3mpSafe"]))
        def ticks(parts):
            return {(p["state"], p["frame"], p["part"]): p["duration"] for p in parts
                    if p["entityPath"] == () and p["state"].startswith("b.MP") and p["frame"] is not None}
        before, after = ticks(s.stock_parts), ticks(s.parts)
        # Stock +2 on block (user), target -2: recovery is longer, never shorter.
        self.assertEqual(sum(after.values()) - sum(before.values()), 4)
        # All of it is on the landing pose; startup, active and hover frames stay stock.
        self.assertEqual({k: after[k] - before[k] for k in before if after[k] != before[k]},
                         {("b.MP_JumpLand_NoBlocking_N", 1, 0): 4})

    def test_landing_is_only_used_by_3mp(self):
        import discover_hits
        rep = discover_hits.discover(env()["reader"], GAME, "umbrella", "", True, False, True)
        users = {b["state"] for b in rep["behaviorEvidence"] if not b["entityPath"]
                 and "b.MP_JumpLand_NoBlocking_N" in [b["successorState"]] + [t["state"] for t in b["transitions"]]}
        self.assertEqual(users, {"b.MP_Attack", "b.MP_Fall_Loop"})


def added_parts(s, ent, state, frame):
    def f(parts):
        return [p for p in parts if (p["entityPath"][-1][1] if p["entityPath"] else "") == ent
                and p["state"] == state and p["frame"] == frame]
    stock, new = f(s.stock_parts), f(s.parts)
    return new[len(stock):]


def tests_of(part):
    return [(t["opcode"], tuple(t["left"]), round(f32(t["destination"][1]), 3) if t["destination"][0] == 0 else None)
            for step in part["condition"]["steps"] for t in step["tests"]]


def writes(part):
    return [(e["opcode"], tuple(e["destination"]), round(f32(e["left"][1]), 3)) for e in part["expressions"]]


@unittest.skipUnless((GAME / "data01").is_dir(), f"stock game not found at {GAME}")
class PuddleTest(unittest.TestCase):
    def explosions(self, hits):
        return [h for h in hits if entity(h) == "Bubble_Bobblin" and h["state"] == "Bobblin_Explode"]

    def test_bubble_hit_is_a_strike(self):
        # v9 means "holding a grabbed victim" (contact code 3); the bubble strikes (code 1), so v9 is never set.
        asset = env()["asset"]
        found = self.explosions(env()["ur"].hits(asset))
        self.assertEqual(len(found), 2)
        for h in found:
            self.assertEqual(asset.foit[h["offset"] + 23:h["offset"] + 27], bytes([1, 2, 1, 2]))

    def test_mbubble_puddle_on_ravenous_hit(self):
        s = Staged(preset(only=["ravenousMBubblePuddle"]))
        # The hit itself latches the bubble (attacker, kind 129) unless the victim blocked (v7).
        stock = self.explosions(s.stock_hits)
        for h, old in zip(self.explosions(s.hits), stock):
            for slot in (0, 1):
                new_script, old_script = ([sc["expressions"] for sc in x["hitScriptData"]["scripts"] if sc["slot"] == slot][0]
                                          for x in (h, old))
                self.assertEqual(len(new_script), len(old_script) + 1)
                e = new_script[0]
                self.assertEqual((e["opcode"], e["left"], e["right"], e["destination"]),
                                 (15, (0, 0x3F800000), (1, 7), (129, 168)))
        # Nothing is decided before the hit can land (the stock spawn on f6 comes first, see below).
        for frame in range(14):
            self.assertEqual(added_parts(s, "Bubble_Bobblin", "Bobblin_Explode_ForReal", frame), [], frame)
        # Every tick: a latched Ravenous bubble drops one puddle (v124 = 3 stops a second).
        drop = added_parts(s, "Bubble_Bobblin", "Bobblin_Explode_ForReal", None)
        self.assertEqual(len(drop), 1)
        self.assertEqual(tests_of(drop[0]), [(21, (1, 168), 0.0), (18, (1, 124), 2.0)])
        self.assertEqual(writes(drop[0]), [(1, (1, 124), 3.0)])

    def spawns(self, foit, state, frame):
        e = env()
        found = []
        sprites, offset = e["reader"].frame_table(foit, e["asset"].art_size)
        e["reader"].read_move_table(e["reader"].Cursor(foit, offset), len(foit), len(sprites), True,
                                    hit_catalog=[], spawn_catalog=found)
        return [x for x in found if x["entityPath"] and x["entityPath"][-1][1] == "Bubble_Bobblin"
                and x["state"] == state and x["frame"] == frame]

    def test_dropped_puddle_is_the_real_one(self):
        # The bubble-jump pop's spawn has no "Ravenous = fake puddle" flag (kind 32 bit 12), unlike f6's.
        s = Staged(preset(only=["ravenousMBubblePuddle"]))
        real, = self.spawns(s.asset.foit, "Bobblin_Bubble_Jump_Pop", 4)
        fake, = self.spawns(s.asset.foit, "Bobblin_Explode_ForReal", 6)
        self.assertNotIn(32, [e["destination"][0] for e in real["script"]])
        self.assertIn(32, [e["destination"][0] for e in fake["script"]])
        stock = self.spawns(s.asset.foit, "Bobblin_Explode_ForReal", None)
        new = self.spawns(s.foit, "Bobblin_Explode_ForReal", None)
        self.assertEqual(len(new), len(stock) + 1)
        for key in ("childSelector", "x", "y", "flags"):
            self.assertEqual(new[-1][key], real[key], key)
        plain = lambda x: [(e["opcode"], e["left"], e["right"], e["destination"]) for e in x["script"]]
        self.assertEqual(plain(new[-1]), plain(real))
        self.assertEqual(len(self.spawns(s.foit, "Bobblin_Explode_ForReal", 6)), 1)

    def test_explosion_attack_boxes_come_after_the_stock_spawn(self):
        # Why a check on f5 could never work: box group 0 (attack) first appears on f7.
        asset = env()["asset"]
        sprites, _ = env()["reader"].frame_table(asset.foit, asset.art_size)
        frames = [p for p in asset.parts if p["state"] == "Bobblin_Explode_ForReal" and p["part"] == 0
                  and p["frame"] is not None]
        # A frame's three sprite numbers sit right before its first part's header.
        refs = {p["frame"]: struct.unpack_from("<HHH", asset.foit, p["headerOffset"] - 6) for p in frames}
        attacks = [f for f, found in refs.items() if any(r and sprites[r - 1]["boxes"][0] for r in found)]
        self.assertEqual(attacks, [7, 9, 10, 11, 12, 13])

    def test_latch_and_scaling_share_the_hit_script(self):
        s = Staged(preset(only=["ravenousMBubblePuddle", "bubbleStarterScaling"]))
        for h in self.explosions(s.hits):
            self.assertEqual(scaling_caps(h), [(0, 0.75), (1, 0.75)])
            latched = [sc["slot"] for sc in h["hitScriptData"]["scripts"]
                       if any(e["destination"] == (129, 168) for e in sc["expressions"])]
            self.assertEqual(latched, [0, 1])


@unittest.skipUnless((GAME / "data01").is_dir(), f"stock game not found at {GAME}")
class TopOffTest(unittest.TestCase):
    def test_zero_chomp_topoff(self):
        s = Staged(preset(only=["noChompTopOff"]))
        added = added_parts(s, "", "BiteHitgrab_Recovery", 6)
        self.assertEqual(len(added), 2)
        rav, sat = added
        # Ravenous with all 10 chomps unused: meter to the Ravenous full edge, 777 - 111 * v100.
        self.assertEqual(tests_of(rav), [(18, (1, 104), 2.0), (18, (1, 171), 10.0), (21, (1, 27), 0.0)])
        self.assertEqual([(e["opcode"], tuple(e["left"]), round(f32(e["right"][1]), 3), tuple(e["destination"]))
                          for e in rav["expressions"]], [(4, (1, 100), -111.0, (1, 106)), (2, (1, 106), 777.0, (1, 106))])
        # Satiated with all 9 unused: meter to 223 (overrides the stock bump to Overstuffed).
        self.assertEqual(tests_of(sat), [(18, (1, 104), 3.0), (18, (1, 171), 9.0), (21, (1, 27), 0.0)])
        self.assertEqual(writes(sat), [(1, (1, 106), 223.0)])
        # Starving and Overstuffed keep the stock bump parts, unchanged; Tongue Twister untouched.
        self.assertEqual(added_parts(s, "", "BiteGrab_Success_Chew_Spit", 10), [])


@unittest.skipUnless((GAME / "data01").is_dir(), f"stock game not found at {GAME}")
class ButterflyTest(unittest.TestCase):
    def test_butterfly_eat_topoff(self):
        s = Staged(preset(only=["butterflyEat"]))
        held_frames = [2, 5, 6, 7, 8, 9]
        for frame in held_frames:
            # The stock held-LK part is disabled (condition flag 4: buttons not read), so it always fires;
            # its write becomes a no-op and a copy that really reads LK held sets the flag.
            stock = [p for p in s.parts if p["entityPath"] == () and p["state"] == "s.CutiePtooie"
                     and p["frame"] == frame and p["part"] == 1][0]
            self.assertEqual(writes(stock), [(1, (1, 169), 0.0)])
            new = added_parts(s, "", "s.CutiePtooie", frame)
            self.assertEqual(len(new), 1, frame)
            self.assertEqual(new[0]["condition"]["flags"] & 4, 0)
            self.assertEqual(new[0]["condition"]["steps"][0]["buttons"][3], 4)
            self.assertEqual(writes(new[0]), [(1, (1, 169), 1.0)])
        eat = added_parts(s, "", "s.CutiePtooie", 10)
        self.assertEqual(len(eat), 3)
        self.assertEqual(tests_of(eat[0]), [(21, (1, 169), 0.0), (18, (1, 104), 3.0)])
        self.assertEqual(writes(eat[0]), [(1, (1, 106), 223.0)])
        self.assertEqual(tests_of(eat[1]), [(21, (1, 169), 0.0), (18, (1, 104), 4.0)])
        self.assertEqual(writes(eat[1]), [(1, (1, 106), 0.0)])
        # LK held all through startup (flag still 0): the let-go ending, in every mode, as Starving picks it.
        self.assertEqual(tests_of(eat[2]), [(18, (1, 169), 0.0)])
        self.assertEqual(writes(eat[2]), [(1, (1, 168), 0.0)])

    def test_let_go_ending_is_as_long_as_the_eat_ending(self):
        def ticks(frames):
            return sum(p["duration"] for p in env()["asset"].parts if p["entityPath"] == ()
                       and p["state"] == "s.CutiePtooie" and p["frame"] in frames and p["part"] == 0)
        self.assertEqual(ticks((18, 20, 21)), ticks((23, 24, 25)))


@unittest.skipUnless((GAME / "data01").is_dir(), f"stock game not found at {GAME}")
class TauntSpitTest(unittest.TestCase):
    # state: (frame that signals the swallow child, frames that read HP)
    STATES = {"s.Taunt": (9, (1, 2, 3, 5, 6, 8, 9)), "s.Taunt_Kara": (9, (1, 2, 3, 5, 6, 8, 9)),
              "WinPose_Taunt_Start": (9, (1, 2, 3, 5, 6, 8, 9)),
              "WinPose_Taunt_Start_CameraFocus": (7, (1, 2, 3, 5, 6, 7)),
              "Starving_Taunt": (12, (1, 3, 6, 7, 9, 10, 11, 12))}

    @classmethod
    def setUpClass(cls):
        cls.s = Staged(preset(only=["tauntHoldHpSpit"]))

    def test_every_taunt_that_signals_the_spit_is_covered(self):
        # The swallow child leaves on (owner in a taunt) and (owner v176 == 1).
        signals = {p["state"] for p in self.s.stock_parts if p["entityPath"] == () and "Taunt" in p["state"]
                   for e in p["expressions"] if not e["comparison"] and tuple(e["destination"]) == (1, 176)}
        self.assertEqual(signals, set(self.STATES))

    def test_stock_never_signals_by_itself(self):
        for state, (signal, _) in self.STATES.items():
            stock = [p for p in self.s.parts if p["entityPath"] == () and p["state"] == state and p["part"] == 0]
            if state == "Starving_Taunt":  # v176 = min(random 0-4, 0)
                self.assertEqual(consts(stock, "", state, 4, 0, 176, MIN, "right"), [0.0])
            else:
                self.assertEqual(consts(stock, "", state, signal, 0, 176, 1, "left"), [0.0])

    def test_spit_needs_hp_held(self):
        s = self.s
        for state, (signal, frames) in self.STATES.items():
            first = added_parts(s, "", state, 1)
            self.assertEqual(len(first), 2, state)
            self.assertEqual(tests_of(first[0]), [])
            self.assertEqual(writes(first[0]), [(1, (1, 174), 0.0)])
            for frame in frames:
                held = added_parts(s, "", state, frame)[-2 if frame == signal else -1]
                # Code 3 = held with buttons read (flag 4 clear), as the stock taunt loop reads its held kick.
                self.assertEqual(held["condition"]["flags"] & 4, 0, (state, frame))
                self.assertEqual([b for b in held["condition"]["steps"][0]["buttons"] if b != 10], [3])
                self.assertEqual(held["condition"]["steps"][0]["buttons"][2], 3)
                self.assertEqual(tests_of(held), [])
                self.assertEqual(writes(held), [(1, (1, 174), 1.0)])
            spit = added_parts(s, "", state, signal)[-1]
            self.assertEqual(tests_of(spit), [(21, (1, 174), 0.0)])
            self.assertEqual(writes(spit), [(1, (1, 176), 1.0)])

    def test_latch_is_free(self):
        for p in self.s.stock_parts:
            if p["entityPath"] == () and p["state"] in self.STATES:
                used = {tuple(e[k]) for e in p["expressions"] for k in ("left", "right", "destination")}
                self.assertNotIn((1, 174), used)


if __name__ == "__main__":
    unittest.main()
