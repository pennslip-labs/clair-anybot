# The agent

Answers questions from your Anytype spaces with a local model. Phase 2 of [the roadmap](../notes/ROADMAP.md): **read-only**. So far it runs as a terminal command; the chat service (#14) comes next.

Python 3.10 or newer (tested on 3.13 and 3.15), standard library only.

## Use it
Needs [Ollama](https://ollama.com) with `qwen3.5:4b` pulled, and the anytype-cli bot running ([setup](../notes/setup-bot-connection.md)).

```
cd agent
export ANYTYPE_API_KEY=...        # the bot's key; read from the environment only
python3 -m clair check            # can the model and the bot be used?
python3 -m clair ask "When is my passport due?"
```

`check` also prints what the model is told about your spaces, so look there first when an answer is wrong.

`ask` shows only the answer. While testing, add (after `ask`):
- `--verbose` to see each lookup and how long each model response took
- `--record FILE` to add the full prompt, lookups, results and reply to a file, one JSON line per question. It holds content from your spaces, so don't commit it.

The exit code is 0 when the model answered, 1 when it didn't and 2 when the command was called wrongly.

| Setting | Default |
|---|---|
| `ANYTYPE_API_BASE_URL` | `http://127.0.0.1:31012` (the bot) |
| `OLLAMA_HOST` | `127.0.0.1:11434` |
| `--model`, `--think on\|off`, `--num-ctx` (before `ask`) | `qwen3.5:4b`, `on`, `8192`, as benchmarked |
| `--space NAME` (before `ask`, can be repeated) | every space the bot has joined |
| `--time-limit` (after `ask`) | 1200 seconds per question |

Without `--space` it reads **every space the bot has joined**. With it, the other spaces aren't read at all.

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
| `clair/prompt.py` | The system prompt |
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
Ollama silently drops the oldest messages when the context is full. So results share a fixed allowance (what the context leaves after the prompt), and one result can use at most two thirds. A cut result says so, and the model is told to pass that on.

## Records of each answer (planned with the chat service, #14)
The chat shows only the answer. `Turn.record()` already holds everything else: the question, the full prompt, each lookup with its result and time, the model and the reply. The chat service will save one record per answer as an object in your Direct Channel, where only you and the bot can see it. To settle then: the bot's key must be able to create types and objects there (untested), and how long to keep records.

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
