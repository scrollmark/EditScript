"""Concatenate timeline clips with ffmpeg and optionally burn captions."""

from __future__ import annotations

import shutil
import subprocess
from fractions import Fraction
from pathlib import Path
from tempfile import TemporaryDirectory

from editscript.errors import EditError
from editscript.project import load_project
from editscript.time import RationalTime
from editscript.timeline import Clip, Timeline


def render(project_dir: Path, out: Path) -> None:
    if shutil.which("ffmpeg") is None:
        raise EditError("NOT_READY", "ffmpeg is not on PATH")
    project = load_project(project_dir)
    clips = _ordered_clips(project.timeline)
    if not clips:
        raise EditError("NOT_READY", "no clips on timeline")
    out.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory() as tmp:
        list_path = Path(tmp) / "concat.txt"
        list_path.write_text(_concat_script(project_dir, clips), encoding="utf-8")
        cmd = [
            "ffmpeg",
            "-y",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(list_path),
        ]
        srt = project_dir / "captions.srt"
        if srt.is_file():
            cmd.extend(["-vf", f"subtitles={_escape_filter_path(srt)}"])
        cmd.extend(["-c:v", "libx264", "-c:a", "aac", str(out)])
        completed = subprocess.run(cmd, capture_output=True, check=False)
        if completed.returncode != 0 or not out.is_file():
            detail = _decode(completed.stderr)
            raise EditError("NOT_READY", f"ffmpeg render failed: {detail}")


def _ordered_clips(timeline: Timeline) -> list[Clip]:
    clips: list[Clip] = []
    for track in timeline.tracks:
        if track.kind != "video":
            continue
        clips.extend(track.clips)
    if not clips:
        for track in timeline.tracks:
            clips.extend(track.clips)
    clips.sort(key=lambda clip: clip.start.seconds)
    return clips


def _concat_script(project_dir: Path, clips: list[Clip]) -> str:
    lines = ["ffconcat version 1.0"]
    for clip in clips:
        media = _media_path(project_dir, clip)
        lines.append(f"file {_concat_quote(media)}")
        lines.append(f"inpoint {_ffmpeg_seconds(clip.source_in)}")
        lines.append(f"outpoint {_ffmpeg_seconds(clip.source_out)}")
    return "\n".join(lines) + "\n"


def _media_path(project_dir: Path, clip: Clip) -> Path:
    if not clip.media_id:
        raise EditError("NOT_READY", "no media on project — run oe ingest first")
    path = Path(clip.media_id)
    if path.is_file():
        return path
    nested = project_dir / clip.media_id
    if nested.is_file():
        return nested
    raise EditError("NOT_READY", f"media not found: {clip.media_id}")


def _concat_quote(path: Path) -> str:
    text = str(path.resolve())
    escaped = text.replace("\\", "\\\\").replace("'", "\\'")
    return f"'{escaped}'"


def _escape_filter_path(path: Path) -> str:
    text = str(path.resolve())
    return text.replace("\\", "\\\\").replace(":", "\\:").replace("'", "\\'")


def _ffmpeg_seconds(time: RationalTime) -> str:
    return _fraction_decimal(time.seconds)


def _fraction_decimal(value: Fraction) -> str:
    sign = "-" if value < 0 else ""
    value = abs(value)
    whole = value.numerator // value.denominator
    rem = value.numerator % value.denominator
    if rem == 0:
        return f"{sign}{whole}"
    digits: list[str] = []
    while rem != 0 and len(digits) < 9:
        rem *= 10
        digits.append(str(rem // value.denominator))
        rem = rem % value.denominator
    return f"{sign}{whole}.{''.join(digits)}"


def _decode(payload: object) -> str:
    if isinstance(payload, bytes):
        return payload.decode("utf-8", errors="replace")
    if isinstance(payload, str):
        return payload
    return ""
