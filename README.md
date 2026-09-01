# EditScript

EditScript is an agent-native video-editing language. English is for intent. `.oe` is for precision. Both compile to one versioned JSON AST.

- **Language:** EditScript
- **Files:** `.oe`
- **CLI:** `oe`
- **Python:** `editscript`
- **TypeScript:** `@editscript/core`

The LLM never mutates a timeline. Coding agents run `oe`. They do not call ffmpeg.

## Install

Python 3.11+:

```
cd packages/python && python3.11 -m pip install -e ".[dev]"
```

That installs the `oe` script. `@editscript/core` lives in `packages/js` (parse/format only; no media).

`oe ingest`, `oe peek`, and `oe render` need the usual engine binaries on `PATH`. Agents still invoke `oe`, not those binaries.

## CLI

```
oe parse FILE.oe
oe ingest MEDIA --project DIR [--transcript JSON]
oe peek SELECTOR --project DIR [--out DIR]
oe diff FILE.oe --project DIR
oe diff OURS.oe THEIRS.oe --project DIR
oe apply FILE.oe --project DIR [--dry-run]
oe render --project DIR -o OUT.mp4
```

`oe parse` prints the AST JSON. `oe apply` rebuilds the lockfile from the ingest baseline. `oe apply --dry-run` prints a journal and writes nothing. `oe diff` prints JSON comparing programs; it does not wrap git. Errors are JSON on stderr.

`/generate` is not shipped. Apply returns `SPEND_REQUIRED` (no plugin registered).

## Agent host

`AGENTS.md` is the entry. Skills under `skills/` encode the loop: ingest → characters → compile `.oe` → show plan → peek → apply → peek → render. Alternatives go through `skills/branch/SKILL.md`. A full walkthrough is [docs/usage.md](docs/usage.md).

## Example

One gallery example:

| Path | What |
|---|---|
| [examples/talking-head-tighten](examples/talking-head-tighten/) | Tighten an interview: drop long pauses, burn captions, keep the opening hook |

The compiled `.oe` sits next to the user prompt. Source media and a rendered MP4 are not checked in.
