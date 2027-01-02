"""The Ollama backend, the MCP client and the command, against fake local servers."""
import contextlib
import io
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

from clair.__main__ import main
from clair.anytype import AnytypeMCP, Refused
from clair.chat import ChatError
from clair.knowledge import KnowledgeError
from clair.model import ModelError
from clair.ollama import OllamaModel, base_url, split_thinking
from clair.service import Checkpoint

from .fakes import FULL_TIER, FakeAnytype, FakeServer, home_data
from .test_service import FakeChat, msg

TOOL = [{"name": "spaces", "description": "d", "inputSchema": {"type": "object"}}]
ASK = [{"role": "user", "content": "q"}]


def ollama(chat, values=(True, False), version="0.40.25", preload={}):
    """A fake Ollama. chat: list of (status, body), the last one repeating."""
    chat = list(chat)

    def handler(method, path, headers, body):
        if path == "/api/version":
            return 200, {}, {"version": version}
        if path == "/api/show":
            if body["model"] == "missing":
                return 404, {}, {"error": "model not found"}
            return 200, {}, {"capabilities": ["tools", "thinking"], "thinking": {"values": list(values)}}
        if not body["messages"] or body["options"].get("num_predict") == 1:
            return 200, {}, preload  # loading the model, or reading the instructions ahead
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

    def test_preload_sends_the_same_settings_as_the_question(self):
        with ollama([(200, {"message": {"content": "hi"}, "prompt_eval_count": 200, "prompt_eval_cached_count": 190})]) as s, \
                mock.patch("clair.ollama.free_memory", return_value=8):
            m = OllamaModel(host=s.url)
            m.prepare()
            self.assertEqual(m.preload("Rules", TOOL, 5), "")
            self.assertEqual(m.chat([{"role": "system", "content": "Rules"}, *ASK], TOOL, 5).reused, 0.95)
        load, first, second, question = chats(s)
        self.assertEqual(load["messages"], [])
        self.assertEqual([x["role"] for x in first["messages"] + second["messages"]], ["system", "system", "user"])
        for sent in (first, second):
            self.assertEqual(sent["options"].pop("num_predict"), 1)
            self.assertEqual({k: v for k, v in sent.items() if k != "messages"}, {k: v for k, v in question.items() if k != "messages"})
        self.assertEqual(question["keep_alive"], "30m")

    def test_low_memory_is_not_preloaded_and_frees_the_model_sooner(self):
        with ollama([message(content="hi")]) as s:
            m = OllamaModel(host=s.url)
            m.prepare()
            for free, works in ((0.4, False), (None, True), (0.4, False)):  # None: this system doesn't say
                with self.subTest(free), mock.patch("clair.ollama.free_memory", return_value=free):
                    self.assertEqual(m.preload("Rules", TOOL, 5) == "", works)
                    m.chat(ASK, TOOL, 5)
                    self.assertEqual(chats(s)[-1]["keep_alive"], "30m" if works else "1m")

    def test_a_failed_preload_is_a_reason_not_an_error(self):
        def handler(method, path, headers, body):
            return 500, {}, {"error": "model requires more system memory"}
        with FakeServer(handler) as s:
            self.assertIn("more system memory", OllamaModel(host=s.url).preload("Rules", TOOL, 5))

    def test_unreachable(self):
        with self.assertRaises(ModelError) as e:
            OllamaModel(host="http://127.0.0.1:1").prepare()
        self.assertEqual(e.exception.kind, "unavailable")

    def test_preloading_has_one_time_limit_for_everything(self):
        def handler(method, path, headers, body):
            time.sleep(0.2)
            return 200, {}, {}
        with FakeServer(handler) as s, mock.patch("clair.ollama.free_memory", return_value=8):
            self.assertIn("took more than", OllamaModel(host=s.url).preload("Rules", TOOL, 0.3))

    def test_split_thinking(self):
        for content, want in [("hi", ("hi", "")), ("<think>a</think>hi", ("hi", "a")), ("a</think>hi", ("hi", "a")),
                              ("<think>never closed", ("", "never closed")), ("x <think>a</think>y", ("x y", "a"))]:
            with self.subTest(content):
                self.assertEqual(split_thinking(content), want)

    def test_base_url(self):
        for host, want in [(None, "http://127.0.0.1:11434"), ("0.0.0.0", "http://127.0.0.1:11434"),
                           ("box:99", "http://box:99"), ("https://box/", "https://box")]:
            self.assertEqual(base_url(host), want)


