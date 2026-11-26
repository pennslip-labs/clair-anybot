#!/usr/bin/env python3
"""Probe the local Anytype API and check what an import really did.

Standard library only. Reads connection details from the environment:
  ANYTYPE_API_KEY       the API key (or CLAUDE_PLUGIN_OPTION_API_KEY); never printed or logged
  ANYTYPE_API_BASE_URL  default http://127.0.0.1:31009
  ANYTYPE_API_VERSION   default 2025-11-08

Commands
  ping                                   list spaces; confirms key, address and version
  spec                                   try to download the API's OpenAPI document
  snapshot  --space ID --out FILE        record types, properties, tags and objects
  diff      BEFORE AFTER                 what was added, removed or changed between snapshots
  inspect   --space ID --name TEXT       dump the full API record of objects whose name matches
  write-probe --space ID --yes-write     run create-type/property/object experiments in the write space
  query-probe --space ID --yes-write     can the API create a Query with a working source, and write views? (also checks /v2)
  import-check --bundle DIR --before F --after F
                                         compare an AnyBlock bundle with what Anytype actually created

Everything it learns is written under --out-dir (default ./anytype-probe-runs).
"""
import argparse
import datetime
import json
import os
import re
import sys
import time

DEFAULT_BASE = "http://127.0.0.1:31009"
DEFAULT_VERSION = "2025-11-08"
PROBE_PREFIX = "ZZ Probe"
SCRATCH_NAME = re.compile(r"test|scratch|sandbox|probe|playground", re.I)
VALUE_KEYS = ("text", "number", "select", "multi_select", "date", "checkbox", "url", "email", "phone", "objects", "files")


# --------------------------------------------------------------------------- HTTP
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "anytype-build-import", "scripts"))
from anytype_client import Api, die, msg_of, deep_get, parse  # noqa: E402  (shared client; reads the key from the environment)


def now():
    return datetime.datetime.now().strftime("%Y%m%d-%H%M%S")


# ------------------------------------------------------------------- normalisers
def norm_type(t):
    return {"id": t.get("id"), "key": t.get("key"), "name": t.get("name"), "layout": t.get("layout"),
            "plural_name": t.get("plural_name"),
            "properties": sorted((p.get("key") or p.get("name") or "?") for p in (t.get("properties") or []))}


def norm_prop(p):
    return {"id": p.get("id"), "key": p.get("key"), "name": p.get("name"), "format": p.get("format")}


def value_of(p):
    for k in VALUE_KEYS:
        if k in p and p[k] is not None:
            v = p[k]
            if k == "select" and isinstance(v, dict):
                return v.get("name") or v.get("id")
            if k == "multi_select" and isinstance(v, list):
                return sorted((x.get("name") or x.get("id")) if isinstance(x, dict) else x for x in v)
            if k in ("objects", "files") and isinstance(v, list):
                return sorted((x.get("id") if isinstance(x, dict) else x) for x in v)
            return v
    return None


def norm_obj(o):
    ty = o.get("type") or {}
    props = {}
    for p in o.get("properties") or []:
        v = value_of(p)
        if v not in (None, "", []):
            props[p.get("key") or p.get("name")] = v
    return {"id": o.get("id"), "name": o.get("name"), "type_key": ty.get("key"), "type_name": ty.get("name"),
            "archived": bool(o.get("archived")), "properties": props}


# ------------------------------------------------------------------------- ping
def cmd_ping(api, a):
    st, js = api.call("GET", "/v1/spaces")
    print(f"GET /v1/spaces -> HTTP {st} (base {api.base}, Anytype-Version {api.version})")
    if st != 200:
        print(" ", msg_of(js))
        return 1
    for s in js.get("data", []):
        print(f"  {s.get('id')}  {s.get('name')}")
    return 0


def cmd_spec(api, a):
    out = os.path.join(a.out_dir, "spec")
    os.makedirs(out, exist_ok=True)
    found = False
    for path in ("/docs/openapi.json", "/openapi.json", "/v1/openapi.json", "/docs/openapi.yaml", "/swagger.json", "/docs/swagger.json"):
        st, js = api.call("GET", path)
        print(f"{path} -> HTTP {st}")
        if st == 200 and js:
            fn = os.path.join(out, f"openapi-{api.version}{os.path.splitext(path)[1] or '.json'}")
            with open(fn, "w", encoding="utf-8") as f:
                json.dump(js, f, indent=1)
            print("  saved", fn)
            found = True
            break
    if not found:
        print("The running app does not serve a spec at the usual paths. Fall back to the github.com/anyproto/anytype-api repository or to the error messages recorded by write-probe.")
    return 0


