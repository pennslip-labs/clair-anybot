"""The agent loop: one question in, always one reply out."""
import datetime
import json
import re
import time
from dataclasses import asdict, dataclass, field

from .knowledge import KnowledgeError, ToolGate
from .model import ModelError
from .prompt import FULL, PRELOADED, full

MAX_STEPS = 14  # model responses per question, as in the live benchmark
TIME_LIMIT = 1200  # seconds per question
ASK_AGAIN = "(Reply to me now in plain language: say what you found, or ask what you need from me.)"
LAST_STEP = "(No more lookups. Reply to me now in plain language with what you found so far, and say what is missing.)"
NO_TOOLS = ("(The tools stopped working. Reply to me now in plain language using only the tool results above. "
            "If they don't answer my question, say you couldn't look it up.)")

READ_ONLY_NOTE = "(Nothing was changed: I can only read your spaces for now.)"
NO_LOOKUP_NOTE = "(I couldn't look anything up in Anytype for this reply, so don't rely on it.)"
REMEMBERED = ("(I asked you to remember these before. They were picked by the words in my question, the closest first. "
              "Use a strong match. Use a possible match only if it fits what I ask.)")

RESERVED_TOKENS = 2500  # tools, question, thinking and answer
CHARS_PER_TOKEN = 3  # low on purpose: object JSON takes more tokens than prose


@dataclass
class Call:
    name: str
    arguments: object
    result: str
    error: bool
    refused: bool = False
    seconds: float = 0


@dataclass
class Turn:
    """What happened for one question."""
    question: str
    model: str
    started: str = field(default_factory=lambda: datetime.datetime.now().astimezone().isoformat(timespec="seconds"))
    seconds: float = 0
    system_prompt: str = ""
    prompting: str = ""  # how the model got its instructions: PRELOADED, SHORT or FULL
    reply: str = ""
    by_model: bool = False  # False: the code wrote the reply because the model didn't
    memories: list[dict] = field(default_factory=list)  # picked by their triggers, with their strength
    calls: list[Call] = field(default_factory=list)
    gaps: list[str] = field(default_factory=list)  # what couldn't be searched, as told to the user
    problem: str = ""  # why the model didn't answer, for the log
    model_seconds: list[float] = field(default_factory=list)  # per response

    def record(self):
        """Everything about the turn as plain data, for the record. The user is shown only `reply`."""
        return asdict(self)


def _is_answer(text):
    """False for nothing, and for a tool call the model wrote out as text."""
    return bool(text) and "<tool_call>" not in text and not re.match(r'\s*(```\w*\s*)?[\[{]+\s*"(name|function|tool)"\s*:', text)


def _fallback(turn, reason):
    """A reply written by the code, from its own record of the turn."""
    good = [c for c in turn.calls if not c.error]
    searches = [str(c.arguments.get("words") or c.arguments.get("type") or "everything") for c in good if c.name == "search"]
    did = []
    if searches:
        did.append("searched for " + ", ".join(f'"{s}"' for s in dict.fromkeys(searches)))
    reads = sum(c.name == "open" for c in good)
    if reads:
        did.append(f"opened {reads} object{'s' if reads > 1 else ''}")
    return (f"I couldn't finish an answer: {reason}. "
            + (f"Before that I {' and '.join(did)}. " if did else "I hadn't found anything yet. ")
            + "Nothing in Anytype was changed. Please ask again, or name the space or object you mean.")


class _ResultBudget:
    """Keeps tool results inside the model's context. Past it, Ollama silently drops the oldest messages."""

    def __init__(self, context_tokens, prompt):
        self.left = max((context_tokens - RESERVED_TOKENS) * CHARS_PER_TOKEN - len(prompt), 3000)
        self.per_result = self.left * 2 // 3

    def fit(self, text):
        room = min(self.per_result, self.left)
        if len(text) > room:
            text = text[:room] + f"\n[cut here: {len(text) - room} more characters don't fit. Tell the user you saw only part of this.]"
        self.left = max(self.left - len(text), 0)
        return text


