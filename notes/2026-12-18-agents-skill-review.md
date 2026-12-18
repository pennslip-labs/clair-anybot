# Review: anyproto/anytype-agents-skill

2026-12-18. Repo: https://github.com/anyproto/anytype-agents-skill (local clone `~/git_repo/anytype-agents-skill`, last commit 2026-04-28). Runtime: `anytype-agent-runtime`, latest release v0.1.4 (2026-06-30).

## What it is

- A skill in which the agent writes small JavaScript programs that `anytype-agent-runtime` (a Go-based JS engine) runs against the Anytype API through `anytypeHelper.js`.
- It predates native MCP and v2: the helper calls `/v1`, and setup uses the desktop app's 4-digit challenge on port 31009, which doesn't apply to the bot.
- Writing correct JS is a lot harder for a 4B local model than picking from the small tier's 8 tools.

**Verdict:** don't depend on it. Borrow its rules and two ideas.

## Checked on the bot

- `search()` claims hybrid full-text plus "semantic vector" search (`matched_chunk`). The bot's v2 spec has no vector, embedding or semantic search. A plain-language query to `/v1/…/search` and `/v2/…/search` returned no results. **The agent still needs its own local index.**

## Rules to adopt (system prompt and benchmark traps)

1. Check existing types before creating one, and never create a duplicate. Spaces differ: even Task or Note may be missing.
2. Properties are global to a space. Once a key exists with a format, the format is locked.
3. Deleting a type is soft, and its key stays reserved forever. Probes need fresh `zz_` keys each run (`zz_probe_item` is now taken in `lr5sfu`).
4. Keys are normalized to snake_case (`myProp2` → `my_prop_2`). Always use the key from the response.
5. List and search results carry no body. Open the full object only when needed.
6. Select and multi-select values read back as option keys and are written by name. The agent's tools should translate.

## Ideas for after Phase 4

- **Traces:** every side effect (inputs, outputs) recorded in a trace. A fit for the write log and "undo last".
- **Tools as objects:** programs are objects of type `anytype_program`, tagged `anytype_tool`, with `## Tool Description` / `## Tool Schema` sections. Together with a Prompt type, this is the "toolbox lives in the space" path in `ROADMAP.md`.
- Watch `anytype-agent-runtime` for signs of where Anytype is taking agents.
