from pathlib import Path

from sqlalchemy import Engine, create_engine, event, select
from sqlalchemy.orm import Session

from .models import Base, Project

INBOX_NAME = "Inbox"


def sqlite_url(data_dir: Path) -> str:
    return f"sqlite:///{(data_dir / 'todo.db').as_posix()}"


def make_engine(url: str) -> Engine:
    engine = create_engine(url)

    @event.listens_for(engine, "connect")
    def _enable_foreign_keys(dbapi_connection, _record):
        dbapi_connection.execute("PRAGMA foreign_keys=ON")
        dbapi_connection.execute("PRAGMA journal_mode=WAL")
        dbapi_connection.execute("PRAGMA busy_timeout=5000")

    return engine


def init_db(engine: Engine) -> None:
    Base.metadata.create_all(engine)
    with Session(engine) as session, session.begin():
        if session.scalar(select(Project).where(Project.is_inbox)) is None:
            session.add(Project(name=INBOX_NAME, is_inbox=True))
