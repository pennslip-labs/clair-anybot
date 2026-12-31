# How private is a Direct Channel?

Written 2026-12-28 from Anytype's docs and the Cure53 audit of any-sync. Nothing here was tested on the bot, and the source code wasn't read. It matters because the agent's chat and memories are planned to live in the Direct Channel between the owner and the bot (`ROADMAP.md`, "Access and privacy").

> Changed 2026-12-31: memories will live in an ordinary private space instead, so that a new bot can take over. Unlike a Direct Channel, people can be added to it, so the agent checks its members.

## Short answer
Nothing found suggests that other members of a shared space, or Anytype, can read a Direct Channel. The weak points are on our side: the bot's account, its API key and the computer it runs on.

## What the sources say

| Question | Answer | Source |
|---|---|---|
| Who is in it? | Exactly two people, with equal rights and no admin. Nobody can be added or removed. | [Direct Channels][dc] |
| Is it tied to the shared space? | No. It exists separately, so the shared space's owner gets no access through it. | [Direct Channels][dc] |
| How is it created? | One person clicks Connect or Send message. Both devices then work out the same channel from both people's keys, with no server or invite. | [Direct Channels][dc] |
| Can it hold objects? | Yes, either person can create them. | [Direct Channels][dc] |
| Can Anytype read it? | Its docs say no: content is encrypted before it syncs, and the backup nodes don't hold the key to the content. | [Privacy & Encryption][pe] |
| What happens on leaving or deleting? | Only your own copy goes. The other side keeps theirs. | [Direct Channels][dc] |

## The security audit
Cure53 audited any-sync, the encrypted sync layer, in November and December 2025. The [summary][audit] was published 2026-10-27 with the full report. It found 17 issues and still "leans positively" overall. It covered the protocol, not the apps, the bot (anytype-cli) or the API server as a whole.

| Finding | Affects a Direct Channel? |
|---|---|
| **ANY-01-011, open:** anyone who knows a space's id can download its encrypted updates from a sync node. They can't read them, but can see when changes happened and roughly how big they were. | Probably. The report describes it for chats in general. It leaks activity, not content. |
| **ANY-01-001, fixed:** an invalid public key could crash a device or node. The report's example uses one-to-one spaces. | Yes, but it was a crash, not a way to read content. |
| **ANY-01-010 and 013, addressed:** leaked auto-approval invite links gave access to a space. | Not directly, since Direct Channels have no invites. It does affect the **shared** spaces the bot joins: prefer request-to-join links. |
| **ANY-01-005, addressed:** Local API session tokens never expired. | Yes, through the bot's API key. API v2 keys can now expire, be read-only and be limited to chosen spaces. |

## Where our risk is
1. **The bot is the other person.** Whoever has the bot's account key, or an API key that covers the Direct Channel, can read everything in it.
2. **One key for everything.** If the Claude Code plugin uses the same bot key as the agent, it can read the memories too, and what it reads goes to a cloud model.
3. **The computer.** Anytype's docs say its local search indexes are not encrypted. The agent's own search index and checkpoint will also hold private text.
4. **Old content stays readable to a stolen key (inference).** The channel comes from the two accounts' keys, and members can't be removed. The docs describe no way to change its key, so assume a leaked bot account exposes the whole history and can only be fixed with a new bot account.
5. **Cloud models, later.** Using one sends the chat and the chosen memories to that provider.

## What to do about it
- Give the agent its own API key, and the plugin a separate one that can't see the Direct Channel. Check that anytype-cli can create limited keys.
- Keep the bot's account key and API key out of plain text files, and use disk encryption on the computer it runs on.
- Keep the agent's index and checkpoint in a folder only its user can read, outside any cloud-synced folder.
- Don't store passwords or similar secrets as memories.
- Say clearly when a cloud model is in use.

## Still to test on the bot
- Whether the API lists the Direct Channel at all. The captured spec's space rows have only an id, name, description and icon, so there may be no field that marks a space as a Direct Channel. If not, the owner has to choose it in the config, and the code should check that it has exactly two members.
- Whether a limited API key can include or leave out the Direct Channel.
- Whether the bot can start the channel, or the owner has to.

[dc]: https://doc.anytype.io/anytype/collaborate/chats/direct-channels
[pe]: https://doc.anytype.io/anytype/data/privacy-and-encryption
[audit]: https://community.anytype.io/t/cure53-security-audit-of-anysync/31366
