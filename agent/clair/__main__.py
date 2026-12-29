"""Terminal commands.

  python3 -m clair check            can the model and the bot be used?
  python3 -m clair ask "question"   answer one question
"""
import argparse
import os
import sys

from .anytype import AnytypeMCP
from .knowledge import KnowledgeError, ToolGate
from .loop import TIME_LIMIT, answer, describe_call
from .model import ModelError
from .ollama import DEFAULT_MODEL, OllamaModel


def note(text):
    print(text, file=sys.stderr, flush=True)


def main(argv=None):
    p = argparse.ArgumentParser(prog="clair", description="Answer questions from your Anytype spaces with a local model. Read-only.",
                                epilog="Environment: ANYTYPE_API_KEY (the bot's key, required), ANYTYPE_API_BASE_URL, OLLAMA_HOST.")
    p.add_argument("--model", default=DEFAULT_MODEL, help=f"Ollama model (default {DEFAULT_MODEL})")
    p.add_argument("--think", choices=["on", "off"], default="on", help="the model's thinking mode (default on)")
    p.add_argument("--num-ctx", type=int, default=8192, help="context window in tokens (default 8192, as benchmarked)")
    sub = p.add_subparsers(dest="command", required=True)
    sub.add_parser("check", help="check that the model and the bot can be used")
    ask = sub.add_parser("ask", help="answer one question")
    ask.add_argument("question")
    ask.add_argument("--time-limit", type=float, default=TIME_LIMIT, help=f"seconds before giving up (default {TIME_LIMIT})")
    ask.add_argument("--quiet", action="store_true", help="don't show the lookups")
    a = p.parse_args(argv)

    key = os.environ.get("ANYTYPE_API_KEY", "").strip()
    if not key:
        note("ANYTYPE_API_KEY is not set. Export the bot's key in this shell first.")
        return 2
    model = OllamaModel(a.model, a.think == "on", os.environ.get("OLLAMA_HOST"), a.num_ctx)
    try:
        for warning in model.prepare():
            note("Warning: " + warning)
        with AnytypeMCP(key, os.environ.get("ANYTYPE_API_BASE_URL")) as kb:
            if a.command == "check":
                tools = ToolGate(kb).tools
                print(f"Model: {model.name}, thinking {a.think}, Ollama {model.version}")
                print(f"Anytype: {kb.url}, tools the model gets: {', '.join(t['name'] for t in tools)}")
                return 0
            turn = answer(model, kb, a.question, time_limit=a.time_limit,
                          on_call=None if a.quiet else lambda c: note("  " + describe_call(c)))
    except (ModelError, KnowledgeError) as e:
        note(f"Error: {e}")
        return 1
    if turn.problem:
        note(f"Problem: {turn.problem}")
    print(turn.reply)
    return 0 if turn.by_model else 1


if __name__ == "__main__":
    sys.exit(main())
