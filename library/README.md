# SkugMoves library

New patches for SkugMoves. Everything up to version 16 is in SkugMoves itself. Patches made since then come here, unless they need a new release of the whole mod. A package is only `.patch` files, which you drop into the mod you already have.

The download has every patch of a package. To get a single one, open it from the list and download the file.

<!-- packages: written by library.py -->
| Package | Patches | Made for | Download |
| --- | --- | --- | --- |
| [**Dahlia barrel**](dahlia-barrel/package.json)<br>Black Dahlia slides further on her Barrel's oil, and repeated hits of the rolling Barrel in a combo do more and more damage. | [blackdahlia: Slippery Barrel oil](dahlia-barrel/blackdahlia.barrel-oil-slide.patch)<br>[blackdahlia: Barrel damage grows in a combo](dahlia-barrel/blackdahlia.barrel-repeat-damage.patch) | SkugMoves 15<br>Part of 16 | [dahlia-barrel-v1](https://github.com/d1ngusb1l/SkugPatcher/releases/download/dahlia-barrel-v1/dahlia-barrel-v1.zip) |
| [**Eliza summon IPS**](eliza-summon-ips/package.json)<br>Eliza's L, M and H servant summons each count as their own move for the infinite prevention. | [eliza: Separate summon IPS](eliza-summon-ips/eliza.summon-ips.patch) | SkugMoves 15<br>Part of 16 | [eliza-summon-ips-v1](https://github.com/d1ngusb1l/SkugPatcher/releases/download/eliza-summon-ips-v1/eliza-summon-ips-v1.zip) |
| [**Ms. Fortune Cat Scratch assists**](fortune-cat-scratch-assists/package.json)<br>Three more assists for Ms. Fortune: 236 with two punches in the assist select does all three Cat Scratch swipes. | [msfortune: Full Cat Scratch assists](fortune-cat-scratch-assists/msfortune.full-cat-scratch-assists.patch) | SkugMoves 15<br>Part of 16 | [fortune-cat-scratch-assists-v1](https://github.com/d1ngusb1l/SkugPatcher/releases/download/fortune-cat-scratch-assists-v1/fortune-cat-scratch-assists-v1.zip) |
| [**Painwheel stored hatred**](painwheel-stored-hatred/package.json)<br>While Painwheel has Hatred Guard damage stored, the lightning of her charging moves flashes around her every now and then. | [painwheel: Stored hatred lightning](painwheel-stored-hatred/painwheel.stored-hatred.patch) | SkugMoves 15<br>Part of 16 | [painwheel-stored-hatred-v1](https://github.com/d1ngusb1l/SkugPatcher/releases/download/painwheel-stored-hatred-v1/painwheel-stored-hatred-v1.zip) |
| [**Peacock May 2024 reversions**](peacock-2024-reverts/package.json)<br>Peacock's nerfs from the May 2024 balance patch can be undone one by one. | [peacock: Lenny damage](peacock-2024-reverts/peacock.lenny-damage.patch)<br>[peacock: Lenny chip damage](peacock-2024-reverts/peacock.lenny-chip.patch)<br>[peacock: Lenny counter hit](peacock-2024-reverts/peacock.lenny-counter-hit.patch)<br>[peacock: Lenny push distance](peacock-2024-reverts/peacock.lenny-push.patch)<br>[peacock: Meter while Lenny is out](peacock-2024-reverts/peacock.lenny-meter.patch)<br>[peacock: Lenny startup](peacock-2024-reverts/peacock.lenny-startup.patch)<br>[peacock: Shadow of Impending Doom trades](peacock-2024-reverts/peacock.shadow-trade.patch)<br>[peacock: Opponent meter from projectiles](peacock-2024-reverts/peacock.projectile-meter.patch)<br>[peacock: Argus Agony damage](peacock-2024-reverts/peacock.argus-damage.patch)<br>[peacock: 2HK blockstun](peacock-2024-reverts/peacock.chk-blockstun.patch)<br>[peacock: M BANG! recovery](peacock-2024-reverts/peacock.bang-m-recovery.patch)<br>[peacock: M BANG! blockstun](peacock-2024-reverts/peacock.bang-m-blockstun.patch)<br>[peacock: M BANG! pushes on block](peacock-2024-reverts/peacock.bang-m-pull.patch)<br>[peacock: M BANG! reach](peacock-2024-reverts/peacock.bang-m-hitbox.patch)<br>[peacock: M BANG! hurtbox](peacock-2024-reverts/peacock.bang-m-hurtbox.patch)<br>[peacock: L George blockstun](peacock-2024-reverts/peacock.george-l-blockstun.patch)<br>[peacock: George stays when she is hit](peacock-2024-reverts/peacock.george-fuse.patch) | SkugMoves 15<br>Part of 16 | [peacock-2024-reverts-v1](https://github.com/d1ngusb1l/SkugPatcher/releases/download/peacock-2024-reverts-v1/peacock-2024-reverts-v1.zip) |
| [**Squigly charge flames**](squigly-charge-flames/package.json)<br>While Squigly has a stored stance charge, a flame burns on Leviathan's head (punch charge) or tail (kick charge). | [squigly: Stored charge flames](squigly-charge-flames/squigly.charge-flames.patch) | SkugMoves 15<br>Part of 16 | [squigly-charge-flames-v1](https://github.com/d1ngusb1l/SkugPatcher/releases/download/squigly-charge-flames-v1/squigly-charge-flames-v1.zip) |
| [**Umbrella Slurp 'n' Slide armor**](umbrella-slurp-armor/package.json)<br>While Overstuffed, Umbrella's Slurp 'n' Slide has one hit of armor from its startup through its second active frame. | [umbrella: Overstuffed slide armor](umbrella-slurp-armor/umbrella.slurp-armor.patch) | SkugMoves 15<br>Part of 16 | [umbrella-slurp-armor-v1](https://github.com/d1ngusb1l/SkugPatcher/releases/download/umbrella-slurp-armor-v1/umbrella-slurp-armor-v1.zip) |
<!-- end of packages -->

## Install a package

1. Install [SkugMoves](../README.md#install) first, in the version the package was made for.
2. Close the game.
3. Put the `.patch` files in `mods\SkugMoves\patches` in the game folder. They have to be directly in that folder, not in a folder of their own.
4. Start the game. The new patches are marked **New** in the patch window. Tick the ones you want and press **Play**.

To update a package, replace its files with the new ones.

To take a patch out, turn it off in the patch window and press **Play** once. After that you can delete its file from `mods\SkugMoves\patches`.

## Playing online

Both players need the same SkugMoves version, the same version of every package they use, and the same patches turned on. Otherwise the match can desync.

## After a SkugMoves update

Your package files stay where they are. When a package has become part of SkugMoves ("Part of" in the list), the update replaces its files and keeps your choices. If one doesn't fit the new version, the patch window shows it in red and it stays off. Look here for a new version of the package.

## Add a package

See [Making a package](../docs/library.md).
