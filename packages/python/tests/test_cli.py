from dataclasses import replace
import json
import shutil
import subprocess
from fractions import Fraction
from pathlib import Path

import pytest

from editscript.ast import RangeSelector, UnionSelector
from editscript.cli import main
from editscript.errors import EditError
from editscript.index import Index, Word
from editscript.media import AssetRecord
from editscript.peek import apply_peek_cli_clock
from editscript.project import Project, load_project, resolve_baseline, save_project
from editscript.time import RationalTime
from editscript.timeline import Clip, Timeline, Track


def _sec(n: int | Fraction) -> RationalTime:
    if isinstance(n, Fraction):
        return RationalTime.from_seconds(n)
    return RationalTime.from_seconds(Fraction(n, 1))


def _sample_project(path: Path) -> Project:
    words = [
        Word("hello", _sec(0), _sec(1), "c0"),
        Word("world", _sec(3), _sec(4), "c0"),
    ]
    index = Index(
        words=words,
        markers={"intro": (_sec(0), _sec(4))},
        clips={"interview": "a"},
        characters={"nikhil": "c0"},
    )
    clip = Clip(
        "a",
        "V1",
        _sec(0),
        _sec(4),
        _sec(0),
        _sec(4),
        media_id="interview",
    )
    timeline = Timeline(Fraction(30, 1), [Track("V1", "video", [clip])])
    return Project(
        path=path,
        timeline=timeline,
        index=index,
        journal=[],
        script="",
    )


def test_parse_prints_json(tmp_path: Path, capsys: object) -> None:
    src = tmp_path / "a.oe"
    src.write_text("/peek @intro\n", encoding="utf-8")
    code = main(["parse", str(src)])
    assert code == 0
    captured = capsys.readouterr()
    assert "op" in captured.out
    payload = json.loads(captured.out)
    assert payload["ops"][0]["op"] == "peek"


def test_parse_error_prints_json_stderr(tmp_path: Path, capsys: object) -> None:
    src = tmp_path / "bad.oe"
    src.write_text("/make-it-awesome @intro\n", encoding="utf-8")
    code = main(["parse", str(src)])
    assert code == 1
    captured = capsys.readouterr()
    payload = json.loads(captured.err)
    assert payload["ok"] is False
    assert payload["code"] == "UNKNOWN_VERB"


def test_apply_dry_run_prints_journal_without_writing(tmp_path: Path, capsys: object) -> None:
    project_dir = tmp_path / "proj"
    save_project(_sample_project(project_dir))
    src = tmp_path / "edit.oe"
    src.write_text("/peek @intro\n", encoding="utf-8")
    before_timeline = (project_dir / "timeline.json").read_text(encoding="utf-8")
    before_journal = (project_dir / "journal.jsonl").read_text(encoding="utf-8")

    code = main(["apply", str(src), "--project", str(project_dir), "--dry-run"])
    assert code == 0
    captured = capsys.readouterr()
    journal = json.loads(captured.out)
    assert isinstance(journal, list)
    assert journal[0]["op"] == "peek"
    json.dumps(journal)

    assert (project_dir / "timeline.json").read_text(encoding="utf-8") == before_timeline
    assert (project_dir / "journal.jsonl").read_text(encoding="utf-8") == before_journal


def test_apply_writes_timeline_and_journal(tmp_path: Path, capsys: object) -> None:
    project_dir = tmp_path / "proj"
    save_project(_sample_project(project_dir))
    src = tmp_path / "edit.oe"
    src.write_text("/cut [1s..3s]\n", encoding="utf-8")

    code = main(["apply", str(src), "--project", str(project_dir)])
    assert code == 0
    captured = capsys.readouterr()
    journal = json.loads(captured.out)
    assert any(step["op"] == "delete" for step in journal)
    json.dumps(journal)

    loaded = load_project(project_dir)
    assert loaded.timeline.sequence_duration().seconds == Fraction(2, 1)
    assert loaded.journal
    assert (project_dir / "script.oe").read_text(encoding="utf-8")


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


def test_render_not_ready(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: object
) -> None:
    monkeypatch.setattr(shutil, "which", lambda name: None)
    code = main(
        ["render", "--project", str(tmp_path / "proj"), "-o", str(tmp_path / "out.mp4")]
    )
    assert code == 1
    captured = capsys.readouterr()
    payload = json.loads(captured.err)
    assert payload["ok"] is False
    assert payload["code"] == "NOT_READY"


def test_render_cli_prints_captions_warning(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: object
) -> None:
    warning = {
        "ok": True,
        "code": "CAPTIONS_NOT_BURNED",
        "message": "ffmpeg has no subtitles filter; wrote MP4 and left captions.srt",
    }
    monkeypatch.setattr("editscript.cli.render", lambda project_dir, out: warning)
    code = main(
        ["render", "--project", str(tmp_path / "proj"), "-o", str(tmp_path / "out.mp4")]
    )
    assert code == 0
    payload = json.loads(capsys.readouterr().err)
    assert payload["ok"] is True
    assert payload["code"] == "CAPTIONS_NOT_BURNED"


