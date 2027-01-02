"""Terminal commands.

  python3 -m clair setup            choose the home space, where memories are kept
  python3 -m clair check            can the model and the bot be used?
  python3 -m clair ask "question"   answer one question
  python3 -m clair serve            answer the owner in the home space, or their Direct Channel with the bot
  python3 -m clair service install  do that in the background, from login on
"""
import argparse
import json
import os
import signal
import sys
import time

from . import background, settings
from .anytype import AnytypeMCP
from .chat import DirectChannel
from .knowledge import KnowledgeError, ToolGate
from .loop import TIME_LIMIT, answer, describe_call, describe_memories
from .memory import Desk, HomeSpace, load
from .model import ModelError
from .ollama import DEFAULT_MODEL, OllamaModel
from .progress import Progress
from .prompt import instruct
from .rest import ChatError, Rest
from .service import Checkpoint, Service, default_path, keep_trying
from .spaces import AnytypeSpaces


progress = Progress()
DEFAULTS = {"model": DEFAULT_MODEL, "think": "on", "num-ctx": 8192, "prompt": "auto"}


def note(text):
    progress.clear()
    print(text, file=sys.stderr, flush=True)


def save_record(path, turn):
    """Add everything about the turn to a file only the user can read."""
    with open(path, "a", opener=lambda p, flags: os.open(p, flags, 0o600)) as f:
        f.write(json.dumps(turn.record(), ensure_ascii=False) + "\n")


def stop(*_):
    raise KeyboardInterrupt


def spaces_of(client, a, home, skip=(), on_space=lambda number, total, name: None):
    """The knowledge base, with the memories of the home space (if there is one) applied. The home space itself isn't searched."""
    if home is None:
        return AnytypeSpaces(client, a.space, skip, on_space=on_space)
    home.check()  # someone may have joined since
    return AnytypeSpaces(client, a.space, {*skip, home.space_id}, load(client, home.space_id), on_space)


def setup(a, key, saved, ask=input):
    """Choose the home space from those that can be it, and make its Memory type."""
    base_url, owner = os.environ.get("ANYTYPE_API_BASE_URL"), os.environ.get("CLAIR_OWNER", "").strip()
    rest = Rest(key, base_url)
    can, cannot = [], []
    progress.step("Reading the bot's spaces and their members")
    for space in rest.rows("/v2/spaces"):
        members, _, other = rest.pair(space["id"])
        fits = other and other.get("role") == "owner" and other.get("identity") and owner in ("", other["identity"])
        (can if fits else cannot).append((space, members, other))
    progress.done()
    if not can:
        note("No space can be the home space yet. In Anytype, make a new space, add only the bot to it as Editor, and run this again.")
        return 1
    wanted = a.home
    if wanted is None:
        print("The home space is where Clair keeps memories. You must own it, with only you and the bot in it.\n"
              "Choose one made for this: Clair won't search it when answering.\n")
        for n, (space, _, other) in enumerate(can, 1):
            now = "  <- in use now" if space["id"] == saved.get("home_space") else ""
            print(f"  {n}. {space.get('name') or '(no name)'} (owner: {other.get('name')}){now}")
        for space, members, _ in cannot:
            print(f"  -  {space.get('name') or '(no name)'}: can't be used ({len(members)} member{'' if len(members) == 1 else 's'}, or you don't own it)")
        try:
            number = ask("\nNumber of the home space (Enter to stop): ").strip()
        except EOFError:
            number = ""
        if not number.isdigit() or not 1 <= int(number) <= len(can):
            note("Nothing was changed.")
            return 1
        wanted = can[int(number) - 1][0]["id"]
    chosen = rest.space(wanted)["id"]
    other = next((o for s, _, o in can if s["id"] == chosen), None)
    if other is None:
        note(f'Error: "{wanted}" can\'t be the home space: you must own it, and only you and the bot may be in it.')
        return 1
    home = HomeSpace(key, other["identity"], chosen, base_url)
    made = home.ensure_type()
    # Not a channel between two people: the bot's chat with the owner isn't searched, so no memory applies to it.
    home.offer_spaces([s.get("name") for s, members, _ in can + cannot if s["id"] != home.space_id and any(m.get("role") == "owner" for m in members)])
    path = settings.save({**saved, "home_space": home.space_id, "owner": other["identity"],
                          "keyword": (a.keyword or saved.get("keyword") or settings.KEYWORD).strip()})
    print(f'Home space: "{home.name}", owner {other.get("name")}. ' + ("Created the Memory type there." if made else "It already has the Memory type."))
    print(f"Saved in {path}. If the chat service is running, restart it.")
    return 0


