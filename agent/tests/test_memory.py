"""Memories: the draft and the yes in the chat, what is written, and what they change in a search."""
import contextlib
import io
import json
import os
import stat
import tempfile
import unittest
from dataclasses import replace
from types import SimpleNamespace
from unittest import mock

from clair import settings
from clair.__main__ import setup
from clair.anytype import Refused
from clair.chat import Message
from clair.knowledge import KnowledgeError
from clair.loop import answer
from clair.memory import LEAVE_OUT, MEANING, NOTE, OWN, Desk, HomeSpace, Memory, load
from clair.model import ModelError
from clair.rest import ChatError
from clair.service import Checkpoint, Service
from clair.spaces import AnytypeSpaces
from clair.triggers import strength

from .fakes import FakeAnytype, FakeModel, FakeServer, calls, home_data, says
from .test_service import OWNER, FakeChat
from .test_spaces import Direct, where


def data():
    """Home has Priority [Low, High]; Work calls it Impact [I1, I2]."""
    d = home_data()
    d["types"]["bbb222"]["Task"]["Impact"] = {"format": "select", "options": ["I1", "I2"]}
    d["objects"][-1]["properties"]["Impact"] = "I1"
    return d


def spaces(*memories, only=None):
    return AnytypeSpaces(Direct(FakeAnytype(data())), only, memories=memories)


IMPACT = Memory(MEANING, "Work", "Impact", "priority", {"I1": "high"}, "I1 is the highest", "bbb222", "m1")
NO_WORK = Memory(LEAVE_OUT, "Work", words="leave out Work", space_id="bbb222", id="m2")


class UseTest(unittest.TestCase):
    def search(self, kb, **arguments):
        text, error = kb.call("search", arguments)
        self.assertFalse(error, text)
        return text

    def test_the_owners_words_find_the_real_property_and_option(self):
        high = {"type": "Task", "where": [where("Priority", "is", "High")]}
        self.assertNotIn("Send invoice", self.search(spaces(), **high))
        for means in ("high", "Highest"):
            with self.subTest(means):
                kb = spaces(Memory(MEANING, "Work", "Impact", "priority", {"I1": means}, space_id="bbb222", id="m"))
                text = self.search(kb, **high)
                for expected in ("Send invoice", "Renew passport", "Fix bike", '"Priority" is the property Impact', '"High" is Impact I1'):
                    self.assertIn(expected, text)
                self.assertNotIn("Not searched", text)
        self.assertIn("Impact (= priority) [I1 (= high), I2]", spaces(IMPACT).overview())
        self.assertIn("Send invoice", self.search(spaces(IMPACT), type="Task", where=[where("Impact", "is", "I1")]))

    def test_a_left_out_space_is_searched_only_when_named(self):
        kb = spaces(NO_WORK)
        text = self.search(kb, type="Task")
        self.assertNotIn("Send invoice", text)
        self.assertIn("Left out, as the user asked before: Work", text)
        self.assertIn("Send invoice", self.search(kb, type="Task", space="work"))
        self.assertIn('Space "Work" (left out', kb.overview())
        self.assertIn("Send invoice", self.search(spaces(NO_WORK, only=["Work"]), type="Task"))

    def test_notes_are_told_to_the_model(self):
        kb = spaces(Memory(NOTE, words="Keep answers short"), Memory(NOTE, "Work", words="Ask about Acme", space_id="bbb222"))
        for brief in (False, True):
            self.assertIn('- Keep answers short\n- Ask about Acme (about the space "Work")', kb.overview(brief))
        self.assertNotIn("remember", spaces().overview())
        many = spaces(*[Memory(NOTE, words=str(i) * 400) for i in range(5)])
        self.assertEqual(len(many.unused), 2)

    def test_a_memory_that_no_longer_fits_is_skipped_with_the_reason(self):
        kb = spaces(Memory(MEANING, "Work", "Impact", "", {"I9": "high"}, space_id="bbb222"), Memory(LEAVE_OUT, "Garage"),
                    Memory("Something"), Memory(LEAVE_OUT), Memory(MEANING, "Work", "Impact", space_id="bbb222"), IMPACT)
        self.assertEqual([why.split(".")[0] for _, why in kb.unused],
                         ['"Impact" has no option "I9"', 'there is no space "Garage"', 'it has no known kind ("Something")',
                          "it doesn't say which space it is about", 'it doesn\'t say what "Impact" or its options mean'])
        self.assertIn("(= priority)", kb.overview())

    def test_the_space_is_found_after_a_rename_and_after_an_edit(self):
        kb = spaces()
        self.assertEqual(kb.check_memory(Memory(LEAVE_OUT, "Old name", space_id="bbb222")).space, "Work")
        self.assertEqual(kb.check_memory(Memory(LEAVE_OUT, "My Home", space_id="bbb222")).space_id, "aaa111")


