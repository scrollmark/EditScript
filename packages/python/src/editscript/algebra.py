"""Immutable timeline mutation algebra (spec §4.6)."""

from collections.abc import Callable
from dataclasses import replace
from fractions import Fraction
from typing import Literal

from editscript.errors import EditError
from editscript.time import RationalTime
from editscript.timeline import Clip, Timeline, Track


def assert_constant_speed(clip: Clip) -> None:
    if clip.rate <= 0:
        raise EditError("CONSTRAINT", f"clip {clip.id!r} rate must be positive")
    expected = (clip.source_out.seconds - clip.source_in.seconds) / clip.rate
    if clip.duration.seconds != expected:
        raise EditError(
            "CONSTRAINT",
            f"clip {clip.id!r} duration is not (source_out - source_in) / rate",
        )


def _rt(seconds: Fraction) -> RationalTime:
    return RationalTime.from_seconds(seconds)


def _end(clip: Clip) -> Fraction:
    return clip.start.seconds + clip.duration.seconds


def _find_clip(timeline: Timeline, clip_id: str) -> tuple[int, int, Clip]:
    for track_index, track in enumerate(timeline.tracks):
        for clip_index, clip in enumerate(track.clips):
            if clip.id == clip_id:
                return track_index, clip_index, clip
    raise EditError("UNRESOLVED_ENTITY", f"clip {clip_id!r} not found")


def _find_track(timeline: Timeline, track_id: str) -> int:
    for track_index, track in enumerate(timeline.tracks):
        if track.id == track_id:
            return track_index
    raise EditError("UNRESOLVED_ENTITY", f"track {track_id!r} not found")


def _with_track_clips(timeline: Timeline, track_index: int, clips: list[Clip]) -> Timeline:
    tracks: list[Track] = []
    for index, track in enumerate(timeline.tracks):
        if index == track_index:
            tracks.append(Track(id=track.id, kind=track.kind, clips=list(clips)))
        else:
            tracks.append(Track(id=track.id, kind=track.kind, clips=list(track.clips)))
    return Timeline(fps=timeline.fps, tracks=tracks)


def _map_clip(timeline: Timeline, clip_id: str, fn: Callable[[Clip], Clip]) -> Timeline:
    track_index, clip_index, clip = _find_clip(timeline, clip_id)
    new_clips = list(timeline.tracks[track_index].clips)
    new_clips[clip_index] = fn(clip)
    return _with_track_clips(timeline, track_index, new_clips)


def _shift_at_or_after(clips: list[Clip], threshold: Fraction, delta: Fraction) -> list[Clip]:
    shifted: list[Clip] = []
    for clip in clips:
        if clip.start.seconds >= threshold:
            shifted.append(replace(clip, start=_rt(clip.start.seconds + delta)))
        else:
            shifted.append(clip)
    return shifted


def _reject_negative_source(source_in: Fraction, source_out: Fraction, op: str) -> None:
    if source_in < 0 or source_out < source_in:
        raise EditError("CONSTRAINT", f"{op} would make source window negative")


def child_clip_id(parent_id: str, index: int) -> str:
    return f"{parent_id}.{index}"


def split(timeline: Timeline, clip_id: str, at: RationalTime) -> Timeline:
    track_index, clip_index, clip = _find_clip(timeline, clip_id)
    assert_constant_speed(clip)
    local = at.seconds - clip.start.seconds
    if local <= 0 or local >= clip.duration.seconds:
        raise EditError("CONSTRAINT", f"split time is not inside clip {clip_id!r}")
    left_duration = local
    right_duration = clip.duration.seconds - local
    left_source_out = clip.source_in.seconds + left_duration * clip.rate
    left = replace(
        clip,
        id=child_clip_id(clip.id, 1),
        duration=_rt(left_duration),
        source_out=_rt(left_source_out),
    )
    right = replace(
        clip,
        id=child_clip_id(clip.id, 2),
        start=at,
        duration=_rt(right_duration),
        source_in=_rt(left_source_out),
    )
    assert_constant_speed(left)
    assert_constant_speed(right)
    new_clips = list(timeline.tracks[track_index].clips)
    new_clips[clip_index : clip_index + 1] = [left, right]
    return _with_track_clips(timeline, track_index, new_clips)


