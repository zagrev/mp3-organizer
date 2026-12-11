"""Plan and perform moves of learning tracks and PDFs into per-song folders."""

from __future__ import annotations

import re
import shutil
from collections import Counter
from dataclasses import dataclass
from difflib import SequenceMatcher
from pathlib import Path

from .parser import ParsedName, _part_folder as part_folder, key, parse_filename

_INVALID_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
CANONICAL_MATCH_THRESHOLD = 0.9
MIN_CANONICAL_KEY_LENGTH = 8


@dataclass
class PlannedMove:
    source: Path
    destination: Path | None
    parsed: ParsedName | None = None
    skip_reason: str | None = None
    will_overwrite: bool = False


def safe_name(name: str) -> str:
    """Make a name valid as a Windows/macOS/Linux path component."""
    return _INVALID_CHARS.sub("", name).strip().rstrip(".").strip()


def _find_files(input_dir: Path, suffix: str, recursive: bool, exclude: Path | None) -> list[Path]:
    candidates = input_dir.rglob("*") if recursive else input_dir.glob("*")
    files = []
    for path in candidates:
        if not path.is_file() or path.suffix.lower() != suffix:
            continue
        if exclude is not None and path.resolve().is_relative_to(exclude.resolve()):
            continue
        files.append(path)
    return sorted(files)


def find_mp3s(input_dir: Path, recursive: bool = True, exclude: Path | None = None) -> list[Path]:
    return _find_files(input_dir, ".mp3", recursive, exclude)


def _ancestors(path: Path, root: Path) -> list[Path]:
    """Folders between the file and the input root (exclusive), nearest first."""
    folders = []
    parent = path.parent
    while parent != root and root in parent.parents:
        folders.append(parent)
        parent = parent.parent
    return folders


def _clean_folder_name(name: str) -> bool:
    letters = [c for c in name if c.isalpha()]
    return bool(letters) and "_" not in name and not name[0].isdigit() and not all(c.isupper() for c in letters)


def _canonical_titles(
    titles: list[str], fuzzy: set[str], existing: list[str], key_dirs: dict[str, set[Path]] | None = None
) -> dict[str, str]:
    """Map title variants to one spelling.

    Titles with the same letters ("In the Good Old Summer Time") always merge,
    adopting a cleanly named existing output folder when there is one. Titles
    read from filenames (``fuzzy``) also merge into near-identical spellings
    and longer titles they abbreviate ("Angels From the Realm"). Titles
    sharing a folder are versions ("Home For The Holidays New with Tag"),
    not abbreviations. ``key_dirs`` maps title keys to their source folders.
    """
    key_dirs = key_dirs or {}
    counts = Counter(titles)
    by_key: dict[str, str] = {}
    for title in sorted(set(titles), key=lambda t: (-counts[t], t)):
        by_key.setdefault(key(title), title)
    key_counts: Counter[str] = Counter(key(t) for t in titles)
    for name in sorted(existing):
        if key(name) in by_key and _clean_folder_name(name):
            by_key[key(name)] = name

    targets = [k for k, t in by_key.items() if "(" not in t and " - " not in t]

    def better(target: str, source: str) -> bool:
        if len(target) != len(source):
            return len(target) > len(source)
        return (key_counts[target], -len(target), target) > (key_counts[source], -len(source), source)

    step: dict[str, str] = {}
    for title in set(titles):
        title_key = key(title)
        if title not in fuzzy or len(title_key) < MIN_CANONICAL_KEY_LENGTH:
            continue
        best: tuple[float, str] | None = None
        for target in targets:
            if target == title_key or not better(target, title_key):
                continue
            ratio = max(
                SequenceMatcher(None, title_key, target).ratio(),
                SequenceMatcher(None, title_key, target[: len(title_key)]).ratio()
                if not key_dirs.get(title_key, set()) & key_dirs.get(target, set()) else 0.0,
            )
            if ratio >= CANONICAL_MATCH_THRESHOLD and (best is None or ratio > best[0]):
                best = (ratio, target)
        if best:
            step[title_key] = best[1]

    mapping: dict[str, str] = {}
    for title in set(titles):
        current, seen = key(title), set()
        while current in step and current not in seen:
            seen.add(current)
            current = step[current]
        mapping[title] = by_key[current]
    return mapping


