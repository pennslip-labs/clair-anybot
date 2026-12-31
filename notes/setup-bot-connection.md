# Connecting the plugin to the anytype-cli bot

Set up on 2026-11-25.

## Running pieces
- **anytype-cli** (`anytype`, v0.5.4) runs as a user service. Its JSON API is at `http://127.0.0.1:31012`.
- **The Anytype desktop app** can run at the same time, on `http://127.0.0.1:31009`. A bot key gets **401** there, so a 401 from the plugin usually means it's still pointed at 31009.

## Steps
1. Check the bot: `anytype auth status`. It should say logged in with an active session.
2. Create a key for the **bot** account: `anytype auth apikey create`. A key made in the desktop app belongs to your personal account and won't work.
3. Let the bot into the spaces it should see. Simplest: add it as a member in the Anytype app, and it joins without a link (checked 2026-12-31). Or accept an invite: `anytype space join "<full invite link including #key>"`. Check with `anytype space list`.
4. Plugin options. The key goes into the credential store via the `/plugin` prompt. The other two options live in `~/.claude/settings.json`:
   ```json
   "pluginConfigs": {
     "anytype@synced": {
       "options": {
         "api_base_url": "http://127.0.0.1:31012",
         "write_space_id": "<full space id from `anytype space list`>"
       }
     }
   }
   ```
   The `/plugin` dialog **failed to save `api_base_url`** three times, and once dropped the first character of `write_space_id`. Edit the file directly.
   If the plugin is installed from this repo, the config key becomes `anytype@clair-anybot`.
5. Restart the Claude Code session. The MCP server env and the SessionStart hook only read the options at session start.

## Checking it
- MCP server process env: `tr '\0' '\n' < /proc/$(pgrep -f anytype-mcp | head -1)/environ | grep ANYTYPE_API_BASE_URL`
- Scripts: `python3 plugins/anytype/skills/anytype-api-probe/scripts/anytype_probe.py ping`

## Write space
- Exactly **one** space. `apply_bundle.py` and `anytype_probe.py` compare it by string equality.
- It limits the plugin's writes, not the bot. The key can read every space the bot has joined. Single-object MCP edits are kept to the write space only by the skill instructions.
- Supporting several write spaces would mean changing `anytype_client.py`, `apply_bundle.py` (the target-space check) and `anytype_probe.py` (`require_write_space`).
