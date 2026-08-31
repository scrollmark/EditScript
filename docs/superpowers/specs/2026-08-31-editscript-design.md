# EditScript design

**Date:** 2026-08-31  
**Status:** draft for review  
**Language:** EditScript  
**Files:** `.oe`  
**CLI:** `oe`  
**Packages:** `@editscript/core` (JS/TS), `editscript` (Python)

## 1. What this is

EditScript is an open, agent-native video-editing language. English is for intent. `.oe` is for precision. Both compile to one typed JSON AST. Hosts lower that AST onto a real editor surface. The LLM never mutates a timeline and never emits FFmpeg.

The language is the product. Hosts are adapters:

- **Coding-agent host** — skills + `oe` CLI + FFmpeg. Files on disk are the source of truth.
- **In-app chat host** — depends on `@editscript/core`, exposes `editscript.parse` / `editscript.apply` as client-executed tools, lowers the AST onto that host’s existing mutation commands. The live timeline stays in the client.
- **Later GUI** — same AST, same undo journal.

This repo publishes the language, schema, parsers, coding-agent CLI, and skills. It does not publish a GUI.

## 2. Goals and non-goals

**Goals**

- A closed, learnable grammar a human can read and an agent can write.
- One AST every frontend compiles to.
- Semantic addressing: speakers, transcript quotes, shots, beats, styles — not only clip ids and frame numbers.
- Agent UX as rules, not suggestions: confirm characters, peek ranges, quote paid generation, fail closed on unknown verbs.
- Extensible generation through plugins (`/generate provider=…`) without adding grammar.
- Installable packages so other hosts can depend on the language without vendoring the CLI.

**Non-goals**

- A programming language (no functions, loops, or user-defined verbs).
- A prompt-to-MP4 composition pipeline.
- Running `oe` or FFmpeg inside an in-app chat loop whose timeline already lives in the client.
- Treating provider folklore (`[Chorus]`, `((cinematic))`) as EditScript syntax. Those strings belong inside a plugin compiler.
- Shipping Suno / ElevenLabs in v0. The plugin ABI is specified; implementations wait until parse/apply is stable.

## 3. Architecture

```
English in chat          .oe file           GUI later
        \                   |                  /
         \                  v                 /
          \------------> Edit AST <-----------
                            |
                       validator
                            |
              semantic index  +  host project
                            |
                 timeline mutation algebra
                            |
                    host lowering
                            |
              FFmpeg MP4  |  in-app timeline commands
```

Four layers, never collapsed:

| Layer | Artifact | Owner |
|---|---|---|
| Language | `.oe` text | Human / agent |
| IR | versioned JSON AST | `@editscript/core` / `editscript` |
| Algebra | trim / ripple / roll / slip / slide / insert / overwrite | same packages; hosts must implement |
| Execution | host-specific | FFmpeg engine, or in-app bridge commands |

Unknown `/verb` is a parse error. Constraints (`!`) are planner invariants: the host must refuse an apply that violates them.

## 4. Language

English lives in chat. `.oe` files are strict. Seven tokens have meaning. Everything else is identifiers, numbers, or strings.

| Token | Means | Example |
|---|---|---|
| `@` | Entity | `@nikhil` `@intro` `@captions.bold` |
| `[]` | Range | `[00:12.4..00:18.2]` `@interview[src: 2:14..2:20]` |
| `/` | Verb | `/cut` `/caption` `/generate` |
| `=` | Param | `rate=1.25` `words=3..5` |
| `where` | Query | `where pause>400ms & speaker=@nikhil` |
| `!` | Invariant | `!preserve @hook` `!no-genmedia` |
| `->` | Placement | `-> V2 @ 00:34` |

```oe
# tighten-intro.oe
scope @intro

/remove where pause > 400ms & speaker=@nikhil ripple
/remove filler=["um","uh","like"]
/music @upbeat-track [0s..@intro.end]
  volume=-16dB duck=@dialogue:-8dB fadeout=2s
/caption @dialogue style=@captions.bold
  words=3..5 emphasize=keywords

!preserve @hook
!no-genmedia
```

Comments are `#` to end of line. Blank lines are ignored. A statement is a `/verb` plus optional selector, params, and placement. A bare ident after a verb (e.g. `ripple`) is a boolean param defaulting to true. Constraints are `!ident` plus optional value. `scope` is a keyword, not a `/verb`; it sets the default selector for following ops until the next `scope`.

