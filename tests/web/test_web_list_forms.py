from sqlalchemy.orm import Session

from todo_manager.domain.actors import Actor
from todo_manager.domain.lists import TaskDraft, create_list, get_list
from todo_manager.domain.models import List, ListStatus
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
    assert [t.title for t in read(web, lambda s: get_list(s, list_id).tasks)] == ["one", "two"]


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
    assert f'action="/lists/{list_id}/tasks"' not in closed_html


HUGE = "99999999999999999999999"


def test_overflowing_ids_are_404_pages_not_500s(web, owner):
    responses = [
        owner.get(f"/lists/{HUGE}/edit"),
        owner.get(f"/lists/{HUGE}"),
        owner.get(f"/tasks/{HUGE}"),
        owner.post("/lists", title="x", project_id=HUGE),
        owner.post(f"/tasks/{HUGE}/start"),
    ]

    for response in responses:
        assert response.status_code == 404
        assert "Not found" in response.text and "<html" in response.text


def test_overview_links_to_new_list(web, owner):
    assert 'href="/lists/new"' in owner.get("/").text


def test_new_is_not_swallowed_by_the_detail_route(web, owner):
    assert owner.get("/lists/new").status_code == 200
