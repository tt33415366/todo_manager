import hashlib
import hmac
import secrets
import time

from sqlalchemy.orm import Session

from ..domain.models import Setting
from ..domain.tokens import OWNER_TOKEN_KEY

COOKIE = "todo_manager_session"
MAX_AGE = 30 * 24 * 3600
SECRET_KEY = "session_secret"


def load_secret(session: Session) -> bytes:
    """The server-side key for session cookies and CSRF tokens; created on first use and stored in the database."""
    row = session.get(Setting, SECRET_KEY)
    if row is None:
        row = Setting(key=SECRET_KEY, value=secrets.token_hex(32))
        session.add(row)
        session.flush()
    return bytes.fromhex(row.value)


def _mac(secret: bytes, message: str) -> str:
    return hmac.new(secret, message.encode(), hashlib.sha256).hexdigest()


def make_cookie(session: Session, secret: bytes, now: float | None = None) -> str | None:
    owner = session.get(Setting, OWNER_TOKEN_KEY)
    if owner is None:
        return None
    expires = int(time.time() if now is None else now) + MAX_AGE
    return f"{expires}.{_mac(secret, f'session:{expires}:{owner.value}')}"


def is_owner(session: Session, secret: bytes, cookie_value: str | None, now: float | None = None) -> bool:
    if not cookie_value:
        return False
    expires_text, _, mac = cookie_value.partition(".")
    try:
        expires = int(expires_text)
    except ValueError:
        return False
    if expires <= (time.time() if now is None else now):
        return False
    owner = session.get(Setting, OWNER_TOKEN_KEY)
    if owner is None:
        return False
    expected = _mac(secret, f"session:{expires}:{owner.value}")
    return hmac.compare_digest(expected.encode(), mac.encode())


def csrf_token(secret: bytes, cookie_value: str) -> str:
    return _mac(secret, f"csrf:{cookie_value}")


def csrf_valid(secret: bytes, cookie_value: str, token: str) -> bool:
    if not cookie_value or not token:
        return False
    return hmac.compare_digest(csrf_token(secret, cookie_value).encode(), token.encode())
