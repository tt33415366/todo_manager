# Server and MCP Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Expose the core domain to Agents over MCP (Streamable HTTP, bearer Agent Token) from one FastAPI process, and provide the `todo-manager serve` / `reset-owner-token` command line.

**Architecture:** `server/app.py` builds a FastAPI app whose only catch-all mount (`/`) is the FastMCP ASGI app wrapped in `AgentAuthMiddleware`. The middleware verifies the bearer token against the database and stores the resulting `Actor` in a `ContextVar`; every MCP tool opens a `unit_of_work` (session + that Actor), calls the domain services, serializes to plain dicts, and commits. `DomainError`s become MCP tool errors (nothing is persisted). Plan 3 will add Web UI routes to the same FastAPI app *before* the `/` mount.

**Tech Stack:** Python >=3.11, `mcp>=1.29,<2` (official SDK, `FastMCP`), FastAPI, uvicorn, SQLAlchemy 2, pytest, httpx (tests).

## Roadmap

Plan 2 of 4. Plan 1 (core domain) is complete at commit `3ff940c` or later. Still to come: **3. Web UI**, **4. Setup guide**.

## Global Constraints

- Python `>=3.11`; dependencies added in this plan: runtime `mcp>=1.29,<2`, `fastapi>=0.115`, `uvicorn>=0.30`; dev `httpx>=0.27`. Nothing else.
- MCP: Streamable HTTP transport, **tools only** (no resources or prompts), endpoint path `/mcp`, authenticated by `Authorization: Bearer <Agent Token>`. The Agent's identity is the name bound to its token, never a client-supplied value.
- Tool names (exactly these 17): `list_projects`, `create_project`, `list_lists`, `get_list`, `create_list`, `update_list`, `complete_list`, `abandon_list`, `reopen_list`, `add_tasks`, `update_task`, `start_task`, `complete_task`, `defer_task`, `reopen_task`, `move_task`, `delete_task`.
- The MCP `instructions` field is `WORKFLOW_TEXT` (the same text the setup guide in plan 4 will offer for copying).
- Use the vocabulary in `CONTEXT.md`; identifiers and messages never say "todo list", "item", "description".
- Services never commit; tool code commits. A `DomainError` raised inside a tool rolls the session back and surfaces as an MCP tool error (`isError: true`).
- Deadlines cross the MCP boundary as `YYYY-MM-DD` strings; timestamps as ISO 8601 strings.
- `todo-manager serve [--host] [--port] [--data-dir] [--config] [--public-url]`; configuration precedence stays CLI > env > file > defaults (`load_settings`, already implemented).
- No built-in TLS. Code, comments and commit messages in English.
- Do not add `-W error` to the server tests: third-party libraries may emit unrelated warnings.

## File Structure

```
pyproject.toml                       # modify: dependencies, [project.scripts]
src/todo_manager/
  cli.py                             # serve / reset-owner-token
  server/
    __init__.py                      # empty
    workflow.py                      # RETROSPECTIVE_TEMPLATE, LIST_FINISHED_HINT, WORKFLOW_TEXT
    serialize.py                     # project_dict, task_dict, list_dict
    auth.py                          # current_actor, AgentAuthMiddleware
    support.py                       # unit_of_work, describe, parse_date, given, TaskInput, drafts_from, with_notice
    tools_lists.py                   # register(): 9 Project/List tools
    tools_tasks.py                   # register(): 8 Task tools
    mcp_app.py                       # build_mcp
    app.py                           # create_app
tests/
  test_cli.py
  server/
    conftest.py                      # server, connect, claude, codex fixtures; McpClient
    test_serialize.py
    test_workflow.py
    test_auth.py
    test_tools_lists.py
    test_tools_tasks.py
```

Existing code this plan relies on (do not modify): `todo_manager.config.load_settings/Settings/ConfigError`; `todo_manager.domain.db.make_engine/sqlite_url/init_db`; `domain.actors.Actor`; `domain.errors.DomainError/RuleViolation/NotFoundError`; `domain.common.UNSET`; `domain.models.Task/TaskStatus/ListStatus`; services `domain.projects`, `domain.lists` (incl. `TaskDraft`, `progress`), `domain.tasks` (incl. `claim_notice`, `get_task`), `domain.tokens`.

---

### Task 1: Dependencies, workflow text, serializers

**Files:**
- Modify: `pyproject.toml`
- Create: `src/todo_manager/server/__init__.py` (empty), `src/todo_manager/server/workflow.py`, `src/todo_manager/server/serialize.py`
- Test: `tests/server/test_workflow.py`, `tests/server/test_serialize.py`

**Interfaces:**
- Produces:
  - `RETROSPECTIVE_TEMPLATE: str`, `LIST_FINISHED_HINT: str`, `WORKFLOW_TEXT: str`
  - `project_dict(project: Project) -> dict`
  - `task_dict(task: Task) -> dict` — keys: `id, list_id, position, title, brief, retrospective, status, defer_reason, assignee, deadline, created_by, completed_at, completed_by`
  - `list_dict(lst: List, include_tasks: bool = False) -> dict` — keys: `id, title, project{id,name}, status, brief, retrospective, abandon_reason, deadline, created_at, created_by, closed_at, closed_by, progress (None | {done,counted,deferred}), task_count`, plus `tasks` when `include_tasks`

- [ ] **Step 1: Update `pyproject.toml`** (replace the `dependencies` and `dev` group, add scripts; keep everything else)

```toml
dependencies = [
    "sqlalchemy>=2.0",
    "mcp>=1.29,<2",
    "fastapi>=0.115",
    "uvicorn>=0.30",
]

[project.scripts]
todo-manager = "todo_manager.cli:main"

[dependency-groups]
dev = [
    "pytest>=8",
    "httpx>=0.27",
]
```

Run: `uv sync`
Expected: installs mcp, fastapi, uvicorn, httpx and their dependencies without error.

- [ ] **Step 2: Write the failing tests**

`tests/server/test_workflow.py`:

```python
from todo_manager.server.workflow import LIST_FINISHED_HINT, RETROSPECTIVE_TEMPLATE, WORKFLOW_TEXT


def test_template_has_the_four_sections():
    for heading in ("## Outcome", "## Deviations", "## Lessons", "## Follow-ups"):
        assert heading in RETROSPECTIVE_TEMPLATE


def test_workflow_text_mentions_the_key_tools_and_the_template():
    for name in ("create_list", "start_task", "defer_task", "complete_task", "complete_list"):
        assert name in WORKFLOW_TEXT
    assert RETROSPECTIVE_TEMPLATE.strip() in WORKFLOW_TEXT


def test_finished_hint_points_at_complete_list():
    assert "complete_list" in LIST_FINISHED_HINT
```

