"""EditScript AST types and JSON serialization."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from editscript.errors import EditError
from editscript.time import RationalTime

_TIME_VALUE_SINGLE_KEYS = frozenset({"s", "ms", "f", "b", "tc"})


@dataclass
class EntitySelector:
    id: str
    type: Literal["entity"] = "entity"
    namespace: str | None = None
    quoted: bool = False


@dataclass
class RangeSelector:
    start: object
    end: object
    type: Literal["range"] = "range"
    clock: Literal["src", "tl"] | None = None
    entity: str | None = None


@dataclass
class QueryPredicate:
    pred: str
    cmp: str | None = None
    value: object | None = None
    eq: Selector | None = None


@dataclass
class QuerySelector:
    all: list[QueryPredicate] | None = None
    any: list[QueryPredicate] | None = None
    type: Literal["query"] = "query"


@dataclass
class UnionSelector:
    items: list[Selector]
    type: Literal["union"] = "union"


Selector = EntitySelector | RangeSelector | QuerySelector | UnionSelector


@dataclass
class Constraint:
    name: str
    target: Selector | None = None
    value: object | None = None


@dataclass
class Placement:
    track: str | EntitySelector
    at: object | None = None


@dataclass
class Op:
    op: str
    selector: Selector | None = None
    params: dict[str, object] = field(default_factory=dict)
    placement: Placement | None = None


@dataclass
class Script:
    version: int
    scope: Selector | None = None
    constraints: list[Constraint] = field(default_factory=list)
    ops: list[Op] = field(default_factory=list)


def _require_dict(data: object, label: str) -> dict[str, object]:
    if not isinstance(data, dict):
        raise EditError("PARSE", f"{label} must be an object")
    return data


def _is_time_value(data: object) -> bool:
    if not isinstance(data, dict):
        return False
    keys = set(data.keys())
    if len(keys) == 1 and keys <= _TIME_VALUE_SINGLE_KEYS:
        return True
    return "entity" in keys and keys <= {"entity", "field"}


def _ingest_time_value(data: object) -> object:
    obj = _require_dict(data, "time value")
    RationalTime.validate_json(obj)
    return obj


def _ingest_value(data: object) -> object:
    if _is_time_value(data):
        return _ingest_time_value(data)
    if isinstance(data, list):
        return [_ingest_value(item) for item in data]
    if isinstance(data, dict):
        return {key: _ingest_value(val) for key, val in data.items()}
    return data


def _selector_from_json(data: object) -> Selector:
    obj = _require_dict(data, "selector")
    sel_type = obj.get("type")
    if sel_type == "entity":
        entity_id = obj.get("id")
        if not isinstance(entity_id, str):
            raise EditError("PARSE", "entity selector requires id")
        namespace = obj.get("namespace")
        if namespace is not None and not isinstance(namespace, str):
            raise EditError("PARSE", "entity namespace must be a string")
        quoted_raw = obj.get("quoted", False)
        if quoted_raw is not False and quoted_raw is not True:
            raise EditError("PARSE", "entity quoted must be a boolean")
        return EntitySelector(id=entity_id, namespace=namespace, quoted=quoted_raw)
    if sel_type == "range":
        start = obj.get("start")
        end = obj.get("end")
        if start is None or end is None:
            raise EditError("PARSE", "range selector requires start and end")
        clock = obj.get("clock")
        if clock is not None and clock not in ("src", "tl"):
            raise EditError("PARSE", "range clock must be src or tl")
        entity = obj.get("entity")
        if entity is not None and not isinstance(entity, str):
            raise EditError("PARSE", "range entity must be a string")
        return RangeSelector(
            start=_ingest_time_value(start),
            end=_ingest_time_value(end),
            clock=clock,
            entity=entity,
        )
    if sel_type == "query":
        has_all = "all" in obj
        has_any = "any" in obj
        if has_all == has_any:
            raise EditError("PARSE", "query selector requires exactly one of all or any")
        if has_all:
            all_raw = obj.get("all")
            if not isinstance(all_raw, list):
                raise EditError("PARSE", "query selector all must be an array")
            return QuerySelector(all=[_predicate_from_json(item) for item in all_raw])
        any_raw = obj.get("any")
        if not isinstance(any_raw, list):
            raise EditError("PARSE", "query selector any must be an array")
        return QuerySelector(any=[_predicate_from_json(item) for item in any_raw])
    if sel_type == "union":
        items_raw = obj.get("items")
        if not isinstance(items_raw, list) or len(items_raw) < 2:
            raise EditError("PARSE", "union selector requires at least two items")
        return UnionSelector(items=[_selector_from_json(item) for item in items_raw])
    raise EditError("PARSE", f"unknown selector type: {sel_type!r}")


def _predicate_from_json(data: object) -> QueryPredicate:
    obj = _require_dict(data, "query predicate")
    pred = obj.get("pred")
    if not isinstance(pred, str):
        raise EditError("PARSE", "query predicate requires pred")
    cmp = obj.get("cmp")
    if cmp is not None and not isinstance(cmp, str):
        raise EditError("PARSE", "query predicate cmp must be a string")
    value_raw = obj.get("value")
    value = _ingest_value(value_raw) if value_raw is not None else None
    eq_raw = obj.get("eq")
    eq = _selector_from_json(eq_raw) if eq_raw is not None else None
    return QueryPredicate(pred=pred, cmp=cmp, value=value, eq=eq)


def _placement_from_json(data: object) -> Placement:
    obj = _require_dict(data, "placement")
    track_raw = obj.get("track")
    if track_raw is None:
        raise EditError("PARSE", "placement requires track")
    if isinstance(track_raw, str):
        track: str | EntitySelector = track_raw
    else:
        track = _selector_from_json(track_raw)
        if not isinstance(track, EntitySelector):
            raise EditError("PARSE", "placement track entity must be an entity selector")
    at_raw = obj.get("at")
    at = _ingest_time_value(at_raw) if at_raw is not None else None
    return Placement(track=track, at=at)


def _constraint_from_json(data: object) -> Constraint:
    obj = _require_dict(data, "constraint")
    name = obj.get("name")
    if not isinstance(name, str):
        raise EditError("PARSE", "constraint requires name")
    target_raw = obj.get("target")
    target = _selector_from_json(target_raw) if target_raw is not None else None
    value_raw = obj.get("value")
    value = _ingest_value(value_raw) if value_raw is not None else None
    return Constraint(name=name, target=target, value=value)


def _op_from_json(data: object) -> Op:
    obj = _require_dict(data, "op")
    op = obj.get("op")
    if not isinstance(op, str):
        raise EditError("PARSE", "op requires op name")
    selector_raw = obj.get("selector")
    selector = _selector_from_json(selector_raw) if selector_raw is not None else None
    params_raw = obj.get("params", {})
    if not isinstance(params_raw, dict):
        raise EditError("PARSE", "op params must be an object")
    placement_raw = obj.get("placement")
    placement = _placement_from_json(placement_raw) if placement_raw is not None else None
    params = {key: _ingest_value(val) for key, val in params_raw.items()}
    return Op(op=op, selector=selector, params=params, placement=placement)


def script_from_json(data: object) -> Script:
    obj = _require_dict(data, "script")
    version = obj.get("version")
    if version != 1:
        raise EditError("PARSE", "unknown version")
    scope_raw = obj.get("scope")
    scope = _selector_from_json(scope_raw) if scope_raw is not None else None
    constraints_raw = obj.get("constraints", [])
    if not isinstance(constraints_raw, list):
        raise EditError("PARSE", "constraints must be an array")
    ops_raw = obj.get("ops", [])
    if not isinstance(ops_raw, list):
        raise EditError("PARSE", "ops must be an array")
    return Script(
        version=1,
        scope=scope,
        constraints=[_constraint_from_json(item) for item in constraints_raw],
        ops=[_op_from_json(item) for item in ops_raw],
    )


def _selector_to_json(selector: Selector) -> dict[str, object]:
    if isinstance(selector, EntitySelector):
        result: dict[str, object] = {"type": "entity", "id": selector.id}
        if selector.namespace is not None:
            result["namespace"] = selector.namespace
        if selector.quoted:
            result["quoted"] = True
        return result
    if isinstance(selector, RangeSelector):
        result = {
            "type": "range",
            "start": selector.start,
            "end": selector.end,
        }
        if selector.clock is not None:
            result["clock"] = selector.clock
        if selector.entity is not None:
            result["entity"] = selector.entity
        return result
    if isinstance(selector, QuerySelector):
        has_all = selector.all is not None
        has_any = selector.any is not None
        if has_all == has_any:
            raise EditError("PARSE", "query selector requires exactly one of all or any")
        if selector.all is not None:
            return {
                "type": "query",
                "all": [_predicate_to_json(pred) for pred in selector.all],
            }
        assert selector.any is not None
        return {
            "type": "query",
            "any": [_predicate_to_json(pred) for pred in selector.any],
        }
    if isinstance(selector, UnionSelector):
        return {
            "type": "union",
            "items": [_selector_to_json(item) for item in selector.items],
        }
    raise EditError("PARSE", f"unknown selector type: {type(selector)!r}")


def _predicate_to_json(pred: QueryPredicate) -> dict[str, object]:
    result: dict[str, object] = {"pred": pred.pred}
    if pred.cmp is not None:
        result["cmp"] = pred.cmp
    if pred.value is not None:
        result["value"] = pred.value
    if pred.eq is not None:
        result["eq"] = _selector_to_json(pred.eq)
    return result


def _placement_to_json(placement: Placement) -> dict[str, object]:
    track: object
    if isinstance(placement.track, EntitySelector):
        track = _selector_to_json(placement.track)
    else:
        track = placement.track
    result: dict[str, object] = {"track": track}
    if placement.at is not None:
        result["at"] = placement.at
    return result


def _constraint_to_json(constraint: Constraint) -> dict[str, object]:
    result: dict[str, object] = {"name": constraint.name}
    if constraint.target is not None:
        result["target"] = _selector_to_json(constraint.target)
    if constraint.value is not None:
        result["value"] = constraint.value
    return result


def _op_to_json(op: Op) -> dict[str, object]:
    result: dict[str, object] = {"op": op.op}
    if op.selector is not None:
        result["selector"] = _selector_to_json(op.selector)
    if op.params:
        result["params"] = dict(op.params)
    if op.placement is not None:
        result["placement"] = _placement_to_json(op.placement)
    return result


def script_to_json(script: Script) -> dict[str, object]:
    result: dict[str, object] = {
        "version": script.version,
        "constraints": [_constraint_to_json(item) for item in script.constraints],
        "ops": [_op_to_json(item) for item in script.ops],
    }
    if script.scope is not None:
        result["scope"] = _selector_to_json(script.scope)
    return result
