"""Memories: what the owner asked Clair to remember, kept as objects in their home space.

The owner starts a chat message with the keyword. The model only turns the sentence into a draft;
the code checks the draft against what exists, shows it, and writes it after the owner's yes.
"""
import difflib
import re
import time
from dataclasses import dataclass, field, replace

from .anytype import Refused
from .knowledge import KnowledgeError
from .model import ModelError
from .names import BadInput, as_list, norm
from .rest import ChatError, Rest
from .triggers import phrases

MEANING, LEAVE_OUT, NOTE = "Property meaning", "Leave out a space", "Note"
KINDS = {"property": MEANING, "leave_out": LEAVE_OUT, "note": NOTE}
EVERYWHERE = "All spaces"
MAX_NOTE, MAX_TRIGGER = 500, 200  # characters; a note without a trigger is in every prompt
DRAFT_TIME, DRAFT_TRIES = 600, 3
WRITE_PAUSE = 0.6  # seconds; the server refuses more than about 2 writes a second

# The Memory type. Its properties are what a memory can be found by; what it says is in the object's body.
# The names the owner sees in Anytype can be changed there; the keys can't.
TYPE = "clair_memory"
# A property's format can't be changed later. "Applies to" takes several values so that it can hold a group of spaces
# once that is built: as an option of its own (Work), or as the spaces themselves. For now a memory uses exactly one.
OWN = {"clair_kind": ("Kind", "select", [MEANING, LEAVE_OUT, NOTE]), "clair_scope": ("Applies to", "multi_select", [EVERYWHERE]),
       "clair_trigger": ("Trigger", "text", None), "clair_space_id": ("Space id", "text", None)}
FIELDS = [{"property": "clair_kind", "section": "featured"}, {"property": "clair_scope", "section": "featured"},
          {"property": "clair_trigger", "section": "featured"},
          {"property": "tag"}, {"property": "created_date"}, {"property": "last_modified_date"},  # Anytype's own
          {"property": "clair_space_id", "section": "hidden"}]
# What the type's table shows, in this order, so that a memory can be changed there without opening it.
COLUMNS = {"name": 300, "clair_kind": 160, "clair_scope": 160, "clair_trigger": 260, "tag": 140, "last_modified_date": 160}
# One of the app's own type icons. The server accepts any name, also one the app can't draw.
ICON = {"format": "icon", "name": "hardware-chip", "color": "purple"}
WORDS = "In your words"  # heading in the body, after the lines the code uses


def _escape(text):
    return re.sub(r"([\\*_~`\[\]<>])", r"\\\1", text)


def _plain(text):
    """Block text without its inline markup, also what the owner added in the app."""
    text = re.sub(r"(?<!\\)\[([^\]]*)\]\([^)]*\)", r"\1", str(text))
    return re.sub(r"\\([\\*_~`\[\]<>])|</?[a-z][^>]*>|\*+|~~|`", lambda m: m[1] or "", text).strip()


