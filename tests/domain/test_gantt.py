from datetime import UTC, date, datetime

from todo_manager.domain.gantt import Marker, Stint, gantt
from todo_manager.domain.lists import TaskDraft, abandon_list, complete_list, create_list, reopen_list
from todo_manager.domain.projects import create_project
from todo_manager.domain.queries import history
from todo_manager.domain.tasks import add_tasks, complete_task, defer_task, delete_task, move_task, reopen_task, start_task


def T(hour, minute=0):
    return datetime(2026, 12, 3, hour, minute)


def _close(session, lst, moment, fn, actor, *args):
    fn(session, actor, lst.id, *args)
    lst.closed_at = moment
    session.flush()


def test_started_then_completed_is_one_stint_by_the_starter(session, human, agent, stamped):
    lst = create_list(session, agent, "a", tasks=[TaskDraft("x")])
    task = lst.tasks[0]
    stamped(session, T(10), start_task, agent, task.id)
    stamped(session, T(10, 30), complete_task, human, task.id)
    _close(session, lst, T(11), complete_list, human)

    [row] = gantt(session)

    assert row.work_start == T(10)
    assert row.tasks[0].stints == [Stint(T(10), T(10, 30), "agent:claude", "done")]
    assert row.tasks[0].markers == []


def test_finishing_without_starting_gives_markers_and_no_work_span(session, human, agent, stamped):
    lst = create_list(session, agent, "a", tasks=[TaskDraft("x"), TaskDraft("y")])
    stamped(session, T(9), complete_task, human, lst.tasks[0].id)
    stamped(session, T(9, 15), defer_task, agent, lst.tasks[1].id, "later")
    _close(session, lst, T(10), complete_list, human)

    [row] = gantt(session)

    assert row.work_start is None
    assert [t.stints for t in row.tasks] == [[], []]
    assert row.tasks[0].markers == [Marker(T(9), "human", "done")]
    assert row.tasks[1].markers == [Marker(T(9, 15), "agent:claude", "deferred")]


def test_takeover_by_another_actor_splits_the_stint(session, human, agent, other_agent, stamped):
    lst = create_list(session, agent, "a", tasks=[TaskDraft("x")])
    task = lst.tasks[0]
    stamped(session, T(10), start_task, agent, task.id)
    stamped(session, T(10, 5), start_task, agent, task.id)
    stamped(session, T(10, 20), start_task, other_agent, task.id)
    stamped(session, T(10, 50), complete_task, other_agent, task.id)
    _close(session, lst, T(11), complete_list, human)

    [row] = gantt(session)

    assert row.tasks[0].stints == [
        Stint(T(10), T(10, 20), "agent:claude", "taken_over"),
        Stint(T(10, 20), T(10, 50), "agent:codex", "done"),
    ]


def test_a_reopened_task_has_one_stint_per_round(session, human, agent, stamped):
    lst = create_list(session, agent, "a", tasks=[TaskDraft("x")])
    task = lst.tasks[0]
    stamped(session, T(10), start_task, agent, task.id)
    stamped(session, T(10, 30), complete_task, agent, task.id)
    stamped(session, T(10, 40), reopen_task, human, task.id)
    stamped(session, T(11), start_task, agent, task.id)
    stamped(session, T(11, 15), defer_task, agent, task.id, "later")
    _close(session, lst, T(12), complete_list, human)

    [row] = gantt(session)

    assert row.tasks[0].stints == [
        Stint(T(10), T(10, 30), "agent:claude", "done"),
        Stint(T(11), T(11, 15), "agent:claude", "deferred"),
    ]


def test_abandoning_ends_a_running_stint_and_keeps_untouched_tasks(session, human, agent, stamped):
    lst = create_list(session, agent, "a", tasks=[TaskDraft("x"), TaskDraft("y")])
    stamped(session, T(10), start_task, agent, lst.tasks[0].id)
    _close(session, lst, T(12), abandon_list, human, "dropped")

    [row] = gantt(session)

    assert row.tasks[0].stints == [Stint(T(10), T(12), "agent:claude", "closed")]
    assert (row.tasks[1].stints, row.tasks[1].markers) == ([], [])


