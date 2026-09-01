# Script as source, replay apply, and parallel `.oe`

Date: 2026-09-01  
Status: draft design (not yet implemented)

This slice is host + skills. No new grammar, no new verbs, no generate plugins, no git porcelain, no NLE adapters.

Success: `.oe` is the merge surface; `oe apply` replays a full program from the ingest baseline (idempotent); media is content-addressed and path-portable; agents can compare two programs and peek both without clobbering stills; git stays git.

## 1. Architecture

Same four layers: `.oe` → AST → mutation algebra → `oe`. No new package.

The disk project today treats `timeline.json` as the live working tree and `oe apply` as a delta on that tree. That is wrong once two programs exist. Re-applying `/cut` against an already-cut timeline double-cuts. Merging two applied timelines fights on minted clip ids (`clip-0.1` vs a different split tree).

Correct stack:

| Layer | Role | Git |
|---|---|---|
| `*.oe` | Source program. Complete. The PR. | Merge as text |
| `baseline.json` | Ingest snapshot (full take, `clip-0`). Input to lower. | Commit. Rarely changes |
| `assets.json` | `media_id` → filename + search paths | Commit |
| `index.json` / `characters.json` | Words, markers, named speakers | Commit. Stable after ingest + character gate |
| `timeline.json` | Last successful apply. Lockfile. | Commit. Never three-way merge |
| `journal.jsonl` | Journal of that apply | Gitignore. Rewrite each apply |
| `captions.srt` | Derived from `/caption` | Gitignore. Rewrite each apply |
| `reviews/` | Peek stills | Gitignore |
| Media files | Takes, renders | Gitignore |

`oe apply FILE.oe` is `lower(script, baseline, index)`, then write the lockfile. It is a rebuild, not a patch. The session loop already writes a complete `.oe`; this makes apply match that.

Times stay `fractions.Fraction` / `RationalTime`. Never float as source of truth.

Git is the version store. `oe` does not grow `branch`, `merge`, `commit`, `checkout`, or `diff` wrappers around git. Agents run git. `oe diff` compares programs, not commits.

## 2. Baseline and replay apply

### 2.1 `baseline.json`

Same JSON shape as `timeline.json` (fps, tracks, clips). Written by `oe ingest` as a copy of the post-ingest timeline. Apply never writes it. Re-ingest replaces it (and replaces `timeline.json` with the same full take, as today).

### 2.2 Apply

```
oe apply FILE.oe --project DIR [--dry-run]
```

1. Load project. Resolve baseline (below).
2. `parse_oe` of `FILE.oe`.
3. `lower(script, baseline, index)` — **not** `lower(script, project.timeline, index)`.
4. Print journal JSON on stdout (same as today).
5. `--dry-run`: stop. Write nothing.
6. Else: write `timeline.json` from the lowered timeline; replace `journal.jsonl` with one line (this run); copy formatted script to `DIR/script.oe` (the file just applied, even if the argument was `a.oe`); if the journal includes `caption`, rewrite `DIR/captions.srt`. Parallel hypotheses must live at other paths (`a.oe`, `b.oe`) if both files need to remain.

Idempotent: applying the same file twice against the same baseline yields identical `timeline.json` (same clip ids, same clocks). Split of `clip-0` still mints `clip-0.1` / `clip-0.2`.

`--dry-run` also lowers against baseline, so it describes the full program, not a delta on a dirty lockfile.

### 2.3 Missing baseline (old projects)

| Condition | Apply (writes) | Apply `--dry-run` / `oe diff` |
|---|---|---|
| `baseline.json` exists | Use it | Use it |
| No baseline, `journal.jsonl` empty | Copy `timeline.json` → `baseline.json`, then use it | Use `timeline.json` in memory. Do not write `baseline.json` |
| No baseline, journal non-empty | `NOT_READY`: re-ingest | `NOT_READY`: re-ingest |

Do not guess a baseline from a cut timeline. No new error code.

### 2.4 Journal shape

`journal.jsonl` remains JSONL of journal arrays so `load_project` does not change. Save writes **exactly one line**: this apply. History of programs is git history of `.oe`, not the journal file.

## 3. Assets and media ids

### 3.1 Problem

Ingest stores `media_id` as `Path.resolve()` of the take. Worktrees, clones, and a second checkout on the same machine miss that absolute path. Peek and render then `NOT_READY`.

### 3.2 `assets.json`

Written / updated by ingest. Clip `media_id` is `sha256:` plus 64 lowercase hex chars of the file bytes (chunked SHA-256). Never a float, never a truncated hash.

