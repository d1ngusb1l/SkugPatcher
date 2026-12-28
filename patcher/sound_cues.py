"""Add a sound cue to a fighter's sound bank, picking from lines an existing cue already plays.

A bank is: cue count, the cues sorted by id, wave count, waves. A cue is its id
twice, a group count, and groups: a flag byte (1: a condition follows), an entry
count, and 56-byte entries with the weight at 40 and the wave number at 50.
"""
import os
from pathlib import Path
import shutil
import struct

import foit_structure as fs

ENTRY, WEIGHT, WAVE = 56, 40, 50
JET_LINES = 0xA84D8DA0          # free in every bank; just below his win pose line, 0xA84D8DA1
WIN_LINES = 0xA84D8DA1
CHOSEN = (0x156, 0x157, 0x159)   # the owner's pick of his four general win lines
# The alternate voice has other recordings under other numbers, so it keeps all its general lines.
BANKS = {"characters-win.gfs": {"characters/bigband.snd-wav": CHOSEN, "characters/bigband_alt1.snd-wav": None},
         "characters_jp-win.gfs": {"characters/bigband.snd-wav_jpvoice": CHOSEN}}


def _find(bank, cue):
    end = bank.index(b"RIFF")
    key = struct.pack("<II", cue, cue)
    if bank.count(key, 0, end) != 1:
        raise ValueError(f"Sound cue {cue:08x} not found once")
    return bank.index(key)


def general_entries(bank, cue, following):
    """The entries of a cue's last group, which has no condition. ``following`` is the next cue's id."""
    start, end = _find(bank, cue), _find(bank, following)
    for count in range(1, 33):
        at = end - count * ENTRY - 2
        if at <= start:
            break
        entries = [bank[at + 2 + i * ENTRY:at + 2 + (i + 1) * ENTRY] for i in range(count)]
        weights = [struct.unpack_from("<f", e, WEIGHT)[0] for e in entries]
        if bank[at:at + 2] == bytes([0, count]) and abs(sum(weights) - 1) < 0.01 and all(
                e[WEIGHT + 4:WAVE] == b"\x00\x01\x01\0\0\0" for e in entries):
            return entries
    raise ValueError("Sound cue has no general group")


def wave_of(entry):
    return struct.unpack_from("<I", entry, WAVE)[0]


def add_cue(bank, new, source, waves=None):
    """``bank`` with cue ``new`` right before ``source``, playing ``waves`` (default: all) of its general lines equally."""
    entries = general_entries(bank, source, source + 1)
    if waves is not None:
        entries = [e for e in entries if wave_of(e) in waves]
        if [wave_of(e) for e in entries] != sorted(waves):
            raise ValueError("Sound cue lines changed")
    if new != source - 1 or bank.count(struct.pack("<I", new), 0, bank.index(b"RIFF")):
        raise ValueError("Sound cue id is taken or out of order")
    weight = struct.pack("<f", 1 / len(entries))
    entries = [e[:WEIGHT] + weight + e[WEIGHT + 4:] for e in entries]
    cue = struct.pack("<III", new, new, 1) + bytes([0, len(entries)]) + b"".join(entries)
    at = _find(bank, source)
    return struct.pack("<I", struct.unpack_from("<I", bank)[0] + 1) + bank[4:at] + cue + bank[at:]


def read_bank(archive, name):
    entry, = [e for e in fs.read_gfs_table(archive)[1] if e["name"] == name]
    with archive.open("rb") as source:
        source.seek(entry["offset"])
        return source.read(entry["size"])


def jet_line_tables(game):
    """(archive, asset, bank size, cue table, cue table with the new cue) for each bank, for a package."""
    tables = []
    for archive, banks in BANKS.items():
        for name, waves in banks.items():
            old = read_bank(Path(game) / "data01" / archive, name)
            new = add_cue(old, JET_LINES, WIN_LINES, waves)
            at, new_at = old.index(b"RIFF"), new.index(b"RIFF")
            if old[at:] != new[new_at:]:
                raise ValueError("Only the cue table may change")
            tables.append((archive.removesuffix(".gfs"), name, len(old), old[:at], new[:new_at]))
    return tables


# Sound changes a package change can name in "sounds".
PACKAGED = {"jet-lines": jet_line_tables}


def stage_jet_lines(stock, runner):
    """Give a test copy its own sound archives with the new cue. The shared originals are only read."""
    import hashlib
    stock, runner = Path(stock), Path(runner)
    for archive, banks in BANKS.items():
        source, target = stock / "data01" / archive, runner / "data01" / archive
        changes = {}
        for name, waves in banks.items():
            old = read_bank(source, name)
            changes[name] = hashlib.sha256(old).digest(), add_cue(old, JET_LINES, WIN_LINES, waves)
        if target.stat().st_size == source.stat().st_size + sum(
                len(new) for _, new in changes.values()) - sum(
                e["size"] for e in fs.read_gfs_table(source)[1] if e["name"] in changes) and all(
                read_bank(target, name) == new for name, (_, new) in changes.items()):
            continue                                              # already there
        pending = target.with_name(archive + ".pending")
        pending.unlink(missing_ok=True)
        try:
            fs.rebuild_gfs(source, pending, changes)
            fs.verify_gfs(source, pending, changes)
            os.replace(pending, target)                           # drops the shared link, never writes through it
        finally:
            pending.unlink(missing_ok=True)
        if (runner / "data02" / archive).exists():
            (runner / "data02" / archive).unlink()
            shutil.copy2(target, runner / "data02" / archive)
