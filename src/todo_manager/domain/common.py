from typing import Any

from .errors import RuleViolation


class _Unset:
    def __repr__(self) -> str:
        return "UNSET"


# Distinguishes "argument not given" from an explicit None (e.g. clearing a Deadline).
UNSET: Any = _Unset()


def require_text(value: str, field: str) -> str:
    value = value.strip()
    if not value:
        raise RuleViolation(f"{field} must not be empty")
    return value
