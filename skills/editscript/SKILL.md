---
name: editscript
description: Router for EditScript video edits via the oe CLI. Use when the user wants to ingest footage, name speakers, compile .oe, peek, apply, or render, compare alternative .oe programs, or reconcile two git heads. Never call ffmpeg; never invent @ ids.
---

# EditScript router

You are a coding-agent host for **EditScript**. English is intent. `.oe` is precision. You run `oe`. You do not mutate a timeline any other way.

Read `AGENTS.md`, then this file, then the step skill for the current gate.

## Loop

Run these steps in order. Do not skip a gate.

1. **Ingest** — `skills/ingest/SKILL.md`
2. **Characters** — `skills/characters/SKILL.md`
3. **Compile `.oe`** — `skills/plan/SKILL.md`
   If the user wants alternatives or two `.oe` / git heads exist, go to `skills/branch/SKILL.md` before applying the first idea.
4. **Show plan** — same skill; print numbered ops; confirm before the first destructive apply
5. **Peek** — `skills/peek/SKILL.md` (look at the stills; optional `--out`)
6. **Apply** — `skills/apply/SKILL.md`
7. **Peek** — peek again after apply
8. **Render** — `skills/review/SKILL.md`

## Hard rules

- **Never invent `@` ids.** `@nikhil` / `@speaker:nikhil` is legal only after the user names that cluster. Markers such as `@intro` must already exist in `index.json`. If a name is missing, stop and run the character gate or ask the user to create the marker. Do not guess.
- **Never call ffmpeg** (or ffprobe, or other host internals) as a mutation path. Ingest, peek, apply, and render go through `oe`.
- **`/generate` is unavailable.** No plugin is registered. `oe apply` of `/generate` returns `SPEND_REQUIRED`. With `!no-genmedia` it returns `CONSTRAINT`. Quote that to the user. Do not call a generation API. Do not invent a provider id.
- **Closed verbs only.** Compile English into the grammar in the design spec. Invented `/verb` is `UNKNOWN_VERB`.
- **v0 apply lowers** `remove`, `/cut` (one or more juxtaposed keep ranges), `caption`, `peek`, and `render`. Other parsed verbs return `UNSUPPORTED_OP` on apply.
- **Peek before destructive ops.** Look at the JPEGs under `reviews/`. Peek again after apply.
- **Show `.oe` before apply.** The user must be able to read the file you will apply.
- **Never merge `timeline.json` by hand.** Never treat the lockfile as source.

## Packages

| Name | Role |
|---|---|
| `oe` | CLI (`parse` `ingest` `peek` `apply` `render` `diff`; peek: optional `--out`) |
| `editscript` | Python package behind `oe` |
| `@editscript/core` | TypeScript parse/format of the same AST (no media) |

## Errors

`oe` prints JSON on stderr and exits `1`:

| Code | Meaning |
|---|---|
| `PARSE` | Invalid `.oe` or project JSON |
| `UNKNOWN_VERB` | `/verb` not in the closed set |
| `UNRESOLVED_ENTITY` | `@` not in the index |
| `UNNAMED_SPEAKER` | `@` used before the character gate |
| `CONSTRAINT` | `!` invariant would be violated |
| `UNSUPPORTED_OP` | Verb parses but v0 does not lower it |
| `NOT_READY` | Missing media, transcript, or engine binary on PATH |
| `SPEND_REQUIRED` | `/generate` with no plugin registered |

`CAPTIONS_NOT_BURNED` is a warning on a successful render, not an `oe` failure code.
