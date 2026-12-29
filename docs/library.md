# Making a package

Everything up to SkugMoves 16 is part of the full release. New patches come as packages, unless they need something only a full release can do.

A package is a small set of `.patch` files that players drop into `mods\SkugMoves\patches`. It needs no new release of the whole mod, and only the characters in it are built and tested.

This page is for changes that already work as presets. To make one, see [Making complex patches](making-complex-patches.md).

## What fits in a package

| Package | Full release |
| --- | --- |
| New patches for one or more characters | Changes to patches that are already in SkugMoves |
| New kinds of presets | Changes marked `base` |
| Patches saved with the Patch Maker | System changes for all characters |
| Patches that use a script SkugMoves already has | New sounds, and new or changed scripts and windows |

A package cannot change files the player already has. If a new patch alters the same list length or size as a single patch in the release, the two do not fit together, even if a full release could combine them. The build tells you which ones.

## 1. Write the info file

Make a folder in `library` with a lower case name and put a `package.json` in it:

```json
{
  "format": "skug-library-package",
  "version": 1,
  "title": "Filia cancels",
  "description": "A new dash cancel for Filia.",
  "author": "your name",
  "skugMoves": 16,
  "changes": {
    "filia": [
      {
        "name": "shk-dash-cancel",
        "preset": "shk-dash-cancel",
        "label": "s.HK dash cancel",
        "title": "s.HK can be cancelled into a forward dash on hit",
        "default": false,
        "tags": ["Extra buff"]
      }
    ]
  }
}
```

- `version` is the version of the package. Raise it each time you publish the package again.
- `skugMoves` is the SkugMoves version it is made for.
- The entries in `changes` are the same as in [the package file](building.md#the-package-file), without `base`, `sounds` and `was`. Their presets are in `presets`, like all others. Don't add them to `packages/skugmoves.json`.
- `needs` may name patches of this package and of SkugMoves. `clashes` may also name patches of other packages.
- For a patch saved with the Patch Maker, put the `.patch` file in the folder and write only `{"name": "its-name"}`. The name is the part of the file name after the character.

`default` decides whether a patch is on as soon as a player installs the package.

## 2. Build, test and zip

```powershell
py -3 patcher/library.py build filia-cancels GAME --release SkugMoves-v16.zip
```

`GAME` is your game folder with stock `data01`. `--release` is the SkugMoves zip that players have. Without it, the copy installed in `GAME` is used.

The command

1. builds each character in the package with its SkugMoves changes and with the other packages for that character
2. checks that no two patches that can be on together change the same place, whichever large changes are on
3. combines the new files with the patch files from the release, as the game does, and compares the results with real builds
4. writes the `.patch` files to the package's folder, updates the list in `library/README.md`, and writes `build/library/filia-cancels-v1.zip`, which holds only the `.patch` files

Nothing is written if a check fails. The first build of a character takes a few minutes. Later ones reuse what did not change.

Patches from the Patch Maker have no preset, so for those only step 2 is checked.

The command cannot tell whether a move plays well. Unpack the zip into `mods\SkugMoves\patches` of a test copy and play it before you publish.

If the build says that this checkout builds other base changes than the release has, the presets or code have changed since that release. Build from a checkout of the release, with your presets added.

## 3. Publish

Commit the package's folder, the presets and `library/README.md`. The `.patch` files belong in the repository, because later packages are tested against them.

The download link in the list needs a GitHub release with the zip. Its tag is the name of the zip:

```powershell
gh release create filia-cancels-v1 build/library/filia-cancels-v1.zip --latest=false --title "Filia cancels v1" --notes "For SkugMoves 16. Unpack into mods\SkugMoves\patches."
```

Keep `--latest=false`. Otherwise GitHub shows the package as the latest SkugMoves.

## After a full release

```powershell
py -3 patcher/library.py check --release SkugMoves-v17.zip
```

This takes seconds and needs no game files. It lists the packages that do not fit the new version. A package keeps working if none of its characters' `base` changes were altered. For one that does not fit, set `skugMoves` to the new version, raise `version` and build it again. If the release now contains a package's patches, add `"includedIn"` with the number of that release to its `package.json` and leave the rest as it is. The package stays in the list for players of the older version, and `build` and `check` skip it for newer ones.

`check` without `--release` also runs with the unit tests. It finds packages that were edited but not built again.
