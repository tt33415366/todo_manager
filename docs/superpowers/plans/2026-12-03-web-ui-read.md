# Web UI (read side) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Give the Human a server-rendered web UI to sign in with the Owner Token and *look at* the system: an overview of open Lists, a List detail page, a history timeline, and a read-only Config page, all auto-refreshing.

**Architecture:** A `todo_manager.web` package adds Jinja2 pages and HTMX fragments to the existing FastAPI app. Routes are registered in `create_app` *before* the catch-all MCP mount. Pages are guarded by an Owner Token cookie (`protected` router); data comes from new read-only query helpers in `domain/queries.py` that eager-load Tasks and Projects. Agent-written Markdown is rendered with raw HTML disabled. Write actions (forms, Tokens page) are plan 4; the setup guide is plan 5.

**Tech Stack:** Python >=3.11, FastAPI + Starlette templating, Jinja2, `markdown-it-py`, `python-multipart` (login form), vendored `htmx.min.js` (no CDN), hand-written CSS.

## Roadmap

Plan 3 of 5. Plans 1 (core domain) and 2 (server and MCP) are complete. After this plan: **4. Web UI write side** (Human forms for Projects/Lists/Tasks, Tokens page), **5. Setup guide** (address picker, per-client snippets, issue-and-fill token flow).

## Global Constraints

- New dependencies in this plan, nothing else: `jinja2>=3.1`, `python-multipart>=0.0.9`, `markdown-it-py>=3`.
- Server-rendered HTML with Jinja2 + HTMX; no JavaScript build step; HTMX is vendored at `src/todo_manager/web/static/htmx.min.js` (v2.0.4) and served at `/static/htmx.min.js`; no external network resources.
- Use the vocabulary in `CONTEXT.md` in all visible text and identifiers: Project, List, Task, Brief, Retrospective, Deferred, Abandoned, Overdue, Progress, Agent, Human. Never "todo list", "item", "description".
- Authentication: the Human signs in once with the Owner Token; a cookie keeps the session. The cookie value is `sha256("session:" + stored owner token hash)`, so resetting the Owner Token invalidates every session. Cookie: `HttpOnly`, `SameSite=Lax`, `Secure` only when the request scheme is https, max age 30 days.
- All pages except `/login`, `/logout`, `/static/*` and `/healthz` require the cookie. Unauthenticated browser requests redirect (303) to `/login?next=<path>`; HTMX requests get `401` plus an `HX-Redirect: /login` header. The `next` value is only honoured when it is a local path (starts with `/`, not `//`, no backslash).
- Overview: `open` Lists only, grouped by Project (Inbox first, then by name), archived Projects hidden. Within a group sorted by Deadline ascending, no-Deadline last (so Overdue Lists come first). Each card shows Progress (`done/counted`, plus `· N deferred` when N>0; "No Tasks" for a List without Tasks), Deadline with an Overdue marker, and each `in_progress` Task with its assignee.
- History: `done` and `abandoned` Lists grouped by local completion day, newest first, with year/month headers at boundaries; `abandoned` Lists are greyed and show their reason and can be hidden with `abandoned=0`; filterable by Project.
- Overdue = unfinished (`open` / `in_progress`) with a Deadline before today's date. "Today", History grouping and displayed times use `app.state.display_tz` (default `None` = the server's local time zone). Stored timestamps are naive UTC.
- Markdown (Brief, Retrospective) is rendered with `MarkdownIt("commonmark", {"html": False})`; every other value is autoescaped by Jinja. Agent-written content must never produce executable HTML.
- Polling: overview and List detail refresh via HTMX every `settings.poll_interval_seconds` and swap only their content area.
- Tests may use any time zone assumptions only through `app.state.display_tz` (set it to `datetime.timezone.utc` in tests). Do not use `-W error`.
- Code, comments and commit messages in English.

## File Structure

```
pyproject.toml                         # modify: dependencies
src/todo_manager/
  domain/queries.py                    # is_overdue, to_local, local_day, today_local, overview, history
  server/
    app.py                             # modify: docs off, McpOnly, templates, install_web
  web/
    __init__.py                        # install_web(app)
    render.py                          # templates env, markdown + localtime filters, render()
    session.py                         # COOKIE, MAX_AGE, session_value, is_owner
    deps.py                            # LoginRequired, get_session, require_owner
    router.py                          # public / protected APIRouters
    login.py                           # /login, /logout
    overview.py                        # /, /fragments/overview
    lists.py                           # /lists/{id}, /fragments/lists/{id}
    history.py                         # /history
    config_page.py                     # /config
    static/app.css, static/htmx.min.js
    templates/base.html, login.html, error.html,
              overview.html, _overview.html,
              list_detail.html, _list_body.html,
              history.html, config.html
tests/
  domain/test_queries.py
  web/conftest.py
  web/test_web_plumbing.py
  web/test_web_login.py
  web/test_web_overview.py
  web/test_web_lists.py
  web/test_web_history.py
  web/test_web_config.py
```

Existing code this plan relies on (do not modify unless a task says so): `domain.models`, `domain.lists` (`progress`), `domain.activity.for_list`, `domain.tokens` (`OWNER_TOKEN_KEY`, `verify_owner_token`, `ensure_owner_token`, `reset_owner_token`), `config.Settings`, `server.app.create_app`, `server.auth.AgentAuthMiddleware`.

---

### Task 1: Read-only query helpers

**Files:**
- Create: `src/todo_manager/domain/queries.py`
- Test: `tests/domain/test_queries.py`

**Interfaces:**
- Produces:
  - `is_overdue(deadline: date | None, status: str, today: date) -> bool`
  - `to_local(moment: datetime, tz: tzinfo | None = None) -> datetime` — `moment` is naive UTC; `tz=None` means the server's local zone
  - `local_day(moment: datetime, tz: tzinfo | None = None) -> date`
  - `today_local(tz: tzinfo | None = None) -> date`
  - `@dataclass(frozen=True) ProjectGroup(project: Project, lists: list[List])`
  - `overview(session) -> list[ProjectGroup]` — open Lists of non-archived Projects, Tasks and Project eager-loaded
  - `@dataclass(frozen=True) HistoryDay(day: date, lists: list[List])`
  - `history(session, *, project_id: int | None = None, include_abandoned: bool = True, tz: tzinfo | None = None) -> list[HistoryDay]` — newest day first, newest closed first within a day

- [ ] **Step 1: Write the failing tests `tests/domain/test_queries.py`**

