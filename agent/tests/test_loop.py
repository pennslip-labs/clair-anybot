import json
import unittest

from clair.knowledge import KnowledgeError, ToolGate
from clair.loop import ASK_AGAIN, LAST_STEP, NO_LOOKUP_NOTE, NO_TOOLS, READ_ONLY_NOTE, answer
from clair.model import ModelError, ModelReply, ToolCall
from clair.prompt import FULL, PRELOADED, SHORT, instruct, system_prompt
from clair.spaces import TOOLS

from .fakes import FakeKB, FakeModel, calls, says

HTTP_500 = ModelError("Ollama answered HTTP 500", "failed")


def last_message(model, request=-1):
    return model.requests[request]["messages"][-1]["content"]


class AnswerTest(unittest.TestCase):
    def test_looks_up_then_answers(self):
        model = FakeModel(calls("search", words="passport"), calls("open", number=1), says("Due in January (Renew passport)."))
        kb = FakeKB({"search": "1. Renew passport (Task)", "open": '{"due": "2027-01-15"}'})
        turn = answer(model, kb, "When is my passport due?")
        self.assertEqual((turn.reply, turn.by_model), ("Due in January (Renew passport).", True))
        self.assertEqual(kb.received, [("search", {"words": "passport"}), ("open", {"number": 1})])
        self.assertEqual(last_message(model), '{"due": "2027-01-15"}')

    def test_tool_error_goes_back_to_the_model(self):
        model = FakeModel(calls("search", space="Hme"), says("ok"))
        answer(model, FakeKB({"search": ('there is no space "Hme"', True)}), "q")
        self.assertEqual(last_message(model), 'there is no space "Hme"')


    def test_the_record_holds_what_the_reply_leaves_out(self):
        turn = answer(FakeModel(calls("search", words="x"), says("Found it.")), FakeKB(), "Where is x?")
        self.assertEqual(turn.reply, "Found it.")
        record = json.loads(json.dumps(turn.record()))
        self.assertEqual((record["question"], record["model"], record["reply"]), ("Where is x?", "fake", "Found it."))
        self.assertIn("- Task (4)", record["system_prompt"])
        self.assertEqual((record["calls"][0]["name"], record["calls"][0]["arguments"]), ("search", {"words": "x"}))
        self.assertEqual(len(record["model_seconds"]), 2)


    def test_what_was_not_searched_is_added_by_the_code(self):
        kb = FakeKB()
        kb.cut = lambda: "The search found 29 matches, but only 25 were listed for me."
        kb.gaps = lambda question: ['Work. "Impact" has no option "High"']
        for model in (FakeModel(says("Three tasks.")), FakeModel(says(""))):
            turn = answer(model, kb, "q")
            self.assertTrue(turn.reply.endswith('\n\n(Not searched: Work. "Impact" has no option "High")'), turn.reply)
            self.assertEqual(len(turn.record()["gaps"]), 1)


class InstructionsTest(unittest.TestCase):
    def ask(self, model, method="auto"):
        kb = FakeKB()
        ready = instruct(model, kb, ToolGate(kb).tools, method)
        return answer(model, kb, "q", instructions=ready), ready

    def test_what_was_preloaded_is_exactly_what_is_sent(self):
        model = FakeModel(says("ok"))
        turn, _ = self.ask(model)
        sent = model.requests[0]
        self.assertEqual(model.preloaded, [(sent["messages"][0]["content"], sent["tools"])])
        self.assertEqual((turn.prompting, turn.record()["prompting"]), (PRELOADED, PRELOADED))

    def test_short_prompt_when_it_cannot_be_preloaded_or_is_chosen(self):
        for method, problem in (("auto", "only 0.4 GB free"), ("short", "")):
            with self.subTest(method):
                model = FakeModel(says("ok"))
                model.cannot_preload = problem
                turn, ready = self.ask(model, method)
                sent = model.requests[0]
                self.assertEqual((turn.prompting, ready.reason), (SHORT, problem or "chosen"))
                self.assertLess(len(json.dumps(sent["tools"])), len(json.dumps(TOOLS)) * 0.7)
                self.assertLess(len(sent["messages"][0]["content"]), len(system_prompt(FakeKB().overview())) / 2)
                self.assertEqual([list(t["inputSchema"]["properties"]) for t in sent["tools"]], [list(t["inputSchema"]["properties"]) for t in TOOLS])
                self.assertEqual(len(model.preloaded), int(method == "auto"))

    def test_the_label_does_not_claim_a_preload_that_did_not_help(self):
        for reused, label in ((0.99, PRELOADED), (0.1, FULL), (None, PRELOADED)):
            with self.subTest(reused):
                self.assertEqual(self.ask(FakeModel(ModelReply("ok", reused=reused)))[0].prompting, label)


