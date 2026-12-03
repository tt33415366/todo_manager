# Core Domain Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the project skeleton, configuration loading, and the complete domain layer (Projects, Lists, Tasks, Activity, tokens) on SQLite, fully covered by tests, with no web or MCP code yet.

**Architecture:** A `src/`-layout Python package `todo_manager`. `config.py` resolves settings from CLI flags, environment, and a TOML file. `domain/` holds SQLAlchemy models plus one service module per concept; service functions take a `Session` and an `Actor`, enforce the rules in `docs/spec.md`, record Activity, and `flush()` but never `commit()` — the caller (MCP tool or web handler, in later plans) owns the transaction.

**Tech Stack:** Python ≥ 3.11, uv, SQLAlchemy 2.0, pytest.

## Roadmap

This is plan 1 of 4. Later plans, written after this one is merged:

1. **Core domain** (this plan)
2. **Server and MCP**: `todo-manager serve` / `reset-owner-token` CLI, FastAPI app, bearer-token auth, MCP tools and the shared workflow instructions text
3. **Web UI**: Owner Token login, overview, List detail, history timeline, Tokens page, Config page, HTMX polling
4. **Setup guide**: address discovery (`psutil`, Tailscale), per-client snippets, issue-and-fill token flow

## Global Constraints

- Python `>=3.11` (`tomllib`, `StrEnum`); the dev machine has Python 3.14.
- Dependencies in this plan: `sqlalchemy>=2.0`; dev: `pytest>=8`. Nothing else.
- Use the vocabulary in `CONTEXT.md` for every identifier and message: Project, List, Task, Brief, Retrospective, Activity, Actor, Deferred, Abandoned. Never "todo list", "item", "description".
- List statuses: `open`, `done`, `abandoned`. Task statuses: `open`, `in_progress`, `done`, `deferred`.
- Actor labels stored in the database: `"human"` for the Human, `"agent:<name>"` for an Agent.
- Timestamps are naive UTC (`models.utcnow()`).
- Service functions `flush()` and never `commit()`.
- Code, comments and commit messages in English.

## File Structure

```
pyproject.toml
.gitignore
src/todo_manager/
  __init__.py
  config.py              # Settings + load_settings (CLI > env > TOML > defaults)
  domain/
    __init__.py
    actors.py            # Actor (human / agent) and its label
    errors.py            # DomainError, NotFoundError, RuleViolation, PermissionDenied
    common.py            # UNSET sentinel, require_text
    models.py            # SQLAlchemy models + status enums + utcnow
    db.py                # make_engine, init_db (creates Inbox), sqlite_url
    activity.py          # record, for_list
    projects.py          # Project service
    lists.py             # List service, TaskDraft, Progress, build_task
    tasks.py             # Task service
    tokens.py            # Agent Token / Owner Token service
tests/
  conftest.py
  test_smoke.py
  test_config.py
  domain/
    __init__.py
    test_db.py
    test_projects.py
    test_lists.py
    test_tasks.py
    test_list_lifecycle.py
    test_tokens.py
```

---

### Task 1: Project scaffold

**Files:**
- Create: `pyproject.toml`, `.gitignore`, `src/todo_manager/__init__.py`, `tests/test_smoke.py`

**Interfaces:**
- Produces: importable package `todo_manager` with `__version__ = "0.1.0"`; `uv run pytest` works.

- [ ] **Step 1: Install uv (not present on this machine)**

Run: `powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"`
Then open a new shell and run: `uv --version`
Expected: `uv 0.x.y ...`

- [ ] **Step 2: Initialise git**

Run: `git init` in `D:\SourceCode\ToDo_manager`
Expected: `Initialized empty Git repository ...`

- [ ] **Step 3: Write `pyproject.toml`**

```toml
[project]
name = "todo-manager"
version = "0.1.0"
description = "A ToDo manager shared by one Human and their Agents"
requires-python = ">=3.11"
dependencies = [
    "sqlalchemy>=2.0",
]

[dependency-groups]
dev = [
    "pytest>=8",
]

[build-system]
requires = ["hatchling"]
build-backend = "hatchling.build"

[tool.pytest.ini_options]
testpaths = ["tests"]
```

- [ ] **Step 4: Write `.gitignore`**

```gitignore
.venv/
__pycache__/
.pytest_cache/
*.db
```

- [ ] **Step 5: Write the failing smoke test `tests/test_smoke.py`**

```python
import todo_manager


def test_package_version():
    assert todo_manager.__version__ == "0.1.0"
```

- [ ] **Step 6: Run it to verify it fails**

Run: `uv run pytest tests/test_smoke.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'todo_manager'` (uv creates `.venv` and installs deps first).

- [ ] **Step 7: Write `src/todo_manager/__init__.py`**

```python
__version__ = "0.1.0"
```

- [ ] **Step 8: Run it to verify it passes**

Run: `uv run pytest tests/test_smoke.py -v`
Expected: `1 passed`

- [ ] **Step 9: Commit**

```bash
git add .
git commit -m "chore: scaffold todo-manager package with uv and pytest"
```

---

### Task 2: Configuration loading

**Files:**
- Create: `src/todo_manager/config.py`
- Test: `tests/test_config.py`

**Interfaces:**
- Produces:
  - `class ConfigError(Exception)`
  - `@dataclass(frozen=True) class Settings: data_dir: Path; config_path: Path; host: str = "127.0.0.1"; port: int = 8765; public_url: str | None = None; poll_interval_seconds: int = 15`
  - `load_settings(cli: Mapping[str, object] | None = None, env: Mapping[str, str] | None = None) -> Settings` — `cli` keys: `data_dir`, `config`, `host`, `port`, `public_url`, `poll_interval_seconds`; `None` values are ignored. Writes a commented default config file if the file is missing.

- [ ] **Step 1: Write the failing tests `tests/test_config.py`**

```python
import pytest

from todo_manager.config import ConfigError, load_settings


def test_generates_default_file_and_returns_defaults(tmp_path):
    settings = load_settings(cli={"data_dir": tmp_path}, env={})

    assert settings.config_path == tmp_path / "config.toml"
    assert settings.config_path.exists()
    assert (settings.host, settings.port, settings.public_url, settings.poll_interval_seconds) == (
        "127.0.0.1",
        8765,
        None,
        15,
    )


def test_precedence_cli_over_env_over_file(tmp_path):
    (tmp_path / "config.toml").write_text(
        'host = "0.0.0.0"\nport = 9000\npublic_url = "https://todo.example.com"\n',
        encoding="utf-8",
    )
    env = {"TODO_MANAGER_PORT": "9100"}

    from_file_and_env = load_settings(cli={"data_dir": tmp_path}, env=env)
    assert from_file_and_env.host == "0.0.0.0"
    assert from_file_and_env.port == 9100
    assert from_file_and_env.public_url == "https://todo.example.com"

    from_cli = load_settings(cli={"data_dir": tmp_path, "port": 9200, "host": None}, env=env)
    assert from_cli.port == 9200
    assert from_cli.host == "0.0.0.0"


def test_data_dir_and_config_path_from_env(tmp_path):
    custom_config = tmp_path / "elsewhere.toml"
    custom_config.write_text("port = 9300\n", encoding="utf-8")
    env = {"TODO_MANAGER_DATA_DIR": str(tmp_path / "data"), "TODO_MANAGER_CONFIG": str(custom_config)}

    settings = load_settings(env=env)

    assert settings.data_dir == tmp_path / "data"
    assert settings.config_path == custom_config
    assert settings.port == 9300


def test_empty_public_url_means_unset(tmp_path):
    (tmp_path / "config.toml").write_text('public_url = ""\n', encoding="utf-8")
    assert load_settings(cli={"data_dir": tmp_path}, env={}).public_url is None


def test_unknown_key_is_rejected(tmp_path):
    (tmp_path / "config.toml").write_text('data_dir = "x"\n', encoding="utf-8")
    with pytest.raises(ConfigError, match="data_dir"):
        load_settings(cli={"data_dir": tmp_path}, env={})


def test_invalid_port_is_rejected(tmp_path):
    with pytest.raises(ConfigError, match="port"):
        load_settings(cli={"data_dir": tmp_path}, env={"TODO_MANAGER_PORT": "abc"})
```

