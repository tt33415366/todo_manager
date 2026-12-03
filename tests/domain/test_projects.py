import pytest
from sqlalchemy import select

from todo_manager.domain.errors import NotFoundError, PermissionDenied, RuleViolation
from todo_manager.domain.models import Activity
from todo_manager.domain.projects import (
    create_project,
    delete_project,
    get_inbox,
    get_project,
    list_projects,
    set_archived,
)


def test_list_projects_puts_inbox_first_and_hides_archived(session, human):
    beta = create_project(session, human, "Beta")
    create_project(session, human, "Alpha")
    set_archived(session, human, beta.id, True)

    assert [p.name for p in list_projects(session)] == ["Inbox", "Alpha"]
    assert [p.name for p in list_projects(session, include_archived=True)] == ["Inbox", "Alpha", "Beta"]


def test_create_project_rejects_blank_and_duplicate_names(session, agent):
    with pytest.raises(RuleViolation):
        create_project(session, agent, "   ")
    create_project(session, agent, "Work")
    with pytest.raises(RuleViolation):
        create_project(session, agent, "Work")


def test_create_project_records_activity(session, agent):
    project = create_project(session, agent, "Work")

    [entry] = session.scalars(select(Activity).where(Activity.project_id == project.id)).all()

    assert (entry.action, entry.actor, entry.detail) == ("project.created", "agent:claude", "Work")


def test_inbox_cannot_be_archived_or_deleted(session, human):
    inbox = get_inbox(session)
    with pytest.raises(RuleViolation):
        set_archived(session, human, inbox.id, True)
    with pytest.raises(RuleViolation):
        delete_project(session, human, inbox.id)


def test_only_the_human_deletes_projects(session, human, agent):
    project = create_project(session, human, "Temp")

    with pytest.raises(PermissionDenied):
        delete_project(session, agent, project.id)
    delete_project(session, human, project.id)

    with pytest.raises(NotFoundError):
        get_project(session, project.id)
