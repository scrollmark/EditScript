# Script as source, replay apply, and parallel `.oe` Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `.oe` is the merge surface: `oe apply` replays a complete program from an ingest baseline, media ids are portable hashes, and agents can `oe diff` two programs and peek them into separate still directories.

**Architecture:** Persist `baseline.json` (post-ingest timeline) and `assets.json` (sha256 → search paths). Apply/diff call `lower(script, baseline, index)`, never the current lockfile. `oe diff` sweeps source intervals. Git stays git; skills teach worktrees and two-file hypotheses. No new grammar.

**Tech Stack:** Python 3.11+ `editscript` / `oe`, pytest. Host still shells out to ffmpeg/ffprobe through `oe` only.

## Global Constraints

- Language: EditScript. Files: `.oe`. CLI: `oe`. Python: `editscript`. JS: `@editscript/core`.
- Python: always double quotes; always apply typing.
- Times: `fractions.Fraction` / `RationalTime`. Never float as source of truth.
- No new error codes. Missing baseline with a non-empty journal is `NOT_READY`.
- Do not add `oe branch`, `oe merge`, `oe commit`, `oe checkout`, `oe log`, or `oe status`.
- Do not change `@editscript/core`, `packages/schema/ast.v1.schema.json`, or `packages/python/tests/fixtures/tighten-intro.oe`.
- Do not copy or move media on ingest. Do not re-hash on peek/render.
- Do not mention other editors or internal product names in skills, README, or comments.
- Run Python tests from `packages/python`.
- Spec: `docs/specs/2026-09-01-script-source-and-branch-design.md`.

---

## File map

| File | Responsibility |
|---|---|
| `packages/python/src/editscript/media.py` | `hash_file`, `AssetRecord`, `asset_search_paths`, `resolve_media` |
| `packages/python/src/editscript/project.py` | `baseline.json` / `assets.json` load-save; `sort_keys`; `resolve_baseline`; journal save unchanged (caller replaces) |
| `packages/python/src/editscript/ingest.py` | Hash media; set `media_id`; write baseline, assets, gitignore, gitattributes |
| `packages/python/src/editscript/project.gitignore` | Exact gitignore template |
| `packages/python/src/editscript/project.gitattributes` | `timeline.json merge=binary` |
| `packages/python/src/editscript/cli.py` | Apply from baseline; journal replace; `oe diff`; peek `--out` |
| `packages/python/src/editscript/diff.py` | Lower programs; sweep `keep`/`drop`/`only_ours`/`only_theirs` |
| `packages/python/src/editscript/peek.py` | Call `resolve_media` |
| `packages/python/src/editscript/render.py` | Call `resolve_media` |
| `packages/python/pyproject.toml` | Wheel-include the two templates |
| `skills/branch/SKILL.md` | New parallel / merge gate |
| `skills/*.md` `AGENTS.md` `README.md` `examples/talking-head-tighten/README.md` | Replay, `oe diff`, `--out` |

---

### Task 1: Media hash and path resolve

**Files:**
- Create: `packages/python/src/editscript/media.py`
- Test: `packages/python/tests/test_media.py`

**Interfaces:**
- Consumes: `EditError`
- Produces:
  - `SHA256_PREFIX: str = "sha256:"`
  - `AssetRecord(filename: str, paths: list[str])` frozen dataclass
  - `hash_file(path: Path) -> str` → `sha256:` + 64 lowercase hex
  - `asset_search_paths(project_dir: Path, media: Path) -> list[str]`
  - `resolve_media(media_id: str, assets: dict[str, AssetRecord], project_dir: Path) -> Path`

- [ ] **Step 1: Write the failing tests**

Create `packages/python/tests/test_media.py`:

```python
import hashlib
from pathlib import Path

import pytest

from editscript.errors import EditError
from editscript.media import AssetRecord, asset_search_paths, hash_file, resolve_media


def test_hash_file_is_sha256_prefix(tmp_path: Path) -> None:
    path = tmp_path / "a.bin"
    path.write_bytes(b"hello")
    expected = "sha256:" + hashlib.sha256(b"hello").hexdigest()
    assert hash_file(path) == expected
    assert len(hash_file(path)) == 7 + 64


def test_asset_search_paths_outside_project(tmp_path: Path) -> None:
    project = tmp_path / "proj"
    project.mkdir()
    media = tmp_path / "talk.mp4"
    media.write_bytes(b"x")
    paths = asset_search_paths(project, media)
    assert paths[0] == "talk.mp4"
    assert paths[1] == str(media.resolve())


def test_asset_search_paths_inside_project(tmp_path: Path) -> None:
    project = tmp_path / "proj"
    project.mkdir()
    media = project / "talk.mp4"
    media.write_bytes(b"x")
    paths = asset_search_paths(project, media)
    assert paths[0] == "talk.mp4"
    assert paths[1] == str(media.resolve())


def test_resolve_media_legacy_path(tmp_path: Path) -> None:
    media = tmp_path / "talk.mp4"
    media.write_bytes(b"x")
    assert resolve_media(str(media), {}, tmp_path / "proj") == media


def test_resolve_media_sha256_via_project_filename(tmp_path: Path) -> None:
    project = tmp_path / "proj"
    project.mkdir()
    placed = project / "talk.mp4"
    placed.write_bytes(b"x")
    media_id = "sha256:" + ("ab" * 32)
    assets = {
        media_id: AssetRecord(
            filename="talk.mp4",
            paths=["talk.mp4", "/missing/original.mp4"],
        )
    }
    assert resolve_media(media_id, assets, project) == placed


def test_resolve_media_missing_is_not_ready(tmp_path: Path) -> None:
    media_id = "sha256:" + ("cd" * 32)
    assets = {media_id: AssetRecord(filename="talk.mp4", paths=["talk.mp4"])}
    with pytest.raises(EditError) as exc_info:
        resolve_media(media_id, assets, tmp_path / "proj")
    assert exc_info.value.code == "NOT_READY"
    assert "talk.mp4" in exc_info.value.message
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd packages/python && python3.11 -m pytest tests/test_media.py -v`

Expected: FAIL with `ModuleNotFoundError: No module named 'editscript.media'`

- [ ] **Step 3: Write minimal implementation**

Create `packages/python/src/editscript/media.py`:

