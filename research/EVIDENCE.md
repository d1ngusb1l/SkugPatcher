# Evidence ledger

Research notes, oldest first. They record how each value was found and how far it was
checked. Many entries name replays, probe folders and test copies that are not part of this
repository, and later entries can correct earlier ones.

Status labels: **parsed** (read from local assets), **hypothesized**,
**runtime-observed** (seen in a live run), **regression-verified**
(a controlled stock/patched pair changed the expected observable).

## Build pins

| Item | SHA-256 |
| --- | --- |
| `SkullGirls.exe` (fresh-install, skug-jab-stock, skug-jab-paired) | `c18918f3592ea0bfbbee3405e0777a5dde04cbc190564762f1f88bedb3428509` |
| stock `data01/characters-foits.gfs` | `4fca5bd8e2f8cbaabc3da712e1c7888fd3b59beb289abf532c53f7fa4c82d9af` |
| Filia FOIT inside it | `8da69291f2bdf5c38be5f74e12443351698f2441bbdf1fbe69195a7ea86f4d25` |
| `CoreMessaging.dll` (SkullLoader route host) | `6f33b10f1224426d533614dcd200c81579b5f8c0e1c291105bd9d7e73aed257e` |
| `mods/ReplayLab.dll` | `d930efcab401d05c2b0652e5d5b5ef81e976917391f49bae6205a18d27e76cc1` |
| Replay pair (`round_0006`, metadata / replay) | `7c597655…53d96` / `9d57892f…7814a` |

## Fixture

Replay `runtime/runner/replaylab-tests/replays/round_0006.ini`, uncapped
ReplayLab worker run from the normal desktop session with
`REPLAYLAB_PROBE_DUMP` set. Filia (slot 0) `j.Fierce`, state 115, source
frame 6, part 0, hits defender slot 4 at hit-event cursors 1484 and 2905.
Times below are replay records; their relation to game frames is not yet
verified.

## Runs

| Probe | Archive change | Result at cursor 1484 |
| --- | --- | --- |
| `probe-a9bubtw8` | stock | 2,370 HP loss; recovery at +31 records |
| `probe-ktb5f3up` | authored stun word 23 → 35 | defender +0xD4 = 35 at contact, then 19; recovery +31 (unchanged) |
| `probe-r6wr_9y4` | authored damage 900 → 180 | 474 HP loss (loader positive control; no actor dump) |
| `probe-g7nrgs8k` | hit-script slot 0 expression 1 constant 19 → 35 | defender +0xD4 = 35 after contact; recovery +47 (**+16**) |

| `probe-8n3xqyfq` | editor export: j.Fierce hitstun 35 (word and script), s.Fierce word 31 → 45 | j.Fierce recovery +47 (**+16**, same as script-only) |

`probe-g7nrgs8k` used archive `121d9ea1…812a2`, which differs from stock in
exactly two bytes (archive offset 20006813–20006814, `98 41` → `0C 42`).
Both j.Fierce contacts (1484 and 2905) show the same +16 record delay, and
all 354 hit events match stock. Reproduce with:

```powershell
python SkugPatcher/research/compare_contact.py build/replaylab/worker-probes/probe-a9bubtw8 build/replaylab/worker-probes/probe-g7nrgs8k --contact 1484 --slot 4 --state 115 --executable runtime/skug-jab-paired/SkullGirls.exe
```

## Findings

1. **Defender stun countdown, actor +0xD4 (float)** — regression-verified
   for one move on this build. At the contact record it holds the hit's
   authored stun word. It then holds for 11 records (j.Fierce's authored
   hitstop candidate is also 11), counts down by one per record to zero,
   and the defender's hit counter resets one record later.
2. **Authored stun word** — runtime-observed as the seed value. In the stock
   run, 41 of 45 Filia hit events seeded +0xD4 with exactly the authored
   word of the matching state. The four mismatches are `SpineDash` same-cursor
   multi-hits and one unresolved state 231.
3. **Hit-script override** — regression-verified for j.Fierce. Script operand
   kind 1 index n resolves to defender actor + 4n: slot 0 wrote 19, 8, 5, −1
   and −20 to indexes 53, 96, 95, 97 and 158, and the defender took those
   values on the next record. Index 53 is +0xD4, so j.Fierce's slot 0
   constant replaces the authored 23 with 19. This is why the earlier 23 → 35
   word edit had no effect on recovery.
4. Opcode 15 with constant 16 writes index 53 for `SpineDash_Loop_Grd`
   (observed 12 → 16). Opcodes 14/15 and the slot selection rule (j.RH stock
   contacts kept 28, so its slot 1 assignment of 29 did not run) are still
   **hypothesized**: slot 0 may be the grounded-defender reaction.

5. **Editor path** — regression-verified for j.Fierce. `edit_hits.py` now
   stages one hitstun value per hit and writes it to the authored word and
   to every constant script assignment of variable 53. Its exported patch
   (archive `940d5c0c…9eac7`, four changed bytes) reproduced the +16 record
   delay at both j.Fierce contacts. All 354 hit events still match stock.
6. **Knockup and OTG routes ignore the countdown** — runtime-observed. The
   same run changed s.Fierce's word from 31 to 45. At cursor 10946 the
   defender was on the floor (`OTG_Hit_Back_Loop`); +0xD4 started at 45 and
   reached zero 14 records later, but the knockup animation sequence and
   floor impact were identical to stock. The j.Fierce contacts were on an
   airborne defender, so ordinary air hitstun does follow the countdown.
   At 737 and 2548 the next hit arrived before the countdown ended.

7. **Hit-script slots** — runtime-observed. Slot 0 ran whenever the defender
   was airborne (j.Fierce on Umbrella in `Hungern_Rush`, j.RH on airborne
   Peacock) and slot 1 when grounded. An s.RH slot 0 edit changed nothing at
   cursor 3498 (defender in `s.HitMid1`, posture 3); the same edit on slot 1
   took effect.
8. **Defender state names** — the actor animation value (+0x9C) is the
   defender's FOIT state ID; `discover_hits.py --behavior` names it (for
   example Umbrella 295 `j.Hit_HitstopFrame`, 342 `Knockup_+90`, 311
   `OnFloor_Back_Impact_ForReal`, 119 `DoubleJumpFall_B`).
9. **Posture, script variable 59 (+0xEC)** — runtime-observed over all 354
   stock contacts: 3 for standing/crouching hit reactions, 2 airborne, 4
   tripped or falling, 0 thrown.
10. **Reaction type, script variable 93 (+0x174)** — regression-verified at
    Filia s.RH, cursor 3498, Peacock grounded. Stock 8 gives `Hit_Wallbounce`.
    Replacing slot 1's constant gave 7 → `Floorbounce_Fly` (`probe-0eyg9vmo`),
    2 → `Hit_Tripped`, `Tripped_Fall`, posture 4 (`probe-wd_ju0xg`) and
    3 → `Knockup_+0` (`probe-9368j7qt`). Stock correlation also shows 9 with
    `Hit_Sliding` and 4/5/6 with high/mid/low standing hit animations
    (observed, not A/B tested). The next hit at 3521 lands before any of
    these finish, so landing, wakeup and tech timing are not yet measured.
11. **Conditional opcodes** — opcode 15 writes fired (SpineDash 12 → 16
    stun, j.RH hitstop 13) and opcode 14 writes did not (j.Fierce kept 19
    over 17) in every observed contact. Both use script variable 7 as their
    right operand; it was 0 for every contact. Its meaning is unknown.
12. **Editor reactions** — regression-verified. The editor exported
    j.Fierce hitstun 35 together with an s.RH grounded trip. In
    `probe-y_n09fjm` both effects appeared: +16 records at both j.Fierce
    contacts and `Hit_Tripped` at 3498.

13. **Contact codes, payload bytes 23–26** — parsed across 411 hits of five
    characters. Normal strikes hold `1 2 1 2`, ground throws `0 0 3 3`, air
    throws `3 3 0 0`, Filia Fenrir_Bite's grab frame `3 3 3 3`, Umbrella's
    hitgrab parts `3 2 3 2`, and Umbrella's anti-air s.F+HP `1 2 0 0`. Read
    as [airborne hit, airborne block, grounded hit, grounded block] with
    0 none, 1 hit, 2 blocked, 3 grab (4 on summons, unknown).
14. **Grab code on a strike** — runtime-observed, three runs (each replay
    desyncs afterwards, so the worker reports `input_exhausted`):
    - s.RH groundedHit 1 → 3 (`probe-q1ilz8os`): Peacock went to
      `Throw_Stun` at 3498 with no damage, stayed bound 14 records, and was
      released when Filia cancelled into s.TrapJaw_L; she then blocked it.
    - j.Strong tick part 0 airborneHit 1 → 3 (`probe-dvmr2rdf`): Peacock was
      grabbed out of air hitstun at 808, released 5 records later and
      blocked the 814 hit that hits in stock.
    - j.Fierce both hit codes → 3 (`probe-9z00bp0o`): the contact at 1484
      did not connect (that contact is a trade with Umbrella's own
      `Hungern_Rush_Ascend_Chomp`), so it is not a usable grab fixture.
15. **Why that is not a hitgrab yet** — parsed. Native throws leave the grab
    state through a conditional transition `op17(v1[1], 0)` to their success
    state (`s.Throw_Fwd` → `s.ThrowSuccess_Fwd`, `j.Throw` → `j.ThrowSuccess`),
    the same test Cerebella's Grab Bag uses for `GrabBag_Catch`. A strike has
    no such transition, so the engine binds the victim and lets go when the
    attacker's state moves on. A real hitgrab needs that transition added to
    the strike, or the strike's grab hit followed by a releasing hit inside
    the same state as Fenrir_Bite does (grab frame 3, damaging hit frame 9).

16. **Attack geometry is sprite box group 0** — regression-verified once.
    Filia s.RH's hit frame uses sprite 258 (no other hit references it).
    Collapsing its eight group 0 boxes to a 1×1 box behind Filia
    (`probe-akllpfzm`) moved the s.RH contact from cursor 3498 to 3500,
    and every later event shifted by two records. The hit still landed on a
    later active frame whose sprite was unchanged. Group 1 (16 boxes over
    the body and leg) and group 2 (one tall column) are probably hurt and
    push boxes; that is inferred from shape, not tested.

17. **Size-changing FOIT edits load** — runtime-observed twice. The
    stager inserted a 44-byte transition into Filia s.RH, incremented its
    u16 transition count, moved the 13 child-entity data offsets after the
    insertion point and rebuilt `characters-foits.gfs` (46,866,388 bytes,
    archive `0cf08958…14d82ef`; the size field of the Filia entry changed
    and the 22 other assets are byte-identical at their new positions). The
    walker parses all six roster FOITs exactly to their last byte. In game,
    every fighter slot's animation, health, posture, reaction and stun fields
    matched the stock run on every record before the edited contact.
18. **Hitgrab** — regression-verified on two moves (replay `round_0006`,
    defender Peacock, slot 3):
    - s.RH groundedHit 1 → 3 plus `s.Throw_Fwd`'s success transition
      (`probe-apddf4n0`): stock gives `s.HitMid1` → `Hit_Wallbounce` at
      3498. Patched, Peacock enters `Throw_Stun` at 3498, Filia enters
      `s.ThrowSuccess_Fwd` at 3512 and `s.ThrowRecovery` at 3587, Peacock
      takes four 138-damage throw hits, is launched (`Knockup_+0`) and lands
      in `OnFloor_Back_Impact_ForReal` at 3602. The worker then reports the
      expected desync (`input_exhausted`) and exits with 0xC0000005 on the
      abort path.
    - j.Strong airborneHit 1 → 3 on all four hits plus `j.Throw`'s
      success transition (`probe-m4fo5qxf`): Peacock enters `Throw_Stun` at
      808, Filia `j.ThrowSuccess` at 812, Peacock takes 567 damage, lands
      in `OnFloor_Back_Impact_ForReal` at 876 and techs at 899. That run
      completed with a KO result.
    - The success test is `op17(var 1, 0)`; `SuperJump_Start_*` uses the
      same test, so the editor offers only transitions leaving states that
      hold a grab hit (three for Filia, eight for Cerebella).
    - The editor's export for s.RH stages the same archive hash as the
      in-game run.

19. **Payload fields by stock correlation** — parsed and observed over the
    94 stock contacts whose attacking state has one distinct payload.
    - Bytes 16–17 (hitstop): the defender's variable 52 equals the word on
      the contact record in 88 of 94; the exceptions are moves whose scripts
      assign variable 52 (j.RH 11 → 13, c.MK 4 → 9, s.MP_2nd 13 → 32). The
      attacker's variable 52 is one lower on the same record.
    - Bytes 9–10 (chip) are 0 on every normal and 50–250 on specials.
    - Byte 6 (height) is 1 on every jumping normal, 2 on c.Short, c.MK,
      c.HP and c.WK, 3 on other ground moves: high / low / mid.
    - Byte 11 (strength) is 1/2/3 for light/medium/heavy normals and 0 on
      specials; bytes 12–15 are a float that follows strength
      (1.39 / 4.17 / 5.56). No field in either fighter's first 0x1000
      bytes moved with it, so it is not identified (meter is a guess).
    - Bytes 2–5 were zero on all 94.
20. **Hitstop and velocities** — regression-verified at Filia s.RH, cursor
    3498 (Peacock grounded, slot 1):
    - hitstop word 14 → 30 (`probe-9erla73k`): the defender's variable 52
      started at 30 and the wallbounce flight began 16 records later.
    - variable 158 constant −30 → −6 (`probe-jeo317k7`): the defender's
      horizontal velocity became −6 and the wall rebound 4.8 instead of 24
      (−0.8 × the incoming speed in both runs).
    - variable 159 constant 18 → 36 (`probe-_bc0job6`): vertical velocity
      34.5 instead of 16.5 on the contact record, losing 1.5 per record once
      hitstop ended; actor index 161 peaked at 199 instead of 127.
    - variables 95 and 96 (10 → 30, 16 → 40; `probe-q6injqwh`,
      `probe-r4bruhxb`) are copied to the defender and count down by one per
      record after hitstop. Their effect is not identified yet.
    - Actor indexes 17/18 stayed 720/0 throughout, so they are not position.

21. **Projectile child damage** — regression-verified for Peacock's plane.
    The normal patch builder changed only `damage` 550 → 275 on child
    table 30, `PlaneSpawn`, state 0, source frame 4, part 0. On the same
    replay (`probe-1_t0qyii` versus stock `probe-a9bubtw8`), isolated
    projectile contacts attributed to Peacock's spawn animation 198 stayed
    at records 1485 and 3184. Their defender HP losses changed from 1,073
    to 537 and from 966 to 483, respectively. All 354 hit events matched.
    This establishes that a standard child-hit patch affects gameplay without
    altering the recorded contact schedule in this fixture.

22. **Projectile child stun countdown** — observed in a matched early
    window, but the patched replay did not complete. The editor's normal
    patch builder set PlaneSpawn's authored stun word and both script
    constants to 40 (stock word 23, constants 14). With identical tracked
    defender fields at record 1484, the record-1485 contact still dealt
    1,073 damage. Defender stun after contact was 23 stock and 40 patched,
    with nine held records in both. The countdown reached zero at record
    1517 versus 1534, and the hit counter reset at 1518 versus 1535.
    The later stock contact at 3184 had no matching contact in the edited
    dump. The worker subsequently reported input exhaustion without a
    match result and exited with 0xC0000005. See `probe-pwmss904` and stock
    `probe-a9bubtw8`. This supports the early countdown change, but
    does not establish a clean complete replay or first actionable frame.

