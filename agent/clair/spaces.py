"""Anytype as the knowledge base: two simple tools for the model, everything exact done in code.

The code reads which spaces, types, properties and options exist and tells the model up front.
The model then says what it wants in plain names; the code finds the real names, checks the
values, searches every space, filters, counts, and returns each match with its values.
"""
import json
import re
from collections import Counter
from dataclasses import dataclass, field, replace
from itertools import zip_longest

from .anytype import Refused
from .knowledge import KnowledgeError
from .memory import LEAVE_OUT, MEANING, NOTE
from .names import CONDITIONS, BadInput, Test, as_bool, as_date, as_list, as_number, is_empty, match, norm
from .triggers import ENOUGH, STRONG, phrases, strength

WITH_VALUES = 8  # up to this many matches the model gets each one's values, and writes the answer itself
NO_NAME = "(no name)"
CITED = 3  # most objects under a reply that names none
SAMPLE, SHOWN = 3, 25  # names in a longer result: a few, or more when the search was for words, as the right one is then among them
LISTED, LISTED_CHARS = 50, 5000  # most objects, and characters, in a list the code writes for the user
# The user asks for what isn't done. Not "open my passport task".
_OPEN = re.compile(r"\b(open|unfinished|incomplete|uncompleted|outstanding|pending)\b|\bnot (yet )?(done|finished|completed?)\b|\b(still|left)\b.*\bto (do|finish)\b", re.I)
_NOT_OPEN = re.compile(r"^\W*((please|can you|could you)\s+)*open\b|(?<!not )(?<!not yet )\b(done|finished|completed|closed)\b", re.I)
OVERVIEW_CHARS, BRIEF_CHARS = 4500, 1800  # in the full and the short prompt
FINISHED = {"done", "complete", "completed", "finished"}  # Status options that mean what a ticked Done checkbox means
NOTES_CHARS = 1500  # all notes without a trigger together, on top of that
RECALLED, RECALLED_CHARS = 5, 1500  # most memories given with one question, and their length together
# On every object and rarely asked about. They still work in `where`.
HIDDEN = {"name", "added_date", "backlinks", "created_by", "created_date", "created_in_context", "creator", "last_message_date",
          "last_modified_by", "last_modified_date", "last_modified_via", "last_opened_date", "links", "origin", "resolved_layout", "type"}

TOOLS = [
    {"name": "search",
     "description": "Find objects. Searches every space unless you name one. Returns every match with its property values, numbered, and the total count. "
                    "Use type and where for questions about properties; use words for text inside objects.",
     "inputSchema": {"type": "object", "additionalProperties": False, "properties": {
         "type": {"type": "string", "description": "a type name, e.g. Task"},
         "where": {"type": "array", "description": "conditions that must all hold", "items": {
             "type": "object", "required": ["property", "condition"], "properties": {
                 "property": {"type": "string", "description": "a property name, e.g. Status"},
                 "condition": {"type": "string", "enum": CONDITIONS},
                 "value": {"description": "option name, text, number, true/false, or a date (2026-12-31, March 2027, today, +7d). A list means any of them.",
                           "type": ["string", "number", "boolean", "array"], "items": {"type": ["string", "number"]}}}}},
         "words": {"type": "string", "description": "words written in the object, e.g. passport"},
         "space": {"type": "string", "description": "a space name, only if the user named one"}}}},
    {"name": "open",
     "description": "Read one object in full, including its text. Takes its number from a search result.",
     "inputSchema": {"type": "object", "additionalProperties": False, "required": ["number"], "properties": {
         "number": {"type": "integer", "description": "the number from a search result"}}}},
]


@dataclass
class Property:
    key: str
    name: str
    format: str
    options: list[str] | None = None  # only for selects
    alias: str = ""  # from a memory: what the user calls it
    meanings: dict = field(default_factory=dict)  # from a memory: option -> what it means


@dataclass
class Type:
    key: str
    name: str
    properties: list[Property]
    count: int = 0
    refused: set[str] = field(default_factory=set)  # keys the server doesn't know on this type


@dataclass
class Space:
    id: str
    name: str
    types: list[Type] = field(default_factory=list)
    properties: list[Property] = field(default_factory=list)
    left_out: bool = False  # from a memory: search it only when the user names it
    unread: bool = False  # what it holds couldn't be read completely, so a search can miss things


def _line(text, most=80):
    text = " ".join(str(text).split())
    return text if len(text) <= most else text[:most] + "…"


def _link(text, space, object_id):
    """Text that opens an object, also one in another space than the chat."""
    text = re.sub(r"([\\\[\]])", r"\\\1", text)
    return f"[{text}](anytype://object?objectId={object_id}&spaceId={space.id})"


def _word(text):
    return norm(text).removesuffix("est")  # highest and high