```python
"""Content-addressed media ids and path resolution."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path

from editscript.errors import EditError

SHA256_PREFIX = "sha256:"
_CHUNK = 1024 * 1024


@dataclass(frozen=True)
class AssetRecord:
    filename: str
    paths: list[str]


def hash_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while True:
            chunk = handle.read(_CHUNK)
            if not chunk:
                break
            digest.update(chunk)
    return SHA256_PREFIX + digest.hexdigest()


def asset_search_paths(project_dir: Path, media: Path) -> list[str]:
    resolved = media.expanduser().resolve()
    project_root = project_dir.expanduser().resolve()
    try:
        first = str(resolved.relative_to(project_root))
    except ValueError:
        first = media.name
    second = str(resolved)
    if first == second:
        return [first]
    return [first, second]


def resolve_media(media_id: str, assets: dict[str, AssetRecord], project_dir: Path) -> Path:
    if not media_id:
        raise EditError("NOT_READY", "no media on project — run oe ingest first")
    direct = Path(media_id)
    if direct.is_file():
        return direct
    nested = project_dir / media_id
    if nested.is_file():
        return nested
    if media_id.startswith(SHA256_PREFIX) and media_id in assets:
        record = assets[media_id]
        for entry in record.paths:
            candidate = Path(entry)
            if not candidate.is_absolute():
                candidate = project_dir / entry
            if candidate.is_file():
                return candidate
        raise EditError(
            "NOT_READY",
            f"media not found; place {record.filename} in the project directory or restore the ingest path",
        )
    raise EditError("NOT_READY", "no media on project — run oe ingest first")
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd packages/python && python3.11 -m pytest tests/test_media.py -v`

Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add packages/python/src/editscript/media.py packages/python/tests/test_media.py
git commit -m "$(cat <<'EOF'
Add content-addressed media ids and path resolve.

EOF
)"
```

---

### Task 2: Project baseline, assets, sorted JSON, resolve_baseline

**Files:**
- Modify: `packages/python/src/editscript/project.py`
- Test: `packages/python/tests/test_cli.py` (add tests; keep `_sample_project`)

**Interfaces:**
- Consumes: `AssetRecord` from Task 1; existing `_timeline_to_json` / `_timeline_from_json`
- Produces:
  - `BASELINE_NAME = "baseline.json"`
  - `ASSETS_NAME = "assets.json"`
  - `Project.baseline: Timeline | None = None`
  - `Project.assets: dict[str, AssetRecord] = field(default_factory=dict)`
  - `resolve_baseline(project: Project, *, persist: bool) -> Timeline`
  - `_write_json(..., sort_keys=True)`
  - Load/save `baseline.json` when `baseline is not None`; load/save `assets.json` when `assets` is non-empty. Do not delete those files if the in-memory project omitted them.

- [ ] **Step 1: Write the failing tests**

Add to `packages/python/tests/test_cli.py`:

```python
from editscript.media import AssetRecord
from editscript.project import resolve_baseline


def test_write_json_sorts_object_keys(tmp_path: Path) -> None:
    project_dir = tmp_path / "proj"
    save_project(_sample_project(project_dir))
    raw = json.loads((project_dir / "timeline.json").read_text(encoding="utf-8"))
    clip = raw["tracks"][0]["clips"][0]
    assert list(clip.keys()) == sorted(clip.keys())
    assert list(clip.keys())[0] == "duration"


def test_save_roundtrip_baseline_and_assets(tmp_path: Path) -> None:
    project_dir = tmp_path / "proj"
    project = _sample_project(project_dir)
    media_id = "sha256:" + ("ab" * 32)
    project.baseline = project.timeline
    project.assets = {
        media_id: AssetRecord(filename="talk.mp4", paths=["talk.mp4", "/abs/talk.mp4"])
    }
    save_project(project)
    loaded = load_project(project_dir)
    assert loaded.baseline is not None
    assert loaded.baseline.tracks[0].clips[0].id == "a"
    assert loaded.assets[media_id].filename == "talk.mp4"
    assert loaded.assets[media_id].paths[0] == "talk.mp4"


def test_save_without_baseline_does_not_delete_file(tmp_path: Path) -> None:
    project_dir = tmp_path / "proj"
    project = _sample_project(project_dir)
    project.baseline = project.timeline
    save_project(project)
    stripped = _sample_project(project_dir)
    save_project(stripped)
    assert (project_dir / "baseline.json").is_file()


def test_resolve_baseline_persists_when_journal_empty(tmp_path: Path) -> None:
    project_dir = tmp_path / "proj"
    project = _sample_project(project_dir)
    save_project(project)
    loaded = load_project(project_dir)
    assert loaded.baseline is None
    timeline = resolve_baseline(loaded, persist=True)
    assert timeline.tracks[0].clips[0].id == "a"
    assert (project_dir / "baseline.json").is_file()


def test_resolve_baseline_dry_does_not_write(tmp_path: Path) -> None:
    project_dir = tmp_path / "proj"
    save_project(_sample_project(project_dir))
    loaded = load_project(project_dir)
    resolve_baseline(loaded, persist=False)
    assert not (project_dir / "baseline.json").exists()


def test_resolve_baseline_missing_with_journal_is_not_ready(tmp_path: Path) -> None:
    project_dir = tmp_path / "proj"
    project = _sample_project(project_dir)
    project.journal = [[{"op": "delete"}]]
    save_project(project)
    loaded = load_project(project_dir)
    with pytest.raises(EditError) as exc_info:
        resolve_baseline(loaded, persist=True)
    assert exc_info.value.code == "NOT_READY"
    assert "re-ingest" in exc_info.value.message
```

Add `from editscript.errors import EditError` to the imports in `test_cli.py` if missing.

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd packages/python && python3.11 -m pytest tests/test_cli.py::test_write_json_sorts_object_keys tests/test_cli.py::test_save_roundtrip_baseline_and_assets tests/test_cli.py::test_save_without_baseline_does_not_delete_file tests/test_cli.py::test_resolve_baseline_persists_when_journal_empty tests/test_cli.py::test_resolve_baseline_dry_does_not_write tests/test_cli.py::test_resolve_baseline_missing_with_journal_is_not_ready -v`

Expected: FAIL (`resolve_baseline` not defined, and/or clip keys not sorted)

- [ ] **Step 3: Write minimal implementation**

