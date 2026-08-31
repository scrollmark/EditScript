# EditScript v0 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Ship a working coding-agent host: parse `.oe` to a versioned AST, lower structure ops through the timeline mutation algebra, and run `oe parse|peek|apply|render` on a disk project with one talking-head example.

**Architecture:** Python package `editscript` owns types, parser, algebra, index, project, and the `oe` CLI. JSON Schema in `packages/schema` is the AST contract. `@editscript/core` is a TypeScript parse/format port of that contract (no FFmpeg). Skills teach the agent loop; they never call FFmpeg directly.

**Tech Stack:** Python 3.11+, pytest, `fractions.Fraction` for time, stdlib parser, system `ffmpeg`/`ffprobe`. TypeScript 5 + Node for `@editscript/core`. No LLM in the engine.

## Global Constraints

- Language name is EditScript; files are `.oe`; CLI is `oe`; JS package is `@editscript/core`; Python package is `editscript`.
- Python uses double quotes and type annotations everywhere.
- Times are `fractions.Fraction` seconds (or `n/fps` for frames). Never store timeline position as a float.
- Unknown `/verb` is `UNKNOWN_VERB`. Unresolved `@` is `UNRESOLVED_ENTITY`. Unnamed speaker `@` is `UNNAMED_SPEAKER`.
- Structure ops lower through the algebra in spec §4.6. Do not special-case talking-head recuts as a second model.
- v0 lowers only `remove`, `cut` (keep-ranges), `caption`, `peek`, `render`. Other parsed verbs return `UNSUPPORTED_OP`.
- `/generate` returns `SPEND_REQUIRED` / no plugin registered. Do not ship a provider.
- No competitor names and no other product/repo names in README, skills, or comments.
- In-app chat adapter is out of this plan.

## File map

| Path | Responsibility |
|---|---|
| `packages/schema/ast.v1.schema.json` | AST JSON Schema |
| `packages/python/pyproject.toml` | Package + `oe` script |
| `packages/python/src/editscript/errors.py` | `EditError`, stable codes |
| `packages/python/src/editscript/time.py` | `RationalTime`, duration/timecode parse |
| `packages/python/src/editscript/ast.py` | AST dataclasses |
| `packages/python/src/editscript/parse.py` | `.oe` → AST |
| `packages/python/src/editscript/format.py` | AST → `.oe` |
| `packages/python/src/editscript/timeline.py` | `Clip`, `Track`, `Timeline` |
| `packages/python/src/editscript/algebra.py` | split/trim/delete/insert/overwrite/slip/roll/slide |
| `packages/python/src/editscript/index.py` | Index units + selector resolve |
| `packages/python/src/editscript/characters.py` | Character freeze/gate |
| `packages/python/src/editscript/lower.py` | AST ops → algebra sequence |
| `packages/python/src/editscript/project.py` | Disk project + journal |
| `packages/python/src/editscript/ingest.py` | ffprobe + word-timestamp transcript |
| `packages/python/src/editscript/peek.py` | ffmpeg frame extract |
| `packages/python/src/editscript/captions.py` | SRT from kept words |
| `packages/python/src/editscript/render.py` | ffmpeg concat + burn-in |
| `packages/python/src/editscript/cli.py` | `oe` |
| `packages/js/` | `@editscript/core` parse/format |
| `skills/` `AGENTS.md` `README.md` | Coding-agent host |
| `examples/talking-head-tighten/` | One gallery example |

---

### Task 1: Errors and rational time

**Files:**
- Create: `packages/python/pyproject.toml`
- Create: `packages/python/src/editscript/__init__.py`
- Create: `packages/python/src/editscript/errors.py`
- Create: `packages/python/src/editscript/time.py`
- Create: `packages/python/tests/test_time.py`
- Create: `.gitignore`

