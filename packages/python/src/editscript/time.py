"""Rational timeline time — never store positions as float."""

import re
from dataclasses import dataclass
from fractions import Fraction

from editscript.errors import EditError

_DURATION_RE = re.compile(r"^(\d+(?:\.\d+)?)(s|ms|f)$")
_TIMECODE_RE = re.compile(r"^(?:(\d+):)?(\d+):(\d+(?:\.\d+)?)$")


def _parse_decimal(text: str) -> Fraction:
    if "." in text:
        whole, frac = text.split(".", 1)
        if not frac:
            return Fraction(int(whole), 1)
        return Fraction(int(whole) * (10 ** len(frac)) + int(frac), 10 ** len(frac))
    return Fraction(int(text), 1)


@dataclass(frozen=True)
class RationalTime:
    seconds: Fraction

    @classmethod
    def from_seconds(cls, seconds: Fraction) -> "RationalTime":
        return cls(seconds=seconds)

    @classmethod
    def from_ms(cls, ms: int) -> "RationalTime":
        return cls(seconds=Fraction(ms, 1000))

    @classmethod
    def from_frames(cls, n: int, fps: Fraction) -> "RationalTime":
        return cls(seconds=Fraction(n, 1) / fps)

    @classmethod
    def parse(cls, text: str, fps: Fraction) -> "RationalTime":
        stripped = text.strip()
        duration_match = _DURATION_RE.match(stripped)
        if duration_match is not None:
            value_text, unit = duration_match.groups()
            value = _parse_decimal(value_text)
            if unit == "s":
                return cls(seconds=value)
            if unit == "ms":
                return cls(seconds=value / 1000)
            if unit == "f":
                if "." in value_text or value.denominator != 1:
                    raise EditError("PARSE", f"frame count must be an integer: {text!r}")
                return cls.from_frames(int(value), fps)
            raise EditError("PARSE", f"unknown time unit: {unit}")

        timecode_match = _TIMECODE_RE.match(stripped)
        if timecode_match is not None:
            hours_text, minutes_text, seconds_text = timecode_match.groups()
            hours = Fraction(int(hours_text), 1) if hours_text is not None else Fraction(0, 1)
            minutes = Fraction(int(minutes_text), 1)
            seconds = _parse_decimal(seconds_text)
            total = hours * 3600 + minutes * 60 + seconds
            return cls(seconds=total)

        raise EditError("PARSE", f"invalid time: {text!r}")
