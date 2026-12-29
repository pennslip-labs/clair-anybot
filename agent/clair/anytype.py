"""Anytype as the knowledge base: a client for the native MCP server's small tier.

One AnytypeMCP is one MCP session. Use one per conversation, because the numbers `find` gives
its results belong to the session, and close it: the server limits sessions per API key.
"""
import http.client
import json
import urllib.error

from .web import send
from .knowledge import KnowledgeError

DEFAULT_URL = "http://127.0.0.1:31012"  # the anytype-cli bot; the desktop app's 31009 refuses a bot key


class AnytypeMCP:
    def __init__(self, key, url=None, timeout=60):
        self.url = (url or DEFAULT_URL).rstrip("/") + "/mcp/small"
        self.timeout, self._key, self._session, self._id = timeout, key, None, 0
        self._rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                 "clientInfo": {"name": "clair", "version": "0.1"}})
        try:
            self._post({"jsonrpc": "2.0", "method": "notifications/initialized"})
        except KnowledgeError:
            self.close()
            raise

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def tools(self):
        return self._rpc("tools/list", {}).get("tools") or []

    def call(self, name, arguments):
        # `spaces` lists "Name — id", and models sometimes pass that whole line as the space.
        space = arguments.get("space")
        if isinstance(space, str) and " — " in space:
            arguments = {**arguments, "space": space.rpartition(" — ")[2].strip()}
        result = self._rpc("tools/call", {"name": name, "arguments": arguments})
        text = "\n".join(c.get("text", "") for c in result.get("content") or [] if isinstance(c, dict))
        return text, bool(result.get("isError"))

    def close(self):
        if self._session:
            try:
                send("DELETE", self.url, headers=self._headers(), timeout=10)
            except (OSError, http.client.HTTPException):
                pass  # it expires on its own
            self._session = None

    def _headers(self):
        headers = {"Authorization": "Bearer " + self._key, "Content-Type": "application/json",
                   "Accept": "application/json, text/event-stream"}
        if self._session:
            headers["Mcp-Session-Id"] = self._session
        return headers

    def _post(self, message):
        try:
            headers, raw = send("POST", self.url, json.dumps(message).encode(), self._headers(), self.timeout)
        except urllib.error.HTTPError as e:
            hint = {401: " Check ANYTYPE_API_KEY: it must be a key made for the bot (anytype auth apikey create).",
                    429: " Too many requests or open sessions for this key; wait a little and try again."}.get(e.code, "")
            raise KnowledgeError(f"Anytype answered HTTP {e.code}: {e.read().decode(errors='replace')[:300]}{hint}")
        except (OSError, http.client.HTTPException) as e:
            raise KnowledgeError(f"can't reach the Anytype bot at {self.url} ({e}). Is anytype-cli running?")
        self._session = headers.get("Mcp-Session-Id") or self._session
        return raw

    def _rpc(self, method, params):
        self._id += 1
        raw = self._post({"jsonrpc": "2.0", "id": self._id, "method": method, "params": params})
        # The answer is plain JSON, or an event stream whose last data line holds it.
        lines = [raw] if raw.lstrip().startswith("{") else [ln[5:] for ln in raw.splitlines() if ln.startswith("data:")]
        try:
            answer = json.loads(lines[-1])
        except (IndexError, json.JSONDecodeError):
            raise KnowledgeError(f"Anytype's answer to {method} isn't JSON: {raw[:200]!r}")
        if "error" in answer:
            if method == "tools/call":  # e.g. bad arguments: the model can fix that
                return {"content": [{"text": json.dumps(answer["error"])}], "isError": True}
            raise KnowledgeError(f"Anytype refused {method}: {json.dumps(answer['error'])[:300]}")
        return answer.get("result") or {}
