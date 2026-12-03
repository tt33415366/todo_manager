# Web UI Write Side Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let the Human manage Projects, Lists, Tasks and Agent Tokens from the web UI, on top of a hardened session (keyed, expiring cookie plus CSRF protection).

**Architecture:** Plain server-rendered HTML forms that POST and answer `303` back to a page (post/redirect/get). HTMX stays read-only (polling). Every state-changing route lives on a new `mutating` router that requires the Owner session **and** a CSRF token. Domain services are called with `Actor.human()`; `DomainError`s are turned into an error page by one app-wide handler. Controls that contain text inputs live on their own pages or outside the polled fragments, so a poll never wipes half-typed text.

**Tech Stack:** FastAPI, Jinja2, python-multipart (already installed), existing `todo_manager.domain` services. No new dependencies.

## Roadmap

- Plan 1 (done): domain. Plan 2 (done): server and MCP. Plan 3 (done): Web UI read side.
- **Plan 4 (this plan)**: session hardening, write forms for Projects/Lists/Tasks, Tokens page (issue + revoke).
- Plan 5 (later): Setup guide (address picker, per-client snippets, workflow text). It will extend the "token issued" page created here.

## Global Constraints

- Read first: `CONTEXT.md` (vocabulary), `docs/spec.md` (behaviour), `docs/adr/0001-token-only-auth-single-owner.md`.
- Windows + PowerShell. `uv` lives in `C:\Users\weiqi\.local\bin` (prepend it to `PATH`). Run tests with `uv run pytest -q`. Use file-edit tools to write files; never `Set-Content` (no UTF-8 BOM). Do not commit anything under `.superpowers/`.
- No new dependencies. Hand-written CSS in `src/todo_manager/web/static/app.css`.
- Services `flush()` and never `commit()`. Route code calls `session.commit()` once after a successful service call. A `DomainError` raised by a service leaves nothing behind, because the session is simply closed without commit.
- The Human's Actor is `Actor.human()` (label `human`). Never trust a client-supplied actor.
- Every mutating route is `POST`, registered on the `mutating` router (Task 2) so it requires the Owner cookie and a valid CSRF token. No state change on `GET`.
- Every `<form method="post">` must contain `<input type="hidden" name="csrf" value="{{ csrf }}">` (the `button` macro from Task 3 does this).
- Dates in forms are `YYYY-MM-DD` (`<input type="date">`); an empty value means "no Deadline".
- All user text is rendered with Jinja autoescape; never use `|safe` on it. Markdown goes only through the existing `markdown` filter.
- Status codes for `DomainError`: `NotFoundError` 404, `PermissionDenied` 403, any other (rule violations, blank titles, bad dates) 400.
- Route order matters: `GET /lists/new` must be registered before `GET /lists/{list_id}`. Importing `list_forms` before `lists` in `install_web` guarantees that.

## File Structure

```
src/todo_manager/web/
  __init__.py          (modify) handlers, router includes, imports
  session.py           (rewrite) keyed expiring session cookie + CSRF token
  deps.py              (modify) require_owner uses the secret; add require_csrf
  router.py            (modify) add `mutating`
  login.py             (modify) use make_cookie; logout becomes mutating
  render.py            (modify) inject csrf and status_code into template context
  forms.py             (new) HUMAN actor, form_date, see_other
  projects_page.py     (new) /projects page and actions
  list_forms.py        (new) List create/edit/close/reopen/delete/add-tasks
  task_forms.py        (new) Task page and actions
  tokens_page.py       (new) /tokens page, issue, revoke
  templates/
    _macros.html       (new) `button` macro (POST button with csrf)
    projects.html, list_new.html, list_edit.html, list_close.html,
    task_page.html, tokens.html, token_issued.html   (new)
    base.html, error.html, history.html, overview.html, _list_body.html,
    list_detail.html   (modify)
src/todo_manager/server/app.py   (modify) McpOnly rejects websockets; load session secret
tests/web/  conftest.py (modify: `owner` fixture) + one new test file per task
```

---

### Task 1: Carry-over fixes from the read-side review

**Files:**
- Modify: `src/todo_manager/web/__init__.py`, `src/todo_manager/web/render.py`, `src/todo_manager/web/templates/error.html`, `src/todo_manager/web/templates/history.html`, `src/todo_manager/server/app.py`
- Test: `tests/web/test_web_hardening.py` (new)

**Interfaces:**
- Produces: `error.html` reads `status_code`, `message` and an optional `remaining` (list of dicts with `title`, `status`); `render()` always puts `status_code` in the template context.

- [ ] **Step 1: Write the failing tests**

Create `tests/web/test_web_hardening.py`:

```python
import pytest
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
    assert "Nothing has been completed yet." in web.http.get("/history").text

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
```

- [ ] **Step 2: Run them to verify they fail**

Run: `uv run pytest tests/web/test_web_hardening.py -v`
Expected: FAIL (query string dropped, JSON 422 for `/lists/abc`, wrong empty-state text, websocket not rejected).

- [ ] **Step 3: Implement**

`src/todo_manager/web/render.py`: in `render`, add one line so templates know the status:

```python
def render(request: Request, name: str, status_code: int = 200, **context):
    context.setdefault("poll_seconds", request.app.state.settings.poll_interval_seconds)
    context.setdefault("status_code", status_code)
    return request.app.state.templates.TemplateResponse(request, name, context, status_code=status_code)
```

`src/todo_manager/web/templates/error.html` (full replacement):

```html
{% extends "base.html" %}
{% block title %}Error · ToDo Manager{% endblock %}
{% block content %}
<section class="login">
  <h1>{{ 'Not found' if status_code == 404 else 'Something went wrong' }}</h1>
  {% if message and message != 'Not Found' %}<p class="error">{{ message }}</p>{% endif %}
  {% if remaining %}
  <ul>
    {% for item in remaining %}<li>{{ item.title }} ({{ item.status }})</li>{% endfor %}
  </ul>
  {% endif %}
  <p><a href="/">Back to the overview</a> · <a href="#" onclick="history.back(); return false;">Go back</a></p>
</section>
{% endblock %}
```

`src/todo_manager/web/__init__.py`: add the import `from fastapi.exceptions import RequestValidationError`, replace the `login_required` handler body's last two lines, and add a validation handler:

```python
    @app.exception_handler(LoginRequired)
    async def login_required(request: Request, _exc: LoginRequired):
        if request.headers.get("HX-Request"):
            return Response(status_code=401, headers={"HX-Redirect": "/login"})
        if request.method != "GET":
            return RedirectResponse("/login", status_code=303)
        target = request.url.path + (f"?{request.url.query}" if request.url.query else "")
        return RedirectResponse(f"/login?next={quote(target, safe='')}", status_code=303)

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request: Request, _exc: RequestValidationError):
        if request.method == "GET":
            return render(request, "error.html", status_code=404, message="Not Found")
        return render(request, "error.html", status_code=400, message="Invalid form data")
```

(Keep the existing `http_error` handler unchanged.)

`src/todo_manager/web/templates/history.html`: replace the empty-state line

```html
<p class="empty">Nothing has been completed yet.</p>
```

with

```html
<p class="empty">{{ 'Nothing matches these filters.' if project_id or not abandoned else 'Nothing has been completed yet.' }}</p>
```

`src/todo_manager/server/app.py`, in `McpOnly.__call__`, add before the existing `if`:

```python
        if scope["type"] == "websocket":
            await send({"type": "websocket.close", "code": 1008})
            return
```

- [ ] **Step 4: Run the full suite**

Run: `uv run pytest -q`
Expected: all pass (existing tests that assert `/login?next=%2F` for `GET /` still pass).

- [ ] **Step 5: Commit**

```bash
git add src tests
git commit -m "fix: keep query on login redirect, error page for bad ids, clearer empty history, reject websockets"
```

---

### Task 2: Keyed expiring session cookie and CSRF protection

**Files:**
- Rewrite: `src/todo_manager/web/session.py`
- Modify: `src/todo_manager/web/deps.py`, `src/todo_manager/web/router.py`, `src/todo_manager/web/login.py`, `src/todo_manager/web/render.py`, `src/todo_manager/web/__init__.py`, `src/todo_manager/web/templates/base.html`, `src/todo_manager/server/app.py`, `tests/web/conftest.py`, `tests/web/test_web_login.py`
- Test: `tests/web/test_web_csrf.py` (new)