# ---------------------------------------------------------------------- snapshot
def space_info(api, space):
    st, js = api.call("GET", f"/v1/spaces/{space}")
    if st != 200:
        die(f"Cannot read space {space}: HTTP {st} {msg_of(js)}", 1)
    return js.get("space", js)


def take_snapshot(api, space):
    sp = space_info(api, space)
    st, types, js = api.paged("GET", f"/v1/spaces/{space}/types")
    if st != 200:
        die(f"types: HTTP {st} {msg_of(js)}", 1)
    st, props, js = api.paged("GET", f"/v1/spaces/{space}/properties")
    if st != 200:
        die(f"properties: HTTP {st} {msg_of(js)}", 1)
    tags, tag_status = {}, "ok"
    for p in props:
        if p.get("format") in ("select", "multi_select"):
            st, items, js = api.paged("GET", f"/v1/spaces/{space}/properties/{p.get('id')}/tags")
            if st == 200:
                tags[p.get("key")] = sorted(t.get("name") for t in items)
            else:
                tag_status = f"tags endpoint unavailable (HTTP {st})"
                break
    st, objs, js = api.paged("POST", f"/v1/spaces/{space}/search", {"query": ""})
    if st != 200:
        die(f"search: HTTP {st} {msg_of(js)}", 1)
    return {"taken_at": datetime.datetime.now().isoformat(timespec="seconds"), "base": api.base, "version": api.version,
            "space": {"id": sp.get("id", space), "name": sp.get("name")},
            "types": sorted((norm_type(t) for t in types), key=lambda x: str(x["key"])),
            "properties": sorted((norm_prop(p) for p in props), key=lambda x: str(x["key"])),
            "tags": tags, "tag_status": tag_status,
            "objects": sorted((norm_obj(o) for o in objs), key=lambda x: str(x["id"]))}


def cmd_snapshot(api, a):
    snap = take_snapshot(api, a.space)
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(snap, f, indent=1, ensure_ascii=False)
    print(f"Snapshot of space '{snap['space']['name']}': {len(snap['types'])} types, {len(snap['properties'])} properties, "
          f"{len(snap['objects'])} objects ({snap['tag_status']}) -> {a.out}")
    return 0


# -------------------------------------------------------------------------- diff
def load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def diff_snapshots(b, a):
    res = {}
    for coll, key in (("types", "key"), ("properties", "key"), ("objects", "id")):
        bm = {x[key]: x for x in b[coll]}
        am = {x[key]: x for x in a[coll]}
        res[coll] = {"added": [am[k] for k in am if k not in bm], "removed": [bm[k] for k in bm if k not in am],
                     "changed": [{"before": bm[k], "after": am[k]} for k in am if k in bm and bm[k] != am[k]]}
    res["tags"] = {k: sorted(set(a["tags"].get(k, [])) - set(b["tags"].get(k, []))) for k in a["tags"]
                   if set(a["tags"].get(k, [])) - set(b["tags"].get(k, []))}
    return res


def print_diff(d):
    for coll in ("types", "properties", "objects"):
        c = d[coll]
        print(f"\n{coll}: +{len(c['added'])} added, -{len(c['removed'])} removed, ~{len(c['changed'])} changed")
        for x in c["added"]:
            extra = f" [{x.get('format')}]" if coll == "properties" else (f" ({x.get('type_name')})" if coll == "objects" else "")
            print(f"  + {x.get('name')}{extra}  key/id={x.get('key') or x.get('id')}")
        for x in c["removed"]:
            print(f"  - {x.get('name')}  key/id={x.get('key') or x.get('id')}")
        for x in c["changed"]:
            print(f"  ~ {x['after'].get('name')}")
    for k, v in d["tags"].items():
        print(f"\nnew options on {k}: {', '.join(v)}")


def cmd_diff(api, a):
    d = diff_snapshots(load(a.before), load(a.after))
    print_diff(d)
    return 0


