# EditScript usage

English is intent. `.oe` is the program. `oe apply` rebuilds the timeline from the ingested take. Git versions the `.oe`. You never call ffmpeg.

This guide is for a human or a coding agent sitting on a take. The agent loop is `skills/editscript/SKILL.md`. Commands below assume `oe` is on `PATH` (`cd packages/python && python3.11 -m pip install -e ".[dev]"`). `oe ingest`, `oe peek`, and `oe render` need `ffprobe` / `ffmpeg` on `PATH`. A word transcript is a Whisper-family JSON file, or a `whisper` CLI.

## Mental model

```
take.mp4 + transcript
        │  oe ingest
        ▼
baseline.json  (uncut take, clip-0)
index.json      (words, clocks, clusters)
assets.json     (sha256 of the take + search paths)
        │  you compile English → script.oe
        ▼
oe apply script.oe --project DIR
        │  lowers the program against baseline, not the last cut
        ▼
timeline.json   (lockfile of this apply)
reviews/*.jpg   (peek stills)
out.mp4         (oe render)
```

`.oe` is source. `timeline.json` is a lockfile. Re-applying the same file is safe. Applying a different file replaces the lockfile; it does not stack on the previous cut.

## Project files

| File | Role | Git |
|---|---|---|
| `*.oe` | Complete program. The thing you merge. | Merge as text |
| `baseline.json` | Uncut take. Input to apply and diff. | Commit. Rarely changes |
| `assets.json` | `sha256:` id → filename and search paths | Commit |
| `index.json` | Words, markers, clip map | Commit. Stable after ingest |
| `characters.json` | Confirmed name → speaker cluster | Commit after the character gate |
| `timeline.json` | Last successful apply | Commit. Never three-way merge |
| `journal.jsonl` | Algebra of this apply (one line) | Gitignored |
| `captions.srt` | Derived from `/caption` | Gitignored |
| `reviews/` | Peek stills | Gitignored |
| Media / renders | Takes and MP4s | Gitignored |

Ingest writes `.gitignore` and `.gitattributes` (`timeline.json merge=binary`) if they are missing. It does not copy the take. Clip `media_id` is `sha256:` plus the file digest. Peek and render search `assets.json` paths (project-relative name first, then the original ingest path).

If you clone onto another machine, drop a file named like `assets.json` `filename` into the project directory, or restore the original path.

## Linear edit

### 1. Ingest

```
oe ingest take.mp4 --project ./edit --transcript words.json
```

Creates `DIR` if needed. Words need `start` / `end` (and optional `speaker`). Without `--transcript`, ingest uses `whisper` on `PATH`, or exits `NOT_READY`.

Stop. Do not invent `@` names yet.

### 2. Name speakers

Clusters in `index.json` (`c0`, `c1`, …) are not people. Peek a range that covers each cluster, look at `DIR/reviews/peek-01.jpg` …, ask the user for a name, write `characters.json`:

```json
{ "bobby": "c0" }
```

Then `@bobby` and `@speaker:bobby` resolve. Inventing a name before this file exists is `UNNAMED_SPEAKER`.

### 3. Compile a complete program

The `.oe` describes the whole edit relative to the **source take**, not the current lockfile. Session edits mean rewriting the file and applying again.

v0 apply lowers `remove`, `/cut` (one or more juxtaposed keep ranges), `caption`, `peek`, `render`. Other closed verbs parse and then `UNSUPPORTED_OP`. `/generate` is unavailable (`SPEND_REQUIRED`, or `CONSTRAINT` with `!no-genmedia`).

```
/cut [8.64s..19.52s] [76.26s..90.76s]
/remove where pause > 400ms
/caption
!no-genmedia
```

Bare ranges **inside a `.oe` file** are source clocks. Use `[src: …]` when you want that explicit. `[tl: …]` is timeline time of the current lockfile (apply converts it). Never invent `@hook` / `@intro` unless that marker already exists in `index.json`.

```
oe parse script.oe
```

Expect AST JSON, exit `0`. Parse does not resolve `@` against the project.

Optional, writes nothing:

```
oe apply script.oe --project DIR --dry-run
```

Prints the journal (splits, deletes, recorded ops). Still enforces the character gate and constraints.

Show the file to the user before the first destructive apply in the session.

### 4. Peek, then apply

On **`oe peek` only**, a bare range is **timeline** time (the output you are watching). Source is `[src: …]`.

```
oe peek "[src: 8.64s..19.52s]" --project DIR
oe peek "[0s..6s]" --project DIR
```