Mixed English inside a `.oe` file is invalid. The coding-agent skill compiles chat English into `.oe` and shows that file before apply.

### 4.1 Grammar

```
script       := { constraint | statement | scope }
scope        := "scope" selector
constraint   := "!" ident { value }
statement    := "/" ident [ selector ] { param | placement }
selector     := entity | range | query | selector selector
entity       := "@" [ ident ":" ] ident { "." ident } [ "[" timespec "]" ]
             | "@" string
timespec     := ("src" | "tl") ":" time ".." time
             | time ".." time
range        := "[" time ".." time "]"
query        := "where" condition
condition    := pred { ("&" | "|") pred }
pred         := ident cmp value | ident "=" entity
cmp          := ">" | "<" | ">=" | "<=" | "=" | "=="
param        := ident | ident "=" value
placement    := "->" track ["@" time]
track        := ident | entity
time         := duration | timecode | entity { "." ident }
duration     := number ("s" | "ms" | "f" | "b")
value        := string | number | duration | bool | list | entity | range
```

### 4.2 Time

First-class units: seconds (`12s`, `12.4s`), milliseconds (`400ms`), frames (`15f`), beats (`2b`), timecode (`00:12.4` or `00:00:12.4`). Internally store rational counts against the project frame rate, never IEEE floats as the source of truth.

Source time and timeline time are different clocks:

- `@interview[src: 2:14..2:20]` — media time on that asset
- `@interview[tl: 0:14..0:20]` or `@interview[00:14..00:20]` — timeline time
- Bare `[00:14..00:20]` is timeline time in the current scope

### 4.3 Address space

An `@` name is an id in the semantic index, never a guessed string.

| Form | Resolves to |
|---|---|
| `@nikhil` | Confirmed character |
| `@speaker:nikhil` | Same, explicit namespace |
| `@"we launched last year"` | Transcript quote → range |
| `@intro` | Named marker / range |
| `@clip-18` `@V1` `@A1` | Timeline objects |
| `@all-product-shots` | Materialized query already in the index |
| `@captions.bold` | Style entity |
| `@beat` `@drop` | Music-analysis entities when present |

Unresolved `@` is an error. Agents must not invent ids. Character names do not exist until the character gate completes.

### 4.4 Closed verb set

The model may not invent verbs. English such as “make it more exciting” must compile into this list. Plugins add `/generate` providers, not new grammar.

| Family | Verbs |
|---|---|
| Structure | `cut` `trim` `split` `delete` `move` `insert` `remove` |
| Time | `speed` `freeze` `reverse` |
| Picture | `crop` `reframe` `zoom` `color` |
| Overlay | `caption` `title` `broll` `overlay` |
| Audio | `volume` `duck` `normalize` `music` `sfx` |
| Generate | `generate` |
| Inspect | `peek` `sheet` `mark` `render` |
| Meta | `scope` |

`remove` is the semantic delete (pauses, filler, matching ranges). `delete` is the structural clip delete. `ripple` is a **boolean param** on structure ops (close gaps), not a verb. `cut` in v0 means **keep-ranges only**: replace the targeted clip with an ordered list of source ranges, packed, with ripple. Split-and-discard is `split` then `delete`, not `cut`.

Every structure verb lowers to the mutation algebra in §4.6. Hosts implement the algebra, not a one-off handler per verb.

### 4.5 Constraints

Constraints are first-class and checked before apply:

| Constraint | Meaning |
|---|---|
| `!preserve @hook` | Named range must still exist, same spoken content |
| `!preserve-speech` | Do not drop complete sentences |
| `!no-genmedia` | `/generate` is forbidden for this apply |
| `!no-crop-faces` | Reframe/crop must keep confirmed faces |
| `!duration <= 30s` | Result duration bound |
| `!aspect 9:16` | Output aspect |

An apply that would violate a constraint returns a structured error naming the constraint and the offending op. It does not partially apply.

### 4.6 Timeline mutation algebra

User-facing structure verbs are sugar. Execution is a small algebra on clips. This is the layer hosts implement and the layer tests pin.

A clip has two clocks. Source range (`sourceIn`..`sourceOut`) is what is taken from the media. Timeline range (`start`..`start+duration`) is where it plays. They are independent. At constant speed: `duration = (sourceOut - sourceIn) / rate`. Times are rationals on the project frame rate.

