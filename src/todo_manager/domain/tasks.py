# Service functions validate before mutating, so a rejected call leaves the session unchanged.
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

from sqlalchemy.orm import Session

from .activity import record
from .actors import Actor
from .common import UNSET, require_text
from .errors import NotFoundError, PermissionDenied, RuleViolation
from .lists import TaskDraft, build_task, get_list, require_open
from .models import List, Task, TaskStatus, utcnow

UNFINISHED = (TaskStatus.OPEN, TaskStatus.IN_PROGRESS)
FINISHED = (TaskStatus.DONE, TaskStatus.DEFERRED)


@dataclass(frozen=True)
class TaskResult:
    """Outcome of a Task operation. `claimed_by` is the other Actor who had the Task in progress before the
    change; `list_finished` says every Task in the Task's List is now Done or Deferred."""

    task: Task
    claimed_by: str | None = None
    list_finished: bool = False


def get_task(session: Session, task_id: int) -> Task:
    task = session.get(Task, task_id)
    if task is None:
        raise NotFoundError(f"Task {task_id} not found")
    return task


def _claimed_by(task: Task, actor: Actor) -> str | None:
    if task.status == TaskStatus.IN_PROGRESS and task.assignee and task.assignee != actor.label:
        return task.assignee
    return None


def _list_finished(lst: List) -> bool:
    return all(sibling.status in FINISHED for sibling in lst.tasks)


def _result(task: Task, claimed_by: str | None) -> TaskResult:
    return TaskResult(task, claimed_by, _list_finished(task.parent_list))


def _renumber(tasks: Sequence[Task]) -> None:
    for position, task in enumerate(tasks):
        task.position = position


def _insert(tasks: list[Task], new: Sequence[Task], position: int | None) -> list[Task]:
    index = len(tasks) if position is None else max(0, min(position, len(tasks)))
    return tasks[:index] + list(new) + tasks[index:]


def _log(session: Session, actor: Actor, action: str, task: Task, detail: str = "") -> None:
    lst = task.parent_list
    record(session, actor, action, project_id=lst.project_id, list_id=lst.id, task_id=task.id, detail=detail)


def _require_unfinished(task: Task) -> None:
    if task.status not in UNFINISHED:
        raise RuleViolation(f"Task {task.id} is {task.status}; reopen it first")


def add_tasks(
    session: Session,
    actor: Actor,
    list_id: int,
    drafts: Sequence[TaskDraft],
    position: int | None = None,
) -> list[Task]:
    lst = get_list(session, list_id)
    require_open(lst)
    if not drafts:
        raise RuleViolation("At least one Task is required")
    new = [build_task(draft, actor) for draft in drafts]
    ordered = _insert(list(lst.tasks), new, position)
    lst.tasks.extend(new)
    _renumber(ordered)
    session.flush()
    session.expire(lst, ["tasks"])
    for task in new:
        _log(session, actor, "task.created", task, task.title)
    return new


def update_task(
    session: Session,
    actor: Actor,
    task_id: int,
    *,
    title: str = UNSET,
    brief: str = UNSET,
    deadline: date | None = UNSET,
    retrospective: str = UNSET,
) -> TaskResult:
    task = get_task(session, task_id)
    claimed = _claimed_by(task, actor)
    changed = []
    if title is not UNSET:
        task.title = require_text(title, "title")
        changed.append("title")
    if brief is not UNSET:
        task.brief = brief
        changed.append("brief")
    if deadline is not UNSET:
        task.deadline = deadline
        changed.append("deadline")
    if retrospective is not UNSET:
        task.retrospective = retrospective
        changed.append("retrospective")
    if changed:
        _log(session, actor, "task.updated", task, ", ".join(changed))
    session.flush()
    return _result(task, claimed)


def start_task(session: Session, actor: Actor, task_id: int) -> TaskResult:
    task = get_task(session, task_id)
    claimed = _claimed_by(task, actor)
    require_open(task.parent_list)
    _require_unfinished(task)
    task.status = TaskStatus.IN_PROGRESS
    task.assignee = actor.label
    _log(session, actor, "task.started", task)
    session.flush()
    return _result(task, claimed)


