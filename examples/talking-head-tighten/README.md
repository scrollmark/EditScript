# Talking-head tighten

User prompt (`prompt.txt`):

> Tighten this interview, drop long pauses, captions, keep the opening hook

That English compiles to `script.oe` beside this file (same text as the parser fixture).

```
oe parse examples/talking-head-tighten/script.oe
```

Expect JSON AST on stdout, exit `0`.

This folder does not include source media, a rendered MP4, or a poster frame. To run the loop on a take: ingest into a project, freeze characters, then `oe peek` / `oe apply` / `oe render` as in `skills/editscript/SKILL.md`. v0 apply lowers `remove`, `cut`, `caption`, `peek`, and `render`; other verbs in the script parse and then return `UNSUPPORTED_OP`.
