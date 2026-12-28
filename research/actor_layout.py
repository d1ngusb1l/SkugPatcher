"""Build-specific fighter actor layout used by the offline dump comparisons.

Every value here belongs to one executable. Callers must check the executable
hash before trusting these offsets; do not reuse them for another build.
"""

# SkullGirls.exe in runtime/fresh-install, runtime/skug-jab-stock and
# runtime/skug-jab-paired (PE timestamp 6AF3723F per ReplayLab CombatLayout.h).
EXECUTABLE_SHA256 = "c18918f3592ea0bfbbee3405e0777a5dde04cbc190564762f1f88bedb3428509"

# ReplayLab REPLAYLAB_PROBE_DUMP record: i32 cursor, u32 fighter mask, then the
# first 0x1000 bytes of each of the six fighter actors (zeros when absent).
ACTOR_BYTES = 0x1000
SLOTS = 6
RECORD_BYTES = 8 + SLOTS * ACTOR_BYTES

# Actor fields. Source and confidence are recorded with each entry.
FIELDS = {
    # ReplayLab CombatCapture.h (runtime-observed there).
    "animation": (0x9C, "f"),
    "health": (0x100, "f"),
    "receivedHits": (0x36C, "i"),
    # Hit-script operand kind 1 index n resolves to defender actor + 4 * n on
    # this build: j.Fierce slot 0 writes 19/8/5/-1/-20 to indexes
    # 53/96/95/97/158 and the defender's +0xD4/+0x180/+0x17C/+0x184/+0x278
    # take exactly those values on the record after contact.
    # +0xD4 (index 53) holds the authored stun word at contact, holds during
    # hitstop and then counts down by one per record to zero before recovery.
    # Regression-observed: changing the script constant 19 -> 35 delayed the
    # defender's recovery by 16 records at two independent contacts.
    "stunRemaining": (0xD4, "f"),
    # Index 52: counts down from the hit's authored hitstop word (11 for
    # j.Fierce) to zero; the stun countdown starts afterwards. Runtime-observed.
    "hitstopRemaining": (0xD0, "f"),
    # Index 59: 3 grounded hit, 2 airborne, 4 tripped/falling, 0 thrown in
    # 354 stock contacts. Runtime-observed correlation.
    "posture": (0xEC, "f"),
    # Index 93: reaction route. Regression-verified on Filia s.RH: 8 wall
    # bounce (stock), 7 floor bounce, 2 trip, 3 knockup.
    "reactionType": (0x174, "f"),
    # Indexes 158 / 159: horizontal / vertical velocity. Regression-verified on
    # Filia s.RH: script constants -30 -> -6 and 18 -> 36 changed them, the
    # wall rebound became -0.8x the new speed, and the vertical speed loses
    # 1.5 per record once hitstop ends.
    "velocityX": (0x278, "f"),
    "velocityY": (0x27C, "f"),
    # Index 161 rose with the larger launch (peak 199 vs 127): likely height.
    "heightLikely": (0x284, "f"),
}


def script_variable_offset(index):
    """Actor offset of hit-script operand kind 1 for this build."""
    if not 0 <= index < ACTOR_BYTES // 4:
        raise ValueError("Script variable index is outside the dumped actor")
    return index * 4
