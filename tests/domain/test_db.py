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


def test_init_db_adds_planned_day_to_an_existing_lists_table(tmp_path):
    from sqlalchemy import inspect, text

    engine = make_engine(sqlite_url(tmp_path))
    try:
        init_db(engine)
        with engine.begin() as connection:
            project_id = connection.execute(text("SELECT id FROM projects WHERE is_inbox")).scalar_one()
            connection.execute(
                text(
                    "INSERT INTO lists (project_id, title, brief, retrospective, status, abandon_reason, created_by, created_at) "
                    "VALUES (:p, 'old list', '', '', 'open', '', 'human', '2026-01-01 00:00:00')"
                ),
                {"p": project_id},
            )
            connection.execute(text("ALTER TABLE lists DROP COLUMN planned_day"))
        assert "planned_day" not in [c["name"] for c in inspect(engine).get_columns("lists")]

        init_db(engine)
        init_db(engine)

        assert "planned_day" in [c["name"] for c in inspect(engine).get_columns("lists")]
        with engine.connect() as connection:
            rows = connection.execute(text("SELECT title, planned_day FROM lists")).all()
        assert [tuple(r) for r in rows] == [("old list", None)]
    finally:
        engine.dispose()


def test_add_missing_columns_tolerates_a_concurrent_process_adding_the_column(tmp_path, monkeypatch):
    from sqlalchemy import inspect

    from todo_manager.domain import db

    engine = make_engine(sqlite_url(tmp_path))
    try:
        init_db(engine)  # the column exists, but the stale inspection below says it does not
        monkeypatch.setattr(db, "inspect", lambda _engine: type("Stale", (), {"get_columns": lambda self, t: []})())

        db._add_missing_columns(engine)

        monkeypatch.undo()
        assert [c["name"] for c in inspect(engine).get_columns("lists")].count("planned_day") == 1
    finally:
        engine.dispose()


def test_add_missing_columns_propagates_other_operational_errors(tmp_path, monkeypatch):
    import pytest
    from sqlalchemy.exc import OperationalError

    from todo_manager.domain import db

    engine = make_engine(sqlite_url(tmp_path))
    try:
        init_db(engine)
        monkeypatch.setattr(db, "inspect", lambda _engine: type("Stale", (), {"get_columns": lambda self, t: []})())
        real_text = db.text
        monkeypatch.setattr(db, "text", lambda sql: real_text(sql.replace("ALTER TABLE lists", "ALTER TABLE no_such_table")))

        with pytest.raises(OperationalError):
            db._add_missing_columns(engine)
    finally:
        engine.dispose()