**Interfaces:**
- Consumes: nothing
- Produces: `EditError(code: str, message: str, line: int | None = None, column: int | None = None)` with `.to_dict() -> dict[str, object]`; codes `PARSE`, `UNKNOWN_VERB`, `UNRESOLVED_ENTITY`, `UNNAMED_SPEAKER`, `CONSTRAINT`, `UNSUPPORTED_OP`, `NOT_READY`, `SPEND_REQUIRED`; `RationalTime(seconds: Fraction)` with `from_seconds`, `from_ms`, `from_frames(n: int, fps: Fraction)`, `parse(text: str, fps: Fraction) -> RationalTime`

- [ ] **Step 1: Write the failing test**

```python
from fractions import Fraction

from editscript.errors import EditError
from editscript.time import RationalTime


def test_error_json() -> None:
    err = EditError("UNRESOLVED_ENTITY", "@nikhil is not a confirmed character", line=4, column=32)
    payload = err.to_dict()
    assert payload["ok"] is False
    assert payload["code"] == "UNRESOLVED_ENTITY"
    assert payload["span"] == {"line": 4, "column": 32}


def test_parse_mixed_units() -> None:
    fps = Fraction(30, 1)
    assert RationalTime.parse("400ms", fps).seconds == Fraction(2, 5)
    assert RationalTime.parse("12s", fps).seconds == Fraction(12, 1)
    assert RationalTime.parse("15f", fps).seconds == Fraction(15, 30)
    assert RationalTime.parse("00:12.4", fps).seconds == Fraction(124, 10)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd packages/python && pip install -e ".[dev]" && pytest tests/test_time.py -v`

Expected: FAIL (package / names missing)

- [ ] **Step 3: Write minimal implementation**

`pyproject.toml` name `editscript`, requires Python >=3.11, script `oe = "editscript.cli:main"` (cli can be a stub `raise SystemExit("not implemented")` until Task 8), optional extra `dev = ["pytest"]`.

`EditError.to_dict` returns `{"ok": False, "code", "message", "span": {"line", "column"}}`.

`RationalTime.parse` accepts `Ns`, `Nms`, `Nf`, `MM:SS.s` / `HH:MM:SS.s`. Unknown unit raises `EditError("PARSE", ...)`.

- [ ] **Step 4: Run tests and make sure they pass**

Run: `cd packages/python && pytest tests/test_time.py -v`

Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add .gitignore packages/python
git commit -m "feat: add EditScript error codes and rational time"
```

---

### Task 2: AST types and JSON Schema

**Files:**
- Create: `packages/schema/ast.v1.schema.json`
- Create: `packages/python/src/editscript/ast.py`
- Create: `packages/python/tests/test_ast.py`

**Interfaces:**
- Consumes: `RationalTime`
- Produces: `@dataclass` types `Script(version: int, scope: Selector | None, constraints: list[Constraint], ops: list[Op])`, `Op(op: str, selector: Selector | None, params: dict[str, object], placement: Placement | None)`, `Constraint(name: str, target: Selector | None, value: object | None)`, `Selector` tagged union `entity | range | query`, `script_to_json` / `script_from_json`

- [ ] **Step 1: Write the failing test**

```python
from editscript.ast import Script, Op, Selector, Constraint, script_from_json, script_to_json


def test_remove_roundtrip_json() -> None:
    raw = {
        "version": 1,
        "scope": {"type": "entity", "id": "intro"},
        "constraints": [
            {"name": "preserve", "target": {"type": "entity", "id": "hook"}},
            {"name": "no-genmedia"},
        ],
        "ops": [
            {
                "op": "remove",
                "selector": {
                    "type": "query",
                    "all": [
                        {"pred": "pause", "cmp": ">", "value": {"ms": 400}},
                        {"pred": "speaker", "eq": {"type": "entity", "id": "nikhil"}},
                    ],
                },
                "params": {"ripple": True},
            }
        ],
    }
    script = script_from_json(raw)
    assert script.ops[0].op == "remove"
    assert script_to_json(script)["version"] == 1
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd packages/python && pytest tests/test_ast.py -v`

Expected: FAIL import

- [ ] **Step 3: Write minimal implementation**

Match spec §5 JSON. `version` other than `1` raises `EditError("PARSE", "unknown version")`. Schema file must accept the fixture object.

- [ ] **Step 4: Run tests**

Run: `cd packages/python && pytest tests/test_ast.py -v`

Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add packages/schema packages/python
git commit -m "feat: add EditScript AST types and v1 schema"
```

