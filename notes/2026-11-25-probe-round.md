# Probe round: 2026-11-25 (anytype-cli bot)

**Setup:** anytype-cli v0.5.4 bot at `http://127.0.0.1:31012`, API version header `2025-11-08`. Write space "claude testing grounds" (`lr5sfu`). Plugin v0.5.1 (synced copy, see `plugins/anytype`).
**Routes tested:**
- the plugin's `apply_bundle.py`, which uses the **/v1** REST routes
- the Anytype MCP tools from `@anyproto/anytype-mcp`, which use the **/v2** routes; the served OpenAPI spec lists only /v2
**Artifacts:** `test-runs/2026-11-25-bot/` holds before/after snapshots, the apply reports with every request and response (no key), and the served OpenAPI spec.

The space was restored afterwards. A diff of `before.json` against `final.json` is empty.

## Hidden failures (no error, wrong result)

| # | Route | What happened | Evidence |
|---|---|---|---|
| H1 | MCP create-object | `"abc"` into a number, `"tomorrow"` into a date, and `["not-an-id"]` into an `objects` relation are all stored as-is, with no warning. | read back via get-object |
| H2 | MCP create-type | `property_definitions: [{"property": "zz_probe_scor"}]` (a typo of an existing key) **mints** a new text property `zz_probe_scor`. The schema says `property` is "for one that exists". | dry_run `created.properties` |
| H3 | MCP list-objects / get-query-objects / get-collection-objects | `fields` is silently ignored and rows come back without properties. The MCP client sends `fields[]=x`, which the server ignores. Raw HTTP with `fields=a,b` or a repeated `fields=` works. | curl comparison against `/v2/spaces/lr5sfu/objects` |
| H4 | apply_bundle (/v1) | `POST /v1/spaces/{id}/objects` with `type_key` `collection` or `set` plus a `body` returns **500 "failed to create block" but creates the object**. The script marks the row FAILED and does not record the id. `--rollback` then reports "No problems" and leaves the orphan. | `apply-reports/apply-report-20261125-193744.json`, diff `before` → `after-rollback` |
| H5 | apply_bundle | The variant retry loop sends the next request shape after a failure. Combined with H4, a 500 that still committed could create **duplicates**, one per variant. Not reproduced, but follows from the code (`apply_bundle.py`, object stage). | code reading |
| H6 | apply_bundle | The "Not applied" gap note says "the object is created, but its source … is not set" for the Query, even when the Query row FAILED. | apply output |
| H7 | apply_bundle | `--rollback` deletes the type even when objects it didn't create still use it. A test object was left with type `None` in the snapshot. | `after-rollback.json` |
| H8 | apply_bundle | The state file is written into the plugin folder (`references/test-bundle-import.apply-state.json`), not the working directory. The plugin folder can be a read-only or synced cache. | output "State file: …/plugins/synced/…" |

## Behaves correctly (loud or verified)

- MCP `create-collection`: the members read back correctly. An unknown item id → 400 naming the bad index.
- MCP `create-query` over a type: read-back returns the type's objects in sort order. A sort-key typo → 400 with "did you mean". The response warns when there's no filter.
- MCP `create-type` with a name that's already taken → 400 that names the existing type.
- MCP `delete-property` / `delete-type` dry runs warn how many objects and types are affected.
- MCP `create-object` with `type: collection` plus markdown works on /v2, unlike H4 on /v1.
- apply_bundle: properties, select options, a type with properties and an icon, objects with typed values and option ids, and an objects relation via PATCH are all created and verified. Rollback removes everything recorded in its state.
- Winning request shapes (/v1): property `name+format`, option `name+color`, type `key+properties+icon`, object `typed values, option ids`.

## Ledger rows this settles (`plugins/anytype/skills/anytype-api-probe/references/verified-behaviour.md`)

> Tracked in GitHub issues: #11 (update the ledger), #12 (rows not run).

- A1 CONFIRMED: `/docs/openapi.json` is served. It documents /v2 only.
- D1, D2, D3, D4 CONFIRMED with the shapes above.
- D5 REFUTED on /v1 (500 plus an orphan). Solved on /v2 `create-collection`.
- D6 PARTIAL: rollback is clean for recorded items but misses H4 orphans.
- D7 solved on /v2 `create-query`. Not settled for /v1.
- Not run: D8, D9, D10, A2–A7, all the I rows (import zip).

## Proposed fixes (not yet made)

> Tracked in GitHub issues: #5, #9, #10.

1. **Move apply_bundle to /v2** (it's the documented API): `create-collection` and `create-query` for collection and query objects, and create-object with `markdown`. This fixes H4, D5 and D7.
2. **Stop retrying after a 5xx.** After a 5xx, search by name and type first. If the object exists, record it in state (fixes H4 and H5).
3. **Check values client-side** before writing (fixes H1): number, date, checkbox, and `objects` ids resolved in the space.
4. **Never send `{"property": …}` in create-type** unless the key exists (fixes H2).
5. **Read property values with get-object**, not list `fields`, until the MCP client is fixed. Possibly report H3 upstream to `anyproto/anytype-mcp`.
6. **Fix the gap message** (H6) and the **rollback type check** (H7). **Write the state file** to the working directory (H8).
