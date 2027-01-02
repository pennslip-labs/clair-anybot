# Next: try Clair on the real bot

Written 2027-01-02 for the next session on the laptop. Everything here was tested offline only, except where it says so. Nobody has run this branch against the real bot yet.

**Branch:** `claude/dreamy-feynman-nfue1a`. It has `main` with PR #27 (merged) plus several chats (#25). No pull request yet: the owner wants to try it first.

**For Claude:** go through the list with the owner, one test at a time. They send the messages from the phone; you watch the log. Tick what passes and write down what happened, here. Don't print or commit the API key.

**Already working, says the owner (2027-01-02):** installing Clair and restarting it.

## Start
```
git fetch origin && git checkout claude/dreamy-feynman-nfue1a && git pull
(cd agent && python3 -m unittest)          # expect: 179 tests, OK
systemctl --user restart clair             # if installed as a service
journalctl --user -u clair -f              # the log; leave it open
```
Without the service: `cd agent && python3 -m clair serve` in a shell where `ANYTYPE_API_KEY` is set. The log is then in that terminal.

Messages written in other chats since Clair's last answer in the main one are answered at the first start, so a few replies may come at once.

## 1. Messages queue while the laptop is off (the owner's main question)
This is also the last part of the MVP goal (#14).

- [ ] Shut the laptop down, or stop both Clair and the bot. Wait a few minutes.
- [ ] From the phone, send three questions: two in the main chat and one in another chat, in between.
- [ ] Start the laptop and log in. Anytype's bot and Clair both have to be running.

**Expect:** the log says `a message arrived late, so waiting until Anytype has synced`, for 15 seconds to 3 minutes. Then each question gets exactly one answer, oldest first, in its own chat. Each answer takes 1 to 2.5 minutes, so the third can take a while.

- [ ] Restart Clair afterwards. Nothing is answered again.
- [ ] While it works on one question, send two more. They wait, and are answered in order.

## 2. Several chats (#25)
Use two chats besides the main one, with one of them inside a collection.

- [ ] A question in each chat gets one answer, in the chat it was asked in.
- [ ] The chat inside the collection works too. (Biggest unknown: whether the bot sees it at all.)
- [ ] 👀 shows on the message in the right chat, and goes away after the answer.
- [ ] Make a new chat while Clair is running and write in it. It is answered without a restart.
- [ ] Note how soon 👀 appears in a chat that isn't the main one. A few seconds: the space's stream works. Up to a minute each time: it doesn't, and only the once-a-minute look found the message.
- [ ] Send `remember: ...` in one chat, then `yes` in another. Nothing is saved, and the reply says that nothing is waiting in this chat. Then `yes` in the first chat saves it.

## 3. From PR #27, if not tried yet
- [ ] Ask for "high priority" tasks. The reply names pennslip-labs as not searched and says why. (Not if a memory already says what Impact means there: then it is searched.)
- [ ] Ask for open tasks in pennslip-labs. Tasks that are ticked done but still have the status To Do are left out.
- [ ] Tap a link in a reply on the phone. It opens the right object.

## If a chat gets no answer
See which chats the bot knows. Run this from `agent/`, with the key in the environment (with the service, load it first: `set -a; . ~/.config/clair/env; set +a`). It only reads:
```
python3 - <<'PY'
import os
from clair import settings
from clair.rest import Rest
space = settings.load()["home_space"]
for c in Rest(os.environ["ANYTYPE_API_KEY"], os.environ.get("ANYTYPE_API_BASE_URL")).rows(f"/v2/spaces/{space}/chats"):
    print(c.get("name") or "(no name)", "| main" if c.get("is_main") else "", "|", c["id"])
PY
```
- **The chat isn't listed:** the bot doesn't see it. Compare with a chat outside a collection.
- **It is listed:** look in the log for an error. The code is `chats`, `changes` and `messages` in `agent/clair/chat.py`, and `catch_up` in `agent/clair/service.py`.
- **No chat gets answers:** look in the bot's own output for "space is offloaded" (see "How the chat works" in `agent/README.md`).

## When it works
1. Tick the matching boxes in #25 and #14, and remove "tested offline only" from `agent/README.md` (Several chats) and `notes/ROADMAP.md` (step 5).
2. Ask the owner whether to open the pull request.
3. If section 1 passes too, the Phase 2 goal is met. Phase 3 is next: looking back through the chats (#17).