**Interfaces:**
- Produces in `session.py`: `COOKIE`, `MAX_AGE`, `load_secret(data_dir: Path) -> bytes` (reads or atomically creates the file `<data_dir>/session_secret`, hex of 32 random bytes; the secret is deliberately not stored in the database), `make_cookie(session, secret, now=None) -> str | None`, `is_owner(session, secret, cookie_value, now=None) -> bool`, `csrf_token(secret, cookie_value) -> str`, `csrf_valid(secret, cookie_value, token) -> bool`.
- Produces in `router.py`: `mutating` (an `APIRouter` whose dependencies are `require_owner` then `require_csrf`).
- Produces in templates: variable `csrf` (hex string; empty when not signed in) in every `render()` context.
- Produces in tests: fixture `owner` with `.post(path, headers=None, **form)` (adds the CSRF field), `.get(path)`, `.csrf`.
- `app.state.session_secret: bytes`, set in `create_app`.

Design: cookie value is `<expires_unix>.<hmac_sha256_hex>` where the HMAC key is the server secret (kept in `<data_dir>/session_secret`, outside the database) and the message is `session:<expires>:<stored owner token hash>`. So it expires on the server side, it cannot be forged from a leaked database copy alone, and resetting the Owner Token invalidates it. The CSRF token is `HMAC(secret, "csrf:" + cookie_value)`, so it is bound to the session.

- [ ] **Step 1: Write the failing tests**

Create `tests/web/test_web_csrf.py`:

```python
import re
import time

from sqlalchemy.orm import Session

from todo_manager.web.session import COOKIE, MAX_AGE, csrf_token, csrf_valid, load_secret, make_cookie


def test_secret_is_created_once_and_persists(web):
    with Session(web.engine) as session:
        first = load_secret(session)
        session.commit()
    with Session(web.engine) as session:
        second = load_secret(session)

    assert first == second and len(first) == 32
    assert web.app.state.session_secret == first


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
```

- [ ] **Step 2: Add the `owner` fixture and fix the existing logout test**

Append to `tests/web/conftest.py` (add `import re` at the top):

```python
@pytest.fixture
def owner(web):
    """A signed-in client whose `post` adds the CSRF field automatically."""
    web.http.post("/login", data={"token": web.owner_token})
    page = web.http.get("/config")
    csrf = re.search(r'name="csrf" value="([0-9a-f]+)"', page.text).group(1)

    def post(path, headers=None, **data):
        return web.http.post(path, data={"csrf": csrf, **data}, headers=headers)

    return SimpleNamespace(post=post, get=web.http.get, csrf=csrf)
```

In `tests/web/test_web_login.py` change `test_logout_clears_the_session` to take `owner` and use it:

```python
def test_logout_clears_the_session(web, owner):
    response = owner.post("/logout")

    assert response.status_code == 303 and response.headers["location"] == "/login"
    assert web.http.get("/").status_code == 303
```

- [ ] **Step 3: Run to verify failure**

Run: `uv run pytest tests/web -q`
Expected: FAIL (`load_secret`, `make_cookie` missing; no `csrf` in pages).

- [ ] **Step 4: Implement**

`src/todo_manager/web/session.py` (full replacement):

```python
import hashlib
import hmac
import secrets
import time

from pathlib import Path

from sqlalchemy.orm import Session

from ..domain.models import Setting
from ..domain.tokens import OWNER_TOKEN_KEY

COOKIE = "todo_manager_session"
MAX_AGE = 30 * 24 * 3600
SECRET_FILE = "session_secret"


def load_secret(data_dir: Path) -> bytes:
    """The key for session cookies and CSRF tokens, kept in a file next to (not inside) the database."""
    path = data_dir / SECRET_FILE
    try:
        with open(path, "x", encoding="ascii") as handle:
            handle.write(secrets.token_hex(32))
        try:
            path.chmod(0o600)
        except OSError:
            pass
    except FileExistsError:
        pass
    return bytes.fromhex(path.read_text(encoding="ascii").strip())


def _mac(secret: bytes, message: str) -> str:
    return hmac.new(secret, message.encode(), hashlib.sha256).hexdigest()


def make_cookie(session: Session, secret: bytes, now: float | None = None) -> str | None:
    owner = session.get(Setting, OWNER_TOKEN_KEY)
    if owner is None:
        return None
    expires = int(time.time() if now is None else now) + MAX_AGE
    return f"{expires}.{_mac(secret, f'session:{expires}:{owner.value}')}"


def is_owner(session: Session, secret: bytes, cookie_value: str | None, now: float | None = None) -> bool:
    if not cookie_value:
        return False
    expires_text, _, mac = cookie_value.partition(".")
    if not (expires_text.isascii() and expires_text.isdigit()) or str(int(expires_text)) != expires_text:
        return False
    expires = int(expires_text)
    if expires <= (time.time() if now is None else now):
        return False
    owner = session.get(Setting, OWNER_TOKEN_KEY)
    if owner is None:
        return False
    expected = _mac(secret, f"session:{expires}:{owner.value}")
    return hmac.compare_digest(expected.encode(), mac.encode())


def csrf_token(secret: bytes, cookie_value: str) -> str:
    return _mac(secret, f"csrf:{cookie_value}")


def csrf_valid(secret: bytes, cookie_value: str, token: str) -> bool:
    if not cookie_value or not token:
        return False
    return hmac.compare_digest(csrf_token(secret, cookie_value).encode(), token.encode())
```

`src/todo_manager/web/router.py`:

```python
from fastapi import APIRouter, Depends

from .deps import require_csrf, require_owner

public = APIRouter()
protected = APIRouter(dependencies=[Depends(require_owner)])
mutating = APIRouter(dependencies=[Depends(require_owner), Depends(require_csrf)])
```

`src/todo_manager/web/deps.py` (full replacement):

```python
from collections.abc import Iterator

from fastapi import Depends, Form, Header, HTTPException, Request
from sqlalchemy.orm import Session

from .session import COOKIE, csrf_valid, is_owner


class LoginRequired(Exception):
    pass


def get_session(request: Request) -> Iterator[Session]:
    with request.app.state.session_factory() as session:
        yield session


def require_owner(request: Request, session: Session = Depends(get_session)) -> None:
    if not is_owner(session, request.app.state.session_secret, request.cookies.get(COOKIE)):
        raise LoginRequired()


def require_csrf(
    request: Request,
    csrf: str = Form(""),
    x_csrf_token: str = Header(""),
) -> None:
    token = x_csrf_token or csrf
    if not csrf_valid(request.app.state.session_secret, request.cookies.get(COOKIE, ""), token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")
```

`src/todo_manager/web/login.py`: replace the import of `session_value` / `is_owner` and their uses:

```python
from .session import COOKIE, MAX_AGE, is_owner, make_cookie
```

In `login_form` use `is_owner(session, request.app.state.session_secret, request.cookies.get(COOKIE))`. In `login` use `make_cookie(session, request.app.state.session_secret)` as the cookie value. Move logout to the mutating router and keep its body:

```python
from .router import mutating, public
...
@mutating.post("/logout")
def logout():
    response = RedirectResponse("/login", status_code=303)
    response.delete_cookie(COOKIE)
    return response
```

(`/login` GET and POST stay on `public`; login CSRF is out of scope: an attacker cannot learn the Owner Token.)

`src/todo_manager/web/render.py`: add the import `from .session import COOKIE, csrf_token` and in `render`:

```python
    cookie = request.cookies.get(COOKIE, "")
    context.setdefault("csrf", csrf_token(request.app.state.session_secret, cookie) if cookie else "")
```

`src/todo_manager/web/__init__.py`: import `mutating` with the others (`from .router import mutating, protected, public`) and add `app.include_router(mutating)` after `app.include_router(protected)`.

`src/todo_manager/web/templates/base.html`: the logout form becomes

```html
  <form method="post" action="/logout"><input type="hidden" name="csrf" value="{{ csrf }}"><button class="link" type="submit">Log out</button></form>
```

`src/todo_manager/server/app.py`: after `init_db(engine)` add

```python
    secret = load_secret(settings.data_dir)
```

with the import `from ..web.session import load_secret`, and set `app.state.session_secret = secret` next to the other `app.state` assignments.

Then run `rg "session_value" src tests` and remove any remaining use (the old function is gone).

- [ ] **Step 5: Run the full suite**

Run: `uv run pytest -q`
Expected: all pass.

- [ ] **Step 6: Commit**

```bash
git add src tests
git commit -m "feat: keyed expiring session cookie and CSRF protection for mutating routes"
```

---

### Task 3: Write plumbing and the Projects page

**Files:**
- Create: `src/todo_manager/web/forms.py`, `src/todo_manager/web/projects_page.py`, `src/todo_manager/web/templates/_macros.html`, `src/todo_manager/web/templates/projects.html`
- Modify: `src/todo_manager/web/__init__.py`, `src/todo_manager/web/templates/base.html`, `src/todo_manager/web/static/app.css`
- Test: `tests/web/test_web_projects.py` (new)

