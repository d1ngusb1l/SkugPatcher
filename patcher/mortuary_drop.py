"""Valentine's grounded Izuna Drop entry and post-slam chase."""
from scalpel_followup import flag, op


def compile_drop(asset, preset):
    import compile_preset as cp
    if asset.sha256 != preset["foitSha256"]:
        raise ValueError("Recheck Izuna Drop and air Alpha Blade gates")
    entry = cp.selector(asset.state("IzunaDrop_GrabAttempt"), 2)
    slam = asset.state("IzunaDrop_Slam")
    bounce = asset.state("IzunaDrop_BounceLoop")
    normals = asset.state("Normals")
    states = asset.root["states"]
    edits, inserts, cancels = [], [], []

    def change(frame, variable, old, new):
        i, expr = cp.find_one([(i, e) for i, e in enumerate(asset.part(slam, frame)["expressions"])
                               if e["destination"] == (1, variable) and e["left"] == (0, cp.bits(old))],
                              "Izuna slam constant")
        edits.append(cp.script_edit(slam, frame, i, expr, "left", new))

    def append(state, frame, *records):
        start = len(asset.part(state, frame)["expressions"])
        for i, record in enumerate(records, start):
            inserts.append(dict(cp.selector(state, frame), index=i, raw=record))

    change(0, 116, 1200, 1020)
    change(4, 158, -12, 12)
    # Release sets the victim facing opposite Valentine with relative speed -12.
    # Follow TeleportGrab's one-tick equivalent in facing-relative velocity.
    # Include the victim's first tick of travel, then match their speed.
    append(slam, 5,
           op([1, 170], 3, [65, 160], [1, 160]),
           op([1, 158], 4, [1, 170], [1, 56]),
           # The victim faces opposite Valentine. Place her behind their back.
           op([1, 158], 2, [1, 158], cp._const(12 + 80)),
           cp._assign([1, 164], cp._const(0)),
           # SuperJump_Start clears v126. All six normals read it on entry.
           cp._assign([1, 126], cp._const(0)),
           cp._assign(flag(35), cp._const(1)))
    append(slam, 6, cp._assign([1, 158], cp._const(12)),
           cp._assign([1, 164], cp._const(1)))
    append(slam, 7, cp._assign([1, 56], [1, 23]))
    # Native air Bypass checks flag 35 for every strength. Jump starts also
    # reset the air action bank. Leave other air resources alone.
    for name in ("IzunaDrop_Recovery", "JumpLand", "JumpLand_NoBlocking"):
        append(asset.state(name), 0, cp._assign(flag(35), cp._const(0)))

    for state in (slam, bounce):
        for index in range(6, 18, 2):
            target = normals["transitions"][index]["target"]
            if states[target]["name"] not in ("j.WP", "j.WK", "j.MP", "j.MK", "j.HP", "j.HK"):
                raise ValueError("Unexpected air normal input")
            cancels.append(dict(
                entityPath=[], state=state["name"], stateId=state["stateId"],
                beforeStockIndex=None, target=states[target]["name"], targetId=target,
                input=dict(state="Normals", stateId=normals["stateId"],
                           transition=index, targetId=target),
                tests=None, testsStep=0, dropTests=[], buttons=[],
                rawTests=[cp._test([1, 5], 18, 0), cp._test([1, 133], 18, 1),
                          cp._test(flag(35), 18, 1)]))
    # Operation_GrabAttempt uses a 20-tick stun seed without a v53 override.
    return dict(edits=[dict(entry, expected=0, value=20)],
                frameScriptEdits=edits, frameExpressionInserts=inserts,
                transitionComposeInserts=cancels,
                fieldEdits=[dict(entry, field="height", expected=4, value=3)],
                contactEdits=[dict(entry, case=case, expected=old, value=new) for case, old, new in (
                    ("groundedBlock", 3, 2), ("airborneHit", 0, 3), ("airborneBlock", 0, 2))])
