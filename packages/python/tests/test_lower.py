from fractions import Fraction
from pathlib import Path

import pytest

from editscript.errors import EditError
from editscript.index import Index, Word
from editscript.lower import lower
from editscript.parse import parse_oe
from editscript.time import RationalTime
from editscript.timeline import Clip, Timeline, Track


def _sec(n: int | Fraction) -> RationalTime:
    if isinstance(n, Fraction):
        return RationalTime.from_seconds(n)
    return RationalTime.from_seconds(Fraction(n, 1))


def _clip(cid: str, start: int, dur: int, *, media_id: str = "interview") -> Clip:
    return Clip(
        cid,
        "V1",
        _sec(start),
        _sec(dur),
        _sec(start),
        _sec(start + dur),
        media_id=media_id,
    )


def _talking_head() -> tuple[Timeline, Index]:
    words = [
        Word("hello", _sec(0), _sec(1), "c0"),
        Word("world", _sec(3), _sec(4), "c0"),
    ]
    idx = Index(
        words=words,
        markers={
            "intro": (_sec(0), _sec(4)),
            "hook": (_sec(0), _sec(1)),
        },
        clips={"interview": "a"},
        characters={"nikhil": "c0"},
    )
    clip = Clip(
        "a",
        "V1",
        _sec(0),
        _sec(4),
        _sec(0),
        _sec(4),
        media_id="interview",
    )
    tl = Timeline(Fraction(30, 1), [Track("V1", "video", [clip])])
    return tl, idx


def test_remove_pauses_extracts() -> None:
    words = [
        Word("hello", RationalTime.from_seconds(Fraction(0)), RationalTime.from_seconds(Fraction(1)), "c0"),
        Word("world", RationalTime.from_seconds(Fraction(3)), RationalTime.from_seconds(Fraction(4)), "c0"),
    ]
    idx = Index(words=words, markers={"intro": (RationalTime.from_seconds(Fraction(0)), RationalTime.from_seconds(Fraction(4)))}, clips={"interview": "a"}, characters={"nikhil": "c0"})
    clip = Clip("a", "V1", RationalTime.from_seconds(Fraction(0)), RationalTime.from_seconds(Fraction(4)), RationalTime.from_seconds(Fraction(0)), RationalTime.from_seconds(Fraction(4)), media_id="interview")
    tl = Timeline(Fraction(30, 1), [Track("V1", "video", [clip])])
    script = parse_oe("scope @intro\n/remove where pause > 400ms & speaker=@nikhil ripple\n")
    out, journal = lower(script, tl, idx)
    assert out.sequence_duration().seconds < Fraction(4, 1)
    assert any(step["op"] == "delete" for step in journal)


def test_remove_filler_extracts() -> None:
    words = [
        Word("hello", _sec(0), _sec(1), "c0"),
        Word("um", _sec(1), _sec(2), "c0"),
        Word("world", _sec(2), _sec(3), "c0"),
    ]
    idx = Index(
        words=words,
        markers={"intro": (_sec(0), _sec(3))},
        clips={"interview": "a"},
        characters={"nikhil": "c0"},
    )
    tl = Timeline(Fraction(30, 1), [Track("V1", "video", [_clip("a", 0, 3)])])
    script = parse_oe("/remove filler=[um, uh, like]\n")
    out, journal = lower(script, tl, idx)
    assert out.sequence_duration().seconds == Fraction(2, 1)
    assert any(step["op"] == "delete" for step in journal)
    remaining_source = [
        (clip.source_in.seconds, clip.source_out.seconds) for clip in out.tracks[0].clips
    ]
    assert remaining_source == [(Fraction(0, 1), Fraction(1, 1)), (Fraction(2, 1), Fraction(3, 1))]


def test_cut_keep_ranges_packs_remaining() -> None:
    tl, idx = _talking_head()
    script = parse_oe("/cut [1s..3s]\n")
    out, journal = lower(script, tl, idx)
    assert out.sequence_duration().seconds == Fraction(2, 1)
    assert any(step["op"] == "delete" for step in journal)
    clips = out.tracks[0].clips
    assert len(clips) == 1
    assert clips[0].source_in.seconds == Fraction(1, 1)
    assert clips[0].source_out.seconds == Fraction(3, 1)
    assert clips[0].start.seconds == Fraction(0, 1)


