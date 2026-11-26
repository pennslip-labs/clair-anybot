"""Tiny Anytype REST client shared by the plugin's scripts (standard library only).

Connection settings come from the environment, never from arguments, and the key is never printed:
  ANYTYPE_API_KEY (or CLAUDE_PLUGIN_OPTION_API_KEY)   API key
  ANYTYPE_API_BASE_URL                                default http://127.0.0.1:31009
  ANYTYPE_API_VERSION                                 default 2025-11-08
  ANYTYPE_WRITE_SPACE_ID                              the only space direct writes may target
The plugin's SessionStart hook copies the plugin settings into these variables for Bash commands.
"""
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

DEFAULT_BASE = "http://127.0.0.1:31009"
DEFAULT_VERSION = "2025-11-08"


def die(msg, code=2):
    print(msg, file=sys.stderr)
    sys.exit(code)


def parse(raw):
    try:
        return json.loads(raw.decode() or "null")
    except ValueError:
        return {"raw": raw.decode(errors="replace")[:2000]}


def msg_of(js):
    if isinstance(js, dict):
        for k in ("message", "error", "raw"):
            if js.get(k):
                return str(js[k])[:300]
    return json.dumps(js)[:300]


def deep_get(js, names):
    """First truthy value for any key in `names` at the top level or one wrapper level down."""
    if not isinstance(js, dict):
        return None
    for n in names:
        if js.get(n):
            return js[n]
    for v in js.values():
        if isinstance(v, dict):
            for n in names:
                if v.get(n):
                    return v[n]
    return None


class Api:
    def __init__(self):
        self.key = os.environ.get("ANYTYPE_API_KEY") or os.environ.get("CLAUDE_PLUGIN_OPTION_API_KEY")
        self.base = (os.environ.get("ANYTYPE_API_BASE_URL") or os.environ.get("CLAUDE_PLUGIN_OPTION_API_BASE_URL") or DEFAULT_BASE).rstrip("/")
        self.version = os.environ.get("ANYTYPE_API_VERSION") or DEFAULT_VERSION
        self.write_space = os.environ.get("ANYTYPE_WRITE_SPACE_ID") or os.environ.get("CLAUDE_PLUGIN_OPTION_WRITE_SPACE_ID") or ""
        if not self.key:
            die("No Anytype API key in the environment. Either set the plugin's 'Anytype API key' setting and restart the session "
                "(a SessionStart hook passes it on), or export ANYTYPE_API_KEY in your shell. Never paste the key into chat.")

    def call(self, method, path, body=None, params=None, retries=3):
        url = self.base + path + (("?" + urllib.parse.urlencode(params)) if params else "")
        data = None if body is None else json.dumps(body).encode()
        for attempt in range(retries + 1):
            req = urllib.request.Request(url, data=data, method=method)
            req.add_header("Authorization", "Bearer " + self.key)
            req.add_header("Anytype-Version", self.version)
            req.add_header("Accept", "application/json")
            if data is not None:
                req.add_header("Content-Type", "application/json")
            try:
                with urllib.request.urlopen(req, timeout=30) as r:
                    return r.status, parse(r.read())
            except urllib.error.HTTPError as e:
                payload = parse(e.read())
                if e.code == 429 and attempt < retries:
                    time.sleep(2 * (attempt + 1))
                    continue
                return e.code, payload
            except (urllib.error.URLError, OSError) as e:
                return 0, {"error": f"connection failed: {e}"}
        return 0, {"error": "gave up"}

    def paged(self, method, path, body=None, limit=100):
        out, offset = [], 0
        while True:
            st, js = self.call(method, path, body, {"limit": limit, "offset": offset})
            if st != 200 or not isinstance(js, dict):
                return st, out, js
            items = js.get("data") or []
            out += items
            if not items or not (js.get("pagination") or {}).get("has_more"):
                return st, out, js
            offset += len(items)

    def spaces(self):
        st, items, js = self.paged("GET", "/v1/spaces")
        return st, items, js
