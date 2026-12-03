from fastapi import Depends, Form, Request
from sqlalchemy.orm import Session

from ..domain.tokens import issue_agent_token, list_agent_tokens, revoke_agent_token
from .deps import get_session
from .forms import see_other
from .render import render
from .router import mutating, protected
from .setup_page import render_setup


@protected.get("/tokens")
def tokens_page(request: Request, session: Session = Depends(get_session)):
    return render(request, "tokens.html", nav=True, active="tokens", tokens=list_agent_tokens(session))


@mutating.post("/tokens")
def issue(request: Request, name: str = Form(...), session: Session = Depends(get_session)):
    row, plaintext = issue_agent_token(session, name)
    session.commit()
    return render_setup(request, token=plaintext, name=row.name)


@mutating.post("/tokens/{token_id}/revoke")
def revoke(token_id: int, session: Session = Depends(get_session)):
    revoke_agent_token(session, token_id)
    session.commit()
    return see_other("/tokens")