class AnytypeTest(unittest.TestCase):
    def test_one_session_used_and_closed(self):
        for event_stream in (False, True):
            with self.subTest(event_stream=event_stream), FakeAnytype(home_data()).serve(event_stream=event_stream) as s:
                with AnytypeMCP("KEY", s.url) as api:
                    self.assertEqual([r["name"] for r in api.rows("list_spaces")[0]], ["My Home", "Work"])
                    with self.assertRaises(Refused):
                        api.get("list_types", space_id="nope")
                self.assertEqual([r[0] for r in s.requests].count("DELETE"), 1)
                self.assertEqual({r[1] for r in s.requests}, {"/mcp/full"})
                self.assertTrue(all(r[2]["Authorization"] == "Bearer KEY" for r in s.requests))

    def test_writes_are_never_sent(self):
        fake = FakeAnytype(home_data())
        with fake.serve() as s, AnytypeMCP("KEY", s.url) as api:
            for name in [t["name"] for t in FULL_TIER if not (t.get("annotations") or {}).get("readOnlyHint")]:
                with self.subTest(name), self.assertRaises(KnowledgeError):
                    api.get(name, space_id="aaa111")
        self.assertEqual(fake.calls, [])

    def test_an_operation_the_server_no_longer_marks_read_only_is_not_used(self):
        tools = [{**t, "annotations": {}} if t["name"] == "search_space" else t for t in FULL_TIER]
        with FakeAnytype(home_data()).serve(tools=tools) as s, self.assertRaisesRegex(KnowledgeError, "search_space"):
            AnytypeMCP("KEY", s.url)

    def test_wrong_key_says_what_to_check(self):
        with FakeAnytype(home_data()).serve(status=401) as s, self.assertRaisesRegex(KnowledgeError, "ANYTYPE_API_KEY"):
            AnytypeMCP("KEY", s.url)

    def test_unreachable(self):
        with self.assertRaisesRegex(KnowledgeError, "anytype-cli"):
            AnytypeMCP("KEY", "http://127.0.0.1:1")


