# The agent

Answers questions from your Anytype spaces with a local model. Phase 2 of [the roadmap](../notes/ROADMAP.md): **read-only**. It answers in the terminal, or in your Direct Channel with the bot (#14, first real message answered 2026-12-30).

Python 3.10 or newer (tested on 3.13 and 3.15), standard library only.

## Use it
Needs [Ollama](https://ollama.com) with `qwen3.5:4b` pulled, and the anytype-cli bot running ([setup](../notes/setup-bot-connection.md)).

```
cd agent
export ANYTYPE_API_KEY=...        # the bot's key; read from the environment only
python3 -m clair check            # can the model and the bot be used?
python3 -m clair ask "When is my passport due?"
```

`check` also loads the model, reads the instructions ahead (see below) and prints what the model is told about your spaces, so look there first when an answer is wrong.

`ask` shows only the answer, and under it how the model got its instructions: `[preloaded]`, `[short prompt]` or `[full prompt]`. While testing, add (after `ask`):
- `--verbose` to see each lookup and how long each model response took
- `--record FILE` to add the full prompt, lookups, results and reply to a file, one JSON line per question. It holds content from your spaces, so don't commit it.

The exit code is 0 when the model answered, 1 when it didn't and 2 when the command was called wrongly.

| Setting | Default |
|---|---|
| `ANYTYPE_API_BASE_URL` | `http://127.0.0.1:31012` (the bot) |
| `OLLAMA_HOST` | `127.0.0.1:11434` |
| `--model`, `--think on\|off`, `--num-ctx` (before `ask`) | `qwen3.5:4b`, `on`, `8192`, as benchmarked |
| `--prompt auto\|short` (before `ask`) | `auto`: preload if possible, else the short prompt |
| `--space NAME` (before `ask`, can be repeated) | every space the bot has joined |
| `--time-limit` (after `ask`) | 1200 seconds per question |

Without `--space` it reads **every space the bot has joined**. With it, the other spaces aren't read at all.

## Chat
`serve` answers your messages in your Direct Channel with the bot. Create the channel first: open the bot's profile in Anytype and click Connect or Send message.

```
python3 -m clair serve            # without CLAIR_OWNER it lists who the owner can be, and stops
export CLAIR_OWNER=...            # your own identity from that list
python3 -m clair serve            # Ctrl+C stops it
```

**To chat in an ordinary space instead,** make a new space, add only the bot as a member in the app, as Editor (it joins without an invite link; checked 2026-12-31), then run `serve --chat-space NAME` or set `CLAIR_CHAT_SPACE` (not yet tried on the real bot). The service stops if anyone else is in that space or joins it. This is where memories and records will be kept, so a new bot can take over ([roadmap, Phase 3](../notes/ROADMAP.md#phase-3-memory-and-retrieval)).

**If your messages never reach the bot,** look in the output of `anytype serve` for "space is offloaded: space is missing". On 2026-12-30 that stopped the Direct Channel until the owner tapped Connect again and sent a new message.

- **Only the owner gets answers.** The code compares the author's member id in that channel with the owner's, before the model sees anything. If they don't match exactly, there is no reply.
- **It only writes in that channel:** replies and the status line. Your spaces stay read-only.
- **Each message is answered once, oldest first,** also those sent while it was off. The first time, it starts after the bot's last message in the chat.
- **Each question stands alone.** It doesn't remember earlier messages yet (Phase 3).
- `--space`, `--model` and `--prompt` (before `serve`), and `--time-limit` and `--record` (after it), work as for `ask`.

What it has answered is kept in `~/.local/state/clair/chat.db`: message ids only, no text.

### Keep it running
[`clair.service`](clair.service) starts it when you log in. Put the settings in a file only you can read, outside the repo:

```
mkdir -p ~/.config/clair ~/.config/systemd/user
(umask 077; ${EDITOR:-nano} ~/.config/clair/env)    # ANYTYPE_API_KEY=... and CLAIR_OWNER=..., one per line
cp clair.service ~/.config/systemd/user/            # change WorkingDirectory if the repo is elsewhere
systemctl --user daemon-reload && systemctl --user enable --now clair
journalctl --user -u clair -f                       # what it is doing
```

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
| `clair/spaces.py` | Anytype as the knowledge base: the overview and the two tools, `search` and `open` |
| `clair/names.py` | Matching the names, values and dates a model writes to what exists |
| `clair/anytype.py` | A read-only client for Anytype's native MCP (full tier). Only the code uses it |
| `clair/loop.py` | One question in, always one reply out |
| `clair/chat.py` | The chat interface, and the Direct Channel behind it |
| `clair/service.py` | The queue and the checkpoint: what is still to be answered |
| `clair/prompt.py` | The full and short system prompts, and the choice between them |
| `clair/__main__.py` | The terminal commands |

### The code gets the names and formats right, not the model
With the small MCP tier the model had to list spaces, describe types and write filter strings itself. Each mistake cost another slow model step. Now:

1. **Before the model starts,** the code reads the spaces, their types, and each type's properties and options, and puts them in the prompt. Types without objects are left out.
2. **The model says what it wants in plain names,** with two tools:
   - `search`: a type, conditions (`Status` `is not` `Done`), words, a space. All optional.
   - `open`: the number of a search result, to read its text.
3. **The code does the rest:** it matches names by spelling variant, plural or clear typo; checks values against the property's format and options; searches every space; filters and counts; and returns each match with its values, so most questions need no `open`.

When something doesn't exist, the error lists what does. Words that match nothing are dropped and the rest of the search is shown. A space that couldn't be searched is always named in the result.

Filtering happens in the code, over up to 2,000 objects per type and space (it says so if there are more). That way it doesn't depend on how the server's filters treat empty values, dates and bad data (H1).

### The instructions are read before the question
The model reads the same instructions for every question, which on a slow machine takes most of the wait for the first response. `prompt.instruct()` picks one of these, and the label is shown with every answer:

| Label | When | What |
|---|---|---|
| `[preloaded]` | The default | The full instructions are read ahead, and the model stays in memory for 30 minutes after an answer |
| `[short prompt]` | Less than 1.5 GB of memory is left with the model loaded, preloading failed, or `--prompt short` | Shorter rules, tool descriptions and overview. The model leaves memory after 1 minute |
| `[full prompt]` | Preloading was tried, but the backend reports that it read most of the prompt again | The full instructions, read with the question. The label tells you preloading isn't helping |

- **Nothing here depends on one model.** A backend implements `preload` and says why if it can't; the loop does the rest. The Ollama one sends the instructions without a question and then with a stand-in one, because models place the tools differently.
- **Memory is only checked on Linux with Ollama on the same machine.** Elsewhere it preloads; use `--prompt short` if that takes too much.
- **The instructions must stay the same to be reused,** so the overview has no object counts. They are read again when types, properties or options change, when the date changes, or after another program used Ollama's memory.
- `ask` preloads each time, which takes under a second if the last question was recent. For models that place the tools next to the question (llama3.2), the tools are read again each time, so `ask` gains less. The chat service does it at startup and after each answer.

### The user always gets a reply
| What goes wrong | What happens |
|---|---|
| Empty answer, or a tool call written out as text | Asks the model once more, then the code writes the reply |
| Ollama answers HTTP 500 | Retries once with thinking on, if the model accepts it. Then asks once more without tools |
| No response, or the time limit runs out | The code writes the reply |
| The model keeps calling tools | On the 14th step it is told to answer; if it still doesn't, the code writes the reply |
| Anytype stops answering | The code writes the reply |

Replies written by the code come from its own record of the turn: what it searched for and opened, and that nothing was changed. Thinking is never shown.

### No message is lost or answered twice
- **The stream only wakes the service.** What to answer comes from reading the chat back to the checkpoint, the `state_id` of the newest message handled. That id is set when this machine stores a message, so one that arrives late still counts as new.
- **A reply is tied to its message** by `reply_to` and an idempotency key. If the service stops between posting and noting it, it finds the reply and doesn't post another.
- **A reply that can't be posted** is kept and tried again. A message that makes the service crash twice gets a fixed reply, so it can't block the others.
- **Only one service can run** with the same checkpoint file.

### Tool results are cut to fit
Ollama silently drops the oldest messages when the context is full. So results share a fixed allowance (what the context leaves after the prompt), and one result can use at most two thirds. A cut result says so, and the model is told to pass that on.

## Records of each answer (planned with the chat service, #14)
The chat shows only the answer. `Turn.record()` already holds everything else: the question, the full prompt, each lookup with its result and time, the model and the reply. The chat service doesn't do this yet (use `--record FILE`). It will save one record per answer as an object in your home space, where only you and the bot can see it. To settle then: the bot's key must be able to create types and objects there (untested), and how long to keep records.

## Write path (designed, not built)
Phase 4 (#19) switches writes on. Until then there are two locks: `ToolGate` refuses every tool but `search` and `open`, and `AnytypeMCP` sends only the operations on its own list that the server also marks read-only.

The checks go into `ToolGate.call`, before the call is sent, so no model or prompt can skip them. The model proposes a write; the code allows it, returns an error the model can act on, or stops to ask the user:

1. Resolve the target object and read its name and type. `AnytypeSpaces` already knows the type's properties and options.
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
