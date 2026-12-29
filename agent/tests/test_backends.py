"""The Ollama backend, the MCP client and the command, against fake local servers."""
import contextlib
import io
import json
import os
import time
import unittest
from unittest import mock

from clair.__main__ import main
from clair.anytype import AnytypeMCP
from clair.knowledge import KnowledgeError
from clair.model import ModelError
from clair.ollama import OllamaModel, base_url, split_thinking

from .fakes import SMALL_TIER, FakeServer

TOOL = [{"name": "spaces", "description": "d", "inputSchema": {"type": "object"}}]
ASK = [{"role": "user", "content": "q"}]


def ollama(chat, values=(True, False), version="0.40.25"):
    """A fake Ollama. chat: list of (status, body), the last one repeating."""
    chat = list(chat)

    def handler(method, path, headers, body):
        if path == "/api/version":
            return 200, {}, {"version": version}
        if path == "/api/show":
            if body["model"] == "missing":
                return 404, {}, {"error": "model not found"}
            return 200, {}, {"capabilities": ["tools", "thinking"], "thinking": {"values": list(values)}}
        status, out = chat.pop(0) if len(chat) > 1 else chat[0]
        return status, {}, out() if callable(out) else out
    return FakeServer(handler)


def message(**m):
    return 200, {"message": {"role": "assistant", "content": "", **m}}


ERROR = (500, {"error": "expected element type <function> but have <parameter>"})


def chats(server):
    return [r[3] for r in server.requests if r[1] == "/api/chat"]


class OllamaTest(unittest.TestCase):
    def test_sends_think_and_tools_and_reads_the_reply(self):
        with ollama([message(thinking="hm", tool_calls=[{"function": {"name": "find", "arguments": {"space": "a"}}}])]) as s:
            m = OllamaModel(host=s.url)
            self.assertEqual(m.prepare(), [])
            r = m.chat(ASK, TOOL, 5)
        self.assertEqual((r.tool_calls[0].name, r.tool_calls[0].arguments, r.thinking, r.text), ("find", {"space": "a"}, "hm", ""))
        sent = chats(s)[0]
        self.assertIs(sent["think"], True)
        self.assertEqual(sent["options"]["num_ctx"], 8192)
        self.assertEqual(sent["tools"][0]["function"]["parameters"], {"type": "object"})

    def test_http_500_is_retried_once_with_thinking_on(self):
        with ollama([ERROR, message(content="hi")]) as s:
            m = OllamaModel(host=s.url, think=False)
            m.prepare()
            self.assertEqual(m.chat(ASK, TOOL, 5).text, "hi")
        self.assertEqual([c["think"] for c in chats(s)], [False, True])
        self.assertNotEqual(*[c["options"]["seed"] for c in chats(s)])

    def test_http_500_twice_gives_up(self):
        with ollama([ERROR]) as s:
            m = OllamaModel(host=s.url)
            m.prepare()
            with self.assertRaises(ModelError) as e:
                m.chat(ASK, TOOL, 5)
        self.assertEqual((e.exception.kind, len(chats(s))), ("failed", 2))

    def test_http_500_is_not_retried_when_the_model_cannot_think(self):
        with ollama([ERROR], values=[False]) as s:
            m = OllamaModel(host=s.url, think=False)
            m.prepare()
            with self.assertRaises(ModelError):
                m.chat(ASK, TOOL, 5)
        self.assertEqual(len(chats(s)), 1)

    def test_no_response_is_a_timeout_and_not_retried(self):
        with ollama([(200, lambda: time.sleep(1) or {})]) as s:
            m = OllamaModel(host=s.url)
            m.prepare()
            with self.assertRaises(ModelError) as e:
                m.chat(ASK, TOOL, 0.2)
            self.assertEqual((e.exception.kind, len(chats(s))), ("timeout", 1))

    def test_prepare_checks(self):
        with ollama([message()], values=[False], version="0.41.0") as s:
            with self.assertRaisesRegex(ModelError, "thinking on"):
                OllamaModel(host=s.url).prepare()
            with self.assertRaisesRegex(ModelError, "ollama pull missing"):
                OllamaModel("missing", host=s.url).prepare()
            self.assertIn("0.41.0", OllamaModel(host=s.url, think=False).prepare()[0])

    def test_unreachable(self):
        with self.assertRaises(ModelError) as e:
            OllamaModel(host="http://127.0.0.1:1").prepare()
        self.assertEqual(e.exception.kind, "unavailable")

    def test_split_thinking(self):
        for content, want in [("hi", ("hi", "")), ("<think>a</think>hi", ("hi", "a")), ("a</think>hi", ("hi", "a")),
                              ("<think>never closed", ("", "never closed")), ("x <think>a</think>y", ("x y", "a"))]:
            with self.subTest(content):
                self.assertEqual(split_thinking(content), want)

    def test_base_url(self):
        for host, want in [(None, "http://127.0.0.1:11434"), ("0.0.0.0", "http://127.0.0.1:11434"),
                           ("box:99", "http://box:99"), ("https://box/", "https://box")]:
            self.assertEqual(base_url(host), want)


