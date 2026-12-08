from datetime import date, timedelta

from fastapi import Depends, Query, Request
from sqlalchemy.orm import Session

from ..domain.projects import list_projects
from ..domain.queries import history, today_local
from .deps import get_session
from .render import render
from .router import protected


def _parse_project_id(value: str | None) -> int | None:
    try:
        parsed = int(value) if value else None
    except ValueError:
        return None
    return parsed if parsed is not None and 1 <= parsed <= 2**31 - 1 else None


def _parse_day(value: str | None, default: date) -> date | None:
    """Absent or invalid means `default`; empty means no bound."""
    if value is None:
        return default
    if value == "":
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return default


@protected.get("/history")
def history_page(
    request: Request,
    project_id: str | None = None,
    abandoned: str | None = None,
    from_: str | None = Query(None, alias="from"),
    to: str | None = None,
    session: Session = Depends(get_session),
):
    tz = request.app.state.display_tz
    today = today_local(tz)
    since = _parse_day(from_, today - timedelta(days=6))
    until = _parse_day(to, today)
    project_id = _parse_project_id(project_id)
    include_abandoned = abandoned != "0"
    days = history(
        session,
        project_id=project_id,
        include_abandoned=include_abandoned,
        since=since,
        until=until,
        tz=tz,
    )
    return render(
        request, "history.html", nav=True, active="history",
        days=days, projects=list_projects(session, include_archived=True),
        project_id=project_id, abandoned=include_abandoned, since=since, until=until,
    )
