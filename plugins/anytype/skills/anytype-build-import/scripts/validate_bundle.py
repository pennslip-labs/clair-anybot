#!/usr/bin/env python3
"""Validate an AnyBlock v2 *authoring* bundle before it is imported into Anytype.

Usage:  python3 validate_bundle.py <bundle-dir>

Checks (stand-in for the official `anyblock validate`, which needs Go):
  1. every .json file validates against the matching authoring JSON Schema
  2. cross-document rules: unique ids, type-<key> ids, resolvable object types,
     property names, object links, entrypoint and widget targets
  3. soft warnings: empty blocks, unknown select options, system-managed properties

Exit code 0 = no errors (warnings allowed), 1 = errors, 2 = usage / environment problem.
Needs: python3 and the `jsonschema` package (pip install jsonschema).
"""
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SCHEMA_DIR = os.path.join(HERE, "..", "references", "schema")
VOCAB = json.load(open(os.path.join(HERE, "builtin_vocabulary.json"), encoding="utf-8"))
RESERVED_WIDGET_TARGETS = {"_favorite", "_recent", "_recent_open", "_set", "_collection", "_all_objects", "_chat", "_bin"}

errors, warnings = [], []


def err(path, msg):
    errors.append(f"{path}: {msg}")


def warn(path, msg):
    warnings.append(f"{path}: {msg}")


def load_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError) as e:
        err(path, f"cannot read as JSON ({e})")
        return None


def walk_blocks(doc):
    for b in doc.get("blocks") or []:
        if isinstance(b, dict):
            yield b


