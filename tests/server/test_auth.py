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
