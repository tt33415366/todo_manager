from datetime import UTC, date, datetime, timedelta, timezone

from todo_manager.domain.lists import abandon_list, complete_list, create_list
from todo_manager.domain.projects import create_project, set_archived
from todo_manager.domain.queries import (
    history,
    is_overdue,
    local_day,
    local_midnight,
    overview,
    to_local,
    today_local,
)

PLUS8 = timezone(timedelta(hours=8))


def test_is_overdue_needs_a_past_deadline_and_unfinished_status():
    today = date(2026, 12, 3)

    assert is_overdue(date(2026, 12, 2), "open", today)
    assert is_overdue(date(2026, 12, 2), "in_progress", today)
    assert not is_overdue(date(2026, 12, 3), "open", today)
    assert not is_overdue(None, "open", today)
    for finished in ("done", "deferred", "abandoned"):
        assert not is_overdue(date(2026, 1, 1), finished, today)


def test_time_helpers_convert_naive_utc():
    moment = datetime(2026, 12, 2, 23, 30)

    assert to_local(moment, PLUS8) == datetime(2026, 12, 3, 7, 30, tzinfo=PLUS8)
    assert local_day(moment, PLUS8) == date(2026, 12, 3)
    assert local_day(moment, UTC) == date(2026, 12, 2)
    assert today_local(UTC) == datetime.now(UTC).date()


def test_overview_groups_by_project_and_sorts_by_deadline(session, human):
    work = create_project(session, human, "Work")
    archived = create_project(session, human, "Old")
    late = create_list(session, human, "late", project_id=work.id, deadline=date(2026, 12, 20))
    early = create_list(session, human, "early", project_id=work.id, deadline=date(2026, 12, 1))
    none = create_list(session, human, "none", project_id=work.id)
    inbox = create_list(session, human, "inbox")
    finished = create_list(session, human, "finished", project_id=work.id)
    complete_list(session, human, finished.id)
    hidden = create_list(session, human, "hidden", project_id=archived.id)
    set_archived(session, human, archived.id, True)

    groups = overview(session)

    assert [g.project.name for g in groups] == ["Inbox", "Work"]
    assert [lst.id for lst in groups[0].lists] == [inbox.id]
    assert [lst.id for lst in groups[1].lists] == [early.id, late.id, none.id]
    assert hidden.id not in [lst.id for g in groups for lst in g.lists]


def _close_at(session, lst, moment):
    lst.closed_at = moment
    session.flush()


def test_history_groups_by_local_day_newest_first(session, human):
    work = create_project(session, human, "Work")
    a = create_list(session, human, "a", project_id=work.id)
    b = create_list(session, human, "b")
    c = create_list(session, human, "c")
    complete_list(session, human, a.id)
    complete_list(session, human, b.id)
    abandon_list(session, human, c.id, "not needed")
    _close_at(session, a, datetime(2026, 12, 2, 23, 30))  # 2026-12-03 07:30 at UTC+8
    _close_at(session, b, datetime(2026, 12, 3, 1, 0))  # 2026-12-03 09:00 at UTC+8
    _close_at(session, c, datetime(2026, 11, 20, 12, 0))

    days = history(session, tz=PLUS8)

    assert [d.day for d in days] == [date(2026, 12, 3), date(2026, 11, 20)]
    assert [lst.title for lst in days[0].lists] == ["b", "a"]
    assert [lst.title for lst in days[1].lists] == ["c"]


def test_history_filters_by_project_and_hides_abandoned_on_request(session, human):
    work = create_project(session, human, "Work")
    done = create_list(session, human, "done", project_id=work.id)
    gone = create_list(session, human, "gone", project_id=work.id)
    other = create_list(session, human, "other")
    complete_list(session, human, done.id)
    abandon_list(session, human, gone.id, "no")
    complete_list(session, human, other.id)

    def titles(**kwargs):
        return sorted(lst.title for day in history(session, tz=UTC, **kwargs) for lst in day.lists)

    assert titles() == ["done", "gone", "other"]
    assert titles(project_id=work.id) == ["done", "gone"]
    assert titles(include_abandoned=False) == ["done", "other"]


def test_history_since_and_until_bound_the_closed_day_inclusively(session, human):
    a = create_list(session, human, "a")
    b = create_list(session, human, "b")
    c = create_list(session, human, "c")
    for lst in (a, b, c):
        complete_list(session, human, lst.id)
    _close_at(session, a, datetime(2026, 12, 1, 15, 59))  # 2026-12-01 23:59 at UTC+8
    _close_at(session, b, datetime(2026, 12, 1, 16, 0))  # 2026-12-02 00:00 at UTC+8
    _close_at(session, c, datetime(2026, 12, 3, 15, 59))  # 2026-12-03 23:59 at UTC+8

    def titles(**kwargs):
        return sorted(lst.title for day in history(session, tz=PLUS8, **kwargs) for lst in day.lists)

    assert titles(since=date(2026, 12, 2)) == ["b", "c"]
    assert titles(until=date(2026, 12, 2)) == ["a", "b"]
    assert titles(since=date(2026, 12, 2), until=date(2026, 12, 3)) == ["b", "c"]
    assert titles(since=date(2026, 12, 3), until=date(2026, 12, 2)) == []


def test_local_midnight_is_the_utc_start_of_a_local_day():
    assert local_midnight(date(2026, 12, 3), UTC) == datetime(2026, 12, 3, 0, 0)
    assert local_midnight(date(2026, 12, 3), PLUS8) == datetime(2026, 12, 2, 16, 0)