```python
from datetime import UTC, date, datetime, timedelta, timezone

from todo_manager.domain.lists import TaskDraft, abandon_list, complete_list, create_list
from todo_manager.domain.projects import create_project, set_archived
from todo_manager.domain.queries import (
    history,
    is_overdue,
    local_day,
    overview,
    to_local,
    today_local,
)

PLUS8 = timezone(timedelta(hours=8))


def test_is_overdue_needs_a_past_deadline_and_unfinished_status():
    today = date(2026, 12, 3)

    assert is_overdue(date(2026, 12, 2), "open", today)
    assert is_overdue(date(2026, 12, 2), "in_progress", today)
    assert not is_overdue(date(2026, 12, 3), "open", today)
    assert not is_overdue(None, "open", today)
    for finished in ("done", "deferred", "abandoned"):
        assert not is_overdue(date(2026, 1, 1), finished, today)


def test_time_helpers_convert_naive_utc():
    moment = datetime(2026, 12, 2, 23, 30)

    assert to_local(moment, PLUS8) == datetime(2026, 12, 3, 7, 30, tzinfo=PLUS8)
    assert local_day(moment, PLUS8) == date(2026, 12, 3)
    assert local_day(moment, UTC) == date(2026, 12, 2)
    assert today_local(UTC) == datetime.now(UTC).date()


def test_overview_groups_by_project_and_sorts_by_deadline(session, human):
    work = create_project(session, human, "Work")
    archived = create_project(session, human, "Old")
    late = create_list(session, human, "late", project_id=work.id, deadline=date(2026, 12, 20))
    early = create_list(session, human, "early", project_id=work.id, deadline=date(2026, 12, 1))
    none = create_list(session, human, "none", project_id=work.id)
    inbox = create_list(session, human, "inbox")
    finished = create_list(session, human, "finished", project_id=work.id)
    complete_list(session, human, finished.id)
    hidden = create_list(session, human, "hidden", project_id=archived.id)
    set_archived(session, human, archived.id, True)

    groups = overview(session)

    assert [g.project.name for g in groups] == ["Inbox", "Work"]
    assert [lst.id for lst in groups[0].lists] == [inbox.id]
    assert [lst.id for lst in groups[1].lists] == [early.id, late.id, none.id]
    assert hidden.id not in [lst.id for g in groups for lst in g.lists]


def _close_at(session, lst, moment):
    lst.closed_at = moment
    session.flush()


def test_history_groups_by_local_day_newest_first(session, human):
    work = create_project(session, human, "Work")
    a = create_list(session, human, "a", project_id=work.id)
    b = create_list(session, human, "b")
    c = create_list(session, human, "c")
    complete_list(session, human, a.id)
    complete_list(session, human, b.id)
    abandon_list(session, human, c.id, "not needed")
    _close_at(session, a, datetime(2026, 12, 2, 23, 30))  # 2026-12-03 07:30 at UTC+8
    _close_at(session, b, datetime(2026, 12, 3, 1, 0))  # 2026-12-03 09:00 at UTC+8
    _close_at(session, c, datetime(2026, 11, 20, 12, 0))

    days = history(session, tz=PLUS8)

    assert [d.day for d in days] == [date(2026, 12, 3), date(2026, 11, 20)]
    assert [lst.title for lst in days[0].lists] == ["b", "a"]
    assert [lst.title for lst in days[1].lists] == ["c"]


def test_history_filters_by_project_and_hides_abandoned_on_request(session, human):
    work = create_project(session, human, "Work")
    done = create_list(session, human, "done", project_id=work.id)
    gone = create_list(session, human, "gone", project_id=work.id)
    other = create_list(session, human, "other")
    complete_list(session, human, done.id)
    abandon_list(session, human, gone.id, "no")
    complete_list(session, human, other.id)

    def titles(**kwargs):
        return sorted(lst.title for day in history(session, tz=UTC, **kwargs) for lst in day.lists)

    assert titles() == ["done", "gone", "other"]
    assert titles(project_id=work.id) == ["done", "gone"]
    assert titles(include_abandoned=False) == ["done", "other"]
```

- [ ] **Step 2: Run them to verify they fail**

Run: `uv run pytest tests/domain/test_queries.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'todo_manager.domain.queries'`

- [ ] **Step 3: Write `src/todo_manager/domain/queries.py`**

```python
from dataclasses import dataclass
from datetime import UTC, date, datetime, tzinfo

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload, selectinload

from .models import List, ListStatus, Project, utcnow

UNFINISHED = ("open", "in_progress")


def is_overdue(deadline: date | None, status: str, today: date) -> bool:
    return deadline is not None and deadline < today and status in UNFINISHED


def to_local(moment: datetime, tz: tzinfo | None = None) -> datetime:
    """`moment` is a naive UTC timestamp; tz=None means the server's local zone."""
    return moment.replace(tzinfo=UTC).astimezone(tz)


def local_day(moment: datetime, tz: tzinfo | None = None) -> date:
    return to_local(moment, tz).date()


def today_local(tz: tzinfo | None = None) -> date:
    return local_day(utcnow(), tz)


@dataclass(frozen=True)
class ProjectGroup:
    project: Project
    lists: list[List]


def overview(session: Session) -> list[ProjectGroup]:
    stmt = (
        select(List)
        .join(List.project)
        .where(List.status == ListStatus.OPEN, Project.archived.is_(False))
        .options(selectinload(List.tasks), joinedload(List.project))
    )
    lists = sorted(
        session.scalars(stmt).unique(),
        key=lambda lst: (lst.deadline is None, lst.deadline or date.max, lst.created_at, lst.id),
    )
    grouped: dict[int, ProjectGroup] = {}
    for lst in lists:
        grouped.setdefault(lst.project_id, ProjectGroup(lst.project, [])).lists.append(lst)
    return sorted(grouped.values(), key=lambda g: (not g.project.is_inbox, g.project.name))


@dataclass(frozen=True)
class HistoryDay:
    day: date
    lists: list[List]


def history(
    session: Session,
    *,
    project_id: int | None = None,
    include_abandoned: bool = True,
    tz: tzinfo | None = None,
) -> list[HistoryDay]:
    statuses = [ListStatus.DONE] + ([ListStatus.ABANDONED] if include_abandoned else [])
    stmt = (
        select(List)
        .where(List.status.in_(statuses), List.closed_at.is_not(None))
        .options(selectinload(List.tasks), joinedload(List.project))
        .order_by(List.closed_at.desc(), List.id.desc())
    )
    if project_id is not None:
        stmt = stmt.where(List.project_id == project_id)
    days: list[HistoryDay] = []
    for lst in session.scalars(stmt).unique():
        day = local_day(lst.closed_at, tz)
        if not days or days[-1].day != day:
            days.append(HistoryDay(day, []))
        days[-1].lists.append(lst)
    return days
```

- [ ] **Step 4: Run them to verify they pass**

Run: `uv run pytest tests/domain/test_queries.py -v`
Expected: `5 passed`

- [ ] **Step 5: Run the whole suite**

Run: `uv run pytest -q`
Expected: all tests pass.

- [ ] **Step 6: Commit**

```bash
git add src/todo_manager/domain/queries.py tests/domain/test_queries.py
git commit -m "feat: add overview and history query helpers"
```

---

### Task 2: Web plumbing — dependencies, templates env, Markdown, MCP-only mount

**Files:**
- Modify: `pyproject.toml`, `src/todo_manager/server/app.py`, `tests/server/test_auth.py`
- Create: `src/todo_manager/web/__init__.py`, `src/todo_manager/web/render.py`, `src/todo_manager/web/static/htmx.min.js`, `src/todo_manager/web/static/app.css` (empty placeholder, filled in Task 3)
- Test: `tests/web/conftest.py`, `tests/web/test_web_plumbing.py`

**Interfaces:**
- Consumes: Task 1 helpers, `progress`
- Produces:
  - `render_markdown(text: str | None) -> Markup`
  - `make_templates() -> Jinja2Templates` — filters `markdown`, `localtime(moment, fmt="%Y-%m-%d %H:%M")` (uses `request.app.state.display_tz`), globals `progress`, `is_overdue`
  - `render(request, name: str, status_code: int = 200, **context) -> TemplateResponse` — adds `poll_seconds` from `request.app.state.settings`
  - `install_web(app: FastAPI) -> None` (this task: mounts `/static`)
  - `create_app` additionally sets `app.state.display_tz = None`, `app.state.templates`, disables `/docs`, `/redoc`, `/openapi.json`, and mounts the MCP app behind `McpOnly` so that every path except `/mcp` is a plain 404
  - Test fixtures: `web` (`.http` TestClient without redirect following, `.engine`, `.app`, `.settings`, `.owner_token`), `seed(fn)` (runs `fn(session)`, commits, returns its result)

- [ ] **Step 1: Update `pyproject.toml`** — add to `dependencies`:

```toml
    "jinja2>=3.1",
    "python-multipart>=0.0.9",
    "markdown-it-py>=3",
```

Run: `uv sync`
Expected: installs the three packages without error.

- [ ] **Step 2: Vendor HTMX**

Run (PowerShell): `New-Item -ItemType Directory -Force src/todo_manager/web/static | Out-Null; Invoke-WebRequest https://unpkg.com/htmx.org@2.0.4/dist/htmx.min.js -OutFile src/todo_manager/web/static/htmx.min.js`
Then verify: `(Get-Item src/todo_manager/web/static/htmx.min.js).Length` is greater than 40000 and the file contains the text `htmx`. Create the empty file `src/todo_manager/web/static/app.css`.