`tests/server/test_serialize.py`:

```python
from datetime import date

from todo_manager.domain.lists import TaskDraft, create_list
from todo_manager.domain.tasks import complete_task
from todo_manager.server.serialize import list_dict, project_dict, task_dict


def test_list_dict_with_tasks_and_progress(session, agent):
    lst = create_list(
        session, agent, "Ship", brief="b", deadline=date(2027, 1, 31),
        tasks=[TaskDraft("a"), TaskDraft("b", deadline=date(2027, 1, 15))],
    )
    complete_task(session, agent, lst.tasks[0].id)

    data = list_dict(lst, include_tasks=True)

    assert data["project"] == {"id": lst.project_id, "name": "Inbox"}
    assert (data["status"], data["deadline"], data["created_by"]) == ("open", "2027-01-31", "agent:claude")
    assert data["progress"] == {"done": 1, "counted": 2, "deferred": 0}
    assert data["task_count"] == 2
    assert [t["title"] for t in data["tasks"]] == ["a", "b"]
    assert data["tasks"][1]["deadline"] == "2027-01-15"
    assert data["tasks"][0]["status"] == "done"
    assert data["tasks"][0]["completed_by"] == "agent:claude"
    assert "tasks" not in list_dict(lst)


def test_list_without_tasks_has_no_progress(session, agent):
    data = list_dict(create_list(session, agent, "Solo"))

    assert data["progress"] is None
    assert data["task_count"] == 0


def test_project_and_task_dicts(session, agent):
    lst = create_list(session, agent, "L", tasks=[TaskDraft("a")])

    assert project_dict(lst.project) == {
        "id": lst.project_id, "name": "Inbox", "is_inbox": True, "archived": False,
    }
    task = task_dict(lst.tasks[0])
    assert (task["list_id"], task["position"], task["status"], task["assignee"]) == (lst.id, 0, "open", None)
```

- [ ] **Step 3: Run them to verify they fail**

Run: `uv run pytest tests/server -v`
Expected: FAIL / collection errors with `ModuleNotFoundError: No module named 'todo_manager.server'`

- [ ] **Step 4: Create the empty `src/todo_manager/server/__init__.py`, then write `src/todo_manager/server/workflow.py`**

```python
RETROSPECTIVE_TEMPLATE = """\
## Outcome
What was completed.

## Deviations
What changed compared with the Brief, and why.

## Lessons
What to reuse or avoid next time.

## Follow-ups
Open items left behind (text only; create new Lists yourself if they need tracking).
"""

LIST_FINISHED_HINT = (
    "Every Task in this List is now done or deferred. "
    "Write the Retrospective and call complete_list to close it."
)

WORKFLOW_TEXT = f"""\
You can track your work in ToDo Manager. Use it for work that has several steps or that the Human \
will want to review later.

Workflow:
1. Before starting multi-step work, call list_projects, then create_list with a Brief (the goal and \
context) and the planned Tasks. Lists created without a Project go to the Inbox.
2. Call start_task when you begin a Task. If a reply contains a notice that someone else is working \
on it, check with the Human before continuing.
3. Call complete_task when a Task is finished; add a short Retrospective when you learned something.
4. If a Task will not be done in this List, call defer_task with a reason. Do not leave stale Tasks open.
5. When every Task is done or deferred, call complete_list. A Retrospective is required. Use this \
structure:

{RETROSPECTIVE_TEMPLATE}
6. If the whole List is no longer wanted, call abandon_list with a reason.

Completing the last Task does not close the List; you must call complete_list yourself. \
Follow-ups in a Retrospective are text only; create new Lists for them if they need tracking.
"""
```

- [ ] **Step 5: Write `src/todo_manager/server/serialize.py`**

```python
from dataclasses import asdict
from datetime import date, datetime
from typing import Any

from ..domain.lists import progress
from ..domain.models import List, Project, Task


def _iso(value: date | datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def project_dict(project: Project) -> dict[str, Any]:
    return {
        "id": project.id,
        "name": project.name,
        "is_inbox": project.is_inbox,
        "archived": project.archived,
    }


def task_dict(task: Task) -> dict[str, Any]:
    return {
        "id": task.id,
        "list_id": task.list_id,
        "position": task.position,
        "title": task.title,
        "brief": task.brief,
        "retrospective": task.retrospective,
        "status": str(task.status),
        "defer_reason": task.defer_reason,
        "assignee": task.assignee,
        "deadline": _iso(task.deadline),
        "created_by": task.created_by,
        "completed_at": _iso(task.completed_at),
        "completed_by": task.completed_by,
    }


def list_dict(lst: List, include_tasks: bool = False) -> dict[str, Any]:
    current = progress(lst)
    data: dict[str, Any] = {
        "id": lst.id,
        "title": lst.title,
        "project": {"id": lst.project_id, "name": lst.project.name},
        "status": str(lst.status),
        "brief": lst.brief,
        "retrospective": lst.retrospective,
        "abandon_reason": lst.abandon_reason,
        "deadline": _iso(lst.deadline),
        "created_at": _iso(lst.created_at),
        "created_by": lst.created_by,
        "closed_at": _iso(lst.closed_at),
        "closed_by": lst.closed_by,
        "progress": asdict(current) if current else None,
        "task_count": len(lst.tasks),
    }
    if include_tasks:
        data["tasks"] = [task_dict(task) for task in lst.tasks]
    return data
```

- [ ] **Step 6: Run them to verify they pass**

Run: `uv run pytest tests/server -v`
Expected: `6 passed`

- [ ] **Step 7: Run the whole suite**

Run: `uv run pytest -q`
Expected: all tests pass (the 72 existing plus 6 new).

- [ ] **Step 8: Commit**

```bash
git add pyproject.toml uv.lock src/todo_manager/server tests/server
git commit -m "feat: add server dependencies, workflow text and serializers"
```

---

### Task 2: Authentication middleware, app factory, test harness

**Files:**
- Create: `src/todo_manager/server/auth.py`, `src/todo_manager/server/support.py`, `src/todo_manager/server/mcp_app.py`, `src/todo_manager/server/app.py`
- Test: `tests/server/conftest.py`, `tests/server/test_auth.py`

