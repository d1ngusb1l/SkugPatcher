"""Build a single-file development launcher without bundling game assets."""

import argparse
from pathlib import Path
import shutil
import tempfile
import zipapp

from discover_hits import load_reader


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--bundle-reader", type=Path,
                        help="Include foit_reader.py, so the package needs no other file")
    args = parser.parse_args()
    if args.bundle_reader is not None:
        try:
            load_reader(args.bundle_reader)
        except (OSError, ValueError) as error:
            parser.error(str(error))
    root = Path(__file__).resolve().parent
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as directory:
        staging = Path(directory)
        for name in ("compile_preset.py", "discover_hits.py", "edit_hits.py", "foit_structure.py", "frame_parts.py", "frame_scripts.py", "hit_fields.py", "hitgrab_model.py", "props_model.py",
                     "pose_preview.py", "prepare_runner.py", "stage_stun.py", "stun_model.py", "transition_edits.py", "stage_cache.py", "batch_edits.py"):
            shutil.copyfile(root / name, staging / name)
        if args.bundle_reader is not None:
            shutil.copyfile(args.bundle_reader, staging / "_skug_bundled_reader.py")
        with args.output.open("xb") as output:
            zipapp.create_archive(staging, output, main="edit_hits:main", compressed=True)
    print(args.output)


if __name__ == "__main__":
    main()
