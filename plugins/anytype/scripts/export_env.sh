#!/bin/bash
# SessionStart hook: hand the plugin's settings to the Bash tool as environment variables.
# Claude Code does not export CLAUDE_PLUGIN_OPTION_* to commands Claude runs, only to hooks.
# Exports go to CLAUDE_ENV_FILE, which Claude Code applies to later Bash commands in this session only.
# A value already set in the user's own environment always wins. Nothing is printed.
[ -n "$CLAUDE_ENV_FILE" ] || exit 0
emit() { # name value
  [ -n "$2" ] || return 0
  [ -z "${!1}" ] || return 0
  printf 'export %s=%q\n' "$1" "$2" >> "$CLAUDE_ENV_FILE"
}
emit ANYTYPE_API_KEY "$CLAUDE_PLUGIN_OPTION_API_KEY"
emit ANYTYPE_API_BASE_URL "$CLAUDE_PLUGIN_OPTION_API_BASE_URL"
emit ANYTYPE_WRITE_SPACE_ID "$CLAUDE_PLUGIN_OPTION_WRITE_SPACE_ID"
exit 0
