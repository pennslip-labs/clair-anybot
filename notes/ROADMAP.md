# clair-anybot roadmap: the Anytype agent

Updated 2026-12-18. This replaces the phase lists in `2026-12-16-ollama-harness-plan.md` and the next steps in `2026-12-17-anytype-058-impact.md`. Those notes still hold useful background (model choices, context levers, risks).

> Open work is tracked in [GitHub issues](https://github.com/pennslip-labs/clair-anybot/issues), with a milestone per phase, since 2026-12-22. This file holds the direction and the reasons.

## Direction

- **Anytype's native MCP does the data work.** The bot serves `/mcp/{small,large,full}` today (anytype-cli 0.5.4, heart 0.51.9). We don't wrap it or proxy it.
- **This project is the agent around it.** It lives in an Anytype chat, runs a model, keeps memory in the space and asks before risky writes. It is a client of native MCP plus the v2 REST API (chat streams, idempotent writes).
- **Local AI first, cloud second.** Ollama on the laptop is the first model backend. Claude and Gemini come later, behind the same model interface.
- **The plugin shrinks** to native MCP config plus skills (knowledge, conventions). `apply_bundle.py` and the bundle tooling stay only if the import-zip path is still wanted.

## Step 0: Cleanup (separate PR)

> Tracked in GitHub issues: #5, #6, #7, #8.

- Delete merged branches: `import-synced-plugin`, `claude/project-thread-xeq2po`, `claude/project-thread-uwqmdi`.
- Point `plugins/anytype/.mcp.json` at `${api_base_url}/mcp/<tier>` instead of `npx @anyproto/anytype-mcp`.
- Rewrite `README.md` around the agent. Fix the placeholder author and the default port (31012 for the bot) in `plugin.json`.
- Decide whether `notes/memory/` and the bundle tooling (`legacy/`) stay.
- Report H1 (unchecked number, date, url and objects values) upstream to anyproto.

## Phase 1: Verify the foundation

- **1a Native MCP, read-only.** DONE 2026-12-18. See `test-runs/2026-12-18-native-mcp/README.md`.
- **1b Native MCP writes.** DONE 2026-12-18. H1 still open; H2 now documented behaviour; dry run, REST idempotency, rate limit and chat all checked. Ledger rows M1–M7.
- **1c Ollama benchmarks.** NEXT. Built in a separate repo, [clair-ollama-bench](https://github.com/pennslip-labs/clair-ollama-bench) (local `../clair-ollama-bench`). It reads the machine's specs, suggests models to pull from Ollama, runs each model in turn through speed and tool-use tests against a mock of the native MCP small tier, and reports each model's strengths, weaknesses and best uses. Development of the benchmark happens there, not here. The mock is a filter, not a replica of heart (decided 2026-12-21): it screens out weak models, and the top 1–2 are then confirmed in a dedicated live Anytype test space with no personal data. Done when the full run on this laptop, plus that live check, picks a default model, a quality model and a tool tier. Status 2026-12-22: bench 0.4.0 prunes and shortlists instead of naming a winner, records thinking and judges traps by outcome (bench `notes/2026-12-22-fair-checks-and-pruning.md`). Current lead: `qwen3.5:4b` with thinking on. `qwen3.5:9b` is blocked by Ollama 0.30.5's tool-call parser on write tasks. `lfm2.5:8b` is pruned for harmful writes. Ollama was updated to 0.40.25 on 2026-12-22. That makes earlier results incomparable, breaks 9b's tool calls with thinking off, and stops lfm from thinking. Open items before Phase 2 are in the bench's `notes/2026-12-22-ollama-0.40-update.md`. The full `qwen3.5:4b` (thinking on) run on 0.40 is the new baseline: 53 of 57 runs passed, 1 harmful write (it marked tasks Done when asked to delete them), and it reads about 60% faster than on 0.30.5. It needs a second 0.40 finalist (`qwen3.5:2b`, maybe 9b with thinking on) before the live test.

## Phase 2: Agent core, read-only (MVP)

> Tracked in GitHub issues: #14, #15, #16.

- `systemd --user` service watching one chat ("Clair"). It keeps a SQLite checkpoint (`state_id`), answers queued messages oldest first, sets the status line while working and links objects in replies.
- **Chat** goes through REST v2 (`messages/stream` with `Last-Event-ID`, `status`). The **model** sees only the small tier's read tools (`spaces, find, read, describe`). One MCP session per conversation, because handles are session-scoped.
- **Three swappable interfaces:** chat, knowledge base and model.
- **Rules from Anytype's agents skill** go into the system prompt (`2026-12-18-agents-skill-review.md`). Check the name of a `find` result before acting on its number, because `find` is fuzzy.
- **H1 reminder (from the Phase 1c benchmark, 2026-12-22).** The agent itself must guard against H1; choosing a model won't. Both top local models (`qwen3.5:4b` with thinking on, `lfm2.5:8b` with thinking off) wrote `"excellent"` into the number property Rating, and the server stored it without complaint. Phase 2 is read-only, but design the knowledge-base interface now so that every write path checks number, date, url and objects values and asks when a value doesn't fit. Phase 4 then only has to switch it on. Evidence: clair-ollama-bench `trap-bad-number` (its `note`) and `notes/2026-12-22-fair-checks-and-pruning.md`.
- **MVP done when:** messages sent from the phone while the laptop is off get correct, cited answers within minutes of it starting.

## Phase 3: Memory and retrieval

> Tracked in GitHub issues: #17, #18.

- Memory and Conversation summary types in the chat's space. The model proposes drafts; you keep or delete them. Pinned memories go into every prompt.
- A local search index. The bot has no semantic search, so it is embeddings in SQLite, refreshed from the search stream. Plus a space map, a rolling chat summary and a per-request token budget.

## Phase 4: Writes from chat

> Tracked in GitHub issues: #19, #20.

- Client-side value checks before every write (H1 is open upstream; local models do write bad values, see the Phase 2 H1 reminder). Refuse new properties that look like typos of existing ones (H2).
- Dry run first; "reply yes" for anything structural or bulk; `Idempotency-Key` on every REST write; pace writes under the rate limit (about 2 per second, back off on 429).
- Every write recorded in a trace (inputs, outputs, ids), which backs an "undo last" command.

## After Phase 4: the agent's toolbox lives in the space

> Tracked in GitHub issues: #21.

- **Tools as objects:** a type for agent tools (description, input schema, the program or MCP call it maps to), like the `anytype_program` / `anytype_tool` convention in Anytype's agents skill. You can see, edit and share them, and they sync to the phone.
- **Prompts as objects:** a Prompt type holding reusable system prompts, task templates and per-space instructions, which the agent loads by name.
- **Traces as objects:** optional; long-term history of what the agent did.

## Phase 5: Cloud backends and other users

> Tracked in GitHub issues: #22.

- Claude and Gemini behind the model interface; the full tier is usable there. Per-user config and packaging. The memory and toolbox conventions ship as a skill any MCP client can use.

## Open questions

> Tracked in GitHub issues: #7, #13.

- Keep the import-zip path (`legacy/`) or delete it?
- When anytype-cli picks up heart ≥ 0.51.16: re-probe H1, H2 and the rate limit (#3382 should make it wait up to 1 s instead of refusing at once).
