from datetime import UTC, date, datetime, timedelta, timezone

import pytest

from todo_manager.domain.activity import for_list
from todo_manager.domain.errors import NotFoundError, RuleViolation
from todo_manager.domain.lists import abandon_list, complete_list, create_list, plan_list, reopen_list
from todo_manager.domain.projects import create_project, set_archived
from todo_manager.domain.schedule import (
    MONTH, WEEK, backlog, build_cells, is_missed, make_window, placed_between,
)

TODAY = date(2026, 12, 7)  # a Monday


def test_plan_sets_changes_and_clears_the_planned_day(session, human):
    lst = create_list(session, human, "Ship", deadline=date(2026, 12, 20))

    plan_list(session, human, lst.id, date(2026, 12, 9))
    assert lst.planned_day == date(2026, 12, 9)
    plan_list(session, human, lst.id, date(2026, 12, 10))
    plan_list(session, human, lst.id, None)

    assert lst.planned_day is None
    assert lst.deadline == date(2026, 12, 20)
    entries = [
        (e.actor, e.action, e.detail)
        for e in for_list(session, lst.id)
        if e.action.startswith(("list.plan", "list.unplan"))
    ]
    assert entries == [
        ("human", "list.planned", "planned for 2026-12-09"),
        ("human", "list.planned", "planned for 2026-12-10 (was 2026-12-09)"),
        ("human", "list.unplanned", "unplanned (was 2026-12-10)"),
    ]


def test_planning_the_same_day_records_nothing(session, human):
    lst = create_list(session, human, "Ship")
    plan_list(session, human, lst.id, date(2026, 12, 9))
    before = len(for_list(session, lst.id))

    plan_list(session, human, lst.id, date(2026, 12, 9))
    other = create_list(session, human, "Other")
    other_before = len(for_list(session, other.id))
    plan_list(session, human, other.id, None)

    assert len(for_list(session, lst.id)) == before
    assert len(for_list(session, other.id)) == other_before
    assert other.planned_day is None


def test_only_open_lists_can_be_planned_but_the_day_survives_closing(session, human):
    lst = create_list(session, human, "Ship")
    plan_list(session, human, lst.id, date(2026, 12, 9))
    complete_list(session, human, lst.id)

    with pytest.raises(RuleViolation):
        plan_list(session, human, lst.id, date(2026, 12, 11))
    assert lst.planned_day == date(2026, 12, 9)

    reopen_list(session, human, lst.id)
    assert lst.planned_day == date(2026, 12, 9)


def test_unknown_list_is_not_found(session, human):
    with pytest.raises(NotFoundError):
        plan_list(session, human, 999, date(2026, 12, 9))


def test_week_window_runs_monday_to_sunday():
    w = make_window(WEEK, date(2026, 12, 9))

    assert (w.start, w.end) == (date(2026, 12, 7), date(2026, 12, 13))
    assert (w.grid_start, w.grid_end) == (w.start, w.end)
    assert (w.prev, w.next) == (date(2026, 11, 30), date(2026, 12, 14))


def test_month_window_grid_pads_to_whole_weeks():
    w = make_window(MONTH, date(2026, 12, 15))

    assert (w.start, w.end) == (date(2026, 12, 1), date(2026, 12, 31))
    assert (w.grid_start, w.grid_end) == (date(2026, 11, 30), date(2027, 1, 3))
    assert (w.prev, w.next) == (date(2026, 11, 1), date(2027, 1, 1))


def test_is_missed_needs_an_open_list_and_a_past_day():
    assert is_missed(date(2026, 12, 6), "open", TODAY)
    assert not is_missed(date(2026, 12, 7), "open", TODAY)
    assert not is_missed(date(2026, 12, 6), "done", TODAY)
    assert not is_missed(None, "open", TODAY)


def test_backlog_orders_overdue_then_window_then_undated(session, human):
    window = make_window(WEEK, TODAY)
    late = create_list(session, human, "late", deadline=date(2026, 12, 1))
    in_week_b = create_list(session, human, "in week b", deadline=date(2026, 12, 11))
    in_week_a = create_list(session, human, "in week a", deadline=date(2026, 12, 8))
    create_list(session, human, "next month", deadline=date(2027, 1, 20))
    undated = create_list(session, human, "undated")
    done = create_list(session, human, "done", deadline=date(2026, 12, 8))
    complete_list(session, human, done.id)
    abandoned = create_list(session, human, "abandoned", deadline=date(2026, 12, 8))
    abandon_list(session, human, abandoned.id, "no")
    old = create_project(session, human, "Old")
    create_list(session, human, "archived", project_id=old.id, deadline=date(2026, 12, 8))
    set_archived(session, human, old.id, True)

    result = backlog(session, window, TODAY)

    assert [l.id for l in result.overdue] == [late.id]
    assert [l.id for l in result.dated] == [in_week_a.id, in_week_b.id]
    assert [l.id for l in result.undated] == [undated.id]


def test_overdue_lists_stay_in_the_backlog_when_browsing_the_future(session, human):
    late = create_list(session, human, "late", deadline=date(2026, 12, 1))

    result = backlog(session, make_window(MONTH, date(2027, 3, 1)), TODAY)

    assert [l.id for l in result.overdue] == [late.id]
    assert result.dated == [] and not result.empty


def finish(session, human, lst, closed_at: datetime):
    """Complete `lst` and pin its (naive UTC) `closed_at`, since complete_list stamps the real clock."""
    complete_list(session, human, lst.id)
    lst.closed_at = closed_at.replace(tzinfo=None)
    session.flush()


