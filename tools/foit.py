#!/usr/bin/env python3
"""Read and edit Skullgirls 2nd Encore fighter files (.foit). Python 3.9+, nothing to install.

  python foit.py list   GAME.gfs
  python foit.py find   GAME.gfs FIGHTER TEXT           states and child objects whose name contains TEXT
  python foit.py show   GAME.gfs FIGHTER PATH           one state in readable form
  python foit.py values GAME.gfs FIGHTER PATH           every editable value of that state, with its full path
  python foit.py hits   GAME.gfs FIGHTER [TEXT]         one line per hit
  python foit.py vars   GAME.gfs FIGHTER                starting values of the variables
  python foit.py set    GAME.gfs FIGHTER OUT.gfs EDIT [EDIT ...]
  python foit.py apply  GAME.gfs EDITS.json OUT.gfs     several fighters and edits from one file
  python foit.py diff   OLD.gfs NEW.gfs                 every value that differs

For SkugMoves .patch output from source, see tools/export_patch.py --help.

PATH is a state name, or #N/state for child object N:   s.Jab     #32/ShotSetupStraight
EDIT is PATH/value=old:new                              s.Jab/f7/p0/hit/damage=300:350
The old value must match the file, otherwise nothing is written. GAME.gfs is only
ever read. OUT.gfs must not exist yet.

EDITS.json:  [{"fighter": "filia", "at": "s.Jab/f7/p0/hit/damage", "old": 300, "new": 350}]

Only values that already exist are replaced, so the file never changes size.
Written for game version 3.7.20. See the guide for what the values mean.
"""

import json
import math
import os
import struct
import sys

VARS = """FRAMESINSTATE NUMHITS NUMBLOCKS NUMTOUCHES HITTYPE ONGROUND GOTHIT BLOCKED ENEMYATTACKING THROWING
THROWN MYCOMBOCOUNT THEIRCOMBOCOUNT TOUCHSCREENLR TOUCHSCREENUD CAMEDGEL CAMEDGER CAMEDGEU CAMEDGED WALLSTOPDELTA
ENEMYAHEAD LastHitCannotKill INFINITEFOUND FACINGTOENEMY FACINGTOATTACKER PLAYERNUM TEAMPOS ISPOINT ASSISTOK
ASSISTCALLXOFFSET ROUNDOVER POINTX POINTY POINTFACING POINTASSISTLOCK SPUN UNDIZZYFALLOFFTIMER DEBUG1 TOTALSTUN
STATENUM PREVSTATENUM PREVVISIBLESTATENUM ARMORCANCELTIME DISALLOWTAGS HIGHLOWUNBLKTIMER TETHERPT PALFXSELF2RATE
MYNAME POINTNAME PREVPOINTNAME ENEMYNAME ATTACKERNAME HITPAUSE HITSTUN WEIGHT FRICTION FACINGDIR TETHEREDTO SKIPPED
PHYSICSTYPE BLOCKTYPE INVINCIBLE SPRITESTATE CAMSHAKE LIFEBAR REDLIFE SUPERBAR EXTRADAMAGE DAMAGEMULT ASSISTDMGMOD
WASCH SUPERFLASH SUPERSHADOWS PALFXSELF PALFXSELFTIME PALFXSELF2 PALFXSELF2TIME PALFXHIT PALFXHITTIME PALFXSTATUS
FX32 FX32FRAME FX32BLEND DAMAGESCALE DAMAGE v85 CHIPDAMAGE STUNDAMAGE BASESTUN METERGAIN NOCOUNTERS AIRHINT
BASEMETERGAIN ANIMHINT WASHITBYASSIST PUSHBACKTIME PUSHBACK PUSHBACKDELTA PUSHBACKALWAYS LIGHTR LIGHTG LIGHTB LIGHTI
LIGHTRAD LIGHTX LIGHTY LIGHTZ FAKESPARK FAKESPARKX FAKESPARKY FAKESPARKSOUND THROW THROWX THROWY THROWPT THROWADDHITS
THROWADDDMG THROWCAMXPCT THROWCAMYPCT THROWFATAL THROWFINALIZE BEAMSTRETCH ARTROTATION ARMORHITS JUMPSLEFT DASHESLEFT
NORMALJUMP CHAINLV AIRDASHLOCKOUT THROWTECHTIME THROWUNBLKFIXTIMER COMBOSTARTEDATMAXUNDIZZY COUNTERHIT CANCELOK DHCNUM
DOPOSE IPSSTAGE DHCINFOTIMER PBGCTIMER USEALTFRAMES HOLDTIMER INPUTLAG EXTRAGRDOFFSET INTERACT ISPROJECTILE
ISBIGCHARACTER MODIFIERMOTIONAGE TAGTO TAGINFO ASSISTLOCKNOW ASSISTREADY PLAYASSISTMOTION SOUNDSLOT PALETTEOPTIONSET
LINECOLORR LINECOLORG LINECOLORB LINECOLORMIX XVEL YVEL XPOS YPOS SOLIDFLOOR SOLIDWALLS XSCALE YSCALE ALPHA MAXREPEATS
SLOT0 SLOT1 SLOT2 SLOT3 SLOT4 SLOT5 SLOT6 SLOT7 SLOT8""".split()
FIRST_WRITABLE = 37     # the game ignores script writes to lower variables

WHO = {0: "", 8: "owner.", 16: "enemy.", 24: "point.", 64: "victim.", 72: "owner.victim.", 128: "attacker.", 144: "parent."}

# opcode: text with {a} {b} {d}; "a op b, store in d"
OPS = {1: "{d} = {a}", 2: "{d} = {a} + {b}", 3: "{d} = {a} - {b}", 4: "{d} = {a} * {b}", 5: "{d} = {a} / {b}",
       6: "{d} = abs({a})", 7: "{d} = int({a})", 8: "{d} = start value of {a}", 9: "{d} = sin({a} deg)",
       10: "{d} = cos({a} deg)", 11: "{d} = max({a}, {b})", 12: "{d} = min({a}, {b})", 13: "{d} = atan2({b}, {a}) deg",
       14: "if {b} != 0: {d} = {a}", 15: "if {b} == 0: {d} = {a}", 25: "{d} = x of victim's point {a}",
       26: "{d} = y of victim's point {a}", 27: "{d} = palette colour {a}, channel {b}", 28: "{d} = {a} | {b}",
       29: "{d} = {a} & {b}", 30: "{d} = {a} % {b}", 31: "{d} = sqrt({a})", 34: "{d} = {a} ** {b}",
       35: "{d} = ({a} == {b})", 36: "{d} = ({a} != {b})", 37: "{d} = ({a} < {b})", 38: "{d} = {a} has tag {b}",
       39: "{d} = {a} lacks tag {b}", 40: "{d} = x of {a} point {b}", 41: "{d} = y of {a} point {b}",
       42: "{d} = {a} has last-hit slot ops", 43: "{d} = clear last-hit slot ops of {a}",
       44: "{d} = raw x of {a} point {b}", 45: "{d} = raw y of {a} point {b}", 46: "{d} = assist active ({a})",
       47: "{d} = any assist of {a} has tag {b}", 48: "{d} = characters on team of {a}",
       49: "{d} = palette cycle {b} of {a}", 50: "{d} = palette index of {a} is {b}", 51: "{d} = stage is {b}",
       52: "{d} = blind help on", 53: "{d} = last life bar of {a}", 54: "{d} = voice index of {a} is {b}",
       115: "{d} = lerp({a}, {b}, {d})", 116: "{d} = invlerp({a}, {b}, {d})", 117: "{d} = acos({a}) deg",
       118: "{d} = add tag {b} to {a}", 119: "{d} = remove tag {b} from {a}"}
