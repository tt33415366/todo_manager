import hashlib
import hmac
import os
import re
import secrets
import time
from pathlib import Path

from sqlalchemy.orm import Session

from ..domain.models import Setting
from ..domain.tokens import OWNER_TOKEN_KEY

COOKIE = "todo_manager_session"
MAX_AGE = 30 * 24 * 3600
SECRET_FILE = "session_secret"
_VALID_SECRET = re.compile(r"[0-9a-f]{64}")


def load_secret(data_dir: Path) -> bytes:
    """The key for session cookies and CSRF tokens, kept in a file next to (not inside) the database."""
    path = data_dir / SECRET_FILE
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        pass
    else:
        with os.fdopen(fd, "w", encoding="ascii") as handle:
            handle.write(secrets.token_hex(32))
        try:
            path.chmod(0o600)
        except OSError:
            pass
    for attempt in range(20):  # a racing first starter may not have finished writing yet
        text = path.read_text(encoding="ascii", errors="replace").strip()
        if _VALID_SECRET.fullmatch(text):
            return bytes.fromhex(text)
        if attempt < 19:
            time.sleep(0.05)
    raise RuntimeError(f"{path} is empty or corrupt; delete it to generate a new session secret (this signs everyone out)")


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
    if not (expires_text.isascii() and expires_text.isdigit()) or str(int(expires_text)) != expires_text:
        return False
    expires = int(expires_text)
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
