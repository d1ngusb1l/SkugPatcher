"""A held button changes how a grab releases its victim (preset kind ``held-release``)."""

VICTIM = 65


def compile_held_release(asset, preset):
    """With ``button`` held on the release tick, the victim gets ``release`` instead of the stock launch.

    The stock part still runs first. The added part follows it in the same
    tick, as the two release parts of Robo-Fortune's s.IronClaw_Grab_Slam f6 do.
    """
    import compile_preset as cp
    if asset.sha256 != preset["foitSha256"]:
        raise cp.PresetError("Recheck the release against this FOIT")
    state, frame = asset.state(preset["state"]), preset["frame"]
    if any(p["frame"] == frame and p["part"] for p in asset.state_parts(state)):
        raise cp.PresetError(f"{state['name']} frame {frame}: expected one part")
    stock = {e["destination"]: e["left"] for e in asset.part(state, frame)["expressions"]}
    release = {int(variable): value for variable, value in preset["release"].items()}
    if not all((VICTIM, variable) in stock for variable in release):
        raise cp.PresetError(f"{state['name']} frame {frame}: the release writes changed")
    ref = preset["conditionFrom"]
    source = asset.state(ref["state"])
    condition = asset.part(source, ref["frame"], ref["part"])["condition"]
    step, = condition["steps"]
    held = [cp.IGNORED] * len(step["buttons"])
    held[cp.BUTTONS[preset["button"]]] = cp.HELD
    if condition["flags"] or condition["buffer"] or step["tests"] or step["directions"] != [9, 10, 10] or step["buttons"] != held:
        raise cp.PresetError("Expected a condition that only checks the held button")
    build = cp._builder(asset, None, cp.selector(source, ref["frame"], ref["part"]))
    edit = build(state, frame, [cp._assign([VICTIM, variable], cp._const(value))
                                for variable, value in release.items()])
    edit["condition"] = {key: edit["condition"][key] for key in ("stateId", "state", "frame", "part")}
    return {"edits": [], "framePartBuildInserts": [edit]}
