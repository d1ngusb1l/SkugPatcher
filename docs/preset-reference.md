# Preset reference

A preset is a JSON file in `presets/CHARACTER/NAME.preset.json`. `compile_preset.py` turns it into a
low-level patch. The [walkthrough](making-complex-patches.md) shows the whole process.

## Fields every preset has

| Field | Value |
| --- | --- |
| `format`, `version` | `"skug-preset"` and `1` |
| `character` | The file name of the fighter, as `foit.py list` prints it: `filia`, `msfortune`, `blackdahlia`. `"*"` means every playable character |
| `kind` | What sort of change it is, see below |
| `description` | One or two sentences for people |
| `foitSha256` | Hash of the stock file it was written for. Optional for most kinds, where another file only gives a note. `patch-reverts`, `held-release` and many one-move kinds refuse to build without a match. A compiled patch in your profile folder contains it |

`note` in an entry is for people and ignored where the kind allows it.

Places are named as `foit.py show` prints them: `state`, `frame` (from 0) and `part` (from 0). Child objects,
such as projectiles, are given by number (`"child": 10`, shown as `#10` by `foit.py find`) or by name.
Variables are numbers here, see [Game data](game-data.md#variables). `opcode` is the number of an
[operation](game-data.md#operations) or [test](game-data.md#tests).

## Kinds that work for any character

### `frame-tweaks`

Changes values in a move's own frames. All lists are optional.

| List | Fields | Does |
| --- | --- | --- |
| `durations` | `state`, `frame`, `part`, `stock`, `value` | Length of a frame part in ticks |
| `constants` | `state`, `frame`, `part`, `opcode`, `destination`, `operand`, `stock`, `value` | One number in a script line. `operand` is `left` or `right`: the `a` or `b` of the operation |
| `assigns` | `state`, `frame`, `part`, `variable`, `value` | Adds the line `variable = value`. The part must not set it already |
| `variableDefaults` | `variable`, `stock`, `value` | A fighter's starting value, such as air dashes |
| `exitTests` | `state`, `target`, `variable`, `opcode`, `stock`, `value` | The number an exit compares a variable with |
| `scaleConstants` | `state`, `frames`, `part`, `factor`, `match` | Multiplies several numbers at once |
| `hits` | As in `hit-tweaks` | For a change that needs both |

- `entity` (name) or `child` (number) selects a child object.
- `frame` can also be `null` for the part that runs every tick, or `"entry"` for the script printed as `entry`.
- `destinationKind` is 1 (own variable) unless given. 65 is the held opponent.

Raising the first speed of a dash, `XVEL = 12` in frame 0:

```json
"constants": [
  {"state": "DashFwd", "frame": 0, "part": 0, "opcode": 1, "destination": 158,
   "operand": "left", "stock": 12, "value": 13.44}
]
```

Examples: `fukua/dash-speed`, `bigband/timpani-blocked-recovery` (durations), `fukua/drill-super-invincible`
(a new line), `fukua/m-shadow-range` (a child object and an exit test),
`robofortune/circuit-breaker-air-dash` (a starting value).

### `hit-tweaks`

Changes a hit. `hits` is a list of entries with `state`, `frame`, `part` and, for objects, `child`.

| Field | Does |
| --- | --- |
| `damageScale`, `stockDamage` | Multiplies the damage |
| `blockstunDelta`, `stockBlockstun` | Adds ticks of blockstun, in both defender scripts |
| `hitstunDelta`, `stockHitstun` | Adds ticks of hitstun, in the hit's field and in its scripts |
| `hitstopScale`, `stockHitstop` | Multiplies the freeze on hit, not on block |
| `constants` | `opcode`, `destination`, `stock`, `value`: a number in both defender scripts, such as the reaction (93) or the launch speed (159) |

```json
"hits": [
  {"state": "s.Fierce", "frame": 8, "part": 0, "stockBlockstun": 16, "blockstunDelta": 4}
]
```

Examples: `fukua/5hp-blockstun`, `double/luger-m-blockstun` (projectile), `fukua/l-shadow-knockdown` (reaction).

### `transition-tweaks`

Sends existing exits somewhere else and gives them the tests of another move's exits. The input stays.

```json
"retargets": [
  {"state": "s.Sek_Axe_ForReal", "target": "Sekh_Backflip_Start_Hit_Only",
   "newTarget": "Sekh_Backflip_Start", "testsFrom": "s.Sek_Stab_ForReal"}
]
```

Both states need the same number of these exits. Example: `eliza/axe-backflip`.

### `patch-reverts`

For exact edits that the kinds above cannot express. `annie-reverts` is the same kind under its first name.
Needs `foitSha256`.

| List | Fields | Does |
| --- | --- | --- |
| `constants` | `state`, `frame`, `part`, `expression`, `operand`, `value`, optional `slots` and `line` | A number in a script. With `slots` (0 air, 1 ground) it is a hit script. `line` picks one of several equal lines |
| `tests` | `state`, `frame`, `part`, `test`, `opcode` | The comparison in a frame part's condition |
| `fields` | `state`, `frame`, `part`, `field`, `stock`, `value` | A hit's damage or hitstop |
| `ticks` | `state`, `frame`, `part`, `stock`, `value` | Length of a part |
| `removeFrames` | `state`, `frames`: `[frame, sprite, ticks]` | Takes whole frames out |
| `boxes` | See `annie/clp-damage-hurtbox` | Gives a move its own copy of a sprite with other boxes |
| `boxLists` | `state`, `sprite`, `group`, `stock`, `value` | All boxes of one group, for a sprite that no other move shows |
| `hitRecords` | See `annie/north-knuckle-hitstop` | New lines in a hit script |
| `lines` | `state`, `frame`, `part`, `index`, `records` | New lines in a script, before the stock line `index` |

`expression` is the whole stock line as `[opcode, left, right, destination]`. A plain number is a constant and
`[1, 53]` is variable 53. So `[14, 8, [1, 7], [1, 53]]` is `if BLOCKED != 0: HITSTUN = 8`. `["owner flag", 14]` is
the owner's flag 14 and `["name", "bf36596b"]` a name by its hash, which can only be cleared. `child` is the
object's name, or its number if it has none.

Examples: `annie/chk-recovery` (removes frames), `annie/crescent-cut` (tests and a projectile),
`msfortune/cat-scratch-meter` (meter), `peacock/bang-m-hurtbox` (boxes), `peacock/lenny-startup` (a new line).

### Smaller kinds

| Kind | Does | Example |
| --- | --- | --- |
| `recovery-scale` | Shortens all timed frames after `afterFrame`. `stockTicks` is their stock total | `marie/summon-recovery` |
| `armor-hits` | Number of hits a move's existing armour takes | `marie/go-round-h-armor` |
| `ground-dash-speed` | Scales a dash's start and run | `marie/ground-dash-speed` |
| `hit-reaction` | Swaps one reaction for another on a child object | `marie/laser-soft-knockdown` |
| `held-release` | Holding a button changes how a throw releases the opponent | `eliza/air-super-held-bounce` |
| `move-buff` | Finishing one move changes the next use of another | `cerebella/lockload-l-reflector-buff` |
| `assist-projectile-gate` | An assist cannot throw a second projectile while one is out | `fukua/assist-one-dart` |
| `counterhit-wallbounce` | A counter hit causes a wall bounce with more hitstop | `bigband/knuckles-counterhit` |
| `flag-sets` | A frame sets one of the fighter's flags | None yet, see `flag_sets.py` |
| `cancel-inserts` | Adds a cancel. Not registered: it is the example of the walkthrough | `docs/examples/shk-dash-cancel` |

These were written for one move each, so on another character they may stop with a message about a missing
pattern. The header of the module, or of the function in `compile_preset.py`, has all the settings.

## Kinds made for one move

The rest only fit the move they were made for. Use them as examples of how to build something, not as
settings to reuse. To find the code of a kind, look it up in `KINDS` in `compile_preset.py`.

| Character | Kinds |
| --- | --- |
| Annie | `beam-aim`, `beam-steering`, `divekick`, `free-star-cancel`, `star-bar` |
| Beowulf | `chair-flight`, `grab-buffer`, `recall-persistence` |
| Big Band | `jet-super` |
| Black Dahlia | `assist-c4-damage`, `barrel-oil-slide`, `barrel-repeat-damage`, `bunny-brigade-236pp`, `empty-shot-speed`, `grounded-backdash`, `lvl3-stitched-super`, `parting-gift-623p`, `reload-kick-select` |
| Cerebella | `cerebella`, `pummel-horse-assist` |
| Double | `fridge` |
| Eliza | `move-ids`, `slaughter-wallbounce`, `summon-ex` |
| Filia | `filia-air` |
| Marie | `dhc-bounce`, `double-jump-dip` |
| Ms. Fortune | `fortune-assist`, `fortune-jlk` |
| Painwheel | `painwheel`, `stored-hatred` |
| Parasoul | `float-down`, `motor-brigade-grab` |
| Peacock | `goodfellows-lenny`, `teleport-tag-attack` |
| Robo-Fortune | `head-ceiling-bounce` |
| Squigly | `charge-flames` |
| Umbrella | `slurp-armor`, `umbrella-rebalance-pass` |
| Valentine | `mortuary-drop`, `scalpel-countervenom` |
| Everyone | `snapback-undizzy`, `tech-negative-undizzy` |

## Low-level patch keys

A kind's function returns these. The named file has the exact fields and checks them. Every edit names its
place with `entityPath` (`[]` for the fighter), `state` and `stateId`, and mostly `frame` and `part`.

| Key | Does | Fields are in |
| --- | --- | --- |
| `edits` | Hitstun field of a hit | `stage_stun.py` |
| `fieldEdits` | Damage, hitstop and other hit fields | `hit_fields.py` |
| `scriptEdits` | A number in a hit script | `stage_stun.py` |
| `hitScriptPrepends` | New lines at the start of a hit script, or at its end with `end` | `hit_prepends.py` |
| `contactEdits` | What a contact does: hit, block, grab or touch only | `stage_stun.py` |
| `boxEdits` | A box of a sprite, for every move that shows it | `stage_stun.py` |
| `frameScriptEdits` | A number in a frame's script | `frame_scripts.py` |
| `frameDurationEdits` | Ticks of a frame part | `frame_scripts.py` |
| `frameExpressionInserts` | A new line in a frame's script | `frame_scripts.py` |
| `frameScriptReplaces` | One line becomes several | `frame_replaces.py` |
| `framePartInserts`, `framePartBuildInserts` | A new part on a frame, with its own condition | `frame_parts.py` |
| `partTestEdits` | A test in a part's condition | `frame_parts.py` |
| `transitionInserts` | An exact copy of another exit | `foit_structure.py` |
| `transitionComposeInserts` | A new exit from another one's input with other tests, buttons or target | `transition_edits.py` |
| `transitionDeletes` | Removes an exit | `transition_edits.py` |
| `transitionTestEdits` | A number in an exit's test | `transition_edits.py` |
| `variableDefaultEdits` | A starting value | `var_defaults.py` |
| `stateTagEdits` | A state's tags | `frame_parts.py` |
| `stateAppends` | New states. Each has its own builder | `state_append.py` |

Useful helpers in `compile_preset.py`:

| Helper | Gives |
| --- | --- |
| `asset.state(name)` | A state of the fighter. `["transitions"]` are its exits, in order |
| `asset.part(state, frame, part)` | A frame part. `["expressions"]` are its script lines |
| `find_one(list, text)` | The only item, or a build error that names `text` |
| `script_edit(state, frame, index, line, "left", value)` | A `frameScriptEdits` entry for part 0 |
| `_assign([1, 61], _const(23))` | The script line `INVINCIBLE = 23` |
| `_test([1, 1], 17, 0)` | The test `NUMHITS > 0` |
| `_builder(asset, table, template)` | A function that makes new conditional parts |
| `PresetError(text)` | Raise it to stop the build |
