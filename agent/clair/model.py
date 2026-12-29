"""The model interface. Ollama (ollama.py) is the first backend; cloud models plug in here later.

Messages are plain dicts, the same for every backend:
  {"role": "system" | "user", "content": str}
  {"role": "assistant", "content": str, "tool_calls": [ToolCall, ...]}
  {"role": "tool", "tool_name": str, "content": str}
Tools are the MCP shape: {"name", "description", "inputSchema"}.
"""
from dataclasses import dataclass, field
from typing import Any, Protocol


class ModelError(Exception):
    """The model gave no usable response. `kind` tells the loop what it can still try.

    failed       the backend broke on this request (Ollama's HTTP 500): worth asking without tools
    timeout      no response in the time allowed
    unavailable  the backend can't be reached, or refuses the model or its settings
    """

    def __init__(self, message, kind):
        super().__init__(message)
        self.kind = kind


@dataclass
class ToolCall:
    name: str
    arguments: Any  # normally a dict; whatever the model sent if it wasn't valid


@dataclass
class ModelReply:
    text: str = ""  # what the user may see; never contains thinking
    thinking: str = ""  # for debugging only, never shown as the answer
    tool_calls: list[ToolCall] = field(default_factory=list)
    reused: float | None = None  # share of the prompt the backend had already read; None if it doesn't say


class Model(Protocol):
    name: str
    context_tokens: int  # how much the model can read at once

    def prepare(self) -> list[str]:
        """Check that the model can run as configured. Returns warnings, raises ModelError."""

    def preload(self, system: str, tools: list[dict], timeout: float) -> str:
        """Read the instructions ahead of the question and keep them, so that only the question is left to
        read. Returns "" if that worked, else why not. Never raises: the caller uses the short prompt then."""

    def chat(self, messages: list[dict], tools: list[dict] | None, timeout: float) -> ModelReply:
        """One response, or ModelError. Must not take much longer than `timeout` seconds."""
