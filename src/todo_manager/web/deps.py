from collections.abc import Iterator

from fastapi import Depends, Form, Header, HTTPException, Request
from sqlalchemy.orm import Session

from .session import COOKIE, csrf_valid, is_owner


class LoginRequired(Exception):
    pass


def get_session(request: Request) -> Iterator[Session]:
    with request.app.state.session_factory() as session:
        yield session


def require_owner(request: Request, session: Session = Depends(get_session)) -> None:
    if not is_owner(session, request.app.state.session_secret, request.cookies.get(COOKIE)):
        raise LoginRequired()


def require_csrf(
    request: Request,
    csrf: str = Form(""),
    x_csrf_token: str = Header(""),
) -> None:
    token = x_csrf_token or csrf
    if not csrf_valid(request.app.state.session_secret, request.cookies.get(COOKIE, ""), token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")
