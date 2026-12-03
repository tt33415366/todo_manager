from datetime import date

import pytest

from todo_manager.domain.actors import Actor
from todo_manager.domain.lists import TaskDraft, abandon_list, complete_list, create_list
from todo_manager.domain.tasks import complete_task, defer_task, start_task

HUMAN = Actor.human()
CLAUDE = Actor.agent("claude")


@pytest.fixture
def signed_in(web):
    web.http.post("/login", data={"token": web.owner_token})
    return web.http


def test_detail_shows_brief_tasks_in_order_and_activity(web, signed_in, seed):
    def build(s):
        lst = create_list(
            s, CLAUDE, "Ship v1", brief="**Release** the MVP", deadline=date(2000, 1, 1),
            tasks=[TaskDraft("first"), TaskDraft("second", brief="why"), TaskDraft("third")],
        )
        start_task(s, CLAUDE, lst.tasks[0].id)
        complete_task(s, CLAUDE, lst.tasks[1].id, retrospective="went *fine*")
        defer_task(s, CLAUDE, lst.tasks[2].id, "out of scope")
        return lst.id

    list_id = seed(build)

    html = signed_in.get(f"/lists/{list_id}").text

    assert "Ship v1" in html and "<strong>Release</strong>" in html
    marks = [f"<strong>{t}</strong>" for t in ("first", "second", "third")]
    assert [html.index(m) for m in marks] == sorted(html.index(m) for m in marks)
    assert "agent:claude" in html and "<em>fine</em>" in html
    assert "out of scope" in html
    assert "Overdue" in html and "1/2" in html
    assert "list.created" in html and "task.deferred" in html


def test_closed_lists_show_retrospective_and_reason(web, signed_in, seed):
    def build(s):
        done = create_list(s, HUMAN, "Done list")
        complete_list(s, CLAUDE, done.id, "## Outcome\nAll good")
        gone = create_list(s, HUMAN, "Gone list")
        abandon_list(s, HUMAN, gone.id, "no longer needed")
        return done.id, gone.id

    done_id, gone_id = seed(build)

    done_html = signed_in.get(f"/lists/{done_id}").text
    gone_html = signed_in.get(f"/lists/{gone_id}").text

    assert "<h2>Outcome</h2>" in done_html and "All good" in done_html
    assert "no longer needed" in gone_html and "Abandoned" in gone_html


def test_agent_written_markdown_cannot_inject_html(web, signed_in, seed):
    list_id = seed(lambda s: create_list(s, CLAUDE, "<i>t</i>", brief="<script>alert(1)</script>").id)

    html = signed_in.get(f"/lists/{list_id}").text

    assert "<script>alert(1)</script>" not in html
    assert "<i>t</i>" not in html


def test_unknown_list_is_a_404_page(signed_in):
    response = signed_in.get("/lists/9999")

    assert response.status_code == 404
    assert "Not found" in response.text and "<html" in response.text


def test_fragment_is_partial_and_the_page_polls_it(web, signed_in, seed):
    list_id = seed(lambda s: create_list(s, HUMAN, "A list", tasks=[TaskDraft("t")]).id)

    page = signed_in.get(f"/lists/{list_id}").text
    fragment = signed_in.get(f"/fragments/lists/{list_id}")

    assert f'hx-get="/fragments/lists/{list_id}"' in page and "every 15s" in page
    assert "<html" not in fragment.text and "t" in fragment.text


def test_detail_requires_login(web):
    assert web.http.get("/lists/1").status_code == 303
