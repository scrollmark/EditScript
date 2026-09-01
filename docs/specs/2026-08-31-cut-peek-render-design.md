# Cut, peek clocks, render, and agent compile

Date: 2026-08-31  
Status: approved design (not yet implemented)

This slice is language + host only. No new CLI verbs, no ingest auto-markers, no generate plugins, no in-app chat adapter.

Success: `/cut` can keep several source islands in one op; `oe peek` with a bare range uses the timeline clock; `oe render` writes a playable H.264 MP4 from phone HEVC; skills tell the agent how to pick islands from `index.json`. The user still confirms `.oe` before apply.

## 1. Architecture

Same four layers: `.oe` → AST → mutation algebra → `oe`. No new package.

| Layer | Change |
|---|---|
| Grammar / parser / formatter / `@editscript/core` | Space-separated selectors after a verb are a union. `/cut [8.64s..19.52s] [76.26s..90.76s]` is one op. |
| Lower | One `/cut` with N ranges → merge keep-set → complement inside the clip-span window → existing split/delete/ripple. Not N sequential `/cut`s. |
| Peek CLI | Bare `[0s..6s]` on **`oe peek` only** is timeline time. Source is `[src: …]`. Inside a `.oe` file, a bare range stays source. |
| Algebra ids | Split (and overwrite leftovers) mint `clip-0.1` / `clip-0.2`, not `__l` / `__r`. |
| Render | Always re-encode libx264 + yuv420p with explicit stream maps. Missing `subtitles` filter: still write the MP4, leave `captions.srt`, warn. |
| Skills / example | Plan skill dumps timed words from `index.json`, proposes keep islands, emits `/cut` + pause `/remove` + `/caption`. Gallery `script.oe` must `oe apply`. |

Times stay `fractions.Fraction` / `RationalTime`. Never float as source of truth.

Out of this slice: `oe words`, ingest auto-markers, `/generate`, requiring libass, `--burn`.

## 2. Grammar and AST

### 2.1 Union selector

After a verb, space-separated selectors are a **union** (keep/remove all of them). One selector is unchanged.

```
/cut [8.64s..19.52s] [76.26s..90.76s]
/remove [1s..2s] [5s..6s]
/cut @"hook line" [76.26s..90.76s]
```

This is not `QuerySelector.any` (predicates, XOR with `all`). Mixed `&` / `|` without grouping stays `PARSE`.

`@interview[src: 2:14..2:20]` stays the existing **entity-attached range**, not a union. Parse that attach first on each item, then collect further selectors on the same statement.

A following `name=value` param is not a selector. `/remove [1s..2s] filler=["um"]` stays one range plus a param.

Empty union is `PARSE`. A union node has at least two items. Overlapping ranges merge at resolve/lower, not at parse.

### 2.2 AST (schema v1, additive)

`Op.selector` stays a single field.

```json
{
  "type": "union",
  "items": [
    { "type": "range", "start": { "s": "8.64" }, "end": { "s": "19.52" } },
    { "type": "range", "start": { "s": "76.26" }, "end": { "s": "90.76" } }
  ]
}
```

Schema: add `unionSelector` with `type: "union"` and `items` (minItems 2, each a `selector`). Include it in the `selector` oneOf. Python `Selector` and `@editscript/core` types grow the same variant.

Formatter prints a union as space-separated selectors. Round-trip must preserve item order.

### 2.3 Dotted clip ids in entity names

Today `_parse_ident` after `.` requires a letter, so `@clip-0.1` would not parse. That is not acceptable once splits mint those ids.

Extend dotted names:

```
name-segment := ident | unsigned-integer
dotted-name  := ident ( "." name-segment )*
```

`@clip-0.1` → entity id `clip-0.1`. `@a.b` is unchanged. `@1` stays invalid (must start with an ident). Quoted `@"clip-0.1"` already works and stays valid.

`_looks_like_clip` remains `id.startswith("clip-")`.

## 3. Lower `/cut`

Resolve the selector (a union flattens to the concatenation of child ranges). Merge and sort by start. Window:

- If the script has `scope`, the window is that source span (today).
- Else the window is min `source_in` … max `source_out` of clips that overlap any keep range.

On a single long take that is one clip, two keep islands therefore sit in a window covering the whole take. Discard = complement of the keep-set inside that window. Then existing extract (split/delete/ripple) once.

