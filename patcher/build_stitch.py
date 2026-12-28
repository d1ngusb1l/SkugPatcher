"""Black Dahlia stitched level 3 super: new states assembled from her own moves.

Chain (new states appended to the root move table, see state_append.py):

  A  s.SuperStitch          taunt start (~10 ticks), invulnerable, spends 2 bars
  B  SuperStitch_Flash      super flash on a held taunt frame (+1 bar: 3 total), spark
  C  SuperStitch_Trigger    counter-strike pose with a no-damage trigger hit; vulnerable
                            from here on. A clean hit (not blocked) sets a flag -> D
  D  SuperStitch_Teleport   teleport vanish, then one tick of movement to behind the opponent
  E  SuperStitch_Strike     the counter strike (both slots crumple)
  F  SuperStitch_Launch     2MP with a launch to the far side of Dahlia (Big Band style)
  G1 SuperStitch_AmmoCheck  ammo -> S, else -> H
  S  SuperStitch_Shot       quick 236HP shot (stock firing logic); -> G2
  G2 SuperStitch_AmmoLoop   ammo -> S, else -> s.Reload_LP (all regular rounds)
  H  SuperStitch_WinPose    the tea-time win pose start, then Stand (vulnerable)

Everything is read from the FOIT being staged, so it follows the other presets.
"""

import struct

import state_append as sa
import transition_edits

COMMON = {"s.Hit", "j.Hit", "c.Hit", "Point_Snapped_SaveAssists", "DHC_Out"}


def f32(x):
    return struct.unpack("<I", struct.pack("<f", float(x)))[0]


def C(x):
    return [0, f32(x)]


def V(n):
    return [1, n]


def E(op, left, right, dest, comparison=False):
    return {"opcode": op, "left": left, "right": right, "destination": dest, "comparison": comparison}


ASSIGN, ADD, SUB, MUL, DIV = 1, 2, 3, 4, 5
EQ, GE, LT, NE = 18, 19, 16, 21
IF_NONZERO, IF_ZERO = 14, 15