In `packages/python/src/editscript/project.py`:

1. Import `field` from dataclasses and `AssetRecord` from `editscript.media`.
2. Add constants `BASELINE_NAME = "baseline.json"` and `ASSETS_NAME = "assets.json"`.
3. Add to `Project` (with defaults so existing constructors keep working):

```python
baseline: Timeline | None = None
assets: dict[str, AssetRecord] = field(default_factory=dict)
```

4. Change `_write_json`:

```python
def _write_json(path: Path, data: object) -> None:
    path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
```

5. In `load_project`, after loading timeline, if `(path / BASELINE_NAME).exists()`, set `project.baseline = _timeline_from_json(_read_json(path / BASELINE_NAME))`. If `(path / ASSETS_NAME).exists()`, set `project.assets = _assets_from_json(_read_json(path / ASSETS_NAME))`.

6. In `save_project`, after writing timeline: if `project.baseline is not None`, write `BASELINE_NAME`. If `project.assets`, write `ASSETS_NAME` via `_assets_to_json`. Do not delete `baseline.json` / `assets.json` when those fields are empty.

7. Add:

```python
def resolve_baseline(project: Project, *, persist: bool) -> Timeline:
    if project.baseline is not None:
        return project.baseline
    if project.journal:
        raise EditError("NOT_READY", "missing baseline.json — re-ingest")
    if persist:
        project.baseline = project.timeline
        project.path.mkdir(parents=True, exist_ok=True)
        _write_json(project.path / BASELINE_NAME, _timeline_to_json(project.baseline))
    return project.timeline


def _assets_to_json(assets: dict[str, AssetRecord]) -> dict[str, object]:
    packed: dict[str, object] = {}
    for media_id, record in assets.items():
        packed[media_id] = {"filename": record.filename, "paths": list(record.paths)}
    return {"assets": packed}


def _assets_from_json(data: object) -> dict[str, AssetRecord]:
    obj = _require_dict(data, "assets file")
    raw = _require_dict(obj.get("assets", {}), "assets")
    result: dict[str, AssetRecord] = {}
    for media_id, item in raw.items():
        entry = _require_dict(item, "asset")
        paths_raw = _require_list(entry.get("paths", []), "asset paths")
        paths = [_require_str(path, "asset path") for path in paths_raw]
        result[str(media_id)] = AssetRecord(
            filename=_require_str(entry.get("filename"), "asset filename"),
            paths=paths,
        )
    return result
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd packages/python && python3.11 -m pytest tests/test_cli.py tests/test_ingest.py tests/test_captions.py -v`

Expected: PASS (existing Project() calls still work via defaults)

- [ ] **Step 5: Commit**

```bash
git add packages/python/src/editscript/project.py packages/python/tests/test_cli.py
git commit -m "$(cat <<'EOF'
Persist ingest baseline and assets on the disk project.

EOF
)"
```

---

### Task 3: Ingest writes hash, baseline, gitignore, gitattributes

**Files:**
- Create: `packages/python/src/editscript/project.gitignore`
- Create: `packages/python/src/editscript/project.gitattributes`
- Modify: `packages/python/src/editscript/ingest.py`
- Modify: `packages/python/pyproject.toml`
- Test: `packages/python/tests/test_ingest.py`

**Interfaces:**
- Consumes: `hash_file`, `asset_search_paths`, `AssetRecord` (Task 1); `Project.baseline` / `Project.assets` (Task 2)
- Produces: ingest sets `clip.media_id` to `hash_file(media)`, `project.assets[media_id]`, `project.baseline = project.timeline`; writes `.gitignore` and `.gitattributes` only when missing

- [ ] **Step 1: Write the failing tests**

Add to `packages/python/tests/test_ingest.py`:

```python
from editscript.media import SHA256_PREFIX, hash_file


def test_ingest_writes_baseline_assets_and_hash(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    media = tmp_path / "talk.mp4"
    media.write_bytes(b"not a real movie")
    project_dir = tmp_path / "proj"
    _patch_probe(monkeypatch, whisper=None)
    ingest(project_dir, media, Path("tests/fixtures/words.json"))
    loaded = load_project(project_dir)
    media_id = loaded.timeline.tracks[0].clips[0].media_id
    assert media_id == hash_file(media)
    assert media_id.startswith(SHA256_PREFIX)
    assert loaded.baseline is not None
    assert loaded.baseline.tracks[0].clips[0].id == "clip-0"
    assert loaded.assets[media_id].filename == "talk.mp4"
    assert loaded.assets[media_id].paths[0] == "talk.mp4"
    baseline_raw = json.loads((project_dir / "baseline.json").read_text(encoding="utf-8"))
    timeline_raw = json.loads((project_dir / "timeline.json").read_text(encoding="utf-8"))
    assert baseline_raw == timeline_raw


def test_ingest_writes_gitignore_and_gitattributes_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    media = tmp_path / "talk.mp4"
    media.write_bytes(b"not a real movie")
    project_dir = tmp_path / "proj"
    _patch_probe(monkeypatch, whisper=None)
    ingest(project_dir, media, Path("tests/fixtures/words.json"))
    from editscript.ingest import GITATTRIBUTES_TEMPLATE, GITIGNORE_TEMPLATE

    gitignore = (project_dir / ".gitignore").read_text(encoding="utf-8")
    gitattributes = (project_dir / ".gitattributes").read_text(encoding="utf-8")
    assert gitignore == GITIGNORE_TEMPLATE
    assert gitattributes == GITATTRIBUTES_TEMPLATE
    (project_dir / ".gitignore").write_text("custom\n", encoding="utf-8")
    ingest(project_dir, media, Path("tests/fixtures/words.json"))
    assert (project_dir / ".gitignore").read_text(encoding="utf-8") == "custom\n"
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd packages/python && python3.11 -m pytest tests/test_ingest.py::test_ingest_writes_baseline_assets_and_hash tests/test_ingest.py::test_ingest_writes_gitignore_and_gitattributes_once -v`

Expected: FAIL (`media_id` is still an absolute path; no `baseline.json`)

- [ ] **Step 3: Write templates and ingest**

Create `packages/python/src/editscript/project.gitignore` with **exact** bytes (trailing newline):

