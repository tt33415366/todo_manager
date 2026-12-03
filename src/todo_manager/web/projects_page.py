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