23. **One-record projectile stun increase** — regression-verified on two
    matched contacts in a complete KO replay. The same PlaneSpawn patch
    set the word and both script constants to 24 (`probe-we8cp_7o`).
    At record 1485 (slot 0) and 3184 (slot 2), the defender countdown
    started at 24 instead of 23. Both hit-counter resets moved from
    33 to 34 records after contact, with the same HP loss and nine held
    records in both runs. `compare_contact.py` validated replay hashes,
    contact identity and pre-contact defender fields for both. The
    capture also advances exactly one simulation tick per record through
    both reset windows. The projectile edit delayed the hit-counter
    reset by one simulation tick at each contact. This is still distinct
    from the first actionable frame.

24. **Recorded input near projectile recovery.** With the replay pair
    hash checked, `compare_contact.py --trace-input REPLAY.rnd` reports
    raw defender-side packets alongside the stock and patched animations.
    At contact 1485, Filia moved from `j.HitMid3` into
    `DoubleJumpFall_B` at 1518 stock and 1519 patched, with the same raw
    packet `00ffffff03` across both. Both reached `JumpLand` at 1530.
    At contact 3184, Fukua exited `s.HitHigh3` into
    `JumpToOffscreen` at 3217 versus 3218 and reached
    `Offscreen_Idle_Loop` at 3225 versus 3226. This identifies the delayed
    exit states and rules these contacts out as proof of an accepted
    attack input. Use a point defender and an explicit input attempt for
    that test.

25. **Buffered attack at projectile recovery.** A local replay copy
    replaced only the four P1 button bytes at input record 1518, using the
    button bytes from Filia's verified `j.Fierce` start at record 1473.
    The packet changed from `00ffffff03` to `00f3fcff03`; direction,
    RNG and other input records were unchanged. Both stock
    (`probe-9e280xiu`) and 24-stun (`probe-aw9kt7_3`) completed.
    The patched fighter was still in `j.HitMid3` at 1518 while stock
    had reached `DoubleJumpFall_B`. Both entered `j.Fierce` at 1519.
    A one-tick stun change therefore did not delay this particular
    input's action. The input was retained across the patched recovery
    boundary.

26. **One-tick delay in executing a buffered projectile recovery attack.**
    Move the same P1 press one input record earlier, to 1517. Both
    defenders were in `j.HitMid3` when the packet arrived. Filia began
    `j.Fierce` at 1518 with stock stun (`probe-foxfvny7`) and at 1519
    with 24 stun (`probe-velhcgdb`). The input had returned to neutral
    in both runs by 1518. Both replay workers completed with KO, and the
    same matched contact took one extra simulation tick to reset.
    `stage_replay_press.py` reproduces this branch from the stock fixture
    with `--side 1 --donor 1473 --target 1517`. This proves a one-tick
    delay of the tested buffered attack in replay. Other inputs or modes
    can have different eligibility and buffering rules.

27. **Patched plane in Training Mode.** The dedicated 3.7.20 runner
    reached a live Peacock mirror with the Training HUD visible, state 4
    and raw mode value 7. The read-only trace
    `build/skug-live-plane-attempt.jsonl` recorded eight contacts from
    P1's child-entity animation 4 into defender slot 3. All eight removed
    715 HP and had a stun countdown of 24 on the observed contact tick.
    Three also had an immediately adjacent sample, which retained 24.
    A separate child animation 1 contact read 19 stun and 325 HP loss.
    The analyzer found no uninterrupted contact-to-reset window in this
    trace. This confirms the edited value is present on the intended
    projectile during live training, but does not replace a matched
    stock/patched Training Mode timing test.

## Replay with a 22-record plane stun increase

The `build/skug-input-recovery-1517-1539/round_0006.ini` fixture uses
P1 Heavy Punch button bytes from record 1473 at records 1517 and 1539.
Both archive runs used the same input fixture. Stock `probe-540ifyht`
and patched `probe-h_426tca` matched all tracked defender fields at
1484. The plane contact at 1485 took 1,073 HP and held the stun countdown
for nine records in both. The patch changed observed stun from 23 to
45, moved stun zero from 1517 to 1539, and moved the hit counter reset
from 1518 to 1540, a difference of 22 replay records.

Filia performed the aerial Heavy Punch at 1518 on stock and remained
in hit reaction in the patched run. At 1540 both runs entered state 102
as the recorded input packet also changed. That transition cannot be
assigned solely to the second Heavy Punch. Both replay workers later
exhausted input without a match result, so this comparison covers the
early contact window. It provides no side or spacing comparison.

## Projectile knockdown

The standard reaction editor's patch set both authored PlaneSpawn
reaction constants to trip (type 2), with no stun or damage edits.
On the same replay pair, the first stock and patched plane contact
at 1485 dealt 1,073 HP to Filia. At 1486 stock entered
`j.Hit_HitstopFrame` with reaction type 4. Patched
`probe-53nru58t` entered `Hit_Tripped` with type 2 and posture 4,
then `Tripped_Fall` at 1501, floor impact at 1532, floor bounce
at 1539, and `Tech_Facedown_Fwd` at 1555. It returned to
`WalkBack` with reaction type 0 at 1593.
The changed reaction altered later gameplay. The patched worker
exhausted the replay inputs and exited without a match result, so
the later stock plane contact has no comparable patched contact.

Parasoul's verified `GroundIgnite` part 0 has no constant write to
reaction variable 93. The current reaction editor therefore exposes
no direct trip control for that hit.

## Set-tear hitstun

The normal hitstun patch builder targeted `GroundIgnite` frame 1,
part 0 with 65 frames. It changed the authored word and all four
supported constant operands, including the two opcode-14 conditional
writes. In the stock and patched `round_0220` replay pair, the known
contact at 3058 took 780 HP with eight held countdown records in both.
Post-script stun was 40 stock and 65 patched. At record 3069, it was
37 versus 62. A later hit interrupted the recovery window, so this
fixture verifies the countdown value, with clean recovery timing
still open. The patched worker (`probe-fiv_c4p2`) completed with KO.

## Native Training Mode plane trace

The staged Peacock stun-24 runner produced a synchronous trace in live
Training Mode (active state 4, raw mode 7). Summarize the local capture with:

```powershell
py -3 SkugPatcher/research/summarize_local_trace.py build/skug-native-training-24-20261211-235445.jsonl --defender 3 --attacker 0 --child-animation 4
```

Six isolated plane contacts at ticks 4570, 4693, 4812, 4938, 5064 and 5189
matched child animation 4, owner slot 0, defender slot 3, and 715 HP loss.
Each registered 24 stun at contact and on the next tick. All six windows
were contiguous through stun zero at contact +32 and hit-counter reset at
contact +33. The engine reused child pool slots 16 and 12 on later hits.
The patched trace subsequently recorded another complete matching window
at tick 7105. The stock companion trace,
`build/skug-native-training-stock-20261211-235813.jsonl`, used the same
executable and diagnostic DLL with bit-identical stock FOIT archives in
both data folders.

| Training plane contacts | HP loss | Hitstop at contact | Stun at contact | Stun zero | Hit counter reset |
| --- | ---: | ---: | ---: | ---: | ---: |
| Stock, six contacts at 129, 293, 464, 607, 750 and 890 | 715 | 9 | 23 | +31 | +32 |
| Patched, seven contacts | 715 | 9 | 24 | +32 | +33 |

Every compared window was contiguous through reset. The scripted change
adds one simulation tick to the Training recovery counters. The first
accepted defender action still requires a matched buffered input in Training.

## Editor refresh, launch and rollback

Invoked **Refresh and launch local runner** in Tk with only the directory
pickers prefilled for the test. The editor applied the enabled Peacock
profile to the previously stock comparison runner and opened its own
`SkullGirls.exe`. The desktop reported a live Skullgirls Encore window
from the dedicated executable path, and both character archives matched
the patched manifest. After normal exit, refreshing with an empty profile
returned both archives to the pinned stock SHA-256.

The **Launch with saved profile** path was also exercised with a single
directory-picker result. It reapplied the saved Peacock profile, matched
both archive hashes to the patched manifest, and opened a live window
from the intended executable. The test closed that window and refreshed
the runner with an empty profile afterward.

## Local versus plane samples

The patched runner's mixed capture `build/skug-plane-local-versus.jsonl`
recorded 849 active state-4 samples in raw mode 5 after the switch from
Training. In the new match, the defender in slot 3 registered 24 stun from
slot 0's child animation 4 at tick 660 (9 hitstop) and again by tick 816
(8 hitstop). These are direct observations of the patched plane's stun in
the Versus test. The external sampler skipped ticks in the contact and
recovery windows, so it cannot establish exact recovery timing there.
A reverse-direction hit on slot 2 from slot 3's child animation 4 showed
23 stun. The teams and defenders differed, and child animation alone does
not establish an equivalent hit record. Keep that sample separate from a
future matched stock/patched comparison.

## Searchable projectile hits

On the pinned Parasoul FOIT, the palette reader exposed authored hit
records for child table 32 (`ShotSetupDiagonal`, `ShotSetupStraight`)
and child table 34 (`AirIgnite`, `GroundIgnite`). The editor uses
`Tear Shot` and `Set tear` as search labels on this revision, following
`research/projectiles/PROJECTILE-TRACKING.md`. The labels describe
authored tables. No live type discriminator for table 32 was established
by this check, and table 33 did not expose an editable hit in this report.

The tear research replay `round_0220` also completed with KO in both
stock (`probe-7kgs9z9j`) and patched (`probe-l8mnfo98`) worker runs.
The patch changed only authored damage for the 11 hit parts of tables
32 and 34, using distinct values 111–113, 131–133, 170/172/173 and
190/191. Both captures used the same replay pair and all 211 hit events
matched. Nine projectile contacts changed HP loss:

| Cursor | Stock HP loss | Patched HP loss |
| ---: | ---: | ---: |
| 2860 | 179 | 77 |
| 2871 | 234 | 67 |
| 3058 | 780 | 247 |
| 3146 | 522 | 147 |
| 3252 | 350 | 99 |
| 3311 | 156 | 68 |
| 4310 | 457 | 129 |
| 4658 | 780 | 338 |
| 5787 | 780 | 221 |

An isolated table-34 patch (`probe-xqsbx3vo`) also completed with KO.
Running `compare_projectile_damage.py` against stock produced the same
211 matching events and the exact same nine projectile damage changes
as the combined patch. This isolates the observed effect to set-tear
edits for this fixture. A subsequent patch of only `GroundIgnite`
(table 34, state 13, frame 1, part 0) changed authored damage from 600
to 190. That run (`probe-2p80mfby`) again reached KO with all 211 events
matching stock. It changed exactly one projectile contact, at 3058
(spawn 2953), from 780 to 247 HP loss. Other parts and a fixture with a
confirmed Tear Shot contact remain open. Authored damage and observed
HP loss differ with match scaling.

## Packaged hitbox workflow

A local 43,990-byte editor zipapp with the palette reader bundled loaded
Filia from the installed game. A Tk smoke test staged an attack rectangle
edit, exported its JSON, imported it into a fresh editor, and confirmed
that the imported patch document matched the original. Saving the
imported document into an enabled profile then produced a patched
character archive. The test supplied the file-picker paths and used a
temporary output directory. This package test exercised archive
generation; combat behavior was not part of this run.

## Deferred checks

The 23-to-45 replay window is sufficient to continue editor work. Defer
the controlled side and spacing sweep, a replay that reaches a match
result with the larger edit, and attribution of the second Heavy Punch
until a fixture isolates those questions. Keep the matched stock/patched
Versus recovery and first accepted defender input in Training as separate
checks.

## Native child grabs

A scan of the installed roster found child hit payloads with grab contact
codes on Peacock, Parasoul, Ms. Fortune, Double, Squigly, Eliza, Fukua,
Umbrella and Marie. None of those child tables exposed the fighter
hitgrab model's exact `op17(var 1, 0)` follow-up predicate.
Umbrella provides two authored candidate fixtures. Table 50
`Tip_Roll_Loop → Tip_Tip_Throw` and table 69
`Capture_Invisible_Grab → Throw_Success` both use a single
`op21(var 9, 0)` comparison. This is a structural observation. Verify
the role and timing of variable 9 at a live child-grab contact before
offering those transitions for converted strikes.

The replay fixture finder can now narrow projectile contacts by owner
animation at the recorded spawn (`--projectile --spawn-state ID`).
When an owner animation changes on the spawn record, it keeps both
states as candidates. As a control, the verified Parasoul contact at
3058 returned candidates 22 and 50 at spawn 2953. Searching the
local worker and runner captures paired with the staged replays gave
no candidate at the searched Umbrella Wish Maker or Bite Grab states.
These captures do not yet provide a confirmed child-grab fixture.

## Marie double-jump movement candidate

On Marie FOIT SHA-256 `420c2b4a2d05e10d5dc0e1f92ac3701770c1d7e6b36eaa23423ea9d1841b36b5`,
forward, neutral and back double-jump startup lead to
`DoubleJump_ForReal` (70). Source frame 1 writes vertical velocity
var 159 to 1. Frames 2–5 each have one authored tick. Source frame 6
writes var 159 with opcode 2 and constant operands 28 and 0.5. The
frame reader marks both velocity writes as immediate-advance records.
`DoubleJump_Start_EndBranch` (71) chooses the directional rise.

State 70 has no aerial attack transitions. The directional rise states
(78, 80, 82) have native routes to `j.LP` and other aerial attacks.
Marie `j.LP` (128) has no direct frame-script write to var 159 in the
parsed records. `j.LK` and `j.HP` do write it later in their animations.
This makes `j.LP` a first candidate for a momentum-preserving cancel.

A prototype needs two distinct edits: change the startup velocity to a
small descending value while preserving the later rise, and allow
Marie’s authored `j.LP` input transition during that startup. The
current patch format handles hit payloads and hitgrab transition
inserts. A movement patch needs its own validated frame-script and
transition selectors. Verify an uninterrupted dip-then-rise and an
early cancel that keeps descending, with late and no-input controls.
These are asset observations; no movement patch has run in-game.



Prototype patch `build/skug-profiles/marie-djc/marie/double-jump-dip.json`
(staged 2026-12-17; superseded by the tuning revision below): `frameScriptEdits` set state 70
frame 1 var 159 from 1 to -15 and the frames 2, 4 and 5 var 161 step from
3 to 15; `transitionInserts` copy `DoubleJumpRise_N` transitions 21-26
(j.LP to j.HK) into state 70 at indexes 2-7. The staged FOIT grows by 264
bytes, re-parses to its end, and differs from stock only in those four
constants and six transitions. Movement variables as parsed: v59 physics
mode (2 airborne, 3 grounded, 4 scripted), v161 vertical position with up
positive (DHC leap adds 2000), opcodes 2 add and 3 subtract. Air-normal
transitions also require v62 = 1.

Tuning revision (2026-12-17, launched, not yet observed): frames 2-5 of
state 70 store no duration field (part 0 headers `(2,12,160)` and, on
frame 3, `(2,12,32)`; bit 0 of the first byte clear means one implied
tick). New `frameDurationEdits` set first |= 1 and insert a u16 2 after
each part 0 expression list (insert points 1011070, 1011268, 1011477,
1011686 after earlier inserts; stock headers at 1011056, 1011263, 1011459,
1011666), so startup lasts 8 ticks instead of 4. The v161 step goes from 15 to 20
(`valueBits` 1101004800). The staged FOIT is 272 bytes larger (8 + 264),
re-parses to its end in both walkers, and differs from stock only in those
four parts, frame 1 v159, and the six transitions; all 49 child data offsets
moved by +272. Still to check: whether part 0 expressions run once per
frame or once per tick. If once per tick, the net dip is about 120 units
instead of 60.

