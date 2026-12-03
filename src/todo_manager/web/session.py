import hashlib
import hmac

from sqlalchemy.orm import Session

from ..domain.models import Setting
from ..domain.tokens import OWNER_TOKEN_KEY

COOKIE = "todo_manager_session"
MAX_AGE = 30 * 24 * 3600


def session_value(session: Session) -> str | None:
    """Derived from the stored Owner Token hash, so resetting the token invalidates sessions."""
    setting = session.get(Setting, OWNER_TOKEN_KEY)
    if setting is None:
        return None
    return hashlib.sha256(f"session:{setting.value}".encode()).hexdigest()


def is_owner(session: Session, cookie_value: str | None) -> bool:
    expected = session_value(session)
    return expected is not None and cookie_value is not None and hmac.compare_digest(expected.encode(), cookie_value.encode())
