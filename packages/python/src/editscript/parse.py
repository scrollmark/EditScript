"""Parse EditScript .oe text into an AST."""

from __future__ import annotations

import re
from fractions import Fraction

from editscript.ast import Script, script_from_json
from editscript.errors import EditError
from editscript.time import RationalTime

CLOSED_VERBS: frozenset[str] = frozenset(
    {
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
    }
)

_IDENT_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_-]*")
_UINT_RE = re.compile(r"[0-9]+")
_DURATION_RE = re.compile(r"-?\d+(?:\.\d+)?(?:ms|s|f|b)(?![A-Za-z0-9_])")
_TIMECODE_RE = re.compile(r"\d+:\d+(?::\d+)?(?:\.\d+)?")
_NUMBER_RE = re.compile(r"-?\d+(?:\.\d+)?")
_CMP_OPS: tuple[str, ...] = (">=", "<=", "==", ">", "<", "=")
_UNIT_SUFFIX_RE = re.compile(r"[A-Za-z][A-Za-z0-9]*")


def parse_oe(text: str, *, fps: Fraction = Fraction(30, 1)) -> Script:
    return _Parser(text, fps).parse_script()


def parse_value_token(text: str, *, fps: Fraction = Fraction(30, 1)) -> object:
    parser = _Parser(text, fps)
    parser._skip_horizontal()
    if parser._eof():
        raise EditError("PARSE", "expected value")
    value = parser._parse_value()
    parser._skip_horizontal()
    if not parser._eof():
        raise EditError("PARSE", "unexpected trailing input")
    return value