def build(reader, foit, art_size, cfg):
    spans = sa.root_spans(reader, foit, art_size)
    states = spans["states"]
    names = [s["name"] for s in states]
    sid = lambda n: names.index(n)
    st = lambda n: states[sid(n)]
    N = len(states)
    order = ["s.SuperStitch", "SuperStitch_Flash", "SuperStitch_Trigger", "SuperStitch_Teleport",
             "SuperStitch_Strike", "SuperStitch_Launch", "SuperStitch_AmmoCheck", "SuperStitch_Shot",
             "SuperStitch_AmmoLoop", "SuperStitch_WinPose", "SuperStitch_ShotsDone", "SuperStitch_ShotIntro"]
    if (cfg.get("corner") or {}).get("teleport"):
        order.append("SuperStitch_CornerTeleport")
    # reloadCopy: the closing reload chain (s.Reload_LP -> Reload_Flick -> Reload_Catch) as copies
    # of the stock states, so their sounds can be changed (muteSounds) without touching stock.
    reload_chain = ["s.Reload_LP", "Reload_Flick", "Reload_Catch"] if cfg.get("reloadCopy") else []
    order += ["SuperStitch_" + n.replace("s.", "") for n in reload_chain]
    # tagFinish: the ending after the last shot is her tag-in attack instead of the reload (see
    # SuperStitch_TagFinish below).
    tag = cfg.get("tagFinish")
    if tag:
        order.append("SuperStitch_TagFinish")
    # earlyOut: where the super goes when it drops (see SuperStitch_EarlyOut below).
    early_out = cfg.get("earlyOut")
    if early_out:
        order.append("SuperStitch_EarlyOut")
    follow = cfg.get("doilyFollowup")
    if follow:
        order.extend(["SuperStitch_Doily", "SuperStitch_Return", "SuperStitch_ReturnAir"])
    split_recovery = cfg["trigger"].get("separateRecovery", False)
    if split_recovery:
        order.append("SuperStitch_Recovery")
    ID = {n: N + i for i, n in enumerate(order)}
    flag = cfg["flag"]            # Dahlia variable set by the trigger hit
    invuln = cfg["invulnerability"]
    magazine = cfg["magazine"]
    # Stock states run an entry script on state entry (e.g. v60 = 0, v59 = 3, v159 = 0). Appended
    # states had none, so v60 (Stand's tick sets it to 1 / 2: the guard posture) carried over from
    # neutral and let her block through the super. entryScript: {var: value} written on entry.
    if cfg.get("entryScript"):
        _entry = b"\x01" + sa.expressions([E(1, C(v), C(0), V(int(k))) for k, v in cfg["entryScript"].items()])
        _asm = sa.assemble_state

        def _with_entry(*args, **kw):
            if len(args) < 5:
                kw.setdefault("script", _entry)
            return _asm(*args, **kw)
    assemble = _with_entry if cfg.get("entryScript") else sa.assemble_state

    def header(n):
        s = st(n)
        return bytes(foit[s["start"]:s["headerEnd"]])

    def frame(n, f):
        return sa.parse_frame(reader, foit, st(n)["frames"][f])

    def tick(n):
        a, b = st(n)["tick"]
        return bytes(foit[a:b])

    def commons(n):
        out = []
        for a, b in st(n)["transitions"]:
            target = int.from_bytes(foit[a:a + 2], "little")
            if names[target] in COMMON:
                out.append(bytes(foit[a:b]))
        return out

    def records(blob):
        return sa.split_records(blob) if blob else []

    def only(fr, keep_dests=None, drop_dests=(), parts=(0,)):
        """Keep the listed parts; filter part 0's expressions by destination."""
        fr["parts"] = [p for i, p in enumerate(fr["parts"]) if i in parts]
        p0 = fr["parts"][0]
        kept = []
        for r in records(p0["expr"]):
            d = sa.destination_of(r)
            if d in drop_dests:
                continue
            if keep_dests is not None and d not in keep_dests:
                continue
            kept.append(r)
        p0["expr"] = sa.join_expressions(*kept)
        return fr

    def add(fr, specs, part=0):
        p = fr["parts"][part]
        p["expr"] = sa.join_expressions(p["expr"], sa.expressions(specs))
        return fr

    def dur(fr, d):
        fr["parts"][0]["dur"] = d
        for p in fr["parts"][1:]:
            if p["dur"] is not None and p["dur"] > d:
                p["dur"] = d
        return fr

    def no_payload(fr, part=0):
        fr["parts"][part]["payload"] = b"\x00"
        return fr

    def hold(n, f, ticks):
        """A pause: the sprite of frame f of state n held for ticks, nothing else."""
        fr = frame(n, f)
        p = dict(fr["parts"][0], expr=b"", payload=b"\x00", dur=ticks)
        return {"sprites": fr["sprites"], "parts": [p]}

    def ser(*frames):
        return [sa.serialize_frame(f) for f in frames]

    def ser_vulnerable(*frames):
        # Vulnerable from the trigger on: the engine sets invulnerability by itself in super
        # states (v61=7), so every frame writes it back to 0.
        out = []
        for f in frames:
            p = f["parts"][0]
            if sa.expressions([vuln]) not in p["expr"]:
                p["expr"] = sa.join_expressions(p["expr"], sa.expressions([vuln]))
            out.append(sa.serialize_frame(f))
        return out

    def ser_invulnerable(*frames):
        # Invulnerable through the startup: stock invincible supers (Big Band's Horncrush,
        # Painwheel's HSF, Valentine's Dio Scalpels, Fukua's supers...) write v61 = 23 on every
        # frame until their hit; a single write does not last.
        inv_e = sa.expressions([E(ASSIGN, C(invuln["value"]), C(0), V(invuln["variable"]))])
        out = []
        for f in frames:
            p = f["parts"][0]
            if inv_e not in p["expr"]:
                p["expr"] = sa.join_expressions(p["expr"], inv_e)
            out.append(sa.serialize_frame(f))
        return out

    # Auto transition template: Stand -> JumpFall ("v5 == 0"), any input.
    template = None
    for a, b in st("Stand")["transitions"]:
        if names[int.from_bytes(foit[a:a + 2], "little")] == "JumpFall":
            template = bytes(foit[a + 2:b])
            break

    def auto(target, tests):
        cond = sa.condition_with_tests(reader, template, sa.expressions([dict(t, comparison=True) for t in tests]))
        return int(target).to_bytes(2, "little") + cond

    V58 = (1, 58)
    P = cfg.get("pauses", {})
    pause = lambda key: P.get(key, 0)
    vuln = E(ASSIGN, C(0), C(0), V(invuln["variable"]))
    # dhcWindow: DHC out of the super only inside chosen windows. Stock supers carry a DHC_Out
    # transition and raise v72 (the in-super flag) while DHC is allowed (Bunny Brigade: frames
    # 5-45); here the copied DHC_Out transition (from ``from``) also tests ``var`` == 1, and each
    # window writes var = 1 and v72 = 1, then closes on a last 1-tick frame (var = 0, v72 = 0).
    dhc = cfg.get("dhcWindow")
    dhc_trans = []
    if dhc:
        import stitch_bullets as _sb
        dvar = dhc["var"]
        for a, b in st(dhc.get("from", "s.SuperBunnyBrigade"))["transitions"]:
            if names[int.from_bytes(foit[a:a + 2], "little")] == "DHC_Out":
                tcond = bytes(foit[a + 2:b])
                # continuous: no gate test; DHC follows v72 alone, as in stock supers.
                tests = _sb._tests_of(reader, tcond) if dhc.get("continuous") else sa.join_expressions(
                    _sb._tests_of(reader, tcond), sa.expressions([E(EQ, V(dvar), C(0), C(1), True)]))
                dhc_trans = [bytes(foit[a:a + 2]) + sa.condition_with_tests(reader, tcond, tests)]
                break
        if not dhc_trans:
            raise ValueError("dhcWindow: no DHC_Out transition to copy")
        win_on = [E(ASSIGN, C(1), C(0), V(dvar)), E(ASSIGN, C(1), C(0), V(dhc.get("flagVar", 72)))]
        win_off = [E(ASSIGN, C(0), C(0), V(dvar)), E(ASSIGN, C(0), C(0), V(dhc.get("flagVar", 72)))]

    def dhc_close(frames_, sprite_from=None):
        """Open the window on the last frame and close it on a final tick of the same sprite
        (sprite_from [state, frame]: that frame's sprites instead, e.g. where retime changes it)."""
        last_fr = frames_[-1]
        d = last_fr["parts"][0]["dur"] or 1
        closing = {"sprites": list(frame(*sprite_from)["sprites"] if sprite_from else last_fr["sprites"]), "parts": [dict(last_fr["parts"][0], cond=None, expr=b"",
                                                                       dur=1, extra=b"", payload=b"\x00")]}
        if d >= 2:
            dur(last_fr, d - 1)
        add(last_fr, win_on)
        add(closing, win_off)
        frames_.append(closing)
    # Post-trigger states keep the super header (supers stay outside the infinite prevention).
    super_header = header(cfg.get("headerFrom", "s.SuperBarrelKick_ForReal"))
    # postHeaderFrom: the header of the states from the trigger on. Her level 3 (Bunny Brigade)
    # header has two tags no other state of hers has; with them on every state she could not
    # be hit by projectiles for the rest of the super. Another super's header keeps the super
    # tag (outside the infinite prevention) without them.
    post_header = header(cfg["postHeaderFrom"]) if cfg.get("postHeaderFrom") else super_header
    if cfg.get("postHeaderDropTags"):
        # The super header without the listed tags (plain "02 00 count tags..." headers only).
        h = bytearray(super_header)
        if h[0] != 2 or len(h) != 3 + 4 * h[2]:
            raise ValueError("postHeaderDropTags needs a plain tag header")
        tags = [bytes(h[3 + 4 * i:7 + 4 * i]) for i in range(h[2])]
        drop = {bytes.fromhex(t) for t in cfg["postHeaderDropTags"]}
        missing = drop - set(tags)
        if missing:
            raise ValueError("Tags not in the header: %s" % sorted(t.hex() for t in missing))
        kept = [t for t in tags if t not in drop]
        post_header = bytes([h[0], h[1], len(kept)]) + b"".join(kept)
    stand = sid("Stand")
    new = []

    # A: taunt start, invulnerable; 2 bars here, the flash frame spends the third.
    t0 = only(frame("s.Taunt", 0), drop_dests={(1, 133)})
    rounds = cfg.get("rounds")
    if rounds:
        add(t0, [E(ASSIGN, C(0), C(0), V(rounds["flag"]))])
    add(t0, [E(ASSIGN, C(0), C(0), V(flag)), E(ASSIGN, C(invuln["value"]), C(0), V(invuln["variable"])),
             E(SUB, [25, 66], C(cfg["entryCost"]), [25, 66]),
             E(IF_ZERO, C(1), V(71), V(134)),
             # As Bunny Brigade: v172 = (level at entry, v134) test 2; picks the DHC price below.
             E(37, V(134), C(2), V(172))])
    a_frames = [t0, dur(frame("s.Taunt", 1), 3), dur(frame("s.Taunt", 2), 4), frame("s.Taunt", 3),
                dur(frame("s.Taunt", 4), 3)]
    if pause("afterTaunt"):
        a_frames.append(hold("s.Taunt", 4, pause("afterTaunt")))
    new.append(("s.SuperStitch", assemble(super_header, ID["SuperStitch_Flash"],
                                                    ser_invulnerable(*a_frames), tick("s.SuperBarrelKick_ForReal"),
                                                    transitions=commons("s.SuperBarrelKick_ForReal"))))

    # B: flash on the held taunt frame (sprite of taunt frame 4), spark, 1 bar.
    bk = "s.SuperBarrelKick_ForReal"
    still = lambda d: dur(frame("s.Taunt", 4), d)
    undo_shift = only(frame("s.Taunt", 3))   # taunt frame 3 moved x for the new origin; undo it
    undo_shift["parts"][0]["expr"] = sa.expressions([
        E(ASSIGN, C(1), C(0), V(58)), E(SUB, C(748), C(818), V(170)), E(DIV, V(170), C(2), V(170)),
        E(SUB, V(160), V(170), V(160))])
    flash = cfg["flash"]
    level = flash.get("level", 3)
    # The flash: meter is spent here (flash.cost), v71 = level (her level 3 super, Bunny
    # Brigade, sets 3 where the 1-bar barrel kick sets 1), and the level's spark (112 + level - 1).
    f5 = frame(bk, 5)
    f5["parts"][0]["expr"] = sa.expressions([
        E(ASSIGN, C(1), C(0), V(58)),
        # Price as her stock level 3 (Bunny Brigade f35): full cost, or the Blockbuster Sequel
        # price per v172 from the first frame.
        E(ASSIGN, C(flash.get("cost", 100)), C(0), V(170)),
        E(IF_ZERO, C(flash.get("sequelCost", flash.get("cost", 100))), V(172), V(170)),
        E(SUB, [25, 66], V(170), [25, 66]),
        E(IF_ZERO, C(level), V(71), V(71)),
        # v134 is the DHC count (1 for the first super, +1 per DHC), not the level: a partner can
        # only DHC while it is <= 2, so writing 3 here blocks every DHC out.
        # flash.keepDhcCount leaves the entry's count alone, as stock supers do.
        *([] if flash.get("keepDhcCount") else [E(ASSIGN, C(level), C(0), V(134))])])
    f9 = frame(bk, 9)
    f9["parts"] = f9["parts"][:1]
    f9["parts"][0]["expr"] = sa.expressions([
        E(ASSIGN, C(1), C(0), V(58)), E(ASSIGN, C(111 + level), C(0), V(107)), E(ASSIGN, C(120), C(0), V(108)),
        E(ASSIGN, C(55), C(0), V(109))])
    keep_level = cfg.get("levelUntilEnd", False)
    # levelUntilEnd: the barrel kick's f20 "v71 = 0" is left out, so every hit of the super
    # scales as a level 3 super (stock Bunny Brigade clears v71 only near its end); the
    # super's last frames clear it instead.
    f20 = only(frame(bk, 20), drop_dests={(1, 71)}, parts=range(99)) if keep_level else frame(bk, 20)
    b_frames = [f5, still(flash["afterStart"]), f9, still(flash["afterSpark"]), frame(bk, 12),
                still(flash["hold"]), f20]
    hold_freeze = flash.get("freezeUntilTrigger", False)
    if not hold_freeze:
        b_frames.append(frame(bk, 25))
    if pause("afterFlash"):
        b_frames.append(hold("s.Taunt", 4, pause("afterFlash")))
    b_frames.append(undo_shift)
    new.append(("SuperStitch_Flash", assemble(super_header, ID["SuperStitch_Trigger"], ser_invulnerable(*b_frames),
                                                       tick(bk), transitions=commons(bk))))

    # C: trigger. Counter-strike pose, hit replaced by a no-damage trigger; vulnerable.
    ca = "Counter_GotHit_Success_Attack"
    c0 = only(frame(ca, 0), drop_dests={(1, 133), (1, 56)})
    if cfg.get("keepTauntVoice", True):
        c0["parts"][0]["payload"] = b"\x00"   # its sound list (her attack voice)
    inv = E(ASSIGN, C(invuln["value"]), C(0), V(invuln["variable"]))
    add(c0, [inv, E(ASSIGN, C(0), C(0), V(flag)), E(ASSIGN, C(0), C(0), V(cfg["trigger"].get("touchVar", 145))),
             *([E(ASSIGN, C(1), C(0), V(cfg["trigger"]["pointVar"]))] if cfg["trigger"].get("pointVar") else []),
             E(ASSIGN, V(23), C(0), V(56))])
    hit_frame = frame(ca, 5)
    hp = hit_frame["parts"][0]["payload"]
    fixed = bytearray(sa.hit_fixed_of(reader, foit, hp))
    fixed[7:9] = int(cfg["trigger"].get("damage", 0)).to_bytes(2, "little")      # damage
    fixed[9:11] = int(cfg["trigger"].get("chip", 0)).to_bytes(2, "little")      # chip
    trig = dict(cfg["trigger"])
    touch = trig.get("touchVar", 145)   # set by the trigger on hit or block
    tele = cfg["teleport"]
    if trig["freeze"] == "auto":
        # Until the strike's hit: trigger pause, vanish, vanished pause, the move tick,
        # reappear (2 + 2), the appear pause, the strike's last startup frame (2), margin.
        trig["freeze"] = (pause("afterTrigger") + sum(d for _, d in tele["frames"]) + pause("vanished") + 2
                          + 4 + pause("afterAppear") + 2 + trig.get("freezeMargin", 6))
    # No hitstun: the victim is held in hitstop ("freeze") while Dahlia keeps moving
    # (her own hitstop k129:52 = 0); blocked, it is an ordinary short blockstun.
    # Level 3 minimum damage scaling on every hit of the super: the victim's scaling v83 is kept
    # at or above minScaling (op 11 = max).
    floor = [E(11, V(83), C(cfg["minScaling"]), V(83))] if cfg.get("minScaling") else []
    trig_script = sa.expressions([*floor,
        E(ASSIGN, C(trig["freeze"]), C(0), V(52)), E(IF_NONZERO, C(trig["hitstop"]), V(7), V(52)),
        E(ASSIGN, C(trig["stun"]), C(0), V(53)), E(IF_NONZERO, C(trig["blockstun"]), V(7), V(53)),
        *([E(IF_ZERO, C(0), V(7), [129, 52])] if trig.get("attackerHitstop", "keep") == "none" else []),
        E(ASSIGN, C(4), C(0), V(93)), E(ASSIGN, C(0), C(0), V(158)), E(ASSIGN, C(0), C(0), V(159)),
        E(IF_ZERO, C(1), V(7), [129, flag]), E(ASSIGN, C(1), C(0), [129, touch]),
        # Block never reaches the teleport that consumes and clears the target.
        E(IF_ZERO if split_recovery else ASSIGN, V(160), V(7) if split_recovery else C(0),
          [129, tele.get("targetVar", 144)]),
        # Point character only: k25 is the team's point character (the assist scripts place
        # themselves from k25:160 and read the team meter as k25:66), so for the point
        # character itself x - k25:x is 0. An assist leaves it nonzero and the chain stops.
        *([E(SUB, V(160), [25, 160], [129, trig["pointVar"]])] if trig.get("pointVar") else []),
        # An assist-only hit also skips teleport cleanup. Discard its target
        # immediately using the same point test as the follow-up transition.
        *([E(IF_NONZERO, C(0), [129, trig["pointVar"]], [129, tele.get("targetVar", 144)])]
          if split_recovery and trig.get("pointVar") else [])])
    hit_frame["parts"] = hit_frame["parts"][:1]
    if flash.get("freezeUntilTrigger", False) and not (dhc and dhc.get("continuous")):
        # The flash's lingering freeze (v72, cleared at frame 25 of the stock super) ends with
        # the trigger's hitbox instead.
        hit_frame["parts"][0]["expr"] = sa.join_expressions(hit_frame["parts"][0]["expr"],
                                                            sa.expressions([E(ASSIGN, C(0), C(0), V(72))]))
    hit_frame["parts"][0]["payload"] = sa.hit_payload(fixed, {0: trig_script, 1: trig_script})
    c_start = [c0, add(frame(ca, 4), [inv])]   # invulnerable until the hitbox is active
    c_frames = [hit_frame, frame(ca, 6),
                only(frame(ca, 7)), frame(ca, 8), frame(ca, 9), frame(ca, 10), frame(ca, 11), frame(ca, 12),
                frame(ca, 13), frame(ca, 14), frame(ca, 15), frame(ca, 16)]
    if trig.get("whiffRecovery"):
        # Whiff only (no hit, no block): hold her last recovery sprite longer; a touch skips it
        # at once (the "v58 = 1 if ..." pattern her shots use).
        last_c = max(i for i, fr in enumerate(c_frames) if any(fr["sprites"][1:]))
        extra = hold(ca, 16, trig["whiffRecovery"])
        extra["sprites"] = list(c_frames[last_c]["sprites"])
        cond_t = frame("s.GunShot_H", 0)["parts"][3]
        extra["parts"].append({"cond": sa.condition_with_tests(reader, cond_t["cond"], sa.expressions(
                                   [E(NE, V(touch), C(0), C(0), True)])),
                               "hdr": list(cond_t["hdr"]), "dur": None, "extra": b"", "payload": b"\x00",
                               "expr": sa.expressions([E(ASSIGN, C(1), C(0), V(58))])})
        c_frames.append(extra)
    level_off = E(ASSIGN, C(0), C(0), V(71))
    if dhc and dhc.get("triggerClose") is not None:
        # triggerClose: the frame of a whiffed or blocked trigger where DHC (and the dark
        # background) ends, leaving the rest of the recovery closed, as in s.Morph.
        add(c_frames[dhc["triggerClose"] - len(c_start)], win_off)
    if dhc and dhc.get("trigger"):
        # Whiff / block end: the last ``trigger`` sprite frames (the whiff hold included) are
        # DHC-able; a hit has already gone on to the teleport by then.
        sprite_idx = [i for i, fr in enumerate(c_frames) if any(fr["sprites"][1:])]
        for i in sprite_idx[-dhc["trigger"]:]:
            add(c_frames[i], win_on)
        dhc_close(c_frames, dhc.get("triggerCloseSprite"))
    if keep_level:
        add(c_frames[-1], [level_off])   # whiff / block: the super ends here
    point = cfg["trigger"].get("pointVar")
    c_tests = [E(EQ, V(flag), C(0), C(1))] + ([E(EQ, V(point), C(0), C(0))] if point else [])
    c_trans = [auto(ID["SuperStitch_Teleport"], c_tests)] + (dhc_trans if dhc and dhc.get("trigger") else []) + commons(ca)
    # Keep the flash handoff and active hit under the original header. On
    # fallthrough, leave Bunny Brigade's tags before the first recovery pose.
    # Split after scheduling DHC close so it stays on the same sprite.
    c_exit = ID.get("SuperStitch_Return", stand)
    if split_recovery:
        # Contact can resolve after the active frame advances. Keep the same
        # point-hit gate as the original unsplit trigger through recovery.
        recovery = assemble(post_header, c_exit, ser_vulnerable(*c_frames[1:]),
                            transitions=c_trans)
        c_frames = c_frames[:1]
        c_exit = ID["SuperStitch_Recovery"]
    new.append(("SuperStitch_Trigger", assemble(
        super_header if cfg.get("triggerKeepsHeader") else post_header, c_exit,
        ser_invulnerable(*c_start) + ser_vulnerable(*c_frames), transitions=c_trans)))

    # D: the M counter's teleport (Counter_GotHit_Success -> _Success_Teleport frames, sprites
    # 979/980/1), its v63 = 2 on entry, then one tick that puts her behind the opponent.
    cs, ct = "Counter_GotHit_Success", "Counter_GotHit_Success_Teleport"
    tm = "s.Teleport_M"
    d0 = only(frame(tm, 0), keep_dests={V58, (1, 132), (1, 56)})
    if cfg.get("keepTauntVoice", True):
        d0["parts"][0]["payload"] = b"\x00"
    add(d0, [vuln, E(ASSIGN, C(0), C(0), V(flag)), E(ASSIGN, C(0), C(0), V(158)), E(ASSIGN, C(0), C(0), V(159)),
             E(ASSIGN, C(2), C(0), V(63))])
    def bare(n, f, d):
        fr = frame(n, f)
        p0 = dict(fr["parts"][0], expr=b"", payload=b"\x00", dur=d)
        return {"sprites": fr["sprites"], "parts": [p0]}
    vanish = [bare(*x) for x in [(cs, 2, tele["frames"][0][1]), (cs, 3, tele["frames"][1][1]),
                                 (cs, 4, tele["frames"][2][1]), (ct, 1, tele["frames"][3][1])]]
    # The move tick: target = opponent x + facing * behind (the far side of them). If that is
    # past a screen edge (v15 left, v16 right, minus a margin) she appears on the near side
    # instead. Her x (v160) is written directly, so pushboxes cannot stop the swap.
    move = only(frame(tm, 12), keep_dests={V58})
    cond_t = frame("s.GunShot_H", 0)["parts"][3]
    ctpl, chdr = cond_t["cond"], cond_t["hdr"]
    margin = tele.get("edgeMargin", 100)
    # The opponent's x comes from the trigger hit itself (its script copies the victim's v160
    # into Dahlia's targetVar): k17 is not the opponent in her own scripts. On the far side she
    # turns around (v56 = -v56); on the near side she keeps her facing.
    tvar = tele.get("targetVar", 144)
    move["parts"][0]["expr"] = sa.expressions([
        E(ASSIGN, C(1), C(0), V(58)), E(ASSIGN, V(tvar), C(0), V(171)), E(MUL, V(56), C(tele["behind"]), V(146)),
        E(ADD, V(171), V(146), V(172)), E(ADD, V(15), C(margin), V(173)), E(SUB, V(16), C(margin), V(174)),
        E(MUL, V(56), C(-1), V(175)), vuln])
    # Always the far side: past a screen edge (v15/v16 plus edgeMargin inside) she is put at
    # that edge, between the wall and the opponent, and the engine's push separates them.
    to_left = sa.expressions([E(ASSIGN, V(173), C(0), V(172))])
    to_right = sa.expressions([E(ASSIGN, V(174), C(0), V(172))])
    def cpart(tests, expr):
        return {"cond": sa.condition_with_tests(reader, ctpl, sa.expressions(tests)), "hdr": list(chdr),
                "expr": expr, "dur": None, "extra": b"", "payload": b"\x00"}
    move["parts"] += [
        cpart([E(20, V(172), C(0), V(173), True)], to_left),
        cpart([E(19, V(172), C(0), V(174), True)], to_right),
        cpart([E(EQ, V(58), C(0), C(1), True)], sa.expressions([
            # x writes are applied in her facing (seen live: facing left mirrored the move),
            # so write x + (target - x) * facing.
            E(SUB, V(172), V(160), V(170)), E(MUL, V(170), V(56), V(170)), E(ADD, V(160), V(170), V(160)),
            E(ASSIGN, C(0), C(0), V(158))]))]
    d_frames = [d0]
    if pause("afterTrigger"):
        d_frames.append(hold(ca, 6, pause("afterTrigger")))
    d_frames += vanish[:3]
    if pause("vanished"):
        d_frames.append(bare(cs, 4, pause("vanished")))
    # Facing turns on the next frame: an x write and a facing flip on the same tick mirror the
    # move around her old x (seen live: she landed at 2*x - target).
    after = bare(ct, 5, 1)
    after["parts"][0]["expr"] = sa.expressions([E(ASSIGN, V(175), C(0), V(56))]
                                               + ([E(ASSIGN, C(0), C(0), V(tvar))] if tele.get("clearTarget") else []))
    d_frames += [vanish[3], move, after]
    new.append(("SuperStitch_Teleport", assemble(post_header, ID["SuperStitch_Strike"], ser_vulnerable(*d_frames),
                                                          transitions=commons(tm))))

    # E: counter strike, both hit slots crumple (the grounded slot's script).
    e_frames = [frame(ca, f) for f in range(0, cfg["strikeFrames"])]
    for fr in e_frames:
        fr["parts"] = fr["parts"][:1]
        p0 = fr["parts"][0]
        if p0["expr"]:
            kept = [r for r in sa.split_records(p0["expr"]) if sa.destination_of(r) != (1, 56)]
            p0["expr"] = sa.join_expressions(*kept)
    add(e_frames[0], [vuln])
    hp = e_frames[5]["parts"][0]["payload"]
    c = reader.Cursor(hp, 1)
    hit = reader.skip_hit(c, True)
    slot1 = sa.expressions([{k: e[k] for k in ("opcode", "left", "right", "destination", "comparison")}
                            for e in hit["scripts"][1]["expressions"]])
    slot1_specs = [{"opcode": e["opcode"], "left": list(e["left"]), "right": list(e["right"]),
                    "destination": list(e["destination"]), "comparison": e["comparison"]}
                   for e in hit["scripts"][1]["expressions"]]
    blob = sa.join_expressions(sa.expressions(slot1_specs),
                               sa.expressions([E(ASSIGN, C(cfg.get("strikeStun", 45)), C(0), V(53)), *floor]))
    rest = bytes(hp[c.pos:])  # spawns / sounds after the hit
    e_frames[5]["parts"][0]["payload"] = sa.hit_payload(bytes(hp[1:28]), {0: blob, 1: blob},
                                                         hit["auxiliary"], hit["trailingWord"])[:-0 or None]
    # Keep the other payload kinds (spawn, sounds): rebuild the payload byte.
    pb = hp[0]
    if pb & 6:
        e_frames[5]["parts"][0]["payload"] = bytes([pb]) + e_frames[5]["parts"][0]["payload"][1:] + rest
    if pause("afterAppear"):
        e_frames.insert(3, hold(ca, 2, pause("afterAppear")))
    if pause("afterStrike"):
        e_frames.append(hold(ca, 8, pause("afterStrike")))
    new.append(("SuperStitch_Strike", assemble(post_header, ID["SuperStitch_Launch"], ser_vulnerable(*e_frames),
                                                        transitions=commons(ca))))

    # F: 2MP with a launch to the far side of Dahlia.
    cm = "c.MP"
    f_frames = []
    for f in range(len(st(cm)["frames"])):
        fr = frame(cm, f)
        fr["parts"] = fr["parts"][:1]
        if f == 0:
            fr = only(fr, drop_dests={(1, 133), (1, 127), (1, 176), (32, f32(0)), (32, 0x41b00000)})
            add(fr, [vuln])
            if cfg["launch"].get("hitVar"):
                add(fr, [E(ASSIGN, C(0), C(0), V(cfg["launch"]["hitVar"]))])   # set by the 2MP hit
            if cfg.get("corner"):
                # The side the victim is sent to (over her: the side behind her).
                add(fr, [E(MUL, V(56), C(-1), V(cfg["corner"]["sideVar"]))])
                if cfg["corner"].get("stage"):
                    # Stock tag-outs leave flagVar (v148) at 1: without this, the first super
                    # after a tag took the corner teleport as soon as the 2MP hit, anywhere.
                    add(fr, [E(ASSIGN, C(0), C(0), V(cfg["corner"]["flagVar"]))])
        if f == 2:
            fr = only(fr, keep_dests={V58})
        f_frames.append(fr)
    lau = cfg["launch"]
    hp = f_frames[8]["parts"][0]["payload"]
    c = reader.Cursor(hp, 1)
    hit = reader.skip_hit(c, True)
    rest = bytes(hp[c.pos:])
    launch = sa.expressions([*floor,
        E(ASSIGN, C(lau["hitstop"]), C(0), V(52)), E(ASSIGN, C(2), C(0), V(59)),
        E(MUL, [17, 56], C(-lau["behind"]), V(158)), E(ADD, V(158), [17, 160], V(158)), E(SUB, V(158), V(160), V(158)),
        E(DIV, V(158), C(lau["airTime"]), V(158)), E(MUL, V(158), V(56), V(158)),
        E(ASSIGN, C(lau["up"]), C(0), V(159)), E(ASSIGN, C(lau["stun"]), C(0), V(53)),
        E(ASSIGN, C(3), C(0), V(93)),
        *([E(ASSIGN, C(1), C(0), [129, lau["hitVar"]])] if lau.get("hitVar") else [])])
    lfixed = bytearray(hp[1:28])
    if lau.get("strength") is not None:
        # The 2MP's strength byte (2, medium) picks the undizzy a hit adds; super hits have 0.
        lfixed[11] = lau["strength"]
    payload = sa.hit_payload(bytes(lfixed), {0: launch, 1: launch}, hit["auxiliary"], hit["trailingWord"])
    f_frames[8]["parts"][0]["payload"] = bytes([hp[0]]) + payload[1:] + rest
    f_frames = f_frames[:cfg["launchFrames"]]
    if pause("afterLaunch"):
        f_frames.append(hold(cm, cfg["launchFrames"] - 1, pause("afterLaunch")))
    corner = cfg.get("corner")
    corner_trans = []
    if corner and corner.get("teleport"):
        # Against a wall the victim cannot reach the far side, so they end up above Dahlia and
        # the 236MP angle misses. At the end of the launch: if her room to the wall on the launch
        # side (screen edge v16 / v15 minus wallInset) is under corner.near, she teleports (her
        # 214K vanish and appear) to corner.distance from that wall before the gun raise.
        side, tmp, pinned = V(corner["sideVar"]), V(corner.get("tempVar", 171)), V(corner["flagVar"])
        inset = corner.get("wallInset", 144)
        # corner.checkFrame: the launch frame that makes the check (default its last); with it the
        # launch itself goes to the teleport (v58 = 1 when pinned, so its transitions run there).
        early = corner.get("checkFrame")
        lf = f_frames[-1 if early is None else early]
        add(lf, [E(ASSIGN, C(0), C(0), pinned), E(SUB, V(16), V(160), tmp), E(SUB, tmp, C(inset), tmp)])
        # corner.stage [left, right]: the stage walls. The screen edge must also be the wall.
        walls = corner.get("stage")
        at_r = [E(GE, V(16), C(0), C(walls[1] - 10), True)] if walls else []
        at_l = [E(LT, V(15), C(0), C(walls[0] + 10), True)] if walls else []
        lf["parts"] += [
            cpart([E(EQ, side, C(0), C(1), True), E(LT, tmp, C(0), C(corner["near"]), True)] + at_r,
                  sa.expressions([E(ASSIGN, C(1), C(0), pinned)])),
            cpart([E(EQ, side, C(0), C(-1), True)],
                  sa.expressions([E(SUB, V(160), V(15), tmp), E(SUB, tmp, C(inset), tmp)])),
            cpart([E(EQ, side, C(0), C(-1), True), E(LT, tmp, C(0), C(corner["near"]), True)] + at_l,
                  sa.expressions([E(ASSIGN, C(1), C(0), pinned)]))]
        corner_trans = [auto(ID["SuperStitch_CornerTeleport"],
                             [E(GE, V(magazine), C(0), C(1000000)), E(EQ, pinned, C(0), C(1))]
                             + ([E(EQ, V(lau["hitVar"]), C(0), C(1))] if lau.get("hitVar") else []))]
        if early is not None:
            lf["parts"].append(cpart([E(EQ, pinned, C(0), C(1), True)], sa.expressions([E(ASSIGN, C(1), C(0), V(58))])))
    launch_trans = corner_trans if corner and corner.get("checkFrame") is not None else []
    new.append(("SuperStitch_Launch", assemble(post_header, ID["SuperStitch_AmmoCheck"], ser_vulnerable(*f_frames),
                                                        transitions=launch_trans + commons(cm))))

    # G1 / G2: ammo branches (magazine >= 1,000,000 means at least one round).
    br = "Counter_GotHit_Success_Attack_Branch"
    has_ammo = [E(GE, V(magazine), C(0), C(1000000))]
    g = ser_vulnerable(frame(br, 0))
    new.append(("SuperStitch_AmmoCheck", assemble(
        post_header, ID["SuperStitch_WinPose"], g,
        transitions=([auto(stand, [E(EQ, V(lau["hitVar"]), C(0), C(0))])] if lau.get("hitVar") else [])
        + corner_trans + [auto(ID["SuperStitch_ShotIntro" if cfg.get("shotIntro") else "SuperStitch_Shot"], has_ammo)]
        + commons(ca))))

    # S: quick shot from 236HP, stock firing logic (frames 0, 4, 10-13, 19 kept).
    gs = cfg["shot"].get("state", "s.GunShot_H")
    s0 = frame(gs, 0)
    s0["parts"] = s0["parts"][:4]          # drop the meter-gain part
    s0 = only(s0, drop_dests={(1, 133)}, parts=(0, 1, 2, 3))
    add(s0, [vuln])
    shot = cfg["shot"]
    fire = frame(gs, 12)
    last = frame(gs, 19)
    if rounds:
        import stitch_bullets
        # Super rounds: the flag is copied by each round entity when it spawns (stitch_bullets.py);
        # her own buckshot hits are changed here directly.
        add(s0, [E(ASSIGN, C(1), C(0), V(rounds["flag"]))])
        add(last, [E(ASSIGN, C(0), C(0), V(rounds["flag"]))])
        buck_last = rounds.get("buckshotLast")
        if buck_last:
            # The magazine's last shot is flag 2 (one round left as the shot starts); her own
            # buckshot hits then use buckshotLast (e.g. "stock": the normal trajectory).
            gcond = frame(gs, 0)["parts"][3]
            s0["parts"].append({"cond": sa.condition_with_tests(reader, gcond["cond"], sa.expressions(
                                    [E(16, V(magazine), C(0), C(2000000), True)])),
                                "hdr": list(gcond["hdr"]), "dur": None, "extra": b"", "payload": b"\x00",
                                "expr": sa.expressions([E(ASSIGN, C(2), C(0), V(rounds["flag"]))])})
            fire["parts"] = stitch_bullets.twin_parts(reader, fire["parts"], (gcond["cond"], gcond["hdr"]),
                                                      rounds["flag"], dict(rounds, lastLift=None), False, buck_last)
        else:
            for p in fire["parts"]:
                if p["payload"] and p["payload"][0] & 1:
                    p["payload"] = stitch_bullets.super_payload(p["payload"], rounds, False)
    # Script-only frames take no time (v58): one shot lasts aim + recover ticks.
    recover = (shot["interval"] - shot["aim"]) if "interval" in shot else shot["recover"]
    s_frames = [s0, frame(gs, 4), dur(only(frame(gs, 10)), shot["aim"]), frame(gs, 11), fire,
                dur(only(frame(gs, 13)), recover), last]
    new.append(("SuperStitch_Shot", assemble(post_header, ID["SuperStitch_AmmoLoop"], ser_vulnerable(*s_frames),
                                                      transitions=commons(gs))))
    new.append(("SuperStitch_AmmoLoop", assemble(
        post_header, ID["SuperStitch_ShotsDone"], g, transitions=[auto(ID["SuperStitch_Shot"], has_ammo)] + commons(ca))))

    # H: the whole back-out win pose: WinPose_GrannyHips with its shaking (it moves x by v112
    # and leaves the last offset in place, undone after), then one pass of
    # WinPose_GrannyHips_Loop, then a long vulnerable hold on its last sprite.
    wcfg = cfg.get("winPose", {})
    wp = wcfg.get("state", "WinPose_GrannyHips")
    h_frames = [frame(wp, f) for f in range(len(st(wp)["frames"]))]
    add(h_frames[0], [vuln, E(ASSIGN, C(0), C(0), V(112))])
    undo = only(frame(wp, 0))
    undo["parts"][0]["expr"] = sa.expressions([E(ASSIGN, C(1), C(0), V(58)), E(SUB, V(160), V(112), V(160)),
                                               E(ASSIGN, C(0), C(0), V(112))])
    h_frames.append(undo)
    loop = wcfg.get("loop", wp + "_Loop")
    loop_frames = [frame(loop, f) for f in range(len(st(loop)["frames"]))
                   if any(frame(loop, f)["sprites"][1:])]
    if wcfg.get("loopTicks"):
        # loopTicks: the loop's sprite frames retimed (one value per frame).
        for fr, t in zip(loop_frames, wcfg["loopTicks"]):
            dur(fr, t)
    h_frames += loop_frames
    last = len(st(loop)["frames"]) - 1
    last = max(f for f in range(len(st(loop)["frames"])) if any(frame(loop, f)["sprites"][1:]))
    if wcfg.get("recovery", 40):
        h_frames.append(hold(loop, last, wcfg.get("recovery", 40)))
    if wcfg.get("reverse"):
        # reverse {"sprites", "ticks"}: the pose played back quickly to neutral, body sprites
        # only (no effect layer, no sound, no script).
        rv = wcfg["reverse"]
        for spr in rv["sprites"]:
            fr = hold(loop, last, rv.get("ticks", 2))
            fr["sprites"] = [0, spr, 0]
            h_frames.append(fr)
    # dhcWindow.winPose false: the win pose has no DHC window at all (lastFrame then covers
    # the finisher only).
    dhc_wp = dhc and dhc.get("lastFrame") and dhc.get("winPose", True)
    if dhc and dhc.get("continuous") and not dhc.get("winPose", True):
        add(h_frames[0], win_off)   # the in-super flag (and the dark background) ends here
    if dhc_wp:
        dhc_close(h_frames)
    if keep_level:
        add(h_frames[-1], [level_off])
    new.append(("SuperStitch_WinPose", assemble(post_header, ID.get("SuperStitch_Return", stand), ser_vulnerable(*h_frames),
                                                         transitions=(dhc_trans if dhc_wp else [])
                                                         + commons("Stand"))))

    # After the last shot: a pause on her recovery sprite, then the LP reload.
    done = [hold(gs, 19 if any(frame(gs, 19)["sprites"][1:]) else 18, max(1, pause("afterShots")))]
    if keep_level:
        add(done[0], [level_off])
    done_next = ID["SuperStitch_TagFinish"] if tag else ID["SuperStitch_Reload_LP"] if reload_chain else sid("s.Reload_LP")
    new.append(("SuperStitch_ShotsDone", assemble(post_header, done_next, ser_vulnerable(*done),
                                                           transitions=commons(gs))))

    # Before the first shot: the start of 236HP (raise frames 1096, then 1137-1140) so the
    # firing does not cut into the middle of the animation. Its x shift (817 -> 728 origin)
    # is undone at the end, since every shot does its own.
    intro_cfg = cfg.get("shotIntro") or {}
    gcond0 = frame(gs, 0)["parts"][3]
    i0 = only(frame(gs, 0), keep_dests={V58, (1, 56), (1, 132)})
    i_frames = [i0, dur(only(frame(gs, 1)), intro_cfg.get("raise", 2)), dur(only(frame(gs, 3)), intro_cfg.get("raise", 2))]
    shift = only(frame(gs, 4))
    i_frames.append(shift)
    for f in (5, 6, 7, 8):
        i_frames.append(dur(only(frame(gs, f)), intro_cfg.get("aimFrame", 2)))
    unshift = only(frame(gs, 4))
    unshift["parts"][0]["expr"] = sa.expressions([
        E(ASSIGN, C(1), C(0), V(58)), E(SUB, C(728), C(817), V(170)), E(DIV, V(170), C(2), V(170)),
        E(SUB, V(160), V(170), V(160))])
    i_frames.append(unshift)
    new.append(("SuperStitch_ShotIntro", assemble(post_header, ID["SuperStitch_Shot"], ser_vulnerable(*i_frames),
                                                           transitions=commons(gs))))
    if corner and corner.get("teleport"):
        tp = corner["teleport"]
        def bare_t(n, f, d):
            fr = frame(n, f)
            return {"sprites": fr["sprites"], "parts": [dict(fr["parts"][0], expr=b"", payload=b"\x00", dur=d)]}
        k_frames = [bare_t("s.Teleport_M", f, d) for f, d in tp["vanish"]]
        mv = only(frame("s.Teleport_M", 8), keep_dests={V58})
        mv["parts"] = mv["parts"][:1]
        mv["parts"][0]["payload"] = b"\x00"
        # Target: the wall on the launch side (the screen edge v16 / v15 minus wallInset, where
        # characters stop) minus distance; x writes are applied in her facing.
        inset = corner.get("wallInset", 144)
        mv["parts"][0]["expr"] = sa.expressions([
            E(ASSIGN, C(1), C(0), V(58)), E(ASSIGN, C(0), C(0), pinned),
            E(ASSIGN, C(0), C(0), V(158)), E(ASSIGN, C(0), C(0), V(159))])
        mv["parts"] += [
            cpart([E(EQ, side, C(0), C(1), True)], sa.expressions([E(SUB, V(16), C(inset + corner["distance"]), tmp)])),
            cpart([E(EQ, side, C(0), C(-1), True)], sa.expressions([E(ADD, V(15), C(inset + corner["distance"]), tmp)])),
            cpart([E(EQ, V(58), C(0), C(1), True)], sa.expressions([
                E(SUB, tmp, V(160), tmp), E(MUL, tmp, V(56), tmp), E(ADD, V(160), tmp, V(160))]))]
        k_frames.append(mv)
        k_frames += [bare_t("Teleport_End", f, d) for f, d in tp["appear"]]
        new.append(("SuperStitch_CornerTeleport", assemble(post_header, ID["SuperStitch_ShotIntro"],
                                                                    ser_vulnerable(*k_frames), transitions=commons(gs))))

    for i, n in enumerate(reload_chain):
        s0 = st(n)
        b = bytearray(foit[s0["start"]:s0["end"]])
        at = s0["successorField"] - s0["start"]
        nxt = ID["SuperStitch_" + reload_chain[i + 1].replace("s.", "")] if i + 1 < len(reload_chain) \
            else int.from_bytes(b[at:at + 2], "little")
        b[at:at + 2] = int(nxt).to_bytes(2, "little")
        # Transitions into the chain (Reload_Flick -> Reload_Catch is one) go to the copies too.
        for ta, _ in s0["transitions"]:
            o = ta - s0["start"]
            t = names[int.from_bytes(b[o:o + 2], "little")]
            if t in reload_chain:
                b[o:o + 2] = ID["SuperStitch_" + t.replace("s.", "")].to_bytes(2, "little")
        new.append(("SuperStitch_" + n.replace("s.", ""), bytes(b)))
    if tag:
        # T: tag-in finisher. Her 214K vanish, then she reappears in the air beside the victim
        # (k129 is the opponent in her own scripts, as in Counter_GotHit_Success_Teleport) and
        # plays TagIn_Normal_Anim: the feather swirl tracks the victim (x = victim x - facing *
        # distance, y = victim y + up, floating: v59 / v158 / v159 = 0), then the tag-in's
        # buckshot hit (frame 13 part hitPart: the wide cone of sprite 2016) with the configured
        # hitstop (v52 and the fixed field), knockback (v158 away, v159 down) and damage, then the
        # recoil hop of frame 18 and the stock tag-in fall (TagIn_Normal_Anim_Fall_Start -> Land
        # -> Stand). Only the hit's own sound is kept (the tag-in's other cues are voice/whoosh).
        ta = tag.get("state", "TagIn_Normal_Anim")
        tframes = []
        for f, d in tag.get("vanish", [[1, 3], [3, 3], [4, 4], [5, 4]]):
            tframes.append(hold("s.Teleport_M", f, d))
        n_vanish = len(tframes)
        add(tframes[0], [E(ASSIGN, V(23), C(0), V(56)), E(ASSIGN, C(0), C(0), V(59)),
                         E(ASSIGN, C(0), C(0), V(158)), E(ASSIGN, C(0), C(0), V(159))])
        tmp = V(tag.get("tempVar", 170))
        # target: the operand kind that reads the opponent (129 read 0 here live; 17 is what her
        # CommandJump_Setup and Valentine's / Peacock's teleports use). debugVars: the target's
        # x / y and k129's x / y are copied there each frame, for the recorder.
        tk = tag.get("target", 129)
        track = [E(MUL, V(56), C(-tag.get("distance", 250)), tmp), E(ADD, tmp, [tk, 160], tmp),
                 E(SUB, tmp, V(160), tmp), E(MUL, tmp, V(56), tmp), E(ADD, V(160), tmp, V(160)),
                 E(ADD, [tk, 161], C(tag.get("up", 20)), V(161)),
                 E(ASSIGN, C(0), C(0), V(59)), E(ASSIGN, C(0), C(0), V(158)), E(ASSIGN, C(0), C(0), V(159))]
        if tag.get("debugVars"):
            dv = tag["debugVars"]
            track += [E(ASSIGN, [tk, 160], C(0), V(dv[0])), E(ASSIGN, [tk, 161], C(0), V(dv[1])),
                      E(ASSIGN, [129, 160], C(0), V(dv[2])), E(ASSIGN, [129, 161], C(0), V(dv[3]))]
        # trackFromVanish: the last n vanish frames move her already (more time for the camera).
        for fr in tframes[n_vanish - tag.get("trackFromVanish", 0):n_vanish] if tag.get("trackFromVanish") else []:
            add(fr, track)
        hit_f = tag.get("hitFrame", 13)
        for f in tag.get("swirl", [[1, 3], [3, 2], [4, 2], [5, 2], [6, 2], [8, 2], [10, 2], [12, 3]]):
            fr = hold(ta, f[0], f[1])
            add(fr, track)
            tframes.append(fr)
        hf = frame(ta, hit_f)
        hp = hf["parts"][tag.get("hitPart", 4)]["payload"]
        c = reader.Cursor(hp, 1)
        hit = reader.skip_hit(c, True)
        spawns = bytes(hp[c.pos:])
        fixed = bytearray(bytes.fromhex(tag["hitFixed"]) if tag.get("hitFixed") else hp[1:28])
        if "hitstop" in tag or "fixedHitstop" in tag:
            fixed[16:18] = int(tag.get("fixedHitstop", tag.get("hitstop"))).to_bytes(2, "little")
        if "damage" in tag:
            fixed[7:9] = int(tag["damage"]).to_bytes(2, "little")
        over = list(floor)
        if "knockback" in tag:
            kx, ky = tag["knockback"]
            over += [E(ASSIGN, C(kx), C(0), V(158)), E(ASSIGN, C(ky), C(0), V(159))]
        if "hitstop" in tag:
            over.append(E(ASSIGN, C(tag["hitstop"]), C(0), V(52)))
        slots = {}
        # hitScript: [[var, value] or ["air", var, add], ...] replaces slots 0 and 1 (e.g. Double's
        # Morph_12, her Black Dahlia morph); the overrides above still come last.
        hs_cfg = tag.get("hitScript")
        if hs_cfg:
            def _hs(r):
                # [var, value]; ["air", var, add] (if the victim is airborne, v7); ["ground", var,
                # add] (if not); ["raw", op, left, right, dest] with [kind, value] operands (hashes).
                if r[0] == "air":
                    return E(IF_NONZERO, C(r[2]), V(7), V(r[1]))
                if r[0] == "ground":
                    return E(IF_ZERO, C(r[2]), V(7), V(r[1]))
                if r[0] == "raw":
                    return E(r[1], list(r[2]), list(r[3]), list(r[4]))
                return E(ASSIGN, C(r[1]), C(0), V(r[0]))
            hs = [_hs(r) for r in hs_cfg]
            hit = dict(hit, scripts=[sc for sc in hit["scripts"] if sc["slot"] not in (0, 1)])
            slots[0] = slots[1] = sa.expressions(hs + over)
        for sc in hit["scripts"]:
            es = [{k: e[k] for k in ("opcode", "left", "right", "destination", "comparison")} for e in sc["expressions"]]
            es = [dict(e, left=list(e["left"]), right=list(e["right"]), destination=list(e["destination"])) for e in es]
            slots[sc["slot"]] = sa.expressions(es + (over if sc["slot"] in (0, 1) else []))
        body = sa.hit_payload(bytes(fixed), slots, hit["auxiliary"], hit["trailingWord"])
        sound = next((p["payload"] for p in hf["parts"] if p["payload"] and p["payload"][0] == 4), None)
        hit_frame = {"sprites": hf["sprites"], "parts": [dict(hf["parts"][0])]}
        hit_frame["parts"][0]["expr"] = sa.expressions([E(ASSIGN, C(1), C(0), V(58))])
        hit_frame["parts"][0]["payload"] = (bytes([hp[0] | (4 if sound else 0)]) + body[1:] + spawns
                                            + (bytes(sound[1:]) if sound else b""))
        tframes.append(hit_frame)
        recoil_f = tag.get("recoilFrame", 18)
        n_before_after = len(tframes)
        for f in tag.get("after", [[15, 3], [16, 4], [17, 3], "recoil", [19, 3], [20, 4], [22, 4], [23, 4]]):
            if f == "recoil":
                rf = only(frame(ta, recoil_f), drop_dests={(32, 0x41b00000)})
                tframes.append(rf)
            else:
                tframes.append(hold(ta, f[0], f[1]))
        if dhc and dhc.get("finisher"):
            # finisher [open, close]: positions in ``after``; DHC-able from open until close.
            o, cl = dhc["finisher"]
            if o is not None:   # null: already open (continuous)
                add(tframes[n_before_after + o], win_on)
            add(tframes[n_before_after + cl], win_off)
        if dhc and dhc.get("lastFrame"):
            dhc_close(tframes)
        if keep_level:
            add(tframes[-1], [level_off])
        t_header = post_header
        if tag.get("dropHeaderTags"):
            # e.g. 09067a0b: on Stand and grounded states, not on Double's Morph_12 / teleports
            # (it held her on the ground: her y writes did nothing live).
            h = bytearray(post_header)
            tags_ = [bytes(h[3 + 4 * i:7 + 4 * i]) for i in range(h[2])]
            kept = [t for t in tags_ if t.hex() not in tag["dropHeaderTags"]]
            t_header = bytes([h[0], h[1], len(kept)]) + b"".join(kept)
        follow_routes = []
        if follow:
            # Only the first recovery pose after the final blast arms these
            # routes. v145 is the spent launch-hit latch, local to this chain.
            add(tframes[0], [E(ASSIGN, C(0), C(0), V(145))])
            add(tframes[n_before_after], [E(ASSIGN, C(2), C(0), V(145))])
            add(tframes[n_before_after + 1], [E(ASSIGN, C(0), C(0), V(145))])
            for value in follow["ready"]:
                for kick in follow["buttons"]:
                    route = auto(ID["SuperStitch_Doily"], [
                        E(EQ, V(145), C(0), C(2)), E(EQ, V(100), C(0), C(value))])
                    cond = transition_edits.parse_condition(reader, route, 2)
                    cond["flags"] &= ~4
                    cond["steps"][0]["buttons"][{"LK": 3, "MK": 4, "HK": 5}[kick]] = 3
                    follow_routes.append(route[:2] + transition_edits.serialize_condition(cond))
        new.append(("SuperStitch_TagFinish", assemble(
            t_header, ID["SuperStitch_ReturnAir"] if follow else sid(tag.get("then", "TagIn_Normal_Anim_Fall_Start")), ser_vulnerable(*tframes),
            transitions=(dhc_trans if dhc and (dhc.get("finisher") or dhc.get("lastFrame")) else []) + commons(ta) + follow_routes)))
    if follow:
        cleanup = [vuln, level_off, *win_off,
                   *[E(ASSIGN, C(0), C(0), V(v)) for v in (143, 145, 148, 167)],
                   *[E(8, V(v), C(0), V(v)) for v in (164, 165, 166)]]
        exit_script = b"\x01" + sa.expressions([E(ASSIGN, C(0), C(0), V(60)), *cleanup])
    if early_out:
        # The super dropped (the 2MP missed, the victim died or got out of the combo). As
        # Double's Morph_EarlyOut: a script-only state that ends the in-super flag (v72: the dark
        # background and the DHC window), then goes to the air or ground neutral state.
        x0 = {"sprites": list(frame(br, 0)["sprites"]), "parts": [dict(
            frame(br, 0)["parts"][0], cond=None, payload=b"\x00", extra=b"", expr=sa.expressions(
                [E(ASSIGN, C(1), C(0), V(58))] + [E(ASSIGN, C(0), C(0), V(v)) for v in early_out["clear"]]))]}
        new.append(("SuperStitch_EarlyOut", assemble(
            header("j.Anim_EndBranch") if follow else post_header, stand, ser_vulnerable(x0),
            **({"script": exit_script} if follow else {}),
            transitions=commons("Stand") + [auto(sid("j.Anim_EndBranch"), [E(EQ, V(5), C(0), C(0))])])))
    if follow:
        # The three stock teleports have byte-identical animation scripts.
        # Keep the initialization and final 11 ticks, including the Doily child
        # handshake (v173), movement, fade and the stock v61=23 window.
        src = follow["source"]
        if follow["ready"] != [4, 5, 6] or follow["ticks"] != 11:
            raise ValueError("Unexpected Doily readiness or startup length")
        source = st(src)
        a, b = source["script"]
        start = frame(src, 0)
        add(start, [level_off, vuln, E(ASSIGN, C(0), C(0), V(133)),
                    E(ASSIGN, C(0), C(0), V(158)), E(ASSIGN, C(1), C(0), V(72))])
        tail = [frame(src, i) for i in range(5, 13)]
        if [fr["parts"][0]["dur"] for fr in tail] != [4, 3, 2, None, 1, None, 4, None]:
            raise ValueError("Teleport startup changed")
        tail[0]["parts"] = tail[0]["parts"][:1]  # omit the conditional shortcut
        dur(tail[0], 1)
        if follow.get("landAtDoily"):
            # The finisher starts above the floor. Stock 214K assumes a ground
            # start and computes horizontal velocity only. Land while hidden.
            add(tail[4], [E(ASSIGN, C(0), C(0), V(161)), E(ASSIGN, C(0), C(0), V(159)),
                          E(ASSIGN, C(3), C(0), V(59))])
            # Finish at the floor Doily even if the stock velocity was clamped
            # (1350 units). Use its normal -14 offset and facing-relative x.
            add(tail[-1], [E(SUB, V(173), C(14), V(175)), E(SUB, V(175), V(160), V(175)),
                           E(MUL, V(175), V(56), V(175)), E(ADD, V(160), V(175), V(160)),
                           E(ASSIGN, C(0), C(0), V(161)), E(ASSIGN, C(0), C(0), V(158)),
                           E(ASSIGN, C(0), C(0), V(159))])
        add(tail[-1], win_off)
        new.append(("SuperStitch_Doily", assemble(
            header(src), sid("Teleport_End"), ser(start, *tail), tick(src),
            script=bytes(foit[a:b]), transitions=commons(src))))
        # Leave the super header before handing control to the stock idle/fall
        # states. Keep air momentum on the normal finisher, unlike earlyOut.
        for name, dest in (("SuperStitch_Return", stand), ("SuperStitch_ReturnAir", sid(tag["then"]))):
            reset = only(frame(br, 0), keep_dests={V58})
            no_payload(reset)
            add(reset, cleanup)
            new.append((name, assemble(header("j.Anim_EndBranch"), dest, ser(reset),
                                       script=exit_script)))
    if split_recovery:
        new.append(("SuperStitch_Recovery", recovery))
    if [n for n, _ in new] != order:
        raise ValueError("State order mismatch")
    if early_out:
        # exits: {state: [tests, ...]}: each entry is one transition to SuperStitch_EarlyOut, placed
        # first; a test is [opcode, left operand, value]. The missed-2MP exit of AmmoCheck (stock
        # Stand) is sent there too.
        out = []
        for n, b in new:
            extra = [auto(ID["SuperStitch_EarlyOut"], [E(op, list(left), C(0), C(val)) for op, left, val in tests])
                     for tests in early_out["exits"].get(n, [])]
            if n == "SuperStitch_AmmoCheck" and lau.get("hitVar"):
                miss = auto(stand, [E(EQ, V(lau["hitVar"]), C(0), C(0))])
                if b.count(miss) != 1:
                    raise ValueError("earlyOut: missed-launch exit not found")
                b = b.replace(miss, ID["SuperStitch_EarlyOut"].to_bytes(2, "little") + miss[2:])
            if extra:
                sp_ = sa._state_spans(reader, b, reader.Cursor(b, 0))
                h_end, t0_ = sp_["headerEnd"], sp_["script"][1]
                cnt = int.from_bytes(b[h_end:h_end + 2], "little") + len(extra)
                b = b[:h_end] + cnt.to_bytes(2, "little") + b[h_end + 2:t0_] + b"".join(extra) + b[t0_:]
            out.append((n, b))
        new = out
    if dhc and dhc.get("states"):
        # states: these get the DHC_Out route too (first, as in stock supers), so with
        # continuous the whole super from the trigger on is DHC-able while v72 is up (stock
        # level 3s keep v72 from the flash until late in their last state).
        out = []
        for n, b in new:
            if n in dhc["states"] and dhc_trans[0] not in b:
                sp_ = sa._state_spans(reader, b, reader.Cursor(b, 0))
                h_end, t0_ = sp_["headerEnd"], sp_["script"][1]
                cnt = int.from_bytes(b[h_end:h_end + 2], "little") + 1
                b = b[:h_end] + cnt.to_bytes(2, "little") + b[h_end + 2:t0_] + dhc_trans[0] + b[t0_:]
            out.append((n, b))
        new = out
    replace_from = cfg["invulnerability"].get("replace")
    if replace_from is not None and replace_from != invuln["value"]:
        # Copied stock frames and ticks write their own invulnerability type (23, the guard
        # kind that blocks attacks); those writes take the configured type instead.
        old = sa.expressions([E(ASSIGN, C(replace_from), C(0), V(invuln["variable"]))])
        newb = sa.expressions([E(ASSIGN, C(invuln["value"]), C(0), V(invuln["variable"]))])
        swaps = []
        for more in (0, 2):
            o, nb = bytearray(old), bytearray(newb)
            o[3] |= more
            nb[3] |= more
            swaps.append((bytes(o), bytes(nb)))
        new = [(n, _swap_all(b, swaps)) for n, b in new]
    if hasattr(sa, "_stock_assemble_state"):
        sa.assemble_state = sa._stock_assemble_state
    # retime: [{"state", "frame", "split": [[source state or null, source frame, ticks], ...]}].
    # A held frame of a built state becomes a run of frames whose ticks add up to its own, so the
    # timing is unchanged: the first keeps the frame's parts (scripts, hits, sounds) and takes the
    # first entry's sprite (null: its own); the rest show the source frames' sprites and carry only
    # the frame's invulnerability writes (written every frame in these states).
    retime = cfg.get("retime")
    if retime:
        inv_var = invuln["variable"]
        rebuilt = []
        for n, b in new:
            edits = sorted((e for e in retime if e["state"] == n), key=lambda e: -e["frame"])
            if edits:
                sp = sa._state_spans(reader, b, reader.Cursor(b, 0))
                frames = [sa.parse_frame(reader, b, f) for f in sp["frames"]]
                for e in edits:
                    fr = frames[e["frame"]]
                    total = fr["parts"][0]["dur"]
                    if total is None or sum(t for _, _, t in e["split"]) != total:
                        raise ValueError(f"retime {n} frame {e['frame']}: ticks must add up to {total}")
                    keep = [r for r in sa.split_records(fr["parts"][0]["expr"])
                            if sa.destination_of(r) == (1, inv_var)]
                    run = []
                    for i, (src, sf, t) in enumerate(e["split"]):
                        sprites = fr["sprites"] if src is None else frame(src, sf)["sprites"]
                        if i == 0:
                            f0 = dict(fr, sprites=list(sprites))
                            f0["parts"] = [dict(fr["parts"][0], dur=t)] + [
                                dict(q, dur=min(q["dur"], t)) if q["dur"] is not None else q for q in fr["parts"][1:]]
                            run.append(f0)
                        else:
                            run.append({"sprites": list(sprites), "parts": [dict(
                                fr["parts"][0], cond=None, expr=sa.join_expressions(*keep), dur=t,
                                extra=b"", payload=b"\x00")]})
                    frames[e["frame"]:e["frame"] + 1] = run
                body = bytearray(b[:sp["frames"][0][0] - 2]) if sp["frames"] else None
                body += len(frames).to_bytes(2, "little")
                for f in frames:
                    body += sa.serialize_frame(f)
                body += b[sp["frames"][-1][1]:]
                b = bytes(body)
            rebuilt.append((n, b))
        new = rebuilt
    # muteSounds: {"cues": [hex ids], "silent": hex id, "keep": [state names]}. Sound cues are
    # 4-byte ids in a part's sound list; the listed (voice) cues are swapped for an id no sound
    # bank holds, which plays nothing (stock WinPose_GrannyHips already references such a cue).
    mute = cfg.get("muteSounds")
    if mute:
        silent = bytes.fromhex(mute["silent"])
        keep = set(mute.get("keep", ()))
        out = []
        for n, b in new:
            if n not in keep:
                for cue in mute["cues"]:
                    b = b.replace(bytes.fromhex(cue), silent)
            out.append((n, b))
        new = out
    return new, ID


