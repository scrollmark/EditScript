from pathlib import Path

from editscript.ast import (
    EntitySelector,
    QuerySelector,
    RangeSelector,
    UnionSelector,
    script_to_json,
)
from editscript.errors import EditError
from editscript.parse import parse_oe


CLOSED_VERBS: tuple[str, ...] = (
    "cut",
    "trim",
    "split",
    "delete",
    "move",
    "insert",
    "remove",
    "speed",
    "freeze",
    "reverse",
    "crop",
    "reframe",
    "zoom",
    "color",
    "caption",
    "title",
    "broll",
    "overlay",
    "volume",
    "duck",
    "normalize",
    "music",
    "sfx",
    "generate",
    "peek",
    "sheet",
    "mark",
    "render",
)


def test_parse_tighten_intro() -> None:
    text = Path("tests/fixtures/tighten-intro.oe").read_text()
    script = parse_oe(text)
    assert script.scope is not None
    assert script.ops[0].op == "remove"
    assert script.ops[0].params["ripple"] is True
    assert script.constraints[0].name == "preserve"


def test_unknown_verb() -> None:
    try:
        parse_oe("/make-it-awesome @intro")
    except EditError as err:
        assert err.code == "UNKNOWN_VERB"
        return
    raise AssertionError("expected EditError")


def test_rejects_english() -> None:
    try:
        parse_oe("make the intro tighter")
    except EditError as err:
        assert err.code == "PARSE"
        return
    raise AssertionError("expected EditError")


def test_tighten_intro_ast_shape() -> None:
    text = Path("tests/fixtures/tighten-intro.oe").read_text()
    script = parse_oe(text)
    assert isinstance(script.scope, EntitySelector)
    assert script.scope.id == "intro"
    assert script.version == 1

    remove_pause = script.ops[0]
    assert isinstance(remove_pause.selector, QuerySelector)
    assert remove_pause.selector.any is None
    assert remove_pause.selector.all is not None
    assert remove_pause.selector.all[0].pred == "pause"
    assert remove_pause.selector.all[0].cmp == ">"
    assert remove_pause.selector.all[0].value == {"ms": 400}
    assert remove_pause.selector.all[1].pred == "speaker"
    assert remove_pause.selector.all[1].eq == EntitySelector(id="nikhil")

    remove_filler = script.ops[1]
    assert remove_filler.op == "remove"
    assert remove_filler.params["filler"] == ["um", "uh", "like"]

    music = script.ops[2]
    assert music.op == "music"
    assert isinstance(music.selector, UnionSelector)
    assert len(music.selector.items) == 2
    music_entity = music.selector.items[0]
    music_range = music.selector.items[1]
    assert isinstance(music_entity, EntitySelector)
    assert music_entity.id == "upbeat-track"
    assert isinstance(music_range, RangeSelector)
    assert music_range.entity is None
    assert music_range.start == {"s": 0}
    assert music_range.end == {"entity": "intro", "field": "end"}
    assert music.params["volume"] == "-16dB"
    assert music.params["duck"] == {
        "target": {"type": "entity", "id": "dialogue"},
        "value": "-8dB",
    }
    assert music.params["fadeout"] == {"s": 2}

    caption = script.ops[3]
    assert caption.op == "caption"
    assert caption.selector == EntitySelector(id="dialogue")
    assert caption.params["style"] == {"type": "entity", "id": "captions.bold"}
    assert caption.params["words"] == {"start": 3, "end": 5}
    assert caption.params["emphasize"] == "keywords"

    assert script.constraints[0].target == EntitySelector(id="hook")
    assert script.constraints[1].name == "no-genmedia"
    assert script.constraints[1].target is None


def test_closed_verbs_parse() -> None:
    for verb in CLOSED_VERBS:
        script = parse_oe(f"/{verb} @clip")
        assert script.ops[0].op == verb
        assert script.ops[0].selector == EntitySelector(id="clip")


def test_entity_forms() -> None:
    namespaced = parse_oe("/peek @speaker:nikhil")
    assert namespaced.ops[0].selector == EntitySelector(id="nikhil", namespace="speaker")

    quoted = parse_oe("/cut @\"we launched last year\"")
    assert quoted.ops[0].selector == EntitySelector(id="we launched last year", quoted=True)

    src_range = parse_oe("/cut @interview[src: 2:14..2:20]")
    selector = src_range.ops[0].selector
    assert isinstance(selector, RangeSelector)
    assert selector.entity == "interview"
    assert selector.clock == "src"
    assert selector.start == {"tc": "2:14"}
    assert selector.end == {"tc": "2:20"}


