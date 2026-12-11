from sqlalchemy.orm import Session

from todo_manager.domain.actors import Actor
from todo_manager.domain.lists import TaskDraft, create_list, get_list
from todo_manager.domain.models import Task, TaskStatus
from todo_manager.domain.tasks import get_task

HUMAN = Actor.human()


def read(web, fn):
    with Session(web.engine) as session:
        return fn(session)


def setup(seed, *titles):
    def run(session):
        lst = create_list(session, HUMAN, "L", tasks=[TaskDraft(t) for t in titles])
        session.flush()
        return int(lst.id), tuple(int(t.id) for t in lst.tasks)

    return seed(run)


def test_start_complete_and_reopen(web, owner, seed):
    list_id, (task_id,) = setup(seed, "a")

    response = owner.post(f"/tasks/{task_id}/start")
    assert response.status_code == 303 and response.headers["location"] == f"/lists/{list_id}"
    task = read(web, lambda s: get_task(s, task_id))
    assert (task.status, task.assignee) == (TaskStatus.IN_PROGRESS, "human")

    owner.post(f"/tasks/{task_id}/complete", retrospective="learned")
    task = read(web, lambda s: get_task(s, task_id))
    assert (task.status, task.retrospective, task.completed_by) == (TaskStatus.DONE, "learned", "human")

    owner.post(f"/tasks/{task_id}/reopen")
    assert read(web, lambda s: get_task(s, task_id).status) == TaskStatus.OPEN


def test_complete_without_a_retrospective_is_fine(web, owner, seed):
    _, (task_id,) = setup(seed, "a")

    assert owner.post(f"/tasks/{task_id}/complete").status_code == 303
    assert read(web, lambda s: get_task(s, task_id).status) == TaskStatus.DONE


def test_defer_requires_a_reason(web, owner, seed):
    _, (task_id,) = setup(seed, "a")

    assert owner.post(f"/tasks/{task_id}/defer", reason=" ").status_code == 400
    assert owner.post(f"/tasks/{task_id}/defer", reason="later").status_code == 303
    task = read(web, lambda s: get_task(s, task_id))
    assert (task.status, task.defer_reason) == (TaskStatus.DEFERRED, "later")


def test_move_up_and_down(web, owner, seed):
    list_id, (a, b, c) = setup(seed, "a", "b", "c")

    owner.post(f"/tasks/{c}/up")
    assert [t.title for t in read(web, lambda s: get_list(s, list_id).tasks)] == ["a", "c", "b"]

    owner.post(f"/tasks/{a}/down")
    assert [t.title for t in read(web, lambda s: get_list(s, list_id).tasks)] == ["c", "a", "b"]


def test_edit_task(web, owner, seed):
    list_id, (task_id,) = setup(seed, "a")

    response = owner.post(
        f"/tasks/{task_id}/edit", title="A2", brief="b", deadline="2026-12-31", retrospective="r"
    )

    assert response.status_code == 303 and response.headers["location"] == f"/lists/{list_id}"
    task = read(web, lambda s: get_task(s, task_id))
    assert (task.title, task.brief, task.retrospective, str(task.deadline)) == ("A2", "b", "r", "2026-12-31")

    owner.post(f"/tasks/{task_id}/edit", title="A2", brief="", deadline="", retrospective="")
    assert read(web, lambda s: get_task(s, task_id).deadline) is None


def test_move_to_another_list(web, owner, seed):
    list_id, (task_id,) = setup(seed, "a")
    other_id, _ = setup(seed, "z")

    response = owner.post(f"/tasks/{task_id}/move", target_list_id=str(other_id))

    assert response.status_code == 303 and response.headers["location"] == f"/lists/{other_id}"
    assert read(web, lambda s: get_task(s, task_id).list_id) == other_id
    assert owner.post(f"/tasks/{task_id}/move", target_list_id=str(other_id)).status_code == 400  # same list


def test_delete_task_even_in_a_closed_list(web, owner, seed):
    list_id, (task_id,) = setup(seed, "a")
    owner.post(f"/lists/{list_id}/abandon", reason="x")

    response = owner.post(f"/tasks/{task_id}/delete")

    assert response.status_code == 303 and response.headers["location"] == f"/lists/{list_id}"
    assert read(web, lambda s: s.get(Task, task_id)) is None


def test_unknown_task_is_404(web, owner):
    assert owner.post("/tasks/999/start").status_code == 404
    assert owner.get("/tasks/999").status_code == 404
    assert owner.get("/tasks/999/edit").status_code == 404


def test_task_page_is_read_only_with_quick_actions(web, owner, seed):
    list_id, (task_id,) = setup(seed, "a")

    html = owner.get(f"/tasks/{task_id}").text

    assert "<form method=\"post\" action=\"/tasks/%d/edit\"" % task_id not in html
    assert f'href="/tasks/{task_id}/edit"' in html
    for action in ("start", "complete", "delete"):
        assert f'action="/tasks/{task_id}/{action}"' in html

    owner.post(f"/tasks/{task_id}/complete")
    done = owner.get(f"/tasks/{task_id}").text
    assert f'action="/tasks/{task_id}/reopen"' in done
    assert f'action="/tasks/{task_id}/complete"' not in done


def test_task_edit_page_shows_every_action_form(web, owner, seed):
    list_id, (task_id,) = setup(seed, "a")
    setup(seed, "z")

    html = owner.get(f"/tasks/{task_id}/edit").text

    for action in ("edit", "complete", "defer", "move", "delete"):
        assert f'action="/tasks/{task_id}/{action}"' in html
    assert "Move to" in html


def test_list_body_has_quick_actions_for_open_lists_only(web, owner, seed):
    list_id, (first, second) = setup(seed, "a", "b")

    html = owner.get(f"/fragments/lists/{list_id}").text
    assert f'action="/tasks/{first}/start"' in html and f'action="/tasks/{first}/complete"' in html
    assert f'action="/tasks/{first}/up"' not in html and f'action="/tasks/{first}/down"' in html
    assert f'action="/tasks/{second}/up"' in html and f'action="/tasks/{second}/down"' not in html
    assert f'href="/tasks/{first}"' in html

    owner.post(f"/lists/{list_id}/abandon", reason="x")
    closed = owner.get(f"/fragments/lists/{list_id}").text
    assert f'action="/tasks/{first}/start"' not in closed
    assert f'href="/tasks/{first}"' in closed