Sequential `/cut` is wrong for this: the first island shrinks the timeline and later source clocks miss. Tests must show one op with two islands packs both, in source order.

`/cut` with a single range is unchanged. Unresolved keep still `UNRESOLVED_ENTITY`. `/cut` with no selector is a no-op (keep empty → no discards), same as today. No new error code.

`[tl: …]` in a `.oe` file is legal. Lower converts that timeline span to source windows using the current timeline (clip `start`/`duration` → `source_in`/`source_out`) before complement. Bare ranges in a file have `clock` unset and mean **source**.

## 4. Peek clocks

`RangeSelector.clock` is `src` | `tl` | unset.

| Context | Selector | Clock |
|---|---|---|
| `oe peek "[0s..6s]"` | range, clock unset, no entity | **timeline** |
| `oe peek "[src: 8.64s..19.52s]"` | explicit | source |
| `oe peek "[tl: 0s..6s]"` | explicit | timeline |
| `oe peek @bobby` | entity | unchanged (index → source spans, then map onto kept clips) |
| `oe peek @bobby[0s..6s]` | entity-attached range, clock unset | **source** (do not rewrite) |
| `.oe` file `[0s..6s]` | clock unset | **source** |
| `.oe` file `[tl: 0s..6s]` | explicit | timeline |

Implementation: `parse_oe` does not default clocks. `_selector_from_cli` (the `oe peek` path only) walks the selector and sets `clock` to `tl` on every `RangeSelector` that has `clock is None` and `entity is None`. Union children are walked. Then peek/resolve honors `clock`.

### 4.1 Honoring `clock`

Today `resolve` ignores `clock` and peek overlaps ranges against **source** windows. After a keep-cut, source `[0s..6s]` often has no overlap with leftover islands → `UNRESOLVED_ENTITY`. That is the bug.

- **`src` or unset:** current behavior. Ranges are source time. Peek maps them onto clips by `source_in`/`source_out`.
- **`tl`:** ranges are timeline time. Peek maps them onto clips by `start`/`start+duration`, then samples source as `source_in + (t - start) * rate`. If the timeline span hits no clip, `UNRESOLVED_ENTITY` (same code, “no overlap with the current timeline”).

Apply/lower uses the same conversion when a range in the file has `clock: "tl"`.

Stills still write `reviews/peek-01.jpg` … `peek-06.jpg`. Count clamp 1–6 unchanged.

## 5. Clip ids

`split` replaces parent `id` with two children:

- left: `{id}.1`
- right: `{id}.2`

Splitting `clip-0.1` yields `clip-0.1.1` and `clip-0.1.2`. The parent id is not reused. Ids stay unique on the timeline.

`overwrite_clip` leftovers use the same helper (not `__l`). Existing `timeline.json` ids stay until the next apply that splits them.

Ingest still creates `clip-0`.

## 6. Render

`oe render --project DIR -o OUT.mp4` always re-encodes:

- concat demuxer of timeline clips (source in/out, as today)
- `-map 0:v:0 -map 0:a:0`
- `-c:v libx264 -pix_fmt yuv420p`
- `-c:a aac`

That is what makes HEVC 10-bit 1080×1920 phone takes produce a playable H.264 MP4.

Captions:

1. If `captions.srt` is missing, render video/audio only. Exit 0.
2. If it exists, first attempt includes `-vf subtitles=filename='…'` (existing path escaping).
3. If that ffmpeg run fails **because the `subtitles` filter is unavailable** (stderr mentions no such filter / libass / `subtitles`), retry the same command without `-vf`. On retry success: write the MP4, leave `captions.srt` as sidecar, print JSON on stderr, **exit 0**:

```json
{"ok": true, "code": "CAPTIONS_NOT_BURNED", "message": "ffmpeg has no subtitles filter; wrote MP4 and left captions.srt"}
```

4. Any other ffmpeg failure (encoder, missing media, concat) stays `NOT_READY`, exit 1. Missing ffmpeg on PATH stays `NOT_READY`. Empty timeline stays `NOT_READY`.

No `--burn` flag. Do not use `NOT_READY` for missing libass unless the user asked to burn and we had a flag — we do not.

## 7. Skills and gallery

### 7.1 Plan (`skills/plan/SKILL.md`)

After characters are frozen, before emitting `.oe`:

