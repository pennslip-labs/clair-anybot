import sys,json,time,threading,urllib.request,urllib.error
sys.path.insert(0,"/tmp/claude-1000/s/993979840679/scratchpad/mcp"); from mcpcall import MCP,KEY
SP="bafyreibyk4m3mq5y5qavgstddyqkc7lf4gkuflvujah7r5jfwccvlr5sfu.17lnep2udt5yl"; B="http://127.0.0.1:31012"
out=open("log-t6.txt","w")
def show(l,s): s=f"\n### {l}\n{s}\n"; print(s[:1300]); out.write(s)
H={"Authorization":"Bearer "+KEY,"Anytype-Version":"2025-11-08"}
def rest(method,path,body=None):
    req=urllib.request.Request(B+path,json.dumps(body).encode() if body is not None else None,{**H,"Content-Type":"application/json"},method=method)
    try:
        with urllib.request.urlopen(req,timeout=30) as r: return r.status,r.read().decode()
    except urllib.error.HTTPError as e: return e.code,e.read().decode()
F=MCP("full")
show("list_chats", F.call("list_chats",{"space_id":SP})[:800])
r=F.call("create_chat",{"space_id":SP,"name":"ZZ Probe Chat"}); show("create_chat",r)
chat=json.loads(r)["id"]; open("chat_id.txt","w").write(chat)
events=[]; stop=threading.Event()
def stream(last=None, tag="s1"):
    h=dict(H); h["Accept"]="text/event-stream"
    if last: h["Last-Event-ID"]=last
    req=urllib.request.Request(f"{B}/v2/spaces/{SP}/chats/{chat}/messages/stream",headers=h)
    try:
        with urllib.request.urlopen(req,timeout=15) as r:
            cur={}
            for raw in r:
                line=raw.decode().rstrip("\n")
                if stop.is_set(): break
                if not line:
                    if cur: events.append((tag,cur)); cur={}
                    continue
                k,_,v=line.partition(":"); cur[k]=cur.get(k,"")+v.strip()
    except Exception as e: events.append((tag,{"exc":str(e)[:100]}))
t=threading.Thread(target=stream,daemon=True); t.start(); time.sleep(1.5)
show("status line", rest("POST",f"/v2/spaces/{SP}/chats/{chat}/status",{"text":"ZZ Probe is thinking…"}))
show("msg1 via MCP", F.call("add_chat_message",{"space_id":SP,"chat_id":chat,"text":"ZZ Probe message 1"}))
show("msg2 via MCP", F.call("add_chat_message",{"space_id":SP,"chat_id":chat,"text":"ZZ Probe **message 2** with markdown"}))
time.sleep(2); stop.set()
show("stream events (live)", "\n".join(f"{tg}: {json.dumps(e)[:300]}" for tg,e in events if e.get("event")!="heartbeat"))
ids=[e.get("id") for tg,e in events if e.get("id")]
first=ids[0] if ids else None
show("get_chat_messages", F.call("get_chat_messages",{"space_id":SP,"chat_id":chat})[:1200])
# resume: reconnect with Last-Event-ID = first message id, expect only msg2 replayed
if first:
    events.clear(); stop.clear()
    t2=threading.Thread(target=stream,args=(first,"resume"),daemon=True); t2.start(); time.sleep(2.5); stop.set()
    show(f"resume after Last-Event-ID={first}", "\n".join(f"{tg}: {json.dumps(e)[:300]}" for tg,e in events if e.get("event")!="heartbeat"))