**Interfaces:**
- Consumes: `verify_agent_token`, `Actor`, `WORKFLOW_TEXT`, `make_engine`, `sqlite_url`, `init_db`, `Settings`
- Produces:
  - `current_actor: ContextVar[Actor | None]`
  - `AgentAuthMiddleware(app, session_factory, path: str = "/mcp")` — ASGI; only requests whose path equals `path` are authenticated (401 JSON + `WWW-Authenticate: Bearer` otherwise); sets `current_actor` to `Actor.agent(<token name>)` for the request
  - `build_mcp(session_factory) -> FastMCP` — registers tools via `tools_lists.register` and `tools_tasks.register` (added in Tasks 3-4; this task registers none, see Step 5)
  - `create_app(settings: Settings, engine: Engine | None = None) -> FastAPI` — creates the data dir, `init_db`, `GET /healthz` → `{"status": "ok"}`, mounts the authenticated MCP app at `/`; `app.state.settings`, `app.state.session_factory`
  - `support.unit_of_work(session_factory)`, `support.describe(error)`, `support.parse_date(value, field)`, `support.given(**values)`, `support.TaskInput`, `support.drafts_from(inputs)`, `support.with_notice(result, notice)` (used by Tasks 3-4; defined here so the tools tasks only add tools)
  - Test fixtures: `server` (`.http` TestClient, `.engine`), `connect(name) -> (McpClient, token_id)`, `claude`, `codex`; `McpClient.rpc(method, params=None, token=<own>)` (pass `token=None` for no header), `.call(name, **arguments) -> ToolResult(is_error, text, data)`, `.tool_names() -> set[str]`

- [ ] **Step 1: Write the test harness `tests/server/conftest.py`**

```python
from dataclasses import dataclass
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from todo_manager.config import load_settings
from todo_manager.domain.db import make_engine, sqlite_url
from todo_manager.domain.tokens import issue_agent_token
from todo_manager.server.app import create_app

_OWN = object()


@dataclass
class ToolResult:
    is_error: bool
    text: str
    data: dict


class McpClient:
    def __init__(self, http, token):
        self.http = http
        self.token = token

    def rpc(self, method, params=None, token=_OWN):
        headers = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}
        bearer = self.token if token is _OWN else token
        if bearer:
            headers["Authorization"] = f"Bearer {bearer}"
        payload = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}
        return self.http.post("/mcp", json=payload, headers=headers)

    def call(self, name, **arguments) -> ToolResult:
        body = self.rpc("tools/call", {"name": name, "arguments": arguments}).json()["result"]
        text = "".join(part.get("text", "") for part in body["content"])
        return ToolResult(body["isError"], text, body.get("structuredContent") or {})

    def tool_names(self) -> set[str]:
        return {tool["name"] for tool in self.rpc("tools/list").json()["result"]["tools"]}


@pytest.fixture
def server(tmp_path):
    settings = load_settings(cli={"data_dir": tmp_path}, env={})
    engine = make_engine(sqlite_url(tmp_path))
    app = create_app(settings, engine)
    # A non-localhost Host header proves remote access works.
    with TestClient(app, base_url="http://todo.example.com") as http:
        yield SimpleNamespace(http=http, engine=engine)
    engine.dispose()


@pytest.fixture
def connect(server):
    def make(name):
        with Session(server.engine) as session:
            row, token = issue_agent_token(session, name)
            session.commit()
            token_id = row.id
        return McpClient(server.http, token), token_id

    return make


@pytest.fixture
def claude(connect):
    return connect("claude")[0]


@pytest.fixture
def codex(connect):
    return connect("codex")[0]
```

- [ ] **Step 2: Write the failing tests `tests/server/test_auth.py`**

```python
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
```

- [ ] **Step 3: Run them to verify they fail**

Run: `uv run pytest tests/server/test_auth.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'todo_manager.server.app'`

- [ ] **Step 4: Write `src/todo_manager/server/auth.py`**

```python
import json
from contextvars import ContextVar

from sqlalchemy.orm import Session, sessionmaker

from ..domain.actors import Actor
from ..domain.tokens import verify_agent_token

current_actor: ContextVar[Actor | None] = ContextVar("current_actor", default=None)


class AgentAuthMiddleware:
    """Authenticates requests to one path with an Agent Token; other paths pass through."""

    def __init__(self, app, session_factory: sessionmaker[Session], path: str = "/mcp"):
        self.app = app
        self.session_factory = session_factory
        self.path = path

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["path"] != self.path:
            await self.app(scope, receive, send)
            return

        actor = self._authenticate(dict(scope["headers"]).get(b"authorization", b"").decode())
        if actor is None:
            body = json.dumps({"error": "A valid Agent Token is required"}).encode()
            await send({
                "type": "http.response.start",
                "status": 401,
                "headers": [(b"content-type", b"application/json"), (b"www-authenticate", b"Bearer")],
            })
            await send({"type": "http.response.body", "body": body})
            return

        reset = current_actor.set(actor)
        try:
            await self.app(scope, receive, send)
        finally:
            current_actor.reset(reset)

    def _authenticate(self, header: str) -> Actor | None:
        scheme, _, token = header.partition(" ")
        if scheme.lower() != "bearer" or not token.strip():
            return None
        with self.session_factory() as session:
            row = verify_agent_token(session, token.strip())
            session.commit()
            return Actor.agent(row.name) if row is not None else None
```

- [ ] **Step 5: Write `src/todo_manager/server/support.py`**

```python
import json
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date
from typing import Any

from mcp.server.fastmcp.exceptions import ToolError
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session, sessionmaker

from ..domain.actors import Actor
from ..domain.errors import DomainError, RuleViolation
from ..domain.lists import TaskDraft
from .auth import current_actor


class TaskInput(BaseModel):
    title: str
    brief: str = ""
    deadline: str | None = Field(default=None, description="Optional due date, YYYY-MM-DD")


def parse_date(value: str | None, field: str) -> date | None:
    if value is None:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise RuleViolation(f"{field} must be a date formatted YYYY-MM-DD, got {value!r}") from None


def drafts_from(inputs: list[TaskInput]) -> list[TaskDraft]:
    return [TaskDraft(item.title, item.brief, parse_date(item.deadline, "deadline")) for item in inputs]


def given(**values: Any) -> dict[str, Any]:
    """Keep only arguments the caller actually supplied (not None)."""
    return {key: value for key, value in values.items() if value is not None}


def with_notice(result: dict[str, Any], notice: str | None) -> dict[str, Any]:
    if notice:
        result["notice"] = notice
    return result


def describe(error: DomainError) -> str:
    details = getattr(error, "details", None)
    return f"{error}\n{json.dumps(details)}" if details else str(error)


@contextmanager
def unit_of_work(session_factory: sessionmaker[Session]) -> Iterator[tuple[Session, Actor]]:
    """One MCP tool call = one transaction attributed to the authenticated Agent."""
    actor = current_actor.get()
    if actor is None:
        raise ToolError("Not authenticated")
    with session_factory() as session:
        try:
            yield session, actor
            session.commit()
        except DomainError as error:
            session.rollback()
            raise ToolError(describe(error)) from error
        except BaseException:
            session.rollback()
            raise
```

