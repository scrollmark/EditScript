"""Lower EditScript verbs through the mutation algebra (spec §4.6)."""

from __future__ import annotations

from fractions import Fraction

from editscript.algebra import delete_clip, split
from editscript.ast import Constraint, Op, Script, Selector
from editscript.errors import EditError
from editscript.index import Index, Word, resolve
from editscript.time import RationalTime
from editscript.timeline import Clip, Timeline

_STRUCTURE_OPS: frozenset[str] = frozenset({"remove", "cut"})
_RECORDED_OPS: frozenset[str] = frozenset({"caption", "peek", "render"})
_SUPPORTED_OPS: frozenset[str] = _STRUCTURE_OPS | _RECORDED_OPS


def lower(
    script: Script,
    timeline: Timeline,
    index: Index,
) -> tuple[Timeline, list[dict[str, object]]]:
    _reject_unsupported(script)
    journal: list[dict[str, object]] = []
    current = timeline
    scope = _scope_range(script, index, timeline)
    for op in script.ops:
        current = _apply_op(op, current, index, scope, journal)
    _assert_preserve(script.constraints, current, index)
    return current, journal


def _reject_unsupported(script: Script) -> None:
    no_genmedia = any(constraint.name == "no-genmedia" for constraint in script.constraints)
    for op in script.ops:
        if op.op == "generate":
            if no_genmedia:
                raise EditError("CONSTRAINT", "!no-genmedia forbids /generate")
            raise EditError("SPEND_REQUIRED", "no plugin registered")
        if op.op not in _SUPPORTED_OPS:
            raise EditError("UNSUPPORTED_OP", f"unsupported verb: {op.op}")


def _apply_op(
    op: Op,
    timeline: Timeline,
    index: Index,
    scope: tuple[RationalTime, RationalTime] | None,
    journal: list[dict[str, object]],
) -> Timeline:
    if op.op == "caption":
        journal.append(_caption_step(op))
        return timeline
    if op.op in _RECORDED_OPS:
        journal.append(_recorded_step(op))
        return timeline
    if op.op == "remove":
        ranges = _remove_ranges(op, index, scope, timeline)
        return _extract_ranges(timeline, ranges, journal)
    if op.op == "cut":
        keep = _selector_ranges(op.selector, index, scope, timeline)
        window = _cut_window(timeline, keep, scope)
        discarded = _complement(keep, window) if window is not None else []
        return _extract_ranges(timeline, discarded, journal, skip_missing=True)
    raise EditError("UNSUPPORTED_OP", f"unsupported verb: {op.op}")


def _recorded_step(op: Op) -> dict[str, object]:
    step: dict[str, object] = {"op": op.op}
    if op.selector is not None:
        step["selector"] = op.selector
    if op.params:
        step["params"] = dict(op.params)
    if op.placement is not None:
        step["placement"] = op.placement
    return step


def _caption_step(op: Op) -> dict[str, object]:
    step = _recorded_step(op)
    ignored: list[str] = []
    if op.selector is not None:
        ignored.append("selector")
    if "words" in op.params:
        ignored.append("words")
    if ignored:
        step["ignored"] = ignored
    return step


def _scope_range(
    script: Script,
    index: Index,
    timeline: Timeline,
) -> tuple[RationalTime, RationalTime] | None:
    if script.scope is None:
        return None
    ranges = resolve(index, script.scope, timeline)
    if not ranges:
        return None
    start = min(item[0].seconds for item in ranges)
    end = max(item[1].seconds for item in ranges)
    return RationalTime.from_seconds(start), RationalTime.from_seconds(end)


def _remove_ranges(
    op: Op,
    index: Index,
    scope: tuple[RationalTime, RationalTime] | None,
    timeline: Timeline,
) -> list[tuple[RationalTime, RationalTime]]:
    ranges: list[tuple[RationalTime, RationalTime]] = []
    if op.selector is not None:
        ranges.extend(resolve(index, op.selector, timeline))
    filler = op.params.get("filler")
    if filler is not None:
        ranges.extend(_filler_ranges(index, filler))
    return _intersect(_merge_ranges(ranges), scope)


def _selector_ranges(
    selector: Selector | None,
    index: Index,
    scope: tuple[RationalTime, RationalTime] | None,
    timeline: Timeline,
) -> list[tuple[RationalTime, RationalTime]]:
    if selector is None:
        return []
    return _intersect(_merge_ranges(resolve(index, selector, timeline)), scope)


def _filler_ranges(index: Index, filler: object) -> list[tuple[RationalTime, RationalTime]]:
    names = _filler_names(filler)
    ranges: list[tuple[RationalTime, RationalTime]] = []
    for word in index.words:
        if word.text.lower() in names:
            ranges.append((word.start, word.end))
    return ranges


