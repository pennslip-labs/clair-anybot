"""One HTTP request to a local service (Ollama or the Anytype bot)."""
import urllib.request

# Both services are local. Skipping any configured proxy keeps notes and the API key on this machine.
_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def send(method, url, body=None, headers=None, timeout=60):
    """(headers, body text). Raises urllib.error.HTTPError, or OSError if there is no answer."""
    req = urllib.request.Request(url, data=body, headers=headers or {}, method=method)
    with _opener.open(req, timeout=timeout) as r:
        return r.headers, r.read().decode(errors="replace")


def is_timeout(error):
    return isinstance(error, TimeoutError) or isinstance(getattr(error, "reason", None), TimeoutError)


def open_stream(url, headers, timeout):
    """An open response to read line by line. `timeout` is the longest silence allowed."""
    return _opener.open(urllib.request.Request(url, headers={**headers, "Accept": "text/event-stream"}), timeout=timeout)