- [ ] **Step 2: Run them to verify they fail**

Run: `uv run pytest tests/test_config.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'todo_manager.config'`

- [ ] **Step 3: Write `src/todo_manager/config.py`**

```python
import os
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

ENV_PREFIX = "TODO_MANAGER_"
DEFAULT_DATA_DIR = Path.home() / ".todo-manager"
FILE_KEYS = {"host": str, "port": int, "public_url": str, "poll_interval_seconds": int}

DEFAULT_CONFIG_TEXT = """\
# todo-manager configuration.
# Precedence: command-line flags > TODO_MANAGER_* environment variables > this file > defaults.
# The data directory is not set here; use --data-dir or TODO_MANAGER_DATA_DIR.

# Address the server listens on. Use "0.0.0.0" so Agents on other devices can connect.
host = "127.0.0.1"
port = 8765

# URL Agents use to reach this server, e.g. "https://todo.example.com".
# Leave unset to pick an address on the setup guide page.
# public_url = ""

# How often open pages refresh, in seconds.
poll_interval_seconds = 15
"""


class ConfigError(Exception):
    pass


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    config_path: Path
    host: str = "127.0.0.1"
    port: int = 8765
    public_url: str | None = None
    poll_interval_seconds: int = 15


def load_settings(
    cli: Mapping[str, object] | None = None,
    env: Mapping[str, str] | None = None,
) -> Settings:
    cli = {key: value for key, value in (cli or {}).items() if value is not None}
    env = os.environ if env is None else env

    data_dir = Path(cli.get("data_dir") or env.get(ENV_PREFIX + "DATA_DIR") or DEFAULT_DATA_DIR).expanduser()
    config_path = Path(
        cli.get("config") or env.get(ENV_PREFIX + "CONFIG") or data_dir / "config.toml"
    ).expanduser()

    if not config_path.exists():
        config_path.parent.mkdir(parents=True, exist_ok=True)
        config_path.write_text(DEFAULT_CONFIG_TEXT, encoding="utf-8")
    with config_path.open("rb") as file:
        file_values = tomllib.load(file)

    unknown = sorted(set(file_values) - set(FILE_KEYS))
    if unknown:
        raise ConfigError(f"Unknown keys in {config_path}: {', '.join(unknown)}")

    values: dict[str, object] = {}
    for key, convert in FILE_KEYS.items():
        env_value = env.get(ENV_PREFIX + key.upper())
        if key in cli:
            raw = cli[key]
        elif env_value is not None:
            raw = env_value
        elif key in file_values:
            raw = file_values[key]
        else:
            continue
        try:
            values[key] = convert(raw)
        except (TypeError, ValueError) as error:
            raise ConfigError(f"Invalid value for {key}: {raw!r}") from error

    if not values.get("public_url"):
        values.pop("public_url", None)

    return Settings(data_dir=data_dir, config_path=config_path, **values)
```

- [ ] **Step 4: Run them to verify they pass**

Run: `uv run pytest tests/test_config.py -v`
Expected: `6 passed`

- [ ] **Step 5: Commit**

```bash
git add src/todo_manager/config.py tests/test_config.py
git commit -m "feat: load settings from CLI, environment and TOML config file"
```

---

### Task 3: Models, database, Actor, Activity

**Files:**
- Create: `src/todo_manager/domain/__init__.py` (empty), `src/todo_manager/domain/actors.py`, `src/todo_manager/domain/errors.py`, `src/todo_manager/domain/common.py`, `src/todo_manager/domain/models.py`, `src/todo_manager/domain/db.py`, `src/todo_manager/domain/activity.py`
- Test: `tests/conftest.py`, `tests/domain/__init__.py` (empty), `tests/domain/test_db.py`

**Interfaces:**
- Produces:
  - `Actor(kind: Literal["human", "agent"], name: str)`, `Actor.human()`, `Actor.agent(name)`, `.is_agent -> bool`, `.label -> str`
  - `DomainError`, `NotFoundError(DomainError)`, `RuleViolation(DomainError)` with `.details: dict`, `PermissionDenied(DomainError)`
  - `UNSET` sentinel; `require_text(value: str, field: str) -> str` (strips, raises `RuleViolation` if empty)
  - Models `Project`, `List`, `Task`, `Activity`, `AgentToken`, `Setting`; enums `ListStatus`, `TaskStatus`; `utcnow() -> datetime`
  - Relationships: `Project.lists`, `List.project`, `List.tasks` (ordered by `Task.position`), `Task.parent_list`
  - `make_engine(url: str) -> Engine`, `sqlite_url(data_dir: Path) -> str`, `init_db(engine) -> None`, `INBOX_NAME = "Inbox"`
  - `record(session, actor, action, *, project_id=None, list_id=None, task_id=None, detail="") -> Activity`, `for_list(session, list_id) -> list[Activity]`
  - Test fixtures `session`, `human`, `agent` (`agent:claude`), `other_agent` (`agent:codex`)

- [ ] **Step 1: Write `tests/conftest.py`**

```python
import pytest
from sqlalchemy.orm import Session

from todo_manager.domain.actors import Actor
from todo_manager.domain.db import init_db, make_engine


@pytest.fixture
def session():
    engine = make_engine("sqlite://")
    init_db(engine)
    with Session(engine) as session:
        yield session
    engine.dispose()


@pytest.fixture
def human():
    return Actor.human()


@pytest.fixture
def agent():
    return Actor.agent("claude")


@pytest.fixture
def other_agent():
    return Actor.agent("codex")
```

- [ ] **Step 2: Write the failing tests `tests/domain/test_db.py`**

```python
from sqlalchemy import select
from sqlalchemy.orm import Session

from todo_manager.domain.activity import for_list, record
from todo_manager.domain.actors import Actor
from todo_manager.domain.db import INBOX_NAME, init_db, make_engine, sqlite_url
from todo_manager.domain.models import Project


def test_init_db_creates_a_single_inbox():
    engine = make_engine("sqlite://")
    init_db(engine)
    init_db(engine)

    with Session(engine) as session:
        inboxes = session.scalars(select(Project).where(Project.is_inbox)).all()

    assert [project.name for project in inboxes] == [INBOX_NAME]


def test_sqlite_url_points_into_data_dir(tmp_path):
    assert sqlite_url(tmp_path) == f"sqlite:///{(tmp_path / 'todo.db').as_posix()}"


def test_actor_labels():
    assert Actor.human().label == "human"
    assert Actor.agent("claude").label == "agent:claude"
    assert Actor.agent("claude").is_agent
    assert not Actor.human().is_agent


def test_record_and_read_activity(session, agent):
    record(session, agent, "list.created", list_id=7, detail="Ship v1")

    [entry] = for_list(session, 7)

    assert (entry.actor, entry.action, entry.detail) == ("agent:claude", "list.created", "Ship v1")
    assert entry.at is not None
```

- [ ] **Step 3: Run them to verify they fail**

Run: `uv run pytest tests/domain/test_db.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'todo_manager.domain'`

- [ ] **Step 4: Write `src/todo_manager/domain/actors.py`**

```python
from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True)
class Actor:
    kind: Literal["human", "agent"]
    name: str

    @classmethod
    def human(cls) -> "Actor":
        return cls("human", "Human")

    @classmethod
    def agent(cls, name: str) -> "Actor":
        return cls("agent", name)

    @property
    def is_agent(self) -> bool:
        return self.kind == "agent"

    @property
    def label(self) -> str:
        return f"agent:{self.name}" if self.is_agent else "human"
```