def _filler_names(filler: object) -> set[str]:
    if isinstance(filler, str):
        return {filler.lower()}
    if isinstance(filler, list):
        names: set[str] = set()
        for item in filler:
            if isinstance(item, str):
                names.add(item.lower())
        return names
    return set()


def _cut_window(
    timeline: Timeline,
    keep: list[tuple[RationalTime, RationalTime]],
    scope: tuple[RationalTime, RationalTime] | None,
) -> tuple[RationalTime, RationalTime] | None:
    if scope is not None:
        return scope
    clips: list[Clip] = []
    for start, end in keep:
        clips.extend(_clips_overlapping_source(timeline, start.seconds, end.seconds))
    if not clips:
        return None
    lo = min(clip.source_in.seconds for clip in clips)
    hi = max(clip.source_out.seconds for clip in clips)
    return RationalTime.from_seconds(lo), RationalTime.from_seconds(hi)


def _complement(
    keep: list[tuple[RationalTime, RationalTime]],
    window: tuple[RationalTime, RationalTime],
) -> list[tuple[RationalTime, RationalTime]]:
    lo, hi = window[0].seconds, window[1].seconds
    discarded: list[tuple[RationalTime, RationalTime]] = []
    cursor = lo
    for start, end in _merge_ranges(keep):
        a = max(start.seconds, lo)
        b = min(end.seconds, hi)
        if a > cursor:
            discarded.append((RationalTime.from_seconds(cursor), RationalTime.from_seconds(a)))
        if b > cursor:
            cursor = b
    if cursor < hi:
        discarded.append((RationalTime.from_seconds(cursor), RationalTime.from_seconds(hi)))
    return discarded


def _extract_ranges(
    timeline: Timeline,
    ranges: list[tuple[RationalTime, RationalTime]],
    journal: list[dict[str, object]],
    *,
    skip_missing: bool = False,
) -> Timeline:
    current = timeline
    for start, end in reversed(_merge_ranges(ranges)):
        current = _extract_span(current, start, end, journal, skip_missing=skip_missing)
    return current


def _extract_span(
    timeline: Timeline,
    start: RationalTime,
    end: RationalTime,
    journal: list[dict[str, object]],
    *,
    skip_missing: bool = False,
) -> Timeline:
    if end.seconds <= start.seconds:
        return timeline
    clips = _clips_overlapping_source(timeline, start.seconds, end.seconds)
    if not clips:
        if skip_missing:
            return timeline
        raise EditError(
            "CONSTRAINT",
            f"range {start.seconds}..{end.seconds} has no source overlap on the current timeline",
        )
    current = timeline
    ordered = sorted(clips, key=lambda clip: clip.start.seconds, reverse=True)
    for clip in ordered:
        live = _clip_by_id(current, clip.id)
        tl_start, tl_end = _range_on_clip(live, start.seconds, end.seconds)
        if tl_end <= tl_start:
            continue
        current = _extract_clip_span(current, live, tl_start, tl_end, journal)
    return current


def _extract_clip_span(
    timeline: Timeline,
    clip: Clip,
    tl_start: Fraction,
    tl_end: Fraction,
    journal: list[dict[str, object]],
) -> Timeline:
    clip_start = clip.start.seconds
    clip_end = _clip_end(clip)
    current = timeline
    current_id = clip.id
    track_id = clip.track
    if clip_start < tl_start < clip_end:
        at = RationalTime.from_seconds(tl_start)
        current = split(current, current_id, at)
        journal.append({"op": "split", "clip_id": current_id, "at": at})
        current_id = _clip_id_starting_at(current, track_id, tl_start)
        clip_start = tl_start
    if clip_start < tl_end < clip_end:
        at = RationalTime.from_seconds(tl_end)
        current = split(current, current_id, at)
        journal.append({"op": "split", "clip_id": current_id, "at": at})
    delete_id = _clip_id_starting_at(current, track_id, clip_start)
    current = delete_clip(current, delete_id, ripple=True)
    journal.append({"op": "delete", "clip_id": delete_id, "ripple": True})
    return current


def _range_on_clip(clip: Clip, start: Fraction, end: Fraction) -> tuple[Fraction, Fraction]:
    src_overlap = _overlap(clip.source_in.seconds, clip.source_out.seconds, start, end)
    if src_overlap is None:
        return clip.start.seconds, clip.start.seconds
    a, b = src_overlap
    tl_a = clip.start.seconds + (a - clip.source_in.seconds) / clip.rate
    tl_b = clip.start.seconds + (b - clip.source_in.seconds) / clip.rate
    return tl_a, tl_b


