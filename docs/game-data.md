# Game data for patch makers

What you need to read a move and plan a change. It is not complete: `tools/foit.py show` and `values` list
everything a fighter file holds. Everything here is for retail version 3.7.20.

How sure an entry is, where it matters:

- **T** tested: seen in the running game
- **P** parsed: read from the game's files or code
- **G** guessed: from its name and use only. Check it in Training before you rely on it

## Structure

Each fighter is one file inside `characters-foits.gfs`.

| Part | What it is |
| --- | --- |
| State | One move, or one phase of it. Moves are often several states in a row |
| Entry script | Runs once when the state starts |
| Frame | A picture and what happens on it, counted from 0. After the last frame the game goes to the next state |
| Frame part | A frame has one or more. `p0` normally always runs. Later parts can have a condition. A part has a script, a length, and possibly a hit, spawned objects and sounds |
| Every-tick part | An optional part that runs on every tick of the state |
| Exit | A way out of the state, with its input and tests |
| Child object | Projectiles, effects and helpers. Each has its own states, frames and exits, and is written `#10/State` |
| Sprite | A picture with its attack, hurt and push boxes. Several moves can share one |
| Tags | Labels on a state, such as `Attack` or `Normal`, which other scripts can test |

Time is in ticks, 72 per second. 60 are shown, so 6 ticks are 5 frames on screen. **T**

A frame that sets `SKIPPED = 1` takes no time. The game does its script and goes on in the same tick. **T**

## Names

| In the file | Button | In the file | Button |
| --- | --- | --- | --- |
| `Jab` | LP | `Short` | LK |
| `Strong` | MP | `Fwd` | MK |
| `Fierce` | HP | `RH` | HK |

`s.`, `c.` and `j.` are standing, crouching and air, so `c.Fwd` is crouching MK. Some fighters use `c.HP`
and similar names instead. Specials have working names that can differ a lot from the final ones. Search with
`foit.py find`, or follow the exit that has the move's input in `Stand`.

Common states: `Stand`, `DashFwd`, `DashBack`, `Jump_Start_N`, `JumpFall`, `s.Hit`, `j.Hit`. Names ending in `_Assist`,
`_ForReal`, `_2nd` or `_Loop` are versions or phases of a move. Check which ones your case really uses.

## Hits

| Field | Meaning |
| --- | --- |
| `damage`, `chip` | Before combo scaling. `chip` is on block |
| `hitstun`, `hitstop` | In ticks. A script line that sets `HITSTUN` or `HITPAUSE` replaces them **T** |
| `minscale` | Lowest damage scaling for this hit. 0 is the normal limit, 1 is never scaled |
| `height` | 1 high, 2 low, 3 mid, 4 throw, 16 always hits |
| `strength` | 1 light, 2 medium, 3 heavy. Adds 15, 20 or 30 undizzy. 0 on many specials and supers |
| `meter` | Meter for a contact. 100 is one bar |
| `airhit`, `airblock`, `gndhit`, `gndblock` | What happens: 0 nothing, 1 hit, 2 block, 3 grab, 4 touch only |

A hit has two scripts, `air` for a defender in the air and `gnd` for one on the ground. Change both unless you
want them to differ. In them, a plain name is the **defender's** variable and `attacker.` is yours.

| Common line | Does |
| --- | --- |
| `if BLOCKED != 0: HITSTUN = 16` | Sets the blockstun **T** |
| `ANIMHINT = 8` | The reaction, see below **T** |
| `YVEL`, `XVEL` | Launch height and knockback. Up is positive **T** |
| `PHYSICSTYPE = 2` | Launches a standing defender **T** |
| `PUSHBACK`, `PUSHBACKTIME`, `PUSHBACKDELTA` | Pushback speed, its ticks and its change per tick **G** |
| `CAMSHAKE` | Camera shake, 1 to 10 |

### Reactions (`ANIMHINT`)