- [ ] **Step 6: Write `src/todo_manager/server/mcp_app.py`** (tools are registered in Tasks 3 and 4)

```python
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from sqlalchemy.orm import Session, sessionmaker

from .workflow import WORKFLOW_TEXT


def build_mcp(session_factory: sessionmaker[Session]) -> FastMCP:
    mcp = FastMCP(
        "todo-manager",
        instructions=WORKFLOW_TEXT,
        stateless_http=True,
        json_response=True,
        streamable_http_path="/mcp",
        # Agents connect from other hosts; the bearer token is the access control.
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
    )
    return mcp
```

- [ ] **Step 7: Write `src/todo_manager/server/app.py`**

```python
from contextlib import asynccontextmanager

from fastapi import FastAPI
from sqlalchemy import Engine
from sqlalchemy.orm import sessionmaker

from ..config import Settings
from ..domain.db import init_db, make_engine, sqlite_url
from .auth import AgentAuthMiddleware
from .mcp_app import build_mcp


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

    app = FastAPI(title="todo-manager", lifespan=lifespan)
    app.state.settings = settings
    app.state.session_factory = session_factory

    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        return {"status": "ok"}

    # Keep this catch-all mount last: routes added later (Web UI) must be registered before it.
    app.mount("/", AgentAuthMiddleware(mcp_asgi, session_factory, path="/mcp"))
    return app
```

- [ ] **Step 8: Run the tests to verify they pass**

Run: `uv run pytest tests/server/test_auth.py -v`
Expected: `4 passed`. If `tools/list` or `initialize` fails because the SDK needs a different Accept header or path, fix the test harness minimally and describe it in the report; the request shape used here was verified against `mcp 1.29` with `stateless_http=True, json_response=True`.

- [ ] **Step 9: Commit**

```bash
git add src/todo_manager/server tests/server
git commit -m "feat: add FastAPI app with Agent Token authenticated MCP endpoint"
```

---

### Task 3: Project and List tools

**Files:**
- Create: `src/todo_manager/server/tools_lists.py`
- Modify: `src/todo_manager/server/mcp_app.py` (import and call `register`)
- Test: `tests/server/test_tools_lists.py`

**Interfaces:**
- Consumes: Task 1 serializers, Task 2 `support` helpers, domain services `projects`, `lists`
- Produces: `register(mcp: FastMCP, session_factory: sessionmaker[Session]) -> None` adding these tools (all return dicts):
  - `list_projects(include_archived: bool = False)` → `{"projects": [project_dict]}`
  - `create_project(name: str)` → `project_dict`
  - `list_lists(project_id: int | None = None, status: str = "open")` (`status` ∈ `open|done|abandoned|all`) → `{"lists": [list_dict]}`
  - `get_list(list_id: int)` → `list_dict(include_tasks=True)`
  - `create_list(title: str, project_id: int | None = None, brief: str = "", deadline: str | None = None, tasks: list[TaskInput] | None = None)` → `list_dict(include_tasks=True)`
  - `update_list(list_id: int, title=None, brief=None, retrospective=None, deadline=None, clear_deadline=False, project_id=None)` → `list_dict`
  - `complete_list(list_id: int, retrospective: str)`, `abandon_list(list_id: int, reason: str)`, `reopen_list(list_id: int)` → `list_dict`

- [ ] **Step 1: Write the failing tests `tests/server/test_tools_lists.py`**

```python
EXPECTED_LIST_TOOLS = {
    "list_projects", "create_project", "list_lists", "get_list", "create_list",
    "update_list", "complete_list", "abandon_list", "reopen_list",
}


def test_list_tools_are_registered(claude):
    assert EXPECTED_LIST_TOOLS <= claude.tool_names()


def test_create_list_is_attributed_to_the_token_agent_and_defaults_to_inbox(claude, codex):
    created = claude.call(
        "create_list", title="Ship v1", brief="Release it",
        tasks=[{"title": "a"}, {"title": "b", "deadline": "2027-01-31"}],
    )

    assert not created.is_error
    assert created.data["project"]["name"] == "Inbox"
    assert created.data["created_by"] == "agent:claude"
    fetched = codex.call("get_list", list_id=created.data["id"]).data
    assert [t["title"] for t in fetched["tasks"]] == ["a", "b"]
    assert fetched["tasks"][1]["deadline"] == "2027-01-31"
    assert fetched["progress"] == {"done": 0, "counted": 2, "deferred": 0}


def test_a_failed_call_persists_nothing(claude):
    failed = claude.call("create_list", title="L", tasks=[{"title": " "}])

    assert failed.is_error
    assert claude.call("list_lists", status="all").data["lists"] == []


def test_projects_can_be_created_and_listed(claude):
    work = claude.call("create_project", name="Work").data

    names = [p["name"] for p in claude.call("list_projects").data["projects"]]

    assert names == ["Inbox", "Work"]
    assert claude.call("create_project", name="Work").is_error
    assert work["is_inbox"] is False


def test_list_lists_filters_by_project_and_status(claude):
    work = claude.call("create_project", name="Work").data["id"]
    in_work = claude.call("create_list", title="A", project_id=work).data["id"]
    finished = claude.call("create_list", title="B").data["id"]
    claude.call("complete_list", list_id=finished, retrospective="done")

    def ids(**arguments):
        return [lst["id"] for lst in claude.call("list_lists", **arguments).data["lists"]]

    assert ids() == [in_work]
    assert ids(project_id=work) == [in_work]
    assert ids(status="done") == [finished]
    assert sorted(ids(status="all")) == sorted([in_work, finished])
    assert claude.call("list_lists", status="bogus").is_error


def test_complete_list_rejects_unfinished_tasks_and_a_blank_retrospective(claude):
    with_task = claude.call("create_list", title="L", tasks=[{"title": "a"}]).data["id"]
    unfinished = claude.call("complete_list", list_id=with_task, retrospective="x")
    assert unfinished.is_error and "remaining_tasks" in unfinished.text

    empty = claude.call("create_list", title="Solo").data["id"]
    assert claude.call("complete_list", list_id=empty, retrospective="  ").is_error

    done = claude.call("complete_list", list_id=empty, retrospective="## Outcome\nok")
    assert (done.data["status"], done.data["retrospective"]) == ("done", "## Outcome\nok")
    assert done.data["closed_by"] == "agent:claude"


def test_abandon_and_reopen(claude):
    list_id = claude.call("create_list", title="L").data["id"]

    assert claude.call("abandon_list", list_id=list_id, reason="").is_error
    abandoned = claude.call("abandon_list", list_id=list_id, reason="not needed")
    assert (abandoned.data["status"], abandoned.data["abandon_reason"]) == ("abandoned", "not needed")

    reopened = claude.call("reopen_list", list_id=list_id)
    assert (reopened.data["status"], reopened.data["abandon_reason"]) == ("open", "")


def test_update_list_sets_clears_and_moves(claude):
    work = claude.call("create_project", name="Work").data["id"]
    list_id = claude.call("create_list", title="Old").data["id"]

    updated = claude.call("update_list", list_id=list_id, title="New", deadline="2027-02-01", project_id=work)
    assert (updated.data["title"], updated.data["deadline"], updated.data["project"]["name"]) == (
        "New", "2027-02-01", "Work",
    )

    cleared = claude.call("update_list", list_id=list_id, clear_deadline=True)
    assert cleared.data["deadline"] is None
    assert claude.call("update_list", list_id=list_id, deadline="soon").is_error
    assert claude.call("get_list", list_id=9999).is_error
```

