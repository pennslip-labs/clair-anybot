"""Which memories a question calls for. Only words are compared, no model, so it takes well under a millisecond each.

A trigger is what the owner wrote in a memory's Trigger property: words, phrases or a short description,
separated by commas, semicolons, new lines or "or". The phrase that fits the question best gives the strength.
"""
import difflib
import re

STRONG = 0.9  # from here on it surely fits
ENOUGH = 0.6  # below this the memory isn't used: one word of a two-word phrase isn't enough
FULL_AFTER = 3  # words of a long description that must be found for full strength
SAME_STEM, TYPO = 0.95, 0.75

# Words that say nothing about the subject. A phrase made only of these must appear exactly.
_COMMON = set("""a about all am an and any anything are as ask asked asking asks at be been by can could did do does for from get give
had has have he her him his how i if im in into is it its ive let like many me mention mentioned mentioning mentions much my need of on or our
question questions regarding related relevant she should show so some something talk talking talks tell than that the their them then there these
they this those to us use used user using want was we were what when whenever where which who whose why will with would you your""".split())


def _words(text):
    return re.findall(r"\w+", re.sub(r"['’]", "", str(text).casefold()))


def _stem(word):
    """Invoice and invoices, bill and billing. Rough, but the same for both sides."""
    if word.endswith("ies") and len(word) > 4:
        return word[:-3] + "y"
    for ending in ("ing", "ed", "es", "s", "e"):
        if word.endswith(ending) and len(word) - len(ending) >= 3:
            word = word[:-len(ending)]
            break
    return word[:-1] if len(word) > 3 and word[-1] == word[-2] else word


def _alike(a, b):
    if a == b:
        return 1.0
    if _stem(a) == _stem(b):
        return SAME_STEM
    typo = min(len(a), len(b)) >= 5 and a[0] == b[0] and not (a + b).isdigit() and difflib.SequenceMatcher(None, a, b).ratio() >= 0.85
    return TYPO if typo else 0.0


def phrases(trigger):
    """The trigger's phrases, each as (all its words, those that say something)."""
    found = [_words(part) for part in re.split(r"[,;|\n]|\bor\b", str(trigger), flags=re.I)]
    return [(words, [w for w in dict.fromkeys(words) if w not in _COMMON]) for words in found if words]


def strength(trigger, question):
    """0 to 1: how closely the question fits the trigger."""
    asked, best = _words(question), 0.0
    for words, telling in phrases(trigger):
        if telling:
            hits = sum(max((_alike(w, a) for a in asked), default=0) for w in telling)
            best = max(best, min(hits / min(len(telling), FULL_AFTER), 1.0))
        elif any(asked[i:i + len(words)] == words for i in range(len(asked))):
            best = 1.0
    return round(best, 2)
