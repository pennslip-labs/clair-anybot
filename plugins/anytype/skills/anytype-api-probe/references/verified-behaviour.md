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
| D10 | Does the pre-release `/v2` API exist on this app build, and what do its types, schemas and lists routes accept? | UNVERIFIED | `query-probe` GET /v2 steps; if present, read its spec with `spec` | | whole plugin: the request shapes may change |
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
| A7 | Do creation calls hit rate limits (HTTP 429) in a batch? | UNVERIFIED | `write-probe` output | | |

## Notes from runs

Add dated one-line findings here (what happened, exact error text, Anytype app version).