Easing and rise revision (2026-12-17, launched, not yet observed): frame 3
part 0 had no expression list (header `(2,12,32)`), which left a gap in the
dip. New `frameExpressionInserts` copy frame 2 part 0 expression 0
(`v161 = v161 - c`, 11 bytes) into it, set the third header byte's 128 flag
and clear the copy's continuation bit. Dip steps are now 10, 20, 20, 10 on
frames 2-5 (net about 60 if each step runs once per frame). Frame 6
`v159 = 28 + 0.5` becomes `31 + 0.5` (rise velocity 28.5 to 31.5;
`valueBits` 1106771968). No Marie FOIT record changes v159 every tick in the
air, so gravity is applied by the engine and is not in the asset. 31 is an
estimate to win back the dip height. Staged FOIT: +283 bytes
(11 + 8 + 264), parses to its end in both walkers, and differs from stock only
in state 70 frames 1-6 part 0 and the six transitions. All 49 child
offsets moved by +283. Frames 2-5 part 3 (`v160 += v176`,
`v161 += v175`, saved entry momentum) are gated by a condition step whose
only test is opcode 21 on v37 against 0, with no direction or button
requirement. Parts 1-2 test held direction and v168 == 0 (facing choice).

Momentum revision (2026-12-17, launched, not yet observed): frames 2-5
last 3 ticks each (dip 12 ticks, +4). Steps stay 10, 20, 20, 10. Each of
frames 2-5 part 0 now ends with `v159 = c` (copied from frame 1 expression 5;
c = -3.333, -6.667, -6.667, -3.333, that is step / 3) and `v158 = v176`
(copied verbatim from frame 6 part 5; v176 holds the x velocity saved at
frame 1). Frame 1's v159 goes from -15 to -3.333. The cancelled air normal
keeps v158/v159 (`j.LP` frame 0 does not write them), so a cancel inherits
the current dip speed and the double-jump x momentum, not a fixed drop.
Rise stays 31.5. Staged FOIT is +383 bytes (264 transitions, 8 durations,
11 for frame 3's step, 4 x 14 for the v159 records, 4 x 11 for the v158
records). It parses to its end in both walkers, and the only differences from
stock are state 70 frames 1-6 part 0 and the six transitions. All 49 child
offsets moved by +383, and continuation bits are set on every expression
except the last of each list.

## Not yet shown

- The Parasoul tear research confirms why a child animation is insufficient
  for type identity: each FOIT child table has its own numbering, and
  rollback copies outside the live pool may retain the same owner fields.
  The live trace now checks the 40-slot `0x3EC` pool layout and constrains
  ownership traversal to that pool. In the live Peacock mirror the six
  roster entries mapped to pool indices 5, 4, 3, 2, 1, 0, so roster order
  must remain separate from pool order. The five-second pick-up check
  matched the fighter pool layout in all 322 samples, but still missed
  simulation ticks. Parasoul's set-tear serial and ring-slot discriminator
  is specific to child table 34 and has not been generalized to other
  child types here.

- Normal desktop startup is verified through Training Mode on the
  patched runner. Launching its executable by path through the desktop
  app helper fell back to Steam's stock copy. Starting the dedicated
  executable with its own working directory opened the intended process.
  The title showed 3.7.20. Return advanced through the intro and title,
  and closing the palette overlay exposed the game menu. The desktop
  automation's Down, S and mouse clicks did not move the selected menu
  item in that automation session. The subsequent live trace above was
  taken after Training Mode had been entered.

- General contact boundaries for resized boxes, including the effect of
  defender posture and spacing, and the hurt/push roles of groups 1 and 2.
  Live resize controls clipped sprite 258's group 0 to maximum right edges
  255 (`probe-r8551_s7`), 200 (`probe-q_gkrva4`) and 100
  (`probe-icl541ld`), versus stock 281. Each kept the vertical bounds
  and rectangles already inside the cap. A rectangle entirely beyond
  the cap retained one unit of width immediately inside it. All three
  runs preserved all 354 hit events, including s.RH at record 3498.
  These trials show that reach beyond 100 is unnecessary for this
  contact. They do not locate the minimum reach or measure gameplay units.

- First actionable tick across other inputs, defender postures and modes.
  The tested buffered aerial attack starts on the hit-counter reset tick
  in both versions of the replay. A separate Training Mode test is pending.
- Counter-hit and combo-scaling effects on stun; the meaning of variable 7.
- Hitgrabs on projectiles or child entities, on other characters, and
  whether the throw can be teched or broken differently from a normal throw.
- Full knockdown timing (landing, lie-down, wakeup, tech) after an edited
  reaction, and reactions on moves that set no constant for variable 93.
- Broad validation of stun and reaction controls across other moves and
  projectile types.

## Marie changes read from stock scripts (not yet confirmed in game)

- v123 counts the hits of armor left; stock two-hit armor sets it to 2.
- v93 = 3 and 15 both route to `Hit_Knockup`. The floor-impact states take the
  techable branch only for 1, 14, 15 and 19, so 15 is the soft twin of 3.
- Every `DHC_Out` writes reaction 3, speeds -1 / 35 and a 0.7 scaling cap to the
  held victim (operand kind 65). That is the Magnetic Trap bounce. Marie's
  `s.GiantFist` is a strike with no held victim, so nothing is written; its slide
  uses v93 = 24, which no other move in the roster uses.
- v94 is WASHITBYASSIST. The hit handler (VA 0x49feac-0x49ff3b) sets it to 1 when
  the attacker's team member is not on point, then the hit scripts run. Landing
  states use it to pick flash 100.5 and the assist tech instead of flash 102. A
  DHCed-out character's hit counts as an assist hit, so the `dhc-bounce` hit
  script writes v94 = 0. In game the bounce was green before that write.
- The `dhc-bounce` preset applies the same values through an invisible
  zero-damage hit. It depends on v176 surviving the move into `DHC_Out`, as it
  does between stock special states. The window length is an estimate.

## Retired hypotheses

- "The authored stun word is not the hitstun field": wrong. It is the seed,
  but some hit scripts overwrite it.
- "The staged archive was ignored": ruled out by the damage control and by
  the script-constant run.

## System changes: snapback undizzy and negative drain (2026-12-19)

Variables: v38 undizzy (actor+0x98), v87 this hit's undizzy, v88 base undizzy of
its strength (light 15, medium 20, heavy 30), v36 falloff timer, v7 blocked,
v70 counter hit copied at contact.

- Outtakes: root state `SnapOut_ForReal`, one frame, parts 0 and 1 (reaction 12
  or 13, chosen by v176), all 18 characters. Ms. Fortune's head also has two in
  `Hit_BySnapback_Loop`. Beowulf's `GrabMode_Snapback_ForReal` uses reactions 4
  and 1 and is not included.
- Counter hits: `s/c/j.Hit` frame 0 part 6 subtracts `v88 * 5 - 50` (25, 50 or
  100), half from an assist. This is FOIT data.
- Decay is in the executable (build 26588330, VA 0x498cdf-0x498e82): 5.5 per tick
  up to 100, easing to 2 at 240. At 0x498e53 a value below the floor (0) is
  overwritten with the floor. A recorded stock round shows -30 followed by 0.
- `presets/system/snapback-undizzy` (character `*` = every playable) puts four
  expressions at the front of both victim scripts of each snap hit, through the
  new patch key `hitScriptPrepends` (hit_prepends.py). On hit v38 -= 130 and
  v87 = 0; on block nothing changes.

Verified offline only: 18 characters staged in `runtime/skug-system-changes`, the
scripts re-read from its archive and evaluated. Not yet loaded or seen in game.

### Negative drain, in memory (2026-12-19)

`mod/undizzy_drain.lua` rewrites the 102 bytes at 0x498dfc-0x498e62 at launch
through the loader's `writeAddressString`. From 0 up the result is the stock
one; below 0, undizzy climbs by 5.5 per tick to at most the floor. It checks the
build timestamp, image size, stock bytes and constants first, and logs to
`mods/SkugMovesSystem.log`.

- Dead end: the zero bytes after `.text` (0x738a4d) are not free. The Palette
  Editor writes there after the Lua `launch` step and overwrote a first version.
- `tests/test_undizzy_drain.py` runs the real stock and patched machine code in
  32-bit PowerShell: identical from 0 up, -130 reaches 0 in 24 ticks.
- Loaded in `runtime/skug-system-changes`: the patched bytes were still in the
  process 30 seconds after launch and the window was responsive. No match played.

### Two-hit snapbacks and ground techs (2026-12-19)

- Decided: Beowulf's chair snapback counts; ground techs must not halve negative
  undizzy; a counter hit may stack on the 130.
- Two-hit outtakes count once, on the last hit: Beowulf `SnapOut_ForReal` frame
  32 and `GrabMode_Snapback_ForReal` frame 27, Umbrella frame 25, Black Dahlia
  frame 23. Frame 23 part 2 (reaction 16, used when her own v1 is not 0) is
  included too. Only reactions 12 and 13 are tested by `SnappedOut_TagAttempt`.
- Ground techs: `Tech_{Faceup,Facedown}_{Fwd,Back}` held `v38 *= 0.5`. The preset
  `tech-negative-undizzy` makes it `v38 = min(v38, v38 * 0.5)` through the patch
  key `frameScriptReplaces` (frame_replaces.py), with v158 as scratch, which the
  stock script clears next. Offline checks only.

## 2026-12-20 • Dahlia, Marie and Cerebella runner pass

Offline only. No match result yet. Both skug-all characters-foits.gfs copies have
SHA256 74207ab59ec62af33906269b59265f80f2cde01ee90df349a75547a1123b651f.
Rebuilt the baseline from the 18 v8 one-switch deltas and the existing Fukua
CRC 3558625f. The remaining 16 unchanged FOITs matched the previous runner.
Cerebella CRC 497a0444 is the v8 L Lock 'n' Load hitstun build. The reflector
is parked. The v9 zip was unavailable. No release change.

- Black Dahlia CRC 057a5fac. The stock 236PP family includes three press
  orders per pair across two motion windows. Bind each accepted record to
  its own Bunny Brigade copy. Empower has priority before Barrel Kick in
  s.Empower, Empower_Success and Empower_ReversalWindow. DHC4 copies save
  v156 on the offscreen input and dispatch at DHC4_ToSuper. Verify latch
  survival through the leap in game. Frame 12 checks HK, LK, MK in order
  before the base spend on frame 35. LK and MK pick the earlier and later
  remaining types in knife, shotgun, pistol order.
- SuperStitch_TagFinish frame 13 after the blast arms the kick branch until
  frame 14. v100 values 4, 5, 6 match the three stock floor Doilies. Stock
  s.Teleport_L/M/H frames are identical. Use frame 0 plus 5-12 with frame 5
  cut to one tick (1+3+2+1+4). Keep the stock tick, v173 position handoff,
  v61=23 travel and Teleport_End consumption. No DHC_Out transition on
  SuperStitch_Doily. v72 closes before Teleport_End. Verify dark background,
  consumption and partner DHC behavior in game.
- The prior early exit already wrote v61=0. Early, whiff, win pose and air
  exits now leave the super header and clear super flags, v61 and fade state
  on entry. Every staged primary frame from the trigger hit through return
  writes v61=0 except the optional stock teleport sequence. Runtime cause of
  lingering invulnerability remains unconfirmed.
- Marie CRC 76b00581. s.Twirl_H frame 0 retains v123=1 and conditionally
  overwrites it with 2 when v27 != 0. DoubleJump_ForReal frame 0 copies only
  the TWIRL_FX spawn (child 32, FX_Alt_Flash). Removing this new part from
  the parsed frames reproduced every prior runner jump frame exactly.
- Five tests in tests/test_runner_moves.py passed against the installed
  archives with SKUG_TEST_RUNNER=../runtime/skug-all. Existing suite passed
  32 with 15 Lua skips. No game launch or in-match confirmation.

## 2026-12-20 • Follow-up after Training feedback

User confirmed Empower cancels, consistent pair order, insufficient meter
limits and DHC on 74207ab5. The Doily branch activated but missed its
destination. No visible double-jump flash. Invulnerability not tested yet.

Both runner copies now SHA256 457f1dd26d000554eb9f093d4efab0e0e304c0af07796a96725099c036142dca.
Only Dahlia (CRC 8d09558a) and Marie (CRC 92077417) changed. Offline only.

- Bunny Brigade originally set v71 to 3 on frame 5, took extra meter on
  frame 12 and the base cost on frame 35. Frame 5 now spends one bar and
  previews affordable held kicks for v71. Frame 12 still decides and
  updates v71. Tracker frames 3 and 5 charge k25:66 in the matching spawn
  part, ten ticks apart. Check the HUD and whether color responds to
  changes after flash onset. Both old frame 35 prices are zero.
- Stock s.Teleport_M computes travel from v173, clamps the distance and
  assumes ground height. SuperStitch_Doily now writes v161=0 while hidden,
  then corrects X to v173 minus the stock 14 at the end of travel. Check
  both facings and extremes in Training.
- Marie's s.Twirl_H spawn selects TWIRL_FX/FX_Cross, not FX_Alt_Flash.
  The prior conditional part used direction 4 from WalkFwd_End. The new
  spawn is on DoubleJump_ForReal frame 2 part 0 without a condition.
  The armor check now uses the direction 9 template from s.HK. Compare
  point and assist without holding back. Jump pose, duration and scripts
  verified unchanged after removing the spawn from the comparison.

## 2026-12-20 • Marie cross lifetime and Dahlia first-phase audit

User confirmed Bunny Brigade meter/color, Doily teleport and point/assist
armor on 457f1dd2. Still no jump flash. Invulnerability edge case skipped.

Only Marie changed (CRC d9838910). Both runner archives now SHA256
41e2546c7a9ffcf400ed5bb8accda6c6245f8731aba6d6e26cc623b4fbc2ce12.
DoubleJump_ForReal frame 0 now spawns the Twirl cross. FX_Cross carries
a4301a70 and its stock End checks include owner lacks Twirl tag 51977c0d
plus self has a4301a70. Both Twirl-dependent exits now also require owner
lacks double-jump tag 12f53b6d. No gameplay tags added. Visibility untested.

Offline Dahlia audit on the unchanged FOIT. SuperStitch_Trigger sets v143
on unblocked hits only. Whiff and block take the default SuperStitch_Return
path unless interrupted. v61 is zero from frame 2, v72 closes on 13, and
the touch test on 14 can skip the hold without bypassing cleanup. Return
clears v61/v71/v72 and resets fade before Stand. Seven runner checks passed.

## 2026-12-20 • Raised Marie flash and Double H Item Crash

The user confirmed the cross on double jump and unchanged 214HP on 41e2546c.
Both new runner copies have SHA256 b3e16bcd14f0455c4960709e63f191bb333ff46a9987d1d2c9d0726a8138eac2.
Only Marie (CRC 1e93f9df) and Double (CRC 34d2b8fb) changed. Offline only.

- Marie DoubleJump_ForReal frame 0 now places the cross at (100,-201).
  Sprite 430 pushbox bottom 12 versus sprite 133 bottom -89 gives a 101
  unit raise. H startup cue samples 136 and 137 (aae933cd, 6d547324)
  match across marie and marie_alt1. Omitted 12a2f1ce, repeated on frame 14.
  Confirm alignment and whether this pair sounds like the flash.
- Double j.AirDrop_H, AirDrop_H_Fall and AirDrop_H_Land are the only root
  states referencing 498-500. Set v164/165 to 1.25 and restore on exit.
  Sprite 498 group 0 scaled about bottom y=7 and x=0, top -246 -> -309.
  No explicit hurtbox or pushbox resize. Check runtime size and origin.
- AirDrop_H_Fall tick hit is high (550), AirDrop_H_Land frame 0 mid (650).
  Both victim scripts on each hit test v70, rejecting v7. High also accepts
  v60=2 (down-back in Crouch tick). Whether the guard value still matches
  the blue question mark at script time needs live testing. Key 40 requests
  the flash via k160. Key 41 limits it to once per use. Key 42 gates scale
  reset. Flash holds 75 ticks with v71=1 and v72=0, no DHC_Out, meter spend
  or hitstop write. Fall resumes its loop and land resumes after its hit.
  Verify both sides pause together and the second hit and recovery are intact.

