from datetime import date

import pytest
from sqlalchemy.orm import Session

from todo_manager.domain.actors import Actor
from todo_manager.domain.errors import RuleViolation
from todo_manager.domain.lists import create_list
from todo_manager.domain.projects import create_project, get_inbox, list_projects
from todo_manager.web.forms import form_date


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
