from sqlalchemy.orm import Session

from todo_manager.domain.tokens import list_agent_tokens, verify_agent_token


def tokens(web):
    with Session(web.engine) as session:
        return list_agent_tokens(session)


def test_tokens_page_has_nav_and_issue_form(web, owner):
    html = owner.get("/tokens").text

    assert 'href="/tokens"' in html and 'action="/tokens"' in html and 'name="name"' in html


def test_issue_shows_the_token_once_and_stores_only_a_hash(web, owner):
    response = owner.post("/tokens", name="claude")

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    plaintext = response.text.split('<code class="secret">')[1].split("</code>")[0]
    assert len(plaintext) >= 40
    with Session(web.engine) as session:
        assert verify_agent_token(session, plaintext).name == "claude"
    assert plaintext not in owner.get("/tokens").text
    assert [t.name for t in tokens(web)] == ["claude"]


def test_blank_name_is_rejected(web, owner):
    assert owner.post("/tokens", name="  ").status_code == 400
    assert tokens(web) == []


def test_revoke_stops_the_token_working(web, owner):
    response = owner.post("/tokens", name="claude")
    plaintext = response.text.split('<code class="secret">')[1].split("</code>")[0]
    token_id = tokens(web)[0].id

    revoked = owner.post(f"/tokens/{token_id}/revoke")

    assert revoked.status_code == 303 and revoked.headers["location"] == "/tokens"
    with Session(web.engine) as session:
        assert verify_agent_token(session, plaintext) is None
    assert "revoked" in owner.get("/tokens").text.lower()
    assert owner.post("/tokens/999/revoke").status_code == 404


def test_revoked_token_is_rejected_by_mcp(web, owner):
    plaintext = owner.post("/tokens", name="claude").text.split('<code class="secret">')[1].split("</code>")[0]
    owner.post(f"/tokens/{tokens(web)[0].id}/revoke")

    response = web.http.post(
        "/mcp", headers={"Authorization": f"Bearer {plaintext}", "Accept": "application/json, text/event-stream"},
        json={"jsonrpc": "2.0", "id": 1, "method": "ping"},
    )

    assert response.status_code == 401
