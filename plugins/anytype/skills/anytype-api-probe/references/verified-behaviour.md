# Verified behaviour ledger

The rest of this plugin describes how Anytype import and the Anytype API are *expected* to behave. This file records what has actually been *observed*. Update a row only from real output of `scripts/anytype_probe.py`, and put the run folder or command in the Evidence column.

Status values: `UNVERIFIED` (nobody has tested it), `CONFIRMED`, `REFUTED`, `PARTIAL`.

When a row changes, edit the files in the "Then edit" column so they state the observed behaviour, delete any hedging that no longer applies, and bump the plugin version.

## Import behaviour (test with `test-bundle-import/`)

| # | Question | Status | How to test | Evidence | Then edit |
|---|---|---|---|---|---|
| I1 | Does Space Settings → Import → Any-Block accept a v2 authoring bundle zip directly? | UNVERIFIED | Package and import the test bundle, then `import-check` | | build-import SKILL ("If the importer rejects the zip"), README limits |
| I2 | Are custom types, properties and select options created with the declared names and formats? | UNVERIFIED | `import-check` rows for type, properties, options | | authoring-guide "Import behaviour" |
| I3 | Does Anytype keep the bundle's `internal_key` as the type key? | UNVERIFIED | `import-check` type row shows the observed key | | authoring-guide, validator type-id rule |
| I4 | Are `objects` relations between imported objects resolved to the new objects? | UNVERIFIED | `import-check` "relation resolved" | | authoring-guide |
| I5 | Does a Query object's `query_source` resolve to the newly created type? (The earlier API-injection run failed here.) | UNVERIFIED | `import-check --space ID`, then `inspect --name "ZZ Probe Query"`, then open it in the app | | authoring-guide, design-types SKILL |
| I6 | Are Collection members attached? | UNVERIFIED | `inspect --name "ZZ Probe Collection"`, open in the app | | update-records SKILL |
| I7 | Does `entrypoint` set to a type id (`type-...`) import cleanly, without a stray extra object? | UNVERIFIED | "added but not in the bundle" line of `import-check` | | design-types SKILL step 4 |
| I8 | What happens when the same bundle is imported twice (types, properties, options, objects)? | UNVERIFIED | Import twice; `snapshot` between; `diff` | | authoring-guide "Known limits", update-records SKILL |
| I9 | What happens when the bundle declares a type or property that already exists in the space? | UNVERIFIED | Create the type by hand first (or reuse I8), import, `diff` | | authoring-guide "Known limits", design-types SKILL rules |
| I10 | Are declared `widgets` merged into the sidebar on an existing space? | UNVERIFIED | Add a widget to a copy of the test bundle; look in the app | | authoring-guide |
| I11 | Are `templates/` documents created and linked to the type? | UNVERIFIED | Add a template to a copy of the test bundle; `snapshot` and check in the app | | design-types SKILL |

## Direct apply (test with `apply_bundle.py` on `test-bundle-import/`, write space only)

