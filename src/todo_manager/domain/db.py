from pathlib import Path

from sqlalchemy import Engine, create_engine, event, inspect, select, text
from sqlalchemy.exc import OperationalError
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
    _add_missing_columns(engine)
    with Session(engine) as session, session.begin():
        if session.scalar(select(Project).where(Project.is_inbox)) is None:
            session.add(Project(name=INBOX_NAME, is_inbox=True))


# Columns added after the first release, as (table, column, SQL type). `create_all` never alters existing tables.
_ADDED_COLUMNS = (("lists", "planned_day", "DATE"),)


def _add_missing_columns(engine: Engine) -> None:
    for table, column, sql_type in _ADDED_COLUMNS:
        if column in [c["name"] for c in inspect(engine).get_columns(table)]:
            continue
        try:
            with engine.begin() as connection:
                connection.execute(text(f"ALTER TABLE {table} ADD COLUMN {column} {sql_type}"))
        except OperationalError as exc:
            if "duplicate column" not in str(exc).lower():  # another process added it first
                raise