class TriggerTest(unittest.TestCase):
    def test_strength(self):
        for trigger, question, low, high in (
                ("Acme, invoice", "When did ACME last pay?", 1, 1), ("invoices", "is there an invoice open", .9, 1), ("invoice", "any invioce left?", .6, .9),
                ("late payment", "which payments are late?", .9, 1), ("late payment", "I was late today", .5, .5),
                ("When I ask about work or invoices", "what is there at work", 1, 1), ("When I ask about work or invoices", "when can I ask about it", 0, 0),
                ("trips abroad with the whole family in summer", "a family trip in summer", .9, 1), ("how many", "how many are open?", 1, 1),
                ("how many", "how are the many tasks", 0, 0), ("art", "party", 0, 0), ("weight", "height", 0, 0), ("2026", "2027", 0, 0),
                ("Dana's café", "where is danas CAFÉ", 1, 1), ("", "x", 0, 0), ("acme", "", 0, 0)):
            with self.subTest(trigger=trigger, question=question):
                self.assertTrue(low <= strength(trigger, question) <= high, strength(trigger, question))

    def test_only_the_notes_that_fit_go_with_the_question_closest_first(self):
        notes = [Memory(NOTE, words=w, trigger=t, id=w) for w, t in (("B", "january tasks open"), ("A", "passport"), ("C", "garden"))]
        kb = spaces(*notes, Memory(NOTE, words="Keep it short"), replace(NO_WORK, trigger="passport"))
        text, picked = kb.recall("Which tasks are open for my passport?")
        self.assertEqual(text, "- Strong match: A\n- Possible match: B")
        self.assertEqual([(p["memory"], p["strength"], p["given"]) for p in picked], [("A", 1.0, True), ("B", .67, True)])
        self.assertEqual(kb.overview().split("remember:")[1].strip(), "- Keep it short")
        self.assertTrue(next(s for s in kb.spaces if s.name == "Work").left_out)

    def test_a_meaning_with_a_trigger_still_works_in_every_search(self):
        kb = spaces(replace(IMPACT, trigger="urgent"))
        self.assertIn("(= priority)", kb.overview())
        self.assertIn('"Impact" means priority', kb.recall("anything urgent?")[0])

    def test_no_more_than_fit(self):
        kb = spaces(*[Memory(NOTE, words=str(i) * 400, trigger="tax") for i in range(6)])
        text, picked = kb.recall("tax")
        self.assertLessEqual(len(text), 1510)
        self.assertEqual([p["given"] for p in picked], [True] * 3 + [False] * 3)

    def test_the_model_gets_them_with_the_question_and_the_instructions_stay_the_same(self):
        note, model = Memory(NOTE, words="Dana has the photos", trigger="passport"), FakeModel(says("ok"))
        with_note = answer(model, spaces(note), "Where is my passport?")
        plain = answer(model, spaces(note), "What is due?")
        first, second = (r["messages"] for r in model.requests)
        self.assertEqual(first[0], second[0])
        self.assertIn("Dana has the photos", first[1]["content"])
        self.assertTrue(first[1]["content"].endswith("\n\nWhere is my passport?"))
        self.assertEqual(second[1]["content"], "What is due?")
        self.assertEqual(([m["strength"] for m in with_note.record()["memories"]], plain.memories), ([1.0], []))


