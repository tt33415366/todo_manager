from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta, tzinfo

from sqlalchemy import Select, select
from sqlalchemy.orm import Session, joinedload, selectinload

from .models import List, ListStatus, Project, utcnow

UNFINISHED = ("open", "in_progress")


def is_overdue(deadline: date | None, status: str, today: date) -> bool:
    return deadline is not None and deadline < today and status in UNFINISHED


def to_local(moment: datetime, tz: tzinfo | None = None) -> datetime:
    """`moment` is a naive UTC timestamp; tz=None means the server's local zone."""
    return moment.replace(tzinfo=UTC).astimezone(tz)


def local_day(moment: datetime, tz: tzinfo | None = None) -> date:
    return to_local(moment, tz).date()


def today_local(tz: tzinfo | None = None) -> date:
    return local_day(utcnow(), tz)


def local_midnight(day: date, tz: tzinfo | None = None) -> datetime:
    """The naive UTC timestamp at which `day` begins; tz=None means the server's local zone."""
    local = datetime.combine(day, time.min)
    local = local.replace(tzinfo=tz) if tz is not None else local.astimezone()
    return local.astimezone(UTC).replace(tzinfo=None)


@dataclass(frozen=True)
class ProjectGroup:
    project: Project
    lists: list[List]


def overview(session: Session) -> list[ProjectGroup]:
    stmt = (
        select(List)
        .join(List.project)
        .where(List.status == ListStatus.OPEN, Project.archived.is_(False))
        .options(selectinload(List.tasks), joinedload(List.project))
    )
    lists = sorted(
        session.scalars(stmt).unique(),
        key=lambda lst: (lst.deadline is None, lst.deadline or date.max, lst.created_at, lst.id),
    )
    grouped: dict[int, ProjectGroup] = {}
    for lst in lists:
        grouped.setdefault(lst.project_id, ProjectGroup(lst.project, [])).lists.append(lst)
    return sorted(grouped.values(), key=lambda g: (not g.project.is_inbox, g.project.name))


def lists_by_closed_day(
    session: Session,
    stmt: Select[tuple[List]],
    since: date | None,
    until: date | None,
    tz: tzinfo | None,
) -> Iterator[tuple[date, List]]:
    """Yield closures in the inclusive local date range, preserving the query's order."""
    if since is not None and until is not None and since > until:
        return
    stmt = stmt.where(List.closed_at.is_not(None))
    # UTC offsets are less than a day. Pad the SQL range, then check each local
    # date because a clock change can move a timestamp back across midnight.
    if since is not None and since > date.min:
        stmt = stmt.where(List.closed_at >= datetime.combine(since - timedelta(days=1), time.min))
    if until is not None and until < date.max:
        stmt = stmt.where(List.closed_at <= datetime.combine(until + timedelta(days=1), time.max))
    for lst in session.scalars(stmt).unique():
        day = local_day(lst.closed_at, tz)
        if (since is None or since <= day) and (until is None or day <= until):
            yield day, lst


@dataclass(frozen=True)
class HistoryDay:
    day: date
    lists: list[List]


def closed_lists_stmt(project_id: int | None, include_abandoned: bool) -> Select[tuple[List]]:
    """Done (and optionally Abandoned) Lists, newest closure first, with Tasks and Project loaded."""
    statuses = [ListStatus.DONE] + ([ListStatus.ABANDONED] if include_abandoned else [])
    stmt = (
        select(List)
        .where(List.status.in_(statuses))
        .options(selectinload(List.tasks), joinedload(List.project))
        .order_by(List.closed_at.desc(), List.id.desc())
    )
    if project_id is not None:
        stmt = stmt.where(List.project_id == project_id)
    return stmt


def history(
    session: Session,
    *,
    project_id: int | None = None,
    include_abandoned: bool = True,
    since: date | None = None,
    until: date | None = None,
    tz: tzinfo | None = None,
) -> list[HistoryDay]:
    stmt = closed_lists_stmt(project_id, include_abandoned)
    days: dict[date, list[List]] = {}
    for day, lst in lists_by_closed_day(session, stmt, since, until, tz):
        days.setdefault(day, []).append(lst)
    return [HistoryDay(day, days[day]) for day in sorted(days, reverse=True)]
