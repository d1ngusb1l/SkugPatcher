# Building SkugMoves

Players don't need this page: the finished zip is on the Releases page.

You need Python 3.11 or newer, your own copy of Skullgirls 2nd Encore (retail 3.7.20) and
Visual Studio 2022 with **Desktop development with C++**. Python needs no extra packages for a
build. Run the commands from the repository folder. `GAME` stands for your game folder, whose
`data01` must be stock.

## 1. The Windows programs

```powershell
.\mod\build.cmd build
```

This makes `PatchWindow.exe`, `GameStart.dll` and `PatchMaker.exe` in `build`. They are 32-bit,
like the game, and need no other DLLs than Windows' own.

`mod/window/build.sh` and `mod/maker/build.sh` make them with
[MinGW-w64](https://www.mingw-w64.org/) instead, for testing without Visual Studio.

## 2. The package

```powershell
py -3 patcher/export_mod.py GAME build/SkugMoves.zip --window build
```

The first export builds every fighter and can take half an hour or longer. What was built is kept
in `build/characters`, so the next export only makes the fighters whose presets, code or stock
files are different. `--full` makes everything again and gives the same files.
`--sounds-from OLD.zip` takes the added voice lines from an earlier package.

For a change outside the package, use the [standalone exporter](direct-export.md).
To rebuild one patch already listed in the package, run

```powershell
py -3 patcher/export_mod.py GAME patches --patch-files CHARACTER.NAME
```

The file fits the package it was built from. Build it again after a change to one of that
character's `base` changes.

To publish new patches without a new release of the whole mod, see [Making a package](library.md).

## The package file

`packages/skugmoves.json` lists every change. A change has a `name`, a `preset`, a `label` for the
window and a `title`. Use one change per move, unless the parts do not work without each other.
The other fields are optional:

| Field | Meaning |
| --- | --- |
| `default` | `false` for a patch that is off unless chosen |
| `tags` | Groups in the window: `Reversion`, `Rework`, `New move`, `Extra buff`. `Default` or `Optional` is added by itself |
| `needs` | Other changes that must be on, each with `with` and `reason`. `stock` is `true` when the change collides with the stock game without them |
| `clashes` | Changes it cannot be used with, each with `with` and `reason` |
| `base` | `true` for a change that the others have to be built on top of |
| `was` | Earlier names of the change. A player's choice for those carries over |
| `script` | The script in `mods` that the change needs |
| `sounds` | New voice lines from `sound_cues.py`. They need private copies of the game's sound archives in `data02`, about 600 MB |

A new release also needs its number in `modVersion` there and in `mod/version.h`.

## Tests

```powershell
$env:SKUG_GAME = "GAME"
py -3 -m pip install -r requirements-test.txt
py -3 -m unittest discover -s tests
```

Tests that need something you don't have are skipped, so a run without the game checks only a
small part. The tests do not start the game.

| Variable | What it points to |
| --- | --- |
| `SKUG_GAME` | The game folder. Most tests read its fighter files or `SkullGirls.exe` |
| `SKUG_START` | Another `GameStart.dll` to test. The default is the one in `build` |
| `SKUG_MOD` | An unpacked SkugMoves package, for the patch maker tests. They also need GCC, or `CC` pointing to it |
| `LUA` | A Lua 5.4 interpreter, for the tests that run the mod's scripts |
| `SKUG_TEST_RUNNER`, `SKUG_FOLLOWUP_RUNNER`, `SKUG_GOODFELLOWS`, `SKUG_MOTOR_RUNNER` | Test copies with certain older sets of patches. Without those exact copies, leave them unset |
