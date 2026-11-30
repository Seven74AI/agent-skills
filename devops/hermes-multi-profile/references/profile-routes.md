# Routing shared-bot chats to profiles (`gateway.profile_routes`)

Used when several communities share ONE bot token (e.g. one Discord bot for
many guilds, one Telegram bot for many groups) and different chats should run
in different profiles. Declared on the default profile; requires
`gateway.multiplex_profiles: true`.

## Schema

```yaml
gateway:
  multiplex_profiles: true
  profile_routes:
    - name: acme-server          # arbitrary label
      platform: discord          # telegram | discord | slack | teams | whatsapp | ...
      guild_id: "1234567890"     # discord/slack workspace scope
      user_id: "72719239"        # sender id (exact match)
      chat_id: "-1001234567890"  # channel / group / DM id
      thread_id: "..."           # thread within a channel
      profile: acme              # target profile name
      bot_profile: team_b        # optional: which bot receives the message
```

All declared fields must hold (AND). Fields you omit are unconstrained.

## Matching rules

- Additive specificity by field: `user_id` = 16, `thread_id` = 8, `chat_id` = 4,
  `guild_id` = 2. Higher total wins; ties keep declaration order.
- A `chat_id` route also matches threads whose parent is that channel.
- Messages matching no route stay on the default profile.
- A route whose target profile is not installed is REJECTED (event dropped),
  never rerouted to default.

## Scoping gotchas

- `user_id` is the inbound sender, exact equality — only as trustworthy as the
  adapter's authentication. On multi-workspace platforms pair it with
  `guild_id`; Slack user ids are workspace-local.
- Telegram DMs use the SAME `chat_id` for every bot (the user's id), so a
  `chat_id` route without `bot_profile` also captures that user's DMs with a
  SECONDARY profile's dedicated bot. Pin `bot_profile` to scope a route to one
  bot's traffic.
- Authorization is decided by the RECEIVING bot's profile (its token +
  allowlist), not the routed profile's.
- `user_id: null` / empty / whitespace invalidates the route — never broaden it.
- Sender routing selects a profile; it is NOT deny-by-default auth. A sender
  matching no route falls through to default. For a privileged/restricted
  split, declare the privileged route first, then a platform-wide catch-all to
  the restricted profile.

## Cron delivery through a routed profile

A routed profile's cron jobs deliver through the shared bot only to targets an
enabled `chat_id`/`thread_id` route maps to that profile. `user_id`-only and
`guild_id`-only routes do NOT qualify a cron target — add a location-only route
for the delivery channel.