class StoredTest(unittest.TestCase):
    def test_reads_back_what_it_stores(self):
        odd = Memory(MEANING, "Work", "A_b: *c*", "how <big>", {"1 = one": "low", "[x](y)": "high"}, "a = b\n`c` \\ d", "bbb222", "m4")
        for m in (IMPACT, NO_WORK, odd, Memory(NOTE, words="Keep it short; a = b\nProperty: *x*", id="m3", trigger="tax, *late* fee")):
            stored = {k: [v] if k == "clair_kind" else v for k, v in m.properties().items()}
            self.assertEqual(Memory.read(m.id, stored, m.body()), m)

    def test_what_it_says_is_in_the_body_and_only_what_finds_it_in_properties(self):
        self.assertEqual(IMPACT.properties(), {"clair_kind": MEANING, "clair_scope": ["Work"], "clair_trigger": "", "clair_space_id": "bbb222"})
        self.assertEqual([b["text"] for b in IMPACT.body()],
                         ["Property: Impact", "Also called: priority", "I1 = high", "In your words", "I1 is the highest"])

    def test_edits_made_in_the_app(self):
        blocks = [{"type": "paragraph", "text": "property: Impact"}, {"type": "divider"},
                  {"type": "paragraph", "text": "I2 = **medium**\nI1 = <u>high</u>"}, {"type": "heading_2", "text": "My own part"}, {"type": "paragraph", "text": "x = y"}]
        m = Memory.read("x", {"clair_kind": [MEANING], "clair_scope": ["Work"]}, blocks)
        self.assertEqual((m.property, m.values), ("Impact", {"I2": "medium", "I1": "high"}))

    def test_a_note_the_owner_widened_applies_everywhere(self):
        m = Memory.read("x", {"clair_kind": [NOTE], "clair_scope": ["All spaces"], "clair_space_id": "bbb222"}, [{"type": "paragraph", "text": "x"}])
        self.assertEqual((m.space, m.space_id, m.words), ("", "", "x"))

    def test_several_spaces_can_be_stored_but_are_not_used_yet(self):
        self.assertEqual(OWN["clair_scope"][1], "multi_select")  # can't be changed once it exists
        for scope in (["Work", "My Home"], ["All spaces", "Work"]):
            m = Memory.read("x", {"clair_kind": [LEAVE_OUT], "clair_scope": scope, "clair_space_id": "bbb222"}, [])
            kb = spaces(m)
            self.assertIn("groups of spaces aren't supported yet", kb.unused[0][1])
            self.assertFalse(any(s.left_out for s in kb.spaces))

    def test_loads_them_oldest_first_and_never_leaves_one_out(self):
        class Client(Direct):
            def __init__(self): pass
            def get(self, operation, **a):
                if operation == "list_types":
                    return {"data": [{"key": "clair_memory"}]}
                if operation == "search_space":
                    return {"data": [{"id": i, "properties": {"created_date": d}} for i, d in (("b", "2027"), ("a", "2026"))]}
                if self.gone == a["object_id"]:
                    raise Refused("gone")
                return {"properties": {"clair_kind": [NOTE], "clair_scope": ["All spaces"]}, "blocks": [{"type": "paragraph", "text": a["object_id"]}]}
        client = Client()
        client.gone = ""
        self.assertEqual([m.words for m in load(client, "h")], ["a", "b"])
        client.gone = "b"
        with self.assertRaises(KnowledgeError):
            load(client, "h")

    def test_loads_nothing_from_a_space_without_the_type(self):
        self.assertEqual(load(Direct(FakeAnytype(data())), "aaa111"), [])


class FakeHome:
    name = "Home space"

    def __init__(self):
        self.saved, self.broken = [], False

    def save(self, memory, key):
        if self.broken:
            raise ChatError("cut")
        self.saved.append((memory, key))
        return memory.id or "new"


def draft_call(**a):
    return calls("draft_memory", **a)


IMPACT_CALL = dict(kind="property", space="work", property="impact", also_called="priority", values=[{"option": "i1", "means": "high"}])


