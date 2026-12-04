from fastapi import Depends, Form, HTTPException, Request
from sqlalchemy.orm import Session

from ..domain.errors import NotFoundError
from ..domain.lists import (
    TaskDraft, abandon_list, complete_list, create_list, delete_list, get_list, reopen_list, update_list,
)
from ..domain.projects import list_projects
from ..domain.retrospective import RETROSPECTIVE_TEMPLATE
from ..domain.tasks import add_tasks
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
