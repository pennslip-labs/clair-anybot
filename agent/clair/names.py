"""Turning what a model writes (names, values, dates) into what the space really has."""
import datetime
import difflib
import re

CONDITIONS = ["is", "is not", "more than", "less than", "at least", "at most", "contains", "is empty", "is not empty"]
_SYNONYMS = {"=": "is", "==": "is", "equals": "is", "equal": "is", "in": "is", "!=": "is not", "<>": "is not", "not": "is not",
             "not equal": "is not", "isnt": "is not", "not in": "is not", ">": "more than", "greater than": "more than", "after": "more than",
             "greater": "more than", "<": "less than", "before": "less than", "less": "less than", ">=": "at least", "on or after": "at least",
             "<=": "at most", "on or before": "at most", "has": "contains", "includes": "contains", "empty": "is empty", "not empty": "is not empty"}


class BadInput(Exception):
    """The model asked for something that doesn't exist or doesn't fit. The message says what does."""


def norm(name):
    """Due date, due_date, dueDate and due-date are one name. Keeps symbols when there is nothing else."""
    text = str(name).casefold()
    return re.sub(r"[\W_]", "", text) or text.strip()


def match(name, choices, cutoff=0.75):
    """The one choice meant by `name`: exact, then spelling variant, then singular/plural, then a clear typo. Or None."""
    choices = list(dict.fromkeys(choices))
    if name in choices:
        return name
    want = norm(name)
    for same in (lambda c: norm(c) == want, lambda c: norm(c).rstrip("s") == want.rstrip("s")):
        hits = [c for c in choices if same(c)]
        if len(hits) == 1:
            return hits[0]
        if hits:
            return None
    close = difflib.get_close_matches(want, {norm(c) for c in choices}, n=2, cutoff=cutoff)
    hits = [c for c in choices if close and norm(c) == close[0]]
    return hits[0] if len(close) == 1 and len(hits) == 1 else None


def condition(text):
    text = re.sub(r"[_\s]+", " ", str(text or "is").strip().lower()).replace("'", "")
    text = _SYNONYMS.get(text, text)
    if text not in CONDITIONS:
        raise BadInput(f'unknown condition "{text}". Use one of: {", ".join(CONDITIONS)}')
    return text


def is_empty(value):
    return value is None or value == "" or value == []


def as_list(value):
    return value if isinstance(value, list) else [] if value is None else [value]


def as_number(value):
    """A float, or None. The server may hold text in a number property (H1)."""
    if isinstance(value, bool):
        return None
    try:
        return float(str(value).strip())
    except ValueError:
        return None


def as_bool(value):
    if isinstance(value, bool):
        return value
    return {"true": True, "yes": True, "checked": True, "false": False, "no": False, "unchecked": False}.get(str(value).strip().lower())