- [ ] **Step 5: Write `src/todo_manager/domain/errors.py`**

```python
class DomainError(Exception):
    """A rule violation to be reported back to the Actor."""


class NotFoundError(DomainError):
    pass


class RuleViolation(DomainError):
    def __init__(self, message: str, details: dict | None = None):
        super().__init__(message)
        self.details = details or {}


class PermissionDenied(DomainError):
    pass
```

- [ ] **Step 6: Write `src/todo_manager/domain/common.py`**

```python
from typing import Any

from .errors import RuleViolation


class _Unset:
    def __repr__(self) -> str:
        return "UNSET"


# Distinguishes "argument not given" from an explicit None (e.g. clearing a Deadline).
UNSET: Any = _Unset()


def require_text(value: str, field: str) -> str:
    value = value.strip()
    if not value:
        raise RuleViolation(f"{field} must not be empty")
    return value
```

- [ ] **Step 7: Write `src/todo_manager/domain/models.py`**

```python
from datetime import UTC, date, datetime
from enum import StrEnum

from sqlalchemy import ForeignKey, String, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def utcnow() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


class ListStatus(StrEnum):
    OPEN = "open"
    DONE = "done"
    ABANDONED = "abandoned"


class TaskStatus(StrEnum):
    OPEN = "open"
    IN_PROGRESS = "in_progress"
    DONE = "done"
    DEFERRED = "deferred"


class Base(DeclarativeBase):
    pass


class Project(Base):
    __tablename__ = "projects"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200), unique=True)
    is_inbox: Mapped[bool] = mapped_column(default=False)
    archived: Mapped[bool] = mapped_column(default=False)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)

    lists: Mapped[list["List"]] = relationship(back_populates="project", cascade="all, delete-orphan")


class List(Base):
    __tablename__ = "lists"

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    title: Mapped[str] = mapped_column(String(500))
    brief: Mapped[str] = mapped_column(Text, default="")
    retrospective: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(20), default=ListStatus.OPEN)
    abandon_reason: Mapped[str] = mapped_column(Text, default="")
    deadline: Mapped[date | None]
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    created_by: Mapped[str] = mapped_column(String(200))
    closed_at: Mapped[datetime | None]
    closed_by: Mapped[str | None] = mapped_column(String(200))

    project: Mapped[Project] = relationship(back_populates="lists")
    tasks: Mapped[list["Task"]] = relationship(
        back_populates="parent_list", cascade="all, delete-orphan", order_by="Task.position"
    )


class Task(Base):
    __tablename__ = "tasks"

    id: Mapped[int] = mapped_column(primary_key=True)
    list_id: Mapped[int] = mapped_column(ForeignKey("lists.id"), index=True)
    position: Mapped[int]
    title: Mapped[str] = mapped_column(String(500))
    brief: Mapped[str] = mapped_column(Text, default="")
    retrospective: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(20), default=TaskStatus.OPEN)
    defer_reason: Mapped[str] = mapped_column(Text, default="")
    assignee: Mapped[str | None] = mapped_column(String(200))
    deadline: Mapped[date | None]
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    created_by: Mapped[str] = mapped_column(String(200))
    completed_at: Mapped[datetime | None]
    completed_by: Mapped[str | None] = mapped_column(String(200))

    parent_list: Mapped[List] = relationship(back_populates="tasks")


class Activity(Base):
    __tablename__ = "activities"

    id: Mapped[int] = mapped_column(primary_key=True)
    at: Mapped[datetime] = mapped_column(default=utcnow)
    actor: Mapped[str] = mapped_column(String(200))
    action: Mapped[str] = mapped_column(String(50))
    # Plain ids, not foreign keys: Activity outlives deleted Tasks.
    project_id: Mapped[int | None] = mapped_column(index=True)
    list_id: Mapped[int | None] = mapped_column(index=True)
    task_id: Mapped[int | None] = mapped_column(index=True)
    detail: Mapped[str] = mapped_column(Text, default="")


class AgentToken(Base):
    __tablename__ = "agent_tokens"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    revoked_at: Mapped[datetime | None]
    last_used_at: Mapped[datetime | None]


class Setting(Base):
    __tablename__ = "settings"

    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    value: Mapped[str] = mapped_column(Text)
```

- [ ] **Step 8: Write `src/todo_manager/domain/db.py`**

```python
from pathlib import Path

from sqlalchemy import Engine, create_engine, event, select
from sqlalchemy.orm import Session

from .models import Base, Project

INBOX_NAME = "Inbox"


def sqlite_url(data_dir: Path) -> str:
    return f"sqlite:///{(data_dir / 'todo.db').as_posix()}"


def make_engine(url: str) -> Engine:
    engine = create_engine(url)

    @event.listens_for(engine, "connect")
    def _enable_foreign_keys(dbapi_connection, _record):
        dbapi_connection.execute("PRAGMA foreign_keys=ON")

    return engine


def init_db(engine: Engine) -> None:
    Base.metadata.create_all(engine)
    with Session(engine) as session, session.begin():
        if session.scalar(select(Project).where(Project.is_inbox)) is None:
            session.add(Project(name=INBOX_NAME, is_inbox=True))
```

- [ ] **Step 9: Write `src/todo_manager/domain/activity.py`**

```python
from sqlalchemy import select
from sqlalchemy.orm import Session

from .actors import Actor
from .models import Activity


def record(
    session: Session,
    actor: Actor,
    action: str,
    *,
    project_id: int | None = None,
    list_id: int | None = None,
    task_id: int | None = None,
    detail: str = "",
) -> Activity:
    entry = Activity(
        actor=actor.label,
        action=action,
        project_id=project_id,
        list_id=list_id,
        task_id=task_id,
        detail=detail,
    )
    session.add(entry)
    return entry


def for_list(session: Session, list_id: int) -> list[Activity]:
    stmt = select(Activity).where(Activity.list_id == list_id).order_by(Activity.at, Activity.id)
    return list(session.scalars(stmt))
```

- [ ] **Step 10: Create the empty files `src/todo_manager/domain/__init__.py` and `tests/domain/__init__.py`, then run the tests**

Run: `uv run pytest tests/domain/test_db.py -v`
Expected: `4 passed`

- [ ] **Step 11: Commit**

```bash
git add src/todo_manager/domain tests/conftest.py tests/domain
git commit -m "feat: add domain models, SQLite setup with Inbox, Actor and Activity log"
```

---

### Task 4: Project service

**Files:**
- Create: `src/todo_manager/domain/projects.py`
- Test: `tests/domain/test_projects.py`

**Interfaces:**
- Consumes: `record`, `Actor`, `require_text`, errors, `Project`, `Activity` (Task 3)
- Produces:
  - `get_inbox(session) -> Project`
  - `get_project(session, project_id: int) -> Project` (raises `NotFoundError`)
  - `list_projects(session, include_archived: bool = False) -> list[Project]` (Inbox first, then by name)
  - `create_project(session, actor, name: str) -> Project`
  - `set_archived(session, actor, project_id: int, archived: bool) -> Project`
  - `delete_project(session, actor, project_id: int) -> None` (Human only)
- Activity actions: `project.created`, `project.archived`, `project.unarchived`

- [ ] **Step 1: Write the failing tests `tests/domain/test_projects.py`**