```
{ id, track, start, duration, sourceIn, sourceOut, rate, link? }
```

`link` groups picture and sound from the same source. They may share a source origin and still have **different timeline edges** (a J-cut brings the next clip’s audio in before its picture; an L-cut carries the previous audio over the next picture). “Replace this sentence with B-roll” is preserve dialogue audio + replace the video range, not delete-and-insert a linked pair.

An inexperienced model of editing is only split / delete / move. The algebra is the rest of the spine. Conservation — not tool names — is the definition:

| Operation | Source range changes? | Timeline position changes? | Sequence duration changes? | Neighbors change? |
|---|---|---|---|---|
| Trim | yes (one edge) | no | maybe (gap or not) | no |
| Ripple trim | yes (one edge) | no | yes | later clips move |
| Roll | yes, two adjacent clips | cut boundary only | no | the two edges |
| Slip | yes (both edges, same delta) | no | no | no |
| Slide | no | yes | no | neighbors trim to compensate |
| Insert | no (the moving clip) | yes | yes | later clips move |
| Overwrite | no (the moving clip) | yes | no | occupied clips are replaced |

**Split** and **delete** sit under that table. Split at `t` makes two clips; concatenated source is unchanged. Delete is **lift** (leave a hole, duration unchanged) or **extract** (ripple closed, duration shrinks) — the same pair as overwrite vs insert, but for removal.

Ripple is a flag on trim, delete, and insert, not a seventh independent op. Insert vs overwrite is a mode on placement. Slide can be implemented as move plus neighbor trims; it still gets a named row because its conservation (duration fixed, neighbors trim) is what agents and tests must not mix up with slip or insert.

Semantic ops compile to sequences of these operations, then the host runs the sequence atomically (one journal entry).

| EditScript | Algebra |
|---|---|
| `/split @clip-18 [00:12]` | split at 12s |
| `/delete @clip-18 ripple` | extract (delete + ripple) |
| `/remove where pause>400ms ripple` | split at each pause end, extract the middle |
| `/cut` keep-ranges | extract the discarded source spans (packed rewrite) |
| `/trim @clip-18 out=-12f ripple` | ripple trim tail by 12 frames |
| B-roll over a spoken line | overwrite (or insert) video only; audio edges unchanged |

Overlays, captions, volume, and `/generate` are **not** this algebra. They mutate other records. The algebra is only the NLE spine: what plays, from which source, when, on which track.

**Why this layer exists**

- Hosts implement a conservation table, not twenty verb handlers.
- In-app “apply source ranges” is extract + packed insert of kept windows, not a second editing model.
- Agents learn what moves and what stays, instead of a verb soup.
- Tests are the table: after slip, timeline length and position are unchanged; after roll, pair duration is unchanged; after insert, sequence length grows; after overwrite, it does not.

Power-user `.oe` may name `slip`, `slide`, and `roll` later as verbs. v0 does not add them to the user grammar. v0 **does** require the engine to expose this table internally so `/remove` and `/cut` lower through it rather than through a one-off talking-head rewrite.

This is also the bottom of a three-layer stack the rest of EditScript already matches: **intent** (“make the intro tighter”) → **editorial decision** (`/remove where pause>400ms`) → **timeline mutation** (extract those ranges). The LLM proposes the first two. Only the algebra mutates the host.

## 5. AST

`.oe` and JSON are 1:1. Agents may emit either. Tests and hosts speak JSON. README examples use `.oe`.

Version field is required. Unknown version is an error.

```json
{
  "version": 1,
  "scope": { "type": "entity", "id": "intro" },
  "constraints": [
    { "name": "preserve", "target": { "type": "entity", "id": "hook" } },
    { "name": "no-genmedia" }
  ],
  "ops": [
    {
      "op": "remove",
      "selector": {
        "type": "query",
        "all": [
          { "pred": "pause", "cmp": ">", "value": { "ms": 400 } },
          { "pred": "speaker", "eq": { "type": "entity", "id": "nikhil" } }
        ]
      },
      "params": { "ripple": true }
    }
  ]
}
```

Schema lives in `packages/schema` and is imported by both `@editscript/core` and `editscript`. Changing the schema is a version bump. Hosts must reject AST they cannot lower, with a list of unsupported ops — never silently skip.

