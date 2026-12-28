"""Read Filia's loaded jab candidates from a pinned local Skullgirls runner."""

import argparse
from contextlib import contextmanager
import ctypes
from ctypes import wintypes
import hashlib
import json
from pathlib import Path
import sys

from actor_layout import EXECUTABLE_SHA256 as EXE_HASH


@contextmanager
def verified_reader(pid, expected_exe):
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.QueryFullProcessImageNameW.argtypes = [
        wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)
    ]
    kernel.ReadProcessMemory.argtypes = [
        wintypes.HANDLE, ctypes.c_void_p, ctypes.c_void_p,
        ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t),
    ]
    psapi = ctypes.WinDLL("psapi", use_last_error=True)
    psapi.EnumProcessModulesEx.argtypes = [
        wintypes.HANDLE, ctypes.POINTER(wintypes.HMODULE),
        wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), wintypes.DWORD,
    ]
    process = kernel.OpenProcess(0x0410, False, pid)
    if not process:
        raise ctypes.WinError(ctypes.get_last_error())

    def read(address, size):
        if not address:
            raise ValueError("The requested game object has not been loaded")
        result = (ctypes.c_ubyte * size)()
        received = ctypes.c_size_t()
        if not kernel.ReadProcessMemory(process, address, result, size, ctypes.byref(received)):
            raise ctypes.WinError(ctypes.get_last_error())
        if received.value != size:
            raise ValueError("Read of game data was incomplete")
        return bytes(result)

    def word(address, size=4):
        return int.from_bytes(read(address, size), "little")

    try:
        path = ctypes.create_unicode_buffer(32768)
        length = wintypes.DWORD(len(path))
        if not kernel.QueryFullProcessImageNameW(process, 0, path, ctypes.byref(length)):
            raise ctypes.WinError(ctypes.get_last_error())
        exe = Path(path.value).resolve()
        if exe != expected_exe.resolve() or exe.name.lower() != "skullgirls.exe":
            raise ValueError("PID does not belong to the specified Skullgirls runner")
        if hashlib.sha256(exe.read_bytes()).hexdigest() != EXE_HASH:
            raise ValueError("Unsupported executable hash")
        base = wintypes.HMODULE()
        needed = wintypes.DWORD()
        if not psapi.EnumProcessModulesEx(
            process, ctypes.byref(base), ctypes.sizeof(base), ctypes.byref(needed), 1
        ):
            raise ctypes.WinError(ctypes.get_last_error())

        yield read, word, base.value
    finally:
        kernel.CloseHandle(process)


def inspect(pid, expected_exe):
    with verified_reader(pid, expected_exe) as (read, word, base):
        # Pinned-build paths from research/attack-data/Live.ps1 and Set-FiliaJab.ps1.
        root = word(base + 0x85EA4C)
        status = word(root + 0x168) if root else None
        result = {"pid": pid, "exeSha256": EXE_HASH, "gameStatus": status, "jabs": []}
        if status != 4:
            return result
        actor = word(root + 0x5E8)
        if not actor:
            return result
        name = read(actor + 0x310, 32).split(b"\0", 1)[0].decode("ascii", errors="replace")
        result["slotZeroCharacter"] = name
        if name != "Filia":
            return result
        table = word(actor + 0x2EC)
        start, end = word(table), word(table + 4)
        if end - start != 529 * 4:
            raise ValueError("Unexpected Filia move table")
        for state, frame_count, frame_index in ((97, 16, 7), (98, 12, 3)):
            move = word(start + 4 * state)
            timeline = word(move + 0x10)
            if word(move, 2) != state or word(timeline + 12, 2) != frame_count:
                raise ValueError("Move identity changed")
            frame = word(word(timeline) + 4 * frame_index)
            hit = word(word(frame + 16))
            raw = read(hit, 48)
            if raw[19] != 3 or raw[16:18] != b"\x07\x00" or raw[44:48] != b"\x1c\xc7\xb1\x3f":
                raise ValueError("Hit descriptor identity changed")
            result["jabs"].append({
                "stateId": state,
                "frame": frame_index,
                "stunCandidate": int.from_bytes(raw[8:10], "little"),
                "damage": int.from_bytes(raw[12:14], "little"),
            })
        if word(base + 0x85EA4C) != root or word(root + 0x5E8) != actor:
            raise ValueError("Match changed during sampling")
        return result
def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pid", type=int)
    parser.add_argument("exe", type=Path)
    args = parser.parse_args()
    try:
        print(json.dumps(inspect(args.pid, args.exe), indent=2))
    except (ValueError, OSError) as error:
        print(f"Jab inspection failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