class CommandTest(unittest.TestCase):
    def run_main(self, argv, env):
        out, err = io.StringIO(), io.StringIO()
        env = {"XDG_CONFIG_HOME": "/nonexistent", **env}  # not the settings of whoever runs the tests
        with mock.patch.dict(os.environ, env, clear=True), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
                mock.patch("clair.ollama.free_memory", return_value=8):
            code = main(argv)
        return code, out.getvalue(), err.getvalue()

    def test_only_the_answer_is_shown_and_the_rest_goes_in_the_record(self):
        search = message(tool_calls=[{"function": {"name": "search", "arguments": {"words": "passport"}}}])
        with ollama([search, message(content="It is in January."), search, message(content="It is in January.")]) as o, \
                FakeAnytype(home_data()).serve() as b, tempfile.TemporaryDirectory() as d:
            env = {"ANYTYPE_API_KEY": "KEY", "ANYTYPE_API_BASE_URL": b.url, "OLLAMA_HOST": o.url}
            path = os.path.join(d, "record.jsonl")
            self.assertEqual(self.run_main(["ask", "When?", "--record", path], env), (0, "It is in January.\n", "[preloaded]\n"))
            with open(path) as f:
                record = f.read()
            self.assertIn("Renew passport", json.loads(record)["calls"][0]["result"])
            self.assertNotIn("KEY", record)
            self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)
            code, out, err = self.run_main(["ask", "When?", "--verbose"], env)
            self.assertEqual((code, out), (0, "It is in January.\n"))
            self.assertIn('search {"words": "passport"}', err)
            code, out, _ = self.run_main(["check"], env)
            self.assertEqual(code, 0)
            self.assertIn("[preloaded]", out)
            self.assertIn("- Task: Status [To do, In progress, Done]", out)

    def test_check_says_what_it_is_doing_before_each_step(self):
        with ollama([message(content="x")]) as o, FakeAnytype(home_data()).serve() as b:
            code, out, err = self.run_main(["check"], {"ANYTYPE_API_KEY": "KEY", "ANYTYPE_API_BASE_URL": b.url, "OLLAMA_HOST": o.url})
        self.assertEqual(err.splitlines(), ["Checking Ollama…", "Connecting to Anytype…", "Reading space 1 of 2, My Home…", "Reading space 2 of 2, Work…",
                                            "Loading qwen3.5:4b and reading the instructions. This can take minutes the first time…"])
        self.assertEqual([ln.split(":")[0] for ln in out.splitlines()[:3]], ["Model", "Anytype", "Instructions"])

    def test_ctrl_c_ends_any_command_with_one_line(self):
        def stop(*a, **k):
            raise KeyboardInterrupt
        with ollama([message(content="x")]) as o, FakeAnytype(home_data()).serve() as b:
            env = {"ANYTYPE_API_KEY": "KEY", "ANYTYPE_API_BASE_URL": b.url, "OLLAMA_HOST": o.url}
            for argv, where, step in ((["check"], "clair.__main__.instruct", "Loading"), (["check"], "clair.spaces.AnytypeSpaces._load", "Reading space 1"),
                                      (["ask", "q"], "clair.__main__.answer", "Looking"), (["setup"], "clair.__main__.Rest.rows", "Reading the bot")):
                with self.subTest(argv=argv, where=where), mock.patch(where, stop):
                    before = len([r for r in b.requests if r[0] == "DELETE"])
                    code, _, err = self.run_main(argv, env)
                    self.assertEqual(code, 130)
                    self.assertTrue(err.splitlines()[-1].startswith(f"Stopped during this step: {step}"), err)
                    self.assertNotIn("Traceback", err)
                    self.assertEqual(len([r for r in b.requests if r[0] == "DELETE"]) - before, int(argv != ["setup"]))  # the session was closed

    def test_ctrl_c_that_comes_out_as_another_error(self):
        def stop(*a, **k):
            try:
                raise KeyboardInterrupt
            finally:
                raise RuntimeError("cannot release un-acquired lock")
        with mock.patch("clair.__main__.run", stop):
            self.assertEqual(self.run_main(["check"], {})[::2], (130, "Stopped.\n"))
        with mock.patch("clair.__main__.run", side_effect=RuntimeError("a bug")), self.assertRaises(RuntimeError):
            main(["check"])

    def test_a_real_signal_while_the_server_is_silent(self):
        def silent(method, path, headers, body):
            time.sleep(3)
            return 200, {}, {}
        with FakeServer(silent) as s:
            run = subprocess.Popen([sys.executable, "-m", "clair", "check"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                   cwd=os.path.dirname(os.path.dirname(__file__)), env={**os.environ, "ANYTYPE_API_KEY": "KEY", "OLLAMA_HOST": s.url})
            self.assertEqual(run.stderr.readline(), "Checking Ollama…\n")  # said before the answer came
            run.send_signal(signal.SIGINT)
            _, err = run.communicate(timeout=10)
        self.assertEqual((run.returncode, err), (130, "Stopped during this step: Checking Ollama.\n"))

    def test_systemctl_stop_ends_serve_cleanly(self):
        with tempfile.TemporaryDirectory() as d, \
                mock.patch("clair.__main__.DirectChannel", side_effect=lambda *a: os.kill(os.getpid(), signal.SIGTERM) or time.sleep(5)):
            before = signal.getsignal(signal.SIGTERM)
            code, _, err = self.run_main(["serve", "--state", os.path.join(d, "s.db")], {"ANYTYPE_API_KEY": "KEY", "CLAIR_OWNER": "x"})
            self.assertEqual((code, err, signal.getsignal(signal.SIGTERM)), (0, "Stopped.\n", before))

    def test_serve_answers_in_the_chat(self):
        chat = FakeChat(msg("m1", 1, text="When?"))
        chat.space_id = "bbb222"  # stands in for the Direct Channel, so it must not be searched
        search = message(tool_calls=[{"function": {"name": "search", "arguments": {"words": "passport"}}}])
        with ollama([search, message(content="In January.")]) as o, FakeAnytype(home_data()).serve() as b, tempfile.TemporaryDirectory() as d, \
                mock.patch("clair.__main__.DirectChannel", side_effect=[chat, ChatError("stop here", fatal=True)]):
            env = {"ANYTYPE_API_KEY": "KEY", "ANYTYPE_API_BASE_URL": b.url, "OLLAMA_HOST": o.url, "CLAIR_OWNER": "x"}
            code, out, err = self.run_main(["serve", "--state", os.path.join(d, "s.db"), "--record", os.path.join(d, "r")], env)
            with open(os.path.join(d, "r")) as f:
                self.assertNotIn('Space \\"Work', f.read())
        self.assertEqual((code, out), (1, ""))
        self.assertEqual(chat.posted, [("m1", "In January.\n\nLooked at: [Renew passport](anytype://object?objectId=o1&spaceId=aaa111)\n\n\\[preloaded\\]")])
        self.assertIn("Ready. Instructions: preloaded", err)

    def service(self, argv, folder, **env):
        """Runs `service` with a stand-in for systemctl. Returns (exit code, stdout, stderr, the systemctl commands)."""
        asked = []
        with mock.patch("clair.background.systemctl", lambda *a: asked.append(a[0])), mock.patch("clair.background.active", lambda: False), \
                mock.patch("clair.background.bot_in_background", lambda: False):
            return *self.run_main(argv, {"XDG_CONFIG_HOME": folder, "XDG_STATE_HOME": folder, "ANYTYPE_API_KEY": "KEY", "CLAIR_OWNER": "x", **env}), asked

    def test_the_background_service_is_installed_and_removed(self):
        with tempfile.TemporaryDirectory() as d:
            path, unit = os.path.join(d, "clair", "env"), os.path.join(d, "systemd", "user", "clair.service")
            code, out, err, asked = self.service(["--space", "My 100% $pace", "service", "install"], d, ANYTYPE_API_KEY='K"E\\Y')
            self.assertEqual((code, asked), (0, ["--version", "daemon-reload", "enable", "restart"]))
            self.assertNotIn('K"E', out + err)
            self.assertIn("anytype service install", err)
            self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)
            with open(path) as f:
                self.assertEqual(f.read(), 'ANYTYPE_API_KEY="K\\"E\\\\Y"\nCLAIR_OWNER="x"\n')
            with open(unit) as f:
                text = f.read()
            self.assertIn('"clair" "--space" "My 100%% $$pace" "serve"', text)
            self.assertNotIn("KEY", text)
            with open(path, "a") as f:
                f.write("MINE=1\n")
            self.service(["service", "install"], d)
            with open(path) as f:
                self.assertEqual(f.read(), 'MINE=1\nANYTYPE_API_KEY="KEY"\nCLAIR_OWNER="x"\n')
            self.assertEqual(self.service(["service", "remove"], d)[::3], (0, ["disable", "daemon-reload"]))
            self.assertFalse(os.path.exists(unit))
            with open(path) as f:
                self.assertEqual(f.read(), "MINE=1\n")
            self.assertEqual(self.service(["service", "remove"], d)[::3], (0, []))

    def test_the_background_service_needs_setup_and_no_other_service(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertIn("clair setup", self.service(["service", "install"], d, CLAIR_OWNER="")[2])
            running = Checkpoint(os.path.join(d, "clair", "chat.db"))
            self.addCleanup(running.close)
            code, _, err, asked = self.service(["service", "install"], d)
            self.assertEqual((code, asked, os.path.exists(os.path.join(d, "clair", "env"))), (1, [], False))
            self.assertIn("already running", err)

    def test_without_systemd_nothing_is_written(self):
        with tempfile.TemporaryDirectory() as d, mock.patch("clair.background.subprocess.run", side_effect=FileNotFoundError):
            code, _, err = self.run_main(["service", "install"], {"XDG_CONFIG_HOME": d, "XDG_STATE_HOME": d, "ANYTYPE_API_KEY": "KEY", "CLAIR_OWNER": "x"})
            self.assertEqual((code, os.path.exists(os.path.join(d, "clair", "env"))), (1, False))
            self.assertIn("needs systemd", err)

    def test_no_key(self):
        self.assertEqual(self.run_main(["check"], {})[0], 2)


if __name__ == "__main__":
    unittest.main()