def test_a_stint_survives_the_list_being_abandoned_and_reopened(session, human, agent, stamped):
    lst = create_list(session, agent, "a", tasks=[TaskDraft("x")])
    task = lst.tasks[0]
    stamped(session, T(10), start_task, agent, task.id)
    _close(session, lst, T(12), abandon_list, human, "dropped")
    reopen_list(session, human, lst.id)
    stamped(session, T(14), complete_task, agent, task.id)
    _close(session, lst, T(15), complete_list, human)

    [row] = gantt(session)

    assert row.tasks[0].stints == [Stint(T(10), T(14), "agent:claude", "done")]


def test_stints_follow_a_moved_task(session, human, agent, stamped):
    a = create_list(session, agent, "a", tasks=[TaskDraft("x")])
    task = a.tasks[0]
    stamped(session, T(9), start_task, agent, task.id)
    b = create_list(session, agent, "b")
    move_task(session, human, task.id, b.id)
    stamped(session, T(10), complete_task, agent, task.id)
    _close(session, a, T(9, 30), complete_list, human)
    _close(session, b, T(11), complete_list, human)

    rows = gantt(session)

    assert [row.lst.title for row in rows] == ["b", "a"]
    assert rows[0].work_start == T(9)
    assert rows[0].tasks[0].stints == [Stint(T(9), T(10), "agent:claude", "done")]
    assert (rows[1].work_start, rows[1].tasks) == (None, [])


def test_deleted_tasks_are_not_drawn(session, human, agent, stamped):
    lst = create_list(session, agent, "a", tasks=[TaskDraft("x"), TaskDraft("y")])
    keep, gone = lst.tasks
    stamped(session, T(9), start_task, agent, gone.id)
    stamped(session, T(10), start_task, agent, keep.id)
    stamped(session, T(10, 30), complete_task, agent, keep.id)
    delete_task(session, human, gone.id)
    _close(session, lst, T(11), complete_list, human)

    [row] = gantt(session)

    assert [t.task.title for t in row.tasks] == ["x"]
    assert row.work_start == T(10)


def test_a_new_task_does_not_inherit_a_deleted_tasks_stints(session, human, agent, stamped):
    lst = create_list(session, agent, "a", tasks=[TaskDraft("x")])
    gone_id = lst.tasks[0].id
    stamped(session, T(10), start_task, agent, gone_id)
    delete_task(session, human, gone_id)
    session.flush()
    [fresh] = add_tasks(session, agent, lst.id, [TaskDraft("y")])
    assert fresh.id == gone_id  # SQLite reuses the highest id once its row is deleted
    _close(session, lst, T(11), abandon_list, human, "dropped")

    [row] = gantt(session)

    assert [t.task.title for t in row.tasks] == ["y"]
    assert (row.tasks[0].stints, row.tasks[0].markers) == ([], [])
    assert row.work_start is None


def test_lists_are_ordered_by_work_start_then_closing_time(session, human, agent, stamped):
    late = create_list(session, agent, "late", tasks=[TaskDraft("x")])
    mid = create_list(session, agent, "mid", tasks=[TaskDraft("x")])
    early = create_list(session, agent, "early")
    for lst, hour in ((late, 11), (mid, 10)):
        stamped(session, T(hour), start_task, agent, lst.tasks[0].id)
        stamped(session, T(hour, 30), complete_task, agent, lst.tasks[0].id)
    _close(session, late, T(12), complete_list, human)
    _close(session, mid, T(13), complete_list, human)
    _close(session, early, T(9), complete_list, human)

    assert [row.lst.title for row in gantt(session)] == ["early", "mid", "late"]


def test_gantt_selects_the_same_lists_as_history(session, human):
    work = create_project(session, human, "Work")
    a = create_list(session, human, "a", project_id=work.id)
    b = create_list(session, human, "b")
    c = create_list(session, human, "c")
    _close(session, a, datetime(2026, 12, 3, 10), complete_list, human)
    _close(session, b, datetime(2026, 12, 2, 10), complete_list, human)
    _close(session, c, datetime(2026, 12, 1, 10), abandon_list, human, "no")

    def titles(**kwargs):
        rows = gantt(session, tz=UTC, **kwargs)
        in_history = {lst.id for day in history(session, tz=UTC, **kwargs) for lst in day.lists}
        assert {row.lst.id for row in rows} == in_history
        return [row.lst.title for row in rows]

    assert titles() == ["c", "b", "a"]
    assert titles(include_abandoned=False) == ["b", "a"]
    assert titles(project_id=work.id) == ["a"]
    assert titles(since=date(2026, 12, 2), until=date(2026, 12, 2)) == ["b"]