---

### Task 3: `.oe` parser

**Files:**
- Create: `packages/python/src/editscript/parse.py`
- Create: `packages/python/tests/test_parse.py`
- Create: `packages/python/tests/fixtures/tighten-intro.oe`

**Interfaces:**
- Consumes: `Script`, `RationalTime`, `EditError`
- Produces: `parse_oe(text: str, *, fps: Fraction = Fraction(30, 1)) -> Script`

- [ ] **Step 1: Write the failing tests**

Put this in `tighten-intro.oe`:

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

```python
from pathlib import Path

from editscript.errors import EditError
from editscript.parse import parse_oe


def test_parse_tighten_intro() -> None:
    text = Path("tests/fixtures/tighten-intro.oe").read_text()
    script = parse_oe(text)
    assert script.scope is not None
    assert script.ops[0].op == "remove"
    assert script.ops[0].params["ripple"] is True
    assert script.constraints[0].name == "preserve"


def test_unknown_verb() -> None:
    try:
        parse_oe("/make-it-awesome @intro")
    except EditError as err:
        assert err.code == "UNKNOWN_VERB"
        return
    raise AssertionError("expected EditError")


def test_rejects_english() -> None:
    try:
        parse_oe("make the intro tighter")
    except EditError as err:
        assert err.code == "PARSE"
        return
    raise AssertionError("expected EditError")
```

Closed verb set (reject anything else): `cut trim split delete move insert remove speed freeze reverse crop reframe zoom color caption title broll overlay volume duck normalize music sfx generate peek sheet mark render`.

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd packages/python && pytest tests/test_parse.py -v`

Expected: FAIL

- [ ] **Step 3: Recursive-descent parser**

Skip `#` comments and blanks. Parse `scope`, `!constraint`, `/verb` statements. Bare ident param → `True`. `where` is `pred (&`|`|) pred`. Entity: `@id`, `@ns:id`, `@a.b`, `@"quote"`, `@id[src: t..t]`. Continuation lines are indented params.

- [ ] **Step 4: Run tests**

Run: `cd packages/python && pytest tests/test_parse.py -v`

Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add packages/python
git commit -m "feat: parse EditScript .oe into AST"
```

---

### Task 4: Format and round-trip

**Files:**
- Create: `packages/python/src/editscript/format.py`
- Create: `packages/python/tests/test_format.py`

**Interfaces:**
- Consumes: `Script`, `parse_oe`
- Produces: `format_oe(script: Script) -> str` such that `parse_oe(format_oe(parse_oe(text)))` is semantically equal (same JSON)

- [ ] **Step 1: Write the failing test**

```python
from pathlib import Path

from editscript.ast import script_to_json
from editscript.format import format_oe
from editscript.parse import parse_oe


def test_roundtrip_tighten_intro() -> None:
    text = Path("tests/fixtures/tighten-intro.oe").read_text()
    once = parse_oe(text)
    twice = parse_oe(format_oe(once))
    assert script_to_json(once) == script_to_json(twice)
```

- [ ] **Step 2: Run to verify fail**

Run: `cd packages/python && pytest tests/test_format.py -v`

Expected: FAIL

- [ ] **Step 3: Implement `format_oe`**

Emit `scope`, ops, then constraints. Stable key order for params.

- [ ] **Step 4: Run tests**

Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add packages/python
git commit -m "feat: round-trip EditScript AST to .oe"
```

---

### Task 5: Timeline mutation algebra

**Files:**
- Create: `packages/python/src/editscript/timeline.py`
- Create: `packages/python/src/editscript/algebra.py`
- Create: `packages/python/tests/test_algebra.py`