- [ ] **Step 3: Write `tests/web/conftest.py`**

```python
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
```

- [ ] **Step 4: Write the failing tests `tests/web/test_web_plumbing.py`**

```python
from todo_manager.web.render import render_markdown


def test_markdown_renders_formatting_but_never_raw_html():
    html = str(render_markdown("**bold** <script>alert(1)</script>"))

    assert "<strong>bold</strong>" in html
    assert "<script>" not in html
    assert "&lt;script&gt;" in html


def test_markdown_does_not_create_javascript_links():
    html = str(render_markdown("[x](javascript:alert(1))"))

    assert 'href="javascript' not in html


def test_markdown_accepts_none():
    assert str(render_markdown(None)) == ""


def test_htmx_is_served_locally_without_a_login(web):
    response = web.http.get("/static/htmx.min.js")

    assert response.status_code == 200
    assert "htmx" in response.text


def test_only_the_mcp_endpoint_is_forwarded_to_the_mcp_app(web):
    assert web.http.post("/nope").status_code == 404
    assert web.http.post("/mcp/").status_code == 404
    assert web.http.post("/mcp").status_code == 401


def test_api_docs_are_not_exposed(web):
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert web.http.get(path).status_code == 404
```

- [ ] **Step 5: Run them to verify they fail**

Run: `uv run pytest tests/web -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'todo_manager.web'`

- [ ] **Step 6: Write `src/todo_manager/web/render.py`**

```python
from pathlib import Path

from fastapi import Request
from jinja2 import pass_context
from markdown_it import MarkdownIt
from markupsafe import Markup
from starlette.templating import Jinja2Templates

from ..domain.lists import progress
from ..domain.queries import is_overdue, to_local

WEB_DIR = Path(__file__).parent

# Raw HTML in Agent-written text is escaped, never passed through.
_markdown = MarkdownIt("commonmark", {"html": False})


def render_markdown(text: str | None) -> Markup:
    return Markup(_markdown.render(text or ""))


@pass_context
def localtime(context, moment, fmt: str = "%Y-%m-%d %H:%M") -> str:
    if moment is None:
        return ""
    return to_local(moment, context["request"].app.state.display_tz).strftime(fmt)


def make_templates() -> Jinja2Templates:
    templates = Jinja2Templates(directory=WEB_DIR / "templates")
    templates.env.filters["markdown"] = render_markdown
    templates.env.filters["localtime"] = localtime
    templates.env.globals.update(progress=progress, is_overdue=is_overdue)
    return templates


def render(request: Request, name: str, status_code: int = 200, **context):
    context.setdefault("poll_seconds", request.app.state.settings.poll_interval_seconds)
    return request.app.state.templates.TemplateResponse(request, name, context, status_code=status_code)
```

Create the directory `src/todo_manager/web/templates/` with a placeholder file only when a template exists (Jinja2Templates needs the directory to exist: create it with the first template in Task 3; for this task create an empty `src/todo_manager/web/templates/.gitkeep`).

- [ ] **Step 7: Write `src/todo_manager/web/__init__.py`**

```python
from fastapi import FastAPI
from starlette.staticfiles import StaticFiles

from .render import WEB_DIR


def install_web(app: FastAPI) -> None:
    app.mount("/static", StaticFiles(directory=WEB_DIR / "static"), name="static")
```

- [ ] **Step 8: Modify `src/todo_manager/server/app.py`** — replace the file with:

```python
from contextlib import asynccontextmanager

from fastapi import FastAPI
from sqlalchemy import Engine
from sqlalchemy.orm import sessionmaker

from ..config import Settings
from ..domain.db import init_db, make_engine, sqlite_url
from ..web import install_web
from ..web.render import make_templates
from .auth import AgentAuthMiddleware
from .mcp_app import build_mcp


class McpOnly:
    """Forwards only the MCP endpoint to the wrapped app; every other path is a plain 404."""

    def __init__(self, app, path: str = "/mcp"):
        self.app = app
        self.path = path

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope["path"].removeprefix(scope.get("root_path", "")) != self.path:
            await send({
                "type": "http.response.start",
                "status": 404,
                "headers": [(b"content-type", b"text/plain; charset=utf-8")],
            })
            await send({"type": "http.response.body", "body": b"Not found"})
            return
        await self.app(scope, receive, send)


def create_app(settings: Settings, engine: Engine | None = None) -> FastAPI:
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    engine = engine or make_engine(sqlite_url(settings.data_dir))
    init_db(engine)
    session_factory = sessionmaker(engine)

    mcp = build_mcp(session_factory)
    mcp_asgi = mcp.streamable_http_app()  # must be created before mcp.session_manager is used

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        async with mcp.session_manager.run():
            yield

    app = FastAPI(title="todo-manager", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.settings = settings
    app.state.session_factory = session_factory
    app.state.display_tz = None  # None = the server's local time zone
    app.state.templates = make_templates()

    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        return {"status": "ok"}

    install_web(app)

    # Keep this catch-all mount last: every route added above is matched first.
    app.mount("/", McpOnly(AgentAuthMiddleware(mcp_asgi, session_factory)))
    return app
```

- [ ] **Step 9: Update `tests/server/test_auth.py`** — one existing test asserts that `POST /nope` without a token returns 401 (fail-closed documentation). Unknown paths are now answered 404 by `McpOnly` before authentication, so change that assertion to 404 and keep its `root_path="/foo"` companion test unchanged (a request for `/foo/mcp` without a token must still be 401). Do not weaken any other assertion.

- [ ] **Step 10: Run the whole suite**

Run: `uv run pytest -q`
Expected: all tests pass, including the 6 new plumbing tests and the existing server tests.

- [ ] **Step 11: Commit**

```bash
git add pyproject.toml uv.lock src/todo_manager/web src/todo_manager/server/app.py tests/web tests/server/test_auth.py
git commit -m "feat: add web plumbing, safe Markdown rendering and MCP-only mount"
```

---

### Task 3: Owner session, login, layout

**Files:**
- Create: `src/todo_manager/web/session.py`, `src/todo_manager/web/deps.py`, `src/todo_manager/web/router.py`, `src/todo_manager/web/login.py`, `src/todo_manager/web/overview.py` (stub), `src/todo_manager/web/templates/base.html`, `login.html`, `error.html`, `overview.html` (stub)
- Modify: `src/todo_manager/web/__init__.py`, `src/todo_manager/web/static/app.css`
- Remove: `src/todo_manager/web/templates/.gitkeep`
- Test: `tests/web/test_web_login.py`

**Interfaces:**
- Consumes: `render`, `verify_owner_token`, `OWNER_TOKEN_KEY`, `Setting`
- Produces:
  - `session.COOKIE = "todo_manager_session"`, `session.MAX_AGE`, `session_value(session) -> str | None`, `is_owner(session, cookie_value) -> bool`
  - `deps.LoginRequired`, `deps.get_session(request)`, `deps.require_owner(...)`
  - `router.public`, `router.protected` (`APIRouter`; `protected` requires the owner cookie)
  - `login.safe_next(value: str) -> str`
  - `install_web(app)` now also includes both routers, imports the page modules, and registers handlers for `LoginRequired` and `StarletteHTTPException` (renders `error.html`)
  - Template context contract: pages pass `nav=True` and `active="overview" | "history" | "config"`; `base.html` shows the top bar only when `nav` is true
  - A stub `GET /` (protected) rendering `overview.html` — replaced in Task 4

- [ ] **Step 1: Write the failing tests `tests/web/test_web_login.py`**

```python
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
```

- [ ] **Step 2: Run them to verify they fail**

Run: `uv run pytest tests/web/test_web_login.py -v`
Expected: FAIL (`/login` does not exist; collection error on `todo_manager.web.login`).

- [ ] **Step 3: Write `src/todo_manager/web/session.py`**

