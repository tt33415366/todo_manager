from datetime import timedelta
from pathlib import Path

from fastapi import Request
from jinja2 import pass_context
from markdown_it import MarkdownIt
from markupsafe import Markup
from starlette.templating import Jinja2Templates

from ..domain.lists import progress
from ..domain.queries import is_overdue, to_local
from ..domain.schedule import is_missed
from .session import COOKIE, csrf_token

WEB_DIR = Path(__file__).parent

# Raw HTML in Agent-written text is escaped, never passed through.
_markdown = MarkdownIt("commonmark", {"html": False})


def render_markdown(text: str | None) -> Markup:
    return Markup(_markdown.render(text or ""))


@pass_context
def localtime(context, moment, fmt: str = "%Y-%m-%d %H:%M") -> str:
    if moment is None:
        return ""
    return to_local(moment, context["request"].app.state.display_tz).strftime(fmt)


def static_version(name: str) -> int:
    """Cache-busting token so browsers reload CSS after it changes."""
    return int((WEB_DIR / "static" / name).stat().st_mtime)


def make_templates() -> Jinja2Templates:
    templates = Jinja2Templates(directory=WEB_DIR / "templates")
    templates.env.filters["markdown"] = render_markdown
    templates.env.filters["localtime"] = localtime
    templates.env.globals.update(progress=progress, is_overdue=is_overdue, is_missed=is_missed, timedelta=timedelta, static_version=static_version)
    return templates


def render(request: Request, name: str, /, status_code: int = 200, **context):
    context.setdefault("poll_seconds", request.app.state.settings.poll_interval_seconds)
    context.setdefault("status_code", status_code)
    context.setdefault("auto_login", getattr(request.state, "auto_login", False))
    cookie = request.cookies.get(COOKIE, "")
    context.setdefault("csrf", csrf_token(request.app.state.session_secret, cookie) if cookie else "")
    return request.app.state.templates.TemplateResponse(request, name, context, status_code=status_code)
