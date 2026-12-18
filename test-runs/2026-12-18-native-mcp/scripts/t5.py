import sys,json,time,urllib.request,urllib.error,collections
from concurrent.futures import ThreadPoolExecutor
sys.path.insert(0,"/tmp/claude-1000/s/993979840679/scratchpad/mcp"); from mcpcall import KEY
SP="bafyreibyk4m3mq5y5qavgstddyqkc7lf4gkuflvujah7r5jfwccvlr5sfu.17lnep2udt5yl"; good="bafyreictf5ndjrhi32fw2tdjrdwfymjjlnjt4kdztivp5ohqz2aq5bvyjq"
def patch(i):
    h={"Authorization":"Bearer "+KEY,"Anytype-Version":"2025-11-08","Content-Type":"application/json"}
    req=urllib.request.Request(f"http://127.0.0.1:31012/v2/spaces/{SP}/objects/{good}",json.dumps({"ops":[{"op":"set_properties","set":{"zz_probe_count":i}}]}).encode(),h,method="PATCH")
    t=time.time()
    try:
        with urllib.request.urlopen(req,timeout=30) as r: return r.status,round(time.time()-t,3),None,""
    except urllib.error.HTTPError as e: return e.code,round(time.time()-t,3),e.headers.get("Retry-After"),e.read().decode()[:300]
out=open("log-t5.txt","w")
t0=time.time(); seq=[patch(i) for i in range(60)]; d1=time.time()-t0
t0=time.time()
with ThreadPoolExecutor(10) as ex: par=list(ex.map(patch,range(1000,1100)))
d2=time.time()-t0
for label,res,d in [("sequential 60",seq,d1),("parallel 100 (10 threads)",par,d2)]:
    c=collections.Counter(r[0] for r in res); mx=max(r[1] for r in res)
    s=f"{label}: {d:.1f}s total, codes {dict(c)}, slowest {mx}s"
    refused=[r for r in res if r[0]>=400][:2]
    for r in refused: s+=f"\n  refused: {r}"
    print(s); out.write(s+"\n")
