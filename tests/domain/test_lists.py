import warnings
from datetime import date

import pytest
from sqlalchemy import select

from todo_manager.domain.activity import for_list
from todo_manager.domain.errors import NotFoundError, PermissionDenied, RuleViolation
from todo_manager.domain.lists import (
    Progress,
    TaskDraft,
    create_list,
    delete_list,
    get_list,
    progress,
    query_lists,
    update_list,
)
from todo_manager.domain.models import Activity, ListStatus, TaskStatus
from todo_manager.domain.projects import create_project
from todo_manager.domain.tasks import defer_task, move_task


def test_create_list_defaults_to_inbox_with_ordered_tasks(session, agent):
    lst = create_list(session, agent, "Ship v1", brief="Release the MVP", tasks=[TaskDraft("a"), TaskDraft("b")])

    assert lst.project.is_inbox
    assert (lst.status, lst.brief, lst.created_by) == ("open", "Release the MVP", "agent:claude")
    assert [(t.title, t.position, t.status) for t in lst.tasks] == [("a", 0, "open"), ("b", 1, "open")]


def test_create_list_records_activities(session, agent):
    lst = create_list(session, agent, "L", tasks=[TaskDraft("a")])

    assert [a.action for a in for_list(session, lst.id)] == ["list.created", "task.created"]


def test_create_list_rejects_blank_titles(session, agent):
    with pytest.raises(RuleViolation):
        create_list(session, agent, " ")
    with pytest.raises(RuleViolation):
        create_list(session, agent, "L", tasks=[TaskDraft("")])


def test_query_lists_filters_by_project_and_status(session, agent):
    work = create_project(session, agent, "Work")
    a = create_list(session, agent, "A", project_id=work.id)
    b = create_list(session, agent, "B")

    assert query_lists(session, project_id=work.id) == [a]
    assert query_lists(session, status=ListStatus.OPEN) == [a, b]
    assert query_lists(session, status=ListStatus.DONE) == []


def test_update_list_fields_and_move_to_another_project(session, agent):
    work = create_project(session, agent, "Work")
    lst = create_list(session, agent, "Old")

    update_list(session, agent, lst.id, title="New", deadline=date(2026, 12, 31), project_id=work.id)

    assert (lst.title, lst.deadline, lst.project_id) == ("New", date(2026, 12, 31), work.id)
    activities = [(a.action, a.detail) for a in for_list(session, lst.id)]
    assert ("list.updated", "title, deadline") in activities
    assert ("list.moved", "moved from Inbox to Work") in activities

    update_list(session, agent, lst.id, deadline=None)
    assert lst.deadline is None


def test_update_list_with_unknown_project_changes_nothing(session, agent):
    lst = create_list(session, agent, "Old")

    with pytest.raises(NotFoundError):
        update_list(session, agent, lst.id, title="New", project_id=9999)

    assert lst.title == "Old"
    assert "list.updated" not in [a.action for a in for_list(session, lst.id)]


def test_create_list_with_blank_task_title_leaves_nothing_behind(session, agent):
    with pytest.raises(RuleViolation):
        create_list(session, agent, "L", tasks=[TaskDraft("ok"), TaskDraft(" ")])

    with warnings.catch_warnings():
        warnings.simplefilter("error")
        session.commit()
    assert query_lists(session) == []


def test_progress_excludes_deferred_tasks(session, agent):
    lst = create_list(session, agent, "L", tasks=[TaskDraft(t) for t in "abcd"])
    lst.tasks[0].status = TaskStatus.DONE
    lst.tasks[1].status = TaskStatus.DEFERRED

    assert progress(lst) == Progress(done=1, counted=3, deferred=1)
    assert progress(create_list(session, agent, "No Tasks")) is None


def test_delete_list_keeps_history_of_tasks_moved_out(session, human, agent):
    a = create_list(session, agent, "A", tasks=[TaskDraft("t"), TaskDraft("stay")])
    b = create_list(session, agent, "B")
    task = a.tasks[0]
    defer_task(session, agent, task.id, "later")
    move_task(session, agent, task.id, b.id)

    delete_list(session, human, a.id)

    rows = session.scalars(select(Activity).where(Activity.task_id == task.id).order_by(Activity.id))
    assert [r.action for r in rows] == ["task.created", "task.deferred", "task.moved", "task.moved"]
    assert session.scalars(select(Activity).where(Activity.detail == "stay")).first() is None


def test_only_the_human_deletes_lists(session, human, agent):
    lst = create_list(session, agent, "L", tasks=[TaskDraft("a")])

    with pytest.raises(PermissionDenied):
        delete_list(session, agent, lst.id)
    delete_list(session, human, lst.id)

    with pytest.raises(NotFoundError):
        get_list(session, lst.id)
    assert for_list(session, lst.id) == []