```python
import hashlib
import hmac

from sqlalchemy.orm import Session

from ..domain.models import Setting
from ..domain.tokens import OWNER_TOKEN_KEY

COOKIE = "todo_manager_session"
MAX_AGE = 30 * 24 * 3600


def session_value(session: Session) -> str | None:
    """Derived from the stored Owner Token hash, so resetting the token invalidates sessions."""
    setting = session.get(Setting, OWNER_TOKEN_KEY)
    if setting is None:
        return None
    return hashlib.sha256(f"session:{setting.value}".encode()).hexdigest()


def is_owner(session: Session, cookie_value: str | None) -> bool:
    expected = session_value(session)
    return expected is not None and cookie_value is not None and hmac.compare_digest(expected, cookie_value)
```

- [ ] **Step 4: Write `src/todo_manager/web/deps.py` and `src/todo_manager/web/router.py`**

`deps.py`:

```python
from collections.abc import Iterator

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from .session import COOKIE, is_owner


class LoginRequired(Exception):
    pass


def get_session(request: Request) -> Iterator[Session]:
    with request.app.state.session_factory() as session:
        yield session


def require_owner(request: Request, session: Session = Depends(get_session)) -> None:
    if not is_owner(session, request.cookies.get(COOKIE)):
        raise LoginRequired()
```

`router.py`:

```python
from fastapi import APIRouter, Depends

from .deps import require_owner

public = APIRouter()
protected = APIRouter(dependencies=[Depends(require_owner)])
```

- [ ] **Step 5: Write `src/todo_manager/web/login.py`**

```python
from fastapi import Depends, Form, Request
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from ..domain.tokens import verify_owner_token
from .deps import get_session
from .render import render
from .router import public
from .session import COOKIE, MAX_AGE, is_owner, session_value


def safe_next(value: str) -> str:
    """Only local paths: starts with one slash, no scheme-relative or backslash tricks."""
    if value.startswith("/") and not value.startswith("//") and "\\" not in value:
        return value
    return "/"


@public.get("/login")
def login_form(request: Request, next: str = "/", session: Session = Depends(get_session)):
    if is_owner(session, request.cookies.get(COOKIE)):
        return RedirectResponse(safe_next(next), status_code=303)
    return render(request, "login.html", next=safe_next(next))


@public.post("/login")
def login(
    request: Request,
    token: str = Form(...),
    next: str = Form("/"),
    session: Session = Depends(get_session),
):
    if not verify_owner_token(session, token.strip()):
        return render(request, "login.html", status_code=401, next=safe_next(next), error="Invalid Owner Token")
    response = RedirectResponse(safe_next(next), status_code=303)
    response.set_cookie(
        COOKIE,
        session_value(session),
        max_age=MAX_AGE,
        httponly=True,
        samesite="lax",
        secure=request.url.scheme == "https",
    )
    return response


@public.post("/logout")
def logout():
    response = RedirectResponse("/login", status_code=303)
    response.delete_cookie(COOKIE)
    return response
```

- [ ] **Step 6: Write the stub `src/todo_manager/web/overview.py`**

```python
from fastapi import Request

from .render import render
from .router import protected


@protected.get("/")
def overview_page(request: Request):
    return render(request, "overview.html", nav=True, active="overview")
```

- [ ] **Step 7: Replace `src/todo_manager/web/__init__.py`**

```python
from urllib.parse import quote

from fastapi import FastAPI, Request
from fastapi.responses import RedirectResponse, Response
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.staticfiles import StaticFiles

from .deps import LoginRequired
from .render import WEB_DIR, render
from .router import protected, public


def install_web(app: FastAPI) -> None:
    from . import login, overview  # noqa: F401  (importing registers the routes)

    app.mount("/static", StaticFiles(directory=WEB_DIR / "static"), name="static")
    app.include_router(public)
    app.include_router(protected)

    @app.exception_handler(LoginRequired)
    async def login_required(request: Request, _exc: LoginRequired):
        if request.headers.get("HX-Request"):
            return Response(status_code=401, headers={"HX-Redirect": "/login"})
        return RedirectResponse(f"/login?next={quote(request.url.path)}", status_code=303)

    @app.exception_handler(StarletteHTTPException)
    async def http_error(request: Request, exc: StarletteHTTPException):
        return render(request, "error.html", status_code=exc.status_code, message=str(exc.detail))
```

- [ ] **Step 8: Write the templates** (delete `templates/.gitkeep`)

`templates/base.html`:

```html
<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{% block title %}ToDo Manager{% endblock %}</title>
  <link rel="stylesheet" href="/static/app.css">
  <script src="/static/htmx.min.js" defer></script>
</head>
<body>
{% if nav %}
<header class="topbar">
  <a class="brand" href="/">ToDo Manager</a>
  <nav>
    <a href="/" class="{{ 'active' if active == 'overview' }}">Overview</a>
    <a href="/history" class="{{ 'active' if active == 'history' }}">History</a>
    <a href="/config" class="{{ 'active' if active == 'config' }}">Config</a>
  </nav>
  <form method="post" action="/logout"><button class="link" type="submit">Log out</button></form>
</header>
{% endif %}
<main>
{% block content %}{% endblock %}
</main>
</body>
</html>
```

`templates/login.html`:

```html
{% extends "base.html" %}
{% block title %}Sign in · ToDo Manager{% endblock %}
{% block content %}
<section class="login">
  <h1>ToDo Manager</h1>
  {% if error %}<p class="error">{{ error }}</p>{% endif %}
  <form method="post" action="/login">
    <input type="hidden" name="next" value="{{ next }}">
    <label for="token">Owner Token</label>
    <input id="token" name="token" type="password" autocomplete="current-password" autofocus required>
    <button type="submit">Sign in</button>
  </form>
  <p class="hint">The Owner Token is printed once when the server first starts. Lost it? Run <code>todo-manager reset-owner-token</code>.</p>
</section>
{% endblock %}
```

`templates/error.html`:

```html
{% extends "base.html" %}
{% block title %}Error · ToDo Manager{% endblock %}
{% block content %}
<section class="login">
  <h1>{{ 'Not found' if message == 'Not Found' else 'Something went wrong' }}</h1>
  <p><a href="/">Back to the overview</a></p>
</section>
{% endblock %}
```

`templates/overview.html` (stub):

```html
{% extends "base.html" %}
{% block title %}Overview · ToDo Manager{% endblock %}
{% block content %}<h1>Overview</h1>{% endblock %}
```

- [ ] **Step 9: Write `src/todo_manager/web/static/app.css`**

