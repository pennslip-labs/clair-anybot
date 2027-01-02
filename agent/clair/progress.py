"""Says in the terminal what a command is doing, so that a slow step doesn't look like a hang."""
import shutil
import sys
import threading
import time

STILL = 30  # seconds between signs of life when the output isn't a terminal


class Progress:
    """One step at a time, on stderr. On a terminal the line counts the seconds. keep: leave a line behind for
    each step, also when the output isn't a terminal; without it nothing stays, and only a terminal shows it."""

    def __init__(self):
        self.keep, self.text = False, ""  # text: the step being worked on, "" between steps
        self._began = self._told = 0
        self._shown = False  # a line without its end is on the terminal
        self._lock, self._ticker = threading.RLock(), None

    def step(self, text):
        """Start a step, which ends the one before it."""
        with self._lock:
            self.done()
            if self._ticker is None:
                self._ticker = threading.Thread(target=self._tick, daemon=True)
                self._ticker.start()
            self.text, self._began = text, time.monotonic()
            self._told = self._began
            if sys.stderr.isatty():
                self._draw()
            elif self.keep:
                print(text + "…", file=sys.stderr, flush=True)

    def done(self):
        """End the current step, if there is one."""
        with self._lock:
            text, self.text = self.text, ""
            self.clear()
            if text and self.keep and sys.stderr.isatty():
                print(f"{text}: {time.monotonic() - self._began:.1f} s", file=sys.stderr, flush=True)

    def clear(self):
        """Make room for another line. The step's own line comes back by itself."""
        with self._lock:
            if self._shown:
                print("\r\x1b[K", end="", file=sys.stderr, flush=True)
                self._shown = False

    def _draw(self):
        line = f"{self.text}… {time.monotonic() - self._began:.0f} s"
        print("\r" + line[:shutil.get_terminal_size().columns - 1] + "\x1b[K", end="", file=sys.stderr, flush=True)
        self._shown = True

    def _tick(self):
        while True:
            time.sleep(1)
            with self._lock:
                if not self.text:
                    continue
                if sys.stderr.isatty():
                    self._draw()
                elif self.keep and time.monotonic() - self._told >= STILL:
                    self._told = time.monotonic()
                    print(f"  still working ({self._told - self._began:.0f} s)", file=sys.stderr, flush=True)