def test_placed_between_keeps_open_then_done_and_drops_abandoned_and_archived(session, human):
    day = date(2026, 12, 9)
    done = create_list(session, human, "done")
    finish(session, human, done, datetime(2026, 12, 9, 12, tzinfo=UTC))
    open_ = create_list(session, human, "open")
    plan_list(session, human, open_.id, day)
    gone = create_list(session, human, "gone")
    plan_list(session, human, gone.id, day)
    abandon_list(session, human, gone.id, "no")
    old = create_project(session, human, "Old")
    hidden = create_list(session, human, "hidden", project_id=old.id)
    plan_list(session, human, hidden.id, day)
    set_archived(session, human, old.id, True)
    elsewhere = create_list(session, human, "elsewhere")
    plan_list(session, human, elsewhere.id, date(2026, 12, 20))

    found = placed_between(session, date(2026, 12, 7), date(2026, 12, 13), UTC)

    assert list(found) == [day]
    assert [entry.lst.title for entry in found[day]] == ["open", "done"]


def test_done_list_sits_on_its_finished_day_even_without_a_planned_day(session, human):
    unplanned = create_list(session, human, "unplanned")
    finish(session, human, unplanned, datetime(2026, 12, 8, 9, tzinfo=UTC))

    found = placed_between(session, date(2026, 12, 7), date(2026, 12, 13), UTC)

    assert [entry.lst.title for entry in found[date(2026, 12, 8)]] == ["unplanned"]


def test_done_list_leaves_its_planned_day_for_its_finished_day(session, human):
    moved = create_list(session, human, "moved")
    plan_list(session, human, moved.id, date(2026, 12, 9))
    finish(session, human, moved, datetime(2026, 12, 11, 9, tzinfo=UTC))

    found = placed_between(session, date(2026, 12, 7), date(2026, 12, 13), UTC)

    assert list(found) == [date(2026, 12, 11)]
    assert moved.planned_day == date(2026, 12, 9)


def test_finished_day_is_the_local_day(session, human):
    late = create_list(session, human, "late")
    finish(session, human, late, datetime(2026, 12, 9, 20, tzinfo=UTC))  # 04:00 next day at UTC+8
    plus8 = timezone(timedelta(hours=8))

    found = placed_between(session, date(2026, 12, 7), date(2026, 12, 13), plus8)

    assert list(found) == [date(2026, 12, 10)]


def test_finished_day_window_edges_use_local_days(session, human):
    first = create_list(session, human, "first")
    finish(session, human, first, datetime(2026, 12, 6, 17, tzinfo=UTC))  # Dec 7 01:00 at UTC+8
    before = create_list(session, human, "before")
    finish(session, human, before, datetime(2026, 12, 6, 15, tzinfo=UTC))  # Dec 6 23:00 at UTC+8
    plus8 = timezone(timedelta(hours=8))

    found = placed_between(session, date(2026, 12, 7), date(2026, 12, 13), plus8)

    assert [entry.lst.title for entry in found[date(2026, 12, 7)]] == ["first"]
    assert len(found) == 1


def test_reopened_list_returns_to_its_planned_day(session, human):
    back = create_list(session, human, "back", deadline=date(2026, 12, 8))
    plan_list(session, human, back.id, date(2026, 12, 7))
    finish(session, human, back, datetime(2026, 12, 9, 9, tzinfo=UTC))

    finished = placed_between(session, TODAY, date(2026, 12, 13), UTC)
    assert list(finished) == [date(2026, 12, 9)]
    (entry,) = finished[date(2026, 12, 9)]
    assert entry.reason == "finished" and entry.after_deadline

    reopen_list(session, human, back.id)

    found = placed_between(session, date(2026, 12, 7), date(2026, 12, 13), UTC)

    assert list(found) == [date(2026, 12, 7)]
    (entry,) = found[date(2026, 12, 7)]
    assert entry.reason == "planned" and not entry.after_deadline


def test_build_cells_counts_flags_and_covers_the_grid(session, human):
    window = make_window(MONTH, TODAY)
    a = create_list(session, human, "a")
    plan_list(session, human, a.id, TODAY)
    b = create_list(session, human, "b")
    finish(session, human, b, datetime(2026, 12, 7, 9, tzinfo=UTC))

    cells = build_cells(window, placed_between(session, window.grid_start, window.grid_end, UTC), TODAY)

    assert [c.day for c in cells][0] == date(2026, 11, 30) and cells[-1].day == date(2027, 1, 3)
    assert len(cells) == 35 and len(cells) % 7 == 0
    assert [c.in_window for c in cells[:2]] == [False, True]
    today_cell = next(c for c in cells if c.is_today)
    assert (today_cell.day, today_cell.open_count, today_cell.done_count) == (TODAY, 1, 1)
    assert sum(c.is_today for c in cells) == 1


def test_missed_list_returns_to_the_backlog_even_when_its_deadline_is_outside_the_window(session, human):
    window = make_window(WEEK, TODAY)
    missed = create_list(session, human, "missed", deadline=date(2027, 1, 20))
    plan_list(session, human, missed.id, date(2026, 12, 2))
    future = create_list(session, human, "future", deadline=date(2027, 1, 20))
    plan_list(session, human, future.id, date(2026, 12, 9))

    result = backlog(session, window, TODAY)

    assert result.dated == []
    assert result.missed == [missed]
    assert not result.empty