```
*.mp4
*.mov
*.mkv
*.webm
*.wav
*.aac
*.m4a
reviews/
.whisper/
captions.srt
journal.jsonl
```

Create `packages/python/src/editscript/project.gitattributes` with **exact** bytes (trailing newline):

```
timeline.json merge=binary
```

In `packages/python/pyproject.toml` add:

```
[tool.hatch.build.targets.wheel.force-include]
"src/editscript/project.gitignore" = "editscript/project.gitignore"
"src/editscript/project.gitattributes" = "editscript/project.gitattributes"
```

In `packages/python/src/editscript/ingest.py`:

- Import `AssetRecord`, `asset_search_paths`, `hash_file`.
- Define:

```python
_TEMPLATE_DIR = Path(__file__).resolve().parent
GITIGNORE_TEMPLATE = (_TEMPLATE_DIR / "project.gitignore").read_text(encoding="utf-8")
GITATTRIBUTES_TEMPLATE = (_TEMPLATE_DIR / "project.gitattributes").read_text(encoding="utf-8")
```

- After probing media, `media_id = hash_file(media_path)` and set `clip.media_id=media_id`.
- After building `project.timeline`, set `project.baseline = project.timeline` and `project.assets = {media_id: AssetRecord(filename=media_path.name, paths=asset_search_paths(project_dir, media_path))}`.
- Before `save_project(project)`:

```python
def _write_template_if_missing(path: Path, text: str) -> None:
    if path.exists():
        return
    path.write_text(text, encoding="utf-8")
```

Call `_write_template_if_missing(project_dir / ".gitignore", GITIGNORE_TEMPLATE)` and the same for `.gitattributes`. `project_dir.mkdir` happens in `save_project`; call the template writes **after** `save_project` so the directory exists, or mkdir first.

Tests should import `GITIGNORE_TEMPLATE` / `GITATTRIBUTES_TEMPLATE` from `editscript.ingest`.

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd packages/python && python3.11 -m pytest tests/test_ingest.py -v`

Expected: PASS. `test_cli_ingest_and_peek` still peeks because ingest records the absolute path in `assets.paths`.

- [ ] **Step 5: Commit**

```bash
git add packages/python/src/editscript/ingest.py packages/python/src/editscript/project.gitignore packages/python/src/editscript/project.gitattributes packages/python/pyproject.toml packages/python/tests/test_ingest.py
git commit -m "$(cat <<'EOF'
Hash ingest media and snapshot the uncut baseline.

EOF
)"
```

---

### Task 4: Replay apply from baseline

**Files:**
- Modify: `packages/python/src/editscript/cli.py` (`_cmd_apply`)
- Test: `packages/python/tests/test_cli.py`

**Interfaces:**
- Consumes: `resolve_baseline(project, persist=not dry_run)` (Task 2); `lower(script, baseline, index)`
- Produces: apply writes `project.journal = [printable]` (one line); `--dry-run` writes nothing including no `baseline.json`

- [ ] **Step 1: Write the failing tests**

Add to `packages/python/tests/test_cli.py`:

```python
def test_apply_replays_from_baseline_not_lockfile(tmp_path: Path, capsys: object) -> None:
    project_dir = tmp_path / "proj"
    save_project(_sample_project(project_dir))
    first = tmp_path / "a.oe"
    first.write_text("/cut [0s..1s]\n", encoding="utf-8")
    second = tmp_path / "b.oe"
    second.write_text("/cut [2s..4s]\n", encoding="utf-8")
    assert main(["apply", str(first), "--project", str(project_dir)]) == 0
    capsys.readouterr()
    assert main(["apply", str(second), "--project", str(project_dir)]) == 0
    capsys.readouterr()
    loaded = load_project(project_dir)
    clips = loaded.timeline.tracks[0].clips
    assert len(clips) == 1
    assert clips[0].source_in.seconds == Fraction(2, 1)
    assert clips[0].source_out.seconds == Fraction(4, 1)
    journal_text = (project_dir / "journal.jsonl").read_text(encoding="utf-8").strip().splitlines()
    assert len(journal_text) == 1
    assert (project_dir / "script.oe").read_text(encoding="utf-8").strip() == "/cut [2s..4s]"


def test_apply_same_file_twice_is_idempotent(tmp_path: Path, capsys: object) -> None:
    project_dir = tmp_path / "proj"
    save_project(_sample_project(project_dir))
    src = tmp_path / "edit.oe"
    src.write_text("/cut [1s..3s]\n", encoding="utf-8")
    assert main(["apply", str(src), "--project", str(project_dir)]) == 0
    capsys.readouterr()
    first = (project_dir / "timeline.json").read_text(encoding="utf-8")
    assert main(["apply", str(src), "--project", str(project_dir)]) == 0
    capsys.readouterr()
    assert (project_dir / "timeline.json").read_text(encoding="utf-8") == first
    loaded = load_project(project_dir)
    assert loaded.timeline.sequence_duration().seconds == Fraction(2, 1)


def test_apply_dry_run_does_not_write_baseline(tmp_path: Path, capsys: object) -> None:
    project_dir = tmp_path / "proj"
    save_project(_sample_project(project_dir))
    src = tmp_path / "edit.oe"
    src.write_text("/cut [1s..3s]\n", encoding="utf-8")
    before_timeline = (project_dir / "timeline.json").read_text(encoding="utf-8")
    assert main(["apply", str(src), "--project", str(project_dir), "--dry-run"]) == 0
    capsys.readouterr()
    assert not (project_dir / "baseline.json").exists()
    assert (project_dir / "timeline.json").read_text(encoding="utf-8") == before_timeline
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd packages/python && python3.11 -m pytest tests/test_cli.py::test_apply_replays_from_baseline_not_lockfile tests/test_cli.py::test_apply_same_file_twice_is_idempotent tests/test_cli.py::test_apply_dry_run_does_not_write_baseline -v`

Expected: FAIL — second apply of `/cut [2s..4s]` currently lowers against the already-cut lockfile, so the keep window misses; and/or journal has two lines; dry-run migrate may write `baseline.json` if apply already calls `persist=True`.

- [ ] **Step 3: Write minimal implementation**

Replace `_cmd_apply` in `packages/python/src/editscript/cli.py`:

```python
from editscript.project import journal_to_jsonable, load_project, resolve_baseline, save_project


