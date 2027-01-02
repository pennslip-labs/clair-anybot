"""The knowledge-base interface, and the gate between the model and it.

Every tool call the model makes goes through ToolGate, so its rules hold for every model and
every knowledge base. In Phase 2 the rule is simple: read tools only. Phase 4 adds the write
checks in the same place (see "Write path" in agent/README.md).
"""
from typing import Protocol

READ_TOOLS = ("search", "open")


class KnowledgeError(Exception):
    """The knowledge base can't be used at all (unreachable, wrong key). Not the model's doing."""


class KnowledgeBase(Protocol):
    def overview(self, brief: bool = False) -> str:
        """What there is to look up (spaces, types, properties), for the system prompt. It should only change
        when that does: every change makes a model reread its instructions. brief: for the short prompt."""

    def recall(self, question: str) -> tuple[str, list[dict]]:
        """(what the user asked to remember that fits this question, a record of what was picked). Decided by code, not the model."""

    def tools(self) -> list[dict]:
        """The tools it offers the model, in the MCP shape."""

    def call(self, name: str, arguments: dict) -> tuple[str, bool]:
        """(text, is_error) of one tool call. Raises KnowledgeError if there was no answer."""

    def gaps(self, question: str) -> list[str]:
        """What the searches so far couldn't cover, one line each, in words for the user. The code adds them to
        the reply, because a model can leave them out. Spaces don't count if the question names another one."""

    def complete(self, question: str, reply: str, last: str) -> str:
        """The model's reply with the list of a long result put in by the code. last: the tool the model used last."""

    def cite(self, reply: str, links: bool = True) -> str:
        """The finished reply as Markdown, with links to the objects it names. If it names none, it gets the ones looked at.
        links=False: as plain text. Either way without the result numbers that the model puts after names."""


class ToolGate:
    def __init__(self, kb):
        self._kb = kb
        self.tools = [t for t in kb.tools() if t["name"] in READ_TOOLS]

    def allows(self, name):
        return any(t["name"] == name for t in self.tools)

    def call(self, name, arguments):
        """(text, is_error). A refused call never reaches the knowledge base."""
        if not self.allows(name):
            return (f'"{name}" is not available. You can only read: {", ".join(t["name"] for t in self.tools)}. Nothing was changed. '
                    "If the user asked for a change, tell them you can't make changes yet."), True
        if not isinstance(arguments, dict):
            return f"{name}: the arguments must be a JSON object. Fix them and call again.", True
        return self._kb.call(name, arguments)
