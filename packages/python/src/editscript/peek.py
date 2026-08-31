"""Extract peek stills for a selector."""

from __future__ import annotations

import shutil
import subprocess
from fractions import Fraction
from pathlib import Path

from editscript.ast import Selector
from editscript.errors import EditError
from editscript.index import resolve
from editscript.project import Project
from editscript.time import RationalTime


def peek_times(start: RationalTime, end: RationalTime, count: int) -> list[RationalTime]:
    n = count
    if n < 1:
        n = 1
    if n > 6:
        n = 6
    lo = start.seconds
    hi = end.seconds
    if hi < lo:
        lo, hi = hi, lo
    if n == 1:
        mid = (lo + hi) / 2
        return [RationalTime.from_seconds(mid)]
    step = (hi - lo) / (n - 1)
    return [RationalTime.from_seconds(lo + step * index) for index in range(n)]


def peek(project: Project, selector: Selector, out_dir: Path, count: int = 6) -> list[Path]:
    ranges = resolve(project.index, selector)
    if not ranges:
        raise EditError("UNRESOLVED_ENTITY", "selector resolved to no ranges")
    start = RationalTime.from_seconds(min(item[0].seconds for item in ranges))
    end = RationalTime.from_seconds(max(item[1].seconds for item in ranges))
    times = peek_times(start, end, count)
    media = _project_media(project)
    if shutil.which("ffmpeg") is None:
        raise EditError("NOT_READY", "ffmpeg is not on PATH")
    out_dir.mkdir(parents=True, exist_ok=True)
    paths: list[Path] = []
    for index, time in enumerate(times, start=1):
        dest = out_dir / f"peek-{index:02d}.jpg"
        _extract_still(media, time, dest)
        paths.append(dest)
    return paths


def _project_media(project: Project) -> Path:
    for track in project.timeline.tracks:
        for clip in track.clips:
            if not clip.media_id:
                continue
            path = Path(clip.media_id)
            if path.is_file():
                return path
            nested = project.path / clip.media_id
            if nested.is_file():
                return nested
    raise EditError("NOT_READY", "no media on project — run oe ingest first")


def _extract_still(media: Path, time: RationalTime, dest: Path) -> None:
    cmd = [
        "ffmpeg",
        "-y",
        "-ss",
        _ffmpeg_time(time),
        "-i",
        str(media),
        "-frames:v",
        "1",
        str(dest),
    ]
    completed = subprocess.run(cmd, capture_output=True, check=False)
    if completed.returncode != 0 or not dest.is_file():
        raise EditError("NOT_READY", f"ffmpeg peek failed for {dest.name}")


def _ffmpeg_time(time: RationalTime) -> str:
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
