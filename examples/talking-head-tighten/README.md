# Talking-head tighten

`oe parse` of this file exits 0.

The gallery file is a complete program; re-applying it is safe. Agents who try two keep-sets use `oe diff` and `skills/branch/SKILL.md`.

After ingest + characters, `oe apply` succeeds (`remove`, `caption` only).

Agents add `/cut [srcA] [srcB]` from `index.json` after the user confirms keep islands. Do not invent `@intro` / `@hook` / `@dialogue`.

`/music` is not in this example because v0 apply returns `UNSUPPORTED_OP`.

```
oe parse examples/talking-head-tighten/script.oe
```

Expect JSON AST on stdout, exit `0`.

This folder does not include source media, a rendered MP4, or a poster frame. To run the loop on a take: ingest into a project, freeze characters, then `oe peek` / `oe apply` / `oe render` as in `skills/editscript/SKILL.md`.
