---
name: plan
description: Compile English into EditScript .oe, validate with oe parse, show a numbered plan (and optional dry-run journal). Confirm before the first destructive apply.
---

# Plan

Compile chat English into a `.oe` file the user can read. Show the plan. Do not apply yet.

## Compile

Write a `.oe` next to the project (often `DIR/script.oe` or a sibling path the user named). The file is a **complete program** relative to the ingested take (source clocks). Do not emit a one-line delta that only makes sense on an already-cut lockfile. Session edits mean rewriting the `.oe` in full, then apply.

Rules:

- Closed verbs only. Unknown `/verb` is `UNKNOWN_VERB`.
- Every `@` must already exist: confirmed character, marker, clip, or quote in the index. **Never invent `@` ids.** If the user said a name that is not in `characters.json`, return to `skills/characters/SKILL.md`.
- v0 apply lowers `remove`, `/cut` (one or more juxtaposed ranges — union keep-set), `caption`, `peek`, `render`. Other verbs parse and then `UNSUPPORTED_OP` on apply — do not emit them unless the user accepts that apply will fail.
- `/generate` is unavailable (no plugin / `SPEND_REQUIRED`). Do not emit `/generate`. If the user asks, quote that it is unavailable. `!no-genmedia` forbids it with `CONSTRAINT`.
- Constraints the user stated belong as `!` lines (`!preserve @hook`, `!no-genmedia`, …).
- `scope` is a keyword, not a `/verb`.

Validate:

```
oe parse FILE.oe
```

Expect JSON AST on stdout, exit `0`. On `PARSE` / `UNKNOWN_VERB`, fix the file. `oe parse` does not resolve `@` against the project; unresolved names surface on peek/apply.

## Keep islands

After characters are frozen, read DIR/index.json words. Print timed text with source clocks. Propose keep islands (hook, CTA, usable takes). Drop restarts. Emit one /cut with juxtaposed source ranges, plus /remove where pause > 400ms, plus /caption if the user asked for captions. Never invent @ markers. Peek keep ranges as [src: …] before apply. The user confirms the .oe.

## Show the plan

Print numbered ops from the `.oe`: verb, selector, params, and a transcript snippet for each selector you can resolve from `index.json` (quote, speaker span, pause query). Include constraints.

Optional clock check (does not write):

```
oe apply FILE.oe --project DIR --dry-run
```

`--dry-run` prints the journal JSON (algebra primitives plus recorded `caption` / `peek` / `render`) and leaves `timeline.json` / `journal.jsonl` unchanged. Use it to show resolved splits/deletes. It still enforces the character gate, constraints, `UNSUPPORTED_OP`, and `SPEND_REQUIRED`.

## Confirm

Before the **first destructive `oe apply` in this session** (any apply without `--dry-run` that can change the timeline), wait for the user to confirm the `.oe`. Peek (`skills/peek/SKILL.md`) is still required before that apply.

## Do not

- Do not apply in this skill.
- Do not call ffmpeg.
- Do not invent markers (`@intro`, `@hook`) — they must already be in `index.json`, or the user must add them there before you reference them.
