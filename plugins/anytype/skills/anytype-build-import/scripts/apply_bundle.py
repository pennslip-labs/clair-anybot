#!/usr/bin/env python3
"""Create the contents of an AnyBlock authoring bundle directly in an Anytype space through the REST API.

  python3 apply_bundle.py BUNDLE_DIR                 plan only (nothing is written)
  python3 apply_bundle.py BUNDLE_DIR --apply         write to the space
  python3 apply_bundle.py BUNDLE_DIR --rollback      delete what a previous --apply created (uses the state file)

Order matters and is enforced: properties, then types, then objects, then relations, collections and queries.
Each stage is read back from the space before the next one starts, so a type that failed to create stops the run
instead of leaving objects or queries that point at nothing.

Safety
  * Writes only to ONE space: ANYTYPE_WRITE_SPACE_ID (the plugin's write_space_id setting), or, when that is empty,
    the single space the API key can see. Anything else is refused.
  * Existing types and properties are reused, never overwritten, and a property that exists with a different
    format is a conflict. Objects already created by an earlier run (state file) or with the same name and type
    are skipped unless --allow-duplicates.
  * Only what this tool created is ever deleted by --rollback.

What direct apply does not do (no documented API route found, so unverified rather than proven impossible) is listed at
the end of every run: type views, templates, widgets, query sources. Use the import route when those matter.
"""
import argparse
import datetime
import json
import os
import re
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from anytype_client import Api, die, msg_of, deep_get  # noqa: E402

LAYOUT_MAP = {"basic": "basic", "profile": "profile", "todo": "action", "note": "note"}
SKIP_BLOCKS = {"dataview", "table", "bookmark", "link", "embed", "row", "column", "table_of_contents"}
NAME_ONLY = {"Name", "Description", "Favorited"}


# ------------------------------------------------------------------- bundle model
def load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def read_bundle(root):
    index = load(os.path.join(root, "index.json"))
    declared = []
    pp = os.path.join(root, "properties.json")
    if os.path.isfile(pp):
        for p in load(pp).get("properties", []):
            declared.append({"name": p.get("property") or p.get("name"), "format": p.get("format"),
                             "options": [o if isinstance(o, dict) else {"name": o} for o in p.get("options", [])]})
    docs = []
    for d, dirs, files in os.walk(root):
        dirs[:] = [x for x in dirs if not x.startswith(".")]
        for fn in sorted(files):
            rel = os.path.relpath(os.path.join(d, fn), root)
            if fn.endswith(".json") and rel not in ("index.json", "properties.json") and not fn.startswith("."):
                docs.append(load(os.path.join(d, fn)))
    types = [d for d in docs if d.get("kind") == "object_type"]
    templates = [d for d in docs if d.get("kind") == "template"]
    objects = [d for d in docs if d.get("kind") not in ("object_type", "template")]
    inline = []
    for t in types:
        for pd in (t.get("type_settings") or {}).get("property_definitions", []) or []:
            if "format" in pd and (pd.get("property") or pd.get("name")) not in [x["name"] for x in declared + inline]:
                inline.append({"name": pd.get("property") or pd.get("name"), "format": pd["format"], "options": []})
    return index, declared + inline, types, templates, objects


def slug(s):
    return re.sub(r"[^a-z0-9]+", "_", s.lower()).strip("_")


# ------------------------------------------------------------------ blocks -> markdown
def inline_md(text):
    text = re.sub(r"<mention object_id=\"[^\"]*\">(.*?)</mention>", r"\1", text)
    text = re.sub(r"<font [^>]*>(.*?)</font>", r"\1", text)
    text = re.sub(r"</?u>", "", text)
    text = re.sub(r"\[([^\]]*)\]\(anytype://object\?objectId=[^)]*\)", r"\1", text)
    return text


