from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import pytest
from sqlalchemy import update

from todo_manager.domain.actors import Actor
from todo_manager.domain.lists import TaskDraft, abandon_list, complete_list, create_list
from todo_manager.domain.models import List
from todo_manager.domain.projects import create_project
from todo_manager.domain.tasks import complete_task, defer_task

ALL = "/history?from=&to="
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
    assert "Nothing has been completed yet" in signed_in.get(ALL).text


def test_default_range_is_the_last_7_days(web, signed_in, seed):
    def build(s):
        old = create_list(s, HUMAN, "old list")
        new = create_list(s, HUMAN, "new list")
        complete_list(s, HUMAN, old.id)
        complete_list(s, HUMAN, new.id)
        s.flush()
        now = datetime.now(UTC).replace(tzinfo=None)
        close_at(s, old.id, now - timedelta(days=7))
        close_at(s, new.id, now - timedelta(days=6))

    seed(build)

    html = signed_in.get("/history").text
    today = datetime.now(UTC).date()

    assert "new list" in html and "old list" not in html
    assert f'name="from" value="{today - timedelta(days=6)}"' in html
    assert f'name="to" value="{today}"' in html
    assert "old list" in signed_in.get(ALL).text


def test_empty_default_range_says_nothing_matches(signed_in):
    assert "Nothing matches these filters." in signed_in.get("/history").text


def test_from_and_to_are_inclusive_and_reversed_range_is_empty(web, signed_in, seed):
    seed(build_timeline)

    inside = signed_in.get("/history?from=2026-12-03&to=2026-12-03").text
    only_to = signed_in.get("/history?from=&to=2025-12-31").text
    reversed_ = signed_in.get("/history?from=2026-12-04&to=2026-12-03").text

    assert "alpha list" in inside and "gamma list" not in inside
    assert "gamma list" in only_to and "alpha list" not in only_to
    assert "Nothing matches these filters." in reversed_


def test_invalid_dates_fall_back_to_defaults(signed_in):
    html = signed_in.get("/history?from=nope&to=2026-13-45").text
    today = datetime.now(UTC).date()

    assert f'name="from" value="{today - timedelta(days=6)}"' in html
    assert f'name="to" value="{today}"' in html


def test_timeline_is_grouped_newest_first_with_month_and_year_headers(web, signed_in, seed):
    seed(build_timeline)

    html = signed_in.get(ALL).text

    assert html.index("December 2026") < html.index("2026-12-03 Thursday") < html.index("alpha list")
    assert html.index("alpha list") < html.index("beta list")
    assert html.index("beta list") < html.index("November 2025") < html.index("2025-11-20 Thursday")
    assert html.count("December 2026") == 1
    assert "1/1 · 1 deferred" in html
    assert "agent:claude" in html


def test_history_and_calendar_agree_when_clocks_roll_back_across_midnight(web, signed_in, seed):
    try:
        web.app.state.display_tz = ZoneInfo("America/St_Johns")
    except ZoneInfoNotFoundError:
        pytest.skip("The St. John's regression needs the IANA time zone database")

    def build(s):
        # In UTC order, these local dates are November 1, October 31, November 1.
        for title, hour, minute in (
            ("First midnight", 2, 30),
            ("After rollback", 3, 0),
            ("Second midnight", 3, 30),
        ):
            lst = create_list(s, HUMAN, title)
            complete_list(s, HUMAN, lst.id)
            close_at(s, lst.id, datetime(2009, 11, 1, hour, minute))

    seed(build)
    for url in ("/history?from=2009-10-31&to=2009-10-31", "/schedule/day/2009-10-31"):
        page = signed_in.get(url)
        assert page.status_code == 200
        assert "After rollback" in page.text
        assert "First midnight" not in page.text and "Second midnight" not in page.text

    timeline = signed_in.get(ALL).text
    assert timeline.count("2009-11-01 Sunday") == 1
    assert timeline.count("2009-10-31 Saturday") == 1
    assert timeline.index("2009-11-01 Sunday") < timeline.index("Second midnight") < timeline.index("First midnight")
    assert timeline.index("First midnight") < timeline.index("2009-10-31 Saturday") < timeline.index("After rollback")


def test_abandoned_lists_are_greyed_with_reason_and_can_be_hidden(web, signed_in, seed):
    seed(build_timeline)

    shown = signed_in.get(ALL).text
    hidden = signed_in.get(ALL + "&abandoned=0").text

    assert 'class="entry abandoned"' in shown and "not needed" in shown
    assert "gamma list" not in hidden and "alpha list" in hidden


def test_project_filter(web, signed_in, seed):
    work_id = seed(build_timeline)

    html = signed_in.get(ALL + f"&project_id={work_id}").text

    assert "alpha list" in html and "gamma list" in html and "beta list" not in html


@pytest.mark.parametrize("value", ["", "abc", "99999999999999999999", "0"])
def test_invalid_project_filter_means_no_filter(web, signed_in, seed, value):
    seed(build_timeline)

    response = signed_in.get(ALL + f"&project_id={value}")

    assert response.status_code == 200
    assert "alpha list" in response.text and "beta list" in response.text


@pytest.mark.parametrize("value", ["", "x", "1", "2"])
def test_other_abandoned_values_show_abandoned(web, signed_in, seed, value):
    seed(build_timeline)

    response = signed_in.get(ALL + f"&abandoned={value}")

    assert response.status_code == 200
    assert "gamma list" in response.text


def test_abandoned_zero_hides_abandoned(web, signed_in, seed):
    seed(build_timeline)

    html = signed_in.get(ALL + "&abandoned=0").text

    assert "gamma list" not in html and "alpha list" in html


def test_entries_link_to_the_list(web, signed_in, seed):
    seed(build_timeline)

    assert 'href="/lists/' in signed_in.get(ALL).text


def test_abandoned_hidden_input_precedes_checkbox(signed_in):
    html = signed_in.get("/history").text

    assert html.index('type="hidden" name="abandoned"') < html.index('type="checkbox" name="abandoned"')


def test_history_requires_login(web):
    assert web.http.get("/history").status_code == 303
