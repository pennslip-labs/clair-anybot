# Anytype 0.58: what it changes for clair-anybot

> **Next steps replaced by [`ROADMAP.md`](ROADMAP.md) (2026-12-18).** Native MCP was confirmed on the bot the next day: see `test-runs/2026-12-18-native-mcp/`.

Dec 17, 2026. Desktop v0.58.0 shipped today with anytype-heart v0.51.16.

## Short answer

0.58 is a **desktop** release, and our bot is not the desktop. The bot runs anytype-cli v0.5.4, which embeds anytype-heart **v0.51.9** (Nov 17). The "direct API" headline in 0.58 is mostly heart work that the CLI will pick up when it bumps heart; anytype-cli has no newer release or open bump PR yet.

The big news for us is still real, and partly usable today:

1. **Anytype now serves MCP itself.** heart answers MCP at `POST /mcp/{tier}` on the same port as the API, with tiers `small`, `large` (curated tool tables) and `full` (generated from the v2 OpenAPI, ~62 KB `tools/list`). It runs the tools over **/v2** with the caller's own key. Merged Oct 11 ([heart#3320](https://github.com/anyproto/anytype-heart/pull/3320)), so heart 0.51.9 on the bot should already have it. **Unverified on our bot.**
2. **"AI apps & MCP" in desktop settings** ([anytype-ts#2435](https://github.com/anyproto/anytype-ts/pull/2435)) is the UI on top: per-app keys, HTTP `http://127.0.0.1:<port>/mcp/<tier>`, a bundled Go stdio forwarder (`anytype-mcp serve --tier …`, [heart#3353](https://github.com/anyproto/anytype-heart/pull/3353)) and a Claude Desktop `.mcpb`. No Node or npx.
3. **v2 kept hardening** between 0.51.9 and 0.51.16 (heart PRs, Nov 24 to Dec 7): sync status of a space and storage report on uploads (#3350), live stream of visible spaces (#3346), web publishing (#3362), "write whose answer was lost is unconfirmed, not failed" (#3371), usecase-eval fixes (#3368 to #3374), v2 never silently picks or installs a built-in type/property (#3380), a **per-key write rate limit** that waits up to 1 s before refusing (#3382), and key last-used times (#3383).
4. **The desktop now shows agent activity in chats and discussions.** The bot's v2 spec already has `POST /v2/spaces/{id}/chats/{chat}/status` with `text` and `data`; 0.58 clients render it. The harness gets a visible "working on it" line on the phone for free, once the phone app is updated.

## Impact on the open work

| Item | Before 0.58 | Now |
|---|---|---|
| Plugin MCP server (`.mcp.json` runs `npx @anyproto/anytype-mcp`) | Node dependency; H3 (`fields` ignored) lives in that client | Point it at the native endpoint instead: `{"type":"http","url":"${user_config.api_base_url}/mcp/large","headers":{"Authorization":"Bearer ${user_config.api_key}"}}`. Drops Node and very likely H3. Needs a probe first. |
| Fix 1: move `apply_bundle` to /v2 | Planned | Even more clearly the way: v2 is where all the fixes land. Rewrite onto v2 instead of patching /v1. |
| Fix 2: no blind retry after a 5xx (H4, H5) | Planned, client-side search-then-record | Use `Idempotency-Key` on every write (replays the first answer) and treat a lost answer as **unconfirmed** (#3371). Still search before giving up. |
| Fix 3: client-side value checks (H1) | Planned | Keep. H1 was seen on /v2 and nothing in the changelog says it was fixed. Re-probe. |
| Fix 4: never mint a property from a typo (H2) | Planned | v2 docs now say "an unknown spelling never creates a property implicitly", plus #3380. H2 may be fixed on newer heart. Re-probe before dropping the guard. |
| Fix 5: read values with get-object, not list `fields` (H3) | Workaround | Probably obsolete once the plugin uses native MCP (the bug was the npx client's `fields[]=x`). Confirm with the probe. |
| Fix 6: gap message, rollback type check, state file location (H6 to H8) | Our own script bugs | Unchanged. |
| Ollama harness plan | Six to eight hand-written tools, skip the MCP server | Keep hand-written tools as the default (full tier is ~62 KB, too big for a 4B model). The **small tier** is worth measuring in Phase 0 as a ready-made tool list. Chat status, sync status (for "bot not done syncing" risk) and the write rate limit all help or need handling. |
| Anytwo risk note in the harness plan | Open question whether the API carries over | Unchanged. Native MCP is another reason to keep the harness's knowledge-base layer swappable. |

## What 0.58 does not change

- The bot key still comes from `anytype auth apikey create`. Desktop "AI apps" keys belong to your personal account and still get 401 on the bot's port 31012.
- v2 is still marked pre-release and can change without a new API version. Keep saving the spec and diffing it on every CLI upgrade.

## Suggested next steps

> Tracked in GitHub issues: #5, #9, #13.

1. **Probe the bot for native MCP (10 minutes, read-only).** On the laptop:
   `curl -s -X POST http://127.0.0.1:31012/mcp/small -H "Authorization: Bearer $ANYTYPE_API_KEY" -H 'Content-Type: application/json' -H 'Accept: application/json, text/event-stream' -d '{"jsonrpc":"2.0","id":1,"method":"tools/list"}'`
   Repeat for `large`. A 404 means 0.51.9 doesn't serve it on the CLI; a tool list means we can switch now.
2. If it answers: switch `plugins/anytype/.mcp.json` to the HTTP endpoint, re-run the probe round for H1 to H3 and H5 against it, update `verified-behaviour.md`, bump the plugin version.
3. Rewrite `apply_bundle.py` on /v2 with `Idempotency-Key` and `dry_run` (fixes 1 and 2 together), and handle the write rate limit (back off on its refusal).
4. When anytype-cli ships a heart ≥ 0.51.16, upgrade the bot, save the new `/docs/openapi.json`, diff it against `test-runs/2026-11-25-bot/openapi-2025-11-08.json`, and re-probe H1 and H2.

## Sources

- [Anytype v0.58.0 release notes (whatsnew.fyi)](https://whatsnew.fyi/product/anytype/releases/v0.58.0): AI apps & MCP, per-app keys, archive/restore/delete, publish, sync status, agent activity in chats; heart v0.51.16
- [anytype-ts#2435](https://github.com/anyproto/anytype-ts/pull/2435): Settings, AI apps, bundled connector (merged Nov 28)
- [anytype-heart#3320](https://github.com/anyproto/anytype-heart/pull/3320): `/mcp/{tier}` served by heart (merged Oct 11)
- [anytype-heart#3353](https://github.com/anyproto/anytype-heart/pull/3353): `anytype-mcp` stdio to HTTP forwarder
- [anytype-heart merged MCP/v2 PRs](https://github.com/anyproto/anytype-heart/pulls?q=is%3Apr+mcp+is%3Amerged): #3346 to #3383
- [anytype-cli releases](https://github.com/anyproto/anytype-cli/releases): v0.5.4 is latest, heart v0.51.9
- [Anytype API changelog](https://developers.anytype.io/docs/reference/changelog)
- Repo: `notes/2026-11-25-probe-round.md`, `notes/2026-12-16-ollama-harness-plan.md`, `test-runs/2026-11-25-bot/openapi-2025-11-08.json`
