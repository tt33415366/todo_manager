from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, tzinfo
from typing import Literal

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload, selectinload

from .models import List, ListStatus, Project
from .queries import local_day

WEEK = "week"
MONTH = "month"


@dataclass(frozen=True)
class Window:
    """`start..end` is the Backlog window; `grid_start..grid_end` is the whole-week range the Calendar draws."""

    view: str
    anchor: date
    start: date
    end: date
    grid_start: date
    grid_end: date
    prev: date
    next: date


def make_window(view: str, anchor: date) -> Window:
    if view == MONTH:
        start = anchor.replace(day=1)
        end = (start + timedelta(days=32)).replace(day=1) - timedelta(days=1)
        prev = (start - timedelta(days=1)).replace(day=1)
        following = end + timedelta(days=1)
    else:
        view = WEEK
        start = anchor - timedelta(days=anchor.weekday())
        end = start + timedelta(days=6)
        prev = start - timedelta(days=7)
        following = start + timedelta(days=7)
    return Window(
        view=view,
        anchor=anchor,
        start=start,
        end=end,
        grid_start=start - timedelta(days=start.weekday()),
        grid_end=end + timedelta(days=6 - end.weekday()),
        prev=prev,
        next=following,
    )


def is_missed(planned_day: date | None, status: str, today: date) -> bool:
    return planned_day is not None and planned_day < today and status == ListStatus.OPEN


@dataclass(frozen=True)
class Backlog:
    overdue: list[List]
    dated: list[List]
    missed: list[List]
    undated: list[List]

    @property
    def empty(self) -> bool:
        return not (self.overdue or self.dated or self.missed or self.undated)


def _visible_lists(statuses: list[str]):
    return (
        select(List)
        .join(List.project)
        .where(List.status.in_(statuses), Project.archived.is_(False))
        .options(selectinload(List.tasks), joinedload(List.project))
    )


def _by_deadline(lst: List) -> tuple:
    return (lst.deadline or date.max, lst.created_at, lst.id)


def backlog(session: Session, window: Window, today: date) -> Backlog:
    overdue, dated, missed, undated = [], [], [], []
    for lst in session.scalars(_visible_lists([ListStatus.OPEN])).unique():
        if lst.deadline is None:
            undated.append(lst)
        elif lst.deadline < today:
            overdue.append(lst)
        elif window.start <= lst.deadline <= window.end:
            dated.append(lst)
        elif is_missed(lst.planned_day, lst.status, today):
            missed.append(lst)
    return Backlog(
        overdue=sorted(overdue, key=_by_deadline),
        dated=sorted(dated, key=_by_deadline),
        missed=sorted(missed, key=_by_deadline),
        undated=sorted(undated, key=_by_deadline),
    )


def _finished_in(session: Session, start: date, end: date, tz: tzinfo | None):
    """Done Lists by Finished day; closed_at is naive UTC, so pad the SQL range by a day and filter locally."""
    pad = timedelta(days=1)
    lo = datetime.combine(start - pad, time.min)
    hi = datetime.combine(end + 2 * pad, time.min)
    stmt = _visible_lists([ListStatus.DONE]).where(List.closed_at >= lo, List.closed_at < hi)
    for lst in session.scalars(stmt).unique():
        day = local_day(lst.closed_at, tz)
        if start <= day <= end:
            yield day, lst


@dataclass(frozen=True)
class CalendarPlacement:
    lst: List
    day: date
    reason: Literal["planned", "finished"]

    @property
    def after_deadline(self) -> bool:
        return self.lst.deadline is not None and self.day > self.lst.deadline


def placed_between(
    session: Session, start: date, end: date, tz: tzinfo | None = None
) -> dict[date, list[CalendarPlacement]]:
    """Calendar placement: Open Lists on their Planned day, Done Lists on their Finished day."""
    stmt = _visible_lists([ListStatus.OPEN]).where(List.planned_day.between(start, end))
    days: dict[date, list[CalendarPlacement]] = {}
    for lst in session.scalars(stmt).unique():
        days.setdefault(lst.planned_day, []).append(CalendarPlacement(lst, lst.planned_day, "planned"))
    for day, lst in _finished_in(session, start, end, tz):
        days.setdefault(day, []).append(CalendarPlacement(lst, day, "finished"))
    for entries in days.values():
        entries.sort(key=lambda entry: (entry.reason == "finished", entry.lst.deadline or date.max, entry.lst.id))
    return dict(sorted(days.items()))


@dataclass(frozen=True)
class DayCell:
    day: date
    entries: list[CalendarPlacement]
    open_count: int
    done_count: int
    in_window: bool
    is_today: bool


def build_cells(window: Window, placements: dict[date, list[CalendarPlacement]], today: date) -> list[DayCell]:
    cells = []
    day = window.grid_start
    while day <= window.grid_end:
        entries = placements.get(day, [])
        open_count = sum(entry.reason == "planned" for entry in entries)
        cells.append(
            DayCell(
                day=day,
                entries=entries,
                open_count=open_count,
                done_count=len(entries) - open_count,
                in_window=window.start <= day <= window.end,
                is_today=day == today,
            )
        )
        day += timedelta(days=1)
    return cells
