---
name: anytype-plugin-bot-connection
description: How the anytype plugin is wired to the anytype-cli bot (port 31012) and the settings.json workaround for plugin options
metadata:
  node_type: memory
  type: project
  originSessionId: d5b74c8c-e4e0-4385-b528-d18130571124
  modified: 2026-11-26T00:34:13.202Z
---

As of 2026-11-25 the anytype plugin connects to the anytype-cli bot, not the desktop app:
- Bot API: http://127.0.0.1:31012. The desktop app also runs on 31009 and rejects the bot key with a 401.
- Options are stored in ~/.claude/settings.json under pluginConfigs["anytype@synced"].options: api_base_url and write_space_id. The API key is kept in the credential store.
- The /plugin dialog failed to save api_base_url three times, and it once dropped the first character of write_space_id. Both were fixed by editing settings.json directly.
- The write space is "claude testing grounds" (bafyreibyk4m3mq5y5qavgstddyqkc7lf4gkuflvujah7r5jfwccvlr5sfu.17lnep2udt5yl). The bot also sees pennslip-labs and one unnamed space.
- The bot only sees spaces it has joined. Join one by accepting the invite, e.g. `anytype space join "<link>"`.

**Why:** diagnosing a 401 from this setup took several rounds.
**How to apply:** for a 401, check the MCP process env (ANYTYPE_API_BASE_URL) and settings.json before suspecting the key. See also [[anytype-api-silent-failures]].
