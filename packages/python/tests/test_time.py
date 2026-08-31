import pytest
from fractions import Fraction

from editscript.errors import EditError
from editscript.time import RationalTime


def test_error_json() -> None:
    err = EditError("UNRESOLVED_ENTITY", "@nikhil is not a confirmed character", line=4, column=32)
    payload = err.to_dict()
    assert payload["ok"] is False
    assert payload["code"] == "UNRESOLVED_ENTITY"
    assert payload["span"] == {"line": 4, "column": 32}


def test_parse_mixed_units() -> None:
    fps = Fraction(30, 1)
    assert RationalTime.parse("400ms", fps).seconds == Fraction(2, 5)
    assert RationalTime.parse("12s", fps).seconds == Fraction(12, 1)
    assert RationalTime.parse("15f", fps).seconds == Fraction(15, 30)
    assert RationalTime.parse("00:12.4", fps).seconds == Fraction(124, 10)


def test_validate_json_rejects_bool_seconds() -> None:
    with pytest.raises(EditError) as exc_info:
        RationalTime.validate_json({"s": True})
    assert exc_info.value.code == "PARSE"


def test_parse_rejects_non_integer_frames() -> None:
    fps = Fraction(30, 1)
    with pytest.raises(EditError) as exc_info:
        RationalTime.parse("15.5f", fps)
    assert exc_info.value.code == "PARSE"
