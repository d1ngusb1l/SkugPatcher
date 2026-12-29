# SkugPatcher

slop description - 

Home of **SkugMoves**, a mod for Skullgirls 2nd Encore on Steam. It changes moves for the cast, some system rules and parts of the interface, such as the opponent's undizzy under the hit counter. A window before the game starts lets you choose which changes you want.

This repository also has the patch maker and the tools that build the patches.

- **Pick your patches.** Every change has its own switch. Patches that can't be used together are marked in red, with the reason.
- **Make your own.** The patch maker changes damage, hitstun, startup, hitboxes and other numbers, and saves them as one file you can share.
- **Your game stays intact.** Fighters are rebuilt from the original files, which are never changed. Turning a patch off brings the original move back.

What differs from the unmodded game is in the [changelog](CHANGELOG.md).

## Requirements

- Skullgirls 2nd Encore on Steam, version 3.7.20. On any other version the mod changes nothing.
- [SkullLoader](https://github.com/Skullgirls-Communitys-Cut/SkullLoader), the community's mod loader. It is a separate project and is not included here.

## Install

1. Close the game.
2. Download SkullLoader's `CoreMessaging.dll` and put it in the game folder, next to `SkullGirls.exe`. The game folder opens from Steam: right-click Skullgirls, then **Manage > Browse local files**.
3. Download the latest SkugMoves zip from this repository's Releases page.
4. Unpack it into the game folder, so that its `mods` folder joins the one there.
5. Start the game from Steam. Tick the patches you want and press **Play**.

Only Play starts the game. Closing the window quits.

To update, close the game and unpack the new zip over the old one. Your choices are kept.

## More patches

Patches made after a release are in the [library](library/README.md), as `.patch` files you drop into `mods\SkugMoves\patches`.

## Playing online

The mod has been played online between people using the same changes. Both players need:

- the same version of the game
- the same version of SkugMoves
- the same version of every [library](library/README.md) package they use
- the same gameplay patches turned on, including any made with the patch maker

One different patch can desync the match, so agree on a set first. The defaults are the easiest one to match.

**Copy setup** in the patch window puts your choices on the clipboard as one line of text. Your friend copies that line and presses **Paste setup**, which sets the same patches and says which patch files are missing or different. The window also shows a **match code**: if both of you see the same one, you have the same patches.

**Turn every patch off before you play someone who doesn't have the mod.**

## Making a patch

Open `mods\SkugMoves\PatchMaker.exe`, pick a character and a move, change the numbers, name the patch and save it. It appears in the patch window the next time you start the game.

To share a patch, send its `.patch` file from `mods\SkugMoves\patches`. To add one you received, put it in that folder.

From source, you can [export a standalone patch](docs/direct-export.md) from FOIT values, an edited archive, presets or your own Python code without editing a package.

The patch maker cannot add new moves, cancels or inputs. For those, see [Making complex patches](docs/making-complex-patches.md), with its [preset reference](docs/preset-reference.md) and [game data](docs/game-data.md) pages. They need Python.

## Removing the mod

1. In the patch window, press **Turn all off**, then **Play**, then close the game. Do this first, or the changes stay in the game.
2. Delete the files listed under REMOVE in the zip's `README.txt`.

## If something goes wrong

- **The patch window doesn't appear.** Double-click `mods\SkugMoves\PatchWindow.exe` and tick **Show this window at every launch**.
- **A change isn't in the game.** `mods\SkugMoves\log.txt` says what happened at the last launch.
- **A character is red because of another mod.** Only one mod can change a character. Tick **Replace the other mod's ...** to use SkugMoves for that one.
- **Your antivirus flags a file.** The programs are small, new and unsigned, which scanners often distrust. Their source is in [`mod`](mod), and you can build them yourself. Please open an issue with the antivirus, the detection name and the file.

## Building it yourself

See [Building SkugMoves](docs/building.md) and [How it works](docs/how-it-works.md). You need your own copy of the game: this repository contains no game files.

## Credits

SkugMoves is made by d1ngusb1l. It runs on [SkullLoader](https://github.com/Skullgirls-Communitys-Cut/SkullLoader) by Skullgirls Community's Cut. See [THIRD-PARTY.md](THIRD-PARTY.md).

This is an unofficial fan project. It is not affiliated with or endorsed by the makers or publisher of Skullgirls.
