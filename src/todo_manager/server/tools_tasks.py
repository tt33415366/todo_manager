from typing import Any

from mcp.server.fastmcp import FastMCP
from sqlalchemy.orm import Session, sessionmaker

from ..domain import tasks as tasks_svc
from ..domain.tasks import TaskResult
from .serialize import task_dict
from .support import TaskInput, drafts_from, given, parse_date, unit_of_work
from .workflow import LIST_FINISHED_HINT


def _reply(result: TaskResult, *, finish_hint: bool = False) -> dict[str, Any]:
    reply = task_dict(result.task)
    if finish_hint and result.list_finished:
        reply["next_step"] = LIST_FINISHED_HINT
    return _with_notice(reply, result)


def _with_notice(reply: dict[str, Any], result: TaskResult) -> dict[str, Any]:
    if result.claimed_by:
        reply["notice"] = f"Task {result.task.id} is currently being worked on by {result.claimed_by}"
    return reply


def register(mcp: FastMCP, session_factory: sessionmaker[Session]) -> None:
    @mcp.tool()
    def add_tasks(list_id: int, tasks: list[TaskInput], position: int | None = None) -> dict[str, Any]:
        """Add Tasks to an open List. They are appended, or inserted at a 0-based position."""
        with unit_of_work(session_factory) as (session, actor):
            added = tasks_svc.add_tasks(session, actor, list_id, drafts_from(tasks), position)
            return {"tasks": [task_dict(task) for task in added]}

    @mcp.tool()
    def update_task(
        task_id: int,
        title: str | None = None,
        brief: str | None = None,
        retrospective: str | None = None,
        deadline: str | None = None,
        clear_deadline: bool = False,
    ) -> dict[str, Any]:
        """Change a Task's title, Brief, Retrospective or Deadline (YYYY-MM-DD).

        Only the fields you pass are changed; set clear_deadline=true to remove the Deadline.
        """
        with unit_of_work(session_factory) as (session, actor):
            changes = given(title=title, brief=brief, retrospective=retrospective)
            if clear_deadline:
                changes["deadline"] = None
            elif deadline is not None:
                changes["deadline"] = parse_date(deadline, "deadline")
            return _reply(tasks_svc.update_task(session, actor, task_id, **changes))

    @mcp.tool()
    def start_task(task_id: int) -> dict[str, Any]:
        """Mark a Task in progress and claim it. If someone else already has it, a notice is returned."""
        with unit_of_work(session_factory) as (session, actor):
            return _reply(tasks_svc.start_task(session, actor, task_id))

    @mcp.tool()
    def complete_task(task_id: int, retrospective: str = "") -> dict[str, Any]:
        """Mark a Task done. A short Retrospective is encouraged but optional.

        When this finishes the last open Task, the reply says so; the List is not closed automatically.
        """
        with unit_of_work(session_factory) as (session, actor):
            return _reply(tasks_svc.complete_task(session, actor, task_id, retrospective), finish_hint=True)

    @mcp.tool()
    def defer_task(task_id: int, reason: str) -> dict[str, Any]:
        """Decide not to do a Task in this List. A reason is required; it can be reopened or moved later."""
        with unit_of_work(session_factory) as (session, actor):
            return _reply(tasks_svc.defer_task(session, actor, task_id, reason), finish_hint=True)

    @mcp.tool()
    def reopen_task(task_id: int) -> dict[str, Any]:
        """Reopen a done or deferred Task. Its Retrospective is kept. The List must be open."""
        with unit_of_work(session_factory) as (session, actor):
            return _reply(tasks_svc.reopen_task(session, actor, task_id))

    @mcp.tool()
    def move_task(task_id: int, target_list_id: int, position: int | None = None) -> dict[str, Any]:
        """Move a Task to another open List, keeping its history. A deferred Task becomes open."""
        with unit_of_work(session_factory) as (session, actor):
            return _reply(tasks_svc.move_task(session, actor, task_id, target_list_id, position))

    @mcp.tool()
    def delete_task(task_id: int) -> dict[str, Any]:
        """Delete a Task you created that is still open (to fix a mistaken breakdown)."""
        with unit_of_work(session_factory) as (session, actor):
            result = tasks_svc.delete_task(session, actor, task_id)
            return _with_notice({"deleted": task_id}, result)