class DeskTest(unittest.TestCase):
    def setUp(self):
        self.home, self.memories, self.n = FakeHome(), [], 0

    def desk(self, *script):
        self.model, desk = FakeModel(*script or [says("")]), Desk("remember")
        desk.connect(self.home, lambda use: use(spaces(*self.memories)), self.model)
        return desk

    def say(self, desk, text, round=None, chat="main"):
        self.n += 1
        return desk.handle(Message(f"q{self.n}", "", "", OWNER, text, chat=chat), round or self.n)

    def test_a_yes_counts_only_in_the_chat_of_the_draft(self):
        desk = self.desk(draft_call(**IMPACT_CALL))
        self.say(desk, "remember: a")
        self.assertIn("in this chat", self.say(desk, "yes", chat="other"))
        self.assertEqual(desk.reminder(), "")
        self.assertIn("no memory open", self.say(desk, "trigger: x", chat="other"))
        self.assertEqual(self.home.saved, [])
        self.assertIn("Saved", self.say(desk, "yes"))

    def test_a_draft_is_shown_again_if_another_chat_saved_something_about_it(self):
        desk = self.desk(draft_call(**IMPACT_CALL))
        self.say(desk, "remember: a")
        self.say(desk, "remember: a", chat="other")
        self.assertIn("Saved", self.say(desk, "yes", chat="other"))
        again = self.say(desk, "yes")
        self.assertIn("from another chat", again)
        self.assertIn("This replaces", again)
        self.assertEqual(len(self.home.saved), 1)
        self.assertIn("Saved", self.say(desk, "yes"))
        self.assertEqual(len(self.home.saved), 2)

    def test_nothing_is_saved_before_the_yes(self):
        desk = self.desk(draft_call(**IMPACT_CALL))
        shown = self.say(desk, "Remember: in Work, Impact is the priority and I1 is the highest")
        self.assertIn('In "Work", "Impact" means priority: I1 = high', shown)
        self.assertIn("space: Work\n\ntrigger: none", shown)
        self.assertEqual(self.home.saved, [])
        self.assertIn("Saved", self.say(desk, "Yes!"))
        memory, key = self.home.saved[0]
        self.assertEqual((memory.property, memory.values, memory.space_id, key), ("Impact", {"I1": "high"}, "bbb222", "q1"))
        self.assertEqual(memory.words, "in Work, Impact is the priority and I1 is the highest")
        self.assertIn("Nothing is waiting", self.say(desk, "yes"))
        self.assertEqual(len(self.home.saved), 1)

    def test_only_the_start_of_a_message_counts(self):
        desk = self.desk()
        for text in ("do you remember: my passport?", "Remember when we went to Rome?", "What is due?", "yes, but which tasks?", "remembering"):
            self.assertIsNone(self.say(desk, text), text)
        self.assertEqual(self.model.requests, [])

    def test_the_model_gets_no_other_tool_and_a_note_keeps_the_owners_words(self):
        desk = self.desk(calls("search", type="Task"), draft_call(kind="note", space="Work", note="something else"))
        self.assertIn("**keep answers short**\n\nspace: all spaces\n\ntrigger: always", self.say(desk, "remember that keep answers short"))
        self.assertEqual([[t["name"] for t in r["tools"]] for r in self.model.requests], [["draft_memory"]] * 2)

    def test_no_or_a_new_draft_drops_the_old_one(self):
        desk = self.desk(draft_call(**IMPACT_CALL), draft_call(kind="leave_out", space="Garage"))
        self.say(desk, "remember: a")
        self.assertIn('there is no space "Garage"', self.say(desk, "remember: b"))
        self.assertIn("Nothing is waiting", self.say(desk, "yes"))
        desk = self.desk(draft_call(**IMPACT_CALL))
        self.say(desk, "remember: a")
        self.assertIn("Dropped", self.say(desk, "no"))
        self.say(desk, "yes")
        self.assertEqual(self.home.saved, [])

    def test_a_yes_sent_before_the_draft_was_shown_does_not_count(self):
        desk = self.desk(draft_call(**IMPACT_CALL))
        self.say(desk, "remember: a", round=5)
        self.assertIn("came before", self.say(desk, "yes", round=5))
        self.assertEqual(self.home.saved, [])
        self.assertIn("Saved", self.say(desk, "yes", round=6))

    def test_a_mistake_is_given_back_to_the_model(self):
        desk = self.desk(draft_call(**{**IMPACT_CALL, "values": [{"option": "High", "means": "high"}]}), draft_call(**IMPACT_CALL))
        self.assertIn("I1 = high", self.say(desk, "remember: a"))
        self.assertIn("Its options: I1, I2", self.model.requests[1]["messages"][-1]["content"])

    def test_a_memory_about_the_same_thing_is_changed_not_added(self):
        self.memories = [IMPACT, NO_WORK]
        desk = self.desk(draft_call(**{**IMPACT_CALL, "values": [{"option": "I2", "means": "high"}]}))
        self.assertIn("replaces", self.say(desk, "remember: a"))
        self.say(desk, "yes")
        self.assertEqual(self.home.saved[0][0].id, "m1")
        desk = self.desk(draft_call(kind="leave_out", space="Work"))
        self.assertIn("already", self.say(desk, "remember: b"))

    def test_failures(self):
        self.assertIn("Nothing was saved", self.say(self.desk(ModelError("slow", "timeout")), "remember: a"))
        self.assertIn("too long", self.say(self.desk(), "remember: " + "a" * 600))
        desk = self.desk(draft_call(**IMPACT_CALL))
        self.say(desk, "remember: a")
        self.home.broken = True
        self.assertIn("Reply yes to try again", self.say(desk, "yes"))
        self.home.broken = False
        self.say(desk, "yes")
        self.assertEqual(len(self.home.saved), 1)

    def test_a_note_is_drafted_with_a_trigger(self):
        desk = self.desk(draft_call(kind="note", trigger="Acme, when I ask, late payment"))
        self.assertIn("Used when you mention Acme, late payment.", self.say(desk, "remember: Acme always pays late"))
        self.assertIn("Used for every question.", self.say(self.desk(draft_call(kind="note")), "remember: keep it short"))
        # Seen from qwen3.5:4b: a trigger for a note about how to answer. It would hardly ever be used.
        style = draft_call(kind="note", about="how you answer", trigger="bullet points")
        self.assertIn("Used for every question.", self.say(self.desk(style), "remember: use bullet points"))
        self.assertIn("Used for every question.", self.say(self.desk(draft_call(kind="note", trigger="x")), "remember: a b. Trigger: Always"))

    def test_the_owner_can_choose_the_trigger(self):
        desk = self.desk(draft_call(kind="note", trigger="something"))
        self.say(desk, "remember: Acme always pays late. Trigger: Acme, invoice")
        self.say(desk, "yes")
        saved = self.home.saved[0][0]
        self.assertEqual((saved.words, saved.trigger), ("Acme always pays late.", "Acme, invoice"))
        self.assertNotIn("Trigger: Acme", self.model.requests[0]["messages"][-1]["content"])
        self.assertIn("no words", self.say(self.desk(draft_call(kind="note")), "remember: x. trigger: !!"))
        self.assertIn("trigger is too long", self.say(self.desk(), "remember: x. trigger: " + "a" * 201))

    def test_a_trigger_can_be_changed_and_is_not_lost(self):
        self.memories = [replace(IMPACT, trigger="urgent"), Memory(NOTE, words="Acme pays late", id="n1", trigger="Acme")]
        desk = self.desk(draft_call(**{**IMPACT_CALL, "values": [{"option": "I2", "means": "high"}]}))
        self.assertIn("pointed out when you mention urgent", self.say(desk, "remember: a"))
        desk = self.desk(draft_call(kind="note"))
        self.assertIn("replaces", self.say(desk, "remember: Acme pays late trigger: invoice"))
        self.say(desk, "yes")
        self.assertEqual((self.home.saved[0][0].id, self.home.saved[0][0].trigger), ("n1", "invoice"))
        self.assertIn("Used for every question.", self.say(self.desk(draft_call(kind="note")), "remember: Acme pays late trigger: always"))

    def note_draft(self, *more):
        desk = self.desk(draft_call(kind="note"), *more)
        self.say(desk, "remember: sort by impact")
        return desk

    def test_one_part_of_a_draft_is_changed_without_the_model(self):
        desk = self.note_draft()
        self.assertIn("trigger: tasks, to-do\n\nUsed when you mention tasks, to-do.", self.say(desk, "trigger: tasks, to-do"))
        self.assertIn("space: Work", self.say(desk, "Change the space to work"))
        self.assertIn("trigger: tasks, to-do, effort", self.say(desk, "add trigger: effort"))
        self.assertIn("**sort by Impact, then due date**", self.say(desk, "remember: memory: sort by Impact, then due date"))
        self.assertEqual((len(self.model.requests), self.home.saved), (1, []))
        self.say(desk, "yes")
        saved = self.home.saved[0][0]
        self.assertEqual((saved.words, saved.space_id, saved.trigger), ("sort by Impact, then due date", "bbb222", "tasks, to-do, effort"))

    def test_several_parts_in_one_message(self):
        desk = self.note_draft()
        self.say(desk, "space: Work\nmemory: **easy tasks first**. Trigger: tasks")
        self.say(desk, "yes")
        saved = self.home.saved[0][0]
        self.assertEqual((saved.words, saved.space, saved.trigger), ("easy tasks first.", "Work", "tasks"))
        shown = self.say(self.note_draft(), "trigger: a1\nspace: all")
        self.assertIn("space: all spaces\n\ntrigger: a1", shown)

    def test_the_lines_of_a_reply_can_be_sent_back(self):
        """With blank lines between them, as the owner did on 2026-12-31. That stopped the service."""
        for gap in ("\n", "\n\n", "\n \n\n"):
            desk = self.note_draft()
            shown = self.say(desk, gap + gap.join(('memory: rank by "Impact"', "space: Work", "trigger: task, impact")) + gap)
            self.assertIn('memory: **rank by "Impact"**\n\nspace: Work\n\ntrigger: task, impact\n\n', shown)
            self.assertIn("**rank by", self.say(desk, shown.split("\n\n", 1)[1].split("\n\nUsed")[0]))

    def test_the_open_memory_is_known_after_a_restart(self):
        self.memories, store = [Memory(NOTE, words="a", id="n1")], Checkpoint(":memory:")
        self.addCleanup(store.close)
        for text, expected in (("remember 1", "Memory 1"), ("trigger: x", "Used when you mention x")):
            desk = Desk("remember", store=store)
            desk.connect(self.home, lambda use: use(spaces(*self.memories)), FakeModel(says("")))
            self.assertIn(expected, self.say(desk, text))

    def test_a_wrong_change_keeps_the_draft_and_needs_a_new_yes(self):
        desk = self.note_draft()
        for text, why in (("space: Garage", 'no space "Garage"'), ("trigger:", "nothing after trigger"), ("trigger: !!", "no words")):
            shown = self.say(desk, text, round=50)
            self.assertIn(why, shown)
            self.assertIn("**sort by impact**", shown)
        self.assertIn("came before", self.say(desk, "yes", round=50))
        self.assertEqual(self.home.saved, [])

    def test_the_words_of_a_meaning_are_worked_out_again(self):
        desk = self.desk(draft_call(**IMPACT_CALL), draft_call(**{**IMPACT_CALL, "values": [{"option": "I2", "means": "high"}]}))
        self.say(desk, "remember: a trigger: urgent")
        self.assertIn("I2 = high**\n\nspace: Work\n\ntrigger: urgent", self.say(desk, "memory: I2 is the highest"))
        self.assertEqual(self.model.requests[1]["messages"][-1]["content"], 'In "Work", I2 is the highest')
        self.assertIn("always about one space", self.say(desk, "space: all"))

    def test_a_saved_memory_is_opened_by_number_or_right_after_saving(self):
        self.memories = [IMPACT, Memory(NOTE, words="sort by effort", id="n1")]
        desk = self.desk()
        self.assertIn("no memory open", self.say(desk, "trigger: x"))
        self.assertIsNone(self.say(desk, "change the space to blue"))
        self.assertIn("2. sort by effort", self.say(desk, "remember"))
        self.assertIn("no memory 3", self.say(desk, "remember 3"))
        self.assertIn("Memory 2:\n\nmemory: **sort by effort**", self.say(desk, "remember 2"))
        self.assertIn("Nothing is waiting", self.say(desk, "yes"))
        self.assertIn("replaces", self.say(desk, "trigger: tasks"))
        self.assertIn("First reply yes or no", self.say(desk, "remember 1"))
        self.say(desk, "yes")
        self.memories[1] = replace(self.memories[1], words="edited in the app", trigger="tasks")
        self.assertIn("**edited in the app**\n\nspace: Work", self.say(desk, "space: Work"))
        self.say(desk, "yes")
        self.assertEqual([(m.id, m.words) for m, _ in self.home.saved], [("n1", "sort by effort"), ("n1", "edited in the app")])
        self.memories = []
        self.assertIn("no longer exists", self.say(desk, "trigger: y"))

    def test_nothing_is_lost_without_saying_so(self):
        desk = self.desk(draft_call(**IMPACT_CALL), draft_call(kind="note"))
        self.memories = []
        shown = self.say(desk, "remember: in Work, Impact is the priority. Status tells how far it is. trigger: x")
        self.assertIn("Not in it: Status.", shown)
        self.assertIn("means priority", desk.reminder())
        self.assertRegex(self.say(desk, "remember: b"), r'I dropped the draft before this one.*"Impact" means priority')
        self.say(desk, "no")
        self.assertEqual(desk.reminder(), "")

    def test_a_misspelled_keyword_is_not_left_to_the_model(self):
        for text in ("renember: x", "Rember: x", "remembr : x"):
            self.assertIn("I understood", self.say(self.desk(draft_call(kind="note")), text), text)
        for text in ("reminder: x", "renember x", "member: x"):
            self.assertIsNone(self.say(self.desk(), text), text)

    def test_the_keyword_alone_lists_them(self):
        self.assertIn("no memories yet", self.say(self.desk(), "Remember"))
        self.memories = [IMPACT, Memory(LEAVE_OUT, "Garage", id="m9")]
        listed = self.say(self.desk(), "remember:")
        self.assertIn("I1 = high\n", listed)
        self.assertIn("(not in use: there is no space", listed)

    def test_without_a_home_space(self):
        desk = Desk("remember")
        self.assertIn("clair setup", self.say(desk, "remember: x"))
        self.assertIsNone(self.say(desk, "yes"))

    def test_in_the_service(self):
        """The queue gives each reading of the chat its own round, and leaves other messages to the model."""
        checkpoint = Checkpoint(":memory:")
        self.addCleanup(checkpoint.close)
        chat = FakeChat(Message("a", "001", "001", OWNER, "remember: x"), Message("b", "002", "002", OWNER, "yes"),
                        Message("c", "003", "003", OWNER, "question"))
        service = Service(chat, checkpoint, lambda q: "A: " + q, command=self.desk(draft_call(**IMPACT_CALL)).handle)
        service.catch_up()
        self.assertEqual((self.home.saved, chat.posted[2]), ([], ("c", "A: question")))
        chat.all.append(Message("d", "900", "900", OWNER, "yes"))
        service.catch_up()
        self.assertEqual(len(self.home.saved), 1)


