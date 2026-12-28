# Making complex patches

The Patch Maker window changes numbers that a move already has. This guide covers what it
cannot do: new cancels, new inputs, new script lines, extra hits and new moves. You write a
small preset, check it without the game, try it in a test copy, and export a `.patch` file.

Other pages:

- [Preset reference](preset-reference.md): what each kind of preset can change.
- [Game data](game-data.md): what the states, variables and exits mean.

You need Python 3.11 or newer, Git, your own copy of Skullgirls 2nd Encore (retail 3.7.20), and
[SkullLoader](https://github.com/Skullgirls-Communitys-Cut/SkullLoader) in it. For a new kind of
change you also need to read and write a little Python. Commands are for PowerShell, with `py -3`
as Python.

Never put game files, or files built from them such as `.gfs` archives, in the repository or in
something you share. A `.patch` file holds only the changes.

## 1. Set up

Clone the repository into an empty folder and work from that folder:

```powershell
mkdir skug; cd skug
git clone https://github.com/d1ngusb1l/SkugPatcher
mkdir runtime
$GAME = "D:\SteamLibrary\steamapps\common\Skullgirls"   # your own game folder
$FOITS = "$GAME\data01\characters-foits.gfs"
```

`data01` in the game folder must be stock. SkullLoader and SkugMoves write to `data02`, so it
normally is. If it is not, let Steam verify the game files first.

Check that everything works by building a preset that already exists:

```powershell
py -3 SkugPatcher/patcher/compile_preset.py $GAME SkugPatcher/presets/fukua/dash-speed.preset.json --profile profiles/check
```

It should print the path of a new file, `profiles\check\fukua\dash-speed.json`.

## 2. Look at the move

`tools/foit.py` prints a fighter file in readable form. It only reads the archive here.

```powershell
py -3 SkugPatcher/tools/foit.py find $FOITS filia RH
py -3 SkugPatcher/tools/foit.py show $FOITS filia s.RH
```

Moves have the developers' names, not the ones players use: `s.RH` is standing HK. The naming is
in [Game data](game-data.md#names). The output has four parts:

```
s.RH   (state 103, then goes to Stand)
  entry (runs once on entering)              script that runs as the move starts
  f15   sprites [0, 258, 0]                  frame 15
    p0  2 ticks                              its first part, 2 ticks long
      hit  hitstun=26 ... damage=1000        the hit, with the scripts run on the defender
  exit82  -> c.Jab   when down/... and LP pressed and ... CHAINLV < 1 ...
```

Exits are everything the move can turn into: cancels, specials, supers, getting hit. The game
tries them in order and takes the first one that is true.

Before you design anything, find a stock move that already does what you want, on any
character, and read how it does it. Copying a stock pattern is much safer than inventing one.

## 3. Choose how to make the change

| You want to | Use |
| --- | --- |
| Change a number that `foit.py` shows | Patch Maker, or a `frame-tweaks` or `hit-tweaks` preset |
| Add a line that sets a variable, such as invincibility | `assigns` in a `frame-tweaks` preset |
| Point an existing cancel at another move | A `transition-tweaks` preset |
| Remove frames, or change hitboxes or tests | A `patch-reverts` preset |
| Add a cancel or an input | A new kind. Step 5 is a complete example |
| Add conditional behaviour, a hit script line or a whole move | A new kind built on an existing one. See [Going further](#9-going-further) |

## 4. A simple preset first

This makes Filia's standing HK recover 3 ticks sooner. It is
[`docs/examples/shk-recovery.preset.json`](examples/shk-recovery.preset.json):

```json
{
  "format": "skug-preset",
  "version": 1,
  "character": "filia",
  "kind": "frame-tweaks",
  "description": "s.HK recovers 3 ticks sooner.",
  "durations": [
    {"state": "s.RH", "frame": 19, "part": 0, "stock": 6, "value": 3}
  ]
}
```

State, frame, part and ticks are what `foit.py show` printed. `stock` is the value you expect to
find. If the file has another one, the build stops, so a game update cannot turn your change into
a different one.

## 5. Full example: a new cancel

The goal: when Filia's standing HK hits, two punches cancel it into a forward dash.

**What the stock data says.** From `foit.py show`:

- `s.RH` has no exit to `DashFwd`, so one has to be added.
- `Stand` exit 93 goes to `DashBranch` when `PP pressed`. That is the input we want.
- In `s.RH`, exits 5 to 81 are supers, specials and other system moves, and 82 to 98 are chains into
  normals. The new exit goes in front of 82. Supers that also use two punches, such as 214PP, keep
  priority over the dash.
- `NUMHITS` counts hits of the current move, so `NUMHITS > 0` means "it has hit".
  Chains use `NUMTOUCHES > 0`, which is also true on block.

**The code.** No existing kind adds an exit, so we add one.
[`docs/examples/cancel_inserts.py`](examples/cancel_inserts.py) is the complete file. This is the
part that does the work:

```python
return {"entityPath": [], "state": state["name"], "stateId": state["stateId"],
        "beforeStockIndex": before["exit"], "target": target["name"], "targetId": target["stateId"],
        "input": {"stateId": source_state["stateId"], "state": source_state["name"],
                  "transition": source["exit"], "targetId": edge["target"]},
        "tests": None, "testsStep": 0, "dropTests": [], "buttons": [],
        "rawTests": [...]}
```

It describes one new exit: which state gets it, where in the list it goes, where it leads, whose
input it copies, and its own tests. `compile_cancel_inserts` returns a list of these under
`transitionComposeInserts`. `stage_stun.py` does the byte work and checks that nothing else moved.

**The preset.** [`docs/examples/shk-dash-cancel.preset.json`](examples/shk-dash-cancel.preset.json):

```json
{
  "format": "skug-preset",
  "version": 1,
  "character": "filia",
  "kind": "cancel-inserts",
  "description": "s.HK can be cancelled into a forward dash with two punches once it has hit.",
  "cancels": [
    {
      "from": "s.RH",
      "to": "DashFwd",
      "input": {"state": "Stand", "exit": 93, "stockTarget": "DashBranch"},
      "before": {"exit": 82, "stockTarget": "c.Jab"},
      "tests": [["NUMHITS", ">", 0], ["ONGROUND", "!=", 0]]
    }
  ]
}
```

**Install both.** Copy them into place:

```powershell
copy SkugPatcher/docs/examples/cancel_inserts.py SkugPatcher/patcher/
copy SkugPatcher/docs/examples/shk-dash-cancel.preset.json SkugPatcher/presets/filia/
```

Then register the kind in `compile_preset.py`, after the last `KINDS[...] =` line:

```python
import cancel_inserts
KINDS["cancel-inserts"] = cancel_inserts.compile_cancel_inserts
```

This kind works for any fighter. To give another move a cancel, only write a new preset. To use a
different input, look for an exit that has it, usually in `Stand`, and name that one. Motions need
two exits, for the button together with the last direction and just after it. Copy both, as the
stock moves do.

## 6. Build and check without the game

```powershell
py -3 SkugPatcher/patcher/compile_preset.py $GAME SkugPatcher/presets/filia/shk-dash-cancel.preset.json --profile profiles/dash --force
```

The compiler finds every name in your stock files, writes
`profiles\dash\filia\shk-dash-cancel.json` and applies it once in memory. A message such as
`s.RH exit 83 goes to s.Jab, expected c.Jab` means the preset does not fit the file.

Now read the result back. This writes a complete changed archive, which you can delete afterwards:

```powershell
py -3 SkugPatcher/patcher/stage_stun.py SkugPatcher/patcher/foit_reader.py $GAME roster profiles/dash check.gfs --archive
py -3 SkugPatcher/tools/foit.py show check.gfs filia s.RH
```

The list of exits now has the new one, and the old exit 82 has become 83:

```
exit82  -> DashFwd   when PP pressed and NUMHITS > 0 and ONGROUND != 0   [window 1, buffer 0]
exit83  -> c.Jab   when down/down-back/down-fwd and LP pressed and ...
```

`foit.py diff $FOITS check.gfs` lists every changed value. After an insert, everything behind it
in the same list has moved by one place and shows up too.

A build that passes only shows that the file is well formed and says what you meant. Whether the
move plays well is for the next step.

## 7. Try it in a test copy

```powershell
py -3 SkugPatcher/patcher/prepare_runner.py $GAME profiles/dash runtime/dash-test --launch
```

This makes a separate game folder with your change and starts it. It must be on the same drive as
the game, because the large files are shared as hard links. Your normal installation is not
changed. **Never edit or overwrite files in the test copy's `data01` by hand: they can be the same
files as the ones in your game.** After changing the preset, close the test game, build again and
run the same command with `--refresh`.

In Training and replays, `0` pauses, `-` slows down and then steps one frame, and `=` speeds up. Check at least:

- the change on hit, on block and on whiff
- the inputs next to yours, such as 214PP and assist calls for this example
- the move as an assist, on both sides of the screen, and in the corner
- that the opponent recovers normally afterwards

## 8. Make the `.patch` file

Add the change to its character's list in `packages/skugmoves.json`:

```json
{
  "name": "shk-dash-cancel",
  "preset": "shk-dash-cancel",
  "label": "s.HK dash cancel",
  "title": "s.HK can be cancelled into a forward dash on hit",
  "default": false,
  "tags": ["Extra buff"]
}
```

Then export only this one:

```powershell
py -3 SkugPatcher/patcher/export_mod.py $GAME patches --patch-files filia.shk-dash-cancel
```

It takes from under a minute to several, depending on the character. The export builds your
change together with the character's other changes and stops if they do not fit together. The
result, `patches\filia.shk-dash-cancel.patch`, goes in the game's `mods\SkugMoves\patches` folder
and shows up in the patch window.

Three fields matter for complex changes:

- `needs`: another change that must be on, for example because it frees the input you use.
- `clashes`: a change it cannot be used with. Give a reason. Players see it.
- `base`: set it to `true` if the export says the changes do not combine. The file gets larger.

The file fits the SkugMoves version whose package file you built from. Say which one when you share
it, and make it again if that character's `base` changes are updated. `needs` and `clashes` only know
the changes in your package file. Two authors' patches can still disagree, so test them together.

To publish patches without a new release of the whole mod, put them in a [library package](library.md)
instead of `packages/skugmoves.json`.

For online play, both players need the same patches turned on. Different ones desync.

## 9. Going further

Each of these is a working module to copy from. The header of each file explains its settings.

| To build | Read first |
| --- | --- |
| A condition on a cancel, or a new copy of an exit | `transition_tweaks.py`, `transition_edits.py` |
| Extra behaviour on a frame, only when something is true | `held_release.py` (short), `move_buff.py` |
| A move that remembers something for later | `move_buff.py` (variables), `projectile_gate.py` (flags) |
| New lines in a hit script | `counterhit.py`, `hit_prepends.py` |
| New hitboxes | `boxes` in `annie_reverts.py`, `sprite_boxes.py` |
| Air dashes, jumps and landing resets | `filia_air.py` |
| A new move out of existing states | `peacock_teleport.py` (short), `jet_super.py` (complete) |

The pattern is always the same:

1. Write `compile_NAME(asset, preset)`. `asset.state("s.RH")` and `asset.part(state, frame, part)`
   find things by name.
2. Return a dictionary of edits. The [low-level keys](preset-reference.md#low-level-patch-keys) are
   listed in the reference.
3. Check stock values before you change them, and raise `PresetError` if one is not what you expect.
4. Register it in `KINDS`.

If a change can be put together from existing kinds, make several small presets instead.

A test that compares the staged file with the stock one is worth having for each kind.
`tests/test_fukua_buffs.py` is a short example. Point `SKUG_GAME` at the game folder to run it.

## When something goes wrong

| What you see | Likely reason |
| --- | --- |
| `found 0 times` or `found 0 matches` | Wrong state name, or the state belongs to a child object. Use `foit.py find` |
| `expected ...` with another value | `data01` is not stock, or the game was updated |
| `exists; pass --force to overwrite` | The same preset was built before |
| `Unknown patch` | The entry is missing from the package file. The name is `CHARACTER.NAME` |
| `the changes do not combine` | Mark one of the changes as `base` |
| The runner step says a file is missing | SkullLoader is not installed in the game folder |
| The new cancel never happens | An earlier exit takes the input, or a test is false at that moment. See [exits](game-data.md#exits-and-inputs) |
| It works on point but not as an assist | Assists often use their own states or parts |
| Nothing changed in the game | The game was running while you built. It reads fighters once, at start |

## How far this example was checked

The two example presets were built from stock 3.7.20 files, read back with `foit.py`, and
exported. The dash cancel has not been played, so treat it as a worked example and not as a
balanced change.
