import re
from datetime import date, datetime
from html import unescape as html_unescape

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from todo_manager.domain.actors import Actor
from todo_manager.domain.lists import complete_list, create_list, plan_list
from todo_manager.domain.models import Activity, List
from todo_manager.domain.projects import create_project
HUMAN = Actor.human()


@pytest.fixture
def signed_in(web):
    web.http.post("/login", data={"token": web.owner_token})
    return web.http


def planned_day(web, list_id):
    with Session(web.engine) as session:
        return session.get(List, list_id).planned_day


def test_schedule_requires_login(web):
    for path in ("/schedule", "/fragments/schedule", "/schedule/day/2026-12-09"):
        assert web.http.get(path).status_code == 303


def test_page_defaults_to_week_and_is_in_the_nav(signed_in):
    html = signed_in.get("/schedule").text

    assert 'href="/schedule"' in html
    assert 'id="schedule"' in html and 'data-view="week"' in html
    assert 'hx-get="/fragments/schedule?view=week&amp;date=' in html
    trigger = html.split('hx-trigger="')[1].split('"')[0]
    assert trigger.startswith("every 15s [")
    # polling pauses during a drag, while a "Plan..." disclosure is open, and while typing in a #schedule form
    for guard in ("classList.contains(\'dragging\')", "#schedule details[open]", "#schedule form"):
        assert guard in trigger


def test_bad_view_and_date_fall_back_to_defaults(signed_in):
    html = signed_in.get("/schedule?view=year&date=nonsense").text

    assert 'data-view="week"' in html


def test_month_view_renders_a_full_grid_with_counts_and_peek(web, signed_in, seed):
    def build(s):
        a = create_list(s, HUMAN, "Write the quarterly report for the board of directors")
        plan_list(s, HUMAN, a.id, date(2026, 12, 9))
        b = create_list(s, HUMAN, "Second")
        plan_list(s, HUMAN, b.id, date(2026, 12, 9))
        return a.id

    seed(build)

    html = signed_in.get("/schedule?view=month&date=2026-12-01").text

    assert html.count('class="day') == 35
    assert 'data-day="2026-12-09"' in html
    assert "Write the quarterly report f\u2026" in html  # 28 chars + ellipsis
    peek = html.split('<template class="peek-src">')[1].split("</template>")[0]
    assert "for the board" not in peek  # the Backlog row still shows the full title


def test_peek_is_capped_at_five_lines_with_a_more_marker(web, signed_in, seed):
    def build(s):
        for i in range(7):
            plan_list(s, HUMAN, create_list(s, HUMAN, f"item {i}").id, date(2026, 12, 9))

    seed(build)

    html = signed_in.get("/schedule?view=week&date=2026-12-09").text

    assert "+2 more" in html
    assert len(re.findall(r">(?:#\d+ )?item ", html)) == 5 + 7  # five peek lines plus the seven Backlog rows


def test_backlog_marks_planned_and_missed(web, signed_in, seed):
    def build(s):
        future = create_list(s, HUMAN, "future plan")
        plan_list(s, HUMAN, future.id, date(2999, 1, 1))
        missed = create_list(s, HUMAN, "missed plan")
        plan_list(s, HUMAN, missed.id, date(2000, 1, 1))

    seed(build)

    html = signed_in.get("/schedule").text

    assert "Planned 2999-01-01" in html
    assert "Missed 2000-01-01" in html


@pytest.mark.parametrize(
    ("view", "due", "missed"),
    [
        ("week", ["Jan 12"], ["Dec 20", "Jan 28", "Feb 02"]),
        ("month", ["Jan 12", "Jan 28"], ["Dec 20", "Feb 02"]),
    ],
)
def test_missed_cards_appear_once_under_their_backlog_heading(signed_in, seed, monkeypatch, view, due, missed):
    monkeypatch.setattr("todo_manager.web.schedule.today_local", lambda tz: date(2026, 12, 7))

    def build(session):
        for title, deadline in (
            ("Feb 02", date(2027, 2, 2)),
            ("Jan 28", date(2027, 1, 28)),
            ("Jan 12", date(2027, 1, 12)),
            ("Dec 20", date(2026, 12, 20)),
            ("Overdue List", date(2026, 12, 6)),
            ("Undated List", None),
        ):
            lst = create_list(session, HUMAN, title, deadline=deadline)
            plan_list(session, HUMAN, lst.id, date(2026, 12, 2))

    seed(build)
    response = signed_in.get(f"/schedule?view={view}&date=2027-01-12")
    assert response.status_code == 200
    backlog = response.text.split('aria-label="Backlog">', 1)[1]
    sections = re.findall(r"<h2[^>]*>([^<]+)</h2>(.*?)</section>", backlog, re.S)
    titles_by_section = [
        (heading, re.findall(r"<h3><span[^>]*>[^<]*</span><a[^>]*>([^<]+)</a></h3>", cards))
        for heading, cards in sections
    ]
    assert titles_by_section == [
        ("Overdue", ["Overdue List"]),
        (f"Due this {view}", due),
        ("Missed plans", missed),
        ("No deadline", ["Undated List"]),
    ]