```python
import pytest
from sqlalchemy import select

from todo_manager.domain.errors import NotFoundError, PermissionDenied, RuleViolation
from todo_manager.domain.models import Activity
from todo_manager.domain.projects import (
    create_project,
    delete_project,
    get_inbox,
    get_project,
    list_projects,
    set_archived,
)


def test_list_projects_puts_inbox_first_and_hides_archived(session, human):
    beta = create_project(session, human, "Beta")
    create_project(session, human, "Alpha")
    set_archived(session, human, beta.id, True)

    assert [p.name for p in list_projects(session)] == ["Inbox", "Alpha"]
    assert [p.name for p in list_projects(session, include_archived=True)] == ["Inbox", "Alpha", "Beta"]


def test_create_project_rejects_blank_and_duplicate_names(session, agent):
    with pytest.raises(RuleViolation):
        create_project(session, agent, "   ")
    create_project(session, agent, "Work")
    with pytest.raises(RuleViolation):
        create_project(session, agent, "Work")


def test_create_project_records_activity(session, agent):
    project = create_project(session, agent, "Work")

    [entry] = session.scalars(select(Activity).where(Activity.project_id == project.id)).all()

    assert (entry.action, entry.actor, entry.detail) == ("project.created", "agent:claude", "Work")


def test_inbox_cannot_be_archived_or_deleted(session, human):
    inbox = get_inbox(session)
    with pytest.raises(RuleViolation):
        set_archived(session, human, inbox.id, True)
    with pytest.raises(RuleViolation):
        delete_project(session, human, inbox.id)


def test_only_the_human_deletes_projects(session, human, agent):
    project = create_project(session, human, "Temp")

    with pytest.raises(PermissionDenied):
        delete_project(session, agent, project.id)
    delete_project(session, human, project.id)

    with pytest.raises(NotFoundError):
        get_project(session, project.id)
```

- [ ] **Step 2: Run them to verify they fail**

Run: `uv run pytest tests/domain/test_projects.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'todo_manager.domain.projects'`

- [ ] **Step 3: Write `src/todo_manager/domain/projects.py`**

```python
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from .activity import record
from .actors import Actor
from .common import require_text
from .errors import NotFoundError, PermissionDenied, RuleViolation
from .models import Activity, Project


def get_inbox(session: Session) -> Project:
    return session.scalars(select(Project).where(Project.is_inbox)).one()


def get_project(session: Session, project_id: int) -> Project:
    project = session.get(Project, project_id)
    if project is None:
        raise NotFoundError(f"Project {project_id} not found")
    return project


def list_projects(session: Session, include_archived: bool = False) -> list[Project]:
    stmt = select(Project).order_by(Project.is_inbox.desc(), Project.name)
    if not include_archived:
        stmt = stmt.where(Project.archived.is_(False))
    return list(session.scalars(stmt))


def create_project(session: Session, actor: Actor, name: str) -> Project:
    name = require_text(name, "name")
    if session.scalar(select(Project).where(Project.name == name)) is not None:
        raise RuleViolation(f"Project {name!r} already exists")
    project = Project(name=name)
    session.add(project)
    session.flush()
    record(session, actor, "project.created", project_id=project.id, detail=name)
    return project


def set_archived(session: Session, actor: Actor, project_id: int, archived: bool) -> Project:
    project = get_project(session, project_id)
    if project.is_inbox:
        raise RuleViolation("The Inbox cannot be archived")
    project.archived = archived
    record(session, actor, "project.archived" if archived else "project.unarchived", project_id=project.id)
    session.flush()
    return project


def delete_project(session: Session, actor: Actor, project_id: int) -> None:
    if actor.is_agent:
        raise PermissionDenied("Only the Human can delete Projects")
    project = get_project(session, project_id)
    if project.is_inbox:
        raise RuleViolation("The Inbox cannot be deleted")
    list_ids = [lst.id for lst in project.lists]
    session.execute(delete(Activity).where(Activity.list_id.in_(list_ids)))
    session.execute(delete(Activity).where(Activity.project_id == project.id, Activity.list_id.is_(None)))
    session.delete(project)
    session.flush()
```

- [ ] **Step 4: Run them to verify they pass**

Run: `uv run pytest tests/domain/test_projects.py -v`
Expected: `5 passed`

- [ ] **Step 5: Commit**

```bash
git add src/todo_manager/domain/projects.py tests/domain/test_projects.py
git commit -m "feat: add Project service with Inbox protection and archiving"
```

---

### Task 5: List service — create, query, update, move, delete, progress

**Files:**
- Create: `src/todo_manager/domain/lists.py`
- Test: `tests/domain/test_lists.py`

**Interfaces:**
- Consumes: Task 3 modules, `get_inbox`, `get_project`, `create_project` (Task 4)
- Produces:
  - `@dataclass(frozen=True) TaskDraft(title: str, brief: str = "", deadline: date | None = None)`
  - `@dataclass(frozen=True) Progress(done: int, counted: int, deferred: int)` — `counted` = all Tasks − Deferred
  - `build_task(draft: TaskDraft, actor: Actor) -> Task` (unattached, `position=0`)
  - `get_list(session, list_id: int) -> List` (raises `NotFoundError`)
  - `require_open(lst: List) -> None` (raises `RuleViolation` unless `open`)
  - `query_lists(session, *, project_id: int | None = None, status: str | None = None) -> list[List]` (by creation order)
  - `create_list(session, actor, title: str, *, project_id: int | None = None, brief: str = "", deadline: date | None = None, tasks: Sequence[TaskDraft] = ()) -> List`
  - `update_list(session, actor, list_id: int, *, title=UNSET, brief=UNSET, deadline=UNSET, retrospective=UNSET, project_id=UNSET) -> List`
  - `delete_list(session, actor, list_id: int) -> None` (Human only)
  - `progress(lst: List) -> Progress | None` (`None` when the List has no Tasks)
- Activity actions: `list.created`, `task.created`, `list.updated`, `list.moved` (detail `"moved from <old> to <new>"`), `list.deleted`

- [ ] **Step 1: Write the failing tests `tests/domain/test_lists.py`**

```python
from datetime import date

import pytest

from todo_manager.domain.activity import for_list
from todo_manager.domain.errors import NotFoundError, PermissionDenied, RuleViolation
from todo_manager.domain.lists import (
    Progress,
    TaskDraft,
    create_list,
    delete_list,
    get_list,
    progress,
    query_lists,
    update_list,
)
from todo_manager.domain.models import ListStatus, TaskStatus
from todo_manager.domain.projects import create_project


def test_create_list_defaults_to_inbox_with_ordered_tasks(session, agent):
    lst = create_list(session, agent, "Ship v1", brief="Release the MVP", tasks=[TaskDraft("a"), TaskDraft("b")])

    assert lst.project.is_inbox
    assert (lst.status, lst.brief, lst.created_by) == ("open", "Release the MVP", "agent:claude")
    assert [(t.title, t.position, t.status) for t in lst.tasks] == [("a", 0, "open"), ("b", 1, "open")]


def test_create_list_records_activities(session, agent):
    lst = create_list(session, agent, "L", tasks=[TaskDraft("a")])

    assert [a.action for a in for_list(session, lst.id)] == ["list.created", "task.created"]


def test_create_list_rejects_blank_titles(session, agent):
    with pytest.raises(RuleViolation):
        create_list(session, agent, " ")
    with pytest.raises(RuleViolation):
        create_list(session, agent, "L", tasks=[TaskDraft("")])


def test_query_lists_filters_by_project_and_status(session, agent):
    work = create_project(session, agent, "Work")
    a = create_list(session, agent, "A", project_id=work.id)
    b = create_list(session, agent, "B")

    assert query_lists(session, project_id=work.id) == [a]
    assert query_lists(session, status=ListStatus.OPEN) == [a, b]
    assert query_lists(session, status=ListStatus.DONE) == []


def test_update_list_fields_and_move_to_another_project(session, agent):
    work = create_project(session, agent, "Work")
    lst = create_list(session, agent, "Old")

    update_list(session, agent, lst.id, title="New", deadline=date(2026, 12, 31), project_id=work.id)

    assert (lst.title, lst.deadline, lst.project_id) == ("New", date(2026, 12, 31), work.id)
    activities = [(a.action, a.detail) for a in for_list(session, lst.id)]
    assert ("list.updated", "title, deadline") in activities
    assert ("list.moved", "moved from Inbox to Work") in activities

    update_list(session, agent, lst.id, deadline=None)
    assert lst.deadline is None


def test_progress_excludes_deferred_tasks(session, agent):
    lst = create_list(session, agent, "L", tasks=[TaskDraft(t) for t in "abcd"])
    lst.tasks[0].status = TaskStatus.DONE
    lst.tasks[1].status = TaskStatus.DEFERRED

    assert progress(lst) == Progress(done=1, counted=3, deferred=1)
    assert progress(create_list(session, agent, "No Tasks")) is None


def test_only_the_human_deletes_lists(session, human, agent):
    lst = create_list(session, agent, "L", tasks=[TaskDraft("a")])

    with pytest.raises(PermissionDenied):
        delete_list(session, agent, lst.id)
    delete_list(session, human, lst.id)

    with pytest.raises(NotFoundError):
        get_list(session, lst.id)
    assert for_list(session, lst.id) == []
```

