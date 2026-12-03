# Service functions validate before mutating, so a rejected call leaves the session unchanged.
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from .activity import record
from .actors import Actor
from .common import require_text
from .errors import NotFoundError, PermissionDenied, RuleViolation
from .models import Activity, Project, Task


def get_inbox(session: Session) -> Project:
    return session.scalars(select(Project).where(Project.is_inbox)).one()


def get_project(session: Session, project_id: int) -> Project:
    project = session.get(Project, project_id)
    if project is None:
        raise NotFoundError(f"Project {project_id} not found")
    return project


def list_projects(session: Session, include_archived: bool = False) -> list[Project]:
    stmt = select(Project).order_by(Project.is_inbox.desc(), Project.name)
    if not include_archived:
        stmt = stmt.where(Project.archived.is_(False))
    return list(session.scalars(stmt))


def create_project(session: Session, actor: Actor, name: str) -> Project:
    name = require_text(name, "name")
    if session.scalar(select(Project).where(Project.name == name)) is not None:
        raise RuleViolation(f"Project {name!r} already exists")
    project = Project(name=name)
    session.add(project)
    session.flush()
    record(session, actor, "project.created", project_id=project.id, detail=name)
    return project


def set_archived(session: Session, actor: Actor, project_id: int, archived: bool) -> Project:
    project = get_project(session, project_id)
    if project.is_inbox:
        raise RuleViolation("The Inbox cannot be archived")
    project.archived = archived
    record(session, actor, "project.archived" if archived else "project.unarchived", project_id=project.id)
    session.flush()
    return project


def delete_project(session: Session, actor: Actor, project_id: int) -> None:
    if actor.is_agent:
        raise PermissionDenied("Only the Human can delete Projects")
    project = get_project(session, project_id)
    if project.is_inbox:
        raise RuleViolation("The Inbox cannot be deleted")
    list_ids = [lst.id for lst in project.lists]
    here = select(Task.id).where(Task.list_id.in_(list_ids))
    session.execute(
        delete(Activity).where(
            Activity.list_id.in_(list_ids), Activity.task_id.is_(None) | Activity.task_id.in_(here)
        )
    )
    session.execute(delete(Activity).where(Activity.project_id == project.id, Activity.list_id.is_(None)))
    session.delete(project)
    session.flush()