# ---------------------------------------------------------------------- inspect
def cmd_inspect(api, a):
    st, objs, js = api.paged("POST", f"/v1/spaces/{a.space}/search", {"query": a.name})
    if st != 200:
        die(f"search: HTTP {st} {msg_of(js)}", 1)
    hits = [o for o in objs if a.name.lower() in str(o.get("name", "")).lower()]
    if not hits:
        print("No object name matches.")
        return 1
    for o in hits:
        st, full = api.call("GET", f"/v1/spaces/{a.space}/objects/{o.get('id')}")
        print(json.dumps({"http": st, "object": full}, indent=1, ensure_ascii=False)[:6000])
    return 0


# ------------------------------------------------------------------- write-probe
class Recorder:
    def __init__(self, api, space, outdir):
        self.api, self.space, self.outdir = api, space, outdir
        self.steps, self.created = [], []  # created: (kind, id)
        os.makedirs(outdir, exist_ok=True)

    def attempt(self, name, method, path, variants, ok_codes=(200, 201), track=None):
        """Try request-body variants in order; keep every attempt; return (success?, json)."""
        tries = []
        for label, body in variants:
            time.sleep(0.3)
            st, js = self.api.call(method, path, body)
            tries.append({"variant": label, "request": body, "http": st, "response": js})
            if st in ok_codes:
                if track:
                    ident = deep_get(js, track[1])
                    if ident:
                        self.created.append((track[0], ident))
                self.steps.append({"step": name, "method": method, "path": path, "result": "ok", "winning_variant": label, "attempts": tries})
                return True, js
        self.steps.append({"step": name, "method": method, "path": path, "result": "FAILED", "winning_variant": None, "attempts": tries})
        return False, tries[-1]["response"] if tries else None

    def save(self):
        fn = os.path.join(self.outdir, "results.json")
        with open(fn, "w", encoding="utf-8") as f:
            json.dump({"api_base": self.api.base, "api_version": self.api.version, "space": self.space, "steps": self.steps}, f, indent=1, ensure_ascii=False)
        return fn


def require_write_space(api, a, label):
    """Refuse to write unless the user said yes and the space is a deliberate write space."""
    if not a.yes_write:
        die(f"{label} creates and then deletes test items. Re-run with --yes-write, against a disposable scratch space or your configured write space only.")
    sp = space_info(api, a.space)
    _, visible, _ = api.spaces()
    deliberate = (api.write_space and a.space == api.write_space) or len(visible) == 1
    if not (deliberate or SCRATCH_NAME.search(str(sp.get("name", ""))) or a.allow_any_space):
        die(f"Space '{sp.get('name')}' is not marked as a write space. Set the plugin's write_space_id (or ANYTYPE_WRITE_SPACE_ID) to this "
            "space's id, use a key scoped to only this space, or use a space whose name contains test, scratch, sandbox, probe or playground. "
            "Pass --allow-any-space only if you really mean it.")
    return sp


def cleanup_run(api, base, rec, stamp, keep):
    """Delete what this run created (tracked ids first, then anything carrying this run's unique stamp in its name)."""
    cleanup = []
    if keep:
        return cleanup
    order = {"object": 0, "type": 1, "property": 2}
    for kind, ident in sorted(rec.created, key=lambda x: order[x[0]]):
        path = {"object": "/objects/", "type": "/types/", "property": "/properties/"}[kind]
        time.sleep(0.3)
        st, js = api.call("DELETE", base + path + ident)
        cleanup.append({"kind": kind, "id": ident, "http": st, "message": "" if st in (200, 204) else msg_of(js)})
    for kind, coll, path in (("object", None, "/objects/"), ("type", "types", "/types/"), ("property", "properties", "/properties/")):
        if kind == "object":
            _, items, _ = api.paged("POST", base + "/search", {"query": stamp})
        else:
            _, items, _ = api.paged("GET", base + "/" + coll)
        for it in items:
            if f"{PROBE_PREFIX} " in str(it.get("name", "")) and stamp in str(it.get("name", "")) and it.get("id") not in {c["id"] for c in cleanup}:
                time.sleep(0.3)
                st, js = api.call("DELETE", base + path + it["id"])
                cleanup.append({"kind": kind + " (swept)", "id": it["id"], "http": st, "message": "" if st in (200, 204) else msg_of(js)})
    return cleanup


