# Export a standalone .patch

Use Python 3.11+ from the SkugMovePatcher source folder. Replace GAME with the game
folder containing stock data01. You can leave the package JSON untouched and keep
your own presets outside the repository.

## From the command line

Choose one source per invocation. Each command below creates one optional switch.

```powershell
py -3 tools/export_patch.py GAME filia my-jab --set s.Jab/f7/p0/hit/damage 300 350 --label "Stronger jab"
py -3 tools/export_patch.py GAME filia my-air --preset presets/filia/airball-cancels.preset.json --preset presets/filia/jhk-overhead.preset.json
py -3 tools/export_patch.py GAME filia my-edits --from-gfs edited.gfs
```

- Repeat `--set PATH OLD NEW` to group edits. Find paths with
  `py -3 tools/foit.py values GAME/data01/characters-foits.gfs filia s.Jab`.
  The old value must match. Quote paths beginning with # in PowerShell.
- Repeat `--preset` to stage compatible [presets](preset-reference.md) together
  in argument order. Include any required edits yourself. A wildcard preset applies
  only to the fighter named here.
- `--from-gfs` includes **all** differences for the named fighter. Start from a
  copy of the same stock archive and keep unrelated edits out of that fighter.

The first command writes `patches/filia.my-jab.patch`. Choose a unique ID for
each switch. An existing file is never overwritten. Use `-o FOLDER` to change
the destination and `--title "Description"` to add detail.

## From Python

Save this as `tools/my_patch.py` and run `py -3 tools/my_patch.py GAME`.

```python
import sys
import foit
from export_patch import export_patch

def stronger_jab(asset):
    fighter = foit.Foit(asset.foit)
    return foit.edited(fighter, [("s.Jab/f7/p0/hit/damage", 300, 350)])

print(export_patch(sys.argv[1], "filia", "my-jab", "patches", stronger_jab,
                   label="Stronger jab"))
```

For a custom move, return a [dictionary of low-level edits](preset-reference.md#low-level-patch-keys)
from the callback. The exporter supplies the version and stock hash and stages the edits.
You can call your own compiler directly without registering a preset kind. For example,
replace the callback body with `return compile_my_move(asset, settings)` after importing
your compiler and defining its settings. See [complex patches](making-complex-patches.md)
for examples of state appends, transition inserts and hit scripts. A callback can also
return complete edited FOIT bytes for the same fighter. The exporter parses the result
and checks that applying the difference reconstructs it.

## Working with installed SkugMoves patches

By default the exporter looks in `GAME/mods/SkugMoves/patches`. It reconstructs the
fighter for each installed structural base combination, including switches currently
turned off. The output is one file containing the stock edit and a version for every
distinct layout. Check the reported layout count. With no installed folder you get
stock only. To target another installation, point to its patches folder explicitly.

```powershell
py -3 tools/export_patch.py GAME filia my-jab --set s.Jab/f7/p0/hit/damage 300 350 --patches "D:\SkugMoves\patches"
```

In Python, pass `patches=Path(...)` to select a folder. The callback runs once
per layout. Use the supplied `asset.foit` and resolve offsets anew each time.
`asset.base_key` is empty for stock and lists the active base names otherwise.
Returning the same prebuilt fighter every time can undo base changes.

Presets compile against stock and stage on each layout. Archive imports can transfer
only changes fully represented by named FOIT values. If a required old value differs,
a base is missing its parent or staging fails, the export stops before writing.
Use `--stock-only` (Python `patches=False`) for a deliberate stock-only build.
Re-export after adding or updating structural base files.

## Checking for conflicts

Export checks the proposed edits against installed switches for this fighter on
each matching layout, even when the switches are currently off. Warnings go to
standard error. The default still writes the patch so you can distribute an
alternative. To stop before writing on any reported conflict, run

```powershell
py -3 tools/export_patch.py GAME annie my-damage --set c.HP/f13/p0/hit/damage 1000 1300 --fail-on-conflict
```

Strict mode requires a patches directory. Use `--patches FOLDER` if the game
directory has no installed SkugMoves. `--stock-only` skips the check.

Each warning names the installed file and layout. For named values it shows the
FOIT path, original value and both requested results. **Overlap** means the loader
rejects the two writes, even when they request the same bytes. **Same field,
separate bytes** means the loader could combine them into an unintended number.
Shared additive counters are compatible. Structural warnings show the containing
state or frame when known, then both hexadecimal byte ranges (end excluded),
replacement sizes and up to 16 bytes of each replacement. Duplicate switch IDs
and output filenames also trigger warnings.

In Python, pass an empty list as `report=warnings` to collect the messages and
`fail_on_conflict=True` to raise `ValueError` after filling the list. Checks cover
pairwise edits on matching layouts. They cannot detect every gameplay interaction,
such as two unrelated scripts using the same variable.

The exported file automatically includes one conflict rule per incompatible
switch ID. The patch window shows the reason on both switches. For multiple
overlaps it shows one example, preferring a named field. The export report
lists every detected overlap. Window rules apply to the pair on all layouts,
even if only one base combination caused the conflict. In that case the
reason names an affected layout. Duplicate IDs and filenames are export
warnings only. Choose a unique name before sharing. Re-export to refresh
the rules when installed patches change.

## Trying the result

Copy the file into `mods/SkugMoves/patches`, restart the game and enable the switch.
Test it alone first, then with your usual switches. Avoid enabling a duplicate
of an existing preset alongside the original. Ordinary switches can still overlap,
and independently added scripts can depend on the same offsets or variables.
Use the [package build](building.md) when introducing a new base that other
patches need to target.
Standalone export covers fighter data only. It doesn't include Lua, sounds, dependency
rules or a PatchMaker project.