def answer(model, kb, question, max_steps=MAX_STEPS, time_limit=TIME_LIMIT, on_call=None, instructions=None):
    """Answer one question. Returns a Turn whose `reply` is never empty; model and knowledge-base
    failures become a reply, not an exception. on_call(Call) is told about each tool call.
    instructions: from prompt.instruct(); without it the full prompt is read with the question."""
    turn, start = Turn(question, model.name), time.monotonic()
    try:
        text = _run(model, kb, question, turn, max_steps, start + time_limit, on_call, instructions)
    except ModelError as e:
        turn.problem = str(e)
        reason = {"timeout": "the model took too long", "failed": "the model failed on this question"}.get(
            e.kind, "the model isn't available right now")
        text = None
    except KnowledgeError as e:
        turn.problem, reason, text = str(e), "I can't reach Anytype right now", None
    else:
        if text is None:
            turn.problem = reason = "the model kept looking things up without answering"
        elif not text:
            turn.problem = reason = "the model gave an empty reply"
    turn.by_model = bool(text)
    turn.reply = text or _fallback(turn, reason)
    if turn.by_model and any(c.refused for c in turn.calls):
        turn.reply += "\n\n" + READ_ONLY_NOTE
    if turn.by_model:
        turn.reply = kb.complete(question, turn.reply, next((c.name for c in reversed(turn.calls) if not c.error), "")) or turn.reply
    turn.gaps = kb.gaps(question)
    if turn.gaps:
        turn.reply += "\n\n" + "\n".join(f"(Not searched: {g})" for g in turn.gaps)
    turn.seconds = round(time.monotonic() - start, 1)
    return turn


def _run(model, kb, question, turn, max_steps, deadline, on_call, instructions):
    """The model's answer, "" if it stayed empty, or None if it ran out of steps."""
    gate = ToolGate(kb)
    instructions = instructions or full(kb, gate.tools)
    turn.system_prompt, turn.prompting = instructions.system, instructions.method
    remembered, turn.memories = kb.recall(question)
    asked = f"{REMEMBERED}\n{remembered}\n\n{question}" if remembered else question
    tools, budget, asked_again = instructions.tools, _ResultBudget(model.context_tokens, turn.system_prompt + asked), False
    messages = [{"role": "system", "content": turn.system_prompt}, {"role": "user", "content": asked}]
    for step in range(1, max_steps + 1):
        if step == max_steps and step > 1:
            # The tools stay in the request: taking them out makes the model reread the whole prompt.
            messages.append({"role": "user", "content": LAST_STEP})
        try:
            reply = _chat(turn, model, messages, tools, deadline)
            if step == 1 and turn.prompting == PRELOADED and reply.reused is not None and reply.reused < 0.5:
                turn.prompting = FULL  # it was read again after all, so don't claim otherwise
        except ModelError as e:
            if e.kind != "failed" or tools is None:
                raise
            tools = None  # for the rest of the turn
            messages.append({"role": "user", "content": NO_TOOLS})
            reply = _chat(turn, model, messages, tools, deadline)
        if reply.tool_calls and tools is not None:
            messages.append({"role": "assistant", "content": reply.text, "tool_calls": reply.tool_calls})
            for tc in reply.tool_calls:
                began = time.monotonic()
                result, error = gate.call(tc.name, tc.arguments)
                call = Call(tc.name, tc.arguments, result, error, not gate.allows(tc.name), round(time.monotonic() - began, 2))
                turn.calls.append(call)
                if on_call:
                    on_call(call)
                messages.append({"role": "tool", "tool_name": tc.name, "content": budget.fit(result)})
            continue
        if _is_answer(reply.text):
            if tools is None and all(c.error for c in turn.calls):
                return reply.text + "\n\n" + NO_LOOKUP_NOTE
            return reply.text
        if asked_again or step == max_steps:
            return ""
        asked_again = True
        messages += [{"role": "assistant", "content": reply.text}, {"role": "user", "content": ASK_AGAIN}]
    return None


def _chat(turn, model, messages, tools, deadline):
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise ModelError("the time limit for this question ran out", "timeout")
    began = time.monotonic()
    try:
        return model.chat(messages, tools, remaining)
    finally:
        turn.model_seconds.append(round(time.monotonic() - began, 1))


def describe_memories(turn):
    """One line about the memories picked for a question, for a log. "" if there were none."""
    return "Memories by trigger: " + ", ".join(f"{m['strength']:.0%}" + ("" if m["given"] else " (no room)") for m in turn.memories) if turn.memories else ""


def describe_call(call):
    """One line about a call, for a log."""
    status = " -> refused" if call.refused else " -> error: " + call.result.splitlines()[0] if call.error and call.result else ""
    return f"{call.name} {json.dumps(call.arguments, ensure_ascii=False)}{status}"
