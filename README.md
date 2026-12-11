# mp3-organizer

Finds MP3 learning tracks and PDFs in a folder, extracts the song title, vocal
part, and leftover details from each filename, and moves the files into:

```
OUTPUT/<Song Title>/<Song Title> - <Vocal Part> - <leftover bits>.<extension>
```

For example, `Polecat II/Caroline/caroline_-_bari_predominant.mp3` becomes
`Caroline/Caroline - Baritone - predominant.mp3`.
PDFs use the same naming rules, retaining their `.pdf` extension; for example,
`Caroline/Score.pdf` becomes `Caroline/Caroline - Score.pdf` when the folder's
learning tracks identify the song. PDF names do not change MP3 naming.
Tracks inside source folders named `Archived Music` or `Christmas`
(case-insensitive) go to `OUTPUT/Archived Music/<Song Title>/` or
`OUTPUT/Christmas/<Song Title>/` respectively. Nested categories retain their
source order. Tracks in different categories are checked for existing files
separately.

## Usage

Requires Python 3.10+ and has no third-party dependencies.

```powershell
# Preview first
python -m mp3_organizer "D:\Learning Tracks" "D:\Song Library" --dry-run

# Move the files
python -m mp3_organizer "D:\Learning Tracks" "D:\Song Library"

# Or copy them, keeping the originals
python -m mp3_organizer "D:\Learning Tracks" "D:\Song Library" --copy
```

Options:

- `--dry-run`: print planned moves without changing files.
- `--copy`: copy MP3s and PDFs into the output folder, leaving originals in place.
- `--overwrite`: replace existing destination files. Combine with `--dry-run` to
  preview which files would be replaced.
- `--no-recursive`: only process MP3s and PDFs directly inside the input folder.

In Windows PowerShell 5.1, don't end a quoted path with a backslash
(`'D:\Learning Tracks\'`): Windows reads `\"` as an escaped quote and merges the
following arguments, including `--dry-run`, into the path. The command refuses
to run when it detects this.

Optionally install the `mp3-organizer` command with `pip install -e .`.

## How names are interpreted

- **Song title**: the containing folder whose name best matches text in the
  filename. This restores apostrophes and capitals lost in filenames such as
  `after_youve_gone` in `After You_ve Gone`. Folders also match acronyms
  (`YATSOML`), run-together names (`soundofmusicbari`), and shortened titles.
  If no folder matches, the title comes from the filename. A file with no
  recognizable title, such as `Slow Tracks/full_mix-very slow keychange.mp3`,
  uses the nearest folder that a file directly inside it names as the song, so
  category folders such as `Christmas` never become titles.
- **Part folders** such as `Baritone` or `Lead Balanced` are never titles; they
  supply the vocal part (and leftovers such as `Balanced`) when the filename
  has none.
- **Title variants** are merged: `In the Good Old Summer Time` and
  `In the Good Old Summertime`, misspellings, and abbreviations from other
  folders (`Angels From the Realm`). Titles in the same folder, such as
  `Home For The Holidays New with Tag`, stay separate versions. An existing
  output folder with the same letters is reused when it is cleanly named (no
  underscores, leading digits, or all-capitals).
- **Vocal part**: Tenor, Lead, Bari/Baritone, Bass, Full Mix, and All/All Parts,
  normalized to `Tenor`, `Lead`, `Baritone`, `Bass`, `Full Mix`, and `All`.
  `No Bari` becomes `No Baritone`. Edit `PART_ALIASES` in
  `mp3_organizer/parser.py` to change the recognized names.
- **Leftover bits**: everything else, such as `slow`, `Solo`, `panned (D)`, or
  `Db`, kept in filename order.
- Leading track numbers (`01 `, `10_`) and stray `.mp3` text are removed;
  underscores become spaces or apostrophes (`It_s` becomes `It's`).

Existing destination files are skipped unless `--overwrite` is specified.
When multiple files in the same run map to one destination, only the first is
processed, even with `--overwrite`. Destination directories and symbolic links
are not overwritten. An output folder inside the input folder is ignored while
searching.

## Tests

```powershell
python -m unittest discover -s tests -t .
```
