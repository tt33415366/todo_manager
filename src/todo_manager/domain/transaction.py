from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy.orm import Session, sessionmaker


@contextmanager
def transaction(session_factory: sessionmaker[Session]) -> Iterator[Session]:
    """One request = one transaction: commit when the block ends normally, roll back on any exception
    (which is re-raised, so each caller maps errors its own way)."""
    with session_factory() as session:
        try:
            yield session
            session.commit()
        except BaseException:
            session.rollback()
            raise
