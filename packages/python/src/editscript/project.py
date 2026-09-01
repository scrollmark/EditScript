"""Disk project: timeline, index, characters, journal, and script."""

from __future__ import annotations

import json
from dataclasses import dataclass, field, fields, is_dataclass
from fractions import Fraction
from pathlib import Path

from editscript.errors import EditError
from editscript.index import Index, Word
from editscript.media import AssetRecord
from editscript.time import RationalTime
from editscript.timeline import Clip, Timeline, Track

TIMELINE_NAME = "timeline.json"
INDEX_NAME = "index.json"
CHARACTERS_NAME = "characters.json"
JOURNAL_NAME = "journal.jsonl"
SCRIPT_NAME = "script.oe"
BASELINE_NAME = "baseline.json"
ASSETS_NAME = "assets.json"


@dataclass
class Project:
    path: Path
    timeline: Timeline
    index: Index
    journal: list[list[dict[str, object]]]
    script: str
    baseline: Timeline | None = None
    assets: dict[str, AssetRecord] = field(default_factory=dict)


def empty_project(path: Path) -> Project:
    return Project(
        path=path,
        timeline=Timeline(fps=Fraction(30, 1), tracks=[]),
        index=Index(words=[], markers={}, clips={}, characters={}),
        journal=[],
        script="",
    )


def load_project(path: Path) -> Project:
    if not path.is_dir():
        raise EditError("NOT_READY", f"project directory not found: {path}")
    project = empty_project(path)
    timeline_path = path / TIMELINE_NAME
    index_path = path / INDEX_NAME
    characters_path = path / CHARACTERS_NAME
    journal_path = path / JOURNAL_NAME
    script_path = path / SCRIPT_NAME
    if timeline_path.exists():
        project.timeline = _timeline_from_json(_read_json(timeline_path))
    if (path / BASELINE_NAME).exists():
        project.baseline = _timeline_from_json(_read_json(path / BASELINE_NAME))
    if (path / ASSETS_NAME).exists():
        project.assets = _assets_from_json(_read_json(path / ASSETS_NAME))
    if index_path.exists():
        project.index = _index_from_json(_read_json(index_path), project.timeline.fps)
    if characters_path.exists():
        characters = _characters_from_json(_read_json(characters_path))
        project.index = Index(
            words=list(project.index.words),
            markers=dict(project.index.markers),
            clips=dict(project.index.clips),
            characters=characters,
        )
    if journal_path.exists():
        project.journal = _journal_from_text(journal_path.read_text(encoding="utf-8"))
    if script_path.exists():
        project.script = script_path.read_text(encoding="utf-8")
    return project


def save_project(project: Project) -> None:
    project.path.mkdir(parents=True, exist_ok=True)
    _write_json(project.path / TIMELINE_NAME, _timeline_to_json(project.timeline))
    if project.baseline is not None:
        _write_json(project.path / BASELINE_NAME, _timeline_to_json(project.baseline))
    if project.assets:
        _write_json(project.path / ASSETS_NAME, _assets_to_json(project.assets))
    _write_json(project.path / INDEX_NAME, _index_to_json(project.index))
    _write_json(project.path / CHARACTERS_NAME, dict(project.index.characters))
    journal_text = _journal_to_text(project.journal)
    (project.path / JOURNAL_NAME).write_text(journal_text, encoding="utf-8")
    (project.path / SCRIPT_NAME).write_text(project.script, encoding="utf-8")


def journal_to_jsonable(journal: list[dict[str, object]]) -> list[dict[str, object]]:
    converted = to_jsonable(journal)
    if not isinstance(converted, list):
        raise EditError("PARSE", "journal must be an array")
    steps: list[dict[str, object]] = []
    for item in converted:
        if not isinstance(item, dict):
            raise EditError("PARSE", "journal step must be an object")
        steps.append({str(key): value for key, value in item.items()})
    return steps


