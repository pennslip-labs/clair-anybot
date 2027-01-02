"""Turns the names of objects in a finished reply into links that open them. The code does this, not the model, so a
link always leads to an object that exists.

Objects often share a name (every coffee at one shop). The model puts the number of the search result after a name,
as in "mcdonalds [5]"; the code knows which object that is, and takes the number out. Only what Anytype itself keeps
about every object tells them apart, its id and when it was created: the user's own properties can change or be missing."""
import datetime
import re
from collections import Counter
from dataclasses import dataclass

OFFERED = 5  # most links after a name when the reply doesn't say which one it means


@dataclass
class Target:
    """An object that a reply may name."""
    id: str
    space_id: str
    name: str
    created: str = ""  # as Anytype stores it


def link(text, target):
    """Text that opens an object, also one in another space than the chat."""
    text = re.sub(r"([\\\[\]])", r"\\\1", text)
    return f"[{text}](anytype://object?objectId={target.id}&spaceId={target.space_id})"


def _key(name):
    """McDonald's and mcdonalds are one name."""
    return " ".join(re.sub(r"['’]", "", name).casefold().split())


def _labels(targets):
    """When each was created, as exactly as it takes to tell them apart, or else 1, 2, 3."""
    try:
        times = [datetime.datetime.fromisoformat(t.created.replace("Z", "+00:00")).astimezone() for t in targets]
    except ValueError:
        times = []
    for form in ("%Y-%m-%d", "%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S"):
        labels = [t.strftime(form) for t in times]
        if labels and len(set(labels)) == len(targets):
            return "created ", labels
    return "", [str(n) for n in range(1, len(targets) + 1)]


def _offer(targets):
    """A link to each of several objects with one name."""
    before, labels = _labels(targets[:OFFERED])
    more = f", and {len(targets) - OFFERED} more" if len(targets) > OFFERED else ""
    return f"({before}{', '.join(link(label, t) for label, t in zip(labels, targets))}{more})"


def add_links(text, targets):
    """(the text with links and without result numbers, the ids of the objects it links to). targets: in the order
    of their result numbers, the first being 1."""
    called = {}
    for t in targets:
        if len(_key(t.name)) > 2:
            called.setdefault(_key(t.name), []).append(t)
    # Longest first, so that no name cuts off a longer one.
    names = "|".join("['’]?".join(r"\s+" if c == " " else re.escape(c) for c in name) for name in sorted(called, key=len, reverse=True))
    found = re.compile(r"`[^`\n]*`|!?\[[^\]\n]*\]\([^)\n]*\)|\w+://\S+|(?<!\w)(?P<name>" + (names or "(?!)") + r")(?!\w)"
                       r"|[ \t]*\[(?P<numbers>#?\d+(?:\s*,\s*#?\d+)*)\](?!\()", re.I)
    tokens = [m for m in found.finditer(text) if m["name"] or m["numbers"]]  # code, links and addresses stay as they are
    numbered = {}  # where the numbers are -> the objects they stand for
    for m in tokens:
        if m["numbers"]:
            n = [int(x) for x in re.findall(r"\d+", m["numbers"])]
            if all(1 <= x <= len(targets) for x in n):
                numbered[m.start()] = [targets[x - 1] for x in n]

    put, linked, unsaid = {}, set(), []
    used = set()  # numbers that belong to a name
    for i, m in enumerate(tokens):
        if not m["name"]:
            continue
        same, meant = called[_key(m["name"])], []
        for other in tokens[i + 1:i + 2] + tokens[max(i - 1, 0):i]:  # after the name, or else before it, on the same line
            between = text[m.end():other.start()] if other.start() > m.start() else text[other.end():m.start()]
            if other.start() in numbered and other.start() not in used and "\n" not in between:
                meant = [t for t in numbered[other.start()] if t in same]
                if meant:
                    used.add(other.start())
                    break
        if not meant:
            before = text[text.rfind("\n", 0, m.start()) + 1:m.start()]
            # One word in another case may just be a word ("work"), unless it heads a list item, is bold, or has a capital inside a sentence.
            as_name = (" " in _key(m["name"]) or any(t.name == m["name"] for t in same) or before.endswith("**")
                       or re.fullmatch(r"\s*(?:[-*•]|\d+[.)])\s+\W*", before) or m["name"][0].isupper() and re.search(r"[\w,]\s+$", before))
            if not as_name:
                continue
            if len(same) > 1:
                unsaid.append((m, same))
                continue
            meant = same
        meant = [t for t in meant if t.id not in linked]
        if meant:
            put[m.start()] = link(m["name"], meant[0]) if len(meant) == 1 else f"{m['name']} {_offer(meant)}"
            linked |= {t.id for t in meant}
    for m, same in unsaid:
        if not any(t.id in linked for t in same):  # else the reply says elsewhere which one
            put[m.start()] = f"{m['name']} {_offer(same)}"
            linked |= {t.id for t in same}
    for start, meant in numbered.items():  # a number after something that isn't the object's name
        left = [t for t in meant if t.id not in linked and _key(t.name)]
        put[start] = "" if start in used or not left else " (" + ", ".join(link(" ".join(t.name.split()), t) for t in left) + ")"
        linked |= {t.id for t in left} if start not in used else set()
    return found.sub(lambda m: put.get(m.start(), m[0]), text), linked


def without_numbers(text, count):
    """The text without result numbers (1 to count), for where links can't be shown."""
    def drop(m):
        return "" if all(1 <= int(n) <= count for n in re.findall(r"\d+", m[1])) else m[0]
    return re.sub(r"[ \t]*\[(#?\d+(?:\s*,\s*#?\d+)*)\](?!\()", drop, text)


def sources(targets):
    """Links to objects for a reply that names none of them."""
    shared, out = Counter(_key(t.name) for t in targets), []
    for t in targets:
        name, label = " ".join(t.name.split()), ""
        if shared[_key(t.name)] > 1:
            same = [o for o in targets if _key(o.name) == _key(t.name)]
            before, labels = _labels(same)
            label = f", {before}{labels[same.index(t)]}"
        out.append(link((name if len(name) <= 100 else name[:100] + "…") + label, t))
    return ", ".join(out)
