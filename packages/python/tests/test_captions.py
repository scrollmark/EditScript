import json
import shutil
import subprocess
from fractions import Fraction
from pathlib import Path

import pytest

from editscript.captions import cues_from_index, write_srt
from editscript.cli import main
from editscript.errors import EditError
from editscript.index import Index, Word
from editscript.lower import lower
from editscript.parse import parse_oe
from editscript.project import Project, save_project
from editscript.render import render
from editscript.time import RationalTime
from editscript.timeline import Clip, Timeline, Track


def _sec(n: int | Fraction) -> RationalTime:
    if isinstance(n, Fraction):
        return RationalTime.from_seconds(n)
    return RationalTime.from_seconds(Fraction(n, 1))


def test_cue_maps_kept_word_to_clip_timeline_start() -> None:
    words = [
        Word("hello", _sec(0), _sec(1), "c0"),
        Word("world", _sec(3), _sec(4), "c0"),
    ]
    index = Index(words=words, markers={}, clips={"interview": "a"}, characters={})
    clip = Clip(
        "a",
        "V1",
        _sec(0),
        _sec(1),
        _sec(3),
        _sec(4),
        media_id="interview",
    )
    timeline = Timeline(Fraction(30, 1), [Track("V1", "video", [clip])])

    cues = cues_from_index(index, timeline)

    assert len(cues) == 1
    start, end, text = cues[0]
    assert text == "world"
    assert start.seconds == Fraction(0, 1)
    assert end.seconds == Fraction(1, 1)
    assert start.seconds != Fraction(3, 1)
    assert type(start.seconds) is Fraction
    assert type(end.seconds) is Fraction


def test_dropped_source_words_are_omitted() -> None:
    words = [
        Word("hello", _sec(0), _sec(1), "c0"),
        Word("world", _sec(3), _sec(4), "c0"),
    ]
    index = Index(words=words, markers={}, clips={}, characters={})
    clip = Clip("a", "V1", _sec(5), _sec(1), _sec(3), _sec(4), media_id="interview")
    timeline = Timeline(Fraction(30, 1), [Track("V1", "video", [clip])])
    cues = cues_from_index(index, timeline)
    assert [text for _start, _end, text in cues] == ["world"]
    assert cues[0][0].seconds == Fraction(5, 1)


def test_partial_source_overlap_clips_the_cue() -> None:
    words = [Word("hello", _sec(0), _sec(2), "c0")]
    index = Index(words=words, markers={}, clips={}, characters={})
    clip = Clip("a", "V1", _sec(0), _sec(1), _sec(1), _sec(2), media_id="interview")
    timeline = Timeline(Fraction(30, 1), [Track("V1", "video", [clip])])
    cues = cues_from_index(index, timeline)
    assert len(cues) == 1
    start, end, text = cues[0]
    assert text == "hello"
    assert start.seconds == Fraction(0, 1)
    assert end.seconds == Fraction(1, 1)


def test_write_srt_uses_millisecond_stamps(tmp_path: Path) -> None:
    cues = [
        (_sec(0), _sec(1), "world"),
        (_sec(Fraction(3, 2)), _sec(2), "again"),
    ]
    dest = tmp_path / "captions.srt"
    write_srt(cues, dest)
    text = dest.read_text(encoding="utf-8")
    assert "1\n00:00:00,000 --> 00:00:01,000\nworld\n" in text
    assert "2\n00:00:01,500 --> 00:00:02,000\nagain\n" in text


def test_lower_caption_does_not_write_srt(tmp_path: Path) -> None:
    words = [
        Word("hello", _sec(0), _sec(1), "c0"),
        Word("world", _sec(3), _sec(4), "c0"),
    ]
    index = Index(words=words, markers={"intro": (_sec(0), _sec(4))}, clips={}, characters={})
    clip = Clip("a", "V1", _sec(0), _sec(1), _sec(3), _sec(4), media_id="interview")
    timeline = Timeline(Fraction(30, 1), [Track("V1", "video", [clip])])
    script = parse_oe("/caption @intro\n")
    out, journal = lower(script, timeline, index)
    assert [step["op"] for step in journal] == ["caption"]
    assert journal[0]["ignored"] == ["selector"]
    assert out.tracks[0].clips[0].id == "a"
    assert not (tmp_path / "captions.srt").exists()


def test_lower_caption_without_project_dir_does_not_write(tmp_path: Path) -> None:
    words = [Word("world", _sec(3), _sec(4), "c0")]
    index = Index(words=words, markers={}, clips={}, characters={})
    clip = Clip("a", "V1", _sec(0), _sec(1), _sec(3), _sec(4), media_id="interview")
    timeline = Timeline(Fraction(30, 1), [Track("V1", "video", [clip])])
    lower(parse_oe("/caption\n"), timeline, index)
    assert not (tmp_path / "captions.srt").exists()