def main():
    if len(sys.argv) != 2 or not os.path.isdir(sys.argv[1]):
        print(__doc__)
        return 2
    try:
        import jsonschema
    except ImportError:
        print("Missing dependency: run `pip install jsonschema` (or `pip install --break-system-packages jsonschema`).")
        return 2
    root = os.path.abspath(sys.argv[1])
    schemas = {k: load_json(os.path.join(SCHEMA_DIR, f"{k}.schema.json")) for k in ("index", "object", "properties")}
    validators = {k: jsonschema.Draft202012Validator(v) for k, v in schemas.items()}

    index_path = os.path.join(root, "index.json")
    props_path = os.path.join(root, "properties.json")
    if not os.path.isfile(index_path):
        print("error: index.json is missing at the bundle root")
        return 1

    # 1. schema validation -----------------------------------------------------
    docs = {}  # relative path -> parsed object document
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if not d.startswith(".")]
        for fn in sorted(filenames):
            if not fn.endswith(".json"):
                continue
            full = os.path.join(dirpath, fn)
            rel = os.path.relpath(full, root)
            data = load_json(full)
            if data is None:
                continue
            kind = "index" if rel == "index.json" else "properties" if rel == "properties.json" else "object"
            if kind == "object" and not rel.startswith(("objects" + os.sep, "types" + os.sep, "templates" + os.sep)):
                warn(rel, "unexpected location; objects belong in objects/, types in types/, templates in templates/")
            for e in sorted(validators[kind].iter_errors(data), key=lambda e: list(e.absolute_path)):
                loc = "/".join(str(p) for p in e.absolute_path) or "(document)"
                err(rel, f"schema: {loc}: {e.message[:300]}")
            if kind == "object":
                docs[rel] = data
    index = load_json(index_path) or {}
    dictionary = load_json(props_path) if os.path.isfile(props_path) else None

    # 2. cross-document checks --------------------------------------------------
    ids = {}
    for rel, d in docs.items():
        i = d.get("id")
        if i is None:
            err(rel, "missing `id` (every authored object needs a unique bundle-local id)")
            continue
        if i in ids:
            err(rel, f"duplicate id {i!r} (also in {ids[i]})")
        ids[i] = rel

    type_docs = {}  # display name -> (rel, doc)
    type_ids = set()
    for rel, d in docs.items():
        if d.get("kind") == "object_type":
            name = (d.get("properties") or {}).get("Name")
            key = d.get("internal_key")
            if not name:
                err(rel, "type document needs properties.Name")
            if key and d.get("id") != f"type-{key}":
                err(rel, f"type id must be 'type-{key}' (found {d.get('id')!r})")
            if name in VOCAB["types"] and not VOCAB["types"][name]["hidden"]:
                err(rel, f"custom type {name!r} collides with a built-in type; use the built-in or pick another name")
            if name in type_docs:
                err(rel, f"duplicate type name {name!r}")
            type_docs[name] = (rel, d)
            type_ids.add(d.get("id"))
        elif str(d.get("id", "")).startswith("type-"):
            err(rel, "ids starting with 'type-' are reserved for type documents")

    builtin_types = {n for n, v in VOCAB["types"].items() if not v["hidden"]}
    builtin_props = VOCAB["properties"]

    declared = {}  # property name -> definition
    for p in (dictionary or {}).get("properties", []):
        nm = p.get("property") or p.get("name")
        if not nm:
            continue
        if nm in builtin_props:
            err("properties.json", f"{nm!r} is a built-in property; do not redeclare it")
        if nm in declared:
            err("properties.json", f"duplicate property {nm!r}")
        declared[nm] = p
    inline = {}
    for name, (rel, d) in type_docs.items():
        for pd in (d.get("type_settings") or {}).get("property_definitions", []) or []:
            nm = pd.get("property") or pd.get("name")
            if not nm:
                continue
            if "format" in pd:  # inline definition
                if nm in declared and declared[nm].get("format") != pd["format"]:
                    err(rel, f"inline definition of {nm!r} disagrees with properties.json")
                inline[nm] = pd
            elif nm not in declared and nm not in builtin_props and nm not in inline:
                err(rel, f"property {nm!r} is used by the type but is not built-in and not declared in properties.json")

    def prop_known(nm):
        return nm in declared or nm in inline or nm in builtin_props

    def prop_options(nm):
        d = declared.get(nm) or inline.get(nm)
        if not d or "options" not in d:
            return None
        return {(o if isinstance(o, str) else o.get("name")) for o in d["options"]}

    def prop_format(nm):
        d = declared.get(nm) or inline.get(nm)
        if d:
            return d.get("format")
        return (builtin_props.get(nm) or {}).get("format")

    for rel, d in docs.items():
        if d.get("kind") == "object_type":
            continue
        t = d.get("type")
        if d.get("kind") == "template" or t is not None:
            if t and t not in builtin_types and t not in type_docs and t not in type_ids:
                err(rel, f"type {t!r} is neither built-in nor defined in types/")
        elif d.get("kind") in (None, "page"):
            warn(rel, "no `type` set; the object will import as a Page")
        nm = (d.get("properties") or {}).get("Name")
        if not nm and d.get("kind") != "template":
            warn(rel, "missing properties.Name (the title)")
        for k, v in (d.get("properties") or {}).items():
            if k in ("Name", "Description", "Favorited"):
                continue
            if not prop_known(k):
                err(rel, f"property {k!r} is not built-in and not declared in properties.json or the type")
                continue
            if k in builtin_props and builtin_props[k]["readonly"]:
                warn(rel, f"{k!r} is system-managed; its value will be ignored")
            f = prop_format(k)
            if f in ("select", "multi_select"):
                if not isinstance(v, list):
                    err(rel, f"{k!r} is {f}: write an array of option names")
                else:
                    opts = prop_options(k)
                    if opts is not None:
                        for o in v:
                            if o not in opts:
                                warn(rel, f"option {o!r} of {k!r} is not declared; Anytype will create it after the declared ones")
            if f == "objects":
                for ref in v if isinstance(v, list) else []:
                    if ref not in ids:
                        err(rel, f"{k!r} references unknown object id {ref!r}")
            if f == "date" and isinstance(v, str) and not re.match(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d+)?Z$", v):
                err(rel, f"{k!r}: dates must be RFC 3339 UTC strings like 2026-01-31T09:00:00Z")
        # blocks
        blocks = list(walk_blocks(d))
        if d.get("kind") not in ("template",) and not blocks:
            warn(rel, "no blocks; give the object some body content")
        for b in blocks:
            if b.get("type") == "link" and b.get("object_id") and b["object_id"] not in ids:
                err(rel, f"link block points at unknown object id {b['object_id']!r}")
            if "children" in b:
                err(rel, "blocks must be a flat array (no `children`)")
            for k in ("id",):
                if k in b:
                    warn(rel, "authoring blocks should omit block ids")
        for ci in d.get("collection_items") or []:
            if ci not in ids:
                err(rel, f"collection_items references unknown id {ci!r}")
        for tname in (d.get("query_source") or {}).get("types", []):
            if tname not in builtin_types and tname not in type_docs and tname not in type_ids:
                err(rel, f"query_source type {tname!r} is unknown")

    # index
    entry = index.get("entrypoint")
    if entry and entry not in ids:
        err("index.json", f"entrypoint {entry!r} is not an object id in this bundle")
    if index.get("homepage") and index["homepage"] not in ids:
        err("index.json", f"homepage {index['homepage']!r} is not an object id in this bundle")
    for i, w in enumerate(index.get("widgets") or []):
        tgt = w.get("target")
        if tgt and tgt not in ids and tgt not in RESERVED_WIDGET_TARGETS:
            err("index.json", f"widgets[{i}].target {tgt!r} does not resolve (a bad target silently drops the widget)")
    for w in warnings:
        print("warning:", w)
    for e in errors:
        print("error:", e)
    n = len(docs)
    if errors:
        print(f"\nFAILED: {len(errors)} error(s), {len(warnings)} warning(s) across {n} object document(s).")
        return 1
    print(f"\nOK: {n} object document(s), {len(warnings)} warning(s). (Plugin validator; not the official anyblock CLI.)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
