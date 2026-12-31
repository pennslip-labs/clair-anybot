# Local Ollama chat for Anytype: game plan

> **Replaced by [`ROADMAP.md`](ROADMAP.md) (2026-12-18)** for direction and phases. Kept for the model, context and risk background. The "unmerged branch" and "skip the MCP server" parts are out of date: the branch is merged, and the agent now uses native MCP.

Dec 16, 2026 · Desean. Live copy: https://claude.ai/artifact/HGztsEDNHEjEqHcdw65Dzg

## Summary

Build a small Python service on the laptop ("the harness") that listens to one Anytype chat through the anytype-cli bot, answers with a local Ollama model, and reads or writes your spaces through a short list of checked tools. It takes about five phases, and the write-safety fixes already planned in the repo come before any AI writes.

- **Interface:** a dedicated chat in Anytype. The bot's v2 API already serves chat messages, a live message stream, a typing indicator and search.
- **Mobile queueing comes almost free:** messages you send from your phone sync into the space. When the laptop starts, the harness reads everything after its last checkpoint and answers oldest first.
- **Model:** start with `qwen3.5:4b` as the daily driver, keep `qwen3.5:9b` for harder questions, and test `lfm2.5:8b` as a fast tool caller. A one-evening bake-off on your laptop picks the winner.
- **Context:** on this CPU the limit is how fast the model reads a long prompt, not RAM. So the plan keeps prompts around 6 to 8K tokens and fetches the right objects, instead of stuffing whole spaces in. A 16K to 32K window with a compressed KV cache is the headroom.
- **Writes:** creating objects and types goes through validated, dry-run-first tools, with a yes/no confirmation in chat for anything structural.

## How it fits together

Messages wait in Anytype until the laptop bot and harness are up.

```mermaid
flowchart LR
  phone["Your phone<br/>Anytype app, Clair chat"] <-->|syncs| sync["Anytype sync<br/>holds messages while the laptop is off"]
  sync --> bot
  subgraph laptop["Your laptop: Fedora, 16 GB, CPU only"]
    bot["anytype-cli bot<br/>port 31012, v2 API"] <-->|API + stream| harness["Harness service (new)<br/>queue, search index, checked tools, confirmations"]
    harness <-->|chat, embed| ollama["Ollama<br/>qwen3.5:4b, qwen3-embedding:0.6b"]
  end
```

Only the harness is new code. Your phone and the bot already sync through Anytype, and the bot already serves the chat API the harness listens to.

## What the repo already gives us

Most of the Anytype side exists on the unmerged `import-synced-plugin` branch. The missing piece is the chat loop and the Ollama side. What carries over:

| Piece in the repo | How the harness reuses it |
| --- | --- |
| Served OpenAPI spec (`test-runs/2026-11-25-bot/openapi-2025-11-08.json`) | Confirms the bot serves chats, messages, `messages/stream` (SSE with `Last-Event-ID` resume), `chats/stream`, a `status` typing indicator, `read` markers, space search and `search/stream`. Also `dry_run`, `Idempotency-Key` and `/v2/schemas` for strict JSON output. |
| `anytype_client.py` | Starting point for a lean v2 client: auth, retries, paging. Needs a port from /v1 to /v2 and idempotency keys on every write. |
| Probe-round fix plan (`notes/2026-11-25-probe-round.md`, fixes 1 to 6) | Exactly the guardrails a small model needs: client-side value checks (H1), never minting a property from a typo (H2), no blind retry after a 5xx (H4, H5). A small model will make more typos than Claude, so these come first. |
| `validate_bundle.py`, the bundle schemas and `builtin_vocabulary.json` | Validator for multi-object or new-type requests, and a list of built-in types and properties to ground the model. |
| `anytype_probe.py` snapshot and diff | Regression test: every harness write must leave a clean, expected diff in the test space. |
| Skill files (`SKILL.md`) | Source material for short tool descriptions and a compact system prompt. Too long to use as-is in a small context window. |
| `notes/setup-bot-connection.md` | The bot already runs as a user service on port 31012 with its own key and joined spaces. The harness uses the same key and port. |

Not worth reusing: the `@anyproto/anytype-mcp` server. Its tool list is large (costly in a small context), and it carries the silently ignored `fields` bug (H3). Six to eight hand-written tools fit better.

## Model and context choices for this laptop

The i3-1315U has 2 performance and 4 efficiency cores and a small Intel iGPU, so everything runs on CPU and system RAM. After Fedora, GNOME and the bot, roughly 9 to 10 GB is left for Ollama (less if the Anytype desktop app and a browser are open).

