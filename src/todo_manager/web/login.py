from fastapi import Depends, Form, Request
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from ..domain.tokens import verify_owner_token
from .deps import get_session
from .render import render
from .router import mutating, public
from .session import COOKIE, MAX_AGE, is_owner, make_cookie


def safe_next(value: str) -> str:
    """Only local paths: starts with one slash, no scheme-relative or backslash tricks."""
    if value.startswith("/") and not value.startswith("//") and "\\" not in value:
        return value
    return "/"


@public.get("/login")
def login_form(request: Request, next: str = "/", session: Session = Depends(get_session)):
    if is_owner(session, request.app.state.session_secret, request.cookies.get(COOKIE)):
        return RedirectResponse(safe_next(next), status_code=303)
    return render(request, "login.html", next=safe_next(next))


@public.post("/login")
def login(
    request: Request,
    token: str = Form(...),
    next: str = Form("/"),
    session: Session = Depends(get_session),
):
    if not verify_owner_token(session, token.strip()):
        return render(request, "login.html", status_code=401, next=safe_next(next), error="Invalid Owner Token")
    response = RedirectResponse(safe_next(next), status_code=303)
    response.set_cookie(
        COOKIE,
        make_cookie(session, request.app.state.session_secret),
        max_age=MAX_AGE,
        httponly=True,
        samesite="lax",
        secure=request.url.scheme == "https",
    )
    return response


@mutating.post("/logout")
def logout():
    response = RedirectResponse("/login", status_code=303)
    response.delete_cookie(COOKIE)
    return response