def serve(a, key, model, saved):
    """Answer the owner's messages until stopped."""
    base_url = os.environ.get("ANYTYPE_API_BASE_URL")
    owner = os.environ.get("CLAIR_OWNER", "").strip() or saved.get("owner", "")
    home_wanted = saved.get("home_space")
    chat_space = home_wanted if a.chat_space is None else a.chat_space  # "" is the Direct Channel
    checkpoint = Checkpoint(a.state or default_path())
    desk = Desk(saved.get("keyword") or settings.KEYWORD, note, checkpoint)  # keeps a draft that waits for a yes when the connection is cut
    service = None

    def connect():
        nonlocal service
        chat = DirectChannel(key, owner, base_url, chat_space)
        home = HomeSpace(key, owner, home_wanted, base_url) if home_wanted else None
        try:
            for warning in model.prepare():
                note("Warning: " + warning)
        except ModelError as e:  # Ollama may start later than this service
            raise ChatError(str(e))

        def with_kb(use):
            # Read again each time, so new types, options and memories are known. It takes well under a second.
            with AnytypeMCP(key, base_url) as client:
                kb = spaces_of(client, a, home, (chat.space_id,))
                for memory, why in kb.unused:
                    note(f"Warning: a memory isn't in use ({why})")
                return use(kb)

        def with_spaces(use):
            return with_kb(lambda kb: use(kb, instruct(model, kb, ToolGate(kb).tools, a.prompt)))

        desk.connect(home, with_kb, model)

        def respond(question):
            try:
                def ask(kb, ready):
                    turn = answer(model, kb, question, time_limit=a.time_limit, instructions=ready)
                    return turn, kb.cite(turn.reply)
                turn, reply = with_spaces(ask)
            except KnowledgeError as e:
                note(f"Error: {e}")
                return "I can't read your spaces right now, so I couldn't look this up. Nothing in Anytype was changed."
            if turn.memories:
                note(describe_memories(turn))
            if turn.problem:
                note(f"Problem: {turn.problem}")
            if a.record:
                save_record(a.record, turn)
            waiting = desk.reminder()
            return f"{reply}\n\n{waiting + chr(10) * 2 if waiting else ''}\\[{turn.prompting}\\]"  # escaped: the chat reads Markdown

        def prepare():
            try:
                note(f"Ready. Instructions: {with_spaces(lambda kb, ready: ready.method)}")
            except KnowledgeError as e:
                note(f"Error: {e}")

        if service is None:
            kept = f'in "{home.name}"' if home else "off (run setup)"
            note(f'Answering in "{chat.space_name}". Memories: {kept}. Stop with Ctrl+C.')
            service = Service(chat, checkpoint, respond, prepare, note, desk.handle)
        else:  # keeps answers that couldn't be posted
            service.reconnect(chat, respond, prepare)
        service.follow()

    before = signal.signal(signal.SIGTERM, stop)  # what systemctl stop sends
    try:
        keep_trying(connect, note)
    except KeyboardInterrupt:
        note("Stopped.")
        return 0
    finally:
        signal.signal(signal.SIGTERM, before)
        checkpoint.close()