## Training candidates, 2026-12-20 (parsed and staged only)

- Beowulf s.HP_Chair sprite 153 has attack geometry. Part 0 of f15 goes 1 to 3 ticks and f19 parts 0/1 go 4/5 to 2/3. SeparateChair special return tick part 1 checks owner v39 against 0x26dcc58c, present on hit states. Substitute a tag absent from the source. Check hitbox persistence in Training.
- Umbrella BiteGrab_Success_Chew_Spit_ReversalWindow has 132 transitions buffered 15 ticks. GrabMode_FrogSplash_ReversalWindow has 104 at 8. Use 15 and route GrabMode_End and GringoKilla_Land through it. Check for changes in first actionable tick.
- Chair_Kicked_Across and Chair_Tossed_Up_M/H sprites have attack boxes only. Cerebella s.Reflect -> Reflect_Success requires contact and attacker v144. The chair tick keyed on flag 31 flips facing and speed. Neither observation establishes a way to destroy incoming projectiles without interrupting the chair.
- Cerebella Assist_Called_DoAction entries 26/27 supply charge motions for appended Showtime entries 76/77. j.ThrowSuccess f32/33 uses victim v93 = 21 for the Floorbounce_Land quarter multiplier. Knockdown outcome pending.
- Valentine ground/air DioScalpels spawn children 39/40. Child 39 alone has six slot 0/1 prepends across three hit records. Attacker flag propagation from child contact is a hypothesis. Copied Poison A/B/C f20 part 1 has 1000 base damage versus part 2 at 2250. Vial flags 23-25 clear at f23. Test interrupted follow-ups and late hits.
- Offline checks in tests/test_chair_and_followups.py use SKUG_FOLLOWUP_RUNNER pointing at the isolated game, with fresh-install alongside.

2026-12-21 owner report. Chair-only 5HP, Recall persistence and airthrow bounce confirmed. Grab buffer request includes punch and kick enders, not only finishers. Projectile clearing remains unimplemented and untested. Pummel Horse could not be selected. Scalpels Countervenom follow-up did not trigger.

2026-12-21 revised runner. Grounded Headbutt, Double Headbutt and Knee route through GrabMode_ToStand into the 15-tick reversal window after recovery. Run Stop inputs duplicated the appended inputs. Owner chose replacement at indices 24/25, including saved selections. Ground scalpel child 39 now signals the owner once on Stab using the contacted actor point and block fields. Three staged checks passed. Gameplay pending. Chair clearing still needs collision evidence.

### 2026-12-21 skug-all chair, cross and fridge pass

Installed archive SHA256 3dccb1d32281f0854437b587eaee2ea7b72b388552afc973adcc53644a14ec84 in both data folders. Rebuilt from b3e16bcd with three replacements, all other members verified identical. Offline tests in tests/test_runner_moves.py. No game launch.

- Beowulf 5ca4209d. The separate inbox build's 5HP timing and Recall were owner-confirmed. The new s.HP_Chair keeps f15 sprite 153 one tick. Move the f16 hit clear to the final four ticks of f17. Its first two ticks clone sprite 154 with sprite 153 group 0. No new attack script. Test early and late hits, conditional skip and total timing.
- SeparateChair Chair_Tossed_Up_H marks off-point owner 9:27 == 0 with child flag 40. Chair_Land f6 clears cooldown v128 and marker on that path. Chair_Tossed_Up_M/H, Chair_Kicked_Across and Chair_Kicked_Down reuse Diamond_Fly tick parts 1/2 logic for v52/v53 and target v27/v26 guard. State flags 80-82 track fighter contact, armed and alternate hit. Projectile destruction and collision behavior are hypotheses pending Training.
- GrabMode_FrogSplash_ReversalWindow last 12 normal records use 15 ticks. GrabMode_ToStand, GrabMode_End and GrabMode_GringoKilla_Land route there. GrabExit_ copies isolate Cossack landing and Bulldog tech and floor recovery. Check both punch and kick exits and ordinary wakeups.
- Marie 3501f601. DoubleJump_ForReal f0 TWIRL_FX at y=-281, same two owner-confirmed cues. Flag 40 on the effect child gates both Twirl-tag exits in FX_Cross and resets on H startup. Test cancel and effect reuse.
- Double ef107b4e. Fridge sprites 498-500 include hurt and push group scaling, 120-tick pause on either qualifying hit. No change to DHC rules.

2026-12-21 Merged installed skug-all archive into skug-inbox-chair. Only Cerebella and Valentine differ across 18 fighters. System Lua matched. Owner confirmed chair clearing in skug-all. Custom Assist Run Stop [4]6+LP+LK (35 ticks back) now routes to Showtime off point. Ground Scalpels held KK in last 22 recovery ticks with vial and extra bar, no contact required. Three offline checks passed, new gameplay pending. Combined profile alone differed for Beowulf and Black Dahlia. Use build/merge-inbox-live.py after staging the two revised fighters from stock. Ordinary profile refresh alone does not reproduce this snapshot.

2026-12-21 Owner verified Beowulf, Cerebella Run Stop assist routing and Valentine follow-up activation. Valentine turned without crossing. Revised skug-inbox-chair uses two Cerebella_PummelHorse assist keys, one visible travel tick toward the far side and a grounded Stab point-hit flag retained through the last 22 recovery ticks. Offline checks passed for label/input preservation, movement arithmetic both ways, all vial gates and roster comparison. Pending live label, teleport, hit and block checks.

2026-12-21 Valentine. Owner verified the pre-flash Scalpels follow-up including corner behavior. Added a second non-DHC Countervenom flash in skug-inbox-chair. Stock CreateDummy 24 ticks plus 20 approach ticks split into 19 and one teleport tick. Opponent stop 5 on entry and conditional +8 at release. All three offline tests passed. Live timing and partner lockout pending.

2026-12-21 Owner confirmed second flash behavior before visual changes. Revised Valentine follow-up uses TagOut_Taunt poses 1121-1129 without idle hold, 43 visible ticks plus one travel tick. Facing flips at travel. Restored stock super background during the flash with v134=3 to prevent partner entry, closing v72 before returning to v134=2. Three staged checks passed. Reel rendering and DHC lockout together need live verification.

2026-12-21 Owner reported broken teleport and reel only during Countervenom. Revised follow-up starts the reel at entry, completes all 44 taunt ticks, turns using opponent direction, waits one collision-disabled tick and travels one tick. Two extra ticks overall. Three offline checks passed. Live retest pending.

2026-12-21 Owner confirmed reel and facing. Restored TagOut_Taunt f11 sound and skipped f14 child 62 smoke spawn before the turn. All three staged vial copies match those stock records. Offline checks passed. Verify smoke visibility during flash and teleport in Training.

2026-12-21 Owner confirmed smoke. Added eight invisible ticks at the departure point after smoke and before turning, using TagOut_Taunt f15. Three offline tests passed. Camera timing pending Training.

2026-12-21 Closed. Owner confirmed all Beowulf, Cerebella and Valentine items in the final inbox build, including the eight-frame smoke hold.

### Peacock Goodfellows PP candidate (2026-12-21)

Parsed offline. Stock deed094c9012 and installed 2580cfe8ea47 differ in SnapOut_ForReal and four Tech states only. Beatdown_End f3 clears v72, so a state flag opens the input there even on the DHC route. The tick retains the v174 gate on both original parts. Each new PP pair tests fresh presses, v66 op19 100 from the FatMan entry and debits k25:66 like FatMan f11. A per-tick lock and two state flags limit purchases. Selector 52 is Lenny. Target k17:160 follows ItemDropShadow f5. Child 33 StartState, Choose_Large_Item and Piano -> Piano_Land supply v17+50, -47 speed, v5 contact and v63=3. The added landing check uses child flag 60. No new hit payload.

Staged 5e9a47bea27a. tests/test_goodfellows.py passed against the installed baseline. Training pending for tick input handling, actual visual timing, targeting, landing, concurrent bombs and stock fuse behavior.

Goodfellows revision 2. Owner confirmed landing on 5e9a47bea27a but descent was hard to see. Staged a6a78debd839 in skug-goodfellows. Chose -22 instead of -47. Child 57 Explode f3 signals owner flag 56. First tagged Lenny Boom f5 signals 57. Both use the parsed explosion hit frames, independent of overlap. StartState and Idle wait for landing and the corresponding signal before Sizzle. Paid drops skip standard hit reactions, ordinary Lenny retains them. Offline test_goodfellows passed. Actual chain timing and descent pending Training.

Goodfellows revision 3. Owner confirmed chain behavior but reported midscreen slide escaping. Staged 8714bea5ca7d. ItemDropShadow StartState f0 and WaitAndGrow tick informed fixed facing and child-side k17:160 reads. Chose screen offsets +100 then -100, updated through StartState, Idle, Sizzle and Boom until f5. Offline test_goodfellows passed. Actual target tracking and midscreen hits pending Training.

Goodfellows revision 4. Staged 575fc82548e4. Replaced tracking with a single StartState f0 placement per tagged Lenny. Compare child target k17:160 with owner k9:160 and apply +250/-100 when the opponent is to the right, mirrored when left. Offline test_goodfellows verified both branches and absence of subsequent X writes. Training pending.
Goodfellows revision 5. Staged d4ec65a2cd33. Offline test_goodfellows passed for mirrored 400 and 150 offsets beyond the opponent at spawn. Training pending.
Goodfellows revision 6. Owner confirmed both midscreen hits and correct sequence on revision 5. Staged f033a76802a1. StartState f0 limits each paid drop to the far stage wall (0 or 3750 from Black Dahlia tagfinish corner.stage, max/min from ItemDropShadow WaitAndGrow). Offline test_goodfellows passed for both directions. Corner Training pending.
Goodfellows revision 7. Owner saw right-corner overflow and reversed facing on revision 6. Staged f21747c3de3c. Copied ItemDropShadow WaitAndGrow screen bounds (v15+125 to v16-125) algebraically on StartState f0. Right-side drops turn left on f1. Offline staged arithmetic and facing tests passed. Camera behavior and both corners pending Training.
Goodfellows revision 8. Owner confirmed left corner and right-facing midscreen on revision 7. Left-facing midscreen and right corner dropped too close to Peacock. No live spawn captured. Staged dba367d56ea2. Use owner facing k9:56 per Beatdown_End f7 direction, stage bounds with 125 inset instead of moving camera. Offline test_goodfellows passed for mirrored placements. Training pending.
2026-12-21 Training complete. Owner confirmed revision 8 (dba367d56ea2) works correctly in all four facing and corner cases. Goodfellows follow-up closed.

### Custom Parting Gift fighter contacts (Training confirmed, 2026-12-21)

BLACKDAHLIA_SUPER_BOMB Bomb_Airborne has two tick hits. Stock slot 2 splits
v27 == 0 (part 0) from v27 != 0 (part 1). The 623P preset now also requires
v26 != 0 in part 0, following the Diamond_Fly fighter test used by chair_and_assist.py.
tests/test_parting_gift.py reparsed both gates and all eight touch codes.
Owner confirmed the fighter-only attachment fix in Training on runtime/skug-c4-only.

Retina Reflector child 58 Eyeball_Armed_Loop part 1 uses four code-4
contacts, slot 2 tests v144 and v27, then a v3 transition to Eyeball_Stuck_Loop.
C4 uses the same contact-stage filtering approach with Dahlia's Shot_Wall_Hit
parts 3/4 explicit v144 == 0 on both branches. The eye's exact role condition
was not copied. No changes to Umbrella or the bomb explosion.

### Mag Dump 214PP first-phase recovery (offline, 2026-12-21)
Installed skug-all and skug-inbox-chair Dahlia 3f27baf81ff1 retained Bunny Brigade tags 55afc715 and 2adc12fb through block/whiff. Neither appears on stock Double 373db4a42441 s.Morph or Morph_EarlyOut. Keep the full header through the active hit because earlier removal caused disappearance. Fall through to SuperStitch_Recovery with the teleport header, then SuperStitch_Return. No child or input edits.
Candidate 2edc39fc0db0 preserves all 16 installed frame records byte for byte (3 + 13), including DHC close and the whiff hold. Both states retain DHC_Out and hit reactions. Only Trigger has the point-confirm teleport. Projectile contact, visibility and timing across the state boundary need Training.

Mag Dump r1 Training (1257eaa27a11): confirmed whiff punishable by projectile and strike. Block left projectile immunity after neutral. Clean hit lost sequence. R2 (8d2a88c01ee2) restores the point-confirm transition during recovery and gates teleport target v144 on unblocked contact because block skips teleport cleanup. Only trigger frame 2 changed of 16. Causality unverified.
Mag Dump R2 confirmed block, whiff and point sequence. Assist-only hit left projectile immunity. R3 f67bbc2376ef clears attacker v144 when the existing point test v168 is nonzero in both trigger hit scripts. Other root states identical to R2. Owner confirmed R3 assist-only vulnerability and full point sequence. Complete.

Postmortem: Keep the point-hit transition available across the active-to-recovery boundary. Guard v144 writes on block and clear v144 immediately for non-point contact. Both exits skip teleport cleanup. Training supports this fix but does not identify the engine consumer responsible for projectile immunity.

## Parasoul Motor Brigade final Egret (confirmed in Training)

Stock 000b9114756f, installed skug-all af2b8bf143f2 reproduced with combined/parasoul.
ReplayLab MoveNames 224 = s.Phalanx. Its child 60 calls on frames 8/11/14/17/20
are unchanged. Frame 23 retains the parent v134 assignment, flags and y=30.
Child 69 copies s.SoldierCall_Point f6 child 45 including Grab through SlamLoop,
using child 60 travel speed 56, attack ID 28 and zero strength/float12 instead of
31, ID 13 and float12 2.5. No global IPS or undizzy changes. Staged FOIT
8e069f7ae612 in skug-para-motor passed test_motor_brigade.py. Owner confirmed 2026-12-21 that the final bike grabs and slams on hit, respects block and adds no undizzy or IPS trigger.

## Parasoul held j.MK descent (Training confirmed)

Stock 000b9114756f, fighter states 137 and 138. Each has three 3-tick holds between immediate frames. Append tick part 5 using s.BlockStun_High tick part 1 (directions 2/1/3, one tick, no buffer). Subtract 29 from v161 per held tick, taking the magnitude from Jump_Start_N frame 5 v159. This preserves stock velocity and horizontal scripts. Installed Parasoul af2b8bf143f2 matched the combined profile before editing. test_float_down.py passed. Check speed versus free fall, release, diagonals and floor contact in Training.

v1 was confirmed in Training. It needed a smoother, slightly slower descent. Revision 2 removes the position step. Both tick chains brake v159 by 1.5 toward -12 when at or below -12, then Down subtracts 3 with a -32 floor. These increments are multiples of stock horizontal steering (0.75). Only the loop entry limit changes from -12 to -32. Stock activation limit remains. Offline test_float_down passed and both staged archives matched. On 2026-12-21 the confirmed the momentum revision in Training and approved the feel in runtime/skug-psfloat (0106dba18f43).

## Valentine Mortuary Drop (offline, 2026-12-21)

Stock 66e0a28e90df and both installed runners had matching states 186-211. Stand routes 214 LP+LK to s.IzunaDrop. Fighter GrabAttempt 188 f2 uses height 4 and contacts 0/0/3/3. Changed to mid 3 and 0/0/3/2, retaining v9 success and TeleportGrab. Slam 195 f0 v116 1200 -> 1020. F4 v158 +12 mirrors the opposite-facing victim at -12. F5 uses bound actor kind 65 and TeleportGrab spacing of 80. Actual side and corner push remain unverified.