```css
:root { --bg:#f6f7f9; --fg:#1d2330; --muted:#667085; --card:#fff; --line:#e3e6ec; --accent:#2f6fed; --warn:#c0392b; --ok:#1e8e5a; }
* { box-sizing: border-box; }
body { margin:0; font:15px/1.5 system-ui, -apple-system, "Segoe UI", sans-serif; background:var(--bg); color:var(--fg); }
a { color:var(--accent); text-decoration:none; } a:hover { text-decoration:underline; }
main { max-width:1000px; margin:0 auto; padding:1.5rem 1rem 4rem; }
.topbar { display:flex; align-items:center; gap:1.5rem; padding:.6rem 1rem; background:var(--card); border-bottom:1px solid var(--line); }
.topbar .brand { font-weight:700; color:var(--fg); }
.topbar nav { display:flex; gap:1rem; flex:1; }
.topbar nav a.active { font-weight:600; border-bottom:2px solid var(--accent); }
button, .button { font:inherit; padding:.4rem .9rem; border:1px solid var(--accent); background:var(--accent); color:#fff; border-radius:6px; cursor:pointer; }
button.link { background:none; border:none; color:var(--accent); padding:0; }
input, select { font:inherit; padding:.4rem .6rem; border:1px solid var(--line); border-radius:6px; }
.login { max-width:380px; margin:4rem auto; background:var(--card); padding:1.5rem; border:1px solid var(--line); border-radius:10px; }
.login form { display:flex; flex-direction:column; gap:.6rem; margin:1rem 0; }
.error { color:var(--warn); } .hint, .meta, .empty { color:var(--muted); }
.cards { display:grid; grid-template-columns:repeat(auto-fill, minmax(280px, 1fr)); gap:1rem; }
.card { background:var(--card); border:1px solid var(--line); border-radius:10px; padding:1rem; }
.card h3 { margin:0 0 .5rem; font-size:1rem; }
.bar { height:6px; background:var(--line); border-radius:3px; overflow:hidden; }
.bar span { display:block; height:100%; background:var(--ok); }
.meta { margin:.3rem 0; font-size:.9rem; }
.overdue { color:var(--warn); font-weight:600; }
.working { margin:.3rem 0; font-size:.9rem; } .who { color:var(--muted); }
.badge { display:inline-block; padding:0 .5rem; border-radius:999px; font-size:.8rem; background:var(--line); }
.badge.in_progress { background:#dbe7ff; } .badge.done { background:#d6f2e3; } .badge.deferred { background:#fdecc8; } .badge.abandoned { background:#e8e8e8; }
.tasks { list-style:none; padding:0; margin:0; }
.tasks li { background:var(--card); border:1px solid var(--line); border-radius:8px; padding:.7rem .9rem; margin-bottom:.5rem; }
.md :first-child { margin-top:0; } .md :last-child { margin-bottom:0; }
.timeline { border-left:2px solid var(--line); margin-left:.5rem; padding-left:1.2rem; }
.timeline h2.month { margin:1.5rem 0 .3rem; font-size:1.1rem; }
.timeline h3.day { margin:1rem 0 .3rem; font-size:.95rem; color:var(--muted); position:relative; }
.timeline h3.day::before { content:""; position:absolute; left:-1.55rem; top:.35rem; width:.7rem; height:.7rem; background:var(--accent); border-radius:50%; }
.entry { background:var(--card); border:1px solid var(--line); border-radius:8px; padding:.6rem .9rem; margin-bottom:.4rem; }
.entry.abandoned { opacity:.6; }
.activity { font-size:.85rem; color:var(--muted); padding-left:1.1rem; }
table.kv { border-collapse:collapse; } table.kv th { text-align:left; padding:.3rem 1.2rem .3rem 0; color:var(--muted); font-weight:500; } table.kv td { padding:.3rem 0; }
```

- [ ] **Step 10: Run the tests**

Run: `uv run pytest tests/web -v`
Expected: all pass (plumbing from Task 2 plus the 8 login tests).

- [ ] **Step 11: Run the whole suite**

Run: `uv run pytest -q`
Expected: all tests pass.

- [ ] **Step 12: Commit**

```bash
git add src/todo_manager/web tests/web
git commit -m "feat: add Owner Token login, session cookie and page layout"
```

---

### Task 4: Overview page

**Files:**
- Modify: `src/todo_manager/web/overview.py` (replace stub), `src/todo_manager/web/templates/overview.html` (replace stub)
- Create: `src/todo_manager/web/templates/_overview.html`
- Test: `tests/web/test_web_overview.py`

**Interfaces:**
- Consumes: Task 1 `overview`, `today_local`; `render`; `get_session`; `protected`
- Produces: `GET /` (full page) and `GET /fragments/overview` (the `#overview` inner HTML only); the page's `#overview` element carries `hx-get="/fragments/overview" hx-trigger="every {poll_seconds}s" hx-swap="innerHTML"`

- [ ] **Step 1: Write the failing tests `tests/web/test_web_overview.py`**

```python
from datetime import date

import pytest

from todo_manager.domain.actors import Actor
from todo_manager.domain.lists import TaskDraft, complete_list, create_list
from todo_manager.domain.projects import create_project, set_archived
from todo_manager.domain.tasks import complete_task, defer_task, start_task

HUMAN = Actor.human()
CLAUDE = Actor.agent("claude")


@pytest.fixture
def signed_in(web):
    web.http.post("/login", data={"token": web.owner_token})
    return web.http


def test_empty_overview(signed_in):
    assert "No open Lists" in signed_in.get("/").text


def test_overview_groups_sorts_and_hides(web, signed_in, seed):
    def build(s):
        work = create_project(s, HUMAN, "Work")
        old = create_project(s, HUMAN, "Old")
        create_list(s, HUMAN, "later list", project_id=work.id, deadline=date(2999, 1, 1))
        create_list(s, HUMAN, "overdue list", project_id=work.id, deadline=date(2000, 1, 1))
        create_list(s, HUMAN, "undated list", project_id=work.id)
        create_list(s, HUMAN, "inbox list")
        done = create_list(s, HUMAN, "finished list", project_id=work.id)
        complete_list(s, HUMAN, done.id)
        create_list(s, HUMAN, "archived list", project_id=old.id)
        set_archived(s, HUMAN, old.id, True)

    seed(build)

    html = signed_in.get("/").text

    assert html.index("Inbox") < html.index("Work")
    order = [html.index(t) for t in ("overdue list", "later list", "undated list")]
    assert order == sorted(order)
    assert "finished list" not in html and "archived list" not in html
    assert "Overdue" in html


def test_cards_show_progress_deferred_and_who_is_working(web, signed_in, seed):
    def build(s):
        lst = create_list(s, HUMAN, "Ship", tasks=[TaskDraft(t) for t in ("a", "b", "c", "d")])
        complete_task(s, HUMAN, lst.tasks[0].id)
        defer_task(s, HUMAN, lst.tasks[1].id, "later")
        defer_task(s, HUMAN, lst.tasks[2].id, "later")
        start_task(s, CLAUDE, lst.tasks[3].id)
        create_list(s, HUMAN, "Solo")

    seed(build)

    html = signed_in.get("/").text

    assert "1/2" in html and "2 deferred" in html
    assert "agent:claude" in html
    assert "No Tasks" in html


def test_titles_are_escaped(web, signed_in, seed):
    seed(lambda s: create_list(s, HUMAN, "<b>bold</b>"))

    html = signed_in.get("/").text

    assert "<b>bold</b>" not in html and "&lt;b&gt;bold&lt;/b&gt;" in html


def test_fragment_is_partial_and_the_page_polls_it(web, signed_in, seed):
    seed(lambda s: create_list(s, HUMAN, "A list"))

    page = signed_in.get("/").text
    fragment = signed_in.get("/fragments/overview")

    assert 'hx-get="/fragments/overview"' in page and 'hx-trigger="every 15s"' in page
    assert fragment.status_code == 200
    assert "<html" not in fragment.text and "A list" in fragment.text


def test_fragment_requires_login(web):
    assert web.http.get("/fragments/overview").status_code == 303
```

- [ ] **Step 2: Run them to verify they fail**

Run: `uv run pytest tests/web/test_web_overview.py -v`
Expected: FAIL (stub page has none of the content; fragment route missing).

- [ ] **Step 3: Replace `src/todo_manager/web/overview.py`**

```python
from fastapi import Depends, Request
from sqlalchemy.orm import Session

from ..domain.queries import overview, today_local
from .deps import get_session
from .render import render
from .router import protected


def _context(request: Request, session: Session) -> dict:
    return {
        "groups": overview(session),
        "today": today_local(request.app.state.display_tz),
    }


@protected.get("/")
def overview_page(request: Request, session: Session = Depends(get_session)):
    return render(request, "overview.html", nav=True, active="overview", **_context(request, session))


@protected.get("/fragments/overview")
def overview_fragment(request: Request, session: Session = Depends(get_session)):
    return render(request, "_overview.html", **_context(request, session))
```

- [ ] **Step 4: Write the templates**

`templates/overview.html`:

```html
{% extends "base.html" %}
{% block title %}Overview · ToDo Manager{% endblock %}
{% block content %}
<h1>Overview</h1>
<div id="overview" hx-get="/fragments/overview" hx-trigger="every {{ poll_seconds }}s" hx-swap="innerHTML">
  {% include "_overview.html" %}
</div>
{% endblock %}
```

`templates/_overview.html`:

