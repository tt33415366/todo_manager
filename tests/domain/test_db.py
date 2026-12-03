from sqlalchemy import select
from sqlalchemy.orm import Session

from todo_manager.domain.activity import for_list, record
from todo_manager.domain.actors import Actor
from todo_manager.domain.db import INBOX_NAME, init_db, make_engine, sqlite_url
from todo_manager.domain.models import Project


def test_init_db_creates_a_single_inbox():
    engine = make_engine("sqlite://")
    try:
        init_db(engine)
        init_db(engine)

        with Session(engine) as session:
            inboxes = session.scalars(select(Project).where(Project.is_inbox)).all()
    finally:
        engine.dispose()

    assert [project.name for project in inboxes] == [INBOX_NAME]


def test_sqlite_url_points_into_data_dir(tmp_path):
    assert sqlite_url(tmp_path) == f"sqlite:///{(tmp_path / 'todo.db').as_posix()}"


def test_file_database_uses_wal_and_busy_timeout(tmp_path):
    engine = make_engine(sqlite_url(tmp_path))
    try:
        with engine.connect() as connection:
            assert connection.exec_driver_sql("PRAGMA journal_mode").scalar() == "wal"
            assert connection.exec_driver_sql("PRAGMA busy_timeout").scalar() == 5000
    finally:
        engine.dispose()


def test_actor_labels():
    assert Actor.human().label == "human"
    assert Actor.agent("claude").label == "agent:claude"
    assert Actor.agent("claude").is_agent
    assert not Actor.human().is_agent


def test_record_and_read_activity(session, agent):
    record(session, agent, "list.created", list_id=7, detail="Ship v1")

    [entry] = for_list(session, 7)

    assert (entry.actor, entry.action, entry.detail) == ("agent:claude", "list.created", "Ship v1")
    assert entry.at is not None
