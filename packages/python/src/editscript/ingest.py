"""Ingest media and Whisper-family word timestamps into a project."""

from __future__ import annotations

import json
import shutil
import subprocess
from fractions import Fraction
from pathlib import Path

from editscript.errors import EditError
from editscript.index import Index, Word
from editscript.media import AssetRecord, asset_search_paths, hash_file
from editscript.project import empty_project, load_project, save_project
from editscript.time import RationalTime
from editscript.timeline import Clip, Timeline, Track

_TEMPLATE_DIR = Path(__file__).resolve().parent
GITIGNORE_TEMPLATE = (_TEMPLATE_DIR / "project.gitignore").read_text(encoding="utf-8")
GITATTRIBUTES_TEMPLATE = (_TEMPLATE_DIR / "project.gitattributes").read_text(encoding="utf-8")


def words_from_whisper_json(path: Path) -> list[Word]:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise EditError("PARSE", f"invalid transcript {path}: {exc}") from exc
    words: list[Word] = []
    for item in _word_dicts(raw):
        words.append(
            Word(
                text=_word_text(item),
                start=_whisper_time(item.get("start")),
                end=_whisper_time(item.get("end")),
                speaker_cluster=_speaker_cluster(item),
            )
        )
    return words


def ingest(project_dir: Path, media: Path, transcript: Path | None) -> None:
    media_path = media.expanduser()
    if not media_path.is_file():
        raise EditError("NOT_READY", f"media not found: {media}")
    duration, fps, size = _probe_media(media_path)
    _require_size(size)
    media_id = hash_file(media_path)
    words = _load_words(media_path, transcript, project_dir)
    if project_dir.is_dir():
        project = load_project(project_dir)
    else:
        project = empty_project(project_dir)
    clip_id = "clip-0"
    zero = RationalTime.from_seconds(Fraction(0, 1))
    clip = Clip(
        id=clip_id,
        track="V1",
        start=zero,
        duration=duration,
        source_in=zero,
        source_out=duration,
        rate=Fraction(1, 1),
        media_id=media_id,
    )
    project.timeline = Timeline(fps=fps, tracks=[Track(id="V1", kind="video", clips=[clip])])
    project.baseline = project.timeline
    project.assets = {
        media_id: AssetRecord(
            filename=media_path.name,
            paths=asset_search_paths(project_dir, media_path),
        )
    }
    project.index = Index(
        words=words,
        markers=dict(project.index.markers),
        clips={**dict(project.index.clips), media_path.stem: clip_id},
        characters=dict(project.index.characters),
    )
    save_project(project)
    _write_template_if_missing(project_dir / ".gitignore", GITIGNORE_TEMPLATE)
    _write_template_if_missing(project_dir / ".gitattributes", GITATTRIBUTES_TEMPLATE)


def _write_template_if_missing(path: Path, text: str) -> None:
    if path.exists():
        return
    path.write_text(text, encoding="utf-8")


def _load_words(media: Path, transcript: Path | None, project_dir: Path) -> list[Word]:
    if transcript is not None:
        return words_from_whisper_json(transcript)
    if shutil.which("whisper") is None:
        raise EditError(
            "NOT_READY",
            "pass --transcript with Whisper-family JSON word timestamps",
        )
    return _run_whisper(media, project_dir)


def _run_whisper(media: Path, project_dir: Path) -> list[Word]:
    out_dir = project_dir / ".whisper"
    out_dir.mkdir(parents=True, exist_ok=True)
    cmd = [
        "whisper",
        str(media),
        "--output_format",
        "json",
        "--output_dir",
        str(out_dir),
        "--word_timestamps",
        "True",
    ]
    completed = subprocess.run(cmd, capture_output=True, check=False)
    if completed.returncode != 0:
        raise EditError("NOT_READY", "whisper CLI failed; pass --transcript")
    json_path = out_dir / f"{media.stem}.json"
    if not json_path.is_file():
        raise EditError("NOT_READY", "whisper CLI produced no JSON; pass --transcript")
    return words_from_whisper_json(json_path)


