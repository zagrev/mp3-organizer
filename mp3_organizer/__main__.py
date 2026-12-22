"""Command-line interface: python -m mp3_organizer INPUT OUTPUT [--dry-run] [--copy]."""

from __future__ import annotations

import argparse
import sys
from collections import Counter
from pathlib import Path

from .organizer import apply_moves, plan_moves


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="mp3-organizer",
        description=(
            "Move (or copy) MP3 learning tracks and PDFs into OUTPUT/<Song Title>/"
            "<Song Title> - <Vocal Part> - <details>.<extension>"
        ),
    )
    parser.add_argument("input", type=Path, help="folder to search for MP3 and PDF files")
    parser.add_argument("output", type=Path, help="folder to move organized files into")
    parser.add_argument("--dry-run", action="store_true", help="show planned moves without changing files")
    parser.add_argument("--no-recursive", dest="recursive", action="store_false", help="do not search subfolders")
    parser.add_argument("--copy", action="store_true", help="copy files, leaving the originals in place")
    parser.add_argument("--overwrite", action="store_true", help="replace existing destination files")
    parser.add_argument(
        "--containers-file",
        type=Path,
        help="UTF-8 file listing container folder names, one per line; replaces the defaults",
    )
    argv = sys.argv[1:] if argv is None else argv
    # Windows PowerShell 5.1 passes 'C:\A B\' as "C:\A B\", where \" escapes
    # the closing quote and merges the following arguments (even --dry-run)
    # into this one. Paths cannot contain quotes, so refuse rather than guess.
    if any('"' in arg for arg in argv):
        parser.error(
            "an argument contains a double quote, which usually means a quoted path "
            "ended in a backslash and merged with the arguments after it. "
            "Remove the trailing backslash, e.g. 'C:\\Music\\Learning Tracks'."
        )
    args = parser.parse_args(argv)

    if not args.input.is_dir():
        parser.error(f"input folder does not exist: {args.input}")

    try:
        planned = plan_moves(
            args.input,
            args.output,
            args.recursive,
            overwrite=args.overwrite,
            containers_file=args.containers_file,
        )
    except ValueError as error:
        parser.error(f"container configuration error: {error}")
    input_root = args.input.resolve()
    output_root = args.output.resolve()
    skipped_by_reason: Counter[str] = Counter()
    for move in planned:
        source = move.source.relative_to(input_root)
        if move.skip_reason:
            skipped_by_reason[move.skip_reason] += 1
            destination = f"  ->  {move.destination.relative_to(output_root)}" if move.destination is not None else ""
            print(f"SKIP  {source}{destination}  ({move.skip_reason})")
        else:
            suffix = "  (overwrite)" if move.will_overwrite else ""
            print(f"{'COPY' if args.copy else 'MOVE'}  {source}  ->  {move.destination.relative_to(output_root)}{suffix}")

    skipped = sum(skipped_by_reason.values())
    overwrites = sum(move.will_overwrite for move in planned)
    if args.dry_run:
        verb = "copied" if args.copy else "moved"
        eligible = len(planned) - skipped
        print(
            f"\nDry run: {eligible:,} file(s) would be {verb} "
            f"({overwrites:,} existing destination(s) would be overwritten), "
            f"{skipped:,} skipped."
        )
    else:
        moved = apply_moves(planned, copy=args.copy, overwrite=args.overwrite)
        print(
            f"\n{'Copied' if args.copy else 'Moved'} {moved:,} file(s), "
            f"overwrote {overwrites:,} existing destination(s), "
            f"skipped {skipped:,}."
        )

    if skipped_by_reason:
        print("Skipped by reason:")
        for reason, count in sorted(skipped_by_reason.items()):
            print(f"  {count:,}: {reason}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