All 1428 stock inputs to 204-206 test flag 35 == 0. Set at release, clear on Recovery and JumpLand variants. Stock jump starts reset the bank. Normals 117 records 6/8/10/12/14/16 supply buttons to Slam and BounceLoop gated by airborne, CANCELOK and 35. Verified staged Valentine 983800b03726, matching overlays. Base inbox d889b16c9ea3. Rebuild with inbox archive as base and only Valentine from profiles/mortuary-22 staged against stock. No Training result yet.

Mortuary r1 owner Training confirmed blockability, normal cancels and Bypass lockout. Facing left placed Valentine left but follow-up whiffed. Facing right failed side switch. R2 25701c23f61a copies Operation_GrabAttempt stun seed 20 without chip or reaction scripts. Replaced direct v160 placement with f5 facing-relative one-tick travel, f6 restore +12 and v164, f7 turn to v23. SuperJump_Start v126=0 replaces Toss normal jump mode on release. All six normal entries gate facing on v126. Both regression tests and archive comparison passed. Training pending.

Mortuary r2 owner Training confirmed blockstun and consistent placement from both sides, but in front of the victim. R3 aad60eb76182 changes only the f5 offset, 12 - 80 to 12 + 80 (-68 to 92), so she passes the victim and is 80 behind their back. Restoring -68 in the staged character reproduces r2 25701c23f61a exactly. The f7 turn to v23 needs no velocity change: after a frame script list the engine compares v56 (+0xE0) with its prior value and negates v158 (+0x278) if it differs (0x49B00B-0x49B045, same pattern at 0x4995C3, 0x499DC9, 0x49B11F, 0x49B16C), and integration applies the facing sign (0x49BA7D-0x49BAE0). Three offline tests passed. Owner confirmed r3 in Training on 2026-12-21: behind the opponent from both sides. No corner result was reported.

## 2026-12-21 Marie double jump, opposite direction and flash cue

Offline only. Marie db4858ef237e in runtime/skug-marie-dj (archive 12e37da1), built from skug-all 3dccb1d3 with only Marie replaced. Restage with build/stage-marie-dj.py from the workspace root.

- Cause. DoubleJump_ForReal f1 saves the old v158 in v176 and latches the held direction in v168 (-1 back, 1 forward, first direction wins, still open on f2-f5). The preset wrote v158 = v176 on f2-f5 without reading v168, so a dip cancel kept the first jump's direction. Stock f6 also restores v176 when v37 != 0, but v37 is DEBUG1 (parser name), off in normal play.
- Fix (`reverseCancelsMomentum`). On f1-f5, v168 and v176 of opposite sign set both v176 and v158 to stock f6's own -7 or 7. Neutral, matching direction or zero old speed are unchanged. An uncancelled double jump is unchanged in normal play.
- tests/test_double_jump.py runs the staged frame scripts for each direction with v37 0 and 1. It failed before the fix.
- Cues. In marie.snd-wav aae933cd is sample 136, 98.7% of its energy below 200 Hz. 6d547324 is sample 137, 99.5% above 4 kHz. The jump now plays only 6d547324. s.Twirl_H keeps all three.
- Flash height unchanged at y=-281 (raise 181). Matching pushbox bottoms alone gives 101. Superseded below.

## 2026-12-21 Marie double jump, result and flash attachment

Owner confirmed the momentum, uncancelled jump, sound and finish in Training on 12e37da1. Flash height still at her base.

- Cause, measured headless on 12e37da1. The cross started at dy 291 for one tick, then sat at Marie's origin (within one tick of movement). FX_Cross's entry script sets v57 = 7 and v45 = c730879c, so it is re-placed on that sprite point every tick. The jump poses lack the point and the lookup (0x4971F0) returns 0,0. The earlier raises of 101 and 181 could not work. During 214HP the point is at (83,188) and matches point 202f290d.
- Fix. On FX_Cross entry, child flag 40 (set only by the jump spawn) switches v45 to 202f290d. Spawn offset is now (-25,-233), that point on sprite 133. flashRaise is replaced by flashOffset and flashAnchor, so recompile older double-jump-dip patches before staging them.
- Marie 480a6cfe03bd, archive 50a48ea2 in runtime/skug-marie-dj. Headless capture of an uncancelled double jump, cancels into all six air normals and 214HP. Flash dy 188..263 in every jump case, never at the base. 214HP keeps the stock point. Owner confirmed the height in Training on 2026-12-21.

## 2026-12-22 Inbox build

Runner runtime/skug-inbox-1222, checks in tests/test_inbox_moves.py. Owner confirmed in Training the same day: the Valentine, Filia and A Train changes, the Brass Knuckles counterhit and the Eliza held bounce. The Marie bounce failed and is revised below.

- Valentine IzunaDrop_GrabAttempt f2. Stock contacts are 0/0/3/3 (air hit, air block, ground hit, ground block). The first preset changed only ground block. Now 3/2/3/2, equal to Operation_GrabAttempt f2. Both reach their Toss on the same test (v9 not zero). Operation also has knockback and hitstop scripts and a slot 2 test on v30, which were not copied. No OTG-specific field was found.
- Marie. s.GiantFist f22 and f23 last 4 and 5 ticks, so moving the marker clear from f22 to f24 gives 24 ticks from f18, was 15. The bounce still needs the victim to be sliding (v158 below 0). Slide length is not measured.
- Big Band BrassKnuckles_Punch f2 p1 and p2. Stock scripts end by writing v93 (9 and 2), so a prepend cannot change the reaction. hitScriptPrepends now accepts "end": true. On an unblocked counterhit (v70, not v7) v52 is 12 for both fighters and v93 is 8, as in Peacock s.BangSword f8. Block and normal hit evaluate to the stock values.
- Eliza j.BirdDive_Slam f5. A second part with HK held follows the stock release and writes v158 -3, v159 45, v176 3, v93 3 to the victim, as Robo-Fortune s.IronClaw_Grab_Slam f6 p1 does. It also clears v174 and v175, which Robo's bounce part never writes. No once-per-combo limit.
- Big Band s.TakeTheATrain_GroundGrab_Success f0 p0 writes his own v136 (combo stage). Stock 3, now 2, the value his normal throws use. In the disassembly the stage function (0x4A3F20) raises the stage (actor+0x354) to v136 and never lowers it that way. From stage 3 a new chain on the ground goes to 5, from stage 2 to 3, which matches the reported corner L A Train into 2MP at stage 5. A combo already at stage 3 or more before the grab is therefore not helped. Whether the slam hit itself also advances the stage is not measured.
- Filia (presets/filia/air-dashes, jhk-overhead and airball-cancels, one preset air-options at first, filia_air.py). v125 is air dashes left, stock default 1, now 2. Jump starts, Trap Jaw and Fenrir Drive reset it and clear flags 32-63 on the next line. The first part with an attack box in each air attack takes one dash once per reset (flag 33). Trap Jaw and Fenrir Drive have boxes, so they give back one dash, as in stock. Dashes set flag 34. Three stock tests in j.Short f0 and j.RH f0 that read v125 as "has air dashed" now read flag 34. Level 3 child hits and s.SkullBall child hits are not counted.
- Filia j.RH f8. A second part, on while flag 34 is clear, carries a copy of the hit with height 1 (high) in place of 3 (mid). The same layout as Big Band BrassKnuckles_Punch f2. All other hit bytes are equal.
- Filia Airball cancel. Stock allows one per combo on hit or block through flag 64. The game clears flags 64-95 only when the combo resets (0x4A40F2). Flag 66 now takes the first use and flag 64 the second (it was 65 until 2026-12-23, see the next line). Two added routes from SpineDash_End_Air to SpineDash_End_AirDash_OnHit need the hit and v5 not zero (grounded) in place of a dash left, and that state raises v125 to at least 1. The whiff route is unchanged. How often each Airball strength is grounded in that state is not measured.
- Filia flag 65 is Ringlet Spike's (LoveDrill, child 0) once-per-combo limit. The child reads and writes it as its owner's flag, kind 40, so a search for kind 32 misses it. OnlyState f6 has two hits: part 2 while 65 is clear (hitstun 55, or 28 or 12 in some cases, and child flags 1/2 that make the spike hold its frames 17-35), part 1 while it is set (hitstun 12, no hold). Sharing 65 gave the first spike after an Airball dash cancel the weak hit, and a spike first used up one of the two Airball cancels. Fixed by moving the Airball flag to 66. test_filia_flags_are_free guards it. Owner confirmed in the game 2026-12-23.

### Revision 2 (Marie f93b05826b7a, Big Band b41c213471cc, Eliza 1881242aedca, confirmed in Training 2026-12-22)

- Marie, runtime-observed by running saved matches headless and dumping the fighters. The DHC_Out gate passed and the child appeared on the victim in every landed case. On a ground slide the child hit with facing 1 and usually missed with facing -1 (4 of 5 missed). Longer hits and following the victim did not help, facing 1 alone did. Why the left-facing hit misses is not known. The child now keeps its spawn facing in v170, always hits facing 1, and multiplies the sideways launch by v170 (attacker operand 129 in its hit script). The game turns the victim by the launch direction. All 11 rerun matches pop up and drift 1 per tick away from Marie on both sides, 4 of them missed before. The longer window was not the cause.
- Eliza held release v158 is -1, was -3. Height is unchanged.
- Big Band BrassKnuckles_Punch f2 p1 (H) on an unblocked counterhit writes v158 -85 and v159 25.5, the values of Lv5_TubaTubaTuba_End f2 p0. Taking that state as Satchmo Deathblow is from the move's known name, not from the data. Blocked and normal hits evaluate to stock. M is unchanged.

### Revision 3 (Big Band b77e8fb3b20c, Training pending)

- BrassKnuckles_Punch f2 p1 and p2. The counterhit hitstop, reaction and launch now also need v94 (WASHITBYASSIST) clear on the victim. The start of the script puts the combined test in v158, which the stock script sets again afterwards. Assist hits evaluate to stock on normal hit, counterhit and block.
- BrassKnuckles_Punch f2 p1 (H) holds the counterhit victim 10 ticks longer than Big Band (victim v52 39, attacker 29), so he recovers sooner relative to the launch. Point only, M unchanged. Runtime-observed in a scripted replay, H midscreen: a normal hit freezes both for 17, the counterhit with v52 at 12 and 22 froze them for 12 and 22. Correction: v52 written by the hit script replaces the authored hitstop (17 for H, 14 in the data for M), it does not add to it, so the earlier "12 more hitstop" made the counterhit freeze shorter than a normal hit. The script now writes the authored value plus 12: runtime-observed 29 and 39 for H, 26 and 26 for M. After the wallbounce Big Band was free 10 ticks before the victim landed next to him.

### Painwheel and Big Band additions (Painwheel e450db978b21, Big Band 4a6d6c171dde, tenth revision, confirmed in Training 2026-12-22)

Parsed from data unless marked otherwise. Checks in tests/test_painwheel_and_jet.py. The first revision was played in Training on 2026-12-22: the one-bar Hatred Install works, a stored Nail releases (always at full charge then), the paired-punch assists were unreachable, the Thresher reach was not enough, Big Band disappeared while still on screen.

- Condition button indexes: 0-5 LP MP HP LK MK HK, 6 any kick, 7 any punch, 8 two kicks, 9 two punches.
- Buer Thresher. First hit is sprite 717, second 718 and 719, all used only by Gaebolga_Second. The three boxes of 717 reach 10 further forward. All sprites of the two hits get one new attack box (up -230, down 60, back 90, front 230; 270 ended the drops in Training but was too long), in front of her body and overlapping the stock boxes.
- Custom assist list. The FOIT header holds the select screen's entries, position for position the same as Assist_Called_DoAction routes 0-41. Entry 1, DashFwd, takes two punches in any direction, so it won over the paired Nail inputs (runtime-observed: they could not be picked). Entries 29, 30, 33, 34, 37 and 38 (c and s punches) and the single Nail entries accept a paired press as well. Now entry 1 needs a neutral stick, a copy of the original dash entry sits after the new ones at 46, and the other entries need the second punch not held. In Training the paired inputs then picked the single throws, twice. Cause, read from the game's button test (0x46C860) and select screen (0x5FD070): code 8 is true for anything but "held from an earlier tick", so it also passes on the tick the second button goes down, and the select screen locks in the first match in list order. The exclusions now use code 4 (up). Both buttons must go down on the same tick, as for the dash. A model of the button test in the tests picks the paired entries; the select screen itself was not played. New entries are 42-45. Indexes 0-41 keep their targets.
- Nail charge. Parts with the own punch not held skip the charge frames, v169 is set from frame 13 (half) and v170 from frame 20 (full). Flags 27 and 28 keep the two stages, flag 29 marks a stored charge, v171 and v172 are local. The stored stage is written back to v169 and v170 on the released charge. Storing stays open until frame 23, so a full charge can be stored too. Whether the flags are cleared between rounds is not known.
- Hatred Install. Flag 25 is active, set by child 40. Buer Reaper hits cap v159 at 0.5, or 0.7 with attacker flag 25, or 0.5 with flag 24 (DHC). Flag 26 marks the one-bar version: cap 0.6, and Death Crawl, Buer Thresher and Buer Overdrive read their ordinary values. The stock install, DHCs included, clears flag 26.
- Hatred Install inputs. The per-tick input record (0x46BEC0) counts a pair (codes 8 and 9) from the buttons that went down on this tick plus those that went down on the tick before, and the same for buttons let go. So two kicks one tick apart are a pair on the second tick, when the first kick already reads 3 (or 4 when let go). The one-bar routes asked for both kicks on the same tick, so a plink fell through to the stock two-bar route. They now ask for the pair itself plus proof that LK is in it (`WITH_LK` in painwheel.py): LK changes on that tick, or the third kick is up, or LK changed on the back or down-back tick before. The old form also took LK pressed on the tick the other kick was let go, which is not a pair in the stock game. Checked by running 0x46BEC0 and the motion test 0x46DC00 from the exe on about 17,000 random three-kick sequences against the staged routes: about 1% differ from "LK is in the pair", all with the third kick involved within the same few ticks. Not played yet.
- L Buer Reaper, ground. Sprite 545 is used by s.Scythe_L and s.Scythe_L_Hit, one box, top edge -42 to -62. The air version has other sprites and is unchanged.
- Death Crawl. Crawl_Loop sprites, higher of the two boxes, top edge -114 to -126. New third box (-156, -44, 95, 180): touches the front edge of the high box, top 30 above it. Its copy (-156, -44, -179, -94) touches the back edge. The body box that reached the ground ends at -46 instead of 9 (confirmed in Training 2026-12-22). Only the Crawl_Loop sprites change.
- Tag in. TagIn_Normal_Catch sets v129 (THROWTECHTIME) to -10 only in Hatred Install or when the victim is already in a combo; j.TagInThrowSuccess turns a negative value into no tech window. The change always sets -10. Her air throw uses another state. Owner confirmed in Training 2026-12-22.
- c.MP. The last hit (first tick part, 350 damage) sends an airborne victim 14 up and 9 away; the others send 2 down and 3 away. The last hit now uses the others' push and speeds, damage unchanged. Owner confirmed in Training 2026-12-22.
- 2LP. Flag 22 means the button is still held, and the hold frames are skipped when it is clear. The released version loses 4 ticks: 3 from the first drawing, 1 from the second. The held version gets them back in its hold frames, and armor still starts on the same tick.
- Buer Overdrive. The superflash ends 2 ticks before the first active tick. Invulnerability (v61 23) covers those 2 and the first 2 active ticks. The opponent's freeze after the flash (hitstop, only if the opponent is not in hitstun or blockstun and it is not a DHC) goes from 5 to 6. All five damage and chip values are up 10%.
- Big Band jet-super. 4 ticks before the flash, 50 in it (win pose drawings up to the take-off), 8 invulnerable after it (drawings 924 for 4 and 925 for 4, moving only on the last), then the first hit. The opponent gets 8 HITPAUSE when the flash ends; stock Super-Sonic Jazz has 6 and 6 (parsed). The win pose drawings 31 to 35 show him with his back to the opponent and turning, so the startup uses idle drawings 2 to 6, then 93 and 94 (viewed offline). Climb speed 24/32, three hits of 540 and one of 2070 (stock 600 and 2300). Runtime-observed in a scripted replay from 212 units away: all four hits land. Leaving speed 30/70.
- Big Band DHC in. Offscreen states read the DHC input into DHC1 to DHC3, which write 1 to 3 to v169; after the leap DHC_EndBranch picks DHCn_ToSuper, whose successor is the super. 214KK is now DHC4 with the one-bar gate of DHC1. Runtime-observed in a scripted replay (Painwheel's Death Crawl made free in a private copy to have the meter): the leap, 214KK and all four hits, then landing, with Painwheel leaving normally.
- Big Band DHC. Runtime-observed: a partner super entered in the climb starts at once, and one entered in the 4 ticks after the final hit still works. SUPERSHADOWS (v72) closes the window.
- Camera. v163 is SOLIDWALLS, not camera follow as first noted here; clearing it did not hold the camera. INTERACT (v143) bit 32768 is WANTCAMCONTROL, set by Squigly's CamLock child. Runtime-observed: with that bit set on the opponent the camera stops following Big Band. It is set one tick after the DHC window and only on point, and cleared when he comes back. Set on the same tick as the window closed, a last-tick DHC left it on for the partner's whole super.
- Big Band jet flame. Child 14 (WinPose_SpaceJazz_Booster) loops with no end. Runtime-observed: a tick handler and a state script on it never run, and with child header kind 0 every conditional frame part runs whatever its test. Header kind 1 (all stock effects with tests have it) makes the tests count. Its frames now check each tick whether the owner still has the tag on s.JetSuper, Climb and Leave, and scale it to 0. The win pose has no tag and keeps its flame. The flame also sets a scene light (v99 to v106) that stayed on; its intensity v102 now goes to 0 with it, as stock effects do when they end. Owner confirmed in Training 2026-12-22.
- Big Band voice. Cue a84d8da1 is his line in WinPose_SpaceJazz: 14 groups tested against a name in v50 (ENEMYNAME) and one general group. The names are hashes (h = h*33 xor byte, start 5381, upper case); 13 of the 14 lists were identified, 7a78392f was not. An opponent's list mixes that opponent's lines with the four general ones (sounds 0x156-0x159). The other win pose's cue a84d8da2 has a single general line, 0x16a. 214KK now plays its own cue a84d8da0, added to the sound bank by sound_cues.py, with 0x156, 0x157 and 0x159 at equal weight and no name test (owner's pick, 2026-12-22). The earlier v50 blanking is gone. The bank's cues are sorted by id. The Japanese bank has the same numbers; the alternate voice (bigband_alt1) has other recordings, so its cue keeps all of its general lines. The package only patches character files so far, so shipping this needs a sound file step.
- Big Band return. His speed down is 0.14 of his height each tick, between 12 and 70 (was a constant 34). Runtime-observed in a scripted replay: 38 ticks from reappearing to landing, 70 a tick until about 500 above the ground, then easing to 12.
- Debug keys. `-debugkeys` only sets the byte at RVA 0x85EA49, which the frame loop reads at 0x119654. mod/test_runner_keys.lua sets it at launch and prepare_runner.py puts it in every test copy. Keys, from the key table (index is the Windows key code, 4 bytes in): 0 stops and resumes, - goes to slow motion, then stop, then steps one frame, = goes back. The byte was confirmed set in a headless run; the keys were not pressed.
- Probe hazard. Child scripts writing owner v176 broke the hit counter of Super-Sonic Jazz's loop (v168-v170, v176) and only two hits landed. The worker also exits with 0xC0000005 after some scripted replays with stock characters.

