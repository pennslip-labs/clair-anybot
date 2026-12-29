"""Stand-ins for the model, the knowledge base and the two local servers. No network, no key."""
import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from clair.model import ModelReply, ToolCall

# The small tier's real tool list, recorded from the bot.
_RECORDED = os.path.join(os.path.dirname(__file__), "../../test-runs/2026-12-18-native-mcp/tools-small.json")
with open(_RECORDED) as f:
    SMALL_TIER = json.load(f)["result"]["tools"]


def says(text):
    return ModelReply(text)


def calls(name, **arguments):
    return ModelReply(tool_calls=[ToolCall(name, arguments)])


class FakeModel:
    """Plays a script: each item is a ModelReply to return or an exception to raise. The last one repeats."""
    name, context_tokens = "fake", 8192

    def __init__(self, *script):
        self.script, self.requests = list(script), []

    def prepare(self):
        return []

    def chat(self, messages, tools, timeout):
        self.requests.append({"messages": list(messages), "tools": tools, "timeout": timeout})
        item = self.script.pop(0) if len(self.script) > 1 else self.script[0]
        if isinstance(item, Exception):
            raise item
        return item


class FakeKB:
    def __init__(self, results=None, tools=SMALL_TIER):
        self.results, self._tools, self.received = results or {}, tools, []

    def tools(self):
        return self._tools

    def call(self, name, arguments):
        self.received.append((name, arguments))
        result = self.results.get(name, "0 matches")
        if isinstance(result, Exception):
            raise result
        return result if isinstance(result, tuple) else (result, False)

    def close(self):
        pass


class FakeServer:
    """An HTTP server on a free port. handler(method, path, headers, body) returns (status, headers, body)."""

    def __init__(self, handler):
        outer = self
        self.requests = []

        class H(BaseHTTPRequestHandler):
            def _serve(self):
                raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                body = json.loads(raw) if raw else None
                outer.requests.append((self.command, self.path, dict(self.headers), body))
                status, headers, out = handler(self.command, self.path, self.headers, body)
                out = out if isinstance(out, bytes) else out.encode() if isinstance(out, str) else json.dumps(out).encode()
                try:
                    self.send_response(status)
                    for k, v in {"Content-Length": str(len(out)), **headers}.items():
                        self.send_header(k, v)
                    self.end_headers()
                    self.wfile.write(out)
                except OSError:
                    pass  # the client gave up (timeout tests)

            do_GET = do_POST = do_DELETE = _serve

            def log_message(self, *a):
                pass

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self._server.server_port}"
        threading.Thread(target=self._server.serve_forever, args=(0.01,), daemon=True).start()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self._server.shutdown()
        self._server.server_close()
