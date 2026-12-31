"""Requests to Anytype's REST API v2, for the chat and the home space."""
import http.client
import json
import urllib.error
import urllib.parse

from .web import send

PAGE = 100


class ChatError(Exception):
    """The bot can't be used right now. `fatal`: trying again won't help."""

    def __init__(self, message, fatal=False, code=None):
        super().__init__(message)
        self.fatal, self.code = fatal, code


class Rest:
    def __init__(self, key, base_url=None):
        self._base = (base_url or "http://127.0.0.1:31012").rstrip("/")
        self._headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}

    def space(self, wanted):
        """The one joined space with this name or id."""
        spaces = self.rows("/v2/spaces")
        spaces = [s for s in spaces if s["id"] == wanted] or [
            s for s in spaces if (s.get("name") or "").strip().casefold() == wanted.strip().casefold()]
        if not spaces:
            raise ChatError(f'the bot hasn\'t joined a space called "{wanted}"', fatal=True)
        if len(spaces) > 1:
            raise ChatError(f'the bot has joined more than one space called "{wanted}". Use the id: {", ".join(s["id"] for s in spaces)}', fatal=True)
        return spaces[0]

    def pair(self, space_id):
        """(all members, the bot, the other one). The last two are None unless it's exactly these two."""
        members = self.rows(f"/v2/spaces/{space_id}/members")
        me = self._get(f"/v2/spaces/{space_id}/members/me").get("identity")
        mine = [m for m in members if me and m.get("identity") == me]
        others = [m for m in members if m not in mine]
        return (members, mine[0], others[0]) if len(mine) == len(others) == 1 else (members, None, None)

    def rows(self, path):
        rows = []
        while True:
            page = self._get(path, limit=PAGE, offset=len(rows))
            rows += page.get("data") or []
            if not page.get("has_more") or not page.get("data"):
                return rows

    def _get(self, path, **query):
        query = urllib.parse.urlencode({k: v for k, v in query.items() if v is not None})
        return self._send("GET", path + ("?" + query if query else ""))

    def _send(self, method, path, body=None, headers=None, timeout=30):
        try:
            _, raw = send(method, self._base + path, None if body is None else json.dumps(body).encode(), {**self._headers, **(headers or {})}, timeout)
            result = json.loads(raw)
        except urllib.error.HTTPError as e:
            raise self._http(e)
        except (OSError, http.client.HTTPException) as e:
            raise ChatError(f"can't reach the bot at {self._base} ({e}). Is anytype-cli running?")
        except json.JSONDecodeError:
            result = None
        if not isinstance(result, dict):
            raise ChatError("the bot sent a response that isn't a JSON object")
        return result

    @staticmethod
    def _http(e):
        detail = e.read().decode(errors="replace")[:300]
        if e.code == 401:
            return ChatError("the bot refused the key (HTTP 401). Check ANYTYPE_API_KEY.", fatal=True, code=401)
        return ChatError(f"the bot answered HTTP {e.code}: {detail}", code=e.code)