```html
{% if not groups %}
<p class="empty">No open Lists. Create one here or let an Agent create it.</p>
{% endif %}
{% for group in groups %}
<section class="project">
  <h2>{{ group.project.name }}</h2>
  <div class="cards">
    {% for lst in group.lists %}
    {% set p = progress(lst) %}
    {% set late = is_overdue(lst.deadline, lst.status, today) %}
    <article class="card">
      <h3><a href="/lists/{{ lst.id }}">{{ lst.title }}</a></h3>
      {% if p %}
      <div class="bar"><span style="width: {{ (p.done * 100 // p.counted) if p.counted else 100 }}%"></span></div>
      <p class="meta">{{ p.done }}/{{ p.counted }}{% if p.deferred %} · {{ p.deferred }} deferred{% endif %}</p>
      {% else %}
      <p class="meta">No Tasks</p>
      {% endif %}
      {% if lst.deadline %}
      <p class="meta {{ 'overdue' if late }}">Due {{ lst.deadline.isoformat() }}{% if late %} · Overdue{% endif %}</p>
      {% endif %}
      {% for task in lst.tasks if task.status == 'in_progress' %}
      <p class="working">▶ {{ task.title }} <span class="who">{{ task.assignee }}</span></p>
      {% endfor %}
    </article>
    {% endfor %}
  </div>
</section>
{% endfor %}
```

- [ ] **Step 5: Run the tests**

Run: `uv run pytest tests/web -v`
Expected: all pass. If the Overdue assertion fails because the Task-level text also contains "Overdue" in an unexpected place, fix the template, not the test.

- [ ] **Step 6: Commit**

```bash
git add src/todo_manager/web tests/web/test_web_overview.py
git commit -m "feat: add overview page with polling fragment"
```

---

### Task 5: List detail page

**Files:**
- Create: `src/todo_manager/web/lists.py`, `src/todo_manager/web/templates/list_detail.html`, `src/todo_manager/web/templates/_list_body.html`
- Modify: `src/todo_manager/web/__init__.py` (import the module in `install_web`)
- Test: `tests/web/test_web_lists.py`

**Interfaces:**
- Consumes: `get_list`, `NotFoundError`, `for_list`, `today_local`, `render`, `render_markdown` filter (`markdown`), `localtime` filter
- Produces: `GET /lists/{list_id}` (full page) and `GET /fragments/lists/{list_id}` (the `#list-body` inner HTML). Unknown id → HTTP 404 rendered through `error.html`. The page's `#list-body` carries `hx-get="/fragments/lists/{id}" hx-trigger="every {poll_seconds}s" hx-swap="innerHTML"`.

- [ ] **Step 1: Write the failing tests `tests/web/test_web_lists.py`**

```python
from datetime import date

import pytest

from todo_manager.domain.actors import Actor
from todo_manager.domain.lists import TaskDraft, abandon_list, complete_list, create_list
from todo_manager.domain.tasks import complete_task, defer_task, start_task

HUMAN = Actor.human()
CLAUDE = Actor.agent("claude")


@pytest.fixture
def signed_in(web):
    web.http.post("/login", data={"token": web.owner_token})
    return web.http


def test_detail_shows_brief_tasks_in_order_and_activity(web, signed_in, seed):
    def build(s):
        lst = create_list(
            s, CLAUDE, "Ship v1", brief="**Release** the MVP", deadline=date(2000, 1, 1),
            tasks=[TaskDraft("first"), TaskDraft("second", brief="why"), TaskDraft("third")],
        )
        start_task(s, CLAUDE, lst.tasks[0].id)
        complete_task(s, CLAUDE, lst.tasks[1].id, retrospective="went *fine*")
        defer_task(s, CLAUDE, lst.tasks[2].id, "out of scope")
        return lst.id

    list_id = seed(build)

    html = signed_in.get(f"/lists/{list_id}").text

    assert "Ship v1" in html and "<strong>Release</strong>" in html
    assert [html.index(t) for t in ("first", "second", "third")] == sorted(
        html.index(t) for t in ("first", "second", "third")
    )
    assert "agent:claude" in html and "<em>fine</em>" in html
    assert "out of scope" in html
    assert "Overdue" in html and "1/2" in html
    assert "list.created" in html and "task.deferred" in html


def test_closed_lists_show_retrospective_and_reason(web, signed_in, seed):
    def build(s):
        done = create_list(s, HUMAN, "Done list")
        complete_list(s, CLAUDE, done.id, "## Outcome\nAll good")
        gone = create_list(s, HUMAN, "Gone list")
        abandon_list(s, HUMAN, gone.id, "no longer needed")
        return done.id, gone.id

    done_id, gone_id = seed(build)

    done_html = signed_in.get(f"/lists/{done_id}").text
    gone_html = signed_in.get(f"/lists/{gone_id}").text

    assert "<h2>Outcome</h2>" in done_html and "All good" in done_html
    assert "no longer needed" in gone_html and "Abandoned" in gone_html


def test_agent_written_markdown_cannot_inject_html(web, signed_in, seed):
    list_id = seed(lambda s: create_list(s, CLAUDE, "<i>t</i>", brief="<script>alert(1)</script>").id)

    html = signed_in.get(f"/lists/{list_id}").text

    assert "<script>alert(1)</script>" not in html
    assert "<i>t</i>" not in html


def test_unknown_list_is_a_404_page(signed_in):
    response = signed_in.get("/lists/9999")

    assert response.status_code == 404
    assert "Not found" in response.text and "<html" in response.text


def test_fragment_is_partial_and_the_page_polls_it(web, signed_in, seed):
    list_id = seed(lambda s: create_list(s, HUMAN, "A list", tasks=[TaskDraft("t")]).id)

    page = signed_in.get(f"/lists/{list_id}").text
    fragment = signed_in.get(f"/fragments/lists/{list_id}")

    assert f'hx-get="/fragments/lists/{list_id}"' in page and "every 15s" in page
    assert "<html" not in fragment.text and "t" in fragment.text


def test_detail_requires_login(web):
    assert web.http.get("/lists/1").status_code == 303
```

- [ ] **Step 2: Run them to verify they fail**

Run: `uv run pytest tests/web/test_web_lists.py -v`
Expected: FAIL (routes missing; 404 from the MCP-only mount is plain text, not the error page).

- [ ] **Step 3: Write `src/todo_manager/web/lists.py`**

```python
from fastapi import Depends, HTTPException, Request
from sqlalchemy.orm import Session

from ..domain.activity import for_list
from ..domain.errors import NotFoundError
from ..domain.lists import get_list
from ..domain.queries import today_local
from .deps import get_session
from .render import render
from .router import protected


def _context(request: Request, session: Session, list_id: int) -> dict:
    try:
        lst = get_list(session, list_id)
    except NotFoundError:
        raise HTTPException(status_code=404, detail="Not Found") from None
    return {
        "lst": lst,
        "activities": for_list(session, list_id),
        "today": today_local(request.app.state.display_tz),
    }


@protected.get("/lists/{list_id}")
def list_page(list_id: int, request: Request, session: Session = Depends(get_session)):
    context = _context(request, session, list_id)
    return render(request, "list_detail.html", nav=True, active="overview", **context)


@protected.get("/fragments/lists/{list_id}")
def list_fragment(list_id: int, request: Request, session: Session = Depends(get_session)):
    return render(request, "_list_body.html", **_context(request, session, list_id))
```

Add `lists` to the import line in `install_web` (`from . import lists, login, overview  # noqa: F401`).

- [ ] **Step 4: Write the templates**

`templates/list_detail.html`:

```html
{% extends "base.html" %}
{% block title %}{{ lst.title }} · ToDo Manager{% endblock %}
{% block content %}
<p class="meta"><a href="/">Overview</a> / {{ lst.project.name }}</p>
<h1>{{ lst.title }}</h1>
<div id="list-body" hx-get="/fragments/lists/{{ lst.id }}" hx-trigger="every {{ poll_seconds }}s" hx-swap="innerHTML">
  {% include "_list_body.html" %}
</div>
{% endblock %}
```

