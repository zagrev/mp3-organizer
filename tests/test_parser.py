import unittest

from mp3_organizer.parser import parse_filename


class ParseFilenameTest(unittest.TestCase):
    def assertParsed(self, stem, ancestors, expected, title_folders=None):
        parsed = parse_filename(stem, ancestors, title_folders)
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed.filename, expected)

    def test_prefers_matching_folder_title_and_drops_track_number(self):
        self.assertParsed("01 It_s A Good Day-Tenor-Slow", ["It_s a Good Day"], "It's a Good Day - Tenor - Slow")
        self.assertParsed("10_ive_been_workin_on_the_railroad_-_tenor", ["I_ve Been Working on the Railroad"],
                          "I've Been Working on the Railroad - Tenor")

    def test_extracts_part_from_any_position_with_leftovers(self):
        ancestors = ["D Tracks (not used)", "Love Me and the World is Mine"]
        self.assertParsed("Bari Solo - Love Me And The World Is Mine - D", ancestors,
                          "Love Me and the World is Mine - Baritone - Solo - D")
        self.assertParsed("No Bass -  Love Me And The World Is Mine - D", ancestors,
                          "Love Me and the World is Mine - No Bass - D")
        self.assertParsed("Love Me And The World Is Mine", ancestors[1:], "Love Me and the World is Mine")

    def test_recognizes_multiword_and_underscored_parts(self):
        self.assertParsed("Kokomo (fast) - All Parts (Diaz) (D)", ["Key of D", "Kokomo"],
                          "Kokomo - All - (fast) - (Diaz) (D)")
        self.assertParsed("caroline_-_bari_predominant", ["Caroline"], "Caroline - Baritone - predominant")
        self.assertParsed("01-Keep-the-Whole-World-Singing-Full-Mix", ["Old"],
                          "Keep the Whole World Singing - Full Mix")

    def test_strips_embedded_extension(self):
        self.assertParsed("Kokomo - BARI panned.mp3 - Db", ["Kokomo"], "Kokomo - Baritone - panned - Db")

    def test_uses_filename_title_without_matching_folder(self):
        self.assertParsed("after_youve_gone_-_full_mix", [], "After Youve Gone - Full Mix")
        self.assertParsed("Rockin_ Around All", [], "Rockin' Around - All")
        self.assertParsed("Good Day Tag - Vox Humana", ["Misc"], "Good Day Tag - Vox Humana")

    def test_truncated_filename_title_uses_containing_song_folder(self):
        self.assertParsed("Keep the Whole World", ["Old", "Keep the Whole World Singing"],
                          "Keep the Whole World Singing")

    def test_known_song_folder_supplies_missing_title(self):
        self.assertParsed("full_mix-very slow keychange", ["Slow Tracks", "I_ve Been Working on the Railroad"],
                          "I've Been Working on the Railroad - Full Mix - very slow keychange",
                          title_folders=["I_ve Been Working on the Railroad"])
        self.assertParsed("Good Day Tag - Vox Humana", ["It_s a Good Day"],
                          "It's a Good Day - Good Day Tag - Vox Humana", title_folders=["It_s a Good Day"])

    def test_part_folders_are_not_titles(self):
        self.assertParsed("01 Children_s Medley - Baritone(1)", ["Baritone", "Yuletide Favorites", "Christmas"],
                          "Children's Medley - Baritone - (1)")
        self.assertParsed("05 Silent Night", ["Lead Balanced", "Yuletide Favorites"], "Silent Night - Lead - Balanced")

    def test_all_inside_title_is_not_a_part(self):
        self.assertParsed("09 O Come All Ye Faithful - Tenor", ["Tenor"], "O Come All Ye Faithful - Tenor")

    def test_matches_acronyms_and_run_together_names(self):
        self.assertParsed("YATSOML - Bass", ["You the Sunshine of My Life"], "You the Sunshine of My Life - Bass")
        self.assertParsed("soundofmusicbari", ["Sound of Music Medley"], "Sound of Music Medley - Baritone")

    def test_folder_title_in_later_segment_makes_earlier_words_leftovers(self):
        self.assertParsed("Clicks - A Dream Is A Wish Your Heart Makes", ["A Dream is a Wish"],
                          "A Dream is a Wish Your Heart Makes - Clicks")

    def test_extra_words_after_exact_folder_title_are_leftovers(self):
        self.assertParsed("Friends Keychange - Slow", ["Friends"], "Friends Keychange - Slow")
        parsed = parse_filename("Friends Keychange - Slow", ["Friends"], ["Friends"], ["Friends"])
        self.assertEqual(parsed.filename, "Friends - Keychange - Slow")


if __name__ == "__main__":
    unittest.main()
