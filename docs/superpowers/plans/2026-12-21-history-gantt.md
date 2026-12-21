# History Gantt Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a read-only **Gantt** view to `/history` that draws each closed List's Work span and the Stints of its Tasks on a shared time axis, next to the existing **Day list**.

**Architecture:** Stints are rebuilt from existing Activity rows (`task.started`, `task.completed`, `task.deferred`) by a new pure-query module `domain/gantt.py`; no schema change. A presentation module `web/gantt_layout.py` turns them into percent positions on a time axis, and `history.html` renders either the Day list or a new `_gantt.html` partial, chosen by `?view=gantt`. Everything is server-rendered HTML and CSS.

**Tech Stack:** Python >=3.11, FastAPI, SQLAlchemy 2, Jinja2, hand-written CSS, pytest. No new dependencies, no JavaScript.

## Global Constraints

- Use the vocabulary in `CONTEXT.md`: **Stint**, **Work span**, **Day list**, **Gantt**, Closed day, Actor. Never "timeline", "bar", "segment" or "duration" in visible text or new identifiers that name these concepts.
- The Gantt shows exactly the Lists the Day list shows for the same filters: `done` and `abandoned` Lists whose Closed day is inside From/To, with the Project filter and the "Show abandoned" toggle applied.
- The Day list stays the default view. The view is kept in the URL: `/history?view=gantt`. Any other `view` value means the Day list.
- A **Stint** runs from a `task.started` Activity until the Task's next `task.completed` or `task.deferred`, a `task.started` by a different Actor, or the List's final `closed_at`. A repeated `task.started` by the same Actor is ignored. The Stint's Actor is whoever started it.
- A Task completed or Deferred while it has no running Stint gets a point marker at that moment, never a Stint. A Task with neither still gets a row.
- A **Work span** runs from the List's earliest Stint start to `closed_at`. A List with no Stints gets a point marker at `closed_at`.
- Stints belong to the List the Task is in now (they follow a Move). Deleted Tasks are not drawn.
- List rows are ordered by Work span start ascending; a List without one is ordered by `closed_at`. Task rows follow `position`.
- The time axis covers whole local days, from the earliest drawn start (never earlier than From) to the latest Closed day. A Work span or Stint that starts before the axis is cut at the left edge and marked `clipped`.
- Colour encodes outcome (`done`, `deferred`, `taken_over`, `closed`, `abandoned`); the Actor is shown as text. An Abandoned List is greyed and shows its reason on hover.
- Read-only: List rows link to `/lists/{id}`, Task rows to `/tasks/{id}`. No forms, no MCP changes, no changes to `server/`.
- Stored timestamps are naive UTC. Local days and displayed times use `app.state.display_tz` (`None` = the server's zone). Tests set it to `UTC`.
- Styling extends `app.css` using its existing variables only. Gantt class names are prefixed `g-` because `.mark` and `.bar` already exist.
- Code, comments and commit messages in English. Run tests with `uv run pytest -q` from the repository (or worktree) root.

## File Structure

| File | Responsibility |
| --- | --- |
| `src/todo_manager/domain/queries.py` (modify) | Extract `closed_lists_stmt` from `history`; add `local_midnight` |
| `src/todo_manager/domain/gantt.py` (create) | `Stint`, `Marker`, `GanttTask`, `GanttList`, `gantt()` |
| `src/todo_manager/web/gantt_layout.py` (create) | `format_duration`, `layout()` and its view dataclasses |
| `src/todo_manager/web/history.py` (modify) | `view` parameter, choose Day list or Gantt |
| `src/todo_manager/web/templates/history.html` (modify) | View switch, hidden `view` field, include the partial |
| `src/todo_manager/web/templates/_gantt.html` (create) | Gantt markup |
| `src/todo_manager/web/static/app.css` (modify) | Gantt styles (appended section) |
| `tests/conftest.py` (modify) | `stamped` fixture to date Activity rows |
| `tests/domain/test_gantt.py`, `tests/web/test_gantt_layout.py` (create), `tests/domain/test_queries.py`, `tests/web/test_web_history.py` (modify) | Tests |
| `docs/spec.md` (modify) | Document the two History views |

---

### Task 1: Rebuild Stints and Work spans from Activity

**Files:**
- Modify: `src/todo_manager/domain/queries.py` (the `history` function)
- Create: `src/todo_manager/domain/gantt.py`
- Modify: `tests/conftest.py`
- Test: `tests/domain/test_gantt.py`

**Interfaces:**
- Consumes: `lists_by_closed_day(session, stmt, since, until, tz)` from `domain/queries.py`; `Activity`, `List`, `Task` from `domain/models.py`.
- Produces:
  - `closed_lists_stmt(project_id: int | None, include_abandoned: bool) -> Select[tuple[List]]` in `domain/queries.py`.
  - In `domain/gantt.py`: `Stint(start: datetime, end: datetime, actor: str, outcome: str)`, `Marker(at: datetime, actor: str, outcome: str)`, `GanttTask(task: Task, stints: list[Stint], markers: list[Marker])`, `GanttList(lst: List, work_start: datetime | None, tasks: list[GanttTask])`, and `gantt(session, *, project_id=None, include_abandoned=True, since=None, until=None, tz=None) -> list[GanttList]`.
  - Stint `outcome` is one of `"done"`, `"deferred"`, `"taken_over"`, `"closed"`. Marker `outcome` is `"done"` or `"deferred"`.
  - Test fixture `stamped(session, moment, fn, *args)`: calls `fn(session, *args)` and sets `at = moment` on every Activity that call recorded.

- [ ] **Step 1: Add the `stamped` fixture**

Activity rows get `at = utcnow()` when written, so tests need a way to place them in time. In `tests/conftest.py`, change the imports at the top to:

```python
import pytest
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from todo_manager.domain.actors import Actor
from todo_manager.domain.db import init_db, make_engine
from todo_manager.domain.models import Activity
```

and append:

```python
@pytest.fixture
def stamped():
    """Run a domain call and date every Activity it records at `moment`."""

    def run(session, moment, fn, *args):
        last = session.scalar(select(func.max(Activity.id))) or 0
        result = fn(session, *args)
        session.flush()
        session.execute(update(Activity).where(Activity.id > last).values(at=moment))
        return result

    return run
```

- [ ] **Step 2: Write the failing tests**

Create `tests/domain/test_gantt.py`:

```python
from datetime import UTC, date, datetime

from todo_manager.domain.gantt import Marker, Stint, gantt
from todo_manager.domain.lists import TaskDraft, abandon_list, complete_list, create_list, reopen_list
from todo_manager.domain.projects import create_project
from todo_manager.domain.tasks import complete_task, defer_task, delete_task, move_task, reopen_task, start_task


def T(hour, minute=0):
    return datetime(2026, 12, 3, hour, minute)


def _close(session, lst, moment, fn, actor, *args):
    fn(session, actor, lst.id, *args)
    lst.closed_at = moment
    session.flush()


def test_started_then_completed_is_one_stint_by_the_starter(session, human, agent, stamped):
    lst = create_list(session, agent, "a", tasks=[TaskDraft("x")])
    task = lst.tasks[0]
    stamped(session, T(10), start_task, agent, task.id)
    stamped(session, T(10, 30), complete_task, human, task.id)
    _close(session, lst, T(11), complete_list, human)

    [row] = gantt(session)

    assert row.work_start == T(10)
    assert row.tasks[0].stints == [Stint(T(10), T(10, 30), "agent:claude", "done")]
    assert row.tasks[0].markers == []


def test_finishing_without_starting_gives_markers_and_no_work_span(session, human, agent, stamped):
    lst = create_list(session, agent, "a", tasks=[TaskDraft("x"), TaskDraft("y")])
    stamped(session, T(9), complete_task, human, lst.tasks[0].id)
    stamped(session, T(9, 15), defer_task, agent, lst.tasks[1].id, "later")
    _close(session, lst, T(10), complete_list, human)

    [row] = gantt(session)

    assert row.work_start is None
    assert [t.stints for t in row.tasks] == [[], []]
    assert row.tasks[0].markers == [Marker(T(9), "human", "done")]
    assert row.tasks[1].markers == [Marker(T(9, 15), "agent:claude", "deferred")]


def test_takeover_by_another_actor_splits_the_stint(session, human, agent, other_agent, stamped):
    lst = create_list(session, agent, "a", tasks=[TaskDraft("x")])
    task = lst.tasks[0]
    stamped(session, T(10), start_task, agent, task.id)
    stamped(session, T(10, 5), start_task, agent, task.id)
    stamped(session, T(10, 20), start_task, other_agent, task.id)
    stamped(session, T(10, 50), complete_task, other_agent, task.id)
    _close(session, lst, T(11), complete_list, human)

    [row] = gantt(session)

    assert row.tasks[0].stints == [
        Stint(T(10), T(10, 20), "agent:claude", "taken_over"),
        Stint(T(10, 20), T(10, 50), "agent:codex", "done"),
    ]


def test_a_reopened_task_has_one_stint_per_round(session, human, agent, stamped):
    lst = create_list(session, agent, "a", tasks=[TaskDraft("x")])
    task = lst.tasks[0]
    stamped(session, T(10), start_task, agent, task.id)
    stamped(session, T(10, 30), complete_task, agent, task.id)
    stamped(session, T(10, 40), reopen_task, human, task.id)
    stamped(session, T(11), start_task, agent, task.id)
    stamped(session, T(11, 15), defer_task, agent, task.id, "later")
    _close(session, lst, T(12), complete_list, human)

    [row] = gantt(session)

    assert row.tasks[0].stints == [
        Stint(T(10), T(10, 30), "agent:claude", "done"),
        Stint(T(11), T(11, 15), "agent:claude", "deferred"),
    ]


def test_abandoning_ends_a_running_stint_and_keeps_untouched_tasks(session, human, agent, stamped):
    lst = create_list(session, agent, "a", tasks=[TaskDraft("x"), TaskDraft("y")])
    stamped(session, T(10), start_task, agent, lst.tasks[0].id)
    _close(session, lst, T(12), abandon_list, human, "dropped")

    [row] = gantt(session)

    assert row.tasks[0].stints == [Stint(T(10), T(12), "agent:claude", "closed")]
    assert (row.tasks[1].stints, row.tasks[1].markers) == ([], [])


def test_a_stint_survives_the_list_being_abandoned_and_reopened(session, human, agent, stamped):
    lst = create_list(session, agent, "a", tasks=[TaskDraft("x")])
    task = lst.tasks[0]
    stamped(session, T(10), start_task, agent, task.id)
    _close(session, lst, T(12), abandon_list, human, "dropped")
    reopen_list(session, human, lst.id)
    stamped(session, T(14), complete_task, agent, task.id)
    _close(session, lst, T(15), complete_list, human)

    [row] = gantt(session)

    assert row.tasks[0].stints == [Stint(T(10), T(14), "agent:claude", "done")]


def test_stints_follow_a_moved_task(session, human, agent, stamped):
    a = create_list(session, agent, "a", tasks=[TaskDraft("x")])
    task = a.tasks[0]
    stamped(session, T(9), start_task, agent, task.id)
    b = create_list(session, agent, "b")
    move_task(session, human, task.id, b.id)
    stamped(session, T(10), complete_task, agent, task.id)
    _close(session, a, T(9, 30), complete_list, human)
    _close(session, b, T(11), complete_list, human)

    rows = gantt(session)

    assert [row.lst.title for row in rows] == ["b", "a"]
    assert rows[0].work_start == T(9)
    assert rows[0].tasks[0].stints == [Stint(T(9), T(10), "agent:claude", "done")]
    assert (rows[1].work_start, rows[1].tasks) == (None, [])


def test_deleted_tasks_are_not_drawn(session, human, agent, stamped):
    lst = create_list(session, agent, "a", tasks=[TaskDraft("x"), TaskDraft("y")])
    keep, gone = lst.tasks
    stamped(session, T(9), start_task, agent, gone.id)
    stamped(session, T(10), start_task, agent, keep.id)
    stamped(session, T(10, 30), complete_task, agent, keep.id)
    delete_task(session, human, gone.id)
    _close(session, lst, T(11), complete_list, human)

    [row] = gantt(session)

    assert [t.task.title for t in row.tasks] == ["x"]
    assert row.work_start == T(10)


def test_lists_are_ordered_by_work_start_then_closing_time(session, human, agent, stamped):
    late = create_list(session, agent, "late", tasks=[TaskDraft("x")])
    mid = create_list(session, agent, "mid", tasks=[TaskDraft("x")])
    early = create_list(session, agent, "early")
    for lst, hour in ((late, 11), (mid, 10)):
        stamped(session, T(hour), start_task, agent, lst.tasks[0].id)
        stamped(session, T(hour, 30), complete_task, agent, lst.tasks[0].id)
    _close(session, late, T(12), complete_list, human)
    _close(session, mid, T(13), complete_list, human)
    _close(session, early, T(9), complete_list, human)

    assert [row.lst.title for row in gantt(session)] == ["early", "mid", "late"]


def test_gantt_selects_the_same_lists_as_history(session, human):
    work = create_project(session, human, "Work")
    a = create_list(session, human, "a", project_id=work.id)
    b = create_list(session, human, "b")
    c = create_list(session, human, "c")
    _close(session, a, datetime(2026, 12, 3, 10), complete_list, human)
    _close(session, b, datetime(2026, 12, 2, 10), complete_list, human)
    _close(session, c, datetime(2026, 12, 1, 10), abandon_list, human, "no")

    def titles(**kwargs):
        return [row.lst.title for row in gantt(session, tz=UTC, **kwargs)]

    assert titles() == ["c", "b", "a"]
    assert titles(include_abandoned=False) == ["b", "a"]
    assert titles(project_id=work.id) == ["a"]
    assert titles(since=date(2026, 12, 2), until=date(2026, 12, 2)) == ["b"]
```

- [ ] **Step 3: Run the tests to verify they fail**

Run: `uv run pytest tests/domain/test_gantt.py -q`
Expected: collection error, `ModuleNotFoundError: No module named 'todo_manager.domain.gantt'`.

- [ ] **Step 4: Extract `closed_lists_stmt` in `domain/queries.py`**

Replace the whole `history` function with:

```python
def closed_lists_stmt(project_id: int | None, include_abandoned: bool) -> Select[tuple[List]]:
    """Done (and optionally Abandoned) Lists, newest closure first, with Tasks and Project loaded."""
    statuses = [ListStatus.DONE] + ([ListStatus.ABANDONED] if include_abandoned else [])
    stmt = (
        select(List)
        .where(List.status.in_(statuses))
        .options(selectinload(List.tasks), joinedload(List.project))
        .order_by(List.closed_at.desc(), List.id.desc())
    )
    if project_id is not None:
        stmt = stmt.where(List.project_id == project_id)
    return stmt


def history(
    session: Session,
    *,
    project_id: int | None = None,
    include_abandoned: bool = True,
    since: date | None = None,
    until: date | None = None,
    tz: tzinfo | None = None,
) -> list[HistoryDay]:
    stmt = closed_lists_stmt(project_id, include_abandoned)
    days: dict[date, list[List]] = {}
    for day, lst in lists_by_closed_day(session, stmt, since, until, tz):
        days.setdefault(day, []).append(lst)
    return [HistoryDay(day, days[day]) for day in sorted(days, reverse=True)]
```

- [ ] **Step 5: Create `src/todo_manager/domain/gantt.py`**

```python
from dataclasses import dataclass
from datetime import date, datetime, tzinfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import Activity, List, Task
from .queries import closed_lists_stmt, lists_by_closed_day

_ENDINGS = {"task.completed": "done", "task.deferred": "deferred"}


@dataclass(frozen=True)
class Stint:
    start: datetime
    end: datetime
    actor: str
    outcome: str  # "done", "deferred", "taken_over" or "closed"


@dataclass(frozen=True)
class Marker:
    """A Task that was finished while no Stint was running: a moment, not a Stint."""

    at: datetime
    actor: str
    outcome: str  # "done" or "deferred"


@dataclass(frozen=True)
class GanttTask:
    task: Task
    stints: list[Stint]
    markers: list[Marker]


@dataclass(frozen=True)
class GanttList:
    lst: List
    work_start: datetime | None  # start of the Work span; None when the List has no Stints
    tasks: list[GanttTask]


def _trace(entries: list[Activity], closed_at: datetime) -> tuple[list[Stint], list[Marker]]:
    """Replay one Task's start/complete/defer Activity, oldest first."""
    stints: list[Stint] = []
    markers: list[Marker] = []
    start: datetime | None = None
    actor = ""
    for entry in entries:
        if entry.action == "task.started":
            if start is None:
                start, actor = entry.at, entry.actor
            elif entry.actor != actor:
                stints.append(Stint(start, entry.at, actor, "taken_over"))
                start, actor = entry.at, entry.actor
        elif start is None:
            markers.append(Marker(entry.at, entry.actor, _ENDINGS[entry.action]))
        else:
            stints.append(Stint(start, entry.at, actor, _ENDINGS[entry.action]))
            start = None
    if start is not None:
        stints.append(Stint(start, closed_at, actor, "closed"))
    return stints, markers


def gantt(
    session: Session,
    *,
    project_id: int | None = None,
    include_abandoned: bool = True,
    since: date | None = None,
    until: date | None = None,
    tz: tzinfo | None = None,
) -> list[GanttList]:
    """The Lists `history` returns for the same filters, each with its Work span start and Stints."""
    stmt = closed_lists_stmt(project_id, include_abandoned)
    lists = [lst for _, lst in lists_by_closed_day(session, stmt, since, until, tz)]
    # Activity is looked up by Task, not by List, so Stints follow a Task through a Move.
    task_ids = [task.id for lst in lists for task in lst.tasks]
    entries = session.scalars(
        select(Activity)
        .where(Activity.task_id.in_(task_ids), Activity.action.in_(("task.started", *_ENDINGS)))
        .order_by(Activity.at, Activity.id)
    )
    by_task: dict[int, list[Activity]] = {}
    for entry in entries:
        by_task.setdefault(entry.task_id, []).append(entry)

    rows = []
    for lst in lists:
        tasks = []
        for task in lst.tasks:
            stints, markers = _trace(by_task.get(task.id, []), lst.closed_at)
            tasks.append(GanttTask(task, stints, markers))
        starts = [stint.start for item in tasks for stint in item.stints]
        rows.append(GanttList(lst, min(starts, default=None), tasks))
    return sorted(rows, key=lambda row: (row.work_start or row.lst.closed_at, row.lst.id))
```

- [ ] **Step 6: Run the tests to verify they pass**

Run: `uv run pytest tests/domain -q`
Expected: all pass, including the existing `test_history_*` tests in `tests/domain/test_queries.py` (they cover the `closed_lists_stmt` extraction).

- [ ] **Step 7: Commit**

```bash
git add src/todo_manager/domain/queries.py src/todo_manager/domain/gantt.py tests/conftest.py tests/domain/test_gantt.py
git commit -m "feat(history): rebuild Stints and Work spans from Activity"
```

---

### Task 2: Lay Stints out on a time axis

> **Amended after review (commit `3ec32bf`).** The code below is the original plan text; the implementation differs in three ways. (1) `Bar` is named `Stretch`, `_Axis.bar` is `_Axis.stretch` and `format_duration` is `format_length`, to respect the vocabulary constraint. (2) The axis starts on the day of the earliest drawn moment including point markers, is clamped so it never starts after its last day, and `Mark` is `Mark(left, clipped, outcome, text)`. (3) Ticks follow the local calendar so day labels stay on local midnight across a daylight-saving change.

**Files:**
- Modify: `src/todo_manager/domain/queries.py` (add `local_midnight` after `today_local`)
- Create: `src/todo_manager/web/gantt_layout.py`
- Test: `tests/domain/test_queries.py`, `tests/web/test_gantt_layout.py`

**Interfaces:**
- Consumes: `GanttList`, `GanttTask`, `Stint`, `Marker` from `domain/gantt.py` (Task 1); `local_day`, `to_local` from `domain/queries.py`.
- Produces:
  - `local_midnight(day: date, tz: tzinfo | None = None) -> datetime` in `domain/queries.py`: the naive UTC timestamp at which `day` begins locally.
  - In `web/gantt_layout.py`: `format_duration(length: timedelta) -> str` and `layout(lists: list[GanttList], since: date | None, tz: tzinfo | None) -> Chart`.
  - `Chart(ticks: list[Tick], rows: list[ListRow])`; `Tick(left: float, label: str)`; `ListRow(lst: List, span: Bar | None, mark: Mark | None, tasks: list[TaskRow])` where exactly one of `span` and `mark` is set; `TaskRow(task: Task, stints: list[Bar], marks: list[Mark])`; `Bar(left: float, width: float, clipped: bool, outcome: str, text: str)`; `Mark(left: float, outcome: str, text: str)`. `left` and `width` are percentages of the axis, rounded to 2 decimals.
  - For a List's `span` and `mark`, `outcome` is the List status (`"done"` or `"abandoned"`).

- [ ] **Step 1: Write the failing tests**

In `tests/domain/test_queries.py`, add `local_midnight` to the `from todo_manager.domain.queries import (...)` list (after `local_day`) and append:

```python
def test_local_midnight_is_the_utc_start_of_a_local_day():
    assert local_midnight(date(2026, 12, 3), UTC) == datetime(2026, 12, 3, 0, 0)
    assert local_midnight(date(2026, 12, 3), PLUS8) == datetime(2026, 12, 2, 16, 0)
```

Create `tests/web/test_gantt_layout.py`:

```python
from datetime import UTC, date, datetime, timedelta, timezone

import pytest

from todo_manager.domain.gantt import GanttList, GanttTask, Marker, Stint
from todo_manager.domain.models import List, Task
from todo_manager.web.gantt_layout import Bar, Chart, Mark, format_duration, layout

PLUS8 = timezone(timedelta(hours=8))


def T(hour, minute=0, day=3):
    return datetime(2026, 12, day, hour, minute)


def closed_list(closed_at, status="done"):
    return List(id=1, title="a", status=status, closed_at=closed_at)


@pytest.mark.parametrize(
    "length, text",
    [
        (timedelta(seconds=30), "<1m"),
        (timedelta(minutes=25), "25m"),
        (timedelta(hours=2, minutes=5), "2h 05m"),
        (timedelta(days=1, hours=3, minutes=20), "1d 3h"),
    ],
)
def test_format_duration(length, text):
    assert format_duration(length) == text


def test_no_lists_means_an_empty_chart():
    assert layout([], None, UTC) == Chart([], [])


def test_axis_covers_the_local_days_of_the_drawn_work():
    chart = layout([GanttList(closed_list(T(18)), T(6), [])], None, UTC)

    assert chart.rows[0].span == Bar(25.0, 50.0, False, "done", "12-03 06:00–18:00 · 12h 00m")
    assert chart.rows[0].mark is None
    assert [tick.label for tick in chart.ticks[:3]] == ["12-03", "02:00", "04:00"]
    assert [tick.left for tick in chart.ticks[:2]] == [0.0, 8.33]
    assert len(chart.ticks) == 12


def test_axis_uses_the_display_time_zone():
    chart = layout([GanttList(closed_list(T(18)), T(6), [])], None, PLUS8)

    span = chart.rows[0].span
    assert (span.left, span.width) == (29.17, 25.0)
    assert span.text == "12-03 14:00–12-04 02:00 · 12h 00m"
    assert [tick.label for tick in chart.ticks] == ["12-03", "06:00", "12:00", "18:00", "12-04", "06:00", "12:00", "18:00"]


def test_work_before_from_is_clipped_at_the_left_edge():
    chart = layout([GanttList(closed_list(T(12)), T(12, day=2), [])], date(2026, 12, 3), UTC)

    assert chart.rows[0].span == Bar(0.0, 50.0, True, "done", "12-02 12:00–12-03 12:00 · 1d 0h")


def test_from_earlier_than_the_work_does_not_stretch_the_axis():
    chart = layout([GanttList(closed_list(T(18)), T(6), [])], date(2026, 12, 1), UTC)

    assert (chart.rows[0].span.left, chart.rows[0].span.clipped) == (25.0, False)


def test_a_list_without_a_work_span_gets_a_mark_at_its_closing_time():
    chart = layout([GanttList(closed_list(T(12), "abandoned"), None, [])], None, UTC)

    assert chart.rows[0].span is None
    assert chart.rows[0].mark == Mark(50.0, "abandoned", "12-03 12:00")


def test_task_rows_carry_stints_and_marks_with_their_actor():
    task = Task(id=7, title="x", status="deferred")
    item = GanttTask(
        task,
        [Stint(T(6), T(7, 12), "agent:claude", "taken_over")],
        [Marker(T(9), "human", "deferred")],
    )

    chart = layout([GanttList(closed_list(T(18)), T(6), [item])], None, UTC)

    row = chart.rows[0].tasks[0]
    assert row.task is task
    assert row.stints == [Bar(25.0, 5.0, False, "taken_over", "agent:claude · 12-03 06:00–07:12 · 1h 12m · taken over")]
    assert row.marks == [Mark(37.5, "deferred", "human · 12-03 09:00")]
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `uv run pytest tests/web/test_gantt_layout.py tests/domain/test_queries.py -q`
Expected: collection errors, `ModuleNotFoundError: No module named 'todo_manager.web.gantt_layout'` and `ImportError: cannot import name 'local_midnight'`.

- [ ] **Step 3: Add `local_midnight` to `domain/queries.py`**

Insert after `today_local`:

```python
def local_midnight(day: date, tz: tzinfo | None = None) -> datetime:
    """The naive UTC timestamp at which `day` begins; tz=None means the server's local zone."""
    local = datetime.combine(day, time.min)
    local = local.replace(tzinfo=tz) if tz is not None else local.astimezone()
    return local.astimezone(UTC).replace(tzinfo=None)
```

(`UTC`, `date`, `datetime`, `time` and `tzinfo` are already imported in this file.)

- [ ] **Step 4: Create `src/todo_manager/web/gantt_layout.py`**

```python
from dataclasses import dataclass
from datetime import date, datetime, timedelta, tzinfo

from ..domain.gantt import GanttList
from ..domain.models import List, Task
from ..domain.queries import local_day, local_midnight, to_local

_DAY = timedelta(days=1)
_STEPS = [timedelta(hours=h) for h in (1, 2, 3, 6, 12)] + [timedelta(days=d) for d in (1, 2, 7, 14, 30, 90, 365)]
_MAX_TICKS = 12
_ENDED = {"done": "", "deferred": "", "taken_over": " · taken over", "closed": " · unfinished"}


@dataclass(frozen=True)
class Tick:
    left: float
    label: str


@dataclass(frozen=True)
class Bar:
    """A Work span or a Stint, positioned as percentages of the axis."""

    left: float
    width: float
    clipped: bool  # it started before the axis does
    outcome: str
    text: str


@dataclass(frozen=True)
class Mark:
    left: float
    outcome: str
    text: str


@dataclass(frozen=True)
class TaskRow:
    task: Task
    stints: list[Bar]
    marks: list[Mark]


@dataclass(frozen=True)
class ListRow:
    lst: List
    span: Bar | None
    mark: Mark | None  # set instead of `span` when the List has no Work span
    tasks: list[TaskRow]


@dataclass(frozen=True)
class Chart:
    ticks: list[Tick]
    rows: list[ListRow]


def format_duration(length: timedelta) -> str:
    minutes = int(length.total_seconds() // 60)
    if minutes < 1:
        return "<1m"
    days, rest = divmod(minutes, 24 * 60)
    hours, minutes = divmod(rest, 60)
    if days:
        return f"{days}d {hours}h"
    if hours:
        return f"{hours}h {minutes:02d}m"
    return f"{minutes}m"


@dataclass(frozen=True)
class _Axis:
    start: datetime  # naive UTC, a local midnight
    end: datetime
    tz: tzinfo | None

    def pos(self, moment: datetime) -> float:
        share = (moment - self.start) / (self.end - self.start)
        return round(min(max(share, 0.0), 1.0) * 100, 2)

    def bar(self, start: datetime, end: datetime, outcome: str, prefix: str = "", suffix: str = "") -> Bar:
        begins, ends = to_local(start, self.tz), to_local(end, self.tz)
        until = f"{ends:%H:%M}" if begins.date() == ends.date() else f"{ends:%m-%d %H:%M}"
        text = f"{prefix}{begins:%m-%d %H:%M}–{until} · {format_duration(end - start)}{suffix}"
        left = self.pos(start)
        return Bar(left, round(self.pos(end) - left, 2), start < self.start, outcome, text)

    def mark(self, at: datetime, outcome: str, prefix: str = "") -> Mark:
        return Mark(self.pos(at), outcome, f"{prefix}{to_local(at, self.tz):%m-%d %H:%M}")

    def ticks(self) -> list[Tick]:
        total = self.end - self.start
        step = next((step for step in _STEPS if total / step <= _MAX_TICKS), _STEPS[-1])
        day_format = "%Y-%m-%d" if step >= timedelta(days=30) else "%m-%d"
        ticks = []
        moment = self.start
        while moment < self.end:
            local = to_local(moment, self.tz)
            within_day = step < _DAY and (local.hour or local.minute)
            ticks.append(Tick(self.pos(moment), local.strftime("%H:%M" if within_day else day_format)))
            moment += step
        return ticks


def layout(lists: list[GanttList], since: date | None, tz: tzinfo | None) -> Chart:
    """Place Work spans and Stints on an axis of whole local days that fits the drawn work.

    The axis starts on the day of the earliest start, but never before `since`: work that began
    earlier is cut at the left edge. It ends after the latest Closed day.
    """
    if not lists:
        return Chart([], [])
    first_day = min(local_day(row.work_start or row.lst.closed_at, tz) for row in lists)
    if since is not None:
        first_day = max(first_day, since)
    last_day = max(local_day(row.lst.closed_at, tz) for row in lists)
    axis = _Axis(local_midnight(first_day, tz), local_midnight(last_day + _DAY, tz), tz)

    rows = []
    for row in lists:
        lst = row.lst
        span = axis.bar(row.work_start, lst.closed_at, lst.status) if row.work_start else None
        mark = None if span else axis.mark(lst.closed_at, lst.status)
        tasks = [
            TaskRow(
                item.task,
                [axis.bar(s.start, s.end, s.outcome, f"{s.actor} · ", _ENDED[s.outcome]) for s in item.stints],
                [axis.mark(m.at, m.outcome, f"{m.actor} · ") for m in item.markers],
            )
            for item in row.tasks
        ]
        rows.append(ListRow(lst, span, mark, tasks))
    return Chart(axis.ticks(), rows)
```

- [ ] **Step 5: Run the tests to verify they pass**

Run: `uv run pytest tests/web/test_gantt_layout.py tests/domain/test_queries.py -q`
Expected: all pass.

- [ ] **Step 6: Commit**

```bash
git add src/todo_manager/domain/queries.py src/todo_manager/web/gantt_layout.py tests/domain/test_queries.py tests/web/test_gantt_layout.py
git commit -m "feat(history): lay Stints and Work spans out on a time axis"
```

---

### Task 3: Gantt view on the History page

> **Amended after review (commits `673539c`, `c8b369b`, `e7b028d`, `6b84d18`).** The code below is the original plan text; the implementation differs as follows. (1) Stint and Task-marker text names the outcome (`done`, `deferred`, `taken over`, `unfinished`) so colour is not the only cue. (2) The hidden `view` field is output only in the Gantt view, and the active switch link has `aria-current="page"`. (3) `.gantt` uses `contain: inline-size` so the minimum width scrolls inside it on narrow screens. (4) `Chart` is named `GanttLayout` and the template variable is `gantt`, because the glossary avoids "chart". (5) In Task 1, `gantt()` also reads `task.created` and orders Activity by id, so a new Task that reuses a deleted Task's id does not inherit its Stints.

**Files:**
- Modify: `src/todo_manager/web/history.py`
- Modify: `src/todo_manager/web/templates/history.html`
- Create: `src/todo_manager/web/templates/_gantt.html`
- Modify: `src/todo_manager/web/static/app.css` (append a section at the end of the file)
- Modify: `docs/spec.md` (the `- **History**:` bullet under the web UI section)
- Test: `tests/web/test_web_history.py`

**Interfaces:**
- Consumes: `gantt(session, *, project_id, include_abandoned, since, until, tz) -> list[GanttList]` from `domain/gantt.py` (Task 1); `layout(lists, since, tz) -> Chart` from `web/gantt_layout.py` (Task 2) with `Chart.ticks[*].left/.label`, `Chart.rows[*].lst/.span/.mark/.tasks`, `TaskRow.task/.stints/.marks`, `Stretch.left/.width/.clipped/.outcome/.text` (the class the Task 2 code below calls `Bar`; see the amendment note in Task 2), `Mark.left/.clipped/.outcome/.text`; the `stamped` fixture (Task 1).
- Produces: `/history?view=gantt`. Template context gains `view` (`"list"` or `"gantt"`), `chart` (`Chart` or `None`), `filter_query` (URL-encoded current filters without `view`) and `empty` (bool).

- [ ] **Step 1: Write the failing tests**

In `tests/web/test_web_history.py`, change the last import line to:

```python
from todo_manager.domain.tasks import complete_task, defer_task, start_task
```

and append:

```python
GANTT = ALL + "&view=gantt"


def build_gantt(stamped):
    def build(s):
        work = create_project(s, HUMAN, "Work")
        a = create_list(s, CLAUDE, "alpha list", project_id=work.id, tasks=[TaskDraft("draft"), TaskDraft("polish")])
        stamped(s, datetime(2026, 12, 3, 10, 0), start_task, CLAUDE, a.tasks[0].id)
        stamped(s, datetime(2026, 12, 3, 10, 30), complete_task, CLAUDE, a.tasks[0].id)
        stamped(s, datetime(2026, 12, 3, 11, 0), defer_task, CLAUDE, a.tasks[1].id, "later")
        complete_list(s, CLAUDE, a.id, "retro")
        c = create_list(s, HUMAN, "gamma list", tasks=[TaskDraft("never")])
        abandon_list(s, HUMAN, c.id, "not needed")
        s.flush()
        close_at(s, a.id, datetime(2026, 12, 3, 12, 0))
        close_at(s, c.id, datetime(2026, 12, 2, 9, 0))
        return work.id

    return build


def test_day_list_is_the_default_view_and_links_to_the_gantt(web, signed_in, seed):
    seed(build_timeline)

    html = signed_in.get(ALL).text

    assert 'class="timeline"' in html and 'class="gantt"' not in html
    assert 'href="/history?project_id=&amp;from=&amp;to=&amp;abandoned=1&amp;view=gantt"' in html
    assert 'class="timeline"' in signed_in.get(ALL + "&view=nope").text


def test_gantt_draws_work_spans_stints_and_marks(web, signed_in, seed, stamped):
    seed(build_gantt(stamped))

    html = signed_in.get(GANTT).text

    assert 'class="gantt"' in html and 'class="timeline"' not in html
    assert html.index("gamma list") < html.index("alpha list")
    assert 'class="g-span done"' in html and "12-03 10:00–12:00 · 2h 00m" in html
    assert 'class="g-stint done"' in html and "agent:claude · 12-03 10:00–10:30 · 30m" in html
    assert 'class="g-mark deferred"' in html and "agent:claude · 12-03 11:00" in html
    assert 'href="/lists/' in html and 'href="/tasks/' in html
    assert "never" in html


def test_gantt_greys_abandoned_lists_and_shows_the_reason_on_hover(web, signed_in, seed, stamped):
    seed(build_gantt(stamped))

    html = signed_in.get(GANTT).text

    assert 'class="g-list abandoned"' in html
    assert 'title="Abandoned: not needed"' in html
    assert 'class="g-mark abandoned"' in html


def test_gantt_keeps_the_history_filters(web, signed_in, seed, stamped):
    work_id = seed(build_gantt(stamped))

    shown = signed_in.get(GANTT).text
    hidden = signed_in.get(GANTT + "&abandoned=0").text
    work = signed_in.get(GANTT + f"&project_id={work_id}").text
    day = signed_in.get("/history?from=2026-12-02&to=2026-12-02&view=gantt").text

    assert '<input type="hidden" name="view" value="gantt">' in shown
    assert "gamma list" not in hidden and "alpha list" in hidden
    assert "gamma list" not in work and "alpha list" in work
    assert "gamma list" in day and "alpha list" not in day


def test_gantt_marks_work_that_started_before_from(web, signed_in, seed, stamped):
    def build(s):
        a = create_list(s, CLAUDE, "overnight", tasks=[TaskDraft("x"), TaskDraft("y")])
        stamped(s, datetime(2026, 12, 2, 23, 0), start_task, CLAUDE, a.tasks[0].id)
        stamped(s, datetime(2026, 12, 3, 1, 0), complete_task, CLAUDE, a.tasks[0].id)
        stamped(s, datetime(2026, 12, 2, 22, 0), complete_task, CLAUDE, a.tasks[1].id)
        complete_list(s, CLAUDE, a.id, "retro")
        s.flush()
        close_at(s, a.id, datetime(2026, 12, 3, 2, 0))

    seed(build)

    html = signed_in.get("/history?from=2026-12-03&to=2026-12-03&view=gantt").text

    assert 'class="g-stint done clipped"' in html and 'class="g-span done clipped"' in html
    assert 'class="g-mark done clipped"' in html


def test_empty_gantt_shows_the_same_messages(signed_in):
    assert "Nothing has been completed yet" in signed_in.get(GANTT).text
    assert "Nothing matches these filters." in signed_in.get("/history?view=gantt").text
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `uv run pytest tests/web/test_web_history.py -q`
Expected: the six new tests fail (for example `assert 'href="/history?project_id=...view=gantt"' in html`); the existing tests pass.

- [ ] **Step 3: Serve both views from `web/history.py`**

Replace the imports at the top of the file with:

```python
from datetime import date, timedelta
from urllib.parse import urlencode

from fastapi import Depends, Query, Request
from sqlalchemy.orm import Session

from ..domain.gantt import gantt
from ..domain.projects import list_projects
from ..domain.queries import history, today_local
from .deps import get_session
from .gantt_layout import layout
from .render import render
from .router import protected
```

Replace the whole `history_page` function with:

```python
@protected.get("/history")
def history_page(
    request: Request,
    project_id: str | None = None,
    abandoned: str | None = None,
    from_: str | None = Query(None, alias="from"),
    to: str | None = None,
    view: str | None = None,
    session: Session = Depends(get_session),
):
    tz = request.app.state.display_tz
    today = today_local(tz)
    since = _parse_day(from_, today - timedelta(days=6))
    until = _parse_day(to, today)
    project_id = _parse_project_id(project_id)
    include_abandoned = abandoned != "0"
    view = "gantt" if view == "gantt" else "list"
    filters = dict(project_id=project_id, include_abandoned=include_abandoned, since=since, until=until, tz=tz)
    days, chart = [], None
    if view == "gantt":
        chart = layout(gantt(session, **filters), since, tz)
    else:
        days = history(session, **filters)
    filter_query = urlencode({
        "project_id": project_id or "",
        "from": since.isoformat() if since else "",
        "to": until.isoformat() if until else "",
        "abandoned": "1" if include_abandoned else "0",
    })
    return render(
        request, "history.html", nav=True, active="history",
        days=days, chart=chart, view=view, filter_query=filter_query,
        empty=not (chart.rows if chart else days),
        projects=list_projects(session, include_archived=True),
        project_id=project_id, abandoned=include_abandoned, since=since, until=until,
    )
```

- [ ] **Step 4: Add the view switch to `templates/history.html`**

Replace the whole file with:

```html
{% extends "base.html" %}
{% block title %}History · ToDo Manager{% endblock %}
{% block content %}
<header class="pagehead">
  <div>
    <p class="kicker">Closed work</p>
    <h1>History</h1>
  </div>
  <nav class="seg" aria-label="History view">
    <a href="/history?{{ filter_query }}" class="{{ 'on' if view == 'list' }}">Day list</a>
    <a href="/history?{{ filter_query }}&amp;view=gantt" class="{{ 'on' if view == 'gantt' }}">Gantt</a>
  </nav>
</header>
<form method="get" action="/history" class="filters" onchange="this.requestSubmit()">
  <input type="hidden" name="view" value="{{ view }}">
  <select name="project_id">
    <option value="">All Projects</option>
    {% for project in projects %}
    <option value="{{ project.id }}" {{ 'selected' if project.id == project_id }}>{{ project.name }}</option>
    {% endfor %}
  </select>
  <label>From <input type="date" name="from" value="{{ since.isoformat() if since else '' }}"></label>
  <label>To <input type="date" name="to" value="{{ until.isoformat() if until else '' }}"></label>
  <input type="hidden" name="abandoned" value="0">
  <label><input type="checkbox" name="abandoned" value="1" {{ 'checked' if abandoned }}> Show abandoned</label>
  <noscript><button type="submit">Filter</button></noscript>
</form>

{% if empty %}
<p class="empty">{{ 'Nothing matches these filters.' if project_id or not abandoned or since or until else 'Nothing has been completed yet.' }}</p>
{% endif %}

{% if view == 'gantt' %}
{% if not empty %}{% include "_gantt.html" %}{% endif %}
{% else %}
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
      <span class="ref" title="list_id for Agents">#{{ lst.id }}</span><a href="/lists/{{ lst.id }}">{{ lst.title }}</a>
      <span class="badge {{ lst.status }}">{{ lst.status }}</span>
      <span class="meta">{{ lst.project.name }} · {{ lst.closed_at|localtime('%H:%M') }} · {{ lst.closed_by }}
        {% if p %} · {{ p.done }}/{{ p.counted }}{% if p.deferred %} · {{ p.deferred }} deferred{% endif %}{% endif %}</span>
      {% if lst.status == 'abandoned' %}<p class="meta">Reason: {{ lst.abandon_reason }}</p>{% endif %}
    </article>
    {% endfor %}
  {% endfor %}
</div>
{% endif %}
{% endblock %}
```

The only changes from the current file are: the `<nav class="seg">` in the header, the hidden `view` input, `{% if empty %}` instead of `{% if not days %}`, and the `{% if view == 'gantt' %}` branch around the unchanged `<div class="timeline">`. The `.seg` switch style already exists in `app.css` (the Schedule page uses it).

- [ ] **Step 5: Create `templates/_gantt.html`**

```html
{% set gridlines %}{% for tick in chart.ticks %}<i class="g-tick" style="left: {{ tick.left }}%"></i>{% endfor %}{% endset %}
<div class="gantt">
  <div class="gantt-grid">
    <div class="g-row g-axis">
      <div class="g-name"></div>
      <div class="g-track">
        {% for tick in chart.ticks %}<span class="g-tick-label" style="left: {{ tick.left }}%">{{ tick.label }}</span>{% endfor %}
      </div>
    </div>
    {% for row in chart.rows %}
    {% set lst = row.lst %}
    <section class="g-list{{ ' abandoned' if lst.status == 'abandoned' }}">
      <div class="g-row g-list-row">
        <div class="g-name">
          <span class="ref" title="list_id for Agents">#{{ lst.id }}</span>
          <a href="/lists/{{ lst.id }}"{% if lst.status == 'abandoned' %} title="Abandoned: {{ lst.abandon_reason }}"{% endif %}>{{ lst.title }}</a>
          <span class="badge {{ lst.status }}">{{ lst.status }}</span>
          <p class="meta">{{ lst.project.name }} · {{ lst.closed_by }} · {{ (row.span or row.mark).text }}</p>
        </div>
        <div class="g-track">
          {{ gridlines }}
          {% if row.span %}
          <span class="g-span {{ row.span.outcome }}{{ ' clipped' if row.span.clipped }}" style="left: {{ row.span.left }}%; width: {{ row.span.width }}%" title="{{ row.span.text }}"></span>
          {% else %}
          <span class="g-mark {{ row.mark.outcome }}{{ ' clipped' if row.mark.clipped }}" style="left: {{ row.mark.left }}%" title="{{ row.mark.text }}"></span>
          {% endif %}
        </div>
      </div>
      {% for item in row.tasks %}
      <div class="g-row g-task-row">
        <div class="g-name">
          <a href="/tasks/{{ item.task.id }}">{{ item.task.title }}</a>
          <span class="badge {{ item.task.status }}">{{ item.task.status|replace('_', ' ') }}</span>
          {% for drawn in item.stints + item.marks %}<p class="meta">{{ drawn.text }}</p>{% endfor %}
        </div>
        <div class="g-track">
          {{ gridlines }}
          {% for stint in item.stints %}
          <span class="g-stint {{ stint.outcome }}{{ ' clipped' if stint.clipped }}" style="left: {{ stint.left }}%; width: {{ stint.width }}%" title="{{ stint.text }}"></span>
          {% endfor %}
          {% for mark in item.marks %}
          <span class="g-mark {{ mark.outcome }}{{ ' clipped' if mark.clipped }}" style="left: {{ mark.left }}%" title="{{ mark.text }}"></span>
          {% endfor %}
        </div>
      </div>
      {% endfor %}
    </section>
    {% endfor %}
  </div>
</div>
```

Every Stint's Actor, start, end and length are printed as text under the Task title, so nothing depends on hovering; the `title` attributes repeat it for convenience.

- [ ] **Step 6: Append the Gantt styles to `static/app.css`**

Add at the very end of the file:

```css

/* ---------- History Gantt ---------- */
.gantt { overflow-x: auto; margin-top: .5rem; }
.gantt-grid { min-width: 760px; }
.g-row { display: grid; grid-template-columns: minmax(220px, 32%) 1fr; gap: 1rem; align-items: center; }
.g-axis { padding: 0 calc(1rem + 1px); margin-bottom: .3rem; }
.g-name { min-width: 0; overflow-wrap: anywhere; }
.g-name .meta { margin: .1rem 0; }
.g-name .ref { float: right; margin: .3rem 0 0 .65rem; font-size: .7rem; }
.g-list { background: var(--surface); border: 1px solid var(--rule); border-radius: 12px; padding: .75rem 1rem; margin-bottom: .55rem; box-shadow: var(--shadow); }
.g-list.abandoned { opacity: .62; }
.g-list a { color: var(--ink); text-decoration: none; }
.g-list a:hover { color: var(--accent-deep); }
.g-list-row a { font-family: var(--serif); font-size: 1.3rem; font-weight: 600; }
.g-task-row { margin-top: .45rem; padding-top: .45rem; border-top: 1px dashed var(--rule); }
.g-track { position: relative; height: 1.5rem; background: var(--tint); border-radius: 6px; overflow: hidden; }
.g-axis .g-track { height: 1.1rem; background: none; overflow: visible; }
.g-tick { position: absolute; top: 0; bottom: 0; width: 1px; background: var(--rule); }
.g-tick-label { position: absolute; font-family: var(--mono); font-size: .66rem; color: var(--muted); white-space: nowrap; }
.g-span, .g-stint { position: absolute; top: .3rem; bottom: .3rem; min-width: 6px; border-radius: 4px; background: var(--muted); }
.g-span { top: .55rem; bottom: .55rem; opacity: .55; }
.g-span.done, .g-stint.done, .g-mark.done { background: var(--ok); }
.g-stint.deferred, .g-mark.deferred { background: var(--amber); }
.g-stint.taken_over { background: var(--coral); }
.g-span.clipped, .g-stint.clipped { border-left: 3px dashed var(--ink); border-radius: 0 4px 4px 0; }
.g-mark { position: absolute; top: 50%; width: .6rem; height: .6rem; margin: -.3rem 0 0 -.3rem; border-radius: 2px; transform: rotate(45deg); background: var(--muted); }
.g-mark.clipped { margin-left: 0; transform: none; width: 3px; border-radius: 0; outline: 1px dashed var(--ink); }
```

`closed` Stints and `abandoned` spans and marks keep the default `var(--muted)` fill.

- [ ] **Step 7: Run the tests to verify they pass**

Run: `uv run pytest -q`
Expected: the whole suite passes.

- [ ] **Step 8: Look at it in a browser**

Start the server the way `README.md` describes, open `/history?from=&to=&view=gantt`, and check: the switch highlights "Gantt"; changing a filter keeps the Gantt view; List rows are oldest-first; Stints line up with the tick labels; an Abandoned List is greyed and shows its reason on hover; at a narrow window width the chart scrolls sideways instead of squeezing.

- [ ] **Step 9: Update `docs/spec.md`**

Replace the `- **History**:` bullet with these two bullets:

```markdown
- **History** (`/history`): closed Lists (`done` and `abandoned`) in two views sharing the same filters: Project, From and To (both endpoint dates included, matched against the local Closed day), and a toggle that hides `abandoned` Lists. The view is kept in the URL (`/history?view=gantt`); anything else is the Day list. Clicking a List shows its Brief, Retrospective, every Task with status and Retrospective, and the List's Activity.
  - **Day list** (default): groups Lists by Closed day, newest day first, with one heading per day and entries ordered by closing time, newest first. For a Done List, its Closed day is also its Finished day on the Calendar. Year and month headers mark the start of each period. `abandoned` Lists are shown greyed with their reason.
  - **Gantt**: the same Lists on one time axis, ordered by the start of their Work span (Lists without one by closing time), each followed by its Tasks in position order. Stints are rebuilt from Activity: a Stint runs from `task.started` to the next `task.completed` or `task.deferred`, a `task.started` by another Actor, or the List's final close, and is labelled with the Actor who started it. A Task finished without a running Stint, and a List with no Stints, get a point marker instead. Stints follow a Task through a Move; deleted Tasks are not drawn. The axis covers whole local days from the earliest drawn start (never before From) to the latest Closed day; work that started before From, and point markers before From, are cut at the left edge and marked. Colour shows the outcome, `abandoned` Lists are greyed with their reason on hover, and List and Task rows link to their pages. Read-only, no JavaScript.
```

- [ ] **Step 10: Commit**

```bash
git add src/todo_manager/web/history.py src/todo_manager/web/templates/history.html src/todo_manager/web/templates/_gantt.html src/todo_manager/web/static/app.css tests/web/test_web_history.py docs/spec.md
git commit -m "feat(history): add a Gantt view of Work spans and Stints"
```