def cmd_write_probe(api, a):
    require_write_space(api, a, "write-probe")
    sid = a.space
    rec = Recorder(api, sid, os.path.join(a.out_dir, "write-probe-" + now()))
    stamp = now()[-6:]
    base = f"/v1/spaces/{sid}"
    P = lambda s: f"{PROBE_PREFIX} {s} {stamp}"

    # 1. properties
    ok, text_prop = rec.attempt("create property (text)", "POST", base + "/properties",
                                [("name+format", {"name": P("Text"), "format": "text"})], track=("property", ("id",)))
    ok, num_prop = rec.attempt("create property (number)", "POST", base + "/properties",
                               [("name+format", {"name": P("Num"), "format": "number"})], track=("property", ("id",)))
    ok_sel, sel_prop = rec.attempt("create property (select)", "POST", base + "/properties",
                                   [("name+format", {"name": P("Stage"), "format": "select"}),
                                    ("with inline tags", {"name": P("Stage"), "format": "select", "tags": [{"name": "Draft", "color": "grey"}]})],
                                   track=("property", ("id",)))
    sel_id = deep_get(sel_prop, ("id",)) if ok_sel else None
    sel_key = deep_get(sel_prop, ("key",)) if ok_sel else None
    if sel_id:
        rec.attempt("create select option (tag)", "POST", base + f"/properties/{sel_id}/tags",
                    [("name+color", {"name": "Draft", "color": "grey"}), ("name only", {"name": "Draft"})])
    text_key, num_key = deep_get(text_prop, ("key",)), deep_get(num_prop, ("key",))

    # 2. type, three ways
    icon = {"format": "emoji", "emoji": "🧪"}
    t_key = "zzprobe" + stamp
    ok_t, type_js = rec.attempt("create type (minimal)", "POST", base + "/types",
                                [("name,plural,layout,icon", {"name": P("TypeA"), "plural_name": P("TypeAs"), "layout": "basic", "icon": icon}),
                                 ("without icon", {"name": P("TypeA"), "plural_name": P("TypeAs"), "layout": "basic"}),
                                 ("with key", {"key": t_key + "a", "name": P("TypeA"), "plural_name": P("TypeAs"), "layout": "basic", "icon": icon})],
                                track=("type", ("id",)))
    rec.attempt("create type with inline NEW properties", "POST", base + "/types",
                [("properties: key,name,format", {"name": P("TypeB"), "plural_name": P("TypeBs"), "layout": "basic", "icon": icon,
                                                  "properties": [{"key": "zzprobe_inline_" + stamp, "name": P("Inline"), "format": "text"}]}),
                 ("properties: name,format", {"name": P("TypeB"), "plural_name": P("TypeBs"), "layout": "basic", "icon": icon,
                                              "properties": [{"name": P("Inline"), "format": "text"}]})],
                track=("type", ("id",)))
    ref_props = [{"key": k, "name": n, "format": f} for k, n, f in ((text_key, P("Text"), "text"), (num_key, P("Num"), "number")) if k]
    ok_tc, type_c = rec.attempt("create type referencing EXISTING properties", "POST", base + "/types",
                                [("properties: key,name,format", {"name": P("TypeC"), "plural_name": P("TypeCs"), "layout": "basic", "icon": icon, "properties": ref_props}),
                                 ("properties: key only", {"name": P("TypeC"), "plural_name": P("TypeCs"), "layout": "basic", "icon": icon,
                                                           "properties": [{"key": p["key"]} for p in ref_props]})],
                                track=("type", ("id",)))
    c_key = deep_get(type_c, ("key",)) if ok_tc else None
    c_id = deep_get(type_c, ("id",)) if ok_tc else None

    # 3. object of the new type, with and without property values
    a_key = deep_get(type_js, ("key",)) if ok_t else None
    obj_ids = {}
    if a_key:
        ok, o = rec.attempt("create object of a brand-new type (name+body)", "POST", base + "/objects",
                            [("type_key", {"type_key": a_key, "name": P("ObjA"), "body": "probe body"})], track=("object", ("id",)))
        obj_ids["A"] = deep_get(o, ("id",)) if ok else None
    if c_key and text_key and num_key:
        ok, o = rec.attempt("create object with property values", "POST", base + "/objects",
                            [("properties[{key,text}]", {"type_key": c_key, "name": P("ObjC"),
                                                         "properties": [{"key": text_key, "text": "hello"}, {"key": num_key, "number": 7}]}),
                             ("properties[{key,value}]", {"type_key": c_key, "name": P("ObjC"),
                                                          "properties": [{"key": text_key, "value": "hello"}, {"key": num_key, "value": 7}]})],
                            track=("object", ("id",)))
        obj_ids["C"] = deep_get(o, ("id",)) if ok else None
        if ok and obj_ids["C"]:
            st, back = api.call("GET", base + f"/objects/{obj_ids['C']}")
            rec.steps.append({"step": "read back object with values", "method": "GET", "path": base + f"/objects/{obj_ids['C']}", "result": "ok" if st == 200 else "FAILED",
                              "attempts": [{"http": st, "response": back}], "note": "Check that the text and number values really persisted."})
    if obj_ids.get("A") and sel_key and sel_id and c_id:
        rec.attempt("add select property to existing type (PATCH)", "PATCH", base + f"/types/{c_id}",
                    [("properties + new key", {"properties": ref_props + [{"key": sel_key, "name": P("Stage"), "format": "select"}]})])
    # relation property
    ok_rel, rel_prop = rec.attempt("create property (objects relation)", "POST", base + "/properties",
                                   [("name+format", {"name": P("Related"), "format": "objects"})], track=("property", ("id",)))
    rel_key = deep_get(rel_prop, ("key",)) if ok_rel else None
    if rel_key and c_key and obj_ids.get("C"):
        ok, o = rec.attempt("create object linking to another object", "POST", base + "/objects",
                            [("objects:[id]", {"type_key": c_key, "name": P("ObjD"), "properties": [{"key": rel_key, "objects": [obj_ids["C"]]}]})],
                            track=("object", ("id",)))
    # query / set / collection creation via the API
    rec.attempt("create Collection object", "POST", base + "/objects",
                [("type_key collection", {"type_key": "collection", "name": P("Coll")})], track=("object", ("id",)))
    rec.attempt("create Query/Set object with a type source", "POST", base + "/objects",
                [("type_key set", {"type_key": "set", "name": P("Set")}),
                 ("type_key query", {"type_key": "query", "name": P("Query")})], track=("object", ("id",)))

    cleanup = cleanup_run(api, base, rec, stamp, a.keep)
    rec.steps.append({"step": "cleanup", "result": "skipped (--keep)" if a.keep else "done", "attempts": cleanup})
    fn = rec.save()

    print(f"\n{'step':58} {'result':8} winning variant / last error")
    for s in rec.steps:
        if s["step"] == "cleanup":
            bad = [c for c in cleanup if c["http"] not in (200, 204)]
            print(f"{'cleanup':58} {'ok' if not bad else 'PARTIAL':8} {len(cleanup)} deleted-or-archived, {len(bad)} failed")
            continue
        last = s["attempts"][-1]
        info = s.get("winning_variant") or f"HTTP {last.get('http')}: {msg_of(last.get('response'))}"
        print(f"{s['step'][:57]:58} {s['result']:8} {str(info)[:90]}")
    print(f"\nFull requests and responses (key never logged): {fn}")
    print(f"Anything not auto-deleted is named '{PROBE_PREFIX} ... {stamp}'.")
    return 0


