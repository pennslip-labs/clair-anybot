---
name: anytype-api-silent-failures
description: Probed (2026-11-24) behaviors of the Anytype MCP API where type/object creation silently stores wrong data or mints junk
metadata:
  node_type: memory
  type: project
  originSessionId: 06f7e7b1-65d6-413c-8b52-bdf3a36fa451
  modified: 2026-11-26T00:39:23.339Z
---

Probed in space "claude testing grounds" (id lr5sfu) on 2026-11-24. The user's goal is MCP writes to Anytype that never fail silently.

Silent (no error, no warning):
- Object property VALUES are not format-checked: "5"/"abc" into number, 42 into text, "tomorrow" into date, "yes" into checkbox — stored raw. Only unix-seconds → date got converted.
- create-type `{"property": "<typo>"}` MINTS a new text property named the typo; only sign is `created.properties` in response.
- create-type `{"name": X, "property": Y}` → name ignored silently.
- Select options are case-sensitive; with create_missing_options=true, "open" mints a duplicate beside "Open".

Soft (succeeds with warnings[]):
- Property not on the object's type (e.g. done, source) → stored but excluded from type queries/columns.
- Leading markdown heading equal to name is dropped.

Loud (400, atomic, with did-you-mean): unknown type key, unknown property key, unknown option without create_missing_options (even for options declared on a brand-new select in create-type), format conflict with existing property, duplicate type key.
Type display name ("Probe Item") is accepted in place of the type key.

Update/patch round (2026-11-24):
- patch set_properties: same no value-format checking; unknown options REFUSED without create_missing_options (op-schema doc wrongly says they're created). Scalars for select/multi_select are wrapped into arrays correctly. Ops are atomic; expected_etag gives a clean 409.
- `remove` of an entry the object lacks → silent no-op; only signal is diff_stats.properties_changed.
- set_type keeps values of properties the new type doesn't declare, with NO warning (create-object does warn). Only page-family layouts convert.
- update-type flat `property_definitions` REPLACES the list — loud (removed + warnings) but still commits; prefer ops.
- add_property: typo without format → refused (safer than create-type). Already-on-type → silent no-op.
- update-property rename to an existing display name is accepted silently → duplicate names. Afterwards create-type by name refuses (ambiguous), but add_property by name silently picks one (key-matching one).
- A type created with no property_definitions gets default fields (tag, backlinks, links, created...); with definitions it gets only those.

anytype-cli bot (v0.5.4, port 31012), 2026-11-25:
- GET /v1/spaces?ids=full returns 200 with total 0 (empty); same key without the param lists both spaces. Don't trust an empty list when `ids=full` was passed.
- The bot runs alongside the desktop app (31009). A bot key gets 401 there, so a 401 from the MCP usually means the plugin's API address is still 31009.

Bot round (2026-11-25, cli v0.5.4, API 2025-11-08), via MCP v2 tools and plugin apply_bundle.py (/v1):
- Still silent: "abc" into number, "tomorrow" into date, AND an objects relation to a nonexistent id ("not-an-id") are all stored, with no warning.
- Still minting: create-type property_definitions {"property":"<typo>"} creates a text property (dry_run shows it under created.properties).
- MCP tools list-objects / get-query-objects / get-collection-objects silently drop `fields`. The MCP client sends `fields[]=`, which the server ignores, while `fields=a,b` works over raw HTTP. Read values with get-object instead.
- /v1 POST objects with type_key collection/set plus `body` returns 500 "failed to create block" BUT CREATES the object (orphan). apply_bundle doesn't record it, rollback says "No problems" and leaves it. Its variant retry loop could create duplicates the same way. MCP create-object (v2) with collection+markdown works fine.
- Loud and good: create-collection with an unknown item id, create-query with a sort-key typo (did-you-mean), a duplicate type name, and dry-run delete-property/delete-type (counts the affected objects).
- MCP create-collection and create-query work and read back correctly, so D5/D7 are solved on v2.

**Why:** these are the gaps a client must guard itself.
**How to apply:** before writing, coerce values to the property format client-side; after writing, check `created` and `warnings` and read back with get-object/get-type.
