from dataclasses import replace
import json
import shutil
import subprocess
from fractions import Fraction
from pathlib import Path
import pytest

from editscript.ast import EntitySelector, RangeSelector
from editscript.cli import main
from editscript.errors import EditError
from editscript.ingest import ingest, words_from_whisper_json
from editscript.index import Index, Word
from editscript.media import SHA256_PREFIX, AssetRecord, hash_file
from editscript.peek import peek, peek_times
from editscript.project import Project, load_project, save_project
from editscript.time import RationalTime
from editscript.timeline import Clip, Timeline, Track


def _sec(n: int | Fraction) -> RationalTime:
    if isinstance(n, Fraction):
        return RationalTime.from_seconds(n)
    return RationalTime.from_seconds(Fraction(n, 1))


def test_words_from_whisper_json(tmp_path: Path) -> None:
    src = Path("tests/fixtures/words.json")
    words = words_from_whisper_json(src)
    assert words[0].text == "hello"
    assert len(words) == 2


def test_whisper_json_times_are_rational() -> None:
    words = words_from_whisper_json(Path("tests/fixtures/words.json"))
    assert words[0].start.seconds == Fraction(0, 1)
    assert words[0].end.seconds == Fraction(2, 5)
    assert words[1].start.seconds == Fraction(6, 5)
    assert words[1].end.seconds == Fraction(8, 5)
    assert type(words[0].end.seconds) is Fraction
    assert words[0].speaker_cluster == "c0"


def test_whisper_json_uses_speaker_or_c0(tmp_path: Path) -> None:
    src = tmp_path / "spoken.json"
    src.write_text(
        json.dumps(
            {
                "words": [
                    {"word": "hi", "start": 0.0, "end": 0.2, "speaker": "c1"},
                    {"word": "there", "start": 0.2, "end": 0.5},
                ]
            }
        ),
        encoding="utf-8",
    )
    words = words_from_whisper_json(src)
    assert words[0].speaker_cluster == "c1"
    assert words[1].speaker_cluster == "c0"


