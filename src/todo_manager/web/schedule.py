from datetime import date

from fastapi import Depends, Form, HTTPException, Query, Request
from sqlalchemy.orm import Session

from ..domain.queries import today_local
from ..domain.lists import plan_list
from ..domain.schedule import MONTH, WEEK, CalendarPlacement, backlog, build_cells, make_window, placed_between
from .deps import WriteSession, get_session
from .forms import HUMAN, form_date, see_other
from .render import render
from .router import mutating, protected


def _view(value: str) -> str:
    return MONTH if value == MONTH else WEEK


def _anchor(value: str, today: date) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError:
        return today


def _by_project(entries: list[CalendarPlacement]) -> list[list[CalendarPlacement]]:
    """Group Lists by Project, Inbox first, then by Project name; order within a group is kept."""
    groups: dict[int, list[CalendarPlacement]] = {}
    for entry in entries:
        groups.setdefault(entry.lst.project_id, []).append(entry)
    return sorted(groups.values(), key=lambda g: (not g[0].lst.project.is_inbox, g[0].lst.project.name))


def _fragment_context(request: Request, session: Session, view: str, anchor: str) -> dict:
    tz = request.app.state.display_tz
    today = today_local(tz)
    window = make_window(_view(view), _anchor(anchor, today))
    placements = placed_between(session, window.grid_start, window.grid_end, tz)
    return {
        "window": window,
        "today": today,
        "backlog": backlog(session, window, today),
        "cells": build_cells(window, placements, today),
    }


@protected.get("/schedule")
def schedule_page(
    request: Request,
    view: str = "",
    on: str = Query("", alias="date"),
    session: Session = Depends(get_session),
):
    context = _fragment_context(request, session, view, on)
    return render(request, "schedule.html", nav=True, active="schedule", **context)


@protected.get("/fragments/schedule")
def schedule_fragment(
    request: Request,
    view: str = "",
    on: str = Query("", alias="date"),
    session: Session = Depends(get_session),
):
    return render(request, "_schedule.html", **_fragment_context(request, session, view, on))


@protected.get("/schedule/day/{day}")
def day_page(day: str, request: Request, session: Session = Depends(get_session)):
    try:
        the_day = date.fromisoformat(day)
    except ValueError:
        raise HTTPException(status_code=404, detail="Not Found") from None
    entries = placed_between(session, the_day, the_day, request.app.state.display_tz).get(the_day, [])
    return render(
        request, "schedule_day.html", nav=True, active="schedule", day=the_day, groups=_by_project(entries),
        today=today_local(request.app.state.display_tz),
    )


@mutating.post("/schedule/plan")
def plan(
    request: Request,
    session: WriteSession,
    list_id: int = Form(...),
    day: str = Form(""),
    view: str = Form(""),
    on: str = Form("", alias="date"),
    next_url: str = Form("", alias="next"),
):
    plan_list(session, HUMAN, list_id, form_date(day))
    if request.headers.get("HX-Request"):
        return render(request, "_schedule.html", **_fragment_context(request, session, view, on))
    return see_other(next_url if next_url.startswith("/schedule") else "/schedule")