- [ ] **Step 2: Run them to verify they fail**

Run: `uv run pytest tests/server/test_tools_lists.py -v`
Expected: FAIL (tools are not registered; `tool_names` lacks them / calls return errors).

- [ ] **Step 3: Write `src/todo_manager/server/tools_lists.py`**

```python
from typing import Any

from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from sqlalchemy.orm import Session, sessionmaker

from ..domain import lists as lists_svc
from ..domain import projects as projects_svc
from .serialize import list_dict, project_dict
from .support import TaskInput, drafts_from, given, parse_date, unit_of_work
from .workflow import RETROSPECTIVE_TEMPLATE

STATUS_FILTERS = ("open", "done", "abandoned", "all")


def register(mcp: FastMCP, session_factory: sessionmaker[Session]) -> None:
    @mcp.tool()
    def list_projects(include_archived: bool = False) -> dict[str, Any]:
        """List Projects. The Inbox comes first; archived Projects are hidden unless requested."""
        with unit_of_work(session_factory) as (session, _actor):
            projects = projects_svc.list_projects(session, include_archived)
            return {"projects": [project_dict(p) for p in projects]}

    @mcp.tool()
    def create_project(name: str) -> dict[str, Any]:
        """Create a Project, a long-lived grouping of related Lists. Names are unique."""
        with unit_of_work(session_factory) as (session, actor):
            return project_dict(projects_svc.create_project(session, actor, name))

    @mcp.tool()
    def list_lists(project_id: int | None = None, status: str = "open") -> dict[str, Any]:
        """List Lists, optionally for one Project. status is open (default), done, abandoned or all."""
        if status not in STATUS_FILTERS:
            raise ToolError(f"status must be one of {', '.join(STATUS_FILTERS)}")
        with unit_of_work(session_factory) as (session, _actor):
            found = lists_svc.query_lists(
                session, project_id=project_id, status=None if status == "all" else status
            )
            return {"lists": [list_dict(lst) for lst in found]}

    @mcp.tool()
    def get_list(list_id: int) -> dict[str, Any]:
        """Get one List with its Tasks (in order), Progress and Retrospective."""
        with unit_of_work(session_factory) as (session, _actor):
            return list_dict(lists_svc.get_list(session, list_id), include_tasks=True)

    @mcp.tool()
    def create_list(
        title: str,
        project_id: int | None = None,
        brief: str = "",
        deadline: str | None = None,
        tasks: list[TaskInput] | None = None,
    ) -> dict[str, Any]:
        """Create a List with a Brief (goal and context) and optionally its planned Tasks.

        Without project_id the List goes to the Inbox. deadline is YYYY-MM-DD.
        """
        with unit_of_work(session_factory) as (session, actor):
            lst = lists_svc.create_list(
                session, actor, title,
                project_id=project_id, brief=brief,
                deadline=parse_date(deadline, "deadline"),
                tasks=drafts_from(tasks or []),
            )
            return list_dict(lst, include_tasks=True)

    @mcp.tool()
    def update_list(
        list_id: int,
        title: str | None = None,
        brief: str | None = None,
        retrospective: str | None = None,
        deadline: str | None = None,
        clear_deadline: bool = False,
        project_id: int | None = None,
    ) -> dict[str, Any]:
        """Change a List's title, Brief, Retrospective, Deadline (YYYY-MM-DD) or Project.

        Only the fields you pass are changed; set clear_deadline=true to remove the Deadline.
        """
        with unit_of_work(session_factory) as (session, actor):
            changes = given(title=title, brief=brief, retrospective=retrospective, project_id=project_id)
            if clear_deadline:
                changes["deadline"] = None
            elif deadline is not None:
                changes["deadline"] = parse_date(deadline, "deadline")
            lst = lists_svc.update_list(session, actor, list_id, **changes)
            return list_dict(lst)

    @mcp.tool(
        description=(
            "Mark a List done. Every Task must be done or deferred, and a Retrospective is "
            "required. Write it in Markdown using this structure:\n\n" + RETROSPECTIVE_TEMPLATE
        )
    )
    def complete_list(list_id: int, retrospective: str) -> dict[str, Any]:
        with unit_of_work(session_factory) as (session, actor):
            return list_dict(lists_svc.complete_list(session, actor, list_id, retrospective))

    @mcp.tool()
    def abandon_list(list_id: int, reason: str) -> dict[str, Any]:
        """Give up on a whole List. A reason is required."""
        with unit_of_work(session_factory) as (session, actor):
            return list_dict(lists_svc.abandon_list(session, actor, list_id, reason))

    @mcp.tool()
    def reopen_list(list_id: int) -> dict[str, Any]:
        """Reopen a done or abandoned List. Its Retrospective is kept."""
        with unit_of_work(session_factory) as (session, actor):
            return list_dict(lists_svc.reopen_list(session, actor, list_id))
```

