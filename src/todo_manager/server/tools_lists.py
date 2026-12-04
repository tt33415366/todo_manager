from typing import Any

from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from sqlalchemy.orm import Session, sessionmaker

from ..domain import lists as lists_svc
from ..domain import projects as projects_svc
from ..domain.retrospective import RETROSPECTIVE_TEMPLATE
from .serialize import list_dict, project_dict
from .support import TaskInput, drafts_from, given, parse_date, unit_of_work

STATUS_FILTERS = ("open", "done", "abandoned", "all")


def register(mcp: FastMCP, session_factory: sessionmaker[Session]) -> None:
    @mcp.tool()
    def list_projects(include_archived: bool = False) -> dict[str, Any]:
        """List Projects. The Inbox comes first; archived Projects are hidden unless requested."""
        with unit_of_work(session_factory) as (session, _actor):
            projects = projects_svc.list_projects(session, include_archived)
            return {"projects": [project_dict(p) for p in projects]}

    @mcp.tool()
    def create_project(name: str) -> dict[str, Any]:
        """Create a Project, a long-lived grouping of related Lists. Names are unique."""
        with unit_of_work(session_factory) as (session, actor):
            return project_dict(projects_svc.create_project(session, actor, name))

    @mcp.tool()
    def list_lists(project_id: int | None = None, status: str = "open") -> dict[str, Any]:
        """List Lists, optionally for one Project. status is open (default), done, abandoned or all."""
        if status not in STATUS_FILTERS:
            raise ToolError(f"status must be one of {', '.join(STATUS_FILTERS)}")
        with unit_of_work(session_factory) as (session, _actor):
            found = lists_svc.query_lists(
                session, project_id=project_id, status=None if status == "all" else status
            )
            return {"lists": [list_dict(lst) for lst in found]}

    @mcp.tool()
    def get_list(list_id: int) -> dict[str, Any]:
        """Get one List with its Tasks (in order), Progress and Retrospective."""
        with unit_of_work(session_factory) as (session, _actor):
            return list_dict(lists_svc.get_list(session, list_id), include_tasks=True)

    @mcp.tool()
    def create_list(
        title: str,
        project_id: int | None = None,
        brief: str = "",
        deadline: str | None = None,
        tasks: list[TaskInput] | None = None,
    ) -> dict[str, Any]:
        """Create a List with a Brief (goal and context) and optionally its planned Tasks.

        Without project_id the List goes to the Inbox. deadline is YYYY-MM-DD.
        """
        with unit_of_work(session_factory) as (session, actor):
            lst = lists_svc.create_list(
                session, actor, title,
                project_id=project_id, brief=brief,
                deadline=parse_date(deadline, "deadline"),
                tasks=drafts_from(tasks or []),
            )
            return list_dict(lst, include_tasks=True)

    @mcp.tool()
    def update_list(
        list_id: int,
        title: str | None = None,
        brief: str | None = None,
        retrospective: str | None = None,
        deadline: str | None = None,
        clear_deadline: bool = False,
        project_id: int | None = None,
    ) -> dict[str, Any]:
        """Change a List's title, Brief, Retrospective, Deadline (YYYY-MM-DD) or Project.

        Only the fields you pass are changed; set clear_deadline=true to remove the Deadline.
        """
        with unit_of_work(session_factory) as (session, actor):
            changes = given(title=title, brief=brief, retrospective=retrospective, project_id=project_id)
            if clear_deadline:
                changes["deadline"] = None
            elif deadline is not None:
                changes["deadline"] = parse_date(deadline, "deadline")
            lst = lists_svc.update_list(session, actor, list_id, **changes)
            return list_dict(lst)

    @mcp.tool(
        description=(
            "Mark a List done. Every Task must be done or deferred, and a Retrospective is "
            "required. Write it in Markdown using this structure:\n\n" + RETROSPECTIVE_TEMPLATE
        )
    )
    def complete_list(list_id: int, retrospective: str) -> dict[str, Any]:
        with unit_of_work(session_factory) as (session, actor):
            return list_dict(lists_svc.complete_list(session, actor, list_id, retrospective))

    @mcp.tool()
    def abandon_list(list_id: int, reason: str) -> dict[str, Any]:
        """Give up on a whole List. A reason is required."""
        with unit_of_work(session_factory) as (session, actor):
            return list_dict(lists_svc.abandon_list(session, actor, list_id, reason))

    @mcp.tool()
    def reopen_list(list_id: int) -> dict[str, Any]:
        """Reopen a done or abandoned List. Its Retrospective is kept."""
        with unit_of_work(session_factory) as (session, actor):
            return list_dict(lists_svc.reopen_list(session, actor, list_id))
