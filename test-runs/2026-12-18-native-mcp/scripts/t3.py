import sys,json,re; sys.path.insert(0,"/tmp/claude-1000/s/993979840679/scratchpad/mcp")
from mcpcall import MCP
SP="bafyreibyk4m3mq5y5qavgstddyqkc7lf4gkuflvujah7r5jfwccvlr5sfu.17lnep2udt5yl"
log=open("log-t2.txt").read(); ids=re.findall(r'(bafyrei[a-z0-9]{52})',log)
F=MCP("full"); out=open("log-t3.txt","w")
for i in dict.fromkeys(ids):
    r=F.call("get_object",{"space_id":SP,"object_id":i})
    try:
        d=json.loads(r); p=d.get("properties",d)
        name=p.get("Name") or p.get("name") or d.get("name")
        vals={k:v for k,v in (p.items() if isinstance(p,dict) else []) if "probe" in k.lower()}
        line=f"{name}: {vals}"
    except Exception: line=r[:300]
    print(line); out.write(line+"\n")
