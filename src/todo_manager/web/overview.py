from fastapi import Depends, Request
from sqlalchemy.orm import Session

from ..domain.queries import overview, today_local
from .deps import get_session
from .render import render
from .router import protected


def _context(request: Request, session: Session) -> dict:
    return {
        "groups": overview(session),
        "today": today_local(request.app.state.display_tz),
    }


@protected.get("/")
def overview_page(request: Request, session: Session = Depends(get_session)):
    return render(request, "overview.html", nav=True, active="overview", **_context(request, session))


@protected.get("/fragments/overview")
def overview_fragment(request: Request, session: Session = Depends(get_session)):
    return render(request, "_overview.html", **_context(request, session))