def _sample_project(path: Path, media: Path) -> Project:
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
        _sec(1),
        _sec(3),
        _sec(4),
        media_id=str(media),
    )
    timeline = Timeline(Fraction(30, 1), [Track("V1", "video", [clip])])
    return Project(path=path, timeline=timeline, index=index, journal=[], script="")


def test_render_missing_ffmpeg_is_not_ready(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    media = tmp_path / "talk.mp4"
    media.write_bytes(b"not a real movie")
    project_dir = tmp_path / "proj"
    save_project(_sample_project(project_dir, media))
    monkeypatch.setattr(shutil, "which", lambda name: None)
    with pytest.raises(EditError) as exc_info:
        render(project_dir, tmp_path / "out.mp4")
    assert exc_info.value.code == "NOT_READY"
    assert "ffmpeg" in exc_info.value.message


def test_render_concat_and_optional_subtitles(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    media = tmp_path / "talk.mp4"
    media.write_bytes(b"not a real movie")
    project_dir = tmp_path / "proj"
    save_project(_sample_project(project_dir, media))
    write_srt([(_sec(0), _sec(1), "world")], project_dir / "captions.srt")
    out = tmp_path / "out.mp4"
    captured: dict[str, object] = {}

    def fake_which(name: str) -> str | None:
        return "/usr/bin/ffmpeg" if name == "ffmpeg" else None

    def fake_run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[bytes]:
        captured["cmd"] = list(cmd)
        list_path = Path(cmd[cmd.index("-i") + 1])
        captured["concat"] = list_path.read_text(encoding="utf-8")
        Path(cmd[-1]).write_bytes(b"mp4")
        return subprocess.CompletedProcess(cmd, 0, stdout=b"", stderr=b"")

    monkeypatch.setattr(shutil, "which", fake_which)
    monkeypatch.setattr(subprocess, "run", fake_run)
    render(project_dir, out)
    assert out.exists()
    cmd = captured["cmd"]
    assert isinstance(cmd, list)
    assert cmd[0] == "ffmpeg"
    assert "-f" in cmd and "concat" in cmd
    assert "-c:v" in cmd
    assert cmd[cmd.index("-c:v") + 1] == "libx264"
    assert "-pix_fmt" in cmd and cmd[cmd.index("-pix_fmt") + 1] == "yuv420p"
    assert cmd[cmd.index("-map") + 1] == "0:v:0"
    map_indices = [index for index, token in enumerate(cmd) if token == "-map"]
    assert len(map_indices) >= 2
    assert cmd[map_indices[1] + 1] == "0:a:0"
    vf = cmd[cmd.index("-vf") + 1]
    assert vf.startswith("subtitles=")
    concat = str(captured["concat"])
    assert "ffconcat version 1.0" in concat
    assert "inpoint 3" in concat
    assert "outpoint 4" in concat


def test_render_omits_subtitles_filter_without_srt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    media = tmp_path / "talk.mp4"
    media.write_bytes(b"not a real movie")
    project_dir = tmp_path / "proj"
    save_project(_sample_project(project_dir, media))
    captured: dict[str, object] = {}

    def fake_which(name: str) -> str | None:
        return "/usr/bin/ffmpeg" if name == "ffmpeg" else None

    def fake_run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[bytes]:
        captured["cmd"] = list(cmd)
        Path(cmd[-1]).write_bytes(b"mp4")
        return subprocess.CompletedProcess(cmd, 0, stdout=b"", stderr=b"")

    monkeypatch.setattr(shutil, "which", fake_which)
    monkeypatch.setattr(subprocess, "run", fake_run)
    render(project_dir, tmp_path / "out.mp4")
    cmd = captured["cmd"]
    assert isinstance(cmd, list)
    assert "-vf" not in cmd


def test_render_retries_without_subtitles_when_filter_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    media = tmp_path / "talk.mp4"
    media.write_bytes(b"not a real movie")
    project_dir = tmp_path / "proj"
    save_project(_sample_project(project_dir, media))
    write_srt([(_sec(0), _sec(1), "world")], project_dir / "captions.srt")
    out = tmp_path / "out.mp4"
    calls: list[list[str]] = []

    def fake_which(name: str) -> str | None:
        return "/usr/bin/ffmpeg" if name == "ffmpeg" else None

    def fake_run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[bytes]:
        calls.append(list(cmd))
        if "-vf" in cmd:
            return subprocess.CompletedProcess(
                cmd,
                1,
                stdout=b"",
                stderr=b"No such filter: 'subtitles'\n",
            )
        Path(cmd[-1]).write_bytes(b"mp4")
        return subprocess.CompletedProcess(cmd, 0, stdout=b"", stderr=b"")

    monkeypatch.setattr(shutil, "which", fake_which)
    monkeypatch.setattr(subprocess, "run", fake_run)
    warning = render(project_dir, out)
    assert out.exists()
    assert warning == {
        "ok": True,
        "code": "CAPTIONS_NOT_BURNED",
        "message": "ffmpeg has no subtitles filter; wrote MP4 and left captions.srt",
    }
    assert len(calls) == 2
    assert "-vf" in calls[0]
    assert "-vf" not in calls[1]
    assert (project_dir / "captions.srt").is_file()


def test_render_other_ffmpeg_failure_stays_not_ready(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    media = tmp_path / "talk.mp4"
    media.write_bytes(b"not a real movie")
    project_dir = tmp_path / "proj"
    save_project(_sample_project(project_dir, media))
    write_srt([(_sec(0), _sec(1), "world")], project_dir / "captions.srt")

    def fake_run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[bytes]:
        return subprocess.CompletedProcess(cmd, 1, stdout=b"", stderr=b"encoder error")

    monkeypatch.setattr(shutil, "which", lambda name: "/usr/bin/ffmpeg" if name == "ffmpeg" else None)
    monkeypatch.setattr(subprocess, "run", fake_run)
    with pytest.raises(EditError) as exc_info:
        render(project_dir, tmp_path / "out.mp4")
    assert exc_info.value.code == "NOT_READY"


def test_apply_caption_writes_srt(tmp_path: Path, capsys: object) -> None:
    media = tmp_path / "talk.mp4"
    media.write_bytes(b"not a real movie")
    project_dir = tmp_path / "proj"
    save_project(_sample_project(project_dir, media))
    src = tmp_path / "edit.oe"
    src.write_text("/caption\n", encoding="utf-8")
    code = main(["apply", str(src), "--project", str(project_dir)])
    assert code == 0
    capsys.readouterr()
    srt = (project_dir / "captions.srt").read_text(encoding="utf-8")
    assert "world" in srt
    assert "00:00:00,000 --> 00:00:01,000" in srt


def test_apply_caption_dry_run_does_not_write_srt(tmp_path: Path, capsys: object) -> None:
    media = tmp_path / "talk.mp4"
    media.write_bytes(b"not a real movie")
    project_dir = tmp_path / "proj"
    save_project(_sample_project(project_dir, media))
    src = tmp_path / "edit.oe"
    src.write_text("/caption\n", encoding="utf-8")
    code = main(["apply", str(src), "--project", str(project_dir), "--dry-run"])
    assert code == 0
    capsys.readouterr()
    assert not (project_dir / "captions.srt").exists()


def test_apply_caption_before_remove_writes_final_timeline_srt(
    tmp_path: Path, capsys: object
) -> None:
    media = tmp_path / "talk.mp4"
    media.write_bytes(b"not a real movie")
    project_dir = tmp_path / "proj"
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
        media_id=str(media),
    )
    timeline = Timeline(Fraction(30, 1), [Track("V1", "video", [clip])])
    save_project(Project(path=project_dir, timeline=timeline, index=index, journal=[], script=""))
    src = tmp_path / "edit.oe"
    src.write_text("/caption @intro\n/remove [0s..1s]\n", encoding="utf-8")
    code = main(["apply", str(src), "--project", str(project_dir)])
    assert code == 0
    captured = capsys.readouterr()
    journal = json.loads(captured.out)
    assert journal[0]["op"] == "caption"
    assert journal[0]["ignored"] == ["selector"]
    srt = (project_dir / "captions.srt").read_text(encoding="utf-8")
    assert "world" in srt
    assert "hello" not in srt


def test_cli_render(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: object
) -> None:
    media = tmp_path / "talk.mp4"
    media.write_bytes(b"not a real movie")
    project_dir = tmp_path / "proj"
    save_project(_sample_project(project_dir, media))
    out = tmp_path / "out.mp4"

    def fake_which(name: str) -> str | None:
        return "/usr/bin/ffmpeg" if name == "ffmpeg" else None

    def fake_run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[bytes]:
        Path(cmd[-1]).write_bytes(b"mp4")
        return subprocess.CompletedProcess(cmd, 0, stdout=b"", stderr=b"")

    monkeypatch.setattr(shutil, "which", fake_which)
    monkeypatch.setattr(subprocess, "run", fake_run)
    code = main(["render", "--project", str(project_dir), "-o", str(out)])
    assert code == 0
    assert out.exists()
    captured = capsys.readouterr()
    assert captured.err == ""