- [ ] **Step 2: Run them to verify they fail**

Run: `uv run pytest tests/domain/test_lists.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'todo_manager.domain.lists'`

- [ ] **Step 3: Write `src/todo_manager/domain/lists.py`**

```python
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from .activity import record
from .actors import Actor
from .common import UNSET, require_text
from .errors import NotFoundError, PermissionDenied, RuleViolation
from .models import Activity, List, ListStatus, Task, TaskStatus
from .projects import get_inbox, get_project


@dataclass(frozen=True)
class TaskDraft:
    title: str
    brief: str = ""
    deadline: date | None = None


@dataclass(frozen=True)
class Progress:
    done: int
    counted: int
    deferred: int


def build_task(draft: TaskDraft, actor: Actor) -> Task:
    return Task(
        title=require_text(draft.title, "Task title"),
        brief=draft.brief,
        deadline=draft.deadline,
        status=TaskStatus.OPEN,
        position=0,
        created_by=actor.label,
    )


def get_list(session: Session, list_id: int) -> List:
    lst = session.get(List, list_id)
    if lst is None:
        raise NotFoundError(f"List {list_id} not found")
    return lst


def require_open(lst: List) -> None:
    if lst.status != ListStatus.OPEN:
        raise RuleViolation(f"List {lst.id} is {lst.status}; reopen it first")


def query_lists(
    session: Session, *, project_id: int | None = None, status: str | None = None
) -> list[List]:
    stmt = select(List).order_by(List.created_at, List.id)
    if project_id is not None:
        stmt = stmt.where(List.project_id == project_id)
    if status is not None:
        stmt = stmt.where(List.status == status)
    return list(session.scalars(stmt))


def create_list(
    session: Session,
    actor: Actor,
    title: str,
    *,
    project_id: int | None = None,
    brief: str = "",
    deadline: date | None = None,
    tasks: Sequence[TaskDraft] = (),
) -> List:
    title = require_text(title, "title")
    project = get_inbox(session) if project_id is None else get_project(session, project_id)
    lst = List(
        project=project,
        title=title,
        brief=brief,
        deadline=deadline,
        status=ListStatus.OPEN,
        created_by=actor.label,
    )
    for position, draft in enumerate(tasks):
        task = build_task(draft, actor)
        task.position = position
        lst.tasks.append(task)
    session.add(lst)
    session.flush()

    record(session, actor, "list.created", project_id=project.id, list_id=lst.id, detail=title)
    for task in lst.tasks:
        record(session, actor, "task.created", project_id=project.id, list_id=lst.id, task_id=task.id, detail=task.title)
    return lst


def update_list(
    session: Session,
    actor: Actor,
    list_id: int,
    *,
    title: str = UNSET,
    brief: str = UNSET,
    deadline: date | None = UNSET,
    retrospective: str = UNSET,
    project_id: int = UNSET,
) -> List:
    lst = get_list(session, list_id)
    changed = []
    if title is not UNSET:
        lst.title = require_text(title, "title")
        changed.append("title")
    if brief is not UNSET:
        lst.brief = brief
        changed.append("brief")
    if deadline is not UNSET:
        lst.deadline = deadline
        changed.append("deadline")
    if retrospective is not UNSET:
        lst.retrospective = retrospective
        changed.append("retrospective")
    if changed:
        record(session, actor, "list.updated", project_id=lst.project_id, list_id=lst.id, detail=", ".join(changed))

    if project_id is not UNSET and project_id != lst.project_id:
        old_project = lst.project
        new_project = get_project(session, project_id)
        lst.project = new_project
        record(
            session,
            actor,
            "list.moved",
            project_id=new_project.id,
            list_id=lst.id,
            detail=f"moved from {old_project.name} to {new_project.name}",
        )

    session.flush()
    return lst


def delete_list(session: Session, actor: Actor, list_id: int) -> None:
    if actor.is_agent:
        raise PermissionDenied("Only the Human can delete Lists")
    lst = get_list(session, list_id)
    session.execute(delete(Activity).where(Activity.list_id == lst.id))
    record(session, actor, "list.deleted", project_id=lst.project_id, detail=lst.title)
    session.delete(lst)
    session.flush()


def progress(lst: List) -> Progress | None:
    if not lst.tasks:
        return None
    done = sum(task.status == TaskStatus.DONE for task in lst.tasks)
    deferred = sum(task.status == TaskStatus.DEFERRED for task in lst.tasks)
    return Progress(done=done, counted=len(lst.tasks) - deferred, deferred=deferred)
```

- [ ] **Step 4: Run them to verify they pass**

Run: `uv run pytest tests/domain/test_lists.py -v`
Expected: `7 passed`

- [ ] **Step 5: Commit**

```bash
git add src/todo_manager/domain/lists.py tests/domain/test_lists.py
git commit -m "feat: add List service with creation, moves, deletion and progress"
```

---

### Task 6: Task service

**Files:**
- Create: `src/todo_manager/domain/tasks.py`
- Test: `tests/domain/test_tasks.py`

**Interfaces:**
- Consumes: `TaskDraft`, `build_task`, `get_list`, `require_open`, `create_list` (Task 5); Task 3 modules
- Produces:
  - `get_task(session, task_id: int) -> Task` (raises `NotFoundError`)
  - `claim_notice(task: Task, actor: Actor) -> str | None` — callers compute it *before* acting, to tell an Actor that someone else has the Task In progress
  - `add_tasks(session, actor, list_id: int, drafts: Sequence[TaskDraft], position: int | None = None) -> list[Task]` (append, or insert at 0-based `position`, clamped)
  - `update_task(session, actor, task_id: int, *, title=UNSET, brief=UNSET, deadline=UNSET, retrospective=UNSET) -> Task`
  - `start_task(session, actor, task_id: int) -> Task`
  - `complete_task(session, actor, task_id: int, retrospective: str = "") -> Task`
  - `defer_task(session, actor, task_id: int, reason: str) -> Task`
  - `reopen_task(session, actor, task_id: int) -> Task`
  - `move_task(session, actor, task_id: int, target_list_id: int, position: int | None = None) -> Task`
  - `reorder_task(session, actor, task_id: int, position: int) -> Task`
  - `delete_task(session, actor, task_id: int) -> None`
- Activity actions: `task.created`, `task.updated`, `task.started`, `task.completed`, `task.deferred`, `task.reopened`, `task.moved` (one entry on each List: `"moved from <source>"` / `"moved to <target>"`), `task.reordered`, `task.deleted`

- [ ] **Step 1: Write the failing tests `tests/domain/test_tasks.py`**