for _n in range(10):
    OPS[55 + _n] = "{d} = digit %d of {a}" % _n
# comparisons test "a op d"
TESTS = {16: "{a} < {d}", 17: "{a} > {d}", 18: "{a} == {d}", 19: "{a} >= {d}", 20: "{a} <= {d}", 21: "{a} != {d}",
         22: "{a} is {d}", 23: "{a} is not {d}", 24: "always", 32: "{a} has tag {d}", 33: "{a} lacks tag {d}",
         42: "{a} has last-hit slot ops", 50: "palette index of {a} is {d}", 51: "stage is {d}", 52: "blind help on",
         53: "last life bar of {a}", 54: "voice index of {a} is {d}"}
for _n in range(10):
    TESTS.update({65 + _n: "digit %d of {a} == {d}" % _n, 75 + _n: "digit %d of {a} < {d}" % _n,
                  85 + _n: "digit %d of {a} > {d}" % _n, 95 + _n: "digit %d of {a} <= {d}" % _n,
                  105 + _n: "digit %d of {a} >= {d}" % _n})

BUTTONS = "LP MP HP LK MK HK anyK anyP KK PP b10 b11 b12 b13 b14".split()
BUTTON_CODES = {0: "pressed", 1: "released", 2: "pressed/released", 3: "held", 4: "up", 5: "not pressed",
                6: "not released", 7: "no edge", 8: "not held", 9: "not up"}
DIRECTIONS = {0: "fwd", 1: "down-fwd", 2: "down", 3: "down-back", 4: "back", 5: "up-back", 6: "up", 7: "up-fwd",
              8: "neutral", 9: "any", 10: "any"}

# hit payload: name -> (offset, struct format)
HIT = {"hitstun": (0, "<H"), "minscale": (2, "<f"), "height": (6, "<B"), "damage": (7, "<H"), "chip": (9, "<H"),
       "strength": (11, "<B"), "meter": (12, "<f"), "hitstop": (16, "<H"), "effect": (18, "<B"), "impact": (19, "<I"),
       "airhit": (23, "<B"), "airblock": (24, "<B"), "gndhit": (25, "<B"), "gndblock": (26, "<B")}
# What each script of a hit is for: two run on the defender (in the air, on the ground), two are lists of tests.
SLOTS = ("air", "gnd", "hits_if", "fx_if")
SLOT_NOTES = ("script when the defender is in the air (plain names are the defender's)",
              "script when the defender is on the ground (plain names are the defender's)",
              "only connects if the defender passes these tests", "the effect object only appears if these tests pass")
