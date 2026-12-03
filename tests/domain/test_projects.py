import pytest
from sqlalchemy import select

from todo_manager.domain.errors import NotFoundError, PermissionDenied, RuleViolation
from todo_manager.domain.activity import record
from todo_manager.domain.models import Activity, List, Task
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


def _seed_project(session, actor, name):
    project = create_project(session, actor, name)
    lst = List(project=project, title=f"{name} list", created_by=actor.label)
    session.add(lst)
    session.flush()
    task = Task(parent_list=lst, position=1, title=f"{name} task", created_by=actor.label)
    session.add(task)
    session.flush()
    record(session, actor, "list.created", project_id=project.id, list_id=lst.id)
    record(session, actor, "task.created", project_id=project.id, list_id=lst.id, task_id=task.id)
    record(session, actor, "list.deleted", project_id=project.id, detail="old list")
    session.flush()
    return project, lst, task


def test_delete_project_keeps_history_of_tasks_moved_out(session, human, agent):
    from todo_manager.domain.lists import TaskDraft, create_list
    from todo_manager.domain.tasks import defer_task, move_task

    doomed = create_project(session, human, "Doomed")
    a = create_list(session, agent, "A", project_id=doomed.id, tasks=[TaskDraft("t")])
    b = create_list(session, agent, "B")
    task = a.tasks[0]
    defer_task(session, agent, task.id, "later")
    move_task(session, agent, task.id, b.id)

    delete_project(session, human, doomed.id)

    rows = session.scalars(select(Activity).where(Activity.task_id == task.id).order_by(Activity.id))
    assert [r.action for r in rows] == ["task.created", "task.deferred", "task.moved", "task.moved"]


def test_delete_project_removes_its_lists_tasks_and_activity(session, human, agent):
    first, first_list, first_task = _seed_project(session, human, "First")
    second, second_list, second_task = _seed_project(session, agent, "Second")
    second_activity_ids = set(session.scalars(select(Activity.id).where(Activity.project_id == second.id)))
    assert len(second_activity_ids) == 4

    delete_project(session, human, first.id)
    session.flush()

    assert session.scalars(select(List).where(List.id == first_list.id)).first() is None
    assert session.scalars(select(Task).where(Task.id == first_task.id)).first() is None
    assert (
        session.scalars(
            select(Activity).where(
                (Activity.project_id == first.id) | (Activity.list_id == first_list.id)
            )
        ).first()
        is None
    )

    assert session.get(List, second_list.id) is not None
    assert session.get(Task, second_task.id) is not None
    assert set(session.scalars(select(Activity.id).where(Activity.project_id == second.id))) == second_activity_ids
