from dataclasses import replace

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def local(web):
    web.app.state.settings = replace(web.app.state.settings, local_no_login=True)
    yield TestClient(web.app, follow_redirects=False, client=("127.0.0.1", 50000))


def test_off_by_default_even_from_localhost(web):
    http = TestClient(web.app, follow_redirects=False, client=("127.0.0.1", 50000))
    assert http.get("/").status_code == 303


def test_local_request_needs_no_login(local):
    page = local.get("/config")
    assert page.status_code == 200
    assert "Log out" not in page.text
    assert local.get("/login").status_code == 303


def test_csrf_still_enforced_for_local_request(local):
    local.get("/config")
    assert local.post("/projects", data={"name": "x"}).status_code == 403


@pytest.mark.parametrize("header", ["x-forwarded-for", "forwarded", "x-forwarded-host"])
def test_proxied_request_is_not_local(local, header):
    assert local.get("/", headers={header: "203.0.113.9"}).status_code == 303


def test_remote_address_is_not_local(web):
    web.app.state.settings = replace(web.app.state.settings, local_no_login=True)
    http = TestClient(web.app, follow_redirects=False, client=("203.0.113.9", 50000))
    assert http.get("/").status_code == 303


def test_mcp_still_needs_agent_token(local):
    assert local.post("/mcp", json={}).status_code == 401
