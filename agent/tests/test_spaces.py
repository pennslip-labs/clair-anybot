"""The two lookup tools: real names, checked values, filtering and counting."""
import copy
import datetime
import unittest

from clair.anytype import Refused
from clair.knowledge import KnowledgeError
from clair.names import as_date, as_period, match
from clair.prompt import system_prompt
from clair.spaces import AnytypeSpaces

from .fakes import FakeAnytype, home_data


class Direct:
    """The client without HTTP."""

    def __init__(self, fake):
        self.fake = fake

    def get(self, operation, **a):
        out = self.fake.handle(operation, copy.deepcopy(a))
        if isinstance(out, str):
            raise Refused(f"{operation}: {out}")
        return out

    def rows(self, operation, most=2000, **a):
        from clair.anytype import AnytypeMCP
        return AnytypeMCP.rows(self, operation, most, **a)


def where(prop, condition, value=None):
    return {"property": prop, "condition": condition, "value": value}


class SpacesTest(unittest.TestCase):
    def setUp(self):
        self.data = home_data()
        self.kb = AnytypeSpaces(Direct(FakeAnytype(self.data)))

    def names(self, **arguments):
        """The names of the matches, with the call checked to have worked."""
        text, error = self.kb.call("search", arguments)
        self.assertFalse(error, text)
        rows = [ln.split(". ", 1)[1].split(" (")[0] for ln in text.splitlines() if ln[0].isdigit() and ". " in ln and " (" in ln]
        self.assertIn(f"{len(rows)} match", text)
        return rows

    def error(self, **arguments):
        text, error = self.kb.call("search", arguments)
        self.assertTrue(error, text)
        return text

    def test_overview(self):
        self.assertEqual(self.kb.overview().splitlines(), [
            'Space "My Home":',
            "- Task: Status [To do, In progress, Done]; Priority [Low, High]; Due date (date); Project (objects); Billed (checkbox)",
            "- Book: Author; Rating (number)",
            "- Page",
            'Space "Work":',
            "- Task: Status [To do, In progress, Done]; Client"])

    def test_arguments_in_the_wrong_place(self):  # both seen from qwen3.5:4b
        self.assertEqual(self.names(type="Task", where=[where("Due date", "is", ["less than", "February 2027"])]), ["Renew passport"])
        self.assertEqual(self.names(type="Task", where=[where("words", "contains", ["bike"])]), ["Fix bike"])

    def test_the_overview_only_changes_when_types_or_options_do(self):
        before = self.kb.overview()
        self.data["objects"].append({**self.data["objects"][0], "id": "o99", "name": "New task"})
        self.assertEqual(AnytypeSpaces(Direct(FakeAnytype(self.data))).overview(), before)

    def test_brief_overview_is_shorter_and_names_every_type(self):
        for i in range(60):
            self.data["types"]["aaa111"][f"Kind {i}"] = {"Some long property name": {"format": "text"}}
            self.data["objects"].append({"id": f"k{i}", "space": "aaa111", "type": f"Kind {i}", "name": "x", "markdown": "", "properties": {}})
        kb = AnytypeSpaces(Direct(FakeAnytype(self.data)))
        self.assertLess(len(kb.overview(brief=True)), len(kb.overview()))
        self.assertIn("Kind 59", kb.overview(brief=True))

    def test_filters_and_searches_every_space(self):
        open_tasks = ["Renew passport", "Fix bike", "Order seeds", "Send invoice"]
        self.assertEqual(self.names(type="Task", where=[where("Status", "is not", "Done")]), open_tasks)
        self.assertEqual(self.names(type="Task", where=[where("Status", "is", "To do")], space="home"), ["Renew passport", "Order seeds"])
        self.assertEqual(self.names(type="Task", where=[where("Status", "is", ["To do", "In progress"])]), open_tasks)

    def test_forgiving_about_names(self):
        for prop, value in [("status", "in progress"), ("STATUS", "In_Progress"), ("Staus", "In progress")]:
            for kind in ("Task", "tasks", "TASK"):
                with self.subTest(prop=prop, kind=kind):
                    self.assertEqual(self.names(type=kind, where=[where(prop, "is", value)]), ["Fix bike"])
        self.assertIn('Read the property "Staus" as "Status"', self.kb.call("search", {"type": "Task", "where": [where("Staus", "is", "Done")]})[0])
        self.assertEqual(self.names(type="Task", where=[where("dueDate", "is not empty")]), ["Renew passport"])

    def test_forgiving_about_shape(self):
        for w in ({"Status": "In progress"}, where("Status", "=", "In progress"), '[{"property": "Status", "condition": "equals", "value": "In progress"}]'):
            with self.subTest(w):
                self.assertEqual(self.names(type="Task", where=w), ["Fix bike"])

    def test_what_does_not_exist_is_answered_with_what_does(self):
        self.assertIn("Types: Page, Task, Book", self.error(type="Movie"))
        self.assertIn("My Home, Work", self.error(space="Garage"))
        self.assertIn("Properties: Author, Rating", self.error(type="Book", where=[where("Publisher", "is", "x")]))
        self.assertIn("Its options: To do, In progress, Done", self.error(type="Task", where=[where("Status", "is", "Blocked")]))
        self.assertIn("isn't a number", self.error(type="Book", where=[where("Rating", "more than", "good")]))
        self.assertIn("isn't a date", self.error(type="Task", where=[where("Due date", "less than", "whenever")]))
        self.assertIn("unknown condition", self.error(type="Task", where=[where("Status", "resembles", "x")]))

    def test_a_space_that_cannot_be_searched_is_reported(self):
        text, error = self.kb.call("search", {"type": "Task", "where": [where("Client", "is", "Acme")]})
        self.assertFalse(error)
        self.assertIn("Send invoice", text)
        self.assertIn("Not searched: My Home", text)

    def test_formats(self):
        self.assertEqual(self.names(type="Book", where=[where("Rating", "more than", 3)]), ["Dune"])  # and "abc" in a number doesn't break it
        self.assertEqual(self.names(type="Task", where=[where("Due date", "less than", "2027-02-01")]), ["Renew passport"])
        for condition, value, hits in [("less than", "March 2027", 1), ("is", "January 2027", 1), ("is", "2027", 1), ("is not", "Jan 2027", 3),
                                       ("more than", "2027-01", 0), ("at most", "January 2027", 1), ("less than", "January 2027", 0)]:
            with self.subTest(condition=condition, value=value):
                self.assertEqual(len(self.names(type="Task", where=[where("Due date", condition, value)])), hits)
        self.assertEqual(self.names(type="Task", where=[where("Billed", "is", False)], space="My Home"), ["Renew passport", "Order seeds", "Paint shed"])
        self.assertEqual(self.names(type="Task", where=[where("Project", "is", "garden plan")]), ["Fix bike"])
        self.assertEqual(self.names(where=[where("Author", "contains", "herbert")], space="My Home"), ["Dune"])
        self.assertEqual(self.names(where=[where("Name", "contains", "invoice")]), ["Send invoice"])

    def test_words_that_match_nothing_fall_back_to_the_rest(self):
        text, error = self.kb.call("search", {"type": "Book", "words": "Neuromancer"})
        self.assertFalse(error)
        self.assertTrue(text.startswith('No match with the words "Neuromancer"'))
        self.assertIn("Dune", text)
        self.assertEqual(self.kb.call("search", {"words": "Neuromancer"}), ("0 matches.", False))

    def test_rows_show_values_and_open_shows_text(self):
        text, _ = self.kb.call("search", {"words": "bike"})
        self.assertIn("1. Fix bike (Task, in My Home) — Status: In progress; Priority: High; Project: Garden plan; Billed: yes", text)
        self.kb.call("search", {"words": "beans"})
        for ref in ({"number": 2}, {"number": "2"}, {"number": "Garden plan"}):
            text, error = self.kb.call("open", ref)
            self.assertFalse(error, text)
            self.assertIn("Beans.", text)
        self.assertTrue(self.kb.call("open", {"number": 9})[1])

    def test_numbers_never_change(self):
        self.kb.call("search", {"words": "bike"})
        self.kb.call("search", {"type": "Book"})
        self.assertIn("1. Fix bike", self.kb.call("search", {"type": "Task"})[0])

    def test_long_lists_give_the_full_count(self):
        task = self.data["objects"][0]
        self.data["objects"] += [{**task, "id": f"x{i}", "name": f"Extra {i}"} for i in range(250)]
        text, _ = self.kb.call("search", {"type": "Task"})
        self.assertIn("255 matches, 25 shown", text)
        self.assertIn("Send invoice", text)  # the other space isn't crowded out

    def test_only_the_named_spaces_are_read(self):
        fake = FakeAnytype(self.data)
        kb = AnytypeSpaces(Direct(fake), ["Work"])
        self.assertNotIn("My Home", kb.overview())
        self.assertEqual({a.get("space_id") for _, a in fake.calls}, {None, "bbb222"})
        with self.assertRaisesRegex(KnowledgeError, "Garage"):
            AnytypeSpaces(Direct(fake), ["Garage"])

    def test_an_unreadable_space_does_not_stop_the_others(self):
        self.data["spaces"].append({"id": "ccc333", "name": "Loading"})
        kb = AnytypeSpaces(Direct(FakeAnytype(self.data)))
        self.assertIn("Loading", kb.warnings[0])
        self.assertIn("Loading", kb.overview().splitlines()[-1])
        self.assertIn("Dune", kb.call("search", {"type": "Book"})[0])


