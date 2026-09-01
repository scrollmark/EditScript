from fractions import Fraction

import pytest

from editscript.algebra import (
    assert_constant_speed,
    delete_clip,
    insert_clip,
    overwrite_clip,
    roll,
    slide,
    slip,
    split,
    trim,
)
from editscript.errors import EditError
from editscript.time import RationalTime
from editscript.timeline import Clip, Timeline, Track


def _clip(cid: str, start: int, dur: int, src: int = 0) -> Clip:
    s = RationalTime.from_seconds(Fraction(start, 1))
    d = RationalTime.from_seconds(Fraction(dur, 1))
    si = RationalTime.from_seconds(Fraction(src, 1))
    return Clip(cid, "V1", s, d, si, RationalTime(si.seconds + d.seconds))


def _tl(*clips: Clip) -> Timeline:
    return Timeline(Fraction(30, 1), [Track(id="V1", kind="video", clips=list(clips))])


def test_split_preserves_source() -> None:
    tl = _tl(_clip("a", 0, 10, 0))
    out = split(tl, "a", RationalTime.from_seconds(Fraction(4, 1)))
    clips = out.tracks[0].clips
    assert len(clips) == 2
    assert clips[0].duration.seconds + clips[1].duration.seconds == Fraction(10, 1)
    assert clips[0].source_out.seconds == clips[1].source_in.seconds


def test_slip_preserves_position_and_duration() -> None:
    tl = _tl(_clip("a", 5, 4, 10))
    out = slip(tl, "a", RationalTime.from_seconds(Fraction(2, 1)))
    c = out.tracks[0].clips[0]
    assert c.start.seconds == Fraction(5, 1)
    assert c.duration.seconds == Fraction(4, 1)
    assert c.source_in.seconds == Fraction(12, 1)


def test_roll_preserves_pair_duration() -> None:
    tl = _tl(_clip("a", 0, 5, 0), _clip("b", 5, 5, 20))
    before = Fraction(10, 1)
    out = roll(tl, "a", "b", RationalTime.from_seconds(Fraction(1, 1)))
    assert out.sequence_duration().seconds == before


def test_insert_grows_sequence() -> None:
    tl = _tl(_clip("a", 0, 5), _clip("b", 5, 5))
    extra = _clip("c", 0, 2)
    out = insert_clip(tl, extra, "V1", RationalTime.from_seconds(Fraction(5, 1)))
    assert out.sequence_duration().seconds == Fraction(12, 1)


def test_overwrite_does_not_grow() -> None:
    tl = _tl(_clip("a", 0, 10))
    extra = _clip("c", 0, 2)
    out = overwrite_clip(tl, extra, "V1", RationalTime.from_seconds(Fraction(4, 1)))
    assert out.sequence_duration().seconds == Fraction(10, 1)


def test_extract_closes_gap() -> None:
    tl = _tl(_clip("a", 0, 4), _clip("b", 4, 4), _clip("c", 8, 4))
    out = delete_clip(tl, "b", ripple=True)
    assert [c.id for c in out.tracks[0].clips] == ["a", "c"]
    assert out.tracks[0].clips[1].start.seconds == Fraction(4, 1)


def test_lift_leaves_gap() -> None:
    tl = _tl(_clip("a", 0, 4), _clip("b", 4, 4), _clip("c", 8, 4))
    out = delete_clip(tl, "b", ripple=False)
    assert [c.id for c in out.tracks[0].clips] == ["a", "c"]
    assert out.tracks[0].clips[1].start.seconds == Fraction(8, 1)
    assert out.sequence_duration().seconds == Fraction(12, 1)


def test_trim_tail_lengthens() -> None:
    tl = _tl(_clip("a", 0, 10, 0))
    out = trim(tl, "a", "tail", RationalTime.from_seconds(Fraction(2, 1)), ripple=False)
    c = out.tracks[0].clips[0]
    assert c.start.seconds == Fraction(0, 1)
    assert c.duration.seconds == Fraction(12, 1)
    assert c.source_in.seconds == Fraction(0, 1)
    assert c.source_out.seconds == Fraction(12, 1)