def test_caption_peek_render_are_recorded_not_executed() -> None:
    tl, idx = _talking_head()
    original_duration = tl.sequence_duration().seconds
    script = parse_oe("/caption @intro\n/peek @intro\n/render\n")
    out, journal = lower(script, tl, idx)
    assert out.sequence_duration().seconds == original_duration
    assert [step["op"] for step in journal] == ["caption", "peek", "render"]
    assert len(out.tracks[0].clips) == 1
    assert out.tracks[0].clips[0].id == "a"


def test_unsupported_op_raises() -> None:
    tl, idx = _talking_head()
    script = parse_oe("/music @intro\n")
    with pytest.raises(EditError) as exc_info:
        lower(script, tl, idx)
    assert exc_info.value.code == "UNSUPPORTED_OP"


def test_generate_with_no_genmedia_is_constraint() -> None:
    tl, idx = _talking_head()
    script = parse_oe("!no-genmedia\n/generate @intro\n")
    with pytest.raises(EditError) as exc_info:
        lower(script, tl, idx)
    assert exc_info.value.code == "CONSTRAINT"


def test_generate_without_plugin_is_spend_required() -> None:
    tl, idx = _talking_head()
    script = parse_oe("/generate @intro\n")
    with pytest.raises(EditError) as exc_info:
        lower(script, tl, idx)
    assert exc_info.value.code == "SPEND_REQUIRED"


def test_preserve_raises_when_target_removed() -> None:
    tl, idx = _talking_head()
    script = parse_oe("/cut [3s..4s]\n!preserve @hook\n")
    with pytest.raises(EditError) as exc_info:
        lower(script, tl, idx)
    assert exc_info.value.code == "CONSTRAINT"


def test_preserve_survives_pause_extract() -> None:
    tl, idx = _talking_head()
    script = parse_oe(
        "scope @intro\n/remove where pause > 400ms & speaker=@nikhil ripple\n!preserve @hook\n"
    )
    out, journal = lower(script, tl, idx)
    assert out.sequence_duration().seconds < Fraction(4, 1)
    assert any(step["op"] == "delete" for step in journal)


def test_reapply_remove_pauses_is_constraint() -> None:
    tl, idx = _talking_head()
    script = parse_oe(
        "scope @intro\n/remove where pause > 400ms & speaker=@nikhil ripple\n"
    )
    out, _journal = lower(script, tl, idx)
    remaining = [
        (clip.source_in.seconds, clip.source_out.seconds) for clip in out.tracks[0].clips
    ]
    assert remaining == [(Fraction(0, 1), Fraction(1, 1)), (Fraction(3, 1), Fraction(4, 1))]
    assert out.sequence_duration().seconds == Fraction(2, 1)
    with pytest.raises(EditError) as exc_info:
        lower(script, out, idx)
    assert exc_info.value.code == "CONSTRAINT"
    after = [
        (clip.source_in.seconds, clip.source_out.seconds) for clip in out.tracks[0].clips
    ]
    assert after == remaining


def test_remove_span_covers_every_overlapping_clip() -> None:
    clip_a = Clip("a", "V1", _sec(0), _sec(2), _sec(0), _sec(2), media_id="interview")
    clip_b = Clip("b", "V1", _sec(2), _sec(2), _sec(2), _sec(4), media_id="interview")
    tl = Timeline(Fraction(30, 1), [Track("V1", "video", [clip_a, clip_b])])
    idx = Index(words=[], markers={}, clips={}, characters={})
    script = parse_oe("/remove [1s..3s]\n")
    out, journal = lower(script, tl, idx)
    remaining = [
        (clip.source_in.seconds, clip.source_out.seconds) for clip in out.tracks[0].clips
    ]
    assert remaining == [(Fraction(0, 1), Fraction(1, 1)), (Fraction(3, 1), Fraction(4, 1))]
    assert out.sequence_duration().seconds == Fraction(2, 1)
    assert any(step["op"] == "delete" for step in journal)