def test_fragment_is_partial(signed_in):
    html = signed_in.get("/fragments/schedule?view=week&date=2026-12-09").text

    assert "<html" not in html and "Backlog" in html


def test_plan_requires_csrf_and_sets_the_day(web, owner, seed):
    list_id = seed(lambda s: create_list(s, HUMAN, "Ship").id)

    assert web.http.post("/schedule/plan", data={"list_id": list_id, "day": "2026-12-09"}).status_code == 403
    response = owner.post("/schedule/plan", list_id=str(list_id), day="2026-12-09", next="/schedule/day/2026-12-09")

    assert response.status_code == 303 and response.headers["location"] == "/schedule/day/2026-12-09"
    assert planned_day(web, list_id) == date(2026, 12, 9)


def test_plan_with_htmx_returns_the_fragment_and_blank_day_unplans(web, owner, seed):
    list_id = seed(lambda s: plan_list(s, HUMAN, create_list(s, HUMAN, "Ship").id, date(2026, 12, 9)).id)

    response = owner.post(
        "/schedule/plan", headers={"HX-Request": "true"}, list_id=str(list_id), day="", view="week", date="2026-12-09"
    )

    assert response.status_code == 200 and "<html" not in response.text and "Ship" in response.text
    assert planned_day(web, list_id) is None


def test_plan_ignores_an_external_next_target(web, owner, seed):
    list_id = seed(lambda s: create_list(s, HUMAN, "Ship").id)

    response = owner.post("/schedule/plan", list_id=str(list_id), day="2026-12-09", next="https://evil.example/")

    assert response.headers["location"] == "/schedule"


def test_plan_rejects_closed_lists_and_bad_dates(web, owner, seed):
    def build(s):
        lst = create_list(s, HUMAN, "Done")
        complete_list(s, HUMAN, lst.id)
        return lst.id

    done_id = seed(build)

    assert owner.post("/schedule/plan", list_id=str(done_id), day="2026-12-09").status_code == 400
    assert owner.post("/schedule/plan", list_id=str(done_id), day="31-12-2026").status_code == 400
    assert owner.post("/schedule/plan", list_id="999", day="2026-12-09").status_code == 404


def test_plan_is_recorded_as_activity(web, owner, seed):
    list_id = seed(lambda s: create_list(s, HUMAN, "Ship").id)

    owner.post("/schedule/plan", list_id=str(list_id), day="2026-12-09")

    with Session(web.engine) as session:
        entry = session.scalars(select(Activity).where(Activity.action == "list.planned")).one()
    assert (entry.actor, entry.list_id, entry.detail) == ("human", list_id, "planned for 2026-12-09")


def test_day_page_groups_by_project_and_lists_done_after_open(web, signed_in, seed):
    def build(s):
        work = create_project(s, HUMAN, "Work")
        done = create_list(s, HUMAN, "finished one", project_id=work.id, deadline=date(2026, 12, 8))
        complete_list(s, HUMAN, done.id)
        done.closed_at = datetime(2026, 12, 9, 12)
        plan_list(s, HUMAN, create_list(s, HUMAN, "open one", project_id=work.id, deadline=date(2026, 12, 8)).id, date(2026, 12, 9))
        plan_list(s, HUMAN, create_list(s, HUMAN, "inbox one").id, date(2026, 12, 9))
        plan_list(s, HUMAN, create_list(s, HUMAN, "other day").id, date(2026, 12, 10))

    seed(build)

    html = signed_in.get("/schedule/day/2026-12-09").text

    assert html.index("Inbox") < html.index("Work")
    assert html.index("open one") < html.index("finished one")
    assert "other day" not in html
    assert "<h1>Wednesday, 09 December 2026</h1>" in html
    assert '<p class="kicker">Planned day</p>' not in html
    cards = re.findall(r"<article\b[^>]*>.*?</article>", html, re.S)
    planned = next(card for card in cards if ">open one</a>" in card)
    finished = next(card for card in cards if ">finished one</a>" in card)
    assert "Planned after Deadline" in planned and "Finished after Deadline" not in planned
    assert "Finished after Deadline" in finished and "Planned after Deadline" not in finished
    assert 'action="/schedule/plan"' in html


