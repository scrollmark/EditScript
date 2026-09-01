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
