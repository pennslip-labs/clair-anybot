"""`clair service install`: runs the chat service in the background with systemd, from login on."""
import os
import shutil
import subprocess
import sys

UNIT = "clair.service"
KEPT = ("ANYTYPE_API_KEY", "ANYTYPE_API_BASE_URL", "OLLAMA_HOST", "CLAIR_OWNER", "CLAIR_CHAT_SPACE")  # settings `serve` reads
AGENT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class CannotInstall(Exception):
    """The message says why, and what to do."""


def _config(*parts):
    return os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), *parts)


def env_path():
    return _config("clair", "env")


def unit_path():
    return _config("systemd", "user", UNIT)


def _quote(text):
    """One argument of a unit's command, whatever is in it."""
    return '"' + str(text).replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%").replace("$", "$$") + '"'


def unit(options=()):
    command = " ".join(_quote(x) for x in (sys.executable, "-u", "-m", "clair", *options, "serve"))
    folder, env = AGENT.replace("%", "%%"), env_path().replace("%", "%%")
    return f"""# Written by `python3 -m clair service install`. Run that again to change it.
[Unit]
Description=Clair, the Anytype agent (changes nothing in the spaces it reads)
StartLimitIntervalSec=0

[Service]
WorkingDirectory={folder}
EnvironmentFile={env}
ExecStart={command}
# Also covers the first minutes after login, when the bot may not have opened its spaces yet.
Restart=on-failure
RestartSec=30

[Install]
WantedBy=default.target
"""


def _write(path, text, mode):
    """Replace a file in one go, so that the key is never in one that others can read."""
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    new = path + ".new"
    if os.path.lexists(new):
        os.remove(new)
    with open(os.open(new, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode), "w") as f:
        f.write(text)
    os.replace(new, path)


def _other_lines():
    """What the user put in the settings file besides ours."""
    try:
        with open(env_path()) as f:
            return [ln.rstrip("\n") for ln in f if ln.partition("=")[0].strip() not in KEPT]
    except FileNotFoundError:
        return []


def systemctl(*arguments):
    try:
        done = subprocess.run(["systemctl", "--user", *arguments], capture_output=True, text=True)
    except FileNotFoundError:
        raise CannotInstall("this needs systemd, which this computer doesn't have. Start `python3 -m clair serve` another way.")
    if done.returncode:
        raise CannotInstall(f"systemctl --user {' '.join(arguments)} failed: {(done.stderr or done.stdout).strip()}")


def active():
    try:
        return subprocess.run(["systemctl", "--user", "is-active", "--quiet", UNIT]).returncode == 0
    except FileNotFoundError:
        return False


def install(options=()):
    """Save the settings of this shell, the API key included, and start the service."""
    systemctl("--version")  # before anything is written
    values = {k: os.environ[k].strip() for k in KEPT if os.environ.get(k, "").strip()}
    for k, v in values.items():
        if not v.isprintable():
            raise CannotInstall(f"{k} holds characters that can't be saved")
    lines = _other_lines() + ['{}="{}"'.format(k, v.replace("\\", "\\\\").replace('"', '\\"').replace("$", "\\$").replace("`", "\\`"))
                              for k, v in values.items()]
    _write(env_path(), "\n".join(lines) + "\n", 0o600)
    _write(unit_path(), unit(options), 0o644)
    systemctl("daemon-reload")
    systemctl("enable", UNIT)
    systemctl("restart", UNIT)


def remove():
    """Stop the service, and delete it and the saved key. Returns whether there was one."""
    there = os.path.exists(unit_path())
    if there:
        systemctl("disable", "--now", UNIT)
        os.remove(unit_path())
        systemctl("daemon-reload")
    if os.path.exists(env_path()):
        rest = _other_lines()
        if any(ln.strip() for ln in rest):
            _write(env_path(), "\n".join(rest) + "\n", 0o600)
        else:
            os.remove(env_path())
    return there


def bot_in_background():
    """Whether anytype-cli runs as a service too, or None if that can't be told. Without it, nothing answers after a restart."""
    if not shutil.which("anytype"):
        return None
    try:
        done = subprocess.run(["anytype", "service", "status"], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return "not installed" not in done.stdout + done.stderr
