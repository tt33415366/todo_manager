from datetime import date

import pytest

from todo_manager.domain.actors import Actor
from todo_manager.domain.lists import TaskDraft, complete_list, create_list
from todo_manager.domain.projects import create_project, set_archived
from todo_manager.domain.tasks import complete_task, defer_task, start_task

HUMAN = Actor.human()
CLAUDE = Actor.agent("claude")


@pytest.fixture
def signed_in(web):
    web.http.post("/login", data={"token": web.owner_token})
    return web.http


def test_empty_overview(signed_in):
    assert "No open Lists" in signed_in.get("/").text


def test_overview_groups_sorts_and_hides(web, signed_in, seed):
    def build(s):
        work = create_project(s, HUMAN, "Work")
        old = create_project(s, HUMAN, "Old")
        create_list(s, HUMAN, "later list", project_id=work.id, deadline=date(2999, 1, 1))
        create_list(s, HUMAN, "overdue list", project_id=work.id, deadline=date(2000, 1, 1))
        create_list(s, HUMAN, "undated list", project_id=work.id)
        create_list(s, HUMAN, "inbox list")
        done = create_list(s, HUMAN, "finished list", project_id=work.id)
        complete_list(s, HUMAN, done.id)
        create_list(s, HUMAN, "archived list", project_id=old.id)
        set_archived(s, HUMAN, old.id, True)

    seed(build)

    html = signed_in.get("/").text

    assert html.index("Inbox") < html.index("Work")
    order = [html.index(t) for t in ("overdue list", "later list", "undated list")]
    assert order == sorted(order)
    assert "finished list" not in html and "archived list" not in html
    assert "Overdue" in html


def test_cards_show_progress_deferred_and_who_is_working(web, signed_in, seed):
    def build(s):
        lst = create_list(s, HUMAN, "Ship", tasks=[TaskDraft(t) for t in ("a", "b", "c", "d")])
        complete_task(s, HUMAN, lst.tasks[0].id)
        defer_task(s, HUMAN, lst.tasks[1].id, "later")
        defer_task(s, HUMAN, lst.tasks[2].id, "later")
        start_task(s, CLAUDE, lst.tasks[3].id)
        create_list(s, HUMAN, "Solo")

    seed(build)

    html = signed_in.get("/").text

    assert "1/2" in html and "2 deferred" in html
    assert "agent:claude" in html
    assert "No Tasks" in html


def test_active_tasks_group_by_assignee_and_keep_their_links(signed_in, seed):
    def build(s):
        lst = create_list(s, HUMAN, "Ship", tasks=[TaskDraft(t) for t in ("Build", "Review", "Test", "Wait")])
        for task, actor in zip(lst.tasks, (CLAUDE, Actor.agent("reviewer"), CLAUDE)):
            start_task(s, actor, task.id)
        return [task.id for task in lst.tasks]

    build_id, review_id, test_id, waiting_id = seed(build)
    html = signed_in.get("/fragments/overview").text
    assert html.count("agent:claude") == 1
    assert html.index("agent:claude") < html.index(">Build</a>") < html.index(">Test</a>") < html.index("agent:reviewer")
    for task_id, title in ((build_id, "Build"), (review_id, "Review"), (test_id, "Test")):
        assert f'#{task_id}</span>' in html and f'href="/tasks/{task_id}">{title}</a>' in html
    assert f'href="/tasks/{waiting_id}"' not in html


def test_titles_are_escaped(web, signed_in, seed):
    seed(lambda s: create_list(s, HUMAN, "<b>bold</b>"))

    html = signed_in.get("/").text

    assert "<b>bold</b>" not in html and "&lt;b&gt;bold&lt;/b&gt;" in html


def test_fragment_is_partial_and_the_page_polls_it(web, signed_in, seed):
    seed(lambda s: create_list(s, HUMAN, "A list"))

    page = signed_in.get("/").text
    fragment = signed_in.get("/fragments/overview")

    assert 'hx-get="/fragments/overview"' in page and 'hx-trigger="every 15s"' in page
    assert fragment.status_code == 200
    assert "<html" not in fragment.text and "A list" in fragment.text


def test_fragment_requires_login(web):
    assert web.http.get("/fragments/overview").status_code == 303
