"""Semantic index and selector resolution."""

from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction

from editscript.ast import EntitySelector, QueryPredicate, QuerySelector, RangeSelector, Selector, UnionSelector
from editscript.errors import EditError
from editscript.time import RationalTime
from editscript.timeline import Timeline


@dataclass(frozen=True)
class Word:
    text: str
    start: RationalTime
    end: RationalTime
    speaker_cluster: str


@dataclass(frozen=True)
class Index:
    words: list[Word]
    markers: dict[str, tuple[RationalTime, RationalTime]]
    clips: dict[str, str]
    characters: dict[str, str]


def resolve(
    index: Index,
    selector: Selector,
    timeline: Timeline | None = None,
) -> list[tuple[RationalTime, RationalTime]]:
    if isinstance(selector, EntitySelector):
        return _resolve_entity(index, selector)
    if isinstance(selector, RangeSelector):
        return _resolve_range(index, selector, timeline)
    if isinstance(selector, QuerySelector):
        return _resolve_query(index, selector)
    if isinstance(selector, UnionSelector):
        ranges: list[tuple[RationalTime, RationalTime]] = []
        for item in selector.items:
            ranges.extend(resolve(index, item, timeline))
        return ranges
    raise EditError("PARSE", f"unknown selector type: {type(selector)!r}")


def _resolve_entity(index: Index, selector: EntitySelector) -> list[tuple[RationalTime, RationalTime]]:
    if selector.quoted:
        return _resolve_quote(index, selector.id)
    if selector.namespace == "speaker":
        return _resolve_speaker(index, selector.id)
    if selector.namespace is not None:
        raise EditError("UNRESOLVED_ENTITY", f"unknown namespace {selector.namespace!r}")
    if selector.id in index.characters:
        return _resolve_speaker(index, selector.id)
    if selector.id in index.markers:
        return [index.markers[selector.id]]
    if selector.id in index.clips:
        raise EditError("UNRESOLVED_ENTITY", f"clip {selector.id!r} has no time range")
    if _looks_like_clip(selector.id):
        raise EditError("UNRESOLVED_ENTITY", f"unknown clip {selector.id!r}")
    if index.markers:
        raise EditError("UNRESOLVED_ENTITY", f"unknown marker {selector.id!r}")
    raise EditError("UNNAMED_SPEAKER", f"@{selector.id} is not a confirmed character")


def _looks_like_clip(entity_id: str) -> bool:
    return entity_id.startswith("clip-")


def _resolve_speaker(index: Index, name: str) -> list[tuple[RationalTime, RationalTime]]:
    if name not in index.characters:
        raise EditError("UNNAMED_SPEAKER", f"@{name} is not a confirmed character")
    cluster_id = index.characters[name]
    words = [word for word in index.words if word.speaker_cluster == cluster_id]
    if not words:
        return []
    words = sorted(words, key=lambda word: word.start.seconds)
    return [(words[0].start, words[-1].end)]


def _resolve_quote(index: Index, quote: str) -> list[tuple[RationalTime, RationalTime]]:
    needle = [part.lower() for part in quote.split()]
    if not needle:
        raise EditError("UNRESOLVED_ENTITY", "empty quote")
    haystack = [word.text.lower() for word in index.words]
    ranges: list[tuple[RationalTime, RationalTime]] = []
    width = len(needle)
    for start in range(len(haystack) - width + 1):
        if haystack[start : start + width] == needle:
            first = index.words[start]
            last = index.words[start + width - 1]
            ranges.append((first.start, last.end))
    if not ranges:
        raise EditError("UNRESOLVED_ENTITY", f"quote {quote!r} not found")
    return ranges


def _resolve_range(
    index: Index,
    selector: RangeSelector,
    timeline: Timeline | None,
) -> list[tuple[RationalTime, RationalTime]]:
    start = _resolve_time_value(index, selector.start)
    end = _resolve_time_value(index, selector.end)
    if selector.clock != "tl":
        return [(start, end)]
    if timeline is None:
        raise EditError("PARSE", "tl range requires a timeline")
    mapped = _timeline_span_to_source(timeline, start, end)
    if not mapped:
        raise EditError("UNRESOLVED_ENTITY", "selector has no overlap with the current timeline")
    return mapped


def _timeline_span_to_source(
    timeline: Timeline,
    start: RationalTime,
    end: RationalTime,
) -> list[tuple[RationalTime, RationalTime]]:
    mapped: list[tuple[RationalTime, RationalTime]] = []
    for track in timeline.tracks:
        for clip in track.clips:
            clip_end = clip.start.seconds + clip.duration.seconds
            lo = start.seconds if start.seconds > clip.start.seconds else clip.start.seconds
            hi = end.seconds if end.seconds < clip_end else clip_end
            if hi <= lo:
                continue
            src_a = clip.source_in.seconds + (lo - clip.start.seconds) * clip.rate
            src_b = clip.source_in.seconds + (hi - clip.start.seconds) * clip.rate
            mapped.append(
                (RationalTime.from_seconds(src_a), RationalTime.from_seconds(src_b))
            )
    return mapped


