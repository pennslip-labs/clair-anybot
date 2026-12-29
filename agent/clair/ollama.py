"""The Ollama backend of the model interface."""
import http.client
import json
import re
import time
import urllib.error

from .web import is_timeout, send
from .model import ModelError, ModelReply, ToolCall

DEFAULT_MODEL = "qwen3.5:4b"
TESTED_VERSION = "0.40.25"  # an Ollama update can break a model's tool calls: rerun the bench, then change this


def base_url(host):
    """The URL to connect to, from OLLAMA_HOST (which may be a listen address without a scheme)."""
    host = (host or "127.0.0.1:11434").strip().rstrip("/")
    if "://" not in host:
        host = "http://" + (host if re.search(r":\d+$", host) else host + ":11434")
    return host.replace("//0.0.0.0", "//127.0.0.1")


def split_thinking(content):
    """(visible text, thinking). Some models write <think>…</think> into the answer itself."""
    head, end, tail = content.rpartition("</think>")
    if end:  # everything up to the last closing tag, whether or not it was opened
        before, _, thinking = head.partition("<think>") if "<think>" in head else ("", "", head)
        content = before + tail
    else:
        thinking = ""
    content, _, unclosed = content.partition("<think>")
    return content.strip(), (thinking + unclosed).strip()


def _tool_call(raw):
    fn = raw.get("function") if isinstance(raw, dict) else None
    fn = fn if isinstance(fn, dict) else {}
    args = fn.get("arguments")
    if isinstance(args, str):
        try:
            args = json.loads(args) if args.strip() else {}
        except json.JSONDecodeError:
            pass  # stays a string, and the tool gate asks the model for a JSON object
    return ToolCall(str(fn.get("name") or ""), {} if args is None else args)


def _wire(message):
    """A message in Ollama's format."""
    if "tool_calls" not in message:
        return message
    calls = [{"function": {"name": c.name, "arguments": c.arguments if isinstance(c.arguments, dict) else {}}}
             for c in message["tool_calls"]]
    return {**message, "tool_calls": calls}


class OllamaModel:
    def __init__(self, name=DEFAULT_MODEL, think=True, host=None, context_tokens=8192, temperature=0.3):
        self.name, self.think, self.url = name, think, base_url(host)
        self.context_tokens, self.temperature = context_tokens, temperature
        self.version = None  # filled by prepare()
        self._has_thinking = self._accepts_think_on = think

    def prepare(self):
        self.version = self._request("GET", "/api/version", timeout=10).get("version")
        info = self._request("POST", "/api/show", {"model": self.name}, timeout=30)
        thinking = info.get("thinking") if isinstance(info.get("thinking"), dict) else {}
        values = thinking.get("values")
        self._has_thinking = "thinking" in (info.get("capabilities") or [])
        if isinstance(values, list):
            accepted = values
        else:  # older Ollama versions don't list the values
            accepted = [True, False] if self._has_thinking else [False]
        self._accepts_think_on = True in accepted
        if self._has_thinking and self.think not in accepted or self.think and not self._accepts_think_on:
            raise ModelError(f"{self.name} doesn't accept thinking {'on' if self.think else 'off'} "
                             f"on Ollama {self.version} (accepted values: {accepted})", "unavailable")
        if self.version != TESTED_VERSION:
            return [f"Ollama is {self.version}, but {self.name} was tested on {TESTED_VERSION}. "
                    "Rerun the clair-ollama-bench shortlist before relying on it."]
        return []

    def chat(self, messages, tools, timeout):
        start = time.monotonic()
        try:
            return self._chat(messages, tools, self.think, 0, timeout)
        except ModelError as e:
            if e.kind != "failed" or not self._accepts_think_on:
                raise
        # An HTTP 500 is usually Ollama failing to parse the tool call the model wrote. Try once more,
        # with thinking on (which fixes it for qwen3.5:9b) and a new seed so the output differs.
        remaining = timeout - (time.monotonic() - start)
        if remaining <= 0:
            raise ModelError(f"{self.name} ran out of time after an Ollama error", "timeout")
        return self._chat(messages, tools, True, 1, remaining)

    def _chat(self, messages, tools, think, seed, timeout):
        body = {"model": self.name, "messages": [_wire(m) for m in messages], "stream": False, "keep_alive": "10m",
                "options": {"temperature": self.temperature, "seed": 42 + seed, "num_ctx": self.context_tokens}}
        if self._has_thinking:
            body["think"] = think
        if tools:
            body["tools"] = [{"type": "function", "function": {
                "name": t["name"], "description": t.get("description", ""), "parameters": t["inputSchema"]}} for t in tools]
        message = self._request("POST", "/api/chat", body, timeout).get("message")
        message = message if isinstance(message, dict) else {}
        text, inline = split_thinking(message.get("content") or "")
        thinking = "\n".join(t for t in ((message.get("thinking") or "").strip(), inline) if t)
        return ModelReply(text, thinking, [_tool_call(c) for c in message.get("tool_calls") or []])

    def _request(self, method, path, body=None, timeout=60):
        data = json.dumps(body).encode() if body is not None else None
        try:
            _, raw = send(method, self.url + path, data, {"Content-Type": "application/json"}, timeout)
        except urllib.error.HTTPError as e:
            detail = e.read().decode(errors="replace")[:300]
            if e.code == 404 and body:
                raise ModelError(f"{self.name} isn't installed in Ollama. Run: ollama pull {self.name}", "unavailable")
            raise ModelError(f"Ollama answered HTTP {e.code}: {detail}", "failed" if e.code >= 500 else "unavailable")
        except (OSError, http.client.HTTPException) as e:
            if is_timeout(e):
                raise ModelError(f"{self.name} didn't respond within {timeout:.0f} s", "timeout")
            raise ModelError(f"can't reach Ollama at {self.url} ({e}). Is it running?", "unavailable")
        try:
            result = json.loads(raw)
        except json.JSONDecodeError:
            result = None
        if not isinstance(result, dict):
            raise ModelError("Ollama sent a response that isn't a JSON object", "failed")
        return result