### Cerebella reflector hit, downward glide and Scribble Cat (Cerebella 5463f9531b0f, confirmed in Training 2026-12-22, taunt condition included)

Parsed from data unless marked otherwise. Checks in tests/test_cerebella_moves.py.

- Diamond Reflector. s.Reflect shows sprites 626 and 627 on ticks 7 to 15. The reflected diamond spawns at -239 and its boxes cover 147 to 376 above the ground, centre about 262. The new box is 455 wide and 30 tall around that centre, is on copies of both sprites, ticks 12 to 15, total length unchanged. Reflect_Success also uses 627, so it keeps the stock one. The hit copies the payload of Umbrella's child 58 Eyeball_Armed_Loop: contact code 4 and a filter for the point fighter. Runtime-observed: the touch counts (v3 rises once a tick), an attacking opponent's move carries on, and code 4 applies no damage of its own and runs no hit script. So a part after each active tick takes 1 from the opponent's v64 and v65 when v3 is 1. With contact code 1 and 1 damage the same hit interrupted the opponent.
- j.HP glide. Rises 0.533 a tick from -7 for 35 ticks: dips 42, ends 91 up. The downward version starts at -20 and slows towards -3: 120 down at tick 16, about 155 down at tick 28, rising 6.4 a tick at the end. It has no landing route, and below height -30 its speed becomes a quarter of the distance back up.
- EXTRAGRDOFFSET (v142). A fighter lands when height + v142 <= floor, disassembly at 0x49CBF2. The glide sets 100, so her origin may sink to 100 below the floor before contact.
- Scribble Cat is child 0. Stock it has no boxes, v61 = 23 and v144 = 0. Flag 20 of its owner is set while one is out. It leaves 230 in front of her, flies backward for about 40 ticks, stands 125 ticks, then walks 8 a tick and disappears after 30 ticks off screen. About 165 ticks pass before it walks, and it does not turn if sides switch.
- Lock 'n' Load spawns it at random in RushPunch_Loop. Diamond Dynamo now spawns one on the last hit, only without a cat already out. Its spawn script sets v170 of the cat to 1 (countdown to walking), so it leaps forward at 8 and 14, walks on landing, and only hits from its landing on. Lock 'n' Load cats leave v170 at 0 and move as stock.
- Item Crash H first hit: 55 hitstun, 22 blockstun, 550 damage, 100 chip, overhead. The cat's copy hits mid and launches an airborne victim straight up at 22 times their fall speed; the original adds 1.25 times Double's fall speed.
- Diamond Dynamo timing, runtime-observed in background replays against Beowulf with bar set to 300 for the test, ticks counted from the last hit. Stock: opponent bounces, drifts 5 a tick, peaks near 678 and lands at 87, as Cerebella recovers. With the cat midscreen: a cat that could hit from the start struck at 32, during the bounce, too early. Hitting only from its landing it struck at 85, Cerebella recovered at 87 about 600 away, and the opponent landed at 142 and left stun at 150. Run into Pummel Horse connected at 144 with the combo counter going from 10 to 11.
- In the corner that cat missed. Now a frame after the last hit works out where the opponent lands (gap + 293, or 140 from the wall). If the wall is nearer and within reach, the cat spawns 230 ahead facing back, lands behind her at tick 40, turns, waits and walks in; otherwise it leaps forward with a wait of 0 or more. Replays in the right corner and at four distances from it: contact at tick 85 every time. Right corner wait 20 ticks. The left corner is checked by arithmetic only.
- Held HP, 2026-12-23. The two parts of ArmSkip_End that send the cat (instant frame 7, read once, as the last hit comes out) need HP up: button code 4, with condition flag 4 cleared so the buttons are read. Pressing or letting go of HP on that exact tick counts as held. Runtime-observed in one replay of Cerebella b7ea36c744f8 on `runtime/cereb-lab`: taunted, HP held, the last hit landed, no cat and her flag 25 stayed set; the next Diamond Dynamo without HP sent the cat, which hit, and cleared the flag. Not played by the owner yet.
- Runtime-observed: tick parts added to Scribble Cat's StartState, Fall and Land never ran, so the clash and reflect handling of the first two builds did nothing. Their holds are now one-tick frames that carry those checks. Clash and reflect themselves are not yet seen in a replay.
- Taunt. s.Taunt f17 sets her flag 25. Stock RushPunch_Loop tick part 3 needs it, a random roll of 75 or more and no cat out, then clears it; without it part 4 has a much rarer roll. Diamond Dynamo's cat now needs flag 25, without a roll, and clears it. Background replay with the flag set by hand: the first Dynamo sent a cat that hit at tick 85 and the second sent none; without the flag none came. The scripted taunt input did not come out, so a real taunt is not covered.
- Dynamo cat only on hit. The hit counter v1 is not up yet in the frame that hits, and the ending state's added tick handler never ran, even unconditionally. So the cat is spawned unseen with the hit, reads the owner's v1 for the hit's 6 active ticks, then leaps and spends the taunt, or leaves on a last frame. Background replays: hit gives a cat that hits 85 ticks later, block gives none and keeps flag 25. A whiff was not captured in a replay; the confirmed the behavior in the game 2026-12-22 (Cerebella 39716d9dcd5f).
- Crash SkullGirls.exe+0x4CFE1. The draw function at 0x4A2D60 looks up sprite slot 1 of the shown frame without a null check (disassembly). A child on a held frame with sprites [0,0,0] crashed there at random in replays and in the owner's game. It returns early when v166 is below 1/3 or v80 is not 0. Keep a sprite on held frames and hide the child with v164 to v166 at 0.

### Annie patch reverts (confirmed in Training, 2026-12-22; Crescent Cut trade corrected 2026-12-23, not yet played)

Parsed from data. Checks in tests/test_annie_reverts.py.

- Older source: runtime/runner/SGBeta/data01/characters-foits-retail.gfs holds temp/<name>.foit for 17 fighters of 2021. Its Annie (f67d17315e30) has the values from before the December 2021 changes: cHP 1300, s.F+HP 1500, Pillar of Creation 750 + 1000, Meteor Strike 2250. It has no Annie values from between April 2022 and December 2023; those come from the patch notes.
- Older format: no VRSN header (also none in children), one sprite per frame instead of three, 14 button bytes per input step instead of 15, 172 instead of 177 default variables per child. Script variables from 149 up are 5 lower than in the current file (old v153 is XVEL, now v158).
- Crescent Cut: M block advantage is the projectile's v52 on block (8, now 6), L is blockstun (9, now 8). H startup is 4 ticks longer over frames 1, 7 and 10. The vanish on interruption is tick part 19 of CrescentCut_Loop.
- Crescent Cut trade. Part 19 runs while Annie is in a hit state, v173 > 0 and v130 > 0. v130 is still 1 on the tick the hit switches on (v173 13, 9 or 7 for H, M, L in parts 8 to 11), and part 19 runs after those parts. Its first header byte has bit 3, which parts 8 to 11 lack. Runtime-observed in background replays: with only its writes blanked (the first v11) the crescent stayed on screen and flag 0 came on, but the actor's active bit (+0x364 bit 3) and hit pointer (+0x378) were empty on that tick, in 10 of 26 cases, the same 10 where Beowulf took no damage. That header bit 3 is what clears the hit is inferred from this and from the parts that carry it; the loader's mapping was not read.
- Crescent Cut fix. Part 19 never runs: its v130 > 0 test is now v130 < 0 (v130 counts down and stops at 0). Runtime-observed, same inputs: all 10 trades now hit. H 1463 after Annie was struck by LP at delays 20, 22, 24, 26 and by MP at 16, 20; M 1073 at 8, 12; L 683 at 4, 8. Clean hits stay 975, 715, 455. Not covered: the Star Power version, assists and other opponents.
- cLP: sprites 249 and 250 are shared by both hits. The first hit now shows copies with the 2021 hurtbox.
- Destruction Pillar: the third box of sprites 444 and 445 was removed from DestructionPillar_Loop. A blocked assist version multiplies her speed by 0.5.
- North Knuckle: the 2021 punches also held the opponent 13 ticks (v52) while she stopped for 8 or 9, and that came back with the hitstop. Blockstun stays current.
- Meteor Strike: s.MeteorRight frame 17 part 1 adds 4 to the opponent's v52 as the super flash ends, unless they are in hitstun. Now 3.

### Sound cues in the package (offline, 2026-12-22)