| # | Question | Status | How to test | Evidence | Then edit |
|---|---|---|---|---|---|
| D1 | Do properties and select options get created with the shapes `apply_bundle.py` tries first? | UNVERIFIED | `--apply`; "create property" and "create option" rows | | apply_bundle.py variants |
| D2 | Does type creation accept the `properties` list (new and existing properties) and `key`/`icon`? Which variant wins? | UNVERIFIED | `--apply`; "create type" row and `create type` winner | | apply_bundle.py variants, design-types SKILL |
| D3 | Does object creation accept property values, and for select, option ids or names? Or only a later PATCH? | UNVERIFIED | `--apply`; object rows and the `create object (with values)` winner | | apply_bundle.py variants |
| D4 | Do relations (`objects`) set through PATCH and read back? | UNVERIFIED | `--apply`; "relation" row; `verify` rows | | apply_bundle.py |
| D5 | Can collection members be added through the lists endpoint? | UNVERIFIED | `--apply`; "collection" row | | apply_bundle.py, build-import SKILL gaps |
| D6 | Does `--rollback` remove everything, and does a rerun after rollback start clean? | UNVERIFIED | `--rollback`, then `snapshot` and `diff` against the pre-run snapshot | | apply_bundle.py |
| D7 | Can a Query be created through the API with a source that actually works (its view returns the source type's objects)? | UNVERIFIED | `query-probe --yes-write` (VERDICT D7 line, `query-results.json`); confirm by eye with `--keep` | | build-import SKILL gaps, apply_bundle.py query handling, design-types SKILL |
| D9 | Can views be created or edited through the API (POST/PATCH on a list's views)? | UNVERIFIED | `query-probe` steps "create a view on a query" and "update a view" | | build-import SKILL gaps, design-types SKILL |
| D10 | Does the pre-release `/v2` API exist on this app build, and what do its types, schemas and lists routes accept? | CONFIRMED (anytype-cli 0.5.4, heart 0.51.9) | `query-probe` GET /v2 steps; if present, read its spec with `spec` | `test-runs/2026-11-25-bot/openapi-2025-11-08.json`, `test-runs/2026-12-18-native-mcp/` | whole plugin: the request shapes may change |
| D8 | Is the stage-gate read-back enough to catch a failed type creation before objects are written? | UNVERIFIED | Needs a failing type payload on the real API; otherwise confirmed only on a mock | | apply_bundle.py |

## API behaviour (test with `write-probe`, write space only)

| # | Question | Status | How to test | Evidence | Then edit |
|---|---|---|---|---|---|
| A1 | Does the running app serve its OpenAPI document, and where? | UNVERIFIED | `spec` | | this file, setup SKILL |
| A2 | Which request body creates a property and a select property? | UNVERIFIED | `write-probe`, steps "create property" | | (only if API writes are ever reintroduced) |
| A3 | Which request body creates a type, with new inline properties, and with existing properties? | UNVERIFIED | `write-probe`, "create type" steps | | same |
| A4 | How are property values passed when creating an object (text, number, select, objects)? | UNVERIFIED | `write-probe`, "create object" steps and the read-back | | same |
| A5 | Can an existing type be changed (add a property) with PATCH? | UNVERIFIED | `write-probe`, PATCH step | | design-types SKILL "Import only creates" |
| A6 | Can the API create Collection, Set or Query objects? (Source: see D7.) | UNVERIFIED | `write-probe`, last two steps | | build-import SKILL hard rules |
| A7 | Do creation calls hit rate limits (HTTP 429) in a batch? | CONFIRMED | `write-probe` output | `test-runs/2026-12-18-native-mcp/write-tests/log-t5*.txt`: 429 `rate_limit_exceeded`, no Retry-After, burst ~5, 1–2 writes/s safe (heart 0.51.9) | apply_bundle.py (pace writes, back off on 429) |

## Native MCP (`/mcp/{small,large,full}`, test with `test-runs/2026-12-18-native-mcp/scripts/`)

| # | Question | Status | Evidence |
|---|---|---|---|
| M1 | Does the bot serve native MCP? | CONFIRMED: all three tiers on anytype-cli 0.5.4 (heart 0.51.9). small 8 tools, large 14, full 50 | `test-runs/2026-12-18-native-mcp/tools-*.json` |
| M2 | Are number, date, url and objects values checked on create (H1)? | REFUTED: stored as-is on the small and full tiers. Select options are checked | `write-tests/log-t2.txt`, `log-t3.txt` |
| M3 | Does a property typo in create_type mint a property (H2)? | CONFIRMED and now documented (full tier): a new text property, visible in the dry run's `created.properties`. small `set_properties` refuses unknown names with "did you mean" | `write-tests/log-t2.txt` |
| M4 | Does `dry_run` write nothing? | CONFIRMED for create_type and create_object. It does not run in-write checks (a restricted delete passed its dry run) | `log-t2.txt`, `log-cleanup.txt` |
| M5 | Is `Idempotency-Key` honoured? | CONFIRMED over REST /v2 (replay plus 409 on a body mismatch). Not exposed by any MCP tool | `log-t4.txt` |
| M6 | Do chat messages, the status line, and the message stream with resume work for the bot? | CONFIRMED | `log-t6.txt` |
| M7 | Can the bot (editor) delete objects other members created? | REFUTED: "restricted: Delete", not even to the Bin. Chats can't be deleted permanently | `README.md` cleanup section |
| M8 | Does the small tier's `find` filter take display names, as its own example (`Done = false`) says? | REFUTED: `unknown property key "Done"`. Only keys work (`done = false`, `status = "To do"`, `zzbench_priority = "High"`). A bare date (`due_date < 2027-02-01`) is a parse error | Read-only calls, 2026-12-29 (notes below) |
| M9 | How are days stored? | Two ways: local midnight in UTC (`2026-12-19T05:00:00Z`) or UTC midnight (`2027-04-30T00:00:00Z`, set through the API). Converting the second to local time gives the day before | `write-tests/log-t3.txt`; `search_space`, 2026-12-29 |
| M10 | Can the bot's key use a Direct Channel? | PARTIAL: it is listed as a space with two members, both `editor` and no owner, and one main chat. Members, messages and `messages/stream` can be read; a post passed its dry run. A real post is untested | Read-only calls and `dry_run`, 2026-12-30 |
| M11 | Over REST `/v2`, how are a type with fixed keys and its objects made? | CONFIRMED: `POST …/properties` takes `key`, `name`, `format`, `options`; `POST …/types` takes `api_key` and `property_definitions: [{"property": key}]`. `create_missing_options` and `dry_run` go in the query string: in the type body `create_missing_options` is refused as an unknown key. `PATCH …/objects/{id}` with `set_properties` and `""` clears a text value. Built-in properties (`tag`, `created_date`) can be put on a custom type, and `section: hidden` works. `PATCH …/types/{api_key}` with `{"ops": [{"op": "add_property", "property": key, "section": "featured"}]}` adds an existing property to an existing type. `PATCH …/types/{api_key}` with `{"layout": "note"}` changes the layout of existing objects too: each one's name is moved into its body as a new first paragraph. Creating an object of a note type with a `name` does the same. An icon `{"format": "icon", "name", "color"}` is accepted with any name, also one the app doesn't have (the desktop app's `main.js` lists the real ones), and an earlier emoji stays stored beside it. `update_view` in `ops` on a type sets the table's columns; a new column goes last, so take columns out (`null`) and add them again to order them. A deleted type's and property's key can be used again. A `blocks` body reads back the same if `\ * _ ~ [ ] < >` and backticks are escaped; an unescaped `<mention>` is refused. An Editor bot can do all of this in a space it doesn't own, and delete its own objects permanently | `agent/clair/memory.py` run on the bot in CLAIRs Space, 2026-12-31 |
| M12 | Who shows the chat status line, and how do reactions behave? | `POST …/chats/{id}/status` answers 200 `{}`, which means accepted, not delivered. From the code only: desktop 0.58 and iOS draw it as a row with the text and three dots (iOS behind a feature flag) and drop it after 10 s, refresh every 2 s advised; Android 0.50.7 has no pubsub calls, so it shows nothing. CONFIRMED 2026-12-31: `POST …/messages/{id}/reactions` with `emoji` toggles the bot's own reaction, and `added` in the response says which way it went. |  |
| M13 | Which `fields` does `search_space` accept? | With a `type`, only that type's own properties and the built-in ones; one unknown key refuses the whole search (`unknown property key "done"`). Without a type, any property of the space | Read-only calls in three spaces, 2027-01-01 |

## Notes from runs

- 2026-12-29: read-only calls to the small and full tiers in the write space while testing the agent (anytype-cli bot, Ollama 0.40.25). `search_space` refuses a `fields` key that no property in the space has.
- 2026-12-18: native MCP probe and write tests on the bot (anytype-cli 0.5.4, heart 0.51.9). Space restored; baseline→final diff empty. Details in `test-runs/2026-12-18-native-mcp/README.md`.

Add dated one-line findings here (what happened, exact error text, Anytype app version).