class HomeServer:
    """A bot with a few spaces. Remembers what is created."""

    def __init__(self):
        def m(who, role): return {"id": f"_{who}", "name": who.title(), "identity": f"ID-{who}", "role": role}
        bot, sam = m("bot", "editor"), m("sam", "owner")
        self.members = {"home": [bot, sam], "team": [bot, sam, m("eve", "editor")], "direct": [bot, m("sam", "editor")], "own": [m("bot", "owner")]}
        self.made, self.refuse = {"properties": [], "types": [], "objects": [], "properties/clair_scope/options": [{"name": "Team"}]}, 0

    def serve(self):
        def handler(method, path, headers, body):
            parts = path.partition("?")[0].split("/")[3:]
            if not parts:
                return 200, {}, {"data": [{"id": s, "name": s.title()} for s in self.members]}
            what = "/".join(parts[1:])
            if what == "members/me":
                return 200, {}, self.members[parts[0]][0]
            if what == "members":
                return 200, {}, {"data": self.members[parts[0]]}
            if what == "objects/m1" and method == "GET":
                return 200, {}, {"blocks": [{"id": "b1"}, {"id": "b2", "indent": 1}, {"id": "b3"}]}
            if what == "types/clair_memory" and method == "GET":
                return 200, {}, {
                    "type_settings": {"property_definitions": self.made["types"][0]["property_definitions"]},
                    "blocks": [{"type": "dataview", "views": [{"id": "default", "columns": [{"property": "created_date"}, {"property": "name"}]}]}]}
            if method == "GET":
                return 200, {}, {"data": self.made[what]}
            if self.refuse:
                self.refuse -= 1
                return 429, {}, {"code": "rate_limit_exceeded"}
            self.made.setdefault(what, []).append({"key": body.get("api_key"), **body})
            return 201, {}, {"id": "new"}
        return FakeServer(handler)


