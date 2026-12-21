from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date, datetime, timedelta, tzinfo
from functools import cached_property

from ..domain.gantt import GanttList
from ..domain.models import List, Task
from ..domain.queries import local_day, local_midnight, to_local

_DAY = timedelta(days=1)
_STEPS = [timedelta(hours=h) for h in (1, 2, 3, 6, 12)] + [timedelta(days=d) for d in (1, 2, 7, 14, 30, 90, 365)]
_MAX_TICKS = 12
_ENDED = {"done": " · done", "deferred": " · deferred", "taken_over": " · taken over", "closed": " · unfinished"}


@dataclass(frozen=True)
class Tick:
    left: float
    label: str


@dataclass(frozen=True)
class Stretch:
    """A Work span or a Stint, positioned as percentages of the axis."""

    left: float
    width: float
    # It started before the axis does. One that also ended before it has left 0 and width 0;
    # the page draws that as a thin clipped sliver at the left edge.
    clipped: bool
    outcome: str
    text: str


@dataclass(frozen=True)
class Mark:
    left: float
    clipped: bool  # it happened before the axis starts
    outcome: str
    text: str


@dataclass(frozen=True)
class TaskRow:
    task: Task
    stints: list[Stretch]
    marks: list[Mark]


@dataclass(frozen=True)
class ListRow:
    lst: List
    span: Stretch | None
    mark: Mark | None  # set instead of `span` when the List has no Work span
    tasks: list[TaskRow]


@dataclass(frozen=True)
class GanttLayout:
    ticks: list[Tick]
    rows: list[ListRow]


def format_length(length: timedelta) -> str:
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
    first_day: date  # local days, both on the axis
    last_day: date
    tz: tzinfo | None

    @cached_property
    def start(self) -> datetime:
        return local_midnight(self.first_day, self.tz)

    @cached_property
    def end(self) -> datetime:
        return local_midnight(self.last_day + _DAY, self.tz)

    def pos(self, moment: datetime) -> float:
        share = (moment - self.start) / (self.end - self.start)
        return round(min(max(share, 0.0), 1.0) * 100, 2)

    def stretch(self, start: datetime, end: datetime, outcome: str, prefix: str = "", suffix: str = "") -> Stretch:
        begins, ends = to_local(start, self.tz), to_local(end, self.tz)
        until = f"{ends:%H:%M}" if begins.date() == ends.date() else f"{ends:%m-%d %H:%M}"
        text = f"{prefix}{begins:%m-%d %H:%M}–{until} · {format_length(end - start)}{suffix}"
        left = self.pos(start)
        return Stretch(left, round(self.pos(end) - left, 2), start < self.start, outcome, text)

    def mark(self, at: datetime, outcome: str, prefix: str = "", suffix: str = "") -> Mark:
        return Mark(self.pos(at), at < self.start, outcome, f"{prefix}{to_local(at, self.tz):%m-%d %H:%M}{suffix}")

    def ticks(self) -> list[Tick]:
        """Ticks follow the local calendar, so a day label always sits on that day's local midnight."""
        total = self.end - self.start
        step = next((step for step in _STEPS if total / step <= _MAX_TICKS), _STEPS[-1])
        day_format = "%Y-%m-%d" if step >= timedelta(days=30) else "%m-%d"
        ticks = []
        day = self.first_day
        while day <= self.last_day:
            moment = local_midnight(day, self.tz)
            ticks.append(Tick(self.pos(moment), day.strftime(day_format)))
            next_day = local_midnight(day + _DAY, self.tz)
            while step < _DAY and (moment := moment + step) < next_day:
                ticks.append(Tick(self.pos(moment), f"{to_local(moment, self.tz):%H:%M}"))
            day += max(step, _DAY)
        return ticks


def _drawn_moments(row: GanttList) -> Iterator[datetime]:
    yield row.lst.closed_at
    if row.work_start:
        yield row.work_start
    for item in row.tasks:
        for marker in item.markers:
            yield marker.at


def layout(lists: list[GanttList], since: date | None, tz: tzinfo | None) -> GanttLayout:
    """Place Work spans, Stints and markers on an axis of whole local days that fits the drawn work.

    The axis starts on the day of the earliest drawn moment, but never before `since`: work that
    began earlier is cut at the left edge. It ends after the latest Closed day.
    """
    if not lists:
        return GanttLayout([], [])
    first_day = local_day(min(moment for row in lists for moment in _drawn_moments(row)), tz)
    if since is not None:
        first_day = max(first_day, since)
    last_day = max(local_day(row.lst.closed_at, tz) for row in lists)
    axis = _Axis(min(first_day, last_day), last_day, tz)

    rows = []
    for row in lists:
        lst = row.lst
        span = axis.stretch(row.work_start, lst.closed_at, lst.status) if row.work_start else None
        mark = None if span else axis.mark(lst.closed_at, lst.status)
        tasks = [
            TaskRow(
                item.task,
                [axis.stretch(s.start, s.end, s.outcome, f"{s.actor} · ", _ENDED[s.outcome]) for s in item.stints],
                [axis.mark(m.at, m.outcome, f"{m.actor} · ", f" · {m.outcome}") for m in item.markers],
            )
            for item in row.tasks
        ]
        rows.append(ListRow(lst, span, mark, tasks))
    return GanttLayout(axis.ticks(), rows)