@dataclass
class Memory:
    kind: str
    space: str = ""  # a space's name; "" is every space
    property: str = ""
    alias: str = ""  # what the owner calls the property
    values: dict = field(default_factory=dict)  # option -> what it means
    words: str = ""  # the owner's own words. For a note, this is the memory
    space_id: str = ""  # finds the space after a rename
    id: str = ""  # of its object, once saved
    trigger: str = ""  # words and phrases in a question that call for it (triggers.py)
    several: tuple = ()  # what it applies to, if the owner chose more than one: not usable yet

    def describe(self):
        if self.kind == LEAVE_OUT:
            return f'Leave "{self.space}" out of everyday answers, and search it only when you name it'
        if self.kind == MEANING:
            called = f'"{self.property}" means {self.alias}' if self.alias else f'"{self.property}"'
            values = "; ".join(f"{option} = {means}" for option, means in self.values.items())
            return f'In "{self.space}", {called}' + (f": {values}" if values else "")
        return self.words

    def used(self):
        """When it is used, for the owner. Searches must always know meanings and left-out spaces: a trigger can't switch those off."""
        if self.kind == NOTE:
            return f"when you mention {self.trigger}" if self.trigger else "for every question"
        return "in every search" + (f", and pointed out when you mention {self.trigger}" if self.trigger and self.kind == MEANING else "")

    def same_subject(self, other):
        """True if keeping both would say two things about one subject. Different notes can always stand together."""
        return (self.kind == other.kind and self.space_id == other.space_id and norm(self.property) == norm(other.property)
                and (self.kind != NOTE or norm(self.words) == norm(other.words)))

    def properties(self):
        return {"clair_kind": self.kind, "clair_scope": [self.space or EVERYWHERE], "clair_trigger": self.trigger,
                "clair_space_id": self.space_id}

    def body(self):
        """The blocks that hold what the memory says. The owner can edit them, and `read` takes it from there."""
        if self.kind == NOTE:
            return [{"type": "paragraph", "text": _escape(self.words)}]
        if self.kind == LEAVE_OUT:
            blocks = [{"type": "paragraph", "text": _escape(self.describe() + ".")}]
        else:
            lines = [f"Property: {self.property}"] + ([f"Also called: {self.alias}"] if self.alias else []) + [f"{o} = {m}" for o, m in self.values.items()]
            blocks = [{"type": "bulleted_list_item", "text": _escape(line)} for line in lines]
        return blocks + [{"type": "heading_2", "text": WORDS}, {"type": "quote", "text": _escape(self.words)}]

    @classmethod
    def read(cls, id, properties, blocks):
        """From a stored object. The owner may have edited it, so nothing here is certain to fit."""
        p = {k: str(next(iter(as_list(v)), "") or "").strip() for k, v in properties.items()}
        scope, space_id = p.get("clair_scope", ""), p.get("clair_space_id", "")
        if scope == EVERYWHERE:  # the owner may have changed only this
            scope = space_id = ""
        chosen = tuple(str(v) for v in as_list(properties.get("clair_scope")))
        memory, part = cls(p.get("clair_kind", ""), scope, space_id=space_id, id=id, trigger=p.get("clair_trigger", ""),
                           several=chosen if len(chosen) > 1 else ()), ""
        parts = {"": []}
        for b in blocks:
            text = _plain(b.get("text") or "") if isinstance(b, dict) else ""
            if text and memory.kind != NOTE and str(b.get("type")).startswith("heading"):
                part = norm(text)
            elif text:
                parts.setdefault(part, []).append(text)
        memory.words = "\n".join(parts[""] if memory.kind == NOTE else parts.get(norm(WORDS), []))
        for line in "\n".join(parts[""]).splitlines() if memory.kind == MEANING else ():
            name, _, value = line.partition(":")
            if norm(name) == "property":
                memory.property = value.strip()
            elif norm(name) == "alsocalled":
                memory.alias = value.strip()
            elif "=" in line:
                option, means = line.rsplit("=", 1)
                memory.values[option.strip()] = means.strip()
        return memory


def load(client, space_id):
    """The saved memories, oldest first. `client` is the read-only one. Raises KnowledgeError rather than leave one out."""
    try:
        if TYPE not in [t["key"] for t in client.rows("list_types", space_id=space_id)[0]]:
            return []
        rows, _ = client.rows("search_space", space_id=space_id, type=TYPE, fields=["created_date"])
        rows.sort(key=lambda r: str((r.get("properties") or {}).get("created_date") or ""))
        found = [(r["id"], client.get("get_object", space_id=space_id, object_id=r["id"])) for r in rows]
    except Refused as e:
        raise KnowledgeError(f"the memories can't be read ({e})")
    return [Memory.read(id, doc.get("properties") or {}, doc.get("blocks") or []) for id, doc in found]