def trim(
    timeline: Timeline,
    clip_id: str,
    edge: Literal["head", "tail"],
    delta: RationalTime,
    ripple: bool = False,
) -> Timeline:
    if edge not in ("head", "tail"):
        raise EditError("CONSTRAINT", f"invalid trim edge: {edge!r}")
    track_index, clip_index, clip = _find_clip(timeline, clip_id)
    assert_constant_speed(clip)
    new_duration = clip.duration.seconds + delta.seconds
    if new_duration <= 0:
        raise EditError("CONSTRAINT", f"trim would make clip {clip_id!r} duration negative")

    original_end = _end(clip)
    if edge == "tail":
        new_source_out = clip.source_out.seconds + delta.seconds * clip.rate
        _reject_negative_source(clip.source_in.seconds, new_source_out, "trim")
        trimmed = replace(clip, duration=_rt(new_duration), source_out=_rt(new_source_out))
        start_unchanged = True
    else:
        new_source_in = clip.source_in.seconds - delta.seconds * clip.rate
        _reject_negative_source(new_source_in, clip.source_out.seconds, "trim")
        if ripple:
            trimmed = replace(clip, duration=_rt(new_duration), source_in=_rt(new_source_in))
            start_unchanged = True
        else:
            new_start = clip.start.seconds - delta.seconds
            if new_start < 0:
                raise EditError("CONSTRAINT", "trim would make timeline start negative")
            trimmed = replace(
                clip,
                start=_rt(new_start),
                duration=_rt(new_duration),
                source_in=_rt(new_source_in),
            )
            start_unchanged = False

    assert_constant_speed(trimmed)
    new_clips = list(timeline.tracks[track_index].clips)
    new_clips[clip_index] = trimmed
    if ripple and start_unchanged:
        new_clips = _shift_at_or_after(new_clips, original_end, delta.seconds)
    return _with_track_clips(timeline, track_index, new_clips)


def delete_clip(timeline: Timeline, clip_id: str, ripple: bool = False) -> Timeline:
    track_index, _clip_index, clip = _find_clip(timeline, clip_id)
    remaining = [c for c in timeline.tracks[track_index].clips if c.id != clip_id]
    if ripple:
        remaining = _shift_at_or_after(remaining, _end(clip), -clip.duration.seconds)
    return _with_track_clips(timeline, track_index, remaining)


def insert_clip(timeline: Timeline, clip: Clip, track_id: str, at: RationalTime) -> Timeline:
    track_index = _find_track(timeline, track_id)
    current = timeline
    for existing in list(current.tracks[track_index].clips):
        start = existing.start.seconds
        end = _end(existing)
        if start < at.seconds < end:
            current = split(current, existing.id, at)
            break
    track_index = _find_track(current, track_id)
    placed = replace(clip, track=track_id, start=at)
    assert_constant_speed(placed)
    shifted = _shift_at_or_after(list(current.tracks[track_index].clips), at.seconds, placed.duration.seconds)
    shifted.append(placed)
    shifted.sort(key=lambda item: item.start.seconds)
    return _with_track_clips(current, track_index, shifted)


def overwrite_clip(timeline: Timeline, clip: Clip, track_id: str, at: RationalTime) -> Timeline:
    track_index = _find_track(timeline, track_id)
    placed = replace(clip, track=track_id, start=at)
    assert_constant_speed(placed)
    ov_start = at.seconds
    ov_end = at.seconds + placed.duration.seconds
    new_clips: list[Clip] = []
    for existing in timeline.tracks[track_index].clips:
        ex_start = existing.start.seconds
        ex_end = _end(existing)
        if ex_end <= ov_start or ex_start >= ov_end:
            new_clips.append(existing)
            continue
        if ex_start < ov_start:
            left_duration = ov_start - ex_start
            left_source_out = existing.source_in.seconds + left_duration * existing.rate
            left = replace(
                existing,
                id=child_clip_id(existing.id, 1),
                duration=_rt(left_duration),
                source_out=_rt(left_source_out),
            )
            assert_constant_speed(left)
            new_clips.append(left)
        if ex_end > ov_end:
            right_duration = ex_end - ov_end
            right_source_in = existing.source_out.seconds - right_duration * existing.rate
            right = replace(
                existing,
                id=child_clip_id(existing.id, 2),
                start=_rt(ov_end),
                duration=_rt(right_duration),
                source_in=_rt(right_source_in),
            )
            assert_constant_speed(right)
            new_clips.append(right)
    new_clips.append(placed)
    new_clips.sort(key=lambda item: item.start.seconds)
    return _with_track_clips(timeline, track_index, new_clips)