def _find(name, things, cutoff=0.75):
    """The Property, Type or Space meant by a name or key, or None."""
    for t in things:
        if name == t.name or name == getattr(t, "key", None):
            return t
    hit = match(name, [t.name for t in things], cutoff)
    if hit is None:
        keys = {t.key: t for t in things if hasattr(t, "key")}
        return keys.get(match(name, keys, 0.99))
    return next(t for t in things if t.name == hit)


class AnytypeSpaces:
    def __init__(self, client, only=None, skip=(), memories=(), on_space=lambda number, total, name: None):
        """only: names of the spaces to use; the others are not read at all. None means every space.
        skip: ids of spaces to leave out (the chat with the bot isn't part of the user's knowledge base).
        memories: what the user asked to remember. Those that don't fit are listed in `unused`, with the reason.
        on_space: told about each space before it is read."""
        self._api = client
        self._numbers = {}  # object id -> number; a number never changes during a conversation
        self._objects = []  # number - 1 -> (Space, object id)
        self._names = {}  # object id -> name
        self._members_read = set()
        self._big = None  # (total, list for the user, names) of the last search, if it was too long for the model to write out
        self._wants_open = False
        self._rows = {}  # a line of a list the code wrote -> the same line with a link
        self._opened, self._few = [], []  # (Space, object id): what the model opened, and the last result if it was a short one
        self.warnings = []
        self._gaps = {}  # (space id, type key or None) -> (Space, why it couldn't be searched)
        rows = [r for r in client.rows("list_spaces")[0] if r["id"] not in skip]
        if only:
            missing = [n for n in only if n not in [r.get("name") for r in rows]]
            if missing:
                raise KnowledgeError(f'the bot has no space named "{missing[0]}". It has: {", ".join(str(r.get("name")) for r in rows)}')
            rows = [r for r in rows if r.get("name") in only]
        self.spaces = []
        for n, r in enumerate(rows, 1):
            on_space(n, len(rows), r.get("name") or r["id"])
            self.spaces.append(self._load(r))
        self.memories, self.unused, self._notes, self._on_trigger = list(memories), [], [], []
        for m in self.memories:
            try:
                self._apply(self.check_memory(m), only)
            except (BadInput, Refused) as e:
                self.unused.append((m, _line(e, 200)))

    # ------------------------------------------------------------- what exists
    def _load(self, row):
        space = Space(row["id"], row.get("name") or row["id"])
        try:
            space.properties = [Property(p["key"], p.get("name") or p["key"], p.get("format") or "text")
                                for p in self._api.rows("list_properties", space_id=space.id)[0]]
            by_name = {}
            for p in space.properties:
                by_name.setdefault(p.name, p)
                by_name[p.key] = p
            for t in self._api.rows("list_types", space_id=space.id)[0]:
                document = self._api.get("get_type", space_id=space.id, type=t["key"])
                settings = document.get("type_settings") or document
                named = [d.get("property") or d.get("name") for d in settings.get("property_definitions") or [] if isinstance(d, dict)]
                props = [by_name[n] for n in named if n in by_name and by_name[n].key not in HIDDEN]
                page = self._api.get("search_space", space_id=space.id, type=t["key"], limit=1)
                space.types.append(Type(t["key"], t.get("name") or t["key"], props, page.get("total", len(page.get("data") or []))))
            for p in {p.key: p for t in space.types if t.count for p in t.properties}.values():
                self._options(space, p)
        except Refused as e:
            space.unread = True
            self.warnings.append(f'"{space.name}" could not be read completely ({_line(e, 200)})')
        return space

    def _options(self, space, prop):
        if prop.format in ("select", "multi_select") and prop.options is None:
            prop.options = [o["name"] for o in self._api.rows("list_property_options", space_id=space.id, key=prop.key)[0]]
        return prop.options

    # ---------------------------------------------------------------- memories
    def _space(self, name):
        part = [s for s in self.spaces if norm(name) in norm(s.name) or s.id == name]
        space = _find(name, self.spaces) or (part[0] if len(part) == 1 else None)
        if space is None:
            raise BadInput(f'there is no space "{name}". Spaces: {", ".join(s.name for s in self.spaces)}')
        return space

    def check_memory(self, m):
        """The same memory with the real names of what it is about. Raises BadInput if something doesn't exist."""
        if m.kind not in (MEANING, LEAVE_OUT, NOTE):
            raise BadInput(f'it has no known kind ("{m.kind}")')
        if m.several:  # never quietly use only one of them
            raise BadInput(f"it applies to several ({', '.join(m.several)}), and groups of spaces aren't supported yet")
        if m.kind == NOTE and not m.words:
            raise BadInput("it has no text")
        if m.trigger and not phrases(m.trigger):
            raise BadInput("its trigger has no words")
        if m.space or m.space_id:  # by name first, because the user can change that; the id is for a renamed space
            named = [s for s in self.spaces if s.name == m.space]
            renamed = [s for s in self.spaces if s.id == m.space_id]
            space = named[0] if len(named) == 1 else renamed[0] if renamed else self._space(m.space or m.space_id)
        elif m.kind == NOTE:
            return m
        else:
            having = [s for s in self.spaces if m.kind == MEANING and _find(m.property, s.properties, 0.99)]
            if len(having) != 1:
                raise BadInput("it doesn't say which space it is about")
            space = having[0]
        m = replace(m, space=space.name, space_id=space.id)
        if m.kind != MEANING:
            return m
        prop = _find(m.property, space.properties) if m.property else None
        if prop is None:
            raise BadInput(f'{space.name} has no property "{m.property}". Properties: {", ".join(p.name for p in space.properties if p.key not in HIDDEN)}')
        values, options = {}, self._options(space, prop) or []
        for option, means in m.values.items():
            real = match(option, options, 0.99)
            if real is None:
                raise BadInput(f'"{prop.name}" has no option "{option}". Its options: {", ".join(options) or "none"}')
            values[real] = means
        alias = "" if norm(m.alias) == norm(prop.name) else m.alias
        if not alias and not values:
            raise BadInput(f'it doesn\'t say what "{prop.name}" or its options mean')
        return replace(m, property=prop.name, alias=alias, values=values)

    def also_named(self, m, text):
        """Other properties with options that a text about a property names: one memory can't hold them too."""
        space = next(s for s in self.spaces if s.id == m.space_id)
        own = {p.key: p for t in space.types if t.count for p in t.properties if p.options and p.name != m.property}.values()
        return [p.name for p in own if re.search(rf"(?<!\w){re.escape(p.name)}(?!\w)", text, re.I)]

    def _apply(self, m, only):
        if m.trigger and m.kind != LEAVE_OUT:
            self._on_trigger.append(m)
        if m.kind == NOTE and m.trigger:
            return
        if m.kind == NOTE:
            if sum(map(len, self._notes)) + len(m.words) > NOTES_CHARS:
                raise BadInput("there are too many notes to use them all")
            self._notes.append("- " + self._told(m))
            return
        space = next(s for s in self.spaces if s.id == m.space_id)
        if m.kind == LEAVE_OUT:
            space.left_out = not only  # a space named when starting clair is always used
        else:
            prop = _find(m.property, space.properties)
            prop.alias, prop.meanings = m.alias, m.values

    @staticmethod
    def _told(m):
        return _line(m.describe(), 500) + (f' (about the space "{_line(m.space)}")' if m.space and m.kind == NOTE else "")

    def recall(self, question):
        """What the user asked to remember that this question calls for, closest first: (text for the model, what was picked).
        It goes with the question, not into the overview, so the preloaded instructions stay the same."""
        self._wants_open = bool(_OPEN.search(question)) and not _NOT_OPEN.search(question)
        fits = [(strength(m.trigger, question), m) for m in self._on_trigger]
        fits = sorted((f for f in fits if f[0] >= ENOUGH), key=lambda f: (-f[0], not f[1].space))  # one space before all spaces
        lines, picked, left = [], [], RECALLED_CHARS
        for fit, m in fits:
            line = f"- {'Strong' if fit >= STRONG else 'Possible'} match: {self._told(m)}"
            given = len(lines) < RECALLED and len(line) <= left
            if given:
                lines.append(line)
                left -= len(line)
            picked.append({"id": m.id, "memory": m.describe(), "trigger": m.trigger, "strength": fit, "given": given})
        return "\n".join(lines), picked

    def names_for(self, text):
        """The properties and options of the spaces named in a text, or of all of them."""
        lines = []
        for space in [s for s in self.spaces if norm(s.name) in norm(text)] or self.spaces:
            kept = {p.key: p for t in space.types if t.count for p in t.properties}.values()
            lines.append(f'Space "{_line(space.name)}": ' + "; ".join(self._describe(p, 12) for p in sorted(kept, key=lambda p: p.options is None)))
        most = OVERVIEW_CHARS // len(lines) if lines else 0
        return "\n".join(_line(ln, most) for ln in lines)

    # ---------------------------------------------------------------- overview
    def overview(self, brief=False):
        # No object counts: with them, every object the user adds would make the model reread the prompt.
        lines, more = [], []
        left, options = (BRIEF_CHARS, 6) if brief else (OVERVIEW_CHARS, 12)
        for space in sorted(self.spaces, key=lambda s: s.left_out):
            if space.left_out:
                lines.append(f'Space "{_line(space.name)}" (left out of searches, unless the user names it and you pass it as space): '
                             + (", ".join(_line(t.name) for t in space.types if t.count) or "no objects"))
                continue
            lines.append(f'Space "{_line(space.name)}":')
            used = sorted((t for t in space.types if t.count), key=lambda t: (-t.count, t.name))
            for t in used:
                text = f"- {_line(t.name)}" + (": " + "; ".join(self._describe(p, options) for p in t.properties) if t.properties else "")
                left -= len(text)
                if left < 0:
                    more.append(_line(t.name))
                else:
                    lines.append(text)
            if more:
                lines.append("- also, without their properties here: " + ", ".join(more))
                more = []
            if not used:
                lines.append("- no objects")
        lines += [f"Warning: the space {w}. Tell the user if it matters for the answer." for w in self.warnings]
        if self._notes:
            lines += ["", "The user asked you to remember:", *self._notes]
        return "\n".join(lines) or "There are no spaces."

    @staticmethod
    def _describe(p, most):
        name = _line(p.name) + (f" (= {_line(p.alias, 40)})" if p.alias else "")
        if p.options is not None:
            shown = ", ".join(_line(o, 40) + (f" (= {_line(p.meanings[o], 40)})" if o in p.meanings else "") for o in p.options[:most]) + (f", … {len(p.options)} in all" if len(p.options) > most else "")
            return f"{name} [{shown}]"
        return name + ("" if p.format == "text" else f" ({p.format})")

    # ------------------------------------------------------------------- tools
    def tools(self):
        return TOOLS

    def call(self, name, arguments):
        try:
            return (self._search(arguments) if name == "search" else self._open(arguments)), False
        except (BadInput, Refused) as e:
            return f"{e}", True

    def _search(self, arguments, offer_list=True):
        words, type_name, space_name, where = self._arguments(arguments)
        if space_name:
            spaces, left_out = [self._space(space_name)], []
        else:
            left_out = [s for s in self.spaces if s.left_out]
            spaces = [s for s in self.spaces if not s.left_out]
        without = [f"Left out, as the user asked before: {', '.join(s.name for s in left_out)}. To search it, pass it as space."] if left_out else []
        if type_name and not any(_find(type_name, s.types) for s in spaces):
            known = dict.fromkeys(t.name for s in spaces for t in s.types if t.count)
            raise BadInput(f'there is no type "{type_name}". Types: {", ".join(known)}' + "".join("\n" + w for w in without))

        found, notes, problems = [], list(without), []
        for space in spaces:
            kind = _find(type_name, space.types) if type_name else None
            if space.unread:
                self._gaps[space.id, "unread"] = space, "Anytype didn't let me read all of it"
            try:
                matches = self._search_space(space, words, type_name, where, notes)
            except (BadInput, Refused) as e:
                problems.append((space, e))
                self._gaps[space.id, kind and kind.key] = space, "Anytype refused the search" if isinstance(e, Refused) else _line(e, 250)
                continue
            if matches is not None:  # the model asked again in a way that works here
                for key in [k for k in self._gaps if k[0] == space.id and k[1] != "unread" and (None in (kind, k[1]) or k[1] == kind.key)]:
                    del self._gaps[key]
            if matches is not None:
                found.append((space, matches))
        if not found and problems:
            raise BadInput("\n".join(dict.fromkeys(str(e) for _, e in problems)))
        notes += [f"Not searched: {s.name} ({e})" for s, e in problems]

        total = sum(len(m) for _, m in found)
        if not total and words and (type_name or where):
            if type_name:  # the model may have guessed the type: meeting notes can be Pages
                rest = self._search({"words": words, "space": space_name})
                if not rest.startswith("0 matches"):
                    return f'No {type_name} matches that with the words "{words}". Any type with these words:\n{rest}'
            # The words may just be the model's phrasing. Show what the rest of the request gives.
            rest = self._search({"type": type_name, "where": where, "space": space_name}, offer_list=False)
            return f'No match with the words "{words}". Without them:\n{rest}'
        by_space = [[(s, row, t) for row, t in m] for s, m in found]
        if total > SHOWN:  # a few from every space, not only the first
            listed = [x for group in zip_longest(*by_space) for x in group if x][:SHOWN]
        else:
            listed = [x for group in by_space for x in group]
        self._big, self._few = None, []
        if total > WITH_VALUES:
            lines = self._summary(listed if words else listed[:SAMPLE], [x for group in by_space for x in group])
        else:
            lines = [self._row(*x) for x in listed] + [f"{total} match{'' if total == 1 else 'es'}."]
            self._few = [(s, row["id"]) for s, row, _ in listed]
        if not offer_list:
            self._big, self._few = None, []
        # Few names and an example: qwen3.5:4b writes out every name it gets, also when told not to.
        end = ["To look at single ones, search again with words or more conditions. If this is enough, reply with one or two sentences and no list: "
               f'the program puts the full list under your reply. For example: "You have {total} of them, listed below."'] if self._big else []
        return "\n".join(lines + list(dict.fromkeys(notes)) + end)

    def _summary(self, listed, found):
        """What the model gets of a long result: names and totals. Reading and writing out every object takes a local
        model minutes, and it loses some, so the code writes the list for the user."""
        total = len(found)
        named = [f'{self._number(s, row)}. {_line(self._names[row["id"]])}' for s, row, _ in listed]
        # The names of linked objects cost a request each, so only for what the user gets to see.
        values = [(self._names[row["id"]], s, t, dict(self._values(s, row.get("properties") or {}, t, n < LISTED)), row["id"]) for n, (s, row, t) in enumerate(found)]
        # In the list, leave out what is the same for all of them.
        same = {k for k in {k for v in values for k in v[3]} if len({v[3].get(k) for v in values[:LISTED]}) == 1}
        several, rows, left = len({s.id for _, s, *_ in values}) > 1, [], LISTED_CHARS
        for n, (name, space, _, v, object_id) in enumerate([v for v in values[:LISTED] if v[0] != NO_NAME], 1):
            shown = [f"{k}: {_line(x, 40)}" for k, x in v.items() if k not in same and k != "Tag" and x != "no"][:3]
            title, rest = _line(name, 100), (f" ({space.name})" if several else "") + (" — " + "; ".join(shown) if shown else "")
            row = f"{n}. {title}{rest}"
            left -= len(row) + 1
            if left < 0:
                break
            rows.append(row)
            self._rows[row] = f"{n}. {_link(title, space, object_id)}{rest}"
        if total > len(rows):
            rows.append(f"…and {total - len(rows)} more" + (", some without a name." if any(v[0] == NO_NAME for v in values) else "."))
        self._big = (total, "\n".join(rows), [v[0] for v in values]) if len(rows) > 1 else None  # Anytype's notes often have no name
        lines = [f"{total} matches, such as: " + "; ".join(named)]
        if len({t.name for _, _, t, *_ in values if t}) == 1:  # of different types they say little
            lines += self._totals(values)
        return lines

    @staticmethod
    def _totals(values):
        """One line per property over all the matches, so that the model can count, add up and compare without reading them."""
        lines, columns = [], {}
        for name, _, kind, v, _ in values:
            for p in kind.properties if kind else []:
                if p.name in v:
                    columns.setdefault((p.name, p.format), []).append((v[p.name], name))
        for (label, fmt), got in columns.items():
            if fmt == "checkbox":
                ticked = sum(v == "yes" for v, _ in got)
                if ticked:
                    lines.append(f"{_line(label)}: yes {ticked}, no {len(values) - ticked}")
                continue
            if fmt == "select":
                counts = Counter(v for v, _ in got)
                text = ", ".join(f"{_line(v, 30)} {n}" for v, n in counts.most_common(8)) + (", …" if len(counts) > 8 else "")
            elif fmt in ("number", "date"):
                parsed = [(x, n) for x, n in ((as_number(v) if fmt == "number" else as_date(v), n) for v, n in got) if x is not None]
                if not parsed:
                    continue
                low, high = min(parsed, key=lambda p: p[0]), max(parsed, key=lambda p: p[0])
                if fmt == "number":
                    total = f"{round(sum(x for x, _ in parsed), 2):.15g}"
                    text = f"total {total}, lowest {low[0]:.15g} ({_line(low[1], 40)}), highest {high[0]:.15g} ({_line(high[1], 40)})"
                else:
                    text = f"earliest {low[0]} ({_line(low[1], 40)}), latest {high[0]} ({_line(high[1], 40)})"
            else:
                continue
            empty = len(values) - len(got)
            lines.append(f"{_line(label)}: {text}" + (f", empty {empty}" if empty else ""))
        return lines

    def complete(self, question, reply, last):
        """See KnowledgeBase."""
        if not self._big:
            return reply
        total, text, names = self._big
        written = sum(n.casefold() in reply.casefold() for n in names)
        if written * 2 > total:  # it wrote them out after all
            return reply + (f"\n\n({total} were found.)" if written < total else "")
        if last != "search" or re.match(r"\W*how (many|much)\b", question, re.I):
            return reply  # a count needs no list, and after opening something the answer is about that
        # The model may start a list with the few names it got. The whole one takes the place of it and what follows.
        known, kept = [n.casefold() for n in names if n != NO_NAME], []
        for ln in reply.splitlines():
            if re.match(r"\s*(\d+[.)]|[-*•])\s", ln) and any(n in ln.casefold() for n in known):
                break
            kept.append(ln)
        return ("\n".join(kept).strip() + "\n\n" + text).strip()

    def cite(self, reply):
        """See KnowledgeBase. The code adds the links, so that they always lead to an object that exists."""
        def plain(text):
            return " ".join(text.replace("’", "'").split())

        leads = {}  # name -> the objects called that
        for space, object_id in self._objects:
            name = plain(self._names[object_id])
            if len(name) > 2 and name not in (NO_NAME, "(unknown object)"):
                leads.setdefault(name.casefold(), []).append((name, space, object_id))
        # A name that two objects share could lead to the wrong one. Longest first, so that no name cuts off a longer one.
        leads = {k: v[0] for k, v in sorted(leads.items(), key=lambda x: -len(x[0])) if len(v) == 1}
        patterns = []
        for name, _, _ in leads.values():
            pattern = re.escape(name).replace("'", "['’]")
            # One word counts only as it is written: an object called Work isn't meant by every "work".
            patterns.append(f"(?i:{pattern})" if " " in name else pattern)
        found = re.compile(r"`[^`]*`|!?\[[^\]]*\]\([^)]*\)|\w+://\S+|(?<!\w)(?P<name>" + ("|".join(patterns) or "(?!)") + r")(?!\w)")
        linked = set()

        def link(m):
            if not m["name"]:
                return m[0]  # code, a link or an address: left as it is
            _, space, object_id = leads[plain(m["name"]).casefold()]
            if object_id in linked:
                return m[0]
            linked.add(object_id)
            return _link(m["name"], space, object_id)

        lines = []
        for ln in reply.splitlines():
            if ln in self._rows:
                linked.add(ln)
                lines.append(self._rows[ln])
            else:
                lines.append(found.sub(link, ln))
        sources = list(dict.fromkeys((s.id, i) for s, i in self._opened or self._few))
        if not linked and sources:
            spaces = {s.id: s for s in self.spaces}
            shown = [_link(_line(self._names[i], 100), spaces[s], i) for s, i in sources[:CITED]]
            lines += ["", "Looked at: " + ", ".join(shown) + (f" and {len(sources) - CITED} more" if len(sources) > CITED else "")]
        return "\n".join(lines)

    def gaps(self, question):
        """See KnowledgeBase. A name counts only as it is written, so that "work" doesn't hide every space but Work."""
        named = {s.id for s in self.spaces if re.search(rf"(?<!\w){re.escape(s.name)}(?!\w)", question)}
        why = {}
        for space, reason in self._gaps.values():
            if not named or space.id in named:
                why.setdefault(space.id, f"{_line(space.name)}. {reason}")
        return list(why.values())

    def _arguments(self, a):
        """Accept the usual variations instead of making the model try again."""
        a = {k: v for k, v in a.items() if not is_empty(v)}
        words, where = a.pop("words", None) or a.pop("query", None), a.pop("where", None) or a.pop("filter", None) or []
        type_name, space = a.pop("type", None), a.pop("space", None)
        if a:
            raise BadInput(f'search has no "{next(iter(a))}". It takes: type, where, words, space')
        if isinstance(where, str):
            try:
                where = json.loads(where)
            except json.JSONDecodeError:
                raise BadInput('where must be a list like [{"property": "Status", "condition": "is", "value": "Done"}]')
        if isinstance(where, dict):  # one condition, or {"Status": "Done"}
            where = [where] if "property" in where else [{"property": k, "condition": "is", "value": v} for k, v in where.items()]
        if not isinstance(where, list) or not all(isinstance(w, dict) and w.get("property") for w in where):
            raise BadInput('each condition in where needs a property, e.g. {"property": "Status", "condition": "is", "value": "Done"}')
        kept = []
        for w in where:
            value = as_list(w.get("value"))
            if len(value) > 1 and value[0] in CONDITIONS and w.get("condition") in (None, "is"):
                w = {**w, "condition": value[0], "value": value[1:]}  # "is" ["less than", "February"]
            if w["property"] == "words" and not words and value and not any(_find("words", s.properties, 0.99) for s in self.spaces):
                words = " ".join(map(str, value))  # the words argument written as a condition
            else:
                kept.append(w)
        where = kept
        return words and str(words), type_name and str(type_name), space and str(space), where

    def _search_space(self, space, words, type_name, where, notes):
        """[(row, Type)] in one space, or None if it doesn't have the type."""
        types = [t for t in space.types if t.count]
        if type_name:
            kind = _find(type_name, space.types)
            if kind is None:
                return None
            types = [kind]
        tests = []
        for w in where:
            prop = self._property(space, types, type_name, str(w["property"]), notes)
            options = self._options(space, prop)
            test = Test(prop.name, prop.format, options, w.get("condition"), self._real_options(space, prop, w.get("value"), notes))
            tests.append((prop, test))
            if not type_name and prop.key not in HIDDEN:
                types = [t for t in types if prop in t.properties] or types
        whole_space = not type_name and not tests
        rows, seen = [], set()
        for t in [None] if whole_space else types:
            fields = ({p.key for k in (types if t is None else [t]) for p in k.properties} | {p.key for p, _ in tests if p.key != "name"}
                      | {p.key for p in self._ticks(space, t)})
            request = {"space_id": space.id, "fields": sorted(fields), **({"type": t.key} if t else {}), **({"query": words} if words else {})}
            got, complete = self._rows_of(t, request)
            for prop, test in tests if t else []:
                done = self._finished(space, prop)
                by_tick = done and test.wanted == [norm(done)] and any(p.key not in t.refused for p in self._ticks(space, t))
                if prop.key in t.refused and test.op not in ("is not", "is empty") and not by_tick:  # those hold for a property it lacks
                    raise BadInput(f'{t.name} in {space.name} has no property "{prop.name}". '
                                   f'Properties: {", ".join(p.name for p in t.properties) or "none"}')
            if not complete:
                notes.append(f"Only the first {len(got)} {t.name if t else 'objects'} in {space.name} were checked, so this may be incomplete.")
            for r in got:
                if r["id"] not in seen:
                    seen.add(r["id"])
                    self._names[r["id"]] = r.get("name") or NO_NAME
                    rows.append((r, t or next((k for k in space.types if k.key == r.get("type")), None)))
        found, disagree, finished = [], 0, 0
        asked = any(prop.format in ("select", "multi_select", "checkbox") and norm(prop.name) in ("status", "done") for prop, _ in tests)
        for r, t in rows:
            plain = all(test.matches(self._stored(space, r, p)) for p, test in tests)
            counted = all(test.matches(self._stored(space, r, p, t, test.op)) for p, test in tests)
            disagree += plain != counted and not any(t and p.key in t.refused for p, _ in tests)  # without a Status nothing disagrees
            if counted and self._wants_open and not asked and self._is_finished(space, r, t):
                finished += 1
            elif counted:
                found.append((r, t))
        if finished:
            notes.append("All of these are open: the done ones are already left out.")  # no number: the model took it for a contradiction
        if disagree:
            notes.append(f"In {space.name}, {disagree} whose Done checkbox and Status disagree counted as done.")
        return found

    def _rows_of(self, kind, request):
        """search_space, without the fields that the server refuses. With a type it knows only that type's own
        properties, and Anytype's Done checkbox is on some types that don't list it, so the code can't tell beforehand."""
        while True:
            if kind:
                request["fields"] = [f for f in request["fields"] if f not in kind.refused]
            try:
                return self._api.rows("search_space", **request)
            except Refused as e:
                unknown = set(re.findall(r'unknown property key "([^"]+)"', str(e))) & set(request["fields"])
                if not kind or not unknown:
                    raise
                kind.refused |= unknown

    # A task can be ticked done with its Status left at To do, or the other way round. Either one makes it done.
    @staticmethod
    def _ticks(space, kind):
        """The checkboxes that mean done. Anytype's own is on every to-do object, even if the type doesn't list it."""
        own = kind.properties if kind else []
        return [p for p in space.properties if p.format == "checkbox" and (p.key == "done" or p in own and norm(p.name) == "done")]

    def _finished(self, space, prop):
        """The option of a Status property that means done, or None."""
        if norm(prop.name) != "status" or prop.format not in ("select", "multi_select"):
            return None
        return next((o for o in self._options(space, prop) or [] if norm(prop.meanings.get(o, o)) in FINISHED), None)

    def _status(self, space, kind):
        """(the type's Status property, its option that means done), or (None, None)."""
        for p in kind.properties if kind else []:
            if norm(p.name) == "status" and p.format in ("select", "multi_select"):
                done = self._finished(space, p)
                return (p, done) if done else (None, None)
        return None, None

    @staticmethod
    def _real_options(space, prop, value, notes):
        """The value with the user's own words, such as "high", turned into the options they stand for."""
        if not prop.meanings:
            return value
        out = []
        for v in as_list(value):
            hits = [] if match(v, prop.options, 0.99) else [o for o, means in prop.meanings.items() if _word(means) == _word(v)]
            out += hits or [v]
            if hits:
                notes.append(f'In {space.name}, "{v}" is {prop.name} {" or ".join(hits)}.')
        return out

    @staticmethod
    def _property(space, types, type_name, name, notes):
        own = list({p.key: p for t in types for p in t.properties}.values())
        everywhere = [Property("name", "Name", "text")] + [p for p in space.properties if p.key != "name"]
        # A clear match anywhere beats a guess at a typo.
        prop = _find(name, own, 0.99)
        if prop is None:  # what the user calls it, from a memory
            called = [p for p in own or space.properties if p.alias and norm(p.alias) == norm(name)]
            if len(called) == 1:
                notes.append(f'In {space.name}, "{name}" is the property {called[0].name}.')
                return called[0]
        prop = prop or _find(name, everywhere, 0.99) or _find(name, own)
        if prop is None:
            raise BadInput(f'{type_name or "nothing"} in {space.name} has no property "{name}". '
                           f'Properties: {", ".join(p.name for p in own) or "none"}')
        if norm(name) not in (norm(prop.name), norm(prop.key)):
            notes.append(f'Read the property "{name}" as "{prop.name}".')
        return prop

    def _is_finished(self, space, row, kind):
        stored = row.get("properties") or {}
        status, done = self._status(space, kind)
        return any(as_bool(stored.get(p.key)) for p in self._ticks(space, kind)) or bool(status and done in as_list(stored.get(status.key)))

    def _stored(self, space, row, prop, kind=None, op="is empty"):
        """The value of a property. With the object's type and the condition, Done and Status answer for each other."""
        if prop.key == "name":
            return row.get("name")
        stored = row.get("properties") or {}
        value = stored.get(prop.key)
        if op not in ("is empty", "is not empty"):  # those ask what is filled in
            status, done = self._status(space, kind)
            ticks = self._ticks(space, kind)
            if kind and prop.key in kind.refused:  # asked for the Status of a type that only has the checkbox
                done = self._finished(space, prop)
                return [done] if done and any(as_bool(stored.get(p.key)) for p in ticks) else None
            if prop is status and any(as_bool(stored.get(p.key)) for p in ticks):
                return [done]
            if prop in ticks and status and done in as_list(stored.get(status.key)):
                return True
        return [self._name(space, v) for v in as_list(value)] if prop.format == "objects" else value

    def _number(self, space, row):
        if row["id"] not in self._numbers:
            self._objects.append((space, row["id"]))
            self._numbers[row["id"]] = len(self._objects)
        return self._numbers[row["id"]]

    def _row(self, space, row, kind):
        number = self._number(space, row)
        values = self._values(space, row.get("properties") or {}, kind)
        return (f'{number}. {_line(self._names[row["id"]], 120)} ({kind.name if kind else row.get("type")}, in {space.name})'
                + (" — " + "; ".join(f"{k}: {_line(v)}" for k, v in values) if values else ""))

    def _values(self, space, stored, kind, linked=True):
        out, ticks = [], self._ticks(space, kind)
        status, done = self._status(space, kind)
        ticked = any(as_bool(stored.get(p.key)) for p in ticks)
        for p in kind.properties if kind else []:
            value = stored.get(p.key)
            if is_empty(value) and p in ticks:
                value = False  # never ticked is stored as nothing, and a model takes that for "not known"
            if is_empty(value):
                continue
            if p.format == "objects":
                if not linked:
                    continue
                value = [self._name(space, v) for v in as_list(value)]
            elif p.format == "date":
                value = as_date(value) or value
            elif isinstance(value, bool):
                value = "yes" if value else "no"
            text = ", ".join(map(str, as_list(value)))
            out.append((p.name, text + (", but ticked as done" if p is status and ticked and done not in as_list(value) else "")))
        return out

    def _name(self, space, object_id):
        """The name of a linked object or member."""
        object_id = str(object_id)
        if object_id not in self._names:
            try:
                if object_id.startswith("_participant"):
                    if space.id not in self._members_read:
                        self._members_read.add(space.id)
                        for m in self._api.rows("list_members", space_id=space.id)[0]:
                            self._names[m["id"]] = m.get("name") or NO_NAME
                else:
                    found = self._api.get("get_object", space_id=space.id, object_id=object_id, include="properties")
                    self._names[object_id] = (found.get("properties") or {}).get("name") or NO_NAME
            except Refused:
                pass
            self._names.setdefault(object_id, "(unknown object)")
        return self._names[object_id]

    def _open(self, arguments):
        ref = str(arguments.get("number", arguments.get("object", ""))).strip().rstrip(".")
        if not ref.isdigit():  # a name from a result is as good as its number
            named = match(ref, [self._names[i] for _, i in self._objects], 0.99) if ref else None
            ref = str(next((n for i, n in self._numbers.items() if self._names[i] == named), "")) if named else ""
        if not ref or not 1 <= int(ref) <= len(self._objects):
            raise BadInput("open takes a number from a search result" + (f" (1 to {len(self._objects)})" if self._objects else ". Search first"))
        space, object_id = self._objects[int(ref) - 1]
        doc = self._api.get("get_object", space_id=space.id, object_id=object_id)
        self._opened.append((space, object_id))
        stored = doc.get("properties") or {}
        kind = next((t for t in space.types if t.key == doc.get("type")), None)
        head = f'{_line(self._names[object_id], 120)} ({kind.name if kind else doc.get("type")}, in {space.name})'
        values = [f"{k}: {' '.join(v.split())}" for k, v in self._values(space, stored, kind)]
        body = [t for t in (self._block(space, b) for b in doc.get("blocks") or [] if isinstance(b, dict)) if t]
        return "\n".join([head, *values, "", "Text:" if body else "It has no text.", *body])

    def _block(self, space, b):
        kind, indent = str(b.get("type") or ""), "  " * (b.get("indent") if isinstance(b.get("indent"), int) else 0)
        if b.get("text"):
            box = "" if "checked" not in b else "[x] " if b["checked"] else "[ ] "
            return indent + box + str(b["text"])
        if b.get("object_id"):
            return f'{indent}[link to {self._name(space, b["object_id"])}]'
        if kind in ("", "paragraph", "divider", "title", "description", "featured_properties"):
            return ""
        if "table" in kind and kind != "table_of_contents":
            return indent + "[table] " + json.dumps({k: v for k, v in b.items() if k not in ("id", "type", "indent")}, ensure_ascii=False)
        return f"{indent}[{kind}, not shown]"