| No. | Reaction | No. | Reaction | No. | Reaction |
| --- | --- | --- | --- | --- | --- |
| 1 | Trip | 9 | Sliding | 17 | Wall splat |
| 2 | Sprawl | 10 | Crumple | 18 | Launcher |
| 3 | Knockdown | 11 | Stagger | 19 | Floor bounce, techable |
| 4 | High hit | 12 | Snapout 1 | 20 | Half floor bounce |
| 5 | Mid hit | 13 | Snapout 2 | 21 | Quarter floor bounce |
| 6 | Low hit | 14 | Sprawl, techable | 22 | Ceiling bounce |
| 7 | Floor bounce | 15 | Knockdown, techable | 23 | Freeze |
| 8 | Wall bounce | 16 | Knockback | 24 | Sliding, no OTG |

The numbers and names are **P**. Trip, knockdown, floor bounce and wall bounce are **T**.

## Variables

Each fighter and object has 177 numbered variables. `foit.py` shows names, presets use the numbers. Scripts can
only change numbers from 37 up. **P**

| No. | Name | Meaning | |
| --- | --- | --- | --- |
| 1 | `NUMHITS` | Hits this move has landed | G |
| 2 | `NUMBLOCKS` | Times it was blocked | G |
| 3 | `NUMTOUCHES` | Hits and blocks. Normal chains test `> 0` | P |
| 5 | `ONGROUND` | 1 on the ground | P |
| 6 | `GOTHIT` | 1 when this fighter was hit | P |
| 7 | `BLOCKED` | 1 when the hit was blocked, in hit scripts | T |
| 9 | `THROWING` | Holding a grabbed opponent. Not set by a strike | P |
| 23 | `FACINGTOENEMY` | The facing that points at the opponent | P |
| 27 | `ISPOINT` | 1 on point, 0 as an assist | P |
| 39 | `STATENUM` | Number of the current state | P |
| 52 | `HITPAUSE` | Hitstop left | T |
| 53 | `HITSTUN` | Hitstun or blockstun left | T |
| 56 | `FACINGDIR` | 1 faces right, -1 left | T |
| 58 | `SKIPPED` | 1: this frame takes no time | T |
| 59 | `PHYSICSTYPE` | 0 none, 1 both, 2 air, 3 ground, 4 locked | T |
| 61 | `INVINCIBLE` | What cannot hit now. A sum of 1 high, 2 low, 4 throw, 16 always-hits and 32 projectile. 23 is all but projectiles | P |
| 62 | `SPRITESTATE` | 1 air, 2 ground, as used by hits | P |
| 64 | `LIFEBAR` | Health. All start with 14300 | P |
| 66 | `SUPERBAR` | Meter, 100 per bar. Spend it on `point.`, so that assists work too | T |
| 71 | `SUPERFLASH` | Ticks of super flash | P |
| 83 | `DAMAGESCALE` | Combo damage scaling, 1 is 100% | P |
| 93 | `ANIMHINT` | Reaction, see above | T |
| 122 | `ARTROTATION` | Turns the picture, in degrees. Boxes do not turn | T |
| 123 | `ARMORHITS` | Armour hits left | P |
| 124, 125 | `JUMPSLEFT`, `DASHESLEFT` | Air jumps and air dashes left. Their starting values come back on takeoff | P |
| 127 | `CHAINLV` | Chain level, 1 for LP to 6 for HK. A chain needs a higher one | P |
| 128 | `AIRDASHLOCKOUT` | Ticks until an air dash is allowed | P |
| 132 | `COUNTERHIT` | 1: a hit now is a counter hit | P |
| 133 | `CANCELOK` | Permission for super cancels | P |
| 144 | `ISPROJECTILE` | 1 on projectiles | P |
| 158, 159 | `XVEL`, `YVEL` | Speed forward and up. In a hit script, the defender's | T |
| 160, 161 | `XPOS`, `YPOS` | Position in the world | T |
| 164 to 166 | `XSCALE`, `YSCALE`, `ALPHA` | Size and opacity | P |
| 168 to 176 | `SLOT0` to `SLOT8` | Scratch values of the current move. Its own scripts and spawned objects may use them | P |

Whose variable a line means:

| In `foit.py` | Whose | Number in a patch |
| --- | --- | --- |
| no prefix | The one running the script, or the defender in a hit script | 1 |
| `owner.` | The fighter that owns this object | 9 |
| `enemy.` | The opponent | 17 |
| `point.` | Your team's point fighter | 25 |
| `victim.` | The fighter being held | 65 |
| `attacker.` | Whoever landed the hit | 129 |

So `[25, 66]` in a preset is `point.SUPERBAR`. A constant has number 0.