class NamesTest(unittest.TestCase):
    def test_match_does_not_guess_between_two(self):
        self.assertIsNone(match("Date", ["Due date", "Start date"]))
        self.assertIsNone(match("stat", ["Status", "Start"]))
        self.assertEqual(match("Prority", ["Priority", "Project"]), "Priority")

    def test_dates(self):
        today = datetime.date.today()
        self.assertEqual(as_date("+7d"), today + datetime.timedelta(days=7))
        midnight = datetime.datetime(2026, 12, 19).astimezone().astimezone(datetime.timezone.utc)
        self.assertEqual(as_date(midnight.strftime("%Y-%m-%dT%H:%M:%SZ")), datetime.date(2026, 12, 19))
        self.assertEqual(as_date("2027-04-30T00:00:00Z"), datetime.date(2027, 4, 30))  # in every time zone
        self.assertIsNone(as_date("whenever"))

    def test_periods(self):
        day = datetime.date
        self.assertEqual(as_period("Feb 2028"), (day(2028, 2, 1), day(2028, 2, 29)))
        self.assertEqual(as_period("December 2027"), (day(2027, 12, 1), day(2027, 12, 31)))
        first, last = as_period("march")
        self.assertEqual(first.month, 3)
        self.assertGreaterEqual(last, datetime.date.today())
        for wrong in ("Ma", "2027-13", "someday", "12345678"):
            self.assertIsNone(as_period(wrong), wrong)

    def test_the_prompt_says_which_year_a_month_means(self):
        self.assertIn("January means January 2027", system_prompt("{x}", datetime.date(2026, 12, 29)))
        self.assertIn("July means July 2027", system_prompt("", datetime.date(2027, 6, 1)))
        self.assertTrue(system_prompt("{x}").endswith("{x}"))


if __name__ == "__main__":
    unittest.main()
