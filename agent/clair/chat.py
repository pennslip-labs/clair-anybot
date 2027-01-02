"""The chat side: the owner's Direct Channel with the bot, or a space with only the two of them,
through Anytype's REST API v2.

It can read the chats there, and post replies, set the status line and mark messages in them, and nothing else.
In the Direct Channel that is one chat; in a space it is every chat the owner makes.
"""
import datetime
import http.client
import re
import time
import urllib.error
from dataclasses import dataclass
from typing import Iterator, Protocol

from .rest import PAGE, ChatError, Rest
from .web import open_stream

MAX_TEXT = 7900  # UTF-16 units; the server's limit is 8000
MAX_PAGES = 10
LATE = 60  # seconds between sending a message and its arrival here that mean this machine was away
QUIET, POLL, LONGEST = 15, 3, 180  # seconds without a change that count as synced, between looks, and to wait at most
LOOK_EVERY = 60  # seconds between looks at the chats when the stream says nothing about messages
WORKING = "👀"  # the reaction on a message being worked on


@dataclass
class Message:
    id: str
    state: str  # when this machine stored it: later is greater, also for a message that arrives late
    order: str  # its place in the chat
    author_id: str
    text: str
    reply_to: str = ""
    late: float = 0  # when it arrived here (Unix time), if that was long after it was sent; else 0
    chat: str = ""  # the id of the chat it is in
    sent: float = 0  # when it was sent (Unix time), to put messages of different chats in order


class Chat(Protocol):
    def from_owner(self, message: Message) -> bool:
        """True only if the author is certainly the owner."""

    def from_bot(self, message: Message) -> bool: ...

    def chats(self) -> list[str]:
        """The ids of the chats to answer in, the main one first. Read again each time, as chats come and go."""

    def messages(self, chat: str, after: str) -> list[Message]:
        """Messages of one chat stored since the state `after` ("" for the recent ones), and those around them, oldest first."""

    def settle(self) -> bool:
        """Wait until the bot has caught up with what changed elsewhere. False if that took too long."""

    def changes(self) -> Iterator[None]:
        """Yields once when connected, then whenever there may be new messages in any chat. Ends or raises ChatError if cut off."""

    def reply(self, message: Message, text: str) -> None:
        """Post the answer to a message, in the chat it is in. Doing it twice posts it once."""

    def status(self, chat: str, text: str) -> None:
        """Show in this chat what the bot is doing. Never raises."""

    def mark(self, message: Message, on: bool) -> None:
        """Show on the message itself that it is being worked on, or stop showing it. Never raises."""


def _sent(row):
    try:
        return datetime.datetime.fromisoformat(row["at"].replace("Z", "+00:00")).timestamp()
    except (KeyError, TypeError, ValueError, AttributeError):
        return 0


def _late(row):
    """The state id starts with the time at which this machine stored the message (seen on the bot, not documented)."""
    try:
        stored = int(row["state_id"][:8], 16)
    except (KeyError, TypeError, ValueError):
        return 0
    sent = _sent(row)
    return stored if sent and LATE < stored - sent and abs(time.time() - stored) < 10 * 365 * 86400 else 0


def _fit(text):
    """The server counts what is shown, without the addresses of links (checked 2027-01-01)."""
    plain = re.sub(r"\[((?:\\.|[^\]\\])*)\]\(anytype://[^)]*\)", r"\1", text)
    if len(plain.encode("utf-16-le")) <= MAX_TEXT * 2:
        return text
    text = plain  # cutting could break a link
    data = text.encode("utf-16-le")
    return text if len(data) <= MAX_TEXT * 2 else data[:MAX_TEXT * 2].decode("utf-16-le", errors="ignore") + "\n…"


