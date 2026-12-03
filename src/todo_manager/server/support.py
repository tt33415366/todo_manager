import json
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date
from typing import Any

from mcp.server.fastmcp.exceptions import ToolError
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session, sessionmaker

from ..domain.actors import Actor
from ..domain.errors import DomainError, RuleViolation
from ..domain.lists import TaskDraft
from .auth import current_actor


class TaskInput(BaseModel):
    title: str
    brief: str = ""
    deadline: str | None = Field(default=None, description="Optional due date, YYYY-MM-DD")


def parse_date(value: str | None, field: str) -> date | None:
    if value is None:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise RuleViolation(f"{field} must be a date formatted YYYY-MM-DD, got {value!r}") from None


def drafts_from(inputs: list[TaskInput]) -> list[TaskDraft]:
    return [TaskDraft(item.title, item.brief, parse_date(item.deadline, "deadline")) for item in inputs]


def given(**values: Any) -> dict[str, Any]:
    """Keep only arguments the caller actually supplied (not None)."""
    return {key: value for key, value in values.items() if value is not None}


def with_notice(result: dict[str, Any], notice: str | None) -> dict[str, Any]:
    if notice:
        result["notice"] = notice
    return result


def describe(error: DomainError) -> str:
    details = getattr(error, "details", None)
    return f"{error}\n{json.dumps(details)}" if details else str(error)


@contextmanager
def unit_of_work(session_factory: sessionmaker[Session]) -> Iterator[tuple[Session, Actor]]:
    """One MCP tool call = one transaction attributed to the authenticated Agent."""
    actor = current_actor.get()
    if actor is None:
        raise ToolError("Not authenticated")
    with session_factory() as session:
        try:
            yield session, actor
            session.commit()
        except DomainError as error:
            session.rollback()
            raise ToolError(describe(error)) from error
        except BaseException:
            session.rollback()
            raise