| Model | Ollama tag | Download | Max context | Role |
| --- | --- | --- | --- | --- |
| [Qwen3.5 4B](https://ollama.com/library/qwen3.5) | `qwen3.5:4b` | 3.3 to 4.0 GB | 256K | Default: tools and thinking, quickest of the capable models |
| [Qwen3.5 9B](https://ollama.com/library/qwen3.5) | `qwen3.5:9b` | 6.6 to 7.6 GB | 256K | Quality mode for harder questions, about half the speed |
| [LFM2.5 8B](https://ollama.com/library/lfm2.5) | `lfm2.5:8b` | 5.2 GB | 125K | Speed candidate: about 1B active per token, built for tool calls |
| [Qwen3 Embedding 0.6B](https://www.morphllm.com/ollama-embedding-models) | `qwen3-embedding:0.6b` | 639 MB | 32K | Embeddings for search; `nomic-embed-text` (274 MB) as fallback |

Speed is an estimate until Phase 0 measures it: a 4B model should write several words a second, but reading a 16K-token prompt on this CPU can take minutes. That is why context is managed, not maximized. The levers, in order of payoff:

1. **Retrieve, don't stuff.** Combine Anytype's own full-text search with a local embedding index of object chunks, kept fresh by the bot's `search/stream`. Tools return compact rows (id, name, type, a few properties, a snippet); the model opens a full object as Markdown only when it needs it.
2. **Precompute summaries.** A short "space map" (types, counts, key properties, about 500 tokens) sits in every prompt. Per-object and per-type summaries are built while the laptop is idle.
3. **Trim the conversation.** Keep the last few turns verbatim and a rolling summary of the rest.
4. **Set a token budget per request:** about 1K system and tools, 0.5K space map, 4 to 6K retrieved text, 2K history, 1 to 2K for the answer.
5. **Keep the prompt prefix stable.** System prompt and tool definitions stay identical at the front, so Ollama can reuse its cache instead of re-reading them each turn. On CPU this matters a lot.
6. **Server settings.** `OLLAMA_CONTEXT_LENGTH` (default is 4096) or per-request `num_ctx` at 16384, then try 32768. `OLLAMA_FLASH_ATTENTION=1` with `OLLAMA_KV_CACHE_TYPE=q8_0` halves KV cache memory with a very small quality loss ([Ollama FAQ](https://docs.ollama.com/faq)). `OLLAMA_KEEP_ALIVE=30m` so the model stays loaded between messages, `OLLAMA_NUM_PARALLEL=1`.
7. **Weights at Q4\_K\_M, not lower.** Tool-call reliability drops before chat quality does at Q3 and below ([PromptQuorum](https://www.promptquorum.com/power-local-llm/best-local-models-tool-calling-2026)).
8. **Try the iGPU, keep whichever is faster.** Recent Ollama uses Vulkan by default but leaves integrated GPUs off (`OLLAMA_IGPU_ENABLE`), and a weak iGPU can be slower than the CPU ([Ollama 0.30 notes](https://webscraft.org/en/blog/ollama-030-scho-novogo-gguf-vulkan-llamacpp-i-tool-calling)). Check with `ollama ps`.

## Phased milestones

Each phase ends with something you can use or measure, and writes stay off until Phase 4.

1. **Phase 0: Measure the laptop (one evening).** Install Ollama, pull the four models, and time prompt reading and writing speed at 4K, 8K and 16K tokens with `ollama run --verbose`, on CPU and on the iGPU, with Anytype running. Post a test message to a chat through the bot and open its message stream.
   - Done when: a speed and RAM table exists, a default model is picked, and the chat routes are confirmed on your bot version.
2. **Phase 1: Make writes safe.** Land fixes 1 to 6 from the probe round, merge the plugin branch, and pull the v2 client into a small shared library (idempotency keys, dry runs, value checks).
   - Done when: a probe re-run leaves a clean snapshot diff in the test space.
3. **Phase 2: Read-only chat loop.** A `systemd --user` service that starts after Ollama and the bot. It watches one dedicated chat (for example "Clair"), stores the last processed message in SQLite, and on start-up answers every queued message oldest first. It skips its own messages, shows the typing indicator while working, and links objects in replies with mentions. Tools: search, list types, list objects of a type, open an object.
   - Done when: messages sent from your phone while the laptop is off get answered, in order, within minutes of opening the laptop.
4. **Phase 3: Retrieval and context.** Local index in SQLite with vector search, refreshed from the bot's search stream; the space map; idle-time summaries; rolling chat summary; the token budget.
   - Done when: answers cite the right objects and a typical reply comes back within your target time (to be set from Phase 0 numbers).
5. **Phase 4: Create objects and types.** Tools for create object, set properties, create type and add property. Each one validates, runs a dry run, then either writes (a single simple object in an allowed space) or asks "reply yes to create" (types, properties, anything in bulk). Every write is logged, and an undo command reverses the last one.
   - Done when: snapshot-diff tests pass and no write fails silently.
6. **Phase 5: Polish.** More spaces, chat commands such as `/deep` to switch to the 9B model, replies in an object's own comment thread, start-on-login, and long jobs queued for overnight.

## Memory kept in Anytype

> Changed 2026-12-31: memories live in a private space that you own and only the bot joins, not in the chat's own space, and each has a Scope select property (one space, a group of spaces, or all spaces). See Phase 3 in `ROADMAP.md`.

The harness keeps what it remembers about your conversations as objects in the chat's own space, not in a hidden database. You can see, edit and delete them, they sync to your phone, and they move to new hardware with the space.

| Type | What it holds | Key properties |
| --- | --- | --- |
| Memory | One fact, preference or decision, a line or two | Kind (fact, preference, decision), Status (draft, kept, archived), Pinned, Related objects, Source message link |
| Conversation summary | A short summary of one day or topic in the chat | Date, Related objects, Memories drawn from it |

- **Who writes them:** the model proposes a Memory as a draft. A daily summary is written while the laptop is idle. You promote drafts to "kept" or delete them, so a small model's mistakes don't pile up.
- **How they reach the prompt:** pinned Memories go into every prompt, next to the space map. Other kept ones are found by search, like any other object.
- **What stays local:** only a throwaway cache (search vectors and the chat checkpoint). It rebuilds from Anytype through the bot's search stream, so Anytype stays the single source of truth.
- **When:** the two types are created in Phase 3. On stronger hardware the same objects simply feed a bigger model.

## Ready for Anytwo

The harness is built so a future fork can target Anytwo by swapping one layer. [Anytwo](https://community.anytype.io/t/anytwo-and-the-future-of-anytype/31235) is a ground-up rebuild with a new database, new types, peer-to-peer sync, vector search, and "agentic capabilities" that let you work with an agent powered by a model of your choice. It drops backwards compatibility and needs a hard migration. The announcement doesn't say whether the current API, chats or bots carry over.

1. **Three swappable layers.** The core (queue, memory rules, token budget, confirmations) talks to three small interfaces: a chat interface (watch and post messages), a knowledge-base interface (search, read, create objects and types) and a model interface. Anytype's v2 API and Ollama are just the first implementation of each.
2. **Tools speak in plain terms.** The model sees "object", "type", "property" and "search", never Anytype ids or route names, so its prompts and tool schemas survive the switch.
3. **Memory in a portable shape.** Memory and summary objects use plain properties and Markdown bodies, so Anytype's migration bridge or a simple export can carry them over.
4. **Anytype-specific fixes stay inside the Anytype layer.** The probe-round fixes remain worth doing for daily use now, but nothing else depends on them.
5. **Drop what Anytwo provides.** If Anytwo's vector search and agent cover the local index or chat loop, the fork removes those parts instead of porting them.

## Risks and mitigations

The two biggest risks are speed on this CPU and a small model making bad writes; the plan is shaped around both.

| Risk | Mitigation |
| --- | --- |
| Long prompts take minutes to read on CPU | Retrieval and summaries instead of stuffing, a stable cached prompt prefix, 4B default, iGPU test in Phase 0 |
| Small models send malformed or wrong tool calls | Few tools with strict JSON schemas, validation before every write, error text sent back for one retry, confirmation for structural changes |
| The known silent-write bugs (H1 to H8) corrupt data quietly | Phase 1 fixes them before any AI write; snapshot diffs as tests |
| API v2 is pre-release and can change without a new version | Pin the anytype-cli version, keep the saved spec and diff it on upgrade, re-run the probe after each upgrade |
| Messages missed or answered twice after a restart | Checkpoint per chat, dedupe on message id, re-read after reconnects, idempotency key on each reply |
| The bot hasn't finished syncing when the harness starts | Wait until search and chat reads stop warning that stores are still loading, then process the queue |
| Phone messages can't reach the laptop | Both devices must sync through the same Anytype network (default or self-hosted). Confirm the bot is not in local-only mode during Phase 0 |
| RAM pressure with the desktop app and a browser open | One chat model loaded at a time, keep-alive tuning, unload when idle |
| Text inside your notes tries to steer the model ("delete X") | Treat retrieved content as data, allowlist of write spaces, confirmation on destructive or structural writes |
| Heat and battery on a U-series laptop | Short prompts, run summaries only on AC power |

## Sources

- [Ollama FAQ](https://docs.ollama.com/faq): default 4096 context, `OLLAMA_CONTEXT_LENGTH`, flash attention, KV cache types, keep-alive, parallel requests
- [Ollama 0.30: GGUF, Vulkan, tool calling](https://webscraft.org/en/blog/ollama-030-scho-novogo-gguf-vulkan-llamacpp-i-tool-calling): Vulkan on by default, iGPU off by default
- [Qwen3.5 on Ollama](https://ollama.com/library/qwen3.5): tags, sizes, 256K context, tools and thinking
- [LFM2.5 on Ollama](https://ollama.com/library/lfm2.5): tags, sizes, 125K context, tools
- [Best local LLM by RAM (Dec 2026)](https://locul.ai/blog/best-local-llm): 16 GB CPU-only picks
- [Best small local models for tool calling](https://www.promptquorum.com/power-local-llm/best-local-models-tool-calling-2026): Q4\_K\_M floor, sub-7B tool-call limits
- [Ollama embedding models compared](https://www.morphllm.com/ollama-embedding-models): embedding model sizes and CPU picks
- [Anytype API changelog](https://developers.anytype.io/docs/reference/changelog): chat API and message streaming
- Repo, branch `import-synced-plugin`: `notes/2026-11-25-probe-round.md`, `notes/setup-bot-connection.md`, `test-runs/2026-11-25-bot/openapi-2025-11-08.json`