def _cmd_apply(path: Path, project_dir: Path, dry_run: bool) -> int:
    project = load_project(project_dir)
    baseline = resolve_baseline(project, persist=not dry_run)
    script = parse_oe(_read_text(path), fps=baseline.fps)
    timeline, journal = lower(script, baseline, project.index)
    printable = journal_to_jsonable(journal)
    print(json.dumps(printable, indent=2))
    if dry_run:
        return 0
    if any(step.get("op") == "caption" for step in journal):
        write_srt(cues_from_index(project.index, timeline), project_dir / "captions.srt")
    project.timeline = timeline
    project.journal = [printable]
    project.script = format_oe(script)
    save_project(project)
    return 0
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd packages/python && python3.11 -m pytest tests/test_cli.py tests/test_captions.py -v`

Expected: PASS. `test_apply_writes_timeline_and_journal` still holds (first apply migrates baseline then cuts).

- [ ] **Step 5: Commit**

```bash
git add packages/python/src/editscript/cli.py packages/python/tests/test_cli.py
git commit -m "$(cat <<'EOF'
Replay apply from the ingest baseline.

EOF
)"
```

---

### Task 5: Peek `--out` and shared media resolve

**Files:**
- Modify: `packages/python/src/editscript/cli.py` (`peek` subparser and `_cmd_peek`)
- Modify: `packages/python/src/editscript/peek.py` (`_clip_media`)
- Modify: `packages/python/src/editscript/render.py` (`_media_path`)
- Test: `packages/python/tests/test_cli.py`, `packages/python/tests/test_ingest.py`, `packages/python/tests/test_captions.py` (existing render tests should keep passing)

**Interfaces:**
- Consumes: `resolve_media` (Task 1); `Project.assets`
- Produces: `oe peek SELECTOR --project DIR [--out DIR]`; default out is `PROJECT/reviews`

- [ ] **Step 1: Write the failing tests**

Add to `packages/python/tests/test_cli.py`:

```python
def test_peek_out_writes_elsewhere(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: object
) -> None:
    project_dir = tmp_path / "proj"
    media = tmp_path / "talk.mp4"
    media.write_bytes(b"not a real movie")
    save_project(_project_with_media(project_dir, media))
    dest = tmp_path / "other"

    def fake_which(name: str) -> str | None:
        return "/usr/bin/ffmpeg" if name == "ffmpeg" else None

    def fake_run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[bytes]:
        jpeg = Path(cmd[-1])
        jpeg.parent.mkdir(parents=True, exist_ok=True)
        jpeg.write_bytes(b"jpeg")
        return subprocess.CompletedProcess(cmd, 0, stdout=b"", stderr=b"")

    monkeypatch.setattr(shutil, "which", fake_which)
    monkeypatch.setattr(subprocess, "run", fake_run)
    code = main(["peek", "[0s..2s]", "--project", str(project_dir), "--out", str(dest)])
    assert code == 0
    capsys.readouterr()
    assert (dest / "peek-01.jpg").is_file()
    assert not (project_dir / "reviews" / "peek-01.jpg").exists()
```

Add to `packages/python/tests/test_ingest.py`:

```python
from dataclasses import replace

from editscript.ast import EntitySelector
from editscript.media import AssetRecord
from editscript.peek import peek
from editscript.timeline import Timeline, Track


def test_peek_resolves_sha256_when_abs_path_gone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project_dir = tmp_path / "proj"
    project_dir.mkdir()
    placed = project_dir / "talk.mp4"
    placed.write_bytes(b"not a real movie")
    media_id = "sha256:" + ("ee" * 32)
    project = _sample_project(project_dir, placed)
    clip = project.timeline.tracks[0].clips[0]
    track = project.timeline.tracks[0]
    project.timeline = Timeline(
        project.timeline.fps,
        [Track(track.id, track.kind, [replace(clip, media_id=media_id)])],
    )
    project.assets = {
        media_id: AssetRecord(filename="talk.mp4", paths=["talk.mp4", "/no/such/talk.mp4"])
    }
    save_project(project)
    loaded = load_project(project_dir)

    def fake_which(name: str) -> str | None:
        return "/usr/bin/ffmpeg" if name == "ffmpeg" else None

    def fake_run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[bytes]:
        dest = Path(cmd[-1])
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(b"jpeg")
        return subprocess.CompletedProcess(cmd, 0, stdout=b"", stderr=b"")

    monkeypatch.setattr(shutil, "which", fake_which)
    monkeypatch.setattr(subprocess, "run", fake_run)
    paths = peek(loaded, EntitySelector(id="intro"), project_dir / "reviews", count=1)
    assert paths[0].is_file()
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd packages/python && python3.11 -m pytest tests/test_cli.py::test_peek_out_writes_elsewhere tests/test_ingest.py::test_peek_resolves_sha256_when_abs_path_gone -v`

Expected: FAIL (`unrecognized arguments: --out` and/or `_clip_media` does not consult `assets`)

- [ ] **Step 3: Write minimal implementation**

In `cli.py`:

```python
peek_cmd.add_argument("--out", type=Path, default=None)
```

```python
    if command == "peek":
        return _cmd_peek(args.selector, args.project, args.out)
```

Do not add the `diff` branch in this task.

```python
def _cmd_peek(selector_text: str, project_dir: Path, out: Path | None) -> int:
    project = load_project(project_dir)
    selector = _selector_from_cli(selector_text, project.timeline.fps)
    dest = out if out is not None else project_dir / "reviews"
    peek(project, selector, dest)
    return 0
```

In `peek.py` replace `_clip_media`:

```python
from editscript.media import resolve_media


def _clip_media(project: Project, clip: Clip) -> Path:
    return resolve_media(clip.media_id, project.assets, project.path)
```

In `render.py`: `render` already calls `load_project`. Add `from editscript.media import resolve_media`. Change `_unique_inputs` to take `Project`:

```python
def render(project_dir: Path, out: Path) -> dict[str, object] | None:
    if shutil.which("ffmpeg") is None:
        raise EditError("NOT_READY", "ffmpeg is not on PATH")
    project = load_project(project_dir)
    clips = _ordered_clips(project.timeline)
    if not clips:
        raise EditError("NOT_READY", "no clips on timeline")
    out.parent.mkdir(parents=True, exist_ok=True)
    srt = project_dir / "captions.srt"
    inputs = _unique_inputs(project, clips)
    input_indices = [_input_index(inputs, resolve_media(clip.media_id, project.assets, project.path)) for clip in clips]