# The files store names as numbers. These are the names recovered so far; the rest print as hexadecimal.
NAMES = """
A5 AAIR ACLOSE ACOUNTER AGBlockSparkOk AGROUND AIR AIRBORNE AIRDASHEFFECT AIRDROP AIRLASER AIRSUPERFIREBALL AIRTHROW
AIRTHROWSUCCESS ALLBLACK ALPHABLADE ALWAYS_HP_IDLE AMID AMMOSPARK ANCHOR AOVERHEAD ARM ARMOR ARMORBREAK ARMSKIP
ASSISTTAUNT ATRAIN ATTACKNORMAL AXE AXEKICK Action AirDash AlphaCounter AlwaysApplyUndizzy AlwaysShowSuperEffects
Annie AntiAirGrab Appear ArgusBigLaser ArgusLilLaser AssistCalled AssistMarkerWhenVulnerable AssistMarker_Off
AssistMarker_On AssistOnly Assist_Called_Landing Attached Attack Autograph B BACKBOOM BACKDUST BACKFLAME
BACKGROUNDFADE BANG BANGBULLET BANGSWORD BARRELEXPLODE BARRELKICK BBX BEAM BEAM_EXPIRE BEATDOWN BEHIND BELLRING BG
BIGBUBBLE BIGGLITTER BIRDDIVE BITEGRAB BITEHITGRAB BLACKDAHLIA_BUNNY_GIRL_BRIGADIER BLACKPOL BLINK BLINKFINAL
BLOCKING BLOODDP BLOODFIRST BLOODSECOND BLOODSPLASH BLOODSPRAY BLOODTRAIL BOBBLINBUBBLE BOLTA BOLTB BOLTC BOLTD BOMB
BOMBAIRBORNE BOMBSUMMON BOMB_DETONATE BONEA BONEB BONEC BOWL BRASSKNUCKLES BUBBLE BUBBLEJUMP BUBBLE_START BUCK
BULLDOG BULLDOGAIR BULLDOGGROUND BULLET BUNNY BUNNYSHOTGUN BUNNY_ATTACK BUNNY_DIE BUNNY_JUMP BUNNY_KNIFE
BUNNY_PISTOL BUNNY_SHOTGUN BURSTA BURSTB BURSTC BURST_ONLY_TECHABLE Back Backward Barrel Barrel_Explode
Barrel_Rolling Beam_Hit Beam_Start BellRing_Recovery Beowulf BigBand Bite BiteDust BiteGrab_Success_Retract_Loop
BiteHitgrab_Recovery BiteHitgrab_Success BlackDahlia Blast Blockstun Blood BloodMan_H BloodMan_L BloodMan_M
Bomb_Explode Bomb_Land Boom BossMarie Bounce BrassKnuckles_Loop BrassKnuckles_Punch Buckshot Bunnies Burst
Burst_Fall CAMERA CAP CAPPIECE CARTOUCHE CHAIR CHAIRCALLRECOVERY CHAIRFRAME CHAIRFRONT CHAIRRECALL CHAIRTOSS
CHANGE_DIR CHOPPERPOSE COMMANDJUMP COMP COUNTER COUNTERHIT COUNTERPOISON COUNTERSUCCESS COUNTERSUPER COUNTER_ATTACK
COUNTER_H COUNTER_L COUNTER_M COUNTER_START COUNTER_SUCCESS COVER CRIMSONHUNTING CROUCH01 CROUCH02 CROUCH03 CROUCH10
CROUCHIDLE CROUCH_BLOCKSTUN CROUCH_MK_SPLASH CRUMPLE CUTIEBUBBLE CUTIE_DESTROY CYMBALS CYMBALSH CYMBALSL CYMBALSM
CamControl CameraIgnore Camera_Flash CantHit CapYPosForCamera Catch CeilingBounce_Fly_Return Cerebella Chomp CloneH
CloneL CloneM CmdThrowSuccess ConsiderThrowVictimFarForward Cossack_Chair Counter_GotHit_ForReal Counter_Recovery
CrescentCut Crouch Crouching D DAHLIABOMB DAHLIAFLAME DAHLIAFREEZE DAHLIASMOKE DASH DASHBACKWARD DASHFORWARD
DASHJUMP DASHSTART DB DEATHSJRUN DEBRIS DEBRISEXPLODE DESTROYDOILY DESTROYTHRUSTER DETONATE DF DHC_Leap_Loop
DIOSCALPELS DIPPER DIPPERSTARS DIPPERTRAIL DISAPPEARONHIT DISAPPEARVFX DIVEKICK DIVEKICK_LAND DIZZY DIZZYSTAR
DIZZYSTARS DJCANCEL DOGBITE DOILY DOILYTOSS DOILY_SETUP DOUBLEBARREL DOUBLEJUMP DOUBLEJUMPING DOWN1 DOWN2 DOWN3
DOWNBACK DOWNFRONT DP.HP DP.MP DP.WP DP8 DRILLKICK DROP DUSTSPAWN DUST_BACK DUST_FRONT DahliaIceShotIPSException
DahliaRemoteBomb DahliaRemoteBombThrown DaisyPusher_Hit DashBack DashBack_End DashBack_Loop DashFwd DashFwd_End
DashFwd_Loop Dead Death Destroy Destroy_Interrupted DestructionPillar DetMode_Explosion Detonate_Detonate
Detonate_Loop Detonate_Start Dizzy_End Dizzy_Loop Dizzy_Start Doily_Disappear Doily_Disappear_Float Doily_Float
Doily_Float_Loop Doily_Land Double DoubleJump_Start Down_Revive_OK DownsMeterDrainOK DragonStance Drill Dust
DustCyclone_Right_Back DustCyclone_Right_Front DustSpecial_Back DustSpecial_Front EARLY EARLYEND EBREAK ELIZABLOOD
ELIZACHAIR EMPOWER EMPOWERED EMPOWER_START ENDARM EXPLOSION_SMOKE EYE1 EYE2 EYE3 EYE4 EYE5 EYE6 EYEL EYESPLASH
EgretCall EgretCharge EgretDive Eliza Empower_Success End EnemyModifiersOKDuringHitpause EnemySuperPain EvilEye Exit
Expire Explosion EyeBlur EyeBurst EyeSpark Eyes F FALLING FENRIR FIRESHOT FIRE_CHUNK FIRSTHIT FISHERMANSLAM FIST
FLAME FLAMEBALL FLAMEEND FLAMELOOP FLASH FLASH_FRONT FLASH_START FLATLINE FLIGHT FLOATUPDOWN FLOORBOUNCE_IMPACT
FLYFROMTAUNT FOCUSENEMY FOCUSMARIE FOOTLEFT FOOTPEDAL FOOTRIGHT FORCECOUNTERHIT FORCEIDLE FREEZEHUNGER
FREEZE_HITSTUN FREEZE_HITSTUN_END FREEZE_HITSTUN_LOOP FREEZE_MAIN FROGSPLASH FROMCHP FROMCOMMANDJUMP FROMEXPLOSION
FROMFIRELOOP FROMFLY FROMRELOAD FROMSLIDE FROMSMOKEEFFECT FRONTBOOM FRONTDUST FRONTPILLAR
FX32BlendSetsBeamStretchStartPixel FX_Air_Field FX_Ammo_Buck FX_Ammo_Fire FX_Ammo_Ice FX_Ammo_Lightning FX_Ammo_Rail
FX_Ammo_Standard FX_Aura FX_Blast_Spark FX_Boom_Back FX_Boom_Front FX_BurnImpact FX_Burst_Halo FX_Charge
FX_ChargeRepeat FX_ChargeRepeatBehind FX_Chunk_Branch FX_Cinder FX_DAHLIA FX_Dizzy_Star_Anchor FX_DustPlume FX_End
FX_Eyeflash FX_Feather FX_FistExplosion FX_Flame_Branch FX_Flare_Branch FX_Halo FX_Halo2 FX_HandFlick FX_KnifeSlash
FX_MusicNote1 FX_MusicNote2 FX_Muzzle FX_PARTICLE FX_PistolCasing FX_PistolFlash FX_Rebound FX_SHELL FX_SMOKE
FX_SPIKE FX_Shockwave FX_Smoke_Branch FX_Spark FX_Sparkle FX_Sparks FX_Stab FX_Stabglow FX_TRAIL
FX_Teleport_Lockout_Helper FX_Wave Face Filia FinalExplode Fire Fire_BigWindy Fire_Cinder Fire_Club Fire_Comma
Fire_Diamond Fire_Flare Fire_Impulse_Directional Fire_Impulse_Omni Fire_Impulse_Oval Fire_Loop Fire_Loop_Temp
Fire_Sparkler Fire_Twist Fire_Viper Fire_Windy Fireball Fist_End Fist_Land Fist_Loop Fist_Start Fist_Wait
Floorbounce_Fly Fly FootSparkL FootSparkR ForceComboStageOne ForceJojosDeathOnKO ForceNormalMasks FortuneHead
Forward Fridge Front Fukua FukuaFireball GAEBOLGA GIGAN GIGANINTERRUPTED GIGANLASER GIGANPUNCH GIGAN_PUNCH GIMBAL
GIRL GLIDE GLIDE_END GLITTER GLOW GLOWORB GORILLATHROW GRABBAG GRABMODE GRANNY GRANNYHIPS GRAVITYSLINGSHOT
GRINGOKILLA GROUND GROUNDSPLASH GUNSHOT Geyser Gigan_End Gigan_LosePose Gigan_Punch_End Gigan_Punch_Start
Gigan_RoundOver Gigan_Victory Gigan_Victory_Loop Gigan_Victory_Quick Glowball GrabBag_Catch GrabsDontHit
GrabsDontHit2 GrabsDontHit3 GrappleSuccess GroundAura GroundDust GroundTech HAIRBALL HALFBLACK HAND HANDLEFT
HANDLOOP HANDRIGHT HAND_GRAB HAND_SLAM HARDLUGER HARPOON HATRED HATREDGUARD HATREDINSTALL HEADACTIVATED HEADBITE
HEADCONTROL HEADLOOP HEADMOVEMENT HEADOTGONLY HEART HEAVENLYBUSTER HEAVY_CALL_QCF HELDITEM HIT HIT01 HIT02
HITSEKHMET HIT_PROJECTILE HOMINGJUMP HOOD HORNCRUSH HSF_NAIL HSF_TRAIL HUNGERMANAGER HUNGERNBOTTOM HUNGERNCAR
HUNGERNOVERSTUFFED HUNGERNRAVENOUS HUNGERNRUSH HUNGERNSATIATED HUNGERNSTARVING HUNGERNTOP Hand_Grab_End
Hand_Grab_Success Hand_Slam_Backward_Smash Hand_Slam_Forward_Smash Hand_Start Hard HasArmor HasHatredArmor
HasHyperArmor HasProjectileArmor Head Head_Kamikaze_Impact Head_Mine_Explode Headbutt Headsplosion Helper High Hips
Hitstun HungernRush_Land ICE ICESHOT INSTANT INTROBAG INTROBOW INTROCAR INTROCHOPPER INTROELECTRIC INTROEYE
INTROGLASS INTROHAT INTROJUMP INTROKIRBY INTROKITE INTROLANDING INTROPALONQUIN INTRORISE INTROSCREEN INTROTELEPORT
INTROTRIP INTROTURN INTRO_TOMBSTONE IRONCLAW ISEXITPOSE ITEM1 ITEM10 ITEM2 ITEM3 ITEM4 ITEM5 ITEM6 ITEM7 ITEM8
ITEMDROP ITEMEND ITEMRELEASE ITEMSHADOW ITEM_DROP IZUNADROP IgnoreAssistRenderingOrderRules IgnoreAttackerHitpause
IgnoreNonReflectableProjectiles IgnoreThrowCameraRules IgnoreUndizzyIfLeaderHitsPhysical InheritParentSuperOutline
Intro IntroPose_ExtraIdle Intro_Bison Intro_Bow Intro_CherubGrab Intro_Conviction Intro_Disdain Intro_FloatDown
Intro_FromPieces Intro_GiveMeInput Intro_Messatsu Intro_NunOfThat Intro_Nyawn Intro_Piano Intro_Pray
Intro_RiseFromGrave Intro_RunIn Intro_SnackForHungern Intro_Swing Intro_Teleport Intro_Tornado Intro_Twins
Intro_Walk Intro_WaveHi Intro_cMK_Dash Invisible IsReflectableProjectile J.AXE J.CYMBALS J.FIREBALL J.LUNGE J.TOSS
JAW JAZZCOMBO JAZZHANDS JUMP01 JUMP02 JUMP03 JUMPBACKWARD JUMPFORWARD JUMPING JUMPUP JUMP_BLOCKSTUN JazzCombo_Mute
Jump JumpLand JumpStart JumpToOffscreen Jump_Loop KAMIKAZELOOP KANCHOU KARA KARATHROW KICK KNIFE KNIFESLASH
KNOCKDOWN KOHKLAND KOPESH KOPESH2 KOPESH3 KeepLifebarPerfect KeepUndizzy Knees Knife_HitRecovery Knifepiece1
Knifepiece2 Knifepiece3 Knifepiece4 Knifepiece5 Knifepiece6 Knifepiece7 Knifepiece8 LARGE LASER LASERBEAM
LASEREXPLOSION LASER_SECOND LATE LIGHT LIGHTLUGER LIGHTNING LIGHTNINGSHOT LIMB LIMBMEDIUM LIMBSHORT LONGHAIR LOOP
LOOPDEAD LOSEPOSE LOSEPOSESMOKE LUGER LUNGE LV1 LV2 Landing Laser_Explosion Left Lenny Lick LoopA LoopB
LosePose_Bookie LosePose_Explode LosePose_Explode_Loop LosePose_Explode_Loop2 LoveDrill Low Lv3 Lv3IfFlag25 Lv5
Lv5IfFlag25 M.TRAIN MAN MARIEBACK MARIESOOT MED MEDIUM MEDLUGER METEORRIGHT MIC_DROP MINE_EXPLODE MINE_WAIT MOAI
MONSTER MONSTERCATCH MONSTERCHOMP MONSTERWAIT MOONSAULTFALL MOONSAULT_HIT MOONSAULT_WHIFF MORPH MOUSSLE_HIT MOVEMENT
MUSICNOTE Marie MonsterChomp_Swallow Monster_Activate Moussle_Blocked Moussle_Land MouthSpit MsFortune NAILPUNCH
NEVERHCBINPUT NOBONE NOCANCELS NOCONFETTI NONE NOON NOPOISON NORMALSHOT NOTE1 NOTE10 NOTE2 NOTE3 NOTE4 NOTE5 NOTE6
NOTE7 NOTE8 NOTINVINCIBLE NO_HIT NYANTIAIR NoComboHit NoJojosDeathOnKO NoModifiersInHitpause
NoOffscreenLocationMarker NoRoundEndAnnouncer NoShadow NoUndizzyActivation NoUndizzyEver Normal NorthKnuckle
NorthKnuckle_End NorthKnuckle_Loop NorthKnuckle_Slam NorthKnuckle_Slam_H NorthKnuckle_Slam_L NorthKnuckle_Slam_M OIL
OKWithButtonsLocked ONHIT OPERA OPERATION OPERATIONEND ORBIT_EFFECT ORB_LOOP OTG OVER.RETINA OVERHEAD OVERSTUFFED
OVERSTUFFEDEND OffscreenIdle Oil_Explode OnIncomingFacingDirIsSlot7 Orb Orb_Front Orb_Land Orb_Start Orbit_Anchor
Orbit_Ball Orbit_Trail PARASOULFLAME PARENTMIDBACK PARRYSUCCESS PBGCFlashOK PEACH PEACH_LAND PEACOCKLASER PILLAR
PILLARS PISTOL PISTOLFLASH POINT POSTBLOCK PREBLOCK PROJECTILE PROXY PUDDLEONLY PUDDLE_CREATE PUDDLE_DESTROY PUNCH
PUSH01 PUSH02 PUSH03 PUSHBLOCKED Painwheel PaperA PaperB PaperC PaperD Parasoul ParasoulHuntingBullet
ParasoulTearSet ParasoulTearShot ParasoulTearTossed Parry ParryHitstop Peacock PeacockLv3Bomb Pearl_Bead
Pearl_Bead_Spawner Petal PetalSpawner Petals Pistol_HitRecovery Pistol_Shot PoccolaEffectOK Puddle Puddle_Disappear
Puddle_Loop Puddle_Splashed Puddle_Start Pushblock PushblockGuardCancel QCB.HK QCB.HP QCB.MK QCB.MP QCB.WK QCB.WP
QCF.HK QCF.HP QCF.MK QCF.MP QCF.WK QCF.WP QUAKE QUICK QUICKCANCEL RAGINGDRAGON RANDOM RAPIDFIRE RAPIDSTAB RAVENOUS
RECALL RECOVERY REGRAB REKKA REKKA_OVERHEAD RELOAD RELOAD_HK RELOAD_HP RELOAD_LK RELOAD_LP RELOAD_MK RELOAD_MP
RELOAD_START REMOTESTAB REPOSITION REPOSITION_START RINGCOVER RISINGDRAGON ROACH RUN_END RUSH RUSHGRAB RUSHPUNCH
Rain ReEntry RecoveryFlash ReducedHitpauseVibration Reflect ReflectProjectiles RekkaAxeKick RekkaSlide Release
Reload_Catch Reload_Flick RenderVictimInFront ResetArtRotationOnExit ResetBeamStretchOnExit
RespectMinScalingAtMaxUndizzy Retina_Reflector Reversal Ring RingBurst RingLoop RoboFortune RoboLaserBeamM Run
S.FIREBALL S.LASER S.SPINNY S.TOSS SAGANBEAM SATIATED SAW SAW01 SAW02 SCARAB SCREENFLASH SCYTHEEND SCYTHELOOP
SCYTHE_AIR SCYTHE_GROUND SECOND SECONDHIT SEK_CARTOUCHE SEK_STAB SERVANTS SERVANTSUMMON SGEyes SHARD SHELLA SHELLB
SHELLC SHELLD SHELLE SHELLF SHOT SHOTGUN SIDE1 SIDE2 SIDE3 SKELETON SKELETONORB SKELETONRISE SKULL SKULLBALL SLAMA
SLAPSLAP SLIDE SLIDING SMALL SNAPBACKSLAP SPARKBACK SPARKFWD SPECIALSTAB SPIKE SPINDASH SPINEDASH SPINNY SPLASHA
SPLASHB SPLASHC SS_Sparkle SS_Sparkle_Emitter STAFFLOOP STAGGER STAND02 STAND03 STANDIDLE STANDING STAND_BLOCKSTUN
STAND_MK_SPLASH STAR STARCANCEL STARCOVER STARTA STARTB STARTRAIL START_BOTTOM START_TOP STARVING STATEOVER
STOPSOUND SUNRISE SUNSET SUPERBUBBLE SUPERGRAB SUPERGRABSTART SUPERJUMPING SUPERLASER SUPERRELOAD SUPERSHADOWS
SYRINGETHROW Satchmo Saw_Break_Pieces Saw_Detached Saw_Main Saw_Metal_Shards Saw_Smears_A Saw_Smears_B Saw_Smears_C
Saw_Spin_A Saw_Spin_B Saw_Spin_C Saw_Spin_Effects Scorch_Mark Screw Scythe Sekhmet Shell Shield_End Shield_Loop
Shield_Start ShineSpecial ShineSuper Shock Shot_Expire Shot_Explode Shot_Fizzle Shot_Hit Shot_Loop Shot_Setup
Shotgun_HitRecovery Shoulder Showtime Sing SingleSkeleton SkeletonOrb_Second Slam SlurpNSlide_Loop Smoke Smoke_Back
SnapOut Snapback SnapoutLockTimeOK SnappedOut SnappedOut_Fly SnappedOut_SpecialWallCheck SnappedOut_TagAttempt
Sneeze Spark Spark1 Spark2 Spark3 Spark4 Spark5 SparkA SparkB Sparks Special SpecialRun Speedline Speedlines
SpinDash_End Spit Splash SplashBack SplashHit SplashHitBack Spring Squigly Stab StaggerShakeOK Stand StareDownOK
Start Startup_Drool Startup_Drool_Add StealLeaderThrowVictimTakesChildsInstead Streak StreakSpit Super Super3
SuperIfShadowsOn SuperJump SuperJump_Dust_FX SuperJump_Dust_FX_Back SuperThrowSuccess Sweat Swipe TACKLE TAGINATTACK
TAGOUT TAILDIVE TAMBOURINE TAMBOURINEH TAMBOURINEL TAMBOURINEM TAMBOURINESHAKE TEARSHOT TEARTOSS TEATIME TELEPORT
TELEPORT_START THROW THROWATTEMPT THROWEMPOWERED THROWN THROWRECOVERY THROWSTART THROWSUCCESS THRUSTERDOWN
THRUSTERUP TIMED TIMERBACKING TIMPANI TIMPANI_END TIMPANI_GRAB TIMPANI_LOOP TONGUEEXTEND TOP TOSS TOSSCHARGE
TOSS_START TRAIL TRAP TRAPJAW TUBATUBA TURN TWIRL TWIRLH TWIRLL TWIRLM TWIRL_H TWIRL_L TWIRL_M TWIRL_START Tackle_D
Tackle_DF Tackle_F Tackle_U Tackle_UF TagIn_Loop TagIn_NoAttack TagIn_Normal TagIn_Normal_Anim
TagIn_Normal_Anim_Fall_Start TagOut1 TagOut2 Tag_In Taunt Taunt_End Taunt_Loop Teacup Teleport_End Teleport_Fake
ThrowCamSlotsAsCameraOffset ThrowTech ThrowVictimHasExtent ThrownFromStagger Thruster Tommy TongueWrapBack Tracker
TrainingKeepMeter TrainingModeHungerUnlock Trap_Idle Trap_Triggered TurnStanding UF UMBRELLADRIP UMBRELLA_EYEBALL
UP1 UP2 UP3 UPDO Umbrella UmbrellaHungernSwallow Umbrella_Eyes UpdateOnceOnLeaderThrown UseAlphaAsSoundVolume
UseAltFramesFrameOverride VACUUMGRAB VERTEBRAE VERTEBRAEPULLED VFX VFXEND VFXHELPER VFX_Back VFX_DRIP VFX_FLASH
VFX_FallingDrip VFX_FallingOrb VFX_FallingWave VFX_Flame_Back_Loop VFX_Flame_Loop VFX_Front VFX_Move_Dust_Loop
VFX_SmallBubble VFX_Trail_Ring VFX_Underlay VFX_Wallspark VacuumGrab_Recovery VacuumGrab_Success Vacuum_Explode
Valentine Victim W.ICE WAKEUPBACK WAKEUPFRONT WALKFORWARD WALLBOUNCE WALLBOUNCE_FALL WALLSLAM WALLSPLAT WEAK WHIFF
WHIPSTANCE WIND WINPOSETAUNT Wakeup WalkBack WalkBack_Loop WalkFwd WalkFwd_End WalkFwd_Loop Wallbounce_Fly
Wallbounce_Impact Wallsplat_Fly Wallsplat_Impact Wave WaveHi_Imposter_Umbrella Win WinPose WinPose_Conviction
WinPose_GrannyHips WinPose_OjousamaLaugh WinPose_Piano WinPose_TeaTime WinPose_Teleport WrapSpit YukkuriFortune
Zero_G_Pieces assist c.HK c.HP c.LK c.LP c.MK c.MP c.WK c.WP fwd grab idle index init j.B+WK j.D+MK j.D+MP j.HK j.HP
j.KaraCommandJump j.LK j.LP j.Laser_H j.Laser_L j.Laser_M j.MK j.MK_Float j.MK_Float_End j.MK_Float_End_Immediate
j.MK_Float_Loop j.MK_Land j.MP j.P_Blast j.Sek_Axe j.WK j.WP object reset right s.B+HK s.F+HP s.F+MP s.F+WP s.HK
s.HK_Grabbed s.HK_Landing s.HP s.LK s.LP s.Laser_H s.Laser_L s.Laser_M s.MK s.MP s.Sek_Axe s.WK s.WP screen_effects
step success table
""".split()
HASHES = {}


