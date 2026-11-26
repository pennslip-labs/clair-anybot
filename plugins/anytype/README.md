# Anytype Plugin

Work with your Anytype knowledge base from Claude. Reads go through the Anytype API. New content, types and properties are described as an **AnyBlock v2 bundle** and then either created **directly** in your designated write space through the API (properties, then types, then objects, each stage read back before the next), or packaged as an **import zip** for Anytype's own importer.

## What it does

| Skill | Use it to |
|---|---|
| `anytype-summarize` | Summarize a space, a topic, an object, or recent activity (read-only) |
| `anytype-update-records` | Create objects (notes, tasks, contacts, any type) directly, and make confirmed edits |
| `anytype-design-types` | Design types, properties and tag options and create them directly (views and templates via the import zip) |
| `anytype-build-import` | The shared workflow: author the bundle, validate it, then apply it directly or package the zip |
| `anytype-api-probe` | Developer tool: run test calls against a scratch space and check what an import really created, then calibrate the plugin from the results |
| `anytype-setup` | Get an API key, connect, and troubleshoot |

## How direct apply works

1. Claude audits your write space (read-only) and shows a plan; you approve it.
2. Claude writes the bundle and validates it against the bundled authoring schemas.
3. A dry run shows what would be created or reused, conflicts, and what it does not apply. You confirm.
4. `apply_bundle.py --apply` creates properties and options, checks them, creates types, checks them, then creates objects, relations and collections, and finally reads every object back. If a stage does not verify, it stops and nothing after it is written. `--rollback` deletes only what that run created.

Direct apply does not set type views, templates, sidebar widgets or a query's source: no documented API route for writing them was found (the API can read views). For those, ask for the import zip: open the space, then Space Settings, then Import, then the Any-Block option (desktop app), or ask Claude to do it through computer use.

## Settings and the key

- **Anytype API key**: use the key you already have, ideally one that can see only your testing space.
- **Write space id**: the only space direct writes may target. Leave it empty only if your key sees a single space. The scripts refuse any other space.
- A SessionStart hook passes these settings to the plugin's scripts as environment variables for the session (Claude Code does not export plugin settings to Bash commands on its own). Restart the session after changing them. If you set `ANYTYPE_API_KEY` in your own shell, that value wins.

## Limits to know

- Direct apply and import both **create**. Changes to existing objects go through single, confirmed Anytype tool calls that Claude reads back, and are unverified until tested.
- Direct apply reuses existing types and properties and reports a conflict when a property exists with a different format. It skips objects that already exist with the same name and type.
- The exact API request shapes are not documented well enough to rely on, so the script tries several and records which worked. Run the probe (below) once to settle them.

## Testing and calibrating (for plugin developers)

`anytype-api-probe` ships a standard-library Python script, `scripts/anytype_probe.py`, that talks to your local Anytype API. It can list spaces, snapshot a space, diff snapshots, run creation experiments in a scratch space (it refuses any space whose name does not contain test, scratch, sandbox, probe or playground, and deletes only what it created), check an import against its bundle, and (`query-probe`) test whether the API can create a Query with a working source or write views. `references/test-bundle-import/` is a ready-made bundle with a custom type, properties, a relation, a collection and a query on the new type. Results go into `references/verified-behaviour.md`, which Claude Code uses to edit the other skills to match what Anytype really does. Export `ANYTYPE_API_KEY` in your shell first; the key is never logged.

## Requirements

- The Anytype desktop app (or anytype-cli) running and signed in, with the local API enabled
- Node.js (the read connection runs `npx @anyproto/anytype-mcp`)
- An Anytype API key
- Python 3 with `jsonschema` (for bundle validation)

## Setup

1. In Anytype: App Settings, then API Keys, then Create new. (Or run `npx -y @anyproto/anytype-mcp get-key`.)
2. Enable the plugin and enter the key when prompted (and the write space id). The key is masked and stored in your system credential store, so you only enter it once.
3. Ask Claude to "list my Anytype spaces" to test.

The API address defaults to `http://127.0.0.1:31009`. For anytype-cli, set the "Anytype API address" setting to `http://localhost:31012`.

## Credits

The bundle schemas, example, inline-markup guide and built-in vocabulary are from the AnyBlock project (MIT, Any Association); the licence is in `skills/anytype-build-import/references/LICENSE-any-block.md`. The bundled validator script is a lightweight stand-in for the official `anyblock validate` command.