def _probe_media(media: Path) -> tuple[RationalTime, Fraction, tuple[int, int]]:
    if shutil.which("ffprobe") is None:
        raise EditError("NOT_READY", "ffprobe is not on PATH")
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-select_streams",
        "v:0",
        "-show_entries",
        "stream=width,height,r_frame_rate,avg_frame_rate,duration",
        "-show_entries",
        "format=duration",
        "-of",
        "json",
        str(media),
    ]
    completed = subprocess.run(cmd, capture_output=True, check=False)
    if completed.returncode != 0:
        detail = _decode(completed.stderr)
        raise EditError("NOT_READY", f"ffprobe failed: {detail}")
    try:
        payload: object = json.loads(_decode(completed.stdout))
    except json.JSONDecodeError as exc:
        raise EditError("NOT_READY", f"ffprobe returned invalid JSON: {exc}") from exc
    if not isinstance(payload, dict):
        raise EditError("NOT_READY", "ffprobe returned invalid JSON")
    stream = _first_stream(payload)
    fmt = payload.get("format")
    fmt_obj = fmt if isinstance(fmt, dict) else {}
    duration_raw = stream.get("duration")
    if duration_raw is None:
        duration_raw = fmt_obj.get("duration")
    duration = RationalTime.from_seconds(_probe_fraction(duration_raw, "duration"))
    rate_raw = stream.get("r_frame_rate")
    if rate_raw in (None, "0/0"):
        rate_raw = stream.get("avg_frame_rate")
    fps = _probe_fraction(rate_raw, "fps")
    if fps <= 0:
        raise EditError("NOT_READY", "ffprobe returned invalid fps")
    width = _probe_int(stream.get("width"), "width")
    height = _probe_int(stream.get("height"), "height")
    return duration, fps, (width, height)


def _first_stream(payload: dict[str, object]) -> dict[str, object]:
    streams = payload.get("streams")
    if not isinstance(streams, list) or not streams:
        raise EditError("NOT_READY", "ffprobe found no video stream")
    first = streams[0]
    if not isinstance(first, dict):
        raise EditError("NOT_READY", "ffprobe found no video stream")
    return first


def _require_size(size: tuple[int, int]) -> None:
    width, height = size
    if width <= 0 or height <= 0:
        raise EditError("NOT_READY", "ffprobe returned invalid frame size")


def _probe_fraction(value: object, label: str) -> Fraction:
    if isinstance(value, bool):
        raise EditError("NOT_READY", f"{label} must not be a boolean")
    if type(value) is int:
        return Fraction(value, 1)
    if isinstance(value, float):
        return Fraction(str(value))
    if isinstance(value, str):
        return Fraction(value)
    raise EditError("NOT_READY", f"{label} missing from ffprobe")


def _probe_int(value: object, label: str) -> int:
    if type(value) is int:
        return value
    if isinstance(value, str) and value.isdigit():
        return int(value)
    raise EditError("NOT_READY", f"{label} missing from ffprobe")


def _word_dicts(raw: object) -> list[dict[str, object]]:
    if not isinstance(raw, dict):
        raise EditError("PARSE", "transcript must be a JSON object")
    words_raw = raw.get("words")
    if isinstance(words_raw, list):
        return [_require_word_dict(item) for item in words_raw]
    segments = raw.get("segments")
    if isinstance(segments, list):
        collected: list[dict[str, object]] = []
        for segment in segments:
            if not isinstance(segment, dict):
                continue
            segment_words = segment.get("words")
            if not isinstance(segment_words, list):
                continue
            collected.extend(_require_word_dict(item) for item in segment_words)
        if not collected:
            raise EditError(
                "PARSE",
                "transcript segments have no word timestamps; pass word-level JSON",
            )
        return collected
    raise EditError("PARSE", "transcript has no word timestamps")


def _require_word_dict(item: object) -> dict[str, object]:
    if not isinstance(item, dict):
        raise EditError("PARSE", "whisper word must be an object")
    return item


def _word_text(item: dict[str, object]) -> str:
    raw = item.get("word")
    if raw is None:
        raw = item.get("text")
    if not isinstance(raw, str):
        raise EditError("PARSE", "whisper word is missing text")
    return raw.strip()


def _speaker_cluster(item: dict[str, object]) -> str:
    speaker = item.get("speaker")
    if isinstance(speaker, str) and speaker:
        return speaker
    return "c0"


def _whisper_time(value: object) -> RationalTime:
    if isinstance(value, bool):
        raise EditError("PARSE", "whisper time must not be a boolean")
    if type(value) is int:
        return RationalTime.from_seconds(Fraction(value, 1))
    if isinstance(value, float):
        return RationalTime.from_seconds(Fraction(str(value)))
    if isinstance(value, str):
        return RationalTime.from_seconds(Fraction(value))
    raise EditError("PARSE", "whisper time must be a number")


def _decode(payload: object) -> str:
    if isinstance(payload, bytes):
        return payload.decode("utf-8", errors="replace")
    if isinstance(payload, str):
        return payload
    return ""