1. Read `DIR/index.json` words. Print timed text (source clocks) so the user can see islands. Do not add an `oe words` command.
2. Propose keep islands in **source** clocks (hook, CTA, usable takes). Drop restarts and discarded takes.
3. Emit one `/cut` with juxtaposed ranges for those islands, plus pause `/remove` (`where pause > 400ms`) and `/caption` when the user asked for captions.
4. `oe parse`, show the plan, wait for confirm. Peek keep ranges with `[src: …]` (or the same source clocks) **before** apply.

Never invent `@` markers (`@intro`, `@hook`, `@dialogue`) unless they already exist in `index.json`.

### 7.2 Peek (`skills/peek/SKILL.md`)

After apply, `oe peek "[0s..6s]" --project DIR` means the **output** you are watching. Use `[src: 8.64s..19.52s]` when talking about the take. Before apply, keep-ranges are source; peek them as source.

### 7.3 Review (`skills/review/SKILL.md`)

Render may exit 0 with `CAPTIONS_NOT_BURNED` on stderr. Report that to the user: MP4 exists, captions are the sidecar, they are not burned in. Do not call ffmpeg to force a burn.

### 7.4 Gallery (`examples/talking-head-tighten/`)

`script.oe` must `oe apply` on a project that has ingest + characters. Drop `/music`, `scope @intro`, `@upbeat-track`, `@dialogue`, `@captions.bold`, and `!preserve @hook` unless those ids exist. A valid skeleton:

```
/remove where pause > 400ms
/caption
!no-genmedia
```

README: agents add `/cut [srcA] [srcB]` from `index.json` after the user confirms islands. `oe parse` of the gallery file still succeeds; `oe apply` succeeds without `UNSUPPORTED_OP` / `UNRESOLVED_ENTITY`.

Update `skills/editscript/SKILL.md` and `skills/apply/SKILL.md` so `/cut` is described as one-or-more juxtaposed keep ranges. `CAPTIONS_NOT_BURNED` is a warning on a successful render (exit 0), not an `oe` failure code.

## 8. Tests

Python (`packages/python/tests/`) and `@editscript/core` parse/format:

- `/cut [1s..2s] [4s..5s]` parses as a union with two range items; format round-trips.
- `/cut @interview[src: 2:14..2:20]` is still an entity-attached range, not a union.
- `@clip-0.1` parses as entity id `clip-0.1`.
- One `/cut` with two islands packs both into the timeline (two clips, source windows match the islands, total duration is the sum). Sequential `/cut` is not required.
- `split` of `clip-0` at an interior point yields ids `clip-0.1` and `clip-0.2`.
- `oe peek "[0s..6s]"` after a keep-cut resolves on the **timeline** clock (does not `UNRESOLVED_ENTITY` merely because source 0–6 was discarded).
- `oe peek "[src: …]"` still uses source.
- Render command includes libx264, yuv420p, `-map 0:v:0`, `-map 0:a:0`.
- When ffmpeg rejects `subtitles`, retry without it, MP4 exists, stderr JSON `CAPTIONS_NOT_BURNED`, exit 0.

## 9. Files to touch

| Path | Role |
|---|---|
| `packages/schema/ast.v1.schema.json` | `unionSelector` |
| `packages/python/src/editscript/ast.py` | `UnionSelector` |
| `packages/python/src/editscript/parse.py` | union juxtaposition; dotted numeric segments |
| `packages/python/src/editscript/format.py` | print union; dotted ids |
| `packages/python/src/editscript/index.py` | resolve union; range `clock` |
| `packages/python/src/editscript/lower.py` | `/cut` already complements; must flatten union and convert `tl` ranges |
| `packages/python/src/editscript/algebra.py` | child ids `{id}.1` / `{id}.2` |
| `packages/python/src/editscript/cli.py` | peek CLI clock default |
| `packages/python/src/editscript/peek.py` | timeline-clock sampling |
| `packages/python/src/editscript/render.py` | maps + caption retry + warning |
| `packages/js/src/types.ts` `parse.ts` `format.ts` | same AST |
| `skills/*.md` `examples/talking-head-tighten/` | agent compile + applyable gallery |

## 10. Non-goals

- `oe words` or any new subcommand
- Auto-inserting markers at ingest
- `/generate` or any provider
- Making libass a hard install requirement
- `--burn`
- In-app chat adapter
- Renaming this product; do not mention other editors or internal product names in skills, README, or comments