def test_unplanned_done_list_shows_on_its_finished_day_only(web, signed_in, seed):
    def build(s):
        done = create_list(s, HUMAN, "shipped")
        complete_list(s, HUMAN, done.id)
        done.closed_at = datetime(2026, 12, 9, 12)

    seed(build)

    assert "shipped" in signed_in.get("/schedule/day/2026-12-09").text
    assert "shipped" not in signed_in.get("/schedule/day/2026-12-10").text


def test_day_page_empty_and_invalid(signed_in):
    assert "No Lists for this day" in signed_in.get("/schedule/day/2026-12-09").text
    assert signed_in.get("/schedule/day/not-a-date").status_code == 404


def test_schedule_assets_are_served_and_wired(signed_in):
    page = signed_in.get("/schedule").text
    script = signed_in.get("/static/schedule.js")

    assert '<script src="/static/schedule.js" defer></script>' in page
    assert script.status_code == 200
    for hook in ("dragstart", "dragend", "'/schedule/plan'", "X-CSRF-Token", "htmx:afterSwap", "peek-src"):
        assert hook in script.text
    assert ".cal" in signed_in.get("/static/app.css").text


def test_every_backlog_row_has_a_plan_form_with_csrf_in_page_and_fragments(web, owner, seed):
    ids = seed(lambda s: [create_list(s, HUMAN, "One").id, create_list(s, HUMAN, "Two", deadline=date(2026, 12, 3)).id])
    plan_form = 'action="/schedule/plan"'

    for html in (
        owner.get("/schedule?view=week&date=2026-12-09").text,
        owner.get("/fragments/schedule?view=week&date=2026-12-09").text,
        owner.post("/schedule/plan", headers={"HX-Request": "true"}, list_id=str(ids[0]), day="", view="week", date="2026-12-09").text,
    ):
        rows = html.split('<li class="bl')[1:]
        assert len(rows) == 2
        for list_id in ids:
            [row] = [r for r in rows if f'data-list-id="{list_id}"' in r]
            assert plan_form in row and f'name="list_id" value="{list_id}"' in row
            assert f'name="csrf" value="{owner.csrf}"' in row
            assert '<details class="plan-alt">' in row and 'type="date" name="day"' in row


def test_plan_form_posted_without_htmx_plans_the_list_and_redirects_to_next(web, owner, seed):
    list_id = seed(lambda s: create_list(s, HUMAN, "Ship").id)
    html = owner.get("/schedule?view=month&date=2026-12-09").text
    next_url = re.search(r'name="next" value="([^"]+)"', html).group(1)

    response = owner.post("/schedule/plan", list_id=str(list_id), day="2026-12-11", next=html_unescape(next_url))

    assert response.status_code == 303 and response.headers["location"] == "/schedule?view=month&date=2026-12-09"
    assert planned_day(web, list_id) == date(2026, 12, 11)


def test_titles_are_escaped_in_the_backlog_and_the_calendar_peek(web, signed_in, seed):
    title = "<script>alert(1)</script>"
    seed(lambda s: plan_list(s, HUMAN, create_list(s, HUMAN, title).id, date(2026, 12, 9)))

    html = signed_in.get("/schedule?view=week&date=2026-12-09").text

    assert title not in html
    peek = html.split('<template class="peek-src">')[1].split("</template>")[0]
    assert "&lt;script&gt;" in peek
    assert "&lt;script&gt;" in html.split("</template>")[-1]  # the Backlog card, after the calendar


def test_calendar_cell_styles_do_not_leak_onto_the_history_day_heading(signed_in):
    import re

    css = signed_in.get("/static/app.css").text
    bare = re.findall(r"(?<![\w.-])(?<!h3)\.day(?![\w-])", css)

    assert bare == []  # History's `h3.day` shares the class name; calendar rules must say `a.day`
