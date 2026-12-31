# Next: memories created from the chat

Written 2026-12-31 as the starting point for the next session. Nothing here is built yet.

## Where things stand
- The chat service works from the phone. Clair answers only the owner, in **CLAIRs Space**: owned by the user, with the bot as Editor and nobody else. This is the home space where memories will live (`ROADMAP.md`, Phase 3).
- It runs in the background of a Claude session on the laptop, started with `serve --chat-space "CLAIRs Space"`, and stops when that session does.
- Real answers so far: "hi" 61 s; high-priority tasks 91 s (left out pennslip-labs without saying so); Impact I1 tasks in pennslip-labs 138 s (correct).

## The idea (decided by the owner)
A keyword in a chat message tells the agent to create a memory. Preferences are then kept as memories and not hardcoded. The first two cases:

1. **How to read a property's values.** Example: in pennslip-labs, priority is called Impact, with options I1, I2 and I3. The owner hasn't confirmed yet that I1 is the highest, so the first memory should come from them.
2. **Which spaces to leave out of everyday answers.** Example: claude testing grounds, which holds benchmark data. It should still be searched when the owner names it.

## Proposed, to settle first
- **The code spots the keyword, not the model,** and only at the start of the owner's message (such as "remember: ..."). Text inside objects must never create a memory. The owner chooses the word.
- **The code does the writing.** `ToolGate` stays read-only for the model. The only new write is creating or changing a memory in the home space, after checking its members as before each reply.
- **Confirm before saving:** Clair replies with what it understood and where it applies, and saves it after a yes. The service answers each message alone today, so it has to remember the pending draft.
- **A memory needs a part the code can use,** not only a sentence: the space, the property and what its values mean, or the space to leave out. The code checks these against what exists. A plain sentence would depend on the model following it.
- **Scope:** as in Phase 3 (one space, a group of spaces, or all spaces).
- **Seeing, changing and removing memories:** they are Anytype objects, so the owner can edit them in the app. Decide whether chat commands are needed too.
- **Prompt size and speed:** memories go into the preloaded instructions, so a changed memory means they are read again once.

Not tested: whether the bot's key can create types, properties and objects in CLAIRs Space. Check this first, with the owner's go-ahead.

## Bugs that memories don't solve
Fix these in the code either way:
1. **A space that couldn't be searched can go unmentioned.** `search` tells the model "Not searched: ...", but the model can leave it out. The code should add it to the reply. (Seen with "high priority": pennslip-labs has no option "High". The model's lookups weren't recorded, so this cause is likely but not proven.)
2. **"Open" goes by status, not the done checkbox.** The prompt says "Status is not Done". Many tasks in pennslip-labs are ticked done while their status is still To Do or In Progress.

## Also waiting
- **Key storage and background service:** a `setup` command that checks the key, saves it privately and picks the owner and the chat space, then `clair.service`. The README's version needs a hand-written `~/.config/clair/env`.
- **Answer records** as objects in the home space.
- **Speed:** 1 to 2.5 minutes per answer is slow for a chat.
- **A new bot on a new computer** would answer old messages again (`ROADMAP.md`, Phase 3).
