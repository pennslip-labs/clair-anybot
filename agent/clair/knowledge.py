"""The knowledge-base interface, and the gate between the model and it.

Every tool call the model makes goes through ToolGate, so its rules hold for every model and
every knowledge base. In Phase 2 the rule is simple: read tools only. Phase 4 adds the write
checks in the same place (see "Write path" in agent/README.md).
"""
from typing import Protocol

READ_TOOLS = ("spaces", "find", "read", "describe")


class KnowledgeError(Exception):
    """The knowledge base can't be used at all (unreachable, wrong key). Not the model's doing."""


class KnowledgeBase(Protocol):
    def tools(self) -> list[dict]:
        """The tools it offers, in the MCP shape."""

    def call(self, name: str, arguments: dict) -> tuple[str, bool]:
        """(text, is_error) of one tool call. Raises KnowledgeError if there was no answer."""

    def close(self) -> None: ...


class ToolGate:
    def __init__(self, kb):
        self._kb = kb
        # The name must be on our list *and* the server must mark the tool read-only, so a
        # server update that changes what a tool does can't open a way to write.
        self.tools = [t for t in kb.tools() if t["name"] in READ_TOOLS and (t.get("annotations") or {}).get("readOnlyHint") is True]
        missing = set(READ_TOOLS) - {t["name"] for t in self.tools}
        if missing:
            raise KnowledgeError(f"Anytype doesn't offer these as read-only tools: {', '.join(sorted(missing))}")

    def allows(self, name):
        return any(t["name"] == name for t in self.tools)

    def call(self, name, arguments):
        """(text, is_error). A refused call never reaches the knowledge base."""
        if not self.allows(name):
            return (f'"{name}" is not available. You can only read: {", ".join(READ_TOOLS)}. Nothing was changed. '
                    "If the user asked for a change, tell them you can't make changes yet."), True
        if not isinstance(arguments, dict):
            return f"{name}: the arguments must be a JSON object. Fix them and call again.", True
        return self._kb.call(name, arguments)
