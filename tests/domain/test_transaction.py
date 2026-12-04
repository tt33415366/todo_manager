import pytest
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from todo_manager.domain.db import init_db, make_engine, sqlite_url
from todo_manager.domain.errors import RuleViolation
from todo_manager.domain.models import Project
from todo_manager.domain.projects import create_project
from todo_manager.domain.transaction import transaction


@pytest.fixture
def session_factory(tmp_path):
    engine = make_engine(sqlite_url(tmp_path))
    init_db(engine)
    yield sessionmaker(engine)
    engine.dispose()


def names(session_factory):
    with session_factory() as session:
        return set(session.scalars(select(Project.name)))


def test_transaction_commits_when_the_block_ends(session_factory, human):
    with transaction(session_factory) as session:
        create_project(session, human, "Kept")

    assert "Kept" in names(session_factory)


def test_transaction_rolls_back_and_reraises_any_error(session_factory, human):
    with pytest.raises(RuleViolation):
        with transaction(session_factory) as session:
            create_project(session, human, "Lost")
            raise RuleViolation("nope")

    assert "Lost" not in names(session_factory)