def _swap_all(data, swaps):
    for old, new in swaps:
        data = data.replace(old, new)
    return data


def entry_inserts(reader, foit, art_size, stock_foit, stock_art, cfg, entry_id):
    """214PP records: each stock state's records into the stock super, retargeted to the new
    entry and placed in the staged state before its first Super Reload record.

    cfg["cancelFrom"] also gives states that had no such records in stock (the 623P Parting
    Gift states) another state's ones. A listed state without a Super Reload route is left
    alone, so nothing changes when the preset that opens those cancels is off."""
    stock = sa.root_spans(reader, stock_foit, stock_art)
    sn = [s["name"] for s in stock["states"]]
    cur = sa.root_spans(reader, foit, art_size)
    cn = [s["name"] for s in cur["states"]]
    src = sn.index(cfg["inputFrom"])
    drop_left = [tuple(x) for x in cfg.get("dropTests", [])]
    inserts = []
    borrowed = {state: item["from"] for item in cfg.get("cancelFrom", []) for state in item["states"]}
    if not set(borrowed) | set(borrowed.values()) <= set(sn):
        raise ValueError("cancelFrom names an unknown state")
    for s in stock["states"]:
        recs = []
        source = stock["states"][sn.index(borrowed.get(s["name"], s["name"]))]
        for a, b in source["transitions"]:
            if int.from_bytes(stock_foit[a:a + 2], "little") == src:
                cond = transition_edits.parse_condition(reader, stock_foit, a + 2)
                for step in cond["steps"]:
                    if step["tests"]:
                        kept = [r for r in transition_edits.split_expressions(step["tests"])
                                if transition_edits._left(r) not in drop_left]
                        step["tests"] = sa.join_expressions(*kept)
                recs.append(int(entry_id).to_bytes(2, "little") + transition_edits.serialize_condition(cond))
        if not recs:
            continue
        cs = cur["states"][s["stateId"]]
        if cs["name"] != s["name"]:
            raise ValueError("State order differs from stock")
        targets = [cn[int.from_bytes(foit[a:a + 2], "little")] for a, _ in cs["transitions"]]
        index = next((i for i, t in enumerate(targets) if t in cfg["insertBefore"]), None)
        if index is None:
            if s["name"] in borrowed:
                continue
            index = 0
        for r in recs:
            inserts.append((s["stateId"], index, r))
    return inserts


