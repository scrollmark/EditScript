---
name: apply
description: Apply an EditScript .oe file to a disk project with oe apply. Use after plan and peek. Prints a journal. --dry-run does not write.
---

# Apply

Run the compiled `.oe` against the disk project. Journal the result.

## Commands

```
oe apply FILE.oe --project DIR --dry-run
oe apply FILE.oe --project DIR
```

- `--dry-run` lowers, prints journal JSON, writes nothing.
- Without `--dry-run`, writes `timeline.json`, rewrites `journal.jsonl`, copies the script to `DIR/script.oe`. `/caption` also writes `DIR/captions.srt`.

Apply lowers the file against `baseline.json` (the ingest take), not the current lockfile. Re-applying the same file is safe. Applying a rewritten file replaces `timeline.json`; it does not stack on the previous cut. `journal.jsonl` is rewritten to this run (one line). The formatted file is copied to `DIR/script.oe` even if you applied `a.oe`.

Stdout is a JSON array of journal steps (user-level recorded ops and algebra primitives such as `split` / `delete`). Errors are JSON on stderr, exit `1`.

## Gates (required)

1. Characters frozen for every `@speaker` in the file.
2. `oe parse FILE.oe` exits `0`.
3. Plan shown; user confirmed the first destructive apply in this session.
4. `oe peek` stills for those selectors, and you looked at them.

If any gate fails, stop.

## v0

Apply lowers `remove`, `/cut` (one or more juxtaposed keep ranges), `caption`, `peek`, `render`.

- `/generate` → `SPEND_REQUIRED` (`no plugin registered`). With `!no-genmedia` → `CONSTRAINT`. Quote that `/generate` is unavailable. Do not retry with a provider name.
- Other closed verbs → `UNSUPPORTED_OP`.
- `!preserve` target must still exist after structure ops, or `CONSTRAINT`.

## After apply

Peek again, then render if the user wants an MP4 (`skills/review/SKILL.md`). `CAPTIONS_NOT_BURNED` is a warning on a successful render, not an `oe` failure code.

## Do not

- Do not call ffmpeg.
- Do not edit `timeline.json` by hand to “fix” an apply.
- Do not three-way merge `timeline.json`.
- Do not apply `/generate`.