class AlwaysRepliesTest(unittest.TestCase):
    def assert_code_reply(self, turn, *parts):
        self.assertFalse(turn.by_model)
        self.assertTrue(turn.problem)
        for part in (*parts, "Nothing in Anytype was changed"):
            self.assertIn(part, turn.reply)

    def test_empty_answer_is_asked_again_once(self):
        model = FakeModel(ModelReply(thinking="the answer is 4"), says("4"))
        turn = answer(model, FakeKB(), "q")
        self.assertEqual((turn.reply, turn.by_model), ("4", True))
        self.assertEqual(last_message(model), ASK_AGAIN)

    def test_empty_twice_gets_a_reply_from_the_code_without_the_thinking(self):
        model = FakeModel(calls("search", words="tax"), calls("open", number=1), ModelReply(thinking="SECRET"))
        turn = answer(model, FakeKB(), "q")
        self.assert_code_reply(turn, 'searched for "tax"', "opened 1 object")
        self.assertNotIn("SECRET", turn.reply)
        self.assertEqual(len(model.requests), 4)

    def test_tool_call_written_as_text_is_not_an_answer(self):
        for text in ('{"name": "find", "arguments": {}}', '```json\n[{"name": "find"}]\n```', "<tool_call>find</tool_call>"):
            with self.subTest(text):
                self.assertEqual(answer(FakeModel(says(text), says("fine")), FakeKB(), "q").reply, "fine")

    def test_http_500_then_answers_without_tools(self):
        model = FakeModel(calls("search", words="x"), HTTP_500, says("Found x."))
        turn = answer(model, FakeKB({"search": "1. x (Page)"}), "q")
        self.assertEqual((turn.reply, turn.by_model), ("Found x.", True))
        self.assertIsNone(model.requests[-1]["tools"])
        self.assertEqual(last_message(model), NO_TOOLS)

    def test_http_500_before_any_lookup_marks_the_answer(self):
        turn = answer(FakeModel(HTTP_500, says("Your passport is due in May.")), FakeKB(), "q")
        self.assertIn(NO_LOOKUP_NOTE, turn.reply)

    def test_http_500_every_time_does_not_loop(self):
        model = FakeModel(HTTP_500)
        self.assert_code_reply(answer(model, FakeKB(), "q"), "the model failed")
        self.assertEqual(len(model.requests), 2)

    def test_model_that_never_responds(self):
        model = FakeModel(ModelError("no response", "timeout"))
        self.assert_code_reply(answer(model, FakeKB(), "q"), "took too long")
        self.assertEqual(len(model.requests), 1)

    def test_time_limit_covers_the_whole_question(self):
        model = FakeModel(says("too late"))
        self.assert_code_reply(answer(model, FakeKB(), "q", time_limit=0), "took too long")
        self.assertEqual(model.requests, [])

    def test_model_that_only_calls_tools(self):
        model = FakeModel(calls("search", words="x"))
        self.assert_code_reply(answer(model, FakeKB(), "q", max_steps=5), "without answering")
        self.assertEqual(len(model.requests), 5)
        self.assertEqual(last_message(model), LAST_STEP)

    def test_anytype_fails_midway(self):
        turn = answer(FakeModel(calls("search")), FakeKB({"search": KnowledgeError("HTTP 500")}), "q")
        self.assert_code_reply(turn, "can't reach Anytype")


class GateTest(unittest.TestCase):
    def test_model_is_offered_only_the_read_tools(self):
        model = FakeModel(says("hi"))
        answer(model, FakeKB(), "q")
        self.assertEqual([t["name"] for t in model.requests[0]["tools"]], ["search", "open"])

    def test_every_write_tool_is_refused_and_never_sent(self):
        writes = ["create", "set_properties", "add_blocks", "edit_text", "create_object", "find"]
        for name in [*writes, "delete_object", "SET_PROPERTIES", ""]:
            with self.subTest(name):
                kb = FakeKB()
                turn = answer(FakeModel(calls(name, object="1"), says("Done, I changed it!")), kb, "q")
                self.assertEqual(kb.received, [])
                self.assertTrue(turn.calls[0].refused)
                self.assertIn(READ_ONLY_NOTE, turn.reply)

    def test_arguments_that_are_not_an_object(self):
        kb = FakeKB()
        model = FakeModel(ModelReply(tool_calls=[ToolCall("search", "{oops")]), says("ok"))
        turn = answer(model, kb, "q")
        self.assertEqual((kb.received, turn.reply), ([], "ok"))


class ResultBudgetTest(unittest.TestCase):
    def test_long_results_are_cut_and_say_so(self):
        model = FakeModel(calls("open", number=1), calls("open", number=2), calls("open", number=3), says("ok"))
        answer(model, FakeKB({"open": "x" * 100_000}), "q")
        results = [m["content"] for m in model.requests[-1]["messages"] if m["role"] == "tool"]
        self.assertTrue(all("cut here" in r for r in results))
        self.assertLess(sum(map(len, results)), 8192 * 3)


if __name__ == "__main__":
    unittest.main()