**Interfaces:**
- Consumes: `RationalTime`
- Produces:
  - `@dataclass` `Clip(id: str, track: str, start: RationalTime, duration: RationalTime, source_in: RationalTime, source_out: RationalTime, rate: Fraction = Fraction(1), link: str | None = None, media_id: str = "")`
  - `@dataclass` `Timeline(fps: Fraction, tracks: list[Track])` with `sequence_duration() -> RationalTime`
  - Functions return a **new** `Timeline` (immutable): `split`, `trim`, `delete_clip`, `insert_clip`, `overwrite_clip`, `slip`, `roll`, `slide`
  - Invariant helper `assert_constant_speed(clip)` → `duration == (source_out - source_in) / rate`

- [ ] **Step 1: Write conservation tests** (spec §4.6 table)

```python
from fractions import Fraction

from editscript.algebra import delete_clip, insert_clip, overwrite_clip, roll, slip, split, trim
from editscript.time import RationalTime
from editscript.timeline import Clip, Timeline, Track


def _clip(cid: str, start: int, dur: int, src: int = 0) -> Clip:
    s = RationalTime.from_seconds(Fraction(start, 1))
    d = RationalTime.from_seconds(Fraction(dur, 1))
    si = RationalTime.from_seconds(Fraction(src, 1))
    return Clip(cid, "V1", s, d, si, RationalTime(si.seconds + d.seconds))


def _tl(*clips: Clip) -> Timeline:
    return Timeline(Fraction(30, 1), [Track(id="V1", kind="video", clips=list(clips))])


def test_split_preserves_source() -> None:
    tl = _tl(_clip("a", 0, 10, 0))
    out = split(tl, "a", RationalTime.from_seconds(Fraction(4, 1)))
    clips = out.tracks[0].clips
    assert len(clips) == 2
    assert clips[0].duration.seconds + clips[1].duration.seconds == Fraction(10, 1)
    assert clips[0].source_out.seconds == clips[1].source_in.seconds


def test_slip_preserves_position_and_duration() -> None:
    tl = _tl(_clip("a", 5, 4, 10))
    out = slip(tl, "a", RationalTime.from_seconds(Fraction(2, 1)))
    c = out.tracks[0].clips[0]
    assert c.start.seconds == Fraction(5, 1)
    assert c.duration.seconds == Fraction(4, 1)
    assert c.source_in.seconds == Fraction(12, 1)


def test_roll_preserves_pair_duration() -> None:
    tl = _tl(_clip("a", 0, 5, 0), _clip("b", 5, 5, 20))
    before = Fraction(10, 1)
    out = roll(tl, "a", "b", RationalTime.from_seconds(Fraction(1, 1)))
    assert out.sequence_duration().seconds == before


def test_insert_grows_sequence() -> None:
    tl = _tl(_clip("a", 0, 5), _clip("b", 5, 5))
    extra = _clip("c", 0, 2)
    out = insert_clip(tl, extra, "V1", RationalTime.from_seconds(Fraction(5, 1)))
    assert out.sequence_duration().seconds == Fraction(12, 1)


def test_overwrite_does_not_grow() -> None:
    tl = _tl(_clip("a", 0, 10))
    extra = _clip("c", 0, 2)
    out = overwrite_clip(tl, extra, "V1", RationalTime.from_seconds(Fraction(4, 1)))
    assert out.sequence_duration().seconds == Fraction(10, 1)


def test_extract_closes_gap() -> None:
    tl = _tl(_clip("a", 0, 4), _clip("b", 4, 4), _clip("c", 8, 4))
    out = delete_clip(tl, "b", ripple=True)
    assert [c.id for c in out.tracks[0].clips] == ["a", "c"]
    assert out.tracks[0].clips[1].start.seconds == Fraction(4, 1)
```

- [ ] **Step 2: Run to verify fail**

Run: `cd packages/python && pytest tests/test_algebra.py -v`

Expected: FAIL

- [ ] **Step 3: Implement immutable algebra**

