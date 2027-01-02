"""Which object a name in a reply means."""
import re
import unittest

from clair.links import Target, add_links, sources


def coffee(id, name, amount, day, created="", **more):
    return Target(id, "s", name, [("Amount", str(amount)), ("Date", day), ("Category", "Coffee"), *more.items()], created)


SHOPS = [coffee("a", "mcdonalds", 3.86, "2026-11-25"), coffee("b", "mcdonalds", 1.55, "2026-12-09"), coffee("c", "dollarama", 1.5, "2026-11-29"),
         coffee("d", "7/11", 2.65, "2026-11-30"), coffee("e", "7/11 coffee and croissant", 5.15, "2026-11-29")]


def brief(text, targets=SHOPS):
    """The text with [name]<id> for each link."""
    return re.sub(r"\]\(anytype://object\?objectId=(\w+)&spaceId=s\)", r"]<\1>", add_links(text, targets)[0])


class LinksTest(unittest.TestCase):
    def test_the_reply_that_had_no_links(self):  # from the chat, 2027-01-01
        self.assertEqual(brief("""You've spent **$18.11** on coffee:

- McDonald's: $1.55 (Dec 9, 2026)
- 7/11: $2.65 (Nov 30, 2026)
- 7/11 coffee and croissant: $5.15 (Nov 29, 2026)
- Dollarama: $1.50 (Nov 29, 2026)
- McDonald’s: $3.86 (Nov 25, 2026)"""), """You've spent **$18.11** on coffee:

- [McDonald's]<b>: $1.55 (Dec 9, 2026)
- [7/11]<d>: $2.65 (Nov 30, 2026)
- [7/11 coffee and croissant]<e>: $5.15 (Nov 29, 2026)
- [Dollarama]<c>: $1.50 (Nov 29, 2026)
- [McDonald’s]<a>: $3.86 (Nov 25, 2026)""")

    def test_the_values_can_be_anywhere_near_the_name(self):
        for text, want in (("$3.86 at Mcdonalds", "$3.86 at [Mcdonalds]<a>"),
                           ("1. **McDonald's**\n   - Amount: $1.55\n2. **McDonald's**\n   - Date: 25 November", None),
                           ("mcdonalds 2026-12-09 and mcdonalds 2026-11-25", "[mcdonalds]<b> 2026-12-09 and [mcdonalds]<a> 2026-11-25")):
            with self.subTest(text):
                got = brief(text)
                self.assertEqual(got, want) if want else self.assertEqual(re.findall("<(.)>", got), ["b", "a"])

    def test_all_are_offered_when_the_reply_does_not_say_which(self):
        self.assertEqual(brief("You went to McDonald's twice."), "You went to McDonald's ([2026-11-25]<a>, [2026-12-09]<b>) twice.")
        # not if the reply says it further on
        self.assertEqual(brief("McDonald's is the most frequent:\n- McDonald's: $1.55\n- McDonald's: $3.86"),
                         "McDonald's is the most frequent:\n- [McDonald's]<b>: $1.55\n- [McDonald's]<a>: $3.86")

    def test_objects_without_a_difference_get_their_creation_date_or_a_number(self):
        same = [Target(str(i), "s", "Meeting notes", [], f"2026-12-0{i}T15:00:00Z") for i in range(1, 8)]
        self.assertTrue(brief("See Meeting notes.", same[:2]).startswith("See Meeting notes ([created 2026-12-01]<1>, [created 2026-12-02]<2>)"))
        for t in same:
            t.created = ""
        self.assertEqual(brief("See Meeting notes.", same), "See Meeting notes ([1]<1>, [2]<2>, [3]<3>, [4]<4>, [5]<5>, and 2 more).")

    def test_two_that_look_the_same_each_get_a_line(self):
        twins = [coffee("x", "tims", 2, "2026-12-01"), coffee("y", "tims", 2, "2026-12-01")]
        self.assertEqual(brief("- Tims: $2\n- Tims: $2", twins), "- [Tims]<x>: $2\n- [Tims]<y>: $2")

    def test_a_word_is_not_a_name(self):
        work = [Target("w", "s", "Work", [("Hours", "8")])]
        for text, want in (("It is hard work.", None), ("Open Work.", "Open [Work]<w>."), ("- work", "- [work]<w>"), ("work took 8 hours", "[work]<w> took 8 hours"),
                           ("Workshop", None), ("`Work` [Work](x) https://Work", None)):
            with self.subTest(text):
                self.assertEqual(brief(text, work), want or text)

    def test_sources_with_one_name_are_told_apart(self):
        self.assertIn("[mcdonalds, 2026-11-25]", sources(SHOPS[:2]))
        self.assertIn("[dollarama]", sources(SHOPS))


if __name__ == "__main__":
    unittest.main()