class HomeSpace(Rest):
    """The space that holds what the agent keeps. The only writes here are the Memory type and memories."""

    def __init__(self, key, owner, wanted, base_url=None):
        super().__init__(key, base_url)
        self._owner = owner
        space = self.space(wanted)
        self.space_id, self.name = space["id"], space.get("name") or ""
        self.check()

    def check(self):
        """Memories are private, and steer the answers. So nobody else may be here, and the owner must own the
        space, so that it outlives the bot's account. People can join at any time: ask before each use."""
        members, _, other = self.pair(self.space_id)
        if not other or not self._owner or other.get("identity") != self._owner or other.get("role") != "owner":
            raise ChatError(f'"{self.name}" can\'t be the home space: you must own it, and only you and the bot may be in it. '
                            f"It has {len(members)}: {', '.join((m.get('name') or 'unnamed') + ' (' + str(m.get('role')) + ')' for m in members)}.", fatal=True)

    def ensure_type(self):
        """Create whatever is missing of the Memory type. Returns True if there was something to create."""
        self.check()
        at, created = f"/v2/spaces/{self.space_id}", False
        have = {p["key"] for p in self.rows(at + "/properties")}
        for key, (name, fmt, options) in OWN.items():
            if key not in have:
                self._write("POST", at + "/properties", {"key": key, "name": name, "format": fmt,
                                                         **({"options": [{"name": o} for o in options]} if options else {})})
                created = True
        if TYPE not in [t["key"] for t in self.rows(at + "/types")]:
            self._write("POST", at + "/types", {"api_key": TYPE, "name": "Memory", "plural_name": "Memories", "layout": "note",  # no title: Anytype lists it by its first words
                                                "icon": ICON,
                                                "property_definitions": FIELDS})
            self.arrange()
            return True
        # The type may be from before one of the properties was added to the design.
        has = {d.get("property") for d in (self._get(f"{at}/types/{TYPE}").get("type_settings") or {}).get("property_definitions") or []}
        missing = [{"op": "add_property", **f} for f in FIELDS if f["property"] in OWN and f["property"] not in has]
        if missing:
            self._write("PATCH", f"{at}/types/{TYPE}", {"ops": missing})
            created = True
        return created

    def arrange(self):
        """Set the columns of the type's table. Only for a new type: after that the table is the owner's."""
        at = f"/v2/spaces/{self.space_id}/types/{TYPE}"
        block = next(b for b in self._get(at)["blocks"] if b.get("type") == "dataview")
        view = block["views"][0]
        now = [c["property"] for c in view.get("columns") or []]
        # A column that exists keeps its place, so they are taken out first.
        self._write("PATCH", at, {"ops": [{"op": "update_view", "view": view["id"], "columns": dict.fromkeys(now)}] * bool(now) + [
            {"op": "update_view", "view": view["id"], "columns": {key: {"width": width}}} for key, width in COLUMNS.items()]})

    def offer_spaces(self, names):
        """Make the spaces options of "Applies to", so that they can be picked in Anytype."""
        at = f"/v2/spaces/{self.space_id}/properties/clair_scope/options"
        have = {o.get("name") for o in self.rows(at)}
        for name in dict.fromkeys(names):
            if name and name not in have:
                self._write("POST", at, {"name": name})

    def save(self, memory, key):
        """Create the memory, or change the one with its id. Doing it twice with one key does it once. Returns its id."""
        self.ensure_type()
        at, headers = f"/v2/spaces/{self.space_id}/objects", {"Idempotency-Key": f"clair-memory-{key}"}
        if not memory.id:
            stored = {k: v for k, v in memory.properties().items() if v}
            made = self._write("POST", at + "?create_missing_options=true", {"type": TYPE, "properties": stored, "blocks": memory.body()}, headers)
            return made.get("id") or ""
        old = [b["id"] for b in self._get(f"{at}/{memory.id}").get("blocks") or [] if not b.get("indent")]
        ops = [{"op": "set_properties", "set": memory.properties()},
               *({"op": "delete_block", "id": id, "recursive": True} for id in old), {"op": "insert_blocks", "blocks": memory.body()}]
        try:
            self._write("PATCH", f"{at}/{memory.id}?create_missing_options=true", {"ops": ops}, headers)
        except ChatError as e:
            if "idempotency_conflict" not in str(e):  # it was changed the first time; the block ids differ since
                raise
        return memory.id

    def _write(self, method, path, body, headers=None):
        for wait in (2, 4, None):
            time.sleep(WRITE_PAUSE)
            try:
                return self._send(method, path, body, headers)
            except ChatError as e:
                if e.code != 429 or wait is None:
                    raise
            time.sleep(wait)