```json
{
  "assets": {
    "sha256:ab…64 hex…": {
      "filename": "bobby-tight.mp4",
      "paths": ["bobby-tight.mp4", "/abs/path/from/ingest"]
    }
  }
}
```

`filename` is the basename. `paths` is a search list: project-relative first, then the absolute ingest path. Relative entries are resolved against the project directory.

Ingest:

- Hash the media file.
- Set the clip `media_id` to that key.
- Write `assets.json` with `filename` = basename, `paths` = `[basename, resolved abs path]` if the file is outside the project; if the file already lives in the project directory, `paths` = `[relative path from project, resolved abs path]`.
- Do not copy or move the take.

### 3.3 Resolve (peek, render)

Shared helper. Order:

1. If `media_id` is a filesystem path and that file exists, use it (legacy projects and tests that pass a real path).
2. Else if `media_id` starts with `sha256:` and `assets.json` has that key, try each `paths` entry (project-relative then as given). First existing file wins.
3. Else `NOT_READY` with message: media not found; place `filename` in the project directory or restore the ingest path.

Do not re-hash on peek/render. A file at a search path is trusted. Ingest is the moment the hash is computed.

`index.clips` keeps mapping basename stem → `clip-0` as today. That map is not the media id.

## 4. `oe diff`

Compare programs by lowering them from the same baseline. No git. No LLM.

```
oe diff FILE.oe --project DIR
oe diff OURS.oe THEIRS.oe --project DIR
```

Both require `--project` (baseline + index + characters). Lower is dry: write nothing. Character gate, `UNSUPPORTED_OP`, `SPEND_REQUIRED`, `CONSTRAINT` behave as apply `--dry-run`. Fail closed with the same codes.

Stdout JSON, exit 0. Schema is always the same keys. Unused of `program` / `ours` / `theirs` are `null`. `baseline` is always the ingest snapshot summary.

`clips` on a summary: video-track clips in start order, each `{id, source_in, source_out}`. `duration` is `Timeline.sequence_duration()`. Times use existing `time_to_json` (`s` as int or string).

`changes` is a sweep of merged source intervals (video clips only, overlapping windows on a side coalesced, sorted). Endpoints are the union of both sides' interval bounds. Each positive-length segment gets one row:

| Kind | When |
|---|---|
| `keep` | One-file form; segment is in the program |
| `drop` | One-file form; segment is in baseline and not in the program |
| `only_ours` | Two-file form; segment is in ours and not in theirs |
| `only_theirs` | Two-file form; segment is in theirs and not in ours |

Do not emit a row for a two-file segment present on both sides (unchanged). Do not emit empty segments. Do not match by clip id. No `trim` kind: a longer island is `only_ours` or `only_theirs` on the extra tail.

One file — `/cut [8.64s..19.52s] [76.26s..90.76s]` vs a 120s take:

```json
{
  "ok": true,
  "baseline": {
    "duration": {"s": "120"},
    "clips": [{"id": "clip-0", "source_in": {"s": "0"}, "source_out": {"s": "120"}}]
  },
  "program": {
    "duration": {"s": "25.38"},
    "clips": [
      {"id": "clip-0.1", "source_in": {"s": "8.64"}, "source_out": {"s": "19.52"}},
      {"id": "clip-0.2", "source_in": {"s": "76.26"}, "source_out": {"s": "90.76"}}
    ]
  },
  "ours": null,
  "theirs": null,
  "changes": [
    {"kind": "drop", "source_in": {"s": "0"}, "source_out": {"s": "8.64"}},
    {"kind": "keep", "source_in": {"s": "8.64"}, "source_out": {"s": "19.52"}},
    {"kind": "drop", "source_in": {"s": "19.52"}, "source_out": {"s": "76.26"}},
    {"kind": "keep", "source_in": {"s": "76.26"}, "source_out": {"s": "90.76"}},
    {"kind": "drop", "source_in": {"s": "90.76"}, "source_out": {"s": "120"}}
  ]
}
```

Two files — ours ends island 1 at 19.52s, theirs at 22s:

```json
{
  "ok": true,
  "baseline": {
    "duration": {"s": "120"},
    "clips": [{"id": "clip-0", "source_in": {"s": "0"}, "source_out": {"s": "120"}}]
  },
  "program": null,
  "ours": {
    "duration": {"s": "25.38"},
    "clips": [
      {"id": "clip-0.1", "source_in": {"s": "8.64"}, "source_out": {"s": "19.52"}},
      {"id": "clip-0.2", "source_in": {"s": "76.26"}, "source_out": {"s": "90.76"}}
    ]
  },
  "theirs": {
    "duration": {"s": "27.86"},
    "clips": [
      {"id": "clip-0.1", "source_in": {"s": "8.64"}, "source_out": {"s": "22"}},
      {"id": "clip-0.2", "source_in": {"s": "76.26"}, "source_out": {"s": "90.76"}}
    ]
  },
  "changes": [
    {"kind": "only_theirs", "source_in": {"s": "19.52"}, "source_out": {"s": "22"}}
  ]
}
```

