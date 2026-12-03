from datetime import date

import pytest
from sqlalchemy import select

from todo_manager.domain.errors import PermissionDenied, RuleViolation
from todo_manager.domain.lists import TaskDraft, create_list
from todo_manager.domain.models import Activity, ListStatus
from todo_manager.domain.tasks import (
    add_tasks,
    claim_notice,
    complete_task,
    defer_task,
    delete_task,
    move_task,
    reopen_task,
    reorder_task,
    start_task,
    update_task,
)


@pytest.fixture
def lst(session, agent):
    return create_list(session, agent, "L", tasks=[TaskDraft("a"), TaskDraft("b")])


def titles(lst):
    return [task.title for task in lst.tasks]


def test_add_tasks_appends_or_inserts(session, agent, lst):
    add_tasks(session, agent, lst.id, [TaskDraft("c")])
    add_tasks(session, agent, lst.id, [TaskDraft("x"), TaskDraft("y")], position=1)

    assert titles(lst) == ["a", "x", "y", "b", "c"]
    assert [task.position for task in lst.tasks] == [0, 1, 2, 3, 4]


def test_update_task_fields(session, agent, lst):
    task = lst.tasks[0]

    update_task(session, agent, task.id, title="A!", brief="why", deadline=date(2027, 1, 1))

    assert (task.title, task.brief, task.deadline) == ("A!", "why", date(2027, 1, 1))


def test_start_task_marks_in_progress_and_notices_other_actors(session, agent, other_agent, lst):
    task = lst.tasks[0]

    start_task(session, agent, task.id)

    assert (task.status, task.assignee) == ("in_progress", "agent:claude")
    assert claim_notice(task, agent) is None
    assert claim_notice(task, other_agent) == f"Task {task.id} is currently being worked on by agent:claude"


def test_complete_and_reopen_task_keeps_retrospective(session, agent, lst):
    task = lst.tasks[0]

    complete_task(session, agent, task.id, retrospective="went fine")
    assert (task.status, task.completed_by, task.retrospective) == ("done", "agent:claude", "went fine")
    with pytest.raises(RuleViolation):
        complete_task(session, agent, task.id)

    reopen_task(session, agent, task.id)
    assert (task.status, task.completed_at, task.retrospective) == ("open", None, "went fine")


def test_defer_requires_a_reason_and_blocks_starting(session, agent, lst):
    task = lst.tasks[0]

    with pytest.raises(RuleViolation):
        defer_task(session, agent, task.id, "  ")
    defer_task(session, agent, task.id, "out of scope")

    assert (task.status, task.defer_reason) == ("deferred", "out of scope")
    with pytest.raises(RuleViolation):
        start_task(session, agent, task.id)


def test_move_task_keeps_history_and_reopens_deferred(session, agent, lst):
    target = create_list(session, agent, "T", tasks=[TaskDraft("t1")])
    task = lst.tasks[0]
    defer_task(session, agent, task.id, "later")

    move_task(session, agent, task.id, target.id, position=0)

    assert titles(target) == ["a", "t1"]
    assert titles(lst) == ["b"]
    assert [t.position for t in lst.tasks] == [0]
    assert (task.status, task.defer_reason) == ("open", "")
    history = session.scalars(select(Activity).where(Activity.task_id == task.id).order_by(Activity.id))
    assert [(a.action, a.list_id) for a in history] == [
        ("task.created", lst.id),
        ("task.deferred", lst.id),
        ("task.moved", target.id),
        ("task.moved", lst.id),
    ]


def test_cannot_add_or_move_into_a_closed_list(session, agent, lst):
    closed = create_list(session, agent, "Closed")
    closed.status = ListStatus.DONE

    with pytest.raises(RuleViolation):
        add_tasks(session, agent, closed.id, [TaskDraft("x")])
    with pytest.raises(RuleViolation):
        move_task(session, agent, lst.tasks[0].id, closed.id)


def test_reorder_task(session, human, lst):
    add_tasks(session, human, lst.id, [TaskDraft("c")])

    reorder_task(session, human, lst.tasks[2].id, 0)

    assert titles(lst) == ["c", "a", "b"]


def test_agents_delete_only_their_own_open_tasks(session, human, agent, other_agent, lst):
    mine = lst.tasks[0]
    [theirs] = add_tasks(session, other_agent, lst.id, [TaskDraft("theirs")])

    with pytest.raises(PermissionDenied):
        delete_task(session, agent, theirs.id)
    start_task(session, agent, mine.id)
    with pytest.raises(PermissionDenied):
        delete_task(session, agent, mine.id)

    delete_task(session, human, mine.id)
    assert titles(lst) == ["b", "theirs"]
    assert [t.position for t in lst.tasks] == [0, 1]

    delete_task(session, agent, lst.tasks[0].id)
    assert titles(lst) == ["theirs"]
