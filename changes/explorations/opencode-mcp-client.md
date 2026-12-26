# Exploration: opencode-mcp-client

Investigated 2026-12-26. No repo change; the result is one entry appended to the user's global OpenCode config (`~/.config/opencode/opencode.json`) connecting this machine to the library server.

## OpenCode config basics

- OpenCode does not read `opencode.yaml`. V2 config is JSON/JSONC only: `opencode.json(c)` at the project root or under `.opencode/`, global config at `~/.config/opencode/opencode.json`. MCP servers live under `mcp.servers`.
- For a server that uses only a bearer header, the documented pattern is `oauth: false` plus `headers`, with `{env:NAME}` substitution instead of an inline secret.
- Config reloads live on save; no restart. `opencode mcp list` shows connection state.

## The entry

```json
"mcp": {
  "servers": {
    "library": {
      "type": "remote",
      "url": "http://192.168.1.239:8000/mcp",
      "oauth": false,
      "headers": {
        "Authorization": "Bearer {env:LIBRARY_MCP_TOKEN}"
      }
    }
  }
}
```

## Client-side gotchas

- The endpoint is `/mcp`, not `/`. `create_app` in `src/library/server.py` mounts `path="/mcp"`; the root URL serves only `/health`.
- `{env:LIBRARY_MCP_TOKEN}` resolves from OpenCode's process environment. The project `.env` belongs to docker compose and is invisible to OpenCode, so the token must be exported wherever OpenCode is launched.
- Symptom map:
  - HTTP **421** (curl or OpenCode): the server's `LIBRARY_ALLOWED_HOSTS` does not include the address used in the URL. Host protection rejects before the token check, so a valid token does not help. Fix on the server machine: add the LAN address to `.env`, restart the container.
  - **`needs authentication`** in `opencode mcp list`: the token env var is missing or wrong (401).

## Checks

- `curl http://<host>:8000/health` → `ok`
- `curl -X POST http://<host>:8000/mcp` → 401 without a token (421 first when the Host is not allowed)
- `opencode mcp list` → `library connected`, then a `search_library` call for a known phrase

## State when written

Entry appended and JSON validated; `opencode mcp list` saw the server. Left to the user: allowed hosts on the server machine (it answered 421 to 192.168.1.239 on 2026-12-26) and exporting `LIBRARY_MCP_TOKEN` on this machine.