`trim(timeline, clip_id, edge: "head" | "tail", delta: RationalTime, ripple: bool)`. Positive delta lengthens that edge when media allows; if the source window would go negative, raise `EditError("CONSTRAINT", ...)`. `slide` moves the middle clip and trims neighbors so the trio’s outer edges stay put. All functions copy tracks/clips; never mutate in place.

- [ ] **Step 4: Run tests**

Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add packages/python
git commit -m "feat: implement timeline mutation algebra with conservation tests"
```

---

### Task 6: Index, selectors, character gate

**Files:**
- Create: `packages/python/src/editscript/index.py`
- Create: `packages/python/src/editscript/characters.py`
- Create: `packages/python/tests/test_index.py`

**Interfaces:**
- Consumes: `Selector`, `RationalTime`, `EditError`
- Produces:
  - `@dataclass` `Word(text: str, start: RationalTime, end: RationalTime, speaker_cluster: str)`
  - `@dataclass` `Index(words: list[Word], markers: dict[str, tuple[RationalTime, RationalTime]], clips: dict[str, str], characters: dict[str, str])`  # characters: name → cluster id
  - `resolve(index: Index, selector: Selector) -> list[tuple[RationalTime, RationalTime]]`
  - `freeze_character(index, cluster_id: str, name: str) -> Index`
  - Resolving `@name` / `@speaker:name` raises `UNNAMED_SPEAKER` if `name` not in `characters`; `UNRESOLVED_ENTITY` if unknown marker/clip

- [ ] **Step 1: Write the failing tests**

```python
from fractions import Fraction

from editscript.ast import Selector
from editscript.characters import freeze_character
from editscript.errors import EditError
from editscript.index import Index, Word, resolve
from editscript.time import RationalTime


def _sec(n: int | Fraction) -> RationalTime:
    return RationalTime.from_seconds(Fraction(n) if not isinstance(n, Fraction) else n)


def test_quote_span() -> None:
    idx = Index(
        words=[
            Word("we", _sec(32), _sec(32.2), "c0"),
            Word("launched", _sec(32.2), _sec(32.8), "c0"),
            Word("last", _sec(32.8), _sec(33.1), "c0"),
            Word("year", _sec(33.1), _sec(34.9), "c0"),
        ],
        markers={},
        clips={},
        characters={"sarah": "c0"},
    )
    ranges = resolve(idx, Selector(type="entity", id="we launched last year", quoted=True))
    assert ranges[0][0].seconds == Fraction(32, 1)


def test_unnamed_speaker() -> None:
    idx = Index(words=[], markers={}, clips={}, characters={})
    try:
        resolve(idx, Selector(type="entity", id="nikhil"))
    except EditError as err:
        assert err.code == "UNNAMED_SPEAKER"
        return
    raise AssertionError("expected EditError")


def test_freeze_then_resolve() -> None:
    idx = freeze_character(Index(words=[], markers={}, clips={}, characters={}), "c0", "nikhil")
    ranges = resolve(idx, Selector(type="entity", id="nikhil"))
    assert ranges == []  # named, but no words yet — not UNNAMED_SPEAKER
```

Adjust `Selector` in Task 2 if `quoted` was missing — add the field rather than inventing a parallel type.

Pause query: gaps between words on a cluster longer than `min` map to ranges.

- [ ] **Step 2: Run to verify fail**

Run: `cd packages/python && pytest tests/test_index.py -v`

Expected: FAIL

- [ ] **Step 3: Implement resolve + freeze**

Quote match is case-insensitive contiguous words. `@intro` looks up `markers`. `@clip-18` looks up `clips`.

- [ ] **Step 4: Run tests**

Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add packages/python
git commit -m "feat: resolve EditScript selectors against a semantic index"
```

---

### Task 7: Lower `remove` / `cut` through the algebra

**Files:**
- Create: `packages/python/src/editscript/lower.py`
- Create: `packages/python/tests/test_lower.py`

