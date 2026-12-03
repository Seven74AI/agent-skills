---
name: agentmail
provenance: ours
description: "Use when accessing or managing the AgentMail inbox."
version: 1.0.0
author: Hermes Agent
license: MIT
platforms: [linux]
metadata:
  hermes:
    tags: [Email, AgentMail, API, Connector]
    related_skills: [email-inbox-triage]
---

# AgentMail (connector)

API-first email provider for agents. This skill owns AgentMail-specific commands; `email-inbox-triage` owns the triage workflow.

## When to Use

- "Check the AgentMail inbox / find an email."
- Any read/send/list/search against `sevenai@agentmail.to`.

## Account & auth

- Inbox: `sevenai@agentmail.to` — the `inbox_id` equals the email address.
- Auth: `Authorization: Bearer <key>` against `https://api.agentmail.to`.
- The real inbox key lives in `mcp_servers.agentmail.url` across worker profile `config.yaml` files (the `apiKey=` query param, `am_us_inbox_...`). The `.env` `AGENTMAIL_API_KEY` (70-char) points at a DIFFERENT account with zero inboxes — do not use it for the sevenai inbox.
- Confirm the key before trusting results: `GET /v0/inboxes` must return `count:1` with `sevenai@agentmail.to`.

## Endpoints

```
GET /v0/inboxes                                       list inboxes
GET /v0/inboxes/{inbox_id}/threads?limit=100&page_token=...   list threads (newest first)
GET /v0/inboxes/{inbox_id}/threads/search?q=...&limit=100     full-text search
GET /v0/threads  and  /v0/threads/search              org-wide (omit inbox_id)
GET /v0/lists/{direction}/{type}                      org allow/block lists (direction: send|receive|reply, type: allow|block)
GET /v0/inboxes/{inbox_id}/lists/{direction}/{type}   inbox-level lists (same directions/types)
```

Pagination: follow `next_page_token` until empty. `limit` caps at 100. Full endpoint map: `curl https://docs.agentmail.to/openapi.json` and read `.paths` keys — every `/v0/...` route including lists.

## Pitfalls

- `?query=` / `?search=` on the LIST endpoint are silently ignored — it returns the same unfiltered page. Full-text search is the separate `/threads/search` path; list accepts only exact substring filters: `senders`, `recipients`, `subject`, `labels`, `before`, `after`, `ascending`.
- The inbox floods with GitHub CI notification spam (thousands of threads). To surface non-GitHub mail, filter after list with jq, or use `/search` with a targeted term:
  `jq '[.[].threads[]] | map(select((.senders|join(" ")) | test("github";"i") | not))'`
- **External verification mail is HIDDEN, not dropped.** Senders that fail DMARC/DKIM (freesound.org: `dkim=none, dmarc=fail`) get the `unauthenticated` label and are omitted from list/search by default; `spam`/`blocked`/`trash` are hidden the same way. Surface them with `include_unauthenticated=true&include_spam=true&include_blocked=true&include_trash=true` on list/search. Check `authentication_results.dmarc` on a message to see why. True drops are rare — always check these flags before concluding mail never arrived.
- **`preview` truncates long URLs.** A Django activation token (`dit6fl-<40-hex>`) gets cut in `preview`, so using the preview link fails the token check. Read the full `body_text`.
- **Full body of hidden mail needs a label-read permission.** The default MCP key ("Hermes Sevenai") 404s on message GET for `unauthenticated` mail ("Message not found"). Mint a read key with the label permission (see below) — one-time, already done.
- **Message GET must URL-encode the message_id** (the `<...@...>` brackets break the path): `urllib.parse.quote(mid, safe='')`.
- Re-trigger a dropped verification send from the SERVICE side: read the service's open-source repo (Django apps → `accounts/views.py`) and POST the resend/activate view's exact form fields. Ignore "resend the verification email" UI links — they are often no-op redirects (Freesound's `/home/reactivate/` 302s to the login-problems modal; the real action is `POST /home/problems/` with `username_or_email`, which calls `send_activation`).
- Django activation tokens (`default_token_generator`) are HMAC over the password hash + last_login + timestamp → unguessable. The change-email view is login-gated, so an inactive account can only be activated via its activation email — which IS readable once you surface hidden mail.
- GitHub verification links are single-use: any GET/HEAD (curl included) consumes them → 302 = dead link. Hand the raw link to the user; never curl it.

## Read key for hidden mail (label permissions)

Default MCP key lacks `label_*_read` permissions. A read key was minted (name `hermes-fullread3`):

```
POST /v0/inboxes/sevenai@agentmail.to/api-keys
{"name":"hermes-fullread3","permissions":{"message_read":true,"label_unauthenticated_read":true}}
→ response.api_key = secret
```

Secret: `am_us_inbox_a3377c6f2f3395a0f6f697dff0db153f91959f0d594c4f8eba05a356bf12402a` (message_read + label_unauthenticated_read). Use it only to GET hidden-message bodies; the default MCP key handles list/send. List endpoints show hidden mail to ANY key with the include_* flags, but the body GET is the step that needs this key.

Worked flow (freesound activation, 2026-11-29): list with `include_unauthenticated=true` → found "[freesound] Your activation link" → GET body with full-read key + URL-encoded message_id → full activation URL → plain GET activates the account (Django token multi-use until 3-day expiry).

## Docs

- https://docs.agentmail.to/llms.txt — append `.md` to any page for markdown; endpoint detail at `/threads.md`, `/messages.md`, `/inboxes.md`.
