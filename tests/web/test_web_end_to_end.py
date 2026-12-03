from sqlalchemy.orm import Session

from todo_manager.domain.lists import get_list
from todo_manager.domain.projects import list_projects


def test_human_flow_through_the_forms(web, owner):
    owner.post("/projects", name="Home")
    new_page = owner.get("/lists/new").text
    assert "Home" in new_page

    with Session(web.engine) as session:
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