# ------------------------------------------------------------------- drafting
STYLE = "how you answer"
DRAFT_TOOL = {
    "name": "draft_memory", "description": "Put what the user wants remembered into fields. They see it and decide.",
    "inputSchema": {"type": "object", "additionalProperties": False, "required": ["kind"], "properties": {
        "kind": {"type": "string", "enum": list(KINDS),
                 "description": "property: what a property or its options mean. leave_out: don't search a space unless it is named. note: anything else"},
        "space": {"type": "string", "description": "the space it is about. Leave it out if the user named none"},
        "property": {"type": "string", "description": "for property: its real name in that space"},
        "also_called": {"type": "string", "description": "for property: the user's everyday word for it, e.g. priority"},
        "values": {"type": "array", "description": "for property: only the options the user explained", "items": {
            "type": "object", "required": ["option", "means"], "properties": {
                "option": {"type": "string", "description": "the real option name"},
                "means": {"type": "string", "description": "one everyday word for it, e.g. high, medium, low"}}}},
        "about": {"type": "string", "enum": [STYLE, "a subject"],
                  "description": f"for note: {STYLE} if it says how to write or format replies, whatever the question. a subject: a fact about a person, thing or topic"},
        "trigger": {"type": "string", "description": "for a note about a subject: 2 to 6 single words or two-word phrases, separated by commas, "
                                                     "that the user would write in a question this note helps with"}}}}

DRAFT_RULES = """The user wants something remembered about their Anytype spaces. Call draft_memory once with what they said.
Add nothing they didn't say. If they explained only one option, give only that one.
Example: "in Work, Level is the priority and L1 is the highest" is kind property, space Work, property Level, also_called priority, values L1 = high.
Example: "Acme always pays a month late" is kind note, about a subject, trigger Acme, late payment, invoice.
Example: "keep your answers short" is kind note, about how you answer, without a trigger.

What exists:
{spaces}"""


def draft(model, kb, text):
    """The Memory meant by the owner's sentence, checked. Raises BadInput with what is wrong, or ModelError."""
    if len(text) > MAX_NOTE:
        raise BadInput(f"it is too long to keep ({len(text)} characters, at most {MAX_NOTE})")
    text, trigger = split_trigger(text)
    messages = [{"role": "system", "content": DRAFT_RULES.replace("{spaces}", kb.names_for(text))}, {"role": "user", "content": text}]
    deadline, problem = time.monotonic() + DRAFT_TIME, "the model didn't turn it into a memory"
    for _ in range(DRAFT_TRIES):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise ModelError("the time for a draft ran out", "timeout")
        reply = model.chat(messages, [DRAFT_TOOL], remaining)
        call = next((c for c in reply.tool_calls if c.name == DRAFT_TOOL["name"]), None)
        if call is None:
            messages += [{"role": "assistant", "content": reply.text}, {"role": "user", "content": "(Call draft_memory.)"}]
            continue
        try:
            return kb.check_memory(_from_call(call.arguments, text, trigger))
        except BadInput as e:
            problem = str(e)
            messages += [{"role": "assistant", "content": reply.text, "tool_calls": [call]},
                         {"role": "tool", "tool_name": call.name, "content": f"{e}. Correct it and call again."}]
    raise BadInput(problem)


