from datetime import UTC, date, datetime, timedelta, timezone

import pytest

from todo_manager.domain.gantt import GanttList, GanttTask, Marker, Stint
from todo_manager.domain.models import List, Task
from todo_manager.web.gantt_layout import Bar, Chart, Mark, format_duration, layout

PLUS8 = timezone(timedelta(hours=8))


def T(hour, minute=0, day=3):
    return datetime(2026, 12, day, hour, minute)


def closed_list(closed_at, status="done"):
    return List(id=1, title="a", status=status, closed_at=closed_at)


@pytest.mark.parametrize(
    "length, text",
    [
        (timedelta(seconds=30), "<1m"),
        (timedelta(minutes=25), "25m"),
        (timedelta(hours=2, minutes=5), "2h 05m"),
        (timedelta(days=1, hours=3, minutes=20), "1d 3h"),
    ],
)
def test_format_duration(length, text):
    assert format_duration(length) == text


def test_no_lists_means_an_empty_chart():
    assert layout([], None, UTC) == Chart([], [])


def test_axis_covers_the_local_days_of_the_drawn_work():
    chart = layout([GanttList(closed_list(T(18)), T(6), [])], None, UTC)

    assert chart.rows[0].span == Bar(25.0, 50.0, False, "done", "12-03 06:00–18:00 · 12h 00m")
    assert chart.rows[0].mark is None
    assert [tick.label for tick in chart.ticks[:3]] == ["12-03", "02:00", "04:00"]
    assert [tick.left for tick in chart.ticks[:2]] == [0.0, 8.33]
    assert len(chart.ticks) == 12


def test_axis_uses_the_display_time_zone():
    chart = layout([GanttList(closed_list(T(18)), T(6), [])], None, PLUS8)

    span = chart.rows[0].span
    assert (span.left, span.width) == (29.17, 25.0)
    assert span.text == "12-03 14:00–12-04 02:00 · 12h 00m"
    assert [tick.label for tick in chart.ticks] == ["12-03", "06:00", "12:00", "18:00", "12-04", "06:00", "12:00", "18:00"]


def test_work_before_from_is_clipped_at_the_left_edge():
    chart = layout([GanttList(closed_list(T(12)), T(12, day=2), [])], date(2026, 12, 3), UTC)

    assert chart.rows[0].span == Bar(0.0, 50.0, True, "done", "12-02 12:00–12-03 12:00 · 1d 0h")


def test_from_earlier_than_the_work_does_not_stretch_the_axis():
    chart = layout([GanttList(closed_list(T(18)), T(6), [])], date(2026, 12, 1), UTC)

    assert (chart.rows[0].span.left, chart.rows[0].span.clipped) == (25.0, False)


def test_a_list_without_a_work_span_gets_a_mark_at_its_closing_time():
    chart = layout([GanttList(closed_list(T(12), "abandoned"), None, [])], None, UTC)

    assert chart.rows[0].span is None
    assert chart.rows[0].mark == Mark(50.0, "abandoned", "12-03 12:00")


def test_task_rows_carry_stints_and_marks_with_their_actor():
    task = Task(id=7, title="x", status="deferred")
    item = GanttTask(
        task,
        [Stint(T(6), T(7, 12), "agent:claude", "taken_over")],
        [Marker(T(9), "human", "deferred")],
    )

    chart = layout([GanttList(closed_list(T(18)), T(6), [item])], None, UTC)

    row = chart.rows[0].tasks[0]
    assert row.task is task
    assert row.stints == [Bar(25.0, 5.0, False, "taken_over", "agent:claude · 12-03 06:00–07:12 · 1h 12m · taken over")]
    assert row.marks == [Mark(37.5, "deferred", "human · 12-03 09:00")]
