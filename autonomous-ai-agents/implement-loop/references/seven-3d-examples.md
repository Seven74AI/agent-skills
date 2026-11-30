# implement-loop — seven-3d worked examples

Concrete incidents from the seven-3d repo (Blender / MPFB / GPU character pipeline, French TTS)
that the generic rules in `../SKILL.md` were distilled from. Read these when working on
seven-3d, or when you need a vivid example of a generic pitfall. The rule is in the main file; this
file only holds the evidence. Text is kept as originally recorded in the seven-3d profile's
`implement-loop` v1.0.0.

## Environment values used by seven-3d (main file: "Per-environment configuration")

- `DISPATCH_BACKEND` = Cursor cloud agents (`cursor_sdk`); coder `composer-2.5`, planner/reviewer `grok-4.7`.
- `SDK_VENV`: `ls -d /root/.hermes/installs/<install>/environments/*/`, pick the dir whose `venv/bin/python3 -c "import cursor_sdk"` succeeds.
- Key check: `from cursor_sdk._client import _default_client; _default_client().me(api_key=KEY)`; model check `_default_client().list_models(api_key=...)`.
- `GITHUB_ORG` = `Seven74AI` (forks: coder may push but fail to open the PR with `must be a collaborator`).
- `REVIEW_APP` = `hermes-sevenai-reviewer` App / installation token (see `ship-pr`).
- `DELEGATION_PROOF` = a `bc-` cloud-agent id in the worker log.
- Coder dispatch `auto_create_pr=True`; reviewer `auto_create_pr=False` with `pr_url` in `CloudRepository`; fix coder `auto_create_pr=False` + `git checkout <branch>`.
- `VERIFY_ENV` = `git worktree add` the branch, `pip install -e '.[dev]'`, `pytest`, with only pytest + numpy as unit-test deps.

## Design-decision classification (Loop step 2)

Type (b) alpha-acceptable technical defaults actually seen in seven-3d plans, resolved by the parent
without asking the user:
- fail-closed policy choices: **encoder-fail → raise vs silent fallback**
- engine/enum probing
- **studio/light/camera numbers**
- retry/preemption policy
- object-discovery strictness: **exactly-one-armature**

## Data-seam divergence (Parallelism)

Two planners on parallel issues that shared a data seam diverged on:
- quaternion component order **`xyzw` vs `wxyz`**
- a **flat baked track vs clip+schedule**
- which side does the **looping**
- **absolute vs delta** values

The branches merged cleanly but the seam didn't connect — hence "lock the reconciled contract
verbatim into BOTH coder prompts".

## Vacuous-test tells (Pitfall 7) — original examples

- asserting on a fixture built already-identical (a **"silence" cloud that never moves**);
- matching a broad error (**"any ValueError containing 'neck'"** instead of the specific reason);
- a **"sampler" test that only re-runs the judge**;
- a gate matching by SUFFIX/SUBSTRING (**license allowlist**) or by the presence of a dict KEY
  (**`baseColorTexture` key with no images array**);
- a no-op stub that swallows its argument (`_ = call_id` then return);
- a getter tested only at its DEFAULT value (every config in the suite is the one smoke fixture);
- a helper asserted in isolation while its caller is what must use it (`build_argv()`);
- a fixture that cannot distinguish the wrong implementation: an **"uses skin.joints order not node
  order" test fed `joints=[0,1]` == node order**, so both orderings yield the same map — REVERSE the
  fixture to `[1,0]` so the wrong impl produces a DIFFERENT result.

## Tool-dependent stubs (Pitfall 10)

Acceptance criteria depending on **GPU, Blender, MPFB** — absent from the cloud build env — were left as
honest fail-closed `NotImplementedError` stubs with tests gating/skipping on tool absence, and the
reviewer was told explicitly which items were deferred.

## Package skeleton (Pitfall 11)

Two seven-3d issues both wrote `pyproject.toml` + the package dir; the planners disagreed on **flat vs
`src/`** layout. Pin it once before the planners run.

## Ground external-tool assumptions (Pitfall 12) — original incidents

- **Tool side — espeak-ng:** a plan assumed `espeak-ng -v fr-fr --pho` returns phoneme+durations —
  the real command exits 0 with EMPTY output (`--pho` is MBROLA data; `fr-fr` has no MBROLA voice),
  and the working call is `-x` (mnemonics, no durations → uniform scaling).
- **Test side — runtime dep leak:** the coder's VM carries runtime deps (**torch pulled by pocket-tts**)
  that the clean verify venv does NOT, so a test importing a runtime-only dep passes on the coder's box
  and fails in the clean venv — the self-reported pass count hides a dependency leak into the default
  suite; only the clean-venv re-run exposes it. Verify the suite in a venv with ONLY the declared
  unit-test deps (pytest + numpy), not the coder's full runtime env.
- **Library side — bpy/mathutils argument type:** `Matrix.LocRotScale(loc, (w,x,y,z), scale)` takes a
  4-tuple rotation and **Blender 4.5** raises `ValueError: rotation argument must be Matrix, Quaternion,
  Euler or None`, so the headless script aborts before writing the blend; pass
  `Quaternion((w,x,y,z))`. The reviewer catches this by reading the real API signature, not by running
  the tool.
- **Enum drift:** the Blender 4.5 engine id is **`BLENDER_EEVEE_NEXT`**, not `BLENDER_EEVEE` — probe the
  enum, never hardcode it.