def bot(event_stream=False, status=200):
    def handler(method, path, headers, body):
        if status != 200:
            return status, {}, {"message": "no"}
        if method == "DELETE" or "id" not in body:
            return 202, {}, b""
        if body["method"] == "initialize":
            return 200, {"Mcp-Session-Id": "s1"}, {"jsonrpc": "2.0", "id": body["id"], "result": {}}
        if headers.get("Mcp-Session-Id") != "s1":
            return 400, {}, {"message": "no session"}
        if body["method"] == "tools/list":
            out = {"result": {"tools": SMALL_TIER}}
        elif body["params"]["name"] == "find":
            out = {"result": {"content": [{"type": "text", "text": "bad space"}], "isError": True}}
        else:
            out = {"result": {"content": [{"type": "text", "text": "Home — abc123"}]}}
        out = {"jsonrpc": "2.0", "id": body["id"], **out}
        return 200, {}, f"event: message\ndata: {json.dumps(out)}\n\n" if event_stream else out
    return FakeServer(handler)


class AnytypeTest(unittest.TestCase):
    def test_one_session_used_and_closed(self):
        for event_stream in (False, True):
            with self.subTest(event_stream=event_stream), bot(event_stream) as s:
                with AnytypeMCP("KEY", s.url) as kb:
                    self.assertEqual(len(kb.tools()), 8)
                    self.assertEqual(kb.call("spaces", {}), ("Home — abc123", False))
                    self.assertEqual(kb.call("find", {}), ("bad space", True))
                self.assertEqual([r[0] for r in s.requests].count("DELETE"), 1)
                self.assertEqual({r[1] for r in s.requests}, {"/mcp/small"})
                self.assertTrue(all(r[2]["Authorization"] == "Bearer KEY" for r in s.requests))

    def test_space_copied_with_its_name_is_reduced_to_the_id(self):
        with bot() as s, AnytypeMCP("KEY", s.url) as kb:
            kb.call("describe", {"space": "My — Home — abc123", "type": "Task"})
            kb.call("describe", {"space": "abc123", "type": "Task"})
        sent = [r[3]["params"]["arguments"]["space"] for r in s.requests if r[3] and r[3]["method"] == "tools/call"]
        self.assertEqual(sent, ["abc123", "abc123"])

    def test_wrong_key_says_what_to_check(self):
        with bot(status=401) as s, self.assertRaisesRegex(KnowledgeError, "ANYTYPE_API_KEY"):
            AnytypeMCP("KEY", s.url)

    def test_unreachable(self):
        with self.assertRaisesRegex(KnowledgeError, "anytype-cli"):
            AnytypeMCP("KEY", "http://127.0.0.1:1")


class CommandTest(unittest.TestCase):
    def run_main(self, argv, env):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, env, clear=True), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(argv)
        return code, out.getvalue(), err.getvalue()

    def test_ask_and_check(self):
        with ollama([message(tool_calls=[{"function": {"name": "spaces", "arguments": {}}}]), message(content="You have Home.")]) as o, bot() as b:
            env = {"ANYTYPE_API_KEY": "KEY", "ANYTYPE_API_BASE_URL": b.url, "OLLAMA_HOST": o.url}
            self.assertEqual(self.run_main(["ask", "Which spaces?"], env), (0, "You have Home.\n", "  spaces {}\n"))
            code, out, _ = self.run_main(["check"], env)
            self.assertEqual(code, 0)
            self.assertIn("spaces, find, read, describe", out)

    def test_no_key(self):
        self.assertEqual(self.run_main(["check"], {})[0], 2)


if __name__ == "__main__":
    unittest.main()