def cmd_query_probe(api, a):
    """Find out whether the API can create a Query whose source works, and whether views can be written."""
    require_write_space(api, a, "query-probe")
    sid, base, stamp = a.space, f"/v1/spaces/{a.space}", now()[-6:]
    rec = Recorder(api, sid, os.path.join(a.out_dir, "query-probe-" + now()))
    P = lambda s_: f"{PROBE_PREFIX} {s_} {stamp}"
    icon = {"format": "emoji", "emoji": "🧪"}
    ok, tjs = rec.attempt("create source type", "POST", base + "/types",
                          [("with icon", {"name": P("SrcType"), "plural_name": P("SrcTypes"), "layout": "basic", "icon": icon}),
                           ("without icon", {"name": P("SrcType"), "plural_name": P("SrcTypes"), "layout": "basic"})], track=("type", ("id",)))
    tkey, tid = (deep_get(tjs, ("key",)), deep_get(tjs, ("id",))) if ok else (None, None)
    src_names = []
    if tkey:
        for n in ("Src1", "Src2"):
            ok2, _ = rec.attempt(f"create source object {n}", "POST", base + "/objects",
                                 [("type_key", {"type_key": tkey, "name": P(n)})], track=("object", ("id",)))
            if ok2:
                src_names.append(P(n))
    _, types, _ = api.paged("GET", base + "/types")
    qtype = next((t for t in types if str(t.get("key")) in ("set", "query", "ot-set") or str(t.get("name", "")).lower() in ("query", "set")), None)
    qkey = qtype.get("key") if qtype else None
    rec.steps.append({"step": "locate the Query type", "result": "ok" if qkey else "FAILED", "attempts": [{"http": 200, "response": {"key": qkey, "name": (qtype or {}).get("name")}}]})
    results = []
    if tkey and qkey:
        cands = [("plain (no source)", {}),
                 ("source: {types:[key]}", {"source": {"types": [tkey]}}),
                 ("source: [type id]", {"source": [tid]}),
                 ("types: [key]", {"types": [tkey]}),
                 ("source_types: [key]", {"source_types": [tkey]}),
                 ("filters: type in [id]", {"filters": [{"property_key": "type", "condition": "in", "value": [tid]}]}),
                 ("views: [{filters}]", {"views": [{"name": "All", "layout": "grid", "filters": [{"property_key": "type", "condition": "in", "value": [tid]}]}]}),
                 ("query: {types:[key]}", {"query": {"types": [tkey]}})]
        for i, (label, extra) in enumerate(cands):
            body = {"type_key": qkey, "name": P(f"Query {i}"), **extra}
            time.sleep(0.3)
            st, js = api.call("POST", base + "/objects", body)
            e = {"variant": label, "http": st, "accepted": st in (200, 201), "request": body}
            if st in (200, 201):
                oid = deep_get(js, ("id",))
                rec.created.append(("object", oid))
                e["id"] = oid
                st2, views, _ = api.paged("GET", base + f"/lists/{oid}/views")
                e["views_http"], e["views"] = st2, len(views)
                names = []
                for v in views[:1]:
                    for path in (f"/lists/{oid}/views/{v.get('id')}/objects", f"/lists/{oid}/{v.get('id')}/objects"):
                        st3, items, _ = api.paged("GET", base + path)
                        if st3 == 200:
                            names = sorted(str(x.get("name")) for x in items)
                            e["objects_path"] = path
                            break
                st4, full = api.call("GET", base + f"/objects/{oid}")
                blob = json.dumps(full)
                e["source_visible_in_record"] = bool(st4 == 200 and ((tkey and tkey in blob.replace(qkey, "")) or (tid and tid in blob)))
                e["objects_in_view"] = names
                e["effective"] = bool(names) and all(n in names for n in src_names) if src_names else False
            else:
                e["error"] = msg_of(js)
            results.append(e)
        # can views be written at all?
        target = next((e["id"] for e in results if e.get("id")), None)
        if target:
            ok_v, jv = rec.attempt("create a view on a query", "POST", base + f"/lists/{target}/views",
                                   [("name+layout+filters", {"name": "ZZ Probe View", "layout": "grid", "filters": [{"property_key": "type", "condition": "in", "value": [tid]}]}),
                                    ("name+layout", {"name": "ZZ Probe View", "layout": "grid"})])
            vid = deep_get(jv, ("id",)) if ok_v else None
            if vid:
                rec.attempt("update a view", "PATCH", base + f"/lists/{target}/views/{vid}", [("rename", {"name": "ZZ Probe View 2"})])
    for path in ("/v2/spaces", "/v2/schemas", "/v2/types"):
        st, js = api.call("GET", path)
        rec.steps.append({"step": f"GET {path} (pre-release v2?)", "result": "present" if st == 200 else f"HTTP {st}", "attempts": [{"http": st, "response": js if st == 200 else msg_of(js)}]})
    cleanup = cleanup_run(api, base, rec, stamp, a.keep)
    rec.steps.append({"step": "cleanup", "result": "skipped (--keep)" if a.keep else "done", "attempts": cleanup})
    fn = rec.save()
    with open(os.path.join(rec.outdir, "query-results.json"), "w", encoding="utf-8") as f:
        json.dump(results, f, indent=1, ensure_ascii=False)

    print(f"\n{'candidate query body':26} {'HTTP':5} {'views':6} {'effective':10} {'source in record':17} note")
    for e in results:
        print(f"{e['variant'][:25]:26} {e['http']:<5} {str(e.get('views', '-')):6} {str(e.get('effective', '-')):10} {str(e.get('source_visible_in_record', '-')):17} {e.get('error', '')[:60]}")
    for st_ in rec.steps:
        if st_["step"].startswith(("create a view", "update a view", "GET /v2", "locate", "create source")):
            last = st_["attempts"][-1]
            print(f"{st_['step'][:50]:51} {st_['result']:9} {'' if st_['result'] in ('ok', 'present') else msg_of(last.get('response'))[:70]}")
    eff = [e["variant"] for e in results if e.get("effective")]
    seen = [e["variant"] for e in results if e.get("source_visible_in_record") and e["variant"] != "plain (no source)"]
    accepted = [e["variant"] for e in results if e.get("accepted") and e["variant"] != "plain (no source)"]
    print()
    if eff:
        print(f"VERDICT D7: a query source CAN be set through the API. Effective candidate(s): {eff}")
    elif accepted and not any(e.get("views") for e in results):
        print("VERDICT D7: UNCLEAR. Extra fields were accepted but the API shows no views to read back, so effect cannot be proven here. Re-run with --keep and open the ZZ Probe queries in the app.")
    elif accepted:
        print(f"VERDICT D7: NOT EFFECTIVE. {len(accepted)} candidate(s) were accepted (the server may simply ignore unknown fields) but none made the query return the probe objects. Seen in the stored record: {seen or 'none'}.")
    else:
        print("VERDICT D7: NOT SETTABLE through the tried request bodies; every candidate was rejected or the Query type could not be used.")
    print(f"Full requests and responses (key never logged): {fn}")
    return 0