def to_jsonable(value: object) -> object:
    if isinstance(value, RationalTime):
        return time_to_json(value)
    if isinstance(value, Fraction):
        return str(value)
    if isinstance(value, Path):
        return str(value)
    if is_dataclass(value) and not isinstance(value, type):
        result: dict[str, object] = {}
        for item in fields(value):
            field_value = getattr(value, item.name)
            if field_value is None:
                continue
            if item.name == "quoted" and field_value is False:
                continue
            result[item.name] = to_jsonable(field_value)
        return result
    if isinstance(value, dict):
        return {str(key): to_jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [to_jsonable(item) for item in value]
    if value is None or isinstance(value, (str, bool)):
        return value
    if type(value) is int:
        return value
    if isinstance(value, float):
        raise EditError("PARSE", "cannot serialize float times or counts")
    raise EditError("PARSE", f"cannot serialize {type(value)!r}")


def time_to_json(time: RationalTime) -> dict[str, int | str]:
    seconds = time.seconds
    if seconds.denominator == 1:
        return {"s": seconds.numerator}
    return {"s": str(seconds)}


def time_from_json(data: object, fps: Fraction = Fraction(30, 1)) -> RationalTime:
    if not isinstance(data, dict):
        raise EditError("PARSE", "time value must be an object")
    obj: dict[str, object] = data
    RationalTime.validate_json(obj, fps)
    keys = set(obj.keys())
    if keys == {"s"}:
        seconds = obj["s"]
        if type(seconds) is int:
            return RationalTime.from_seconds(Fraction(seconds, 1))
        if isinstance(seconds, str):
            return RationalTime.from_seconds(Fraction(seconds))
        raise EditError("PARSE", "time value s must be a string or integer")
    if keys == {"ms"}:
        ms = obj["ms"]
        if type(ms) is not int:
            raise EditError("PARSE", "time value ms must be an integer")
        return RationalTime.from_ms(ms)
    if keys == {"f"}:
        frames = obj["f"]
        if type(frames) is not int:
            raise EditError("PARSE", "time value f must be an integer")
        return RationalTime.from_frames(frames, fps)
    if keys == {"tc"}:
        tc = obj["tc"]
        if not isinstance(tc, str):
            raise EditError("PARSE", "time value tc must be a string")
        return RationalTime.parse(tc, fps)
    raise EditError("PARSE", "unsupported time value for project")


def _read_json(path: Path) -> object:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise EditError("PARSE", f"invalid JSON in {path.name}: {exc}") from exc


def _write_json(path: Path, data: object) -> None:
    path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _require_dict(data: object, label: str) -> dict[str, object]:
    if not isinstance(data, dict):
        raise EditError("PARSE", f"{label} must be an object")
    return data


def _require_list(data: object, label: str) -> list[object]:
    if not isinstance(data, list):
        raise EditError("PARSE", f"{label} must be an array")
    return data


def _require_str(data: object, label: str) -> str:
    if not isinstance(data, str):
        raise EditError("PARSE", f"{label} must be a string")
    return data


def _fraction_from_json(data: object, label: str) -> Fraction:
    if isinstance(data, float):
        raise EditError("PARSE", f"{label} must not be a float")
    if type(data) is int:
        return Fraction(data, 1)
    if isinstance(data, str):
        return Fraction(data)
    raise EditError("PARSE", f"{label} must be a string or integer")


def _timeline_to_json(timeline: Timeline) -> dict[str, object]:
    return {
        "fps": str(timeline.fps),
        "tracks": [_track_to_json(track) for track in timeline.tracks],
    }


def _track_to_json(track: Track) -> dict[str, object]:
    return {
        "id": track.id,
        "kind": track.kind,
        "clips": [_clip_to_json(clip) for clip in track.clips],
    }


def _clip_to_json(clip: Clip) -> dict[str, object]:
    result: dict[str, object] = {
        "id": clip.id,
        "track": clip.track,
        "start": time_to_json(clip.start),
        "duration": time_to_json(clip.duration),
        "source_in": time_to_json(clip.source_in),
        "source_out": time_to_json(clip.source_out),
        "rate": str(clip.rate),
        "media_id": clip.media_id,
    }
    if clip.link is not None:
        result["link"] = clip.link
    return result


def _timeline_from_json(data: object) -> Timeline:
    obj = _require_dict(data, "timeline")
    fps = _fraction_from_json(obj.get("fps"), "timeline fps")
    tracks_raw = _require_list(obj.get("tracks", []), "timeline tracks")
    return Timeline(
        fps=fps,
        tracks=[_track_from_json(item, fps) for item in tracks_raw],
    )


def _track_from_json(data: object, fps: Fraction) -> Track:
    obj = _require_dict(data, "track")
    clips_raw = _require_list(obj.get("clips", []), "track clips")
    return Track(
        id=_require_str(obj.get("id"), "track id"),
        kind=_require_str(obj.get("kind"), "track kind"),
        clips=[_clip_from_json(item, fps) for item in clips_raw],
    )


def _clip_from_json(data: object, fps: Fraction) -> Clip:
    obj = _require_dict(data, "clip")
    link_raw = obj.get("link")
    link: str | None
    if link_raw is None:
        link = None
    else:
        link = _require_str(link_raw, "clip link")
    media_raw = obj.get("media_id", "")
    media_id = "" if media_raw == "" else _require_str(media_raw, "clip media_id")
    return Clip(
        id=_require_str(obj.get("id"), "clip id"),
        track=_require_str(obj.get("track"), "clip track"),
        start=time_from_json(obj.get("start"), fps),
        duration=time_from_json(obj.get("duration"), fps),
        source_in=time_from_json(obj.get("source_in"), fps),
        source_out=time_from_json(obj.get("source_out"), fps),
        rate=_fraction_from_json(obj.get("rate", "1"), "clip rate"),
        link=link,
        media_id=media_id,
    )


def _index_to_json(index: Index) -> dict[str, object]:
    markers: dict[str, object] = {}
    for name, span in index.markers.items():
        markers[name] = {"start": time_to_json(span[0]), "end": time_to_json(span[1])}
    return {
        "words": [_word_to_json(word) for word in index.words],
        "markers": markers,
        "clips": dict(index.clips),
        "characters": dict(index.characters),
    }


def _word_to_json(word: Word) -> dict[str, object]:
    return {
        "text": word.text,
        "start": time_to_json(word.start),
        "end": time_to_json(word.end),
        "speaker_cluster": word.speaker_cluster,
    }


def _index_from_json(data: object, fps: Fraction) -> Index:
    obj = _require_dict(data, "index")
    words_raw = _require_list(obj.get("words", []), "index words")
    markers_obj = _require_dict(obj.get("markers", {}), "index markers")
    clips_obj = _require_dict(obj.get("clips", {}), "index clips")
    characters_obj = obj.get("characters", {})
    markers: dict[str, tuple[RationalTime, RationalTime]] = {}
    for name, span_raw in markers_obj.items():
        span = _require_dict(span_raw, "marker span")
        markers[name] = (
            time_from_json(span.get("start"), fps),
            time_from_json(span.get("end"), fps),
        )
    clips: dict[str, str] = {}
    for name, clip_id in clips_obj.items():
        clips[name] = _require_str(clip_id, "index clip id")
    return Index(
        words=[_word_from_json(item, fps) for item in words_raw],
        markers=markers,
        clips=clips,
        characters=_characters_from_json(characters_obj),
    )


def _word_from_json(data: object, fps: Fraction) -> Word:
    obj = _require_dict(data, "word")
    return Word(
        text=_require_str(obj.get("text"), "word text"),
        start=time_from_json(obj.get("start"), fps),
        end=time_from_json(obj.get("end"), fps),
        speaker_cluster=_require_str(obj.get("speaker_cluster"), "word speaker_cluster"),
    )


def _characters_from_json(data: object) -> dict[str, str]:
    obj = _require_dict(data, "characters")
    characters: dict[str, str] = {}
    for name, cluster_id in obj.items():
        characters[name] = _require_str(cluster_id, "character cluster")
    return characters


def _journal_to_text(journal: list[list[dict[str, object]]]) -> str:
    if not journal:
        return ""
    lines = [json.dumps(entry, separators=(",", ":")) for entry in journal]
    return "\n".join(lines) + "\n"


def _journal_from_text(text: str) -> list[list[dict[str, object]]]:
    entries: list[list[dict[str, object]]] = []
    for line in text.splitlines():
        if not line.strip():
            continue
        try:
            raw = json.loads(line)
        except json.JSONDecodeError as exc:
            raise EditError("PARSE", f"invalid journal JSON: {exc}") from exc
        if not isinstance(raw, list):
            raise EditError("PARSE", "journal line must be an array")
        steps: list[dict[str, object]] = []
        for item in raw:
            if not isinstance(item, dict):
                raise EditError("PARSE", "journal step must be an object")
            steps.append({str(key): value for key, value in item.items()})
        entries.append(steps)
    return entries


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
