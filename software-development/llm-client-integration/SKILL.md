---
name: llm-client-integration
provenance: agent-created
description: "Use when calling an LLM from code. Reasoning truncation."
version: 1.0.0
author: Hermes Agent
license: MIT
platforms: [linux, macos]
metadata:
  hermes:
    tags: [llm, openai-compatible, reasoning, api-client]
    related_skills: []
---

# LLM Client Integration

## When to Use

Calling an LLM from an OpenAI-compatible client, or debugging a response that
came back empty, short, or truncated — especially with a reasoning model.

How to call an LLM from an OpenAI-compatible client and diagnose empty or
truncated output — especially reasoning models (DeepSeek `-v4-pro`/`-reasoner`,
OpenAI `o-*`, any R1-style model).

## Reasoning models: the core gotcha

A reasoning model burns output tokens on a hidden chain-of-thought BEFORE
writing the answer:

- `message.reasoning_content` = the chain-of-thought.
- `message.content` = the answer — EMPTY until reasoning finishes.

A client that reads only `message.content` returns empty whenever reasoning is
still running or consumed the whole budget.

## Client setup (both required)

1. **Set `max_tokens` high enough for reasoning + answer.** Reasoning alone can
   burn 10–15K tokens on a large prompt, so a "generous" 8–16K cap silently
   truncates the answer. Use 64K (or the model's documented max). Do not omit
   `max_tokens` and trust the server default.
2. **Read `content` with a `reasoning_content` fallback:**

   ```python
   content = message.get("content") or message.get("reasoning_content") or ""
   ```

   The fallback returns the *thinking*, not a real answer — it is a last resort
   so the pipeline writes *something* instead of an empty file. It is not a
   substitute for giving the model enough budget.

## Diagnosing truncation

- `finish_reason == "length"` → token budget exhausted → truncation, not a bad prompt.
- `usage.completion_tokens == max_tokens` (or near it) → same tell.
- **Truncation is NON-DETERMINISTIC.** Chain-of-thought length varies run to
  run, so the same call intermittently returns empty ↔ short ↔ full.

## Pitfalls

- **"Works in isolation, fails in the pipeline" + a non-deterministic failure =
  usually the SAME bug, not an environment difference.** Before diffing
  config/env between a standalone repro and the real pipeline, add a debug
  print INSIDE the pipeline path (log the args, config fields,
  `len(response.content)`, `tokens_out`) and compare against the repro. Chasing
  env differences on a non-deterministic truncation wastes hours — the repro
  just happened to hit a short-reasoning run.
- **`load_dotenv` defaults to `override=False`.** Under systemd an
  `EnvironmentFile` var wins over the `.env` file the app loads, so the service
  and a shell repro can resolve different keys/models from the same files.
  Compare `len(config.api_key)` and the model string from inside the pipeline,
  not by reading the files.
- **A too-small `max_tokens` does not fail loudly — it truncates.** The API
  still returns 200 with valid-looking but shortened `content`; the only symptom
  downstream is a quality gate or consumer rejecting the output. Check
  `finish_reason`, not the HTTP status.