def as_date(value):
    """The local calendar date of a stored value or a word the model may use, or None."""
    text, today = str(value).strip().lower(), datetime.date.today()
    words = {"today": 0, "tomorrow": 1, "yesterday": -1}
    if text in words:
        return today + datetime.timedelta(days=words[text])
    shift = re.fullmatch(r"([+-]\d{1,5})d", text)
    if shift:
        return today + datetime.timedelta(days=int(shift.group(1)))
    try:
        stamp = datetime.datetime.fromisoformat(str(value).strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    # A day is stored as midnight, either local (2026-12-19T05:00:00Z) or UTC (2027-04-30T00:00:00Z,
    # seen for days set through the API). Converting the second kind would move it to the day before.
    if stamp.tzinfo and stamp.utcoffset() == datetime.timedelta(0) and stamp.time() == datetime.time(0):
        return stamp.date()
    return stamp.astimezone().date() if stamp.tzinfo else stamp.date()


_MONTHS = ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december"]


def as_period(value):
    """(first day, last day) of a day, a month ("March 2027", "2027-03") or a year, or None.
    A month without a year is the next one, counting the current month."""
    day = as_date(value) if not re.fullmatch(r"\d{4}|\d{6}|\d{8}", str(value).strip()) else None
    if day:
        return day, day
    text, today = str(value).strip().lower(), datetime.date.today()
    if re.fullmatch(r"[12]\d{3}", text):
        return datetime.date(int(text), 1, 1), datetime.date(int(text), 12, 31)
    numeric, named = re.fullmatch(r"([12]\d{3})-(\d{1,2})", text), re.fullmatch(r"([a-z]{3,})\.?(?:,? ([12]\d{3}))?", text)
    if numeric:
        year, month = int(numeric[1]), int(numeric[2])
    elif named and sum(m.startswith(named[1]) for m in _MONTHS) == 1:
        month = next(i for i, m in enumerate(_MONTHS, 1) if m.startswith(named[1]))
        year = int(named[2]) if named[2] else today.year + (month < today.month)
    else:
        return None
    if not 1 <= month <= 12:
        return None
    following = datetime.date(year + month // 12, month % 12 + 1, 1)
    return datetime.date(year, month, 1), following - datetime.timedelta(days=1)


_PARSERS = {"number": (as_number, "a number"), "checkbox": (as_bool, "true or false"),
            "date": (as_date, "a date like 2026-12-31, March 2027, today, tomorrow or +7d")}
# Each wanted value is a (first, last) range; for a plain number or day the two are the same.
_ORDER = {"more than": lambda a, w: a > w[1], "less than": lambda a, w: a < w[0], "at least": lambda a, w: a >= w[0], "at most": lambda a, w: a <= w[1]}


class Test:
    """One checked condition on a property. `matches` runs it on a stored value.

    label, fmt and options describe the property. options is None unless it is a select."""

    def __init__(self, label, fmt, options, op, value):
        self.op, self.fmt, self.wanted = condition(op), fmt, []
        if self.op in ("is empty", "is not empty"):
            return
        if is_empty(value):
            raise BadInput(f'the condition on "{label}" needs a value, or use "is empty"')
        if self.op in _ORDER and fmt not in ("number", "date"):
            raise BadInput(f'"{label}" is a {fmt} property, so "{self.op}" doesn\'t work on it. Use "is", "is not" or "contains"')
        for v in as_list(value):
            if fmt in _PARSERS:
                parse, expected = _PARSERS[fmt]
                want = as_period(v) if fmt == "date" else parse(v)
                if want is None:
                    raise BadInput(f'"{label}" is a {fmt} property: "{v}" isn\'t {expected}')
                want = want if fmt == "date" else (want, want)
            elif options is not None and self.op != "contains":
                option = match(v, options, cutoff=0.85)
                if option is None:
                    raise BadInput(f'"{label}" has no option "{v}". Its options: {", ".join(options) or "none"}')
                want = norm(option)
            else:
                want = str(v).casefold().strip()
            self.wanted.append(want)

    def matches(self, stored):
        if self.op == "is empty":
            return is_empty(stored)
        if self.op == "is not empty":
            return not is_empty(stored)
        if self.op == "is not":
            return not self._equal(stored)
        if self.op in _ORDER:
            have = _PARSERS[self.fmt][0](stored)
            return have is not None and all(_ORDER[self.op](have, w) for w in self.wanted)
        if self.op == "contains" and self.fmt not in _PARSERS:
            return any(w in str(s).casefold() for s in as_list(stored) for w in self.wanted)
        return self._equal(stored)

    def _equal(self, stored):
        if self.fmt == "checkbox":
            return (bool(as_bool(stored)),) * 2 in self.wanted  # never ticked is stored as nothing
        if self.fmt in _PARSERS:
            have = _PARSERS[self.fmt][0](stored)
            return have is not None and any(first <= have <= last for first, last in self.wanted)
        clean = norm if self.fmt in ("select", "multi_select") else lambda s: str(s).casefold().strip()
        return any(clean(s) in self.wanted for s in as_list(stored))
