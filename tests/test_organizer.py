import io
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from mutagen.id3 import ID3, TIT2, TPE1, TRCK

from mp3_organizer.__main__ import main
from mp3_organizer.organizer import PlannedMove, apply_moves, plan_moves

SAMPLES = Path(__file__).with_name("sample_paths.txt")


class OrganizerTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.input = self.root / "in"
        self.output = self.root / "out"

    def touch(self, relative, base=None):
        path = (base or self.input) / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(relative.encode())
        return path

    def test_dry_run_reports_without_moving(self):
        source = self.touch("Caroline/caroline_-_bari.mp3")
        stdout = io.StringIO()
        with redirect_stdout(stdout):
            main([str(self.input), str(self.output), "--dry-run"])
        self.assertTrue(source.exists())
        self.assertFalse(self.output.exists())
        self.assertIn("Caroline - Baritone.mp3", stdout.getvalue())

    def test_rejects_paths_merged_by_trailing_backslash_quoting(self):
        source = self.touch("Caroline/caroline_-_bari.mp3")
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            main([f'{self.input}" {self.output}\\ --dry-run'])
        self.assertTrue(source.exists())
        self.assertFalse(self.output.exists())

    def test_copy_keeps_originals(self):
        source = self.touch("Caroline/caroline_-_bari.mp3")
        original = source.read_bytes()
        with redirect_stdout(io.StringIO()):
            main([str(self.input), str(self.output), "--copy"])
        self.assertTrue(source.exists())
        self.assertEqual(source.read_bytes(), original)
        tags = ID3(self.output / "Caroline" / "Caroline - Baritone.mp3")
        self.assertEqual(tags["TIT2"].text, ["Caroline - Baritone"])
        self.assertNotIn("TRCK", tags)

    def test_copy_sets_title_and_leading_track_without_changing_source(self):
        source = self.touch("Caroline/03_caroline_-_bari.mp3")
        tags = ID3()
        tags.add(TIT2(encoding=3, text="Old title"))
        tags.add(TRCK(encoding=3, text="8"))
        tags.add(TPE1(encoding=3, text="Singer"))
        tags.save(source)
        original = source.read_bytes()

        with redirect_stdout(io.StringIO()):
            main([str(self.input), str(self.output), "--copy"])

        self.assertEqual(source.read_bytes(), original)
        copied = ID3(self.output / "Caroline" / "Caroline - Baritone.mp3")
        self.assertEqual(copied["TIT2"].text, ["Caroline - Baritone"])
        self.assertEqual(copied["TRCK"].text, ["03"])
        self.assertEqual(copied["TPE1"].text, ["Singer"])

    def test_move_updates_title_and_preserves_track_without_filename_number(self):
        source = self.touch("Caroline/caroline_-_bari.mp3")
        tags = ID3()
        tags.add(TIT2(encoding=3, text="Old title"))
        tags.add(TRCK(encoding=3, text="8"))
        tags.save(source)

        with redirect_stdout(io.StringIO()):
            main([str(self.input), str(self.output)])

        self.assertFalse(source.exists())
        moved = ID3(self.output / "Caroline" / "Caroline - Baritone.mp3")
        self.assertEqual(moved["TIT2"].text, ["Caroline - Baritone"])
        self.assertEqual(moved["TRCK"].text, ["8"])

    def test_title_tag_omits_vocal_part_when_not_detected(self):
        self.touch("Caroline/Caroline.mp3")

        with redirect_stdout(io.StringIO()):
            main([str(self.input), str(self.output)])

        tags = ID3(self.output / "Caroline" / "Caroline.mp3")
        self.assertEqual(tags["TIT2"].text, ["Caroline"])

    def test_mp3_without_track_number_does_not_gain_track_tag(self):
        self.touch("Caroline/caroline_-_bari.mp3")

        with redirect_stdout(io.StringIO()):
            main([str(self.input), str(self.output)])

        tags = ID3(self.output / "Caroline" / "Caroline - Baritone.mp3")
        self.assertNotIn("TRCK", tags)

    def test_pdfs_follow_song_folder_and_copy_mode(self):
        track = self.touch("Christmas/Caroline/caroline_-_bari.mp3")
        score = self.touch("Christmas/Caroline/Score.PDF")
        pdf_only = self.touch("Archived Music/Amazing Grace/Amazing Grace - Score.pdf")
        with redirect_stdout(io.StringIO()):
            main([str(self.input), str(self.output), "--copy"])
        for source, relative in [
            (track, "Christmas/Caroline/Caroline - Baritone.mp3"),
            (score, "Christmas/Caroline/Caroline - Score.pdf"),
            (pdf_only, "Archived Music/Amazing Grace/Amazing Grace - Score.pdf"),
        ]:
            self.assertTrue(source.exists())
            destination = self.output / relative
            if source.suffix.lower() == ".mp3":
                self.assertEqual(ID3(destination)["TIT2"].text, ["Caroline - Baritone"])
            else:
                self.assertEqual(destination.read_bytes(), source.read_bytes())

    def test_pdfs_follow_move_overwrite_and_dry_run(self):
        score = self.touch("Caroline/Caroline - Score.pdf")
        existing = self.touch("Caroline/Caroline - Score.pdf", self.output)
        existing.write_bytes(b"old PDF")
        original = existing.read_bytes()
        stdout = io.StringIO()
        with redirect_stdout(stdout):
            main([str(self.input), str(self.output), "--overwrite", "--dry-run"])
        self.assertIn(f"->  {existing.relative_to(self.output)}  (overwrite)", stdout.getvalue())
        self.assertEqual(existing.read_bytes(), original)
        self.assertTrue(score.exists())
        expected = score.read_bytes()
        with redirect_stdout(io.StringIO()):
            main([str(self.input), str(self.output), "--overwrite"])
        self.assertFalse(score.exists())
        self.assertEqual(existing.read_bytes(), expected)

    def test_pdf_does_not_change_mp3_naming(self):
        self.touch("Friends/Friends Keychange - Slow.mp3")
        before = plan_moves(self.input, self.output)[0].destination
        self.touch("Friends/Friends.pdf")
        planned = plan_moves(self.input, self.output)
        self.assertEqual(next(m.destination for m in planned if m.source.suffix == ".mp3"), before)

    def test_pdf_uses_extended_song_title_without_repeating_short_title(self):
        self.touch("A Dream is a Wish/01_a_dream_is_a_wish_your_heart_makes_-_full_mix.mp3")
        pdf = self.touch("A Dream is a Wish/A Dream is a Wish.pdf")
        planned = {m.source: m for m in plan_moves(self.input, self.output)}
        self.assertEqual(
            planned[pdf].destination,
            self.output / "A Dream is a Wish Your Heart Makes" / "A Dream is a Wish Your Heart Makes.pdf",
        )

    def test_pdf_in_song_input_root_uses_track_title(self):
        self.touch("Caroline/caroline_-_bari.mp3")
        pdf = self.touch("Caroline/Score.pdf")
        planned = {m.source: m for m in plan_moves(self.input / "Caroline", self.output, recursive=False)}
        self.assertEqual(planned[pdf].destination, self.output / "Caroline" / "Caroline - Score.pdf")

    def test_pdf_only_song_folder_supplies_title(self):
        pdf = self.touch("Archived Music/Caroline/Score.pdf")
        lyrics = self.touch("Archived Music/Caroline/Lyrics.pdf")
        planned = {m.source: m for m in plan_moves(self.input, self.output)}
        self.assertEqual(planned[pdf].destination, self.output / "Archived Music" / "Caroline" / "Caroline - Score.pdf")
        self.assertEqual(planned[lyrics].destination,
                         self.output / "Archived Music" / "Caroline" / "Caroline - Lyrics.pdf")

    def test_pdf_collection_uses_track_title_not_collection_name(self):
        self.touch("Christmas/Silent Night/Silent Night - Lead.mp3")
        pdf = self.touch("Christmas/Scores/Silent Night.pdf")
        planned = {m.source: m for m in plan_moves(self.input, self.output)}
        self.assertEqual(planned[pdf].destination, self.output / "Christmas" / "Silent Night" / "Silent Night.pdf")

    def test_existing_pdf_is_skipped_without_overwrite(self):
        source = self.touch("Caroline/Caroline - Score.pdf")
        existing = self.touch("Caroline/Caroline - Score.pdf", self.output)
        existing.write_bytes(b"existing PDF")
        planned = plan_moves(self.input, self.output)
        self.assertEqual(planned[0].skip_reason, "destination already exists")
        self.assertEqual(apply_moves(planned, copy=True), 0)
        self.assertTrue(source.exists())
        self.assertEqual(existing.read_bytes(), b"existing PDF")

    def test_moves_sample_tree_into_song_folders(self):
        for line in SAMPLES.read_text().splitlines():
            self.touch(line)
        planned = plan_moves(self.input, self.output)
        self.assertEqual(apply_moves(planned), len([m for m in planned if not m.skip_reason]))

        moved = self.output / "I've Been Working on the Railroad" / (
            "I've Been Working on the Railroad - Full Mix - very slow keychange.mp3")
        original_audio = b"Polecat II/I_ve Been Working on the Railroad/Slow Tracks/full_mix-very slow keychange.mp3"
        self.assertTrue(moved.read_bytes().endswith(original_audio))
        self.assertEqual(ID3(moved)["TIT2"].text, ["I've Been Working on the Railroad - Full Mix"])
        self.assertTrue((self.output / "Kokomo" / "Kokomo - Baritone - panned - Db.mp3").exists())
        skipped = [m for m in planned if m.skip_reason]
        self.assertEqual([m.source.name for m in skipped], ["01-Keep-the-Whole-World-Singing-Full-Mix.mp3"])
        self.assertTrue(skipped[0].source.exists())

    def test_skips_existing_destination_without_overwriting(self):
        source = self.touch("Caroline/caroline_-_bari.mp3")
        existing = self.touch("Caroline/Caroline - Baritone.mp3", self.output)
        planned = plan_moves(self.input, self.output)
        self.assertEqual(planned[0].skip_reason, "destination already exists")
        self.assertEqual(apply_moves(planned), 0)
        self.assertTrue(source.exists())
        self.assertEqual(existing.read_bytes(), b"Caroline/Caroline - Baritone.mp3")

    def test_overwrite_dry_run_identifies_existing_destination(self):
        source = self.touch("Caroline/caroline_-_bari.mp3")
        existing = self.touch("Caroline/Caroline - Baritone.mp3", self.output)
        original = existing.read_bytes()
        stdout = io.StringIO()
        with redirect_stdout(stdout):
            main([str(self.input), str(self.output), "--copy", "--overwrite", "--dry-run"])
        self.assertIn(f"->  {existing.relative_to(self.output)}  (overwrite)", stdout.getvalue())
        self.assertEqual(existing.read_bytes(), original)
        self.assertTrue(source.exists())

    def test_overwrite_replaces_existing_file_for_copy_and_move(self):
        for copy in (True, False):
            with self.subTest(copy=copy):
                source = self.touch("Caroline/caroline_-_bari.mp3")
                existing = self.touch("Caroline/Caroline - Baritone.mp3", self.output)
                expected = source.read_bytes()
                args = [str(self.input), str(self.output), "--overwrite"]
                if copy:
                    args.append("--copy")
                with redirect_stdout(io.StringIO()):
                    main(args)
                self.assertEqual(ID3(existing)["TIT2"].text, ["Caroline - Baritone"])
                if copy:
                    self.assertEqual(source.read_bytes(), expected)
                self.assertEqual(source.exists(), copy)

    def test_overwrite_does_not_replace_multiple_sources_in_one_run(self):
        self.touch("Caroline/caroline_-_bari.mp3")
        self.touch("Other/Caroline/caroline_-_bari.mp3")
        self.touch("Caroline/Caroline - Baritone.mp3", self.output)
        planned = plan_moves(self.input, self.output, overwrite=True)
        self.assertEqual([m.skip_reason for m in planned],
                         [None, "another file in this run uses the same destination"])

    def test_summary_explains_overwrites_and_same_run_skips(self):
        first = self.touch("Caroline/caroline_-_bari.mp3")
        second = self.touch("Other/Caroline/caroline_-_bari.mp3")
        self.touch("Caroline/Caroline - Baritone.mp3", self.output)
        stdout = io.StringIO()

        with redirect_stdout(stdout):
            main([str(self.input), str(self.output), "--copy", "--overwrite"])

        output = stdout.getvalue()
        self.assertIn("Copied 1 file(s), overwrote 1 existing destination(s), skipped 1.", output)
        self.assertIn("Skipped by reason:\n  1: another file in this run uses the same destination", output)
        self.assertTrue(first.exists())
        self.assertTrue(second.exists())

    def test_overwrite_does_not_replace_directories_or_the_source(self):
        source = self.touch("Caroline/caroline_-_bari.mp3")
        destination = self.output / "Caroline" / "Caroline - Baritone.mp3"
        destination.mkdir(parents=True)
        planned = plan_moves(self.input, self.output, overwrite=True)
        self.assertIsNotNone(planned[0].skip_reason)
        self.assertEqual(apply_moves(planned, copy=True, overwrite=True), 0)
        self.assertTrue(source.exists())
        self.assertTrue(destination.is_dir())

        organized = self.touch("Caroline/Caroline - Baritone.mp3")
        planned = plan_moves(self.input, self.input, overwrite=True)
        self.assertEqual(next(m.skip_reason for m in planned if m.source == organized), "already organized")

    def test_execution_refuses_unexpected_existing_destination(self):
        source = self.touch("Caroline/caroline_-_bari.mp3")
        planned = plan_moves(self.input, self.output)
        existing = self.touch("Caroline/Caroline - Baritone.mp3", self.output)
        original = existing.read_bytes()
        with self.assertRaises(FileExistsError):
            apply_moves(planned, copy=True)
        self.assertEqual(existing.read_bytes(), original)
        self.assertTrue(source.exists())

    def test_skip_output_shows_destination_and_reason(self):
        source = self.touch("Caroline/caroline_-_bari.mp3")
        existing = self.touch("Caroline/Caroline - Baritone.mp3", self.output)
        stdout = io.StringIO()
        with redirect_stdout(stdout):
            main([str(self.input), str(self.output), "--copy", "--dry-run"])
        self.assertIn(
            f"SKIP  {source.relative_to(self.input)}  ->  {existing.relative_to(self.output)}"
            "  (destination already exists)",
            stdout.getvalue(),
        )

    def test_skip_output_handles_unknown_destination(self):
        source = self.touch("unknown.mp3")
        planned = [PlannedMove(source, None, skip_reason="could not determine song title")]
        stdout = io.StringIO()
        with patch("mp3_organizer.__main__.plan_moves", return_value=planned), redirect_stdout(stdout):
            main([str(self.input), str(self.output), "--dry-run"])
        self.assertIn("SKIP  unknown.mp3  (could not determine song title)", stdout.getvalue())

    def test_ignores_output_folder_inside_input(self):
        self.touch("Caroline/caroline_-_bari.mp3")
        self.touch("out/Caroline/Caroline - Bass.mp3")
        planned = plan_moves(self.input, self.input / "out")
        self.assertEqual([m.source.name for m in planned], ["caroline_-_bari.mp3"])

    def test_archived_tracks_are_separate_from_active_tracks(self):
        active = self.touch("Caroline/caroline_-_bari.mp3")
        archived = self.touch("Collection/archived music/Caroline/caroline_-_bari.mp3")
        existing = self.touch("Archived Music/Caroline/Caroline - Baritone.mp3", self.output)
        planned = {m.source: m for m in plan_moves(self.input, self.output)}
        self.assertEqual(planned[active].destination, self.output / "Caroline" / "Caroline - Baritone.mp3")
        self.assertIsNone(planned[active].skip_reason)
        self.assertEqual(planned[archived].destination, existing)
        self.assertEqual(planned[archived].skip_reason, "destination already exists")

    def test_archive_root_preserves_archive_and_copies_tracks(self):
        source = self.touch("Archived Music/Caroline/caroline_-_bari.mp3")
        archive_root = self.input / "Archived Music"
        planned = plan_moves(archive_root, self.output)
        destination = self.output / "Archived Music" / "Caroline" / "Caroline - Baritone.mp3"
        self.assertEqual(planned[0].destination, destination)
        self.assertEqual(apply_moves(planned, copy=True), 1)
        self.assertEqual(ID3(destination)["TIT2"].text, ["Caroline - Baritone"])

    def test_archived_track_reuses_existing_archive_song_folder(self):
        self.touch("Archived Music/Lida Rose/lida rose - lead.mp3")
        (self.output / "Lida Rose").mkdir(parents=True)
        (self.output / "Archived Music" / "Lida rose").mkdir(parents=True)
        planned = plan_moves(self.input, self.output)
        self.assertEqual(
            planned[0].destination,
            self.output / "Archived Music" / "Lida rose" / "Lida rose - Lead.mp3",
        )

    def test_christmas_tracks_are_separate_from_other_tracks(self):
        active = self.touch("Caroline/caroline_-_bari.mp3")
        christmas = self.touch("Collection/christmas/Caroline/caroline_-_bari.mp3")
        existing = self.touch("Christmas/Caroline/Caroline - Baritone.mp3", self.output)
        planned = {m.source: m for m in plan_moves(self.input, self.output)}
        self.assertEqual(planned[active].destination, self.output / "Caroline" / "Caroline - Baritone.mp3")
        self.assertIsNone(planned[active].skip_reason)
        self.assertEqual(planned[christmas].destination, existing)
        self.assertEqual(planned[christmas].skip_reason, "destination already exists")

    def test_christmas_input_root_copies_to_christmas(self):
        source = self.touch("Christmas/Caroline/caroline_-_bari.mp3")
        planned = plan_moves(self.input / "Christmas", self.output)
        destination = self.output / "Christmas" / "Caroline" / "Caroline - Baritone.mp3"
        self.assertEqual(planned[0].destination, destination)
        self.assertEqual(apply_moves(planned, copy=True), 1)
        self.assertEqual(ID3(destination)["TIT2"].text, ["Caroline - Baritone"])

    def test_nested_categories_keep_source_order(self):
        archived_christmas = self.touch("Archived Music/Christmas/Caroline/caroline_-_bari.mp3")
        christmas_archived = self.touch("Christmas/Archived Music/Caroline/caroline_-_bari.mp3")
        planned = {m.source: m for m in plan_moves(self.input, self.output)}
        self.assertEqual(
            planned[archived_christmas].destination,
            self.output / "Archived Music" / "Christmas" / "Caroline" / "Caroline - Baritone.mp3",
        )
        self.assertEqual(
            planned[christmas_archived].destination,
            self.output / "Christmas" / "Archived Music" / "Caroline" / "Caroline - Baritone.mp3",
        )
        self.assertTrue(all(not move.skip_reason for move in planned.values()))

    def test_custom_container_file_routes_tracks_and_pdfs(self):
        config = self.root / "containers.txt"
        config.write_text("# Special collections\nHoliday Music\nArchive\n", encoding="utf-8")
        track = self.touch("holiday music/Archive/Caroline/caroline_-_bari.mp3")
        score = self.touch("holiday music/Archive/Caroline/Score.pdf")
        planned = {m.source: m for m in plan_moves(self.input, self.output, containers_file=config)}
        destination = self.output / "Holiday Music" / "Archive" / "Caroline"
        self.assertEqual(planned[track].destination, destination / "Caroline - Baritone.mp3")
        self.assertEqual(planned[score].destination, destination / "Caroline - Score.pdf")

    def test_container_file_override_replaces_defaults_and_can_be_empty(self):
        config = self.root / "containers.txt"
        config.write_text("", encoding="utf-8")
        source = self.touch("Christmas/Caroline/caroline_-_bari.mp3")
        planned = plan_moves(self.input, self.output, containers_file=config)
        self.assertEqual(planned[0].source, source)
        self.assertEqual(planned[0].destination, self.output / "Caroline" / "Caroline - Baritone.mp3")

    def test_cli_uses_container_file_in_dry_run(self):
        config = self.root / "containers.txt"
        config.write_text("Special Collection\n", encoding="utf-8")
        source = self.touch("special collection/Caroline/caroline_-_bari.mp3")
        stdout = io.StringIO()
        with redirect_stdout(stdout):
            self.assertEqual(main([str(self.input), str(self.output), "--containers-file", str(config), "--dry-run"]), 0)
        self.assertIn(str(Path("Special Collection/Caroline/Caroline - Baritone.mp3")), stdout.getvalue())
        self.assertTrue(source.exists())
        self.assertFalse(self.output.exists())

    def test_cli_rejects_missing_or_invalid_container_files_before_moving(self):
        source = self.touch("Caroline/caroline_-_bari.mp3")
        config = self.root / "containers.txt"
        for contents in (None, "../escape\n", "Holiday\nholiday\n", "Invalid:name\n"):
            with self.subTest(contents=contents):
                if contents is not None:
                    config.write_text(contents, encoding="utf-8")
                stderr = io.StringIO()
                with redirect_stderr(stderr), self.assertRaises(SystemExit) as result:
                    main([str(self.input), str(self.output), "--containers-file", str(config)])
                self.assertEqual(result.exception.code, 2)
                self.assertIn("container", stderr.getvalue().lower())
                self.assertTrue(source.exists())
                self.assertFalse(self.output.exists())

    def test_christmas_track_reuses_existing_christmas_song_folder(self):
        self.touch("Christmas/Lida Rose/lida rose - lead.mp3")
        (self.output / "Lida Rose").mkdir(parents=True)
        (self.output / "Christmas" / "Lida rose").mkdir(parents=True)
        planned = plan_moves(self.input, self.output)
        self.assertEqual(
            planned[0].destination,
            self.output / "Christmas" / "Lida rose" / "Lida rose - Lead.mp3",
        )

    def destinations(self):
        return sorted(str(m.destination.relative_to(self.output)) for m in plan_moves(self.input, self.output))

    def test_category_folder_does_not_title_nested_songs(self):
        self.touch("Christmas/Collection/Christmas Tree - Lead.mp3")
        self.touch("Christmas/Collection/Silent Night - Lead.mp3")
        self.assertEqual(self.destinations(), [str(Path("Christmas/Christmas Tree/Christmas Tree - Lead.mp3")),
                                               str(Path("Christmas/Silent Night/Silent Night - Lead.mp3"))])

    def test_merges_abbreviations_across_folders_but_not_versions_in_one_folder(self):
        self.touch("Songs/Tenor/03 Angels From the Realm - Tenor.mp3")
        self.touch("Songs/Bass/03 Angels from the Realms of Glory - Bass.mp3")
        self.touch("Mix/Home For The Holidays.mp3")
        self.touch("Mix/Home For The Holidays New with Tag.mp3")
        self.assertEqual(self.destinations(), sorted(str(Path(p)) for p in [
            "Angels from the Realms of Glory/Angels from the Realms of Glory - Tenor.mp3",
            "Angels from the Realms of Glory/Angels from the Realms of Glory - Bass.mp3",
            "Home For The Holidays/Home For The Holidays.mp3",
            "Home For The Holidays New with Tag/Home For The Holidays New with Tag.mp3",
        ]))

    def test_adopts_only_cleanly_named_existing_folders(self):
        self.touch("Midnight Rose/Midnight Rose - Lead.mp3")
        self.touch("Lida Rose/lida rose - lead.mp3")
        (self.output / "Midnight_Rose").mkdir(parents=True)
        (self.output / "Lida rose").mkdir(parents=True)
        self.assertEqual(self.destinations(), [str(Path("Lida rose/Lida rose - Lead.mp3")),
                                               str(Path("Midnight Rose/Midnight Rose - Lead.mp3"))])


if __name__ == "__main__":
    unittest.main()
