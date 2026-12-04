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
    task = start_task(session, HUMAN, task_id).task
    return _done(session, task.list_id)


@mutating.post("/tasks/{task_id}/complete")
def complete(task_id: int, retrospective: str = Form(""), session: Session = Depends(get_session)):
    task = complete_task(session, HUMAN, task_id, retrospective).task
    return _done(session, task.list_id)


@mutating.post("/tasks/{task_id}/reopen")
def reopen(task_id: int, session: Session = Depends(get_session)):
    task = reopen_task(session, HUMAN, task_id).task
    return _done(session, task.list_id)


@mutating.post("/tasks/{task_id}/defer")
def defer(task_id: int, reason: str = Form(""), session: Session = Depends(get_session)):
    task = defer_task(session, HUMAN, task_id, reason).task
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
    task = update_task(
        session, HUMAN, task_id, title=title, brief=brief, deadline=due, retrospective=retrospective
    ).task
    return _done(session, task.list_id)


@mutating.post("/tasks/{task_id}/move")
def move(task_id: int, target_list_id: int = Form(...), session: Session = Depends(get_session)):
    task = move_task(session, HUMAN, task_id, target_list_id).task
    return _done(session, task.list_id)


@mutating.post("/tasks/{task_id}/delete")
def delete(task_id: int, session: Session = Depends(get_session)):
    list_id = get_task(session, task_id).list_id
    delete_task(session, HUMAN, task_id)
    return _done(session, list_id)
