import re
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from todo_manager.config import load_settings
from todo_manager.domain.db import make_engine, sqlite_url
from todo_manager.domain.tokens import ensure_owner_token
from todo_manager.server.app import create_app


@pytest.fixture
def web(tmp_path):
    settings = load_settings(cli={"data_dir": tmp_path}, env={})
    engine = make_engine(sqlite_url(tmp_path))
    app = create_app(settings, engine)
    with Session(engine) as session:
        owner_token = ensure_owner_token(session)
        session.commit()
    with TestClient(app, follow_redirects=False) as http:
        yield SimpleNamespace(http=http, engine=engine, app=app, settings=settings, owner_token=owner_token)
    engine.dispose()


@pytest.fixture
def seed(web):
    def run(fn):
        with Session(web.engine) as session:
            result = fn(session)
            session.commit()
            return result

    return run


@pytest.fixture
def owner(web):
    """A signed-in client whose `post` adds the CSRF field automatically."""
    web.http.post("/login", data={"token": web.owner_token})
    page = web.http.get("/config")
    csrf = re.search(r'name="csrf" value="([0-9a-f]+)"', page.text).group(1)

    def post(path, headers=None, **data):
        return web.http.post(path, data={"csrf": csrf, **data}, headers=headers)

    return SimpleNamespace(post=post, get=web.http.get, csrf=csrf)