# ------------------------------------------------------------------ import-check
FORMAT_MAP = {"text": "text", "number": "number", "date": "date", "select": "select", "multi_select": "multi_select", "checkbox": "checkbox",
              "url": "url", "email": "email", "phone": "phone", "objects": "objects", "files": "files"}


def read_bundle(root):
    exp = {"types": [], "properties": [], "objects": [], "options": {}}
    props_path = os.path.join(root, "properties.json")
    if os.path.isfile(props_path):
        for p in load(props_path).get("properties", []):
            nm = p.get("property") or p.get("name")
            exp["properties"].append({"name": nm, "format": p.get("format")})
            if p.get("options"):
                exp["options"][nm] = [o if isinstance(o, str) else o.get("name") for o in p["options"]]
    ids = {}
    docs = []
    for d, _, fs in os.walk(root):
        for fn in fs:
            if fn.endswith(".json") and os.path.relpath(os.path.join(d, fn), root) not in ("index.json", "properties.json"):
                doc = load(os.path.join(d, fn))
                docs.append(doc)
                if doc.get("id"):
                    ids[doc["id"]] = (doc.get("properties") or {}).get("Name")
    fmt = {p["name"]: p["format"] for p in exp["properties"]}
    for doc in docs:
        nm = (doc.get("properties") or {}).get("Name")
        if doc.get("kind") == "object_type":
            exp["types"].append({"name": nm, "key": doc.get("internal_key")})
        elif doc.get("kind") == "template":
            continue
        else:
            rel = {k: [ids.get(i, i) for i in v] for k, v in (doc.get("properties") or {}).items() if fmt.get(k) == "objects" and isinstance(v, list)}
            exp["objects"].append({"name": nm, "type": doc.get("type"), "relations": rel,
                                   "collection_items": [ids.get(i, i) for i in doc.get("collection_items") or []],
                                   "query_types": (doc.get("query_source") or {}).get("types", [])})
    return exp