class _Parser:
    def __init__(self, text: str, fps: Fraction) -> None:
        self.text = text
        self.fps = fps
        self.i = 0

    def parse_script(self) -> Script:
        ops: list[dict[str, object]] = []
        constraints: list[dict[str, object]] = []
        scope: dict[str, object] | None = None
        self._skip_separators()
        while not self._eof():
            if self._peek() == "/":
                ops.append(self._parse_statement())
            elif self._peek() == "!":
                constraints.append(self._parse_constraint())
            elif self._looking_at_word("scope"):
                scope = self._parse_scope()
            else:
                raise self._error("PARSE", "expected scope, constraint, or /verb")
            self._skip_separators()
        data: dict[str, object] = {
            "version": 1,
            "constraints": constraints,
            "ops": ops,
        }
        if scope is not None:
            data["scope"] = scope
        return script_from_json(data)

    def _parse_scope(self) -> dict[str, object]:
        self._expect_word("scope")
        self._skip_horizontal()
        selector = self._parse_selector()
        self._finish_statement()
        return selector

    def _parse_constraint(self) -> dict[str, object]:
        start = self.i
        if self._peek() != "!":
            raise self._error("PARSE", "expected '!'", start)
        self._advance()
        name = self._parse_ident()
        result: dict[str, object] = {"name": name}
        if self._continue_statement():
            if self._peek() == "@" or self._looking_at_word("where") or self._peek() == "[":
                result["target"] = self._parse_selector()
            elif self._starts_with_cmp():
                cmp_op = self._parse_cmp()
                self._skip_horizontal()
                result["value"] = {"cmp": cmp_op, "value": self._parse_value()}
            else:
                result["value"] = self._parse_value()
        self._finish_statement()
        return result

    def _parse_statement(self) -> dict[str, object]:
        if self._peek() != "/":
            raise self._error("PARSE", "expected '/'")
        self._advance()
        verb_start = self.i
        verb = self._parse_ident()
        if verb not in CLOSED_VERBS:
            raise self._error("UNKNOWN_VERB", f"unknown verb: {verb}", verb_start)
        op: dict[str, object] = {"op": verb}
        params: dict[str, object] = {}
        if self._continue_statement():
            if self._at_selector_start():
                op["selector"] = self._parse_selector_maybe_juxtaposed()
        while self._continue_statement():
            if self._starts_with("->"):
                op["placement"] = self._parse_placement()
                continue
            if self._at_ident():
                key, value = self._parse_param()
                params[key] = value
                continue
            raise self._error("PARSE", "expected param, placement, or end of statement")
        if params:
            op["params"] = params
        return op

    def _at_selector_start(self) -> bool:
        return self._peek() == "@" or self._peek() == "[" or self._looking_at_word("where")

    def _parse_selector_maybe_juxtaposed(self) -> dict[str, object]:
        items = [self._parse_attached_selector()]
        while self._continue_statement() and self._at_selector_start():
            items.append(self._parse_attached_selector())
        if len(items) == 1:
            return items[0]
        return {"type": "union", "items": items}

    def _parse_attached_selector(self) -> dict[str, object]:
        selector = self._parse_selector()
        if selector.get("type") == "entity" and self._continue_statement() and self._peek() == "[":
            rng = self._parse_range()
            entity_id = selector["id"]
            namespace = selector.get("namespace")
            if isinstance(namespace, str):
                rng["entity"] = f"{namespace}:{entity_id}"
            else:
                rng["entity"] = entity_id
            return rng
        return selector

    def _parse_selector(self) -> dict[str, object]:
        if self._looking_at_word("where"):
            return self._parse_query()
        if self._peek() == "@":
            return self._parse_entity()
        if self._peek() == "[":
            return self._parse_range()
        raise self._error("PARSE", "expected selector")

    def _parse_entity(self) -> dict[str, object]:
        if self._peek() != "@":
            raise self._error("PARSE", "expected '@'")
        self._advance()
        if self._peek() == '"':
            entity_id = self._parse_string()
            result: dict[str, object] = {"type": "entity", "id": entity_id, "quoted": True}
            return result
        first = self._parse_ident()
        namespace: str | None = None
        entity_id = first
        if self._peek() == ":" and self._next_is_ident(self.i + 1):
            self._advance()
            namespace = first
            entity_id = self._parse_ident()
        while self._peek() == ".":
            self._advance()
            entity_id = f"{entity_id}.{self._parse_name_segment()}"
        if self._peek() == "[":
            rng = self._parse_timespec_brackets()
            rng["entity"] = f"{namespace}:{entity_id}" if namespace is not None else entity_id
            return rng
        result = {"type": "entity", "id": entity_id}
        if namespace is not None:
            result["namespace"] = namespace
        return result

    def _parse_timespec_brackets(self) -> dict[str, object]:
        if self._peek() != "[":
            raise self._error("PARSE", "expected '['")
        self._advance()
        self._skip_horizontal()
        clock: str | None = None
        if self._looking_at_word("src") or self._looking_at_word("tl"):
            clock_word = self._parse_ident()
            self._skip_horizontal()
            if self._peek() != ":":
                raise self._error("PARSE", "expected ':' after clock")
            self._advance()
            self._skip_horizontal()
            clock = clock_word
        start = self._parse_time()
        self._skip_horizontal()
        if not self._starts_with(".."):
            raise self._error("PARSE", "expected '..' in range")
        self._advance(2)
        self._skip_horizontal()
        end = self._parse_time()
        self._skip_horizontal()
        if self._peek() != "]":
            raise self._error("PARSE", "expected ']'")
        self._advance()
        rng: dict[str, object] = {"type": "range", "start": start, "end": end}
        if clock is not None:
            rng["clock"] = clock
        return rng

    def _parse_range(self) -> dict[str, object]:
        if self._peek() != "[":
            raise self._error("PARSE", "expected '['")
        self._advance()
        self._skip_horizontal()
        start = self._parse_time()
        self._skip_horizontal()
        if not self._starts_with(".."):
            raise self._error("PARSE", "expected '..' in range")
        self._advance(2)
        self._skip_horizontal()
        end = self._parse_time()
        self._skip_horizontal()
        if self._peek() != "]":
            raise self._error("PARSE", "expected ']'")
        self._advance()
        return {"type": "range", "start": start, "end": end}

    def _parse_query(self) -> dict[str, object]:
        self._expect_word("where")
        self._skip_horizontal()
        preds = [self._parse_pred()]
        combinator: str | None = None
        while self._continue_statement() and self._peek() in ("&", "|"):
            op = self._peek()
            if combinator is not None and op != combinator:
                raise self._error("PARSE", "mixed '&' and '|' in where without grouping")
            combinator = op
            self._advance()
            self._skip_horizontal()
            preds.append(self._parse_pred())
        key = "any" if combinator == "|" else "all"
        return {"type": "query", key: preds}

    def _parse_pred(self) -> dict[str, object]:
        name = self._parse_ident()
        self._skip_horizontal()
        cmp_op = self._parse_cmp()
        self._skip_horizontal()
        value = self._parse_value()
        if cmp_op == "=" and isinstance(value, dict) and value.get("type") == "entity":
            return {"pred": name, "eq": value}
        return {"pred": name, "cmp": cmp_op, "value": value}

    def _parse_param(self) -> tuple[str, object]:
        name = self._parse_ident()
        self._skip_horizontal()
        if self._peek() == "=":
            self._advance()
            self._skip_horizontal()
            return name, self._parse_value()
        return name, True

    def _parse_placement(self) -> dict[str, object]:
        if not self._starts_with("->"):
            raise self._error("PARSE", "expected '->'")
        self._advance(2)
        self._skip_horizontal()
        if self._peek() == "@":
            entity_track = self._parse_entity()
            if entity_track.get("type") != "entity":
                raise self._error("PARSE", "placement track must be an entity")
            track: str | dict[str, object] = entity_track
        else:
            track = self._parse_ident()
        result: dict[str, object] = {"track": track}
        self._skip_horizontal()
        if self._peek() == "@":
            self._advance()
            self._skip_horizontal()
            result["at"] = self._parse_time()
        return result

    def _parse_value(self) -> object:
        if self._peek() == '"':
            return self._parse_string()
        if self._peek() == "[":
            return self._parse_bracket_value()
        if self._peek() == "@":
            entity = self._parse_entity()
            self._skip_horizontal()
            if self._peek() == ":":
                saved = self.i
                self._advance()
                self._skip_horizontal()
                if self._at_scalar_start():
                    attached = self._parse_scalar()
                    return {"target": entity, "value": attached}
                self.i = saved
            return entity
        if self._looking_at_word("true"):
            self._expect_word("true")
            return True
        if self._looking_at_word("false"):
            self._expect_word("false")
            return False
        if self._match(_DURATION_RE) is not None:
            return self._parse_duration()
        if self._match(_TIMECODE_RE) is not None:
            return self._parse_timecode()
        if self._match(_NUMBER_RE) is not None:
            return self._parse_number_value()
        if self._at_ident():
            return self._parse_ident()
        raise self._error("PARSE", "expected value")

    def _parse_bracket_value(self) -> object:
        start = self.i
        if self._peek() != "[":
            raise self._error("PARSE", "expected '['")
        self._advance()
        self._skip_horizontal()
        if self._peek() == "]":
            self._advance()
            return []
        first = self._parse_value()
        self._skip_horizontal()
        if self._starts_with(".."):
            if not _is_time_shaped(first):
                self.i = start
                return self._parse_range()
            self._advance(2)
            self._skip_horizontal()
            end = self._parse_time()
            self._skip_horizontal()
            if self._peek() != "]":
                raise self._error("PARSE", "expected ']'")
            self._advance()
            return {"type": "range", "start": first, "end": end}
        items: list[object] = [first]
        while self._peek() == ",":
            self._advance()
            self._skip_horizontal()
            items.append(self._parse_value())
            self._skip_horizontal()
        if self._peek() != "]":
            raise self._error("PARSE", "expected ']' in list")
        self._advance()
        return items

    def _parse_time(self) -> dict[str, object]:
        if self._peek() == "@":
            return self._parse_entity_time()
        if self._match(_DURATION_RE) is not None:
            return self._parse_duration()
        if self._match(_TIMECODE_RE) is not None:
            return self._parse_timecode()
        raise self._error("PARSE", "expected time")

    def _parse_entity_time(self) -> dict[str, object]:
        if self._peek() != "@":
            raise self._error("PARSE", "expected '@'")
        self._advance()
        entity_id = self._parse_ident()
        field: str | None = None
        if self._peek() == ".":
            self._advance()
            field = self._parse_ident()
            while self._peek() == ".":
                self._advance()
                field = f"{field}.{self._parse_ident()}"
        result: dict[str, object] = {"entity": entity_id}
        if field is not None:
            result["field"] = field
        return result

    def _parse_duration(self) -> dict[str, object]:
        match = self._match(_DURATION_RE)
        if match is None:
            raise self._error("PARSE", "expected duration")
        token = match.group(0)
        self._advance(len(token))
        sign = -1 if token.startswith("-") else 1
        body = token[1:] if sign == -1 else token
        if body.endswith("ms"):
            num_text = body[:-2]
            unit = "ms"
        elif body.endswith("s"):
            num_text = body[:-1]
            unit = "s"
        elif body.endswith("f"):
            num_text = body[:-1]
            unit = "f"
        else:
            num_text = body[:-1]
            unit = "b"
        if unit == "b":
            if "." in num_text:
                raise self._error("PARSE", f"beat count must be an integer: {token!r}")
            return {"b": sign * int(num_text)}
        RationalTime.parse(f"{num_text}{unit}", self.fps)
        if unit == "s":
            if "." in num_text:
                seconds: int | str = num_text if sign == 1 else f"-{num_text}"
                return {"s": seconds}
            return {"s": sign * int(num_text)}
        if "." in num_text:
            raise self._error("PARSE", f"{unit} count must be an integer: {token!r}")
        return {unit: sign * int(num_text)}

    def _parse_timecode(self) -> dict[str, object]:
        match = self._match(_TIMECODE_RE)
        if match is None:
            raise self._error("PARSE", "expected timecode")
        token = match.group(0)
        RationalTime.parse(token, self.fps)
        self._advance(len(token))
        return {"tc": token}

    def _parse_number_value(self) -> object:
        match = self._match(_NUMBER_RE)
        if match is None:
            raise self._error("PARSE", "expected number")
        num_text = match.group(0)
        self._advance(len(num_text))
        unit_match = _UNIT_SUFFIX_RE.match(self.text, self.i)
        if unit_match is not None:
            unit = unit_match.group(0)
            self._advance(len(unit))
            return f"{num_text}{unit}"
        self._skip_horizontal()
        if self._starts_with(".."):
            self._advance(2)
            self._skip_horizontal()
            end_match = self._match(_NUMBER_RE)
            if end_match is None:
                raise self._error("PARSE", "expected number after '..'")
            end_text = end_match.group(0)
            self._advance(len(end_text))
            return {"start": _number_token(num_text), "end": _number_token(end_text)}
        return _number_token(num_text)

    def _parse_scalar(self) -> object:
        if self._match(_DURATION_RE) is not None:
            return self._parse_duration()
        if self._match(_TIMECODE_RE) is not None:
            return self._parse_timecode()
        if self._match(_NUMBER_RE) is not None:
            return self._parse_number_value()
        if self._peek() == '"':
            return self._parse_string()
        raise self._error("PARSE", "expected scalar value")

    def _at_scalar_start(self) -> bool:
        return (
            self._match(_DURATION_RE) is not None
            or self._match(_TIMECODE_RE) is not None
            or self._match(_NUMBER_RE) is not None
            or self._peek() == '"'
        )

    def _parse_string(self) -> str:
        if self._peek() != '"':
            raise self._error("PARSE", "expected string")
        self._advance()
        chars: list[str] = []
        while not self._eof() and self._peek() != '"':
            ch = self._peek()
            if ch == "\\":
                self._advance()
                if self._eof():
                    raise self._error("PARSE", "unterminated string escape")
                escaped = self._peek()
                if escaped == '"':
                    chars.append('"')
                elif escaped == "\\":
                    chars.append("\\")
                else:
                    chars.append(escaped)
                self._advance()
                continue
            if ch == "\n":
                raise self._error("PARSE", "unterminated string")
            chars.append(ch)
            self._advance()
        if self._peek() != '"':
            raise self._error("PARSE", "unterminated string")
        self._advance()
        return "".join(chars)

    def _parse_ident(self) -> str:
        match = self._match(_IDENT_RE)
        if match is None:
            raise self._error("PARSE", "expected identifier")
        ident = match.group(0)
        self._advance(len(ident))
        return ident

    def _parse_name_segment(self) -> str:
        ident = self._match(_IDENT_RE)
        if ident is not None:
            segment = ident.group(0)
            self._advance(len(segment))
            return segment
        uint = self._match(_UINT_RE)
        if uint is not None:
            segment = uint.group(0)
            self._advance(len(segment))
            return segment
        raise self._error("PARSE", "expected name segment")

    def _parse_cmp(self) -> str:
        for op in _CMP_OPS:
            if self._starts_with(op):
                self._advance(len(op))
                return op
        raise self._error("PARSE", "expected comparison operator")

    def _starts_with_cmp(self) -> bool:
        return any(self._starts_with(op) for op in _CMP_OPS)

    def _finish_statement(self) -> None:
        if self._continue_statement():
            raise self._error("PARSE", "unexpected token after statement")

    def _continue_statement(self) -> bool:
        self._skip_horizontal()
        self._skip_comment()
        self._skip_horizontal()
        if self._eof():
            return False
        if self._peek() != "\n":
            return True
        if self._continuation_ahead():
            self._consume_continuation()
            return self._continue_statement()
        return False

    def _continuation_ahead(self) -> bool:
        j = self.i
        if j >= len(self.text) or self.text[j] != "\n":
            return False
        j += 1
        indent = 0
        while j < len(self.text) and self.text[j] in " \t":
            indent += 1
            j += 1
        if j >= len(self.text) or self.text[j] in "\n#":
            return False
        return indent > 0

    def _consume_continuation(self) -> None:
        if self._peek() == "\n":
            self._advance()
        while not self._eof() and self._peek() in " \t":
            self._advance()

    def _skip_separators(self) -> None:
        while not self._eof():
            self._skip_horizontal()
            self._skip_comment()
            if self._peek() == "\n":
                self._advance()
                continue
            break

    def _skip_horizontal(self) -> None:
        while not self._eof() and self._peek() in " \t\r":
            self._advance()

    def _skip_comment(self) -> None:
        if self._peek() != "#":
            return
        while not self._eof() and self._peek() != "\n":
            self._advance()

    def _expect_word(self, word: str) -> None:
        if not self._looking_at_word(word):
            raise self._error("PARSE", f"expected {word!r}")
        self._advance(len(word))

    def _looking_at_word(self, word: str) -> bool:
        if not self._starts_with(word):
            return False
        end = self.i + len(word)
        if end < len(self.text) and _is_ident_char(self.text[end]):
            return False
        return True

    def _at_ident(self) -> bool:
        return self._match(_IDENT_RE) is not None

    def _next_is_ident(self, index: int) -> bool:
        return _IDENT_RE.match(self.text, index) is not None

    def _match(self, pattern: re.Pattern[str]) -> re.Match[str] | None:
        return pattern.match(self.text, self.i)

    def _starts_with(self, token: str) -> bool:
        return self.text.startswith(token, self.i)

    def _peek(self) -> str:
        if self._eof():
            return ""
        return self.text[self.i]

    def _advance(self, n: int = 1) -> None:
        self.i += n

    def _eof(self) -> bool:
        return self.i >= len(self.text)

    def _error(self, code: str, message: str, index: int | None = None) -> EditError:
        pos = self.i if index is None else index
        line = self.text.count("\n", 0, pos) + 1
        last_nl = self.text.rfind("\n", 0, pos)
        column = pos - last_nl if last_nl >= 0 else pos + 1
        return EditError(code, message, line=line, column=column)


def _is_ident_char(ch: str) -> bool:
    return ch.isalnum() or ch in "_-"


def _is_time_shaped(value: object) -> bool:
    if not isinstance(value, dict):
        return False
    keys = set(value.keys())
    if len(keys) == 1 and keys <= {"s", "ms", "f", "b", "tc"}:
        return True
    return "entity" in keys and keys <= {"entity", "field"}


def _number_token(text: str) -> int | str:
    if "." in text:
        return text
    return int(text)
