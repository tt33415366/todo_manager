from datetime import UTC, date, datetime, timedelta, timezone, tzinfo

import pytest

from todo_manager.domain.gantt import GanttList, GanttTask, Marker, Stint
from todo_manager.domain.models import List, Task
from todo_manager.domain.queries import local_midnight
from todo_manager.web.gantt_layout import GanttLayout, Mark, Stretch, format_length, layout

PLUS8 = timezone(timedelta(hours=8))


class FallBack(tzinfo):
    """UTC+2 until 2026-11-01 01:00 UTC, UTC+1 from then on: local 03:00 falls back to 02:00."""

    def utcoffset(self, dt):
        wall = dt.replace(tzinfo=None)
        late = wall >= datetime(2026, 11, 1, 3) or (dt.fold and wall >= datetime(2026, 11, 1, 2))
        return timedelta(hours=1 if late else 2)

    def dst(self, dt):
        return None

    def fromutc(self, dt):
        moment = dt.replace(tzinfo=None)
        late = moment >= datetime(2026, 11, 1, 1)
        wall = moment + timedelta(hours=1 if late else 2)
        return wall.replace(tzinfo=self, fold=int(late and wall < datetime(2026, 11, 1, 3)))


FALL_BACK = FallBack()


def T(hour, minute=0, day=3):
    return datetime(2026, 12, day, hour, minute)


def closed_list(closed_at, status="done"):
    return List(id=1, title="a", status=status, closed_at=closed_at)


def day_ticks(gantt):
    return [(tick.label, tick.left) for tick in gantt.ticks if "-" in tick.label]


def midnights(first, last, tz):
    """Every local day from `first` to `last`, labelled and placed at its local midnight."""
    start, end = local_midnight(first, tz), local_midnight(last + timedelta(days=1), tz)
    days = [first + timedelta(days=n) for n in range((last - first).days + 1)]
    return [(f"{day:%m-%d}", round((local_midnight(day, tz) - start) / (end - start) * 100, 2)) for day in days]


@pytest.mark.parametrize(
    "length, text",
    [
        (timedelta(seconds=30), "<1m"),
        (timedelta(minutes=25), "25m"),
        (timedelta(hours=2, minutes=5), "2h 05m"),
        (timedelta(days=1, hours=3, minutes=20), "1d 3h"),
    ],
)
def test_format_length(length, text):
    assert format_length(length) == text


def test_no_lists_means_an_empty_gantt():
    assert layout([], None, UTC) == GanttLayout([], [])


def test_axis_covers_the_local_days_of_the_drawn_work():
    gantt = layout([GanttList(closed_list(T(18)), T(6), [])], None, UTC)

    assert gantt.rows[0].span == Stretch(25.0, 50.0, False, "done", "12-03 06:00–18:00 · 12h 00m")
    assert gantt.rows[0].mark is None
    assert [tick.label for tick in gantt.ticks[:3]] == ["12-03", "02:00", "04:00"]
    assert [tick.left for tick in gantt.ticks[:2]] == [0.0, 8.33]
    assert len(gantt.ticks) == 12


def test_axis_uses_the_display_time_zone():
    gantt = layout([GanttList(closed_list(T(18)), T(6), [])], None, PLUS8)

    span = gantt.rows[0].span
    assert (span.left, span.width) == (29.17, 25.0)
    assert span.text == "12-03 14:00–12-04 02:00 · 12h 00m"
    assert [tick.label for tick in gantt.ticks] == ["12-03", "06:00", "12:00", "18:00", "12-04", "06:00", "12:00", "18:00"]


def test_work_before_from_is_clipped_at_the_left_edge():
    gantt = layout([GanttList(closed_list(T(12)), T(12, day=2), [])], date(2026, 12, 3), UTC)

    assert gantt.rows[0].span == Stretch(0.0, 50.0, True, "done", "12-02 12:00–12-03 12:00 · 1d 0h")


def test_from_earlier_than_the_work_does_not_stretch_the_axis():
    gantt = layout([GanttList(closed_list(T(18)), T(6), [])], date(2026, 12, 1), UTC)

    assert (gantt.rows[0].span.left, gantt.rows[0].span.clipped) == (25.0, False)


def test_a_list_without_a_work_span_gets_a_mark_at_its_closing_time():
    gantt = layout([GanttList(closed_list(T(12), "abandoned"), None, [])], None, UTC)

    assert gantt.rows[0].span is None
    assert gantt.rows[0].mark == Mark(50.0, False, "abandoned", "12-03 12:00")