class FoitError(ValueError):
    pass


def name_hash(text):
    value = 5381
    for byte in text.upper().encode("latin-1"):
        value = ((value * 33) & 0xFFFFFFFF) ^ byte
    return value


HASHES.update((name_hash(name), name) for name in NAMES)


def hash_text(value):
    return HASHES.get(value) or "%08x" % value


class Reader:
    def __init__(self, data, pos=0):
        self.data, self.pos = data, pos

    def u(self, size):
        end = self.pos + size
        if end > len(self.data):
            raise FoitError("file ends early")
        value = int.from_bytes(self.data[self.pos:end], "little")
        self.pos = end
        return value

    def skip(self, size):
        self.pos += size
        if self.pos > len(self.data):
            raise FoitError("file ends early")

    def text(self):
        size = self.u(1)
        raw = self.data[self.pos:self.pos + size]
        self.skip(size)
        return raw.decode("latin-1")


def f32(bits):
    return struct.unpack("<f", struct.pack("<I", bits))[0]


def shown(value):
    return "%g" % value if isinstance(value, float) else str(value)


# --- instructions ---------------------------------------------------------------------------------------------------

def read_script(r):
    """[(opcode, is_test, a, b, d)], operands as (kind, raw, offset, size)."""
    items = []
    while True:
        kinds = [r.u(1) for _ in range(3)]
        flags, opcode, operands = r.u(1), r.u(1), []
        for kind in kinds:
            size = 1 if kind & 1 else 4
            offset = r.pos
            operands.append((kind, r.u(size), offset, size))
        items.append((opcode, bool(flags & 1), *operands))
        if not flags & 2:
            return items