```python
from datetime import date

import pytest
from sqlalchemy import select

from todo_manager.domain.errors import PermissionDenied, RuleViolation
from todo_manager.domain.lists import TaskDraft, create_list
from todo_manager.domain.models import Activity, ListStatus
from todo_manager.domain.tasks import (
    add_tasks,
    claim_notice,
    complete_task,
    defer_task,
    delete_task,
    move_task,
    reopen_task,
    reorder_task,
    start_task,
    update_task,
)


@pytest.fixture
def lst(session, agent):
    return create_list(session, agent, "L", tasks=[TaskDraft("a"), TaskDraft("b")])


def titles(lst):
    return [task.title for task in lst.tasks]


def test_add_tasks_appends_or_inserts(session, agent, lst):
    add_tasks(session, agent, lst.id, [TaskDraft("c")])
    add_tasks(session, agent, lst.id, [TaskDraft("x"), TaskDraft("y")], position=1)

    assert titles(lst) == ["a", "x", "y", "b", "c"]
    assert [task.position for task in lst.tasks] == [0, 1, 2, 3, 4]


def test_update_task_fields(session, agent, lst):
    task = lst.tasks[0]

    update_task(session, agent, task.id, title="A!", brief="why", deadline=date(2027, 1, 1))

    assert (task.title, task.brief, task.deadline) == ("A!", "why", date(2027, 1, 1))


def test_start_task_marks_in_progress_and_notices_other_actors(session, agent, other_agent, lst):
    task = lst.tasks[0]

    start_task(session, agent, task.id)

    assert (task.status, task.assignee) == ("in_progress", "agent:claude")
    assert claim_notice(task, agent) is None
    assert claim_notice(task, other_agent) == f"Task {task.id} is currently being worked on by agent:claude"


def test_complete_and_reopen_task_keeps_retrospective(session, agent, lst):
    task = lst.tasks[0]

    complete_task(session, agent, task.id, retrospective="went fine")
    assert (task.status, task.completed_by, task.retrospective) == ("done", "agent:claude", "went fine")
    with pytest.raises(RuleViolation):
        complete_task(session, agent, task.id)

    reopen_task(session, agent, task.id)
    assert (task.status, task.completed_at, task.retrospective) == ("open", None, "went fine")


def test_defer_requires_a_reason_and_blocks_starting(session, agent, lst):
    task = lst.tasks[0]

    with pytest.raises(RuleViolation):
        defer_task(session, agent, task.id, "  ")
    defer_task(session, agent, task.id, "out of scope")

    assert (task.status, task.defer_reason) == ("deferred", "out of scope")
    with pytest.raises(RuleViolation):
        start_task(session, agent, task.id)


def test_move_task_keeps_history_and_reopens_deferred(session, agent, lst):
    target = create_list(session, agent, "T", tasks=[TaskDraft("t1")])
    task = lst.tasks[0]
    defer_task(session, agent, task.id, "later")

    move_task(session, agent, task.id, target.id, position=0)

    assert titles(target) == ["a", "t1"]
    assert titles(lst) == ["b"]
    assert [t.position for t in lst.tasks] == [0]
    assert (task.status, task.defer_reason) == ("open", "")
    history = session.scalars(select(Activity).where(Activity.task_id == task.id).order_by(Activity.id))
    assert [(a.action, a.list_id) for a in history] == [
        ("task.created", lst.id),
        ("task.deferred", lst.id),
        ("task.moved", target.id),
        ("task.moved", lst.id),
    ]


def test_cannot_add_or_move_into_a_closed_list(session, agent, lst):
    closed = create_list(session, agent, "Closed")
    closed.status = ListStatus.DONE

    with pytest.raises(RuleViolation):
        add_tasks(session, agent, closed.id, [TaskDraft("x")])
    with pytest.raises(RuleViolation):
        move_task(session, agent, lst.tasks[0].id, closed.id)


def test_reorder_task(session, human, lst):
    add_tasks(session, human, lst.id, [TaskDraft("c")])

    reorder_task(session, human, lst.tasks[2].id, 0)

    assert titles(lst) == ["c", "a", "b"]


def test_agents_delete_only_their_own_open_tasks(session, human, agent, other_agent, lst):
    mine = lst.tasks[0]
    [theirs] = add_tasks(session, other_agent, lst.id, [TaskDraft("theirs")])

    with pytest.raises(PermissionDenied):
        delete_task(session, agent, theirs.id)
    start_task(session, agent, mine.id)
    with pytest.raises(PermissionDenied):
        delete_task(session, agent, mine.id)

    delete_task(session, human, mine.id)
    assert titles(lst) == ["b", "theirs"]
    assert [t.position for t in lst.tasks] == [0, 1]

    delete_task(session, agent, lst.tasks[0].id)
    assert titles(lst) == ["theirs"]
```

- [ ] **Step 2: Run them to verify they fail**

Run: `uv run pytest tests/domain/test_tasks.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'todo_manager.domain.tasks'`

- [ ] **Step 3: Write `src/todo_manager/domain/tasks.py`**