def dhc_replacements(reader, foit, art_size, cfg):
    """The Blockbuster Sequel (DHC) path to Dahlia's supers.

    The partner's DHC is read in Offscreen_Idle_Loop / Offscreen_Idle_SingleFrame, which go
    to DHCn (input) and later DHCn_ToSuper, whose successor is the super. For each entry of
    cfg["dhc"]: DHCn_ToSuper's successor becomes ``super``; in the DHCn input records the
    tests whose left side is in ``dropTests`` are removed and ``addTestsFrom`` (a DHC state
    whose first record holds them) adds the listed tests.
    """
    import transition_edits as te
    spans = sa.root_spans(reader, foit, art_size)
    names = [s["name"] for s in spans["states"]]
    reps = []

    def records(target):
        out = []
        for src in ("Offscreen_Idle_Loop", "Offscreen_Idle_SingleFrame"):
            for a, b in spans["states"][names.index(src)]["transitions"]:
                if int.from_bytes(foit[a:a + 2], "little") == names.index(target):
                    out.append((a, b))
        return out

    for entry in cfg.get("dhc", []):
        to_super = spans["states"][names.index(entry["state"] + "_ToSuper")]
        f = to_super["successorField"]
        reps.append((f, f + 2, names.index(entry["super"]).to_bytes(2, "little")))
        add = []
        if entry.get("addTestsFrom"):
            a, _ = records(entry["addTestsFrom"])[0]
            first = te.parse_condition(reader, foit, a + 2)["steps"][0]["tests"]
            add = [r for r in te.split_expressions(first) if list(te._left(r)) in entry["addTests"]]
            if len(add) != len(entry["addTests"]):
                raise ValueError("DHC test to add not found")
        drop = [tuple(x) for x in entry.get("dropTests", [])]
        for a, b in records(entry["state"]):
            cond = te.parse_condition(reader, foit, a + 2)
            step = cond["steps"][0]
            kept = [r for r in te.split_expressions(step["tests"]) if te._left(r) not in drop]
            step["tests"] = te.join_expressions(add + kept)
            reps.append((a, b, bytes(foit[a:a + 2]) + te.serialize_condition(cond)))
    return reps