def operand(op):
    kind, raw = op[0], op[1]
    who = WHO.get(kind & 0xD8, "k%d." % (kind & 0xD8))
    if kind & 1:
        if kind & 2:
            return "global%d" % raw
        return who + (VARS[raw] if raw < len(VARS) else "v%d" % raw)
    if kind & 0x24 == 0x24:
        return "'%s'" % hash_text(raw)
    if kind & 0x20:
        if kind & 2:
            return who + "ALLFLAGS+%g" % f32(raw)
        return who + "FLAG%g" % f32(raw)
    if kind & 4:
        return "random(%g)" % f32(raw)
    return "%g" % f32(raw)


def subject(op):
    return WHO.get(op[0] & 0xD8, "?").rstrip(".") or "self"


def describe(item):
    opcode, test, a, b, d = item
    table = TESTS if test else OPS
    text = table.get(opcode)
    if text is None:
        return "%s%d(%s, %s, %s)" % ("test" if test else "op", opcode, operand(a), operand(b), operand(d))
    by_actor = opcode in ((32, 33, 42, 50, 53, 54) if test else (38, 39, 40, 41, 42, 43, 44, 45, 46, 47, 48, 49, 50, 53, 54, 118, 119))
    return text.format(a=subject(a) if by_actor else operand(a), b=operand(b), d=operand(d))


def is_constant(op):
    return op[0] == 0


# --- conditions, hits, parts ------------------------------------------------------------------------------------------

def read_condition(r):
    start = r.pos
    window, buffer, count, flags = r.u(2), r.u(2), r.u(2), r.u(1)
    steps = []
    for _ in range(count + (1 if flags & 2 else 0)):
        directions = [r.u(1) for _ in range(3)]
        hold, step_flags = r.u(2), r.u(1)
        tests = read_script(r) if step_flags & 2 else []
        steps.append({"directions": directions, "hold": hold, "flags": step_flags, "tests": tests,
                      "buttons": [r.u(1) for _ in range(15)]})
    return {"offset": start, "window": window, "buffer": buffer, "count": count, "flags": flags, "steps": steps}


