from dataclasses import dataclass
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload, selectinload

from .models import List, ListStatus, Project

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
    undated: list[List]

    @property
    def empty(self) -> bool:
        return not (self.overdue or self.dated or self.undated)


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
    overdue, dated, undated = [], [], []
    for lst in session.scalars(_visible_lists([ListStatus.OPEN])).unique():
        if lst.deadline is None:
            undated.append(lst)
        elif lst.deadline < today:
            overdue.append(lst)
        elif window.start <= lst.deadline <= window.end or is_missed(lst.planned_day, lst.status, today):
            dated.append(lst)
    return Backlog(
        sorted(overdue, key=_by_deadline), sorted(dated, key=_by_deadline), sorted(undated, key=_by_deadline)
    )


def planned_between(session: Session, start: date, end: date) -> dict[date, list[List]]:
    stmt = _visible_lists([ListStatus.OPEN, ListStatus.DONE]).where(List.planned_day.between(start, end))
    days: dict[date, list[List]] = {}
    for lst in session.scalars(stmt).unique():
        days.setdefault(lst.planned_day, []).append(lst)
    for lists in days.values():
        lists.sort(key=lambda lst: (lst.status != ListStatus.OPEN, lst.deadline or date.max, lst.id))
    return dict(sorted(days.items()))


@dataclass(frozen=True)
class DayCell:
    day: date
    lists: list[List]
    open_count: int
    done_count: int
    in_window: bool
    is_today: bool


def build_cells(window: Window, planned: dict[date, list[List]], today: date) -> list[DayCell]:
    cells = []
    day = window.grid_start
    while day <= window.grid_end:
        lists = planned.get(day, [])
        open_count = sum(lst.status == ListStatus.OPEN for lst in lists)
        cells.append(
            DayCell(
                day=day,
                lists=lists,
                open_count=open_count,
                done_count=len(lists) - open_count,
                in_window=window.start <= day <= window.end,
                is_today=day == today,
            )
        )
        day += timedelta(days=1)
    return cells
