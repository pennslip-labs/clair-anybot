"""Which object a name in a reply means."""
import re
import unittest

from clair.links import Target, add_links, sources, without_numbers

SHOPS = [Target(id, "s", name, f"2026-12-{day}T15:00:00Z") for id, name, day in (
    ("a", "mcdonalds", "01"), ("b", "mcdonalds", "09"), ("c", "dollarama", "02"), ("d", "7/11", "03"), ("e", "7/11 coffee and croissant", "04"))]


def brief(text, targets=SHOPS):
    """The text with [name]<id> for each link."""
    return re.sub(r"\]\(anytype://object\?objectId=(\w+)&spaceId=s\)", r"]<\1>", add_links(text, targets)[0])


class LinksTest(unittest.TestCase):
    def test_the_number_says_which_one(self):
        for text, want in (("- McDonald's [2]: $1.55 (Dec 9)\n- 7/11 [4]: $2.65\n- 7/11 coffee and croissant [5]\n- Dollarama [3]\n- McDonald’s [1]: $3.86",
                            "- [McDonald's]<b>: $1.55 (Dec 9)\n- [7/11]<d>: $2.65\n- [7/11 coffee and croissant]<e>\n- [Dollarama]<c>\n- [McDonald’s]<a>: $3.86"),
                           ("**McDonald's** [2]", "**[McDonald's]<b>**"), ("McDonald's: $1.55 (Dec 9) [#2].", "[McDonald's]<b>: $1.55 (Dec 9)."),
                           ("- [2] McDonald's", "- [McDonald's]<b>"), ("McDonald's [1, 2] twice", "McDonald's (created [2026-12-01]<a>, [2026-12-09]<b>) twice"),
                           ("Your snack [3] was cheap", "Your snack ([dollarama]<c>) was cheap")):
            with self.subTest(text):
                self.assertEqual(brief(text), want)

    def test_a_number_that_cannot_be_right_is_not_followed(self):
        self.assertEqual(brief("- Dollarama [9]"), "- [Dollarama]<c> [9]")
        self.assertEqual(brief("- Dollarama [1]"), "- [Dollarama]<c> ([mcdonalds]<a>)")  # both are shown, neither under the other's name

    def test_without_a_number_all_are_offered_by_creation_date(self):
        both = "(created [2026-12-01]<a>, [2026-12-09]<b>)"
        self.assertEqual(brief("You went to McDonald's twice."), f"You went to McDonald's {both} twice.")
        self.assertEqual(brief("- McDonald's: $1.55\n- McDonald's: $3.86"), f"- McDonald's {both}: $1.55\n- McDonald's: $3.86")
        self.assertEqual(brief("McDonald's is the most frequent:\n- McDonald's [2]"), "McDonald's is the most frequent:\n- [McDonald's]<b>")

    def test_what_tells_them_apart_is_only_as_long_as_needed(self):
        def notes(*created): return [Target(str(i), "s", "Meeting notes", c) for i, c in enumerate(created, 1)]
        self.assertRegex(brief("Meeting notes", notes("2026-12-01T15:00:00Z", "2026-12-01T15:10:00Z")), r"\(created \[2026-12-01 \d\d:\d\d\]<1>, ")
        for same in ("2026-12-01T15:00:00Z", ""):
            self.assertEqual(brief("Meeting notes", notes(*[same] * 7)), "Meeting notes ([1]<1>, [2]<2>, [3]<3>, [4]<4>, [5]<5>, and 2 more)")

    def test_a_word_is_not_a_name(self):
        work = [Target("w", "s", "Work")]
        for text, want in (("It is hard work.", None), ("Open Work.", "Open [Work]<w>."), ("- work", "- [work]<w>"), ("work [1] took long", "[work]<w> took long"),
                           ("Workshop", None), ("`Work` [Work](x) https://Work", None)):
            with self.subTest(text):
                self.assertEqual(brief(text, work), want or text)

    def test_plain_text_loses_only_result_numbers(self):
        self.assertEqual(without_numbers("A [1], B [2, 3] in [2026] and [4](x)", 5), "A, B in [2026] and [4](x)")

    def test_sources_with_one_name_are_told_apart(self):
        self.assertIn("[mcdonalds, created 2026-12-01]", sources(SHOPS[:2]))
        self.assertIn("[dollarama]", sources(SHOPS))


if __name__ == "__main__":
    unittest.main()
