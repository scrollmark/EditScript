"""Format an EditScript AST back to .oe text."""

from __future__ import annotations

import re

from editscript.ast import (
    Constraint,
    EntitySelector,
    Op,
    Placement,
    QueryPredicate,
    QuerySelector,
    RangeSelector,
    Script,
    Selector,
    UnionSelector,
)
from editscript.errors import EditError
from editscript.parse import parse_value_token

_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_-]*$")
_TIME_VALUE_SINGLE_KEYS = frozenset({"s", "ms", "f", "b", "tc"})


def format_oe(script: Script) -> str:
    blocks: list[str] = []
    if script.scope is not None:
        blocks.append(f"scope {_format_selector(script.scope)}")
    if script.ops:
        blocks.append("\n".join(_format_op(op) for op in script.ops))
    if script.constraints:
        blocks.append("\n".join(_format_constraint(item) for item in script.constraints))
    if not blocks:
        return ""
    return "\n\n".join(blocks) + "\n"


def _format_op(op: Op) -> str:
    head_parts: list[str] = [f"/{op.op}"]
    if op.selector is not None:
        head_parts.append(_format_selector(op.selector))
    param_parts = [_format_param(key, value) for key, value in op.params.items()]
    placement = _format_placement(op.placement) if op.placement is not None else None
    if len(param_parts) >= 2:
        line = " ".join(head_parts)
        cont = "  " + " ".join(param_parts)
        if placement is not None:
            return f"{line}\n{cont} {placement}"
        return f"{line}\n{cont}"
    if param_parts:
        head_parts.append(param_parts[0])
    if placement is not None:
        head_parts.append(placement)
    return " ".join(head_parts)


def _format_param(key: str, value: object) -> str:
    if value is True:
        return key
    return f"{key}={_format_value(value)}"


def _format_placement(placement: Placement) -> str:
    if isinstance(placement.track, EntitySelector):
        track = _format_entity(placement.track)
    else:
        track = placement.track
    result = f"-> {track}"
    if placement.at is not None:
        result += f" @ {_format_time(placement.at)}"
    return result


def _format_constraint(constraint: Constraint) -> str:
    parts: list[str] = [f"!{constraint.name}"]
    if constraint.target is not None:
        parts.append(_format_selector(constraint.target))
    if constraint.value is not None:
        if _is_cmp_value(constraint.value):
            cmp_obj = constraint.value
            assert isinstance(cmp_obj, dict)
            parts.append(f"{cmp_obj['cmp']} {_format_value(cmp_obj['value'])}")
        else:
            parts.append(_format_value(constraint.value))
    return " ".join(parts)


def _format_selector(selector: Selector) -> str:
    if isinstance(selector, EntitySelector):
        return _format_entity(selector)
    if isinstance(selector, RangeSelector):
        return _format_range(selector)
    if isinstance(selector, QuerySelector):
        return _format_query(selector)
    if isinstance(selector, UnionSelector):
        return " ".join(_format_selector(item) for item in selector.items)
    raise EditError("PARSE", f"unknown selector type: {type(selector)!r}")


def _format_entity(entity: EntitySelector) -> str:
    if entity.namespace is not None:
        return f"@{entity.namespace}:{_format_entity_id(entity.id)}"
    if entity.quoted:
        return f"@{_quote_string(entity.id)}"
    return f"@{_format_entity_id(entity.id)}"


def _format_entity_id(entity_id: str) -> str:
    if _is_dotted_ident(entity_id):
        return entity_id
    return _quote_string(entity_id)


def _format_range(rng: RangeSelector) -> str:
    inner = _format_range_inner(rng.start, rng.end, rng.clock)
    if rng.entity is not None:
        return f"@{_format_entity_ref(rng.entity)}[{inner}]"
    return f"[{inner}]"


def _format_range_inner(start: object, end: object, clock: str | None) -> str:
    span = f"{_format_time(start)}..{_format_time(end)}"
    if clock is not None:
        return f"{clock}: {span}"
    return span


def _format_entity_ref(name: str) -> str:
    if ":" in name:
        namespace, rest = name.split(":", 1)
        if _is_ident(namespace) and _is_dotted_ident(rest):
            return f"{namespace}:{rest}"
    if _is_dotted_ident(name):
        return name
    return _quote_string(name)


def _format_query(query: QuerySelector) -> str:
    if query.all is not None:
        joiner = " & "
        preds = query.all
    elif query.any is not None:
        joiner = " | "
        preds = query.any
    else:
        raise EditError("PARSE", "query selector requires exactly one of all or any")
    return "where " + joiner.join(_format_pred(pred) for pred in preds)


