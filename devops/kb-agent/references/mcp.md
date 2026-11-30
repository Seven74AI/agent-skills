# kb-mcp — JSON-RPC usage (streamable HTTP)

Server: `kb-mcp.service`, port **8002**. Endpoint `http://localhost:8002/mcp`.
**Streamable HTTP** transport (MCP protocol ≥ 2025-03-26; the older "HTTP+SSE"
transport is deprecated). Stateless JSON-RPC: `initialize` → `tools/call`.

SSE is NOT a separate transport — it is an optional streaming mechanism inside
Streamable HTTP. This server (FastMCP stateless) streams responses as
`text/event-stream` by default, so the body prefixes `event:` lines before each
`data:` payload. A client that omits `text/event-stream` from `Accept` instead
gets a plain `application/json` body. Stateless, so no `Mcp-Session-Id` header
is required in practice.

## Tools

| tool | args | notes |
|---|---|---|
| `detect_type` | `url: str` | returns `{type, ...}` (content-type router) |
| `submit_url` | `url: str`, `tags: str = ""` | immediate full-pipeline task |
| `ingest` | `url: str`, `tags: str = ""` | deferred → `ingest_queue` (batch) |
| `ingest_playlist` | `playlist_url: str`, `tags: str = ""` | expands a YouTube playlist, queues each video |
| `bulk_import` | `urls: list[str]`, `tags: str = ""` | queues a list |
| `run_batch` | *(none)* | detached batch collector (download+transcribe+dispatch) |
| `list_tasks` | `limit: int = 100` | task rows |
| `get_task` | `task_id: str` | task + steps + error/traceback |
| `retry_task` | `task_id: str` | re-queue a failed/paused task (resets failed steps) |
| `resume_task` | `reason: str = ""` | resume paused tasks matching a reason |
| `search_notes` | `query: str`, `limit: int = 50` | search the vault |
| `get_note` | `slug: str`, `content_type: str = None` | fetch a note |
| `watch_source` | `page_url`, `item_pattern`, `item_url_template`, `cadence_seconds: int = 86400`, `baseline: bool = False` | register a recurring listing watch |

`tags` is comma-separated (`"kentcdodds,ai-guide"`), stored on the task/queue row
and appended to the note's `tags:` frontmatter.

## Worked example (Python stdlib)

```python
import json, urllib.request

BASE = "http://localhost:8002/mcp"

def rpc(method, params, rid=1):
    req = urllib.request.Request(
        BASE,
        data=json.dumps({"jsonrpc": "2.0", "id": rid, "method": method, "params": params}).encode(),
        headers={"Content-Type": "application/json", "Accept": "application/json, text/event-stream"},
    )
    body = urllib.request.urlopen(req, timeout=120).read().decode()
    line = next(l for l in body.splitlines() if l.startswith("data:"))  # skip SSE event: lines
    return json.loads(line[len("data:"):])

rpc("initialize", {"protocolVersion": "2024-11-05", "capabilities": {},
                   "clientInfo": {"name": "hermes", "version": "1"}})

# queue a playlist
print(rpc("tools/call", {"name": "ingest_playlist",
    "arguments": {"playlist_url": "https://www.youtube.com/playlist?list=...",
                  "tags": "kentcdodds,ai-guide"}}, rid=2))

# run the batch collector (detached)
print(rpc("tools/call", {"name": "run_batch", "arguments": {}}, rid=3))
```

`tools/call` returns
`{"content": [{"type": "text", "text": "<json-string>"}], "structuredContent": <object>, "isError": ...}`.
Read `structuredContent` (already parsed) or `json.loads(content[0]["text"])`.

## Retrieving the tool list at runtime

`tools/list` returns the full schema for every tool (name, args, types) —
prefer that over re-reading `agent/mcp/server.py` when signatures are in doubt.
