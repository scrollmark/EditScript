import json
from pathlib import Path

import pytest

from editscript.ast import RangeSelector, QuerySelector, UnionSelector, script_from_json, script_to_json
from editscript.errors import EditError

FIXTURE: dict[str, object] = {
    "version": 1,
    "scope": {"type": "entity", "id": "intro"},
    "constraints": [
        {"name": "preserve", "target": {"type": "entity", "id": "hook"}},
        {"name": "no-genmedia"},
    ],
    "ops": [
        {
            "op": "remove",
            "selector": {
                "type": "query",
                "all": [
                    {"pred": "pause", "cmp": ">", "value": {"ms": 400}},
                    {"pred": "speaker", "eq": {"type": "entity", "id": "nikhil"}},
                ],
            },
            "params": {"ripple": True},
        }
    ],
}


def test_remove_roundtrip_json() -> None:
    script = script_from_json(FIXTURE)
    assert script.ops[0].op == "remove"
    assert script_to_json(script)["version"] == 1


def test_remove_roundtrip_preserves_fixture() -> None:
    script = script_from_json(FIXTURE)
    assert script_to_json(script) == FIXTURE


def test_unknown_version_raises() -> None:
    raw = dict(FIXTURE)
    raw["version"] = 2
    with pytest.raises(EditError) as exc_info:
        script_from_json(raw)
    assert exc_info.value.code == "PARSE"
    assert exc_info.value.message == "unknown version"


def _load_schema() -> dict[str, object]:
    jsonschema = pytest.importorskip("jsonschema")
    schema_path = Path(__file__).resolve().parents[2] / "schema" / "ast.v1.schema.json"
    return json.loads(schema_path.read_text())


def test_fixture_validates_against_schema() -> None:
    jsonschema = pytest.importorskip("jsonschema")
    schema = _load_schema()
    jsonschema.validate(instance=FIXTURE, schema=schema)


def test_schema_rejects_float_seconds_in_query_value() -> None:
    jsonschema = pytest.importorskip("jsonschema")
    schema = _load_schema()
    raw = {
        "version": 1,
        "constraints": [],
        "ops": [
            {
                "op": "remove",
                "selector": {
                    "type": "query",
                    "all": [{"pred": "pause", "cmp": ">", "value": {"s": 12.4}}],
                },
            }
        ],
    }
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(instance=raw, schema=schema)


def test_schema_rejects_string_ms_in_query_value() -> None:
    jsonschema = pytest.importorskip("jsonschema")
    schema = _load_schema()
    raw = {
        "version": 1,
        "constraints": [],
        "ops": [
            {
                "op": "remove",
                "selector": {
                    "type": "query",
                    "all": [{"pred": "pause", "cmp": ">", "value": {"ms": "400"}}],
                },
            }
        ],
    }
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(instance=raw, schema=schema)


def test_schema_rejects_bool_seconds_in_query_value() -> None:
    jsonschema = pytest.importorskip("jsonschema")
    schema = _load_schema()
    raw = {
        "version": 1,
        "constraints": [],
        "ops": [
            {
                "op": "remove",
                "selector": {
                    "type": "query",
                    "all": [{"pred": "pause", "cmp": ">", "value": {"s": True}}],
                },
            }
        ],
    }
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(instance=raw, schema=schema)


def test_schema_accepts_entity_time_value_in_query() -> None:
    jsonschema = pytest.importorskip("jsonschema")
    schema = _load_schema()
    for value in ({"entity": "clip"}, {"entity": "clip", "field": "start"}):
        raw = {
            "version": 1,
            "constraints": [],
            "ops": [
                {
                    "op": "remove",
                    "selector": {
                        "type": "query",
                        "all": [{"pred": "start", "cmp": "=", "value": value}],
                    },
                }
            ],
        }
        jsonschema.validate(instance=raw, schema=schema)


def test_schema_rejects_invalid_entity_time_value_in_query() -> None:
    jsonschema = pytest.importorskip("jsonschema")
    schema = _load_schema()
    raw = {
        "version": 1,
        "constraints": [],
        "ops": [
            {
                "op": "remove",
                "selector": {
                    "type": "query",
                    "all": [{"pred": "start", "cmp": "=", "value": {"entity": 123}}],
                },
            }
        ],
    }
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(instance=raw, schema=schema)


def test_schema_accepts_integer_param() -> None:
    jsonschema = pytest.importorskip("jsonschema")
    schema = _load_schema()
    raw = {
        "version": 1,
        "constraints": [],
        "ops": [
            {
                "op": "repeat",
                "params": {"count": 5},
            }
        ],
    }
    jsonschema.validate(instance=raw, schema=schema)


def test_any_query_roundtrip_json() -> None:
    raw: dict[str, object] = {
        "version": 1,
        "constraints": [],
        "ops": [
            {
                "op": "remove",
                "selector": {
                    "type": "query",
                    "any": [
                        {"pred": "speaker", "eq": {"type": "entity", "id": "a"}},
                        {"pred": "speaker", "eq": {"type": "entity", "id": "b"}},
                    ],
                },
            }
        ],
    }
    script = script_from_json(raw)
    selector = script.ops[0].selector
    assert isinstance(selector, QuerySelector)
    assert selector.all is None
    assert selector.any is not None
    assert len(selector.any) == 2
    assert script_to_json(script) == raw


