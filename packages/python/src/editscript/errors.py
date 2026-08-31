"""Structured errors for EditScript."""

from dataclasses import dataclass

ERROR_CODES: frozenset[str] = frozenset(
    {
        "PARSE",
        "UNKNOWN_VERB",
        "UNRESOLVED_ENTITY",
        "UNNAMED_SPEAKER",
        "CONSTRAINT",
        "UNSUPPORTED_OP",
        "NOT_READY",
        "SPEND_REQUIRED",
    }
)


@dataclass(frozen=True)
class EditError(Exception):
    code: str
    message: str
    line: int | None = None
    column: int | None = None

    def __post_init__(self) -> None:
        if self.code not in ERROR_CODES:
            raise ValueError(f"unknown error code: {self.code}")

    def to_dict(self) -> dict[str, object]:
        return {
            "ok": False,
            "code": self.code,
            "message": self.message,
            "span": {"line": self.line, "column": self.column},
        }