def plan_moves(input_dir: Path, output_dir: Path, recursive: bool = True, overwrite: bool = False) -> list[PlannedMove]:
    input_dir = input_dir.resolve()
    output_dir = output_dir.resolve()
    exclude = output_dir if output_dir != input_dir else None
    files = [path.resolve() for path in find_mp3s(input_dir, recursive, exclude)]
    pdf_files = [path.resolve() for path in _find_files(input_dir, ".pdf", recursive, exclude)]
    all_files = files + pdf_files
    ancestors = {path: _ancestors(path, input_dir) for path in all_files}
    names = {path: [folder.name for folder in ancestors[path]] for path in all_files}
    categories = {"archived music": "Archived Music", "christmas": "Christmas"}
    destination_roots: dict[Path, Path] = {}
    for path in all_files:
        category_names: list[str] = []
        for folder in [input_dir, *reversed(ancestors[path])]:
            category = categories.get(folder.name.casefold())
            if category and category not in category_names:
                category_names.append(category)
        destination_roots[path] = output_dir.joinpath(*category_names)

    # Folders that a file directly inside names as the song title also title
    # nested files such as "Slow Tracks/full_mix-very slow keychange.mp3". A
    # category folder such as "Christmas" is never named by its own files.
    title_folders: set[Path] = set()
    exact_folders: set[Path] = set()
    for path in files:
        parsed = parse_filename(path.stem, names[path])
        if parsed and parsed.title_folder:
            folder = next(f for f in ancestors[path] if f.name == parsed.title_folder)
            nearest = next((f for f in ancestors[path] if not part_folder(f.name)), None)
            if folder != nearest:
                continue
            title_folders.add(folder)
            if parsed.exact_folder:
                exact_folders.add(folder)

    parsed_files = {
        path: parse_filename(
            path.stem,
            names[path],
            [f.name for f in ancestors[path] if f in title_folders],
            [f.name for f in ancestors[path] if f in exact_folders],
        )
        for path in files
    }

    # Files that inherit a folder's title follow the title their siblings
    # spelled out, e.g. "A Dream is a Wish Your Heart Makes".
    sibling_titles: dict[Path, Counter[str]] = {}
    for path, parsed in parsed_files.items():
        if parsed and parsed.title_folder and not parsed.inherited:
            folder = next(f for f in ancestors[path] if f.name == parsed.title_folder)
            sibling_titles.setdefault(folder, Counter())[parsed.title] += 1
    for path, parsed in parsed_files.items():
        if parsed and parsed.inherited:
            folder = next(f for f in ancestors[path] if f.name == parsed.title_folder)
            if folder in sibling_titles:
                parsed.title = sibling_titles[folder].most_common(1)[0][0]

    canonical_by_root: dict[Path, dict[str, str]] = {}
    for root in {destination_roots[path] for path in files}:
        group = {path: parsed for path, parsed in parsed_files.items() if destination_roots[path] == root and parsed}
        fuzzy = {parsed.title for parsed in group.values() if parsed.title_folder is None}
        existing = [p.name for p in root.iterdir() if p.is_dir()] if root.is_dir() else []
        key_dirs: dict[str, set[Path]] = {}
        for path, parsed in group.items():
            key_dirs.setdefault(key(parsed.title), set()).add(path.parent)
        canonical_by_root[root] = _canonical_titles([parsed.title for parsed in group.values()], fuzzy, existing, key_dirs)

    planned: list[PlannedMove] = []
    claimed: set[str] = set()

    def add_plan(path: Path, parsed: ParsedName | None) -> None:
        if parsed is None or not safe_name(parsed.title):
            planned.append(PlannedMove(path, None, parsed, "could not determine song title"))
            return

        destination = destination_roots[path] / safe_name(parsed.title) / f"{safe_name(parsed.filename)}{path.suffix.lower()}"
        claim = str(destination).casefold()
        exists = destination.exists() or destination.is_symlink()
        if destination == path or (exists and destination.is_file() and destination.samefile(path)):
            reason = "already organized"
        elif claim in claimed:
            reason = "another file in this run uses the same destination"
        elif exists and (not overwrite or destination.is_symlink() or not destination.is_file()):
            reason = "destination already exists"
        else:
            reason = None
            claimed.add(claim)
        planned.append(PlannedMove(path, destination, parsed, reason, will_overwrite=exists and reason is None))

    for path in files:
        parsed = parsed_files[path]
        if parsed is not None:
            canonical = canonical_by_root[destination_roots[path]]
            parsed.title = canonical.get(parsed.title, parsed.title)
        add_plan(path, parsed)

    # A folder with tracks for only one song supplies that song's title to PDFs
    # such as "Score.pdf"; collection folders with several songs do not.
    folder_songs: dict[tuple[Path, Path], set[str]] = {}
    for move in planned:
        if move.parsed is None or move.destination is None:
            continue
        root = destination_roots[move.source]
        folders = list(ancestors[move.source])
        input_key = key(input_dir.name)
        if len(input_key) >= MIN_CANONICAL_KEY_LENGTH and key(move.parsed.title).startswith(input_key):
            folders.append(input_dir)
        for folder in folders:
            if folder.name.casefold() not in categories:
                folder_songs.setdefault((root, folder), set()).add(move.parsed.title)

    pdf_title_folders = set(title_folders)
    pdf_exact_folders = set(exact_folders)
    for path in pdf_files:
        parsed = parse_filename(path.stem, names[path])
        if parsed and parsed.title_folder:
            folder = next(f for f in ancestors[path] if f.name == parsed.title_folder)
            nearest = next((f for f in ancestors[path] if not part_folder(f.name)), None)
            if folder == nearest:
                pdf_title_folders.add(folder)
                if parsed.exact_folder:
                    pdf_exact_folders.add(folder)

    for path in pdf_files:
        root = destination_roots[path]
        canonical = canonical_by_root.get(root, {})
        titles_by_key = {key(title): title for title in canonical.values()}
        folders = [*ancestors[path], input_dir]
        song_folder = next(
            (folder for folder in folders if len(folder_songs.get((root, folder), set())) == 1),
            None,
        )
        known_folders = set(pdf_title_folders)
        if song_folder is not None:
            known_folders.add(song_folder)
        parsed = parse_filename(
            path.stem,
            [f.name for f in folders],
            [f.name for f in folders if f in known_folders],
            [f.name for f in folders if f in pdf_exact_folders],
        )
        if (
            parsed and song_folder is None and parsed.title_folder is None
            and path.parent != input_dir and path.parent.name.casefold() not in categories
            and path.parent.name.casefold() not in {"tags", "scores", "sheet music"}
            and key(parsed.title) not in titles_by_key and not folder_songs.get((root, path.parent))
        ):
            parsed = parse_filename(
                path.stem,
                [f.name for f in folders],
                [f.name for f in folders if f in known_folders or f == path.parent],
                [f.name for f in folders if f in pdf_exact_folders],
            )
        if parsed and song_folder:
            song_title = next(iter(folder_songs[(root, song_folder)]))
            if not key(song_title).startswith(key(parsed.title)) and not parsed.inherited:
                detail = parsed.title
                if detail.casefold().startswith(song_title.casefold() + " "):
                    detail = detail[len(song_title):].strip()
                parsed.leftovers.insert(0, detail)
            parsed.title = song_title
        elif parsed:
            parsed.title = titles_by_key.get(key(parsed.title), parsed.title)
        add_plan(path, parsed)

    return planned


def apply_moves(planned: list[PlannedMove], copy: bool = False, overwrite: bool = False) -> int:
    """Move (or copy, keeping the source) each planned file; return the count."""
    moved = 0
    for move in planned:
        if move.skip_reason or move.destination is None:
            continue
        move.destination.parent.mkdir(parents=True, exist_ok=True)
        if move.destination.is_symlink() or (
            move.destination.exists() and (not overwrite or not move.destination.is_file())
        ):
            raise FileExistsError(f"Destination already exists: {move.destination}")
        if move.destination.exists() and move.destination.samefile(move.source):
            raise shutil.SameFileError(f"Source and destination are the same file: {move.source}")
        if copy:
            shutil.copy2(move.source, move.destination)
        else:
            shutil.move(str(move.source), str(move.destination))
        moved += 1
    return moved
