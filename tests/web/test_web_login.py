from sqlalchemy.orm import Session

from todo_manager.domain.tokens import reset_owner_token
from todo_manager.web.login import safe_next
from todo_manager.web.session import COOKIE


def sign_in(web, **form):
    return web.http.post("/login", data={"token": web.owner_token, **form})


def test_protected_pages_redirect_to_login(web):
    response = web.http.get("/")

    assert response.status_code == 303
    assert response.headers["location"] == "/login?next=%2F"


def test_htmx_requests_get_401_with_a_redirect_header(web):
    response = web.http.get("/", headers={"HX-Request": "true"})

    assert response.status_code == 401
    assert response.headers["hx-redirect"] == "/login"


def test_wrong_token_is_rejected(web):
    response = web.http.post("/login", data={"token": "nope"})

    assert response.status_code == 401
    assert "Invalid Owner Token" in response.text
    assert COOKIE not in response.cookies


def test_signing_in_sets_a_secure_cookie_and_opens_the_pages(web):
    response = sign_in(web)

    assert response.status_code == 303
    assert response.headers["location"] == "/"
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie and "secure" not in cookie
    assert web.http.get("/").status_code == 200


def test_login_honours_only_local_next_paths(web):
    assert sign_in(web, next="/history").headers["location"] == "/history"
    assert sign_in(web, next="//evil.example").headers["location"] == "/"
    assert sign_in(web, next="https://evil.example").headers["location"] == "/"
    assert safe_next("/a\\b") == "/"
    assert safe_next("/lists/3") == "/lists/3"


def test_logout_clears_the_session(web):
    sign_in(web)

    response = web.http.post("/logout")

    assert response.status_code == 303 and response.headers["location"] == "/login"
    assert web.http.get("/").status_code == 303


def test_resetting_the_owner_token_invalidates_sessions(web):
    sign_in(web)
    assert web.http.get("/").status_code == 200

    with Session(web.engine) as session:
        reset_owner_token(session)
        session.commit()

    assert web.http.get("/").status_code == 303


def test_login_page_redirects_when_already_signed_in(web):
    sign_in(web)

    assert web.http.get("/login").status_code == 303


def test_non_ascii_session_cookie_is_rejected_without_crashing(web):
    headers = {"Cookie": f"{COOKIE}=é".encode("utf-8")}

    assert web.http.get("/login", headers=headers).status_code == 200
    response = web.http.get("/", headers=headers)
    assert response.status_code == 303
    assert response.headers["location"].startswith("/login")
