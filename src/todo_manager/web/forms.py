from datetime import date

from fastapi.responses import RedirectResponse

from ..domain.actors import Actor
from ..domain.errors import RuleViolation

HUMAN = Actor.human()


def form_date(value: str) -> date | None:
    value = value.strip()
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise RuleViolation(f"Invalid date {value!r}; use YYYY-MM-DD") from None


def see_other(url: str) -> RedirectResponse:
    return RedirectResponse(url, status_code=303)
