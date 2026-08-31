import json
import shutil
from fractions import Fraction
from pathlib import Path

import pytest

from editscript.cli import main
from editscript.errors import EditError
from editscript.index import Index, Word
from editscript.project import Project, load_project, save_project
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


def _contains_float(value: object) -> bool:
    if isinstance(value, float):
        return True
    if isinstance(value, dict):
        return any(_contains_float(item) for item in value.values())
    if isinstance(value, list):
        return any(_contains_float(item) for item in value)
    return False
