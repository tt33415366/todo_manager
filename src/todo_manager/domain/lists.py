# Service functions validate before mutating, so a rejected call leaves the session unchanged.
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from .activity import record
from .actors import Actor
from .common import UNSET, require_text
from .errors import NotFoundError, PermissionDenied, RuleViolation
from .models import Activity, List, ListStatus, Task, TaskStatus, utcnow
from .projects import get_inbox, get_project


@dataclass(frozen=True)
class TaskDraft:
    title: str
    brief: str = ""
    deadline: date | None = None


@dataclass(frozen=True)
class Progress:
    done: int
    counted: int
    deferred: int


def build_task(draft: TaskDraft, actor: Actor) -> Task:
    return Task(
        title=require_text(draft.title, "Task title"),
        brief=draft.brief,
        deadline=draft.deadline,
        status=TaskStatus.OPEN,
        position=0,
        created_by=actor.label,
    )


def get_list(session: Session, list_id: int) -> List:
    lst = session.get(List, list_id)
    if lst is None:
        raise NotFoundError(f"List {list_id} not found")
    return lst


def require_open(lst: List) -> None:
    if lst.status != ListStatus.OPEN:
        raise RuleViolation(f"List {lst.id} is {lst.status}; reopen it first")


def query_lists(
    session: Session, *, project_id: int | None = None, status: str | None = None
) -> list[List]:
    stmt = select(List).order_by(List.created_at, List.id)
    if project_id is not None:
        stmt = stmt.where(List.project_id == project_id)
    if status is not None:
        stmt = stmt.where(List.status == status)
    return list(session.scalars(stmt))


def create_list(
    session: Session,
    actor: Actor,
    title: str,
    *,
    project_id: int | None = None,
    brief: str = "",
    deadline: date | None = None,
    tasks: Sequence[TaskDraft] = (),
) -> List:
    title = require_text(title, "title")
    project = get_inbox(session) if project_id is None else get_project(session, project_id)
    new_tasks = [build_task(draft, actor) for draft in tasks]
    for position, task in enumerate(new_tasks):
        task.position = position
    lst = List(
        project=project,
        title=title,
        brief=brief,
        deadline=deadline,
        status=ListStatus.OPEN,
        created_by=actor.label,
        tasks=new_tasks,
    )
    session.add(lst)
    session.flush()

    record(session, actor, "list.created", project_id=project.id, list_id=lst.id, detail=title)
    for task in lst.tasks:
        record(session, actor, "task.created", project_id=project.id, list_id=lst.id, task_id=task.id, detail=task.title)
    return lst


def update_list(
    session: Session,
    actor: Actor,
    list_id: int,
    *,
    title: str = UNSET,
    brief: str = UNSET,
    deadline: date | None = UNSET,
    retrospective: str = UNSET,
    project_id: int = UNSET,
) -> List:
    lst = get_list(session, list_id)
    new_title = require_text(title, "title") if title is not UNSET else UNSET
    new_project = get_project(session, project_id) if project_id is not UNSET else None
    changed = []
    if new_title is not UNSET:
        lst.title = new_title
        changed.append("title")
    if brief is not UNSET:
        lst.brief = brief
        changed.append("brief")
    if deadline is not UNSET:
        lst.deadline = deadline
        changed.append("deadline")
    if retrospective is not UNSET:
        lst.retrospective = retrospective
        changed.append("retrospective")
    if changed:
        record(session, actor, "list.updated", project_id=lst.project_id, list_id=lst.id, detail=", ".join(changed))

    if new_project is not None and new_project.id != lst.project_id:
        old_project = lst.project
        lst.project = new_project
        record(
            session,
            actor,
            "list.moved",
            project_id=new_project.id,
            list_id=lst.id,
            detail=f"moved from {old_project.name} to {new_project.name}",
        )

    session.flush()
    return lst


def delete_list(session: Session, actor: Actor, list_id: int) -> None:
    if actor.is_agent:
        raise PermissionDenied("Only the Human can delete Lists")
    lst = get_list(session, list_id)
    here = select(Task.id).where(Task.list_id == lst.id)
    session.execute(
        delete(Activity).where(
            Activity.list_id == lst.id, Activity.task_id.is_(None) | Activity.task_id.in_(here)
        )
    )
    record(session, actor, "list.deleted", project_id=lst.project_id, detail=lst.title)
    session.delete(lst)
    session.flush()


def progress(lst: List) -> Progress | None:
    if not lst.tasks:
        return None
    done = sum(task.status == TaskStatus.DONE for task in lst.tasks)
    deferred = sum(task.status == TaskStatus.DEFERRED for task in lst.tasks)
    return Progress(done=done, counted=len(lst.tasks) - deferred, deferred=deferred)


def complete_list(session: Session, actor: Actor, list_id: int, retrospective: str = "") -> List:
    lst = get_list(session, list_id)
    require_open(lst)
    remaining = [task for task in lst.tasks if task.status in (TaskStatus.OPEN, TaskStatus.IN_PROGRESS)]
    if remaining:
        raise RuleViolation(
            "The List has unfinished Tasks; complete or defer them first",
            {"remaining_tasks": [{"id": t.id, "title": t.title, "status": str(t.status)} for t in remaining]},
        )
    if actor.is_agent and not retrospective.strip():
        raise RuleViolation("A Retrospective is required to complete a List")
    if retrospective.strip():
        lst.retrospective = retrospective
    lst.status = ListStatus.DONE
    lst.closed_at = utcnow()
    lst.closed_by = actor.label
    record(session, actor, "list.completed", project_id=lst.project_id, list_id=lst.id)
    session.flush()
    return lst


def abandon_list(session: Session, actor: Actor, list_id: int, reason: str) -> List:
    reason = require_text(reason, "reason")
    lst = get_list(session, list_id)
    require_open(lst)
    lst.status = ListStatus.ABANDONED
    lst.abandon_reason = reason
    lst.closed_at = utcnow()
    lst.closed_by = actor.label
    record(session, actor, "list.abandoned", project_id=lst.project_id, list_id=lst.id, detail=reason)
    session.flush()
    return lst


def reopen_list(session: Session, actor: Actor, list_id: int) -> List:
    lst = get_list(session, list_id)
    if lst.status == ListStatus.OPEN:
        raise RuleViolation(f"List {lst.id} is already open")
    lst.status = ListStatus.OPEN
    lst.abandon_reason = ""
    lst.closed_at = None
    lst.closed_by = None
    record(session, actor, "list.reopened", project_id=lst.project_id, list_id=lst.id)
    session.flush()
    return lst


def plan_list(session: Session, actor: Actor, list_id: int, day: date | None) -> List:
    """Set (or with `day=None` clear) the Planned day of an Open List. Never touches the Deadline."""
    lst = get_list(session, list_id)
    require_open(lst)
    old = lst.planned_day
    if old == day:
        return lst
    lst.planned_day = day
    if day is None:
        action, detail = "list.unplanned", f"unplanned (was {old.isoformat()})"
    else:
        action = "list.planned"
        detail = f"planned for {day.isoformat()}" + (f" (was {old.isoformat()})" if old else "")
    record(session, actor, action, project_id=lst.project_id, list_id=lst.id, detail=detail)
    session.flush()
    return lst