def cmd_import_check(api, a):
    exp = read_bundle(a.bundle)
    before, after = load(a.before), load(a.after)
    d = diff_snapshots(before, after)
    added_types = {t["name"]: t for t in d["types"]["added"]}
    added_props = {p["name"]: p for p in d["properties"]["added"]}
    added_objs = d["objects"]["added"]
    by_name = {}
    for o in added_objs:
        by_name.setdefault(o["name"], []).append(o)
    rows = []

    def row(ok, what, detail=""):
        rows.append(("PASS" if ok is True else "FAIL" if ok is False else ok, what, detail))

    for t in exp["types"]:
        got = added_types.get(t["name"])
        row(bool(got), f"type created: {t['name']}", f"key {got['key']} (bundle internal_key {t['key']})" if got else "NOT created")
    for p in exp["properties"]:
        got = added_props.get(p["name"])
        if not got:
            row(False, f"property created: {p['name']}", "NOT created")
        else:
            want = FORMAT_MAP.get(p["format"], p["format"])
            row(got["format"] == want, f"property created: {p['name']}", f"format {got['format']} (wanted {want}), key {got['key']}")
    for nm, opts in exp["options"].items():
        key = (added_props.get(nm) or {}).get("key")
        have = set(after["tags"].get(key, [])) if key else set()
        row(set(opts) <= have, f"options on {nm}", f"have {sorted(have)}; wanted {opts}")
    type_names = {t["name"] for t in exp["types"]}
    for o in exp["objects"]:
        hits = by_name.get(o["name"], [])
        if not hits:
            row(False, f"object created: {o['name']}", "NOT created")
            continue
        h = hits[0]
        row(len(hits) == 1, f"object created once: {o['name']}", f"{len(hits)} copies" if len(hits) != 1 else "")
        row(h["type_name"] == o["type"] or (o["type"] in type_names and h["type_name"] == o["type"]), f"object type: {o['name']}", f"is {h['type_name']!r}, bundle says {o['type']!r}")
        for relk, targets in o["relations"].items():
            tid = {t: (by_name.get(t) or [{}])[0].get("id") for t in targets}
            linked = []
            for v in h["properties"].values():
                if isinstance(v, list):
                    linked += v
            row(all(tid[t] and tid[t] in linked for t in targets), f"relation resolved: {o['name']} -> {targets}", "")
        if o["type"] == "Query":
            verdict = "INFO"
            detail = f"bundle source types {o['query_types']}; verify with: inspect --name \"{o['name']}\" (or pass --space to check automatically)"
            if a.space:
                st, full = Api().call("GET", f"/v1/spaces/{a.space}/objects/{h['id']}")
                blob = json.dumps(full)
                tkeys = [(added_types.get(n) or {}) for n in o["query_types"]]
                seen = st == 200 and all(t and (t.get("id") in blob or t.get("key") in blob) for t in tkeys)
                verdict = "PASS" if seen else "FAIL"
                detail = ("source type found in the object's API record" if seen else
                          "source type NOT visible in the API record (could be an API limitation: confirm in the app)")
            row(verdict, f"query source resolves: {o['name']}", detail)
        if o["type"] == "Collection":
            row("INFO", f"collection exists: {o['name']}", f"expects members {o['collection_items']}; verify with inspect")
    expected_objs = {o["name"] for o in exp["objects"]}
    extras = [o["name"] for o in added_objs if o["name"] not in expected_objs]
    print(f"{'':5}{'check':62} detail")
    for ok, what, detail in rows:
        print(f"{ok:5}{what[:61]:62} {detail}")
    print(f"\nadded but not in the bundle: types {[n for n in added_types if n not in type_names] or 'none'}, "
          f"properties {[n for n in added_props if n not in {p['name'] for p in exp['properties']}] or 'none'}, objects {extras or 'none'}")
    fails = [r for r in rows if r[0] == "FAIL"]
    print(f"\n{sum(r[0] == 'PASS' for r in rows)} passed, {len(fails)} failed, {sum(r[0] == 'INFO' for r in rows)} need a manual look.")
    return 1 if fails else 0


