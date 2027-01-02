"""The chat service: answers the owner's messages, oldest first, each one once.

The stream only says that something arrived. What is still to be answered always comes from
the chats themselves and the checkpoint, so a dropped connection or a restart loses nothing.
"""
import heapq
import os
import sqlite3
import threading
import time
import traceback

from .chat import ChatError

MAX_ATTEMPTS = 2  # for a message that keeps ending the service
STATUS_EVERY = 2  # seconds, as Anytype advises; its apps hide a status line that isn't renewed for 10
MARK_AFTER = 1  # seconds; quicker answers need no mark on the message
GAVE_UP = "Something went wrong each time I tried to answer this, so I stopped trying. Nothing in Anytype was changed. Please ask in another way."
FAILED = "Something went wrong while I worked on this message, and it is a fault in me, not in what you wrote. The details are in my log."
NO_TEXT = "I can only read text messages for now."


def default_path():
    return os.path.join(os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state"), "clair", "chat.db")


class Checkpoint:
    """What has been handled. Holds message ids only, no text. Only one service can have it open."""

    def __init__(self, path):
        if path != ":memory:":
            os.makedirs(os.path.dirname(os.path.abspath(path)), mode=0o700, exist_ok=True)
        self._db = sqlite3.connect(path, timeout=1, isolation_level=None)
        try:
            self._db.execute("PRAGMA locking_mode=EXCLUSIVE")
            self._db.execute("CREATE TABLE IF NOT EXISTS seen (space TEXT PRIMARY KEY, state TEXT)")
            self._db.execute("CREATE TABLE IF NOT EXISTS message (id TEXT PRIMARY KEY, attempts INTEGER, done INTEGER)")
            self._db.execute("INSERT OR IGNORE INTO seen VALUES ('', '')")  # a write takes the lock
            self._db.execute("UPDATE seen SET state = '' WHERE space = ''")
        except sqlite3.OperationalError as e:
            self._db.close()
            raise ChatError(f"{path} can't be used ({e}). Is the chat service already running?", fatal=True)

    def state(self, space):
        """The newest state handled in a chat, or None the first time. The column is called space because that is what
        it held until there were several chats. Those rows are still used, see Service._read."""
        row = self._db.execute("SELECT state FROM seen WHERE space = ?", (space,)).fetchone()
        return row and row[0]

    def save(self, space, state):
        self._db.execute("INSERT OR REPLACE INTO seen VALUES (?, ?)", (space, state))

    def is_done(self, message_id):
        return self._db.execute("SELECT 1 FROM message WHERE id = ? AND done", (message_id,)).fetchone() is not None

    def begin(self, message_id):
        """Count an attempt. Returns how many there were before."""
        before = (self._db.execute("SELECT attempts FROM message WHERE id = ?", (message_id,)).fetchone() or (0,))[0]
        self._db.execute("INSERT OR REPLACE INTO message VALUES (?, ?, 0)", (message_id, before + 1))
        return before

    def stopped(self, message_id):
        """The attempt was cut short because the service was told to stop, so it doesn't count."""
        self._db.execute("UPDATE message SET attempts = attempts - 1 WHERE id = ? AND attempts > 0", (message_id,))

    def done(self, message_id):
        self._db.execute("INSERT OR REPLACE INTO message VALUES (?, 0, 1)", (message_id,))

    def close(self):
        self._db.close()


class Service:
    def __init__(self, chat, checkpoint, respond, idle=lambda: None, log=lambda text: None, command=lambda message, round: None):
        """respond(question) -> the text to post. idle() runs at the start and after answering: time to prepare.
        command(message, round) -> the text to post if the code handles this message itself, else None.
        round goes up each time the chats are read, so messages with the same one were all sent before any of their replies."""
        self._chat, self._checkpoint, self._respond, self._idle, self._log = chat, checkpoint, respond, idle, log
        self._command, self._round = command, 0
        self._unsent = {}  # message id -> answer that couldn't be posted yet
        self._settled = 0  # when the bot last had everything that changed elsewhere (Unix time)
        self._marked = set()  # ids of messages shown as being worked on

    def reconnect(self, chat, respond, idle):
        self._chat, self._respond, self._idle = chat, respond, idle

    def follow(self):
        """Work until the connection is cut."""
        ready = False
        for _ in self._chat.changes():
            if self.catch_up() or not ready:
                self._idle()
                ready = True

    def catch_up(self):
        """Answer everything that is waiting, in all chats. Returns how many were answered."""
        count, failed = 0, {}  # chat -> its error: one chat that can't be used must not hold up the others
        while True:
            newest, queues = {}, []
            for chat in self._chat.chats():
                if chat in failed:
                    continue
                try:
                    newest[chat], new = self._read(chat)
                except ChatError as e:
                    self._only_this_chat(e)
                    failed[chat] = e
                    continue
                queues.append(new)
            self._round += 1
            # One queue, oldest first. Each chat keeps its own order.
            waiting = [m for m in heapq.merge(*queues, key=lambda m: m.sent) if self._waits(m)]
            if any(m.late > self._settled for m in waiting):
                self._settle(waiting[0], max(m.late for m in waiting))
                continue  # older messages may have come in, and they go first
            for m in waiting:
                if m.chat in failed:
                    continue
                try:
                    self._answer(m)
                    count += 1
                except ChatError as e:
                    self._only_this_chat(e)
                    failed[m.chat] = e
            # Up to what was read above: a message that came in meanwhile is newer and gets its turn.
            for chat, state in newest.items():
                if chat not in failed:
                    self._checkpoint.save(chat, state)
            if not any(queues):
                break
        if failed:
            raise next(iter(failed.values()))  # tried again after a pause
        return count

    @staticmethod
    def _only_this_chat(error):
        """Raise the error again if it is about more than one chat: no connection, or not allowed to go on."""
        if error.fatal or error.code is None:
            raise error

    def _waits(self, message):
        return self._chat.from_owner(message) and not self._checkpoint.is_done(message.id)

    def _read(self, chat):
        """(the newest state in this chat, its messages since the checkpoint that have no reply yet)."""
        seen = self._checkpoint.state(chat)
        if seen is None:  # until 2027-01 there was one checkpoint per space. What came before it isn't answered, in any chat
            seen = self._checkpoint.state(self._chat.space_id)
        messages = self._chat.messages(chat, seen or "")
        if seen is None:  # the first time: only whatever came after the bot's last message
            last = max((m.order for m in messages if self._chat.from_bot(m)), default="")
            for m in messages:
                if m.order <= last:
                    self._checkpoint.done(m.id)
            # Noted now: if the connection is cut between two answers, the first one must not hide the second question.
            self._checkpoint.save(chat, "")
        answered = {m.reply_to for m in messages if self._chat.from_bot(m)}
        return max([m.state for m in messages] + [seen or ""]), [m for m in messages if m.state > (seen or "") and m.id not in answered]

    def _settle(self, first, late):
        """A message that arrived long after it was sent means that the computer was off or offline. What else changed
        meanwhile may still be on its way, and an answer now could be out of date."""
        self._log("a message arrived late, so waiting until Anytype has synced")
        began = time.monotonic()
        try:
            with _Status(self._chat, first.chat, "Catching up after being away…", lambda: self._mark(first)):
                synced = self._chat.settle()
        except KeyboardInterrupt:
            if first.id in self._marked:
                self._chat.mark(first, False)
            raise
        self._settled = max(time.time(), late)  # late: in case the clock was set back
        self._log(f"{'synced' if synced else 'still changing, so going on'} after {time.monotonic() - began:.0f} s")

    def _answer(self, message):
        try:
            self._answer_once(message)
        except KeyboardInterrupt:  # told to stop: that isn't the message's fault, and it is answered at the next start
            self._checkpoint.stopped(message.id)
            if message.id in self._marked:
                self._chat.mark(message, False)
            raise

    def _answer_once(self, message):
        began, text, attempts = time.monotonic(), self._unsent.get(message.id), 0
        if text is not None:
            pass  # answered already, only the posting failed
        elif (attempts := self._checkpoint.begin(message.id)) >= MAX_ATTEMPTS:
            text = GAVE_UP
        elif not message.text.strip():
            text = NO_TEXT
        else:
            self._log("got a message, working on it")
            with _Status(self._chat, message.chat, "Looking things up…", lambda: self._mark(message)):
                try:
                    text = self._command(message, self._round)
                    if text is None:
                        text = self._respond(message.text)
                except ChatError:  # the connection, or the space isn't private any more
                    raise
                except Exception:  # one message must not stop the service
                    self._log("Error:\n" + traceback.format_exc())
                    text = FAILED
        self._unsent[message.id] = text
        self._chat.reply(message, text)
        if message.id in self._marked or attempts:  # an earlier attempt that crashed can have left its mark
            self._chat.mark(message, False)
            self._marked.discard(message.id)
        del self._unsent[message.id]
        self._checkpoint.done(message.id)
        self._log(f"answered a message in {time.monotonic() - began:.0f} s")

    def _mark(self, message):
        if message.id in self._marked:
            return
        self._marked.add(message.id)
        self._chat.mark(message, True)


class _Status:
    """Keeps the status line up while the model works, and calls mark() once if that takes a while."""

    def __init__(self, chat, where, text, mark):
        self._chat, self._where, self._text, self._mark, self._stop = chat, where, text, mark, threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)

    def _run(self):
        self._chat.status(self._where, self._text)
        if self._stop.wait(MARK_AFTER):
            return
        self._mark()
        while not self._stop.is_set():
            self._chat.status(self._where, self._text)
            self._stop.wait(STATUS_EVERY)

    def __enter__(self):
        self._thread.start()

    def __exit__(self, *exc):
        self._stop.set()
        self._thread.join()


def keep_trying(action, log, wait=time.sleep, longest=60):
    """Run action() until it stops with a fatal error. A service must survive the bot restarting."""
    delay = 1
    while True:
        began = time.monotonic()
        try:
            action()
        except ChatError as e:
            if e.fatal:
                raise
            log(f"{e} Trying again.")
        if time.monotonic() - began > longest:
            delay = 1  # it had been working
        wait(delay)
        delay = min(delay * 2, longest)