`templates/_list_body.html`:

```html
{% set p = progress(lst) %}
{% set late = is_overdue(lst.deadline, lst.status, today) %}
<p class="meta">
  <span class="badge {{ lst.status }}">{{ lst.status|capitalize }}</span>
  · created by {{ lst.created_by }} on {{ lst.created_at|localtime }}
  {% if lst.deadline %} · <span class="{{ 'overdue' if late }}">Due {{ lst.deadline.isoformat() }}{% if late %} · Overdue{% endif %}</span>{% endif %}
  {% if lst.closed_at %} · closed by {{ lst.closed_by }} on {{ lst.closed_at|localtime }}{% endif %}
</p>
{% if lst.status == 'abandoned' %}<p class="meta">Abandoned: {{ lst.abandon_reason }}</p>{% endif %}

{% if p %}
<div class="bar"><span style="width: {{ (p.done * 100 // p.counted) if p.counted else 100 }}%"></span></div>
<p class="meta">{{ p.done }}/{{ p.counted }}{% if p.deferred %} · {{ p.deferred }} deferred{% endif %}</p>
{% endif %}

<h2>Brief</h2>
{% if lst.brief %}<div class="md">{{ lst.brief|markdown }}</div>{% else %}<p class="empty">No Brief.</p>{% endif %}

<h2>Tasks</h2>
{% if lst.tasks %}
<ul class="tasks">
  {% for task in lst.tasks %}
  {% set task_late = is_overdue(task.deadline, task.status, today) %}
  <li>
    <span class="badge {{ task.status }}">{{ task.status|replace('_', ' ') }}</span>
    <strong>{{ task.title }}</strong>
    {% if task.status == 'in_progress' %}<span class="who">{{ task.assignee }}</span>{% endif %}
    {% if task.deadline %}<span class="meta {{ 'overdue' if task_late }}">Due {{ task.deadline.isoformat() }}{% if task_late %} · Overdue{% endif %}</span>{% endif %}
    {% if task.status == 'deferred' %}<p class="meta">Deferred: {{ task.defer_reason }}</p>{% endif %}
    {% if task.brief %}<div class="md">{{ task.brief|markdown }}</div>{% endif %}
    {% if task.retrospective %}<div class="md"><em>Retrospective</em>{{ task.retrospective|markdown }}</div>{% endif %}
  </li>
  {% endfor %}
</ul>
{% else %}
<p class="empty">No Tasks.</p>
{% endif %}

<h2>Retrospective</h2>
{% if lst.retrospective %}<div class="md">{{ lst.retrospective|markdown }}</div>{% else %}<p class="empty">No Retrospective yet.</p>{% endif %}

<h2>Activity</h2>
<ul class="activity">
  {% for a in activities %}
  <li>{{ a.at|localtime }} · {{ a.actor }} · {{ a.action }}{% if a.detail %} — {{ a.detail }}{% endif %}</li>
  {% endfor %}
</ul>
```

- [ ] **Step 5: Run the tests**

Run: `uv run pytest tests/web -v`
Expected: all pass.

- [ ] **Step 6: Commit**

```bash
git add src/todo_manager/web tests/web/test_web_lists.py
git commit -m "feat: add List detail page with Tasks, Retrospective and Activity"
```

---

### Task 6: History timeline

**Files:**
- Create: `src/todo_manager/web/history.py`, `src/todo_manager/web/templates/history.html`
- Modify: `src/todo_manager/web/__init__.py` (import the module)
- Test: `tests/web/test_web_history.py`

**Interfaces:**
- Consumes: Task 1 `history`; `list_projects`; `render`; `localtime` filter
- Produces: `GET /history?project_id=<int>&abandoned=<0|1>` (default shows abandoned). Newest day first; a `<h2 class="month">` header (`December 2026`) before the first day and whenever the month or year changes; each day a `<h3 class="day">` (`2026-12-03 Thursday`); each entry `<article class="entry done|abandoned">`.

- [ ] **Step 1: Write the failing tests `tests/web/test_web_history.py`**

```python
from datetime import UTC, datetime

import pytest
from sqlalchemy import update

from todo_manager.domain.actors import Actor
from todo_manager.domain.lists import TaskDraft, abandon_list, complete_list, create_list
from todo_manager.domain.models import List
from todo_manager.domain.projects import create_project
from todo_manager.domain.tasks import complete_task, defer_task

HUMAN = Actor.human()
CLAUDE = Actor.agent("claude")


@pytest.fixture
def signed_in(web):
    web.app.state.display_tz = UTC
    web.http.post("/login", data={"token": web.owner_token})
    return web.http


def close_at(s, list_id, moment):
    s.execute(update(List).where(List.id == list_id).values(closed_at=moment))


def build_timeline(s):
    work = create_project(s, HUMAN, "Work")
    a = create_list(s, CLAUDE, "alpha list", project_id=work.id, tasks=[TaskDraft("x"), TaskDraft("y")])
    complete_task(s, CLAUDE, a.tasks[0].id)
    defer_task(s, CLAUDE, a.tasks[1].id, "later")
    complete_list(s, CLAUDE, a.id, "retro")
    b = create_list(s, HUMAN, "beta list")
    complete_list(s, HUMAN, b.id)
    c = create_list(s, HUMAN, "gamma list", project_id=work.id)
    abandon_list(s, HUMAN, c.id, "not needed")
    s.flush()
    close_at(s, a.id, datetime(2026, 12, 3, 10, 0))
    close_at(s, b.id, datetime(2026, 12, 3, 9, 0))
    close_at(s, c.id, datetime(2025, 11, 20, 12, 0))
    return work.id


def test_empty_history(signed_in):
    assert "Nothing has been completed yet" in signed_in.get("/history").text


def test_timeline_is_grouped_newest_first_with_month_and_year_headers(web, signed_in, seed):
    seed(build_timeline)

    html = signed_in.get("/history").text

    assert html.index("December 2026") < html.index("2026-12-03 Thursday") < html.index("alpha list")
    assert html.index("alpha list") < html.index("beta list")
    assert html.index("beta list") < html.index("November 2025") < html.index("2025-11-20 Thursday")
    assert html.count("December 2026") == 1
    assert "1/1 · 1 deferred" in html
    assert "agent:claude" in html


def test_abandoned_lists_are_greyed_with_reason_and_can_be_hidden(web, signed_in, seed):
    seed(build_timeline)

    shown = signed_in.get("/history").text
    hidden = signed_in.get("/history?abandoned=0").text

    assert 'class="entry abandoned"' in shown and "not needed" in shown
    assert "gamma list" not in hidden and "alpha list" in hidden


def test_project_filter(web, signed_in, seed):
    work_id = seed(build_timeline)

    html = signed_in.get(f"/history?project_id={work_id}").text

    assert "alpha list" in html and "gamma list" in html and "beta list" not in html


def test_entries_link_to_the_list(web, signed_in, seed):
    seed(build_timeline)

    assert 'href="/lists/' in signed_in.get("/history").text


def test_history_requires_login(web):
    assert web.http.get("/history").status_code == 303
```

- [ ] **Step 2: Run them to verify they fail**

Run: `uv run pytest tests/web/test_web_history.py -v`
Expected: FAIL (`/history` is a 404 from the MCP-only mount).

- [ ] **Step 3: Write `src/todo_manager/web/history.py`**

```python
from fastapi import Depends, Request
from sqlalchemy.orm import Session

from ..domain.projects import list_projects
from ..domain.queries import history
from .deps import get_session
from .render import render
from .router import protected


@protected.get("/history")
def history_page(
    request: Request,
    project_id: int | None = None,
    abandoned: int = 1,
    session: Session = Depends(get_session),
):
    days = history(
        session,
        project_id=project_id,
        include_abandoned=bool(abandoned),
        tz=request.app.state.display_tz,
    )
    return render(
        request, "history.html", nav=True, active="history",
        days=days, projects=list_projects(session, include_archived=True),
        project_id=project_id, abandoned=bool(abandoned),
    )
```