def blocks_to_md(blocks):
    out, skipped, counters, prev = [], [], {}, None
    for b in blocks or []:
        t, ind = b.get("type"), "  " * int(b.get("indent", 0))
        if t in SKIP_BLOCKS:
            skipped.append(t)
            continue
        txt = inline_md(b.get("text", ""))
        if t == "numbered_list_item":
            lvl = int(b.get("indent", 0))
            counters[lvl] = counters.get(lvl, 0) + 1 if prev == "numbered_list_item" else 1
            line = f"{ind}{counters[lvl]}. {txt}"
        else:
            counters = {}
            if t and t.startswith("heading_"):
                line = "#" * int(t[-1]) + " " + txt
            elif t == "bulleted_list_item" or (t or "").startswith("toggle"):
                line = f"{ind}- {txt}"
            elif t == "checkbox":
                line = f"{ind}- [{'x' if b.get('checked') else ' '}] {txt}"
            elif t == "quote":
                line = "> " + txt
            elif t == "callout":
                line = "> " + ((b.get("icon") or {}).get("emoji", "") + " " if b.get("icon") else "") + txt
            elif t == "code":
                line = f"```{b.get('language', '')}\n{b.get('text', '')}\n```"
            elif t == "divider":
                line = "---"
            else:
                line = ind + txt
        listy = t in ("bulleted_list_item", "numbered_list_item", "checkbox") or (t or "").startswith("toggle")
        sep = "\n" if (listy and prev == t) else "\n\n"
        out.append((sep if out else "") + line)
        prev = t
    return "".join(out), skipped


# ----------------------------------------------------------------- API step runner
class Runner:
    def __init__(self, api, dry):
        self.api, self.dry, self.calls, self.winner = api, dry, [], {}

    def try_(self, kind, method, path, variants, ok=(200, 201)):
        """Try body variants in order (last winner first). Returns (success, json)."""
        order = sorted(variants, key=lambda v: 0 if v[0] == self.winner.get(kind) else 1)
        tries, js = [], None
        for label, body in order:
            time.sleep(0.2)
            st, js = self.api.call(method, path, body)
            good = st in ok
            tries.append({"variant": label, "http": st, **({} if good else {"error": msg_of(js), "request": body})})
            if good:
                self.winner[kind] = label
                self.calls.append({"kind": kind, "path": path, "tries": tries})
                return True, js
        self.calls.append({"kind": kind, "path": path, "tries": tries})
        return False, js


def prop_value_entries(fmt, key, value, tag_ids, by="typed"):
    """Candidate request entries for one property value. `by` selects the shape."""
    if by == "value":
        return {"key": key, "value": value}
    if fmt in ("select", "multi_select"):
        names = value if isinstance(value, list) else [value]
        vals = [tag_ids.get((key, n), n) for n in names] if by == "typed" else names
        return {"key": key, "select": vals[0]} if fmt == "select" else {"key": key, "multi_select": vals}
    if fmt == "objects":
        return {"key": key, "objects": value}
    if fmt in ("text", "number", "checkbox", "date", "url", "email", "phone", "files"):
        return {"key": key, fmt: value}
    return {"key": key, "text": value}


