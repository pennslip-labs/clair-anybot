# The agent

Answers questions from your Anytype spaces with a local model. Phase 2 of [the roadmap](../notes/ROADMAP.md): it changes nothing in the spaces it reads. It answers in the terminal or in an Anytype chat, and keeps [memories](#memories) in a home space you choose (start of Phase 3).

Python 3.10 or newer (tested on 3.10, 3.11, 3.13 and 3.15), standard library only.

## Use it
Needs [Ollama](https://ollama.com) with `qwen3.5:4b` pulled, and the anytype-cli bot running ([setup](../notes/setup-bot-connection.md)).

```
cd agent
export ANYTYPE_API_KEY=...        # the bot's key; read from the environment only
python3 -m clair check            # can the model and the bot be used?
python3 -m clair setup            # choose the home space (needed for memories)
python3 -m clair ask "When is my passport due?"
```

`check` also loads the model, reads the instructions ahead (see below) and prints what the model is told about your spaces, so look there first when an answer is wrong. It says what it is doing at each step, and shows each result as soon as it has it. The first time, loading the model can take minutes; it stops waiting after 10.

`ask` shows only the answer, and under it how the model got its instructions: `[preloaded]`, `[short prompt]` or `[full prompt]`. While testing, add (after `ask`):
- `--verbose` to see each lookup and how long each model response took
- `--record FILE` to add the full prompt, lookups, results and reply to a file, one JSON line per question. It holds content from your spaces, so don't commit it.

The exit code is 0 when the model answered, 1 when it didn't 2 when the command was called wrongly and 130 when you stopped it. Ctrl+C ends any command with one line that says which step it was in (`serve` ends with 0, as that is how you stop it).

| Setting | Default |
|---|---|
| `ANYTYPE_API_BASE_URL` | `http://127.0.0.1:31012` (the bot) |
| `OLLAMA_HOST` | `127.0.0.1:11434` |
| `--model`, `--think on\|off`, `--num-ctx` (before `ask`) | `qwen3.5:4b`, `on`, `8192`, as benchmarked |
| `--prompt auto\|short` (before `ask`) | `auto`: preload if possible, else the short prompt |
| `--space NAME` (before `ask`, can be repeated) | every space the bot has joined |
| `--time-limit` (after `ask`) | 1200 seconds per question |

Without `--space` it reads **every space the bot has joined**. With it, the other spaces aren't read at all.

## The home space
The space where the agent keeps what is its own: its Memory type and your memories. It isn't searched when answering.

1. In Anytype, make a new space and add only the bot to it, as Editor.
2. Run `python3 -m clair setup` and pick it from the list. Only spaces that you own, with just you and the bot in them, can be picked. Pick one made for this.

`setup` creates the Memory type there and saves the choice in `~/.config/clair/config.json`, with your identity (so `CLAIR_OWNER` isn't needed) and the keyword. It never saves the API key (only [`service install`](#keep-it-running) does). Run it again to choose another space; memories aren't moved. `--home NAME` skips the list, and `--keyword WORD` changes the word that starts a memory.

`serve` then answers in every chat of the home space (see [Several chats](#several-chats)). `serve --chat-space ""` uses the Direct Channel instead.

## Memories
In the chat, start a message with the keyword:

| You send | What happens |
|---|---|
| `remember: in pennslip-labs, Impact is the priority and I1 is the highest` | Clair shows what it understood and where it applies |
| `yes` or `no` | Saves it or drops it. Nothing is saved without a yes |
| `trigger: tasks, effort` | Changes only the trigger. `add trigger: to-do` adds to it, `trigger: always` clears it |
| `space: pennslip-labs` | Changes only where it applies (`all` for every space) |
| `memory: sort easy tasks first` | Changes only what it says |
| `remember` | Lists what is saved, numbered, and says if something can't be used and why |
| `remember 2` | Opens saved memory 2, to change it with the same lines |

`remember that ...` works too. There are three kinds:

| Kind | What the code does with it |
|---|---|
| **Property meaning** | "Priority is High" finds Impact I1 in that space. The model also sees `Impact (= priority) [I1 (= high), ...]` |
| **Leave out a space** | Skips it in searches unless the model passes its name, and says so in the result |
| **Note** (anything else) | Gives the model your own words: with a [trigger](#triggers), only for questions that fit it; without one, for every question. Whether it follows them depends on the model |

- **The code spots the keyword and does the writing.** The model only fills in a draft, with one tool that writes nothing. Text inside objects can't create a memory.
- **The names must exist.** The code checks the space, property and options when drafting and each time it reads the memory.
- **A second memory about the same property or space, or a note in the same words, replaces the first,** and Clair says so before you confirm.
- **Changing one part** works on the draft that waits for your yes, else on the memory you opened or saved last. You can send several lines at once, and `change the trigger to ...` works too. It takes a yes like any draft. No model is needed, except for `memory:` on a property meaning or a left-out space, because its parts have to be worked out again.
- **One property per memory.** If you name another property with options in the same message, Clair says that it isn't in the memory.
- **A new `remember:` drops a draft you hadn't confirmed,** and the reply says so.
- **A misspelled keyword** such as `renember:` still counts, if a colon follows it.
- **To delete one,** delete the object in Anytype. You can edit it there too. It is read again for every question.
- **A draft is lost if the service restarts** before your yes. Then send it again.
- **Saved memories are shared by all chats; drafts aren't.** A `yes`, `no` or change counts only for the draft or open memory of the chat you send it in. If another chat saved something about the same subject meanwhile, Clair shows you the draft again before saving it.

### Triggers
A trigger says when a memory matters: words, phrases or a short description, separated by commas or "or". Clair suggests one for a note and shows it before you confirm. To choose it yourself, end the message with it:

`remember: Acme always pays a month late. Trigger: Acme, late payment`

Notes about how to answer get none, so they are used for every question. `Trigger: always` does the same for any note.

For each question the code (`clair/triggers.py`, no model) compares the words with every trigger and gives each memory a strength:

| Strength | What happens |
|---|---|
| 90% or more | Given to the model as a strong match |
| 60 to 89% | Given as a possible match, to use only if it fits |
| Less | Not given |

- **The best phrase counts.** Its strength is the share of its words found in the question, in any order. Three found words are enough for a longer description. Words like "when", "ask" and "about" don't count.
- **Endings and small typos are matched** (invoices, invoice). Synonyms aren't: a trigger "invoice" doesn't match "bill", so add both. Endings and ignored words are English only.
- **At most 5 memories,** closest first, go with one question. They are added to the question, not the instructions, so the preloaded instructions stay the same.
- **Property meanings and left-out spaces always work in searches,** whatever their trigger. On a property meaning a trigger also points it out to the model; on a left-out space it does nothing.
- **To see the strengths,** use `ask --verbose` or `--record`. The chat service logs only the percentages.

### The Memory type
`setup` creates it in the home space, and adds a property that an older version of it lacks. Its properties are for finding memories; what a memory says is in the object's body.

| Property | For |
|---|---|
| Kind | Property meaning, Leave out a space, or Note |
| Applies to | One space, or All spaces. It can hold several values, ready for groups of spaces: Anytype can't change a property's format later. Until groups are built, a memory with more than one isn't used, and `remember` says so |
| Trigger | The words that call for the memory. Empty: a note is used for every question |
| Tag, Creation date, Last modified date | Anytype's own. Clair doesn't set tags, so they are yours to use |
| Space id (hidden) | Finds the space after a rename |

**Changing several at once:** the type's table shows Kind, Applies to, Trigger, Tag and the last change, and you can edit the cells there without opening a memory. On the desktop, select several rows and use Edit Properties in their menu (found in the app's code, not tried). `setup` makes every space you own or share an option of Applies to; run it again after joining a space. It sets the columns only when it creates the type, so your own changes to the table stay. What a memory says is in its body, so that can't be changed in the table.

The body of a note is your own words. The body of a property meaning is:

```
- Property: Impact
- Also called: priority
- I1 = high
## In your words
> Impact is the priority and I1 is the highest
```

Clair reads the lines above the first heading, so keep them there and in this form when you edit them. Other sections you add are ignored, and are lost if you later confirm a replacement in the chat. A memory has no title: the type uses Anytype's note layout, and lists show its first words.

## Chat
Without a home space, `serve` answers your messages in your Direct Channel with the bot. Create the channel first: open the bot's profile in Anytype and click Connect or Send message.

```
python3 -m clair serve            # without CLAIR_OWNER it lists who the owner can be, and stops
export CLAIR_OWNER=...            # your own identity from that list
python3 -m clair serve            # Ctrl+C stops it
```

**To chat in an ordinary space instead,** make a new space, add only the bot as a member in the app, as Editor (it joins without an invite link; checked 2026-12-31), then run `serve --chat-space NAME` or set `CLAIR_CHAT_SPACE` (in use since 2026-12-31). The service stops if anyone else is in that space or joins it. This is where memories and records will be kept, so a new bot can take over ([roadmap, Phase 3](../notes/ROADMAP.md#phase-3-memory-and-retrieval)).

### Several chats
In the home space (or the one in `--chat-space`) you can make as many chats as you like, for example one per topic and one for testing, and group them in collections. Clair answers in each of them, in the chat you wrote in. Using only the main chat is fine too. The Direct Channel stays one chat.

- **New chats are picked up by themselves,** usually at once and otherwise within about a minute.
- **One question at a time,** oldest first over all chats, because the local model does one thing at a time. A long answer in one chat holds up the others.
- **Discussions on objects are left out.**
- **A chat that can't be used doesn't hold up the others.** Clair answers the rest and tries it again later.
- Tested offline only so far (2027-01-02), not yet on the real bot.

### How the chat works
**If your messages never reach the bot,** look in the output of `anytype serve` for "space is offloaded: space is missing". On 2026-12-30 that stopped the Direct Channel until the owner tapped Connect again and sent a new message.

- **Only the owner gets answers.** The code compares the author's member id in that channel with the owner's, before the model sees anything. If they don't match exactly, there is no reply.
- **You can see that it is working.** After a second it puts 👀 on your message, and takes it off once the answer is posted. It also sends Anytype's status line ("Looking things up…" with moving dots), which the desktop and iOS code shows. The Android app can't show it (0.50.7 has no code for it), which is why there is a reaction too.
- **It only writes in those chats and the home space:** replies, the status line, the 👀 and memories you confirmed. Your other spaces stay read-only.
- **Each message is answered once, oldest first,** also those sent while it was off. The first time, it starts after the bot's last message in each chat.
- **Replies link to the objects they name,** and a tap opens them. The code adds the links, not the model, and only for objects it found in this answer. The model puts the number of the search result after each name, and the code takes it out and makes the link, so objects that share a name are kept apart by their id. If the model leaves the number out, such a name is followed by a link to each, labelled with when it was created. Your own properties are never used for this, as they can change or be missing. If a reply names none, it ends with "Looked at:" and up to three objects. `ask` shows plain text.
- **After the computer was off, asleep or offline, it waits for Anytype to sync first.** It notices this when a message arrives more than a minute after you sent it. The API doesn't say when syncing is done, so it waits until nothing has changed for 15 seconds, and at most 3 minutes.
- **Stopping it is safe.** With Ctrl+C or `systemctl --user stop clair`, a message it was working on is answered at the next start.
- **Each question stands alone,** also within one chat. It doesn't remember earlier messages yet (Phase 3).
- `--space`, `--model` and `--prompt` (before `serve`), and `--time-limit` and `--record` (after it), work as for `ask`.

What it has answered is kept in `~/.local/state/clair/chat.db`: message ids only, no text.

### Keep it running
On Linux with systemd, Clair can run in the background from the moment you log in. In the shell where `ANYTYPE_API_KEY` is set, after `setup`, and with no `serve` running in a terminal:

```
python3 -m clair service install     # also after changing the key or an option; options such as --model go before `service`
journalctl --user -u clair -f        # what it is doing
python3 -m clair service remove      # stops it and deletes the saved key
```

- **The key is saved** in `~/.config/clair/env`, unencrypted, in a file only you can read. This is the only command that saves it.
- **The bot has to start by itself too,** or nothing is answered after a restart. Stop `anytype serve`, then run `anytype service install` and `anytype service start`.
- **After updating the code:** `systemctl --user restart clair`. If you move the repo, install it again.
- To start at boot, before you log in: `loginctl enable-linger`.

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
| `clair/chat.py` | The chat interface, and behind it the Direct Channel or the chats of a space |
| `clair/triggers.py` | How closely a question fits a memory's trigger |
| `clair/memory.py` | Memories: the draft, the yes, and the home space they are written to |
| `clair/progress.py` | Shows what a command is doing |
| `clair/links.py` | The links in a reply, and which object a name means |
| `clair/background.py` | Installs the background service |
| `clair/settings.py` | What `setup` saves |
| `clair/rest.py` | Requests to the REST API, for the chat and the home space |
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

When something doesn't exist, the error lists what does. Words that match nothing are dropped and the rest of the search is shown.

**What wasn't searched is added to the reply by the code,** not left to the model: `(Not searched: pennslip-labs. "Impact" has no option "High"…)`. It goes away if the model searches that space again in a way that works. If your question names a space, as it is written in Anytype, only that space is reported.

**Long lists are written by the code.** With up to 8 matches the model gets every value and writes the answer. With more it gets the total, a few names and totals per property (counts, sums, earliest and latest), and the code puts the list (up to 50 objects) under its one or two sentences. Reading and writing 25 tasks took `qwen3.5:4b` five minutes, and it dropped some. Questions that start with "how many" or "how much" get no list.

**Open means open, also if the model forgets.** If the question asks for open or unfinished things and the search has no condition on Status or Done, the code leaves out the done ones. A Done box that was never ticked is shown as "no", because Anytype stores nothing for it and the model read that as unknown.

**Words are looked for in every type** if the type the model chose has no match: meeting notes can be Pages.

**Done means ticked or Status Done.** Tasks are often ticked with their Status left at To Do, so the code counts a task as done if either says so, in every condition on Status or Done. The result says how many disagreed. Status options called Done, Complete, Completed or Finished count, or one a memory says means done.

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
- **The stream only wakes the service.** It is one stream for the whole space, and the chats are also read about once a minute in case it misses something. What to answer comes from reading each chat back to its own checkpoint, the `state_id` of the newest message handled there. A chat without one starts from the checkpoint that older versions kept for the whole space. That id is set when this machine stores a message, so one that arrives late still counts as new.
- **A reply is tied to its message** by `reply_to` and an idempotency key. If the service stops between posting and noting it, it finds the reply and doesn't post another.
- **A reply that can't be posted** is kept and tried again. A message that makes the service crash twice gets a fixed reply, so it can't block the others.
- **Only one service can run** with the same checkpoint file.

### Tool results are cut to fit
Ollama silently drops the oldest messages when the context is full. So results share a fixed allowance (what the context leaves after the prompt), and one result can use at most two thirds. A cut result says so, and the model is told to pass that on.

## Records of each answer (planned for Phase 3, #17)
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
