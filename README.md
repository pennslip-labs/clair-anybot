# clair-anybot
A local-first AI agent for [Anytype](https://anytype.io). You message it in an Anytype chat, and it answers from your spaces using a model that runs on your own machine. Cloud models (Claude, Gemini) are planned as an option after the first version works.

**CLAIR** stands for **C**onduit for **L**inked **A**utonomous **I**ntelligence **R**esponse: it's the link between your Anytype spaces and the AI model that answers you.

> **In development.** The read-only agent answers questions [from the terminal and in an Anytype chat](agent/README.md). The [Claude Code plugin](#the-claude-code-plugin-works-today) in this repo works today.

## What it will do
- **Live in Anytype.** You talk to it in a private Anytype chat, including from your phone. Messages sent while the computer is off are answered once it's back on.
- **Run locally first.** The model runs through [Ollama](https://ollama.com). The default is `qwen3.5:4b`.
- **Answer with sources.** Replies link to the Anytype objects they came from.
- **Read before it writes.** The first version can't change anything. Writes come later, with every value checked in code and your confirmation for bulk or structural changes.
- **Remember, privately.** Memories are kept as Anytype objects in a private space with only you and the bot in it, not in the other spaces it joins. You own that space, so you can replace the bot and keep the memories. Each is tagged with where it applies: one space, a group of spaces such as Work or Friends, or all of them. The agent drafts them, and you keep or delete them.
- **Answer only you.** Other people can't use your agent or see your chats with it. If someone else messages it privately, they get a short reply saying that sharing an agent isn't available yet. A shared agent, running on an always-on server for a group, may come later as an opt-in.
- **Keep spaces separate.** What it knows about one space isn't used in another unless you allow it.
- **Use cloud models if you want them.** They will plug into the same model interface as the local one.

## How it fits together
```
Anytype chat  <-->  agent  <-->  model (Ollama first, cloud later)
                      |
                      v
          Anytype's native MCP server  -->  spaces the bot has joined
                                       -->  your private space with the bot (memories)
```
- **Anytype's native MCP** does the data work. It is built into Anytype and served here by an [anytype-cli](https://github.com/anyproto/anytype-cli) bot, which sees only the spaces it has joined.
- **The agent** is what this project adds: the chat service, the model loop, memory and the checks around writes. Chat messages go through Anytype's REST API.
- **The checks live in the agent's code**, not in the prompt, so they apply to whichever model you use.

## Status
| Phase | What | State |
|---|---|---|
| 1 | Test the native MCP and choose a local model | Done |
| 2 | Read-only agent in an Anytype chat (MVP) | **In progress**: answers from the phone in a private chat; object links, waiting for sync and background running are left |
| 3 | Memory and search | **In progress**: memories created from the chat work |
| 4 | Writes from chat, with checks and confirmation | Planned |
| After 4 | Tools and prompts stored as objects in your space, and optional shared memories | Planned |
| 5 | Cloud models, setup for other users, and possibly a shared agent | Planned |

In the live test, `qwen3.5:4b` passed 17 of 18 tasks. The one failure was a harmful write, which is why the MVP is read-only and writes get their own phase.

[`notes/ROADMAP.md`](notes/ROADMAP.md) has the reasoning and the next steps. Open work is in [GitHub issues](https://github.com/pennslip-labs/clair-anybot/issues), with a milestone per phase.

## Choosing a local model
To find the Ollama models that run best as the agent on your own hardware, use [clair-ollama-bench](https://github.com/pennslip-labs/clair-ollama-bench). It checks your specs, suggests models and benchmarks each one.

## The Claude Code plugin (works today)
`plugins/anytype` lets Claude Code summarize Anytype spaces and create or edit objects, types and properties. It is separate from the agent and uses Claude, not a local model. The project began with it, and the plan is to slim it down to a native MCP connection plus skills.

Try it for one session, from a clone of this repo:
```
claude --plugin-dir ./plugins/anytype
```
Or install it from inside Claude Code, using the path to your clone:
```
/plugin marketplace add /path/to/clair-anybot
/plugin install anytype@clair-anybot
```
If you also have `anytype@synced` from claude.ai, disable it so the two don't both load. Plugin options are stored per install, so set the key, address and write space again.

- [Plugin README](plugins/anytype/README.md): skills, requirements and limits
- [Bot connection guide](notes/setup-bot-connection.md): using it with an anytype-cli bot
- [Probe findings](notes/2026-11-25-probe-round.md): what's verified, known failures and proposed fixes

## Layout
| Path | What |
|---|---|
| `agent/` | The agent: model loop, read tools, terminal command |
| `notes/ROADMAP.md` | Direction, phases and next steps |
| `notes/` | Setup guide, findings and background |
| `plugins/anytype/` | The Claude Code plugin: skills, scripts, MCP config, hooks |
| `.claude-plugin/marketplace.json` | Local marketplace for installing the plugin from this repo |
| `test-runs/` | Findings and raw output from runs against a test space (no keys) |
