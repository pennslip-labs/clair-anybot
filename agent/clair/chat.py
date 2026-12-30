"""The chat side: the owner's Direct Channel with the bot, or a space with only the two of them,
through Anytype's REST API v2.

It can read this one chat, post replies and set the status line there, and nothing else.
"""
import http.client
import json
import urllib.error
import urllib.parse
from dataclasses import dataclass
from typing import Iterator, Protocol

from .web import open_stream, send

MAX_TEXT = 7900  # UTF-16 units; the server's limit is 8000
PAGE, MAX_PAGES = 100, 10


class ChatError(Exception):
    """The chat can't be used right now. `fatal`: trying again won't help."""

    def __init__(self, message, fatal=False):
        super().__init__(message)
        self.fatal = fatal


@dataclass
class Message:
    id: str
    state: str  # when this machine stored it: later is greater, also for a message that arrives late
    order: str  # its place in the chat
    author_id: str
    text: str
    reply_to: str = ""


class Chat(Protocol):
    def from_owner(self, message: Message) -> bool:
        """True only if the author is certainly the owner."""

    def from_bot(self, message: Message) -> bool: ...

    def messages(self, after: str) -> list[Message]:
        """Messages stored since the state `after` ("" for the recent ones), and those around them, oldest first."""

    def changes(self) -> Iterator[None]:
        """Yields once when connected, then whenever there may be new messages. Ends or raises ChatError if cut off."""

    def reply(self, message: Message, text: str) -> None:
        """Post the answer to a message. Doing it twice posts it once."""

    def status(self, text: str) -> None:
        """Show what the bot is doing. Never raises."""


def _fit(text):
    data = text.encode("utf-16-le")
    return text if len(data) <= MAX_TEXT * 2 else data[:MAX_TEXT * 2].decode("utf-16-le", errors="ignore") + "\n…"