**Interfaces:**
- Produces in `forms.py`: `HUMAN` (`Actor.human()`), `form_date(value: str) -> date | None` (empty means `None`; bad text raises `RuleViolation`), `see_other(url: str) -> RedirectResponse` (status 303).
- Produces: Jinja macro `button(action, label, confirm=None, fields={}, css="")` in `_macros.html`, used as `{% from "_macros.html" import button with context %}`. It renders an inline POST form with the CSRF field.
- Produces: app-wide `DomainError` handler (404 / 403 / 400, see Global Constraints) that renders `error.html` with `message` and `remaining`.
- Produces: nav entries "Projects" and "Tokens" (the `/tokens` page arrives in Task 6; add the link in Task 6, not here).

- [ ] **Step 1: Write the failing tests**

Create `tests/web/test_web_projects.py`:

```python
from sqlalchemy.orm import Session

from todo_manager.domain.actors import Actor
from todo_manager.domain.lists import create_list
from todo_manager.domain.models import Project
from todo_manager.domain.projects import create_project, get_inbox, list_projects
from todo_manager.web.forms import form_date

import pytest
from datetime import date

from todo_manager.domain.errors import RuleViolation


def names(web, include_archived=True):
    with Session(web.engine) as session:
        return [p.name for p in list_projects(session, include_archived=include_archived)]


def test_form_date():
    assert form_date("") is None and form_date("  ") is None
    assert form_date("2026-12-24") == date(2026, 12, 24)
    with pytest.raises(RuleViolation):
        form_date("24/12/2026")


def test_projects_page_lists_projects_and_has_nav(web, owner, seed):
    seed(lambda s: create_project(s, Actor.human(), "Work").id)

    html = owner.get("/projects").text

    assert "Inbox" in html and "Work" in html
    assert 'href="/projects"' in html


def test_create_project(web, owner):
    response = owner.post("/projects", name="  Home  ")

    assert response.status_code == 303 and response.headers["location"] == "/projects"
    assert "Home" in names(web)


def test_duplicate_or_blank_name_is_a_400_page(web, owner):
    owner.post("/projects", name="Home")

    duplicate = owner.post("/projects", name="Home")
    blank = owner.post("/projects", name="   ")

    assert duplicate.status_code == 400 and "already exists" in duplicate.text
    assert blank.status_code == 400
    assert names(web).count("Home") == 1


def test_archive_and_unarchive(web, owner, seed):
    project_id = seed(lambda s: create_project(s, Actor.human(), "Work").id)

    owner.post(f"/projects/{project_id}/archive", archived="1")
    assert "Work" not in names(web, include_archived=False)

    owner.post(f"/projects/{project_id}/archive", archived="0")
    assert "Work" in names(web, include_archived=False)


def test_delete_project_removes_its_lists_but_not_the_inbox(web, owner, seed):
    def make(session):
        project = create_project(session, Actor.human(), "Work")
        create_list(session, Actor.human(), "x", project_id=project.id)
        return project.id, get_inbox(session).id

    project_id, inbox_id = seed(make)

    assert owner.post(f"/projects/{inbox_id}/delete").status_code == 400
    assert owner.post(f"/projects/{project_id}/delete").status_code == 303
    assert "Work" not in names(web)
    assert owner.post("/projects/999/delete").status_code == 404


def test_project_actions_need_csrf_and_login(web, owner):
    assert web.http.post("/projects", data={"name": "x"}).status_code == 403
    web.http.post("/logout", data={"csrf": owner.csrf})
    assert web.http.post("/projects", data={"name": "x", "csrf": owner.csrf}).status_code == 303  # to /login
    assert "x" not in names(web)
```

- [ ] **Step 2: Run to verify failure**

Run: `uv run pytest tests/web/test_web_projects.py -v`
Expected: FAIL (`ModuleNotFoundError: todo_manager.web.forms`).

- [ ] **Step 3: Implement**

`src/todo_manager/web/forms.py`:

```python
from datetime import date

from fastapi.responses import RedirectResponse

from ..domain.actors import Actor
from ..domain.errors import RuleViolation

HUMAN = Actor.human()


def form_date(value: str) -> date | None:
    value = value.strip()
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise RuleViolation(f"Invalid date {value!r}; use YYYY-MM-DD") from None


def see_other(url: str) -> RedirectResponse:
    return RedirectResponse(url, status_code=303)
```

`src/todo_manager/web/templates/_macros.html`:

```html
{% macro button(action, label, confirm=None, fields={}, css="") %}
<form method="post" action="{{ action }}" class="inline"{% if confirm %} onsubmit='return confirm({{ confirm|tojson }})'{% endif %}>
  <input type="hidden" name="csrf" value="{{ csrf }}">
  {% for key, value in fields.items() %}<input type="hidden" name="{{ key }}" value="{{ value }}">{% endfor %}
  <button type="submit" class="{{ css }}">{{ label }}</button>
</form>
{% endmacro %}
```

`src/todo_manager/web/projects_page.py`:

```python
from fastapi import Depends, Form, Request
from sqlalchemy.orm import Session

from ..domain.projects import create_project, delete_project, list_projects, set_archived
from .deps import get_session
from .forms import HUMAN, see_other
from .render import render
from .router import mutating, protected


@protected.get("/projects")
def projects_page(request: Request, session: Session = Depends(get_session)):
    return render(
        request, "projects.html", nav=True, active="projects",
        projects=list_projects(session, include_archived=True),
    )


@mutating.post("/projects")
def projects_create(name: str = Form(...), session: Session = Depends(get_session)):
    create_project(session, HUMAN, name)
    session.commit()
    return see_other("/projects")


@mutating.post("/projects/{project_id}/archive")
def projects_archive(project_id: int, archived: str = Form("1"), session: Session = Depends(get_session)):
    set_archived(session, HUMAN, project_id, archived == "1")
    session.commit()
    return see_other("/projects")


@mutating.post("/projects/{project_id}/delete")
def projects_delete(project_id: int, session: Session = Depends(get_session)):
    delete_project(session, HUMAN, project_id)
    session.commit()
    return see_other("/projects")
```

`src/todo_manager/web/templates/projects.html`:

```html
{% extends "base.html" %}
{% from "_macros.html" import button with context %}
{% block title %}Projects · ToDo Manager{% endblock %}
{% block content %}
<h1>Projects</h1>
<form method="post" action="/projects" class="row">
  <input type="hidden" name="csrf" value="{{ csrf }}">
  <input name="name" placeholder="New Project name" required maxlength="100">
  <button type="submit">Create Project</button>
</form>
<table class="kv wide">
  {% for project in projects %}
  <tr>
    <td>{{ project.name }}{% if project.is_inbox %} <span class="badge">built-in</span>{% endif %}
        {% if project.archived %}<span class="badge deferred">archived</span>{% endif %}</td>
    <td class="meta">{{ project.lists|length }} Lists</td>
    <td class="actions">
      {% if not project.is_inbox %}
        {% if project.archived %}
          {{ button("/projects/%d/archive"|format(project.id), "Unarchive", fields={"archived": "0"}, css="secondary") }}
        {% else %}
          {{ button("/projects/%d/archive"|format(project.id), "Archive", fields={"archived": "1"}, css="secondary") }}
        {% endif %}
        {{ button("/projects/%d/delete"|format(project.id), "Delete", confirm="Delete this Project and all its Lists permanently?", css="danger") }}
      {% endif %}
    </td>
  </tr>
  {% endfor %}
</table>
{% endblock %}
```

`src/todo_manager/web/__init__.py`: add `projects_page` to the route-registering import (`from . import config_page, history, lists, login, overview, projects_page`), add the `DomainError` handler inside `install_web`, with imports `from ..domain.errors import DomainError, NotFoundError, PermissionDenied`:

```python
    @app.exception_handler(DomainError)
    async def domain_error(request: Request, exc: DomainError):
        if isinstance(exc, NotFoundError):
            status = 404
        elif isinstance(exc, PermissionDenied):
            status = 403
        else:
            status = 400
        remaining = getattr(exc, "details", {}).get("remaining_tasks", [])
        return render(request, "error.html", status_code=status, message=str(exc), remaining=remaining)
```

`src/todo_manager/web/templates/base.html`: add `<a href="/projects" class="{{ 'active' if active == 'projects' }}">Projects</a>` to the nav, after History.

`src/todo_manager/web/static/app.css`: append

```css
form.inline { display:inline; }
.actions { display:flex; flex-wrap:wrap; gap:.4rem; align-items:center; margin:.4rem 0; }
button.secondary, a.button.secondary { background:var(--card); color:var(--accent); }
button.danger { background:var(--card); color:var(--warn); border-color:var(--warn); }
a.button { display:inline-block; text-decoration:none; }
.row { display:flex; gap:.5rem; margin:1rem 0; }
form.stack { display:flex; flex-direction:column; gap:.7rem; max-width:640px; margin:1rem 0; }
form.stack label { font-weight:600; }
textarea { font:inherit; padding:.5rem .6rem; border:1px solid var(--line); border-radius:6px; min-height:7rem; }
table.wide { width:100%; } table.wide td { padding:.5rem .5rem .5rem 0; border-bottom:1px solid var(--line); }
.notice { background:#fff6d6; border:1px solid #e8d48a; border-radius:8px; padding:.7rem 1rem; }
code.secret { display:block; padding:.6rem .8rem; background:var(--card); border:1px solid var(--line); border-radius:6px; word-break:break-all; }
```

