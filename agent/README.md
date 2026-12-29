# The agent

Answers questions from your Anytype spaces with a local model. Phase 2 of [the roadmap](../notes/ROADMAP.md): **read-only**. So far it runs as a terminal command; the chat service (#14) comes next.

Python 3.10 or newer (tested on 3.13), standard library only.

## Use it
Needs [Ollama](https://ollama.com) with `qwen3.5:4b` pulled, and the anytype-cli bot running ([setup](../notes/setup-bot-connection.md)).

```
cd agent
export ANYTYPE_API_KEY=...        # the bot's key; read from the environment only
python3 -m clair check            # can the model and the bot be used?
python3 -m clair ask "When is my passport due?"
```

The answer goes to stdout, and the lookups to stderr (`--quiet` hides them). The exit code is 0 when the model answered, 1 when it didn't and 2 when the command was called wrongly.

| Setting | Default |
|---|---|
| `ANYTYPE_API_BASE_URL` | `http://127.0.0.1:31012` (the bot) |
| `OLLAMA_HOST` | `127.0.0.1:11434` |
| `--model`, `--think on\|off`, `--num-ctx` (before `ask`) | `qwen3.5:4b`, `on`, `8192`, as benchmarked |
| `--time-limit` (after `ask`) | 1200 seconds per question |

It can read **every space the bot has joined**.

## Tests
```
cd agent && python3 -m unittest
```
Offline: a scripted fake model, and fake Ollama and Anytype servers. No key needed.

## How it fits together
| File | What |
|---|---|
| `clair/model.py` | The model interface: `prepare`, `chat`, and the errors the loop understands |
| `clair/ollama.py` | The Ollama backend |
| `clair/knowledge.py` | The knowledge-base interface, and `ToolGate`, which every tool call goes through |
| `clair/anytype.py` | Anytype's native MCP (small tier) as the knowledge base. One session per conversation, closed at the end |
| `clair/loop.py` | One question in, always one reply out |
| `clair/prompt.py` | The system prompt |
| `clair/__main__.py` | The terminal commands |

### The user always gets a reply
| What goes wrong | What happens |
|---|---|
| Empty answer, or a tool call written out as text | Asks the model once more, then the code writes the reply |
| Ollama answers HTTP 500 | Retries once with thinking on, if the model accepts it. Then asks once more without tools |
| No response, or the time limit runs out | The code writes the reply |
| The model keeps calling tools | On the 14th step it is told to answer; if it still doesn't, the code writes the reply |
| Anytype stops answering | The code writes the reply |

Replies written by the code come from its own record of the turn: what it searched for and opened, and that nothing was changed. Thinking is never shown.

### Tool results are cut to fit
Ollama silently drops the oldest messages when the context is full. So results share a fixed allowance (about 14,000 characters at 8K context), and one result can use at most half. A cut result says so, and the model is told to pass that on.

## Write path (designed, not built)
Phase 4 (#19) switches writes on. Until then `ToolGate` refuses every tool that isn't one of the four read tools **and** marked read-only by the server.

The checks go into `ToolGate.call`, before the call is sent, so no model or prompt can skip them. The model proposes a write; the code allows it, returns an error the model can act on, or stops to ask the user:

1. Resolve the target object and read its name and type. Fetch the type's properties with `describe`.
2. Check each value against the property's format. The server doesn't do this for numbers, dates, URLs and objects (H1).

   | Format | Rule | If it doesn't fit |
   |---|---|---|
   | number, date, url, checkbox | Valid for the format | Ask the user; don't let the model guess a value |
   | select, multi_select | Matches an existing option | Show the user the real options |
   | objects | Each linked object exists and is the one meant | Ask which one |
   | any | Unusual next to values already in use (a rating of 50 among 3 to 5) | Ask, but don't block |

3. Refuse unknown properties, and suggest the closest existing name (H2).
4. Count the objects changed across the whole request, for the bulk-edit limits in the roadmap.
5. Record what was really written, and compare the final answer with it.

"Ask the user" needs a third outcome next to a result and an error: the turn ends with a question written by the code, and the proposed write waits for the answer. That is the one change Phase 4 makes to the loop.
