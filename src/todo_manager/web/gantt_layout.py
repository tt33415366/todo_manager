from dataclasses import dataclass
from datetime import date, datetime, timedelta, tzinfo

from ..domain.gantt import GanttList
from ..domain.models import List, Task
from ..domain.queries import local_day, local_midnight, to_local

_DAY = timedelta(days=1)
_STEPS = [timedelta(hours=h) for h in (1, 2, 3, 6, 12)] + [timedelta(days=d) for d in (1, 2, 7, 14, 30, 90, 365)]
_MAX_TICKS = 12
_ENDED = {"done": "", "deferred": "", "taken_over": " · taken over", "closed": " · unfinished"}


@dataclass(frozen=True)
class Tick:
    left: float
    label: str


@dataclass(frozen=True)
class Bar:
    """A Work span or a Stint, positioned as percentages of the axis."""

    left: float
    width: float
    clipped: bool  # it started before the axis does
    outcome: str
    text: str


@dataclass(frozen=True)
class Mark:
    left: float
    outcome: str
    text: str


@dataclass(frozen=True)
class TaskRow:
    task: Task
    stints: list[Bar]
    marks: list[Mark]


@dataclass(frozen=True)
class ListRow:
    lst: List
    span: Bar | None
    mark: Mark | None  # set instead of `span` when the List has no Work span
    tasks: list[TaskRow]


@dataclass(frozen=True)
class Chart:
    ticks: list[Tick]
    rows: list[ListRow]


def format_duration(length: timedelta) -> str:
    minutes = int(length.total_seconds() // 60)
    if minutes < 1:
        return "<1m"
    days, rest = divmod(minutes, 24 * 60)
    hours, minutes = divmod(rest, 60)
    if days:
        return f"{days}d {hours}h"
    if hours:
        return f"{hours}h {minutes:02d}m"
    return f"{minutes}m"


@dataclass(frozen=True)
class _Axis:
    start: datetime  # naive UTC, a local midnight
    end: datetime
    tz: tzinfo | None

    def pos(self, moment: datetime) -> float:
        share = (moment - self.start) / (self.end - self.start)
        return round(min(max(share, 0.0), 1.0) * 100, 2)

    def bar(self, start: datetime, end: datetime, outcome: str, prefix: str = "", suffix: str = "") -> Bar:
        begins, ends = to_local(start, self.tz), to_local(end, self.tz)
        until = f"{ends:%H:%M}" if begins.date() == ends.date() else f"{ends:%m-%d %H:%M}"
        text = f"{prefix}{begins:%m-%d %H:%M}–{until} · {format_duration(end - start)}{suffix}"
        left = self.pos(start)
        return Bar(left, round(self.pos(end) - left, 2), start < self.start, outcome, text)

    def mark(self, at: datetime, outcome: str, prefix: str = "") -> Mark:
        return Mark(self.pos(at), outcome, f"{prefix}{to_local(at, self.tz):%m-%d %H:%M}")

    def ticks(self) -> list[Tick]:
        total = self.end - self.start
        step = next((step for step in _STEPS if total / step <= _MAX_TICKS), _STEPS[-1])
        day_format = "%Y-%m-%d" if step >= timedelta(days=30) else "%m-%d"
        ticks = []
        moment = self.start
        while moment < self.end:
            local = to_local(moment, self.tz)
            within_day = step < _DAY and (local.hour or local.minute)
            ticks.append(Tick(self.pos(moment), local.strftime("%H:%M" if within_day else day_format)))
            moment += step
        return ticks


def layout(lists: list[GanttList], since: date | None, tz: tzinfo | None) -> Chart:
    """Place Work spans and Stints on an axis of whole local days that fits the drawn work.

    The axis starts on the day of the earliest start, but never before `since`: work that began
    earlier is cut at the left edge. It ends after the latest Closed day.
    """
    if not lists:
        return Chart([], [])
    first_day = min(local_day(row.work_start or row.lst.closed_at, tz) for row in lists)
    if since is not None:
        first_day = max(first_day, since)
    last_day = max(local_day(row.lst.closed_at, tz) for row in lists)
    axis = _Axis(local_midnight(first_day, tz), local_midnight(last_day + _DAY, tz), tz)

    rows = []
    for row in lists:
        lst = row.lst
        span = axis.bar(row.work_start, lst.closed_at, lst.status) if row.work_start else None
        mark = None if span else axis.mark(lst.closed_at, lst.status)
        tasks = [
            TaskRow(
                item.task,
                [axis.bar(s.start, s.end, s.outcome, f"{s.actor} · ", _ENDED[s.outcome]) for s in item.stints],
                [axis.mark(m.at, m.outcome, f"{m.actor} · ") for m in item.markers],
            )
            for item in row.tasks
        ]
        rows.append(ListRow(lst, span, mark, tasks))
    return Chart(axis.ticks(), rows)
