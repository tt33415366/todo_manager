from fastapi import Depends, Request
from sqlalchemy.orm import Session

from ..domain.projects import list_projects
from ..domain.queries import history
from .deps import get_session
from .render import render
from .router import protected


def _parse_project_id(value: str | None) -> int | None:
    try:
        parsed = int(value) if value else None
    except ValueError:
        return None
    return parsed if parsed is not None and 1 <= parsed <= 2**31 - 1 else None


@protected.get("/history")
def history_page(
    request: Request,
    project_id: str | None = None,
    abandoned: str | None = None,
    session: Session = Depends(get_session),
):
    project_id = _parse_project_id(project_id)
    include_abandoned = abandoned != "0"
    days = history(
        session,
        project_id=project_id,
        include_abandoned=include_abandoned,
        tz=request.app.state.display_tz,
    )
    return render(
        request, "history.html", nav=True, active="history",
        days=days, projects=list_projects(session, include_archived=True),
        project_id=project_id, abandoned=include_abandoned,
    )
