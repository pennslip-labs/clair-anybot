# Native MCP on the bot: first probe (2026-12-18)

Bot: anytype-cli v0.5.4 (heart 0.51.9), `http://127.0.0.1:31012/mcp/{tier}`, bot key (`anytype_…`). Read-only calls only.

- All three tiers answer: `initialize` 200, protocol `2025-06-18`, server `anytype` v1.
- small: 8 tools, ~8.5 KB (~2.1K tokens). `spaces, find, read, describe, create, set_properties, add_blocks, edit_text`
- large: 14 tools, ~15.4 KB (~3.9K tokens). small + `check_item, set_cell, move_block, delete_block, update_view, create_type`
- full: 50 tools, ~71 KB (~18K tokens), one per v2 operation, including chats, `dry_run` and `validate`. No `Mcp-Session-Id` (stateless).
- small/large are session-stateful: `find` numbers results and `read`/`set_properties` take the number as a string (`"1"`). A new session gets "no working session for handle 1".
- Objects come back as AnyBlock v2 JSON (`read`). `describe` lists exact property and option names.
- Errors say how to fix the call (e.g. an unknown type lists the known ones).
- Leftovers seen in `lr5sfu` from 2026-11-24 probes: "Probe Garbage Values" (Probe Count `abc`, Probe Due `tomorrow`, Source `not a url`: H1 data), "Probe Object 1", "Probe Wrong Shapes", types Probe Empty / Probe Item / Probe Renamed, and a `does_not_exist` text property.

Files: `initialize-<tier>.json` (server instructions), `tools-<tier>.json` (`tools/list` result).

## Write tests (Phase 1b), same day

All writes in `lr5sfu` with `ZZ Probe` names. The bot is an **editor** in that space (`get_member_me`). Logs in `write-tests/`, scripts in `scripts/` (they read the key from `~/Documents/bot_api_key.txt`).

### Cleanup of the 2026-11-24 leftovers
- Types Probe Renamed/Empty/Item and properties `does_not_exist`, `probe_count/due/notes/status` deleted. The dry runs warned how many objects still used each one.
- The three objects (Probe Garbage Values, Probe Object 1, Probe Wrong Shapes) **could not be deleted**: "refused by its restrictions: restricted: Delete". They were created by another member, and an editor key can't delete them, not even to the Bin. Their dry run did *not* predict this ("Dry runs skip in-write checks"). They were removed in the app by the space owner later that day.
- `baseline.json` is the space after this cleanup.

### Results
- **H1 still open, on both tiers.** `abc` → number, `not a date` → date, `not a url` → url and `["not-an-id"]` → objects are all stored as-is, with no warning (`log-t2`, read back in `log-t3`). Select **is** checked: an unknown option is refused on both tiers, with the existing options listed.
- **H2 is now documented behaviour (full tier).** `create_type` says "an unknown name mints a property". A typo (`zz_probe_cout`) dry-runs as a new **text** property, with no "did you mean". The dry run does show it under `created.properties`, so a client can catch it. The small tier's `set_properties` refuses an unknown property **with "did you mean ZZ Probe Count?"**. The large tier's `create_type` can't delete or rename a type afterwards.
- **Dry run works:** `create_type` and `create_object` with `dry_run` reported what they would do and wrote nothing (no object in the snapshot).
- **Idempotency works over REST, not over MCP.** Sending the same `Idempotency-Key` twice returns the same id with `Idempotency-Replayed: true`. The same key with a different body returns `409 idempotency_conflict`. No MCP tool takes an idempotency key.
- **Rate limit (heart 0.51.9):** `429 rate_limit_exceeded`, "You have reached maximum request limit.", **no `Retry-After`**, refused at once (no 1 s wait: #3382 isn't in this heart yet). Sustained 1–2 writes/s: no refusals. 5/s: 4 of 39 refused. 10/s: 60 of 78 refused. The burst allowance is about 5. Reads were not limited.
- **Chat works end to end:** `create_chat`, `add_chat_message` (Markdown), `get_chat_messages`, `POST …/status` (200, ephemeral), `messages/stream` live events (`message_added`, `state_updated`), and resume with `Last-Event-ID` replays only the later messages.
- **The small tier's `find` is fuzzy and ranks by relevance.** `query: "ZZ Probe Good"` returned 11 matches with an *older* object as handle 1, so "find, then act on 1" can target the wrong object. An agent must check the name before writing. A full object id passed to `set_properties` in a session without a `find` is refused ("no working session").
- Ops on REST/full: `PATCH /v2/…/objects/{id}` takes only `{"ops":[…]}`. `set_properties`' `add` **creates unknown option names** (unlike create).
- **Chats can't be deleted permanently through the API.** The ZZ Probe Chats went to the Bin, and the owner emptied it in the app.
- **About `log-t6.txt`:** the chat tests ran twice in this session. The first run's log (stream, then resume with `Last-Event-ID`) was overwritten by a second run (`scripts/t6-second-run.py`: create, status, message, dry-run message, read). The stream and resume results above come from the first run's console output.

### Cleanup check
All test objects (permanent), the type and the properties were deleted. `anytype_probe.py diff baseline.json final.json` is **empty**.