- [ ] **Step 4: Modify `build_mcp` in `src/todo_manager/server/mcp_app.py`** — add `from . import tools_lists` to the imports and, before `return mcp`:

```python
    tools_lists.register(mcp, session_factory)
```

- [ ] **Step 5: Run the tests to verify they pass**

Run: `uv run pytest tests/server -v`
Expected: all pass (`test_auth.py`, `test_workflow.py`, `test_serialize.py` and the 8 new tests).

- [ ] **Step 6: Commit**

```bash
git add src/todo_manager/server tests/server
git commit -m "feat: add Project and List MCP tools"
```

---

### Task 4: Task tools

**Files:**
- Create: `src/todo_manager/server/tools_tasks.py`
- Modify: `src/todo_manager/server/mcp_app.py` (import and call `register`)
- Test: `tests/server/test_tools_tasks.py`

**Interfaces:**
- Consumes: Task 1 serializers, `LIST_FINISHED_HINT`, Task 2 `support` helpers, domain services `tasks`, `claim_notice`
- Produces: `register(mcp, session_factory)` adding (all return dicts; `task_dict` plus optional `notice` and `next_step`):
  - `add_tasks(list_id: int, tasks: list[TaskInput], position: int | None = None)` → `{"tasks": [task_dict]}`
  - `update_task(task_id: int, title=None, brief=None, retrospective=None, deadline=None, clear_deadline=False)`
  - `start_task(task_id: int)`, `complete_task(task_id: int, retrospective: str = "")`, `defer_task(task_id: int, reason: str)`, `reopen_task(task_id: int)`
  - `move_task(task_id: int, target_list_id: int, position: int | None = None)`
  - `delete_task(task_id: int)` → `{"deleted": task_id}`
- Behavior: for every tool acting on an existing Task the *notice* (`claim_notice` computed before the change) is added under `"notice"` when another Actor has the Task in progress. `complete_task` and `defer_task` add `"next_step": LIST_FINISHED_HINT` when, after the change, every Task in the List is done or deferred.

- [ ] **Step 1: Write the failing tests `tests/server/test_tools_tasks.py`**

```python
EXPECTED_TASK_TOOLS = {
    "add_tasks", "update_task", "start_task", "complete_task",
    "defer_task", "reopen_task", "move_task", "delete_task",
}


def make_list(client, *titles, **kwargs):
    return client.call("create_list", title="L", tasks=[{"title": t} for t in titles], **kwargs).data


def test_all_seventeen_tools_are_registered(claude):
    assert len(claude.tool_names()) == 17
    assert EXPECTED_TASK_TOOLS <= claude.tool_names()


def test_start_then_complete_the_last_task_hints_at_closing_the_list(claude):
    lst = make_list(claude, "a", "b")
    a, b = (t["id"] for t in lst["tasks"])

    started = claude.call("start_task", task_id=a).data
    assert (started["status"], started["assignee"]) == ("in_progress", "agent:claude")

    first = claude.call("complete_task", task_id=a, retrospective="smooth").data
    assert (first["status"], first["retrospective"]) == ("done", "smooth")
    assert "next_step" not in first

    last = claude.call("complete_task", task_id=b).data
    assert "complete_list" in last["next_step"]
    assert claude.call("get_list", list_id=lst["id"]).data["status"] == "open"


def test_deferring_the_last_unfinished_task_also_hints(claude):
    lst = make_list(claude, "a", "b")
    a, b = (t["id"] for t in lst["tasks"])
    claude.call("complete_task", task_id=a)

    assert claude.call("defer_task", task_id=b, reason=" ").is_error
    deferred = claude.call("defer_task", task_id=b, reason="out of scope").data

    assert (deferred["status"], deferred["defer_reason"]) == ("deferred", "out of scope")
    assert "complete_list" in deferred["next_step"]


def test_another_agent_gets_a_notice_for_a_task_in_progress(claude, codex):
    task_id = make_list(claude, "a")["tasks"][0]["id"]
    claude.call("start_task", task_id=task_id)

    result = codex.call("complete_task", task_id=task_id)

    assert not result.is_error
    assert "agent:claude" in result.data["notice"]
    assert result.data["completed_by"] == "agent:codex"
    assert "notice" not in claude.call("reopen_task", task_id=task_id).data


def test_add_tasks_inserts_at_a_position_and_move_task_changes_lists(claude):
    source = make_list(claude, "a", "b")
    target = make_list(claude, "t")

    added = claude.call("add_tasks", list_id=source["id"], tasks=[{"title": "x"}], position=1)
    assert [t["position"] for t in added.data["tasks"]] == [1]
    titles = [t["title"] for t in claude.call("get_list", list_id=source["id"]).data["tasks"]]
    assert titles == ["a", "x", "b"]

    moved = claude.call("move_task", task_id=added.data["tasks"][0]["id"], target_list_id=target["id"], position=0)
    assert (moved.data["list_id"], moved.data["position"]) == (target["id"], 0)
    assert claude.call("move_task", task_id=moved.data["id"], target_list_id=target["id"]).is_error


def test_update_task_and_reopen_keep_the_retrospective(claude):
    task_id = make_list(claude, "a")["tasks"][0]["id"]
    claude.call("complete_task", task_id=task_id, retrospective="first")

    reopened = claude.call("reopen_task", task_id=task_id).data
    assert (reopened["status"], reopened["retrospective"]) == ("open", "first")

    updated = claude.call(
        "update_task", task_id=task_id, title="A!", retrospective="second", deadline="2027-03-01"
    ).data
    assert (updated["title"], updated["retrospective"], updated["deadline"]) == ("A!", "second", "2027-03-01")
    assert claude.call("update_task", task_id=task_id, clear_deadline=True).data["deadline"] is None


def test_agents_delete_only_their_own_open_tasks(claude, codex):
    lst = make_list(claude, "mine")
    mine = lst["tasks"][0]["id"]
    [theirs] = codex.call("add_tasks", list_id=lst["id"], tasks=[{"title": "theirs"}]).data["tasks"]

    assert claude.call("delete_task", task_id=theirs["id"]).is_error
    assert claude.call("delete_task", task_id=mine).data == {"deleted": mine}
    remaining = [t["title"] for t in claude.call("get_list", list_id=lst["id"]).data["tasks"]]
    assert remaining == ["theirs"]
    assert claude.call("start_task", task_id=9999).is_error
```

- [ ] **Step 2: Run them to verify they fail**