- [ ] **Step 4: Run the full suite**

Run: `uv run pytest -q`
Expected: all pass. (The last test relies on a signed-out POST with a valid-looking CSRF value: the owner dependency runs first and redirects to `/login`.)

- [ ] **Step 5: Commit**

```bash
git add src tests
git commit -m "feat: add write plumbing, DomainError page and Projects management"
```

---

### Task 4: List forms (create, edit, close, reopen, delete, add Tasks)

**Files:**
- Create: `src/todo_manager/web/list_forms.py`, `src/todo_manager/web/templates/list_new.html`, `list_edit.html`, `list_close.html`
- Modify: `src/todo_manager/web/__init__.py` (import `list_forms` **before** `lists`), `src/todo_manager/web/templates/_list_body.html`, `list_detail.html`, `overview.html`
- Test: `tests/web/test_web_list_forms.py` (new)

**Interfaces:**
- Consumes: `HUMAN`, `form_date`, `see_other` (Task 3), `button` macro, `mutating`, `protected`, `get_session`, `render`, domain functions `create_list`, `update_list`, `complete_list`, `abandon_list`, `reopen_list`, `delete_list`, `get_list`, `list_projects`, `add_tasks`, `TaskDraft`, and `RETROSPECTIVE_TEMPLATE` from `todo_manager.server.workflow`.
- Produces routes: `GET /lists/new?project_id=`, `POST /lists`, `GET /lists/{id}/edit`, `POST /lists/{id}/edit`, `GET /lists/{id}/close`, `POST /lists/{id}/complete`, `POST /lists/{id}/abandon`, `POST /lists/{id}/reopen`, `POST /lists/{id}/delete`, `POST /lists/{id}/tasks`.
- Produces helper `lines(text: str) -> list[str]` in `list_forms.py`: non-blank stripped lines (reused by Task 5? no, Task 5 imports it from here only if needed; it is not needed).

- [ ] **Step 1: Write the failing tests**

Create `tests/web/test_web_list_forms.py`:

```python
from sqlalchemy.orm import Session

from todo_manager.domain.actors import Actor
from todo_manager.domain.lists import TaskDraft, create_list, get_list
from todo_manager.domain.models import List, ListStatus, TaskStatus
from todo_manager.domain.projects import create_project
from todo_manager.domain.tasks import complete_task

HUMAN = Actor.human()


def read(web, fn):
    with Session(web.engine) as session:
        return fn(session)


def make_list(seed, *titles, project=None):
    def run(session):
        project_id = create_project(session, HUMAN, project).id if project else None
        return create_list(session, HUMAN, "L", project_id=project_id, tasks=[TaskDraft(t) for t in titles]).id

    return seed(run)


def test_new_list_form_offers_non_archived_projects(web, owner, seed):
    seed(lambda s: create_project(s, HUMAN, "Work").id)

    html = owner.get("/lists/new").text

    assert 'name="title"' in html and "Inbox" in html and "Work" in html
    assert 'name="tasks"' in html


def test_create_list_with_tasks_one_per_line(web, owner, seed):
    project_id = seed(lambda s: create_project(s, HUMAN, "Work").id)

    response = owner.post(
        "/lists", title=" Plan ", project_id=str(project_id), deadline="2026-12-24",
        brief="why", tasks="one\n\n  two  \n",
    )

    assert response.status_code == 303
    list_id = int(response.headers["location"].rsplit("/", 1)[1])
    lst = read(web, lambda s: get_list(s, list_id))
    assert (lst.title, lst.project_id, lst.brief, lst.created_by) == ("Plan", project_id, "why", "human")
    assert str(lst.deadline) == "2026-12-24"
    assert [t.title for t in lst.tasks] == ["one", "two"]


def test_create_list_with_a_bad_date_or_blank_title_creates_nothing(web, owner, seed):
    project_id = seed(lambda s: create_project(s, HUMAN, "Work").id)

    bad_date = owner.post("/lists", title="x", project_id=str(project_id), deadline="soon")
    blank = owner.post("/lists", title="  ", project_id=str(project_id))

    assert bad_date.status_code == 400 and blank.status_code == 400
    assert read(web, lambda s: s.query(List).count()) == 0


def test_edit_form_is_prefilled_and_post_updates_everything(web, owner, seed):
    list_id = make_list(seed, "a")
    other = seed(lambda s: create_project(s, HUMAN, "Other").id)

    assert 'value="L"' in owner.get(f"/lists/{list_id}/edit").text

    response = owner.post(
        f"/lists/{list_id}/edit", title="New", brief="b", deadline="", retrospective="r", project_id=str(other)
    )

    assert response.status_code == 303 and response.headers["location"] == f"/lists/{list_id}"
    lst = read(web, lambda s: get_list(s, list_id))
    assert (lst.title, lst.brief, lst.retrospective, lst.project_id, lst.deadline) == ("New", "b", "r", other, None)


def test_close_page_has_both_forms(web, owner, seed):
    list_id = make_list(seed, "a")

    html = owner.get(f"/lists/{list_id}/close").text

    assert f'action="/lists/{list_id}/complete"' in html and f'action="/lists/{list_id}/abandon"' in html


def test_complete_is_rejected_while_tasks_are_unfinished(web, owner, seed):
    list_id = make_list(seed, "still open", "also open")

    response = owner.post(f"/lists/{list_id}/complete", retrospective="")

    assert response.status_code == 400
    assert "still open" in response.text and "also open" in response.text
    assert read(web, lambda s: get_list(s, list_id).status) == ListStatus.OPEN


def test_complete_with_and_without_retrospective(web, owner, seed):
    list_id = make_list(seed)  # no Tasks: may be completed directly

    response = owner.post(f"/lists/{list_id}/complete", retrospective="all good")

    assert response.status_code == 303
    lst = read(web, lambda s: get_list(s, list_id))
    assert (lst.status, lst.retrospective, lst.closed_by) == (ListStatus.DONE, "all good", "human")

    other = make_list(seed)
    assert owner.post(f"/lists/{other}/complete", retrospective="").status_code == 303


def test_complete_after_all_tasks_are_done(web, owner, seed):
    def run(session):
        lst = create_list(session, HUMAN, "L", tasks=[TaskDraft("a")])
        complete_task(session, HUMAN, lst.tasks[0].id)
        return lst.id

    list_id = seed(run)

    assert owner.post(f"/lists/{list_id}/complete", retrospective="").status_code == 303
    assert read(web, lambda s: get_list(s, list_id).status) == ListStatus.DONE


def test_abandon_needs_a_reason_and_reopen_restores(web, owner, seed):
    list_id = make_list(seed, "a")

    assert owner.post(f"/lists/{list_id}/abandon", reason="  ").status_code == 400
    assert owner.post(f"/lists/{list_id}/abandon", reason="not needed").status_code == 303
    lst = read(web, lambda s: get_list(s, list_id))
    assert (lst.status, lst.abandon_reason) == (ListStatus.ABANDONED, "not needed")

    assert owner.post(f"/lists/{list_id}/reopen").status_code == 303
    assert read(web, lambda s: get_list(s, list_id).status) == ListStatus.OPEN
    assert owner.post(f"/lists/{list_id}/reopen").status_code == 400  # already open


def test_delete_list_goes_back_to_the_overview(web, owner, seed):
    list_id = make_list(seed, "a")

    response = owner.post(f"/lists/{list_id}/delete")

    assert response.status_code == 303 and response.headers["location"] == "/"
    assert read(web, lambda s: s.get(List, list_id)) is None


def test_add_tasks_appends_and_rejects_closed_lists(web, owner, seed):
    list_id = make_list(seed, "a")

    response = owner.post(f"/lists/{list_id}/tasks", titles="b\n\nc\n")

    assert response.status_code == 303 and response.headers["location"] == f"/lists/{list_id}"
    assert [t.title for t in read(web, lambda s: get_list(s, list_id).tasks)] == ["a", "b", "c"]

    owner.post(f"/lists/{list_id}/abandon", reason="x")
    assert owner.post(f"/lists/{list_id}/tasks", titles="d").status_code == 400
    assert owner.post(f"/lists/{list_id}/tasks", titles="  \n ").status_code == 400


def test_detail_page_shows_state_dependent_controls(web, owner, seed):
    list_id = make_list(seed, "a")

    open_html = owner.get(f"/lists/{list_id}").text
    assert f'href="/lists/{list_id}/edit"' in open_html and f'href="/lists/{list_id}/close"' in open_html
    assert f'action="/lists/{list_id}/reopen"' not in open_html
    assert f'action="/lists/{list_id}/tasks"' in open_html

    owner.post(f"/lists/{list_id}/abandon", reason="x")
    closed_html = owner.get(f"/lists/{list_id}").text
    assert f'action="/lists/{list_id}/reopen"' in closed_html
    assert f'href="/lists/{list_id}/close"' not in closed_html


def test_overview_links_to_new_list(web, owner):
    assert 'href="/lists/new"' in owner.get("/").text


def test_new_is_not_swallowed_by_the_detail_route(web, owner):
    assert owner.get("/lists/new").status_code == 200
```