def test_whisper_json_reads_segment_words(tmp_path: Path) -> None:
    src = tmp_path / "segments.json"
    src.write_text(
        json.dumps(
            {
                "segments": [
                    {
                        "words": [
                            {"word": " hello", "start": 0.0, "end": 0.4},
                            {"word": " world", "start": 1.2, "end": 1.6},
                        ]
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    words = words_from_whisper_json(src)
    assert [word.text for word in words] == ["hello", "world"]
    assert words[0].end.seconds == Fraction(2, 5)


def test_segments_without_word_timestamps_is_parse(tmp_path: Path) -> None:
    src = tmp_path / "segments-only.json"
    src.write_text(
        json.dumps(
            {
                "segments": [
                    {"text": "hello world", "start": 0.0, "end": 1.6},
                ]
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(EditError) as exc_info:
        words_from_whisper_json(src)
    assert exc_info.value.code == "PARSE"
    assert "word" in exc_info.value.message.lower()


def test_peek_times_evenly_spaced_inclusive() -> None:
    start = _sec(0)
    end = _sec(5)
    times = peek_times(start, end, 6)
    assert len(times) == 6
    assert times[0] == start
    assert times[-1] == end
    step = Fraction(1, 1)
    for index, time in enumerate(times):
        assert time.seconds == step * index
        assert type(time.seconds) is Fraction


def test_peek_times_clamps_count_to_one_through_six() -> None:
    start = _sec(0)
    end = _sec(10)
    assert len(peek_times(start, end, 0)) == 1
    assert len(peek_times(start, end, 1)) == 1
    assert len(peek_times(start, end, 6)) == 6
    assert len(peek_times(start, end, 99)) == 6


def test_peek_times_single_is_midpoint() -> None:
    times = peek_times(_sec(0), _sec(4), 1)
    assert times == [_sec(2)]


def _ffprobe_payload() -> bytes:
    return json.dumps(
        {
            "streams": [
                {
                    "width": 1920,
                    "height": 1080,
                    "r_frame_rate": "30/1",
                    "duration": "10.0",
                }
            ],
            "format": {"duration": "10.0"},
        }
    ).encode("utf-8")


def _patch_probe(monkeypatch: pytest.MonkeyPatch, whisper: str | None) -> None:
    def fake_which(name: str) -> str | None:
        if name == "ffprobe":
            return "/usr/bin/ffprobe"
        if name == "ffmpeg":
            return "/usr/bin/ffmpeg"
        if name == "whisper":
            return whisper
        return None

    def fake_run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[bytes]:
        if cmd and Path(cmd[0]).name == "ffprobe":
            return subprocess.CompletedProcess(cmd, 0, stdout=_ffprobe_payload(), stderr=b"")
        raise AssertionError(f"unexpected command: {cmd}")

    monkeypatch.setattr(shutil, "which", fake_which)
    monkeypatch.setattr(subprocess, "run", fake_run)


def test_ingest_without_transcript_or_whisper_is_not_ready(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    media = tmp_path / "talk.mp4"
    media.write_bytes(b"not a real movie")
    _patch_probe(monkeypatch, whisper=None)
    with pytest.raises(EditError) as exc_info:
        ingest(tmp_path / "proj", media, None)
    assert exc_info.value.code == "NOT_READY"
    assert "--transcript" in exc_info.value.message


def test_ingest_json_fills_index_words(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    media = tmp_path / "talk.mp4"
    media.write_bytes(b"not a real movie")
    project_dir = tmp_path / "proj"
    transcript = Path("tests/fixtures/words.json")
    _patch_probe(monkeypatch, whisper=None)
    ingest(project_dir, media, transcript)
    loaded = load_project(project_dir)
    assert [word.text for word in loaded.index.words] == ["hello", "world"]
    assert loaded.index.words[0].end.seconds == Fraction(2, 5)
    assert loaded.timeline.fps == Fraction(30, 1)
    assert loaded.timeline.tracks[0].clips[0].duration.seconds == Fraction(10, 1)
    raw = json.loads((project_dir / "index.json").read_text(encoding="utf-8"))
    assert not _contains_float(raw)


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
        _sec(4),
        _sec(0),
        _sec(4),
        media_id=str(media),
    )
    timeline = Timeline(Fraction(30, 1), [Track("V1", "video", [clip])])
    return Project(
        path=path,
        timeline=timeline,
        index=index,
        journal=[],
        script="",
    )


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


def test_peek_extracts_stills_when_media_exists(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    media = tmp_path / "talk.mp4"
    media.write_bytes(b"not a real movie")
    project_dir = tmp_path / "proj"
    project = _sample_project(project_dir, media)
    save_project(project)
    loaded = load_project(project_dir)

    def fake_which(name: str) -> str | None:
        if name == "ffmpeg":
            return "/usr/bin/ffmpeg"
        return None

    def fake_run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[bytes]:
        dest = Path(cmd[-1])
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(b"jpeg")
        return subprocess.CompletedProcess(cmd, 0, stdout=b"", stderr=b"")

    monkeypatch.setattr(shutil, "which", fake_which)
    monkeypatch.setattr(subprocess, "run", fake_run)

    out_dir = project_dir / "reviews"
    paths = peek(loaded, EntitySelector(id="intro"), out_dir, count=3)
    assert [path.name for path in paths] == ["peek-01.jpg", "peek-02.jpg", "peek-03.jpg"]
    assert all(path.exists() for path in paths)


def test_cli_ingest_and_peek(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: object
) -> None:
    media = tmp_path / "talk.mp4"
    media.write_bytes(b"not a real movie")
    project_dir = tmp_path / "proj"
    transcript = Path("tests/fixtures/words.json")

    def fake_which(name: str) -> str | None:
        if name in {"ffprobe", "ffmpeg"}:
            return f"/usr/bin/{name}"
        return None

    def fake_run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[bytes]:
        tool = Path(cmd[0]).name
        if tool == "ffprobe":
            return subprocess.CompletedProcess(cmd, 0, stdout=_ffprobe_payload(), stderr=b"")
        dest = Path(cmd[-1])
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(b"jpeg")
        return subprocess.CompletedProcess(cmd, 0, stdout=b"", stderr=b"")

    monkeypatch.setattr(shutil, "which", fake_which)
    monkeypatch.setattr(subprocess, "run", fake_run)

    code = main(
        [
            "ingest",
            "--project",
            str(project_dir),
            str(media),
            "--transcript",
            str(transcript),
        ]
    )
    assert code == 0
    loaded = load_project(project_dir)
    assert len(loaded.index.words) == 2

    save_project(
        Project(
            path=project_dir,
            timeline=loaded.timeline,
            index=Index(
                words=list(loaded.index.words),
                markers={"intro": (_sec(0), _sec(4))},
                clips=dict(loaded.index.clips),
                characters=dict(loaded.index.characters),
            ),
            journal=loaded.journal,
            script=loaded.script,
        )
    )
    code = main(["peek", "@intro", "--project", str(project_dir)])
    assert code == 0
    first = project_dir / "reviews" / "peek-01.jpg"
    last = project_dir / "reviews" / "peek-06.jpg"
    assert first.exists()
    assert last.exists()
    captured = capsys.readouterr()
    assert captured.err == ""


def test_cli_ingest_missing_transcript_is_not_ready(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: object
) -> None:
    media = tmp_path / "talk.mp4"
    media.write_bytes(b"not a real movie")
    _patch_probe(monkeypatch, whisper=None)
    code = main(["ingest", "--project", str(tmp_path / "proj"), str(media)])
    assert code == 1
    payload = json.loads(capsys.readouterr().err)
    assert payload["code"] == "NOT_READY"
    assert "--transcript" in payload["message"]


def test_peek_range_selector(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    media = tmp_path / "talk.mp4"
    media.write_bytes(b"not a real movie")
    project_dir = tmp_path / "proj"
    save_project(_sample_project(project_dir, media))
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

    paths = peek(
        loaded,
        RangeSelector(start={"s": 1}, end={"s": 3}),
        project_dir / "reviews",
        count=2,
    )
    assert len(paths) == 2


def test_peek_maps_through_kept_clip_windows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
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
        _sec(1),
        _sec(3),
        _sec(4),
        media_id=str(media),
    )
    timeline = Timeline(Fraction(30, 1), [Track("V1", "video", [clip])])
    save_project(
        Project(path=project_dir, timeline=timeline, index=index, journal=[], script="")
    )
    loaded = load_project(project_dir)
    ss_times: list[str] = []

    def fake_which(name: str) -> str | None:
        return "/usr/bin/ffmpeg" if name == "ffmpeg" else None

    def fake_run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[bytes]:
        ss_times.append(cmd[cmd.index("-ss") + 1])
        dest = Path(cmd[-1])
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(b"jpeg")
        return subprocess.CompletedProcess(cmd, 0, stdout=b"", stderr=b"")

    monkeypatch.setattr(shutil, "which", fake_which)
    monkeypatch.setattr(subprocess, "run", fake_run)

    paths = peek(loaded, RangeSelector(start={"s": 0}, end={"s": 4}), project_dir / "reviews", count=3)
    assert len(paths) == 3
    sources = [Fraction(item) for item in ss_times]
    assert sources[0] == Fraction(3, 1)
    assert sources[-1] == Fraction(4, 1)
    for source in sources:
        assert source >= Fraction(3, 1)
        assert source <= Fraction(4, 1)


def test_peek_partial_span_samples_from_overlap_not_clip_in(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    media = tmp_path / "talk.mp4"
    media.write_bytes(b"not a real movie")
    project_dir = tmp_path / "proj"
    clip = Clip(
        "a",
        "V1",
        _sec(0),
        _sec(4),
        _sec(8),
        _sec(12),
        media_id=str(media),
    )
    timeline = Timeline(Fraction(30, 1), [Track("V1", "video", [clip])])
    save_project(
        Project(
            path=project_dir,
            timeline=timeline,
            index=Index(words=[], markers={}, clips={}, characters={}),
            journal=[],
            script="",
        )
    )
    loaded = load_project(project_dir)
    ss_times: list[str] = []

    def fake_which(name: str) -> str | None:
        return "/usr/bin/ffmpeg" if name == "ffmpeg" else None

    def fake_run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[bytes]:
        ss_times.append(cmd[cmd.index("-ss") + 1])
        dest = Path(cmd[-1])
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(b"jpeg")
        return subprocess.CompletedProcess(cmd, 0, stdout=b"", stderr=b"")

    monkeypatch.setattr(shutil, "which", fake_which)
    monkeypatch.setattr(subprocess, "run", fake_run)

    paths = peek(
        loaded,
        RangeSelector(start={"s": 10}, end={"s": 11}),
        project_dir / "reviews",
        count=3,
    )
    assert len(paths) == 3
    sources = [Fraction(item) for item in ss_times]
    assert sources[0] == Fraction(10, 1)
    assert sources[-1] == Fraction(11, 1)
    for source in sources:
        assert source >= Fraction(10, 1)
        assert source <= Fraction(11, 1)


def test_peek_fully_removed_range_is_unresolved(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    media = tmp_path / "talk.mp4"
    media.write_bytes(b"not a real movie")
    project_dir = tmp_path / "proj"
    words = [Word("world", _sec(3), _sec(4), "c0")]
    index = Index(words=words, markers={}, clips={}, characters={})
    clip = Clip("a", "V1", _sec(0), _sec(1), _sec(3), _sec(4), media_id=str(media))
    timeline = Timeline(Fraction(30, 1), [Track("V1", "video", [clip])])
    save_project(
        Project(path=project_dir, timeline=timeline, index=index, journal=[], script="")
    )
    loaded = load_project(project_dir)
    monkeypatch.setattr(shutil, "which", lambda name: "/usr/bin/ffmpeg" if name == "ffmpeg" else None)
    with pytest.raises(EditError) as exc_info:
        peek(loaded, RangeSelector(start={"s": 0}, end={"s": 1}), project_dir / "reviews")
    assert exc_info.value.code == "UNRESOLVED_ENTITY"


def _contains_float(value: object) -> bool:
    if isinstance(value, float):
        return True
    if isinstance(value, dict):
        return any(_contains_float(item) for item in value.values())
    if isinstance(value, list):
        return any(_contains_float(item) for item in value)
    return False