Add `history` to the import line in `install_web`.

- [ ] **Step 4: Write `templates/history.html`**

```html
{% extends "base.html" %}
{% block title %}History · ToDo Manager{% endblock %}
{% block content %}
<h1>History</h1>
<form method="get" action="/history" class="filters">
  <select name="project_id">
    <option value="">All Projects</option>
    {% for project in projects %}
    <option value="{{ project.id }}" {{ 'selected' if project.id == project_id }}>{{ project.name }}</option>
    {% endfor %}
  </select>
  <input type="hidden" name="abandoned" value="0">
  <label><input type="checkbox" name="abandoned" value="1" {{ 'checked' if abandoned }}> Show abandoned</label>
  <button type="submit">Filter</button>
</form>

{% if not days %}
<p class="empty">Nothing has been completed yet.</p>
{% endif %}

<div class="timeline">
  {% set ns = namespace(year=None, month=None) %}
  {% for day in days %}
    {% if ns.year != day.day.year or ns.month != day.day.month %}
      {% set ns.year = day.day.year %}{% set ns.month = day.day.month %}
      <h2 class="month">{{ day.day.strftime('%B %Y') }}</h2>
    {% endif %}
    <h3 class="day">{{ day.day.isoformat() }} {{ day.day.strftime('%A') }}</h3>
    {% for lst in day.lists %}
    {% set p = progress(lst) %}
    <article class="entry {{ 'abandoned' if lst.status == 'abandoned' else 'done' }}">
      <a href="/lists/{{ lst.id }}">{{ lst.title }}</a>
      <span class="badge {{ lst.status }}">{{ lst.status }}</span>
      <span class="meta">{{ lst.project.name }} · {{ lst.closed_at|localtime('%H:%M') }} · {{ lst.closed_by }}
        {% if p %} · {{ p.done }}/{{ p.counted }}{% if p.deferred %} · {{ p.deferred }} deferred{% endif %}{% endif %}</span>
      {% if lst.status == 'abandoned' %}<p class="meta">Reason: {{ lst.abandon_reason }}</p>{% endif %}
    </article>
    {% endfor %}
  {% endfor %}
</div>
{% endblock %}
```

The hidden `abandoned=0` input comes *before* the checkbox: an unchecked checkbox sends nothing, so the form submits `abandoned=0`; a checked one adds `abandoned=1` after it, and FastAPI uses the last value of a scalar query parameter. Add one test to `tests/web/test_web_history.py` asserting that the rendered page contains the hidden input before the checkbox (`html.index('type="hidden" name="abandoned"') < html.index('type="checkbox" name="abandoned"')`).

- [ ] **Step 5: Run the tests**

Run: `uv run pytest tests/web -v`
Expected: all pass.

- [ ] **Step 6: Commit**

```bash
git add src/todo_manager/web tests/web/test_web_history.py
git commit -m "feat: add history timeline page"
```

---

### Task 7: Config page, final wiring, smoke test

**Files:**
- Create: `src/todo_manager/web/config_page.py`, `src/todo_manager/web/templates/config.html`
- Modify: `src/todo_manager/web/__init__.py` (import the module)
- Test: `tests/web/test_web_config.py`

**Interfaces:**
- Consumes: `request.app.state.settings`
- Produces: `GET /config` — read-only table of the effective settings: `host`, `port`, `public_url` ("not set" when `None`), `poll_interval_seconds`, `data_dir`, `config_path`, plus the database file path (`<data_dir>/todo.db`) and a note that precedence is CLI > environment > config file > defaults and that settings are changed in the config file or the command line, not here. No tokens or hashes are ever shown.

- [ ] **Step 1: Write the failing tests `tests/web/test_web_config.py`**

```python
import pytest


@pytest.fixture
def signed_in(web):
    web.http.post("/login", data={"token": web.owner_token})
    return web.http


def test_config_page_shows_the_effective_settings(web, signed_in):
    html = signed_in.get("/config").text

    assert "127.0.0.1" in html and "8765" in html
    assert str(web.settings.data_dir) in html and str(web.settings.config_path) in html
    assert "not set" in html
    assert "todo.db" in html
    assert web.owner_token not in html


def test_config_page_shows_public_url_when_set(web, signed_in):
    object.__setattr__(web.app.state.settings, "public_url", "https://todo.example.com")

    assert "https://todo.example.com" in signed_in.get("/config").text


def test_config_requires_login(web):
    assert web.http.get("/config").status_code == 303


def test_navigation_links_every_page(signed_in):
    html = signed_in.get("/config").text

    for href in ('href="/"', 'href="/history"', 'href="/config"'):
        assert href in html
```

- [ ] **Step 2: Run them to verify they fail**

Run: `uv run pytest tests/web/test_web_config.py -v`
Expected: FAIL (`/config` is a 404 from the MCP-only mount).

- [ ] **Step 3: Write `src/todo_manager/web/config_page.py`**

```python
from fastapi import Request

from .render import render
from .router import protected


@protected.get("/config")
def config_page(request: Request):
    settings = request.app.state.settings
    return render(
        request, "config.html", nav=True, active="config",
        settings=settings, database=settings.data_dir / "todo.db",
    )
```

Add `config_page` to the import line in `install_web`.

- [ ] **Step 4: Write `templates/config.html`**

```html
{% extends "base.html" %}
{% block title %}Config · ToDo Manager{% endblock %}
{% block content %}
<h1>Config</h1>
<p class="meta">Effective settings. Precedence: command-line flags &gt; <code>TODO_MANAGER_*</code> environment variables &gt; config file &gt; defaults. Change them in the config file or on the command line, then restart the server.</p>
<table class="kv">
  <tr><th>host</th><td>{{ settings.host }}</td></tr>
  <tr><th>port</th><td>{{ settings.port }}</td></tr>
  <tr><th>public_url</th><td>{{ settings.public_url or 'not set' }}</td></tr>
  <tr><th>poll_interval_seconds</th><td>{{ settings.poll_interval_seconds }}</td></tr>
  <tr><th>data directory</th><td>{{ settings.data_dir }}</td></tr>
  <tr><th>config file</th><td>{{ settings.config_path }}</td></tr>
  <tr><th>database</th><td>{{ database }}</td></tr>
</table>
{% endblock %}
```

- [ ] **Step 5: Run the whole suite**

Run: `uv run pytest -q`
Expected: all tests pass.

- [ ] **Step 6: Smoke-test the real server (manual verification, no code change)**

Run in a background shell: `uv run todo-manager serve --data-dir .smoke-data --port 8765` and note the printed Owner Token. Then:

```powershell
$jar = "$env:TEMP\todo-smoke.cookies"
curl.exe -s -o NUL -w "%{http_code}`n" http://127.0.0.1:8765/
curl.exe -s -c $jar -o NUL -w "%{http_code}`n" -d "token=<OWNER_TOKEN>" http://127.0.0.1:8765/login
curl.exe -s -b $jar -o NUL -w "%{http_code}`n" http://127.0.0.1:8765/
curl.exe -s -b $jar -o NUL -w "%{http_code}`n" http://127.0.0.1:8765/history
curl.exe -s -b $jar -o NUL -w "%{http_code}`n" http://127.0.0.1:8765/config
curl.exe -s -o NUL -w "%{http_code}`n" http://127.0.0.1:8765/docs
```

Expected output, in order: `303`, `303`, `200`, `200`, `200`, `404`.
Create a List through the MCP endpoint with an Agent Token (see the plan-2 smoke test for the one-line token command), then confirm `curl.exe -s -b $jar http://127.0.0.1:8765/` contains the List title and `agent:smoke` appears on its detail page. Stop the server (nothing may stay listening on port 8765), delete `.smoke-data` and `%TEMP%\todo-smoke.cookies`.

- [ ] **Step 7: Commit**

```bash
git add src/todo_manager/web tests/web/test_web_config.py
git commit -m "feat: add read-only Config page"
```