def test_cut_known_clip_without_range_is_unresolved() -> None:
    tl, idx = _talking_head()
    script = parse_oe("/cut @interview\n")
    with pytest.raises(EditError) as exc_info:
        lower(script, tl, idx)
    assert exc_info.value.code == "UNRESOLVED_ENTITY"


def test_caption_journals_ignored_selector_and_words() -> None:
    tl, idx = _talking_head()
    script = parse_oe("/caption @intro words=1..2\n")
    out, journal = lower(script, tl, idx)
    assert out.tracks[0].clips[0].id == "a"
    assert journal[0]["op"] == "caption"
    assert journal[0]["ignored"] == ["selector", "words"]


def test_cut_two_islands_packs_both() -> None:
    clip = Clip(
        "clip-0",
        "V1",
        _sec(0),
        _sec(10),
        _sec(0),
        _sec(10),
        media_id="interview",
    )
    tl = Timeline(Fraction(30, 1), [Track("V1", "video", [clip])])
    idx = Index(words=[], markers={}, clips={"interview": "clip-0"}, characters={})
    script = parse_oe("/cut [1s..2s] [8s..10s]\n")
    out, journal = lower(script, tl, idx)
    assert out.sequence_duration().seconds == Fraction(3, 1)
    sources = [
        (item.source_in.seconds, item.source_out.seconds) for item in out.tracks[0].clips
    ]
    assert sources == [(Fraction(1, 1), Fraction(2, 1)), (Fraction(8, 1), Fraction(10, 1))]
    assert any(step["op"] == "delete" for step in journal)


def test_cut_tl_after_islands_skips_already_removed_hole() -> None:
    clip = Clip(
        "clip-0",
        "V1",
        _sec(0),
        _sec(10),
        _sec(0),
        _sec(10),
        media_id="interview",
    )
    tl = Timeline(Fraction(30, 1), [Track("V1", "video", [clip])])
    idx = Index(words=[], markers={}, clips={"interview": "clip-0"}, characters={})
    first, _journal = lower(parse_oe("/cut [1s..2s] [8s..10s]\n"), tl, idx)
    assert first.sequence_duration().seconds == Fraction(3, 1)
    second, _journal = lower(parse_oe("/cut [tl: 0s..3s]\n"), first, idx)
    assert second.sequence_duration().seconds == Fraction(3, 1)
    sources = [
        (item.source_in.seconds, item.source_out.seconds) for item in second.tracks[0].clips
    ]
    assert sources == [(Fraction(1, 1), Fraction(2, 1)), (Fraction(8, 1), Fraction(10, 1))]


def test_cut_tl_range_in_file_uses_timeline_clock() -> None:
    clip = Clip(
        "clip-0",
        "V1",
        _sec(0),
        _sec(4),
        _sec(8),
        _sec(12),
        media_id="interview",
    )
    tl = Timeline(Fraction(30, 1), [Track("V1", "video", [clip])])
    idx = Index(words=[], markers={}, clips={"interview": "clip-0"}, characters={})
    script = parse_oe("/cut [tl: 0s..2s]\n")
    out, _journal = lower(script, tl, idx)
    assert out.sequence_duration().seconds == Fraction(2, 1)
    kept = out.tracks[0].clips[0]
    assert kept.source_in.seconds == Fraction(8, 1)
    assert kept.source_out.seconds == Fraction(10, 1)


def test_gallery_script_applies_without_unsupported_ops() -> None:
    gallery = (
        Path(__file__).resolve().parents[3]
        / "examples"
        / "talking-head-tighten"
        / "script.oe"
    )
    script = parse_oe(gallery.read_text(encoding="utf-8"))
    words = [
        Word("hello", _sec(0), _sec(1), "c0"),
        Word("world", _sec(3), _sec(4), "c0"),
    ]
    idx = Index(
        words=words,
        markers={},
        clips={"interview": "a"},
        characters={"nikhil": "c0"},
    )
    clip = Clip(
        "a",
        "V1",
        _sec(0),
        _sec(4),
        _sec(0),
        _sec(4),
        media_id="interview",
    )
    tl = Timeline(Fraction(30, 1), [Track("V1", "video", [clip])])
    out, journal = lower(script, tl, idx)
    assert out.sequence_duration().seconds <= Fraction(4, 1)
    assert all(step["op"] in {"split", "delete", "caption"} for step in journal)