**Interfaces:**
- Consumes: `Script`, `Timeline`, `Index`, algebra functions
- Produces: `lower(script: Script, timeline: Timeline, index: Index) -> tuple[Timeline, list[dict[str, object]]]` where the list is journal primitives (`{"op": "split", ...}` etc.). `caption` / `peek` / `render` are recorded as non-algebra ops, not executed here. Other verbs raise `UNSUPPORTED_OP`. `!no-genmedia` + `/generate` raises `CONSTRAINT`. `!preserve` target range must still exist after structure ops or raise `CONSTRAINT`.

- [ ] **Step 1: Write the failing test**

```python
from fractions import Fraction

from editscript.index import Index, Word
from editscript.lower import lower
from editscript.parse import parse_oe
from editscript.time import RationalTime
from editscript.timeline import Clip, Timeline, Track


def test_remove_pauses_extracts() -> None:
    words = [
        Word("hello", RationalTime.from_seconds(Fraction(0)), RationalTime.from_seconds(Fraction(1)), "c0"),
        Word("world", RationalTime.from_seconds(Fraction(3)), RationalTime.from_seconds(Fraction(4)), "c0"),
    ]
    idx = Index(words=words, markers={"intro": (RationalTime.from_seconds(Fraction(0)), RationalTime.from_seconds(Fraction(4)))}, clips={"interview": "a"}, characters={"nikhil": "c0"})
    clip = Clip("a", "V1", RationalTime.from_seconds(Fraction(0)), RationalTime.from_seconds(Fraction(4)), RationalTime.from_seconds(Fraction(0)), RationalTime.from_seconds(Fraction(4)), media_id="interview")
    tl = Timeline(Fraction(30, 1), [Track("V1", "video", [clip])])
    script = parse_oe("scope @intro\n/remove where pause > 400ms & speaker=@nikhil ripple\n")
    out, journal = lower(script, tl, idx)
    assert out.sequence_duration().seconds < Fraction(4, 1)
    assert any(step["op"] == "delete" for step in journal)
```

Keep-ranges `/cut`: discarded spans extracted, remaining packed.

- [ ] **Step 2: Run to verify fail**

Run: `cd packages/python && pytest tests/test_lower.py -v`

Expected: FAIL

- [ ] **Step 3: Implement lowering**

For each pause/filler range: `split` at both ends (if interior), `delete_clip(..., ripple=True)` on the middle. Filler words: ranges where `word.text.lower()` in the filler list. Apply ops in script order on a rolling timeline.

- [ ] **Step 4: Run tests**

Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add packages/python
git commit -m "feat: lower remove and cut through the mutation algebra"
```

---

### Task 8: Disk project, journal, `oe parse` / `oe apply --dry-run`

**Files:**
- Create: `packages/python/src/editscript/project.py`
- Create: `packages/python/src/editscript/cli.py` (replace stub)
- Create: `packages/python/tests/test_cli.py`

**Interfaces:**
- Consumes: `parse_oe`, `lower`, `format_oe`
- Produces:
  - `Project` on disk: `timeline.json`, `index.json`, `characters.json`, `journal.jsonl`, `script.oe`
  - `load_project(path: Path) -> Project` / `save_project(project: Project) -> None`
  - CLI: `oe parse FILE.oe` prints AST JSON; `oe apply FILE.oe --project DIR [--dry-run]` prints journal JSON and writes unless `--dry-run`

- [ ] **Step 1: Write the failing CLI test**

```python
from pathlib import Path

from editscript.cli import main


def test_parse_prints_json(tmp_path: Path, capsys: object) -> None:
    src = tmp_path / "a.oe"
    src.write_text("/peek @intro\n", encoding="utf-8")
    code = main(["parse", str(src)])
    assert code == 0
```

Use a real `capsys` fixture; assert `"op"` in captured stdout. On `EditError`, print `err.to_dict()` JSON to stderr and return `1`.

- [ ] **Step 2: Run to verify fail**

Run: `cd packages/python && pytest tests/test_cli.py -v`

Expected: FAIL

- [ ] **Step 3: Implement project + CLI**

`argparse` subcommands `parse`, `apply`, `peek`, `ingest`, `render` (latter three may still return `NOT_READY` until later tasks, but `parse` and `apply --dry-run` work). Dry-run does not write `timeline.json` or journal.

- [ ] **Step 4: Run tests**

Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add packages/python
git commit -m "feat: add oe parse and dry-run apply"
```

