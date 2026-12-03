from dataclasses import asdict
from datetime import date, datetime, timezone
from typing import Any

from ..domain.lists import progress
from ..domain.models import List, Project, Task


def _iso(value: date | datetime | None) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):  # naive values are stored as UTC
        return value.replace(tzinfo=timezone.utc).isoformat()
    return value.isoformat()


def project_dict(project: Project) -> dict[str, Any]:
    return {
        "id": project.id,
        "name": project.name,
        "is_inbox": project.is_inbox,
        "archived": project.archived,
    }


def task_dict(task: Task) -> dict[str, Any]:
    return {
        "id": task.id,
        "list_id": task.list_id,
        "position": task.position,
        "title": task.title,
        "brief": task.brief,
        "retrospective": task.retrospective,
        "status": str(task.status),
        "defer_reason": task.defer_reason,
        "assignee": task.assignee,
        "deadline": _iso(task.deadline),
        "created_at": _iso(task.created_at),
        "created_by": task.created_by,
        "completed_at": _iso(task.completed_at),
        "completed_by": task.completed_by,
    }


def list_dict(lst: List, include_tasks: bool = False) -> dict[str, Any]:
    current = progress(lst)
    data: dict[str, Any] = {
        "id": lst.id,
        "title": lst.title,
        "project": {"id": lst.project_id, "name": lst.project.name},
        "status": str(lst.status),
        "brief": lst.brief,
        "retrospective": lst.retrospective,
        "abandon_reason": lst.abandon_reason,
        "deadline": _iso(lst.deadline),
        "created_at": _iso(lst.created_at),
        "created_by": lst.created_by,
        "closed_at": _iso(lst.closed_at),
        "closed_by": lst.closed_by,
        "progress": asdict(current) if current else None,
        "task_count": len(lst.tasks),
    }
    if include_tasks:
        data["tasks"] = [task_dict(task) for task in lst.tasks]
    return data