### Flags

Every fighter also has 96 on/off flags, `FLAG0` to `FLAG95`.

| Flags | How long they last |
| --- | --- |
| 0 to 7 | Scratch of the current state |
| 8 to 31 | Until a script changes them |
| 32 to 63 | Until the next jump: "once per jump" limits |
| 64 to 95 | Until the combo ends: "once per combo" limits |

In a patch a fighter's own flag is `[32, FLAG]` and the owner's, seen from an object, is `[40, FLAG]`, with the
flag number as a float (`bits(29)`).

**To remember something, use a free flag.** A numbered variable that no script uses may still belong to the
game. Variable 141, for example, is input delay. To see if a flag is free, search the whole fighter for it,
including `owner.FLAG` in the child objects, and all patches that change the same fighter.

## Operations

A script line stores `a OP b` in the destination.

| No. | Line | No. | Line |
| --- | --- | --- | --- |
| 1 | `d = a` | 11 | `d = max(a, b)` |
| 2 | `d = a + b` | 12 | `d = min(a, b)` |
| 3 | `d = a - b` | 14 | `if b != 0: d = a` |
| 4 | `d = a * b` | 15 | `if b == 0: d = a` |
| 5 | `d = a / b` | 30 | `d = a % b` |
| 8 | `d = starting value of a` | 35, 36, 37 | `d = 1 if a == b`, `a != b`, `a < b`, else 0 |

`foit.py` knows the rest and prints them in words.

## Tests

| No. | True when | No. | True when |
| --- | --- | --- | --- |
| 16 | `a < value` | 20 | `a <= value` |
| 17 | `a > value` | 21 | `a != value` |
| 18 | `a == value` | 32 | `a` has the tag |
| 19 | `a >= value` | 33 | `a` lacks the tag |

All tests of an exit or a frame part must be true. For "or", add a second exit or part.

## Exits and inputs

- **The first exit that is true wins.** The order of the list is the priority of the inputs. A loose exit
  placed too early swallows the ones behind it.
- System exits, such as getting hit or falling, are at the top. Keep new ones below them.
- Exits are checked before the frame moves on, again after each frame that takes no time, and also
  during hitstop. **T**
- Inputs do not change on about one tick in six. A cancel that is open for a single tick sometimes cannot be
  hit at all, so leave at least 2. **T**
- `window` and `buffer` are the input's leniency in ticks.
- Motions come as a pair: one exit for the button together with the last direction, and one with a slightly
  longer window for the button just after it.
- In the files, the steps of a motion are stored last input first. Step 0 is the button.

Each step has 15 button values, in the order LP, MP, HP, LK, MK, HK, any K, any P, KK, PP and five unused ones.

| Value | Meaning | Value | Meaning |
| --- | --- | --- | --- |
| 0 | Pressed now | 4 | Up |
| 1 | Released now | 5 | Not pressed now |
| 2 | Pressed or released now | 8 | Not held |
| 3 | Held from before | 10 | Ignored |

- To make sure a second button is not used, take 4 and not 8. 8 is also true on the tick it goes down.
- For two buttons use the KK or PP value. It allows them to be a tick apart. Testing two single buttons does not.

Directions are relative to facing: 0 forward, 1 down-forward, 2 down, 3 down-back, 4 back, 5 up-back, 6 up,
7 up-forward, 8 neutral, 9 any.

## Traps

- **More hitstun does nothing after a launch.** Knockdowns end when the defender lands.
- **Damage looks wrong in combos.** The first three hits do full damage, then each does 0.875 times the one
  before, down to 20%, or 27.5% for hits of 1000 or more. Compare single hits.
- **A box change shows up in another move.** They share the sprite. `boxes` in a `patch-reverts` preset gives a move its own copy.
- **An assist does something else.** Never add, remove or reorder exits of `Assist_Called_DoAction`. A player's
  assist choice is a place in that list, so every assist behind it changes. Put the condition in the
  move's first state instead, with `ISPOINT == 0`. **T**
- **A frame with a length but no sprite can crash the game** on a child object. To hide an object keep the sprite and set
  `XSCALE`, `YSCALE` and `ALPHA` to 0. **T**
- **Combo scaling, undizzy rules, infinite protection and rounds are in the program**, not in the fighter
  files. These patches cannot change how they work.
