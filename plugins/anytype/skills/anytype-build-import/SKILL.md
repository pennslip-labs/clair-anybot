---
name: anytype-build-import
description: This skill should be used when the user wants new Anytype content, types or properties created from a structured AnyBlock v2 bundle, either written directly into their write space through the API or packaged as an import zip. Also used when the anytype-update-records or anytype-design-types skill hands off to it. Trigger phrases include "build this in Anytype", "create these objects in my space", "make an import file for Anytype", "generate an AnyBlock bundle", "apply this bundle".
version: '0.2.0'
---

# Build an AnyBlock bundle, then apply it or import it

New content is described once, as an AnyBlock v2 authoring bundle, and delivered one of two ways:

- **Direct apply (default when a write space is configured).** `scripts/apply_bundle.py` creates the properties, types, objects, relations and collections in the user's write space through the API, in dependency order, reading each stage back before starting the next.
- **Import zip.** `scripts/package_bundle.py` zips the bundle for Anytype's own importer. Use it when the user asks for it, when no key or write space is available, or when the bundle needs something the API does not express (see "What direct apply does not do").

## Hard rules

- Build content only through `apply_bundle.py` or the import zip. Do not create types, properties or objects by calling the Anytype tools one at a time: earlier runs that did this created properties and queries but not the types they pointed at, because nothing enforced order or checked results.
- Writes go only to the write space (plugin setting `write_space_id`, passed to scripts as `ANYTYPE_WRITE_SPACE_ID`, or the one space a scoped key can see). The script refuses anything else. Never try to get around that refusal.
- Never ask for, print or log the API key. The plugin's SessionStart hook passes it from the plugin settings to the scripts. If a script says there is no key, tell the user to set "Anytype API key" in the plugin settings and restart the session, or export `ANYTYPE_API_KEY`.
- Read tools (list spaces, types, properties, search, get object) are always fine.

## Workflow

1. **Understand and audit.** Pin down what to create. Read the write space's existing types and properties with read-only tools so the bundle reuses what exists. Read `references/builtin-vocabulary.md` for built-in names.
2. **Plan and confirm.** Show a compact table of what will be created and what is reused. Wait for a yes.
3. **Author the bundle** in a new working folder (for example `anytype-bundle-<topic>/`, never inside the plugin) following `references/authoring-guide.md` and the example in `references/example-habit-tracker/`.
4. **Validate.** `python3 scripts/validate_bundle.py <bundle>`. Fix every error and rerun. Install `jsonschema` if it is missing. Never claim a check that was not run.
5. **Dry run.** `python3 scripts/apply_bundle.py <bundle>` writes nothing. It prints what would be created or reused, any conflict (for example a property that exists with a different format), and what it does not apply. Resolve conflicts before going on.
6. **Apply.** After the user confirms the dry run, `python3 scripts/apply_bundle.py <bundle> --apply`. Read the whole table, not just the last line:
   - `STOP` at a gate means a stage did not verify and nothing after it was written. Report exactly what is missing and offer `--rollback` (it deletes only what this run created) or a retry after fixing the cause.
   - `FAILED`, `MISMATCH`, `NOT ATTACHED`, `NOT ADDED` and similar rows are real problems. Report each one. Never summarise a run with problems as a success.
   - A rerun is safe: objects from an earlier run are recognised through the state file, existing types and properties are reused, and same-name objects are skipped unless `--allow-duplicates` is given.
7. **Report** what was created (counts and names), the problems, the gaps below, the report file path, and the request shapes that worked (they feed the calibration ledger).

## What direct apply does not do

It reports these at the end of every run. They are gaps because no documented API route was found, not because they were proven impossible; `query-probe` in the `anytype-api-probe` skill tests the query and view questions. If any matter to the user, offer the import zip for those parts:

- Type views (the `dataview` blocks of a type document), templates, and sidebar widgets.
- A query's source: the Query object is created but its source is not set. Set it in the app, or use the import zip. Reading views and view contents through the API is supported.
- Block types with no Markdown form (dataview, table, bookmark, link, embed, columns) are dropped from object bodies; inline links and mentions are flattened to plain text.
- It only creates. It never edits, renames or deletes existing objects, types or properties, except `--rollback` on its own work.

## Import zip route

1. `python3 scripts/package_bundle.py <bundle> <name>.zip` (validates first; the zip must be a new file outside the bundle).
2. Send the zip with SendUserFile, and also save it to a connected folder if there is one.
3. The user imports it in the desktop app (Space Settings, then Import, then Any-Block; labels vary by version), or asks Claude to do it with computer use (load the `computer-use` skill, work in the Anytype app, confirm the space before pressing import).
4. Afterwards, check the space with read-only tools and report what was found.
5. If the importer rejects the zip, convert with the official AnyBlock CLI (Go 1.25.7 or newer, clone of `github.com/anyproto/any-block`): `go run ./cmd/anyblock to-v1 -in <bundle> -out <name>-native.zip -zip`, and import that.

## Observed behaviour

Everything above about the API and the importer is an expectation until tested. `../anytype-api-probe/references/verified-behaviour.md` records what was observed on a real Anytype app. Where a row is CONFIRMED or REFUTED, follow it over this skill's wording and say which you relied on.