def test_project_roundtrip_preserves_times(tmp_path: Path) -> None:
    project_dir = tmp_path / "proj"
    save_project(_sample_project(project_dir))
    loaded = load_project(project_dir)
    assert loaded.timeline.fps == Fraction(30, 1)
    clip = loaded.timeline.tracks[0].clips[0]
    assert clip.start.seconds == Fraction(0, 1)
    assert clip.duration.seconds == Fraction(4, 1)
    assert loaded.index.characters["nikhil"] == "c0"
    raw = json.loads((project_dir / "timeline.json").read_text(encoding="utf-8"))
    assert not _contains_float(raw)


def test_load_project_missing_directory_is_not_ready(tmp_path: Path) -> None:
    missing = tmp_path / "does-not-exist"
    with pytest.raises(EditError) as exc_info:
        load_project(missing)
    assert exc_info.value.code == "NOT_READY"
    assert not missing.exists()


def test_apply_missing_project_is_not_ready(tmp_path: Path, capsys: object) -> None:
    src = tmp_path / "edit.oe"
    src.write_text("/peek @intro\n", encoding="utf-8")
    code = main(["apply", str(src), "--project", str(tmp_path / "typo-proj")])
    assert code == 1
    payload = json.loads(capsys.readouterr().err)
    assert payload["code"] == "NOT_READY"
    assert not (tmp_path / "typo-proj").exists()


def _project_with_media(path: Path, media: Path) -> Project:
    project = _sample_project(path)
    clip = project.timeline.tracks[0].clips[0]
    track = project.timeline.tracks[0]
    timeline = Timeline(
        project.timeline.fps,
        [Track(track.id, track.kind, [replace(clip, media_id=str(media))])],
    )
    return Project(
        path=path,
        timeline=timeline,
        index=project.index,
        journal=[],
        script="",
    )


def test_apply_peek_cli_clock_sets_bare_range_to_tl() -> None:
    bare = RangeSelector(start={"s": 0}, end={"s": 6})
    rewritten = apply_peek_cli_clock(bare)
    assert isinstance(rewritten, RangeSelector)
    assert rewritten.clock == "tl"
    attached = RangeSelector(start={"s": 0}, end={"s": 1}, entity="bobby")
    assert apply_peek_cli_clock(attached).clock is None
    explicit = RangeSelector(start={"s": 0}, end={"s": 1}, clock="src")
    assert apply_peek_cli_clock(explicit).clock == "src"
    union = apply_peek_cli_clock(
        UnionSelector(
            items=[
                RangeSelector(start={"s": 0}, end={"s": 1}),
                RangeSelector(start={"s": 2}, end={"s": 3}),
            ]
        )
    )
    assert isinstance(union, UnionSelector)
    assert isinstance(union.items[0], RangeSelector)
    assert union.items[0].clock == "tl"


def test_peek_bare_range_uses_timeline_clock(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: object
) -> None:
    project_dir = tmp_path / "proj"
    media = tmp_path / "talk.mp4"
    media.write_bytes(b"not a real movie")
    save_project(_project_with_media(project_dir, media))
    src = tmp_path / "edit.oe"
    src.write_text("/cut [1s..3s]\n", encoding="utf-8")
    assert main(["apply", str(src), "--project", str(project_dir)]) == 0
    capsys.readouterr()

    def fake_which(name: str) -> str | None:
        return "/usr/bin/ffmpeg" if name == "ffmpeg" else None

    ss_times: list[str] = []

    def fake_run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[bytes]:
        if "-ss" in cmd:
            ss_times.append(cmd[cmd.index("-ss") + 1])
            dest = Path(cmd[-1])
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(b"jpeg")
        else:
            Path(cmd[-1]).write_bytes(b"mp4")
        return subprocess.CompletedProcess(cmd, 0, stdout=b"", stderr=b"")

    monkeypatch.setattr(shutil, "which", fake_which)
    monkeypatch.setattr(subprocess, "run", fake_run)

    code = main(["peek", "[0s..2s]", "--project", str(project_dir)])
    assert code == 0
    sources = [Fraction(item) for item in ss_times]
    assert sources
    for source in sources:
        assert source >= Fraction(1, 1)
        assert source <= Fraction(3, 1)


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


def test_peek_src_range_after_cut_can_miss(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: object
) -> None:
    project_dir = tmp_path / "proj"
    media = tmp_path / "talk.mp4"
    media.write_bytes(b"not a real movie")
    save_project(_project_with_media(project_dir, media))
    src = tmp_path / "edit.oe"
    src.write_text("/cut [1s..3s]\n", encoding="utf-8")
    assert main(["apply", str(src), "--project", str(project_dir)]) == 0
    capsys.readouterr()
    monkeypatch.setattr(shutil, "which", lambda name: "/usr/bin/ffmpeg" if name == "ffmpeg" else None)
    code = main(["peek", "[src: 0s..1s]", "--project", str(project_dir)])
    assert code == 1
    payload = json.loads(capsys.readouterr().err)
    assert payload["code"] == "UNRESOLVED_ENTITY"


def _contains_float(value: object) -> bool:
    if isinstance(value, float):
        return True
    if isinstance(value, dict):
        return any(_contains_float(item) for item in value.values())
    if isinstance(value, list):
        return any(_contains_float(item) for item in value)
    return False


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