def _resolve_query(index: Index, selector: QuerySelector) -> list[tuple[RationalTime, RationalTime]]:
    if selector.all is not None:
        return _resolve_preds_all(index, selector.all)
    if selector.any is not None:
        return _resolve_preds_any(index, selector.any)
    raise EditError("PARSE", "query selector requires exactly one of all or any")


def _resolve_preds_all(index: Index, preds: list[QueryPredicate]) -> list[tuple[RationalTime, RationalTime]]:
    cluster_id: str | None = None
    pause: tuple[str, Fraction] | None = None
    for pred in preds:
        if pred.pred == "speaker":
            cluster_id = _speaker_cluster(index, pred)
        elif pred.pred == "pause":
            pause = _pause_cmp(pred)
        else:
            raise EditError("UNRESOLVED_ENTITY", f"unknown query predicate {pred.pred!r}")
    if pause is not None:
        return _pause_ranges(index, cluster_id, pause[0], pause[1])
    if cluster_id is not None:
        words = [word for word in index.words if word.speaker_cluster == cluster_id]
        if not words:
            return []
        words = sorted(words, key=lambda word: word.start.seconds)
        return [(words[0].start, words[-1].end)]
    return []


def _resolve_preds_any(index: Index, preds: list[QueryPredicate]) -> list[tuple[RationalTime, RationalTime]]:
    ranges: list[tuple[RationalTime, RationalTime]] = []
    for pred in preds:
        if pred.pred == "speaker":
            cluster_id = _speaker_cluster(index, pred)
            words = [word for word in index.words if word.speaker_cluster == cluster_id]
            if words:
                words = sorted(words, key=lambda word: word.start.seconds)
                ranges.append((words[0].start, words[-1].end))
        elif pred.pred == "pause":
            cmp_op, minimum = _pause_cmp(pred)
            ranges.extend(_pause_ranges(index, None, cmp_op, minimum))
        else:
            raise EditError("UNRESOLVED_ENTITY", f"unknown query predicate {pred.pred!r}")
    return ranges


def _speaker_cluster(index: Index, pred: QueryPredicate) -> str:
    eq = pred.eq
    if not isinstance(eq, EntitySelector):
        raise EditError("PARSE", "speaker predicate requires an entity")
    if eq.namespace not in (None, "speaker"):
        raise EditError("UNRESOLVED_ENTITY", f"unknown speaker namespace {eq.namespace!r}")
    if eq.id not in index.characters:
        raise EditError("UNNAMED_SPEAKER", f"@{eq.id} is not a confirmed character")
    return index.characters[eq.id]


def _pause_cmp(pred: QueryPredicate) -> tuple[str, Fraction]:
    if pred.cmp is None:
        raise EditError("PARSE", "pause query requires a comparison")
    return pred.cmp, _time_value_seconds(pred.value)


def _pause_ranges(
    index: Index,
    cluster_id: str | None,
    cmp: str,
    minimum: Fraction,
) -> list[tuple[RationalTime, RationalTime]]:
    if cluster_id is None:
        clusters = {word.speaker_cluster for word in index.words}
    else:
        clusters = {cluster_id}
    ranges: list[tuple[RationalTime, RationalTime]] = []
    for cluster in clusters:
        words = sorted(
            [word for word in index.words if word.speaker_cluster == cluster],
            key=lambda word: word.start.seconds,
        )
        for left, right in zip(words, words[1:]):
            gap = right.start.seconds - left.end.seconds
            if _compare(gap, cmp, minimum):
                ranges.append((left.end, right.start))
    return ranges


def _compare(left: Fraction, cmp: str, right: Fraction) -> bool:
    if cmp == ">":
        return left > right
    if cmp == ">=":
        return left >= right
    if cmp == "<":
        return left < right
    if cmp == "<=":
        return left <= right
    if cmp in ("=", "=="):
        return left == right
    raise EditError("PARSE", f"unknown comparison {cmp!r}")


def _time_value_seconds(value: object) -> Fraction:
    if not isinstance(value, dict):
        raise EditError("PARSE", "time value must be an object")
    if "ms" in value:
        ms = value["ms"]
        if type(ms) is not int:
            raise EditError("PARSE", "time value ms must be an integer")
        return Fraction(ms, 1000)
    if "s" in value:
        seconds = value["s"]
        if type(seconds) is int:
            return Fraction(seconds, 1)
        if isinstance(seconds, str):
            return Fraction(seconds)
        raise EditError("PARSE", "time value s must be an integer or string")
    raise EditError("PARSE", "unsupported time value for resolve")


def _resolve_time_value(index: Index, value: object) -> RationalTime:
    if not isinstance(value, dict):
        raise EditError("PARSE", "time value must be an object")
    if "entity" in value:
        entity = value.get("entity")
        if not isinstance(entity, str):
            raise EditError("PARSE", "time value entity must be a string")
        if entity not in index.markers:
            raise EditError("UNRESOLVED_ENTITY", f"unknown marker {entity!r}")
        start, end = index.markers[entity]
        field = value.get("field")
        if field is None or field == "start":
            return start
        if field == "end":
            return end
        raise EditError("UNRESOLVED_ENTITY", f"unknown time field {field!r}")
    return RationalTime.from_seconds(_time_value_seconds(value))