```

Keep the rest of `render` as it is. Replace `_unique_inputs` and delete `_media_path`:

```python
def _unique_inputs(project: Project, clips: list[Clip]) -> list[Path]:
    ordered: list[Path] = []
    seen: set[Path] = set()
    for clip in clips:
        path = resolve_media(clip.media_id, project.assets, project.path).resolve()
        if path not in seen:
            seen.add(path)
            ordered.append(path)
    return ordered
```

Import `Project` from `editscript.project` in `render.py` (already imports `load_project` from there).

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd packages/python && python3.11 -m pytest tests/test_cli.py tests/test_ingest.py tests/test_captions.py -v`

Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add packages/python/src/editscript/cli.py packages/python/src/editscript/peek.py packages/python/src/editscript/render.py packages/python/tests/test_cli.py packages/python/tests/test_ingest.py
git commit -m "$(cat <<'EOF'
Resolve hashed media on peek/render and add peek --out.

EOF
)"
```

---

### Task 6: `oe diff`

**Files:**
- Create: `packages/python/src/editscript/diff.py`
- Modify: `packages/python/src/editscript/cli.py`
- Test: `packages/python/tests/test_diff.py`

**Interfaces:**
- Consumes: `resolve_baseline(..., persist=False)`; `lower`; `time_to_json`; `parse_oe`
- Produces:
  - `diff_scripts(project: Project, ours: Script, theirs: Script | None) -> dict[str, object]`
  - CLI: `oe diff FILE.oe --project DIR` and `oe diff OURS.oe THEIRS.oe --project DIR`
  - JSON keys always: `ok`, `baseline`, `program`, `ours`, `theirs`, `changes`
  - Kinds: `keep`/`drop` (one file) or `only_ours`/`only_theirs` (two files)
  - Writes nothing

- [ ] **Step 1: Write the failing tests**

Create `packages/python/tests/test_diff.py`:

```python
import json
from fractions import Fraction
from pathlib import Path

from editscript.cli import main
from editscript.index import Index, Word
from editscript.project import Project, save_project
from editscript.time import RationalTime
from editscript.timeline import Clip, Timeline, Track


def _sec(n: int | Fraction) -> RationalTime:
    if isinstance(n, Fraction):
        return RationalTime.from_seconds(n)
    return RationalTime.from_seconds(Fraction(n, 1))


def _project(path: Path, duration: int = 10) -> Project:
    words = [Word("hello", _sec(0), _sec(1), "c0")]
    index = Index(words=words, markers={}, clips={"talk": "clip-0"}, characters={"nikhil": "c0"})
    clip = Clip(
        "clip-0",
        "V1",
        _sec(0),
        _sec(duration),
        _sec(0),
        _sec(duration),
        media_id="talk",
    )
    timeline = Timeline(Fraction(30, 1), [Track("V1", "video", [clip])])
    project = Project(path=path, timeline=timeline, index=index, journal=[], script="")
    project.baseline = timeline
    return project


def test_diff_one_file_keep_and_drop(tmp_path: Path, capsys: object) -> None:
    project_dir = tmp_path / "proj"
    save_project(_project(project_dir, duration=10))
    src = tmp_path / "edit.oe"
    src.write_text("/cut [1s..3s] [7s..9s]\n", encoding="utf-8")
    before = (project_dir / "timeline.json").read_text(encoding="utf-8")
    code = main(["diff", str(src), "--project", str(project_dir)])
    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is True
    assert payload["ours"] is None
    assert payload["theirs"] is None
    assert payload["program"] is not None
    clips = payload["program"]["clips"]
    assert clips[0]["source_in"] == {"s": 1}
    assert clips[0]["source_out"] == {"s": 3}
    assert clips[1]["source_in"] == {"s": 7}
    assert clips[1]["source_out"] == {"s": 9}
    kinds = [(row["kind"], row["source_in"], row["source_out"]) for row in payload["changes"]]
    assert ("drop", {"s": 0}, {"s": 1}) in kinds
    assert ("keep", {"s": 1}, {"s": 3}) in kinds
    assert ("drop", {"s": 3}, {"s": 7}) in kinds
    assert (project_dir / "timeline.json").read_text(encoding="utf-8") == before
    assert (project_dir / "script.oe").read_text(encoding="utf-8") == ""


def test_diff_two_files_only_theirs_tail(tmp_path: Path, capsys: object) -> None:
    project_dir = tmp_path / "proj"
    save_project(_project(project_dir, duration=10))
    ours = tmp_path / "ours.oe"
    theirs = tmp_path / "theirs.oe"
    ours.write_text("/cut [1s..3s] [7s..9s]\n", encoding="utf-8")
    theirs.write_text("/cut [1s..4s] [7s..9s]\n", encoding="utf-8")
    before = (project_dir / "timeline.json").read_text(encoding="utf-8")
    code = main(["diff", str(ours), str(theirs), "--project", str(project_dir)])
    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["program"] is None
    assert payload["changes"] == [
        {"kind": "only_theirs", "source_in": {"s": 3}, "source_out": {"s": 4}}
    ]
    assert (project_dir / "timeline.json").read_text(encoding="utf-8") == before


def test_diff_unsupported_op_fails(tmp_path: Path, capsys: object) -> None:
    project_dir = tmp_path / "proj"
    save_project(_project(project_dir))
    src = tmp_path / "edit.oe"
    src.write_text("/speed [0s..1s]\n", encoding="utf-8")
    code = main(["diff", str(src), "--project", str(project_dir)])
    assert code == 1
    payload = json.loads(capsys.readouterr().err)
    assert payload["code"] == "UNSUPPORTED_OP"


def test_diff_unnamed_speaker_fails(tmp_path: Path, capsys: object) -> None:
    project_dir = tmp_path / "proj"
    save_project(_project(project_dir))
    src = tmp_path / "edit.oe"
    src.write_text("/remove @nobody\n", encoding="utf-8")
    code = main(["diff", str(src), "--project", str(project_dir)])
    assert code == 1
    payload = json.loads(capsys.readouterr().err)
    assert payload["code"] == "UNNAMED_SPEAKER"
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd packages/python && python3.11 -m pytest tests/test_diff.py -v`

Expected: FAIL (`invalid choice: 'diff'`)

- [ ] **Step 3: Write `diff.py` and CLI**

Create `packages/python/src/editscript/diff.py`:

```python
"""Compare programs by lowering them from the ingest baseline."""