- A cue is added to the table before the first RIFF of a sound bank. The rest of the bank is unchanged, so the mod only checks and replaces that table (59 to 63 KB) and never needs a checksum of the 13 MB bank.
- The mod script was run in Lua 5.4 against a stand-in for the loader, with stock characters and Big Band's three banks: new install, second launch, everything off, and v10 to v11. The banks it wrote are byte-identical to the ones in the confirmed 214KK test copy, and off gives stock back.
- Read from the loader source: gfsAddFile first replaces a data02 hard link with a real copy, and a commit moves the changed file to the end of the archive. The real loader has not done this with the sound archives yet.
- Excellabella starter, 2026-12-23. Excellabella is SlapSlap (hitgrab on airborne opponents, slaps in SlapSlap_Loop, last hit in SlapSlap_End f8). JazzHands is Diamond Drop: the first build changed that one and the owner saw no wallbounce. Now SlapSlap_Grabbed f0 sets her flag 41 when the victim's v12 is 0, and the last hit's scripts end with Kanchou's reaction 8 and speeds -40/46 (stock 3 and -24/30, or 33 grounded) when the flag is set. Parsed: only Hit states and armored moves carry the part flag that counts a hit, a grab goes to Throw_Stun, and THROWADDHITS adds to the counter (+0x36C, exe 0x497C2E), so v12 is still 0 there for a starter. The stock s.Hit reads v12 <= 0 as first hit the same way. Kanchou's once-per-combo mark is her own flag 64 (kind 160 in a hit script is the attacker's flag). The last hit's filter skips assists, so they keep the stock drop. Owner confirmed the wallbounce 2026-12-23 (Cerebella 13cdfff60458). Then added on request: a part on SlapSlap_End f6, 2 ticks before the last hit, clears flag 41 when LP and LK are both held (code 3), so the last hit stays stock. Offline-tested in Cerebella 223930f3894d, not yet seen in the game.
- Grab Bag recovery. GrabBag_Catch_Land f26 to f33, after she lands from the slam, last 24 ticks instead of 34 (parsed).

### Valentine orange vial: left and right swapped, guard on forward (background replays and confirmed 2026-12-23)

- Replaces the version that turned every direction around. By owner decision up and down stay normal and the guard moves to forward, up-forward and down-forward. It is part of the next modpack version (`packages/skugmoves.json`), not v11.
- Mechanism. `presets/valentine/vial-c-reverse.preset.json` changes three constants in Val_Poison_Applied StartState f2 parts 1 to 3: the victim's INPUTLAG (v141) becomes -1 instead of 7, 5 or 3 by dose. End_C f0 sets it back to 0 as in stock. `mod/reverse_directions.lua` (aac659c13c5a) patches the running game: while v141 is below 0 each new input is stored with left and right swapped, and guard conditions are matched with forward and back swapped.
- Guard conditions in stock data (parsed, all 18 fighters). They have one step, ignore buttons and test v56 (FACINGDIR) against v23 (FACINGTOENEMY). Facing the enemy the directions are 4/3/5, 3, 5 or 4; facing away 0/7/1, 1, 7 or 0. They sit on tick parts that write v60 and on the transitions to PreBlock and PostBlock. Dashes use the same directions but test buttons. Straight 4 or 0 is also the walk start, with the same content, so the script leaves those alone in the transition check only. Only a Fukua child's own v60 part matches as well.
- Runtime-observed in `runtime/valentine-reverse-lab` (archive ea75b6978f09, mod log "on"), Valentine against Beowulf, five doses, two launches. v60 is his guard value; away and toward are the physical stick relative to Valentine.
  - No vial, before and after: away walks back with v60=1 and blocks a jab, toward walks forward with v60=0 and is hit (260). Down-away crouches with v60=2 (before only).
  - Vial: away walks forward with v60=1, toward walks back with v60=0, down-away crouches with v60=2, down-toward and down crouch with v60=0, up is a neutral jump, up-away is a forward jump with v60=3.
  - Vial, contact: away blocked LP and MP (s.PreBlock, s.BlockStun_High), down-away blocked 2LK (c.BlockStun_Low), away in the air blocked j.LP (j.BlockStun). Toward was hit by LP (260), down-toward by 2LK (293), and standing away by 2LK (293), as a low should.
  - After a blocked LP with away still held he went from s.BlockStun_High_Loop straight to WalkFwd with v60=1 on every record. Without the vial, back held gives s.PostBlock for 6 records and then WalkBack, also guarded throughout.
  - All five doses lasted 240 records, and v141 went back to 0. A control without the script (earlier version) showed that v141 = -1 alone changes nothing.
- Throwing a loaded vial needs the punch held. s.Shuriken f0 to f4 clear v173 when the button of the chosen strength is up, f5 doubles it if a vial is loaded, and the exit to s.Syringe needs v173 = 2. A tapped 236HP gave a plain shuriken with the vial still loaded (flag 25).
- With the earlier versions one dose ended after 155 records, during a 236LK tackle that hit Valentine. Not compared with stock.
- The worker exits with 0xC0000005 after the last record with and without the script.
- `tests/test_reverse_directions.py` runs the real input and condition routines, stock and patched. It needs the lupa and unicorn packages.
- Not covered: blocking with the vial on the other side in a match (facing both ways is in the offline test), other motions, supers, dashes, the air throw, higher doses, assists and online play.

### Robo-Fortune 2HK with three heads (offline, 2026-12-23, not yet played)

- Parsed: v106 is her free head slots, default 4. Head_Spawn f0 (child 2) takes one, Head_Destruct and the head attacks give it back. With three heads out the owner's v106 is 1, so a fourth head reads 0 in its hit frame f1. Only c.HK and c.HK_Until3Heads spawn heads, and the latter (H assist) stops at three.
- Reaction 22 leads to Hit_CeilingBounce in all 18 fighters. In stock only Dahlia's s.GunShot_H f12 p4/p5 and two Annie star hits write it. Dahlia adds launch 60, push -14, height minus 60 and air hint 0x0a991054.
- Head_Spawn f1 gets a second part on owner v106 <= 0 with the head's own hit plus those writes, unblocked only. Damage, hitstop and block are the head's own. No flag used. Dahlia's 0.8 damage factor for repeated buckshot in one combo is not copied. Checks in tests/test_robo_heads.py.

### Eliza Lady of Slaughter after a taunt (offline, 2026-12-23, not yet played)

- Parsed: s.Taunt f19 sets her flag 23. In stock only the routes into s.SekhVampireSuper_From_Eliza (Scarlet Ladies) read it, and that state clears it in f3. Sekhmet's own s.Sekhmet_Vampire_Grab does not need it. Eliza and Sekhmet are the same actor.
- Lady of Slaughter is s.SekhSuper_From_Eliza / s.Sek_SuperLunge_Start_As_Sek into Sek_SuperLunge. Its last hit is Sek_SuperLunge_End f11 (instant): reaction 2, v158 -38, v159 27. Sekhmet's j.HP is j.Sek_Cartouche_ForReal f9: reaction 8, v158 -38, v159 32 (air) and 34 (ground). The sideways speed is the same.
- f11 gets a second part on flag 23 and HP up (code 4, condition flag 4 cleared): the stock hit and scripts, then j.HP's v59, v93, v158, v159 and attacker flag 23 = 0, all unblocked only. Spawned effects and sounds stay with the first part, as in stock c.HP f13 of Black Dahlia. No new flag or variable. Checks in tests/test_eliza_slaughter.py.
- Freeze, 2026-12-23: the hit script sets only the victim's v52 (stock 25, 10 on block); she has no hitstop of her own. After the hit she spends 72 ticks in the pose (parsed), then falls and lands. The wallbounce version sets v52 to 45. Not played.

### Eliza EX summons (background replays, 2026-12-23, not yet played)

- Parsed: 236LK, MK and HK are s.ServantSummon_L, M and H. They spawn child 32 (chaise), 34 (Horace) and 35 (Albus) on tick 17, 19 and 18. Sekhmet's standing M, s.Sek_Stab_ForReal f2, takes 250 health on point and her standing H, s.Sek_Axe_ForReal f2, takes 500 (800 as an assist), never below 1. The first build charged 250, since 2026-12-23 21:45 UTC it is 500 at the owner's request.
- The startup frames are split into single ticks with the same total. Ticks 2 to 15 (2 to 11 until 2026-12-23 22:35 UTC, owner asked for 14) have a second part that wants any kick going down, on point, not yet paid. It takes the health, spawns one orb on each side and sets v174. Since 2026-12-23 22:25 UTC an orb is a normal one of Sekhmet's (child 65 through Blood_Init, Fly_Loop, Fly_Land, Ground_Loop, Ground_Expired), as the owner asked. The spawn script puts -12345 in v168, Blood_Init turns that into flag 12 of the orb (written for every orb, since objects are reused), gives it fixed speeds instead of random ones (10 out, 6 up) and a life (v99) of 66 ticks instead of 720, about 24 in the air and 0.6 s (43 ticks) from landing to expiry. Two tests on flag 12 in Blood_Ground_Loop keep her from collecting it or calling it back. Before that the orbs were Blood_FX_Trail objects moved by its tick parts, which kept the flying sprite on the ground (the two observations below about falling orbs are from those builds). The first build sent four plain trails, which the owner saw only as an effect on her body. The spawn scripts write flag 12 of the servant, which children 32, 34 and 35 do not use in stock. The tag in's Horace clears it, as objects are reused.
- LK: Summon_Chaise_Spawn f3 gets a second hit on flag 12, the chaise's fixed values with 1450 damage and the two hit scripts of Annie's s.MeteorRight f19 without her meter gain and 0.7 / 0.5 scaling.
- MK: HoraceDive_Spawn f1, the stock list that places him, also works out the stock landing spot (19 sideways and 38 down a tick, limited to x 100 to 3650, where the walls hold him) and with flag 12 starts him the same distance beyond it. It has to be there: the game multiplies a position change made in a script list by the facing that list leaves behind, and in f1 his facing is 1. In a list that also turned him he started on the wrong side when Eliza faced right. f4 gets a second part that turns him and his speed round. Invulnerability is v61 = 23 until he is gone.
- HK: AlbusGrab_Hit f8 is the only place that lowers the victim's v83 (to 0.55). With flag 12 the limit is the victim's own value. Checks in tests/test_eliza_summons.py.
- Runtime-observed in background replays against Beowulf (build/eliza-ex a, b, c, d; not played). Archive 9971146f3373 (c, d): in the corners EX Horace lands at x 3652 and 98, stock at 3651 and 100. Beowulf's c.HP knocks stock Horace out of the air (84 in front of him, y 517) and passes through EX Horace at 87 and the same height, on both facings. Archive f1a6988dfb2e, the same but for the wall limits (a, b): midscreen EX Horace lands 294 and 293 from Eliza, stock 290, from the far side. MK EX takes 1365 (1050 x 1.3) and scaling goes 1.0 to 0.8, stock 1105 and 0.66. HK EX leaves scaling at 1.0, stock 0.55. A second kick 1, 2 or 3 records after the first costs 250 each time. The blood spans 207 on either side. Archive e27069f9a6b8, same LK data (a-1223-old.txt): LK EX takes 1885 (1450 x 1.3) with scaling left at 1.0.
- Runtime-observed, falling orbs (build/eliza-ex e, f, lab archive fc7f9015b585 with probe scripts; the build without them is Eliza 46a0bc95d284 in archive 99397ae64686, not played): the same in MK EX on both facings and HK EX facing right. An orb appears at +7, 150 above Eliza and 40 to the side, peaks at 180 at +15, is down at 20 at +35 (28 records later) and 236 to the side, and lies still there. Size and opacity stay at 1 until the fade starts at +43 (36 records after it appears); it is gone by +51. That build held them for 36 ticks, 0.5 s at 72 ticks a second. Each EX costs 500.
- Runtime-observed with 43 ticks (build/eliza-ex e, now overwritten with this run, the 36 tick output is e-36ticks.txt; lab archive 8dc41d43851f with probe scripts, the build without them is Eliza 9d7f18e0e4ee in archive 6d972db65399, not played): the same path and landing in MK EX and HK EX facing right; the fade starts at +50 (43 records after the orb appears) and it is gone by +59.
- Runtime-observed, Sekhmet's own orbs (build/eliza-ex e, f; lab archive 6b82e8d5e552 with probe scripts, the build without them is Eliza 980869d60f60 in archive f0ef4ac0a3d6, not played): the same in MK EX on both facings and HK EX facing right. The orbs appear at +7 and go 279 to either side, land at +31 (24 records later), splash for 9, show Blood_Ground_Loop from +40, start to fade at +73 (66 records after they appear) and are gone after +80. State and opacity are read from the last orb only; the shared tick count shows that both live equally long. No collection and no health back, but she did not walk over an orb on the ground. The build before (8 out, 14 up, 43 ticks; Eliza 00a4b1cadfc4, archive a21a3a67a6eb, e-up14.txt and f-up14.txt) landed at +44 and expired at +50 during the splash, so the ground sprite never showed.

### Ms. Fortune Cat Scratch meter (confirmed in Training, 2026-12-23)

- Names: Cat Scratch swipes are s.Rekka1*, Rekka2* and Rekka3* (Fast, Slow, VerySlow for L, M, H), Cat Slide is RekkaSlide, El Gato out of Cat Scratch is RekkaAxeKick. v139 is not 0 when the third part is used on its own; those parts kept 2.5 and 5.
- Meter on use is a constant added to the team meter (k25:66) in frame 0. Meter on contact is the float at byte 12 of the hit payload (`float12`). Parsed: the current values equal the May 2024 notes exactly, 1 on use and 3.5 / 2.5 / 1.5 on contact, 2.5 for the two follow-ups. 100 is one bar. This also explains the 1.39 / 4.17 / 5.56 on light, medium and heavy normals.
- The 2021 file (SGBeta characters-foits-retail.gfs) has 2.5 on use and 5 on contact for all eleven. Every other constant team meter gain of hers, and the contact gain of every hit with chip damage, is the same in both files.
- Preset cat-scratch-meter sets those 22 values back: 11 on use, 11 on contact, all in place. Checks in tests/test_cat_scratch_meter.py.

### Annie free star cancel (background replays, 2026-12-23, not yet played)

- Parsed: every star cancel input (LP+LK, either order one tick apart, or the two macro buttons in Star Power) tests flag 25. Only the Star Power manager child raises it; s.StarCancel and j.StarCancel clear it, so Star Power gives one. v100 = 3 tells the manager it was a star cancel, which costs 0 Star Power.
- Header bit 8 of an instant frame ends a hit. s.F+HP is active 4 ticks (f18, f19) and ends on f20; the boxes still on f21's sprite do nothing. j.HK hits while falling (j.HK_Fall loops until she lands) and once more on landing (j.HK_Land f3, 3 ticks), which ends on f5.
- Frame skip, runtime-observed in 20 distinct recorded matches: the match runs 72 ticks a second for 60 shown, and on one tick in six a player's inputs change far less often than on the others (mostly 5 to 20 times less). The phase can differ between the two players of a match, so a script cannot know it. A one-tick window has no input frame about one time in six; two ticks in a row always have one, and usually two.
- Runtime-observed: transitions are tested at the start of a tick, before the frame moves on, and again after each instant frame of that tick. They are also tested during hitstop. A flag raised on an instant frame is therefore seen on that same tick, one raised on a timed frame on the next.
- Build: flag 41 (unused in stock) goes up on the last active tick and down after one recovery tick. Copies of the ten stock inputs test flag 41 and v52 == 0 in place of flag 25, sit in front of the stock ones and lead to s.StarCancel_Free / j.StarCancel_Free, which leave flag 25 and v100 alone.
- Runtime-observed, lab copy with 10 damage and free meter (build/annie-starcancel, results.txt): both moves cancel on the first and second tick after the hit ends and on no other tick, on whiff, on hit, with either button a tick early, and when the hit lands on the very last active tick (the 15 or 16 hitstop ticks stay closed). In Star Power the free cancel keeps flag 25; the stock cancel in startup still spends it. The first build raised the flag on the instant frame: three ticks, and the first one spent flag 25. Not covered: block, and opponents other than Beowulf. Checks in tests/test_annie_star.py.

### Peacock L Teleport tag attack (confirmed in Training)

- Parsed: stock TagIn_Normal_Anim still holds a teleport version of the attack, in parts that test for the TELEPORT tag, which that state does not have. With the tag it does 950 damage instead of 500, spends 6 ticks out of sight, skips the 12 tick pause before the swing and the tag-in voice, and stops being invulnerable when the hit ends. The bomb cancel has its own s.TeleportCancel_L, identical to s.Teleport_L, and stays the backwards teleport.
- Build: s.Teleport_L leads to a new state, s.Teleport_L_TagAttack, with the tag attack's frames, script and exits under the header of s.Teleport_L. The TELEPORT tag picks those parts, and the TELEPORT move id makes the infinite prevention count it as her teleport special, not as a tag-in. The hit has strength 0 like all her specials, which the game turns into a special's 20 undizzy because the move has an id. The first frame's turn towards the opponent and meter gain and the PBGCFlashOK tag come from Teleport_ForReal. Checks in tests/test_peacock_teleport.py.
- Runtime-observed in background replays against Beowulf (build/peacock-teleport results-a.txt, facing right, b, facing left, c, infinite prevention; archive b35a426ecc31, Peacock 2ba1f0c032ed):
  - She stays in place on both facings, apart from the usual pushback with the opponent in the corner. It lasts 65 ticks on whiff. 950 damage, 1425 as a counter hit. She is invincible until the hit ends (through tick 22 on whiff, 42 or 43 on hit and 34 on block, hitstop included).
  - Bomb, then 214LK 30 records later: the backwards teleport. At 60 records, after the bomb had recovered: the attack. M and H still go through Teleport_ForReal.
  - Each hit adds 20 undizzy from combo stage 3 on, and none in the combo's first chain (stage 2).
  - Infinite prevention triggers when a stage 5 chain starts with 214LK and one was already used in the combo. It does not when the stage 5 chain starts with 2LK and 214LK comes later in it, nor when the combo's first 214LK follows a sweep at stage 3.
- The live combo stage is the attacker's actor+0x354 (int), and v22 of the victim is the infinite flag: it goes to 1 on the hit that triggers it. v136 is not the live stage. It stayed 0 on both fighters in all three runs while +0x354 went through 2, 3 and 5. A script can write v136 to raise the stage (see Big Band's L A Train above).
- Not covered: a hit late in the active ticks (17 to 22, parsed), opponents other than Beowulf, assists. No patch note for the old Endless Beta change was found.

Peacock L Teleport follow-up (d29ecbfa9330, Peacock 69207e1130bf). Staged only. Teleport_ForReal frames 0-18 plus c.WK frame 3 / j.WK frame 4 flag 21 write at entry, then TELEPORT branch of TagIn_Normal_Anim. Seven tests passed. Earlier replay timing no longer applies.

Peacock L Teleport d29ecbfa9330 confirmed except for requested Avery delay. bb8d8c5b1554 moves flag 21 to attack setup after all 19 entry frames. Seven tests passed. Owner confirmed in Training that Avery disappears at the right time. Complete.

### Annie Star Bar (separate from the package; tested in Training 2026-12-26, packaged as StarBar.zip)