def test_rejects_query_with_both_all_and_any() -> None:
    raw = {
        "version": 1,
        "constraints": [],
        "ops": [
            {
                "op": "remove",
                "selector": {
                    "type": "query",
                    "all": [{"pred": "speaker", "eq": {"type": "entity", "id": "a"}}],
                    "any": [{"pred": "speaker", "eq": {"type": "entity", "id": "b"}}],
                },
            }
        ],
    }
    with pytest.raises(EditError) as exc_info:
        script_from_json(raw)
    assert exc_info.value.code == "PARSE"


def test_rejects_query_with_neither_all_nor_any() -> None:
    raw = {
        "version": 1,
        "constraints": [],
        "ops": [
            {
                "op": "remove",
                "selector": {"type": "query"},
            }
        ],
    }
    with pytest.raises(EditError) as exc_info:
        script_from_json(raw)
    assert exc_info.value.code == "PARSE"


def test_schema_accepts_any_query() -> None:
    jsonschema = pytest.importorskip("jsonschema")
    schema = _load_schema()
    raw = {
        "version": 1,
        "constraints": [],
        "ops": [
            {
                "op": "remove",
                "selector": {
                    "type": "query",
                    "any": [
                        {"pred": "speaker", "eq": {"type": "entity", "id": "a"}},
                        {"pred": "speaker", "eq": {"type": "entity", "id": "b"}},
                    ],
                },
            }
        ],
    }
    jsonschema.validate(instance=raw, schema=schema)


def test_schema_rejects_query_with_both_all_and_any() -> None:
    jsonschema = pytest.importorskip("jsonschema")
    schema = _load_schema()
    raw = {
        "version": 1,
        "constraints": [],
        "ops": [
            {
                "op": "remove",
                "selector": {
                    "type": "query",
                    "all": [{"pred": "speaker", "eq": {"type": "entity", "id": "a"}}],
                    "any": [{"pred": "speaker", "eq": {"type": "entity", "id": "b"}}],
                },
            }
        ],
    }
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(instance=raw, schema=schema)


def test_rejects_float_seconds_in_query_value() -> None:
    raw = {
        "version": 1,
        "constraints": [],
        "ops": [
            {
                "op": "remove",
                "selector": {
                    "type": "query",
                    "all": [{"pred": "pause", "cmp": ">", "value": {"s": 12.4}}],
                },
            }
        ],
    }
    with pytest.raises(EditError) as exc_info:
        script_from_json(raw)
    assert exc_info.value.code == "PARSE"
    assert "float" in exc_info.value.message


def test_rejects_bool_seconds_in_range_start() -> None:
    raw = {
        "version": 1,
        "constraints": [],
        "ops": [
            {
                "op": "trim",
                "selector": {
                    "type": "range",
                    "start": {"s": True},
                    "end": {"s": "20"},
                },
            }
        ],
    }
    with pytest.raises(EditError) as exc_info:
        script_from_json(raw)
    assert exc_info.value.code == "PARSE"


def test_union_selector_roundtrip_json() -> None:
    raw: dict[str, object] = {
        "version": 1,
        "constraints": [],
        "ops": [
            {
                "op": "cut",
                "selector": {
                    "type": "union",
                    "items": [
                        {"type": "range", "start": {"s": "1"}, "end": {"s": "2"}},
                        {"type": "range", "start": {"s": "4"}, "end": {"s": "5"}},
                    ],
                },
            }
        ],
    }
    script = script_from_json(raw)
    selector = script.ops[0].selector
    assert isinstance(selector, UnionSelector)
    assert len(selector.items) == 2
    assert isinstance(selector.items[0], RangeSelector)
    assert script_to_json(script) == raw


def test_schema_accepts_union_selector() -> None:
    jsonschema = pytest.importorskip("jsonschema")
    schema = _load_schema()
    raw = {
        "version": 1,
        "constraints": [],
        "ops": [
            {
                "op": "cut",
                "selector": {
                    "type": "union",
                    "items": [
                        {"type": "range", "start": {"s": 1}, "end": {"s": 2}},
                        {"type": "range", "start": {"s": 4}, "end": {"s": 5}},
                    ],
                },
            }
        ],
    }
    jsonschema.validate(instance=raw, schema=schema)


def test_union_selector_requires_two_items() -> None:
    raw: dict[str, object] = {
        "version": 1,
        "constraints": [],
        "ops": [
            {
                "op": "cut",
                "selector": {
                    "type": "union",
                    "items": [
                        {"type": "range", "start": {"s": "1"}, "end": {"s": "2"}},
                    ],
                },
            }
        ],
    }
    with pytest.raises(EditError) as exc_info:
        script_from_json(raw)
    assert exc_info.value.code == "PARSE"


def test_rejects_float_seconds_in_range_start() -> None:
    raw = {
        "version": 1,
        "constraints": [],
        "ops": [
            {
                "op": "trim",
                "selector": {
                    "type": "range",
                    "start": {"s": 12.4},
                    "end": {"s": "20"},
                },
            }
        ],
    }
    with pytest.raises(EditError) as exc_info:
        script_from_json(raw)
    assert exc_info.value.code == "PARSE"
    assert "float" in exc_info.value.message