# ----------------------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("bundle")
    ap.add_argument("--space", help="space id, or 'auto'; must match the write space")
    ap.add_argument("--apply", action="store_true", help="actually write (default is a plan only)")
    ap.add_argument("--rollback", action="store_true", help="delete what a previous --apply created")
    ap.add_argument("--allow-duplicates", action="store_true")
    ap.add_argument("--state", help="state file (default: <bundle>.apply-state.json beside the bundle)")
    ap.add_argument("--out-dir", default="anytype-apply-runs")
    a = ap.parse_args()
    root = os.path.abspath(a.bundle)
    if not os.path.isdir(root):
        die("Bundle directory not found.")
    state_path = a.state or root.rstrip(os.sep) + ".apply-state.json"
    state = load(state_path) if os.path.isfile(state_path) else {"properties": {}, "types": {}, "objects": {}, "space": None}

    # validate first
    rc = subprocess.call([sys.executable, os.path.join(HERE, "validate_bundle.py"), root], stdout=subprocess.DEVNULL if a.rollback else None)
    if rc != 0 and not a.rollback:
        die("The bundle does not validate. Fix the errors above first.", 1)

    api = Api()
    st, spaces, js = api.spaces()
    if st != 200:
        die(f"Cannot list spaces: HTTP {st} {msg_of(js)}. Is Anytype running and the key valid?", 1)
    ids = {s["id"]: s.get("name") for s in spaces}
    req = a.space if a.space and a.space != "auto" else None
    if api.write_space and req and req != api.write_space:
        die(f"Refusing: --space {req} differs from the configured write space {api.write_space}.")
    sid = req or api.write_space or (next(iter(ids)) if len(ids) == 1 else None)
    if not sid:
        die("Cannot tell which space to write to. Set the plugin's write_space_id (or ANYTYPE_WRITE_SPACE_ID), "
            f"or use a key that sees only one space. The key sees {len(ids)} spaces.")
    if sid not in ids:
        die(f"The API key cannot see space {sid}.")
    if not (api.write_space == sid or len(ids) == 1):
        die("Refusing to write: configure write_space_id (or ANYTYPE_WRITE_SPACE_ID) so the target space is deliberate.")
    if state.get("space") and state["space"] != sid:
        die("The state file belongs to a different space. Use a different --state or bundle.")
    state["space"] = sid
    base = f"/v1/spaces/{sid}"
    print(f"Target space: {ids[sid]} ({sid})  mode: {'ROLLBACK' if a.rollback else 'APPLY' if a.apply else 'PLAN ONLY'}")

    def save_state():
        with open(state_path, "w", encoding="utf-8") as f:
            json.dump(state, f, indent=1)

    run = Runner(api, not a.apply)
    report = {"space": sid, "started": datetime.datetime.now().isoformat(timespec="seconds"), "rows": [], "gaps": []}

    def row(step, item, result, note=""):
        report["rows"].append({"step": step, "item": item, "result": result, "note": note})

    # ------------------------------------------------------------------ rollback
    if a.rollback:
        for kind, path in (("objects", "/objects/"), ("types", "/types/"), ("properties", "/properties/")):
            for name, rec in list(state[kind].items()):
                if not rec.get("created"):
                    continue
                time.sleep(0.2)
                s, j = api.call("DELETE", base + path + rec["id"])
                ok = s in (200, 204, 404)
                row("rollback " + kind[:-1], name, "deleted" if ok else "FAILED", "" if ok else f"HTTP {s}: {msg_of(j)}")
                if ok:
                    del state[kind][name]
        save_state()
        return finish(report, a, run, state_path)

    # --------------------------------------------------------------- read the space
    _, props_now, _ = api.paged("GET", base + "/properties")
    _, types_now, _ = api.paged("GET", base + "/types")
    P = {str(p["name"]).lower(): p for p in props_now}
    T_name = {str(t["name"]).lower(): t for t in types_now}
    T_key = {t["key"]: t for t in types_now}
    index, declared, types, templates, objects = read_bundle(root)

    # --------------------------------------------------------------------- plan
    conflicts = []
    plan_props = []
    for d in declared:
        have = P.get(str(d["name"]).lower())
        if have and have.get("format") != d["format"]:
            conflicts.append(f"property {d['name']!r} exists with format {have.get('format')!r}, bundle wants {d['format']!r}")
        plan_props.append((d, have))
    declared_names = {str(d["name"]).lower() for d in declared}
    bundle_types = {str((t.get("properties") or {}).get("Name", "")).lower() for t in types}
    for t in types:
        for pd in (t.get("type_settings") or {}).get("property_definitions", []) or []:
            nm = str(pd.get("property") or pd.get("name")).lower()
            if nm not in declared_names and nm not in P:
                conflicts.append(f"type {(t.get('properties') or {}).get('Name')!r} uses property {nm!r}, which neither exists in the space nor is declared")
    for o in objects:
        if str(o.get("type", "")).lower() not in T_name and str(o.get("type", "")).lower() not in bundle_types:
            conflicts.append(f"object {(o.get('properties') or {}).get('Name')!r}: type {o.get('type')!r} is neither in the space nor in the bundle")
        for k in (o.get("properties") or {}):
            if k not in NAME_ONLY and k.lower() not in declared_names and k.lower() not in P:
                conflicts.append(f"object {(o.get('properties') or {}).get('Name')!r}: property {k!r} does not exist in the space and is not declared")
    for c in conflicts:
        row("conflict", c, "CONFLICT")
    if conflicts:
        save_state()
        return finish(report, a, run, state_path)

    for d, have in plan_props:
        row("property", f"{d['name']} [{d['format']}]", "reuse" if have else "would create" if not a.apply else "pending")
    for t in types:
        nm = (t.get("properties") or {}).get("Name")
        have = T_key.get(t.get("internal_key")) or T_name.get(str(nm).lower())
        row("type", nm, "reuse" if have else "would create" if not a.apply else "pending")
        views = [b for b in t.get("blocks", []) if b.get("type") == "dataview"]
        if views:
            report["gaps"].append(f"type {nm!r}: dataview views are not applied: no documented API route to write views was found ({len(views)} dataview block(s) skipped; see ledger D7/D9)")
    for t in templates:
        report["gaps"].append(f"template {(t.get('properties') or {}).get('Name')!r}: templates are not applied: no documented API route to create templates was found")
    if index.get("widgets"):
        report["gaps"].append("index.json widgets: sidebar widgets are not applied: no documented API route was found")
    for o in objects:
        nm = (o.get("properties") or {}).get("Name")
        row("object", f"{nm} ({o.get('type')})", "would create" if not a.apply else "pending")
        if o.get("query_source"):
            report["gaps"].append(f"query {nm!r}: the object is created, but its source (types {o['query_source'].get('types')}) is not set: no documented API route (run query-probe to test, ledger D7)")
    if not a.apply:
        return finish(report, a, run, state_path)

    # ------------------------------------------------------------ stage 1: properties
    report["rows"] = [r for r in report["rows"] if r["result"] != "pending"]
    tag_ids = {}
    for d, have in plan_props:
        nm = d["name"]
        rec = state["properties"].get(nm)
        if have:
            state["properties"].setdefault(nm, {"id": have["id"], "key": have["key"], "format": have["format"], "created": False})
            row("property", nm, "reused", f"key {have['key']}")
            continue
        if rec:
            row("property", nm, "already created by an earlier run")
            continue
        ok, js = run.try_("create property", "POST", base + "/properties", [("name+format", {"name": nm, "format": d["format"]})])
        if not ok:
            row("property", nm, "FAILED", msg_of(js))
            continue
        pid, key = deep_get(js, ("id",)), deep_get(js, ("key",)) or slug(nm)
        state["properties"][nm] = {"id": pid, "key": key, "format": d["format"], "created": True}
        row("property", nm, "created", f"key {key}")
        for opt in d["options"]:
            ok, jo = run.try_("create option", "POST", base + f"/properties/{pid}/tags",
                              [("name+color", {"name": opt["name"], **({"color": opt["color"]} if opt.get("color") else {})}),
                               ("name only", {"name": opt["name"]})])
            row("option", f"{nm}: {opt['name']}", "created" if ok else "FAILED", "" if ok else msg_of(jo))
        save_state()
    # gate A: read back
    _, props_now, _ = api.paged("GET", base + "/properties")
    P = {str(p["name"]).lower(): p for p in props_now}
    missing = [d["name"] for d in declared if str(d["name"]).lower() not in P]
    if missing:
        row("gate", "properties verified in the space", "STOP", f"missing after creation: {missing}. Nothing else was written.")
        save_state()
        return finish(report, a, run, state_path)
    row("gate", "properties verified in the space", "ok")
    for d in declared:
        if d["format"] in ("select", "multi_select"):
            key = P[str(d["name"]).lower()]["key"]
            _, tg, _ = api.paged("GET", base + f"/properties/{P[str(d['name']).lower()]['id']}/tags")
            for t in tg:
                tag_ids[(key, t.get("name"))] = t.get("id")

    # ---------------------------------------------------------------- stage 2: types
    for t in types:
        nm = (t.get("properties") or {}).get("Name")
        key = t.get("internal_key")
        ts = t.get("type_settings") or {}
        defs = [pd.get("property") or pd.get("name") for pd in ts.get("property_definitions", []) or []]
        plist = [{"key": P[str(n).lower()]["key"], "name": P[str(n).lower()]["name"], "format": P[str(n).lower()]["format"]} for n in defs]
        have = T_key.get(key) or T_name.get(str(nm).lower())
        if have:
            state["types"].setdefault(nm, {"id": have["id"], "key": have["key"], "created": False})
            row("type", nm, "reused", f"key {have['key']}")
            continue
        icon = {"format": "emoji", "emoji": (t.get("icon") or {}).get("emoji", "📄")}
        body = {"key": key, "name": nm, "plural_name": ts.get("plural_name") or nm, "layout": LAYOUT_MAP.get(ts.get("layout", "basic"), "basic"), "icon": icon, "properties": plist}
        nokey = {k: v for k, v in body.items() if k != "key"}
        ok, js = run.try_("create type", "POST", base + "/types", [
            ("key+properties+icon", body),
            ("no icon", {k: v for k, v in body.items() if k != "icon"}),
            ("no key", nokey),
            ("properties by key only", {**body, "properties": [{"key": p["key"]} for p in plist]}),
            ("without properties", {k: v for k, v in body.items() if k != "properties"}),
        ])
        if not ok:
            row("type", nm, "FAILED", msg_of(js))
            continue
        state["types"][nm] = {"id": deep_get(js, ("id",)), "key": deep_get(js, ("key",)) or key, "created": True}
        row("type", nm, "created", f"key {state['types'][nm]['key']}; variant: {run.winner['create type']}")
        save_state()
    # gate B: read back
    _, types_now, _ = api.paged("GET", base + "/types")
    T_key = {t_["key"]: t_ for t_ in types_now}
    T_name = {str(t_["name"]).lower(): t_ for t_ in types_now}
    absent = [(t.get("properties") or {}).get("Name") for t in types if str((t.get("properties") or {}).get("Name")).lower() not in T_name]
    if absent:
        row("gate", "types verified in the space", "STOP", f"missing after creation: {absent}. No objects, collections or queries were created.")
        save_state()
        return finish(report, a, run, state_path)
    row("gate", "types verified in the space", "ok")
    for t in types:  # check property attachment, repair if possible
        nm = (t.get("properties") or {}).get("Name")
        live = T_name[str(nm).lower()]
        have_keys = {p.get("key") for p in live.get("properties") or []}
        want = [P[str(pd.get("property") or pd.get("name")).lower()] for pd in (t.get("type_settings") or {}).get("property_definitions", []) or []]
        lacking = [w for w in want if w["key"] not in have_keys]
        if lacking and state["types"].get(nm, {}).get("created"):
            allp = [{"key": p["key"], "name": p.get("name"), "format": p.get("format")} for p in live.get("properties") or []] + \
                   [{"key": w["key"], "name": w["name"], "format": w["format"]} for w in lacking]
            ok, js = run.try_("attach properties to type", "PATCH", base + f"/types/{live['id']}", [("properties: full list", {"properties": allp})])
            row("type properties", nm, "attached" if ok else "NOT ATTACHED", "" if ok else f"{[w['name'] for w in lacking]}: {msg_of(js)}")

    # -------------------------------------------------------------- stage 3: objects
    def type_key_for(name):
        return (T_name.get(str(name).lower()) or {}).get("key")

    ordinary = [o for o in objects if o.get("type") not in ("Collection", "Query")]
    special = [o for o in objects if o.get("type") in ("Collection", "Query")]
    created_ids = {}
    for o in ordinary + special:
        pr = o.get("properties") or {}
        nm = pr.get("Name")
        rec = state["objects"].get(o["id"])
        if rec:
            created_ids[o["id"]] = rec["id"]
            row("object", nm, "already created by an earlier run")
            continue
        tk = type_key_for(o.get("type"))
        if not tk:
            row("object", nm, "FAILED", f"type {o.get('type')!r} not found in the space")
            continue
        if not a.allow_duplicates:
            _, hits, _ = api.paged("POST", base + "/search", {"query": nm})
            same = [h for h in hits if h.get("name") == nm and (h.get("type") or {}).get("key") == tk]
            if same:
                created_ids[o["id"]] = same[0]["id"]
                state["objects"][o["id"]] = {"id": same[0]["id"], "name": nm, "created": False}
                row("object", nm, "skipped (same name and type already exist)", "use --allow-duplicates to create anyway")
                continue
        body_md, skipped = blocks_to_md(o.get("blocks"))
        if skipped:
            report["gaps"].append(f"object {nm!r}: block types not expressible through the API were skipped: {sorted(set(skipped))}")
        values = [(k, v) for k, v in pr.items() if k not in NAME_ONLY and P.get(k.lower()) and P[k.lower()]["format"] != "objects"]

        def entries(by):
            return [prop_value_entries(P[k.lower()]["format"], P[k.lower()]["key"], v, tag_ids, by) for k, v in values]

        base_body = {"type_key": tk, "name": nm, "body": body_md}
        if pr.get("Description"):
            base_body["description"] = pr["Description"]
        if (o.get("icon") or {}).get("emoji"):
            base_body["icon"] = {"format": "emoji", "emoji": o["icon"]["emoji"]}
        variants = []
        if values:
            variants += [("typed values, option ids", {**base_body, "properties": entries("typed")}),
                         ("typed values, option names", {**base_body, "properties": entries("names")}),
                         ("key/value pairs", {**base_body, "properties": entries("value")})]
        variants.append(("no properties" if values else "plain", base_body))
        okind = "create object (with values)" if values else "create object (plain)"
        ok, js = run.try_(okind, "POST", base + "/objects", variants)
        if not ok:
            row("object", nm, "FAILED", msg_of(js))
            continue
        oid = deep_get(js, ("id",))
        created_ids[o["id"]] = oid
        state["objects"][o["id"]] = {"id": oid, "name": nm, "created": True}
        note = f"variant: {run.winner[okind]}"
        if values and run.winner[okind] == "no properties":
            ok2, _ = run.try_("set properties", "PATCH", base + f"/objects/{oid}",
                              [("typed values, option ids", {"properties": entries("typed")}),
                               ("typed values, option names", {"properties": entries("names")}),
                               ("key/value pairs", {"properties": entries("value")})])
            note += "; properties set afterwards" if ok2 else "; PROPERTIES NOT APPLIED"
        row("object", nm, "created", note)
        save_state()

    # relations (second pass)
    for o in objects:
        pr = o.get("properties") or {}
        rels = [(k, v) for k, v in pr.items() if k not in NAME_ONLY and P.get(k.lower()) and P[k.lower()]["format"] == "objects"]
        if not rels or o["id"] not in created_ids:
            continue
        ents, bad = [], []
        for k, v in rels:
            targets = [created_ids.get(i) or (state["objects"].get(i) or {}).get("id") for i in v]
            if not all(targets):
                bad.append(k)
                continue
            ents.append({"key": P[k.lower()]["key"], "objects": targets})
        if ents:
            ok, js = run.try_("set relations", "PATCH", base + f"/objects/{created_ids[o['id']]}",
                              [("typed values", {"properties": ents}), ("key/value pairs", {"properties": [{"key": e["key"], "value": e["objects"]} for e in ents]})])
            row("relation", f"{pr.get('Name')}: {[k for k, _ in rels]}", "set" if ok else "FAILED", "" if ok else msg_of(js))
        for k in bad:
            row("relation", f"{pr.get('Name')}: {k}", "FAILED", "a target object was not created")

    # collections and queries
    for o in special:
        pr = o.get("properties") or {}
        nm = pr.get("Name")
        oid = created_ids.get(o["id"])
        if not oid:
            continue
        if o.get("type") == "Collection" and o.get("collection_items"):
            members = [created_ids.get(i) for i in o["collection_items"]]
            if not all(members):
                row("collection", nm, "PARTIAL", "some members were not created")
                members = [m for m in members if m]
            ok, js = run.try_("add collection members", "POST", base + f"/lists/{oid}/objects",
                              [("objects", {"objects": members}), ("object_ids", {"object_ids": members})])
            row("collection", nm, "members added" if ok else "MEMBERS NOT ADDED", f"{len(members)} object(s)" if ok else msg_of(js))
        if o.get("type") == "Query":
            row("query", nm, "created without a source", f"wanted types {o['query_source'].get('types') if o.get('query_source') else []}; set the source in the app or use the import route")

    # ------------------------------------------------------------- final read-back
    for o in objects:
        oid = created_ids.get(o["id"])
        if not oid:
            continue
        s, js = api.call("GET", base + f"/objects/{oid}")
        got = js.get("object", js) if isinstance(js, dict) else {}
        same_name = got.get("name") == (o.get("properties") or {}).get("Name")
        same_type = (got.get("type") or {}).get("key") == type_key_for(o.get("type"))
        have = {p.get("key"): p for p in got.get("properties") or []}
        missing_props = [k for k, v in (o.get("properties") or {}).items()
                         if k not in NAME_ONLY and P.get(k.lower()) and v not in (None, "", []) and P[k.lower()]["key"] not in have]
        ok = s == 200 and same_name and same_type and not missing_props
        row("verify", (o.get("properties") or {}).get("Name"), "ok" if ok else "MISMATCH",
            "" if ok else f"HTTP {s}; name ok={same_name}; type ok={same_type}; properties not read back: {missing_props}")
    save_state()
    return finish(report, a, run, state_path)