- Build: `annie_star_bar.py`, preset `star-bar`, profile `profiles/annie-star-bar`, display `mod/star_bar.lua`. v106 (unused in stock) runs 0 to 1000. A new child, STAR_BAR_Manager, is spawned once and adds what the team meter went up by, times 4, plus forward movement. Star cancel inputs ask for v106 where they asked for flag 25: 1000 out of Destruction Pillar and Meteor Strike, 500 elsewhere. The cancel states take it away. Star Power sets v106 to 1000. The free star cancels stay free.
- Parsed: Star Power needs three meter bars and v99 == 0. Every Star Cancel state is entered from an attack, so the previous state's tag tells which price applies.
- Runtime-observed (annie.foit 703750dc6d5e, archive 27ee9714d29b): the bar starts at 0 on both sides. A chain on hit gives 60.7 for 14.5 meter, blocking gives 8.33 for 2.08 meter, being hit gives nothing, 60 ticks of walking forward give 5.4. A star cancel out of s.HP took 500 and no meter. Presses below 500, and Destruction Pillar presses below 1000, did nothing.
- Runtime-observed (lab copy that starts with five meter bars, d637943dbf66): Star Power took 300 meter and filled the bar. The Destruction Pillar cancel right after took 1000. The game itself cuts meter gain to two thirds during Star Power, so the bar's gain follows.
- The manager's stock hold lasts 999 ticks and then starts over, which drops one tick of gain. Raised to 9999 (annie.foit 11896d96a8d6, archive a4a7cbb55e26). Lab copies that give meter in the manager's first frame therefore gave it again every 999 ticks in the older build.
- Display: the unrolled setup of Umbrella's hunger bars in the exe is rewritten as a loop, and the freed space creates P1_Star_Bar / P2_Star_Bar with stock textures and one colour. No game file changes. Offline checks in tests/test_star_bar_display.py, script checks in tests/test_annie_star_bar.py.
- Training sets a fighter's meter in one instruction (0x58B2B7, once nobody is in a combo or hitstun). The bar took that as a gain, which the owner saw on tech. star_bar.lua now notes the change in v107 (v104 since round 2) for Annie and the manager takes it out. annie.foit 0d638de88a1e, archive c3577b7f399c. The owner called it ready 2026-12-26; no explicit word on the refill.
- Runtime-observed in the background with that build (lab copy with at least three meter bars, c2d832211f40): star cancels out of c.HP and j.HP took 500, out of Destruction Pillar and Meteor Strike 1000, and Destruction Pillar did not cancel at 514.
- Package: build/starbar-package/package.py, star-bar on stock Annie only (sha256 db093e7ef388). It rebuilds exactly from the zip. The zip itself has not been played. SkugMoves and StarBar cannot both change Annie.
- Round 2, 2026-12-27: the owner reported throws filling the bar. v107 is FAKESPARK (hit spark number), which her throws and other moves set, so it was counted as meter; the test meant to catch this looked for the wrong bytes. The refill note is now in v104 (LIGHTX), which stock Annie does not use on herself. Runtime-observed with the same replay: a ground throw gave 910 before (c3577b7f399c) and 22 after (822739a95256, annie.foit cf2992f47066) for 5 meter; the air throw gives 61 for 14. Package StarBar-v2.zip (9ebbeb9cdd65). The Training refill with v104 is offline-tested only.
- Not covered: a second round, rematch, online, gain at five meter bars.

### Black Dahlia assist C4 (separate from the package; build/AssistC4.zip)

- Build: `dahlia_c4.py`, preset `assist-c4-damage`, profile `profiles/dahlia-assist-c4`. blackdahlia.foit from stock a91af68c3045, archive 99fa8177a04f, test copy runtime/skug-dahlia-c4.
- Parsed: bytes 2 to 5 of a hit are a float, the lowest damage scale for that hit, read at exe 0x49DD80. On the bomb, flag 11 means stuck (Bomb_Stuck sets it, Bomb_Detach_From_Target clears it) and flag 12 means stuck to Dahlia's own team. The damaging hit is on the instant frame 21 of Bomb_Explode. Part 1 of that frame tests flag 12 and is empty in stock; it now holds a copy of the hit with the floor at 1.0.
- Runtime-observed in background replays against Big Band, Beowulf as the assist (build/dahlia-c4, replay ownF, lab archives 2a63c3eddfab stock and 90eaa14a7aa5 patched). C4 on the assist, flag 12 = 1 at the explosion, combo scale 0.300: 2275 damage patched, 1024 stock. The scale stays 0.300 after it and the next hit in the combo does 166 on both. The assist loses 4607 life to the blast on both.
- C4 thrown at the opponent, same 0.300 scale (replay opp, lab archives 9689f44a65a5 stock and 2e4158b4f0c6 patched): 1024 on both.
- The stock explosion's 1024 is 45% of 2275 at a scale of 0.300, so its floor there is 0.45, not the usual 20%. That all supers share this floor is an inference.
- The lab copies forced the conditions: Dahlia's s.LP, s.MP and s.HP cap the scale at 0.3 and, for ownF, set 120 hitstun and no knockback. She also gets free meter. The test copy and the zip have none of this.
- The explosion reaches about 216 to each side of the bomb, so the assist has to be near the opponent. An assist that slides back (Beowulf's DashBack, index 0) ended 667 away and the blast missed.
- Not covered: the owner has not played it, and the test copy and the zip have not been launched. Other assists and opponents, blocking, a real long combo, online.

### Ms. Fortune j.LK rework (offline, 2026-12-27, not yet played)

- Parsed: j.LK is j.WK. Against the 2021 file the current one has 4 more recovery ticks (frame 11, sprite 338), a third hit part that makes it a mid while YVEL > 0, other attack boxes on sprite 338, and 4 instead of 0 in the last fixed hit byte (offset 28). Start up (8 ticks) and active (2 ticks) are the same. The part for flag 33 (mid after a double jump) is older. Sprites 335 to 341 are used by no other root state.
- Offset 28 is 4 on no other hit of hers and 0 on all hits of the 2021 file. That it is the "no longer hits cross-up" switch is inferred from the May 2024 notes.
- The larger hurtbox on sprites 337 to 340 is not from May 2024: skullheart 11753 lists it for the 2021/2022 patch. It stays.
- Preset jlk-rework: frame 4 lasts 3 ticks instead of 2 (hit on tick 10 instead of 9), frame 11 and the third hit part are gone, offset 28 is 0, and the two active ticks show copies of sprite 338 with the 2021 boxes, the first without the three on the foot (reach 233, then 295). Checks in tests/test_fortune_jlk.py.
- The patch file was run through the v14 mod script in Lua 5.4 with stock characters: on, the character is byte-identical to a direct build (crc 82ddd0b6); off gives the v14 one (831a5b55).
- Owner, 2026-12-27 23:29 UTC: the large 2021 box under the leg (-93 to -9, 78 to 201) goes, on both active ticks. The other ten stay. At 23:33 UTC the owner also moved the three shin boxes (-125 to -89, -95 to -42, -93 to -37) to the second active tick: reach 178, then 295. With it on, the crc is now 48f4fc50.

### Fukua optional buffs (background replays, 2026-12-28, not yet played)

- Nine presets in presets/fukua, in the final v14, off by default. Checks in tests/test_fukua_buffs.py. Replays: build/fukua-buffs (lab.py, results.txt, results-mshadow.txt), Fukua against Beowulf, stock next to all nine plus the accepted Fukua changes.
- Runtime-observed, stock then buffed: dash top speed 15.5, 17.54. L Drill on block -3, +3. 5HP blockstun ends 4 ticks later. H Shadow hits on tick 41, 35. First shadow scales 0.70 (M 0.75), 0.80. Air throw victim slides, floor bounces (first version). 236KK is invulnerable from its 5th tick, its 1st. L Shadow victim techs in the air on tick 78, lands face down and can ground tech from tick 101.
- Air throw, 2026-12-28: the owner asked for less speed and knockback, like Squigly's air throw. The release now writes her values (reaction 3, 5 across, 40 down). Runtime-observed next to Squigly's on Beowulf (build/fukua-buffs/lab_airthrow.py, results-airthrow.txt): same path from release to rest, bounce top 110, 130 travelled; with the first version it was 694 and 927 (all/actors.bin), where the victim stopped with speed left, probably at the wall. Not yet played.
- Air throw, second change 2026-12-28: the owner wants it to lead to a full combo, otherwise a low bounce. Runtime-observed on Beowulf (build/fukua-buffs/lab_convert.py, convert1.txt, c2.txt, c3.txt; ticks from the release): with Squigly's values he techs at 32 and Fukua lands at 46, and none of 18 follow-ups midscreen or 19 in the corner comboed. The release now writes reaction 20 (Floorbounce_Land halves the landing speed), 1 across and 10 up: he lands at 29, bounces to 183 (floor 64), lands again at 62 after 59 travelled, and never enters an OTG state before the pickup. 5LP 5MP 5HP jump j.LP j.MK connected midscreen (first hit at 60), 2MP 5HP jump j.LP j.MK j.HP in the corner (at 59). Not covered: leeway, longer routes, other opponents. Not yet played.
- Air throw, third change 2026-12-28: the owner asked for a faster drop. The release keeps the stock 25 down (it was 10 up), and j.ThrowRecovery is 7 ticks instead of 20, because the opponent is also back on the floor sooner. Runtime-observed on Beowulf (results-fastdrop.txt; ticks from the release): he lands at 12 (was 29), bounces about 160 above the floor (was 120), is on the floor again at 50 (was 62); she lands at 33 (was 46). 5LP 5MP 5HP jump j.LP j.MK connected midscreen and in the corner, 2MP 5HP jump j.LP j.MK j.HP in the corner. Not covered: leeway, 2MP route midscreen, other opponents. Not yet played.
- M Shadow, opponent standing still: from Fukua the farthest hit is 996 stock and between 1130 and 1153 buffed. The gain of 134 to 158 fits 1.20 times the shadow's own run (about 593 stock, parsed); the total reach grows 13 to 16%, because the shadow starts ahead of her and the grab has its own reach.
- H Shadow: "30 to 24" was read as six frames off. The files give 33 to 27 point blank.
- Not covered: other opponents, assists, the air throw in the corner, M Shadow in hitstun, 236KK against a real attack, online.

### Launch options in the patch window (final v14, 2026-12-28)

- Parsed: the game reads its options in 0x51ac70 (absolute, base 0x400000) from the string that wWinMain (0x69d540) makes out of its command line with 0x513b30. The same string also fills a list of options looked up by name (0x5d39a0): -inputResetButtonActive, -disablehueshift, -disablerainbowdouble, -IncludeAllControllers, -newSteamP2P. So a longer string reaches every option.
- `-noframelimit` and `-enablecloudsaves` are compared and then ignored. `-showping` and `-autoframeskip` only repeat the default. `-sc` is a percentage, clamped to 70 to 100. `-disablehueshift` and `-disablerainbowdouble` set the same byte. `-debugkeys` is only looked at in training mode and replays.
- The first build (d72510af, labelled v15) did not work: it changed the game from the script's init through CCLib, and there the loader has no base address or process handle yet (it fills them in the thread that later runs launch). Runtime-observed: the owner's 2026-12-28 00:59 UTC launch logged "not used, the game could not be read". The offline test had handed the script a base address, so it missed this.
- Final v14: init loads GameStart.dll with package.loadlib. It sends the call at 0x517c4a, the only one to the parser, through its own code, which appends the text (game function 0x452520), fills the list looked up by name again (0x5d39a0) and brings the window (0xc5ea1c) to the front. The game has its window by then. -log is looked at before the window opens as well, but the parser also handles it.
- Runtime-observed under Wine, 2026-12-28: the real executable with the package's own loader (04ef75c8), Steam replaced by empty functions, the loader loaded when the game opens its window. -debugkeys and -enablereplays from the file and -fw from the command line all set their flags, log.txt got both lines, and the launch hooks ran after it ("Debug keys: on (already)"). The game stops later there because its data files are missing. That Windows loads the loader at the same moment is inferred from its CoreUICreate hook; if it were later, log.txt says the options had already been read.
- tests/test_launch_options.py runs the built GameStart.dll and the game's parser on the changed image, at another base address.
- Meanings come from the code, the Steam guide 587534429 and the biligame wiki page on launch options. "Not tried" in the window marks the ones neither explains.
- Debug keys, 2026-12-28 00:37 and 00:59 UTC launches: TestRunnerKeys.log said on, the owner saw no effect. Ruled out: the overlay in the package's loader (it only holds back keys while its own window is open, as in the source) and anything in the game clearing the byte. The 01:17 UTC launch, with the window brought to the front, worked: "Game window: in front", then speed step 2 and 0 in Training. So missing keyboard focus after the patch window is the likely cause, not proven. mod/test_runner_keys.lua now logs once a second, on change: the flag, whether the game window has the keyboard, the mode, and the speed step.

### Every change as a patch file (final v14, 2026-12-28)

- SKUGPTC4 files: checksum, description, then per character the combinations of base changes and the edits for each. A combination is stored in the file of its last change as a delta against the one without it, so a deleted file takes out its change and every combination that stands on it, nothing else.
- Size, measured on the package: the same data took 2.9 MB in the .pack and .patch files before and takes about 0.3 MB now. Places are stored relative to the one before, which makes the edits for different combinations nearly equal, and repeats at any distance are stored once. The zip alone finds repeats only within 32 KB. Two thirds of the rest of the zip is SkullLoader's CoreMessaging.dll.
- Runtime-observed under Wine: defaults and seven random selections give the same 18 fighters as the build before (a5807da5), Fukua's new air throw aside; that one with all of Fukua's patches equals a real build. An update over the build before keeps settings and fighters. Launch time is about the same (3.6 to 4.1 seconds both).
- The sound file of Big Band's super uses the same delta format now (SKUGSND3); export_mod.py converts the one of an earlier package.

### Closing the patch window (v15, 2026-12-28)

- Runtime-observed under Wine with the real SkullGirls.exe and the shipped loader: closing the window with X or Esc ends the process with exit code 0 and leaves characters-foits.gfs unchanged; Play right after that applies the patches as before; a window that is killed from outside lets the game start with the saved choice. The loader writes saves_CC.json only after every mod's init, so after a closed first launch it calls install once more, which does nothing here.
- Not launched on Windows yet.

### Peacock May 2024 reverts (offline, 2026-12-29, not yet played)

- Sources: the final notes (skullheart 12003) for what is a nerf, the beta notes on Steam (April 2024) to leave out what was only in the beta. Values come from the 2021 Peacock in SGBeta, compared state by state with stock. That file already has the opponent's teleport and Lenny recovery changes of the 2021/2022 patches, so those are not May 2024.
- 17 presets in presets/peacock, package library/peacock-2024-reverts, all off by default. Checks in tests/test_peacock_reverts.py.
- Parsed, not observed: the falling item disappears because of `owner has tag 'Hitstun' and owner.FLAG14 != 0`; George's early fuse uses the same flag, or THROWN, with FLAG24 == 0. The presets keep these parts and make the test `< 0`, which a flag cannot meet. The early fuse also forces 50% scaling, which no notes list.
- Parsed: Lenny's hit writes the name bf36596b to variable 91, which the Hit states read as "no counter hit bonus".
- Parsed: Lonesome Lenny still has the old quick path to the flash (SLOT1 = 1, used after a successful M BANG!). The preset takes it always, except in a DHC: flash on tick 4 instead of 12, Lenny appears on tick 76 either way.
- Not in the character file: Lenny not hitting assists that recovered in the air is a check in the executable (0x49F67A, on the name Lenny). No patch file can undo it.
- lenny-push cannot be on together with goodfellows. The released goodfellows.patch replaces most of Lenny's states in misaligned blocks, so an edit in Hit_Front or Hit_Back lands in the wrong place, even between the blocks. A full release, which builds both anew, could combine them if the speed is raised by an inserted line instead of the constant.
- Left out: Lenny's red blinking before the blast (a warning, not clearly a nerf) and the new intro.
