---
name: branch
description: Use when the user wants two or more edit hypotheses, or when two .oe files or git heads must be reconciled. Not for the linear ingest-plan-apply loop.
---

# Branch

Compare complete programs. Git stays git. Do not invent `oe branch` or `oe merge`.

Apply replays each file from `baseline.json`. The lockfile is replaced, not stacked.

## Same project, two files (default)

1. Write `DIR/a.oe` and `DIR/b.oe` as complete programs (source clocks, closed verbs).
2. `oe parse DIR/a.oe` and `oe parse DIR/b.oe`.
3. `oe diff DIR/a.oe DIR/b.oe --project DIR`. Summarize the JSON (`keep` / `drop` / `only_ours` / `only_theirs`) for the user.
4. `oe apply DIR/a.oe --project DIR`, then peek into a distinct directory, then look at the JPEGs:

```
oe peek "[0s..6s]" --project DIR --out DIR/reviews/a
```

5. `oe apply DIR/b.oe --project DIR` (A's lockfile is gone; that is intended), then `oe peek "[0s..6s]" --project DIR --out DIR/reviews/b`. Look.
6. The user picks, or you rewrite a third complete `.oe`. Apply the winner. Peek default `DIR/reviews`.

Keep `a.oe` / `b.oe` as separate paths. Apply copies the file you applied onto `DIR/script.oe`.

## Git heads

1. Merge with git. The merge surface is `*.oe`. If `timeline.json` conflicts, take neither.
2. If `script.oe` conflicts, rewrite one valid program. Do not concatenate two `/cut` lines. Prefer one `/cut` with the agreed keep islands.
3. If `index.json`, `characters.json`, `baseline.json`, or `assets.json` conflict, stop and ask. Do not invent `@` ids.
4. `oe parse`, `oe diff` if both files still exist, `oe apply` the merged program, peek, then resume `skills/editscript/SKILL.md`.

## Do not

- Call ffmpeg.
- Three-way merge `timeline.json`.
- Apply A's delta on top of B's lockfile.
- Wrap git in `oe`.