def split_trigger(text):
    """("Acme pays late", "Acme, invoice") from "Acme pays late. Trigger: Acme, invoice": the owner can set it themselves."""
    m = re.search(r"\s\(?triggers?\s*:\s*(.+?)\)?\s*$", text, re.I | re.S)
    if not m:
        return text, ""
    trigger = " ".join(m[1].split())
    if len(trigger) > MAX_TRIGGER:
        raise BadInput(f"its trigger is too long ({len(trigger)} characters, at most {MAX_TRIGGER})")
    return text[:m.start()].strip(), trigger


def _suggested(trigger):
    """The model's trigger without phrases that would fit any question."""
    parts = ", ".join(map(str, trigger)) if isinstance(trigger, list) else str(trigger or "")
    kept = [" ".join(p.split()) for p in re.split(r"[,;|\n]", parts) if any(telling for _, telling in phrases(p))]
    while len(", ".join(kept)) > MAX_TRIGGER:
        kept.pop()
    return ", ".join(kept)


def _from_call(a, text, trigger=""):
    if not isinstance(a, dict) or a.get("kind") not in KINDS:
        raise BadInput(f"kind must be one of: {', '.join(KINDS)}")
    kind, values = KINDS[a["kind"]], {}
    if kind == MEANING:
        given = a.get("values") or []
        if not isinstance(given, list) or not all(isinstance(v, dict) and v.get("option") and v.get("means") for v in given):
            raise BadInput('values must be a list like [{"option": "L1", "means": "high"}]')
        values = {str(v["option"]): str(v["means"]) for v in given}
    space = str(a.get("space") or "")
    if kind == NOTE and norm(space) not in norm(text):
        space = ""  # seen from qwen3.5:4b: a space the owner never named
    # Whatever the model wrote, the memory keeps the owner's own words.
    return Memory(kind, space, str(a.get("property") or "") if kind == MEANING else "",
                  str(a.get("also_called") or "") if kind == MEANING else "", values, text,
                  trigger="" if kind == LEAVE_OUT or norm(trigger) == ALWAYS else
                  trigger or (_suggested(a.get("trigger")) if kind == NOTE and a.get("about") != STYLE else ""))


# ------------------------------------------------------------------- the chat
ALWAYS = "always"  # as the trigger the owner writes: use the note for every question
YES, NO = {"yes", "y", "yes please", "yes save it", "save", "save it"}, {"no", "n", "no thanks", "cancel"}


# What the owner can change without sending the whole memory again: "trigger: tasks, effort", also as "change the trigger to ...".
_LABEL = r"(triggers?|memory|text|space|applies to)"
_EDIT = re.compile(rf"\s*(?:(?:please\s+)?(change|edit|set|make|add)\s+(?:to\s+)?(?:the\s+)?{_LABEL}\s*(?::|\bto\b)|{_LABEL}\s*:)", re.I)
_NEXT = re.compile(rf"\n\s*(?=(?:add\s+)?{_LABEL}\s*:)", re.I)


def read_edits(text):
    """{"trigger" | "add" | "memory" | "space": value} from a message that starts with one of the labels, else None."""
    text = text.strip()
    if not _EDIT.match(text):
        return None
    edits, starts = {}, [0] + [m.end() for m in _NEXT.finditer(text)]
    for start, end in zip(starts, starts[1:] + [None]):
        part = text[start:end]
        m = _EDIT.match(part)
        label, value = (m[2] or m[3]).lower(), part[m.end():].replace("**", "").strip()  # copied from a reply, it may be bold
        name = "trigger" if label.startswith("trigger") else "space" if label in ("space", "applies to") else "memory"
        if name != "trigger":
            value, trigger = split_trigger(value)
            if trigger:
                edits["trigger"] = trigger
        if not value:
            raise BadInput(f"there is nothing after {label}:")
        edits["add" if name == "trigger" and (m[1] or "").lower() == "add" else name] = value
    return edits