class DirectChannel(Rest):
    def __init__(self, key, owner, base_url=None, space=None):
        """owner: the Anytype identity that may use the agent.
        space: the name or id of a space to use instead of the Direct Channel. It must have only the owner and the bot in it."""
        super().__init__(key, base_url)
        self._owner = owner
        self.space_id, self.space_name, self._me, self._owner_id = self._named(space) if space else self._find()
        self._several = bool(space)
        self.chats()  # fails if there is none yet

    def _find(self):
        """The space with only the bot and the owner in it, and no owner role: that is a Direct Channel."""
        found, others = [], {}
        for space in self.rows("/v2/spaces"):
            members = self.rows(f"/v2/spaces/{space['id']}/members")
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
        space = self.space(wanted)
        members, mine, other = self.pair(space["id"])
        if not other or not self._owner or other.get("identity") != self._owner:
            raise ChatError(f'"{wanted}" can\'t be used for the chat: it must have exactly two members, the bot and the owner in CLAIR_OWNER. '
                            f"It has {len(members)}: {', '.join(m.get('name') or 'unnamed' for m in members)}.", fatal=True)
        return space["id"], space.get("name") or "", mine["id"], other["id"]

    def _check_private(self):
        """Answers can hold content from every space, so nobody else may read them. People can join an ordinary space at any time."""
        members = {m["id"] for m in self.rows(f"/v2/spaces/{self.space_id}/members")}
        if members != {self._me, self._owner_id}:
            raise ChatError(f'the members of "{self.space_name}" have changed, so I stopped answering there. '
                            "It must have only the bot and the owner in it.", fatal=True)

    def from_owner(self, message):
        return bool(message.author_id) and message.author_id == self._owner_id

    def from_bot(self, message):
        return bool(message.author_id) and message.author_id == self._me

    def _path(self, chat):
        return f"/v2/spaces/{self.space_id}/chats/{chat}"

    def chats(self):
        # The server leaves out the discussions on objects unless asked; they are the rows with a parent.
        rows = [c for c in self.rows(f"/v2/spaces/{self.space_id}/chats") if not c.get("parent_id")]
        if not rows:
            raise ChatError(f'"{self.space_name}" has no chat yet. Send the bot a message there first.')
        ids = [c["id"] for c in sorted(rows, key=lambda c: not c.get("is_main"))]
        return ids if self._several else ids[:1]

    def messages(self, chat, after):
        got, before = {}, None
        for _ in range(MAX_PAGES):
            page = self._get(self._path(chat) + "/messages", limit=PAGE, before=before)
            rows = [Message(m["id"], m.get("state_id") or "", m.get("order") or "", m.get("author_id") or "", m.get("text") or "", m.get("reply_to") or "", _late(m),
                            chat, _sent(m))
                    for m in page.get("messages") or [] if not m.get("deleted")]
            got.update((m.id, m) for m in rows)
            before = page.get("next_before")
            # A late message can sit among older ones, so stop only at a whole page with nothing new.
            if not page.get("has_more") or not before or not after or all(m.state <= after for m in rows):
                break
        return sorted(got.values(), key=lambda m: m.order)

    def _snapshot(self):
        """(what changes while spaces sync, whether some are still loading). The API doesn't say when it is done."""
        newest = {"sorts": [{"property": "last_modified_date", "direction": "desc"}], "fields": ["last_modified_date"]}
        seen, loading = [], False
        for chat in self.chats():
            try:
                seen.append((chat, self._get(self._path(chat) + "/messages", limit=1).get("state")))
            except ChatError as e:
                if e.code is None or e.fatal:
                    raise
                seen.append((chat, "can't be read"))
        for space in self.rows("/v2/spaces"):
            if space["id"] == self.space_id:
                continue
            try:
                found = self._send("POST", f"/v2/spaces/{space['id']}/search?limit={PAGE}", newest)
            except ChatError as e:
                if e.code is None or e.fatal:
                    raise
                seen.append((space["id"], "not ready"))
                loading = True
                continue
            loading = loading or bool(found.get("warnings"))
            seen.append((space["id"], found.get("total"), [(r.get("id"), r.get("properties")) for r in found.get("data") or []]))
        return seen, loading

    def settle(self):
        began = since = time.monotonic()
        last = None
        while time.monotonic() - began < LONGEST:
            now, loading = self._snapshot()
            if now != last or loading:
                last, since = now, time.monotonic()
            elif time.monotonic() - since >= QUIET:
                return True
            time.sleep(POLL)
        return False

    def changes(self):
        """The space's own stream covers all its chats, also new ones. According to the API description it is refused if one
        chat can't be attached. Then the main chat's stream has to do, and the other chats wait for the next look."""
        main = self._path(self.chats()[0]) + "/messages/stream?limit=1&heartbeat=20"
        if not self._several:
            yield from self._listen(main)
            return
        try:
            yield from self._listen(f"/v2/spaces/{self.space_id}/chats/stream?heartbeat=20")
        except ChatError as e:
            if e.code is None or e.fatal or e.code == 429:
                raise
            yield from self._listen(main)

    def _listen(self, path):
        try:
            with open_stream(self._base + path, self._headers, 60) as lines:
                looked, listed = time.monotonic(), False
                yield
                for line in lines:  # a heartbeat is a line too, so this goes round even when nobody writes
                    event = line.strip()
                    listed = listed or event == b"event: snapshot_complete"  # before it, chat_added only lists the chats
                    if event == b"event: message_added" or listed and event == b"event: chat_added" or time.monotonic() - looked >= LOOK_EVERY:
                        yield
                        looked = time.monotonic()
        except urllib.error.HTTPError as e:
            raise self._http(e)
        except (OSError, http.client.HTTPException) as e:
            raise ChatError(f"the connection to the chat was cut ({e})")

    def reply(self, message, text):
        self._check_private()
        # A model must not be able to notify people; the server turns this tag into a mention.
        body = {"text": _fit(text.replace("<mention", "\\<mention")), "reply_to": message.id}
        try:
            self._send("POST", self._path(message.chat) + "/messages", body, {"Idempotency-Key": f"clair-reply-{message.id}"})
        except ChatError as e:
            if "idempotency_conflict" not in str(e):  # an answer was already posted, before a crash
                raise

    def status(self, chat, text):
        try:
            self._send("POST", self._path(chat) + "/status", {"text": text}, timeout=5)
        except ChatError:
            pass

    def mark(self, message, on):
        """A reaction, because Anytype's Android app doesn't show the status line (checked in 0.50.7)."""
        try:
            for _ in range(2):  # the server only toggles, so a mark left by a crash can make the first go the wrong way
                result = self._send("POST", f"{self._path(message.chat)}/messages/{message.id}/reactions", {"emoji": WORKING}, timeout=5)
                if result.get("added") is on:
                    return
        except ChatError:
            pass