(`TaskStatus` import above is unused; remove it when writing the file.)

- [ ] **Step 2: Run to verify failure**

Run: `uv run pytest tests/web/test_web_list_forms.py -q`
Expected: FAIL (routes missing).

- [ ] **Step 3: Implement**

`src/todo_manager/web/list_forms.py`:

```python
from fastapi import Depends, Form, HTTPException, Request
from sqlalchemy.orm import Session

from ..domain.errors import NotFoundError
from ..domain.lists import (
    TaskDraft, abandon_list, complete_list, create_list, delete_list, get_list, reopen_list, update_list,
)
from ..domain.projects import list_projects
from ..domain.tasks import add_tasks
from ..server.workflow import RETROSPECTIVE_TEMPLATE
from .deps import get_session
from .forms import HUMAN, form_date, see_other
from .render import render
from .router import mutating, protected


def lines(text: str) -> list[str]:
    return [line.strip() for line in text.splitlines() if line.strip()]


def _list_or_404(session: Session, list_id: int):
    try:
        return get_list(session, list_id)
    except NotFoundError:
        raise HTTPException(status_code=404, detail="Not Found") from None


@protected.get("/lists/new")
def new_list_form(request: Request, project_id: str = "", session: Session = Depends(get_session)):
    projects = list_projects(session)
    selected = int(project_id) if project_id.isdigit() else None
    return render(request, "list_new.html", nav=True, active="overview", projects=projects, selected=selected)


@mutating.post("/lists")
def create(
    title: str = Form(...),
    project_id: int = Form(...),
    deadline: str = Form(""),
    brief: str = Form(""),
    tasks: str = Form(""),
    session: Session = Depends(get_session),
):
    due = form_date(deadline)
    lst = create_list(
        session, HUMAN, title, project_id=project_id, brief=brief, deadline=due,
        tasks=[TaskDraft(t) for t in lines(tasks)],
    )
    session.commit()
    return see_other(f"/lists/{lst.id}")


@protected.get("/lists/{list_id}/edit")
def edit_form(list_id: int, request: Request, session: Session = Depends(get_session)):
    lst = _list_or_404(session, list_id)
    return render(
        request, "list_edit.html", nav=True, active="overview", lst=lst,
        projects=list_projects(session, include_archived=True),
    )


@mutating.post("/lists/{list_id}/edit")
def edit(
    list_id: int,
    title: str = Form(...),
    brief: str = Form(""),
    deadline: str = Form(""),
    retrospective: str = Form(""),
    project_id: int = Form(...),
    session: Session = Depends(get_session),
):
    due = form_date(deadline)
    update_list(
        session, HUMAN, list_id, title=title, brief=brief, deadline=due,
        retrospective=retrospective, project_id=project_id,
    )
    session.commit()
    return see_other(f"/lists/{list_id}")


@protected.get("/lists/{list_id}/close")
def close_form(list_id: int, request: Request, session: Session = Depends(get_session)):
    lst = _list_or_404(session, list_id)
    return render(
        request, "list_close.html", nav=True, active="overview", lst=lst,
        template_hint=RETROSPECTIVE_TEMPLATE,
    )


@mutating.post("/lists/{list_id}/complete")
def complete(list_id: int, retrospective: str = Form(""), session: Session = Depends(get_session)):
    complete_list(session, HUMAN, list_id, retrospective)
    session.commit()
    return see_other(f"/lists/{list_id}")


@mutating.post("/lists/{list_id}/abandon")
def abandon(list_id: int, reason: str = Form(""), session: Session = Depends(get_session)):
    abandon_list(session, HUMAN, list_id, reason)
    session.commit()
    return see_other(f"/lists/{list_id}")


@mutating.post("/lists/{list_id}/reopen")
def reopen(list_id: int, session: Session = Depends(get_session)):
    reopen_list(session, HUMAN, list_id)
    session.commit()
    return see_other(f"/lists/{list_id}")


@mutating.post("/lists/{list_id}/delete")
def delete(list_id: int, session: Session = Depends(get_session)):
    delete_list(session, HUMAN, list_id)
    session.commit()
    return see_other("/")


@mutating.post("/lists/{list_id}/tasks")
def add(list_id: int, titles: str = Form(""), session: Session = Depends(get_session)):
    drafts = [TaskDraft(t) for t in lines(titles)]
    add_tasks(session, HUMAN, list_id, drafts)
    session.commit()
    return see_other(f"/lists/{list_id}")
```

(`add_tasks` raises `RuleViolation("At least one Task is required")` for an empty list, giving the 400 the test expects.)

`src/todo_manager/web/__init__.py`: in `install_web`, change the import to
`from . import config_page, history, list_forms, lists, login, overview, projects_page  # noqa: F401`
(`list_forms` before `lists` is required for route order; this is the alphabetical order too).

`src/todo_manager/web/templates/list_new.html`:

```html
{% extends "base.html" %}
{% block title %}New List · ToDo Manager{% endblock %}
{% block content %}
<h1>New List</h1>
<form method="post" action="/lists" class="stack">
  <input type="hidden" name="csrf" value="{{ csrf }}">
  <label for="title">Title</label>
  <input id="title" name="title" required maxlength="200" autofocus>
  <label for="project_id">Project</label>
  <select id="project_id" name="project_id">
    {% for project in projects %}
    <option value="{{ project.id }}" {{ 'selected' if (selected == project.id) or (selected is none and project.is_inbox) }}>{{ project.name }}</option>
    {% endfor %}
  </select>
  <label for="deadline">Deadline (optional)</label>
  <input id="deadline" name="deadline" type="date">
  <label for="brief">Brief (Markdown, optional)</label>
  <textarea id="brief" name="brief"></textarea>
  <label for="tasks">Tasks (one title per line, optional)</label>
  <textarea id="tasks" name="tasks"></textarea>
  <div class="actions"><button type="submit">Create List</button> <a href="/">Cancel</a></div>
</form>
{% endblock %}
```

`list_edit.html`:

```html
{% extends "base.html" %}
{% block title %}Edit {{ lst.title }} · ToDo Manager{% endblock %}
{% block content %}
<p class="meta"><a href="/lists/{{ lst.id }}">← {{ lst.title }}</a></p>
<h1>Edit List</h1>
<form method="post" action="/lists/{{ lst.id }}/edit" class="stack">
  <input type="hidden" name="csrf" value="{{ csrf }}">
  <label for="title">Title</label>
  <input id="title" name="title" value="{{ lst.title }}" required maxlength="200">
  <label for="project_id">Project</label>
  <select id="project_id" name="project_id">
    {% for project in projects %}
    <option value="{{ project.id }}" {{ 'selected' if project.id == lst.project_id }}>{{ project.name }}{% if project.archived %} (archived){% endif %}</option>
    {% endfor %}
  </select>
  <label for="deadline">Deadline (leave empty for none)</label>
  <input id="deadline" name="deadline" type="date" value="{{ lst.deadline.isoformat() if lst.deadline else '' }}">
  <label for="brief">Brief (Markdown)</label>
  <textarea id="brief" name="brief">{{ lst.brief }}</textarea>
  <label for="retrospective">Retrospective (Markdown)</label>
  <textarea id="retrospective" name="retrospective">{{ lst.retrospective }}</textarea>
  <div class="actions"><button type="submit">Save</button> <a href="/lists/{{ lst.id }}">Cancel</a></div>
</form>
{% endblock %}
```

`list_close.html`:

```html
{% extends "base.html" %}
{% block title %}Close {{ lst.title }} · ToDo Manager{% endblock %}
{% block content %}
<p class="meta"><a href="/lists/{{ lst.id }}">← {{ lst.title }}</a></p>
<h1>Close “{{ lst.title }}”</h1>

<h2>Complete</h2>
<p class="hint">Every Task must be done or deferred. The Retrospective is optional for you; Agents must write one.</p>
<form method="post" action="/lists/{{ lst.id }}/complete" class="stack">
  <input type="hidden" name="csrf" value="{{ csrf }}">
  <label for="retrospective">Retrospective (Markdown)</label>
  <textarea id="retrospective" name="retrospective" placeholder="{{ template_hint }}">{{ lst.retrospective }}</textarea>
  <div><button type="submit">Mark as done</button></div>
</form>

<h2>Abandon</h2>
<form method="post" action="/lists/{{ lst.id }}/abandon" class="stack">
  <input type="hidden" name="csrf" value="{{ csrf }}">
  <label for="reason">Reason</label>
  <input id="reason" name="reason" required>
  <div><button type="submit" class="danger">Abandon List</button></div>
</form>
{% endblock %}
```