OPEN = "open memory"  # its place in the store, with the chat's id after it, next to the checkpoints of the chats


class Desk:
    """Handles the owner's messages about memories. Everything else is left to the model."""

    def __init__(self, keyword, log=lambda text: None, store=None):
        """store: a Checkpoint, so that a restart doesn't forget which memory is open. A draft is forgotten.
        Each chat has its own draft and its own open memory, so a yes can't save a draft made in another chat."""
        self.keyword, self._log, self._store = keyword, log, store
        self._chat = ""  # the chat of the message being handled
        # chat -> (Memory, id of the message that asked for it, round it was shown in, or None if it must be shown again)
        self._drafts = {}
        self._opened = {}  # chat -> id of the saved memory shown or saved last, which an edit is about if nothing is pending
        self._home = self._with_kb = self._model = None

    def connect(self, home, with_kb, model):
        """home: a HomeSpace, or None if there is none. with_kb(use) calls use() with the owner's spaces, freshly read."""
        self._home, self._with_kb, self._model = home, with_kb, model

    @property
    def _pending(self):
        return self._drafts.get(self._chat)

    @_pending.setter
    def _pending(self, draft):
        self._drafts[self._chat] = draft

    @property
    def _open(self):
        if self._chat not in self._opened:
            self._opened[self._chat] = self._store.state(f"{OPEN} {self._chat}") or "" if self._store else ""
        return self._opened[self._chat]

    def _set_open(self, id):
        self._opened[self._chat] = id
        if self._store:
            self._store.save(f"{OPEN} {self._chat}", id)

    def _asked(self, text):
        """What follows the keyword, or None if the message doesn't start with it."""
        m = re.match(rf"\s*{re.escape(self.keyword)}\s*(?::|\bthat\b|$|(?=\d+\s*$))", text, re.I)
        if not m:  # a typo, such as "renember:". Without this the model answers, and may claim that it will remember
            m = re.match(r"\s*(\w{5,})\s*:", text)
            key = self.keyword.lower()
            if not m or m[1][0].lower() != key[0] or difflib.SequenceMatcher(None, m[1].lower(), key).ratio() < 0.8:
                return None
        return text[m.end():].strip()

    def handle(self, message, round):
        """The reply, or None if the message isn't about memories. round: a number that goes up each time the chat is read."""
        self._chat = message.chat
        text = self._asked(message.text)
        plain = " ".join(re.sub(r"[^\w\s]", " ", message.text).lower().split())
        if self._home is None:
            return "I have no home space to keep memories in yet. On the computer I run on, use: python3 -m clair setup" if text is not None else None
        try:
            if _EDIT.match(message.text if text is None else text):
                if self._pending or self._open:
                    return self._edit(message.text if text is None else text, message.id, round)
                if text is not None or _EDIT.match(message.text)[3]:
                    return f"There is no memory open to change. Send {self.keyword} to see them, then {self.keyword} and its number."
            elif text is not None:
                return self._list() if not text else self._show_saved(int(text)) if text.isdigit() else self._draft(text, message.id, round)
        except KnowledgeError as e:
            self._log(f"Error: {e}")
            return "I can't read your spaces right now, so I couldn't do that. Nothing was saved."
        if plain in YES:
            return self._save(round)
        if plain in NO:
            dropped, self._pending = self._pending, None
            return "Dropped. Nothing was saved." if dropped else self._nothing_waiting()
        return None

    def reminder(self):
        """To add to an answer by the model to the message handled last, so that a draft isn't forgotten."""
        return f"Not saved yet, reply yes or no: **{self._pending[0].describe()}**" if self._pending else ""

    def _nothing_waiting(self):
        return f"Nothing is waiting for a yes or no in this chat. Send {self.keyword} on its own to see what I have saved."

    def _draft(self, text, message_id, round):
        dropped, self._pending = self._pending, None  # a yes must never save an older draft than the last one asked for
        lost = f"\n\nI dropped the draft before this one, because you hadn't said yes to it: **{dropped[0].describe()}**" if dropped else ""
        try:
            memory, old, others = self._with_kb(lambda kb: self._compare(kb, draft(self._model, kb, text), text))
        except (BadInput, Refused) as e:
            return f"I couldn't make a memory of that: {e}. Nothing was saved." + lost
        except ModelError as e:
            self._log(f"Problem: {e}")
            return "The model couldn't work on that right now. Nothing was saved. Please send it again later." + lost
        if old and (old.describe(), old.trigger) == (memory.describe(), memory.trigger):
            self._set_open(old.id)
            return f"I already remember this:\n\n**{memory.describe()}**" + lost
        self._pending = (memory, message_id, round)
        left = (f"\n\nNot in it: {', '.join(others)}. A memory holds one property, so send {self.keyword}: again for "
                f"{'that' if len(others) == 1 else 'each of those'} after your yes." if others else "")
        return self._show() + left + lost

    @staticmethod
    def _compare(kb, memory, text):
        old = next((m for m in kb.memories if memory.same_subject(m)), None)
        others = kb.also_named(memory, split_trigger(text)[0]) if memory.kind == MEANING else []
        return (replace(memory, id=old.id, trigger=memory.trigger or ("" if memory.kind == NOTE else old.trigger)) if old else memory), old, others

    def _edit(self, text, message_id, round):
        """Change parts of the draft, or of the saved memory that is open. It takes a yes like any other draft."""
        try:
            edits = read_edits(text)
            memory = self._with_kb(lambda kb: self._changed(kb, edits))
        except (BadInput, Refused, ModelError) as e:
            if self._pending:  # a yes sent along with this was meant for the changed memory
                self._pending = (*self._pending[:2], round)
            self._log(f"Problem: {e}")
            why = "the model couldn't work on that right now" if isinstance(e, ModelError) else e
            return f"I couldn't change it: {why}. " + (f"The draft is still:\n\n{self._show()}" if self._pending else "Nothing was saved.")
        self._pending = (memory, message_id, round)
        return self._show()

    def _changed(self, kb, edits):
        if self._pending:
            memory = self._pending[0]
        else:  # read again: the owner may have edited it in the app
            memory = next((m for m in kb.memories if m.id == self._open), None)
            if memory is None:
                raise BadInput("that memory no longer exists")
        if "space" in edits:
            everywhere = norm(edits["space"]) in ("all", "allspaces", "everywhere")
            if everywhere and memory.kind != NOTE:
                raise BadInput(f'"{memory.kind}" is always about one space')
            memory = replace(memory, space="" if everywhere else edits["space"], space_id="", several=())
        if "memory" in edits and memory.kind == NOTE:
            if len(edits["memory"]) > MAX_NOTE:
                raise BadInput(f"it is too long to keep ({len(edits['memory'])} characters, at most {MAX_NOTE})")
            memory = replace(memory, words=edits["memory"])
        elif "memory" in edits:  # its parts have to be worked out again
            words = edits["memory"]
            if memory.space and norm(memory.space) not in norm(words):
                words = f'In "{memory.space}", {words}'
            memory = replace(draft(self._model, kb, words), id=memory.id, trigger=memory.trigger)
        if "trigger" in edits or "add" in edits:
            if memory.kind == LEAVE_OUT:
                raise BadInput("a left-out space applies to every search, so it has no trigger")
            trigger = edits.get("trigger", memory.trigger)
            trigger = ", ".join(t for t in ("" if norm(trigger) == ALWAYS else trigger, edits.get("add")) if t)
            if len(trigger) > MAX_TRIGGER:
                raise BadInput(f"its trigger is too long ({len(trigger)} characters, at most {MAX_TRIGGER})")
            memory = replace(memory, trigger=trigger)
        memory = kb.check_memory(memory)
        same = next((m for m in kb.memories if m.id != memory.id and memory.same_subject(m)), None)
        if same and memory.id:
            raise BadInput(f"another memory is already about that: {same.describe()}")
        return replace(memory, id=same.id) if same else memory

    def _parts(self, memory):
        """The memory as lines that can be sent back, changed."""
        lines = [f"memory: **{memory.describe()}**", f"space: {memory.space or 'all spaces'}"]
        if memory.kind != LEAVE_OUT:
            lines.append(f"trigger: {memory.trigger or ('always' if memory.kind == NOTE else 'none')}")
        return "\n\n".join(lines) + f"\n\nUsed {memory.used()}."

    def _show(self):
        memory = self._pending[0]
        return (f"I understood this:\n\n{self._parts(memory)}" + (" This replaces what I had saved about it." if memory.id else "")
                + "\n\nReply yes to save it or no to drop it. To change one part, send only that line, such as "
                + ("space: and its name." if memory.kind == LEAVE_OUT else "trigger: and the words."))

    def _show_saved(self, number):
        try:
            memories = self._with_kb(lambda kb: kb.memories)
        except Refused as e:
            self._log(f"Error: {e}")
            return "I couldn't read my memories just now."
        if not 1 <= number <= len(memories):
            return f"There is no memory {number}. Send {self.keyword} to see them."
        waiting = f"First reply yes or no to this one: **{self._pending[0].describe()}**" if self._pending else ""
        if waiting:  # else an edit would go to the wrong one
            return waiting
        memory = memories[number - 1]
        self._set_open(memory.id)
        return f"Memory {number}:\n\n{self._parts(memory)}\n\nTo change one part, send only that line. To delete it, delete the object in \"{self._home.name}\"."

    def _save(self, round):
        if not self._pending:
            return self._nothing_waiting()
        memory, message_id, shown = self._pending
        if shown is None:
            self._pending = (memory, message_id, round)
            return "I saved something about this from another chat after I showed you this, so I haven't saved it yet.\n\n" + self._show()
        if round <= shown:  # it was sent before the draft could be read
            self._pending = (memory, message_id, round)
            return "Your yes came before I had shown you this, so I haven't saved it yet.\n\n" + self._show()
        try:
            saved = self._home.save(memory, message_id)
        except ChatError as e:
            self._log(f"Error: {e}")
            return "I couldn't confirm that it was saved. Reply yes to try again; it won't be saved twice."
        self._set_open(saved)
        self._pending = None
        for chat, other in self._drafts.items():  # a yes there would undo this, or save it a second time
            if other and saved and (other[0].id == saved or other[0].same_subject(memory)):
                self._drafts[chat] = (replace(other[0], id=saved), other[1], None)
        return f'Saved in "{self._home.name}":\n\n{self._parts(memory)}\n\nTo change one part, send only that line.'

    def _list(self):
        def lines(kb):
            unused = {m.id: why for m, why in kb.unused}
            return [f"{n}. {m.describe() or '(empty)'}" + (f" (used {m.used()})" if m.trigger and m.id not in unused else "")
                    + (f" (not in use: {unused[m.id]})" if m.id in unused else "") for n, m in enumerate(kb.memories, 1)]
        try:
            saved = self._with_kb(lines)
        except Refused as e:
            self._log(f"Error: {e}")
            return "I couldn't read my memories just now."
        how = f"To add one, send {self.keyword}: and what to remember."
        change = f" To change one, send {self.keyword} and its number."
        return f'What I remember, kept in "{self._home.name}":\n\n' + "\n".join(saved) + "\n\n" + how + change if saved else "I have no memories yet. " + how
