# clair-anybot
Claude plugin allowing direct access and edits to Anytype spaces.

## Layout
| Path | What |
|---|---|
| `plugins/anytype/` | The Claude Code plugin: skills, scripts, MCP config, hooks |
| `.claude-plugin/marketplace.json` | Local marketplace for installing the plugin from this repo |
| `notes/` | Setup guide, probe findings, proposed fixes |
| `test-runs/` | Raw output from probe runs against a test space (no keys) |

## Using the local copy instead of the claude.ai-synced one
Try it for one session without installing:
```
claude --plugin-dir ~/git_repo/clair-anybot/plugins/anytype
```
Or install it from this repo:
```
/plugin marketplace add ~/git_repo/clair-anybot
/plugin install anytype@clair-anybot
```
Then disable `anytype@synced` so the two don't both load. Plugin options are stored per install, so set the key, address and write space again (see `notes/setup-bot-connection.md`).

## Choosing a local model for your machine
To find the Ollama models that run best as the Anytype agent on your own hardware, use [clair-ollama-bench](https://github.com/pennslip-labs/clair-ollama-bench). It checks your specs, suggests models and benchmarks each one. It is developed in its own repo.

## Status
The project is becoming an agent that lives in an Anytype chat and runs on a local model. The benchmarks picked `qwen3.5:4b`; building the read-only agent is next. See `notes/ROADMAP.md` for the phases and next steps.

For the plugin, see `notes/2026-11-25-probe-round.md` for what's verified, the hidden failures found, and the fix plan.