def test_trim_head_lengthens_when_media_allows() -> None:
    tl = _tl(_clip("a", 5, 4, 5))
    out = trim(tl, "a", "head", RationalTime.from_seconds(Fraction(2, 1)), ripple=False)
    c = out.tracks[0].clips[0]
    assert c.start.seconds == Fraction(3, 1)
    assert c.duration.seconds == Fraction(6, 1)
    assert c.source_in.seconds == Fraction(3, 1)
    assert c.source_out.seconds == Fraction(9, 1)


def test_trim_head_negative_source_raises() -> None:
    tl = _tl(_clip("a", 0, 10, 0))
    with pytest.raises(EditError) as exc_info:
        trim(tl, "a", "head", RationalTime.from_seconds(Fraction(1, 1)), ripple=False)
    assert exc_info.value.code == "CONSTRAINT"


def test_ripple_trim_moves_later_clips() -> None:
    tl = _tl(_clip("a", 0, 5, 0), _clip("b", 5, 5, 20))
    out = trim(tl, "a", "tail", RationalTime.from_seconds(Fraction(-2, 1)), ripple=True)
    clips = out.tracks[0].clips
    assert clips[0].duration.seconds == Fraction(3, 1)
    assert clips[1].start.seconds == Fraction(3, 1)
    assert clips[1].duration.seconds == Fraction(5, 1)
    assert out.sequence_duration().seconds == Fraction(8, 1)


def test_slide_preserves_outer_edges() -> None:
    tl = _tl(_clip("a", 0, 5, 0), _clip("b", 5, 4, 10), _clip("c", 9, 5, 20))
    out = slide(tl, "b", RationalTime.from_seconds(Fraction(1, 1)))
    clips = out.tracks[0].clips
    assert clips[0].start.seconds == Fraction(0, 1)
    assert clips[2].start.seconds + clips[2].duration.seconds == Fraction(14, 1)
    assert clips[1].start.seconds == Fraction(6, 1)
    assert clips[1].duration.seconds == Fraction(4, 1)
    assert clips[1].source_in.seconds == Fraction(10, 1)
    assert clips[0].duration.seconds == Fraction(6, 1)
    assert clips[2].start.seconds == Fraction(10, 1)
    assert clips[2].duration.seconds == Fraction(4, 1)
    assert out.sequence_duration().seconds == Fraction(14, 1)


def test_algebra_does_not_mutate_input() -> None:
    original = _tl(_clip("a", 0, 10, 0))
    split(original, "a", RationalTime.from_seconds(Fraction(4, 1)))
    assert len(original.tracks[0].clips) == 1
    assert original.tracks[0].clips[0].id == "a"
    assert original.tracks[0].clips[0].duration.seconds == Fraction(10, 1)


def test_assert_constant_speed() -> None:
    ok = _clip("a", 0, 10, 0)
    assert_constant_speed(ok)
    bad = Clip(
        "b",
        "V1",
        RationalTime.from_seconds(Fraction(0, 1)),
        RationalTime.from_seconds(Fraction(5, 1)),
        RationalTime.from_seconds(Fraction(0, 1)),
        RationalTime.from_seconds(Fraction(10, 1)),
    )
    with pytest.raises(EditError) as exc_info:
        assert_constant_speed(bad)
    assert exc_info.value.code == "CONSTRAINT"


def test_split_mints_dotted_child_ids() -> None:
    tl = _tl(_clip("clip-0", 0, 10, 0))
    out = split(tl, "clip-0", RationalTime.from_seconds(Fraction(4, 1)))
    clips = out.tracks[0].clips
    assert [clip.id for clip in clips] == ["clip-0.1", "clip-0.2"]
    nested = split(out, "clip-0.1", RationalTime.from_seconds(Fraction(2, 1)))
    assert [clip.id for clip in nested.tracks[0].clips] == ["clip-0.1.1", "clip-0.1.2", "clip-0.2"]


def test_overwrite_leftovers_use_dotted_ids() -> None:
    tl = _tl(_clip("clip-0", 0, 10, 0))
    extra = _clip("c", 0, 2)
    out = overwrite_clip(tl, extra, "V1", RationalTime.from_seconds(Fraction(4, 1)))
    ids = [clip.id for clip in out.tracks[0].clips]
    assert "clip-0.1" in ids
    assert "clip-0.2" in ids
    assert "c" in ids
    assert not any("__l" in clip_id or "__r" in clip_id for clip_id in ids)
