import json, os, sys, urllib.request
KEY = open(os.path.expanduser("~/Documents/bot_api_key.txt")).read().strip()
class MCP:
    def __init__(s, tier):
        s.url = f"http://127.0.0.1:31012/mcp/{tier}"; s.sid = None; s.n = 0
        r = s.rpc("initialize", {"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"probe","version":"0"}})
        s.rpc("notifications/initialized", None, notify=True)
    def rpc(s, method, params, notify=False):
        body = {"jsonrpc":"2.0","method":method}
        if params is not None: body["params"] = params
        if not notify: s.n += 1; body["id"] = s.n
        h = {"Authorization":"Bearer "+KEY,"Content-Type":"application/json","Accept":"application/json, text/event-stream"}
        if s.sid: h["Mcp-Session-Id"] = s.sid
        req = urllib.request.Request(s.url, json.dumps(body).encode(), h)
        with urllib.request.urlopen(req, timeout=60) as r:
            s.sid = r.headers.get("Mcp-Session-Id") or s.sid
            raw = r.read().decode()
        if notify or not raw.strip(): return None
        if not raw.lstrip().startswith("{"): raw = [l[5:] for l in raw.splitlines() if l.startswith("data:")][-1]
        return json.loads(raw)
    def call(s, name, args):
        d = s.rpc("tools/call", {"name":name,"arguments":args})
        if "error" in d: return "RPC ERROR: "+json.dumps(d["error"])
        res = d["result"]; txt = "\n".join(c.get("text","") for c in res.get("content",[]))
        return ("[isError] " if res.get("isError") else "") + txt
if __name__ == "__main__":
    m = MCP(sys.argv[1])
    for spec in sys.argv[2:]:
        name, args = spec.split(" ",1) if " " in spec else (spec,"{}")
        print(f"\n### {name} {args}\n" + m.call(name, json.loads(args))[:2500])
