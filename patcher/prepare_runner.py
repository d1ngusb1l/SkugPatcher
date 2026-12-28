"""Prepare a fresh local SkullLoader runner that starts with a staged roster profile."""

import argparse
import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

from discover_hits import default_reader, load_reader
from stage_stun import locate_character, roster_selections, stage_selection


REQUIRED = ("SkullGirls.exe", "CoreMessaging.dll", "steam_api.dll")
OPTIONAL = ("dolapi32.dll", "nvdaControllerClient32.dll",
            "SAAPI32.dll", "Tolk.dll", "steam_appid.txt", "LOCALE.txt", "ProgressionInit.txt")
ROOT = Path(__file__).resolve().parent.parent
ARCHIVES = ("characters-foits.gfs", "characters-foits-retail.gfs")


def link_assets(source, target, exclude=()):
    target.mkdir(exist_ok=True)
    for path in source.iterdir():
        if path.name.casefold() in exclude:
            continue
        destination = target / path.name
        if path.is_symlink():
            raise ValueError(f"Unsupported symbolic link in asset directory: {path.name}")
        if path.is_dir():
            link_assets(path, destination)
        elif path.is_file():
            os.link(path, destination)


def prepare(reader, game, profile, destination, *, undizzy=False):
    game, destination = game.resolve(), destination.resolve()
    if destination.exists() or game == destination or game in destination.parents:
        raise ValueError("Choose a new runner directory outside the source installation")
    if not destination.parent.is_dir():
        raise ValueError("Create the runner's parent directory first")
    for name in REQUIRED:
        if not (game / name).is_file():
            raise ValueError(f"Source SkullLoader installation is missing {name}")
    data = game / "data01"
    selections = roster_selections(reader, profile, allow_empty=True)
    if selections:
        archive, _, _ = locate_character(reader, data, selections[0][0])
    else:
        candidates = [data / name for name in ARCHIVES if (data / name).is_file()]
        if len(candidates) != 1:
            raise ValueError("Preparing a stock runner requires exactly one source character archive")
        archive = candidates[0]
    with tempfile.TemporaryDirectory(prefix="skug-prepare-", dir=destination.parent) as scratch:
        pending = Path(scratch) / "runner"
        pending.mkdir()
        for name in (*REQUIRED, *OPTIONAL):
            if (game / name).is_file():
                shutil.copy2(game / name, pending / name)
        for name in ("Salmon", "EmptySteamDepot"):
            if (game / name).is_dir():
                shutil.copytree(game / name, pending / name)
        if (game / "SGBeta").is_dir():
            link_assets(game / "SGBeta", pending / "SGBeta")
        # Share stock assets only. Keep both character archives private so a
        # data02 overlay cannot mask the patch or change the source's archive.
        link_assets(data, pending / "data01", {archive.name.casefold()})
        target = pending / "data01" / archive.name
        if selections:
            stage_selection(reader, data, selections, target, True)
        else:
            shutil.copy2(archive, target)
        (pending / "data02").mkdir()
        shutil.copy2(target, pending / "data02" / archive.name)
        (pending / "mods").mkdir()
        add_test_keys(pending)
        if undizzy:
            shutil.copy2(ROOT / "mod/undizzy_display.lua", pending / "mods/SkugUndizzyDisplay.lua")
        (pending / "skug-profile.json").write_text(json.dumps({
            "version": 1,
            "characters": [name for name, _ in selections],
            "archive": archive.name,
            "archiveSha256": reader.sha256_file(target),
            "source": str(game),
            "profile": str(profile.resolve()),
        }, indent=2) + "\n", encoding="utf-8")
        pending.rename(destination)


def add_test_keys(runner):
    """Every test copy gets the game's debug keys (0 stop, - slower or one frame, = faster)."""
    if (runner / "mods").is_dir():
        shutil.copy2(ROOT / "mod/test_runner_keys.lua", runner / "mods/TestRunnerKeys.lua")


def private_path(path, *, file=False):
    info = path.lstat()
    if path.is_symlink() or getattr(info, "st_file_attributes", 0) & 0x400:
        raise ValueError(f"Expected a private runner path: {path.name}")
    if file and (not path.is_file() or info.st_nlink != 1):
        raise ValueError(f"Expected a private runner file: {path.name}")


