"""Extract peek stills for a selector."""

from __future__ import annotations

import shutil
import subprocess
from fractions import Fraction
from pathlib import Path

from editscript.ast import RangeSelector, Selector, UnionSelector
from editscript.errors import EditError
from editscript.index import resolve
from editscript.project import Project
from editscript.time import RationalTime
from editscript.timeline import Clip, Timeline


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


def apply_peek_cli_clock(selector: Selector) -> Selector:
    if isinstance(selector, RangeSelector):
        if selector.clock is None and selector.entity is None:
            return RangeSelector(
                start=selector.start,
                end=selector.end,
                clock="tl",
                entity=selector.entity,
            )
        return selector
    if isinstance(selector, UnionSelector):
        return UnionSelector(items=[apply_peek_cli_clock(item) for item in selector.items])
    return selector


def peek(project: Project, selector: Selector, out_dir: Path, count: int = 6) -> list[Path]:
    ranges = resolve(project.index, selector, project.timeline)
    if not ranges:
        raise EditError("UNRESOLVED_ENTITY", "selector resolved to no ranges")
    samples = _peek_source_samples(project.timeline, ranges, count)
    if shutil.which("ffmpeg") is None:
        raise EditError("NOT_READY", "ffmpeg is not on PATH")
    out_dir.mkdir(parents=True, exist_ok=True)
    paths: list[Path] = []
    for index, (time, clip) in enumerate(samples, start=1):
        dest = out_dir / f"peek-{index:02d}.jpg"
        _extract_still(_clip_media(project, clip), time, dest)
        paths.append(dest)
    return paths


def _peek_source_samples(
    timeline: Timeline,
    ranges: list[tuple[RationalTime, RationalTime]],
    count: int,
) -> list[tuple[RationalTime, Clip]]:
    mapped: list[tuple[Fraction, Fraction, Clip]] = []
    for start, end in ranges:
        for clip in _iter_clips(timeline):
            overlap = _overlap(clip.source_in.seconds, clip.source_out.seconds, start.seconds, end.seconds)
            if overlap is None:
                continue
            src_a, src_b = overlap
            tl_a = clip.start.seconds + (src_a - clip.source_in.seconds) / clip.rate
            tl_b = clip.start.seconds + (src_b - clip.source_in.seconds) / clip.rate
            if tl_b > tl_a:
                mapped.append((tl_a, tl_b, clip))
    if not mapped:
        raise EditError("UNRESOLVED_ENTITY", "selector has no overlap with the current timeline")
    mapped.sort(key=lambda item: (item[0], item[1]))
    total = sum((span[1] - span[0] for span in mapped), Fraction(0))
    offsets = peek_times(RationalTime.from_seconds(Fraction(0, 1)), RationalTime.from_seconds(total), count)
    return [_concat_offset_to_source(mapped, offset.seconds, total) for offset in offsets]


def _concat_offset_to_source(
    mapped: list[tuple[Fraction, Fraction, Clip]],
    offset: Fraction,
    total: Fraction,
) -> tuple[RationalTime, Clip]:
    remaining = offset
    if remaining < 0:
        remaining = Fraction(0, 1)
    if remaining > total:
        remaining = total
    cursor = Fraction(0, 1)
    last = mapped[-1]
    for index, (tl_a, tl_b, clip) in enumerate(mapped):
        span = tl_b - tl_a
        next_cursor = cursor + span
        is_last = index == len(mapped) - 1
        if remaining < next_cursor or (is_last and remaining <= next_cursor):
            local = remaining - cursor
            if local < 0:
                local = Fraction(0, 1)
            if local > span:
                local = span
            source = clip.source_in.seconds + local * clip.rate
            return RationalTime.from_seconds(source), clip
        cursor = next_cursor
    source = last[2].source_in.seconds + (last[1] - last[0]) * last[2].rate
    return RationalTime.from_seconds(source), last[2]


def _iter_clips(timeline: Timeline) -> list[Clip]:
    clips: list[Clip] = []
    for track in timeline.tracks:
        clips.extend(track.clips)
    return clips


def _overlap(lo: Fraction, hi: Fraction, start: Fraction, end: Fraction) -> tuple[Fraction, Fraction] | None:
    a = start if start > lo else lo
    b = end if end < hi else hi
    if b > a:
        return a, b
    return None


def _clip_media(project: Project, clip: Clip) -> Path:
    if not clip.media_id:
        raise EditError("NOT_READY", "no media on project — run oe ingest first")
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