Run: `uv run pytest tests/server/test_tools_tasks.py -v`
Expected: FAIL (task tools not registered).

- [ ] **Step 3: Write `src/todo_manager/server/tools_tasks.py`**

```python
from typing import Any

from mcp.server.fastmcp import FastMCP
from sqlalchemy.orm import Session, sessionmaker

from ..domain import tasks as tasks_svc
from ..domain.actors import Actor
from ..domain.models import Task, TaskStatus
from .serialize import task_dict
from .support import TaskInput, drafts_from, given, parse_date, unit_of_work, with_notice
from .workflow import LIST_FINISHED_HINT

FINISHED = (TaskStatus.DONE, TaskStatus.DEFERRED)


def _notice(session: Session, actor: Actor, task_id: int) -> str | None:
    """Computed before a change: afterwards the Task is no longer in progress."""
    return tasks_svc.claim_notice(tasks_svc.get_task(session, task_id), actor)


def _with_finish_hint(result: dict[str, Any], task: Task) -> dict[str, Any]:
    if all(sibling.status in FINISHED for sibling in task.parent_list.tasks):
        result["next_step"] = LIST_FINISHED_HINT
    return result


def register(mcp: FastMCP, session_factory: sessionmaker[Session]) -> None:
    @mcp.tool()
    def add_tasks(list_id: int, tasks: list[TaskInput], position: int | None = None) -> dict[str, Any]:
        """Add Tasks to an open List. They are appended, or inserted at a 0-based position."""
        with unit_of_work(session_factory) as (session, actor):
            added = tasks_svc.add_tasks(session, actor, list_id, drafts_from(tasks), position)
            return {"tasks": [task_dict(task) for task in added]}

    @mcp.tool()
    def update_task(
        task_id: int,
        title: str | None = None,
        brief: str | None = None,
        retrospective: str | None = None,
        deadline: str | None = None,
        clear_deadline: bool = False,
    ) -> dict[str, Any]:
        """Change a Task's title, Brief, Retrospective or Deadline (YYYY-MM-DD).

        Only the fields you pass are changed; set clear_deadline=true to remove the Deadline.
        """
        with unit_of_work(session_factory) as (session, actor):
            notice = _notice(session, actor, task_id)
            changes = given(title=title, brief=brief, retrospective=retrospective)
            if clear_deadline:
                changes["deadline"] = None
            elif deadline is not None:
                changes["deadline"] = parse_date(deadline, "deadline")
            task = tasks_svc.update_task(session, actor, task_id, **changes)
            return with_notice(task_dict(task), notice)

    @mcp.tool()
    def start_task(task_id: int) -> dict[str, Any]:
        """Mark a Task in progress and claim it. If someone else already has it, a notice is returned."""
        with unit_of_work(session_factory) as (session, actor):
            notice = _notice(session, actor, task_id)
            task = tasks_svc.start_task(session, actor, task_id)
            return with_notice(task_dict(task), notice)

    @mcp.tool()
    def complete_task(task_id: int, retrospective: str = "") -> dict[str, Any]:
        """Mark a Task done. A short Retrospective is encouraged but optional.

        When this finishes the last open Task, the reply says so; the List is not closed automatically.
        """
        with unit_of_work(session_factory) as (session, actor):
            notice = _notice(session, actor, task_id)
            task = tasks_svc.complete_task(session, actor, task_id, retrospective)
            return with_notice(_with_finish_hint(task_dict(task), task), notice)

    @mcp.tool()
    def defer_task(task_id: int, reason: str) -> dict[str, Any]:
        """Decide not to do a Task in this List. A reason is required; it can be reopened or moved later."""
        with unit_of_work(session_factory) as (session, actor):
            notice = _notice(session, actor, task_id)
            task = tasks_svc.defer_task(session, actor, task_id, reason)
            return with_notice(_with_finish_hint(task_dict(task), task), notice)

    @mcp.tool()
    def reopen_task(task_id: int) -> dict[str, Any]:
        """Reopen a done or deferred Task. Its Retrospective is kept. The List must be open."""
        with unit_of_work(session_factory) as (session, actor):
            notice = _notice(session, actor, task_id)
            task = tasks_svc.reopen_task(session, actor, task_id)
            return with_notice(task_dict(task), notice)

    @mcp.tool()
    def move_task(task_id: int, target_list_id: int, position: int | None = None) -> dict[str, Any]:
        """Move a Task to another open List, keeping its history. A deferred Task becomes open."""
        with unit_of_work(session_factory) as (session, actor):
            notice = _notice(session, actor, task_id)
            task = tasks_svc.move_task(session, actor, task_id, target_list_id, position)
            return with_notice(task_dict(task), notice)

    @mcp.tool()
    def delete_task(task_id: int) -> dict[str, Any]:
        """Delete a Task you created that is still open (to fix a mistaken breakdown)."""
        with unit_of_work(session_factory) as (session, actor):
            notice = _notice(session, actor, task_id)
            tasks_svc.delete_task(session, actor, task_id)
            return with_notice({"deleted": task_id}, notice)
```

- [ ] **Step 4: Modify `build_mcp` in `src/todo_manager/server/mcp_app.py`** — change the import to `from . import tools_lists, tools_tasks` and add, before `return mcp`:

```python
    tools_tasks.register(mcp, session_factory)
```

- [ ] **Step 5: Run the whole server suite**

Run: `uv run pytest tests/server -v`
Expected: all pass, including `test_complete_list_needs_finished_tasks_and_a_retrospective` from Task 3.

- [ ] **Step 6: Run the whole suite**

Run: `uv run pytest -q`
Expected: all tests pass.

- [ ] **Step 7: Commit**

```bash
git add src/todo_manager/server tests/server
git commit -m "feat: add Task MCP tools with in-progress notices and finish hints"
```

---

### Task 5: Command line and end-to-end smoke test

**Files:**
- Create: `src/todo_manager/cli.py`
- Test: `tests/test_cli.py`

**Interfaces:**
- Consumes: `load_settings`, `ConfigError`, `Settings`, `make_engine`, `sqlite_url`, `init_db`, `ensure_owner_token`, `reset_owner_token`, `create_app`
- Produces:
  - `prepare(settings: Settings) -> tuple[Engine, str | None]` — creates the data dir and database; returns the Owner Token plaintext only when it was just created
  - `main(argv: list[str] | None = None) -> int` — subcommands `serve` (`--host --port --data-dir --config --public-url`) and `reset-owner-token` (`--data-dir --config`)

- [ ] **Step 1: Write the failing tests `tests/test_cli.py`**

