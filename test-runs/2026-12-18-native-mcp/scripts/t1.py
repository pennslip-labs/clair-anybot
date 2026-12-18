import sys,json; sys.path.insert(0,"/tmp/claude-1000/s/993979840679/scratchpad/mcp")
from mcpcall import MCP
SP="bafyreibyk4m3mq5y5qavgstddyqkc7lf4gkuflvujah7r5jfwccvlr5sfu.17lnep2udt5yl"
log=open("log-t1.txt","w")
def show(label,out):
    s=f"\n### {label}\n{out}\n"; print(s[:1400]); log.write(s)
F=MCP("full")
show("whoami", F.call("get_member_me",{"space_id":SP})[:600])
# setup type via full tier
body={"space_id":SP,"name":"ZZ Probe Item","property_definitions":[
 {"name":"ZZ Probe Count","format":"number"},{"name":"ZZ Probe Due","format":"date"},
 {"name":"ZZ Probe Link","format":"url"},{"name":"ZZ Probe Ref","format":"objects"},
 {"name":"ZZ Probe Status","format":"select","options":[{"name":"Open"},{"name":"Closed"}]}],"create_missing_options":True}
show("create_type DRY", F.call("create_type",dict(body,dry_run=True)))
show("create_type", F.call("create_type",body))
show("list props (zz)", "\n".join(l for l in F.call("list_properties",{"space_id":SP,"limit":100}).split("\n") if "zz" in l.lower())[:1500])
