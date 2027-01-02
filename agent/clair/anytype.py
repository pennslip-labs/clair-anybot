"""A read-only client for Anytype's native MCP server.

It uses the full tier (one tool per API operation, plain JSON answers). The model never sees
these tools: spaces.py calls them and gives the model two simple ones instead.
"""
import http.client
import json
import urllib.error

from .knowledge import KnowledgeError
from .web import send

DEFAULT_URL = "http://127.0.0.1:31012"  # the anytype-cli bot; the desktop app's 31009 refuses a bot key

# The only operations this client will send, whoever asks.
READS = ("list_spaces", "list_types", "get_type", "list_properties", "list_property_options", "list_members",
         "search_space", "get_object")


class Refused(Exception):
    """Anytype refused one request (e.g. a space that is still loading). Others may still work."""


class AnytypeMCP:
    def __init__(self, key, url=None, timeout=60):
        self.url = (url or DEFAULT_URL).rstrip("/") + "/mcp/full"
        self.timeout, self._key, self._session, self._id = timeout, key, None, 0
        self._rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                 "clientInfo": {"name": "clair", "version": "0.2"}})
        try:
            self._post({"jsonrpc": "2.0", "method": "notifications/initialized"})
            # On our list *and* marked read-only by the server, so an update that changes what an
            # operation does can't open a way to write.
            offered = self._rpc("tools/list", {}).get("tools") or []
            self._allowed = {t["name"] for t in offered if t["name"] in READS and (t.get("annotations") or {}).get("readOnlyHint") is True}
            missing = set(READS) - self._allowed
            if missing:
                raise KnowledgeError(f"Anytype doesn't offer these as read-only operations: {', '.join(sorted(missing))}")
        except BaseException:  # Ctrl+C too: open sessions are limited per key
            self.close()
            raise

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def get(self, operation, **arguments):
        """The JSON answer of one read. Raises Refused, or KnowledgeError if Anytype can't be used."""
        if operation not in self._allowed:
            raise KnowledgeError(f"{operation} is not a read operation")
        result = self._rpc("tools/call", {"name": operation, "arguments": arguments})
        text = "\n".join(c.get("text", "") for c in result.get("content") or [] if isinstance(c, dict))
        if result.get("isError"):
            raise Refused(f"{operation}: {text[:300]}")
        try:
            answer = json.loads(text)
        except json.JSONDecodeError:
            answer = None
        if not isinstance(answer, dict):
            raise Refused(f"{operation}: the answer isn't a JSON object: {text[:200]!r}")
        return answer

    def rows(self, operation, most=2000, **arguments):
        """(rows, complete) of a list or search, following its pages up to `most` rows."""
        rows = []
        while len(rows) < most:
            page = self.get(operation, limit=100, offset=len(rows), **arguments)
            got = [r for r in page.get("data") or [] if isinstance(r, dict)]
            rows += got
            if not got or not page.get("has_more", len(got) == 100):
                return rows, True
        return rows, False

    def close(self):
        if self._session:
            try:
                send("DELETE", self.url, headers=self._headers(), timeout=3)  # also runs on Ctrl+C, so not long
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
            if method == "tools/call":
                return {"content": [{"text": json.dumps(answer["error"])}], "isError": True}
            raise KnowledgeError(f"Anytype refused {method}: {json.dumps(answer['error'])[:300]}")
        return answer.get("result") or {}
