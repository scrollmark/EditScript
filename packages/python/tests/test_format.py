from pathlib import Path

from editscript.ast import script_to_json
from editscript.format import format_oe
from editscript.parse import parse_oe


def _assert_roundtrip(text: str) -> str:
    once = parse_oe(text)
    formatted = format_oe(once)
    twice = parse_oe(formatted)
    assert script_to_json(once) == script_to_json(twice)
    return formatted


def test_roundtrip_tighten_intro() -> None:
    text = Path("tests/fixtures/tighten-intro.oe").read_text()
    once = parse_oe(text)
    twice = parse_oe(format_oe(once))
    assert script_to_json(once) == script_to_json(twice)


def test_format_emits_scope_ops_then_constraints() -> None:
    formatted = format_oe(parse_oe("!preserve @hook\n/peek @intro\nscope @intro\n"))
    lines = [line for line in formatted.splitlines() if line.strip()]
    kinds = ["scope" if line.startswith("scope") else "op" if line.startswith("/") else "constraint" for line in lines]
    assert kinds == ["scope", "op", "constraint"]


def test_format_preserves_param_key_order() -> None:
    formatted = format_oe(parse_oe("/music @t volume=-16dB duck=@dialogue:-8dB fadeout=2s"))
    assert formatted.index("volume=") < formatted.index("duck=") < formatted.index("fadeout=")


def test_format_indents_continuation_params() -> None:
    formatted = format_oe(parse_oe("/music @t volume=-16dB duck=@dialogue:-8dB fadeout=2s"))
    assert any(line.startswith("  ") and "volume=" in line for line in formatted.splitlines())


def test_roundtrip_entity_forms() -> None:
    _assert_roundtrip("/peek @speaker:nikhil")
    _assert_roundtrip('/cut @"we launched last year"')
    _assert_roundtrip("/cut @interview[src: 2:14..2:20]")
    _assert_roundtrip("/cut @a.b")
    _assert_roundtrip("/trim @clip[tl: 0s..2s]")


def test_roundtrip_query_or() -> None:
    _assert_roundtrip("/remove where speaker=@a | speaker=@b")


def test_roundtrip_bare_ident_param() -> None:
    formatted = _assert_roundtrip("/delete @clip-18 ripple")
    assert "ripple=true" not in formatted
    assert "ripple" in formatted


def test_roundtrip_times_and_placement() -> None:
    _assert_roundtrip("/remove where pause > 12.4s")
    _assert_roundtrip("/trim @clip-18 out=-12f ripple")
    _assert_roundtrip("/insert @broll -> V2 @ 00:34")
    _assert_roundtrip("/music @t [0s..@intro.end] fadeout=2s")
    _assert_roundtrip("/cut [2b..4b]")
    _assert_roundtrip("/cut [400ms..800ms]")


def test_roundtrip_duration_shaped_string_param() -> None:
    once = parse_oe('/title text="2s"')
    formatted = format_oe(once)
    twice = parse_oe(formatted)
    assert script_to_json(once) == script_to_json(twice)
    assert twice.ops[0].params["text"] == "2s"
    assert 'text="2s"' in formatted


def test_roundtrip_union_cut() -> None:
    formatted = _assert_roundtrip("/cut [1s..2s] [4s..5s]")
    assert "[1s..2s] [4s..5s]" in formatted


def test_roundtrip_spaced_quoted_entity_then_range() -> None:
    formatted = _assert_roundtrip('/cut @"hook line" [76s..90s]')
    assert '@"hook line" [76s..90s]' in formatted


def test_roundtrip_clip_dotted_id() -> None:
    formatted = _assert_roundtrip("/peek @clip-0.1")
    assert "@clip-0.1" in formatted
    assert '"' not in formatted


def test_roundtrip_duration_shaped_string_in_list() -> None:
    once = parse_oe('/mark tags=["400ms"]')
    formatted = format_oe(once)
    twice = parse_oe(formatted)
    assert script_to_json(once) == script_to_json(twice)
    assert twice.ops[0].params["tags"] == ["400ms"]
    assert '"400ms"' in formatted
