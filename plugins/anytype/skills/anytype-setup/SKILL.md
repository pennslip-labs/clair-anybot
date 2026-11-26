---
name: anytype-setup
description: This skill should be used when the user asks to "set up Anytype", "connect Anytype", "get my Anytype API key", "Anytype isn't working", "Anytype connection failed", or when any Anytype tool call fails with an authorization or connection error.
version: '0.1.0'
---

# Anytype Setup and Troubleshooting

The plugin talks to Anytype through the official Anytype MCP server, which calls the Anytype app's local API. The Anytype desktop app (or anytype-cli) must be running on the user's computer.

## What the connection is used for

The API key is used for reading (summaries, checking what a space contains) and for direct writes into one designated **write space**. Direct writes go through `apply_bundle.py` (see the anytype-build-import skill), never through one-off tool calls, and only into the space set as "Write space id" in the plugin settings, or into the single space a scoped key can see. A key that can see only a testing space is the safest choice. A SessionStart hook copies the key, address and write space from the plugin settings into environment variables for the plugin's Python scripts for that session only; restart the session after changing the settings. The scripts never print the key. The import-zip route still needs the desktop app, not the key. The optional `anytype-api-probe` developer skill reads the key from the `ANYTYPE_API_KEY` environment variable in the user's own shell. The Python script that validates bundles needs `python3` and the `jsonschema` package.

## First-time setup

Walk the user through these steps in plain language, one at a time:

1. Make sure the Anytype app is open and signed in.
2. In Anytype, open App Settings, then API Keys, then "Create new". Copy the key.
   - Alternative: run `npx -y @anyproto/anytype-mcp get-key` in a terminal and follow the prompts.
3. Enter the key when Claude prompts for the plugin's "Anytype API key" setting. It is stored in the system credential store and entered only once. To change it later, open the plugin's settings (or re-enable the plugin) and enter the new key.
4. Test by listing the user's spaces.

## Non-default setups

- The app's local API normally listens on `http://127.0.0.1:31009`. If the user runs anytype-cli, the port is usually `31012`. Change the plugin's "Anytype API address" setting to match.
- The `Anytype-Version` header in the connection settings must be a version the installed Anytype app supports. If calls fail with a version error, ask the user to update Anytype or the plugin.

## Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| Connection refused | Anytype app not running | Ask the user to open the app |
| 401 / unauthorized | Missing or wrong key | Recreate the key and re-enter it in the plugin's "Anytype API key" setting |
| Version error | Header version mismatch | Update Anytype or the plugin |
| No spaces returned | Key created in a different account | Recreate the key while signed in to the right account |

Never ask the user to paste the API key into the chat. Tell them to enter it in the plugin's settings prompt instead.
