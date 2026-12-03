from collections.abc import Iterator

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from .session import COOKIE, is_owner


class LoginRequired(Exception):
    pass


def get_session(request: Request) -> Iterator[Session]:
    with request.app.state.session_factory() as session:
        yield session


def require_owner(request: Request, session: Session = Depends(get_session)) -> None:
    if not is_owner(session, request.cookies.get(COOKIE)):
        raise LoginRequired()
