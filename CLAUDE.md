# clair-anybot

Development repo for the `anytype` Claude Code plugin (`plugins/anytype`), which reads and writes Anytype spaces through the Anytype API, here served by an anytype-cli bot.

- `plugins/anytype/`: the plugin. It was imported unmodified from the claude.ai-synced copy (v0.5.1) in the first commit, so `git diff 9c8b442` shows every local change.
- `.claude-plugin/marketplace.json`: local marketplace, so the plugin can be installed from this repo as `anytype@clair-anybot`.
- `notes/`: setup notes and probe findings. Start with `notes/2026-11-25-probe-round.md` for the open bugs and proposed fixes.
- `notes/2026-12-16-ollama-harness-plan.md`: phased plan for a local Ollama chat harness inside Anytype (next step: Phase 0).
- `notes/2026-12-17-anytype-058-impact.md`: what Anytype 0.58 and heart's native MCP (`/mcp/{tier}`) change for the plugin and the harness.
- `notes/memory/`: copies of Claude's auto-memory files from the testing sessions.
- `test-runs/<date>-<label>/`: snapshots, apply reports and spec captured during probe runs.

## Rules
- Never commit API keys. The scripts read `ANYTYPE_API_KEY` from the environment, so never write it into files or command lines.
- Probe writes go only to the write space ("claude testing grounds", `lr5sfu`). Use `ZZ Probe` names and clean up afterwards. Confirm with a `snapshot` diff.
- Run probe scripts from a scratch working dir, not from `plugins/anytype`: they write output to the current directory.
- When behaviour is verified, update `plugins/anytype/skills/anytype-api-probe/references/verified-behaviour.md` and bump the version in `plugins/anytype/.claude-plugin/plugin.json`.
