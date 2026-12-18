import sys,json,time,threading,urllib.request,urllib.error; sys.path.insert(0,"/tmp/claude-1000/s/993979840679/scratchpad/mcp")
from mcpcall import MCP, KEY
SP="bafyreibyk4m3mq5y5qavgstddyqkc7lf4gkuflvujah7r5jfwccvlr5sfu.17lnep2udt5yl"; B="http://127.0.0.1:31012"
out=open("log-t6.txt","w")
def show(l,s): s=f"\n### {l}\n{s}\n"; print(s[:900]); out.write(s)
H={"Authorization":"Bearer "+KEY,"Anytype-Version":"2025-11-08","Content-Type":"application/json"}
def rest(m,p,body=None):
    req=urllib.request.Request(B+p,json.dumps(body).encode() if body is not None else None,H,method=m)
    try:
        with urllib.request.urlopen(req,timeout=20) as r: return r.status,r.read().decode()
    except urllib.error.HTTPError as e: return e.code,e.read().decode()
F=MCP("full")
show("list_chats", F.call("list_chats",{"space_id":SP})[:500])
r=F.call("create_chat",{"space_id":SP,"name":"ZZ Probe Chat"}); show("create_chat",r)
chat=json.loads(r)["id"]; time.sleep(1)
# stream listener in background
events=[]
def listen():
    req=urllib.request.Request(f"{B}/v2/spaces/{SP}/chats/{chat}/messages/stream",headers={k:v for k,v in H.items() if k!="Content-Type"}|{"Accept":"text/event-stream"})
    try:
        with urllib.request.urlopen(req,timeout=12) as r:
            t0=time.time()
            for line in r:
                events.append(line.decode().rstrip())
                if time.time()-t0>10: break
    except Exception as e: events.append(f"stream ended: {e!r}")
th=threading.Thread(target=listen,daemon=True); th.start(); time.sleep(1.5)
show("status (typing line)", rest("POST",f"/v2/spaces/{SP}/chats/{chat}/status",{"text":"ZZ Probe thinking…"}))
time.sleep(0.5)
show("add_chat_message", F.call("add_chat_message",{"space_id":SP,"chat_id":chat,"text":"ZZ Probe hello **bold** from the bot"}))
time.sleep(0.5)
show("add_chat_message DRY", F.call("add_chat_message",{"space_id":SP,"chat_id":chat,"text":"ZZ Probe dry","dry_run":True}))
time.sleep(0.5)
show("get_chat_messages", F.call("get_chat_messages",{"space_id":SP,"chat_id":chat})[:900])
th.join(13)
show("stream events (first 25 lines)", "\n".join(events[:25]))
# resume test: reconnect with Last-Event-ID of first id seen
ids=[e[3:].strip() for e in events if e.startswith("id:")]
if ids:
    req=urllib.request.Request(f"{B}/v2/spaces/{SP}/chats/{chat}/messages/stream",headers={k:v for k,v in H.items() if k!="Content-Type"}|{"Accept":"text/event-stream","Last-Event-ID":ids[0]})
    got=[]
    try:
        with urllib.request.urlopen(req,timeout=4) as r:
            for line in r: got.append(line.decode().rstrip())
    except Exception as e: got.append(f"(ended: {type(e).__name__})")
    show(f"resume from Last-Event-ID={ids[0][:30]}", "\n".join(got[:15]))
open("chat_id.txt","w").write(chat)
