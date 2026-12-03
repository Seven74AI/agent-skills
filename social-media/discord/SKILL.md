---
name: discord
provenance: agent-created
description: "Send messages/files to Discord via bot REST API."
version: 1.0.0
author: Hermes Agent
license: MIT
metadata:
  hermes:
    tags: [discord, messaging, social, delivery]
    related_skills: []
---

# Discord delivery

## When to Use

User asks to send/post a message, file, or embed to Discord — including from a non-Discord session (Telegram, CLI, cron), or when the `discordbot` connector shows disconnected. Use this instead of waiting on the connector.

Send messages/files to a Discord channel from any Hermes session (Telegram, CLI, cron). Uses the bot token directly via REST API — does NOT depend on the `discordbot` connector being connected.

## Credentials & channels

- Bot token + home channel in `/root/.hermes/.env`: `DISCORD_BOT_TOKEN`, `DISCORD_HOME_CHANNEL` (channel id), `DISCORD_ALLOWED_USERS`.
- `channel_directory.json` maps channel names → numeric ids (guild "7D"). Home channel `DISCORD_HOME_CHANNEL` is `#seven-ai`.
- Load the token without echoing it:
  ```bash
  export DISCORD_BOT_TOKEN="$(grep -E '^DISCORD_BOT_TOKEN=' /root/.hermes/.env | cut -d= -f2-)"
  ```

## Endpoint

`POST https://discord.com/api/v10/channels/{channel_id}/messages`

## Pitfalls

- **User-Agent is mandatory.** Default urllib/curl UA gets Cloudflare `403 error code: 1010`. Always send `User-Agent: DiscordBot (<name>, <version>)` (or a browser UA).
- **2000-char message cap.** Split into ≤1900-char chunks on paragraph boundaries; one message per chunk.
- **429 rate limit.** Read `retry_after` (seconds) from the JSON body, sleep `retry_after + 0.2`, retry. Bursts get throttled; the final chunk most often trips it — send it with a retry loop rather than failing the whole batch.
- **File upload is multipart form-data.** Field `file` (with `filename=` and content-type; `text/markdown` for .md) plus an optional `content` field for the caption.

## Reusable script

`scripts/send.py` — auto-loads token + default channel from `.env`, sends a file attachment and/or chunked text with User-Agent + rate-limit retry built in.

```bash
python3 scripts/send.py --file /path/file.md --text /path/content.md --caption "..."
# or override channel:
python3 scripts/send.py --channel 1505469899680649277 --text "/path or literal text"
```
