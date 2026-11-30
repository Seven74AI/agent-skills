# GitHub Projects v2 board — setup recipe

Coordination board for cross-repo work ("Development", Seven74AI, number 1,
`https://github.com/users/Seven74AI/projects/1`). Triage labels + Status +
Priority are the three axes.

## Prerequisites

- Token needs the `project` scope. A classic PAT's scopes are fixed at creation —
  `gh auth refresh -s project` does NOT add scope to an existing `ghp_` PAT; it
  starts a browser OAuth flow and swaps the PAT for an OAuth token (won't
  self-complete headless). Fix: regenerate a classic PAT with `project` scope,
  then `gh auth login --with-token`. Verify: `gh auth status | grep project`.

## Create + link repos

```bash
gh project create --owner Seven74AI --title "Development" --format json
# → {number, id, url}

for r in music-library kb-agent the-swarm agent-workflow; do
  gh project link <number> --owner Seven74AI --repo Seven74AI/$r
done
```

## GraphQL notes

- Seven74AI is a **User account, not an Organization** — queries use
  `user(login:"Seven74AI")`, not `organization(...)` (org query → `NOT_FOUND`).
- The `gh project` CLI has no field-edit/option-edit subcommand — use GraphQL to
  add fields or change single-select options.

## Add a single-select field (e.g. Priority P1/P2/P3)

```graphql
mutation {
  createProjectV2Field(input: {
    projectId: "<id>",
    dataType: SINGLE_SELECT,
    name: "Priority",
    singleSelectOptions: [
      {name: "P1", description: "Critical", color: RED},
      {name: "P2", description: "Normal", color: YELLOW},
      {name: "P3", description: "Low", color: BLUE}
    ]
  }) {
    projectV2Field { ... on ProjectV2SingleSelectField { id name options { id name } } }
  }
}
```

Two GraphQL gotchas: every option requires a `description` string (omitting it →
`missingRequiredInputObjectAttribute`); the field selection must use the inline
fragment `... on ProjectV2SingleSelectField` (direct field selection on the union
→ `selectionMismatch`). Default board fields already include Status (Todo / In
Progress / Done), Labels, Repository, Assignees, Milestone, Linked pull requests.
