from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from todo_manager.domain.tokens import revoke_agent_token
from todo_manager.server.workflow import WORKFLOW_TEXT

INITIALIZE = {
    "protocolVersion": "2025-03-26",
    "capabilities": {},
    "clientInfo": {"name": "test", "version": "1"},
}


def test_requests_without_a_valid_token_are_rejected(claude):
    missing = claude.rpc("tools/list", token=None)
    wrong = claude.rpc("tools/list", token="wrong")

    assert (missing.status_code, wrong.status_code) == (401, 401)
    assert missing.headers["www-authenticate"] == "Bearer"


def test_revoked_token_is_rejected(server, connect):
    client, token_id = connect("temp")
    assert client.rpc("tools/list").status_code == 200

    with Session(server.engine) as session:
        revoke_agent_token(session, token_id)
        session.commit()

    assert client.rpc("tools/list").status_code == 401


def test_initialize_returns_the_workflow_instructions(claude):
    body = claude.rpc("initialize", INITIALIZE).json()

    assert body["result"]["instructions"] == WORKFLOW_TEXT


def test_healthz_needs_no_token(server):
    response = server.http.get("/healthz")

    assert (response.status_code, response.json()) == (200, {"status": "ok"})


def _rpc_headers(authorization=None):
    headers = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}
    if authorization is not None:
        headers["Authorization"] = authorization
    return headers


def test_root_path_does_not_bypass_auth(server, connect):
    client, _ = connect("proxied")
    payload = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
    # Same app (lifespan already running via `server`), but served under a root_path.
    proxied = TestClient(server.http.app, base_url="http://todo.example.com", root_path="/foo")

    anonymous = proxied.post("/foo/mcp", json=payload, headers=_rpc_headers())
    authed = proxied.post("/foo/mcp", json=payload, headers=_rpc_headers(f"Bearer {client.token}"))

    assert (anonymous.status_code, authed.status_code) == (401, 200)


def test_non_utf8_authorization_header_is_rejected(claude):
    response = claude.http.post(
        "/mcp", json={}, headers={**_rpc_headers(), "Authorization": b"Bearer \xff"}
    )

    assert response.status_code == 401


def test_unknown_paths_fail_closed(server):
    assert server.http.post("/nope").status_code == 404
    assert server.http.get("/healthz").status_code == 200