Look at the JPEGs. Then:

```
oe apply script.oe --project DIR
```

Writes `timeline.json`, one-line `journal.jsonl`, copies the formatted program to `DIR/script.oe` (even if you applied `a.oe`). `/caption` rewrites `captions.srt`. Peek again. Then, if you want an MP4:

```
oe render --project DIR -o out.mp4
```

Exit `0` with stderr JSON `"code": "CAPTIONS_NOT_BURNED"` means the MP4 exists and captions are the sidecar, not burned in.

## Clocks

| Context | Selector | Clock |
|---|---|---|
| `oe peek "[0s..6s]"` | bare range | timeline |
| `oe peek "[src: 8.64s..19.52s]"` | explicit | source |
| `.oe` file `[0s..6s]` | bare range | source |
| `.oe` file `[tl: 0s..6s]` | explicit | timeline |
| `@bobby` / `@bobby[0s..6s]` | entity | source spans from the index |

After a keep-cut, source `[0s..6s]` often no longer overlaps leftover islands (`UNRESOLVED_ENTITY`). Peek the output with a bare range or `[tl: …]`.

## Two programs (same project)

Do this when you want two hypotheses. Git is optional. See `skills/branch/SKILL.md`.

1. Write two **complete** files, e.g. `a.oe` and `b.oe` (keep them as separate paths; apply overwrites `script.oe`).
2. `oe parse` both.
3. Compare without writing:

```
oe diff a.oe b.oe --project DIR
```

Stdout JSON, always the same keys: `ok`, `baseline`, `program`, `ours`, `theirs`, `changes`. Unused of `program` / `ours` / `theirs` are `null`.

One file (`oe diff FILE.oe --project DIR`) is the program versus the uncut take. Change kinds: `keep`, `drop`.

Two files: both lowered from baseline. Change kinds: `only_ours`, `only_theirs`. Unchanged overlapping source is omitted. A longer island shows up as a tail on one side, not a `trim` kind.

4. Apply A, peek into a distinct directory, look:

```
oe apply a.oe --project DIR
oe peek "[0s..6s]" --project DIR --out DIR/reviews/a
```

5. Apply B (A’s lockfile is gone; that is intended), peek `--out DIR/reviews/b`, look.
6. Pick a winner or rewrite a third complete `.oe`. Apply it. Peek default `DIR/reviews`.

Default `--out` is `DIR/reviews`. Stills already on disk are not deleted when the lockfile changes; they are snapshots of whichever program was applied at peek time. Do not mix directories.

## Git

Git is git. There is no `oe branch`, `oe merge`, `oe commit`, or `oe checkout`.

Merge surface is `*.oe`. After a merge:

- If `timeline.json` conflicts, take neither, then `oe apply` the merged program.
- If `script.oe` conflicts, rewrite **one** valid program. Do not concatenate two `/cut` lines. Prefer one `/cut` with the agreed keep islands.
- If `index.json` / `characters.json` / `baseline.json` / `assets.json` conflict, stop and ask. Do not invent `@` ids.

Then `oe parse`, `oe apply`, peek, continue.

Old projects without `baseline.json`: empty `journal.jsonl` → first real apply copies `timeline.json` to `baseline.json`. Non-empty journal without baseline → `NOT_READY` (re-ingest). Dry-run and `oe diff` never write `baseline.json`.

## Errors

`oe` prints JSON on stderr and exits `1`:

| Code | Meaning |
|---|---|
| `PARSE` | Invalid `.oe` or project JSON |
| `UNKNOWN_VERB` | `/verb` not in the closed set |
| `UNRESOLVED_ENTITY` | `@` not in the index, or selector hit no clips |
| `UNNAMED_SPEAKER` | `@` used before the character gate |
| `CONSTRAINT` | `!` invariant would be violated |
| `UNSUPPORTED_OP` | Verb parses but v0 does not lower it |
| `NOT_READY` | Missing media, transcript, baseline, or engine binary |
| `SPEND_REQUIRED` | `/generate` with no plugin registered |

`CAPTIONS_NOT_BURNED` is a successful-render warning (exit `0`), not an `oe` failure code.

## Do not

- Call ffmpeg or ffprobe as a mutation path. Ingest, peek, apply, and render go through `oe`.
- Edit `timeline.json` by hand to “fix” a cut. Change the `.oe` and apply again.
- Three-way merge `timeline.json`.
- Apply a one-line delta on top of someone else’s lockfile.
- Invent `@` ids.
- Check in media or rendered MP4s.
