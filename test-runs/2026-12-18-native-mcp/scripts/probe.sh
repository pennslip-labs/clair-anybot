#!/bin/bash
# usage: probe.sh <tier>   (key read from file into env, never printed)
export ANYTYPE_API_KEY="$(tr -d '[:space:]' < ~/Documents/bot_api_key.txt)"
t=$1; U=http://127.0.0.1:31012/mcp/$t
H=(-H "Authorization: Bearer $ANYTYPE_API_KEY" -H 'Content-Type: application/json' -H 'Accept: application/json, text/event-stream')
curl -s -m 20 -D hdr-$t.txt "${H[@]}" $U -d '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"probe","version":"0"}}}' > init-$t.txt
SID=$(grep -i '^mcp-session-id' hdr-$t.txt | awk '{print $2}' | tr -d '\r')
curl -s -m 20 "${H[@]}" ${SID:+-H "Mcp-Session-Id: $SID"} $U -d '{"jsonrpc":"2.0","method":"notifications/initialized"}' -o /dev/null -w "notif: %{http_code}\n"
curl -s -m 60 "${H[@]}" ${SID:+-H "Mcp-Session-Id: $SID"} $U -d '{"jsonrpc":"2.0","id":2,"method":"tools/list"}' > tools-$t.raw
echo "$t: init status $(head -1 hdr-$t.txt | tr -d '\r'), session=${SID:+yes}, tools bytes $(wc -c < tools-$t.raw)"