A structure op in the AST is expanded to an algebra sequence before the host runs it. The journal records both the user op and the expanded primitives so undo and peek can talk about either level.

## 6. Semantic index and characters

After ingest, the index holds descriptive units: words, transcript spans, speaker clusters (unnamed), shots, optional beats. It does not hold guessed person names.

**Character gate (required before any `@speaker` / `@<name>` use):**

1. Cluster faces / voices.
2. Extract one still and one ~2s clip per cluster.
3. Ask the user to name, merge, or ignore each cluster.
4. Freeze confirmed names into the index.
5. Parse of `@nikhil` fails until that freeze exists.

In the coding-agent host this freeze is `characters.yaml` next to the project. In an in-app host it is a named unit in that host’s footage index — not a sidecar the chat cannot search.

## 7. Agent loop

Host-agnostic rules. Skills encode them for coding agents. In-app hosts copy the same rules into the system prompt.

1. **Ingest** — probe, transcribe, cluster speakers, detect shots. Write the index. No character names yet.
2. **Characters** — show stills/clips, confirm names, freeze. Refuse unnamed `@speaker` refs.
3. **Compile** — English → `.oe`. Print numbered ops with resolved clocks and a transcript snippet per selector. Confirm before the first destructive apply in a session.
4. **Peek** — extract 1–6 frames (and a short clip when audio matters) for the selector. The agent must look at those images before applying. After apply, peek again.
5. **Apply** — `oe apply` or `editscript.apply`. Journal the op list. Undo is journal pop, identical whether the op came from chat or a file.
6. **Generate** — `/generate` quotes cost and required env, then the plugin compiles the semantic request into that provider’s dialect. Prefs remembered after the first answer.

Hard rules:

- Never invent `@` ids.
- Show compiled `.oe` before apply.
- Peek before destructive ops.
- Quote paid spend once, then remember.
- No raw FFmpeg (or host internals) in the skill / prompt as a mutation path.
- Unknown verbs fail closed.

## 8. Hosts and packages

EditScript is a package, not a process that takes over the host.

| Package | Contains | Consumed by |
|---|---|---|
| `packages/schema` | AST + timeline JSON Schema | Both language packages |
| `@editscript/core` | Parse `.oe`, AST types, selector resolution against a snapshot/index | In-app bridge, tests, any TS host |
| `editscript` (Python) | Same parse/validate | Backend tests, optional server-side validate |
| `oe` CLI | `parse` `ingest` `peek` `apply` `render` | Coding agents only |
| `packages/engine` | FFmpeg lowering | `oe` only |
| `packages/index` | Local transcribe / diarize / shots | Coding-agent ingest |
| `skills/` | Gates and playbooks | Coding agents; in-app hosts copy rules into the prompt |
| `plugins/` | `compile()` + `run()` + skill fragment | `/generate` |

**Coding-agent host:** install the skill pack. The agent runs `oe`. Project files (`timeline.yaml`, `index.yaml`, `characters.yaml`, `reviews/`, journal) live on disk.

**In-app chat host:** do not install the CLI. Depend on `@editscript/core`. Register two or three client tools:

- `editscript.parse` — text → AST + resolved selectors (read)
- `editscript.apply` — AST → host mutation commands (write)
- Peek stays the host’s existing frame-inspect tools unless a thin `editscript.peek` wrapper is clearer

Lowering for v0 talking-head recuts: semantic AST → algebra sequence → host commands. An in-app “apply source ranges” call is a valid compound of `split` + `delete` + `trim`, not a bypass of the algebra.

| EditScript | Algebra | Host command shape |
|---|---|---|
| `/remove` `/cut` keep-ranges | split / delete / trim + ripple | Packed source-range rewrite on a clip |
| `/caption` | (not algebra) | Plan cues from indexed speech, then replace caption tracks |
| `/peek` | (not algebra) | Inspect source frames or composed timeline frames |
| `@"quote"` | (selector only) | Transcript / index search → range |
| `/generate` | (not algebra) | Out of scope for the first in-app slice |

Fine-grained host tools that have no EditScript verb yet (catalog import, canvas layout knobs) stay as host tools until the language grows. The model may still call them. It may not invent EditScript verbs.

The in-app server does not execute the AST against a live timeline. It may validate AST with the Python package. Mutation stays in the client.