`overview.html`: change the heading line to
`<div class="actions"><h1>Overview</h1> <a class="button" href="/lists/new">New List</a></div>`.

`_list_body.html`: add the macro import and toolbar at the very top of the file (before the `{% set p ... %}` lines):

```html
{% from "_macros.html" import button with context %}
<div class="actions">
  <a class="button secondary" href="/lists/{{ lst.id }}/edit">Edit</a>
  {% if lst.status == 'open' %}
    <a class="button secondary" href="/lists/{{ lst.id }}/close">Close…</a>
  {% else %}
    {{ button("/lists/%d/reopen"|format(lst.id), "Reopen", css="secondary") }}
  {% endif %}
  {{ button("/lists/%d/delete"|format(lst.id), "Delete", confirm="Delete this List and its Tasks permanently?", css="danger") }}
</div>
```

`list_detail.html`: after the `#list-body` div (still inside `content`), add:

```html
<h2>Add Tasks</h2>
<form method="post" action="/lists/{{ lst.id }}/tasks" class="stack">
  <input type="hidden" name="csrf" value="{{ csrf }}">
  <textarea name="titles" placeholder="One Task title per line" required></textarea>
  <div><button type="submit">Add</button></div>
</form>
```

(The form sits outside the polled fragment on purpose.)

- [ ] **Step 4: Run the full suite**

Run: `uv run pytest -q`
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add src tests
git commit -m "feat: add List create/edit/close/reopen/delete and add-Tasks forms"
```

---

### Task 5: Task actions and Task page

**Files:**
- Create: `src/todo_manager/web/task_forms.py`, `src/todo_manager/web/templates/task_page.html`
- Modify: `src/todo_manager/web/__init__.py` (register `task_forms`), `src/todo_manager/web/templates/_list_body.html`
- Test: `tests/web/test_web_task_forms.py` (new)

**Interfaces:**
- Consumes: Task 3 plumbing, domain `get_task`, `start_task`, `complete_task`, `reopen_task`, `defer_task`, `update_task`, `move_task`, `reorder_task`, `delete_task`, `query_lists`.
- Produces routes: `GET /tasks/{id}`, `POST /tasks/{id}/start|complete|reopen|up|down|defer|edit|move|delete`. All answer 303 to the page of the List the Task is in **after** the action (for `move`: the target List; for `delete`: the List it was in).
- Position rule: `up` calls `reorder_task(position=task.position - 1)`, `down` calls `reorder_task(position=task.position + 1)` (positions are 0-based and clamped by the service).

- [ ] **Step 1: Write the failing tests**

Create `tests/web/test_web_task_forms.py`:

```python
from sqlalchemy.orm import Session

from todo_manager.domain.actors import Actor
from todo_manager.domain.lists import TaskDraft, create_list, get_list
from todo_manager.domain.models import Task, TaskStatus
from todo_manager.domain.tasks import get_task

HUMAN = Actor.human()


def read(web, fn):
    with Session(web.engine) as session:
        return fn(session)


def setup(seed, *titles):
    def run(session):
        lst = create_list(session, HUMAN, "L", tasks=[TaskDraft(t) for t in titles])
        return lst.id, [t.id for t in lst.tasks]

    return seed(run)


def test_start_complete_and_reopen(web, owner, seed):
    list_id, (task_id,) = setup(seed, "a")

    response = owner.post(f"/tasks/{task_id}/start")
    assert response.status_code == 303 and response.headers["location"] == f"/lists/{list_id}"
    task = read(web, lambda s: get_task(s, task_id))
    assert (task.status, task.assignee) == (TaskStatus.IN_PROGRESS, "human")

    owner.post(f"/tasks/{task_id}/complete", retrospective="learned")
    task = read(web, lambda s: get_task(s, task_id))
    assert (task.status, task.retrospective, task.completed_by) == (TaskStatus.DONE, "learned", "human")

    owner.post(f"/tasks/{task_id}/reopen")
    assert read(web, lambda s: get_task(s, task_id).status) == TaskStatus.OPEN


def test_complete_without_a_retrospective_is_fine(web, owner, seed):
    _, (task_id,) = setup(seed, "a")

    assert owner.post(f"/tasks/{task_id}/complete").status_code == 303
    assert read(web, lambda s: get_task(s, task_id).status) == TaskStatus.DONE


def test_defer_requires_a_reason(web, owner, seed):
    _, (task_id,) = setup(seed, "a")

    assert owner.post(f"/tasks/{task_id}/defer", reason=" ").status_code == 400
    assert owner.post(f"/tasks/{task_id}/defer", reason="later").status_code == 303
    task = read(web, lambda s: get_task(s, task_id))
    assert (task.status, task.defer_reason) == (TaskStatus.DEFERRED, "later")


def test_move_up_and_down(web, owner, seed):
    list_id, (a, b, c) = setup(seed, "a", "b", "c")

    owner.post(f"/tasks/{c}/up")
    assert [t.title for t in read(web, lambda s: get_list(s, list_id).tasks)] == ["a", "c", "b"]

    owner.post(f"/tasks/{a}/down")
    assert [t.title for t in read(web, lambda s: get_list(s, list_id).tasks)] == ["c", "a", "b"]


def test_edit_task(web, owner, seed):
    list_id, (task_id,) = setup(seed, "a")

    response = owner.post(
        f"/tasks/{task_id}/edit", title="A2", brief="b", deadline="2026-12-31", retrospective="r"
    )

    assert response.status_code == 303 and response.headers["location"] == f"/lists/{list_id}"
    task = read(web, lambda s: get_task(s, task_id))
    assert (task.title, task.brief, task.retrospective, str(task.deadline)) == ("A2", "b", "r", "2026-12-31")

    owner.post(f"/tasks/{task_id}/edit", title="A2", brief="", deadline="", retrospective="")
    assert read(web, lambda s: get_task(s, task_id).deadline) is None


def test_move_to_another_list(web, owner, seed):
    list_id, (task_id,) = setup(seed, "a")
    other_id, _ = setup(seed, "z")

    response = owner.post(f"/tasks/{task_id}/move", target_list_id=str(other_id))

    assert response.status_code == 303 and response.headers["location"] == f"/lists/{other_id}"
    assert read(web, lambda s: get_task(s, task_id).list_id) == other_id
    assert owner.post(f"/tasks/{task_id}/move", target_list_id=str(other_id)).status_code == 400  # same list


def test_delete_task_even_in_a_closed_list(web, owner, seed):
    list_id, (task_id,) = setup(seed, "a")
    owner.post(f"/lists/{list_id}/abandon", reason="x")

    response = owner.post(f"/tasks/{task_id}/delete")

    assert response.status_code == 303 and response.headers["location"] == f"/lists/{list_id}"
    assert read(web, lambda s: s.get(Task, task_id)) is None


def test_unknown_task_is_404(web, owner):
    assert owner.post("/tasks/999/start").status_code == 404
    assert owner.get("/tasks/999").status_code == 404


def test_task_page_shows_every_action_form(web, owner, seed):
    list_id, (task_id,) = setup(seed, "a")
    setup(seed, "z")

    html = owner.get(f"/tasks/{task_id}").text

    for action in ("edit", "complete", "defer", "move", "delete"):
        assert f'action="/tasks/{task_id}/{action}"' in html
    assert "Move to" in html


def test_list_body_has_quick_actions_for_open_lists_only(web, owner, seed):
    list_id, (first, second) = setup(seed, "a", "b")

    html = owner.get(f"/fragments/lists/{list_id}").text
    assert f'action="/tasks/{first}/start"' in html and f'action="/tasks/{first}/complete"' in html
    assert f'action="/tasks/{first}/up"' not in html and f'action="/tasks/{first}/down"' in html
    assert f'action="/tasks/{second}/up"' in html and f'action="/tasks/{second}/down"' not in html
    assert f'href="/tasks/{first}"' in html

    owner.post(f"/lists/{list_id}/abandon", reason="x")
    closed = owner.get(f"/fragments/lists/{list_id}").text
    assert f'action="/tasks/{first}/start"' not in closed
    assert f'href="/tasks/{first}"' in closed
