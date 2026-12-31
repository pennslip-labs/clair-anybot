"""What `clair setup` saves: the home space, its owner and the keyword. Never the API key."""
import json
import os

KEYWORD = "remember"


def default_path():
    return os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "clair", "config.json")


def load(path=None):
    """The saved settings, or {} if there are none. Raises ValueError if the file can't be used."""
    path = path or default_path()
    try:
        with open(path) as f:
            saved = json.load(f)
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as e:
        raise ValueError(f"{path} can't be read ({e}). Run: python3 -m clair setup")
    if not isinstance(saved, dict) or not all(isinstance(v, str) for v in saved.values()):
        raise ValueError(f"{path} isn't a settings file. Run: python3 -m clair setup")
    return saved


def save(settings, path=None):
    path = path or default_path()
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    with open(path + ".new", "w", opener=lambda p, flags: os.open(p, flags, 0o600)) as f:
        json.dump(settings, f, indent=2, ensure_ascii=False)
    os.replace(path + ".new", path)
    return path
