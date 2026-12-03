import hashlib
import hmac
import secrets
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from .common import require_text
from .errors import NotFoundError
from .models import AgentToken, Setting, utcnow

OWNER_TOKEN_KEY = "owner_token_hash"


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _new_token() -> str:
    return secrets.token_urlsafe(32)


def issue_agent_token(session: Session, name: str) -> tuple[AgentToken, str]:
    plaintext = _new_token()
    row = AgentToken(name=require_text(name, "name"), token_hash=_hash(plaintext))
    session.add(row)
    session.flush()
    return row, plaintext


def verify_agent_token(session: Session, plaintext: str) -> AgentToken | None:
    row = session.scalar(
        select(AgentToken).where(AgentToken.token_hash == _hash(plaintext), AgentToken.revoked_at.is_(None))
    )
    if row is not None:
        now = utcnow()
        if row.last_used_at is None or now - row.last_used_at > timedelta(seconds=60):
            row.last_used_at = now
            session.flush()
    return row


def list_agent_tokens(session: Session) -> list[AgentToken]:
    return list(session.scalars(select(AgentToken).order_by(AgentToken.created_at, AgentToken.id)))


def revoke_agent_token(session: Session, token_id: int) -> AgentToken:
    row = session.get(AgentToken, token_id)
    if row is None:
        raise NotFoundError(f"Agent Token {token_id} not found")
    if row.revoked_at is None:
        row.revoked_at = utcnow()
        session.flush()
    return row


def ensure_owner_token(session: Session) -> str | None:
    if session.get(Setting, OWNER_TOKEN_KEY) is not None:
        return None
    return reset_owner_token(session)


def reset_owner_token(session: Session) -> str:
    plaintext = _new_token()
    setting = session.get(Setting, OWNER_TOKEN_KEY) or Setting(key=OWNER_TOKEN_KEY)
    setting.value = _hash(plaintext)
    session.add(setting)
    session.flush()
    return plaintext


def verify_owner_token(session: Session, plaintext: str) -> bool:
    setting = session.get(Setting, OWNER_TOKEN_KEY)
    return setting is not None and hmac.compare_digest(setting.value, _hash(plaintext))