def finish(report, a, run, state_path):
    bad_words = ("FAILED", "CONFLICT", "STOP", "MISMATCH", "NOT APPLIED", "NOT ADDED", "NOT ATTACHED", "PARTIAL")
    print(f"\n{'step':18}{'item':52}{'result':30}note")
    for r in report["rows"]:
        print(f"{r['step'][:17]:18}{str(r['item'])[:51]:52}{r['result'][:29]:30}{r['note'][:110]}")
    if report["gaps"]:
        print("\nNot applied by direct apply (no documented API route found; use the import route if these matter):")
        for g in sorted(set(report["gaps"])):
            print("  -", g)
    if run.winner:
        print("\nRequest shapes that worked this run:", json.dumps(run.winner))
    report["winning_shapes"] = run.winner
    report["calls"] = run.calls
    os.makedirs(a.out_dir, exist_ok=True)
    fn = os.path.join(a.out_dir, "apply-report-" + datetime.datetime.now().strftime("%Y%m%d-%H%M%S") + ".json")
    with open(fn, "w", encoding="utf-8") as f:
        json.dump(report, f, indent=1, ensure_ascii=False)
    print(f"\nFull report (every attempt, no key): {fn}" + (f"\nState file: {state_path}" if os.path.isfile(state_path) else ""))
    failed = [r for r in report["rows"] if any(w in r["result"] for w in bad_words)]
    print(f"{len(failed)} problem(s)." if failed else "No problems.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
