"""Turns the names of objects in a finished reply into links that open them. The code does this, not the model, so a
link always leads to an object that exists. Objects often share a name (every coffee at one shop), so what the reply
says next to the name, such as an amount or a date, decides which one it is."""
import re
from collections import Counter
from dataclasses import dataclass, field

from .names import as_date, as_number

OFFERED = 5  # most links after a name when the reply doesn't say which one it means
_MONTHS = "jan feb mar apr may jun jul aug sep oct nov dec".split()
_MONTH = (r"(?P<{}>jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|"
          r"sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\.?")
_DATE = re.compile(r"\b(?P<y1>\d{4})-(?P<m1>\d\d)-(?P<d1>\d\d)\b"
                   r"|\b" + _MONTH.format("m2") + r" (?P<d2>\d{1,2})(?:st|nd|rd|th)?\b(?:,? (?P<y2>\d{4})\b)?"
                   r"|\b(?P<d3>\d{1,2})(?:st|nd|rd|th)? " + _MONTH.format("m3") + r"(?:,? (?P<y3>\d{4})\b)?", re.I)


@dataclass
class Target:
    """An object that a reply may name."""
    id: str
    space_id: str
    name: str
    values: list[tuple[str, str]] = field(default_factory=list)  # (property, value), as the model saw them
    created: str = ""


def link(text, target):
    """Text that opens an object, also one in another space than the chat."""
    text = re.sub(r"([\\\[\]])", r"\\\1", text)
    return f"[{text}](anytype://object?objectId={target.id}&spaceId={target.space_id})"


def _key(name):
    """McDonald's and mcdonalds are one name."""
    return " ".join(re.sub(r"['’]", "", name).casefold().split())


def _said(text):
    """(the numbers, the dates as (year or None, month, day)) in a text."""
    dates = set()
    for m in _DATE.finditer(text):
        n = next(n for n in "123" if m["m" + n])
        month = m["m" + n]
        dates.add((int(m["y" + n]) if m["y" + n] else None, int(month) if month.isdigit() else _MONTHS.index(month[:3].lower()) + 1, int(m["d" + n])))
    numbers = re.findall(r"\d[\d,]*(?:\.\d+)?", _DATE.sub(" ", text))
    return {float(n.replace(",", "")) for n in numbers}, dates


def _agreement(target, text):
    """(how many of its numbers and dates the text gives, how many of its other values)."""
    (numbers, dates), exact, other = _said(text), 0, 0
    for _, value in target.values:
        number, day = as_number(value), as_date(value) if re.match(r"\d{4}-\d\d-\d\d", value) else None
        if day:
            exact += bool({(day.year, day.month, day.day), (None, day.month, day.day)} & dates)
        elif number is not None:
            exact += number in numbers
        elif len(value) > 2:
            other += value.casefold() in text.casefold()
    return exact, other


def _labels(targets):
    """What tells objects with one name apart: a date or a number that differs, else when they were created, else 1, 2, 3."""
    def differ(texts): return all(texts) and len(set(texts)) == len(texts)
    def is_day(value): return re.fullmatch(r"\d{4}-\d\d-\d\d", value or "") is not None
    columns = [[dict(t.values).get(p) for t in targets] for p in dict.fromkeys(p for t in targets for p, _ in t.values)]
    for fits in (is_day, lambda v: as_number(v) is not None):
        for column in columns:
            if all(map(fits, column)) and differ(column):
                return column
    days = [as_date(t.created) if t.created else None for t in targets]
    return [f"created {d}" for d in days] if differ(days) else [str(n) for n in range(1, len(targets) + 1)]


def add_links(text, targets):
    """(the text with links, the ids of the objects it links to)."""
    called = {}
    for t in targets:
        if len(_key(t.name)) > 2:
            called.setdefault(_key(t.name), []).append(t)
    if not called:
        return text, set()
    # Longest first, so that no name cuts off a longer one.
    pattern = "|".join("['’]?".join(r"\s+" if c == " " else re.escape(c) for c in name) for name in sorted(called, key=len, reverse=True))
    found = re.compile(r"`[^`\n]*`|!?\[[^\]\n]*\]\([^)\n]*\)|\w+://\S+|(?<!\w)(?P<name>" + pattern + r")(?!\w)", re.I)
    names = [m for m in found.finditer(text) if m["name"]]  # code, links and addresses stay as they are

    choices = []  # per mention: (the objects it can mean, whether its numbers or dates say so)
    for n, m in enumerate(names):
        # What belongs to a name usually follows it, up to the next name or paragraph; else look at the whole line.
        end = names[n + 1].start() if n + 1 < len(names) else len(text)
        after = text[m.end():end].split("\n\n")[0]
        line = text[text.rfind("\n", 0, m.start()) + 1:m.start()] + text[m.end():].split("\n")[0]
        same = called[_key(m["name"])]
        for where in (after, line):
            scores = [_agreement(t, where) for t in same]
            best = max(scores)
            fits = [t for t, s in zip(same, scores) if s == best]
            if best[0] or len(same) > 1 and len(fits) < len(same):
                break
        else:
            best, fits = (0, 0), same
        exact, before = best[0] > 0, text[text.rfind("\n", 0, m.start()) + 1:m.start()]
        # One word in another case may just be a word ("work"), unless it heads a list item, is bold, is
        # written as a name inside a sentence, or its values fit.
        heads = re.fullmatch(r"\s*(?:[-*•]|\d+[.)])\s+\W*", before) or before.endswith("**")
        proper = m["name"][0].isupper() and re.search(r"[\w,]\s+$", before)  # a capital inside a sentence
        loose = " " not in _key(m["name"]) and not any(t.name == m["name"] for t in same)
        choices.append(([], False) if loose and not exact and not heads and not proper else (fits, len(fits) < len(same) or exact))

    linked, put = set(), {}
    sure = {t.id for fits, certain in choices if certain and len(fits) == 1 for t in fits}
    mentions = Counter(tuple(t.id for t in fits) for fits, certain in choices if certain)
    for m, (fits, certain) in zip(names, choices):
        left = [t for t in fits if t.id not in linked and (len(fits) == 1 or t.id not in sure)]
        if not left or not certain and len(fits) > 1 and any(t.id in linked | sure for t in fits):
            continue  # linked already where it was said which one is meant
        # Two that look the same, both mentioned: either link is as good.
        if len(left) == 1 or certain and mentions[tuple(t.id for t in fits)] >= len(fits):
            put[m.start()] = link(m["name"], left[0])
            linked.add(left[0].id)
        else:
            shown = left[:OFFERED]
            more = f", and {len(left) - OFFERED} more" if len(left) > OFFERED else ""
            put[m.start()] = f"{m['name']} ({', '.join(link(label, t) for label, t in zip(_labels(shown), shown))}{more})"
            linked |= {t.id for t in left}
    return found.sub(lambda m: put.get(m.start(), m[0]) if m["name"] else m[0], text), linked


def sources(targets):
    """Links to objects for a reply that names none of them."""
    out = []
    for t in targets:
        name, same = " ".join(t.name.split()), [o for o in targets if _key(o.name) == _key(t.name)]
        label = f", {_labels(same)[same.index(t)]}" if len(same) > 1 else ""
        out.append(link((name if len(name) <= 100 else name[:100] + "…") + label, t))
    return ", ".join(out)