class DirectChannel:
    def __init__(self, key, owner, base_url=None, space=None):
        """owner: the Anytype identity that may use the agent.
        space: the name or id of a space to use instead of the Direct Channel. It must have only the owner and the bot in it."""
        self._base, self._owner = (base_url or "http://127.0.0.1:31012").rstrip("/"), owner
        self._headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
        self.space_id, self.space_name, self._me, self._owner_id = self._named(space) if space else self._find()
        chats = self._get(f"/v2/spaces/{self.space_id}/chats").get("data") or []
        chat = next((c for c in chats if c.get("is_main")), chats[0] if chats else None)
        if not chat:
            raise ChatError(f'"{self.space_name}" has no chat yet. Send the bot a message there first.')
        self._chat = f"/v2/spaces/{self.space_id}/chats/{chat['id']}"

    def _find(self):
        """The space with only the bot and the owner in it, and no owner role: that is a Direct Channel."""
        found, others = [], {}
        for space in self._rows("/v2/spaces"):
            members = self._rows(f"/v2/spaces/{space['id']}/members")
            me = self._get(f"/v2/spaces/{space['id']}/members/me").get("identity")
            other = [m for m in members if m.get("identity") != me]
            if not me or len(members) != 2 or len(other) != 1 or any(m.get("role") == "owner" for m in members):
                continue
            others[other[0].get("identity")] = other[0].get("name")
            if self._owner and other[0].get("identity") == self._owner:
                mine = next(m["id"] for m in members if m.get("identity") == me)
                found.append((space["id"], space.get("name") or "", mine, other[0]["id"]))
        if len(found) == 1:
            return found[0]
        if found:
            raise ChatError("there is more than one Direct Channel with the owner", fatal=True)
        known = "\n".join(f"  {name}: {identity}" for identity, name in others.items())
        raise ChatError(("CLAIR_OWNER doesn't match anyone with a Direct Channel. " if self._owner else "CLAIR_OWNER is not set. ")
                        + (f"Set it to your own identity from this list:\n{known}" if known else
                           "The bot has no Direct Channel yet: open its profile in Anytype and click Connect or Send message."), fatal=bool(known))

    def _named(self, wanted):
        """A space the user chose. Never picked automatically: a two-member space can be meant for something else."""
        spaces = [s for s in self._rows("/v2/spaces") if s["id"] == wanted or (s.get("name") or "").strip().casefold() == wanted.strip().casefold()]
        if not spaces:
            raise ChatError(f'the bot hasn\'t joined a space called "{wanted}"', fatal=True)
        if len(spaces) > 1:
            raise ChatError(f'the bot has joined more than one space called "{wanted}". Use the id: {", ".join(s["id"] for s in spaces)}', fatal=True)
        space = spaces[0]
        members = self._rows(f"/v2/spaces/{space['id']}/members")
        me = self._get(f"/v2/spaces/{space['id']}/members/me").get("identity")
        mine = [m["id"] for m in members if me and m.get("identity") == me]
        owner = [m["id"] for m in members if self._owner and m.get("identity") == self._owner]
        if len(members) != 2 or len(mine) != 1 or len(owner) != 1 or mine == owner:
            raise ChatError(f'"{wanted}" can\'t be used for the chat: it must have exactly two members, the bot and the owner in CLAIR_OWNER. '
                            f"It has {len(members)}: {', '.join(m.get('name') or 'unnamed' for m in members)}.", fatal=True)
        return space["id"], space.get("name") or "", mine[0], owner[0]

    def _check_private(self):
        """Answers can hold content from every space, so nobody else may read them. People can join an ordinary space at any time."""
        members = {m["id"] for m in self._rows(f"/v2/spaces/{self.space_id}/members")}
        if members != {self._me, self._owner_id}:
            raise ChatError(f'the members of "{self.space_name}" have changed, so I stopped answering there. '
                            "It must have only the bot and the owner in it.", fatal=True)

    def from_owner(self, message):
        return bool(message.author_id) and message.author_id == self._owner_id

    def from_bot(self, message):
        return bool(message.author_id) and message.author_id == self._me

    def messages(self, after):
        got, before = {}, None
        for _ in range(MAX_PAGES):
            page = self._get(self._chat + "/messages", limit=PAGE, before=before)
            rows = [Message(m["id"], m.get("state_id") or "", m.get("order") or "", m.get("author_id") or "", m.get("text") or "", m.get("reply_to") or "")
                    for m in page.get("messages") or [] if not m.get("deleted")]
            got.update((m.id, m) for m in rows)
            before = page.get("next_before")
            # A late message can sit among older ones, so stop only at a whole page with nothing new.
            if not page.get("has_more") or not before or not after or all(m.state <= after for m in rows):
                break
        return sorted(got.values(), key=lambda m: m.order)

    def changes(self):
        try:
            with open_stream(self._base + self._chat + "/messages/stream?limit=1&heartbeat=20", self._headers, 60) as lines:
                yield
                for line in lines:
                    if line.strip() == b"event: message_added":
                        yield
        except urllib.error.HTTPError as e:
            raise self._http(e)
        except (OSError, http.client.HTTPException) as e:
            raise ChatError(f"the connection to the chat was cut ({e})")

    def reply(self, message, text):
        self._check_private()
        # A model must not be able to notify people; the server turns this tag into a mention.
        body = {"text": _fit(text.replace("<mention", "\\<mention")), "reply_to": message.id}
        try:
            self._send("POST", self._chat + "/messages", body, {"Idempotency-Key": f"clair-reply-{message.id}"})
        except ChatError as e:
            if "idempotency_conflict" not in str(e):  # an answer was already posted, before a crash
                raise

    def status(self, text):
        try:
            self._send("POST", self._chat + "/status", {"text": text}, timeout=5)
        except ChatError:
            pass

    # ---------------------------------------------------------------- requests
    def _rows(self, path):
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
            return ChatError("the bot refused the key (HTTP 401). Check ANYTYPE_API_KEY.", fatal=True)
        return ChatError(f"the bot answered HTTP {e.code}: {detail}")