from __future__ import annotations

from fractions import Fraction

from editscript.ast import Script
from editscript.lower import lower
from editscript.project import Project, resolve_baseline, time_to_json
from editscript.time import RationalTime
from editscript.timeline import Clip, Timeline


def diff_scripts(project: Project, ours: Script, theirs: Script | None) -> dict[str, object]:
    baseline = resolve_baseline(project, persist=False)
    ours_timeline, _journal = lower(ours, baseline, project.index)
    if theirs is None:
        return {
            "ok": True,
            "baseline": _summary(baseline),
            "program": _summary(ours_timeline),
            "ours": None,
            "theirs": None,
            "changes": _sweep(_intervals(baseline), _intervals(ours_timeline), two_file=False),
        }
    theirs_timeline, _ignored = lower(theirs, baseline, project.index)
    return {
        "ok": True,
        "baseline": _summary(baseline),
        "program": None,
        "ours": _summary(ours_timeline),
        "theirs": _summary(theirs_timeline),
        "changes": _sweep(_intervals(ours_timeline), _intervals(theirs_timeline), two_file=True),
    }


def _summary(timeline: Timeline) -> dict[str, object]:
    clips: list[dict[str, object]] = []
    for clip in _video_clips(timeline):
        clips.append(
            {
                "id": clip.id,
                "source_in": time_to_json(clip.source_in),
                "source_out": time_to_json(clip.source_out),
            }
        )
    return {"duration": time_to_json(timeline.sequence_duration()), "clips": clips}


def _video_clips(timeline: Timeline) -> list[Clip]:
    clips: list[Clip] = []
    for track in timeline.tracks:
        if track.kind != "video":
            continue
        clips.extend(track.clips)
    clips.sort(key=lambda clip: clip.start.seconds)
    return clips


def _intervals(timeline: Timeline) -> list[tuple[Fraction, Fraction]]:
    raw = [(clip.source_in.seconds, clip.source_out.seconds) for clip in _video_clips(timeline)]
    if not raw:
        return []
    ordered = sorted(raw, key=lambda item: (item[0], item[1]))
    merged: list[tuple[Fraction, Fraction]] = [ordered[0]]
    for start, end in ordered[1:]:
        prev_start, prev_end = merged[-1]
        if start <= prev_end:
            merged[-1] = (prev_start, prev_end if prev_end > end else end)
        else:
            merged.append((start, end))
    return merged


def _covers(intervals: list[tuple[Fraction, Fraction]], start: Fraction, end: Fraction) -> bool:
    mid = (start + end) / 2
    for lo, hi in intervals:
        if lo <= mid < hi:
            return True
    return False


def _sweep(
    left: list[tuple[Fraction, Fraction]],
    right: list[tuple[Fraction, Fraction]],
    *,
    two_file: bool,
) -> list[dict[str, object]]:
    points: set[Fraction] = set()
    for start, end in left + right:
        points.add(start)
        points.add(end)
    ordered = sorted(points)
    rows: list[dict[str, object]] = []
    for index in range(len(ordered) - 1):
        start = ordered[index]
        end = ordered[index + 1]
        if end <= start:
            continue
        in_left = _covers(left, start, end)
        in_right = _covers(right, start, end)
        kind: str | None
        if two_file:
            if in_left and not in_right:
                kind = "only_ours"
            elif in_right and not in_left:
                kind = "only_theirs"
            else:
                kind = None
        else:
            if in_right:
                kind = "keep"
            elif in_left:
                kind = "drop"
            else:
                kind = None
        if kind is None:
            continue
        rows.append(
            {
                "kind": kind,
                "source_in": time_to_json(RationalTime.from_seconds(start)),
                "source_out": time_to_json(RationalTime.from_seconds(end)),
            }
        )
    return rows
```

In `cli.py`:

```python
from editscript.diff import diff_scripts
from editscript.ast import Script


diff_cmd = sub.add_parser("diff")
diff_cmd.add_argument("ours", type=Path)
diff_cmd.add_argument("theirs", nargs="?", type=Path, default=None)
diff_cmd.add_argument("--project", type=Path, required=True)
```

```python
if command == "diff":
    return _cmd_diff(args.ours, args.theirs, args.project)


def _cmd_diff(ours_path: Path, theirs_path: Path | None, project_dir: Path) -> int:
    project = load_project(project_dir)
    ours = parse_oe(_read_text(ours_path), fps=project.timeline.fps)
    theirs: Script | None
    if theirs_path is None:
        theirs = None
    else:
        theirs = parse_oe(_read_text(theirs_path), fps=project.timeline.fps)
    payload = diff_scripts(project, ours, theirs)
    print(json.dumps(payload, indent=2))
    return 0
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd packages/python && python3.11 -m pytest tests/test_diff.py tests/test_cli.py -v`

Expected: PASS. `time_to_json` emits `{"s": 1}` for integer seconds; the tests use that shape.

- [ ] **Step 5: Commit**

```bash
git add packages/python/src/editscript/diff.py packages/python/src/editscript/cli.py packages/python/tests/test_diff.py
git commit -m "$(cat <<'EOF'
Add oe diff of programs lowered from baseline.

EOF
)"
```

---

### Task 7: Skills and host docs

**Files:**
- Create: `skills/branch/SKILL.md`
- Modify: `skills/editscript/SKILL.md`, `skills/apply/SKILL.md`, `skills/ingest/SKILL.md`, `skills/peek/SKILL.md`, `skills/plan/SKILL.md`
- Modify: `AGENTS.md`, `README.md`, `examples/talking-head-tighten/README.md`

**Interfaces:**
- Consumes: CLI from Tasks 3–6
- Produces: agent loop documents replay, `oe diff`, peek `--out`, and a branch gate. No `oe branch`.

- [ ] **Step 1: Write `skills/branch/SKILL.md`**

```markdown
---
name: branch
description: Use when the user wants two or more edit hypotheses, or when two .oe files or git heads must be reconciled. Not for the linear ingest-plan-apply loop.
---

