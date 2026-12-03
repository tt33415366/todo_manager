from sqlalchemy import select
from sqlalchemy.orm import Session

from .actors import Actor
from .models import Activity


def record(
    session: Session,
    actor: Actor,
    action: str,
    *,
    project_id: int | None = None,
    list_id: int | None = None,
    task_id: int | None = None,
    detail: str = "",
) -> Activity:
    entry = Activity(
        actor=actor.label,
        action=action,
        project_id=project_id,
        list_id=list_id,
        task_id=task_id,
        detail=detail,
    )
    session.add(entry)
    return entry


def for_list(session: Session, list_id: int) -> list[Activity]:
    stmt = select(Activity).where(Activity.list_id == list_id).order_by(Activity.at, Activity.id)
    return list(session.scalars(stmt))
