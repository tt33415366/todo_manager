import pytest
from sqlalchemy.orm import Session

from todo_manager.domain.actors import Actor
from todo_manager.domain.db import init_db, make_engine


@pytest.fixture
def session():
    engine = make_engine("sqlite://")
    init_db(engine)
    with Session(engine) as session:
        yield session
    engine.dispose()


@pytest.fixture
def human():
    return Actor.human()


@pytest.fixture
def agent():
    return Actor.agent("claude")


@pytest.fixture
def other_agent():
    return Actor.agent("codex")