def _format_pred(pred: QueryPredicate) -> str:
    if pred.eq is not None:
        return f"{pred.pred}={_format_selector(pred.eq)}"
    cmp_op = pred.cmp if pred.cmp is not None else "="
    return f"{pred.pred} {cmp_op} {_format_value(pred.value)}"


def _format_value(value: object) -> str:
    if value is True:
        return "true"
    if value is False:
        return "false"
    if type(value) is int:
        return str(value)
    if isinstance(value, str):
        return _format_string(value)
    if isinstance(value, list):
        inner = ",".join(_format_value(item) for item in value)
        return f"[{inner}]"
    if isinstance(value, EntitySelector):
        return _format_entity(value)
    if isinstance(value, RangeSelector):
        return _format_range(value)
    if isinstance(value, QuerySelector):
        return _format_query(value)
    if isinstance(value, dict):
        return _format_dict_value(value)
    raise EditError("PARSE", f"cannot format value: {type(value)!r}")


def _format_dict_value(value: dict[str, object]) -> str:
    if _is_time_shaped(value):
        return _format_time(value)
    kind = value.get("type")
    if kind == "entity":
        entity_id = value.get("id")
        namespace = value.get("namespace")
        if not isinstance(entity_id, str):
            raise EditError("PARSE", "entity value requires id")
        if namespace is not None and not isinstance(namespace, str):
            raise EditError("PARSE", "entity namespace must be a string")
        return _format_entity(EntitySelector(id=entity_id, namespace=namespace))
    if kind == "range":
        return _format_range_dict(value)
    if "target" in value and "value" in value:
        return f"{_format_value(value['target'])}:{_format_value(value['value'])}"
    if "start" in value and "end" in value and "type" not in value:
        return f"{_format_value(value['start'])}..{_format_value(value['end'])}"
    if _is_cmp_value(value):
        return f"{value['cmp']} {_format_value(value['value'])}"
    raise EditError("PARSE", f"cannot format object value: {sorted(value.keys())!r}")


def _format_range_dict(value: dict[str, object]) -> str:
    start = value.get("start")
    end = value.get("end")
    clock = value.get("clock")
    entity = value.get("entity")
    if clock is not None and not isinstance(clock, str):
        raise EditError("PARSE", "range clock must be a string")
    inner = _format_range_inner(start, end, clock)
    if entity is not None:
        if not isinstance(entity, str):
            raise EditError("PARSE", "range entity must be a string")
        return f"@{_format_entity_ref(entity)}[{inner}]"
    return f"[{inner}]"


def _format_time(value: object) -> str:
    if not isinstance(value, dict):
        raise EditError("PARSE", "time value must be an object")
    if "ms" in value:
        return f"{_format_time_count(value['ms'])}ms"
    if "s" in value:
        return f"{_format_time_count(value['s'])}s"
    if "f" in value:
        return f"{_format_time_count(value['f'])}f"
    if "b" in value:
        return f"{_format_time_count(value['b'])}b"
    if "tc" in value:
        tc = value["tc"]
        if not isinstance(tc, str):
            raise EditError("PARSE", "time value tc must be a string")
        return tc
    if "entity" in value:
        entity = value["entity"]
        if not isinstance(entity, str):
            raise EditError("PARSE", "time value entity must be a string")
        field = value.get("field")
        if field is None:
            return f"@{entity}"
        if not isinstance(field, str):
            raise EditError("PARSE", "time value field must be a string")
        return f"@{entity}.{field}"
    raise EditError("PARSE", "invalid time value object")


def _format_time_count(value: object) -> str:
    if type(value) is int:
        return str(value)
    if isinstance(value, str):
        return value
    raise EditError("PARSE", "time count must be an int or string, not a float")


def _format_string(text: str) -> str:
    if _unquoted_reparses_as_string(text):
        return text
    return _quote_string(text)


def _unquoted_reparses_as_string(text: str) -> bool:
    try:
        return parse_value_token(text) == text
    except EditError:
        return False


def _quote_string(text: str) -> str:
    escaped = text.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def _is_ident(text: str) -> bool:
    return _IDENT_RE.fullmatch(text) is not None


def _is_name_segment(text: str) -> bool:
    return _is_ident(text) or text.isdigit()


def _is_dotted_ident(text: str) -> bool:
    parts = text.split(".")
    if not parts or not _is_ident(parts[0]):
        return False
    return all(_is_name_segment(part) for part in parts)


def _is_time_shaped(value: dict[str, object]) -> bool:
    keys = set(value.keys())
    if len(keys) == 1 and keys <= _TIME_VALUE_SINGLE_KEYS:
        return True
    return "entity" in keys and keys <= {"entity", "field"}


def _is_cmp_value(value: object) -> bool:
    if not isinstance(value, dict):
        return False
    return "cmp" in value and "value" in value
