---
name: ingest
description: Ingest media into an EditScript disk project with oe ingest. Use when starting from a video file. Writes timeline and word clocks. Does not name speakers.
---

# Ingest

Probe media and write a disk project. No character names yet.

## Command

```
oe ingest MEDIA --project DIR [--transcript JSON]
```

- `MEDIA` is an existing video file.
- `--project DIR` is the project directory (`oe` creates it).
- `--transcript JSON` is optional Whisper-family JSON with word timestamps (`words` or `segments[].words`). Each word may include `speaker`; otherwise the cluster is `c0`.

If `--transcript` is omitted, `oe` uses a `whisper` CLI on PATH when present. If neither transcript nor `whisper` is available, ingest exits `1` with `NOT_READY` and asks for `--transcript`.

## What it writes

Under `DIR`:

| File | Contents |
|---|---|
| `timeline.json` | One video clip (`clip-0` on `V1`) spanning the probed duration |
| `baseline.json` | Copy of that uncut timeline. Apply/diff lower from here |
| `assets.json` | `sha256:` media id → filename and search paths |
| `index.json` | Words with clocks and `speaker_cluster`; clip map; markers if any |
| `characters.json` | Name → cluster map (empty until the character gate) |
| `journal.jsonl` | Empty until apply |
| `script.oe` | Empty until apply |
| `.gitignore` | Written if missing (media, reviews, journal, captions) |
| `.gitattributes` | Written if missing (`timeline.json merge=binary`) |

`media_id` is `sha256:` plus the hex digest of the take. Paths live in `assets.json`. Ingest does not copy the file. Times are rationals, not floats.

## After ingest

Stop. Do not compile `@speaker` names. Go to `skills/characters/SKILL.md`.

## Do not

- Do not call ffmpeg or ffprobe yourself.
- Do not run a transcriber except by passing `--transcript` into `oe ingest` (or letting `oe` invoke `whisper` when it is already on PATH).
- Do not invent markers or character names in `index.json`.
