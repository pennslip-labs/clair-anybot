import sys,json,os,time,uuid,urllib.request,urllib.error; sys.path.insert(0,"/tmp/claude-1000/s/993979840679/scratchpad/mcp")
from mcpcall import MCP, KEY
SP="bafyreibyk4m3mq5y5qavgstddyqkc7lf4gkuflvujah7r5jfwccvlr5sfu.17lnep2udt5yl"
B="http://127.0.0.1:31012"; out=open("log-t4.txt","w")
def show(l,s): s=f"\n### {l}\n{s}\n"; print(s[:1500]); out.write(s)
def rest(method,path,body=None,headers={}):
    h={"Authorization":"Bearer "+KEY,"Anytype-Version":"2025-11-08","Content-Type":"application/json",**headers}
    req=urllib.request.Request(B+path,json.dumps(body).encode() if body is not None else None,h,method=method)
    try:
        with urllib.request.urlopen(req,timeout=30) as r: return r.status,dict(r.headers),r.read().decode()
    except urllib.error.HTTPError as e: return e.code,dict(e.headers),e.read().decode()
# Idempotency over REST v2
k=str(uuid.uuid4()); body={"type":"zz_probe_item","name":"ZZ Probe Idem"}
a=rest("POST",f"/v2/spaces/{SP}/objects",body,{"Idempotency-Key":k})
b=rest("POST",f"/v2/spaces/{SP}/objects",body,{"Idempotency-Key":k})
show("idem 1st", f"{a[0]} {a[2][:300]}"); show("idem 2nd same key", f"{b[0]} replay-hdrs={ {x:y for x,y in b[1].items() if 'dempot' in x.lower() or 'replay' in x.lower()} } {b[2][:300]}")
c=rest("POST",f"/v2/spaces/{SP}/objects",{"type":"zz_probe_item","name":"ZZ Probe Idem DIFFERENT"},{"Idempotency-Key":k})
show("idem same key different body", f"{c[0]} {c[2][:400]}")
# Rate limit: rapid writes via MCP small set_properties on ZZ Probe Good (by id)
S=MCP("small"); good="bafyreictf5ndjrhi32fw2tdjrdwfymjjlnjt4kdztivp5ohqz2aq5bvyjq"
res=[]; t0=time.time()
for i in range(40):
    t=time.time(); r=S.call("set_properties",{"object":good,"set":{"ZZ Probe Count":i}}); res.append((round(time.time()-t,2),r[:160]))
show("rate limit 40 writes", f"total {time.time()-t0:.1f}s\n"+"\n".join(f"{i}: {d}s {r}" for i,(d,r) in enumerate(res) if r.startswith('[isError]') or i<2 or i>37 or d>0.5))
# Same via REST for refusal shape
codes=[]
for i in range(60):
    s,h,bd=rest("PATCH",f"/v2/spaces/{SP}/objects/{good}",{"properties":{"zz_probe_count":100+i}})
    codes.append(s)
    if s>=400: show(f"REST PATCH #{i} refused", f"{s} retry-after={h.get('Retry-After')} {bd[:400]}"); break
show("REST PATCH codes", codes)
