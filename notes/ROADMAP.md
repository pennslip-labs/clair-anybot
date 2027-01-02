# clair-anybot roadmap: the Anytype agent

Updated 2027-01-02. This replaces the phase lists in `2026-12-16-ollama-harness-plan.md` and the next steps in `2026-12-17-anytype-058-impact.md`. Those notes still hold useful background (model choices, context levers, risks).

> Open work is tracked in [GitHub issues](https://github.com/pennslip-labs/clair-anybot/issues), with a milestone per phase, since 2026-12-22. This file holds the direction and the reasons.

## Where we are (2026-12-29)

**Phase 1 is done. Phase 2, building the agent, is under way:** the model loop and the terminal command are in [`agent/`](../agent/README.md); the chat service is left. A local model can work with Anytype through the native MCP: in the live test `qwen3.5:4b` passed 17 of 18 tasks. Its one failure was a harmful write, so the agent's own code has to guard every write (Phase 4).

### Next steps, in order

1. **Model interface** (#15), built 2026-12-29: the Ollama backend and the rule that the user always gets a reply. *Done when* offline tests with a scripted fake model cover an empty answer, an HTTP 500 and a model that never answers.
2. **Knowledge base, read tools and prompt** (#16), built and run on the real bot 2026-12-29: the read-only MCP client and two simple lookup tools (`search`, `open`), joined to step 1 as a terminal command that answers one question. *Done when* `qwen3.5:4b` answers questions about the test space correctly, naming the objects it used, and any write call is refused by the code.
3. **Chat service** (#14), built 2026-12-30. **The first message from the phone was answered that night** ("hi" at 23:15, reply at 23:16, in the Direct Channel). On 2026-12-31 it answered two questions that needed lookups: one correctly (138 s, three of 140 tasks, in the home space), and one that left out a whole space without saying so (91 s). An earlier message never reached the bot, because the sync network said the Direct Channel was missing ("space is offloaded"). It worked after the owner connected to the bot again and wrote there; why isn't known. `serve --chat-space` answers in a private two-member space instead, in use since 2026-12-31. **Fixed 2027-01-02, not yet tried on the real bot:** the code, not the model, must tell the user when a space couldn't be searched ("high priority" fits no option in pennslip-labs, where Priority is called Impact, I1 to I3); and "open" must go by the done checkbox before the status, because many tasks there are ticked done with the status To Do. Built 2027-01-01: links to the objects in replies, waiting for sync after the computer was away, and `service install` to run it in the background. Left: install it and do the test in the Phase 2 goal. It is the same loop behind the chat in your Direct Channel with the bot, with the checkpoint and queue. It answers only the owner. First check that the bot's API key can read and post there and that message authors can be identified (see "Access and privacy"). *Done when* the Phase 2 goal below is met.

4. **Memories created from the chat** (start of Phase 3, #17; the owner's idea), built 2026-12-31 with a `setup` command that picks the home space. First used from the phone the same day. See [the handoff note](2026-12-31-next-memories-from-chat.md).

5. **Several chats in the home space** (#25; the owner's idea), moved from Phase 3 into the MVP on 2027-01-02. Not built; it comes after the fixes to step 3, because it changes the same code. See "Several chats" in Phase 2. *Done when* questions sent in two chats each get one answer, in their own chat, also after a restart, and a `yes` only affects the draft in its own chat.

Then the rest of Phase 3 (memory and retrieval) and Phase 4 (writes). Step 0 (cleanup) can be done alongside; it doesn't block the agent.

**How it's built:** Python with the standard library only, in `agent/`, starting from the benchmark's loop and MCP client. The write path is designed in [`agent/README.md`](../agent/README.md#write-path-designed-not-built).

## Direction

- **Anytype's native MCP does the data work.** The bot serves `/mcp/{small,large,full}` today (anytype-cli 0.5.4, heart 0.51.9). We don't wrap it or proxy it.
- **This project is the agent around it.** It lives in an Anytype chat, runs a model, keeps memory in a private space of yours that the bot joins and asks before risky writes. It is a client of native MCP plus the v2 REST API (chat streams, idempotent writes).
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
- **1c Ollama benchmarks.** DONE 2026-12-26. Built in a separate repo, [clair-ollama-bench](https://github.com/pennslip-labs/clair-ollama-bench) (local `../clair-ollama-bench`): a mock of the small tier screened the models, then the top two ran on the real server. Full results: [live test](https://github.com/pennslip-labs/clair-ollama-bench/blob/main/notes/2026-12-26-live-test.md) and [Ollama 0.40 screening](https://github.com/pennslip-labs/clair-ollama-bench/blob/main/notes/2026-12-22-ollama-0.40-update.md).

  | Decision | Choice | Why |
  |---|---|---|
  | Default model | `qwen3.5:4b`, thinking on | 17 of 18 live tasks, 1 harmful write |
  | Quality model | none for now | `qwen3.5:9b` passed 16 of 18, also 1 harmful write, and took about 2.2x as long. One run per task, so the scores are level; the speed isn't. |
  | Tool tier | small | about 2.1K tokens of tools, and the only tier tested with models |

  - **What the agent must handle itself:** both models marked four tasks Done when asked to delete them, and the server stores "excellent" in a number (H1). These became the write checks in #16 and #19. 9b often ended with an empty answer, which became the reply rule in #15.
  - **Not measured:** live speed. The laptop was in power-saving mode (298 s per task for 4b); the mock averaged 126 s. Measure it in performance mode during Phase 2.
  - **Benchmark from here:** no more model testing before Phase 2. Rerun the shortlist after an Ollama update, add embedding models and memory drafting for Phase 3 (bench #11, #10), and load the agent's own prompt and tools once they exist (bench #8).

## Access and privacy (all phases)

The bot can read every space it has joined, so without these rules anyone who can message it could ask about all of them. All checks sit in the agent's code, not the prompt.

- **Only the owner can use the agent (decided 2026-12-28, for the MVP):** only messages from its owner reach the model. The code compares each message's author (`author_id`) with the owner's Anytype identity, set in the config. If the author can't be confirmed, they are treated as someone else.
  - **Someone else messages the bot:** they get no reply (decided 2027-01-01, in place of a fixed message). Clair only watches the owner's chat in the home space, so it doesn't see theirs.
  - **Shared spaces:** the agent doesn't answer there at all.
- **Chats with the agent are private:** you talk to it in your Direct Channel, not in a shared space, because everyone in a shared chat can read the replies. If the bot's API key can't use the Direct Channel, fall back to a space with only you and the bot in it.
  - **The home space (decided 2026-12-31)** is such a space, and holds everything the agent keeps (see Phase 3). Unlike a Direct Channel, people can be added to it, so the code checks that only the owner and the bot are members, and stops if not. Use an invite link that needs your approval.
  - [How private it is](2026-12-28-direct-channel-privacy.md): Anytype's docs and its security audit show no way for other members or Anytype to read it. The weak points are the bot's account, its API key and the computer it runs on.
  - Give the agent its own API key, and the Claude Code plugin a separate one that can't see the Direct Channel or the home space.
- **Later: other kinds of agent (after the MVP, not decided).** Each agent has one kind, set in its config:

  | Kind | Who can use it | Where memories live |
  |---|---|---|
  | **Personal** (the MVP) | Its owner only | The owner's home space, with optional shared copies (see "After Phase 4: shared memories") |
  | **Group** | People the owner lists | A space for that group |
  | **Space** | Every Editor, Admin and Owner of one space | That space |

  - Group and Space agents suit someone with an always-on server. They are off by default.
  - Proposed: each kind runs as its own bot account, never a personal agent switched to shared, so a shared agent has no access to anyone's private memories.
  - Starting guardrails for guests: that space or group only, read-only, a request limit, and no approving writes.
  - **Role check:** these agents need one, because people other than the owner can ask. Before using private information from a space, the code checks that the person asking is an Editor, Admin or Owner of the space it **comes from**, not only of the one the chat is in. `GET /v2/spaces/{space_id}/members` returns each member's `identity` and `role`; matching a chat author to a member of another space is untested. The Personal agent doesn't need this, since only its owner can use it.

## Phase 2: Agent core, read-only (MVP)

> Tracked in GitHub issues: #14, #15, #16, #25.

- `systemd --user` service watching your private chat with the bot, and no other (once #25 is built: every chat in the home space). It keeps a SQLite checkpoint (`state_id`), answers queued messages oldest first, sets the status line while working and links objects in replies.
- **Several chats (moved here from Phase 3 on 2027-01-02, #25).** With everything in one chat, real questions and test prompts get mixed up, and it is hard to scroll back to an earlier conversation.
  - **You group them as you like:** make a chat in the home space for a topic, a project or testing, name it yourself, and group chats in collections. The owner finds both easy in Anytype (2027-01-02). Clair doesn't group chats itself yet; see "After Phase 4: Clair groups the chats".
  - **Clair answers in every chat there,** each time in the chat the message came from. The main chat keeps working as it does today, so using only that one is fine.
  - **Shared by all chats:** saved memories, and one queue, because the local model answers one question at a time. **Separate per chat:** the checkpoint, the draft waiting for a yes and the memory that is open.
  - **The privacy rule doesn't change:** only the owner, and only in the home space. The Direct Channel stays a single chat.
  - **Not part of this:** using earlier messages. Each question still stands alone, also within one chat, until Phase 3 (#17).
- **Chat** goes through REST v2 (`messages/stream` with `Last-Event-ID`, `status`). The **model** sees two tools of the agent's own, `search` and `open` (changed 2026-12-29). The code reads the spaces, types, properties and options first, gives them to the model, and makes the exact calls itself through the full tier's read operations. Before that the model used the small tier directly and lost many slow steps to wrong names and formats. On the laptop, seven questions about the test space went from 1,397 s, 50 lookups (12 failed) to 461 s, 9 lookups (none failed), one run each.
- **Three swappable interfaces:** chat, knowledge base and model. The default model is `qwen3.5:4b` with thinking on.
- **The user always gets a reply,** whichever model is used: ask once more after an empty answer, then the code writes the reply itself. Raw thinking is never shown.
- **The chat shows only the answer,** never JSON or tool calls. Saving a record of each answer moved to Phase 3 (2027-01-01).
- **Rules from Anytype's agents skill** go into the system prompt (`2026-12-18-agents-skill-review.md`). Check the name of a search result before relying on it, because text search is fuzzy.
- **Write checks are designed here, switched on in Phase 4.** The checks sit in the agent's code, between the model and the MCP server, so they apply to every model. Choosing a better model won't replace them: every top local model wrote a bad value or made a harmful write at least once. The rules per property type are in #16. In Phase 2 the code refuses every write tool.
- **Who is asking:** the chat service checks each message's author before the model sees it. Only the owner's messages go to the model; see "Access and privacy".
- **MVP done when:** messages sent from the phone while the laptop is off get correct, cited answers within minutes of it starting, each in the chat it was sent in, and nobody else gets a reply.

## Phase 3: Memory and retrieval

> Tracked in GitHub issues: #17, #18.

- **Recalling chat histories (decided 2027-01-02: here, not in the MVP):** Clair can look back through earlier messages in all the chats in the home space. Proposed: each chat gets its own history and summary. Answering in several chats is in Phase 2 (#25).
- **Where memories live (decided 2026-12-31):** in the **home space**, an ordinary space that you own and the bot joins, with nobody else in it. It is the only place for memories, summaries, records and group settings. This replaces the Direct Channel (decided 2026-12-28), which belongs to one pair of accounts: a new bot would get a new, empty one, and everything would have to be moved.
  - **Replacing the bot:** remove the old bot from the home space, invite the new one as Editor, and run the service with its key. The memories stay where they are. Remove the old one first, because the code refuses a space with three members.
  - **You must own the space, not the bot,** or losing the bot's account could lose the space.
  - **To fix before the first replacement:** on a computer without the old `chat.db`, the service takes only its own account's messages as replies, so a new bot would answer the owner's old messages again.
  - The chat can be there too (`serve --chat-space`), so one space holds everything. The Direct Channel keeps working for chat alone.
- By default memories are never created in the spaces the bot joins, so other members don't see them (sharing chosen ones is a later option). This replaces "the chat's own space" in the harness plan.
- **Memory and Conversation summary types**, both in the home space. The model proposes drafts; you keep or delete them.
- **Records of each answer (decided 2026-12-29, moved here from Phase 2 on 2027-01-01, #17):** the prompt, lookups and reply are saved as a record object in the home space. `Turn.record()` in the agent already holds them. Phase 2's goal doesn't need them, and `--record FILE` covers testing until then.
- **A Scope property on each one** says where it applies. It is "Applies to" on the Memory type, a multi-select since 2026-12-31, so that a group can be added later as an option or as several spaces. The agent's code sets it, not the model:
  - **One space:** one option per joined space, added when the bot joins it. This is the default for a new memory.
  - **A group of spaces** (proposed), such as Work, Friends or Personal. You choose the groups and which spaces belong to them.
  - **All spaces** (decided 2026-12-28): general preferences, such as "keep answers short". The agent may suggest a group or All spaces, but a memory only gets that wider scope when you confirm it.
- **Which memories are used:** when replying in a space, the agent considers only memories scoped to that space, its groups or All spaces, and pinned ones among them go into every prompt. If two conflict, the narrower scope wins: space, then group, then All spaces.
  - **Triggers** (the owner's idea, built 2026-12-31): each memory can hold words that call for it. The code compares them with the question, gives each memory a strength and passes on only those that fit. It matches words, not meaning; embeddings could add that later. See [`agent/README.md`](../agent/README.md#triggers).
- **Group membership** (proposed): one small object per joined space in the home space, holding the space's id, name and groups. You can edit it in Anytype, and it lets the code match a Scope option to the right space after a rename.
- **To check before building:**
  - ~~Can the bot's API key create types, properties and objects in the home space as an Editor?~~ Yes (2026-12-31).
  - Can a new bot edit the types and objects an earlier bot created? Expected for an Editor, not tested.
  - Can a memory link to objects and messages in another space? If not, store their links as text or URLs.
- **To decide:** whether a space can be in more than one group, and which memories the agent may use when you message it in the private chat itself (only you can see those replies, so probably all of them).
- A local search index. The bot has no semantic search, so it is embeddings in SQLite, refreshed from the search stream. Plus a space map, a rolling chat summary and a per-request token budget.

## Phase 4: Writes from chat

> Tracked in GitHub issues: #19, #20.

- Switch on the value checks designed in Phase 2 (H1 is open upstream). Refuse new properties that look like typos of existing ones (H2).
- **Bulk edits:** the code shows one before/after list and waits for the user's yes. Starting limits, not measured: 1 object, write if the checks pass and the request was clear; 2 to 10, preview and confirm; over 10, batches of 10, each confirmed. Objects are counted across the whole request.
- **No swapped actions:** if the tools can't do what was asked (deleting, for example), say so and ask. Don't do something else instead.
- **Honest replies:** the final answer is compared with the writes that really happened.
- Dry run first; "reply yes" for anything structural; `Idempotency-Key` on every REST write; pace writes under the rate limit (about 2 per second, back off on 429).
- MCP tools take no idempotency key, so #19 has to decide which writes go through REST and how a failed MCP write is checked before a retry.
- Every write recorded in a trace (inputs, outputs, ids), which backs an "undo last" command.

## After Phase 4: shared memories (optional)

A personal agent can also save chosen memories in a shared space, on top of the private copy. This waits for Phase 4 because it writes to a space other people use. The rules below are proposed.

- **Off by default,** with a switch per space. Even when it's on, you confirm each memory before it is shared.
- **The private memory is the original;** the shared one is a copy. Only memories scoped to that space can be shared, never group or All spaces ones.
- **Everyone in the space can read shared copies,** Viewers included. Switching it off stops new copies and offers to delete the existing ones, but can't undo what people have already read.
- **Editors can change shared copies,** so the agent treats them as information, not instructions. If one conflicts with your private memory, the private one wins.

## After Phase 4: the agent's toolbox lives in the space

> Tracked in GitHub issues: #21.

- **Tools as objects:** a type for agent tools (description, input schema, the program or MCP call it maps to), like the `anytype_program` / `anytype_tool` convention in Anytype's agents skill. You can see, edit and share them, and they sync to the phone.
- **Prompts as objects:** a Prompt type holding reusable system prompts, task templates and per-space instructions, which the agent loads by name.
- **Traces as objects:** optional; long-term history of what the agent did.

## After Phase 4: Clair groups the chats

The owner's idea (2027-01-02), for when the rest is finished. Clair keeps the chats in the home space tidy by itself. It needs several chats (Phase 2, #25), looking back through all of them (Phase 3) and writing (Phase 4).

- **A chat that is in no group** goes into the existing collection that fits it best, judging by the groups already there.
- **No groups yet:** Clair works out the themes the chats share, makes a collection for each and puts the chats in them. The chats themselves stay separate.
- **It acts without asking, then says so:** a short note in the main chat, such as "I did some housekeeping and moved this chat to Work". This is an exception to Phase 4's confirmations, only for grouping chats in the home space.
- **Proposed:** it only touches chats that are in no group, so it never undoes your own grouping; it leaves a chat alone when nothing fits clearly; "undo last" covers it; and it works only while no question is waiting, because the local model does one thing at a time.
- **To check:** the API can create a collection and list what is in it (from the spec). Whether the bot can add a chat to one, or to one that already exists, is untested.

## Phase 5: Cloud backends and other users

> Tracked in GitHub issues: #22.

- Claude and Gemini behind the model interface; the full tier is usable there. Per-user config and packaging. The memory and toolbox conventions ship as a skill any MCP client can use.
- **Possible: Group and Space agents** on an always-on server. Not decided; the kinds and starting guardrails are in "Access and privacy".

## Open questions

> The last two are tracked in GitHub issues: #7, #13.

- Should Group and Space agents be offered later, and with which guardrails? See "Access and privacy". The MVP is owner-only.
- Keep the import-zip path (`legacy/`) or delete it?
- When anytype-cli picks up heart ≥ 0.51.16: re-probe H1, H2 and the rate limit (#3382 should make it wait up to 1 s instead of refusing at once).