def require_closed_runner(executable):
    if os.name != "nt":
        return

    class ProcessEntry(ctypes.Structure):
        _fields_ = [
            ("size", wintypes.DWORD), ("usage", wintypes.DWORD), ("pid", wintypes.DWORD),
            ("heap", ctypes.c_size_t), ("module", wintypes.DWORD), ("threads", wintypes.DWORD),
            ("parent", wintypes.DWORD), ("priority", wintypes.LONG), ("flags", wintypes.DWORD),
            ("name", wintypes.WCHAR * 260),
        ]

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    kernel.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    for enumerate_process in (kernel.Process32FirstW, kernel.Process32NextW):
        enumerate_process.argtypes = [wintypes.HANDLE, ctypes.POINTER(ProcessEntry)]
        enumerate_process.restype = wintypes.BOOL
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.QueryFullProcessImageNameW.argtypes = [
        wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD),
    ]
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    snapshot = kernel.CreateToolhelp32Snapshot(2, 0)
    if snapshot == ctypes.c_void_p(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        entry = ProcessEntry()
        entry.size = ctypes.sizeof(entry)
        more = kernel.Process32FirstW(snapshot, ctypes.byref(entry))
        while more:
            if entry.name.casefold() == executable.name.casefold():
                process = kernel.OpenProcess(0x1000, False, entry.pid)
                if not process:
                    if ctypes.get_last_error() != 87:  # process exited after snapshot
                        raise ValueError("Close Skullgirls before refreshing; its running copy could not be identified")
                else:
                    try:
                        path = ctypes.create_unicode_buffer(32768)
                        length = wintypes.DWORD(len(path))
                        if not kernel.QueryFullProcessImageNameW(process, 0, path, ctypes.byref(length)):
                            raise ValueError("Close Skullgirls before refreshing; its running copy could not be identified")
                        if Path(path.value).resolve() == executable:
                            raise ValueError("Close this local Skullgirls runner before refreshing it")
                    finally:
                        kernel.CloseHandle(process)
            more = kernel.Process32NextW(snapshot, ctypes.byref(entry))
        if ctypes.get_last_error() != 18:  # ERROR_NO_MORE_FILES
            raise ctypes.WinError(ctypes.get_last_error())
    finally:
        kernel.CloseHandle(snapshot)


def refresh(reader, game, profile, destination):
    """Rebuild from stock and replace a prepared runner's two private archives."""
    private_path(destination)
    game, destination = game.resolve(strict=True), destination.resolve(strict=True)
    if game == destination or game in destination.parents:
        raise ValueError("Refresh requires a dedicated runner outside the source installation")
    executable = destination / "SkullGirls.exe"
    require_closed_runner(executable)
    marker = destination / "skug-profile.json"
    private_path(marker, file=True)
    metadata = json.loads(marker.read_text(encoding="utf-8"))
    if not isinstance(metadata, dict) or metadata.get("version") != 1 or metadata.get("archive") not in ARCHIVES:
        raise ValueError("Destination is not a supported prepared runner")
    archive_name = metadata["archive"]
    if reader.sha256_file(game / "SkullGirls.exe") != reader.sha256_file(executable):
        raise ValueError("Source and prepared runner use different game executables")
    stock = game / "data01" / archive_name
    targets = [destination / folder / archive_name for folder in ("data01", "data02")]
    lock = destination / ".skug-refresh.lock"
    lock.open("xb").close()
    try:
        for target in targets:
            private_path(target.parent)
            private_path(target, file=True)
            if reader.sha256_file(target) != metadata.get("archiveSha256"):
                raise ValueError(f"{target.parent.name} archive has changed since preparation")
        selections = roster_selections(reader, profile, allow_empty=True)
        with tempfile.TemporaryDirectory(prefix="skug-refresh-", dir=destination) as scratch:
            pending = Path(scratch)
            staged = pending / "new.gfs"
            if selections:
                source, _, _ = locate_character(reader, game / "data01", selections[0][0])
                if source != stock:
                    raise ValueError("Refresh would change the runner's archive name")
                stage_selection(reader, game / "data01", selections, staged, True)
            else:
                shutil.copy2(stock, staged)
            replacements = [staged, pending / "new-data02.gfs", pending / marker.name]
            shutil.copy2(staged, replacements[1])
            replacements[2].write_text(json.dumps({
                "version": 1, "archive": archive_name,
                "archiveSha256": reader.sha256_file(staged),
                "characters": [name for name, _ in selections],
                "source": str(game),
                "profile": str(profile.resolve()),
            }, indent=2) + "\n", encoding="utf-8")
            destinations = [*targets, marker]
            backups = [pending / f"backup-{index}" for index in range(len(destinations))]
            for original, backup in zip(destinations, backups):
                shutil.copy2(original, backup)
            require_closed_runner(executable)
            replaced = 0
            try:
                for new, original in zip(replacements, destinations):
                    new.replace(original)
                    replaced += 1
            except OSError:
                for backup, original in zip(backups[:replaced], destinations[:replaced]):
                    backup.replace(original)
                raise
        add_test_keys(destination)
    finally:
        lock.unlink()


def launch_runner(destination):
    destination = destination.resolve(strict=True)
    executable = destination / "SkullGirls.exe"
    require_closed_runner(executable)
    return subprocess.Popen([str(executable)], cwd=destination)


def refresh_saved_profile(reader, destination):
    marker = destination / "skug-profile.json"
    private_path(marker, file=True)
    metadata = json.loads(marker.read_text(encoding="utf-8"))
    if not isinstance(metadata, dict) or metadata.get("version") != 1:
        raise ValueError("Destination is not a supported prepared runner")
    source, profile = metadata.get("source"), metadata.get("profile")
    if not all(isinstance(path, str) and Path(path).is_absolute() for path in (source, profile)):
        raise ValueError("Refresh this runner with a selected profile once to configure autoload")
    refresh(reader, Path(source), Path(profile), destination)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("game", type=Path, help="Existing SkullLoader installation")
    parser.add_argument("profile", type=Path, help="Roster profile with per-character JSON folders")
    parser.add_argument("destination", type=Path, help="Dedicated runner directory on the same drive")
    parser.add_argument("--reader", type=Path, default=default_reader())
    parser.add_argument("--launch", action="store_true", help="Launch the new runner for local play")
    parser.add_argument("--undizzy", action="store_true", help="Show undizzy below HITS in a new runner")
    parser.add_argument("--refresh", action="store_true", help="Reload an existing prepared runner after closing the game")
    args = parser.parse_args()
    try:
        if args.refresh and args.undizzy:
            parser.error("--undizzy requires a new runner. Refresh keeps the installed display.")
        reader = load_reader(args.reader)
        if args.refresh:
            refresh(reader, args.game, args.profile, args.destination)
        else:
            prepare(reader, args.game, args.profile, args.destination, undizzy=args.undizzy)
        print(f"Prepared local runner: {args.destination}")
        if args.launch:
            launch_runner(args.destination)
    except (OSError, ValueError, TypeError) as error:
        parser.exit(1, f"Runner preparation failed: {error}\n")


if __name__ == "__main__":
    main()
