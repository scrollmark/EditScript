---
name: peek
description: Extract 1-6 stills for an EditScript selector with oe peek. Look at the JPEGs before apply and again after apply. Never call ffmpeg.
---

# Peek

Extract stills for a selector. You must look at those images before a destructive apply, and again after apply.

## Command

```
oe peek SELECTOR --project DIR [--out DIR]
```

`SELECTOR` is EditScript selector text. The CLI wraps it as `/peek SELECTOR` and parses it.

Examples:

```
oe peek @intro --project DIR
oe peek @nikhil --project DIR
oe peek "[00:12.4..00:18.2]" --project DIR
oe peek @"we launched last year" --project DIR
oe peek "[0s..6s]" --project DIR
oe peek "[src: 8.64s..19.52s]" --project DIR
oe peek "[tl: 0s..6s]" --project DIR
```

On **`oe peek` only**, a bare range is timeline time (the output). Source is `[src: …]`. Inside a `.oe` file, a bare range is still source. After apply, peek the output with a bare range; before apply, peek keep-ranges as source.

Stills write to `DIR/reviews/peek-01.jpg` … `peek-06.jpg` (count clamped 1–6). The next peek overwrites the same names.

Default `--out` is `DIR/reviews`. Pass `--out DIR/reviews/a` when comparing programs so stills do not clobber. Stills already on disk stay when the lockfile changes; they are snapshots of whichever program was applied at peek time.

## You must look

Read the JPEG files. Describe what you see (who is on camera, jump cuts, leftover pause, captions). Do not apply based only on clocks.

## Errors

| Code | Typical cause |
|---|---|
| `UNNAMED_SPEAKER` | `@name` is not in `characters.json` |
| `UNRESOLVED_ENTITY` | Unknown marker/quote, or the selector resolved to no ranges |
| `NOT_READY` | No media on the project, or the engine binary is missing from PATH |
| `PARSE` | Selector did not parse |

Fix the gate (characters, ingest, `.oe`) rather than calling ffmpeg.

## When

- **Before apply** — peek every range you are about to remove or keep (`/remove`, `/cut`).
- **After apply** — peek the same selectors again (`skills/review/SKILL.md`).

## Do not

- Do not call ffmpeg.
- Do not invent `@` ids to peek.
- Do not skip looking at the stills.