```

- [ ] **Step 2: Run to verify failure**

Run: `uv run pytest tests/web/test_web_task_forms.py -q`
Expected: FAIL (routes missing).

- [ ] **Step 3: Implement**

`src/todo_manager/web/task_forms.py`:

```python
from fastapi import Depends, Form, Request
from sqlalchemy.orm import Session

from ..domain.lists import query_lists
from ..domain.models import ListStatus
from ..domain.tasks import (
    complete_task, defer_task, delete_task, get_task, move_task, reopen_task, reorder_task, start_task, update_task,
)
from .deps import get_session
from .forms import HUMAN, form_date, see_other
from .render import render
from .router import mutating, protected


@protected.get("/tasks/{task_id}")
def task_page(task_id: int, request: Request, session: Session = Depends(get_session)):
    task = get_task(session, task_id)
    targets = [lst for lst in query_lists(session, status=ListStatus.OPEN) if lst.id != task.list_id]
    return render(request, "task_page.html", nav=True, active="overview", task=task, targets=targets)


def _done(session: Session, list_id: int):
    session.commit()
    return see_other(f"/lists/{list_id}")


@mutating.post("/tasks/{task_id}/start")
def start(task_id: int, session: Session = Depends(get_session)):
    task = start_task(session, HUMAN, task_id)
    return _done(session, task.list_id)


@mutating.post("/tasks/{task_id}/complete")
def complete(task_id: int, retrospective: str = Form(""), session: Session = Depends(get_session)):
    task = complete_task(session, HUMAN, task_id, retrospective)
    return _done(session, task.list_id)


@mutating.post("/tasks/{task_id}/reopen")
def reopen(task_id: int, session: Session = Depends(get_session)):
    task = reopen_task(session, HUMAN, task_id)
    return _done(session, task.list_id)


@mutating.post("/tasks/{task_id}/defer")
def defer(task_id: int, reason: str = Form(""), session: Session = Depends(get_session)):
    task = defer_task(session, HUMAN, task_id, reason)
    return _done(session, task.list_id)


@mutating.post("/tasks/{task_id}/up")
def up(task_id: int, session: Session = Depends(get_session)):
    task = get_task(session, task_id)
    reorder_task(session, HUMAN, task_id, task.position - 1)
    return _done(session, task.list_id)


@mutating.post("/tasks/{task_id}/down")
def down(task_id: int, session: Session = Depends(get_session)):
    task = get_task(session, task_id)
    reorder_task(session, HUMAN, task_id, task.position + 1)
    return _done(session, task.list_id)


@mutating.post("/tasks/{task_id}/edit")
def edit(
    task_id: int,
    title: str = Form(...),
    brief: str = Form(""),
    deadline: str = Form(""),
    retrospective: str = Form(""),
    session: Session = Depends(get_session),
):
    due = form_date(deadline)
    task = update_task(session, HUMAN, task_id, title=title, brief=brief, deadline=due, retrospective=retrospective)
    return _done(session, task.list_id)


@mutating.post("/tasks/{task_id}/move")
def move(task_id: int, target_list_id: int = Form(...), session: Session = Depends(get_session)):
    task = move_task(session, HUMAN, task_id, target_list_id)
    return _done(session, task.list_id)


@mutating.post("/tasks/{task_id}/delete")
def delete(task_id: int, session: Session = Depends(get_session)):
    list_id = get_task(session, task_id).list_id
    delete_task(session, HUMAN, task_id)
    return _done(session, list_id)
```

Note for the implementer: `reorder_task` in the domain reads `task.position` before renumbering, and `up`/`down` read it before calling, so the computed position is correct. The `Task` model's List foreign key attribute is `list_id` (used in the domain's `delete_list`); `task.parent_list` is the relationship. If `task.list_id` is not the right attribute name, use `task.parent_list.id`.

`src/todo_manager/web/templates/task_page.html`:

```html
{% extends "base.html" %}
{% block title %}{{ task.title }} · ToDo Manager{% endblock %}
{% block content %}
<p class="meta"><a href="/lists/{{ task.parent_list.id }}">← {{ task.parent_list.title }}</a></p>
<h1>{{ task.title }}</h1>
<p class="meta"><span class="badge {{ task.status }}">{{ task.status|replace('_', ' ') }}</span> · created by {{ task.created_by }}
  {% if task.status == 'deferred' %} · Deferred: {{ task.defer_reason }}{% endif %}</p>

<h2>Edit</h2>
<form method="post" action="/tasks/{{ task.id }}/edit" class="stack">
  <input type="hidden" name="csrf" value="{{ csrf }}">
  <label for="title">Title</label>
  <input id="title" name="title" value="{{ task.title }}" required maxlength="200">
  <label for="deadline">Deadline (leave empty for none)</label>
  <input id="deadline" name="deadline" type="date" value="{{ task.deadline.isoformat() if task.deadline else '' }}">
  <label for="brief">Brief (Markdown)</label>
  <textarea id="brief" name="brief">{{ task.brief }}</textarea>
  <label for="retrospective">Retrospective (Markdown)</label>
  <textarea id="retrospective" name="retrospective">{{ task.retrospective }}</textarea>
  <div><button type="submit">Save</button></div>
</form>

<h2>Complete with a Retrospective</h2>
<form method="post" action="/tasks/{{ task.id }}/complete" class="stack">
  <input type="hidden" name="csrf" value="{{ csrf }}">
  <textarea name="retrospective" placeholder="What did you learn? (optional)"></textarea>
  <div><button type="submit">Mark as done</button></div>
</form>

<h2>Defer</h2>
<form method="post" action="/tasks/{{ task.id }}/defer" class="stack">
  <input type="hidden" name="csrf" value="{{ csrf }}">
  <label for="reason">Reason</label>
  <input id="reason" name="reason" required>
  <div><button type="submit" class="secondary">Defer Task</button></div>
</form>

<h2>Move to another List</h2>
<form method="post" action="/tasks/{{ task.id }}/move" class="stack">
  <input type="hidden" name="csrf" value="{{ csrf }}">
  <label for="target_list_id">Move to</label>
  <select id="target_list_id" name="target_list_id" required>
    {% for target in targets %}<option value="{{ target.id }}">{{ target.project.name }} / {{ target.title }}</option>{% endfor %}
  </select>
  <div><button type="submit" class="secondary" {{ 'disabled' if not targets }}>Move</button></div>
</form>

<h2>Delete</h2>
<form method="post" action="/tasks/{{ task.id }}/delete" onsubmit='return confirm("Delete this Task permanently?")'>
  <input type="hidden" name="csrf" value="{{ csrf }}">
  <button type="submit" class="danger">Delete Task</button>
</form>
{% endblock %}
```

`src/todo_manager/web/__init__.py`: add `task_forms` to the route-registering import (keep alphabetical: `..., projects_page, task_forms`).

`src/todo_manager/web/templates/_list_body.html`: inside the Tasks loop, at the end of the `<li>` (after the Retrospective line), add:

```html
    <div class="actions">
      {% if lst.status == 'open' %}
        {% if task.status == 'open' %}{{ button("/tasks/%d/start"|format(task.id), "Start", css="secondary") }}{% endif %}
        {% if task.status == 'open' or task.status == 'in_progress' %}
          {{ button("/tasks/%d/complete"|format(task.id), "Done") }}
        {% else %}
          {{ button("/tasks/%d/reopen"|format(task.id), "Reopen", css="secondary") }}
        {% endif %}
        {% if not loop.first %}{{ button("/tasks/%d/up"|format(task.id), "↑", css="secondary") }}{% endif %}
        {% if not loop.last %}{{ button("/tasks/%d/down"|format(task.id), "↓", css="secondary") }}{% endif %}
      {% endif %}
      <a href="/tasks/{{ task.id }}">Details…</a>
    </div>
```

(The `button` macro is already imported at the top of `_list_body.html` from Task 4.)

- [ ] **Step 4: Run the full suite**

Run: `uv run pytest -q`
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add src tests
git commit -m "feat: add Task quick actions and Task page"
```

---

### Task 6: Tokens page (issue and revoke)

**Files:**
- Create: `src/todo_manager/web/tokens_page.py`, `src/todo_manager/web/templates/tokens.html`, `src/todo_manager/web/templates/token_issued.html`
- Modify: `src/todo_manager/web/__init__.py` (register `tokens_page`), `src/todo_manager/web/templates/base.html` (nav link "Tokens")
- Test: `tests/web/test_web_tokens.py` (new)

**Interfaces:**
- Consumes: Task 3 plumbing; `issue_agent_token(session, name) -> (row, plaintext)`, `list_agent_tokens`, `revoke_agent_token`.
- Produces: `GET /tokens`, `POST /tokens` (renders `token_issued.html` with the plaintext **in the response body**, `Cache-Control: no-store`, status 200, no redirect), `POST /tokens/{id}/revoke`.
- Plan 5 extends `token_issued.html` with the setup snippets; keep the plaintext in the variable `token` and the name in `name`.