```python
from collections.abc import Sequence
from datetime import date

from sqlalchemy.orm import Session

from .activity import record
from .actors import Actor
from .common import UNSET, require_text
from .errors import NotFoundError, PermissionDenied, RuleViolation
from .lists import TaskDraft, build_task, get_list, require_open
from .models import Task, TaskStatus, utcnow

UNFINISHED = (TaskStatus.OPEN, TaskStatus.IN_PROGRESS)


def get_task(session: Session, task_id: int) -> Task:
    task = session.get(Task, task_id)
    if task is None:
        raise NotFoundError(f"Task {task_id} not found")
    return task


def claim_notice(task: Task, actor: Actor) -> str | None:
    if task.status == TaskStatus.IN_PROGRESS and task.assignee and task.assignee != actor.label:
        return f"Task {task.id} is currently being worked on by {task.assignee}"
    return None


def _renumber(tasks: Sequence[Task]) -> None:
    for position, task in enumerate(tasks):
        task.position = position


def _insert(tasks: list[Task], new: Sequence[Task], position: int | None) -> list[Task]:
    index = len(tasks) if position is None else max(0, min(position, len(tasks)))
    return tasks[:index] + list(new) + tasks[index:]


def _log(session: Session, actor: Actor, action: str, task: Task, detail: str = "") -> None:
    lst = task.parent_list
    record(session, actor, action, project_id=lst.project_id, list_id=lst.id, task_id=task.id, detail=detail)


def _require_unfinished(task: Task) -> None:
    if task.status not in UNFINISHED:
        raise RuleViolation(f"Task {task.id} is {task.status}; reopen it first")


def add_tasks(
    session: Session,
    actor: Actor,
    list_id: int,
    drafts: Sequence[TaskDraft],
    position: int | None = None,
) -> list[Task]:
    lst = get_list(session, list_id)
    require_open(lst)
    if not drafts:
        raise RuleViolation("At least one Task is required")
    new = [build_task(draft, actor) for draft in drafts]
    ordered = _insert(list(lst.tasks), new, position)
    lst.tasks.extend(new)
    _renumber(ordered)
    session.flush()
    session.expire(lst, ["tasks"])
    for task in new:
        _log(session, actor, "task.created", task, task.title)
    return new


def update_task(
    session: Session,
    actor: Actor,
    task_id: int,
    *,
    title: str = UNSET,
    brief: str = UNSET,
    deadline: date | None = UNSET,
    retrospective: str = UNSET,
) -> Task:
    task = get_task(session, task_id)
    changed = []
    if title is not UNSET:
        task.title = require_text(title, "title")
        changed.append("title")
    if brief is not UNSET:
        task.brief = brief
        changed.append("brief")
    if deadline is not UNSET:
        task.deadline = deadline
        changed.append("deadline")
    if retrospective is not UNSET:
        task.retrospective = retrospective
        changed.append("retrospective")
    if changed:
        _log(session, actor, "task.updated", task, ", ".join(changed))
    session.flush()
    return task


def start_task(session: Session, actor: Actor, task_id: int) -> Task:
    task = get_task(session, task_id)
    require_open(task.parent_list)
    _require_unfinished(task)
    task.status = TaskStatus.IN_PROGRESS
    task.assignee = actor.label
    _log(session, actor, "task.started", task)
    session.flush()
    return task


def complete_task(session: Session, actor: Actor, task_id: int, retrospective: str = "") -> Task:
    task = get_task(session, task_id)
    require_open(task.parent_list)
    _require_unfinished(task)
    if retrospective.strip():
        task.retrospective = retrospective
    task.status = TaskStatus.DONE
    task.completed_at = utcnow()
    task.completed_by = actor.label
    _log(session, actor, "task.completed", task)
    session.flush()
    return task


def defer_task(session: Session, actor: Actor, task_id: int, reason: str) -> Task:
    reason = require_text(reason, "reason")
    task = get_task(session, task_id)
    require_open(task.parent_list)
    _require_unfinished(task)
    task.status = TaskStatus.DEFERRED
    task.defer_reason = reason
    _log(session, actor, "task.deferred", task, reason)
    session.flush()
    return task


def reopen_task(session: Session, actor: Actor, task_id: int) -> Task:
    task = get_task(session, task_id)
    require_open(task.parent_list)
    if task.status in UNFINISHED:
        raise RuleViolation(f"Task {task.id} is already {task.status}")
    task.status = TaskStatus.OPEN
    task.defer_reason = ""
    task.assignee = None
    task.completed_at = None
    task.completed_by = None
    _log(session, actor, "task.reopened", task)
    session.flush()
    return task


def move_task(
    session: Session,
    actor: Actor,
    task_id: int,
    target_list_id: int,
    position: int | None = None,
) -> Task:
    task = get_task(session, task_id)
    source = task.parent_list
    target = get_list(session, target_list_id)
    if target.id == source.id:
        raise RuleViolation("The Task is already in this List; reorder it instead")
    require_open(target)

    remaining = [t for t in source.tasks if t.id != task.id]
    ordered = _insert(list(target.tasks), [task], position)
    task.parent_list = target
    _renumber(remaining)
    _renumber(ordered)
    if task.status == TaskStatus.DEFERRED:
        task.status = TaskStatus.OPEN
        task.defer_reason = ""
    session.flush()
    session.expire(source, ["tasks"])
    session.expire(target, ["tasks"])

    record(session, actor, "task.moved", project_id=target.project_id, list_id=target.id, task_id=task.id,
           detail=f"moved from {source.title}")
    record(session, actor, "task.moved", project_id=source.project_id, list_id=source.id, task_id=task.id,
           detail=f"moved to {target.title}")
    return task


def reorder_task(session: Session, actor: Actor, task_id: int, position: int) -> Task:
    task = get_task(session, task_id)
    lst = task.parent_list
    ordered = _insert([t for t in lst.tasks if t.id != task.id], [task], position)
    _renumber(ordered)
    session.flush()
    session.expire(lst, ["tasks"])
    _log(session, actor, "task.reordered", task, f"to position {task.position}")
    return task


def delete_task(session: Session, actor: Actor, task_id: int) -> None:
    task = get_task(session, task_id)
    if actor.is_agent and (task.created_by != actor.label or task.status != TaskStatus.OPEN):
        raise PermissionDenied("Agents can only delete open Tasks they created")
    lst = task.parent_list
    _log(session, actor, "task.deleted", task, task.title)
    lst.tasks.remove(task)
    _renumber(lst.tasks)
    session.flush()
    session.expire(lst, ["tasks"])
```

- [ ] **Step 4: Run them to verify they pass**

Run: `uv run pytest tests/domain/test_tasks.py -v`
Expected: `9 passed`

- [ ] **Step 5: Commit**

```bash
git add src/todo_manager/domain/tasks.py tests/domain/test_tasks.py
git commit -m "feat: add Task service with status changes, moves, ordering and deletion rules"
```

---

### Task 7: List lifecycle — complete, abandon, reopen

**Files:**
- Modify: `src/todo_manager/domain/lists.py` (import line and new functions at the end)
- Test: `tests/domain/test_list_lifecycle.py`

**Interfaces:**
- Consumes: `create_list`, `TaskDraft`, `get_list`, `require_open` (Task 5); `complete_task`, `defer_task` (Task 6, tests only)
- Produces:
  - `complete_list(session, actor, list_id: int, retrospective: str = "") -> List` — rejects unfinished Tasks with `RuleViolation.details == {"remaining_tasks": [{"id", "title", "status"}, ...]}`; Agents must supply a non-blank Retrospective
  - `abandon_list(session, actor, list_id: int, reason: str) -> List`
  - `reopen_list(session, actor, list_id: int) -> List` — keeps the Retrospective
- Activity actions: `list.completed`, `list.abandoned` (detail = reason), `list.reopened`

- [ ] **Step 1: Write the failing tests `tests/domain/test_list_lifecycle.py`**

```python
import pytest

from todo_manager.domain.activity import for_list
from todo_manager.domain.errors import RuleViolation
from todo_manager.domain.lists import TaskDraft, abandon_list, complete_list, create_list, reopen_list
from todo_manager.domain.tasks import complete_task, defer_task


def test_complete_list_rejects_unfinished_tasks(session, agent):
    lst = create_list(session, agent, "L", tasks=[TaskDraft("a"), TaskDraft("b")])
    complete_task(session, agent, lst.tasks[0].id)

    with pytest.raises(RuleViolation) as error:
        complete_list(session, agent, lst.id, "retro")

    assert error.value.details == {"remaining_tasks": [{"id": lst.tasks[1].id, "title": "b", "status": "open"}]}


def test_agent_needs_a_retrospective_but_the_human_does_not(session, human, agent):
    lst = create_list(session, agent, "L")

    with pytest.raises(RuleViolation):
        complete_list(session, agent, lst.id, "   ")
    complete_list(session, human, lst.id)

    assert (lst.status, lst.closed_by) == ("done", "human")
    assert lst.closed_at is not None


def test_deferred_tasks_do_not_block_completion(session, agent):
    lst = create_list(session, agent, "L", tasks=[TaskDraft("a"), TaskDraft("b")])
    complete_task(session, agent, lst.tasks[0].id)
    defer_task(session, agent, lst.tasks[1].id, "later")

    complete_list(session, agent, lst.id, "## Outcome\nShipped")

    assert (lst.status, lst.retrospective) == ("done", "## Outcome\nShipped")


def test_abandon_and_reopen_keep_the_retrospective(session, agent):
    lst = create_list(session, agent, "L")

    with pytest.raises(RuleViolation):
        abandon_list(session, agent, lst.id, "")
    abandon_list(session, agent, lst.id, "no longer needed")
    assert (lst.status, lst.abandon_reason) == ("abandoned", "no longer needed")
    with pytest.raises(RuleViolation):
        complete_list(session, agent, lst.id, "retro")

    reopen_list(session, agent, lst.id)
    assert (lst.status, lst.abandon_reason, lst.closed_at) == ("open", "", None)

    complete_list(session, agent, lst.id, "retro")
    reopen_list(session, agent, lst.id)
    assert lst.retrospective == "retro"
    with pytest.raises(RuleViolation):
        reopen_list(session, agent, lst.id)

    assert [a.action for a in for_list(session, lst.id)] == [
        "list.created",
        "list.abandoned",
        "list.reopened",
        "list.completed",
        "list.reopened",
    ]
```

- [ ] **Step 2: Run them to verify they fail**

