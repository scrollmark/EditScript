"""Compare programs by lowering them from the ingest baseline."""

from __future__ import annotations

from fractions import Fraction

from editscript.ast import Script
from editscript.lower import lower
from editscript.project import Project, resolve_baseline, time_to_json
from editscript.time import RationalTime
from editscript.timeline import Clip, Timeline


def diff_scripts(project: Project, ours: Script, theirs: Script | None) -> dict[str, object]:
    baseline = resolve_baseline(project, persist=False)
    ours_timeline, _journal = lower(ours, baseline, project.index)
    if theirs is None:
        return {
            "ok": True,
            "baseline": _summary(baseline),
            "program": _summary(ours_timeline),
            "ours": None,
            "theirs": None,
            "changes": _sweep(_intervals(baseline), _intervals(ours_timeline), two_file=False),
        }
    theirs_timeline, _ignored = lower(theirs, baseline, project.index)
    return {
        "ok": True,
        "baseline": _summary(baseline),
        "program": None,
        "ours": _summary(ours_timeline),
        "theirs": _summary(theirs_timeline),
        "changes": _sweep(_intervals(ours_timeline), _intervals(theirs_timeline), two_file=True),
    }


def _summary(timeline: Timeline) -> dict[str, object]:
    clips: list[dict[str, object]] = []
    for clip in _video_clips(timeline):
        clips.append(
            {
                "id": clip.id,
                "source_in": time_to_json(clip.source_in),
                "source_out": time_to_json(clip.source_out),
            }
        )
    return {"duration": time_to_json(timeline.sequence_duration()), "clips": clips}


def _video_clips(timeline: Timeline) -> list[Clip]:
    clips: list[Clip] = []
    for track in timeline.tracks:
        if track.kind != "video":
            continue
        clips.extend(track.clips)
    clips.sort(key=lambda clip: clip.start.seconds)
    return clips


def _intervals(timeline: Timeline) -> list[tuple[Fraction, Fraction]]:
    raw = [(clip.source_in.seconds, clip.source_out.seconds) for clip in _video_clips(timeline)]
    if not raw:
        return []
    ordered = sorted(raw, key=lambda item: (item[0], item[1]))
    merged: list[tuple[Fraction, Fraction]] = [ordered[0]]
    for start, end in ordered[1:]:
        prev_start, prev_end = merged[-1]
        if start <= prev_end:
            merged[-1] = (prev_start, prev_end if prev_end > end else end)
        else:
            merged.append((start, end))
    return merged


def _covers(intervals: list[tuple[Fraction, Fraction]], start: Fraction, end: Fraction) -> bool:
    mid = (start + end) / 2
    for lo, hi in intervals:
        if lo <= mid < hi:
            return True
    return False


def _sweep(
    left: list[tuple[Fraction, Fraction]],
    right: list[tuple[Fraction, Fraction]],
    *,
    two_file: bool,
) -> list[dict[str, object]]:
    points: set[Fraction] = set()
    for start, end in left + right:
        points.add(start)
        points.add(end)
    ordered = sorted(points)
    rows: list[dict[str, object]] = []
    for index in range(len(ordered) - 1):
        start = ordered[index]
        end = ordered[index + 1]
        if end <= start:
            continue
        in_left = _covers(left, start, end)
        in_right = _covers(right, start, end)
        kind: str | None
        if two_file:
            if in_left and not in_right:
                kind = "only_ours"
            elif in_right and not in_left:
                kind = "only_theirs"
            else:
                kind = None
        else:
            if in_right:
                kind = "keep"
            elif in_left:
                kind = "drop"
            else:
                kind = None
        if kind is None:
            continue
        rows.append(
            {
                "kind": kind,
                "source_in": time_to_json(RationalTime.from_seconds(start)),
                "source_out": time_to_json(RationalTime.from_seconds(end)),
            }
        )
    return rows
