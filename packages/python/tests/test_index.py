from fractions import Fraction

from editscript.ast import EntitySelector, QueryPredicate, QuerySelector, script_from_json, script_to_json
from editscript.characters import freeze_character
from editscript.errors import EditError
from editscript.index import Index, Word, resolve
from editscript.parse import parse_oe
from editscript.time import RationalTime


def _sec(n: int | float | Fraction) -> RationalTime:
    if isinstance(n, Fraction):
        return RationalTime.from_seconds(n)
    if isinstance(n, float):
        return RationalTime.from_seconds(Fraction(str(n)))
    return RationalTime.from_seconds(Fraction(n, 1))


def test_quote_span() -> None:
    idx = Index(
        words=[
            Word("we", _sec(32), _sec(32.2), "c0"),
            Word("launched", _sec(32.2), _sec(32.8), "c0"),
            Word("last", _sec(32.8), _sec(33.1), "c0"),
            Word("year", _sec(33.1), _sec(34.9), "c0"),
        ],
        markers={},
        clips={},
        characters={"sarah": "c0"},
    )
    ranges = resolve(idx, EntitySelector(id="we launched last year", quoted=True))
    assert ranges[0][0].seconds == Fraction(32, 1)


def test_unnamed_speaker() -> None:
    idx = Index(words=[], markers={}, clips={}, characters={})
    try:
        resolve(idx, EntitySelector(id="nikhil"))
    except EditError as err:
        assert err.code == "UNNAMED_SPEAKER"
        return
    raise AssertionError("expected EditError")


def test_freeze_then_resolve() -> None:
    idx = freeze_character(Index(words=[], markers={}, clips={}, characters={}), "c0", "nikhil")
    ranges = resolve(idx, EntitySelector(id="nikhil"))
    assert ranges == []  # named, but no words yet — not UNNAMED_SPEAKER


def test_quote_match_is_case_insensitive() -> None:
    idx = Index(
        words=[
            Word("We", _sec(1), _sec(2), "c0"),
            Word("Launched", _sec(2), _sec(3), "c0"),
        ],
        markers={},
        clips={},
        characters={},
    )
    ranges = resolve(idx, EntitySelector(id="we launched", quoted=True))
    assert ranges == [(_sec(1), _sec(3))]


def test_quote_not_found_is_unresolved() -> None:
    idx = Index(words=[Word("hello", _sec(0), _sec(1), "c0")], markers={}, clips={}, characters={})
    try:
        resolve(idx, EntitySelector(id="missing phrase", quoted=True))
    except EditError as err:
        assert err.code == "UNRESOLVED_ENTITY"
        return
    raise AssertionError("expected EditError")


def test_speaker_namespace_unnamed() -> None:
    idx = Index(words=[], markers={}, clips={}, characters={})
    try:
        resolve(idx, EntitySelector(id="nikhil", namespace="speaker"))
    except EditError as err:
        assert err.code == "UNNAMED_SPEAKER"
        return
    raise AssertionError("expected EditError")


def test_speaker_namespace_resolves_word_span() -> None:
    idx = freeze_character(
        Index(
            words=[
                Word("hi", _sec(4), _sec(5), "c0"),
                Word("there", _sec(5), _sec(6), "c0"),
            ],
            markers={},
            clips={},
            characters={},
        ),
        "c0",
        "nikhil",
    )
    ranges = resolve(idx, EntitySelector(id="nikhil", namespace="speaker"))
    assert ranges == [(_sec(4), _sec(6))]


def test_marker_resolve() -> None:
    idx = Index(
        words=[],
        markers={"intro": (_sec(0), _sec(10))},
        clips={},
        characters={},
    )
    ranges = resolve(idx, EntitySelector(id="intro"))
    assert ranges == [(_sec(0), _sec(10))]


def test_unknown_clip_is_unresolved() -> None:
    idx = Index(words=[], markers={}, clips={}, characters={})
    try:
        resolve(idx, EntitySelector(id="clip-18"))
    except EditError as err:
        assert err.code == "UNRESOLVED_ENTITY"
        return
    raise AssertionError("expected EditError")


def test_known_clip_without_range_is_unresolved() -> None:
    idx = Index(words=[], markers={}, clips={"clip-18": "media-a"}, characters={})
    try:
        resolve(idx, EntitySelector(id="clip-18"))
    except EditError as err:
        assert err.code == "UNRESOLVED_ENTITY"
        return
    raise AssertionError("expected EditError")


def test_unknown_marker_when_markers_exist_is_unresolved() -> None:
    idx = Index(
        words=[],
        markers={"hook": (_sec(0), _sec(1))},
        clips={},
        characters={},
    )
    try:
        resolve(idx, EntitySelector(id="intro"))
    except EditError as err:
        assert err.code == "UNRESOLVED_ENTITY"
        return
    raise AssertionError("expected EditError")


def test_pause_query_maps_cluster_gaps() -> None:
    idx = freeze_character(
        Index(
            words=[
                Word("hello", _sec(0), _sec(1), "c0"),
                Word("world", _sec(2), _sec(3), "c0"),
                Word("other", _sec(1), _sec(4), "c1"),
            ],
            markers={},
            clips={},
            characters={},
        ),
        "c0",
        "nikhil",
    )
    ranges = resolve(
        idx,
        QuerySelector(
            all=[
                QueryPredicate(pred="pause", cmp=">", value={"ms": 400}),
                QueryPredicate(pred="speaker", eq=EntitySelector(id="nikhil")),
            ]
        ),
    )
    assert ranges == [(_sec(1), _sec(2))]


def test_pause_query_ignores_short_gaps() -> None:
    idx = freeze_character(
        Index(
            words=[
                Word("hello", _sec(0), _sec(1), "c0"),
                Word("world", _sec(Fraction(11, 10)), _sec(2), "c0"),
            ],
            markers={},
            clips={},
            characters={},
        ),
        "c0",
        "nikhil",
    )
    ranges = resolve(
        idx,
        QuerySelector(
            all=[
                QueryPredicate(pred="pause", cmp=">", value={"ms": 400}),
                QueryPredicate(pred="speaker", eq=EntitySelector(id="nikhil")),
            ]
        ),
    )
    assert ranges == []


def test_parsed_quote_sets_quoted() -> None:
    script = parse_oe('/cut @"we launched last year"')
    selector = script.ops[0].selector
    assert isinstance(selector, EntitySelector)
    assert selector.id == "we launched last year"
    assert selector.quoted is True


def test_quoted_entity_json_roundtrip() -> None:
    raw: dict[str, object] = {
        "version": 1,
        "constraints": [],
        "ops": [
            {
                "op": "cut",
                "selector": {
                    "type": "entity",
                    "id": "we launched last year",
                    "quoted": True,
                },
            }
        ],
    }
    script = script_from_json(raw)
    selector = script.ops[0].selector
    assert isinstance(selector, EntitySelector)
    assert selector.quoted is True
    assert script_to_json(script) == raw