def slip(timeline: Timeline, clip_id: str, delta: RationalTime) -> Timeline:
    def apply(clip: Clip) -> Clip:
        assert_constant_speed(clip)
        new_source_in = clip.source_in.seconds + delta.seconds
        new_source_out = clip.source_out.seconds + delta.seconds
        _reject_negative_source(new_source_in, new_source_out, "slip")
        slipped = replace(clip, source_in=_rt(new_source_in), source_out=_rt(new_source_out))
        assert_constant_speed(slipped)
        return slipped

    return _map_clip(timeline, clip_id, apply)


def roll(timeline: Timeline, left_id: str, right_id: str, delta: RationalTime) -> Timeline:
    left_track, left_index, left = _find_clip(timeline, left_id)
    right_track, right_index, right = _find_clip(timeline, right_id)
    if left_track != right_track:
        raise EditError("CONSTRAINT", "roll requires clips on the same track")
    assert_constant_speed(left)
    assert_constant_speed(right)
    if _end(left) != right.start.seconds:
        raise EditError("CONSTRAINT", "roll requires adjacent clips")
    new_left_duration = left.duration.seconds + delta.seconds
    new_right_duration = right.duration.seconds - delta.seconds
    if new_left_duration <= 0 or new_right_duration <= 0:
        raise EditError("CONSTRAINT", "roll would make a clip duration negative")
    new_left_source_out = left.source_out.seconds + delta.seconds * left.rate
    new_right_source_in = right.source_in.seconds + delta.seconds * right.rate
    _reject_negative_source(left.source_in.seconds, new_left_source_out, "roll")
    _reject_negative_source(new_right_source_in, right.source_out.seconds, "roll")
    new_left = replace(left, duration=_rt(new_left_duration), source_out=_rt(new_left_source_out))
    new_right = replace(
        right,
        start=_rt(right.start.seconds + delta.seconds),
        duration=_rt(new_right_duration),
        source_in=_rt(new_right_source_in),
    )
    assert_constant_speed(new_left)
    assert_constant_speed(new_right)
    new_clips = list(timeline.tracks[left_track].clips)
    new_clips[left_index] = new_left
    new_clips[right_index] = new_right
    return _with_track_clips(timeline, left_track, new_clips)


def slide(timeline: Timeline, clip_id: str, delta: RationalTime) -> Timeline:
    track_index, _clip_index, mid = _find_clip(timeline, clip_id)
    assert_constant_speed(mid)
    prev: Clip | None = None
    nxt: Clip | None = None
    for clip in timeline.tracks[track_index].clips:
        if clip.id == clip_id:
            continue
        if _end(clip) == mid.start.seconds:
            prev = clip
        if clip.start.seconds == _end(mid):
            nxt = clip
    if prev is None or nxt is None:
        raise EditError("CONSTRAINT", f"slide requires neighbors on both sides of {clip_id!r}")
    assert_constant_speed(prev)
    assert_constant_speed(nxt)
    new_mid_start = mid.start.seconds + delta.seconds
    new_mid_end = new_mid_start + mid.duration.seconds
    new_prev_duration = new_mid_start - prev.start.seconds
    new_next_duration = _end(nxt) - new_mid_end
    if new_prev_duration <= 0 or new_next_duration <= 0:
        raise EditError("CONSTRAINT", "slide would make a neighbor duration negative")
    new_prev_source_out = prev.source_in.seconds + new_prev_duration * prev.rate
    new_next_source_in = nxt.source_out.seconds - new_next_duration * nxt.rate
    _reject_negative_source(prev.source_in.seconds, new_prev_source_out, "slide")
    _reject_negative_source(new_next_source_in, nxt.source_out.seconds, "slide")
    new_prev = replace(prev, duration=_rt(new_prev_duration), source_out=_rt(new_prev_source_out))
    new_mid = replace(mid, start=_rt(new_mid_start))
    new_next = replace(
        nxt,
        start=_rt(new_mid_end),
        duration=_rt(new_next_duration),
        source_in=_rt(new_next_source_in),
    )
    assert_constant_speed(new_prev)
    assert_constant_speed(new_mid)
    assert_constant_speed(new_next)
    replacements = {prev.id: new_prev, mid.id: new_mid, nxt.id: new_next}
    new_clips = [replacements.get(clip.id, clip) for clip in timeline.tracks[track_index].clips]
    return _with_track_clips(timeline, track_index, new_clips)
