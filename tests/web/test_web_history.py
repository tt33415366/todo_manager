from datetime import UTC, datetime

import pytest
from sqlalchemy import update

from todo_manager.domain.actors import Actor
from todo_manager.domain.lists import TaskDraft, abandon_list, complete_list, create_list
from todo_manager.domain.models import List
from todo_manager.domain.projects import create_project
from todo_manager.domain.tasks import complete_task, defer_task

HUMAN = Actor.human()
CLAUDE = Actor.agent("claude")


@pytest.fixture
def signed_in(web):
    web.app.state.display_tz = UTC
    web.http.post("/login", data={"token": web.owner_token})
    return web.http


def close_at(s, list_id, moment):
    s.execute(update(List).where(List.id == list_id).values(closed_at=moment))


def build_timeline(s):
    work = create_project(s, HUMAN, "Work")
    a = create_list(s, CLAUDE, "alpha list", project_id=work.id, tasks=[TaskDraft("x"), TaskDraft("y")])
    complete_task(s, CLAUDE, a.tasks[0].id)
    defer_task(s, CLAUDE, a.tasks[1].id, "later")
    complete_list(s, CLAUDE, a.id, "retro")
    b = create_list(s, HUMAN, "beta list")
    complete_list(s, HUMAN, b.id)
    c = create_list(s, HUMAN, "gamma list", project_id=work.id)
    abandon_list(s, HUMAN, c.id, "not needed")
    s.flush()
    close_at(s, a.id, datetime(2026, 12, 3, 10, 0))
    close_at(s, b.id, datetime(2026, 12, 3, 9, 0))
    close_at(s, c.id, datetime(2025, 11, 20, 12, 0))
    return work.id


def test_empty_history(signed_in):
    assert "Nothing has been completed yet" in signed_in.get("/history").text


def test_timeline_is_grouped_newest_first_with_month_and_year_headers(web, signed_in, seed):
    seed(build_timeline)

    html = signed_in.get("/history").text

    assert html.index("December 2026") < html.index("2026-12-03 Thursday") < html.index("alpha list")
    assert html.index("alpha list") < html.index("beta list")
    assert html.index("beta list") < html.index("November 2025") < html.index("2025-11-20 Thursday")
    assert html.count("December 2026") == 1
    assert "1/1 · 1 deferred" in html
    assert "agent:claude" in html


def test_abandoned_lists_are_greyed_with_reason_and_can_be_hidden(web, signed_in, seed):
    seed(build_timeline)

    shown = signed_in.get("/history").text
    hidden = signed_in.get("/history?abandoned=0").text

    assert 'class="entry abandoned"' in shown and "not needed" in shown
    assert "gamma list" not in hidden and "alpha list" in hidden


def test_project_filter(web, signed_in, seed):
    work_id = seed(build_timeline)

    html = signed_in.get(f"/history?project_id={work_id}").text

    assert "alpha list" in html and "gamma list" in html and "beta list" not in html


@pytest.mark.parametrize("value", ["", "abc", "99999999999999999999", "0"])
def test_invalid_project_filter_means_no_filter(web, signed_in, seed, value):
    seed(build_timeline)

    response = signed_in.get(f"/history?project_id={value}")

    assert response.status_code == 200
    assert "alpha list" in response.text and "beta list" in response.text


@pytest.mark.parametrize("value", ["", "x", "1", "2"])
def test_other_abandoned_values_show_abandoned(web, signed_in, seed, value):
    seed(build_timeline)

    response = signed_in.get(f"/history?abandoned={value}")

    assert response.status_code == 200
    assert "gamma list" in response.text


def test_abandoned_zero_hides_abandoned(web, signed_in, seed):
    seed(build_timeline)

    html = signed_in.get("/history?abandoned=0").text

    assert "gamma list" not in html and "alpha list" in html


def test_entries_link_to_the_list(web, signed_in, seed):
    seed(build_timeline)

    assert 'href="/lists/' in signed_in.get("/history").text


def test_abandoned_hidden_input_precedes_checkbox(signed_in):
    html = signed_in.get("/history").text

    assert html.index('type="hidden" name="abandoned"') < html.index('type="checkbox" name="abandoned"')


def test_history_requires_login(web):
    assert web.http.get("/history").status_code == 303