def test_task_rows_carry_stints_and_marks_with_their_actor():
    task = Task(id=7, title="x", status="deferred")
    item = GanttTask(
        task,
        [Stint(T(6), T(7, 12), "agent:claude", "taken_over")],
        [Marker(T(9), "human", "deferred")],
    )

    gantt = layout([GanttList(closed_list(T(18)), T(6), [item])], None, UTC)

    row = gantt.rows[0].tasks[0]
    assert row.task is task
    assert row.stints == [Stretch(25.0, 5.0, False, "taken_over", "agent:claude · 12-03 06:00–07:12 · 1h 12m · taken over")]
    assert row.marks == [Mark(37.5, False, "deferred", "human · 12-03 09:00 · deferred")]


def only_a_marker_the_day_before_closing():
    item = GanttTask(Task(id=7, title="x", status="done"), [], [Marker(T(12, day=2), "human", "done")])
    return [GanttList(closed_list(T(12)), None, [item])]


def test_axis_starts_on_the_day_of_an_earlier_marker():
    gantt = layout(only_a_marker_the_day_before_closing(), None, UTC)

    assert gantt.rows[0].tasks[0].marks == [Mark(25.0, False, "done", "human · 12-02 12:00 · done")]
    assert gantt.rows[0].mark == Mark(75.0, False, "done", "12-03 12:00")
    assert gantt.ticks[0].label == "12-02"


def test_a_marker_before_from_is_clipped_at_the_left_edge():
    gantt = layout(only_a_marker_the_day_before_closing(), date(2026, 12, 3), UTC)

    assert gantt.rows[0].tasks[0].marks == [Mark(0.0, True, "done", "human · 12-02 12:00 · done")]
    assert gantt.ticks[0].label == "12-03"


def test_a_stint_entirely_before_from_is_an_empty_clipped_stretch_at_the_left_edge():
    item = GanttTask(Task(id=7, title="x", status="done"), [Stint(T(6, day=2), T(8, day=2), "human", "done")], [])

    gantt = layout([GanttList(closed_list(T(12)), T(6, day=2), [item])], date(2026, 12, 3), UTC)

    assert gantt.rows[0].tasks[0].stints == [Stretch(0.0, 0.0, True, "done", "human · 12-02 06:00–08:00 · 2h 00m · done")]


@pytest.mark.parametrize("since", [date(2026, 12, 4), date(2026, 12, 5)])
def test_from_after_the_last_closed_day_still_gives_a_one_day_axis(since):
    item = GanttTask(
        Task(id=7, title="x", status="done"),
        [Stint(T(6), T(7), "human", "done")],
        [Marker(T(9), "human", "done")],
    )

    gantt = layout([GanttList(closed_list(T(18)), T(6), [item])], since, UTC)

    row = gantt.rows[0]
    stretches = [row.span, *row.tasks[0].stints]
    lefts = [item.left for item in [*stretches, *row.tasks[0].marks, *gantt.ticks]]
    assert all(0.0 <= value <= 100.0 for value in lefts + [stretch.width for stretch in stretches])
    assert gantt.ticks[0].label == "12-03"


def test_day_ticks_stay_on_local_midnight_across_a_time_change_with_a_multi_day_step():
    closed = closed_list(datetime(2026, 11, 7, 12))

    gantt = layout([GanttList(closed, datetime(2026, 10, 25, 12), [])], None, FALL_BACK)

    every_second_day = midnights(date(2026, 10, 25), date(2026, 11, 7), FALL_BACK)[::2]
    assert [label for label, _ in every_second_day] == ["10-25", "10-27", "10-29", "10-31", "11-02", "11-04", "11-06"]
    assert day_ticks(gantt) == every_second_day
    assert len(gantt.ticks) == 7


def test_day_ticks_stay_on_local_midnight_across_a_time_change_with_a_sub_day_step():
    closed = closed_list(datetime(2026, 11, 2, 12))

    gantt = layout([GanttList(closed, datetime(2026, 10, 31, 12), [])], None, FALL_BACK)

    assert day_ticks(gantt) == midnights(date(2026, 10, 31), date(2026, 11, 2), FALL_BACK)
    assert [tick.label for tick in gantt.ticks] == ["10-31", "12:00", "11-01", "11:00", "23:00", "11-02", "12:00"]