No formatter in `@editscript/core`. Python only.

## 5. Peek `--out`

```
oe peek SELECTOR --project DIR [--out DIR]
```

Default `--out` is `PROJECT/reviews`. Stills remain `peek-01.jpg` … `peek-06.jpg`. A second peek to the same directory overwrites, as today.

`--out` lets two programs keep stills: apply A, peek `--out PROJECT/reviews/a`; apply B (replay from baseline), peek `--out PROJECT/reviews/b`. Stills already on disk are not deleted when the lockfile changes; they are snapshots of whichever program was applied at peek time. Do not mix directories.

Relative `--out` follows argparse `Path` (cwd), same as `--project`.

## 6. Project gitignore and JSON stability

### 6.1 Ingest writes `.gitignore` if missing

Do not overwrite an existing `.gitignore`. Template (exact):

```
*.mp4
*.mov
*.mkv
*.webm
*.wav
*.aac
*.m4a
reviews/
.whisper/
captions.srt
journal.jsonl
```

### 6.2 Ingest writes `.gitattributes` if missing

```
timeline.json merge=binary
```

So git will not auto-merge two lockfiles. After a conflict: delete or take neither, merge the `.oe`, `oe apply`.

### 6.3 JSON writes

`_write_json` uses `indent=2`, `sort_keys=True`, trailing newline. Array order stays author order (words by time, clips on a track by start). Only object keys are sorted.

## 7. Skills

### 7.1 Router (`skills/editscript/SKILL.md`)

Keep the linear loop as the default. Add a parallel gate:

After a complete `.oe` exists (plan compiled, characters frozen), if the user wants alternatives or there are two `.oe` files / two git heads to reconcile, run `skills/branch/SKILL.md` instead of applying the first idea and discarding the rest.

CLI table: add `oe diff`. Peek line: optional `--out`.

Hard rule: never merge `timeline.json` by hand. Never run `git merge` on the lockfile as if it were source.

### 7.2 Apply (`skills/apply/SKILL.md`)

State that apply replays from `baseline.json`. Re-applying the same file is safe. Applying a rewritten file replaces the lockfile; it does not stack on the previous cut.

Do not edit `timeline.json` to “fix” an apply. Change the `.oe` and apply again.

### 7.3 Ingest (`skills/ingest/SKILL.md`)

Document `baseline.json`, `assets.json`, hash `media_id`, and the gitignore write. `media_id` is no longer the resolved path.

### 7.4 Peek (`skills/peek/SKILL.md`)

Document `--out`. When comparing two programs, peek each into a distinct directory and look at both sets.

### 7.5 Plan (`skills/plan/SKILL.md`)

The compiled file is a **complete program** relative to the ingested take (source clocks). Do not emit a one-line delta that only makes sense on an already-cut lockfile. Session edits mean rewriting `script.oe` (or a sibling path) in full, then apply.

### 7.6 Branch (`skills/branch/SKILL.md`) — new

Use when the user wants two or more hypotheses, or when two `.oe` files / git heads must be reconciled.

Git stays git. Do not invent `oe branch` / `oe merge`.

**Same project, two files (default):**