- [ ] **Step 1: Write the failing tests**

Create `tests/web/test_web_tokens.py`:

```python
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
```

- [ ] **Step 2: Run to verify failure**

Run: `uv run pytest tests/web/test_web_tokens.py -q`
Expected: FAIL (routes missing).

- [ ] **Step 3: Implement**

`src/todo_manager/web/tokens_page.py`:

```python
from fastapi import Depends, Form, Request
from sqlalchemy.orm import Session

from ..domain.tokens import issue_agent_token, list_agent_tokens, revoke_agent_token
from .deps import get_session
from .forms import see_other
from .render import render
from .router import mutating, protected


@protected.get("/tokens")
def tokens_page(request: Request, session: Session = Depends(get_session)):
    return render(request, "tokens.html", nav=True, active="tokens", tokens=list_agent_tokens(session))


@mutating.post("/tokens")
def issue(request: Request, name: str = Form(...), session: Session = Depends(get_session)):
    row, plaintext = issue_agent_token(session, name)
    session.commit()
    response = render(request, "token_issued.html", nav=True, active="tokens", name=row.name, token=plaintext)
    response.headers["Cache-Control"] = "no-store"
    return response


@mutating.post("/tokens/{token_id}/revoke")
def revoke(token_id: int, session: Session = Depends(get_session)):
    revoke_agent_token(session, token_id)
    session.commit()
    return see_other("/tokens")
```

`src/todo_manager/web/templates/tokens.html`:

```html
{% extends "base.html" %}
{% from "_macros.html" import button with context %}
{% block title %}Tokens · ToDo Manager{% endblock %}
{% block content %}
<h1>Agent Tokens</h1>
<p class="hint">Each Agent gets its own token. The name you choose is what appears as <code>agent:&lt;name&gt;</code> in every Activity.</p>
<form method="post" action="/tokens" class="row">
  <input type="hidden" name="csrf" value="{{ csrf }}">
  <input name="name" placeholder="Agent name, e.g. claude-laptop" required maxlength="100">
  <button type="submit">Issue token</button>
</form>
<table class="kv wide">
  <tr><th>Name</th><th>Created</th><th>Last used</th><th></th></tr>
  {% for token in tokens %}
  <tr>
    <td>{{ token.name }}</td>
    <td class="meta">{{ token.created_at|localtime }}</td>
    <td class="meta">{{ token.last_used_at|localtime if token.last_used_at else 'never' }}</td>
    <td class="actions">
      {% if token.revoked_at %}<span class="badge deferred">revoked {{ token.revoked_at|localtime }}</span>
      {% else %}{{ button("/tokens/%d/revoke"|format(token.id), "Revoke", confirm="Revoke this token? The Agent will lose access immediately.", css="danger") }}{% endif %}
    </td>
  </tr>
  {% else %}
  <tr><td colspan="4" class="empty">No tokens yet.</td></tr>
  {% endfor %}
</table>
{% endblock %}
```

`src/todo_manager/web/templates/token_issued.html`:

```html
{% extends "base.html" %}
{% block title %}Token issued · ToDo Manager{% endblock %}
{% block content %}
<h1>Token issued for “{{ name }}”</h1>
<p class="notice">Copy this token now. It is stored only as a hash and <strong>cannot be shown again</strong>.</p>
<code class="secret">{{ token }}</code>
<p class="hint">Use it as a Bearer token for the MCP endpoint <code>/mcp</code>.</p>
<p><a href="/tokens">Back to tokens</a></p>
{% endblock %}
```

`src/todo_manager/web/__init__.py`: add `tokens_page` to the route-registering import. `src/todo_manager/web/templates/base.html`: add `<a href="/tokens" class="{{ 'active' if active == 'tokens' }}">Tokens</a>` after the Projects link.

- [ ] **Step 4: Run the full suite**

Run: `uv run pytest -q`
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add src tests
git commit -m "feat: add Tokens page to issue and revoke Agent Tokens"
```

---

### Task 7: Spec check and end-to-end smoke test

**Files:**
- Test: `tests/web/test_web_end_to_end.py` (new)
- Modify: only what the checks below prove wrong.

- [ ] **Step 1: Write the end-to-end test**

Create `tests/web/test_web_end_to_end.py` (one test, a realistic Human flow through forms only, followed by an Agent seeing and reacting to it):

```python
from sqlalchemy.orm import Session

from todo_manager.domain.lists import get_list


def test_human_flow_through_the_forms(web, owner):
    owner.post("/projects", name="Home")
    new_page = owner.get("/lists/new").text
    assert "Home" in new_page

    with Session(web.engine) as session:
        from todo_manager.domain.projects import list_projects

        home = next(p for p in list_projects(session) if p.name == "Home")

    created = owner.post("/lists", title="Tidy up", project_id=str(home.id), tasks="vacuum\ndishes")
    list_url = created.headers["location"]
    list_id = int(list_url.rsplit("/", 1)[1])
    assert "vacuum" in owner.get(list_url).text and "Home" in owner.get("/").text

    with Session(web.engine) as session:
        vacuum, dishes = [t.id for t in get_list(session, list_id).tasks]

    owner.post(f"/tasks/{vacuum}/start")
    owner.post(f"/tasks/{vacuum}/complete", retrospective="done quickly")
    assert owner.post(f"/lists/{list_id}/complete", retrospective="").status_code == 400  # dishes unfinished
    owner.post(f"/tasks/{dishes}/defer", reason="no soap")
    assert owner.post(f"/lists/{list_id}/complete", retrospective="Tidy enough").status_code == 303

    history = owner.get("/history").text
    assert "Tidy up" in history
    detail = owner.get(list_url).text
    assert "Tidy enough" in detail and "done quickly" in detail and "no soap" in detail
    assert "human" in detail  # Activity shows the Human as the Actor

    token_page = owner.post("/tokens", name="claude")
    assert token_page.status_code == 200
    assert owner.post("/logout").status_code == 303
    assert web.http.get("/").status_code == 303
```

- [ ] **Step 2: Run it and the full suite**

Run: `uv run pytest -q` and `uv run pytest -q -W error::ResourceWarning`
Expected: all pass. Fix any failure at the cause (do not weaken the test).

- [ ] **Step 3: Spec coverage check**

Walk through `docs/spec.md` sections "Structure and status", "Content" and "Web UI" and confirm by reading the code or by a quick request that each of these is true; fix what is not:

1. A Human can: create a Project; archive/unarchive/delete it; create a List with Tasks; edit Brief/Deadline/Retrospective/Project of a List; close it (done or abandoned with a reason); reopen; delete a List; add, edit, start, complete, defer, reopen, reorder, move and delete Tasks (including deleting Tasks of a closed List).
2. The Human may complete a List without a Retrospective; the "complete with unfinished Tasks" error lists the remaining Tasks by title.
3. All forms carry the CSRF field; no `GET` route changes state (`rg "protected.get" src/todo_manager/web` should show only read routes).
4. Tokens: issue shows the plaintext once, revoke is immediate. The setup-guide snippets are plan 5 and are not expected yet.

- [ ] **Step 4: Manual smoke test against a real server**

Start `uv run todo-manager serve --data-dir <fresh temp dir> --port <free port>` in the background (note the printed Owner Token), then using `httpx.Client(follow_redirects=False)` in a throwaway script outside the repo: sign in; fetch `/config` and extract the `csrf` hidden value; `POST /projects` with and without it (expect 303 and 403); create a List via `POST /lists`; check `GET /lists/{id}` is 200; issue a token via `POST /tokens`, then call `POST /mcp` with that token as `Authorization: Bearer ...` and `Accept: application/json, text/event-stream` (any non-401 response is enough); revoke it and call again (expect 401). Stop the server **and its child python process** (on Windows, kill by port, not just the `uv` launcher), confirm the port is free, and delete the temp data dir and script.

- [ ] **Step 5: Commit**

```bash
git add tests src
git commit -m "test: add Human end-to-end flow through the web forms"
```

---

## Self-Review Notes

- Spec coverage: Structure/status actions (Tasks 3-5), Content/Retrospective for Human (Task 4 close page, Task 5 task page), Tokens page issue/revoke (Task 6; the setup-guide snippets and the "Issue leads to the guide" flow are plan 5), Auth hardening from the ADR/read-side review (Tasks 1-2).
- Types used across tasks: `HUMAN`, `form_date`, `see_other` (Task 3, used in 4-6); `button` macro (Task 3, used in 4-6); `owner` fixture (Task 2, used in 3-7); `mutating`/`protected` (Task 2); `csrf` template variable (Task 2).
- Known limits kept out on purpose (YAGNI): no Activity for project/token changes, no pagination, no rate limiting on login, `last_used_at` write throttling and MCP capability trimming stay in the server carry-over list.