def _clip_id_starting_at(timeline: Timeline, track_id: str, start: Fraction) -> str:
    for clip in _iter_clips(timeline):
        if clip.track == track_id and clip.start.seconds == start:
            return clip.id
    raise EditError("UNRESOLVED_ENTITY", f"no clip on {track_id!r} starting at {start}")


def _clip_by_id(timeline: Timeline, clip_id: str) -> Clip:
    for clip in _iter_clips(timeline):
        if clip.id == clip_id:
            return clip
    raise EditError("UNRESOLVED_ENTITY", f"clip {clip_id!r} not found")


def _clips_overlapping_source(timeline: Timeline, start: Fraction, end: Fraction) -> list[Clip]:
    clips: list[Clip] = []
    for clip in _iter_clips(timeline):
        if _overlap_len(clip.source_in.seconds, clip.source_out.seconds, start, end) > 0:
            clips.append(clip)
    return clips


def _assert_preserve(constraints: list[Constraint], timeline: Timeline, index: Index) -> None:
    for constraint in constraints:
        if constraint.name != "preserve" or constraint.target is None:
            continue
        for start, end in resolve(index, constraint.target, timeline):
            words = _words_overlapping(index, start, end)
            if words:
                for word in words:
                    if not _source_covers(timeline, word.start.seconds, word.end.seconds):
                        raise EditError(
                            "CONSTRAINT",
                            f"!preserve dropped spoken content in {start.seconds}..{end.seconds}",
                        )
                continue
            if not _source_overlaps(timeline, start.seconds, end.seconds):
                raise EditError(
                    "CONSTRAINT",
                    f"!preserve range {start.seconds}..{end.seconds} no longer exists",
                )


def _words_overlapping(index: Index, start: RationalTime, end: RationalTime) -> list[Word]:
    return [
        word
        for word in index.words
        if word.end.seconds > start.seconds and word.start.seconds < end.seconds
    ]


def _source_covers(timeline: Timeline, start: Fraction, end: Fraction) -> bool:
    remaining = end - start
    if remaining <= 0:
        return True
    covered = Fraction(0)
    for clip in _iter_clips(timeline):
        overlap = _overlap_len(clip.source_in.seconds, clip.source_out.seconds, start, end)
        covered += overlap
    return covered >= remaining


def _source_overlaps(timeline: Timeline, start: Fraction, end: Fraction) -> bool:
    for clip in _iter_clips(timeline):
        if _overlap_len(clip.source_in.seconds, clip.source_out.seconds, start, end) > 0:
            return True
    return False


def _merge_ranges(
    ranges: list[tuple[RationalTime, RationalTime]],
) -> list[tuple[RationalTime, RationalTime]]:
    if not ranges:
        return []
    ordered = sorted(ranges, key=lambda item: (item[0].seconds, item[1].seconds))
    merged: list[tuple[RationalTime, RationalTime]] = [ordered[0]]
    for start, end in ordered[1:]:
        prev_start, prev_end = merged[-1]
        if start.seconds <= prev_end.seconds:
            later = end if end.seconds > prev_end.seconds else prev_end
            merged[-1] = (prev_start, later)
        else:
            merged.append((start, end))
    return merged


def _intersect(
    ranges: list[tuple[RationalTime, RationalTime]],
    scope: tuple[RationalTime, RationalTime] | None,
) -> list[tuple[RationalTime, RationalTime]]:
    if scope is None:
        return ranges
    lo, hi = scope[0].seconds, scope[1].seconds
    clipped: list[tuple[RationalTime, RationalTime]] = []
    for start, end in ranges:
        a = max(start.seconds, lo)
        b = min(end.seconds, hi)
        if b > a:
            clipped.append((RationalTime.from_seconds(a), RationalTime.from_seconds(b)))
    return clipped


def _iter_clips(timeline: Timeline) -> list[Clip]:
    clips: list[Clip] = []
    for track in timeline.tracks:
        clips.extend(track.clips)
    return clips


def _clip_end(clip: Clip) -> Fraction:
    return clip.start.seconds + clip.duration.seconds


def _overlap(lo: Fraction, hi: Fraction, start: Fraction, end: Fraction) -> tuple[Fraction, Fraction] | None:
    a = start if start > lo else lo
    b = end if end < hi else hi
    if b > a:
        return a, b
    return None


def _overlap_len(lo: Fraction, hi: Fraction, start: Fraction, end: Fraction) -> Fraction:
    overlap = _overlap(lo, hi, start, end)
    if overlap is None:
        return Fraction(0)
    return overlap[1] - overlap[0]
