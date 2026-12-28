"""Extra hitstop and a wallbounce when a strike counterhits (preset kind ``counterhit-wallbounce``)."""
import hit_prepends as hp

HITSTOP, COUNTERHIT, BY_ASSIST = 52, 70, 94
VICTIM, ATTACKER = 1, 129


def compile_counterhit(asset, preset):
    """Counterhits freeze both fighters ``hitstop`` ticks longer and react with ``reaction``.

    Hit scripts run on the victim: v70 is its counterhit flag and v7 its
    blocked flag. A hitstop written by a script replaces the hit's own value,
    so the write is that value plus the extra ticks. It goes first, so a blocked hit still gets the
    stock block values. The reaction goes last because the stock scripts end
    by writing v93, and a blocked hit then gets that stock value back.
    ``launch`` optionally gives a part its own counterhit speed (v158, v159)
    the same way, and ``hold`` freezes only the victim for that many ticks
    more, so the attacker acts first. Assist hits (v94) keep every stock value.
    """
    from compile_preset import PresetError, _const
    if asset.sha256 != preset["foitSha256"]:
        raise PresetError("Recheck the counterhit scripts against this FOIT")

    def when(value, test, destination):
        return {"opcode": hp.SET_IF, "left": _const(value), "right": [1, test], "destination": destination}

    def counterhit(speed, plain, blocked, variable):
        """Write ``speed`` on a counterhit, then give assist and blocked hits their stock value back."""
        return [when(speed, COUNTERHIT, [1, variable])] + [
            {"opcode": hp.SET_IF, "left": list(value["left"]), "right": [1, test], "destination": [1, variable]}
            for value, test in ((plain, BY_ASSIST), (blocked, hp.BLOCKED))]

    hits = hp.hit_catalog(asset.reader, asset.foit, asset.art_size)
    edits = []
    for part, damage in preset["parts"].items():
        found = [h for h in hits if not h["entityPath"] and h["state"] == preset["state"]
                 and h["frame"] == preset["frame"] and h["part"] == int(part)]
        if len(found) != 1 or int.from_bytes(asset.foit[found[0]["offset"] + 7:found[0]["offset"] + 9], "little") != damage:
            raise PresetError(f"{preset['state']} part {part}: unexpected hit")
        scripts = [s for s in hp._scripts(found[0]) if s["slot"] in (0, 1)]
        if len(scripts) != 2:
            raise PresetError(f"{preset['state']} part {part}: expected airborne and grounded scripts")
        for script in scripts:
            last = script["expressions"][-1]
            if (last["opcode"], last["destination"], last["left"][0]) != (hp.ASSIGN, (1, hp.REACTION), 0):
                raise PresetError(f"{preset['state']} part {part}: the script does not end with its reaction")
            place = {**{key: found[0][key] for key in hp.SELECTOR}, "entityPath": [], "slot": script["slot"]}
            if not any(e["opcode"] == hp.ASSIGN and e["left"][0] == 0 and e["destination"] == (1, hp.SCRATCH)
                       for e in script["expressions"]):
                raise PresetError(f"{preset['state']} part {part}: the script does not set the scratch variable")
            offset = found[0]["offset"]
            total = int.from_bytes(asset.foit[offset + 16:offset + 18], "little") + preset["hitstop"]
            # Scratch: a counterhit that is not from an assist. The stock script writes it again afterwards.
            edits.append({**place, "records": [
                {"opcode": hp.ASSIGN, "left": [1, COUNTERHIT], "right": _const(0), "destination": [1, hp.SCRATCH]},
                when(0, BY_ASSIST, [1, hp.SCRATCH]),
                when(total + preset.get("hold", {}).get(part, 0), hp.SCRATCH, [VICTIM, HITSTOP]),
                when(total, hp.SCRATCH, [ATTACKER, HITSTOP])]})
            launch = []
            for variable, speed in preset.get("launch", {}).get(part, {}).items():
                variable = int(variable)
                # A blocked hit gets its stock value back: the last plain value, or the v7 override after it.
                stock = [e for e in script["expressions"] if e["destination"] == (1, variable)]
                plain = [i for i, e in enumerate(stock) if e["opcode"] == hp.ASSIGN and e["left"][0] == 0]
                stock = stock[plain[-1]:] if plain else []
                if not stock or any(e["left"][0] or e["opcode"] != hp.SET_IF
                                    or tuple(e["right"]) != (1, hp.BLOCKED) for e in stock[1:]):
                    raise PresetError(f"{preset['state']} part {part}: v{variable} is not a plain stock value")
                launch += counterhit(speed, stock[0], stock[-1], variable)
            edits.append({**place, "end": True,
                          "records": launch + counterhit(preset["reaction"], last, last, hp.REACTION)})
    return {"edits": [], "hitScriptPrepends": edits}