def complete_task(session: Session, actor: Actor, task_id: int, retrospective: str = "") -> TaskResult:
    task = get_task(session, task_id)
    claimed = _claimed_by(task, actor)
    require_open(task.parent_list)
    _require_unfinished(task)
    if retrospective.strip():
        task.retrospective = retrospective
    task.status = TaskStatus.DONE
    task.completed_at = utcnow()
    task.completed_by = actor.label
    _log(session, actor, "task.completed", task)
    session.flush()
    return _result(task, claimed)


def defer_task(session: Session, actor: Actor, task_id: int, reason: str) -> TaskResult:
    reason = require_text(reason, "reason")
    task = get_task(session, task_id)
    claimed = _claimed_by(task, actor)
    require_open(task.parent_list)
    _require_unfinished(task)
    task.status = TaskStatus.DEFERRED
    task.defer_reason = reason
    _log(session, actor, "task.deferred", task, reason)
    session.flush()
    return _result(task, claimed)


def reopen_task(session: Session, actor: Actor, task_id: int) -> TaskResult:
    task = get_task(session, task_id)
    claimed = _claimed_by(task, actor)
    require_open(task.parent_list)
    if task.status in UNFINISHED:
        raise RuleViolation(f"Task {task.id} is already {task.status}")
    task.status = TaskStatus.OPEN
    task.defer_reason = ""
    task.assignee = None
    task.completed_at = None
    task.completed_by = None
    _log(session, actor, "task.reopened", task)
    session.flush()
    return _result(task, claimed)


def move_task(
    session: Session,
    actor: Actor,
    task_id: int,
    target_list_id: int,
    position: int | None = None,
) -> TaskResult:
    task = get_task(session, task_id)
    claimed = _claimed_by(task, actor)
    source = task.parent_list
    target = get_list(session, target_list_id)
    if target.id == source.id:
        raise RuleViolation("The Task is already in this List")
    require_open(source)
    require_open(target)

    remaining = [t for t in source.tasks if t.id != task.id]
    ordered = _insert(list(target.tasks), [task], position)
    task.parent_list = target
    _renumber(remaining)
    _renumber(ordered)
    if task.status == TaskStatus.DEFERRED:
        task.status = TaskStatus.OPEN
        task.defer_reason = ""
    session.flush()
    session.expire(source, ["tasks"])
    session.expire(target, ["tasks"])

    record(session, actor, "task.moved", project_id=target.project_id, list_id=target.id, task_id=task.id,
           detail=f"moved from {source.title}")
    record(session, actor, "task.moved", project_id=source.project_id, list_id=source.id, task_id=task.id,
           detail=f"moved to {target.title}")
    return _result(task, claimed)


def reorder_task(session: Session, actor: Actor, task_id: int, position: int) -> TaskResult:
    task = get_task(session, task_id)
    claimed = _claimed_by(task, actor)
    lst = task.parent_list
    require_open(lst)
    ordered = _insert([t for t in lst.tasks if t.id != task.id], [task], position)
    _renumber(ordered)
    session.flush()
    session.expire(lst, ["tasks"])
    _log(session, actor, "task.reordered", task, f"to position {task.position}")
    return _result(task, claimed)


def delete_task(session: Session, actor: Actor, task_id: int) -> TaskResult:
    task = get_task(session, task_id)
    claimed = _claimed_by(task, actor)
    if actor.is_agent and (task.created_by != actor.label or task.status != TaskStatus.OPEN):
        raise PermissionDenied("Agents can only delete open Tasks they created")
    lst = task.parent_list
    if actor.is_agent:
        require_open(lst)
    _log(session, actor, "task.deleted", task, task.title)
    lst.tasks.remove(task)
    _renumber(lst.tasks)
    session.flush()
    session.expire(lst, ["tasks"])
    return TaskResult(task, claimed, _list_finished(lst))
