# AGENTS.md

This repository is the coding-agent host for **EditScript**. Files are `.oe`. The CLI is `oe`. The Python package is `editscript`. The TypeScript package is `@editscript/core`.

Start at `skills/editscript/SKILL.md`. Follow that loop. Do not skip gates.

## Hard rules

- Run `oe`. Never call ffmpeg, ffprobe, or other host internals as a mutation path.
- Never invent `@` ids. Names exist only after the character gate (`skills/characters/SKILL.md`).
- Show compiled `.oe` and peek stills before the first destructive `oe apply` in a session.
- `.oe` is the merge surface. `oe apply` replays from `baseline.json`. Do not merge `timeline.json` by hand.
- `/generate` is unavailable: no plugin is registered. Apply returns `SPEND_REQUIRED`. With `!no-genmedia` it returns `CONSTRAINT`. Do not call a provider.
- Unknown `/verb` is `UNKNOWN_VERB`. Unresolved `@` is `UNRESOLVED_ENTITY`. Unnamed speaker `@` is `UNNAMED_SPEAKER`. Fail closed.

## CLI

Install the Python package (`Python 3.11+`), then:

```
oe parse FILE.oe
oe ingest MEDIA --project DIR [--transcript JSON]
oe peek SELECTOR --project DIR [--out DIR]
oe diff FILE.oe --project DIR
oe diff OURS.oe THEIRS.oe --project DIR
oe apply FILE.oe --project DIR [--dry-run]
oe render --project DIR -o OUT.mp4
```

Errors print JSON on stderr (`ok`, `code`, `message`, `span`) and exit `1`.

Walkthrough: [docs/usage.md](docs/usage.md).