# Branch

Compare complete programs. Git stays git. Do not invent `oe branch` or `oe merge`.

Apply replays each file from `baseline.json`. The lockfile is replaced, not stacked.

## Same project, two files (default)

1. Write `DIR/a.oe` and `DIR/b.oe` as complete programs (source clocks, closed verbs).
2. `oe parse DIR/a.oe` and `oe parse DIR/b.oe`.
3. `oe diff DIR/a.oe DIR/b.oe --project DIR`. Summarize the JSON (`keep` / `drop` / `only_ours` / `only_theirs`) for the user.
4. `oe apply DIR/a.oe --project DIR`, then peek into a distinct directory, then look at the JPEGs:

```
oe peek "[0s..6s]" --project DIR --out DIR/reviews/a
```

5. `oe apply DIR/b.oe --project DIR` (A's lockfile is gone; that is intended), then `oe peek "[0s..6s]" --project DIR --out DIR/reviews/b`. Look.
6. The user picks, or you rewrite a third complete `.oe`. Apply the winner. Peek default `DIR/reviews`.

Keep `a.oe` / `b.oe` as separate paths. Apply copies the file you applied onto `DIR/script.oe`.

## Git heads

1. Merge with git. The merge surface is `*.oe`. If `timeline.json` conflicts, take neither.
2. If `script.oe` conflicts, rewrite one valid program. Do not concatenate two `/cut` lines. Prefer one `/cut` with the agreed keep islands.
3. If `index.json`, `characters.json`, `baseline.json`, or `assets.json` conflict, stop and ask. Do not invent `@` ids.
4. `oe parse`, `oe diff` if both files still exist, `oe apply` the merged program, peek, then resume `skills/editscript/SKILL.md`.

## Do not

- Call ffmpeg.
- Three-way merge `timeline.json`.
- Apply A's delta on top of B's lockfile.
- Wrap git in `oe`.
```

- [ ] **Step 2: Patch existing skills and host docs**

`skills/editscript/SKILL.md`:

- Description: add "compare alternative .oe programs, or reconcile two git heads".
- After step 3 (compile), add: if the user wants alternatives or two `.oe` / git heads exist, go to `skills/branch/SKILL.md` before applying the first idea.
- CLI table: `oe` also has `diff`. Peek: optional `--out`.
- Hard rule: never merge `timeline.json` by hand. Never treat the lockfile as source.
- Packages CLI list: add `diff`.

`skills/apply/SKILL.md`:

- After the commands, add: apply lowers the file against `baseline.json` (the ingest take), not the current lockfile. Re-applying the same file is safe. Applying a rewritten file replaces `timeline.json`; it does not stack on the previous cut. `journal.jsonl` is rewritten to this run (one line). The formatted file is copied to `DIR/script.oe` even if you applied `a.oe`.
- Do not: add "Do not three-way merge `timeline.json`."

`skills/ingest/SKILL.md` table — replace the "What it writes" rows with:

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

Replace the sentence "`media_id` on the clip is the resolved media path" with: `media_id` is `sha256:` plus the hex digest of the take. Paths live in `assets.json`. Ingest does not copy the file.

`skills/peek/SKILL.md`:

- Command block: `oe peek SELECTOR --project DIR [--out DIR]`
- After the stills sentence: default `--out` is `DIR/reviews`. Pass `--out DIR/reviews/a` when comparing programs so stills do not clobber. Stills already on disk stay when the lockfile changes; they are snapshots of whichever program was applied at peek time.

`skills/plan/SKILL.md`:

- Under Compile, add: the file is a **complete program** relative to the ingested take (source clocks). Do not emit a one-line delta that only makes sense on an already-cut lockfile. Session edits mean rewriting the `.oe` in full, then apply.

`AGENTS.md` CLI block:

```
oe parse FILE.oe
oe ingest MEDIA --project DIR [--transcript JSON]
oe peek SELECTOR --project DIR [--out DIR]
oe diff FILE.oe --project DIR
oe diff OURS.oe THEIRS.oe --project DIR
oe apply FILE.oe --project DIR [--dry-run]
oe render --project DIR -o OUT.mp4
```

Add a hard rule: `.oe` is the merge surface. `oe apply` replays from `baseline.json`. Do not merge `timeline.json` by hand.

`README.md` CLI block: same commands. After the apply sentence: `oe apply` rebuilds the lockfile from the ingest baseline. `oe diff` prints JSON comparing programs; it does not wrap git.

`examples/talking-head-tighten/README.md`: add that the gallery file is a complete program; re-applying it is safe; agents who try two keep-sets use `oe diff` and `skills/branch/SKILL.md`.

- [ ] **Step 3: Grep for porcelain and leftover path-id docs**

Run: `rg -n "oe branch|oe merge|media_id on the clip is the resolved|lower\\(script, project.timeline" skills AGENTS.md README.md examples packages/python/src/editscript/cli.py`

Expected: no `oe branch` / `oe merge`. `cli.py` apply uses `lower(script, baseline, ...)`.

- [ ] **Step 4: Run the full Python suite**

Run: `cd packages/python && python3.11 -m pytest -v`

Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add skills AGENTS.md README.md examples/talking-head-tighten/README.md
git commit -m "$(cat <<'EOF'
Document replay apply, oe diff, and the branch gate.

EOF
)"
```

---

## Spec coverage

| Spec section | Task |
|---|---|
| 2 Baseline + replay apply + journal one line + dry-run migrate | 2, 4 |
| 3 assets.json + sha256 media_id + resolve | 1, 3, 5 |
| 4 `oe diff` sweep JSON | 6 |
| 5 peek `--out` | 5 |
| 6 gitignore, gitattributes, `sort_keys` | 2, 3 |
| 7 skills | 7 |
| 8 tests listed in the spec | 1–6 |
| 10 non-goals (no git porcelain, no JS AST) | Global constraints |

## Type names (locked)

- `AssetRecord.filename: str`
- `AssetRecord.paths: list[str]`
- `hash_file(path: Path) -> str`
- `resolve_media(media_id: str, assets: dict[str, AssetRecord], project_dir: Path) -> Path`
- `resolve_baseline(project: Project, *, persist: bool) -> Timeline`
- `diff_scripts(project: Project, ours: Script, theirs: Script | None) -> dict[str, object]`