---

### Task 9: Ingest and peek

**Files:**
- Create: `packages/python/src/editscript/ingest.py`
- Create: `packages/python/src/editscript/peek.py`
- Create: `packages/python/tests/test_ingest.py`
- Create: `packages/python/tests/fixtures/words.json`

**Interfaces:**
- Consumes: `Project`, `RationalTime`, ffmpeg/ffprobe on PATH
- Produces:
  - `ingest(project_dir: Path, media: Path, transcript: Path | None) -> None` — ffprobe duration/fps/size; if `transcript` is Whisper-family JSON with word timestamps, fill `Index.words`; else run `whisper` CLI if present, else raise `NOT_READY` with message to pass `--transcript`
  - Speaker clusters: `word["speaker"]` if present, else `"c0"`
  - `peek(project: Project, selector: Selector, out_dir: Path, count: int = 6) -> list[Path]` — ffmpeg `-ss` stills into `reviews/`

- [ ] **Step 1: Write tests that do not require a real movie**

`words.json`:

```json
{"words": [{"word": "hello", "start": 0.0, "end": 0.4}, {"word": "world", "start": 1.2, "end": 1.6}]}
```

```python
from pathlib import Path

from editscript.ingest import words_from_whisper_json


def test_words_from_whisper_json(tmp_path: Path) -> None:
    src = Path("tests/fixtures/words.json")
    words = words_from_whisper_json(src)
    assert words[0].text == "hello"
    assert len(words) == 2
```

Peek: mock by testing timestamp pickers `peek_times(start, end, count) -> list[RationalTime]` (evenly spaced, inclusive-ish, 1–6).

- [ ] **Step 2: Run to verify fail**

Run: `cd packages/python && pytest tests/test_ingest.py -v`

Expected: FAIL

- [ ] **Step 3: Implement ingest JSON path + peek time picker + ffmpeg extract when media exists**

`oe ingest --project DIR MEDIA [--transcript JSON]`. `oe peek SELECTOR --project DIR` writes `reviews/peek-NN.jpg`.

- [ ] **Step 4: Run tests**

Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add packages/python
git commit -m "feat: ingest word timestamps and peek frame times"
```

---

### Task 10: Captions and render

**Files:**
- Create: `packages/python/src/editscript/captions.py`
- Create: `packages/python/src/editscript/render.py`
- Create: `packages/python/tests/test_captions.py`

**Interfaces:**
- Consumes: `Index`, `Timeline`, ffmpeg
- Produces: `cues_from_index(index: Index, timeline: Timeline) -> list[tuple[RationalTime, RationalTime, str]]` mapping kept source words onto timeline via clip source windows; `write_srt(cues, path)`; `render(project_dir: Path, out: Path) -> None` concatenates timeline clips with `ffmpeg` concat demuxer (re-encode) and optional `-vf subtitles=`

- [ ] **Step 1: Write cue mapping test**

A clip that uses source 3–4s of a file where those seconds say `"world"` should emit a cue at the clip’s timeline start, not at source 3s.

- [ ] **Step 2: Run to verify fail**

Run: `cd packages/python && pytest tests/test_captions.py -v`

Expected: FAIL

- [ ] **Step 3: Implement mapping + render**

If ffmpeg is missing, raise `NOT_READY`. `/caption` in `lower`/`apply` writes `captions.srt` into the project. `oe render --project DIR -o out.mp4`.

- [ ] **Step 4: Run tests**

Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add packages/python
git commit -m "feat: map captions onto kept ranges and render with ffmpeg"
```

---

### Task 11: `@editscript/core` TypeScript parse/format