def condition_text(c):
    parts = []
    steps = c["steps"]
    for index in reversed(range(len(steps))):     # stored last input first
        s, words = steps[index], []
        wanted = sorted({DIRECTIONS.get(d, str(d)) for d in s["directions"]} - {"any"})
        if wanted and 9 not in s["directions"]:
            words.append(("not " if s["flags"] & 1 else "") + "/".join(wanted))
        words += ["%s %s" % (BUTTONS[i], BUTTON_CODES.get(b, b)) for i, b in enumerate(s["buttons"]) if b != 10]
        if s["hold"]:
            words.append("for %d ticks" % s["hold"])
        words += [describe(t) for t in s["tests"]]
        if words:
            parts.append(" and ".join(words))
    text = ", then ".join(parts) or "always"
    if c["window"] or c["buffer"]:
        text += "   [window %d, buffer %d]" % (c["window"], c["buffer"])
    return text


def read_hit(r):
    start = r.pos
    r.skip(27)
    flags, extra = r.u(1), r.u(1)
    scripts = {i: read_script(r) for i in range(4) if flags & (1 << i)}
    trailing = r.u(2) if flags & 16 else None
    return {"offset": start, "flags": flags, "extra": extra, "scripts": scripts, "trailing": trailing}


def hit_value(data, hit, name):
    offset, fmt = HIT[name]
    return struct.unpack_from(fmt, data, hit["offset"] + offset)[0]


def read_parts(r):
    parts, condition = [], None
    while True:
        header = [r.u(1) for _ in range(3)]
        part = {"header": header, "condition": condition, "script": read_script(r) if header[2] & 128 else [],
                "duration": None, "extra": None, "hit": None, "spawns": [], "sounds": []}
        if header[0] & 1:
            part["duration"] = (r.pos, r.u(2))
        if header[2] & 64:
            part["extra"] = r.u(1)
        payloads = r.u(1)
        if payloads & ~7:
            raise FoitError("unexpected frame data")
        if payloads & 1:
            part["hit"] = read_hit(r)
        if payloads & 2:
            while True:
                spawn = {"offset": r.pos, "child": r.u(2), "x": struct.unpack("<i", struct.pack("<I", r.u(4)))[0],
                         "y": struct.unpack("<i", struct.pack("<I", r.u(4)))[0], "flags": r.u(1)}
                spawn["script"] = read_script(r) if spawn["flags"] & 2 else []
                part["spawns"].append(spawn)
                if not r.u(1):
                    break
        if payloads & 4:
            for _ in range(r.u(1)):
                part["sounds"].append((r.pos, r.u(4)))
        parts.append(part)
        if not r.u(1):
            return parts
        condition = read_condition(r)


# --- tables -----------------------------------------------------------------------------------------------------------

def read_table(r, path, tables):
    r.skip(1)
    states = []
    for number in range(r.u(2)):
        state_start = r.pos
        flags = r.u(1)
        if flags & ~15:
            raise FoitError("unexpected state data")
        state = {"id": number, "flags": flags, "move": (r.pos, r.u(4)) if flags & 12 else None, "byte": r.u(1),
                 "tags": [r.u(4) for _ in range(r.u(1))] if flags & 2 else []}
        transitions, state["next"], frames = r.u(2), r.u(2), r.u(2)
        state["frames"] = []
        for _ in range(frames):
            frame_start = r.pos
            sprites = [r.u(2) for _ in range(3)]
            state["frames"].append({"sprites": sprites, "parts": read_parts(r), "span": (frame_start, r.pos)})
        state["tick"] = None
        if r.u(1):
            condition = read_condition(r)
            state["tick"] = read_parts(r)
            state["tick"][0]["condition"] = condition
        state["entry"] = read_script(r) if r.u(1) else []
        state["exits"] = [(r.u(2), read_condition(r)) for _ in range(transitions)]
        state["span"] = (state_start, r.pos)
        states.append(state)
    table = {"path": path, "name": None, "states": states, "defaults": None}
    tables.append(table)
    r.skip(4)
    if r.u(1):
        r.skip(2)
    r.skip(18)
    for index in range(r.u(4)):
        data = r.u(4)
        if r.u(4) != 0x4E535256 or r.u(4) != 9 or data < r.pos:
            raise FoitError("unexpected child data")
        r.pos = data
        name = r.text()
        r.skip(4)
        if r.u(1):
            raise FoitError("unexpected child data")
        r.skip(5 * r.u(1))
        defaults = r.pos
        r.pos += 177 * 4
        bits = r.u(1)
        scripts = [read_script(r) for bit in (1, 2, 4) if bits & bit]
        if r.u(1):
            raise FoitError("unexpected child data")
        child = read_table(r, path + (index,), tables)
        child.update(name=name, defaults=defaults, scripts=scripts)
    for state in states:
        state["name"] = r.text()
    return table


def read_sprites(data):
    """(offset of the count, [sprite], end). The table is found by trying each possible start."""
    for start in range(5, min(300011, len(data) - 41)):
        if data[start - 5] != 1 or data[start + 9] != 0 or not data[start + 10] & 1:
            continue
        r = Reader(data, start - 4)
        try:
            count = r.u(4)
            if not 0 < count < 20000 or count > (len(data) - start) // 57:
                continue
            sprites = []
            for _ in range(count):
                offset = r.pos
                r.skip(9)
                r.skip(12 * r.u(1))
                layers = r.u(1)
                for bit in range(8):
                    if layers & (1 << bit):
                        skip_layer(r)
                r.pos += 40
                groups = []
                for _ in range(3):
                    boxes = r.u(2)
                    groups.append([r.pos + 16 * i for i in range(boxes)])
                    r.pos += 16 * boxes
                if r.pos > len(data):
                    raise FoitError("file ends early")
                sprites.append({"offset": offset, "boxes": groups})
            table = Reader(data, r.pos)
            read_table(table, (), [])
            return start - 4, sprites, r.pos
        except (FoitError, struct.error, IndexError):
            continue
    raise FoitError("sprite table not found: not a version 9 fighter file?")