Run: `uv run pytest tests/domain/test_list_lifecycle.py -v`
Expected: FAIL with `ImportError: cannot import name 'abandon_list'`

- [ ] **Step 3: Change the models import in `src/todo_manager/domain/lists.py`**

```python
from .models import Activity, List, ListStatus, Task, TaskStatus, utcnow
```

- [ ] **Step 4: Append to `src/todo_manager/domain/lists.py`**

```python
def complete_list(session: Session, actor: Actor, list_id: int, retrospective: str = "") -> List:
    lst = get_list(session, list_id)
    require_open(lst)
    remaining = [task for task in lst.tasks if task.status in (TaskStatus.OPEN, TaskStatus.IN_PROGRESS)]
    if remaining:
        raise RuleViolation(
            "The List has unfinished Tasks; complete or defer them first",
            {"remaining_tasks": [{"id": t.id, "title": t.title, "status": str(t.status)} for t in remaining]},
        )
    if actor.is_agent and not retrospective.strip():
        raise RuleViolation("A Retrospective is required to complete a List")
    if retrospective.strip():
        lst.retrospective = retrospective
    lst.status = ListStatus.DONE
    lst.closed_at = utcnow()
    lst.closed_by = actor.label
    record(session, actor, "list.completed", project_id=lst.project_id, list_id=lst.id)
    session.flush()
    return lst


def abandon_list(session: Session, actor: Actor, list_id: int, reason: str) -> List:
    reason = require_text(reason, "reason")
    lst = get_list(session, list_id)
    require_open(lst)
    lst.status = ListStatus.ABANDONED
    lst.abandon_reason = reason
    lst.closed_at = utcnow()
    lst.closed_by = actor.label
    record(session, actor, "list.abandoned", project_id=lst.project_id, list_id=lst.id, detail=reason)
    session.flush()
    return lst


def reopen_list(session: Session, actor: Actor, list_id: int) -> List:
    lst = get_list(session, list_id)
    if lst.status == ListStatus.OPEN:
        raise RuleViolation(f"List {lst.id} is already open")
    lst.status = ListStatus.OPEN
    lst.abandon_reason = ""
    lst.closed_at = None
    lst.closed_by = None
    record(session, actor, "list.reopened", project_id=lst.project_id, list_id=lst.id)
    session.flush()
    return lst
```

- [ ] **Step 5: Run them to verify they pass**

Run: `uv run pytest tests/domain/test_list_lifecycle.py -v`
Expected: `4 passed`

- [ ] **Step 6: Commit**

```bash
git add src/todo_manager/domain/lists.py tests/domain/test_list_lifecycle.py
git commit -m "feat: add List completion, abandonment and reopening rules"
```

---

### Task 8: Token service

**Files:**
- Create: `src/todo_manager/domain/tokens.py`
- Test: `tests/domain/test_tokens.py`

**Interfaces:**
- Consumes: `AgentToken`, `Setting`, `utcnow` (Task 3), `require_text`, `NotFoundError`
- Produces:
  - `issue_agent_token(session, name: str) -> tuple[AgentToken, str]` — returns the row and the plaintext token (shown once)
  - `verify_agent_token(session, plaintext: str) -> AgentToken | None` — `None` if unknown or revoked; updates `last_used_at`
  - `list_agent_tokens(session) -> list[AgentToken]`
  - `revoke_agent_token(session, token_id: int) -> AgentToken`
  - `ensure_owner_token(session) -> str | None` — plaintext only when newly created
  - `reset_owner_token(session) -> str`
  - `verify_owner_token(session, plaintext: str) -> bool`

- [ ] **Step 1: Write the failing tests `tests/domain/test_tokens.py`**

```python
from todo_manager.domain.tokens import (
    ensure_owner_token,
    issue_agent_token,
    list_agent_tokens,
    reset_owner_token,
    revoke_agent_token,
    verify_agent_token,
    verify_owner_token,
)


def test_issue_and_verify_agent_token(session):
    row, plaintext = issue_agent_token(session, "claude@laptop")

    assert row.token_hash != plaintext
    assert len(plaintext) >= 40
    assert verify_agent_token(session, plaintext) is row
    assert row.last_used_at is not None
    assert verify_agent_token(session, "wrong") is None
    assert list_agent_tokens(session) == [row]


def test_revoked_agent_token_is_rejected(session):
    row, plaintext = issue_agent_token(session, "codex")

    revoke_agent_token(session, row.id)

    assert row.revoked_at is not None
    assert verify_agent_token(session, plaintext) is None


def test_owner_token_is_created_once_and_can_be_reset(session):
    assert not verify_owner_token(session, "anything")

    first = ensure_owner_token(session)
    assert first is not None
    assert ensure_owner_token(session) is None
    assert verify_owner_token(session, first)

    second = reset_owner_token(session)
    assert not verify_owner_token(session, first)
    assert verify_owner_token(session, second)
```

- [ ] **Step 2: Run them to verify they fail**

Run: `uv run pytest tests/domain/test_tokens.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'todo_manager.domain.tokens'`

- [ ] **Step 3: Write `src/todo_manager/domain/tokens.py`**

```python
import hashlib
import hmac
import secrets

from sqlalchemy import select
from sqlalchemy.orm import Session

from .common import require_text
from .errors import NotFoundError
from .models import AgentToken, Setting, utcnow

OWNER_TOKEN_KEY = "owner_token_hash"


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _new_token() -> str:
    return secrets.token_urlsafe(32)


def issue_agent_token(session: Session, name: str) -> tuple[AgentToken, str]:
    plaintext = _new_token()
    row = AgentToken(name=require_text(name, "name"), token_hash=_hash(plaintext))
    session.add(row)
    session.flush()
    return row, plaintext


def verify_agent_token(session: Session, plaintext: str) -> AgentToken | None:
    row = session.scalar(
        select(AgentToken).where(AgentToken.token_hash == _hash(plaintext), AgentToken.revoked_at.is_(None))
    )
    if row is not None:
        row.last_used_at = utcnow()
        session.flush()
    return row


def list_agent_tokens(session: Session) -> list[AgentToken]:
    return list(session.scalars(select(AgentToken).order_by(AgentToken.created_at, AgentToken.id)))


def revoke_agent_token(session: Session, token_id: int) -> AgentToken:
    row = session.get(AgentToken, token_id)
    if row is None:
        raise NotFoundError(f"Agent Token {token_id} not found")
    if row.revoked_at is None:
        row.revoked_at = utcnow()
        session.flush()
    return row


def ensure_owner_token(session: Session) -> str | None:
    if session.get(Setting, OWNER_TOKEN_KEY) is not None:
        return None
    return reset_owner_token(session)


def reset_owner_token(session: Session) -> str:
    plaintext = _new_token()
    setting = session.get(Setting, OWNER_TOKEN_KEY) or Setting(key=OWNER_TOKEN_KEY)
    setting.value = _hash(plaintext)
    session.add(setting)
    session.flush()
    return plaintext


def verify_owner_token(session: Session, plaintext: str) -> bool:
    setting = session.get(Setting, OWNER_TOKEN_KEY)
    return setting is not None and hmac.compare_digest(setting.value, _hash(plaintext))
```

- [ ] **Step 4: Run them to verify they pass**

Run: `uv run pytest tests/domain/test_tokens.py -v`
Expected: `3 passed`

- [ ] **Step 5: Run the whole suite**

Run: `uv run pytest -v`
Expected: `39 passed` (1 smoke + 6 config + 4 db + 5 projects + 7 lists + 9 tasks + 4 lifecycle + 3 tokens)

- [ ] **Step 6: Commit**

```bash
git add src/todo_manager/domain/tokens.py tests/domain/test_tokens.py
git commit -m "feat: add hashed Agent Token and Owner Token service"
```
