from fastapi import Depends, Request
from sqlalchemy.orm import Session

from ..domain.projects import list_projects
from ..domain.queries import history
from .deps import get_session
from .render import render
from .router import protected


@protected.get("/history")
def history_page(
    request: Request,
    project_id: int | None = None,
    abandoned: int = 1,
    session: Session = Depends(get_session),
):
    days = history(
        session,
        project_id=project_id,
        include_abandoned=bool(abandoned),
        tz=request.app.state.display_tz,
    )
    return render(
        request, "history.html", nav=True, active="history",
        days=days, projects=list_projects(session, include_archived=True),
        project_id=project_id, abandoned=bool(abandoned),
    )
