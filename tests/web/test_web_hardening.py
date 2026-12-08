import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session
from starlette.websockets import WebSocketDisconnect

from todo_manager.domain.actors import Actor
from todo_manager.domain.lists import complete_list, create_list
from todo_manager.domain.projects import create_project


def sign_in(web):
    assert web.http.post("/login", data={"token": web.owner_token}).status_code == 303


def test_login_redirect_keeps_the_query_string(web):
    response = web.http.get("/history?project_id=2&abandoned=0")

    assert response.status_code == 303
    assert response.headers["location"] == "/login?next=%2Fhistory%3Fproject_id%3D2%26abandoned%3D0"


def test_login_honours_a_next_with_a_query_string(web):
    response = web.http.post("/login", data={"token": web.owner_token, "next": "/history?abandoned=0"})

    assert response.headers["location"] == "/history?abandoned=0"


def test_a_non_integer_id_in_the_path_renders_the_error_page(web):
    sign_in(web)

    response = web.http.get("/lists/abc")

    assert response.status_code == 404
    assert response.headers["content-type"].startswith("text/html")
    assert "Not found" in response.text


def test_unknown_list_renders_the_error_page_with_a_404_heading(web):
    sign_in(web)

    response = web.http.get("/lists/999")

    assert response.status_code == 404
    assert "Not found" in response.text


def test_history_empty_state_explains_filters(web, seed):
    sign_in(web)
    assert "Nothing has been completed yet." in web.http.get("/history?from=&to=").text

    def make(session):
        human = Actor.human()
        project = create_project(session, human, "Work")
        lst = create_list(session, human, "done one", project_id=project.id)
        complete_list(session, human, lst.id)
        return create_project(session, human, "Other").id

    other_id = seed(make)

    filtered = web.http.get(f"/history?project_id={other_id}").text

    assert "Nothing matches these filters." in filtered
    assert "Nothing has been completed yet." not in filtered


def test_websocket_scopes_get_no_further_than_the_mcp_wrapper(web):
    with pytest.raises(WebSocketDisconnect):
        with web.http.websocket_connect("/mcp"):
            pass


def test_web_write_commits_before_the_response_is_sent(web, owner, monkeypatch):
    events = []
    real_commit = Session.commit

    def commit(self):
        events.append("commit")
        return real_commit(self)

    async def spy_app(scope, receive, send):
        async def spy_send(message):
            if message["type"] == "http.response.start" and scope["method"] == "POST":
                events.append("response")
            await send(message)

        await web.app(scope, receive, spy_send)

    http = TestClient(spy_app, follow_redirects=False)
    http.cookies.update(web.http.cookies)
    monkeypatch.setattr(Session, "commit", commit)

    response = http.post("/projects", data={"csrf": owner.csrf, "name": "Kept"})

    assert response.status_code == 303
    assert events == ["commit", "response"]