```python
from fastapi import FastAPI
from sqlalchemy.orm import Session

from todo_manager.cli import main, prepare
from todo_manager.config import load_settings
from todo_manager.domain.tokens import verify_owner_token


def test_prepare_returns_the_owner_token_only_once(tmp_path):
    settings = load_settings(cli={"data_dir": tmp_path}, env={})

    engine, first = prepare(settings)
    _engine, second = prepare(settings)

    assert first is not None and second is None
    with Session(engine) as session:
        assert verify_owner_token(session, first)
    engine.dispose()
    _engine.dispose()


def test_reset_owner_token_prints_a_working_new_token(tmp_path, capsys):
    prepare_settings = load_settings(cli={"data_dir": tmp_path}, env={})
    engine, old = prepare(prepare_settings)

    assert main(["reset-owner-token", "--data-dir", str(tmp_path)]) == 0

    printed = capsys.readouterr().out
    new = printed.split("Owner Token:")[1].split()[0]
    with Session(engine) as session:
        assert verify_owner_token(session, new)
        assert not verify_owner_token(session, old)
    engine.dispose()


def test_serve_prints_the_owner_token_and_starts_uvicorn(tmp_path, monkeypatch, capsys):
    started = {}
    monkeypatch.setattr("uvicorn.run", lambda app, **kwargs: started.update(app=app, **kwargs))

    code = main(["serve", "--data-dir", str(tmp_path), "--host", "0.0.0.0", "--port", "9123"])

    assert code == 0
    assert isinstance(started["app"], FastAPI)
    assert (started["host"], started["port"]) == ("0.0.0.0", 9123)
    assert "Owner Token:" in capsys.readouterr().out
    started["app"].state.session_factory.kw["bind"].dispose()


def test_invalid_config_is_reported_without_a_traceback(tmp_path, capsys):
    (tmp_path / "config.toml").write_text("port = 0\n", encoding="utf-8")

    assert main(["serve", "--data-dir", str(tmp_path)]) == 2
    assert "port" in capsys.readouterr().err
```

- [ ] **Step 2: Run them to verify they fail**

Run: `uv run pytest tests/test_cli.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'todo_manager.cli'`

- [ ] **Step 3: Write `src/todo_manager/cli.py`**

```python
import argparse
import sys
from pathlib import Path

from sqlalchemy import Engine
from sqlalchemy.orm import Session

from .config import ConfigError, Settings, load_settings
from .domain.db import init_db, make_engine, sqlite_url
from .domain.tokens import ensure_owner_token, reset_owner_token
from .server.app import create_app


def prepare(settings: Settings) -> tuple[Engine, str | None]:
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    engine = make_engine(sqlite_url(settings.data_dir))
    init_db(engine)
    with Session(engine) as session:
        owner_token = ensure_owner_token(session)
        session.commit()
    return engine, owner_token


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="todo-manager")
    commands = parser.add_subparsers(dest="command", required=True)

    serve = commands.add_parser("serve", help="Run the web UI and MCP server")
    serve.add_argument("--host")
    serve.add_argument("--port", type=int)
    serve.add_argument("--data-dir", type=Path)
    serve.add_argument("--config", type=Path)
    serve.add_argument("--public-url")

    reset = commands.add_parser("reset-owner-token", help="Issue a new Owner Token")
    reset.add_argument("--data-dir", type=Path)
    reset.add_argument("--config", type=Path)
    return parser


def _print_owner_token(token: str, headline: str) -> None:
    print(f"{headline}\nOwner Token: {token}\nStore it now; it cannot be shown again.")


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    cli = {key: getattr(args, key, None) for key in ("data_dir", "config", "host", "port", "public_url")}
    try:
        settings = load_settings(cli=cli)
    except ConfigError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2

    engine, first_token = prepare(settings)

    if args.command == "reset-owner-token":
        with Session(engine) as session:
            token = reset_owner_token(session)
            session.commit()
        _print_owner_token(token, "A new Owner Token was issued.")
        engine.dispose()
        return 0

    if first_token:
        _print_owner_token(first_token, "First start: an Owner Token was generated.")

    import uvicorn  # imported here so tests can patch uvicorn.run

    uvicorn.run(create_app(settings, engine), host=settings.host, port=settings.port)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
```

- [ ] **Step 4: Run them to verify they pass**

Run: `uv run pytest tests/test_cli.py -v`
Expected: `4 passed`. (If `session_factory.kw["bind"]` is not available in the installed SQLAlchemy, replace that cleanup line with `engine` disposal via `started["app"].state.session_factory.kw["bind"]`'s documented equivalent, or simply drop the line; it only prevents a ResourceWarning.)

- [ ] **Step 5: Run the whole suite**

Run: `uv run pytest -q`
Expected: all tests pass.

- [ ] **Step 6: Smoke-test the real server (manual verification, no code change)**

Run in one shell: `uv run todo-manager serve --data-dir .smoke-data --port 8765` and note the printed Owner Token line.
Then in another shell:

```powershell
curl.exe -s http://127.0.0.1:8765/healthz
curl.exe -s -o NUL -w "%{http_code}" -X POST http://127.0.0.1:8765/mcp
```

Expected: `{"status":"ok"}` and `401`.
Then issue an Agent Token and call a tool (this is the only way until plan 3 adds the Tokens page):

```powershell
uv run python -c "from sqlalchemy.orm import Session; from todo_manager.domain.db import make_engine, sqlite_url; from todo_manager.domain.tokens import issue_agent_token; from pathlib import Path; e=make_engine(sqlite_url(Path('.smoke-data'))); s=Session(e); r,t=issue_agent_token(s,'smoke'); s.commit(); print(t)"
```

```powershell
curl.exe -s -X POST http://127.0.0.1:8765/mcp -H "Authorization: Bearer <TOKEN>" -H "Content-Type: application/json" -H "Accept: application/json, text/event-stream" -d "{\"jsonrpc\":\"2.0\",\"id\":1,\"method\":\"tools/call\",\"params\":{\"name\":\"create_list\",\"arguments\":{\"title\":\"Smoke\"}}}"
```

Expected: a JSON-RPC result whose `structuredContent.created_by` is `agent:smoke`. Stop the server, then delete `.smoke-data` and add `.smoke-data/` to `.gitignore`.

- [ ] **Step 7: Commit**

```bash
git add src/todo_manager/cli.py tests/test_cli.py .gitignore
git commit -m "feat: add todo-manager serve and reset-owner-token commands"
```
