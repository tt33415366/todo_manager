from dataclasses import dataclass
from datetime import date, datetime, tzinfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import Activity, List, Task
from .queries import closed_lists_stmt, lists_by_closed_day

_ENDINGS = {"task.completed": "done", "task.deferred": "deferred"}


@dataclass(frozen=True)
class Stint:
    start: datetime
    end: datetime
    actor: str
    outcome: str  # "done", "deferred", "taken_over" or "closed"


@dataclass(frozen=True)
class Marker:
    """A Task that was finished while no Stint was running: a moment, not a Stint."""

    at: datetime
    actor: str
    outcome: str  # "done" or "deferred"


@dataclass(frozen=True)
class GanttTask:
    task: Task
    stints: list[Stint]
    markers: list[Marker]


@dataclass(frozen=True)
class GanttList:
    lst: List
    work_start: datetime | None  # start of the Work span; None when the List has no Stints
    tasks: list[GanttTask]


def _trace(entries: list[Activity], closed_at: datetime) -> tuple[list[Stint], list[Marker]]:
    """Replay one Task's create/start/complete/defer Activity, oldest first."""
    stints: list[Stint] = []
    markers: list[Marker] = []
    start: datetime | None = None
    actor = ""
    for entry in entries:
        if entry.action == "task.created":
            # SQLite hands a deleted Task's id to the next new Task, and the deleted Task's
            # Activity stays behind: whatever precedes the creation belongs to that earlier Task.
            stints, markers, start = [], [], None
        elif entry.action == "task.started":
            if start is None:
                start, actor = entry.at, entry.actor
            elif entry.actor != actor:
                stints.append(Stint(start, entry.at, actor, "taken_over"))
                start, actor = entry.at, entry.actor
        elif start is None:
            markers.append(Marker(entry.at, entry.actor, _ENDINGS[entry.action]))
        else:
            stints.append(Stint(start, entry.at, actor, _ENDINGS[entry.action]))
            start = None
    if start is not None:
        stints.append(Stint(start, closed_at, actor, "closed"))
    return stints, markers


def gantt(
    session: Session,
    *,
    project_id: int | None = None,
    include_abandoned: bool = True,
    since: date | None = None,
    until: date | None = None,
    tz: tzinfo | None = None,
) -> list[GanttList]:
    """The Lists `history` returns for the same filters, each with its Work span start and Stints."""
    stmt = closed_lists_stmt(project_id, include_abandoned)
    lists = [lst for _, lst in lists_by_closed_day(session, stmt, since, until, tz)]
    # Activity is looked up by Task, not by List, so Stints follow a Task through a Move.
    task_ids = [task.id for lst in lists for task in lst.tasks]
    entries = session.scalars(
        select(Activity)
        .where(Activity.task_id.in_(task_ids), Activity.action.in_(("task.created", "task.started", *_ENDINGS)))
        .order_by(Activity.id)  # append-only, so id order is the order of events whatever the clock said
    )
    by_task: dict[int, list[Activity]] = {}
    for entry in entries:
        by_task.setdefault(entry.task_id, []).append(entry)

    rows = []
    for lst in lists:
        tasks = []
        for task in lst.tasks:
            stints, markers = _trace(by_task.get(task.id, []), lst.closed_at)
            tasks.append(GanttTask(task, stints, markers))
        starts = [stint.start for item in tasks for stint in item.stints]
        rows.append(GanttList(lst, min(starts, default=None), tasks))
    return sorted(rows, key=lambda row: (row.work_start or row.lst.closed_at, row.lst.id))
