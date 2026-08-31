---
name: characters
description: Character gate for EditScript. Peek stills per speaker cluster with oe peek, ask the user to name them, write characters.json. Required before any @speaker name.
---

# Characters

After ingest, speaker clusters are unlabeled ids on words (`speaker_cluster` in `index.json`, often `c0`, `c1`, …). They are not people until the user names them.

**Do not write `@nikhil` (or any speaker `@`) until this gate finishes.** Parse/apply of an unnamed speaker returns `UNNAMED_SPEAKER`.

There is no `oe` flag that freezes a name. Edit `characters.json`, then the next `oe peek` / `oe apply` reloads it.

## 1. List clusters

Read `DIR/index.json`. Group `words` by `speaker_cluster`. For each cluster, note the first and last word clocks and a short transcript snippet.

## 2. Extract stills with `oe peek`

v0 peek takes a selector, not a cluster id. Peek a **time range** that covers that cluster’s speech (from the word clocks). Do not invent an `@` name for the cluster.

```
oe peek "[START..END]" --project DIR
```

Examples: `oe peek "[0s..4s]" --project DIR`

Stills land in `DIR/reviews/peek-01.jpg` … `peek-06.jpg` (up to 6). **Look at those images.** Peek overwrites the same filenames; copy or rename a cluster’s stills aside if you need more than one cluster on disk at once, or peek and ask about one cluster before the next.

## 3. Ask the user

For each cluster, show the stills (and the transcript snippet) and ask the user to:

- **name** it (one token suitable for `@name`, e.g. `nikhil`)
- **merge** it with another cluster they already named
- **ignore** it (leave it unnamed; do not reference it as `@`)

Do not propose names. Do not freeze until they answer.

## 4. Write names

`DIR/characters.json` is a JSON object: confirmed **name → cluster id**.

```json
{
  "nikhil": "c0"
}
```

- Name: the user’s token (the `@` prefix is not stored).
- Value: the `speaker_cluster` string from `index.json`.
- Merge: map one name to the cluster id the user kept; do not invent a second id.
- Ignore: omit that cluster.

Save the file. The next `oe peek` or `oe apply --project DIR` loads `characters.json` into the index. Then `@nikhil` and `@speaker:nikhil` resolve.

## 5. Confirm

Peek a named selector to prove the freeze:

```
oe peek @nikhil --project DIR
```

If this returns `UNNAMED_SPEAKER`, `characters.json` was not written or not loaded. Fix that before compiling `.oe` that uses the name.

## Do not

- Do not invent `@` ids.
- Do not call ffmpeg.
- Do not skip this gate because the transcript already has a `speaker` string — that string is a cluster id, not a confirmed character.
