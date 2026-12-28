"""Run one staged patch through a ReplayLab worker replay with an actor dump.

Stages the patch as a full character archive, installs it as the private
characters-foits.gfs of a dedicated worker runtime (data01 and data02, which
must already be private files, not hard links to the stock install), stages
the replay fixture, and runs build/replaylab/rlrun.exe worker with
REPLAYLAB_PROBE_DUMP. Pass --stock to install the unmodified archive.
Prints the probe folder for compare_contact.py. Run from a normal desktop
session: sandboxed launches stalled on a black window on this machine.
"""

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "patcher"))
from discover_hits import default_reader, load_reader
from stage_stun import locate_character, stage_selection

WORKSPACE = Path(__file__).resolve().parents[2]
ARCHIVE = "characters-foits.gfs"


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def install(archive, runtime):
    expected = sha256(archive)
    for folder in ("data01", "data02"):
        target = runtime / folder / ARCHIVE
        if not target.is_file() or os.stat(target).st_nlink != 1:
            raise ValueError(f"{target} must be a private file in a dedicated worker runtime")
        pending = target.with_suffix(".pending")
        shutil.copyfile(archive, pending)
        pending.replace(target)
        if sha256(target) != expected:
            raise ValueError(f"Installed archive hash mismatch: {target}")
    return expected


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runtime", type=Path, help="Dedicated worker runtime, e.g. runtime/skug-jab-paired")
    parser.add_argument("replay", type=Path, help="Numbered replay .ini")
    parser.add_argument("--character", help="FOIT asset name for --patch")
    parser.add_argument("--patch", type=Path, help="Patch JSON to stage")
    parser.add_argument("--stock", action="store_true", help="Install the stock archive instead")
    parser.add_argument("--game", type=Path, default=WORKSPACE / "runtime" / "fresh-install")
    parser.add_argument("--reader", type=Path, default=default_reader())
    parser.add_argument("--watchdog", type=int, default=600)
    args = parser.parse_args()
    if args.stock == bool(args.patch and args.character):
        parser.error("Pass either --stock or both --character and --patch")
    try:
        runtime = args.runtime.resolve(strict=True)
        if runtime == args.game.resolve():
            raise ValueError("Use a dedicated worker runtime, not the stock install")
        reader = load_reader(args.reader)
        work = Path(tempfile.mkdtemp(prefix="ab-", dir=WORKSPACE / "build"))
        if args.stock:
            archive = locate_character(reader, args.game / "data01", "filia")[0]
        else:
            archive = work / "patched.gfs"
            stage_selection(reader, args.game / "data01", [(args.character, args.patch)], archive, True)
            shutil.copyfile(args.patch, work / "patch.json")
        installed = install(archive, runtime)
        staged = subprocess.run(
            [sys.executable, str(WORKSPACE / "ReplayLab/scripts/stage-worker-fixtures.py"), str(args.replay)],
            check=True, capture_output=True, text=True,
        ).stdout.strip().splitlines()[-1]
        probe = Path(staged).parent
        (probe / "ab-run.json").write_text(json.dumps({
            "archiveSha256": installed, "stock": args.stock,
            "patch": None if args.stock else json.loads(args.patch.read_text(encoding="utf-8-sig")),
            "runtime": str(runtime),
        }, indent=2), encoding="utf-8")
        environment = dict(os.environ, REPLAYLAB_PROBE_DUMP=str(probe / "actors.bin"))
        result = subprocess.run(
            [str(WORKSPACE / "build/replaylab/rlrun.exe"), "worker", "--manifest", staged,
             "--runtime", str(runtime), "--watchdog", str(args.watchdog)],
            env=environment, capture_output=True, text=True,
        )
        print(result.stdout.strip())
        if result.returncode != 0:
            raise ValueError(f"Worker run failed with exit code {result.returncode}")
        shutil.rmtree(work)
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        print(f"A/B run failed: {error}", file=sys.stderr)
        return 1
    print(probe)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
