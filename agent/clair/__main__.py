"""Terminal commands.

  python3 -m clair check            can the model and the bot be used?
  python3 -m clair ask "question"   answer one question
"""
import argparse
import json
import os
import sys
import time

from .anytype import AnytypeMCP
from .knowledge import KnowledgeError
from .loop import TIME_LIMIT, answer, describe_call
from .model import ModelError
from .ollama import DEFAULT_MODEL, OllamaModel
from .spaces import AnytypeSpaces


def note(text):
    print(text, file=sys.stderr, flush=True)


def main(argv=None):
    p = argparse.ArgumentParser(prog="clair", description="Answer questions from your Anytype spaces with a local model. Read-only.",
                                epilog="Environment: ANYTYPE_API_KEY (the bot's key, required), ANYTYPE_API_BASE_URL, OLLAMA_HOST.")
    p.add_argument("--model", default=DEFAULT_MODEL, help=f"Ollama model (default {DEFAULT_MODEL})")
    p.add_argument("--think", choices=["on", "off"], default="on", help="the model's thinking mode (default on)")
    p.add_argument("--num-ctx", type=int, default=8192, help="context window in tokens (default 8192, as benchmarked)")
    p.add_argument("--space", action="append", metavar="NAME", help="use only this space and read no others (can be repeated; default: every space)")
    sub = p.add_subparsers(dest="command", required=True)
    sub.add_parser("check", help="check that the model and the bot can be used")
    ask = sub.add_parser("ask", help="answer one question")
    ask.add_argument("question")
    ask.add_argument("--time-limit", type=float, default=TIME_LIMIT, help=f"seconds before giving up (default {TIME_LIMIT})")
    ask.add_argument("--verbose", action="store_true", help="also show the lookups and timings")
    ask.add_argument("--record", metavar="FILE", help="add the prompt, lookups and reply to FILE, one JSON line per question. "
                                                      "It holds content from your spaces")
    a = p.parse_args(argv)

    key = os.environ.get("ANYTYPE_API_KEY", "").strip()
    if not key:
        note("ANYTYPE_API_KEY is not set. Export the bot's key in this shell first.")
        return 2
    model = OllamaModel(a.model, a.think == "on", os.environ.get("OLLAMA_HOST"), a.num_ctx)
    try:
        for warning in model.prepare():
            note("Warning: " + warning)
        with AnytypeMCP(key, os.environ.get("ANYTYPE_API_BASE_URL")) as client:
            start = time.monotonic()
            kb = AnytypeSpaces(client, a.space)
            loaded = time.monotonic() - start
            for warning in kb.warnings:
                note("Warning: " + warning)
            if a.command == "check":
                print(f"Model: {model.name}, thinking {a.think}, Ollama {model.version}")
                print(f"Anytype: {client.url}, read in {loaded:.1f} s. The model is told this:\n\n{kb.overview()}")
                return 0
            turn = answer(model, kb, a.question, time_limit=a.time_limit,
                          on_call=(lambda c: note("  " + describe_call(c))) if a.verbose else None)
    except (ModelError, KnowledgeError) as e:
        note(f"Error: {e}")
        return 1
    if a.verbose:
        note(f"  {turn.seconds} s; model responses took {turn.model_seconds} s")
        if turn.problem:
            note(f"  Problem: {turn.problem}")
    print(turn.reply)
    if a.record:
        with open(a.record, "a", opener=lambda path, flags: os.open(path, flags, 0o600)) as f:
            f.write(json.dumps(turn.record(), ensure_ascii=False) + "\n")
    return 0 if turn.by_model else 1


if __name__ == "__main__":
    sys.exit(main())
