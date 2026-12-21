import pytest
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from todo_manager.domain.actors import Actor
from todo_manager.domain.db import init_db, make_engine
from todo_manager.domain.models import Activity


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


@pytest.fixture
def stamped():
    """Run a domain call and date every Activity it records at `moment`."""

    def run(session, moment, fn, *args):
        last = session.scalar(select(func.max(Activity.id))) or 0
        result = fn(session, *args)
        session.flush()
        session.execute(update(Activity).where(Activity.id > last).values(at=moment))
        return result

    return run