def test_duration_tokens_are_json_shaped() -> None:
    script = parse_oe("/remove where pause > 12.4s")
    selector = script.ops[0].selector
    assert isinstance(selector, QuerySelector)
    assert selector.all is not None
    assert selector.all[0].value == {"s": "12.4"}


def test_query_or_emits_any() -> None:
    script = parse_oe("/remove where speaker=@a | speaker=@b")
    selector = script.ops[0].selector
    assert isinstance(selector, QuerySelector)
    assert selector.all is None
    assert selector.any is not None
    assert len(selector.any) == 2
    assert selector.any[0].pred == "speaker"
    assert selector.any[0].eq == EntitySelector(id="a")
    assert selector.any[1].pred == "speaker"
    assert selector.any[1].eq == EntitySelector(id="b")


def test_mixed_and_or_raises_parse() -> None:
    try:
        parse_oe("/remove where pause>400ms & speaker=@a | speaker=@b")
    except EditError as err:
        assert err.code == "PARSE"
        return
    raise AssertionError("expected EditError")


def test_negative_frame_param() -> None:
    script = parse_oe("/trim @clip-18 out=-12f ripple")
    assert script.ops[0].params["out"] == {"f": -12}
    assert script.ops[0].params["ripple"] is True


def test_bare_ident_param_is_true() -> None:
    script = parse_oe("/delete @clip-18 ripple")
    assert script.ops[0].params["ripple"] is True


def test_placement() -> None:
    script = parse_oe("/insert @broll -> V2 @ 00:34")
    placement = script.ops[0].placement
    assert placement is not None
    assert placement.track == "V2"
    assert placement.at == {"tc": "00:34"}


def test_skips_comments_and_blanks() -> None:
    script = parse_oe("# header\n\n/peek @intro  # inline\n")
    assert len(script.ops) == 1
    assert script.ops[0].op == "peek"


def test_unknown_verb_has_span() -> None:
    try:
        parse_oe("/make-it-awesome @intro")
    except EditError as err:
        assert err.code == "UNKNOWN_VERB"
        assert err.line == 1
        assert err.column is not None
        return
    raise AssertionError("expected EditError")


def test_cut_juxtaposed_ranges_parse_as_union() -> None:
    script = parse_oe("/cut [1s..2s] [4s..5s]\n")
    selector = script.ops[0].selector
    assert isinstance(selector, UnionSelector)
    assert len(selector.items) == 2
    first = selector.items[0]
    second = selector.items[1]
    assert isinstance(first, RangeSelector)
    assert isinstance(second, RangeSelector)
    assert first.start == {"s": 1}
    assert first.end == {"s": 2}
    assert second.start == {"s": 4}
    assert second.end == {"s": 5}
    assert first.clock is None
    assert first.entity is None


def test_entity_attached_range_is_not_a_union() -> None:
    script = parse_oe("/cut @interview[src: 2:14..2:20]")
    selector = script.ops[0].selector
    assert isinstance(selector, RangeSelector)
    assert selector.entity == "interview"
    assert selector.clock == "src"


def test_spaced_quoted_entity_then_range_is_a_union() -> None:
    script = parse_oe('/cut @"hook line" [76s..90s]')
    selector = script.ops[0].selector
    assert isinstance(selector, UnionSelector)
    assert len(selector.items) == 2
    entity = selector.items[0]
    rng = selector.items[1]
    assert isinstance(entity, EntitySelector)
    assert entity.id == "hook line"
    assert entity.quoted is True
    assert isinstance(rng, RangeSelector)
    assert rng.entity is None
    assert rng.start == {"s": 76}
    assert rng.end == {"s": 90}


def test_remove_range_then_filler_param_is_not_union() -> None:
    script = parse_oe('/remove [1s..2s] filler=["um"]\n')
    selector = script.ops[0].selector
    assert isinstance(selector, RangeSelector)
    assert script.ops[0].params["filler"] == ["um"]


def test_clip_dotted_numeric_id_parses() -> None:
    script = parse_oe("/peek @clip-0.1")
    assert script.ops[0].selector == EntitySelector(id="clip-0.1")


def test_leading_digit_entity_is_parse_error() -> None:
    try:
        parse_oe("/peek @1")
    except EditError as err:
        assert err.code == "PARSE"
        return
    raise AssertionError("expected EditError")


def test_script_to_json_roundtrip_fixture() -> None:
    text = Path("tests/fixtures/tighten-intro.oe").read_text()
    script = parse_oe(text)
    payload = script_to_json(script)
    assert payload["version"] == 1
    assert payload["scope"] == {"type": "entity", "id": "intro"}
    assert payload["ops"][0]["params"]["ripple"] is True
    selector = payload["ops"][0]["selector"]
    assert isinstance(selector, dict)
    assert "all" in selector
    assert "any" not in selector
