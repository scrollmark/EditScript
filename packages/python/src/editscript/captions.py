"""Map kept source words onto the timeline and write SRT."""

from __future__ import annotations

from fractions import Fraction
from pathlib import Path

from editscript.index import Index, Word
from editscript.time import RationalTime
from editscript.timeline import Clip, Timeline


def cues_from_index(index: Index, timeline: Timeline) -> list[tuple[RationalTime, RationalTime, str]]:
    cues: list[tuple[RationalTime, RationalTime, str]] = []
    for word in index.words:
        for clip in _video_clips(timeline):
            cue = _word_on_clip(word, clip)
            if cue is not None:
                cues.append(cue)
    cues.sort(key=lambda item: (item[0].seconds, item[1].seconds, item[2]))
    return cues


def write_srt(cues: list[tuple[RationalTime, RationalTime, str]], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    blocks: list[str] = []
    for index, (start, end, text) in enumerate(cues, start=1):
        blocks.append(f"{index}\n{_srt_stamp(start)} --> {_srt_stamp(end)}\n{text}\n")
    path.write_text("\n".join(blocks), encoding="utf-8")


def _video_clips(timeline: Timeline) -> list[Clip]:
    clips: list[Clip] = []
    for track in timeline.tracks:
        if track.kind != "video":
            continue
        clips.extend(track.clips)
    if clips:
        return clips
    for track in timeline.tracks:
        clips.extend(track.clips)
    return clips


def _word_on_clip(word: Word, clip: Clip) -> tuple[RationalTime, RationalTime, str] | None:
    overlap_start = word.start.seconds
    if clip.source_in.seconds > overlap_start:
        overlap_start = clip.source_in.seconds
    overlap_end = word.end.seconds
    if clip.source_out.seconds < overlap_end:
        overlap_end = clip.source_out.seconds
    if overlap_end <= overlap_start:
        return None
    return (
        RationalTime.from_seconds(_source_to_timeline(clip, overlap_start)),
        RationalTime.from_seconds(_source_to_timeline(clip, overlap_end)),
        word.text,
    )


def _source_to_timeline(clip: Clip, source: Fraction) -> Fraction:
    return clip.start.seconds + (source - clip.source_in.seconds) / clip.rate


def _srt_stamp(time: RationalTime) -> str:
    total_ms = time.seconds * 1000
    ms_total = total_ms.numerator // total_ms.denominator
    if ms_total < 0:
        ms_total = 0
    hours = ms_total // 3_600_000
    remainder = ms_total % 3_600_000
    minutes = remainder // 60_000
    remainder = remainder % 60_000
    seconds = remainder // 1000
    millis = remainder % 1000
    return f"{hours:02d}:{minutes:02d}:{seconds:02d},{millis:03d}"