def service(a, saved):
    """Install or remove the background service."""
    if a.action == "remove":
        print("Stopped and removed the background service, and deleted the saved key." if background.remove() else "There was no background service.")
        return 0
    if not saved.get("home_space") and not os.environ.get("CLAIR_OWNER", "").strip():
        note("Choose the home space first: python3 -m clair setup")
        return 1
    if not background.active():
        try:
            Checkpoint(default_path()).close()
        except ChatError:
            note("The chat service is already running in a terminal. Stop it there with Ctrl+C, then run this again.")
            return 1
    options = [x for name in a.space or [] for x in ("--space", name)]
    for name, value in (("model", a.model), ("think", a.think), ("num-ctx", a.num_ctx), ("prompt", a.prompt)):
        options += [f"--{name}", str(value)] if value != DEFAULTS[name] else []
    background.install(options)
    print(f"Clair now runs in the background, and starts when you log in. The API key is saved in {background.env_path()}, which only you can read.\n"
          "See what it does: journalctl --user -u clair -f\nStop and remove it: python3 -m clair service remove")
    if background.bot_in_background() is False:
        note("Warning: the bot itself (anytype-cli) doesn't start by itself yet, so nothing is answered after a restart. "
             "Stop `anytype serve`, then run: anytype service install && anytype service start")
    return 0


def main(argv=None):
    """Run a command. Returns its exit code: 130 if it was stopped with Ctrl+C."""
    progress.keep = False
    try:
        return run(argv)
    except (KeyboardInterrupt, RuntimeError) as e:
        # Ctrl+C at a bad moment inside Python's own locks comes out as a RuntimeError.
        if not isinstance(e, KeyboardInterrupt) and not isinstance(e.__context__, KeyboardInterrupt):
            raise
        during, progress.keep = progress.text, False
        progress.done()
        note(f"Stopped during this step: {during}." if during else "Stopped.")
        return 130
    finally:
        progress.done()


