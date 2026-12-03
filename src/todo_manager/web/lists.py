from fastapi import Depends, HTTPException, Request
from sqlalchemy.orm import Session

from ..domain.activity import for_list
from ..domain.errors import NotFoundError
from ..domain.lists import get_list
from ..domain.queries import today_local
from .deps import get_session
from .render import render
from .router import protected


def _context(request: Request, session: Session, list_id: int) -> dict:
    try:
        lst = get_list(session, list_id)
    except NotFoundError:
        raise HTTPException(status_code=404, detail="Not Found") from None
    return {
        "lst": lst,
        "activities": for_list(session, list_id),
        "today": today_local(request.app.state.display_tz),
    }


@protected.get("/lists/{list_id}")
def list_page(list_id: int, request: Request, session: Session = Depends(get_session)):
    context = _context(request, session, list_id)
    return render(request, "list_detail.html", nav=True, active="overview", **context)


@protected.get("/fragments/lists/{list_id}")
def list_fragment(list_id: int, request: Request, session: Session = Depends(get_session)):
    return render(request, "_list_body.html", **_context(request, session, list_id))
