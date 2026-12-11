"""Extract song title, vocal part and leftover details from learning-track filenames."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from difflib import SequenceMatcher

PART_ALIASES: dict[tuple[str, ...], str] = {
    ("full", "mix"): "Full Mix",
    ("fullmix",): "Full Mix",
    ("all", "parts"): "All",
    ("allparts",): "All",
    ("all",): "All",
    ("tenor",): "Tenor",
    ("lead",): "Lead",
    ("bari",): "Baritone",
    ("baritone",): "Baritone",
    ("bass",): "Bass",
}
_ALIASES_LONGEST_FIRST = sorted(PART_ALIASES.items(), key=lambda item: -len(item[0]))
# Suffixes recognized at the end of run-together names such as "soundofmusicbari".
_SUFFIX_PARTS = sorted(
    ((alias[0], name) for alias, name in PART_ALIASES.items() if len(alias) == 1 and alias[0] != "all"),
    key=lambda item: -len(item[0]),
)

TITLE_MATCH_THRESHOLD = 0.85
MIN_CONTAINED_KEY_LENGTH = 6


@dataclass
class ParsedName:
    title: str
    vocal_part: str | None = None
    leftovers: list[str] = field(default_factory=list)
    # The ancestor folder identified as the song, whether the filename names it
    # exactly, and whether the title was inherited from sibling files.
    title_folder: str | None = None
    exact_folder: bool = False
    inherited: bool = False

    @property
    def filename(self) -> str:
        pieces = [self.title, self.vocal_part, *self.leftovers]
        return " - ".join(piece for piece in pieces if piece)


@dataclass
class _Token:
    text: str
    segment: int
    paren: bool = False

    @property
    def key(self) -> str:
        return key(self.text)


def key(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


def clean_text(text: str) -> str:
    """Restore apostrophes and spaces that were replaced with underscores."""
    text = re.sub(r"\.mp3\b", "", text, flags=re.IGNORECASE)
    # "It_s", "Don_t", "You_ve" -> apostrophes; "Drivin_ Me" -> "Drivin' Me".
    text = re.sub(r"(?<=[A-Za-z])_(?=(?:s|t|ve|re|ll|d|m)(?![A-Za-z0-9]))", "'", text)
    text = re.sub(r"(?<=[A-Za-z])_(?= )", "'", text)
    text = text.replace("_", " ")
    return re.sub(r"\s+", " ", text).strip()


def folder_title(folder: str) -> str:
    """Folder name without parenthetical notes such as "(now in Polecat II)"."""
    return re.sub(r"\s+", " ", re.sub(r"\([^)]*\)", " ", clean_text(folder))).strip() or clean_text(folder)


def _folder_note(folder: str) -> str | None:
    """Short parenthetical folder notes such as "(Old)" distinguish versions."""
    notes = re.findall(r"\(([^)]*)\)", clean_text(folder))
    return notes[0].strip() if len(notes) == 1 and 0 < len(notes[0].split()) <= 2 else None


def _tokenize(text: str) -> list[_Token]:
    text = clean_text(text)
    if " " not in text and text.count("-") >= 2:
        # "01-Keep-the-Whole-World-Singing-Full-Mix" uses hyphens as spaces.
        text = text.replace("-", " ")
    text = re.sub(r"^(\d{1,3})(?=[A-Za-z])", r"\1 ", text)
    text = re.sub(r"\s*\(\s*", " (", text)
    text = re.sub(r"\s*\)\s*", ") ", text)
    tokens = []
    depth = 0
    for index, segment in enumerate(re.split(r"\s*-\s*", text)):
        for word in segment.split():
            inside = depth > 0 or word.startswith("(")
            depth = max(0, depth + word.count("(") - word.count(")"))
            tokens.append(_Token(word, index, inside))
    return tokens


def _part_at(tokens: list[_Token], start: int, used: set[int]) -> tuple[set[int], str] | None:
    negated = tokens[start].key == "no"
    first = start + 1 if negated else start
    for alias, name in _ALIASES_LONGEST_FIRST:
        indices = range(first, first + len(alias))
        if indices.stop > len(tokens) or used.intersection(indices):
            continue
        if any(tokens[i].paren for i in indices):
            continue
        if tuple(tokens[i].key for i in indices) == alias:
            found = set(indices) | ({start} if negated else set())
            return found, f"No {name}" if negated else name
    return None


def _find_part(tokens: list[_Token], used: set[int]) -> tuple[set[int], str] | None:
    words = [i for i in range(len(tokens)) if i not in used and not tokens[i].paren]
    segments: dict[int, list[int]] = {}
    for i in words:
        segments.setdefault(tokens[i].segment, []).append(i)

    # A whole segment ("- Bass -") is the strongest signal, then a segment that
    # starts with a part ("Bari Solo - ..."), then a part anywhere.
    starts = [(members, _part_at(tokens, members[0], used)) for members in segments.values()]
    for members, part in starts:
        if part and part[0] >= set(members):
            return part
    for _, part in starts:
        if part:
            return part
    for i in words:
        part = _part_at(tokens, i, used)
        # "All" inside a title ("O Come All Ye Faithful") is not the part.
        if part and (part[1] != "All" or len(part[0]) > 1 or i == words[-1]):
            return part
    return None


def _part_folder(folder: str) -> tuple[str, list[str]] | None:
    """Recognize folders such as "Baritone" or "Lead Balanced"."""
    tokens = [token for token in _tokenize(folder) if not token.paren]
    part = _part_at(tokens, 0, set()) if tokens else None
    if not part or len(tokens) - len(part[0]) > 2:
        return None
    return part[1], [" ".join(tokens[i].text for i in range(len(tokens)) if i not in part[0])]


def _acronym(text: str) -> str:
    return "".join(word[0] for word in key_words(text))


def key_words(text: str) -> list[str]:
    return [key(word) for word in text.split() if key(word)]


def _groups(tokens: list[_Token], indices: list[int]) -> list[str]:
    groups: dict[int, list[str]] = {}
    for index in sorted(indices):
        groups.setdefault(tokens[index].segment, []).append(tokens[index].text)
    return [" ".join(words) for words in groups.values()]


def _capitalize(title: str) -> str:
    if title != title.lower():
        return title
    return " ".join(word[:1].upper() + word[1:] for word in title.split())


def _ratio(a: str, b: str) -> float:
    return SequenceMatcher(None, a, b).ratio()


def _title_run(tokens: list[_Token], candidates: list[int], folder: str) -> tuple[float, list[int]] | None:
    """Best fuzzy match of the folder name against words starting at the title."""
    folder_key = key(folder_title(folder))
    if not folder_key or not candidates:
        return None
    best: tuple[float, list[int]] | None = None
    run_key = ""
    for end, index in enumerate(candidates):
        run_key += tokens[index].key
        if len(run_key) > 2 * len(folder_key):
            break
        ratio = _ratio(run_key, folder_key)
        if ratio >= TITLE_MATCH_THRESHOLD and (best is None or ratio > best[0]):
            best = (ratio, candidates[: end + 1])
    return best


def parse_filename(
    stem: str,
    ancestors: list[str] | None = None,
    title_folders: list[str] | None = None,
    exact_folders: list[str] | None = None,
) -> ParsedName | None:
    """Parse a filename stem (no extension).

    ``ancestors`` are the containing folder names, nearest first. ``title_folders``
    are ancestors that other files identify as song folders; they supply the
    title when this filename does not match any folder. ``exact_folders`` are
    those some file names exactly, without extra title words.
    """
    ancestors = ancestors or []
    title_folders = title_folders or []
    exact_folders = exact_folders or []
    part_folders = {folder: _part_folder(folder) for folder in ancestors}
    song_folders = [folder for folder in ancestors if not part_folders[folder]]

    tokens = _tokenize(stem)
    used: set[int] = set()
    if len(tokens) > 1 and tokens[0].text.isdigit():
        used.add(0)

    part = _find_part(tokens, used)
    vocal_part = part[1] if part else None
    part_indices = part[0] if part else set()
    used |= part_indices
    folder_leftovers: list[str] = []
    if vocal_part is None:
        folder_part = next((info for info in part_folders.values() if info), None)
        if folder_part:
            vocal_part, folder_leftovers = folder_part[0], [extra for extra in folder_part[1] if extra]

    words = [i for i in range(len(tokens)) if i not in used and not tokens[i].paren]
    part_segments = {tokens[i].segment for i in part_indices}
    title_segment = next((tokens[i].segment for i in words if tokens[i].segment not in part_segments), None)
    if title_segment is not None:
        title_words = [i for i in words if tokens[i].segment == title_segment]
    else:
        title_words = [i for i in words if part_indices and i < min(part_indices)]

    def result(title: str, title_indices: list[int], folder: str | None = None,
               exact: bool = True, inherited: bool = False) -> ParsedName:
        taken = used | set(title_indices)
        leftovers = _groups(tokens, [i for i in range(len(tokens)) if i not in taken])
        note = _folder_note(folder) if folder else None
        extras = [note] if note and key(note) not in map(key, leftovers) else []
        return ParsedName(title, vocal_part, leftovers + folder_leftovers + extras, folder,
                          exact and folder is not None, inherited)

    # 1. A folder name matching words at the start of a filename segment.
    starts: dict[int, int] = {}
    for i in words:
        if tokens[i].segment not in part_segments:
            starts.setdefault(tokens[i].segment, i)
    candidates = list(starts.values()) or title_words[:1]
    best: tuple[float, int, str, list[int]] | None = None
    for first in candidates:
        start = words.index(first)
        for folder in song_folders:
            run = _title_run(tokens, words[start:], folder)
            if run and (best is None or (run[0], len(key(folder))) > best[:2]):
                best = (run[0], len(key(folder)), folder, run[1])
    if best:
        _, _, folder, run = best
        limit = min(part_indices) if part_indices and tokens[min(part_indices)].segment == tokens[run[0]].segment else len(tokens)
        rest = [i for i in words if tokens[i].segment == tokens[run[0]].segment and run[0] < i < limit and i not in run]
        # Siblings named exactly after the folder mark extra words ("Friends
        # Keychange") as details; otherwise they complete the title ("It's
        # Beginning to Look" + "Like Christmas").
        if rest and folder in exact_folders:
            return result(folder_title(folder), run, folder)
        title = " ".join([folder_title(folder), _capitalize(" ".join(tokens[i].text for i in rest))]).strip()
        return result(title, run + rest, folder, exact=not rest)

    # 2. An acronym such as "YATSOML" for "You (Are) the Sunshine of My Life".
    for i in words:
        token_key = tokens[i].key
        if len(token_key) < 4 or not tokens[i].text.isupper():
            continue
        for folder in song_folders:
            acronym = _acronym(folder_title(folder))
            if len(acronym) >= 4 and _ratio(token_key, acronym) >= TITLE_MATCH_THRESHOLD:
                return result(folder_title(folder), [i], folder)

    # 3. A run-together name such as "soundofmusicbari".
    if vocal_part is None and len(title_words) == 1:
        token_key = tokens[title_words[0]].key
        for suffix, name in _SUFFIX_PARTS:
            prefix = token_key[: -len(suffix)]
            if token_key.endswith(suffix) and len(prefix) >= 4:
                folder = next((f for f in song_folders if prefix in key(folder_title(f))), None)
                if folder:
                    vocal_part = name
                    return result(folder_title(folder), title_words, folder)

    # 4. A shortened title such as "Keep the Whole World" in "Keep the Whole World Singing".
    title_key = "".join(tokens[i].key for i in title_words)
    if len(title_key) >= MIN_CONTAINED_KEY_LENGTH:
        for folder in song_folders:
            if title_key in key(folder_title(folder)):
                return result(folder_title(folder), title_words, folder)

    # 5. A folder other files identified as a song, e.g. "Good Day Tag" in "It_s a Good Day".
    for folder in song_folders:
        if folder in title_folders:
            return result(folder_title(folder), [], folder, exact=False, inherited=True)

    # 6. The filename's own title, or the nearest folder when there is none.
    if title_words:
        return result(_capitalize(" ".join(tokens[i].text for i in title_words)), title_words)
    if song_folders:
        return result(folder_title(song_folders[0]), [])
    return None