**Files:**
- Create: `packages/js/package.json`
- Create: `packages/js/tsconfig.json`
- Create: `packages/js/src/index.ts`
- Create: `packages/js/src/parse.ts`
- Create: `packages/js/src/format.ts`
- Create: `packages/js/src/types.ts`
- Create: `packages/js/src/errors.ts`
- Create: `packages/js/test/parse.test.ts`

**Interfaces:**
- Consumes: same grammar as Python; golden `tighten-intro.oe`
- Produces: `parseOe(text: string): Script`, `formatOe(script: Script): string`, matching Python `script_to_json` keys

- [ ] **Step 1: Write a failing Node test** that reads `packages/python/tests/fixtures/tighten-intro.oe`, parses, and asserts `ops[0].op === "remove"` and unknown verb throws `{ code: "UNKNOWN_VERB" }`.

- [ ] **Step 2: Run to verify fail**

Run: `cd packages/js && npm test`

Expected: FAIL

- [ ] **Step 3: Port the parser** (no ffmpeg). Add a parity test: Python `oe parse` JSON equals JS `JSON.stringify(parseOe(text))` on the fixture (normalize key order).

- [ ] **Step 4: Run tests**

Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add packages/js
git commit -m "feat: add @editscript/core parser matching the Python AST"
```

---

### Task 12: Skills, AGENTS.md, example README

**Files:**
- Create: `AGENTS.md`
- Create: `README.md`
- Create: `skills/editscript/SKILL.md`
- Create: `skills/ingest/SKILL.md`
- Create: `skills/characters/SKILL.md`
- Create: `skills/plan/SKILL.md`
- Create: `skills/peek/SKILL.md`
- Create: `skills/apply/SKILL.md`
- Create: `skills/review/SKILL.md`
- Create: `examples/talking-head-tighten/script.oe`
- Create: `examples/talking-head-tighten/prompt.txt`
- Create: `examples/talking-head-tighten/README.md`

**Interfaces:**
- Consumes: CLI from Tasks 8–10
- Produces: agent playbooks that forbid raw ffmpeg; example `.oe` equal to the parser fixture (or a trimmed copy)

- [ ] **Step 1: Write skills that encode the loop**

Router `skills/editscript/SKILL.md`: ingest → characters → compile `.oe` → show plan → peek → apply → peek → render. Never invent `@` ids. Never call ffmpeg. Quote `/generate` as unavailable.

`characters`: extract stills via `oe peek`, ask user to name clusters, write names with a documented `oe` flag or by editing `characters.json` then re-resolve.

- [ ] **Step 2: README gallery**

One example: user prompt in `prompt.txt` (“Tighten this interview, drop long pauses, captions, keep the opening hook”), `script.oe` beside it. Do not claim a rendered MP4 is checked in unless you actually render one locally into `examples/talking-head-tighten/poster.jpg` via `oe peek`.

- [ ] **Step 3: Confirm `oe parse examples/talking-head-tighten/script.oe` exits 0**

Run: `cd packages/python && oe parse ../../examples/talking-head-tighten/script.oe`

Expected: JSON AST on stdout, exit 0

- [ ] **Step 4: Commit**

```bash
git add AGENTS.md README.md skills examples
git commit -m "docs: add EditScript skills, AGENTS.md, and talking-head example"
```

---

## Self-review

**Spec coverage**

| Spec | Task |
|---|---|
| Grammar, tokens, closed verbs, round-trip | 3, 4, 11 |
| AST JSON + schema | 2 |
| Algebra conservation table, split/lift/extract | 5 |
| Selectors, characters, unnamed speaker | 6 |
| remove/cut lower through algebra, constraints | 7 |
| `oe parse` / apply dry-run / journal | 8 |
| Ingest word clocks, peek frames | 9 |
| Captions + render | 10 |
| `@editscript/core` | 11 |
| Skills, README example, no raw ffmpeg | 12 |
| `/generate` not shipped | 8/12 (`UNSUPPORTED_OP` / skill text) |
| In-app adapter | explicitly out |

**Not in this plan:** plugin providers, beats ingest, GUI, user-facing `/slip` `/slide` `/roll`.
