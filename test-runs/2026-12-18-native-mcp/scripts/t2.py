import sys,json; sys.path.insert(0,"/tmp/claude-1000/s/993979840679/scratchpad/mcp")
from mcpcall import MCP
SP="bafyreibyk4m3mq5y5qavgstddyqkc7lf4gkuflvujah7r5jfwccvlr5sfu.17lnep2udt5yl"
log=open("log-t2.txt","w")
def show(label,out):
    s=f"\n### {label}\n{out}\n"; print(s[:1200]); log.write(s)
S=MCP("small"); F=MCP("full")
# H1 via small tier: each bad value separately, then a good one
bad={"ZZ Probe Count":"abc","ZZ Probe Due":"not a date","ZZ Probe Link":"not a url","ZZ Probe Ref":["not-an-id"],"ZZ Probe Status":"Maybe"}
for k,v in bad.items():
    show(f"small create bad {k}={v!r}", S.call("create",{"space":"lr5sfu","type":"ZZ Probe Item","name":f"ZZ Probe H1 small {k}","properties":{k:v}}))
show("small create GOOD", S.call("create",{"space":"lr5sfu","type":"ZZ Probe Item","name":"ZZ Probe Good","properties":{"ZZ Probe Count":3,"ZZ Probe Due":"tomorrow","ZZ Probe Link":"https://example.com","ZZ Probe Status":"Open"},"markdown":"# hello\n- [ ] item"}))
# H1 via full tier
badk={"zz_probe_count":"abc","zz_probe_due":"not a date","zz_probe_link":"not a url","zz_probe_ref":["not-an-id"],"zz_probe_status":"Maybe"}
for k,v in badk.items():
    show(f"full create_object bad {k}={v!r}", F.call("create_object",{"space_id":SP,"type":"zz_probe_item","name":f"ZZ Probe H1 full {k}","properties":{k:v}}))
# dry run must not write
show("full create_object DRY", F.call("create_object",{"space_id":SP,"type":"zz_probe_item","name":"ZZ Probe DryRun Only","properties":{"zz_probe_count":1},"dry_run":True}))
# H2: typo in property_definitions
show("H2 full create_type typo DRY", F.call("create_type",{"space_id":SP,"name":"ZZ Probe Typo","property_definitions":[{"property":"zz_probe_cout"}],"dry_run":True}))
show("H2 full create_type typo by name DRY", F.call("create_type",{"space_id":SP,"name":"ZZ Probe Typo","property_definitions":[{"name":"ZZ Probe Cout"}],"dry_run":True}))
show("H2 small set_properties unknown prop", S.call("find",{"space":"lr5sfu","query":"ZZ Probe Good"}) + "\n" + S.call("set_properties",{"object":"1","set":{"ZZ Probe Cout":5}}))