@mock.patch("clair.memory.time.sleep", lambda s: None)
class HomeSpaceTest(unittest.TestCase):
    def setUp(self):
        self.fake = HomeServer()

    def test_makes_the_type_once_and_saves(self):
        with self.fake.serve() as s:
            home = HomeSpace("KEY", "ID-sam", "Home", s.url)
            self.fake.refuse = 1  # it is asked again after a 429
            self.assertTrue(home.ensure_type())
            self.assertFalse(home.ensure_type())
            self.assertEqual(home.save(IMPACT, "q1"), "m1")
            self.assertEqual(home.save(Memory(NOTE, words="Keep it short"), "q2"), "new")
            writes = [r for r in s.requests if r[0] != "GET"]
        self.assertEqual([p["key"] for p in self.fake.made["properties"]], list(OWN))
        view = self.fake.made["types/clair_memory"][0]["ops"]
        self.assertEqual(view[0]["columns"], {"created_date": None, "name": None})
        self.assertEqual([next(iter(op["columns"])) for op in view[1:]][:4], ["name", "clair_kind", "clair_scope", "clair_trigger"])
        self.assertEqual([t["layout"] for t in self.fake.made["types"]], ["note"])  # a name would be put in the body too
        self.assertTrue(all(r[1].startswith("/v2/spaces/home/") for r in writes))
        method, path, headers, body = writes[-2]
        self.assertEqual((method, path.partition("?")[0], headers["Idempotency-Key"]), ("PATCH", "/v2/spaces/home/objects/m1", "clair-memory-q1"))
        self.assertEqual([op.get("id") for op in body["ops"]], [None, "b1", "b3", None])
        self.assertEqual(body["ops"][-1]["blocks"], IMPACT.body())
        made = self.fake.made["objects"][0]
        self.assertEqual(made["properties"], {"clair_kind": NOTE, "clair_scope": ["All spaces"]})
        self.assertEqual(made["blocks"], [{"type": "paragraph", "text": "Keep it short"}])

    def test_a_type_from_before_the_trigger_gets_it_once(self):
        old = [{"property": p} for p in ("clair_kind", "clair_scope", "tag", "clair_space_id")]
        self.fake.made.update(types=[{"key": "clair_memory", "property_definitions": old}], properties=[{"key": k} for k in OWN if k != "clair_trigger"])
        with self.fake.serve() as s:
            home = HomeSpace("KEY", "ID-sam", "Home", s.url)
            self.assertTrue(home.ensure_type())
            method, path, _, body = [r for r in s.requests if r[0] != "GET"][-1]
            self.assertEqual((method, path, body), ("PATCH", "/v2/spaces/home/types/clair_memory",
                                                    {"ops": [{"op": "add_property", "property": "clair_trigger", "section": "featured"}]}))
            self.assertEqual(self.fake.made["properties"][-1]["key"], "clair_trigger")
            old.append({"property": "clair_trigger"})
            self.assertFalse(home.ensure_type())

    def test_only_a_private_space_the_owner_owns(self):
        with self.fake.serve() as s:
            for space, owner in (("team", "ID-sam"), ("direct", "ID-sam"), ("own", "ID-sam"), ("home", "ID-eve"), ("home", ""), ("nope", "ID-sam")):
                with self.subTest(space=space, owner=owner), self.assertRaises(ChatError) as e:
                    HomeSpace("KEY", owner, space, s.url)
                self.assertTrue(e.exception.fatal)
            home = HomeSpace("KEY", "ID-sam", "home", s.url)
            self.fake.members["home"].append({"id": "_eve", "name": "Eve", "identity": "ID-eve", "role": "viewer"})
            with self.assertRaisesRegex(ChatError, "It has 3"):
                home.save(IMPACT, "q1")
            self.assertEqual([r for r in s.requests if r[0] != "GET"], [])

    def setup_command(self, answer="", home=None, keyword=None, saved=None):
        out = io.StringIO()
        with tempfile.TemporaryDirectory() as d, self.fake.serve() as s, contextlib.redirect_stdout(out), contextlib.redirect_stderr(out), \
                mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": d, "ANYTYPE_API_BASE_URL": s.url, "CLAIR_OWNER": ""}):
            code = setup(SimpleNamespace(home=home, keyword=keyword), "KEY", saved or {}, lambda prompt: answer)
            path = settings.default_path()
            mode = stat.S_IMODE(os.stat(path).st_mode) if os.path.exists(path) else None
            return code, settings.load(), mode, out.getvalue()

    def test_setup_by_number_and_by_name(self):
        code, saved, mode, out = self.setup_command("1")
        self.assertEqual((code, saved, mode), (0, {"home_space": "home", "owner": "ID-sam", "keyword": "remember"}, 0o600))
        self.assertEqual([o["name"] for o in self.fake.made["properties/clair_scope/options"]], ["Team", "Own"])  # not the Direct Channel
        self.assertIn("1. Home (owner: Sam)", out)
        self.assertIn("Team: can't be used (3 members", out)
        self.assertNotIn("KEY", json.dumps(saved) + out)
        self.assertEqual(self.setup_command(home="HOME", keyword="note")[1]["keyword"], "note")

    def test_setup_changes_nothing_unless_a_fitting_space_is_chosen(self):
        for given in ({"answer": ""}, {"answer": "2"}, {"answer": "x"}, {"home": "team"}):
            with self.subTest(given):
                code, saved, _, _ = self.setup_command(**given)
                self.assertEqual((code, saved, self.fake.made["types"]), (1, {}, []))


if __name__ == "__main__":
    unittest.main()
