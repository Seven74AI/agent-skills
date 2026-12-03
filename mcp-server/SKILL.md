---
name: mcp-server
provenance: ours
description: "Use when building or exposing an MCP server (FastMCP)."
version: 1.0.0
author: Hermes Agent
license: MIT
platforms: [linux]
metadata:
  hermes:
    tags: [mcp, fastmcp, server, streamable-http]
    related_skills: [cloudflare-tunnel-hosting]
---

# MCP Server (FastMCP)

Build + deploy a service's operations as MCP tools any agent can call remotely.

## When to Use

Exposing a service's operations as callable tools for remote agents (Cursor
cloud, Claude, any MCP client) over streamable HTTP — not a local CLI, not stdio.

## Spec & package

- Target **MCP 2026-07-28** — a stateless request/response protocol. No
  `initialize`/session handshake, no `Mcp-Session-Id`. Streamable HTTP requests
  carry `MCP-Protocol-Version`, `Mcp-Method`, `Mcp-Name` headers; `tools/list`
  is cacheable + deterministically ordered. (Roots / Sampling / Logging and the
  legacy HTTP+SSE transport are deprecated — don't adopt them.)
- Import **`from fastmcp import FastMCP`** (`fastmcp>=4.0`). The `mcp` 2.x SDK
  package is a different thing — install `"fastmcp>=4.0"` and verify with
  `python -c "from fastmcp import FastMCP"`.

## Architecture

The server is a **thin adapter over the domain core** (core/adapter split): every
tool is a short `@mcp.tool` wrapper that calls a core function. No domain logic in
the handlers — the whole surface is ~50 lines of wrappers, and a new interface or
tool never touches the core.

Long operations return a task handle + the client polls status — the stateless
protocol has no held-open session, so submit→task→poll is the idiomatic shape.

## Deployment

- **Own venv** (fresh Python 3.12) — don't reuse the Hermes base venv (its
  pydantic/pydantic_core is mismatched). For CLI runs `env -u PYTHONPATH
  <venv>/bin/python ...` (the shell leaks Hermes site-packages via PYTHONPATH);
  a systemd service has no such leak, so it just works.
- **systemd unit**: `WorkingDirectory`=repo, `ExecStart`=<venv>/bin/python
  <entry>.py, `EnvironmentFile`=<.env with the API keys>, `Restart=on-failure`.
- **Pick a free port — check `ss -tlnp` first.** A config file's port value is
  not proof the port is free: other services (readers, dashboards) already own
  common ports, and the config may collide.

## Remote access

Expose via Cloudflare tunnel + a dedicated Access app with a service token (see
`cloudflare-tunnel-hosting`). Programmatic clients send `CF-Access-Client-Id` +
`CF-Access-Client-Secret` headers; one token per consumer so revocation is
independent.