def skip_layer(r):
    total, columns, rows = r.u(2), r.u(2), r.u(2)
    r.skip(2)
    flags = r.u(1)
    if total != columns * rows or flags & 40 != 40:
        raise FoitError("unexpected sprite data")
    r.pos += (8 if flags & 4 else 0) + ((total + 7) // 8 if flags & 16 else 0) + 16


class Foit:
    def __init__(self, data):
        if data[4:12] != b"VRSN\x09\0\0\0":
            raise FoitError("not a version 9 fighter file")
        self.data = data
        self.sprite_count_at, self.sprites, moves = read_sprites(data)
        self.tables = []
        r = Reader(data, moves)
        read_table(r, (), self.tables)
        if r.pos != len(data):
            raise FoitError("%d bytes left over after the last state" % (len(data) - r.pos))
        self.defaults = self.sprite_count_at - 2 - 177 * 4
        root = next(t for t in self.tables if t["path"] == ())
        root["defaults"] = self.defaults
        self.root = root
        if data[self.sprite_count_at - 2:self.sprite_count_at] != b"\0\1":
            raise FoitError("starting values not found")

    def table(self, path):
        for table in self.tables:
            if table["path"] == path:
                return table
        raise FoitError("no child object #%s" % "/".join(map(str, path)))

    def values(self, table=None):
        """Yield (path, offset, struct format, value) for every number that can be edited."""
        for t in [table] if table else sorted(self.tables, key=lambda t: t["path"]):
            prefix = "".join("#%d/" % i for i in t["path"])
            for i in range(177):
                yield self._item("%svars/%d" % (prefix, i), t["defaults"] + 4 * i, "<f")
            seen = {}
            for state in t["states"]:
                name = state["name"]
                seen[name] = seen.get(name, 0) + 1
                if seen[name] > 1 or not name:
                    name = "@%d" % state["id"]
                yield from self.state_values(state, prefix + name)
        if not table:
            for number, sprite in enumerate(self.sprites, 1):
                for group, boxes in enumerate(sprite["boxes"]):
                    for box, offset in enumerate(boxes):
                        for side, edge in enumerate(("top", "bottom", "left", "right")):
                            yield self._item("sprites/%d/g%d/b%d/%s" % (number, group, box, edge), offset + 4 * side, "<i")

    def _item(self, path, offset, fmt):
        return path, offset, fmt, struct.unpack_from(fmt, self.data, offset)[0]

    def _script(self, script, path):
        for index, item in enumerate(script):
            sides = (("a", item[2]), ("d", item[4])) if item[1] else (("a", item[2]), ("b", item[3]))
            for side, op in sides:
                if is_constant(op):
                    yield self._item("%s/x%d/%s" % (path, index, side), op[2], "<f")

    def _condition(self, condition, path):
        if condition:
            yield self._item(path + "/window", condition["offset"], "<H")
            yield self._item(path + "/buffer", condition["offset"] + 2, "<H")
            for index, step in enumerate(condition["steps"]):
                yield from self._script(step["tests"], "%s/step%d" % (path, index))

    def state_values(self, state, name):
        rows = [("f%d" % i, frame["parts"]) for i, frame in enumerate(state["frames"])]
        if state["tick"]:
            rows.append(("tick", state["tick"]))
        for label, parts in rows:
            for number, part in enumerate(parts):
                path = "%s/%s/p%d" % (name, label, number)
                yield from self._condition(part["condition"], path + "/if")
                yield from self._script(part["script"], path)
                if part["duration"]:
                    yield self._item(path + "/ticks", part["duration"][0], "<H")
                if part["hit"]:
                    for field, (offset, fmt) in HIT.items():
                        yield self._item("%s/hit/%s" % (path, field), part["hit"]["offset"] + offset, fmt)
                    for slot, script in part["hit"]["scripts"].items():
                        yield from self._script(script, "%s/hit/%s" % (path, SLOTS[slot]))
                for index, spawn in enumerate(part["spawns"]):
                    yield self._item("%s/spawn%d/x" % (path, index), spawn["offset"] + 2, "<i")
                    yield self._item("%s/spawn%d/y" % (path, index), spawn["offset"] + 6, "<i")
                    yield from self._script(spawn["script"], "%s/spawn%d" % (path, index))
        yield from self._script(state["entry"], name + "/entry")
        for index, (_, condition) in enumerate(state["exits"]):
            yield from self._condition(condition, "%s/exit%d" % (name, index))


# --- archives ----------------------------------------------------------------------------------------------------------

def archive_entries(path):
    """[(name, offset, size)] of a .gfs archive. Its own numbers are big-endian."""
    with open(path, "rb") as f:
        head = f.read(51)
        if len(head) != 51:
            raise FoitError("%s is not a .gfs archive" % path)
        offset, count = int.from_bytes(head[:4], "big"), int.from_bytes(head[43:51], "big")
        entries, position = [], offset
        if count > 100000:
            raise FoitError("%s is not a .gfs archive" % path)
        for _ in range(count):
            name = f.read(int.from_bytes(f.read(8), "big")).decode("ascii")
            size = int.from_bytes(f.read(8), "big")
            f.read(4)
            entries.append((name, position, size))
            position += size
        if f.tell() != offset:
            raise FoitError("%s: archive index does not add up" % path)
    return entries


def fighter_entry(path, fighter):
    for name, offset, size in archive_entries(path):
        if name == "characters/%s.foit" % fighter:
            return offset, size
    raise FoitError("no fighter %r in %s (try: list)" % (fighter, path))


def load(path, fighter):
    offset, size = fighter_entry(path, fighter)
    with open(path, "rb") as f:
        f.seek(offset)
        return Foit(f.read(size))


def convert(text, fmt):
    value = float(text)
    if not math.isfinite(value):
        raise FoitError("%s is not a usable number" % text)
    if fmt == "<f":
        return value
    if value != int(value):
        raise FoitError("%s must be a whole number" % text)
    return int(value)


def same(a, b, fmt):
    return struct.pack(fmt, a) == struct.pack(fmt, b) if fmt != "<f" else math.isclose(a, b, rel_tol=1e-5, abs_tol=1e-6)


def edited(foit, edits):
    """The fighter's bytes with [(path, old, new)] applied. Raises before changing anything if one does not fit."""
    wanted, data = {}, bytearray(foit.data)
    for path, old, new in edits:
        if path in wanted:
            raise FoitError("%s is edited twice" % path)
        wanted[path] = (old, new)
    for path, offset, fmt, value in foit.values():
        if path not in wanted:
            continue
        old, new = (convert(x, fmt) for x in wanted.pop(path))
        if not same(value, old, fmt):
            raise FoitError("%s is %s in this file, not %s" % (path, shown(value), shown(old)))
        try:
            struct.pack_into(fmt, data, offset, new)
        except (struct.error, OverflowError):
            raise FoitError("%s: %s does not fit in this field" % (path, shown(new)))
    if wanted:
        raise FoitError("no such value: " + ", ".join(wanted))
    result = bytes(data)
    again = {path: value for path, _, _, value in Foit(result).values()}
    for path, old, new in edits:
        if not math.isclose(again[path], float(new), rel_tol=1e-5, abs_tol=1e-6):
            raise FoitError("%s did not read back" % path)
    return result


def write_archive(source, target, fighters):
    """Copy ``source`` to the new file ``target`` with {fighter: bytes} replaced by equally long data."""
    if os.path.exists(target):
        raise FoitError("%s already exists; choose a new name" % target)
    places = {}
    for fighter, data in fighters.items():
        offset, size = fighter_entry(source, fighter)
        if size != len(data):
            raise FoitError("size changed")
        places[offset] = data
    temporary = target + ".part"
    with open(source, "rb") as src, open(temporary, "xb") as out:
        while True:
            block = src.read(1 << 20)
            if not block:
                break
            out.write(block)
        for offset, data in places.items():
            out.seek(offset)
            out.write(data)
    os.replace(temporary, target)


# --- commands ------------------------------------------------------------------------------------------------------------

def split_path(text):
    path = []
    while text.startswith("#"):
        head, _, text = text.partition("/")
        path.append(int(head[1:]))
    return tuple(path), text


def find_state(foit, text):
    path, name = split_path(text)
    table = foit.table(path)
    if name.startswith("@"):
        matches = [s for s in table["states"] if s["id"] == int(name[1:])]
    else:
        matches = [s for s in table["states"] if s["name"] == name]
    if not matches:
        raise FoitError("no state %r (names are case-sensitive; try: find)" % text)
    return table, matches[0]


def cmd_show(foit, text):
    table, state = find_state(foit, text)
    names = [s["name"] for s in table["states"]]
    children = {t["path"][0]: t["name"] for t in foit.tables if len(t["path"]) == 1}    # spawns always use this list
    print("%s   (state %d, then goes to %s)" % (text, state["id"], names[state["next"]]))
    if state["move"]:
        print("  move id  %s" % hash_text(state["move"][1]))
    if state["tags"]:
        print("  tags     %s" % ", ".join(map(hash_text, state["tags"])))
    if state["entry"]:
        print("  entry (runs once on entering)")
        for i, item in enumerate(state["entry"]):
            print("    x%-3d %s" % (i, describe(item)))
    rows = [("f%d" % i, frame) for i, frame in enumerate(state["frames"])]
    if state["tick"]:
        rows.append(("tick", {"sprites": None, "parts": state["tick"]}))
    for label, frame in rows:
        note = "runs every tick" if frame["sprites"] is None else "sprites %s" % frame["sprites"]
        print("  %s   %s" % (label, note))
        for number, part in enumerate(frame["parts"]):
            length = part["duration"][1] if part["duration"] else 1
            ticks = "" if label == "tick" else "  %d tick%s%s" % (
                length, "" if length == 1 else "s", "" if part["duration"] else " (not stored)")
            print("    p%d%s%s" % (number, ticks, "   if " + condition_text(part["condition"]) if part["condition"] else ""))
            for i, item in enumerate(part["script"]):
                print("      x%-3d %s" % (i, describe(item)))
            if part["hit"]:
                hit = part["hit"]
                print("      hit  " + "  ".join("%s=%s" % (k, hash_text(v) if k == "impact" else shown(v)) for k, v in
                                               ((k, hit_value(foit.data, hit, k)) for k in HIT)))
                if hit["trailing"] is not None:
                    print("        effect object placed on the defender: child #%d" % hit["trailing"])
                for slot, script in hit["scripts"].items():
                    print("        %s: %s" % (SLOTS[slot], SLOT_NOTES[slot]))
                    for i, item in enumerate(script):
                        print("          x%-3d %s" % (i, describe(item)))
            for i, spawn in enumerate(part["spawns"]):
                print("      spawn%d  child #%d %s at x=%d y=%d" % (
                    i, spawn["child"], children.get(spawn["child"], "(outside this file)"), spawn["x"], spawn["y"]))
                for j, item in enumerate(spawn["script"]):
                    print("        x%-3d %s" % (j, describe(item)))
            for offset, sound in part["sounds"]:
                print("      sound %s" % hash_text(sound))
    for i, (target, condition) in enumerate(state["exits"]):
        print("  exit%-3d -> %s   when %s" % (i, names[target], condition_text(condition)))


def cmd_values(foit, text):
    table, state = find_state(foit, text)
    for path, _, _, value in foit.state_values(state, text):
        print("%-60s %s" % (path, shown(value)))


def all_hits(foit):
    for table in sorted(foit.tables, key=lambda t: t["path"]):
        for state in table["states"]:
            rows = [("f%d" % i, f["parts"]) for i, f in enumerate(state["frames"])]
            if state["tick"]:
                rows.append(("tick", state["tick"]))
            for label, parts in rows:
                for number, part in enumerate(parts):
                    if part["hit"]:
                        yield table, state, label, number, part


def cmd_hits(foit, text=""):
    for table, state, label, number, part in all_hits(foit):
        path = "".join("#%d/" % i for i in table["path"]) + state["name"]
        if text.casefold() not in (path + " " + (table["name"] or "")).casefold():
            continue
        get = lambda k: hit_value(foit.data, part["hit"], k)
        print("%-48s damage %-5d chip %-4d hitstun %-3d hitstop %-3d height %d strength %d  contact %d%d%d%d" % (
            "%s/%s/p%d" % (path, label, number), get("damage"), get("chip"), get("hitstun"), get("hitstop"),
            get("height"), get("strength"), get("airhit"), get("airblock"), get("gndhit"), get("gndblock")))


def cmd_find(foit, text):
    text = text.casefold()
    for table in sorted(foit.tables, key=lambda t: t["path"]):
        prefix = "".join("#%d/" % i for i in table["path"])
        whole = table["name"] is not None and text in table["name"].casefold()
        if whole:
            print("%s  child object %s, %d states" % (prefix, table["name"], len(table["states"])))
        for state in table["states"]:
            if whole or text in state["name"].casefold():
                print("  %s%s" % (prefix, state["name"] or "@%d" % state["id"]))


def cmd_set(source, by_fighter, target):
    done = {}
    for fighter, edits in by_fighter.items():
        done[fighter] = edited(load(source, fighter), edits)
    write_archive(source, target, done)
    for fighter, edits in by_fighter.items():
        for path, old, new in edits:
            print("%s  %s  %s -> %s" % (fighter, path, old, new))
    print("wrote %s" % target)


def cmd_diff(old, new):
    changed = False
    for name, offset, size in archive_entries(old):
        if not name.endswith(".foit") or not name.startswith("characters/"):
            continue
        fighter = name[len("characters/"):-len(".foit")]
        with open(old, "rb") as f:
            f.seek(offset)
            first = f.read(size)
        at, length = fighter_entry(new, fighter)
        with open(new, "rb") as f:
            f.seek(at)
            second = f.read(length)
        if first == second:
            continue
        changed = True
        if len(first) != len(second):
            print("%s: size %d -> %d (data was added or removed)" % (fighter, len(first), len(second)))
        a = {p: v for p, _, _, v in Foit(first).values()}
        b = {p: v for p, _, _, v in Foit(second).values()}
        for path in a:
            if path in b and a[path] != b[path] and not (a[path] != a[path] and b[path] != b[path]):
                print("%s  %s  %s -> %s" % (fighter, path, shown(a[path]), shown(b[path])))
        for path in sorted(b.keys() - a.keys())[:50]:
            print("%s  new value %s" % (fighter, path))
    if not changed:
        print("no fighter differs")


def main(args):
    if len(args) < 2 or args[0] in ("-h", "--help"):
        print(__doc__)
        return 0 if args and args[0] in ("-h", "--help") else 1
    command, source, rest = args[0], args[1], args[2:]
    if command == "list":
        for name, _, size in archive_entries(source):
            if name.startswith("characters/") and name.endswith(".foit"):
                print("%-16s %9d bytes" % (name[11:-5], size))
    elif command == "find" and len(rest) == 2:
        cmd_find(load(source, rest[0]), rest[1])
    elif command == "show" and len(rest) == 2:
        cmd_show(load(source, rest[0]), rest[1])
    elif command == "values" and len(rest) == 2:
        cmd_values(load(source, rest[0]), rest[1])
    elif command == "hits" and len(rest) in (1, 2):
        cmd_hits(load(source, rest[0]), *rest[1:])
    elif command == "vars" and len(rest) == 1:
        foit = load(source, rest[0])
        for i, value in enumerate(struct.unpack_from("<177f", foit.data, foit.defaults)):
            print("vars/%-4d %-26s %s" % (i, VARS[i], shown(value)))
    elif command == "set" and len(rest) >= 3:
        edits = []
        for text in rest[2:]:
            path, equals, change = text.rpartition("=")
            old, colon, new = change.partition(":")
            if not (equals and colon):
                raise FoitError("%r is not PATH=old:new" % text)
            edits.append((path, old, new))
        cmd_set(source, {rest[0]: edits}, rest[1])
    elif command == "apply" and len(rest) == 2:
        by_fighter = {}
        with open(rest[0], encoding="utf-8-sig") as f:
            for item in json.load(f):
                by_fighter.setdefault(item["fighter"], []).append((item["at"], item["old"], item["new"]))
        cmd_set(source, by_fighter, rest[1])
    elif command == "diff" and len(rest) == 1:
        cmd_diff(source, rest[0])
    else:
        print(__doc__)
        return 1
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except BrokenPipeError:
        os._exit(0)
    except (FoitError, OSError, KeyError, ValueError, TypeError) as error:
        print("error: %s" % error, file=sys.stderr)
        sys.exit(1)
