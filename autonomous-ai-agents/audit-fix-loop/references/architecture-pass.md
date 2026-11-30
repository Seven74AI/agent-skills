# Architecture pass — techniques

The architecture pass is a SEPARATE loop, run only after the bug loop converges and the user opts in ("full architecture pass"). The method itself (when to switch, the per-pass shape, when to stop) is in `SKILL.md` § "Classify, don't loop". This file holds the techniques that worked inside that loop. They are moved verbatim from the original SKILL.md, split into one item per technique.

Related pitfalls in `pitfalls.md`: the ARCHITECTURE-pass regression classes (operator semantics, ref-sync timing, cleanup ownership, return-shape widening), the "choke point MOVED the complexity" signal that reclassifies a bug as architecture debt, and moving jobs between module graphs.

## Techniques that work

- **(a) BREAK A CYCLE** by extracting a LEAF module (a context+hook, or a constants/select file) that every cycle member imports with NO edge back — `provider → audio-player → chrome → leaf` terminates — then verify `npx madge --circular <entrypoints>` shows no remaining cycle (madge may list unrelated cycles elsewhere: read them, confirm they are not yours).
- **(b) SPLIT A GOD MODULE** into LEAF hook/helper modules (pure functions/hooks, no new components) and keep the original component as COMPOSITION — effects/hooks in the SAME order, every ref/cleanup preserved, public props unchanged; assert the before/after line count dropped and the touched tests pass with count unchanged.
- **(c) UNIFY a scheduler/dedup** with one parameterized factory (hour/UTC-day/retry/in-flight), each job a thin wrapper — keep the SAME hours/delays so runtime behavior is unchanged, and do NOT touch a sibling scheduler with different semantics (e.g. a monthly catch-up).
- **(d) Consolidation gates BEYOND full suite + build:** the madge cycle check, plus a grep that the decoupled symbol (an artist page-size constant) no longer appears in the decoupled paths (queue/library/album).
- **(e) State the invariant, never a site list.** An error-boundary ('map errors to domain messages') or unify ('one shared helper') item under-scopes exactly like a bug fix when the ticket ENUMERATES sites instead of stating the invariant: the coder maps the 4 named leak sites and the next audit finds 4 more siblings, and the 'unified' route still inlines its own sequence. Phrase these as the invariant + 'grep EVERY error.message/error crossing a boundary' and 'grep ALL copies of the duplicated sequence' — the same grep-all mandate as a bug-fix ticket, never a fixed site list.
