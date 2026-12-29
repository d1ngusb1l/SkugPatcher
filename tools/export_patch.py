"""Export one optional SkugMoves switch from stock fighter data, without a package."""
import argparse
from pathlib import Path
import re
import sys
import zlib

import foit

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "patcher"))
import compile_preset
import export_mod
import installed_bases
import patch_edits
import patch_conflicts
import stage_stun
from discover_hits import default_reader, load_reader


def export_patch(game, character, name, output, build, *, label=None, title="", patches=None,
                 fail_on_conflict=False, report=None):
    """Call build(asset) on stock and each installed base for fighter bytes or stage edits."""
    if not re.fullmatch(r"[a-z0-9_]+", character) or not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", name):
        raise ValueError("Use a lowercase fighter and a patch ID with letters, digits, _ or -")
    path = Path(output) / f"{character}.{name}.patch"
    reader = load_reader(default_reader())
    asset = compile_preset.Asset(reader, Path(game), character)
    folder = Path(game) / "mods/SkugMoves/patches" if patches is None else patches
    shared, layouts, installed = {}, [], {}
    if folder is not False and (patches is not None or folder.is_dir()):
        layouts = list(installed_bases.variants(Path(folder), character, asset.foit, shared, installed))
    else:
        if fail_on_conflict:
            raise ValueError("Conflict checking requires an installed patches folder. Use --patches FOLDER")
        print("Conflict check skipped (no patches folder selected)", file=sys.stderr)
    findings = []
    for filename, (patch_id, _) in installed.items():
        if patch_id == name:
            findings.append(f"{filename} | duplicate switch ID {character}.{name}")
        elif filename.casefold() == path.name.casefold():
            findings.append(f"{filename} | duplicate filename")
    parts, collisions = {}, {}
    for key, data in [("", asset.foit), *layouts]:
        try:
            variant = asset.with_foit(data) if key else asset
            variant.base_key = key
            crc = zlib.crc32(data)
            parts[crc] = make_part(variant, build, sorted(shared.get(crc, ())))
            others = ((filename, edits[crc]) for filename, (_, edits) in installed.items() if crc in edits)
            reasons = {}
            for filename, detail in patch_conflicts.conflicts(data, parts[crc], others, reasons):
                findings.append(f"{filename} | {key or 'stock'} | {detail}")
            for filename, examples in reasons.items():
                patch_id = installed[filename][0]
                if patch_id != name:
                    collisions.setdefault(patch_id, {})[key] = examples
        except (ValueError, KeyError, IndexError) as exc:
            raise ValueError(f"Cannot build on {key or 'stock'}: {exc}") from exc
    if report is not None:
        report.extend(findings)
    for finding in findings:
        print(f"Conflict | {finding}", file=sys.stderr)
    if findings and fail_on_conflict:
        raise ValueError(f"{len(findings)} conflict(s). No patch written")
    if installed and not findings:
        print("No edit conflicts found on matching installed layouts", file=sys.stderr)
    clashes = patch_conflicts.window_clashes(collisions, len(parts))
    change = dict(name=name, label=label or name, title=title, default=False, clashes=clashes)
    data = export_mod.make_patch_file(change, 10000, {character: ([], parts)})
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as stream:
        stream.write(data)
    if clashes:
        print(f"Embedded {len(clashes)} patch window conflict rule(s)", file=sys.stderr)
    print(f"Fighter layouts built: {len(parts)} (including stock)", file=sys.stderr)
    return path


def make_part(asset, build, places):
    old = asset.foit
    result = build(asset)
    if isinstance(result, dict):
        patch = {"version": 1, "foitSha256": asset.sha256, "edits": [], **result}
        result = stage_stun.stage(asset.reader, old, asset.art_size, patch)
    if not isinstance(result, (bytes, bytearray)):
        raise ValueError("Expected fighter bytes or a dictionary of stage edits")
    new = bytes(result)
    if new == old:
        raise ValueError("No changes to export")
    foit.Foit(new)
    part = patch_edits.split(old, patch_edits.edits(old, new), places)
    if patch_edits.combine(old, [part]) != new:
        raise ValueError("Patch did not reproduce the edited fighter")
    return part


def archive_builder(path, character):
    """Transfer named edits only when they reproduce the entire archive change."""
    target = foit.load(path, character)
    edits = None

    def build(asset):
        nonlocal edits
        if not asset.base_key:
            return target.data
        if edits is None:
            stock = foit.load(asset.game / "data01/characters-foits.gfs", character)
            values = {key: value for key, _, _, value in target.values()}
            edits = [(key, value, values[key]) for key, _, _, value in stock.values()
                     if key in values and value != values[key]]
            if foit.edited(stock, edits) != target.data:
                raise ValueError("Archive contains unnamed changes. Use a Python callback or --stock-only")
        return foit.edited(foit.Foit(asset.foit), edits)
    return build


def presets(paths, character):
    """Combine preset files in argument order into one stock-based change."""
    # Like the package compiler, validate preset hashes against stock once.
    # The stager resolves the compiled selectors on each actual layout.
    combined = {}

    def build(asset):
        if asset.base_key:
            return combined
        combined.clear()
        for path in paths:
            preset = compile_preset.load_preset(path)
            if preset["character"] not in (character, "*"):
                raise ValueError(f"{path} is not for {character}")
            preset = {**preset, "character": character}
            compiled, mismatch = compile_preset.compile_preset(asset.reader, asset.game, preset)
            if mismatch:
                raise ValueError(f"{path} expects another stock FOIT")
            for key, values in compiled.items():
                if isinstance(values, list):
                    combined.setdefault(key, []).extend(values)
        return combined
    return build


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("game", type=Path, help="Game folder with stock data01")
    parser.add_argument("character")
    parser.add_argument("name", help="Unique patch ID")
    parser.add_argument("-o", "--output", type=Path, default=Path("patches"))
    parser.add_argument("--label")
    parser.add_argument("--title", default="")
    parser.add_argument("--fail-on-conflict", action="store_true",
                        help="Require installed patches and stop before writing if any conflict is found")
    bases = parser.add_mutually_exclusive_group()
    bases.add_argument("--patches", type=Path, help="Installed SkugMoves patches directory")
    bases.add_argument("--stock-only", action="store_true", help="Skip installed base variants")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--set", action="append", nargs=3, metavar=("PATH", "OLD", "NEW"),
                        help="Repeat for multiple foit.py value edits")
    source.add_argument("--preset", type=Path, action="append", help="Repeat to bundle several presets")
    source.add_argument("--from-gfs", type=Path, help="Take this fighter from an edited archive")
    args = parser.parse_args(argv)
    try:
        if args.preset:
            build = presets(args.preset, args.character)
        elif args.from_gfs:
            build = archive_builder(args.from_gfs, args.character)
        else:
            def build(asset):
                return foit.edited(foit.Foit(asset.foit), args.set)
        print(export_patch(args.game, args.character, args.name, args.output, build,
                           label=args.label, title=args.title, patches=False if args.stock_only else args.patches,
                           fail_on_conflict=args.fail_on_conflict))
    except (OSError, ValueError, KeyError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
