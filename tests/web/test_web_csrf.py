import re
import time

import pytest
from sqlalchemy.orm import Session

from todo_manager.domain.models import Setting
from todo_manager.web.session import COOKIE, MAX_AGE, csrf_token, csrf_valid, load_secret, make_cookie


def test_secret_lives_in_a_file_not_the_database(web):
    path = web.settings.data_dir / "session_secret"
    first = load_secret(web.settings.data_dir)
    second = load_secret(web.settings.data_dir)

    assert path.is_file() and re.fullmatch(r"[0-9a-f]{64}", path.read_text().strip())
    assert first == second and len(first) == 32
    assert web.app.state.session_secret == first
    with Session(web.engine) as session:
        assert session.get(Setting, "session_secret") is None


def test_empty_or_truncated_secret_file_is_refused(tmp_path):
    path = tmp_path / "session_secret"
    for bad in ("", "a" * 63, "g" * 64, "a" * 65):
        path.write_text(bad)
        with pytest.raises(RuntimeError, match="session_secret"):
            load_secret(tmp_path)


def test_valid_secret_file_is_reused(tmp_path):
    (tmp_path / "session_secret").write_text("ab" * 32 + "\n")

    assert load_secret(tmp_path) == bytes.fromhex("ab" * 32)


def test_non_canonical_expiry_is_rejected(web):
    web.http.post("/login", data={"token": web.owner_token})
    expires, _, mac = web.http.cookies[COOKIE].partition(".")

    for variant in (f"+{expires}", f" {expires}", f"0{expires}", f"{expires[:5]}_{expires[5:]}"):
        assert web.http.get("/", headers={"Cookie": f'{COOKIE}="{variant}.{mac}"'}).status_code == 303
    assert web.http.get("/", headers={"Cookie": f"{COOKIE}={expires}.{mac}"}).status_code == 200


def test_cookie_has_an_expiry_and_a_signature(web):
    web.http.post("/login", data={"token": web.owner_token})

    expires, _, mac = web.http.cookies[COOKIE].partition(".")

    assert time.time() < int(expires) <= time.time() + MAX_AGE
    assert re.fullmatch(r"[0-9a-f]{64}", mac)


def test_expired_cookie_is_rejected(web):
    with Session(web.engine) as session:
        old = make_cookie(session, web.app.state.session_secret, now=time.time() - MAX_AGE - 10)

    assert web.http.get("/", headers={"Cookie": f"{COOKIE}={old}"}).status_code == 303


def test_tampered_cookie_is_rejected(web):
    web.http.post("/login", data={"token": web.owner_token})
    expires, _, mac = web.http.cookies[COOKIE].partition(".")
    forged = f"{int(expires) + 1000}.{mac}"

    assert web.http.get("/", headers={"Cookie": f"{COOKIE}={forged}"}).status_code == 303
    assert web.http.get("/", headers={"Cookie": f"{COOKIE}=garbage"}).status_code == 303
    assert web.http.get("/", headers={"Cookie": f"{COOKIE}=x.y"}).status_code == 303


def test_csrf_token_is_bound_to_the_cookie(web):
    secret = web.app.state.session_secret

    token = csrf_token(secret, "a.b")

    assert csrf_valid(secret, "a.b", token)
    assert not csrf_valid(secret, "a.c", token)
    assert not csrf_valid(secret, "a.b", "")
    assert not csrf_valid(secret, "a.b", "é")


def test_post_without_csrf_is_forbidden(web):
    web.http.post("/login", data={"token": web.owner_token})

    assert web.http.post("/logout").status_code == 403
    assert web.http.post("/logout", data={"csrf": "wrong"}).status_code == 403
    assert web.http.get("/").status_code == 200


def test_post_with_the_header_form_of_the_token_is_accepted(web, owner):
    response = web.http.post("/logout", headers={"X-CSRF-Token": owner.csrf})

    assert response.status_code == 303 and response.headers["location"] == "/login"


def test_unauthenticated_post_redirects_to_login(web):
    response = web.http.post("/logout", data={"csrf": "x"})

    assert response.status_code == 303 and response.headers["location"] == "/login"


def test_pages_embed_the_csrf_token_in_the_logout_form(web, owner):
    html = web.http.get("/config").text

    assert f'name="csrf" value="{owner.csrf}"' in html
