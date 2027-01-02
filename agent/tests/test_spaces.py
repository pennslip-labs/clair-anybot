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

    def test_gaps_stay_until_the_space_is_searched_after_all(self):
        high = {"type": "Task", "where": [where("Priority", "is", "High")]}
        self.assertEqual(self.kb.gaps("q"), [])
        self.kb.call("search", high)
        self.assertEqual(len(self.kb.gaps("high priority tasks?")), 1)
        self.assertIn('Work. Task in Work has no property "Priority"', self.kb.gaps("high priority work?")[0])
        self.assertEqual(self.kb.gaps("high priority tasks in My Home?"), [])
        self.assertEqual(len(self.kb.gaps("high priority tasks in Work?")), 1)
        self.kb.call("search", {"type": "Page"})  # says nothing about the tasks there
        self.kb.call("search", {"type": "Book"})
        self.assertEqual(len(self.kb.gaps("q")), 1)
        self.kb.call("search", {"type": "tasks", "where": [where("Client", "is", "Acme")], "space": "Work"})
        self.assertEqual(self.kb.gaps("q"), [])

    def test_a_refused_or_partly_read_space_is_a_gap(self):
        self.data["spaces"].append({"id": "ccc333", "name": "Loading"})
        kb = AnytypeSpaces(Direct(FakeAnytype(self.data)))
        self.assertEqual(kb.gaps("q"), [])  # nothing was searched
        kb.call("search", {"type": "Book"})
        self.assertEqual(kb.gaps("q"), ["Loading. Anytype didn't let me read all of it"])
        self.data["types"].pop("bbb222")
        kb.call("search", {"type": "Task"})
        self.assertIn("Work. Anytype refused the search", kb.gaps("q"))

    def ticked(self, listed=True):
        """Home with one task ticked done at To do. listed: whether the type shows the Done checkbox."""
        types = self.data["types"]["aaa111"]
        types["Task" if listed else "Goal"] = {**types.get("Task" if listed else "Goal", {}), "Done": {"format": "checkbox"}}
        if not listed:  # only another type lists it, as Anytype's Goal does for its own
            self.data["unlisted"] = ["done"]
            self.data["objects"].append({"id": "g", "space": "aaa111", "type": "Goal", "name": "Goal", "markdown": "", "properties": {}})
        next(o for o in self.data["objects"] if o["name"] == "Order seeds")["properties"]["Done"] = True
        self.kb = AnytypeSpaces(Direct(FakeAnytype(self.data)))

    def test_a_ticked_task_is_done_whatever_its_status(self):
        for listed in (True, False):
            with self.subTest(listed=listed):
                self.data = home_data()
                self.ticked(listed)
                def tasks(prop, condition, value=None): return self.names(type="Task", space="My Home", where=[where(prop, condition, value)])
                self.assertEqual(tasks("Status", "is not", "Done"), ["Renew passport", "Fix bike"])
                self.assertEqual(tasks("Status", "is", ["To do", "In progress"]), ["Renew passport", "Fix bike"])
                self.assertEqual(tasks("Status", "is", "Done"), ["Order seeds", "Paint shed"])
                self.assertEqual(tasks("Done", "is", False), ["Renew passport", "Fix bike"])  # Paint shed has the Status but no tick
                self.assertEqual(tasks("Done", "is", True), ["Order seeds", "Paint shed"])
                self.assertEqual(len(tasks("Status", "is not empty")), 4)
                text, _ = self.kb.call("search", {"type": "Task", "where": [where("Status", "is not", "Done")]})
                self.assertIn("In My Home, 1 whose Done checkbox and Status disagree counted as done.", text)
                self.assertIn("Order seeds (Task, in My Home) — Status: To do, but ticked as done", self.kb.call("search", {"words": "seeds", "type": "Task"})[0])

    def test_a_property_the_server_does_not_know_on_a_type(self):
        """It refuses the whole search then. Seen 2027-01-01: no type without a Done checkbox could be searched."""
        self.data["types"]["aaa111"]["Goal"] = {"Done": {"format": "checkbox"}}  # so the space has the checkbox
        self.data["types"]["aaa111"]["Chore"] = {"Effort": {"format": "text"}}
        self.data["objects"] += [{"id": i, "space": "aaa111", "type": t, "name": t + " 1", "markdown": "", "properties": {}} for i, t in (("g", "Goal"), ("c", "Chore"))]
        self.kb = AnytypeSpaces(Direct(FakeAnytype(self.data)))
        self.assertEqual(self.names(type="Book", where=[where("Rating", "more than", 3)]), ["Dune"])
        self.assertEqual(self.names(type="Chore", where=[where("Status", "is not", "Done")]), ["Chore 1"])
        text, error = self.kb.call("search", {"type": "Chore", "where": [where("Status", "is", "To do")]})
        self.assertTrue(error)
        self.assertIn('has no property "Status". Properties: Effort', text)

    def test_done_without_a_status(self):
        self.data["types"]["bbb222"]["Chore"] = {"Done": {"format": "checkbox"}}
        self.data["objects"] += [{"id": f"c{i}", "space": "bbb222", "type": "Chore", "name": n, "markdown": "", "properties": p}
                                 for i, (n, p) in enumerate([("Sweep", {"Done": True}), ("Mop", {})])]
        self.kb = AnytypeSpaces(Direct(FakeAnytype(self.data)))
        self.assertEqual(self.names(type="Chore", where=[where("Done", "is", False)]), ["Mop"])
        # The model asks for Status anyway, which another type in the space has.
        self.assertEqual(self.names(type="Chore", where=[where("Status", "is not", "Done")]), ["Mop"])
        self.assertEqual(self.names(type="Chore", where=[where("Status", "is", "Done")]), ["Sweep"])
        self.assertNotIn("disagree", self.kb.call("search", {"type": "Chore", "where": [where("Status", "is not", "Done")]})[0])
        self.assertTrue(self.kb.call("search", {"type": "Chore", "where": [where("Status", "is", "To do")]})[1])

    def test_names_become_links(self):
        def to(name, id, space="aaa111"): return f"[{name}](anytype://object?objectId={id}&spaceId={space})"
        self.data["objects"].append({**self.data["objects"][0], "id": "o9", "name": "Sam's [old] list"})
        self.kb = AnytypeSpaces(Direct(FakeAnytype(self.data)))
        self.kb.call("search", {"type": "Task"})
        self.kb.call("search", {"type": "Book"})
        for reply, want in (
                ("It is **Renew passport**, due soon. Renew passport!", f"It is **{to('Renew passport', 'o1')}**, due soon. Renew passport!"),
                ("fix bike and Send invoice", f"{to('fix bike', 'o2')} and {to('Send invoice', 'o8', 'bbb222')}"),
                ("A dune. Dune.", f"A dune. {to('Dune', 'o6')}."),  # one word only as it is written
                ("Sam’s [old] list", to("Sam’s \\[old\\] list", "o9")),
                ("`Fix bike` [Fix bike](x) Fix bikes", None)):
            with self.subTest(reply):
                got = self.kb.cite(reply)
                self.assertEqual(got.split("\n\nLooked at")[0], want or reply)

    def test_objects_that_share_a_name_are_found_by_what_the_reply_says(self):
        task = self.data["objects"][0]
        self.data["objects"].append({**task, "id": "o9", "properties": {**task["properties"], "Due date": "2027-03-02"}})
        self.kb = AnytypeSpaces(Direct(FakeAnytype(self.data)))
        for words in ("passport", ""):  # a short result, and one whose list the code writes
            self.kb.call("search", {"type": "Task", "words": words})
            got = self.kb.cite("- Renew passport (March 2)\n- Renew passport (January 15, 2027)").splitlines()
            self.assertEqual(["o9" in got[0], "o1&" in got[1]], [True, True], got)

    def test_a_reply_that_names_nothing_says_what_was_looked_at(self):
        self.assertEqual(self.kb.cite("Hello"), "Hello")
        self.kb.call("search", {"words": "beans"})
        found = "Yes.\n\nLooked at: [Garden plan](anytype://object?objectId=o5&spaceId=aaa111)"
        self.assertEqual(self.kb.cite("Yes."), found)
        self.kb.call("open", {"number": 1})
        self.kb.call("search", {"type": "Task"})
        self.assertEqual(self.kb.cite("Yes."), found)  # what was opened counts more

    def test_every_row_of_a_long_list_is_linked(self):
        task = self.data["objects"][0]
        self.data["objects"] += [{**task, "id": f"x{i}", "name": "Same name"} for i in range(9)]
        self.kb = AnytypeSpaces(Direct(FakeAnytype(self.data)))
        self.kb.recall("q")
        self.kb.call("search", {"type": "Task"})
        reply = self.kb.complete("Which tasks?", "You have 14.", "search")
        cited = self.kb.cite(reply)
        self.assertEqual(cited.count("anytype://object"), 14)
        self.assertEqual(len({ln.partition("objectId=")[2] for ln in cited.splitlines()[2:]}), 14)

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
        self.assertIn("255 matches, such as: ", text)
        self.assertIn("Send invoice", text)  # the other space isn't crowded out
        self.assertIn("…and 205 more.", self.kb.complete("Which tasks?", "Here they are:", "search"))

    def bills(self):
        self.data["types"]["aaa111"]["Bill"] = {"Amount": {"format": "number"}, "Due": {"format": "date"}, "Kind": {"format": "select", "options": ["Bill", "Fund"]},
                                                "Autopay": {"format": "checkbox"}}
        self.data["objects"] += [{"id": f"b{i}", "space": "aaa111", "type": "Bill", "name": f"Bill (no. {i})", "markdown": "",
                                  "properties": {"Amount": i * 10, "Due": f"2027-01-{i:02}", "Kind": "Fund" if i == 12 else "Bill", "Autopay": True}} for i in range(1, 13)]
        self.kb = AnytypeSpaces(Direct(FakeAnytype(self.data)))
        return self.kb.call("search", {"type": "Bill"})[0]

    def test_a_long_result_gives_the_model_totals_and_the_user_the_list(self):
        text = self.bills()
        self.assertIn("12 matches, such as: 1. Bill (no. 1); 2. Bill (no. 2); 3. Bill (no. 3)\n", text)
        self.assertIn("Amount: total 780, lowest 10 (Bill (no. 1)), highest 120 (Bill (no. 12))", text)
        self.assertIn("Due: earliest 2027-01-01 (Bill (no. 1)), latest 2027-01-12", text)
        self.assertIn("Kind: Bill 11, Fund 1", text)
        self.assertIn("12. Bill (no. 12)", self.kb.call("search", {"type": "Bill", "words": "bill"})[0])
        self.assertIn("Autopay: yes 12, no 0", text)
        reply = self.kb.complete("Which bills?", "You have 12 bills:\n\n1. Bill (no. 1)\n2. **Bill (no. 2)**", "search")
        self.assertTrue(reply.startswith("You have 12 bills:\n\n1. Bill (no. 1) — Amount: 10; Due: 2027-01-01; Kind: Bill\n2. "), reply)
        self.assertNotIn("Autopay", reply)  # the same for all
        self.assertFalse(self.kb.call("open", {"number": 3})[1])

    def test_the_list_is_added_only_where_it_fits(self):
        self.bills()
        self.assertEqual(self.kb.complete("How many bills?", "12 bills.", "search"), "12 bills.")
        self.assertEqual(self.kb.complete("What does the rent say?", "It says x.", "open"), "It says x.")
        written = "\n".join(f"- Bill (no. {i})" for i in range(1, 11))
        self.assertEqual(self.kb.complete("Which bills?", written, "search"), written + "\n\n(12 were found.)")
        both = self.kb.complete("Which bills?", "These:\n1. Bill (no. 1)\nThat was the top one.", "search")
        self.assertTrue(both.startswith("These:\n\n1. Bill (no. 1) — "))
        self.assertNotIn("top one", both)
        self.assertNotIn("puts the full list", self.kb.call("search", {"type": "Bill", "words": "zebra"})[0])
        self.assertEqual(self.kb.complete("Which?", "I found no zebra among the 12.", "search"), "I found no zebra among the 12.")
        self.kb.call("search", {"type": "Book"})
        self.assertEqual(self.kb.complete("Which?", "Two.", "search"), "Two.")

    def test_words_in_another_type_than_the_model_guessed(self):
        text, error = self.kb.call("search", {"type": "Book", "words": "beans"})
        self.assertFalse(error)
        self.assertIn("No Book matches that", text)
        self.assertIn("Garden plan (Page", text)

    def test_open_tasks_leave_out_the_done_ones_even_if_the_model_forgets(self):
        high = {"type": "Task", "space": "My Home", "where": [where("Priority", "is", "High")]}
        for question, done in (("Which of my open tasks are high priority?", False), ("what is still left to do?", False), ("high priority, not done yet", False),
                               ("Which tasks are high priority?", True), ("Open my shed task", True), ("open and finished tasks", True)):
            with self.subTest(question):
                self.kb.recall(question)
                text = self.kb.call("search", high)[0]
                self.assertEqual(("Paint shed" in text, "done ones are already left out" in text), (done, not done))
        self.kb.recall("open tasks")  # a condition of its own counts
        self.assertIn("Paint shed", self.kb.call("search", {"type": "Task", "where": [where("Status", "is", "Done")]})[0])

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