# -------------------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out-dir", default="anytype-probe-runs")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("ping")
    sub.add_parser("spec")
    s = sub.add_parser("snapshot"); s.add_argument("--space", required=True); s.add_argument("--out", required=True)
    s = sub.add_parser("diff"); s.add_argument("before"); s.add_argument("after")
    s = sub.add_parser("inspect"); s.add_argument("--space", required=True); s.add_argument("--name", required=True)
    s = sub.add_parser("write-probe"); s.add_argument("--space", required=True); s.add_argument("--yes-write", action="store_true")
    s.add_argument("--keep", action="store_true"); s.add_argument("--allow-any-space", action="store_true")
    s = sub.add_parser("query-probe"); s.add_argument("--space", required=True); s.add_argument("--yes-write", action="store_true")
    s.add_argument("--keep", action="store_true"); s.add_argument("--allow-any-space", action="store_true")
    s = sub.add_parser("import-check"); s.add_argument("--space"); s.add_argument("--bundle", required=True); s.add_argument("--before", required=True); s.add_argument("--after", required=True)
    a = ap.parse_args()
    if a.cmd in ("diff",):
        return cmd_diff(None, a)
    if a.cmd == "import-check":
        return cmd_import_check(None, a)
    api = Api()
    return {"ping": cmd_ping, "spec": cmd_spec, "snapshot": cmd_snapshot, "inspect": cmd_inspect, "write-probe": cmd_write_probe, "query-probe": cmd_query_probe}[a.cmd](api, a)


if __name__ == "__main__":
    sys.exit(main())