## 9. Plugin ABI (`/generate`)

A plugin is a directory with `manifest.yaml`, `compile`, and `run`.

`manifest.yaml` fields: `name`, `capabilities` (`music` \| `voice` \| `sfx` \| `image` \| `video`), `required_env`, `cost_model` (quote function or static table).

`compile(request) -> payload` turns a semantic request (`mood`, `duration`, `text`, `voice`) into the provider’s native prompt or API body. Users never type provider folklore.

`run(payload) -> asset path` performs the call after the user has approved spend.

v0 specifies this ABI and rejects `/generate` with “no plugin registered”. It does not ship a provider.

## 10. Repository layout

```
docs/superpowers/specs/
skills/
  editscript/SKILL.md
  ingest/  characters/  plan/  peek/  apply/  review/
packages/
  schema/
  js/          # @editscript/core
  python/      # editscript
  cli/         # oe
  engine/
  index/
plugins/
  suno/
  elevenlabs/
examples/
  talking-head-tighten/
  captions-bold-pop/
```

`AGENTS.md` at the repo root is the coding-agent entry. It points at the skill router and forbids raw FFmpeg.

Each example is a folder with source (or a fetch script), the `.oe` that produced the edit, the user prompt that compiles to it, and a rendered poster frame. The README is a gallery of those examples.

## 11. V0 slice

**In**

- Schema v1 and parsers (JS + Python) for the grammar in §4, including `where` and `!`.
- The §4.6 algebra internally (including split and lift/extract), with conservation-table tests.
- Closed verb parse for all verbs in §4.4; **lowering** only for `remove`, `cut` (keep-ranges), `caption`, `peek`, `render`, and only through the algebra for structure ops. Other verbs parse and then return `UNSUPPORTED_OP` until a later slice lowers them.
- Coding-agent ingest: local transcription with word clocks, speaker clusters, character gate.
- `oe parse` / `oe peek` / `oe apply` / `oe render` on a disk project.
- One README example: tighten a talking-head take, burn captions.
- Skills that enforce compile-show-peek-apply.

**Out of v0**

- `/generate` providers.
- Beats as an address space (syntax reserved; ingest may ignore music analysis).
- In-app host adapter (specified here; implemented in the host that owns the chat).
- GUI.
- User-facing `/slip` `/slide` `/roll` verbs (primitives exist internally; grammar later).
- Full NLE GUI trim-tool parity.

**Success test (coding-agent host):** given only the skill and a raw interview, an agent names speakers with the user, writes a `.oe` the user can read, peeks the pause cuts, and renders an MP4 without calling FFmpeg by hand.

**Success test (language):** every example `.oe` round-trips through parse → JSON → format without semantic change. Unknown verbs and unresolved `@` fail with a named error.

## 12. Errors

All public commands return structured errors, not stack traces, to agents:

```json
{
  "ok": false,
  "code": "UNRESOLVED_ENTITY",
  "message": "@nikhil is not a confirmed character",
  "span": { "line": 4, "column": 32 }
}
```

Stable codes: `PARSE`, `UNKNOWN_VERB`, `UNRESOLVED_ENTITY`, `UNNAMED_SPEAKER`, `CONSTRAINT`, `UNSUPPORTED_OP`, `NOT_READY`, `SPEND_REQUIRED`.

## 13. Testing

- Grammar fixtures: `.oe` → AST golden JSON.
- Negative fixtures: unknown verb, unresolved `@`, constraint violation, mixed English in `.oe`.
- Selector resolution against a frozen index (quote span, pause query, speaker).
- Keep-range lowering: last complete take of a repeated line, filler dropped, ripple duration.
- Algebra invariants from the conservation table: `slip` preserves position and duration; `roll` preserves pair duration; `insert` grows sequence length; `overwrite` does not; `split` preserves concatenated source; extract closes gaps.
- Character gate: parse of `@name` fails until freeze.
- CLI dry-run: `oe apply --dry-run` prints the journal entry without writing.

Python in this repo uses double quotes and type annotations.

## 14. Implementation order

One implementation plan should cover v0 in this repo (schema, parsers, mutation algebra, disk project, `oe`, skills, one example). A second plan, owned by the in-app host, adds `@editscript/core` and the parse/apply tools, lowering through the same algebra. Do not block v0 on the in-app adapter.
