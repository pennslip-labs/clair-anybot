---
name: anytype-api-probe
description: This skill should be used when the user, or Claude Code while developing this plugin, wants to test or calibrate how Anytype import and the Anytype API really behave. Trigger phrases include "test the Anytype API", "probe Anytype", "verify the import", "calibrate the Anytype plugin", "why did the import not create the types", "check what the import created", "update the plugin from test results".
version: '0.1.0'
---

# Probe Anytype and calibrate the plugin

This is a development skill. It runs real calls against the user's local Anytype app and compares what Anytype did with what the plugin's other skills assume, so the plugin can be edited to match observed behaviour. It exercises both delivery routes: direct apply (`apply_bundle.py`) and the import zip. Do not use it for ordinary note-taking requests.

## Ground rules

- Probe writes happen only in the **write space** (plugin setting `write_space_id`, or the one space a scoped key sees, or a space whose name contains test, scratch, sandbox, probe or playground), only after the user says yes, and only through `anytype_probe.py write-probe` or `apply_bundle.py`. The scripts refuse other spaces. Everything the probe creates is named `ZZ Probe` and can be removed with `--rollback` or the probe's own cleanup.
- Never print, log or ask for the API key. The scripts read `ANYTYPE_API_KEY`, `ANYTYPE_API_BASE_URL` and `ANYTYPE_WRITE_SPACE_ID` from the environment. The plugin's SessionStart hook sets them from the plugin settings (so the user's existing testing-space key is used with no extra step), or the user exports them in their shell. Never type the key on a command line.
- Run the script from a working folder outside the plugin's own folder (the plugin may be a read-only cache). Output goes to `./anytype-probe-runs/`.
- It must run where the Anytype API is reachable, normally the user's own terminal. A cloud session cannot reach `127.0.0.1` on their computer: if `ping` cannot connect, say so and ask them to run it locally.
- Report only what the output shows. Mark anything not run as not run.

## Setup (once)

1. Use the testing space the user's key is scoped to. Run `python3 scripts/anytype_probe.py ping` to confirm the connection and read its id; if the plugin's `write_space_id` is empty, tell the user to set it to that id and restart the session.
2. If `ping` says there is no key, the plugin settings have not reached the session: check that "Anytype API key" is set and restart, or have the user export `ANYTYPE_API_KEY` in their shell.
3. Run `... spec` (A1 in the ledger).

## The calibration loop

1. **Direct-apply experiment.** `python3 ../anytype-build-import/scripts/apply_bundle.py references/test-bundle-import` for the plan, then with `--apply` on user consent. Read the table and the `Request shapes that worked` line, and the report file for every failed attempt (it keeps the request body and the API's error text). Fill ledger rows D1-D6. Then `--rollback` and confirm with `snapshot` and `diff` that the space is back to its starting state.
2. **Query and view experiment.** `python3 scripts/anytype_probe.py query-probe --space <id> --yes-write` creates a probe type with two objects, then tries eight request bodies for creating a Query with that type as its source and reads back whether the query's view actually returns the objects (accepting a field is not proof: unknown fields may be ignored). It also tries writing views and checks whether the pre-release `/v2` routes exist. Read the VERDICT line and `query-results.json`. Add `--keep` to leave the queries so the user can open them in the app, then clean up. Fill ledger rows D7, D9 and D10.
3. **API experiments.** With explicit consent: `python3 scripts/anytype_probe.py write-probe --space <id> --yes-write`. It tries several request shapes for each call, records every request and response in `results.json`, reads back an object with values, then deletes only what it created. Read `results.json`, not only the table. Fill ledger rows A2-A7.
4. **Import experiment.**
   - `python3 scripts/anytype_probe.py snapshot --space <id> --out before.json`
   - Package the test bundle: `python3 ../anytype-build-import/scripts/package_bundle.py references/test-bundle-import ./zz-probe.zip` (it validates first).
   - The user imports the zip into the scratch space (Space Settings → Import → Any-Block), or asks Claude to do it with computer use (load the `computer-use` skill first, and confirm the space before pressing import). Record the app's exact message if it refuses the file.
   - `python3 scripts/anytype_probe.py snapshot --space <id> --out after.json`
   - `python3 scripts/anytype_probe.py import-check --space <id> --bundle references/test-bundle-import --before before.json --after after.json`
   - `python3 scripts/anytype_probe.py diff before.json after.json` for the raw change list, and `inspect --space <id> --name "ZZ Probe Query"` for the query's stored source. Fill ledger rows I1-I7. Import the same zip a second time and diff again for I8, and pre-create a type by hand for I9.
5. **Update the ledger.** Edit `references/verified-behaviour.md`: set the status, paste the evidence (command, run folder, exact error text) and add a dated note.
6. **Edit the plugin to match.** For each changed row, change the files named in its "Then edit" column so they state what was observed: remove "may" and "unverified" hedges that were settled, add workarounds for refuted assumptions (for example, switch the default delivery to the `anyblock to-v1` native zip if I1 is refuted), and adjust `scripts/validate_bundle.py` if it accepts something Anytype rejected or rejects something Anytype accepts. In `apply_bundle.py`, move the variant that worked to the front of each variants list, delete variants that never work, and fix the payload builders when the API's error text names a field. Fix a failing stage rather than papering over it: the gates must keep stopping the run when a stage does not verify.
7. **Re-verify.** Run `python3 ../anytype-build-import/scripts/validate_bundle.py` on the test bundle and on `../anytype-build-import/references/example-habit-tracker`, bump the plugin version in `.claude-plugin/plugin.json`, run `claude plugin validate`, and reload the plugin. Repeat the loop for any row still `PARTIAL` or `REFUTED`.
8. **Clean up.** Roll back direct-apply runs with `--rollback`. Objects, types and properties that arrived through the import zip can only be deleted in the Anytype app: tell the user which ones (all named `ZZ Probe`).

## Reading failures

- `write-probe` step FAILED on every variant: read the last HTTP status and message. 400 means the body shape is wrong, so compare with the spec from `spec` or the API repository (`github.com/anyproto/anytype-api`). 401 means key or `Anytype-Version`. 429 means slow down. 404 on a route means this app version lacks the endpoint.
- Types or properties present but an object, query or collection missing, or the reverse: that is the dependency-ordering failure seen in earlier tool-by-tool runs. `apply_bundle.py` is built to stop at the first stage that does not verify; `import-check` shows which side is missing after an import.
- `import-check` FAIL on "NOT created" with an unchanged snapshot means the importer never ran or rejected the zip: get the app's message before editing anything.

## Reporting

Give the user: which ledger rows changed and why, what was edited, the new plugin version, and which rows are still unverified. Keep it short.
