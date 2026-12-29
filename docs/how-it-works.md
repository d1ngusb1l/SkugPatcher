# How it works

Notes for people who want to change the code. To make a patch, start with
[Making complex patches](making-complex-patches.md) instead.

## From preset to game

1. A **preset** (`presets/CHARACTER/NAME.preset.json`) describes one change with state names,
   tick counts and values. It holds no file offsets.
2. `patcher/compile_preset.py` finds those names in the player's stock files and writes a **low-level
   patch**. It stops if a name is missing or a stock value is not the expected one.
3. `stage_stun.py` applies low-level patches to a fighter file and reads the result back to check
   that nothing else changed.
4. `export_mod.py` builds the changes listed in `packages/skugmoves.json` and stores the
   differences as `.patch` files. No complete game file goes into the package.
5. At launch, `mod/native_mod.lua` puts the chosen patches on top of the stock fighters and hands
   the result to SkullLoader.

The mod always starts from the stock `data01` files, which it only reads, so turning a patch off
brings the original move back. It does nothing on another game version. It leaves a fighter that
another mod has edited alone, unless the player chooses to replace it.

## Patch files

Every change is one file in `mods/SkugMoves/patches`. Most are small edits that the mod merges at
launch (`patcher/patch_edits.py`).

Some changes rearrange a fighter so much that the others look different on top of them. They are
marked `base` in the package file. Each allowed combination of a fighter's `base` changes is
built, and stored in the file of its last change as the difference from the combination without
it. Repeated parts are stored once (`squeeze` in `export_mod.py`).

The export compares each combination with a real build and stops if the changes do not combine.
That is why a first export is slow: a fighter with eight combinations is built and checked eight
times. Later exports only make the fighters that changed.

## The programs in the mod

- **`PatchWindow.exe`** (`mod/window`) is the window before the game. It is a program of its own
  because SkullLoader runs mods while Windows is still loading the game, when a window cannot be
  opened. `share.h` writes and reads the line that players send each other, and makes the match
  code. `native_mod.lua` gives it a checksum of what each patch does, without its texts and tags.
  A script with `displayOnly` in the package file changes nothing in a match and is left out.
- **`GameStart.dll`** (`mod/window/game_start.c`) adds the chosen launch options to the game's
  command line, in memory, just before the game reads it, and brings the game's window to the
  front. It also ends the game's process if the player closes the patch window.
- **`PatchMaker.exe`** (`mod/maker`) edits numbers and hitboxes and saves a `.patch` file. It
  only reads the game's files. `foit.h` reads the fighters, `patch.h` makes the change and finds
  conflicts, `art.h` reads the sprites and `viewer.h` is the hitbox page. The edits are also kept
  in the file, in a part the mod does not read, so the patch can be opened again.

Some changes are scripts that patch the running game: `undizzy_drain.lua`, `undizzy_display.lua`,
`reverse_directions.lua`, `shadow_rotation.lua` and `star_bar.lua`. Each checks the game version
and the stock bytes first. `test_runner_keys.lua` is only for test copies.

If the patch window cannot be shown, the game starts with the saved choice.

## Folders

| Folder | What is in it |
| --- | --- |
| `mod/` | The scripts and programs that players get |
| `presets/`, `packages/` | The changes, and the list of those in SkugMoves |
| `library/` | Packages of patches made after a release. See [Making a package](library.md) |
| `patcher/` | The Python code that builds them |
| `tools/` | `foit.py`, which prints, searches and compares fighter files on its own |
| `tests/` | See [Building](building.md#tests) |
| `research/` | Scripts used to find out how the game works, and [what they showed](../research/EVIDENCE.md). Several need recordings from a private replay tool and will not run without it |

Useful files in `patcher/`:

- `foit_reader.py` reads fighter files for every other script.
- `character_builds.py` keeps what an export built, so the next one only makes what changed.
- `discover_hits.py` lists a fighter's hits as JSON.
- `prepare_runner.py` makes a separate test copy of the game.
- `edit_hits.py` and `build_editor.py` are an earlier desktop editor for single hits. The patch
  maker replaces it for players.
