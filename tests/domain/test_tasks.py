from datetime import date

import pytest
from sqlalchemy import select

from todo_manager.domain.errors import PermissionDenied, RuleViolation
from todo_manager.domain.lists import TaskDraft, create_list, update_list
from todo_manager.domain.models import Activity, ListStatus
from todo_manager.domain.projects import create_project
from todo_manager.domain.tasks import (
    add_tasks,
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

    first = start_task(session, agent, task.id)

    assert (task.status, task.assignee) == ("in_progress", "agent:claude")
    assert first.claimed_by is None
    assert start_task(session, agent, task.id).claimed_by is None
    assert update_task(session, other_agent, task.id, title="x").claimed_by == "agent:claude"
    assert complete_task(session, other_agent, task.id).claimed_by == "agent:claude"
    assert reopen_task(session, agent, task.id).claimed_by is None


def test_task_result_reports_when_the_list_is_finished(session, agent, lst):
    first, second = lst.tasks

    assert complete_task(session, agent, first.id).list_finished is False
    assert defer_task(session, agent, second.id, "later").list_finished is True
    assert reopen_task(session, agent, second.id).list_finished is False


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


def actions(session, task):
    return [a.action for a in session.scalars(select(Activity).where(Activity.task_id == task.id).order_by(Activity.id))]


def test_reopen_task_records_activity(session, agent, lst):
    task = lst.tasks[0]
    complete_task(session, agent, task.id)

    reopen_task(session, agent, task.id)

    assert actions(session, task)[-1] == "task.reopened"


def test_task_retrospective_stays_editable_after_reopen(session, agent, lst):
    task = lst.tasks[0]
    complete_task(session, agent, task.id, retrospective="first")
    reopen_task(session, agent, task.id)

    update_task(session, agent, task.id, retrospective="second")

    assert task.retrospective == "second"


def test_completing_the_last_task_leaves_the_list_open(session, agent, lst):
    for task in list(lst.tasks):
        complete_task(session, agent, task.id)

    assert lst.status == ListStatus.OPEN


def test_cannot_add_or_move_into_an_abandoned_list(session, agent, lst):
    abandoned = create_list(session, agent, "Abandoned")
    abandoned.status = ListStatus.ABANDONED

    with pytest.raises(RuleViolation):
        add_tasks(session, agent, abandoned.id, [TaskDraft("x")])
    with pytest.raises(RuleViolation):
        move_task(session, agent, lst.tasks[0].id, abandoned.id)


@pytest.mark.parametrize("operation", [
    lambda s, a, t: start_task(s, a, t),
    lambda s, a, t: complete_task(s, a, t),
    lambda s, a, t: defer_task(s, a, t, "later"),
    lambda s, a, t: reopen_task(s, a, t),
])
def test_task_transitions_are_rejected_in_a_done_list(session, agent, lst, operation):
    task = lst.tasks[0]
    lst.status = ListStatus.DONE

    with pytest.raises(RuleViolation):
        operation(session, agent, task.id)


def test_reorder_task_clamps_out_of_range_positions(session, human, lst):
    add_tasks(session, human, lst.id, [TaskDraft("c")])

    reorder_task(session, human, lst.tasks[0].id, 99)
    assert titles(lst) == ["b", "c", "a"]

    reorder_task(session, human, lst.tasks[2].id, -5)
    assert titles(lst) == ["a", "b", "c"]
    assert [t.position for t in lst.tasks] == [0, 1, 2]


def test_cannot_move_out_of_reorder_or_agent_delete_in_a_done_list(session, human, agent, lst):
    target = create_list(session, agent, "T")
    task = lst.tasks[0]
    lst.status = ListStatus.DONE

    with pytest.raises(RuleViolation):
        move_task(session, agent, task.id, target.id)
    with pytest.raises(RuleViolation):
        reorder_task(session, agent, task.id, 1)
    with pytest.raises(RuleViolation):
        delete_task(session, agent, task.id)

    delete_task(session, human, task.id)
    assert titles(lst) == ["b"]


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


def test_another_agent_can_complete_and_update_an_in_progress_task(session, agent, other_agent, lst):
    task = lst.tasks[0]
    start_task(session, agent, task.id)

    update_task(session, other_agent, task.id, title="renamed")
    complete_task(session, other_agent, task.id)

    assert (task.title, task.status, task.completed_by) == ("renamed", "done", "agent:codex")


def test_reopen_deferred_task_returns_it_to_open(session, agent, lst):
    task = lst.tasks[0]
    defer_task(session, agent, task.id, "later")

    reopen_task(session, agent, task.id)

    assert (task.status, task.defer_reason) == ("open", "")
    assert actions(session, task)[-1] == "task.reopened"


def test_add_tasks_clamps_out_of_range_positions(session, agent, lst):
    add_tasks(session, agent, lst.id, [TaskDraft("first")], position=-5)
    add_tasks(session, agent, lst.id, [TaskDraft("last")], position=99)

    assert titles(lst) == ["first", "a", "b", "last"]
    assert [t.position for t in lst.tasks] == [0, 1, 2, 3]


def test_move_task_to_the_same_list_is_rejected_with_a_clear_message(session, agent, lst):
    with pytest.raises(RuleViolation, match="^The Task is already in this List$"):
        move_task(session, agent, lst.tasks[0].id, lst.id)


def test_move_task_across_projects_records_each_projects_id(session, agent, lst):
    work = create_project(session, agent, "Work")
    target = create_list(session, agent, "T", project_id=work.id)
    task = lst.tasks[0]

    move_task(session, agent, task.id, target.id)

    moved = session.scalars(
        select(Activity).where(Activity.task_id == task.id, Activity.action == "task.moved").order_by(Activity.id)
    ).all()
    assert [(a.detail, a.project_id) for a in moved] == [
        ("moved from L", work.id),
        ("moved to T", lst.project_id),
    ]


def test_retrospectives_stay_editable_on_done_list_and_task(session, agent, lst):
    task = lst.tasks[0]
    complete_task(session, agent, task.id, retrospective="first")
    lst.status = ListStatus.DONE

    update_task(session, agent, task.id, retrospective="second")
    update_list(session, agent, lst.id, retrospective="list retro")

    assert (task.retrospective, lst.retrospective) == ("second", "list retro")
