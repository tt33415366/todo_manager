from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import pytest
from sqlalchemy import update

from todo_manager.domain.actors import Actor
from todo_manager.domain.lists import TaskDraft, abandon_list, complete_list, create_list
from todo_manager.domain.models import List
from todo_manager.domain.projects import create_project
from todo_manager.domain.tasks import complete_task, defer_task, start_task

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


GANTT = ALL + "&view=gantt"


def build_gantt(stamped):
    def build(s):
        work = create_project(s, HUMAN, "Work")
        a = create_list(s, CLAUDE, "alpha list", project_id=work.id, tasks=[TaskDraft("draft"), TaskDraft("polish")])
        stamped(s, datetime(2026, 12, 3, 10, 0), start_task, CLAUDE, a.tasks[0].id)
        stamped(s, datetime(2026, 12, 3, 10, 30), complete_task, CLAUDE, a.tasks[0].id)
        stamped(s, datetime(2026, 12, 3, 11, 0), defer_task, CLAUDE, a.tasks[1].id, "later")
        complete_list(s, CLAUDE, a.id, "retro")
        c = create_list(s, HUMAN, "gamma list", tasks=[TaskDraft("never")])
        abandon_list(s, HUMAN, c.id, "not needed")
        s.flush()
        close_at(s, a.id, datetime(2026, 12, 3, 12, 0))
        close_at(s, c.id, datetime(2026, 12, 2, 9, 0))
        return SimpleNamespace(
            project=work.id, alpha=a.id, gamma=c.id,
            tasks=[a.tasks[0].id, a.tasks[1].id, c.tasks[0].id],
        )

    return build


def test_day_list_is_the_default_view_and_links_to_the_gantt(web, signed_in, seed):
    seed(build_timeline)

    html = signed_in.get(ALL).text

    assert 'class="timeline"' in html and 'class="gantt"' not in html
    assert 'href="/history?project_id=&amp;from=&amp;to=&amp;abandoned=1&amp;view=gantt"' in html
    assert 'class="timeline"' in signed_in.get(ALL + "&view=nope").text


def test_day_list_marks_its_link_current_and_adds_no_view_to_filter_urls(signed_in):
    html = signed_in.get(ALL).text

    assert 'name="view"' not in html
    assert 'class="on" aria-current="page">Day list</a>' in html
    assert 'class="">Gantt</a>' in html


def test_gantt_marks_its_link_current_and_links_back_to_the_day_list(signed_in):
    html = signed_in.get(GANTT).text

    assert 'class="on" aria-current="page">Gantt</a>' in html
    assert '<a href="/history?project_id=&amp;from=&amp;to=&amp;abandoned=1" class="">Day list</a>' in html


def test_gantt_draws_work_spans_stints_and_marks(web, signed_in, seed, stamped):
    ids = seed(build_gantt(stamped))

    html = signed_in.get(GANTT).text

    assert 'class="gantt"' in html and 'class="timeline"' not in html
    assert html.index("gamma list") < html.index("alpha list")
    assert 'class="g-span done"' in html and 'title="12-03 10:00–12:00 · 2h 00m"' in html
    assert 'class="g-stint done"' in html and "agent:claude · 12-03 10:00–10:30 · 30m · done" in html
    assert 'class="g-mark deferred"' in html and "agent:claude · 12-03 11:00 · deferred" in html
    assert 'title="12-02 09:00"' in html
    for list_id in (ids.alpha, ids.gamma):
        assert f'href="/lists/{list_id}"' in html
    for task_id in ids.tasks:
        assert f'href="/tasks/{task_id}"' in html
    assert "never" in html


def test_gantt_collapses_tasks_until_a_list_is_opened(web, signed_in, seed, stamped):
    seed(build_gantt(stamped))

    html = signed_in.get(GANTT).text

    assert '<details class="g-list"' in html
    assert ">2 Tasks</span>" in html and ">1 Task</span>" in html
    draft = html.index(">draft</a>")
    opened = html.rfind("<details", 0, draft)
    assert opened != -1 and " open" not in html[opened:html.index(">", opened)]
    assert draft < html.index("</details>", draft)


def test_gantt_greys_abandoned_lists_and_shows_the_reason(web, signed_in, seed, stamped):
    seed(build_gantt(stamped))

    html = signed_in.get(GANTT).text

    assert 'class="g-list abandoned"' in html
    assert 'title="Abandoned: not needed"' in html
    assert '<p class="meta">Reason: not needed</p>' in html
    assert 'class="g-mark abandoned"' in html


def test_gantt_escapes_titles_and_the_abandon_reason(web, signed_in, seed):
    def build(s):
        lst = create_list(s, HUMAN, '<b>list</b> "l"', tasks=[TaskDraft('<b>task</b> "t"')])
        abandon_list(s, HUMAN, lst.id, '<b>why</b> "w"')

    seed(build)

    html = signed_in.get(GANTT).text

    assert "<b>" not in html
    assert "&lt;b&gt;list&lt;/b&gt; &#34;l&#34;</a>" in html
    assert "&lt;b&gt;task&lt;/b&gt; &#34;t&#34;</a>" in html
    assert 'title="Abandoned: &lt;b&gt;why&lt;/b&gt; &#34;w&#34;">' in html


def test_gantt_keeps_the_history_filters(web, signed_in, seed, stamped):
    work_id = seed(build_gantt(stamped)).project

    shown = signed_in.get(GANTT).text
    hidden = signed_in.get(GANTT + "&abandoned=0").text
    work = signed_in.get(GANTT + f"&project_id={work_id}").text
    day = signed_in.get("/history?from=2026-12-02&to=2026-12-02&view=gantt").text

    assert shown.count('<input type="hidden" name="view" value="gantt">') == 1
    assert "gamma list" not in hidden and "alpha list" in hidden
    assert "gamma list" not in work and "alpha list" in work
    assert "gamma list" in day and "alpha list" not in day


def test_gantt_marks_work_that_started_before_from(web, signed_in, seed, stamped):
    def build(s):
        a = create_list(s, CLAUDE, "overnight", tasks=[TaskDraft("x"), TaskDraft("y")])
        stamped(s, datetime(2026, 12, 2, 23, 0), start_task, CLAUDE, a.tasks[0].id)
        stamped(s, datetime(2026, 12, 3, 1, 0), complete_task, CLAUDE, a.tasks[0].id)
        stamped(s, datetime(2026, 12, 2, 22, 0), complete_task, CLAUDE, a.tasks[1].id)
        complete_list(s, CLAUDE, a.id, "retro")
        s.flush()
        close_at(s, a.id, datetime(2026, 12, 3, 2, 0))

    seed(build)

    html = signed_in.get("/history?from=2026-12-03&to=2026-12-03&view=gantt").text

    assert 'class="g-stint done clipped"' in html and 'class="g-span done clipped"' in html
    assert 'class="g-mark done clipped"' in html


def test_empty_gantt_shows_the_same_messages(signed_in):
    assert "Nothing has been completed yet" in signed_in.get(GANTT).text
    assert "Nothing matches these filters." in signed_in.get("/history?view=gantt").text