def run(argv):
    p = argparse.ArgumentParser(prog="clair", description="Answer questions from your Anytype spaces with a local model. It changes nothing in them, "
                                                                 "and keeps memories in a home space you choose.",
                                epilog="Environment: ANYTYPE_API_KEY (the bot's key, required), ANYTYPE_API_BASE_URL, OLLAMA_HOST, "
                                       "CLAIR_OWNER (your Anytype identity, for serve; run it without to see who it can be).")
    p.add_argument("--model", default=DEFAULT_MODEL, help=f"Ollama model (default {DEFAULT_MODEL})")
    p.add_argument("--think", choices=["on", "off"], default=DEFAULTS["think"], help="the model's thinking mode (default on)")
    p.add_argument("--num-ctx", type=int, default=DEFAULTS["num-ctx"], help="context window in tokens (default 8192, as benchmarked)")
    p.add_argument("--space", action="append", metavar="NAME", help="use only this space and read no others (can be repeated; default: every space)")
    p.add_argument("--prompt", choices=["auto", "short"], default=DEFAULTS["prompt"],
                   help="auto: read the full instructions ahead and keep the model in memory, or use short ones if that isn't possible. "
                        "short: always short, and free the memory sooner (default auto)")
    sub = p.add_subparsers(dest="command", required=True)
    sub.add_parser("check", help="check that the model and the bot can be used")
    choose = sub.add_parser("setup", help="choose the home space, where memories are kept, from a list")
    choose.add_argument("--home", metavar="NAME", help="the space's name or id, instead of choosing from the list")
    choose.add_argument("--keyword", help=f'the word that starts a memory in the chat (default "{settings.KEYWORD}")')
    ask = sub.add_parser("ask", help="answer one question")
    ask.add_argument("question")
    ask.add_argument("--time-limit", type=float, default=TIME_LIMIT, help=f"seconds before giving up (default {TIME_LIMIT})")
    ask.add_argument("--verbose", action="store_true", help="also show the lookups and timings")
    ask.add_argument("--record", metavar="FILE", help="add the prompt, lookups and reply to FILE, one JSON line per question. "
                                                      "It holds content from your spaces")
    chat = sub.add_parser("serve", help="answer the owner's messages in their Direct Channel with the bot")
    chat.add_argument("--time-limit", type=float, default=TIME_LIMIT, help=f"seconds per question (default {TIME_LIMIT})")
    chat.add_argument("--record", metavar="FILE", help="as for ask")
    chat.add_argument("--chat-space", metavar="NAME", default=os.environ.get("CLAIR_CHAT_SPACE", "").strip() or None,
                     help='answer in this space\'s chat. Only you and the bot may be in it. "" is the Direct Channel '
                          "(default: CLAIR_CHAT_SPACE, else the home space, else the Direct Channel)")
    chat.add_argument("--state", metavar="FILE", help=f"where to remember what was answered (default {default_path()})")
    unit = sub.add_parser("service", help="run the chat service in the background, from login on (needs systemd)")
    unit.add_argument("action", choices=["install", "remove"], help="install: save this shell's ANYTYPE_API_KEY and settings in a file only you can "
                                                                    "read, and start it. Options before `service`, such as --model, are kept")
    a = p.parse_args(argv)

    if a.command == "service" and a.action == "remove":  # needs no key
        try:
            return service(a, {})
        except background.CannotInstall as e:
            note(f"Error: {e}")
            return 1
    key = os.environ.get("ANYTYPE_API_KEY", "").strip()
    if not key:
        note("ANYTYPE_API_KEY is not set. Export the bot's key in this shell first.")
        return 2
    try:
        saved = settings.load()
    except ValueError as e:
        note(f"Error: {e}")
        return 1
    if a.command == "service":
        try:
            return service(a, saved)
        except (background.CannotInstall, OSError) as e:
            note(f"Error: {e}")
            return 1
    if a.command == "setup":
        try:
            return setup(a, key, saved)
        except ChatError as e:
            note(f"Error: {e}")
            return 1
    progress.keep = a.command == "check"
    model = OllamaModel(a.model, a.think == "on", os.environ.get("OLLAMA_HOST"), a.num_ctx)
    if a.command == "serve":
        try:
            return serve(a, key, model, saved)
        except ChatError as e:
            note(f"Error: {e}")
            return 1
    try:
        progress.step("Checking Ollama")
        warnings = model.prepare()
        progress.done()
        for warning in warnings:
            note("Warning: " + warning)
        if a.command == "check":  # each result as soon as it is known
            print(f"Model: {model.name}, thinking {a.think}, Ollama {model.version}", flush=True)
        progress.step("Connecting to Anytype")
        base_url = os.environ.get("ANYTYPE_API_BASE_URL")
        home = HomeSpace(key, saved.get("owner", ""), saved["home_space"], base_url) if saved.get("home_space") else None
        with AnytypeMCP(key, base_url) as client:
            start = time.monotonic()
            kb = spaces_of(client, a, home, on_space=lambda n, total, name: progress.step(f"Reading space {n} of {total}, {name}"))
            loaded = time.monotonic() - start
            progress.done()
            if a.command == "check":
                print(f"Anytype: {client.url}, read in {loaded:.1f} s", flush=True)
            for warning in kb.warnings:
                note("Warning: " + warning)
            for memory, why in kb.unused:
                note(f'Warning: the memory "{memory.describe()}" isn\'t in use ({why})')
            start = time.monotonic()
            progress.step(f"Loading {model.name} and reading the instructions. This can take minutes the first time")
            ready = instruct(model, kb, ToolGate(kb).tools, a.prompt)
            progress.done()
            took = f"{time.monotonic() - start:.1f} s"
            if a.command == "check":
                print(f"Instructions: [{ready.method}] {ready.reason or 'in ' + took}")
                print(f"The model is told this:\n\n{ready.system}")
                return 0
            if a.verbose:
                note(f"  instructions: {ready.method}, {took}" + (f" ({ready.reason})" if ready.reason else ""))
            progress.step("Looking things up")
            turn = answer(model, kb, a.question, time_limit=a.time_limit, instructions=ready,
                          on_call=(lambda c: note("  " + describe_call(c))) if a.verbose else None)
            progress.done()
    except (ModelError, KnowledgeError, ChatError) as e:
        progress.done()
        note(f"Error: {e}")
        return 1
    if a.verbose:
        for m in turn.memories:
            note(f"  memory, {m['strength']:.0%} match{'' if m['given'] else ', no room'}: {m['memory']} (trigger: {m['trigger']})")
        note(f"  {turn.seconds} s; model responses took {turn.model_seconds} s")
        if turn.problem:
            note(f"  Problem: {turn.problem}")
    print(kb.cite(turn.reply, links=False), flush=True)
    note(f"[{turn.prompting}]")
    if a.record:
        save_record(a.record, turn)
    return 0 if turn.by_model else 1


if __name__ == "__main__":
    sys.exit(main())