1. Write `a.oe` and `b.oe` as complete programs (source clocks, closed verbs).
2. `oe parse` both. `oe diff a.oe b.oe --project DIR`. Summarize the JSON for the user.
3. `oe apply a.oe --project DIR`, then `oe peek … --out DIR/reviews/a`. Look at the stills.
4. `oe apply b.oe --project DIR` (replay from baseline — A's lockfile is gone, that is intended), then peek `--out DIR/reviews/b`. Look.
5. User picks, or you rewrite a third complete `.oe`. Copy the winner to `DIR/script.oe` if that is the canonical path, apply once more, peek default `reviews/`.

**Git heads:**

1. Merge with git. The merge surface is `*.oe`. If `timeline.json` conflicts, take neither and continue.
2. If `script.oe` (or the named file) conflicts, rewrite a valid program by hand. Do not concatenate two `/cut` lines and hope. Prefer one `/cut` with the agreed keep islands.
3. `index.json` / `characters.json` / `baseline.json` / `assets.json` should match post-ingest. If they conflict, stop and ask; do not invent `@` ids.
4. `oe parse`, `oe diff` against the other side if you still have both files, `oe apply` the merged program, peek, then resume the linear loop.

**Do not:**

- Call ffmpeg.
- Three-way merge `timeline.json`.
- Apply A's delta on top of B's lockfile.
- Wrap git in `oe`.

## 8. Tests

Python (`packages/python/tests/`). No JS AST change.

Apply / baseline:

- Ingest writes `baseline.json` equal to the post-ingest `timeline.json`, and `assets.json` with a `sha256:` key whose basename matches the take.
- Apply `/cut` of two islands, then apply the same file again: second `timeline.json` equals the first (clip ids included). Journal file is one line.
- Apply `/cut` A, then apply a different `/cut` B: result matches lowering B from baseline, not from A's lockfile (no leftover A islands, no double-cut).
- `--dry-run` writes nothing (not `baseline.json`, not timeline / journal / script), even when the empty-journal migrate would apply on a real apply.
- Missing baseline + non-empty journal → `NOT_READY`.
- Missing baseline + empty journal → writes `baseline.json` from current timeline, then apply succeeds.

Assets:

- Peek/render resolve a `sha256:` id via `assets.json` `paths` when the absolute ingest path is gone but `PROJECT/filename` exists.
- Legacy clip `media_id` that is an existing filesystem path still peeks (no assets entry required).
- Missing file at every search path → `NOT_READY`.

Diff:

- `oe diff FILE.oe --project DIR` after a two-island `/cut`: `program.clips` has two source windows matching the islands; `changes` includes a `drop` for the gap.
- `oe diff A.oe B.oe --project DIR` where B extends island 1's `source_out`: one `only_theirs` row for the extra tail; writes nothing on disk.
- Diff of a file that would `UNSUPPORTED_OP` / `UNNAMED_SPEAKER` fails with that code.

Peek `--out`:

- `--out other` writes `other/peek-01.jpg` and does not write `PROJECT/reviews/peek-01.jpg`.

Gitignore:

- Ingest on a fresh dir writes `.gitignore` and `.gitattributes` with the template bytes.
- Second ingest does not overwrite a modified `.gitignore`.

JSON:

- `_write_json` object keys are sorted. Clip array order is start order, not sorted by id.

## 9. Files to touch

| Path | Role |
|---|---|
| `packages/python/src/editscript/project.py` | `baseline.json`, `assets.json` load/save; `sort_keys`; journal save one line |
| `packages/python/src/editscript/ingest.py` | Hash media; write baseline, assets, gitignore, gitattributes |
| `packages/python/src/editscript/cli.py` | Apply from baseline; `oe diff`; peek `--out` |
| `packages/python/src/editscript/media.py` | New: hash, asset record, resolve clip → path |
| `packages/python/src/editscript/diff.py` | New: lower two programs, emit change JSON |
| `packages/python/src/editscript/peek.py` | Use media resolve helper (behavior unchanged aside from ids) |
| `packages/python/src/editscript/render.py` | Same helper |
| `packages/python/src/editscript/project.gitignore` | Template copied by ingest |
| `packages/python/src/editscript/project.gitattributes` | Template copied by ingest |
| `packages/python/tests/test_cli.py` `test_ingest.py` `test_diff.py` | Coverage above |
| `skills/editscript/SKILL.md` `apply` `ingest` `peek` `plan` | Replay + assets + `--out` |
| `skills/branch/SKILL.md` | New parallel / merge gate |
| `AGENTS.md` `README.md` | `oe diff`; apply is replay |
| `examples/talking-head-tighten/README.md` | Complete program; re-apply is safe |

Do not change `@editscript/core`, the AST schema, or `packages/python/tests/fixtures/tighten-intro.oe`.

## 10. Non-goals

- `oe branch`, `oe merge`, `oe commit`, `oe checkout`, `oe log`, `oe status`
- Multi-file programs (`cut.oe` + `captions.oe`) or an include syntax
- LLM / semantic merge of JSON
- NLE import or export
- Copying or syncing media into the project
- Re-hashing on peek/render; verifying hash on resolve
- `oe words`, ingest auto-markers, `/generate`, `--burn`
- Changing clip-id minting
- Fan-out studio orchestration (N agents, pick a winner as a product)
- Renaming this product; do not mention other editors or internal product names in skills, README, or comments

## 11. Agent-visible contract

English is intent. `.oe` is precision. Git versions the `.oe`. `oe apply` rebuilds the lockfile from baseline. Peek stills are how you review a cut. Fail closed. Do not mutate a timeline any other way.
